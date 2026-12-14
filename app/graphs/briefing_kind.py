"""브리핑 그래프의 신입 단계 둘(API 명세 4.1 의 KIND_SUMMARY · CHECK_POINTS. 12/14 DB 설계 6-1 · 6-2, 2026-12-14).

- 면접 종류별 요약: 질문 유형마다 한 칸(지원자 정보에 적힌 사실). 질문 유형에 없는 이름 · 금지 항목이 든 칸은 뺀다.
- 확인할 점: 질문 유형마다 하나(요약의 칸마다. 요약이 없으면 대상 조건을 판단해서).
- 확인할 점에서 질문: 앞의 확인할 점부터 최대 질문 수만큼, 확인할 점 하나에서 질문 하나.
  질문을 못 만든 확인할 점은 그 유형의 대체 질문(fallback)을 넣는다.
백엔드는 요약 + 확인할 점을 한 번에(parts = KIND_SUMMARY, CHECK_POINTS) 만들어 저장하고, 질문은 저장된 확인할 점을 실어(checkPoints) 만든다.
briefing.py 의 그래프가 부른다.
"""

from __future__ import annotations

from typing import Any

from pydantic import Field

from app.blind.filter import BlindFilter
from app.graphs.structured import call_structured
from app.matching.tfidf import pair_similarity
from app.prompts import briefing_kind as prompts
from app.providers.base import LLMProvider
from app.schemas.common import CamelModel
from app.schemas.internal import BriefingRequest, CheckPoint, GeneratedQuestion, KindSummary, KindSummaryItem


class _CheckPoints(CamelModel):
    check_points: list[CheckPoint] = Field(default_factory=list)


class _CheckQuestion(CamelModel):
    order: int = 0
    text: str = ""
    intent: str = ""


class _CheckQuestions(CamelModel):
    questions: list[_CheckQuestion] = Field(default_factory=list)


def _type_names(req: BriefingRequest) -> list[str]:
    types = req.question_setting.types if req.question_setting else []
    return [t.name.strip() for t in types if t.name.strip()]


def _one_per_type(names: list[str], rows: list[Any], name_of) -> list[Any]:
    """질문 유형의 순서대로, 유형마다 맨 앞의 것 하나만 남긴다(질문 유형에 없는 이름은 뺀다)."""
    first: dict[str, Any] = {}
    for r in rows:
        key = (name_of(r) or "").strip()
        if key in names and key not in first:
            first[key] = r
    return [first[n] for n in names if n in first]


async def kind_summary(llm: LLMProvider, blind: BlindFilter, req: BriefingRequest, common: dict[str, Any],
                       profile: dict[str, Any], violations: list[str] | None) -> KindSummary:
    """그 면접 종류의 질문 유형마다 요약 한 칸. 질문 유형이 없으면 빈 요약."""
    names = _type_names(req)
    if not names:
        return KindSummary()
    out = await call_structured(llm, prompts.build_kind_summary(
        track=req.track, interview_type=req.interview_type, job_title=req.job_title, applicant_type=req.applicant_type_label,
        profile=profile, summary=common, question_setting=req.question_setting.to_wire(), violations=violations), KindSummary)
    items: list[KindSummaryItem] = []
    for item in _one_per_type(names, out.items, lambda x: x.question_type_name):
        if not item.summary.strip() or blind.check_obj([item.summary]):
            continue
        item.question_type_name = item.question_type_name.strip()
        item.sources = [x.strip() for x in item.sources if x and x.strip()]
        items.append(item)
    return KindSummary(items=items)


def _common(req: BriefingRequest) -> dict[str, Any]:
    return {"track": req.track, "interview_type": req.interview_type, "job_title": req.job_title,
            "applicant_type": req.applicant_type_label}


async def check_points(llm: LLMProvider, blind: BlindFilter, req: BriefingRequest, kind: KindSummary | None,
                       profile: dict[str, Any], violations: list[str] | None) -> list[CheckPoint]:
    """질문 유형마다 확인할 점 하나(질문 유형의 순서). kind: 이번에 만든(또는 실려 온) 면접 종류별 요약. 있으면 그 칸의 유형만."""
    names = _type_names(req)
    if not names:
        return []
    items = [i.to_wire() for i in (kind.items if kind else [])]
    out = await call_structured(llm, prompts.build_check_points(
        **_common(req), profile=profile, kind_summary=items, question_setting=req.question_setting.to_wire(),
        violations=violations), _CheckPoints)
    allowed = [i["questionTypeName"] for i in items] if items else names
    points = [p for p in _one_per_type([n for n in names if n in allowed], out.check_points, lambda x: x.question_type_name)
              if p.title.strip() and not blind.check_obj([p.title, p.detail])]
    for p in points:
        p.question_type_name, p.title, p.detail = p.question_type_name.strip(), p.title.strip(), p.detail.strip()
    return points


async def check_questions(llm: LLMProvider, blind: BlindFilter, req: BriefingRequest, points: list[CheckPoint],
                          profile: dict[str, Any], persona: dict[str, Any] | None, limit: int,
                          violations: list[str] | None) -> list[GeneratedQuestion]:
    """확인할 점의 순서대로, 확인할 점 하나에서 질문 하나(최대 limit 개)."""
    picked = [p for p in points if p.title.strip() and p.question_type_name.strip()][:max(0, limit)]
    if not picked:
        return []
    setting = req.question_setting.to_wire() if req.question_setting else None
    common = _common(req)
    made = await call_structured(llm, prompts.build_check_questions(
        **common, profile=profile, question_setting=setting, persona=persona, violations=violations,
        check_points=[{"order": i, "questionTypeName": p.question_type_name, "title": p.title, "detail": p.detail}
                      for i, p in enumerate(picked, 1)]), _CheckQuestions)
    by_order = {q.order: q for q in made.questions}
    fallbacks = {t.name.strip(): t.fallback.strip() for t in (req.question_setting.types if req.question_setting else [])}
    questions: list[GeneratedQuestion] = []
    for i, p in enumerate(picked, 1):
        q = by_order.get(i)
        text = (q.text if q else "").strip()
        ok = bool(text) and not blind.check_obj([text, q.intent if q else ""]) and not any(
            pair_similarity(text, kept.text) >= 0.9 for kept in questions)
        if ok:
            questions.append(GeneratedQuestion(source="RESUME", category=p.question_type_name, text=text,
                                               intent=(q.intent if q else "").strip() or p.detail))
            continue
        spare = fallbacks.get(p.question_type_name, "")
        if spare and not blind.check_obj([spare]):
            questions.append(GeneratedQuestion(source="RESUME", category=p.question_type_name, text=spare,
                                               intent="질문 유형의 대체 질문", fallback=True))
    return questions

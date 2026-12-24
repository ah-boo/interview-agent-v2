"""브리핑 그래프의 면접 종류별 단계 둘(API 명세 4.1 의 KIND_SUMMARY · CHECK_POINTS. 12/14 DB 설계 6-1 · 6-2, 2026-12-14.
신입 것으로 만들었고 2026-12-24 부터 경력만 쓴다. 신입은 app/dsagent 의 새 경로다).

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
    first_score: Any = None  # 숫자가 아니어도 받는다(_score 가 걸러 None). 칸 하나 때문에 질문 전체를 버리지 않는다
    answer_types: list[str] = Field(default_factory=list)
    guide: list[str] = Field(default_factory=list)


def _score(v: Any) -> int | None:
    """첫 질문 지수: 0 ~ 100 정수로. 없거나 숫자가 아니면 None."""
    try:
        return None if v is None else max(0, min(100, round(float(v))))
    except (TypeError, ValueError):
        return None


def _lines(blind: BlindFilter, rows: list[str], limit: int) -> list[str]:
    """예상 답변 유형 · 평가 가이드: 빈 줄 · 겹친 줄 · 금지 항목이 든 줄을 빼고 4개 · 한 줄 limit 자까지."""
    out: list[str] = []
    for r in rows:
        t = " ".join(str(r or "").split())[:limit]
        if t and t not in out and not blind.check_obj([t]):
            out.append(t)
    return out[:4]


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


def _pick_order(req: BriefingRequest, rows: list[Any], name_of, *, rank_by_index: bool = True) -> list[Any]:
    """질문을 고를 차례(API 명세 4.1): 모자랄 때만이 아닌 것을 순위 순으로, 같은 순위 안에서는 받은 차례(모델이 관련이 큰 것부터 둔다), 모자랄 때만은 맨 뒤.
    질문 유형 설정이 없거나 이름을 모르면 받은 차례 그대로. rank 가 없는 유형은 rank_by_index 면 보낸 순서를 순위로 보고,
    아니면(저장된 확인할 점을 받았을 때) 모두 같은 순위로 보아 받은 차례를 남긴다."""
    types = {t.name.strip(): (i, t) for i, t in enumerate(req.question_setting.types if req.question_setting else [])}

    def key(pair: tuple[int, Any]) -> tuple[int, int, int]:
        at, row = pair
        found = types.get((name_of(row) or "").strip())
        if not found:
            return (0, 10**6, at)
        i, t = found
        return (1 if t.only_fill else 0, t.rank if t.rank is not None else (i + 1 if rank_by_index else 0), at)

    return [row for _, row in sorted(enumerate(rows), key=key)]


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
    career = out.career
    if career is not None:
        career.headline, career.text = career.headline.strip(), career.text.strip()
        if not career.headline or blind.check_obj([career.headline, career.text]):
            career = None
    return KindSummary(career=career, items=items)


def _clean(blind: BlindFilter, rows: list[str], limit: int) -> list[str]:
    """앞 면접의 글 목록: 빈 줄 · 금지 항목이 든 줄을 빼고 limit 줄 · 한 줄 300자까지."""
    out = [" ".join(str(r or "").split())[:300] for r in rows]
    return [t for t in out if t and not blind.check_obj([t])][:limit]


def _previous(blind: BlindFilter, req: BriefingRequest) -> list[dict[str, Any]]:
    """프롬프트에 실을 앞 면접의 결과(API 명세 4.1 의 previousInterviews. 2026-12-21). 금지 항목이 든 줄은 빼고, 남은 것이 없는 면접은 싣지 않는다."""
    out: list[dict[str, Any]] = []
    for p in req.previous_interviews:
        checks = []
        for c in p.check_results[:10]:
            title, finding = _clean(blind, [c.title], 1), _clean(blind, [c.finding], 1)
            if title and (finding or not c.finding.strip()):  # 제목이나 본 것에 금지 항목이 있으면 그 줄을 통째로 뺀다
                checks.append({"title": title[0], "status": c.status.strip().upper(), "finding": finding[0] if finding else ""})
        body = {"headline": "".join(_clean(blind, [p.headline], 1)), "overallComment": "".join(_clean(blind, [p.overall_comment], 1)),
                "strengths": _clean(blind, p.strengths, 5), "concerns": _clean(blind, p.concerns, 5),
                "nextRoundChecks": _clean(blind, p.next_round_checks, 5), "checkResults": checks}
        body = {k: v for k, v in body.items() if v}
        if body:
            kind = {"interviewType": p.interview_type.strip(), "interviewTypeName": "".join(_clean(blind, [p.interview_type_name], 1))}
            out.append({k: v for k, v in kind.items() if v} | body)
    return out


def _common(req: BriefingRequest, blind: BlindFilter) -> dict[str, Any]:
    return {"track": req.track, "interview_type": req.interview_type, "job_title": req.job_title,
            "applicant_type": req.applicant_type_label, "jd_text": req.jd_text, "previous_interviews": _previous(blind, req)}


async def check_points(llm: LLMProvider, blind: BlindFilter, req: BriefingRequest, kind: KindSummary | None,
                       profile: dict[str, Any], violations: list[str] | None) -> list[CheckPoint]:
    """질문 유형마다 확인할 점 하나(질문 유형의 순서). kind: 이번에 만든(또는 실려 온) 면접 종류별 요약. 있으면 그 칸의 유형만."""
    names = _type_names(req)
    if not names:
        return []
    items = [i.to_wire() for i in (kind.items if kind else [])]
    out = await call_structured(llm, prompts.build_check_points(
        **_common(req, blind), profile=profile, kind_summary=items, question_setting=req.question_setting.to_wire(),
        violations=violations), _CheckPoints)
    allowed = {i["questionTypeName"] for i in items} if items else set(names)
    seen: set[str] = set()
    points = []
    for p in out.check_points:  # 모델이 둔 차례(같은 순위 안에서 관련이 큰 것부터)를 남긴다
        n = (p.question_type_name or "").strip()
        if n in names and n in allowed and n not in seen and p.title.strip() and not blind.check_obj([p.title, p.detail]):
            seen.add(n)
            points.append(p)
    points = _pick_order(req, points, lambda x: x.question_type_name)
    for p in points:
        p.question_type_name, p.title, p.detail = p.question_type_name.strip(), p.title.strip(), p.detail.strip()
    return points


async def check_questions(llm: LLMProvider, blind: BlindFilter, req: BriefingRequest, points: list[CheckPoint],
                          profile: dict[str, Any], persona: dict[str, Any] | None, limit: int,
                          violations: list[str] | None) -> list[GeneratedQuestion]:
    """확인할 점의 순서대로, 확인할 점 하나에서 질문 하나(최대 limit 개)."""
    picked = _pick_order(req, [p for p in points if p.title.strip() and p.question_type_name.strip()],
                         lambda x: x.question_type_name, rank_by_index=False)[:max(0, limit)]
    if not picked:
        return []
    setting = req.question_setting.to_wire() if req.question_setting else None
    common = _common(req, blind)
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
                                               intent=(q.intent if q else "").strip() or p.detail,
                                               first_score=_score(q.first_score), answer_types=_lines(blind, q.answer_types, 40),
                                               guide=_lines(blind, q.guide, 80)))
            continue
        spare = fallbacks.get(p.question_type_name, "")
        if spare and not blind.check_obj([spare]):
            questions.append(GeneratedQuestion(source="RESUME", category=p.question_type_name, text=spare,
                                               intent="질문 유형의 대체 질문", fallback=True))
    return questions

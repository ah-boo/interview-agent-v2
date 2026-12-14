"""브리핑 그래프: 블라인드 필터 → 요약 → JD 질문 → 이력서 질문 → 금지 항목 검사 → (걸리면 1회 재생성) → 마무리.

요청에 질문 유형(questionSetting)이 오면 두 질문 단계의 프롬프트에 싣고, 마무리에서 질문이 하나도 없는 유형의 대체 질문을 넣는다.
마무리에서 질문이 요청한 수보다 모자라면(자료가 적은 지원자, 겹쳐서 빠진 질문) 모자란 만큼 한 번 더 만들고(우선순위가 높은 유형부터),
그래도 모자라면 질문 유형에 적어 둔 대체 질문과 질문 예시를 우선순위 순으로 넣는다(2026-11-30 사용자 지시).
요청의 parts 가 한 부분만이면 나머지 부분의 모델 호출을 건너뛴다(2026-11-29 검토 23번): 질문만이면 요약을 만들지 않고
요청에 실려 온 저장된 요약을 참고하며, 요약만이면 질문을 만들지 않는다. 건너뛴 부분은 비워서 돌려준다.
요청에 페르소나(persona)가 오면 질문을 만드는 프롬프트에 싣고, predictedFollowUps 가 오면 마무리에서 질문마다 그 수만큼
예상 꼬리질문을 붙인다(2026-11-30. 한 번의 호출로 모든 질문의 것을 만든다).
신입의 면접 종류별 요약(parts 에 KIND_SUMMARY) · 확인할 점(parts 에 CHECK_POINTS)과 확인할 점에서 만드는 질문(요청에 checkPoints)은
briefing_kind.py 가 한다(2026-12-14).
확인할 점에서 만들 때는 JD · 이력서 질문을 만들지 않고, 모자란 만큼 더 만들기와 질문 예시로 채우기도 하지 않는다(모자란 채로 준다).
"""

from __future__ import annotations

import logging
import re
from typing import Any, TypedDict

from langgraph.graph import END, START, StateGraph
from pydantic import Field

from app.blind.filter import BlindFilter
from app.graphs import briefing_kind
from app.graphs.structured import call_structured
from app.matching.tfidf import pair_similarity
from app.prompts import briefing as prompts
from app.providers.base import LLMProvider
from app.schemas.common import CamelModel
from app.schemas.internal import BriefingRequest, BriefingResponse, BriefingSummary, CheckPoint, GeneratedQuestion, KindSummary

MAX_REGENERATIONS = 1
log = logging.getLogger(__name__)
_BULLET = re.compile(r"^[\s\-•·*\d.)]+")


def _example_lines(examples: str) -> list[str]:
    """질문 예시 칸의 글을 줄마다 질문 하나로 나눈다(앞의 글머리표 · 번호는 뗀다)."""
    lines = [_BULLET.sub("", ln).strip() for ln in (examples or "").splitlines()]
    return [ln for ln in lines if len(ln) >= 5]


class _Questions(CamelModel):
    questions: list[GeneratedQuestion] = Field(default_factory=list)


class _FollowUpItem(CamelModel):
    order: int = 0
    follow_ups: list[str] = Field(default_factory=list)


class _FollowUps(CamelModel):
    items: list[_FollowUpItem] = Field(default_factory=list)


class BriefingState(TypedDict, total=False):
    request: BriefingRequest
    profile: dict[str, Any]
    excluded: list[str]
    summary: BriefingSummary
    jd_questions: list[GeneratedQuestion]
    resume_questions: list[GeneratedQuestion]
    kind_summary: KindSummary | None
    check_points: list[CheckPoint]
    check_questions: list[GeneratedQuestion]
    violations: list[str]
    attempt: int
    response: BriefingResponse


def build_briefing_graph(llm: LLMProvider, blind: BlindFilter):
    async def blind_filter(state: BriefingState) -> dict:
        profile, excluded = blind.filter_profile(state["request"].candidate.profile)
        return {"profile": profile, "excluded": excluded, "attempt": 0, "violations": []}

    def _setting(state: BriefingState) -> dict | None:
        setting = state["request"].question_setting
        return setting.to_wire() if setting else None

    def _persona(state: BriefingState) -> dict | None:
        persona = state["request"].persona
        return persona.to_wire() if persona else None

    async def add_follow_ups(state: BriefingState, questions: list[GeneratedQuestion]) -> None:
        """다 정해진 질문마다 예상 꼬리질문을 붙인다(요청의 predictedFollowUps 만큼. 한 번의 호출로 모든 질문의 것을 만든다).

        만들지 못해도 질문은 그대로 돌려준다. 금지 항목이 있거나 원래 질문과 겹치는 꼬리질문은 뺀다.
        """
        req = state["request"]
        count = req.predicted_follow_ups or 0
        for q in questions:
            q.follow_ups = []  # 질문을 만든 모델이 끼워 넣은 것은 쓰지 않는다
        if count <= 0 or not questions:
            return
        try:
            out = await call_structured(llm, prompts.build_follow_ups(
                **_common(state), profile=state["profile"], count=count, persona=_persona(state),
                questions=[{"order": i, "text": q.text, "intent": q.intent} for i, q in enumerate(questions, 1)]), _FollowUps)
        except Exception as e:  # noqa: BLE001 - 꼬리질문이 없어도 질문은 쓸 수 있다
            log.warning("예상 꼬리질문을 만들지 못했습니다: %s", type(e).__name__)
            return
        for item in out.items:
            if not 1 <= item.order <= len(questions):
                continue
            q = questions[item.order - 1]
            for text in item.follow_ups:
                text = (text or "").strip()
                if len(q.follow_ups) >= count:
                    break
                if not text or blind.check_obj([text]):
                    continue
                if any(pair_similarity(text, other) >= 0.9 for other in [q.text, *q.follow_ups]):
                    continue
                q.follow_ups.append(text)

    def _common(state: BriefingState) -> dict:
        req = state["request"]
        return {"track": req.track, "interview_type": req.interview_type, "job_title": req.job_title}

    def _typed(state: BriefingState) -> dict:
        """_common 에 지원자의 유형(이름, 없으면 코드)을 더한 것. 요약과 질문 프롬프트가 참고 정보로 쓴다(예상 꼬리질문에는 싣지 않는다)."""
        return {**_common(state), "applicant_type": state["request"].applicant_type_label}

    async def summarize(state: BriefingState) -> dict:
        req = state["request"]
        if not req.wants("SUMMARY"):
            # 질문만 만든다: 모델을 부르지 않고 실려 온 요약(없으면 빈 요약)을 이력서 질문의 참고 자료로 쓴다
            return {"summary": req.summary or BriefingSummary()}
        summary = await call_structured(llm, prompts.build_summary(
            **_typed(state), jd_text=req.jd_text, profile=state["profile"],
            violations=state.get("violations")), BriefingSummary)
        return {"summary": summary}

    async def kind_summary(state: BriefingState) -> dict:
        req = state["request"]
        if not req.asks("KIND_SUMMARY"):
            return {"kind_summary": None}
        return {"kind_summary": await briefing_kind.kind_summary(
            llm, blind, req, state["summary"].to_wire(), state["profile"], state.get("violations"))}

    async def check_questions(state: BriefingState) -> dict:
        req = state["request"]
        points: list[CheckPoint] = []
        if req.asks("CHECK_POINTS"):
            # 이번에 만든 요약이 있으면 그것, 없으면 실려 온 요약으로
            points = await briefing_kind.check_points(
                llm, blind, req, state.get("kind_summary") or req.kind_summary, state["profile"], state.get("violations"))
        if not req.from_check_points:
            return {"check_points": points, "check_questions": []}
        questions = await briefing_kind.check_questions(
            llm, blind, req, points if req.asks("CHECK_POINTS") else (req.check_points or []), state["profile"], _persona(state),
            req.question_count.jd + req.question_count.resume, state.get("violations"))
        return {"check_points": points, "check_questions": questions}

    async def jd_questions(state: BriefingState) -> dict:
        req = state["request"]
        if req.question_count.jd <= 0 or not req.wants("QUESTIONS") or req.from_check_points:
            return {"jd_questions": []}
        out = await call_structured(llm, prompts.build_jd_questions(
            **_typed(state), jd_text=req.jd_text, question_bank=[q.to_wire() for q in req.question_bank],
            count=req.question_count.jd, violations=state.get("violations"),
            question_setting=_setting(state), persona=_persona(state)), _Questions)
        for q in out.questions:
            q.fallback = False  # 대체 질문은 마무리에서만 넣는다
            if q.source not in ("JD", "BANK"):
                q.source = "JD"
        return {"jd_questions": out.questions}

    async def resume_questions(state: BriefingState) -> dict:
        req = state["request"]
        if req.question_count.resume <= 0 or not req.wants("QUESTIONS") or req.from_check_points:
            return {"resume_questions": []}
        out = await call_structured(llm, prompts.build_resume_questions(
            **_typed(state), profile=state["profile"], summary=state["summary"].to_wire(),
            count=req.question_count.resume, violations=state.get("violations"),
            question_setting=_setting(state), persona=_persona(state)), _Questions)
        for q in out.questions:
            q.fallback = False
            q.source = "RESUME"
        return {"resume_questions": out.questions}

    async def blind_check(state: BriefingState) -> dict:
        # 이번에 만들지 않은 요약은 검사하지 않는다(다시 만들 수 없는 것 때문에 질문을 한 번 더 만들지 않게)
        found = blind.check_obj(state["summary"].to_wire()) if state["request"].wants("SUMMARY") else []
        for q in state["jd_questions"] + state["resume_questions"] + state.get("check_questions", []):
            found += blind.check_obj([q.text, q.intent, q.category])
        return {"violations": list(dict.fromkeys(f"{v.label}({v.matched})" for v in found)),
                "attempt": state.get("attempt", 0) + 1}

    def route(state: BriefingState) -> str:
        if state["violations"] and state["attempt"] <= MAX_REGENERATIONS:
            return "summarize"  # 금지 항목을 알려 주고 다시 만든다
        return "finalize"

    async def finalize(state: BriefingState) -> dict:
        req = state["request"]
        # 재생성 뒤에도 남은 금지 항목은 지운다: 요약은 문장을 가리고, 질문은 통째로 뺀다
        # 만들지 않은 요약은 돌려주지 않는다(빈 요약). 백엔드는 요청한 부분만 저장한다
        summary_dict, _ = blind.scrub((state["summary"] if req.wants("SUMMARY") else BriefingSummary()).to_wire())
        questions: list[GeneratedQuestion] = []
        checked = req.from_check_points
        made = state.get("check_questions", []) if checked else (
            state["jd_questions"][:req.question_count.jd] + state["resume_questions"][:req.question_count.resume])
        for q in made:
            if blind.check_obj([q.text, q.intent, q.category]) or not q.text.strip():
                continue
            if any(pair_similarity(q.text, kept.text) >= 0.9 for kept in questions):
                continue
            questions.append(q)
        limit = req.question_count.jd + req.question_count.resume
        # 확인할 점에서 만들었으면 대체 질문은 briefing_kind 가 이미 넣었다. 더 만들기 · 예시로 채우기는 하지 않는다
        types = req.question_setting.types if req.question_setting and req.wants("QUESTIONS") and not checked else []

        def usable(text: str) -> bool:
            return bool(text.strip()) and not blind.check_obj([text]) and not any(
                pair_similarity(text, kept.text) >= 0.9 for kept in questions)

        # 요청한 수보다 모자라면 모자란 만큼 한 번 더 만든다(질문 유형이 있으면 우선순위가 높은 유형부터).
        # 더 만들기가 실패해도 이미 만든 질문은 돌려준다.
        if req.wants("QUESTIONS") and not checked and len(questions) < limit:
            try:
                more = (await call_structured(llm, prompts.build_more_questions(
                    **_typed(state), jd_text=req.jd_text, profile=state["profile"],
                    existing=[q.text for q in questions], count=limit - len(questions),
                    question_setting=_setting(state), persona=_persona(state)), _Questions)).questions
            except Exception as e:  # noqa: BLE001 - 모자란 채로 돌려주는 것이 실패보다 낫다
                log.warning("모자란 질문을 더 만들지 못했습니다: %s", type(e).__name__)
                more = []
            for q in more:
                if len(questions) >= limit:
                    break
                if blind.check_obj([q.text, q.intent, q.category]) or not usable(q.text):
                    continue
                q.fallback = False
                if q.source not in ("JD", "BANK", "RESUME"):
                    q.source = "RESUME"
                questions.append(q)
        # 질문 유형이 왔는데 어떤 유형의 질문이 하나도 없으면 그 유형의 대체 질문을 넣는다(앞 유형부터, 전체 수를 넘지 않게)
        for t in types:
            text = t.fallback.strip()
            if not text or len(questions) >= limit or any(q.category.strip() == t.name.strip() for q in questions):
                continue
            if blind.check_obj([text]):
                continue
            questions.append(GeneratedQuestion(source="RESUME", category=t.name, text=text,
                                               intent="질문 유형의 대체 질문", fallback=True))
        # 그래도 모자라면 관리자가 적어 둔 글로 채운다: 먼저 유형마다의 대체 질문, 다음에 질문 예시를 한 줄씩. 둘 다 우선순위 순이다
        examples = [_example_lines(t.examples) for t in types]
        spare = [(t, t.fallback.strip(), "질문 유형의 대체 질문") for t in types]
        for i in range(max((len(e) for e in examples), default=0)):
            spare += [(t, e[i], "질문 유형의 질문 예시") for t, e in zip(types, examples) if i < len(e)]
        for t, text, intent in spare:
            if len(questions) >= limit:
                break
            if usable(text):
                questions.append(GeneratedQuestion(source="RESUME", category=t.name, text=text, intent=intent, fallback=True))
        await add_follow_ups(state, questions)
        return {"response": BriefingResponse(summary=BriefingSummary.model_validate(summary_dict),
                                             questions=questions, excluded=state["excluded"], model=llm.model,
                                             kind_summary=state.get("kind_summary"), check_points=state.get("check_points", []))}

    g = StateGraph(BriefingState)
    g.add_node("blind_filter", blind_filter)
    g.add_node("summarize", summarize)
    g.add_node("kind_summary", kind_summary)
    g.add_node("check_questions", check_questions)
    g.add_node("jd_questions", jd_questions)
    g.add_node("resume_questions", resume_questions)
    g.add_node("blind_check", blind_check)
    g.add_node("finalize", finalize)
    g.add_edge(START, "blind_filter")
    g.add_edge("blind_filter", "summarize")
    g.add_edge("summarize", "kind_summary")
    g.add_edge("kind_summary", "jd_questions")
    g.add_edge("jd_questions", "resume_questions")
    g.add_edge("resume_questions", "check_questions")
    g.add_edge("check_questions", "blind_check")
    g.add_conditional_edges("blind_check", route, {"summarize": "summarize", "finalize": "finalize"})
    g.add_edge("finalize", END)
    return g.compile()

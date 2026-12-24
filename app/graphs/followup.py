"""꼬리질문 그래프: 최근 문답 + 지원자 요약 + 이미 한 질문 → 후보 2~3개 → 금지 항목 검사·중복 제거."""

from __future__ import annotations

from typing import Any, TypedDict

from langgraph.graph import END, START, StateGraph
from pydantic import Field

from app.blind.filter import BlindFilter
from app.graphs.structured import call_structured
from app.matching.tfidf import pair_similarity
from app.prompts import live as prompts
from app.providers.base import LLMProvider
from app.schemas.common import CamelModel

MAX_ITEMS = 3
SUGGESTED_DEDUPE = 0.9  # 이미 제안한 후보와는 거의 같은 문장일 때만 중복으로 본다


def clamp_count(count: int) -> int:
    """한 번에 추천하는 수를 1~MAX_ITEMS 안으로 맞춘다."""
    return max(1, min(MAX_ITEMS, count))


class FollowUpCandidate(CamelModel):
    text: str
    rationale: str = ""


class _FollowUps(CamelModel):
    items: list[FollowUpCandidate] = Field(default_factory=list)


class FollowUpState(TypedDict, total=False):
    qa: list[dict[str, Any]]  # [{seq, speaker, text}]
    candidate_brief: str
    asked: list[str]  # 면접관이 실제로 한 질문
    suggested: list[str]  # 이 방에서 이미 제안한 꼬리질문
    job_title: str
    admin: dict[str, Any] | None  # 방 정보의 관리자 설정 {guideline, ban, count}. 없으면 설정 없이 만든다
    persona: dict[str, Any] | None  # 방 정보의 페르소나(API 명세 5장). 없으면 표현을 바꾸지 않는다
    current_question: str  # 면접위원이 지금 묻고 있는 질문. 없으면 빈 글
    check_points: list[dict[str, Any]]  # 방 정보의 확인할 점 [{questionTypeName, title, detail}]
    timeout_s: float | None
    generated: list[FollowUpCandidate]
    items: list[FollowUpCandidate]


def admin_settings(prompt: str = "", ban: str = "", count: int | None = None) -> dict[str, Any]:
    """방 정보의 followUp 값을 그래프 입력으로 바꾼다. count 가 없으면 기존 상한(MAX_ITEMS)을 쓴다."""
    return {"guideline": prompt, "ban": ban, "count": clamp_count(MAX_ITEMS if count is None else count)}


def screen_candidates(blind: BlindFilter, generated: list[FollowUpCandidate], *, asked: list[str] | None = None,
                      suggested: list[str] | None = None, dedupe_threshold: float = 0.7,
                      limit: int = MAX_ITEMS) -> list[FollowUpCandidate]:
    """모델이 낸 후보에서 금지 항목이 든 것과 중복을 빼고 limit 개까지 남긴다. 실시간과 테스트가 함께 쓴다."""
    asked, suggested = asked or [], suggested or []
    kept: list[FollowUpCandidate] = []
    for item in generated:
        text = item.text.strip()
        if not text or blind.check_obj([text, item.rationale]):
            continue  # 금지 항목이 있는 후보는 내보내지 않는다
        if any(pair_similarity(text, q) >= dedupe_threshold for q in asked):
            continue  # 이미 한 질문
        if any(pair_similarity(text, q) >= SUGGESTED_DEDUPE for q in suggested):
            continue  # 이미 제안한 후보
        if any(pair_similarity(text, k.text) >= dedupe_threshold for k in kept):
            continue  # 후보끼리 중복
        kept.append(FollowUpCandidate(text=text, rationale=item.rationale.strip()))
    return kept[:limit]


def build_followup_graph(llm: LLMProvider, blind: BlindFilter, dedupe_threshold: float = 0.7):
    async def generate(state: FollowUpState) -> dict:
        out = await call_structured(llm, prompts.build_followup(
            qa=state["qa"], candidate_brief=state.get("candidate_brief", ""),
            asked=state.get("asked", []) + state.get("suggested", []),
            job_title=state.get("job_title", ""), admin=state.get("admin"), persona=state.get("persona"),
            current_question=state.get("current_question", ""), check_points=state.get("check_points")), _FollowUps,
            timeout_s=state.get("timeout_s"))
        return {"generated": out.items}

    async def screen(state: FollowUpState) -> dict:
        admin = state.get("admin")
        limit = clamp_count(admin["count"]) if admin else MAX_ITEMS
        return {"items": screen_candidates(blind, state.get("generated", []), asked=state.get("asked", []),
                                           suggested=state.get("suggested", []), dedupe_threshold=dedupe_threshold,
                                           limit=limit)}

    g = StateGraph(FollowUpState)
    g.add_node("generate", generate)
    g.add_node("screen", screen)
    g.add_edge(START, "generate")
    g.add_edge("generate", "screen")
    g.add_edge("screen", END)
    return g.compile()


class FollowUpTestState(TypedDict, total=False):
    answer: str
    guideline: str  # 관리자가 적은 "AI에게 주는 지침"
    ban: str  # 금지 질문(면접 중)
    count: int
    track: str
    interview_type_name: str
    timeout_s: float | None
    generated: list[FollowUpCandidate]
    items: list[FollowUpCandidate]


def build_followup_test_graph(llm: LLMProvider, blind: BlindFilter, dedupe_threshold: float = 0.7):
    """꼬리 질문 테스트 그래프: 샘플 답변 + 저장하기 전의 지침 → 후보 → 금지 항목 검사·중복 제거(실시간과 같은 검사)."""
    async def generate(state: FollowUpTestState) -> dict:
        out = await call_structured(llm, prompts.build_followup_test(
            answer=state["answer"], guideline=state.get("guideline", ""), ban=state.get("ban", ""),
            count=state.get("count", 2), track=state.get("track", ""),
            interview_type_name=state.get("interview_type_name", "")), _FollowUps, timeout_s=state.get("timeout_s"))
        return {"generated": out.items}

    async def screen(state: FollowUpTestState) -> dict:
        limit = clamp_count(state.get("count", 2))
        return {"items": screen_candidates(blind, state.get("generated", []), dedupe_threshold=dedupe_threshold,
                                           limit=limit)}

    g = StateGraph(FollowUpTestState)
    g.add_node("generate", generate)
    g.add_node("screen", screen)
    g.add_edge(START, "generate")
    g.add_edge("generate", "screen")
    g.add_edge("screen", END)
    return g.compile()

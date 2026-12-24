"""만든 질문의 말투만 페르소나에 맞게 바꾸는 그래프(2026-12-15. API 명세 4.1.2): 바꾸기 → 검사.

경력 기본 질문 묶음이 끝나면 백엔드가 사용 중인 페르소나마다 부른다(2026-12-24 부터 경력만 쓴다. 신입은 app/dsagent 의 새 경로다). 지원자 정보는 받지 않는다(질문 글에 들어 있다).
수 · 순서가 맞지 않으면 {@link RestyleFailed}(백엔드가 다시 시도한다). 바꾼 글이 비었거나 금지 항목이 있으면 그 글만 원래 글로 둔다.
"""

from __future__ import annotations

import logging
from typing import TypedDict

from langgraph.graph import END, START, StateGraph
from pydantic import Field

from app.blind.filter import BlindFilter
from app.graphs.structured import call_structured
from app.prompts import briefing as prompts
from app.providers.base import LLMProvider
from app.schemas.common import CamelModel
from app.schemas.internal import RestyleItem, RestyleRequest, RestyleResponse

log = logging.getLogger(__name__)


class RestyleFailed(Exception):
    """모델이 질문 수 · 꼬리질문 수를 맞추지 못했다."""


class _Item(CamelModel):
    order: int = 0
    text: str = ""
    follow_ups: list[str] = Field(default_factory=list)


class _Items(CamelModel):
    items: list[_Item] = Field(default_factory=list)


class RestyleState(TypedDict, total=False):
    request: RestyleRequest
    raw: list[_Item]
    response: RestyleResponse


def build_restyle_graph(llm: LLMProvider, blind: BlindFilter):
    async def generate(state: RestyleState) -> dict:
        req = state["request"]
        questions = [{"order": i, "text": q.text, "followUps": q.follow_ups} for i, q in enumerate(req.questions, 1)]
        out = await call_structured(llm, prompts.build_restyle(
            track=req.track, interview_type=req.interview_type, questions=questions, persona=req.persona.to_wire()), _Items)
        return {"raw": out.items}

    async def check(state: RestyleState) -> dict:
        req = state["request"]
        by_order = {item.order: item for item in state.get("raw") or []}
        made: list[RestyleItem] = []
        for i, q in enumerate(req.questions, 1):
            item = by_order.get(i)
            if item is None or len(item.follow_ups) != len(q.follow_ups):
                raise RestyleFailed(f"질문 {i}의 수가 맞지 않습니다")
            made.append(RestyleItem(text=_keep(blind, item.text, q.text),
                                    follow_ups=[_keep(blind, new, old) for new, old in zip(item.follow_ups, q.follow_ups)]))
        return {"response": RestyleResponse(questions=made, model=llm.model)}

    g = StateGraph(RestyleState)
    g.add_node("generate", generate)
    g.add_node("check", check)
    g.add_edge(START, "generate")
    g.add_edge("generate", "check")
    g.add_edge("check", END)
    return g.compile()


def _keep(blind: BlindFilter, new: str, old: str) -> str:
    """바꾼 글을 쓴다. 비었거나 금지 항목이 있으면 원래 글."""
    text = " ".join((new or "").split())
    if not text or blind.check_obj([text]):
        return old
    return text

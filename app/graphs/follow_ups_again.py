"""고른 예상 꼬리질문만 다시 만드는 그래프(2026-12-09. API 명세 4.1.1): 블라인드 필터 → 꼬리질문 만들기 → 검사.

관리자가 지원자 팝업에서 예상 꼬리질문 몇 개만 골라 다시 만들 때 백엔드가 부른다. 질문과 요약은 만들지 않는다.
금지 항목이 있거나, 원래 질문 · 그대로 둘 꼬리질문(keep) · 서로와 겹치는 것은 뺀다. 그래서 요청한 수보다 적을 수 있다.
"""

from __future__ import annotations

import logging
from typing import Any, TypedDict

from langgraph.graph import END, START, StateGraph
from pydantic import Field

from app.blind.filter import BlindFilter
from app.graphs.structured import call_structured
from app.matching.tfidf import pair_similarity
from app.prompts import briefing as prompts
from app.providers.base import LLMProvider
from app.schemas.common import CamelModel
from app.schemas.internal import FollowUpRedoItem, FollowUpRedoRequest, FollowUpRedoResponse

log = logging.getLogger(__name__)
SAME = 0.9  # 이 이상 비슷하면 같은 꼬리질문으로 본다(사전 리포트의 예상 꼬리질문과 같은 기준)


class _Item(CamelModel):
    order: int = 0
    follow_ups: list[str] = Field(default_factory=list)


class _Items(CamelModel):
    items: list[_Item] = Field(default_factory=list)


class FollowUpsAgainState(TypedDict, total=False):
    request: FollowUpRedoRequest
    profile: dict[str, Any]
    raw: list[_Item]
    response: FollowUpRedoResponse


def build_follow_ups_again_graph(llm: LLMProvider, blind: BlindFilter):
    async def blind_filter(state: FollowUpsAgainState) -> dict:
        profile, _ = blind.filter_profile(state["request"].candidate.profile)
        return {"profile": profile}

    async def generate(state: FollowUpsAgainState) -> dict:
        req = state["request"]
        persona = req.persona.to_wire() if req.persona else None
        questions = [{"order": i, "text": q.text, "intent": q.intent, "keep": q.keep, "count": q.count}
                     for i, q in enumerate(req.questions, 1)]
        try:
            out = await call_structured(llm, prompts.build_follow_ups_again(
                track=req.track, interview_type=req.interview_type, job_title=req.job_title,
                profile=state["profile"], questions=questions, persona=persona), _Items)
        except Exception as e:  # noqa: BLE001 - 만들지 못하면 빈 배열로 돌려준다(백엔드가 앞의 꼬리질문을 그대로 쓴다)
            log.warning("예상 꼬리질문을 다시 만들지 못했습니다: %s", type(e).__name__)
            return {"raw": []}
        return {"raw": out.items}

    async def check(state: FollowUpsAgainState) -> dict:
        req = state["request"]
        made: list[list[str]] = [[] for _ in req.questions]
        for item in state.get("raw") or []:
            if not 1 <= item.order <= len(req.questions):
                continue
            q = req.questions[item.order - 1]
            mine = made[item.order - 1]
            for text in item.follow_ups:
                text = (text or "").strip()
                if len(mine) >= q.count:
                    break
                if not text or blind.check_obj([text]):
                    continue
                if any(pair_similarity(text, other) >= SAME for other in [q.text, *q.keep, *mine]):
                    continue
                mine.append(text)
        return {"response": FollowUpRedoResponse(questions=[FollowUpRedoItem(follow_ups=m) for m in made], model=llm.model)}

    g = StateGraph(FollowUpsAgainState)
    g.add_node("blind_filter", blind_filter)
    g.add_node("generate", generate)
    g.add_node("check", check)
    g.add_edge(START, "blind_filter")
    g.add_edge("blind_filter", "generate")
    g.add_edge("generate", "check")
    g.add_edge("check", END)
    return g.compile()

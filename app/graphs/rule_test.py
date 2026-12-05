"""대상 조건 테스트 그래프: 준비(금지 항목 가리기, 값이 없는 지원자 가르기) → 판단 → 검증(키·결과 값·근거 글)."""

from __future__ import annotations

from typing import Any, TypedDict

from langgraph.graph import END, START, StateGraph
from pydantic import Field

from app.blind.filter import BlindFilter
from app.graphs.structured import call_structured
from app.prompts import rule_test as prompts
from app.providers.base import LLMProvider
from app.schemas.common import CamelModel
from app.schemas.internal import RuleTestItem

RESULTS = ("HIT", "MISS", "UNKNOWN")
REASON_MAX = 200
NO_DATA = "판단에 필요한 값이 비어 있음"
NO_ANSWER = "판단 결과를 받지 못함"


class _Judgement(CamelModel):
    key: str = ""
    result: str = ""
    reason: str = ""


class _Judgements(CamelModel):
    items: list[_Judgement] = Field(default_factory=list)


class RuleTestState(TypedDict, total=False):
    rule: str
    track: str
    applicants: list[dict[str, Any]]  # [{key, data[{source, field, values}]}]
    timeout_s: float | None
    ready: list[dict[str, Any]]  # 모델에 보낼 지원자(값이 있는 사람)
    judged: list[_Judgement]
    items: list[RuleTestItem]


def build_rule_test_graph(llm: LLMProvider, blind: BlindFilter):
    async def prepare(state: RuleTestState) -> dict:
        ready = []
        for applicant in state.get("applicants", []):
            data = []
            for value in applicant.get("data") or []:
                # 금지 항목의 이름을 가진 항목은 빼고, 값 속의 금지 문장은 가린다(백엔드가 보내지 않지만 한 번 더 본다)
                kept, _ = blind.filter_profile({str(value.get("field", "")): [str(v) for v in value.get("values") or []]})
                values = [v for vs in kept.values() for v in vs if v.strip()]
                if values:
                    data.append({"source": value.get("source", ""), "field": value.get("field", ""), "values": values})
            if data:
                ready.append({"key": applicant.get("key", ""), "data": data})
        return {"ready": ready}

    async def judge(state: RuleTestState) -> dict:
        if not state.get("ready"):  # 값이 있는 지원자가 없으면 모델을 부르지 않는다
            return {"judged": []}
        out = await call_structured(llm, prompts.build_rule_test(
            rule=state["rule"], track=state.get("track", ""), applicants=state["ready"]), _Judgements,
            timeout_s=state.get("timeout_s"))
        return {"judged": out.items}

    async def validate(state: RuleTestState) -> dict:
        asked = {a["key"] for a in state.get("ready", [])}
        answers: dict[str, _Judgement] = {}
        for item in state.get("judged", []):
            if item.key in asked and item.key not in answers:  # 보낸 키만, 같은 키는 처음 것만
                answers[item.key] = item
        items = []
        for applicant in state.get("applicants", []):
            key = applicant.get("key", "")
            answer = answers.get(key)
            if key not in asked:
                items.append(RuleTestItem(key=key, result="UNKNOWN", reason=NO_DATA))
            elif answer is None:
                items.append(RuleTestItem(key=key, result="UNKNOWN", reason=NO_ANSWER))
            else:
                result = answer.result.strip().upper()
                reason, _ = blind.mask_sentences(" ".join(answer.reason.split())[:REASON_MAX])
                items.append(RuleTestItem(key=key, result=result if result in RESULTS else "UNKNOWN", reason=reason))
        return {"items": items}

    g = StateGraph(RuleTestState)
    g.add_node("prepare", prepare)
    g.add_node("judge", judge)
    g.add_node("validate", validate)
    g.add_edge(START, "prepare")
    g.add_edge("prepare", "judge")
    g.add_edge("judge", "validate")
    g.add_edge("validate", END)
    return g.compile()

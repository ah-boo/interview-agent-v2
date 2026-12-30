"""경력 실시간 질문 그래프   (엔드포인트: WS /experienced/live/{interview_id}, 면접 중)

면접 방(app/live/room.py)이 발화 하나를 받아 적을 때마다 이 파일을 부릅니다.

(1) 발화 한 건 처리 = 그래프
        ① refine ─┬─(면접위원의 말)─> ② detect_question ─> 끝
                  └─(지원자의 말)────> 끝

        ① refine            받아 적은 문장을 다듬고, 면접위원의 말인지 지원자의 말인지 나눕니다
        ② detect_question   면접위원의 말이 어떤 질문인지 후보 질문과 뜻으로 비교합니다

(2) 꼬리질문 추천 = 함수 하나 (recommend_followups)
        지원자의 답변이 끝났을 때 면접 방이 부릅니다. LLM 호출 한 번이라 그래프로 만들지 않았습니다.

여기의 LLM 호출은 모두 live=True 로 보내 면접 전·후 작업보다 먼저 처리합니다.
"""

from typing import TypedDict

from langgraph.graph import END, START, StateGraph

from app import llm
from app.domain import GenerationKey
from app.schemas.backend_data import FollowUpGuideline, Persona
from app.schemas.common import Speaker, VerificationItem
from app.schemas.llm_output import DetectOutput, FollowUpDraft, FollowUpOutput, RefineOutput


class State(TypedDict, total=False):
    # 입력
    key: GenerationKey
    raw_text: str  # Whisper가 받아 적은 그대로의 문장
    fixed_speaker: Speaker | None  # 면접위원이 화면에서 화자를 고정했으면 그 값
    recent: list[dict]  # 직전 대화 몇 줄 (화자 판단 참고용)
    candidates: list[dict]  # 후보 질문 [{"id", "text", "kind"}]
    # ① refine 이 채움
    refined: RefineOutput
    # ② detect_question 이 채움 (지원자의 말이면 None)
    detection: DetectOutput | None


# ---------------------------------------------------------------------------
# (1) 발화 한 건 처리: 단계(노드)
# ---------------------------------------------------------------------------


async def refine(state: State) -> State:
    """① 문장 다듬기 + 화자 나누기. (prompts/live_refine/)"""
    output = await llm.generate(
        "live_refine",
        RefineOutput,
        key=state["key"],
        live=True,
        raw_text=state["raw_text"],
        role_hint=state.get("fixed_speaker"),
        recent=state.get("recent", []),
    )
    if state.get("fixed_speaker"):  # 화자가 고정돼 있으면 LLM의 판단보다 그 값을 씁니다
        output.speaker = Speaker(state["fixed_speaker"])
    return {"refined": output, "detection": None}


async def detect_question(state: State) -> State:
    """② 면접위원의 말이 어떤 질문인지 감지. (prompts/live_detect/)"""
    candidates = state.get("candidates", [])
    output = await llm.generate(
        "live_detect",
        DetectOutput,
        key=state["key"],
        live=True,
        utterance=state["refined"].refined_text,
        candidates=candidates,
    )
    # LLM이 후보에 없는 id를 지어냈으면 "맞는 후보 없음"으로 봅니다.
    if output.matched_id not in {candidate["id"] for candidate in candidates}:
        output.matched_id = None
    return {"detection": output}


def next_after_refine(state: State) -> str:
    """① 다음: 면접위원의 말일 때만 질문 감지로 갑니다."""
    if state["refined"].speaker == Speaker.INTERVIEWER:
        return "detect_question"
    return END


builder = StateGraph(State)
builder.add_node("refine", refine)
builder.add_node("detect_question", detect_question)

builder.add_edge(START, "refine")
builder.add_conditional_edges("refine", next_after_refine, ["detect_question", END])
builder.add_edge("detect_question", END)

graph = builder.compile()


async def process_utterance(
    key: GenerationKey,
    raw_text: str,
    fixed_speaker: Speaker | None,
    recent: list[dict],
    candidates: list[dict],
) -> tuple[RefineOutput, DetectOutput | None]:
    """발화 한 건을 처리하고 (다듬은 결과, 질문 감지 결과)를 돌려줍니다. 면접 방이 부르는 함수."""
    state = await graph.ainvoke(
        {"key": key, "raw_text": raw_text, "fixed_speaker": fixed_speaker, "recent": recent, "candidates": candidates}
    )
    return state["refined"], state.get("detection")


# ---------------------------------------------------------------------------
# (2) 꼬리질문 추천
# ---------------------------------------------------------------------------


async def recommend_followups(
    key: GenerationKey,
    current_question: str,
    answer: str,
    verification_items: list[VerificationItem],
    guideline: FollowUpGuideline,
    persona: Persona | None,
) -> list[FollowUpDraft]:
    """현재 질문 + 답변 + 검증 내용 + 꼬리질문 지침(DB)으로 꼬리질문을 추천합니다. (prompts/live_followup/)"""
    output = await llm.generate(
        "live_followup",
        FollowUpOutput,
        key=key,
        live=True,
        current_question=current_question,
        answer=answer,
        verification_items=verification_items,
        guideline=guideline,
        persona=persona if guideline.apply_persona_tone else None,  # 지침에서 말투 반영을 껐으면 빼고 보냅니다
    )
    followups = [item for item in output.items if item.text.strip()]
    return followups[: guideline.count]  # 지침의 추천 개수로 자릅니다

"""신입 사전 질문 그래프   (엔드포인트: POST /new_grad/pre_questions)

만드는 것:  사전 질문, 질문 선정 근거, 우선순위, 사전 꼬리질문, 질문별 평가 가이드,
           그리고 질문마다 페르소나별 버전 (질문과 사전 꼬리질문을 페르소나의 말투로 다시 쓴 것)
           (첫 질문 지수는 만들지 않습니다. 경력에만 있습니다.)

흐름
    ① load_data ─> ② make_questions ─> ③ review ─> ④ add_persona_versions ─> 끝

    ① load_data              백엔드에서 데이터를 불러옵니다 (LLM 호출 없음). 페르소나 목록도 여기서 불러옵니다.
    ② make_questions         지원자 정보 + 질문 생성 유형·우선순위 + 생성 설정 + 질문 생성 프롬프트
    ③ review                 코드로 검수: 정렬, 질문 수·꼬리질문 수 자르기, 순서 확정
                             (2026-12-28 원본과 다르게 고침: ② · ③ 은 app/dsagent/per_type.py 를 부른다.
                              질문 유형마다 생성 설정의 질문 수만큼 만들고, 모자란 유형은 이유와 함께 돌려준다)
    ④ add_persona_versions   페르소나 정보 + 질문 정보 + 페르소나 질문 생성 프롬프트 (페르소나마다 LLM 1회, 동시에)
                             한 페르소나가 실패해도 기본 질문과 다른 페르소나의 결과는 그대로 돌려줍니다.

LLM 호출 수 = 1 + 페르소나 수
"""

import asyncio
from typing import Literal, TypedDict

from langgraph.graph import END, START, StateGraph

from app.dsagent import backend, per_type
from app.dsagent.domain import ApplicantDetailType, ApplicantType, GenerationKey, InterviewType, make_key
from app.dsagent.graphs.shared import persona, steps
from app.dsagent.schemas.api import GeneratedQuestion, NewGradPreQuestionsResponse, PersonaStatus, QuestionShortage
from app.dsagent.schemas.backend_data import Applicant, GenerationSetting, JobDescription, Persona, QuestionTypeRule
from app.dsagent.schemas.llm_output import QuestionDraft


class State(TypedDict, total=False):
    # 입력
    applicant_id: str
    key: GenerationKey  # 신입 + 요청의 상세 유형 + 요청의 면접 유형
    # ① load_data 가 채움
    applicant: Applicant
    rules: list[QuestionTypeRule]
    setting: GenerationSetting
    jd: JobDescription | None
    personas: list[Persona]  # 등록된 페르소나 전체
    # ② make_questions 가 채움
    drafts: list[QuestionDraft]
    reasons: dict[str, str]  # 유형 code → 질문 수를 채우지 못한 이유 (LLM 이 적은 것)
    # ③ review 가 채움
    questions: list[GeneratedQuestion]
    status: Literal["OK", "SHORT"]
    shortages: list[QuestionShortage]  # 질문 수를 채우지 못한 유형
    # ④ add_persona_versions 가 채움 (질문 + 페르소나별 버전)
    final_questions: list[GeneratedQuestion]
    persona_statuses: list[PersonaStatus]


# ---------------------------------------------------------------------------
# 단계(노드)
# ---------------------------------------------------------------------------


async def load_data(state: State) -> State:
    """① 필요한 데이터를 백엔드에서 불러옵니다."""
    key = state["key"]
    applicant = await backend.get_applicant(ApplicantType.NEW_GRAD, state["applicant_id"])

    # 나머지 조회는 서로 상관없으니 동시에 부릅니다. (JD는 직무면접일 때만)
    rules, setting, jd, personas = await asyncio.gather(
        backend.get_question_type_rules(key),
        backend.get_generation_setting(key),
        steps.load_jd_if_job_interview(applicant, key.interview_type),
        backend.get_personas(),
    )
    return {"applicant": applicant, "rules": rules, "setting": setting, "jd": jd, "personas": personas}


async def make_questions(state: State) -> State:
    """② 질문 초안 생성. 사전 꼬리질문과 평가 가이드도 여기서 함께 만듭니다."""
    drafts, reasons = await per_type.make_drafts(
        state["key"], state["applicant"], state["rules"], state["setting"], state["jd"]
    )
    return {"drafts": drafts, "reasons": reasons}


async def review(state: State) -> State:
    """③ 코드로 검수합니다."""
    questions, status, shortages = per_type.review(state["rules"], state["setting"], state["drafts"], state["reasons"])
    return {"questions": questions, "status": status, "shortages": shortages}


async def add_persona_versions(state: State) -> State:
    """④ 질문마다 페르소나별 버전을 붙입니다. (prompts/persona_question/)"""
    final_questions, statuses = await persona.add_versions(state["key"], state["personas"], state["questions"])
    return {"final_questions": final_questions, "persona_statuses": statuses}


# ---------------------------------------------------------------------------
# 그래프 조립
# ---------------------------------------------------------------------------

builder = StateGraph(State)
builder.add_node("load_data", load_data)
builder.add_node("make_questions", make_questions)
builder.add_node("review", review)
builder.add_node("add_persona_versions", add_persona_versions)

builder.add_edge(START, "load_data")
builder.add_edge("load_data", "make_questions")
builder.add_edge("make_questions", "review")
builder.add_edge("review", "add_persona_versions")
builder.add_edge("add_persona_versions", END)

graph = builder.compile()


# ---------------------------------------------------------------------------
# 엔드포인트가 부르는 함수
# ---------------------------------------------------------------------------


async def run(
    applicant_id: str, detail_type: ApplicantDetailType, interview_type: InterviewType
) -> NewGradPreQuestionsResponse:
    key = make_key(ApplicantType.NEW_GRAD, detail_type, interview_type)
    state = await graph.ainvoke({"applicant_id": applicant_id, "key": key})
    return NewGradPreQuestionsResponse(
        applicant_id=applicant_id,
        interview_type=interview_type,
        generation_key=key,
        status=state["status"],
        used_jd=state["jd"] is not None,
        questions=state["final_questions"],
        persona_statuses=state["persona_statuses"],
        shortages=state["shortages"],
        target=per_type.target_count(state["rules"], state["setting"]),
    )

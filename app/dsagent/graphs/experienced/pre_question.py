"""경력 사전 질문 그래프   (엔드포인트: POST /experienced/pre_questions)

만드는 것:  사전 질문, 질문 선정 근거, 우선순위, 사전 꼬리질문, 질문별 평가 가이드, 첫 질문 지수,
           그리고 질문마다 페르소나별 버전 (질문과 사전 꼬리질문을 페르소나의 말투로 다시 쓴 것)

흐름
    ① load_data ─> ② make_questions ─> ③ review ─> ④ add_first_question_index ─> ⑤ add_persona_versions ─> 끝

    ① load_data                  백엔드에서 데이터를 불러옵니다 (LLM 호출 없음). 페르소나 목록도 여기서 불러옵니다.
    ② make_questions             지원자 정보 + 질문 생성 유형·우선순위 + 생성 설정 + 질문 생성 프롬프트
    ③ review                     코드로 검수: 정렬, 질문 수·꼬리질문 수 자르기, 순서 확정
    ④ add_first_question_index   질문 정보 + 첫 질문 지수 프롬프트
    ⑤ add_persona_versions       페르소나 정보 + 질문 정보 + 페르소나 질문 생성 프롬프트 (페르소나마다 LLM 1회, 동시에)
                                 한 페르소나가 실패해도 기본 질문과 다른 페르소나의 결과는 그대로 돌려줍니다.

신입과 다른 점: ④ 첫 질문 지수 단계가 있습니다. 나머지는 같습니다.
LLM 호출 수 = 2 + 페르소나 수
"""

import asyncio
from typing import Literal, TypedDict

from langgraph.graph import END, START, StateGraph

from app.dsagent import backend
from app.dsagent.domain import ApplicantDetailType, ApplicantType, GenerationKey, InterviewType, make_key
from app.dsagent.graphs.shared import persona, steps
from app.dsagent.schemas.api import ExperiencedPreQuestionsResponse, ExperiencedQuestion, GeneratedQuestion, PersonaStatus
from app.dsagent.schemas.backend_data import Applicant, GenerationSetting, JobDescription, Persona, QuestionTypeRule
from app.dsagent.schemas.llm_output import QuestionDraft


class State(TypedDict, total=False):
    # 입력
    applicant_id: str
    key: GenerationKey  # 경력 + 요청의 상세 유형 + 요청의 면접 유형
    # ① load_data 가 채움
    applicant: Applicant
    rules: list[QuestionTypeRule]
    setting: GenerationSetting
    jd: JobDescription | None
    personas: list[Persona]  # 등록된 페르소나 전체
    # ② make_questions 가 채움
    drafts: list[QuestionDraft]
    # ③ review 가 채움
    questions: list[GeneratedQuestion]
    status: Literal["OK", "SHORT"]
    # ④ add_first_question_index 가 채움 (질문 + 첫 질문 지수)
    questions_with_index: list[ExperiencedQuestion]
    # ⑤ add_persona_versions 가 채움 (질문 + 첫 질문 지수 + 페르소나별 버전)
    final_questions: list[ExperiencedQuestion]
    persona_statuses: list[PersonaStatus]


# ---------------------------------------------------------------------------
# 단계(노드)
# ---------------------------------------------------------------------------


async def load_data(state: State) -> State:
    """① 필요한 데이터를 백엔드에서 불러옵니다."""
    key = state["key"]
    applicant = await backend.get_applicant(ApplicantType.EXPERIENCED, state["applicant_id"])

    rules, setting, jd, personas = await asyncio.gather(
        backend.get_question_type_rules(key),
        backend.get_generation_setting(key),
        steps.load_jd_if_job_interview(applicant, key.interview_type),
        backend.get_personas(),
    )
    return {"applicant": applicant, "rules": rules, "setting": setting, "jd": jd, "personas": personas}


async def make_questions(state: State) -> State:
    """② 질문 초안 생성. 사전 꼬리질문과 평가 가이드도 여기서 함께 만듭니다."""
    drafts = await steps.make_question_drafts(
        state["key"], state["applicant"], state["rules"], state["setting"], state["jd"]
    )
    return {"drafts": drafts}


async def review(state: State) -> State:
    """③ 코드로 검수합니다."""
    questions, status = steps.review_questions(state["rules"], state["setting"], state["drafts"])
    return {"questions": questions, "status": status}


async def add_first_question_index(state: State) -> State:
    """④ 첫 질문 지수 생성. 질문 정보 + 첫 질문 지수 프롬프트. (prompts/first_question_index/)"""
    questions_with_index = await steps.add_first_question_indexes(state["key"], state["questions"])
    return {"questions_with_index": questions_with_index}


async def add_persona_versions(state: State) -> State:
    """⑤ 질문마다 페르소나별 버전을 붙입니다. (prompts/persona_question/)"""
    final_questions, statuses = await persona.add_versions(
        state["key"], state["personas"], state["questions_with_index"]
    )
    return {"final_questions": final_questions, "persona_statuses": statuses}


# ---------------------------------------------------------------------------
# 그래프 조립
# ---------------------------------------------------------------------------

builder = StateGraph(State)
builder.add_node("load_data", load_data)
builder.add_node("make_questions", make_questions)
builder.add_node("review", review)
builder.add_node("add_first_question_index", add_first_question_index)
builder.add_node("add_persona_versions", add_persona_versions)

builder.add_edge(START, "load_data")
builder.add_edge("load_data", "make_questions")
builder.add_edge("make_questions", "review")
builder.add_edge("review", "add_first_question_index")
builder.add_edge("add_first_question_index", "add_persona_versions")
builder.add_edge("add_persona_versions", END)

graph = builder.compile()


# ---------------------------------------------------------------------------
# 엔드포인트가 부르는 함수
# ---------------------------------------------------------------------------


async def run(
    applicant_id: str, detail_type: ApplicantDetailType, interview_type: InterviewType
) -> ExperiencedPreQuestionsResponse:
    key = make_key(ApplicantType.EXPERIENCED, detail_type, interview_type)
    state = await graph.ainvoke({"applicant_id": applicant_id, "key": key})
    return ExperiencedPreQuestionsResponse(
        applicant_id=applicant_id,
        interview_type=interview_type,
        generation_key=key,
        status=state["status"],
        used_jd=state["jd"] is not None,
        questions=state["final_questions"],
        persona_statuses=state["persona_statuses"],
    )

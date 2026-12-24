"""경력 사전 리포트 그래프   (엔드포인트: POST /experienced/pre_report)

만드는 것:  ① 핵심 이력   ② 검증해야 할 내용     (요청에서 받은 면접 유형 하나에 대해)

흐름
                    ┌─> ② make_key_careers ─────────┐
    ① load_data ───┤                                 ├─> ④ review ─> 끝
                    └─> ③ make_verification_items ──┘
                        (②와 ③은 동시에 실행)

    ① load_data                 백엔드에서 데이터를 불러옵니다 (LLM 호출 없음)
    ② make_key_careers          지원자 정보 + 핵심 이력 프롬프트 (+ 직무면접이면 JD)
    ③ make_verification_items   지원자 정보 + 질문 생성 유형·우선순위 + 검증 내용 프롬프트
    ④ review                    코드로 검수: 우선순위 부여, 정렬, 빈 항목 제거

신입과 다른 점: 신입은 면접 유형을 받지 않고 있는 유형을 모두 만들지만, 경력은 요청에서 받은 유형 하나만 만듭니다.
"""

import asyncio
from typing import TypedDict

from langgraph.graph import END, START, StateGraph

from app.dsagent import backend
from app.dsagent.domain import ApplicantDetailType, ApplicantType, GenerationKey, InterviewType, make_key
from app.dsagent.graphs.shared import steps
from app.dsagent.schemas.api import ExperiencedPreReportResponse
from app.dsagent.schemas.backend_data import Applicant, JobDescription, QuestionTypeRule
from app.dsagent.schemas.common import KeyCareer, VerificationItem


class State(TypedDict, total=False):
    """그래프가 단계를 지나며 채워 가는 데이터. 각 단계는 자기가 만든 값만 돌려줍니다."""

    # 입력
    applicant_id: str
    key: GenerationKey  # 경력 + 요청의 상세 유형 + 요청의 면접 유형
    # ① load_data 가 채움
    applicant: Applicant
    rules: list[QuestionTypeRule]
    jd: JobDescription | None
    # ②, ③ 이 채우고 ④ 가 다듬음
    key_careers: list[KeyCareer]
    verification_items: list[VerificationItem]


# ---------------------------------------------------------------------------
# 단계(노드)
# ---------------------------------------------------------------------------


async def load_data(state: State) -> State:
    """① 필요한 데이터를 백엔드에서 불러옵니다."""
    key = state["key"]
    applicant = await backend.get_applicant(ApplicantType.EXPERIENCED, state["applicant_id"])

    # 두 조회는 서로 상관없으니 동시에 부릅니다. (JD는 직무면접일 때만)
    rules, jd = await asyncio.gather(
        backend.get_question_type_rules(key),
        steps.load_jd_if_job_interview(applicant, key.interview_type),
    )
    return {"applicant": applicant, "rules": rules, "jd": jd}


async def make_key_careers(state: State) -> State:
    """② 핵심 이력 생성."""
    key_careers = await steps.make_key_careers(state["key"], state["applicant"], state["jd"])
    return {"key_careers": key_careers}


async def make_verification_items(state: State) -> State:
    """③ 검증해야 할 내용 생성."""
    items = await steps.make_verification_items(state["key"], state["applicant"], state["rules"])
    return {"verification_items": items}


async def review(state: State) -> State:
    """④ 코드로 검수합니다."""
    key_careers, items = steps.review_pre_report(state["rules"], state["key_careers"], state["verification_items"])
    return {"key_careers": key_careers, "verification_items": items}


# ---------------------------------------------------------------------------
# 그래프 조립
# ---------------------------------------------------------------------------

builder = StateGraph(State)
builder.add_node("load_data", load_data)
builder.add_node("make_key_careers", make_key_careers)
builder.add_node("make_verification_items", make_verification_items)
builder.add_node("review", review)

builder.add_edge(START, "load_data")
builder.add_edge("load_data", "make_key_careers")  # load_data 에서 두 갈래로 나가면
builder.add_edge("load_data", "make_verification_items")  # 두 단계가 동시에 실행됩니다
builder.add_edge(["make_key_careers", "make_verification_items"], "review")  # 둘 다 끝나면 review
builder.add_edge("review", END)

graph = builder.compile()


# ---------------------------------------------------------------------------
# 엔드포인트가 부르는 함수
# ---------------------------------------------------------------------------


async def run(
    applicant_id: str, detail_type: ApplicantDetailType, interview_type: InterviewType
) -> ExperiencedPreReportResponse:
    key = make_key(ApplicantType.EXPERIENCED, detail_type, interview_type)
    state = await graph.ainvoke({"applicant_id": applicant_id, "key": key})
    return ExperiencedPreReportResponse(
        applicant_id=applicant_id,
        interview_type=interview_type,
        generation_key=key,
        used_jd=state["jd"] is not None,
        key_careers=state["key_careers"],
        verification_items=state["verification_items"],
    )

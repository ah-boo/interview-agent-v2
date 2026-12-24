"""신입 사전 리포트 그래프   (엔드포인트: POST /new_grad/pre_report)

만드는 것:  면접 유형별 사전 리포트 (핵심 이력 + 검증해야 할 내용)

신입은 면접 유형을 받지 않습니다. 그 지원자에게 있는 면접 유형을 찾아서 유형마다 모두 만듭니다.

흐름
                    ┌─> ② make_report (인성면접) ─┐
    ① load_data ───┤                              ├─> 끝
                    └─> ② make_report (직무면접) ─┘
                        (있는 면접 유형마다 따로, 동시에 실행)

    ① load_data     지원자 정보를 불러오고, 어떤 면접 유형이 있는지 찾습니다 (LLM 호출 없음)
    ② make_report   면접 유형 하나의 리포트를 만듭니다: 핵심 이력 + 검증 내용 → 검수

"있는 면접 유형"을 아는 방법
    지원자 정보에는 면접 유형이 없습니다. 그래서 인성면접·직무면접 각각으로
    '질문 생성 유형 및 우선순위'를 조회해서, 데이터가 있는 유형만 "있는 면접 유형"으로 봅니다.
    (예: 인턴에 직무면접 질문 유형이 등록돼 있지 않으면 인성면접 리포트만 만듭니다)
"""

import asyncio
import operator
from typing import Annotated, TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.types import Send

from app.dsagent import backend
from app.dsagent.domain import ApplicantDetailType, ApplicantType, GenerationKey, InterviewType, make_key
from app.dsagent.errors import DomainError
from app.dsagent.graphs.shared import steps
from app.dsagent.schemas.api import NewGradPreReportResponse, PreReport
from app.dsagent.schemas.backend_data import Applicant, JobDescription, QuestionTypeRule

# 확인해 볼 면접 유형. 이 순서대로 결과를 돌려줍니다.
ALL_INTERVIEW_TYPES = [InterviewType.PERSONALITY, InterviewType.JOB]


class ReportTask(TypedDict):
    """② make_report 한 번에 넘기는 입력 (면접 유형 하나 분량)"""

    key: GenerationKey
    applicant: Applicant
    rules: list[QuestionTypeRule]
    jd: JobDescription | None


class State(TypedDict, total=False):
    # 입력
    applicant_id: str
    detail_type: ApplicantDetailType
    # ① load_data 가 채움: 있는 면접 유형마다 하나씩
    tasks: list[ReportTask]
    # ② make_report 가 면접 유형마다 하나씩 추가.
    #    Annotated[..., operator.add] = "여러 단계가 돌려준 목록을 덮어쓰지 말고 이어 붙여라"
    reports: Annotated[list[PreReport], operator.add]


# ---------------------------------------------------------------------------
# 단계(노드)
# ---------------------------------------------------------------------------


async def load_data(state: State) -> State:
    """① 지원자 정보를 불러오고, 있는 면접 유형을 찾습니다."""
    applicant = await backend.get_applicant(ApplicantType.NEW_GRAD, state["applicant_id"])

    # 인성면접·직무면접 각각의 질문 생성 유형을 동시에 조회합니다.
    keys = [make_key(ApplicantType.NEW_GRAD, state["detail_type"], interview_type) for interview_type in ALL_INTERVIEW_TYPES]
    rules_per_key = await asyncio.gather(*[backend.get_question_type_rules(key) for key in keys])

    tasks: list[ReportTask] = []
    for key, rules in zip(keys, rules_per_key):
        if not rules:
            continue  # 질문 생성 유형이 없다 = 이 지원자에게 없는 면접 유형 → 건너뜁니다
        jd = await steps.load_jd_if_job_interview(applicant, key.interview_type)  # JD는 직무면접일 때만
        tasks.append({"key": key, "applicant": applicant, "rules": rules, "jd": jd})

    if not tasks:
        raise DomainError(
            f"지원자 {state['applicant_id']}의 상세 유형({state['detail_type'].value})에 등록된 면접 유형이 없습니다",
            code="NO_INTERVIEW_TYPE",
        )
    return {"tasks": tasks}


def send_each_interview_type(state: State) -> list[Send]:
    """① 다음: 있는 면접 유형 수만큼 ② make_report 를 동시에 실행시킵니다."""
    return [Send("make_report", task) for task in state["tasks"]]


async def make_report(task: ReportTask) -> State:
    """② 면접 유형 하나의 사전 리포트를 만듭니다. (내용은 app/graphs/shared/steps.py)"""
    report = await steps.build_pre_report(task["key"], task["applicant"], task["rules"], task["jd"])
    return {"reports": [report]}


# ---------------------------------------------------------------------------
# 그래프 조립
# ---------------------------------------------------------------------------

builder = StateGraph(State)
builder.add_node("load_data", load_data)
builder.add_node("make_report", make_report)

builder.add_edge(START, "load_data")
builder.add_conditional_edges("load_data", send_each_interview_type, ["make_report"])
builder.add_edge("make_report", END)

graph = builder.compile()


# ---------------------------------------------------------------------------
# 엔드포인트가 부르는 함수
# ---------------------------------------------------------------------------


async def run(applicant_id: str, detail_type: ApplicantDetailType) -> NewGradPreReportResponse:
    state = await graph.ainvoke({"applicant_id": applicant_id, "detail_type": detail_type, "reports": []})

    # 동시에 실행돼 순서가 섞일 수 있으니 인성면접 → 직무면접 순서로 정렬합니다.
    reports = sorted(state["reports"], key=lambda report: ALL_INTERVIEW_TYPES.index(report.interview_type))
    return NewGradPreReportResponse(applicant_id=applicant_id, reports=reports)

"""학력 · 경력 요약   (POST /new_grad/career_summary, POST /experienced/career_summary. API 명세 18.7)

우리가 더한 파일이다(새 Agent 원본에 없는 작업. 2026-12-27 사용자 결정: 지원자마다 한 번).
사전 리포트의 "학력 · 경력 요약"에 보일 한 줄 요약과, 경력 항목마다 한 줄로 줄인 글을 만든다.

    ① 백엔드에서 지원자 정보를 읽는다 (면접 종류 · JD · 질문 유형은 보지 않는다)
    ② LLM 한 번 (프롬프트 작업 이름 career_summary. 신입 · 경력이 같은 프롬프트를 쓴다)
    ③ 코드로 검수: 정해 둔 이름표가 아닌 줄 · 빈 줄을 빼고 여섯 줄까지만 둔다

AI 에 보내지 않는 것: 경력 지원자 자료에 함께 오는 「앞선 기술면접 결과」(요약에 평가가 섞이지 않게).

학력 줄은 만들지 않는다: 학교명이 가려져 오므로 백엔드가 가져온 줄을 그대로 쓴다.
"""

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from app.dsagent import backend, llm
from app.dsagent.domain import ApplicantType
from app.dsagent.errors import GenerationError
from app.dsagent.routes.auth import check_api_key

# 지원자 유형마다 줄에 붙일 수 있는 이름표(백엔드가 화면에 보내는 이력의 이름표와 같다)
LABELS = {
    ApplicantType.NEW_GRAD: ["경력", "대내외활동"],
    ApplicantType.EXPERIENCED: ["근무경력", "연구경력"],
}
MAX_LINES = 6
# 지원자 정보의 항목 이름을 그대로 옮겨 쓴 이름표는 받아 준다(신입의 경력은 자료에서 "경력사항"이다)
ALIASES = {"경력사항": "경력"}
# 백엔드가 HR면접의 사전 리포트 · 질문에 쓰라고 싣는 항목(ExpAgentLookup.PREVIOUS). 이 작업에는 쓰지 않는다
PREVIOUS_INTERVIEW = "앞선 기술면접 결과"


class CareerLine(BaseModel):
    label: str = Field(description="이름표. 요청에 준 labels 가운데 하나")
    text: str = Field(description="한 줄. '이름(기간): 한 일' 꼴")


class CareerSummaryOutput(BaseModel):
    """LLM 답의 모양."""

    headline: str = Field(default="", description="전공 · 학위와 대표 경력을 묶은 한 줄 요약")
    items: list[CareerLine] = Field(default_factory=list, description="경력 항목마다 한 줄. 최근 것부터")


class CareerSummaryRequest(BaseModel):
    applicant_id: str  # 유형은 받지 않는다: 신입 · 경력은 경로가 알려 주고, 상세 유형에 따라 달라지는 것이 없다


class CareerSummaryResponse(CareerSummaryOutput):
    applicant_id: str


router = APIRouter(dependencies=[Depends(check_api_key)])


async def run(applicant_type: ApplicantType, body: CareerSummaryRequest) -> CareerSummaryResponse:
    labels = LABELS[applicant_type]
    applicant = await backend.get_applicant(applicant_type, body.applicant_id)
    profile = {key: value for key, value in applicant.profile.items() if key != PREVIOUS_INTERVIEW}
    applicant = applicant.model_copy(update={"profile": profile})
    output = await llm.generate("career_summary", CareerSummaryOutput, applicant=applicant, labels=labels)
    items = [CareerLine(label=ALIASES.get(item.label.strip(), item.label.strip()), text=item.text.strip()) for item in output.items]
    items = [item for item in items if item.label in labels and item.text][:MAX_LINES]
    # 이름표끼리 모은다(이름표 순서. 같은 이름표 안은 AI 가 쓴 순서 = 최근 것부터): 섞여 오면 화면에서 읽기 어렵다
    items.sort(key=lambda item: labels.index(item.label))
    if not output.headline.strip() and not items:
        raise GenerationError("학력 · 경력 요약이 비어 있습니다", code="EMPTY_RESULT")
    return CareerSummaryResponse(applicant_id=body.applicant_id, headline=output.headline.strip(), items=items)


@router.post("/new_grad/career_summary", response_model=CareerSummaryResponse, tags=["신입"], summary="신입 학력 · 경력 요약")
async def new_grad_career_summary(body: CareerSummaryRequest) -> CareerSummaryResponse:
    return await run(ApplicantType.NEW_GRAD, body)


@router.post(
    "/experienced/career_summary", response_model=CareerSummaryResponse, tags=["경력"], summary="경력 학력 · 경력 요약"
)
async def experienced_career_summary(body: CareerSummaryRequest) -> CareerSummaryResponse:
    return await run(ApplicantType.EXPERIENCED, body)

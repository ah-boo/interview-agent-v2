"""경력 엔드포인트   (경로가 모두 /experienced 로 시작합니다)

    면접 전
      POST /experienced/pre_report            사전 리포트 생성 (면접 유형 하나)       → app/dsagent/graphs/experienced/pre_report.py
      POST /experienced/pre_questions         사전 질문 생성 (첫 질문 지수 · 페르소나별 버전 포함) → app/dsagent/graphs/experienced/pre_question.py
      POST /experienced/regenerate_question   질문 한 건 재생성                      → app/dsagent/graphs/shared/regenerate.py
      POST /experienced/regenerate_follow_up  꼬리질문 한 건 재생성                   → app/dsagent/graphs/shared/regenerate.py
      POST /experienced/persona_questions     페르소나별 버전만 다시 만들기            → app/dsagent/graphs/shared/persona.py

새 Agent 의 `app/routes/experienced.py` 에서 면접 전 다섯 경로만 옮겨 적은 파일이다(API 명세 18.5).
원본에 함께 있는 면접 중(WS /experienced/live) · 면접 뒤(/experienced/evaluation_report)는 들여오지 않았다.
그 둘은 이 서버의 경로가 그대로 한다(면접 방 WebSocket, POST /internal/v1/reports). 내용만 얹었다(API 명세 18.6).

각 엔드포인트는 그래프 파일의 run() 을 한 번 부르는 것이 전부입니다.
"""

from fastapi import APIRouter, Depends

from app.dsagent.domain import ApplicantType
from app.dsagent.graphs.experienced import pre_question, pre_report
from app.dsagent.graphs.shared import persona, regenerate
from app.dsagent.routes.auth import check_api_key
from app.dsagent.schemas.api import (
    ExperiencedPreQuestionsResponse,
    ExperiencedPreReportRequest,
    ExperiencedPreReportResponse,
    ExperiencedRegenerateQuestionResponse,
    PersonaQuestionsRequest,
    PersonaQuestionsResponse,
    PreQuestionsRequest,
    RegenerateFollowUpRequest,
    RegenerateFollowUpResponse,
    RegenerateQuestionRequest,
)

router = APIRouter(prefix="/experienced", tags=["경력"], dependencies=[Depends(check_api_key)])


@router.post("/pre_report", response_model=ExperiencedPreReportResponse, summary="경력 사전 리포트 생성")
async def create_pre_report(body: ExperiencedPreReportRequest) -> ExperiencedPreReportResponse:
    """요청에서 받은 면접 유형의 핵심 이력과 검증해야 할 내용을 만듭니다."""
    return await pre_report.run(body.applicant_id, body.detail_type, body.interview_type)


@router.post("/pre_questions", response_model=ExperiencedPreQuestionsResponse, summary="경력 사전 질문 생성")
async def create_pre_questions(body: PreQuestionsRequest) -> ExperiencedPreQuestionsResponse:
    """사전 질문, 선정 근거, 우선순위, 사전 꼬리질문, 평가 가이드, 첫 질문 지수와 질문마다 페르소나별 버전을 만듭니다."""
    return await pre_question.run(body.applicant_id, body.detail_type, body.interview_type)


@router.post(
    "/regenerate_question", response_model=ExperiencedRegenerateQuestionResponse, summary="경력 질문 한 건 재생성"
)
async def regenerate_question(body: RegenerateQuestionRequest) -> ExperiencedRegenerateQuestionResponse:
    """기존 질문 가운데 하나만 새로 만듭니다. 첫 질문 지수와 페르소나별 버전도 함께 만듭니다."""
    return await regenerate.run_question(ApplicantType.EXPERIENCED, body)


@router.post("/regenerate_follow_up", response_model=RegenerateFollowUpResponse, summary="경력 꼬리질문 한 건 재생성")
async def regenerate_follow_up(body: RegenerateFollowUpRequest) -> RegenerateFollowUpResponse:
    """질문 아래의 사전 꼬리질문 하나만 새로 만듭니다. 그 꼬리질문의 페르소나별 버전도 함께 만듭니다."""
    return await regenerate.run_follow_up(ApplicantType.EXPERIENCED, body)


@router.post("/persona_questions", response_model=PersonaQuestionsResponse, summary="경력 페르소나별 버전 다시 만들기")
async def create_persona_questions(body: PersonaQuestionsRequest) -> PersonaQuestionsResponse:
    """기본 질문은 그대로 두고, 요청 본문으로 받은 질문들의 페르소나별 버전만 다시 만듭니다."""
    return await persona.run(ApplicantType.EXPERIENCED, body)

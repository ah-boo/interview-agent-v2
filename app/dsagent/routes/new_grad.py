"""신입 엔드포인트   (경로가 모두 /new_grad 로 시작합니다)

    POST /new_grad/pre_report             사전 리포트 생성                      → app/graphs/new_grad/pre_report.py
    POST /new_grad/pre_questions          사전 질문 생성 (페르소나별 버전 포함)    → app/graphs/new_grad/pre_question.py
    POST /new_grad/regenerate_question    질문 한 건 재생성                      → app/graphs/shared/regenerate.py
    POST /new_grad/regenerate_follow_up   꼬리질문 한 건 재생성                   → app/graphs/shared/regenerate.py
    POST /new_grad/persona_questions      페르소나별 버전만 다시 만들기            → app/graphs/shared/persona.py

신입에는 실시간 꼬리질문과 인터뷰 평가 리포트가 없습니다. (경력만: app/routes/experienced.py)

각 엔드포인트는 그래프 파일의 run() 을 한 번 부르는 것이 전부입니다.
무엇을 어떤 순서로 만드는지는 그래프 파일 맨 위의 설명을 보세요.
"""

from fastapi import APIRouter, Depends

from app.dsagent.domain import ApplicantType
from app.dsagent.graphs.new_grad import pre_question, pre_report
from app.dsagent.graphs.shared import persona, regenerate
from app.dsagent.routes.auth import check_api_key
from app.dsagent.schemas.api import (
    NewGradPreQuestionsResponse,
    NewGradPreReportRequest,
    NewGradPreReportResponse,
    NewGradRegenerateQuestionResponse,
    PersonaQuestionsRequest,
    PersonaQuestionsResponse,
    PreQuestionsRequest,
    RegenerateFollowUpRequest,
    RegenerateFollowUpResponse,
    RegenerateQuestionRequest,
)

router = APIRouter(prefix="/new_grad", tags=["신입"], dependencies=[Depends(check_api_key)])


@router.post("/pre_report", response_model=NewGradPreReportResponse, summary="신입 사전 리포트 생성")
async def create_pre_report(body: NewGradPreReportRequest) -> NewGradPreReportResponse:
    """면접 유형을 받지 않습니다. 그 지원자에게 있는 면접 유형마다 핵심 이력과 검증해야 할 내용을 만듭니다."""
    return await pre_report.run(body.applicant_id, body.detail_type)


@router.post("/pre_questions", response_model=NewGradPreQuestionsResponse, summary="신입 사전 질문 생성")
async def create_pre_questions(body: PreQuestionsRequest) -> NewGradPreQuestionsResponse:
    """사전 질문, 선정 근거, 우선순위, 사전 꼬리질문, 평가 가이드와 질문마다 페르소나별 버전을 만듭니다. (첫 질문 지수는 없습니다)"""
    return await pre_question.run(body.applicant_id, body.detail_type, body.interview_type)


@router.post(
    "/regenerate_question", response_model=NewGradRegenerateQuestionResponse, summary="신입 질문 한 건 재생성"
)
async def regenerate_question(body: RegenerateQuestionRequest) -> NewGradRegenerateQuestionResponse:
    """기존 질문 가운데 하나만 새로 만듭니다. 기존 질문은 요청 본문으로 받습니다. 페르소나별 버전도 함께 만듭니다."""
    return await regenerate.run_question(ApplicantType.NEW_GRAD, body)


@router.post("/regenerate_follow_up", response_model=RegenerateFollowUpResponse, summary="신입 꼬리질문 한 건 재생성")
async def regenerate_follow_up(body: RegenerateFollowUpRequest) -> RegenerateFollowUpResponse:
    """질문 아래의 사전 꼬리질문 하나만 새로 만듭니다. 그 꼬리질문의 페르소나별 버전도 함께 만듭니다."""
    return await regenerate.run_follow_up(ApplicantType.NEW_GRAD, body)


@router.post("/persona_questions", response_model=PersonaQuestionsResponse, summary="신입 페르소나별 버전 다시 만들기")
async def create_persona_questions(body: PersonaQuestionsRequest) -> PersonaQuestionsResponse:
    """기본 질문은 그대로 두고, 요청 본문으로 받은 질문들의 페르소나별 버전만 다시 만듭니다."""
    return await persona.run(ApplicantType.NEW_GRAD, body)

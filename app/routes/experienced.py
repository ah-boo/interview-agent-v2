"""경력 엔드포인트   (경로가 모두 /experienced 로 시작합니다)

    면접 전
      POST /experienced/pre_report                       사전 리포트 생성     → app/graphs/experienced/pre_report.py
      POST /experienced/pre_questions                    사전 질문 생성 (페르소나별 버전 포함) → app/graphs/experienced/pre_question.py
      POST /experienced/regenerate_question              질문 한 건 재생성     → app/graphs/shared/regenerate.py
      POST /experienced/regenerate_follow_up             꼬리질문 한 건 재생성  → app/graphs/shared/regenerate.py
      POST /experienced/persona_questions                페르소나별 버전만 다시 만들기 → app/graphs/shared/persona.py
    면접 중
      WS   /experienced/live/{interview_id}              실시간 꼬리질문      → app/live/websocket.py (별도 파일)
    면접 후
      POST /experienced/evaluation_report                평가 리포트 요청     → app/graphs/experienced/evaluation_report.py
      GET  /experienced/evaluation_report/jobs/{job_id}  평가 리포트 작업 조회 → app/jobs.py

신입과 다른 점: 사전 질문에 첫 질문 지수가 붙고, 실시간 꼬리질문과 인터뷰 평가 리포트가 있습니다.

각 엔드포인트는 그래프 파일의 run() 을 한 번 부르는 것이 전부입니다.
무엇을 어떤 순서로 만드는지는 그래프 파일 맨 위의 설명을 보세요.
"""

from fastapi import APIRouter, Depends, HTTPException

from app import jobs
from app.domain import ApplicantType
from app.graphs.experienced import evaluation_report, pre_question, pre_report
from app.graphs.shared import persona, regenerate
from app.routes.auth import check_api_key
from app.schemas.api import (
    EvaluationReportRequest,
    ExperiencedPreQuestionsResponse,
    ExperiencedPreReportRequest,
    ExperiencedPreReportResponse,
    ExperiencedRegenerateQuestionResponse,
    JobResponse,
    PersonaQuestionsRequest,
    PersonaQuestionsResponse,
    PreQuestionsRequest,
    RegenerateFollowUpRequest,
    RegenerateFollowUpResponse,
    RegenerateQuestionRequest,
)

router = APIRouter(prefix="/experienced", tags=["경력"], dependencies=[Depends(check_api_key)])


# ---------------------------------------------------------------------------
# 면접 전
# ---------------------------------------------------------------------------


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


# ---------------------------------------------------------------------------
# 면접 후
# ---------------------------------------------------------------------------


@router.post(
    "/evaluation_report", response_model=JobResponse, status_code=202, summary="경력 평가 리포트 생성 요청"
)
async def create_evaluation_report(body: EvaluationReportRequest) -> JobResponse:
    """오래 걸리므로 작업으로 접수하고 job_id 를 바로 돌려줍니다. (설명: app/jobs.py)"""

    async def work():
        return await evaluation_report.run(body.interview_id)

    return jobs.start_job(work, body.callback_url)


@router.get("/evaluation_report/jobs/{job_id}", response_model=JobResponse, summary="경력 평가 리포트 작업 조회")
async def get_evaluation_report_job(job_id: str) -> JobResponse:
    job = jobs.get_job(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="작업이 없습니다")
    return job

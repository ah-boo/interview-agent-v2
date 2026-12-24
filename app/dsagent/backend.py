"""백엔드 API 호출.

이 서버는 DB에 직접 붙지 않습니다. 필요한 데이터는 전부 이 파일의 함수로 백엔드에서 가져옵니다.
함수 하나가 백엔드 API 하나입니다. (번호는 「백엔드 API 생성 요청 목록」 문서의 번호. 5번은 없습니다)

경로는 백엔드와 합의하기 전의 제안 값입니다. 합의가 바뀌면 이 파일의 경로만 고치면 됩니다.
응답 필드가 바뀌면 app/schemas/backend_data.py 를 고칩니다.

백엔드가 아직 없을 때
    .env 의 USE_MOCK_BACKEND=true 이면 실제 호출 대신 app/mock_backend.py 의 예시 데이터를 씁니다.
    백엔드가 준비되면 false 로 바꾸고 BACKEND_BASE_URL 을 넣으세요.
"""

from typing import Any

import httpx

from app.dsagent import mock_backend
from app.dsagent.config import settings
from app.dsagent.domain import ApplicantType, GenerationKey, InterviewType
from app.dsagent.errors import BackendError, BackendNotFound
from app.dsagent.schemas.backend_data import (
    Applicant,
    FollowUpGuideline,
    GenerationSetting,
    JobDescription,
    LiveContext,
    Persona,
    QuestionTypeRule,
    ReportContext,
    ReportGuideline,
    StoredPreReport,
    StoredPrompt,
    TicketInfo,
)

# ---------------------------------------------------------------------------
# 공통: 요청 한 번 보내기
# ---------------------------------------------------------------------------


async def _request(method: str, path: str, *, params: dict | None = None, body: dict | None = None) -> Any:
    """백엔드에 요청을 보내고 응답 JSON을 돌려줍니다. 실패하면 오류 종류를 구분해 알립니다."""
    if settings.use_mock_backend:
        return mock_backend.handle(method, path, params, body)

    url = settings.backend_base_url.rstrip("/") + settings.backend_api_prefix + path
    headers = {"X-API-Key": settings.backend_api_key} if settings.backend_api_key else {}

    try:
        async with httpx.AsyncClient(timeout=settings.backend_timeout_sec) as client:
            response = await client.request(method, url, params=params, json=body, headers=headers)
    except httpx.HTTPError as error:  # 연결 실패, 시간 초과
        raise BackendError(f"백엔드에 연결하지 못했습니다: {method} {path} ({error})", code="BACKEND_UNAVAILABLE")

    if response.status_code == 404:
        raise BackendNotFound(f"백엔드에 데이터가 없습니다: {method} {path}")
    if response.status_code >= 500:
        raise BackendError(f"백엔드 오류 {response.status_code}: {method} {path}", code="BACKEND_UNAVAILABLE")
    if response.status_code >= 400:
        raise BackendError(f"백엔드가 요청을 거절했습니다 {response.status_code}: {method} {path}", code="BACKEND_REJECTED")

    return response.json() if response.content else None


# ---------------------------------------------------------------------------
# 면접 전에 쓰는 API (1~4번, 6번, 16번)
# ---------------------------------------------------------------------------


async def get_applicant(applicant_type: ApplicantType, applicant_id: str) -> Applicant:
    """1. 지원자 정보 조회 (지원자 유형 + 지원자 pk). 신입과 경력은 저장된 곳이 달라 유형을 함께 보냅니다."""
    data = await _request("GET", f"/applicants/{applicant_id}", params={"applicantType": applicant_type.value})
    return Applicant.model_validate(data)


async def get_question_type_rules(key: GenerationKey) -> list[QuestionTypeRule]:
    """2. 질문 생성 유형 및 우선순위 조회 (지원자 유형, 상세 유형, 면접 유형).

    그 조합에 해당하는 면접이 없으면 빈 목록을 돌려줍니다. (백엔드가 404 로 답해도 빈 목록으로 봅니다)
    신입 사전 리포트가 "이 지원자에게 어떤 면접 유형이 있는지" 알아낼 때 이 점을 씁니다.
    """
    try:
        data = await _request("GET", "/question-type-rules", params=key.as_query_params())
    except BackendNotFound:
        return []
    rules = [QuestionTypeRule.model_validate(item) for item in data or []]
    return sorted(rules, key=lambda rule: rule.priority)  # 우선순위가 높은(숫자가 작은) 것부터


async def get_job_description(job_id: str) -> JobDescription:
    """3. 지원 직무 JD 조회 (지원 직무 pk). 직무면접일 때만 부릅니다."""
    data = await _request("GET", f"/jobs/{job_id}/jd")
    return JobDescription.model_validate(data)


async def get_generation_setting(key: GenerationKey) -> GenerationSetting:
    """4. 생성 설정 조회 (질문 수, 질문당 사전 꼬리질문 수, 금지 질문)."""
    data = await _request("GET", "/generation-settings", params=key.as_query_params())
    return GenerationSetting.model_validate(data)


async def get_persona(persona_id: str) -> Persona:
    """6. 페르소나 조회 (페르소나 pk). 실시간 꼬리질문 추천이 면접 방의 페르소나를 읽을 때 씁니다."""
    data = await _request("GET", f"/personas/{persona_id}")
    return Persona.model_validate(data)


async def get_personas() -> list[Persona]:
    """16. 페르소나 목록 조회 (전체). 사전 질문, 재생성, 페르소나 적용이 모든 페르소나에 맞춰 질문을 만들 때 씁니다."""
    data = await _request("GET", "/personas")
    return [Persona.model_validate(item) for item in data or []]


# ---------------------------------------------------------------------------
# 면접 중·후에 쓰는 API (7~14번, 경력)
# ---------------------------------------------------------------------------


async def get_follow_up_guideline(key: GenerationKey) -> FollowUpGuideline:
    """7. 꼬리질문 지침 조회. 실시간 꼬리질문 추천에 씁니다."""
    data = await _request("GET", "/follow-up-guidelines", params=key.as_query_params())
    return FollowUpGuideline.model_validate(data)


async def get_report_guideline(key: GenerationKey) -> ReportGuideline:
    """8. 리포트 생성 지침 조회. 평가 리포트에 씁니다."""
    data = await _request("GET", "/report-guidelines", params=key.as_query_params())
    return ReportGuideline.model_validate(data)


async def get_pre_report(
    applicant_type: ApplicantType, applicant_id: str, interview_type: InterviewType
) -> StoredPreReport:
    """9. 사전 리포트 조회. 백엔드가 저장해 둔 사전 리포트(검증 내용)를 다시 읽습니다."""
    params = {"applicantType": applicant_type.value, "interviewType": interview_type.value}
    data = await _request("GET", f"/applicants/{applicant_id}/pre-report", params=params)
    return StoredPreReport.model_validate(data)


async def get_live_context(interview_id: str) -> LiveContext:
    """10. 면접 방 컨텍스트 조회 (지원자, 상세 유형, 면접 유형, 페르소나, 사전 질문 목록)."""
    data = await _request("GET", f"/interviews/{interview_id}/live-context")
    return LiveContext.model_validate(data)


async def verify_live_ticket(interview_id: str, ticket: str) -> TicketInfo:
    """11. 면접 방 티켓 검증. 화면이 WebSocket에 붙을 때 가져온 티켓이 진짜인지 확인합니다."""
    data = await _request("POST", f"/interviews/{interview_id}/ticket/verify", body={"ticket": ticket})
    return TicketInfo.model_validate(data)


async def save_utterance(interview_id: str, utterance: dict) -> None:
    """12. 발화 저장. 같은 seq 가 다시 가면 백엔드가 덮어씁니다. (화자 정정)"""
    await _request("POST", f"/interviews/{interview_id}/utterances", body=utterance)


async def save_follow_ups(interview_id: str, follow_ups: dict) -> None:
    """13. 추천 꼬리질문 저장."""
    await _request("POST", f"/interviews/{interview_id}/follow-ups", body=follow_ups)


async def get_report_context(interview_id: str) -> ReportContext:
    """14. 면접 기록 조회 (지원자, 상세 유형, 면접 유형, 실제로 물은 질문, 채택한 꼬리질문, 사람이 고친 화자)."""
    data = await _request("GET", f"/interviews/{interview_id}/report-context")
    return ReportContext.model_validate(data)


# ---------------------------------------------------------------------------
# 프롬프트 (15번, 신입·경력 공통)
# ---------------------------------------------------------------------------


async def get_prompts(task: str) -> list[StoredPrompt]:
    """15. 프롬프트 조회 (작업 이름). 그 작업에 등록된 프롬프트를 모두 돌려줍니다.

    등록된 프롬프트가 없으면 빈 목록입니다. (백엔드가 404 로 답해도 빈 목록으로 봅니다)
    목록에서 어느 것을 쓸지 고르는 일과, 없을 때 파일을 쓰는 일은 app/prompts.py 가 합니다.
    """
    try:
        data = await _request("GET", f"/prompts/{task}")
    except BackendNotFound:
        return []
    return [StoredPrompt.model_validate(item) for item in data or []]

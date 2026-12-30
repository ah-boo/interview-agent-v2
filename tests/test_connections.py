"""바깥과 맞닿는 부분: 백엔드 HTTP 호출, LLM 호출 순서, 접속 정보가 없을 때의 안내."""

import asyncio

import httpx
import pytest

from app import backend, llm
from app.config import settings
from app.domain import ApplicantDetailType, ApplicantType, InterviewType, make_key
from app.errors import BackendError, BackendNotFound, DomainError, GenerationError
from app.schemas import llm_output

KEY = make_key(ApplicantType.EXPERIENCED, ApplicantDetailType.CORP_CAREER, InterviewType.JOB)


def use_fake_http_server(monkeypatch, handler) -> None:
    """실제 네트워크 대신 handler 가 응답하게 만듭니다."""
    real_client = httpx.AsyncClient

    def make_client(**kwargs):
        return real_client(transport=httpx.MockTransport(handler), **kwargs)

    monkeypatch.setattr(httpx, "AsyncClient", make_client)
    monkeypatch.setattr(settings, "use_mock_backend", False)
    monkeypatch.setattr(settings, "backend_base_url", "http://backend")
    monkeypatch.setattr(settings, "backend_api_key", "k")


# ---------------------------------------------------------------------------
# 백엔드 HTTP 호출
# ---------------------------------------------------------------------------


async def test_백엔드_경로와_파라미터(monkeypatch):
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(f"{request.method} {request.url.path}?{request.url.query.decode()}")
        assert request.headers["X-API-Key"] == "k"
        path = request.url.path
        if path.startswith("/missing"):  # 없는 조합을 흉내 내는 경로
            return httpx.Response(404)
        if path.endswith("/applicants/A-1"):
            return httpx.Response(200, json={"applicant_id": "A-1", "job_id": "J-1", "처음 보는 필드": "보존"})
        if path.endswith("/question-type-rules"):
            return httpx.Response(200, json=[{"code": "B", "name": "나중", "priority": 2}, {"code": "A", "name": "먼저", "priority": 1}])
        if path.endswith("/generation-settings"):
            return httpx.Response(200, json={"max_questions": 4, "max_follow_ups": 1})
        if path.endswith("/personas"):
            return httpx.Response(200, json=[{"persona_id": "P-1", "name": "첫째"}, {"persona_id": "P-2", "name": "둘째"}])
        return httpx.Response(404)

    use_fake_http_server(monkeypatch, handler)

    applicant = await backend.get_applicant(ApplicantType.EXPERIENCED, "A-1")
    assert applicant.model_extra == {"처음 보는 필드": "보존"}  # 모르는 필드도 버리지 않음
    assert [rule.code for rule in await backend.get_question_type_rules(KEY)] == ["A", "B"]  # 우선순위순 정렬
    assert (await backend.get_generation_setting(KEY)).max_questions == 4
    assert [persona.persona_id for persona in await backend.get_personas()] == ["P-1", "P-2"]  # 받은 순서 그대로
    with pytest.raises(BackendNotFound):
        await backend.get_persona("P-404")
    # 질문 생성 유형은 404 여도 오류가 아니라 "그 면접 유형이 없다"(빈 목록)로 봅니다
    monkeypatch.setattr(settings, "backend_api_prefix", "/missing")
    assert await backend.get_question_type_rules(KEY) == []

    query = "applicantType=EXPERIENCED&detailType=CORP_CAREER&interviewType=JOB"
    assert seen == [
        "GET /internal/v1/applicants/A-1?applicantType=EXPERIENCED",
        f"GET /internal/v1/question-type-rules?{query}",
        f"GET /internal/v1/generation-settings?{query}",
        "GET /internal/v1/personas?",
        "GET /internal/v1/personas/P-404?",
        f"GET /missing/question-type-rules?{query}",
    ]


async def test_백엔드_장애는_BACKEND_UNAVAILABLE(monkeypatch):
    use_fake_http_server(monkeypatch, lambda request: httpx.Response(503))
    with pytest.raises(BackendError) as error:
        await backend.get_applicant(ApplicantType.EXPERIENCED, "A-1")
    assert error.value.code == "BACKEND_UNAVAILABLE" and error.value.status_code == 502


def test_잘못된_유형_조합은_거절한다():
    with pytest.raises(DomainError) as error:
        make_key(ApplicantType.NEW_GRAD, ApplicantDetailType.CORP_CAREER, InterviewType.JOB)  # 신입에게 없는 상세 유형
    assert error.value.code == "INVALID_TYPE_COMBINATION"


# ---------------------------------------------------------------------------
# LLM
# ---------------------------------------------------------------------------


async def test_실시간_호출이_끝난_뒤에_배치_호출이_시작된다(real_generate, monkeypatch):
    order: list[str] = []
    live_started = asyncio.Event()

    async def slow_call_model(output_schema, system, user):
        name = "batch" if "첫 질문 지수" in system else "live"  # 프롬프트 내용으로 어느 호출인지 구분
        order.append(f"start:{name}")
        if name == "live":
            live_started.set()
            await asyncio.sleep(0.15)
        order.append(f"end:{name}")
        return output_schema.model_construct()

    monkeypatch.setattr(llm, "call_model", slow_call_model)

    live_call = asyncio.create_task(
        real_generate("live_detect", llm_output.DetectOutput, live=True, utterance="질문", candidates=[])
    )
    await live_started.wait()
    batch_call = asyncio.create_task(
        real_generate("first_question_index", llm_output.FirstQuestionIndexOutput, live=False, questions=[])
    )
    await asyncio.gather(live_call, batch_call)

    assert order == ["start:live", "end:live", "start:batch", "end:batch"]


def test_LLM_접속정보가_없으면_어디를_채울지_알려준다(monkeypatch):
    monkeypatch.setattr(settings, "llm_base_url", "")
    monkeypatch.setattr(settings, "llm_model", "")
    with pytest.raises(GenerationError) as error:
        llm.create_model()
    assert error.value.code == "LLM_NOT_CONFIGURED" and "LLM_BASE_URL" in error.value.message


# ---------------------------------------------------------------------------
# 음성 인식
# ---------------------------------------------------------------------------


async def test_STT_접속정보가_없으면_어디를_채울지_알려준다(real_transcribe, monkeypatch):
    monkeypatch.setattr(settings, "stt_base_url", "")
    with pytest.raises(GenerationError) as error:
        await real_transcribe(b"\x00\x00")
    assert error.value.code == "STT_NOT_CONFIGURED" and "STT_BASE_URL" in error.value.message


async def test_Whisper_요청_형식(real_transcribe, monkeypatch):
    """OpenAI 호환 형식(주소, 인증 헤더, 모델·언어, WAV 파일)으로 보내는지 확인합니다."""
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["auth"] = request.headers["Authorization"]
        seen["body"] = request.content
        return httpx.Response(200, json={"text": " 안녕하세요 "})

    real_client = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: real_client(transport=httpx.MockTransport(handler), **kw))
    monkeypatch.setattr(settings, "stt_base_url", "http://whisper/v1/")
    monkeypatch.setattr(settings, "stt_api_key", "key")
    monkeypatch.setattr(settings, "stt_model", "whisper-large-v3")

    assert await real_transcribe(bytes(3200)) == "안녕하세요"
    assert seen["url"] == "http://whisper/v1/audio/transcriptions"
    assert seen["auth"] == "Bearer key"
    assert b"whisper-large-v3" in seen["body"] and b'name="language"' in seen["body"] and b"RIFF" in seen["body"]


def test_모든_LLM_출력_모양을_구조화_출력으로_쓸_수_있다(monkeypatch):
    """네트워크 호출 없이, langchain 이 각 출력 모델을 받아들이는지만 확인합니다."""
    monkeypatch.setattr(settings, "llm_base_url", "http://llm/v1")
    monkeypatch.setattr(settings, "llm_model", "gemma-4")
    model = llm.create_model()
    for name in (
        "KeyCareerOutput",
        "VerificationOutput",
        "QuestionsOutput",
        "QuestionDraft",
        "FollowUpRegenerateOutput",
        "FirstQuestionIndexOutput",
        "PersonaOutput",
        "RefineOutput",
        "DetectOutput",
        "FollowUpOutput",
        "DiarizeOutput",
        "ReportOutput",
    ):
        model.with_structured_output(getattr(llm_output, name), method="json_schema")

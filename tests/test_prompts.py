"""프롬프트를 DB(백엔드 API)에서 가져오는 동작. 재배포 없이 프롬프트를 바꾸기 위한 기능입니다."""

import pytest

from app import mock_backend, prompts
from app.config import settings
from app.domain import ApplicantDetailType, ApplicantType, InterviewType, make_key
from app.errors import BackendError
from tests import fakes

EXPERIENCED = "A-EXP-001"
REQUEST = {"applicant_id": EXPERIENCED, "detail_type": "CORP_CAREER", "interview_type": "JOB"}
KEY = make_key(ApplicantType.EXPERIENCED, ApplicantDetailType.CORP_CAREER, InterviewType.JOB)


def stored(system: str, applicant_type=None, detail_type=None, interview_type=None, user="{{ applicant | to_json }}"):
    """DB에 저장된 프롬프트 한 건 (백엔드 응답 모양)"""
    return {
        "applicant_type": applicant_type,
        "detail_type": detail_type,
        "interview_type": interview_type,
        "system": system,
        "user": user,
    }


@pytest.fixture(autouse=True)
def use_backend_prompts(monkeypatch):
    monkeypatch.setattr(settings, "prompt_source", "backend")
    monkeypatch.setattr(mock_backend, "PROMPTS", {})


def key_career_system_message() -> str:
    return next(system for task, system, _ in fakes.llm_prompts if task == "key_career")


def prompt_api_calls() -> int:
    return mock_backend.calls.count("GET /prompts/key_career")


# ---------------------------------------------------------------------------
# 어느 프롬프트를 쓰는가
# ---------------------------------------------------------------------------


def test_DB에_프롬프트가_있으면_파일_대신_그것을_쓴다(client):
    mock_backend.PROMPTS["key_career"] = [stored("DB에서 온 프롬프트")]
    assert client.post("/experienced/pre_report", json=REQUEST).status_code == 200
    assert key_career_system_message() == "DB에서 온 프롬프트"


def test_DB에_프롬프트가_없으면_파일을_쓴다(client):
    assert client.post("/experienced/pre_report", json=REQUEST).status_code == 200
    assert "경력 직무면접" in key_career_system_message()  # prompts/key_career/EXPERIENCED/JOB.md
    assert prompt_api_calls() == 1  # 조회는 했지만 등록된 것이 없었음


def test_가장_구체적으로_맞는_프롬프트를_고른다():
    candidates = [
        prompts.StoredPrompt.model_validate(item)
        for item in [
            stored("기본"),
            stored("경력 전체", "EXPERIENCED"),
            stored("경력 직무면접", "EXPERIENCED", None, "JOB"),
            stored("경력 기업경력 직무면접", "EXPERIENCED", "CORP_CAREER", "JOB"),
            stored("신입 전체", "NEW_GRAD"),
        ]
    ]
    assert prompts.pick_stored_prompt(candidates, KEY).system == "경력 기업경력 직무면접"  # 1순위
    assert prompts.pick_stored_prompt(candidates[:3], KEY).system == "경력 직무면접"  # 2순위
    assert prompts.pick_stored_prompt(candidates[:2], KEY).system == "경력 전체"  # 3순위
    assert prompts.pick_stored_prompt(candidates[:1], KEY).system == "기본"  # 4순위
    assert prompts.pick_stored_prompt(candidates[4:], KEY) is None  # 맞는 것이 없음 → 파일
    assert prompts.pick_stored_prompt(candidates, None).system == "기본"  # 유형 없는 작업은 기본만


def test_다른_조합의_DB_프롬프트는_쓰지_않는다(client):
    mock_backend.PROMPTS["key_career"] = [stored("신입용", "NEW_GRAD")]
    client.post("/experienced/pre_report", json=REQUEST)
    assert "경력 직무면접" in key_career_system_message()  # 신입용은 건너뛰고 파일 사용


# ---------------------------------------------------------------------------
# 문제가 생겨도 서비스는 계속된다
# ---------------------------------------------------------------------------


def test_페르소나_프롬프트도_면접유형별로_따로_등록할_수_있다(client):
    # 신입 직무면접 전용 페르소나 프롬프트만 DB에 등록 → 직무면접만 그것을 쓰고, 인성면접은 파일을 씁니다
    mock_backend.PROMPTS["persona_question"] = [
        stored("DB 직무면접 페르소나 기준", "NEW_GRAD", None, "JOB", user="{{ interview_type }} {{ persona.name }}")
    ]
    for interview_type in ("PERSONALITY", "JOB"):
        body = {"applicant_id": "A-NEW-001", "detail_type": "OPEN_RECRUIT", "interview_type": interview_type}
        response = client.post("/new_grad/pre_questions", json=body)
        assert response.status_code == 200, response.text

    persona_prompts = [(system, user) for task, system, user in fakes.llm_prompts if task == "persona_question"]
    from_db = [user for system, user in persona_prompts if system == "DB 직무면접 페르소나 기준"]
    from_file = [system for system, _ in persona_prompts if system != "DB 직무면접 페르소나 기준"]

    assert sorted(from_db) == ["JOB 기술 심층형", "JOB 컬처핏형"]  # 직무면접 × 페르소나 2개
    assert len(from_file) == 2 and all("인성면접 질문입니다" in system for system in from_file)


def test_DB_프롬프트가_없는_변수를_쓰면_파일로_대신한다(client):
    mock_backend.PROMPTS["key_career"] = [stored("{{ 없는_변수 }}")]
    assert client.post("/experienced/pre_report", json=REQUEST).status_code == 200
    assert "경력 직무면접" in key_career_system_message()


def test_DB_프롬프트의_문법이_틀리면_파일로_대신한다(client):
    mock_backend.PROMPTS["key_career"] = [stored("{% if %}")]
    assert client.post("/experienced/pre_report", json=REQUEST).status_code == 200
    assert "경력 직무면접" in key_career_system_message()


def test_프롬프트_조회가_실패하면_파일을_쓴다(client, monkeypatch):
    async def broken(task):
        raise BackendError("백엔드 장애", code="BACKEND_UNAVAILABLE")

    monkeypatch.setattr(prompts.backend, "get_prompts", broken)
    assert client.post("/experienced/pre_report", json=REQUEST).status_code == 200
    assert "경력 직무면접" in key_career_system_message()


async def test_프롬프트_조회가_실패하면_마지막으로_받은_것을_쓴다(monkeypatch):
    mock_backend.PROMPTS["key_career"] = [stored("처음 받은 프롬프트")]
    assert (await prompts.load_stored_prompts("key_career"))[0].system == "처음 받은 프롬프트"

    async def broken(task):
        raise BackendError("백엔드 장애", code="BACKEND_UNAVAILABLE")

    monkeypatch.setattr(prompts.backend, "get_prompts", broken)
    monkeypatch.setattr(settings, "prompt_cache_sec", 0)  # 기억해 둔 시간이 지났다고 가정
    assert (await prompts.load_stored_prompts("key_career"))[0].system == "처음 받은 프롬프트"


# ---------------------------------------------------------------------------
# 반영 시점
# ---------------------------------------------------------------------------


def test_고친_프롬프트는_재배포_없이_반영된다(client):
    mock_backend.PROMPTS["key_career"] = [stored("1판")]
    client.post("/experienced/pre_report", json=REQUEST)
    assert key_career_system_message() == "1판"

    # 관리자 화면에서 프롬프트를 고침
    mock_backend.PROMPTS["key_career"] = [stored("2판")]

    # 기억해 둔 시간(60초) 안에는 예전 것을 씁니다. 매번 백엔드를 부르지 않습니다.
    fakes.llm_prompts.clear()
    client.post("/experienced/pre_report", json=REQUEST)
    assert key_career_system_message() == "1판"
    assert prompt_api_calls() == 1

    # 백엔드가 저장 직후 /prompts/refresh 를 부르면 바로 반영됩니다.
    assert client.post("/prompts/refresh").json() == {"status": "ok"}
    fakes.llm_prompts.clear()
    client.post("/experienced/pre_report", json=REQUEST)
    assert key_career_system_message() == "2판"
    assert prompt_api_calls() == 2


def test_기억해_둔_시간이_지나면_저절로_반영된다(client, monkeypatch):
    mock_backend.PROMPTS["key_career"] = [stored("1판")]
    client.post("/experienced/pre_report", json=REQUEST)

    mock_backend.PROMPTS["key_career"] = [stored("2판")]
    monkeypatch.setattr(settings, "prompt_cache_sec", 0)  # 시간이 지났다고 가정
    fakes.llm_prompts.clear()
    client.post("/experienced/pre_report", json=REQUEST)
    assert key_career_system_message() == "2판"


def test_PROMPT_SOURCE가_file이면_백엔드를_부르지_않는다(client, monkeypatch):
    monkeypatch.setattr(settings, "prompt_source", "file")
    mock_backend.PROMPTS["key_career"] = [stored("DB에서 온 프롬프트")]
    client.post("/experienced/pre_report", json=REQUEST)
    assert "경력 직무면접" in key_career_system_message()
    assert prompt_api_calls() == 0

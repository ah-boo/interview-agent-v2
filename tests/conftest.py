"""모든 테스트가 함께 쓰는 준비 작업."""

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import llm, mock_backend, prompts, stt
from app.config import settings
from app.live import room
from app.main import app
from tests import fakes

PROJECT_ROOT = Path(__file__).resolve().parents[1]

# 가짜로 바꿔 끼우기 전의 진짜 함수. 진짜 함수 자체를 확인하는 테스트(tests/test_connections.py)가 씁니다.
REAL_GENERATE = llm.generate
REAL_TRANSCRIBE = stt.transcribe


@pytest.fixture(autouse=True)
def test_environment(monkeypatch, tmp_path):
    """테스트마다: Mock 백엔드 + 가짜 LLM·음성 인식으로 바꾸고, 기록과 상태를 비웁니다."""
    # 설정: 실제 서버를 부르지 않게 하고, 타이머는 짧게
    monkeypatch.setattr(settings, "use_mock_backend", True)
    monkeypatch.setattr(settings, "service_api_key", "")
    monkeypatch.setattr(settings, "prompt_dir", PROJECT_ROOT / "prompts")
    monkeypatch.setattr(settings, "prompt_source", "file")  # 기본은 파일 프롬프트. DB 프롬프트는 test_prompts.py 에서 확인
    monkeypatch.setattr(settings, "audio_dir", tmp_path / "audio")
    monkeypatch.setattr(settings, "followup_debounce_sec", 0.05)
    monkeypatch.setattr(settings, "followup_min_answer_chars", 5)

    # LLM과 음성 인식을 가짜로 바꿔 끼웁니다
    monkeypatch.setattr(llm, "generate", fakes.fake_generate)
    monkeypatch.setattr(stt, "transcribe", fakes.fake_transcribe)

    # 이전 테스트가 남긴 기록과 상태를 비웁니다
    fakes.reset()
    mock_backend.reset()
    room._rooms.clear()
    room._rooms_lock = None
    llm._batch_slots = None
    prompts.clear_cache()
    llm._model = None
    yield


@pytest.fixture
def client():
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture
def real_generate():
    return REAL_GENERATE


@pytest.fixture
def real_transcribe():
    return REAL_TRANSCRIBE

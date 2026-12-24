"""들여온 새 Agent 코드의 프롬프트 고르기: 프롬프트 표(백엔드 조회)가 먼저, 없거나 틀리면 파일(API 명세 18.3)."""

from __future__ import annotations

import pytest

from app.container import Container
from app.dsagent import mock_backend, prompts
from app.dsagent.domain import ApplicantType, make_key
from app.settings import Settings

KEY = make_key(ApplicantType.NEW_GRAD, "OPEN_RECRUIT", "PERSONALITY")
VARS = {"applicant": {"profile": {"major": "전자공학"}}, "jd": None}


@pytest.fixture(autouse=True)
def _clean():
    mock_backend.reset()
    prompts.clear_cache()
    yield
    mock_backend.PROMPTS.clear()
    prompts.clear_cache()


def _row(system: str, user: str = "{{ applicant | to_json }}", **kinds) -> dict:
    return {"applicant_type": None, "detail_type": None, "interview_type": None, "system": system, "user": user, **kinds}


async def _system(container: Container) -> str:
    return (await prompts.render("key_career", KEY, **VARS))[0]


async def test_table_prompt_is_used_and_the_most_specific_row_wins(container):
    mock_backend.PROMPTS["key_career"] = [
        _row("표: 모두"), _row("표: 신입 인성", applicant_type="NEW_GRAD", interview_type="PERSONALITY"),
        _row("표: 경력", applicant_type="EXPERIENCED")]
    system, user = await prompts.render("key_career", KEY, **VARS)
    assert system == "표: 신입 인성" and "전자공학" in user
    await prompts.render("key_career", KEY, **VARS)
    assert mock_backend.calls.count("GET /prompts/key_career") == 1  # 60초 동안은 다시 묻지 않는다


async def test_no_row_means_the_file_prompt(container):
    file_system = await _system(container)
    assert file_system and "표:" not in file_system
    mock_backend.PROMPTS["key_career"] = [_row("표: 경력", applicant_type="EXPERIENCED")]  # 이 지원자에 맞는 줄이 없다
    prompts.clear_cache()
    assert await _system(container) == file_system


@pytest.mark.parametrize("user", [
    "{{ nothing_like_this }}",  # 코드가 주지 않는 변수
    "{% for x in %}",  # 틀린 문법
    "{{ applicant.__class__.__mro__ }}",  # 객체 안쪽에 닿으려는 글
    "{{ applicant.update({'a': 1}) }}",  # 받은 값을 고치려는 글
])
async def test_broken_or_unsafe_table_prompt_falls_back_to_the_file(container, user):
    file_system = await _system(container)
    mock_backend.PROMPTS["key_career"] = [_row("표: 모두", user)]
    prompts.clear_cache()
    assert await _system(container) == file_system


async def test_file_only_setting_does_not_ask_the_backend(settings, providers):
    backend = settings.backend.model_copy(update={"prompt_source": "file"})
    Container(Settings(backend=backend, live=settings.live, audio=settings.audio), providers=providers)
    mock_backend.PROMPTS["key_career"] = [_row("표: 모두")]
    system = (await prompts.render("key_career", KEY, **VARS))[0]
    assert "표:" not in system and not [c for c in mock_backend.calls if "/prompts/" in c]

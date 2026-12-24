"""들여온 새 Agent 코드의 프롬프트 고르기: 프롬프트 표(백엔드 조회)가 먼저, 없거나 틀리면 파일(API 명세 18.3).

표의 글은 배포 없이 바뀐다: 그 글이 어떻게 틀려도 만들기가 멈추지 않고, 이 서버의 코드를 부르지 못해야 한다(app/dsagent/prompt_guard.py).
"""

from __future__ import annotations

import pytest

from app.container import Container
from app.dsagent import backend, mock_backend, prompt_guard, prompts
from app.dsagent.config import settings as config
from app.dsagent.domain import ApplicantType, make_key
from app.dsagent.errors import BackendError
from app.dsagent.schemas.backend_data import Applicant
from app.settings import Settings

KEY = make_key(ApplicantType.NEW_GRAD, "OPEN_RECRUIT", "PERSONALITY")
# 그래프가 넘기는 것처럼 객체째 준다: 틀에는 값만 가야 한다
VARS = {"applicant": Applicant(applicant_id="", profile={"major": "전자공학"}), "jd": None}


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
    return (await prompt_guard.render("key_career", KEY, VARS))[0]


async def test_table_prompt_is_used_and_the_most_specific_row_wins(container):
    mock_backend.PROMPTS["key_career"] = [
        _row("표: 모두"), _row("표: 신입 인성", applicant_type="NEW_GRAD", interview_type="PERSONALITY"),
        _row("표: 경력", applicant_type="EXPERIENCED")]
    system, user = await prompt_guard.render("key_career", KEY, VARS)
    assert system == "표: 신입 인성" and "전자공학" in user
    await prompt_guard.render("key_career", KEY, VARS)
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
    "{{ applicant.parse_raw('{}') }}",  # 객체의 기능을 부르려는 글(틀에는 값만 간다: 그런 기능이 없다)
    "{{ applicant.model_dump_json() }}",
    "{{ 1 / 0 }}",  # 틀의 오류가 아닌 오류
    "{% for i in range(1000000) %}x{% endfor %}",  # 너무 긴 되풀이
    "{% if jd %}자료{% endif %}",  # 채우니 빈 글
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
    system = (await prompt_guard.render("key_career", KEY, VARS))[0]
    assert "표:" not in system and not [c for c in mock_backend.calls if "/prompts/" in c]


def test_templates_get_values_only():
    out = prompt_guard.plain({"a": VARS["applicant"], "b": [KEY.applicant_type, {1: object}], "c": ("x", 1.5, None, True)})
    assert out["a"] == {"applicant_id": "", "job_id": None, "profile": {"major": "전자공학"}, "attachments": []}
    assert out["b"][0] == "NEW_GRAD" and isinstance(out["b"][1]["1"], str) and out["c"] == ["x", 1.5, None, True]


async def test_one_unreadable_row_is_skipped_not_the_whole_task(container):
    # 면접 종류에 이 서버가 모르는 값(경력의 우리 코드 TECH)이 든 줄: 그 줄만 건너뛰고 다른 줄은 쓴다
    mock_backend.PROMPTS["key_career"] = [_row("표: 틀린 줄", applicant_type="EXPERIENCED", interview_type="TECH"), _row("표: 모두")]
    assert await _system(container) == "표: 모두"


async def test_odd_answer_from_the_lookup_means_the_file_prompt(container):
    file_system = await _system(container)
    mock_backend.PROMPTS["key_career"] = {"items": []}  # 목록이 아닌 답
    prompts.clear_cache()
    assert await _system(container) == file_system


async def test_lookup_failure_uses_what_was_read_before_or_the_file(container, monkeypatch):
    async def down(method, path, **kwargs):
        raise BackendError("백엔드에 연결하지 못했습니다", code="BACKEND_UNAVAILABLE")

    file_system = await _system(container)  # 표가 비어 있다
    real = backend._request
    monkeypatch.setattr(config, "prompt_cache_sec", 0.0)  # 부를 때마다 다시 묻게
    monkeypatch.setattr(backend, "_request", down)
    prompts.clear_cache()
    assert await _system(container) == file_system  # 읽어 둔 것이 없다: 파일
    monkeypatch.setattr(backend, "_request", real)
    mock_backend.PROMPTS["key_career"] = [_row("표: 모두")]
    assert await _system(container) == "표: 모두"
    monkeypatch.setattr(backend, "_request", down)
    assert await _system(container) == "표: 모두"  # 조회가 안 되는 동안은 앞에 읽어 둔 글을 계속 쓴다

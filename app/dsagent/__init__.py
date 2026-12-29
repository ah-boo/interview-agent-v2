"""새 Agent(사내 dsinterview-agent)에서 들여온 코드. 무엇을 들여왔고 무엇을 바꿨는지는 이 폴더의 README.md.

이 폴더는 원본의 모양(모듈 전역 설정 · 함수 직접 호출)을 그대로 둔다. 이 레포의 다른 폴더 규칙(AGENTS.md 3장)의 예외다.
"""

from __future__ import annotations

from pathlib import Path

from app.blind.filter import BlindFilter
from app.providers.registry import ProviderSet
from app.settings import Settings

_PROMPT_DIR = Path(__file__).resolve().parents[2] / "prompts"


def connect(settings: Settings, providers: ProviderSet, blind: BlindFilter) -> None:
    """이 서버의 설정 · 모델 · 블라인드 필터를 들여온 코드에 잇는다(app/container.py 가 부른다).

    들여온 코드의 설정(config.py)은 따로 채우지 않는다: 백엔드 주소 · 키 · mock 여부를 이 서버의 값에 맞춘다.
    """
    from app.dsagent import blind_guard, llm, prompt_guard
    from app.dsagent.config import settings as config

    config.use_mock_backend = settings.backend.mode == "fake"
    config.backend_base_url = settings.backend.base_url
    config.backend_api_key = settings.security.internal_api_key
    config.prompt_dir = _PROMPT_DIR
    # 프롬프트 표의 글을 먼저 쓰고 없으면 파일을 쓴다(BACKEND_PROMPT_SOURCE). 표의 글은 배포 없이 바뀌므로 안전장치를 끼운다
    prompt_guard.install(settings.backend.prompt_source)
    blind_guard.install(blind)  # 지원자 자료는 들어오는 문에서 거른다. 호출부(llm.py)는 호출만 한다
    llm.connect(providers)

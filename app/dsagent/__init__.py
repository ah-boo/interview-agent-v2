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
    from app.dsagent import llm
    from app.dsagent.config import settings as config

    config.use_mock_backend = settings.backend.mode == "fake"
    config.backend_base_url = settings.backend.base_url
    config.backend_api_key = settings.security.internal_api_key
    config.prompt_dir = _PROMPT_DIR
    # 백엔드에 프롬프트 조회가 아직 없다: 없는 경로를 작업마다 묻지 않게 파일만 쓴다.
    # DB 프롬프트를 쓰게 되면 원본의 채우기(prompts.fill)를 샌드박스로 바꾼 뒤에 연다
    config.prompt_source = "file"
    llm.connect(providers, blind)

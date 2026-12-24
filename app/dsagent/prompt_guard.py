"""프롬프트 표(백엔드 조회)의 글을 안전하게 쓴다. 이 레포에서 더한 파일이다(원본의 prompts.py · backend.py 는 고치지 않는다).

표의 글은 배포 없이 바뀐다. 그래서 그 글이 어떻게 틀려도 이 서버와 만들기가 다치지 않게 네 가지를 지킨다.
    1. 틀에는 값만 넘긴다(plain). 객체째 넘기면 그 객체의 기능(pydantic 의 parse_raw 등)을 글이 부를 수 있다
    2. 값을 채우는 틀은 샌드박스다. 객체 안쪽(__class__ 등)에 닿거나 받은 값을 고치려 하면 오류다
    3. 표의 줄 하나가 틀려도(모르는 유형 값) 그 줄만 건너뛴다
    4. 표의 글을 쓰다 무슨 오류가 나든, 채운 글이 비어 있든 함께 배포된 파일의 프롬프트로 대신한다
"""

from __future__ import annotations

import dataclasses
import logging
from enum import Enum
from typing import Any

from jinja2 import StrictUndefined
from jinja2.sandbox import ImmutableSandboxedEnvironment
from pydantic import BaseModel, ValidationError

from app.dsagent import backend, prompts
from app.dsagent.config import settings as config
from app.dsagent.domain import GenerationKey
from app.dsagent.errors import BackendNotFound
from app.dsagent.schemas.backend_data import StoredPrompt

logger = logging.getLogger(__name__)


def install(source: str) -> None:
    """프롬프트를 어디서 읽을지 정하고(backend | file) 안전장치를 끼운다. Container 가 만들어질 때마다 불린다."""
    config.prompt_source = source
    sandbox = ImmutableSandboxedEnvironment(undefined=StrictUndefined, autoescape=False)
    sandbox.filters["to_json"] = prompts._jinja.filters["to_json"]
    prompts._jinja = sandbox
    backend.get_prompts = _get_prompts
    prompts.clear_cache()


def plain(value: Any) -> Any:
    """틀에 넘길 값: 글 · 수 · 참거짓 · 목록 · 사전만 남긴다. 그 밖의 것은 글로 바꾼다."""
    if isinstance(value, BaseModel):
        return value.model_dump(mode="json")
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        return plain(dataclasses.asdict(value))
    if isinstance(value, Enum):
        return value.value
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, dict):
        return {str(k): plain(v) for k, v in value.items()}
    if isinstance(value, (list, tuple, set, frozenset)):
        return [plain(v) for v in value]
    return str(value)


async def render(task: str, key: GenerationKey | None, variables: dict[str, Any]) -> tuple[str, str]:
    """프롬프트를 골라 값을 채운다. 표의 글을 먼저 쓰고, 쓸 수 없으면 파일의 프롬프트다."""
    data = {name: plain(value) for name, value in variables.items()}
    if config.prompt_source == "backend":
        try:
            system, user = await prompts.render(task, key, **data)
            if system and user:
                return system, user
            logger.error("프롬프트 표의 글을 채우니 비어 있어 파일 프롬프트를 씁니다 (작업=%s)", task)
        except Exception as error:  # noqa: BLE001 표의 글 · 조회 응답이 어떻게 틀려도 만들기는 멈추지 않는다
            logger.error("프롬프트 표의 글을 쓰지 못해 파일 프롬프트를 씁니다 (작업=%s): %s", task, type(error).__name__)
    system_part, user_part = prompts.read_prompt_file(task, key)
    return prompts.fill(system_part, data), prompts.fill(user_part, data)


async def _get_prompts(task: str) -> list[StoredPrompt]:
    """원본의 backend.get_prompts 대신 쓴다: 읽을 수 없는 줄(모르는 유형 값 등)은 그 줄만 건너뛴다."""
    try:
        data = await backend._request("GET", f"/prompts/{task}")
    except BackendNotFound:
        return []
    rows: list[StoredPrompt] = []
    for item in data if isinstance(data, list) else []:
        try:
            rows.append(StoredPrompt.model_validate(item))
        except ValidationError:
            logger.error("프롬프트 표의 줄 하나를 읽지 못해 건너뜁니다 (작업=%s)", task)
    return rows

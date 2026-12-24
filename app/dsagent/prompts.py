"""프롬프트를 골라서 내용을 채웁니다.

프롬프트는 두 군데에 있을 수 있습니다.

    ① DB (백엔드 API로 조회)   운영 중에 관리자 화면에서 고치는 프롬프트. 고치면 재배포 없이 반영됩니다.
    ② 파일 (prompts/ 폴더)     코드와 함께 배포되는 기본 프롬프트.

    쓰는 순서:  ①에 맞는 프롬프트가 있으면 그것을 쓰고, 없으면 ②를 씁니다.
               ①을 가져오다 실패하거나 ①의 내용에 오류가 있어도 ②를 씁니다. (서비스가 멈추지 않게)

    .env 의 PROMPT_SOURCE
        backend : 위 순서대로 (기본값)
        file    : ①을 건너뛰고 파일만 사용 (백엔드에 프롬프트 API가 아직 없을 때)

반영 시점
    DB에서 가져온 프롬프트는 PROMPT_CACHE_SEC(기본 60초) 동안 기억해 둡니다. (매 호출마다 백엔드를 부르지 않도록)
    그래서 관리자 화면에서 고치면 최대 60초 뒤에 반영됩니다.
    바로 반영하려면 백엔드가 저장 직후  POST /prompts/refresh  를 호출하면 됩니다. (app/routes/admin.py)

고르는 규칙 (DB와 파일이 같습니다)
    생성 기준 키(지원자 유형, 상세 유형, 면접 유형)에 가장 구체적으로 맞는 것을 고릅니다.

      1순위  지원자 유형 + 상세 유형 + 면접 유형이 모두 같은 것
      2순위  지원자 유형 + 면접 유형이 같은 것            (상세 유형은 비어 있음)
      3순위  지원자 유형만 같은 것                        (상세 유형, 면접 유형은 비어 있음)
      4순위  아무 유형도 지정하지 않은 기본 프롬프트

    파일에서는 이 순서가 폴더 위치입니다.
      1. prompts/<작업>/<지원자 유형>/<상세 유형>/<면접 유형>.md
      2. prompts/<작업>/<지원자 유형>/<면접 유형>.md
      3. prompts/<작업>/<지원자 유형>/default.md
      4. prompts/<작업>/default.md

프롬프트 문법
    - system 메시지(역할과 규칙)와 user 메시지(실제 데이터) 두 부분으로 이루어집니다.
      파일에서는 `===USER===` 줄 위쪽이 system, 아래쪽이 user 입니다. DB에서는 두 칸에 따로 저장합니다.
    - `{{ 변수 }}` 자리에 코드가 넘긴 값이 들어갑니다. (Jinja2 문법)
    - `{{ 변수 | to_json }}` 은 값을 JSON 글자로 바꿔 넣습니다.
    - 작업마다 쓸 수 있는 변수는 README 의 "프롬프트에서 쓸 수 있는 변수" 표에 있습니다.
"""

import json
import logging
import time
from pathlib import Path
from typing import Any

from jinja2 import Environment, StrictUndefined, TemplateError
from pydantic import BaseModel

from app.dsagent import backend
from app.dsagent.config import settings
from app.dsagent.domain import GenerationKey
from app.dsagent.errors import BackendError
from app.dsagent.schemas.backend_data import StoredPrompt

logger = logging.getLogger(__name__)

USER_DELIMITER = "===USER==="


# ---------------------------------------------------------------------------
# 그래프가 쓰는 함수 (app/llm.py 가 부릅니다)
# ---------------------------------------------------------------------------


async def render(task: str, key: GenerationKey | None = None, **variables: Any) -> tuple[str, str]:
    """프롬프트를 골라 변수를 채우고 (system 메시지, user 메시지)를 돌려줍니다."""

    # ① DB의 프롬프트를 먼저 시도합니다.
    if settings.prompt_source == "backend":
        stored = pick_stored_prompt(await load_stored_prompts(task), key)
        if stored is not None:
            try:
                return fill(stored.system, variables), fill(stored.user, variables)
            except TemplateError as error:
                # 관리자 화면에서 문법이 틀렸거나 없는 변수를 쓴 경우 → 파일 프롬프트로 대신합니다.
                logger.error("DB 프롬프트에 오류가 있어 파일 프롬프트를 씁니다 (작업=%s, 키=%s): %s", task, key, error)

    # ② 파일의 프롬프트를 씁니다.
    system_part, user_part = read_prompt_file(task, key)
    return fill(system_part, variables), fill(user_part, variables)


def clear_cache() -> None:
    """기억해 둔 DB 프롬프트를 지웁니다. 다음 호출 때 백엔드에서 다시 가져옵니다."""
    _cache.clear()


# ---------------------------------------------------------------------------
# ① DB의 프롬프트
# ---------------------------------------------------------------------------

# 작업 이름 → (가져온 시각, 그 작업의 프롬프트 목록)
_cache: dict[str, tuple[float, list[StoredPrompt]]] = {}


async def load_stored_prompts(task: str) -> list[StoredPrompt]:
    """한 작업의 DB 프롬프트 목록을 가져옵니다. 최근에 가져온 것이 있으면 그것을 씁니다."""
    cached = _cache.get(task)
    if cached is not None:
        fetched_at, prompts = cached
        if time.monotonic() - fetched_at < settings.prompt_cache_sec:
            return prompts

    try:
        prompts = await backend.get_prompts(task)
    except BackendError as error:
        # 백엔드 장애: 예전에 가져온 것이 있으면 그것을, 없으면 빈 목록(→ 파일 프롬프트)을 씁니다.
        logger.warning("프롬프트 조회 실패, 이전 값 또는 파일을 씁니다 (작업=%s): %s", task, error.message)
        return cached[1] if cached is not None else []

    _cache[task] = (time.monotonic(), prompts)
    return prompts


def pick_stored_prompt(prompts: list[StoredPrompt], key: GenerationKey | None) -> StoredPrompt | None:
    """목록에서 생성 기준 키에 가장 구체적으로 맞는 프롬프트를 고릅니다. 맞는 것이 없으면 None."""
    if key is None:
        wanted = [(None, None, None)]  # 생성 기준 키 없이 부르는 작업은 기본 프롬프트만 봅니다
    else:
        wanted = [
            (key.applicant_type, key.detail_type, key.interview_type),  # 1순위
            (key.applicant_type, None, key.interview_type),  # 2순위
            (key.applicant_type, None, None),  # 3순위
            (None, None, None),  # 4순위
        ]

    for applicant_type, detail_type, interview_type in wanted:
        for prompt in prompts:
            if (prompt.applicant_type, prompt.detail_type, prompt.interview_type) == (
                applicant_type,
                detail_type,
                interview_type,
            ):
                return prompt
    return None


# ---------------------------------------------------------------------------
# ② 파일의 프롬프트
# ---------------------------------------------------------------------------


def find_prompt_file(task: str, key: GenerationKey | None) -> Path:
    """작업과 생성 기준 키에 맞는 프롬프트 파일 경로를 찾습니다."""
    folder = Path(settings.prompt_dir) / task
    candidates: list[Path] = []
    if key is not None:
        applicant = key.applicant_type.value
        detail = key.detail_type.value
        interview = key.interview_type.value
        candidates.append(folder / applicant / detail / f"{interview}.md")  # 1순위
        candidates.append(folder / applicant / f"{interview}.md")  # 2순위
        candidates.append(folder / applicant / "default.md")  # 3순위
    candidates.append(folder / "default.md")  # 4순위

    for path in candidates:
        if path.is_file():
            return path
    raise FileNotFoundError(f"프롬프트 파일이 없습니다: 작업={task}, 키={key}")


def read_prompt_file(task: str, key: GenerationKey | None) -> tuple[str, str]:
    """프롬프트 파일을 읽어 (system 부분, user 부분)으로 나눕니다."""
    path = find_prompt_file(task, key)
    text = path.read_text(encoding="utf-8")
    if USER_DELIMITER not in text:
        raise ValueError(f"{path}: '{USER_DELIMITER}' 구분 줄이 없습니다")
    system_part, user_part = text.split(USER_DELIMITER, 1)
    return system_part, user_part


# ---------------------------------------------------------------------------
# 변수 채우기
# ---------------------------------------------------------------------------


def _to_json(value: Any) -> str:
    """프롬프트에 넣기 좋게 JSON 글자로 바꿉니다. (한글 그대로, 들여쓰기 2칸)"""

    def convert(obj: Any) -> Any:
        if isinstance(obj, BaseModel):
            return obj.model_dump(mode="json")
        return str(obj)

    return json.dumps(value, ensure_ascii=False, indent=2, default=convert)


# StrictUndefined: 프롬프트가 쓰는 변수를 코드가 안 넘기면 조용히 비우지 않고 오류를 냅니다.
_jinja = Environment(undefined=StrictUndefined, autoescape=False)
_jinja.filters["to_json"] = _to_json


def fill(template_text: str, variables: dict[str, Any]) -> str:
    """`{{ 변수 }}` 자리에 값을 채웁니다."""
    return _jinja.from_string(template_text).render(**variables).strip()

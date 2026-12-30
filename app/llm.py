"""LLM(Gemma 4) 호출.

이 프로젝트의 모든 LLM 호출은 이 파일의 generate() 하나로 지나갑니다.
그래프 코드에서는 이렇게만 씁니다.

    output = await llm.generate("key_career", KeyCareerOutput, key=key, applicant=applicant, jd=jd)
                                 └ 작업 이름     └ 답의 모양        └ 기준 키  └ 프롬프트에 넣을 값들

======================================================================
★ 직접 채울 곳
----------------------------------------------------------------------
1) 접속 정보는 코드가 아니라 `.env` 파일에 넣습니다. (설명: app/config.py)

       LLM_BASE_URL            LLM 서버 주소 (OpenAI 호환, 보통 /v1 로 끝남)
       LLM_API_KEY             API 키 (필요 없으면 EMPTY)
       LLM_MODEL               모델 이름 (서버에 등록된 이름 그대로)
       LLM_STRUCTURED_METHOD   JSON으로 답하게 하는 방식 (json_schema / function_calling / json_mode)

2) 서버가 추가 헤더나 옵션을 요구하면            →  아래 create_model() 의 ★ 부분
3) 서버가 OpenAI 호환 API가 아니면               →  아래 call_model() 의 ★ 부분을 통째로 교체

넣은 뒤 확인:  python -m app.check_connections
======================================================================
"""

import asyncio
import logging
from typing import Any, TypeVar

from pydantic import BaseModel

from app import prompts
from app.config import settings
from app.domain import GenerationKey
from app.errors import GenerationError

logger = logging.getLogger(__name__)

T = TypeVar("T", bound=BaseModel)


# ---------------------------------------------------------------------------
# ★ 1. 모델 연결 만들기
# ---------------------------------------------------------------------------

_model = None  # 한 번 만든 연결을 계속 씁니다


def create_model():
    """LLM 서버에 연결하는 객체를 만듭니다. (langchain 의 ChatOpenAI = OpenAI 호환 서버용)"""
    from langchain_openai import ChatOpenAI

    if not settings.llm_base_url or not settings.llm_model:
        raise GenerationError(
            "LLM 접속 정보가 없습니다. .env 파일의 LLM_BASE_URL 과 LLM_MODEL 을 채워 주세요.",
            code="LLM_NOT_CONFIGURED",
        )

    return ChatOpenAI(
        base_url=settings.llm_base_url,  # ★ .env 의 LLM_BASE_URL
        api_key=settings.llm_api_key,  # ★ .env 의 LLM_API_KEY
        model=settings.llm_model,  # ★ .env 의 LLM_MODEL
        temperature=settings.llm_temperature,
        timeout=settings.llm_timeout_sec,
        max_retries=0,  # 재시도는 아래 call_model() 에서 직접 합니다
        # ------------------------------------------------------------------
        # ★ 서버가 요구하는 추가 설정이 있으면 아래 줄의 주석(#)을 풀고 값을 넣으세요.
        # ------------------------------------------------------------------
        # default_headers={"X-Custom-Header": "값"},  # 사내 게이트웨이가 요구하는 헤더
        # max_tokens=4096,                             # 답변 최대 길이(토큰). 답이 중간에 잘리면 늘립니다
        # extra_body={"옵션 이름": "값"},               # 서빙 엔진 전용 옵션 (vLLM 등)
    )


def get_model():
    global _model
    if _model is None:
        _model = create_model()
    return _model


# ---------------------------------------------------------------------------
# ★ 2. 모델 한 번 호출하기
# ---------------------------------------------------------------------------


async def call_model(output_schema: type[T], system: str, user: str) -> T:
    """system·user 메시지를 보내고, 답을 output_schema 모양의 객체로 받습니다.

    ★ 서버가 OpenAI 호환이 아니라면 이 함수 안을 사내 호출 방식으로 바꾸면 됩니다.
      지켜야 할 약속은 하나입니다:  output_schema 의 객체를 돌려줄 것.
      (JSON 글자를 받았다면  output_schema.model_validate_json(글자)  로 바꿀 수 있습니다.)
    """
    # with_structured_output: 모델이 output_schema 의 JSON 형식으로만 답하게 만듭니다.
    structured_model = get_model().with_structured_output(output_schema, method=settings.llm_structured_method)
    messages = [("system", system), ("human", user)]

    last_error: Exception | None = None
    for attempt in range(1, settings.llm_max_retries + 2):  # 처음 1번 + 재시도 횟수
        try:
            answer = await structured_model.ainvoke(messages)
            # 설정에 따라 dict 로 올 수도 있어서 한 번 더 모양을 맞춥니다.
            return answer if isinstance(answer, output_schema) else output_schema.model_validate(answer)
        except Exception as error:  # 형식 오류, 연결 실패, 시간 초과 모두 다시 시도합니다
            last_error = error
            logger.warning("LLM 호출 실패 (%s번째 시도): %s", attempt, error)

    raise GenerationError(f"LLM 호출이 계속 실패했습니다: {last_error}") from last_error


# ---------------------------------------------------------------------------
# 3. 프롬프트를 만들어 호출하기 (그래프가 쓰는 함수)
# ---------------------------------------------------------------------------
#
# Gemma 4 하나를 "면접 중 실시간 작업"과 "면접 전·후 작업"이 나눠 씁니다.
# 면접 중 꼬리질문 추천이 늦어지면 안 되므로 실시간 호출을 먼저 처리합니다.
#
#   live=True  (면접 중)    : 기다리지 않고 바로 호출
#   live=False (면접 전·후) : 동시에 N개까지만 호출하고, 실시간 호출이 진행 중이면 잠시 양보

_live_calls_running = 0  # 지금 진행 중인 실시간 호출 수
_batch_slots: asyncio.Semaphore | None = None  # 면접 전·후 호출의 동시 실행 자리


async def generate(
    task: str,
    output_schema: type[T],
    *,
    key: GenerationKey | None = None,
    live: bool = False,
    **variables: Any,
) -> T:
    """프롬프트를 골라 값을 채운 뒤 LLM을 한 번 호출합니다.

    task          : 작업 이름 = 프롬프트 이름 = prompts/ 아래 폴더 이름 (예: "key_career")
    output_schema : LLM 답의 모양 (app/schemas/llm_output.py)
    key           : 생성 기준 키. 이 값으로 프롬프트를 고릅니다
    live          : 면접 중 실시간 호출이면 True
    variables     : 프롬프트의 {{ 변수 }} 자리에 들어갈 값들
    """
    global _live_calls_running, _batch_slots

    # 프롬프트를 고릅니다: DB(백엔드 API)에 있으면 그것을, 없으면 prompts/ 폴더의 파일을 씁니다.
    system, user = await prompts.render(task, key, **variables)

    # (1) 면접 중: 바로 호출
    if live:
        _live_calls_running += 1
        try:
            return await call_model(output_schema, system, user)
        finally:
            _live_calls_running -= 1

    # (2) 면접 전·후: 자리가 날 때까지 기다린 뒤, 실시간 호출이 있으면 양보하고 호출
    if _batch_slots is None:
        _batch_slots = asyncio.Semaphore(settings.batch_llm_concurrency)
    async with _batch_slots:
        await _yield_to_live_calls()
        return await call_model(output_schema, system, user)


async def _yield_to_live_calls() -> None:
    """실시간 호출이 끝나기를 기다립니다. 무한정 밀리지 않도록 최대 시간을 둡니다."""
    waited = 0.0
    while _live_calls_running > 0 and waited < settings.batch_yield_max_sec:
        await asyncio.sleep(0.1)
        waited += 0.1

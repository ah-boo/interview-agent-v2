"""LLM 호출. 들여온 코드의 모든 LLM 호출은 이 파일의 generate() 하나로 지나간다.

새 Agent 의 `app/llm.py` 를 이 레포에 맞게 다시 쓴 파일이다(원본도 "직접 채울 곳"으로 둔 파일).
원본처럼 프롬프트를 골라 값을 채우고 모델을 한 번 부르는 일만 한다. 규칙 · 제약 · 자료 거르기는 여기 두지 않는다(2026-12-29 사용자 결정).

원본과 같은 것: generate() 의 이름과 인자, 프롬프트 고르기(prompts.render. prompt_guard.render 가 값만 넘겨 부른다), 돌려주는 값(output_schema 객체).
우리가 바꾼 것:
  - 모델은 우리 provider 로 부른다. 동시 실행 제한 · 제한 시간 · 다시 시도 · 차단기 · 대체 모델이 거기 있다
    (app/providers/base.py). live=True 는 llm.fast, 그 밖은 llm.quality 다.
  - JSON 형식은 모델 기능(json_schema)에 기대지 않는다. 지시문 끝에 스키마를 붙이고 받은 글을 검증한다
    (app/graphs/structured.py).
  - 오류 메시지와 로그에 모델의 답이나 지원자 내용을 싣지 않는다(메시지는 백엔드에 실패 사유로 저장된다).
  - provider 가 fake 면 fake_answers.py 의 정해진 답을 쓴다. 이때도 프롬프트는 실제로 채워 변수 누락을 잡는다.
"""

from __future__ import annotations

import json
import logging
from typing import Any, TypeVar

from langchain_core.messages import HumanMessage, SystemMessage
from pydantic import BaseModel

from app.dsagent import fake_answers, prompt_guard
from app.dsagent.domain import GenerationKey
from app.dsagent.errors import GenerationError
from app.graphs.structured import StructuredOutputError, call_structured
from app.prompts.common import JSON_ONLY
from app.providers.base import ProviderError
from app.providers.fake_llm import FakeLLMProvider
from app.providers.registry import ProviderSet

logger = logging.getLogger(__name__)

T = TypeVar("T", bound=BaseModel)

# Container 가 만들어질 때 connect() 로 넣는다(app/dsagent/__init__.py)
_providers: ProviderSet | None = None


def connect(providers: ProviderSet) -> None:
    global _providers
    _providers = providers


async def generate(
    task: str,
    output_schema: type[T],
    *,
    key: GenerationKey | None = None,
    live: bool = False,
    **variables: Any,
) -> T:
    """프롬프트를 골라 값을 채운 뒤 LLM을 한 번 호출한다.

    task          : 작업 이름 = 프롬프트 이름 = prompts/ 아래 폴더 이름 (예: "key_career")
    output_schema : LLM 답의 모양 (app/dsagent/schemas/llm_output.py)
    key           : 생성 기준 키. 이 값으로 프롬프트를 고른다
    live          : 면접 중 실시간 호출이면 True
    variables     : 프롬프트의 {{ 변수 }} 자리에 들어갈 값들
    """
    if _providers is None:
        raise GenerationError("LLM 이 연결되지 않았습니다.", code="LLM_NOT_CONFIGURED")

    system, user = await prompt_guard.render(task, key, variables)  # 틀에는 값만 넘긴다(객체는 넘기지 않는다)
    provider = _providers.llm("fast" if live else "quality")
    if isinstance(provider, FakeLLMProvider):
        output = fake_answers.ANSWER_MAKERS[task]({**variables, "key": key})  # 가짜 답이 신입 · 경력을 가르게 key 도 준다
    else:
        schema = json.dumps(output_schema.model_json_schema(), ensure_ascii=False)
        # 답의 모양만 붙인다: 모델의 json_schema 기능에 기대지 않으므로 호출에 꼭 필요하다
        shape = f"{JSON_ONLY} 아래 JSON 스키마에 맞춘다.\n{schema}"
        messages = [SystemMessage(content=f"{system}\n\n{shape}"), HumanMessage(content=user)]
        try:
            output = await call_structured(provider, messages, output_schema)
        except (StructuredOutputError, ProviderError) as error:
            logger.warning("LLM 호출 실패 (작업=%s): %s", task, type(error).__name__)
            raise GenerationError(f"AI 호출에 실패했습니다({type(error).__name__}).") from None
    return output_schema.model_validate(output.model_dump())

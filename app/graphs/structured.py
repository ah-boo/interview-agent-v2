"""구조화 출력: LLM 글에서 JSON을 꺼내 pydantic으로 검증하고, 실패하면 한 번 다시 시킨다.

사내 LLM이 tool calling·JSON mode를 지원하는지 모르므로 프롬프트 + 검증 방식만 쓴다(모델에 기대지 않는다).
"""

from __future__ import annotations

import json
import logging
import re
from typing import TypeVar

from langchain_core.messages import AIMessage, BaseMessage, HumanMessage
from pydantic import BaseModel, ValidationError

from app.providers.base import LLMProvider

log = logging.getLogger(__name__)
M = TypeVar("M", bound=BaseModel)


class StructuredOutputError(Exception):
    """재시도 뒤에도 형식이 맞지 않을 때."""


# JSON 의 시작으로 보이는 곳: {"… 또는 [{…. 설명 글의 괄호([참고], {이름})와 가른다
_JSON_START = re.compile(r'\{\s*"|\[\s*\{')


def _block_end(text: str, start: int) -> int:
    """start 의 괄호가 닫히는 곳의 다음 자리. 닫히지 않으면(잘렸으면) 글의 끝."""
    depth = 0
    for i in range(start, len(text)):
        if text[i] in "{[":
            depth += 1
        elif text[i] in "}]":
            depth -= 1
            if depth == 0:
                return i + 1
    return len(text)


def extract_json(text: str) -> object:
    """글에서 첫 JSON 객체(또는 배열)를 꺼낸다. 코드 블록 표시나 앞뒤 설명이 붙어 있어도 된다.

    JSON 이 깨졌거나 중간에 잘렸으면 ValueError 다. 안쪽의 온전한 조각을 대신 돌려주지 않는다
    (칸이 모두 기본값인 스키마는 그 조각도 통과시켜, 빈 결과가 정상으로 저장된다).
    """
    decoder = json.JSONDecoder(strict=False)  # 글 안의 줄바꿈을 그대로 적은 것은 받는다
    broken: Exception | None = None
    skip_to = 0
    for i, ch in enumerate(text):
        if i >= skip_to and ch in "{[":
            try:
                value, _ = decoder.raw_decode(text[i:])
                return value
            except json.JSONDecodeError as exc:
                if _JSON_START.match(text, i):
                    broken = exc
                    skip_to = _block_end(text, i)  # 형식 예시({"questions": [...]}) 뒤에 진짜 답이 올 수 있다
    raise ValueError(f"JSON이 깨졌거나 중간에 잘렸다: {broken}" if broken else "JSON을 찾지 못했다.")


def _safe(exc: Exception) -> str:
    """로그 · 오류 글에 남길 설명. 검증 오류의 글에는 모델이 쓴 값이 들어 있어(지원자 내용이 섞일 수 있다) 어느 칸이 어떤 오류인지만 남긴다."""
    if isinstance(exc, ValidationError):
        return "; ".join(f"{'.'.join(str(p) for p in e['loc'])}: {e['type']}" for e in exc.errors()[:10])
    return str(exc)[:200]  # extract_json 의 글: 자리(줄 · 칸)만 있고 내용은 없다


async def call_structured(llm: LLMProvider, messages: list[BaseMessage], schema: type[M], *,
                          retries: int = 1, timeout_s: float | None = None) -> M:
    convo = list(messages)
    last_error: Exception | None = None
    for attempt in range(retries + 1):
        text = await llm.complete(convo, timeout_s=timeout_s)
        try:
            return schema.model_validate(extract_json(text))
        except (ValidationError, ValueError) as exc:
            last_error = exc
            log.warning("구조화 출력 검증 실패 (%s, %d번째): %s", schema.__name__, attempt + 1, _safe(exc))
            convo = list(messages) + [
                AIMessage(content=text),
                HumanMessage(content=f"앞의 출력은 형식에 맞지 않았다({str(exc)[:300]}). 지정한 형식의 JSON 하나만 다시 써라."),
            ]
    raise StructuredOutputError(f"{schema.__name__} 형식 검증 실패: {_safe(last_error)}")

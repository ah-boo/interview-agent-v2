"""대신 쓸 모델(fallback)로 넘어가는 LLM provider.

원래 모델이 재시도를 다 쓰고도 실패했거나 차단기가 열려 쉬는 중이면, 같은 요청을 대신 쓸 모델로 한 번 보낸다.
원래 모델의 차단기는 그대로 돈다: 쉬는 동안에는 원래 모델을 두드리지 않고 바로 대신 쓸 모델로 가고,
쉬는 시간이 끝나면 시험 호출이 원래 모델로 나가 성공하면 원래 모델로 돌아온다.

넘어가지 않는 경우: 동시 실행 자리를 얻지 못했을 때(ProviderBusy. 모델이 죽은 것이 아니라 밀린 것이다),
모델은 답했는데 형식이 틀렸을 때(그래프가 같은 모델로 다시 묻는다).

설정은 역할 안의 `fallback` 이다(config/providers.yaml, docs/providers.md). 키는 환경변수 이름(api_key_env)으로만 준다.
"""

from __future__ import annotations

import logging

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import BaseMessage

from app.providers.base import LLMProvider, ProviderBusy, ProviderError

log = logging.getLogger(__name__)


class FailoverLLMProvider(LLMProvider):
    """primary 가 실패하면 fallback 으로 넘어간다. 밖에서는 LLMProvider 하나로 보인다."""

    def __init__(self, primary: LLMProvider, fallback: LLMProvider) -> None:
        super().__init__(primary.config)
        self.primary = primary
        self.fallback = fallback
        self.switched = 0  # 대신 쓸 모델로 넘어간 횟수
        self.last_used = "primary"  # 마지막 답을 준 쪽: primary | fallback

    @property
    def using_fallback(self) -> bool:
        """지금 원래 모델이 쉬는 중이라 대신 쓸 모델로 가고 있는가."""
        return self.primary.health == "DOWN"

    @property
    def model(self) -> str:
        """응답의 model 칸에 들어가는 값: 마지막 답을 준 모델."""
        return self.fallback.model if self.last_used == "fallback" else self.primary.model

    @property
    def health(self) -> str:
        """원래 모델이 죽어도 대신 쓸 모델이 살아 있으면 DEGRADED(느려지거나 품질이 달라질 수 있다)."""
        if self.primary.health == "OK":
            return "OK"
        return "DOWN" if self.fallback.health == "DOWN" else "DEGRADED"

    # 상태 기록은 두 모델의 합으로 보인다(방 상태 · 통계가 읽는다)
    calls = property(lambda self: self.primary.calls + self.fallback.calls, lambda self, v: None)
    failures = property(lambda self: self.primary.failures + self.fallback.failures, lambda self, v: None)
    skipped = property(lambda self: self.primary.skipped, lambda self, v: None)
    waiting = property(lambda self: self.primary.waiting + self.fallback.waiting, lambda self, v: None)
    last_latency_s = property(
        lambda self: (self.fallback if self.last_used == "fallback" else self.primary).last_latency_s, lambda self, v: None)

    def chat_model(self) -> BaseChatModel:
        return self.primary.chat_model()

    async def complete(self, messages: list[BaseMessage], *, timeout_s: float | None = None,
                       max_retries: int | None = None) -> str:
        try:
            out = await self.primary.complete(messages, timeout_s=timeout_s, max_retries=max_retries)
            self.last_used = "primary"
            return out
        except ProviderBusy:
            raise
        except ProviderError as exc:
            self.switched += 1
            log.warning("provider %s: 원래 모델(%s) 실패, 대신 쓸 모델(%s)로 보낸다: %s",
                        self.config.role, self.primary.model, self.fallback.model, exc)
        out = await self.fallback.complete(messages, timeout_s=timeout_s, max_retries=max_retries)
        self.last_used = "fallback"
        return out

"""대신 쓸 모델(fallback)로 넘어가는 LLM provider.

넘어가는 때는 둘이다.

1. 실패: 원래 모델이 재시도를 다 쓰고도 실패했거나 차단기가 열려 쉬는 중이면, 같은 요청을 대신 쓸 모델로 한 번 보낸다.
   원래 모델의 차단기는 그대로 돈다: 쉬는 동안에는 원래 모델을 두드리지 않고 바로 대신 쓸 모델로 가고,
   쉬는 시간이 끝나면 시험 호출이 원래 모델로 나가 성공하면 원래 모델로 돌아온다.
2. 느림(2026-11-29 사용자 지시. 면접 중의 꼬리 질문 · 다듬기 · 화자 판정은 늦게 오면 쓸모가 없다):
   원래 모델이 답은 하는데 느린 것이 `slow_count` 번 이어지면 `slow_hold_s` 동안 대신 쓸 모델로 보낸다.
   그 시간이 지나면 다음 호출 하나가 원래 모델로 나가고, 그것도 느리면 다시 넘어간다. 빠르면 원래 모델로 돌아온다.
   "느리다"의 기준은 호출마다 다르다: 그 호출의 제한 시간 × `slow_ratio`(적어도 `slow_min_s`).
   제한 시간이 호출 종류마다 다르기 때문이다(꼬리 질문 12초, 다듬기 4초, 화자 판정 3초 → 기준 6초 · 2초 · 2초).

넘어가지 않는 경우: 동시 실행 자리를 얻지 못했을 때(ProviderBusy. 모델이 죽은 것이 아니라 밀린 것이다),
모델은 답했는데 형식이 틀렸을 때(그래프가 같은 모델로 다시 묻는다).

설정은 역할 안의 `fallback`(대신 쓸 모델)과 `failover`(느림 기준)다(config/providers.yaml, docs/providers.md).
키는 환경변수 이름(api_key_env)으로만 준다.
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import BaseMessage

from app.providers.base import GATE_WAIT_S, LLMProvider, ProviderBusy, ProviderError

log = logging.getLogger(__name__)


@dataclass
class SlowRule:
    """느림으로 넘어가는 기준. ratio 가 0 이하면 느림으로는 넘어가지 않는다(실패로만 넘어간다)."""

    ratio: float = 0.5  # 그 호출의 제한 시간의 이 비율보다 오래 걸리면 느린 것이다
    min_s: float = 2.0  # 기준의 아래쪽 한계(초). 제한 시간이 짧은 호출이 조금만 늦어도 넘어가지 않게
    count: int = 3  # 느린 호출이 이만큼 이어지면 넘어간다
    hold_s: float = 60.0  # 넘어간 뒤 이만큼 대신 쓸 모델로 보낸다

    @classmethod
    def of(cls, section: dict | None) -> "SlowRule":
        s = section or {}
        unknown = set(s) - {"slow_ratio", "slow_min_s", "slow_count", "slow_hold_s"}
        if unknown:
            raise ValueError(f"providers.yaml failover 에 모르는 키: {sorted(unknown)}")
        return cls(ratio=float(s.get("slow_ratio", 0.5)), min_s=float(s.get("slow_min_s", 2.0)),
                   count=max(1, int(s.get("slow_count", 3))), hold_s=float(s.get("slow_hold_s", 60.0)))


class FailoverLLMProvider(LLMProvider):
    """primary 가 실패하거나 느리면 fallback 으로 넘어간다. 밖에서는 LLMProvider 하나로 보인다."""

    def __init__(self, primary: LLMProvider, fallback: LLMProvider, slow: SlowRule | None = None) -> None:
        super().__init__(primary.config)
        self.primary = primary
        self.fallback = fallback
        self.slow = slow or SlowRule()
        self.switched = 0  # 실패해서 대신 쓸 모델로 넘어간 횟수
        self.slow_switched = 0  # 느려서 대신 쓸 모델로 넘어간(쉬기 시작한) 횟수
        self.last_used = "primary"  # 마지막 답을 준 쪽: primary | fallback
        self._slow_streak = 0  # 이어진 느린 호출 수
        self._slow_until = 0.0  # 이때(monotonic)까지 대신 쓸 모델로 보낸다. 0 이면 아니다

    @property
    def slow_hold(self) -> bool:
        """지금 원래 모델이 느려서 대신 쓸 모델로 보내는 중인가."""
        return bool(self._slow_until) and time.monotonic() < self._slow_until

    @property
    def using_fallback(self) -> bool:
        """지금 대신 쓸 모델로 가고 있는가(원래 모델이 쉬는 중이거나 느려서 넘어간 중)."""
        return self.primary.health == "DOWN" or self.slow_hold

    @property
    def model(self) -> str:
        """응답의 model 칸에 들어가는 값: 마지막 답을 준 모델."""
        return self.fallback.model if self.last_used == "fallback" else self.primary.model

    @property
    def health(self) -> str:
        """원래 모델이 죽거나 느려도 대신 쓸 모델이 살아 있으면 DEGRADED(품질이 달라질 수 있다)."""
        if self.primary.health == "OK" and not self.slow_hold:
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

    def _slow_limit(self, timeout_s: float | None) -> float:
        """이 호출이 이보다 오래 걸리면 느린 것이다(초). 0 이면 느림을 보지 않는다."""
        if self.slow.ratio <= 0:
            return 0.0
        timeout = timeout_s if timeout_s is not None else self.primary.config.timeout_s
        return max(self.slow.min_s, timeout * self.slow.ratio)

    def _record(self, elapsed: float, limit: float) -> None:
        """원래 모델의 호출 하나가 끝났다(성공이든 실패든). 느린 것이 이어지면 대신 쓸 모델로 보내기 시작한다."""
        if not limit:
            return
        if elapsed <= limit:
            self._slow_streak = 0
            if self._slow_until:
                log.warning("provider %s: 원래 모델(%s)이 다시 빨라졌다. 원래 모델로 돌아온다", self.config.role, self.primary.model)
            self._slow_until = 0.0
            return
        self._slow_streak += 1
        # 한 번 넘어갔다가 돌아와 본 호출이 또 느리면 바로 다시 넘어간다
        if self._slow_streak >= self.slow.count or self._slow_until:
            self._slow_until = time.monotonic() + self.slow.hold_s
            self.slow_switched += 1
            log.warning("provider %s: 원래 모델(%s)이 느리다(%.1f초 > %.1f초, %d번째). %.0f초 동안 대신 쓸 모델(%s)로 보낸다",
                        self.config.role, self.primary.model, elapsed, limit, self._slow_streak, self.slow.hold_s,
                        self.fallback.model)

    async def complete(self, messages: list[BaseMessage], *, timeout_s: float | None = None,
                       max_retries: int | None = None) -> str:
        if self.slow_hold:
            # 느려서 넘어간 동안: 대신 쓸 모델로 바로 보낸다. 그쪽도 실패하면 원래 모델로 한 번 보낸다
            try:
                out = await self.fallback.complete(messages, timeout_s=timeout_s, max_retries=max_retries)
                self.last_used = "fallback"
                return out
            except ProviderBusy:
                raise
            except ProviderError as exc:
                log.warning("provider %s: 대신 쓸 모델(%s)도 실패, 원래 모델로 보낸다: %s", self.config.role, self.fallback.model, exc)
            out = await self.primary.complete(messages, timeout_s=timeout_s, max_retries=max_retries)
            self.last_used = "primary"
            return out

        limit = self._slow_limit(timeout_s)
        GATE_WAIT_S.set(0.0)
        started = time.monotonic()
        try:
            out = await self.primary.complete(messages, timeout_s=timeout_s, max_retries=max_retries)
            self._record(time.monotonic() - started - GATE_WAIT_S.get(), limit)
            self.last_used = "primary"
            return out
        except ProviderBusy:
            raise
        except ProviderError as exc:
            self._record(time.monotonic() - started - GATE_WAIT_S.get(), limit)
            self.switched += 1
            log.warning("provider %s: 원래 모델(%s) 실패, 대신 쓸 모델(%s)로 보낸다: %s",
                        self.config.role, self.primary.model, self.fallback.model, exc)
        out = await self.fallback.complete(messages, timeout_s=timeout_s, max_retries=max_retries)
        self.last_used = "fallback"
        return out

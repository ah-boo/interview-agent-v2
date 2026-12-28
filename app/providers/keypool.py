"""키 여러 개로 나눠 부르는 LLM provider.

사내 LLM 은 키마다 호출 제한이 있다(2026-11-29 사용자 확인). 키를 둘 적으면 키마다 provider 를 하나씩 만들어
덜 바쁜 쪽으로 보낸다. 키마다 동시 호출 수(max_concurrency) · 재시도 · 차단기가 따로 돈다.
그래서 동시에 나가는 호출은 많아야 "키의 수 × max_concurrency" 다(키마다 하나씩만 부르려면 max_concurrency 를 1 로 둔다).

설정: 역할의 options 에 `api_key_envs`(키가 든 환경변수 이름들. 목록이나 쉼표로 이은 글)를 적는다. 하나만 적거나 적지 않으면
지금까지처럼 키 하나(`api_key_env`)로 돈다. 키 값은 환경변수(.env)에만 둔다. 설명은 docs/providers.md.
"""

from __future__ import annotations

import logging
import time

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import BaseMessage

from app.providers.base import LLMProvider

log = logging.getLogger(__name__)


def key_env_names(options: dict) -> list[str]:
    """options.api_key_envs 를 이름 목록으로. 없으면 빈 목록."""
    raw = options.get("api_key_envs")
    if not raw:
        return []
    items = raw if isinstance(raw, (list, tuple)) else str(raw).split(",")
    return list(dict.fromkeys(str(x).strip() for x in items if str(x).strip()))


class KeyPoolLLMProvider(LLMProvider):
    """키마다 하나씩 만든 provider 들에 호출을 나눈다. 밖에서는 LLMProvider 하나로 보인다."""

    def __init__(self, members: list[LLMProvider]) -> None:
        if not members:
            raise ValueError("키가 하나도 없다.")
        super().__init__(members[0].config)
        self.members = members
        self._inflight = [0] * len(members)
        self._turn = 0

    @property
    def health(self) -> str:
        states = [m.health for m in self.members]
        if all(s == "OK" for s in states):
            return "OK"
        return "DOWN" if all(s == "DOWN" for s in states) else "DEGRADED"

    calls = property(lambda self: sum(m.calls for m in self.members), lambda self, v: None)
    failures = property(lambda self: sum(m.failures for m in self.members), lambda self, v: None)
    skipped = property(lambda self: sum(m.skipped for m in self.members), lambda self, v: None)
    waiting = property(lambda self: sum(m.waiting for m in self.members), lambda self, v: None)
    last_latency_s = property(lambda self: max(m.last_latency_s for m in self.members), lambda self, v: None)

    def chat_model(self) -> BaseChatModel:
        return self.members[0].chat_model()

    def _pick(self) -> int:
        """쉬는 중(DOWN)이 아닌 키 가운데 429 로 막히지 않은(모두 막혔으면 가장 먼저 풀리는) 키, 그중 지금 맡은 호출이 가장 적은 키.
        같으면 돌아가며 고른다. 모두 쉬는 중이면 그 가운데서 고른다."""
        n, now = len(self.members), time.monotonic()
        order = [(self._turn + k) % n for k in range(n)]
        alive = [i for i in order if self.members[i].health != "DOWN"] or order
        best = min(alive, key=lambda i: (max(0.0, self.members[i].limited_until - now), self._inflight[i]))
        self._turn = (best + 1) % n
        return best

    async def complete(self, messages: list[BaseMessage], *, timeout_s: float | None = None,
                       max_retries: int | None = None) -> str:
        i = self._pick()
        self._inflight[i] += 1
        try:
            return await self.members[i].complete(messages, timeout_s=timeout_s, max_retries=max_retries)
        finally:
            self._inflight[i] -= 1

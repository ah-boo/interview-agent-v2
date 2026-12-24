"""LLM 을 한 번에 하나씩만 부르게 하는 문(2026-12-24).

사내 LLM 은 동시에 부르면 10분쯤 잠긴다(사용자 확인). 그래프는 지금처럼 동시에 요청해도, 모든 LLM 호출이 지나는
`_Limited._attempts`(app/providers/base.py)가 이 문을 얻은 뒤에만 모델을 부른다. 설정은 `LLM_SERIAL`, `LLM_SERIAL_PER`
(app/settings/sections.py), 설명은 docs/concurrency.md 2장.

- 서버(프로세스) 안: asyncio.Lock. 온 순서대로 나간다.
- 서버 사이(`LLM_SERIAL=redis`): Redis 잠금. Redis 가 안 되면 문을 얻지 못한 것이므로 모델을 부르지 않는다
  (동시에 불러 잠기는 것보다 실패가 낫다).
"""

from __future__ import annotations

import asyncio
import logging
import uuid
from typing import Any

from redis.exceptions import LockNotOwnedError

log = logging.getLogger(__name__)

HOLD_MARGIN_S = 30.0  # Redis 잠금을 호출의 제한 시간보다 이만큼 더 잡아 둔다


class LlmGate:
    """문 하나. 얻은 호출이 돌려줄 때까지 다른 호출은 기다린다."""

    def __init__(self, redis: Any = None, name: str = "llm-gate") -> None:
        self._local = asyncio.Lock()
        self._redis = redis
        self._name = name
        self._held: Any = None  # 지금 쥐고 있는 Redis 잠금과 그 표: (lock, token)

    async def acquire(self, call_timeout_s: float) -> None:
        await self._local.acquire()
        if self._redis is None:
            return
        # 호출은 제한 시간에 끊기므로 잠금을 그보다 길게 잡으면 부르는 중에 저절로 풀리지 않는다.
        # shortcut: 서버가 부르다 죽으면 다른 서버가 이 시간만큼 기다린다, 그게 문제 되면 짧게 잡고 주기적으로 늘린다
        lock = self._redis.lock(self._name, timeout=call_timeout_s + HOLD_MARGIN_S, sleep=0.2, thread_local=False)
        token = uuid.uuid4().hex.encode()  # 표를 우리가 정한다: 잡는 도중에 끊겨도 이 표로 돌려줄 수 있다
        try:
            await lock.acquire(token=token)
            self._held = (lock, token)
        except BaseException:
            # 잡는 도중에 끊기면(취소 등) Redis 에는 잡힌 채 남았을 수 있다: 한 번 돌려주고 나간다
            try:
                await asyncio.shield(self._give_back(lock, token, tries=1, quiet=True))
            finally:
                self._local.release()
            raise

    async def release(self) -> None:
        held, self._held = self._held, None
        try:
            if held is not None:  # shield: 돌려주는 도중에 호출이 취소돼도 끝까지 돌려준다
                await asyncio.shield(self._give_back(*held, tries=2, quiet=False))
        finally:
            self._local.release()

    async def _give_back(self, lock: Any, token: bytes, *, tries: int, quiet: bool) -> None:
        for left in range(tries - 1, -1, -1):
            try:
                await lock.do_release(token)
                return
            except LockNotOwnedError:  # 잡지 못했거나 이미 풀렸다
                return
            except Exception as exc:  # noqa: BLE001 - 못 돌려줘도 잡아 둔 시간이 지나면 풀린다
                if not left and not quiet:
                    log.warning("LLM 잠금을 돌려주지 못함(잡아 둔 시간이 지나면 풀린다): %r", exc)


def attach_gates(providers: list[Any], redis: Any, prefix: str, *, per_key: bool) -> None:
    """LLM provider 들에 문을 건다. 키 묶음(members) · 대신 쓸 모델(primary · fallback) 안쪽까지 간다.

    per_key 가 아니면 모두 같은 문이다. per_key 면 키가 든 환경변수 이름(options.api_key_env)마다 문 하나다
    (키 값은 읽지 않는다. 같은 키는 모든 서버에서 같은 환경변수 이름으로 넣어야 같은 줄에 선다).
    """
    gates: dict[str, LlmGate] = {}

    def walk(provider: Any) -> None:
        if provider is None:
            return
        # 적지 않은 키 이름은 구현들의 기본값(LLM_API_KEY)과 같은 줄에 세운다
        line = str(provider.config.options.get("api_key_env") or "LLM_API_KEY") if per_key else ""
        if line not in gates:
            gates[line] = LlmGate(redis, f"{prefix}:llm-gate:{line}" if line else f"{prefix}:llm-gate")
        provider.gate = gates[line]
        for child in (*getattr(provider, "members", ()), getattr(provider, "primary", None),
                      getattr(provider, "fallback", None)):
            walk(child)

    for provider in providers:
        walk(provider)

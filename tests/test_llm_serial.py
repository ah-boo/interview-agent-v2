"""LLM 을 한 번에 하나만 부르는 문(app/providers/serial.py).

모델이 "지금 몇 건이 돌고 있는가"를 세게 해서 겹침을 본다. Redis 는 실제가 아니라 가짜 객체다(코드 길만 본다:
docs/open-questions.md).
"""

from __future__ import annotations

import asyncio
import dataclasses
import json
import time
from typing import Any

import pytest
from redis.exceptions import LockNotOwnedError
from fastapi.testclient import TestClient
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage
from langchain_core.outputs import ChatGeneration, ChatResult

from app.container import Container
from app.dsagent import mock_backend
from app.main import create_app
from app.providers.base import LLMProvider, ProviderError, RoleConfig
from app.providers.failover import FailoverLLMProvider, SlowRule
from app.providers.keypool import KeyPoolLLMProvider
from app.providers.serial import HOLD_MARGIN_S, LlmGate, attach_gates
from app.settings import Settings
from app.settings.sections import ProviderSettings
from app.speaker.base import SpeakerContext
from app.speaker.chain import LlmJudge

KEY = {"X-API-Key": "dev-internal-key"}
MESSAGES = [HumanMessage(content="안녕하세요")]


def _box() -> dict:
    return {"now": 0, "peak": 0, "calls": 0}


class _CountingModel(BaseChatModel):
    """부르는 동안 잠깐 쉬면서, 같이 돌고 있는 호출 수를 boxes 에 적는다."""

    boxes: Any = None  # Any: pydantic 이 복사하지 않아 여러 모델이 같은 dict 를 본다
    answers: dict[str, str] = {}
    fail: bool = False

    @property
    def _llm_type(self) -> str:
        return "counting"

    def _generate(self, messages: list[BaseMessage], stop: Any = None, run_manager: Any = None,
                  **kwargs: Any) -> ChatResult:
        raise NotImplementedError

    async def _agenerate(self, messages: list[BaseMessage], stop: Any = None, run_manager: Any = None,
                         **kwargs: Any) -> ChatResult:
        for box in self.boxes:
            box["now"] += 1
            box["peak"] = max(box["peak"], box["now"])
            box["calls"] += 1
        try:
            await asyncio.sleep(0.02)
            if self.fail:
                raise RuntimeError("모델 실패")
        finally:
            for box in self.boxes:
                box["now"] -= 1
        system = str(messages[0].content)
        text = next((a for name, a in self.answers.items() if f'"title": "{name}"' in system), "답")
        return ChatResult(generations=[ChatGeneration(message=AIMessage(content=text))])


class _Counting(LLMProvider):
    def __init__(self, *boxes: dict, role: str = "llm.test", key_env: str | None = None, fail: bool = False,
                 answers: dict[str, Any] | None = None) -> None:
        super().__init__(RoleConfig(role=role, impl="counting", max_concurrency=8, timeout_s=5, max_retries=0,
                                    cooldown_s=0, options={"api_key_env": key_env} if key_env else {}))
        self.chat = _CountingModel(boxes=list(boxes), fail=fail, answers={
            k: json.dumps(v, ensure_ascii=False) for k, v in (answers or {}).items()})

    def chat_model(self) -> BaseChatModel:
        return self.chat


class _FakeLock:
    def __init__(self, redis: "_FakeRedis", name: str) -> None:
        self.redis, self.name = redis, name

    async def acquire(self, token: bytes | None = None) -> bool:
        if self.redis.down:
            raise ConnectionError("redis 에 붙지 못함")
        await self.redis.locks.setdefault(self.name, asyncio.Lock()).acquire()
        self.redis.owner[self.name] = token
        await asyncio.sleep(self.redis.reply_delay)  # 서버는 잡았고 답이 오는 중
        return True

    async def do_release(self, token: bytes) -> None:
        if self.redis.down:
            raise ConnectionError("redis 에 붙지 못함")
        if self.redis.owner.get(self.name) != token:
            raise LockNotOwnedError("내 잠금이 아니다")
        del self.redis.owner[self.name]
        self.redis.locks[self.name].release()


class _FakeRedis:
    """redis.asyncio 클라이언트 가운데 우리가 쓰는 lock() · set(px) · pttl() 만 흉내 낸다."""

    def __init__(self) -> None:
        self.locks: dict[str, asyncio.Lock] = {}
        self.asked: list[tuple[str, float]] = []  # (잠금 이름, 잡아 두는 시간)
        self.owner: dict[str, bytes | None] = {}  # 잠금 이름 → 잡은 쪽의 표
        self.down = False
        self.reply_delay = 0.0
        self.until: dict[str, float] = {}  # 표 이름 → 저절로 지워지는 때(monotonic)

    def lock(self, name: str, timeout: float | None = None, **_: Any) -> _FakeLock:
        self.asked.append((name, timeout or 0.0))
        return _FakeLock(self, name)

    async def set(self, name: str, value: bytes, px: int) -> None:
        if self.down:
            raise ConnectionError("redis 에 붙지 못함")
        self.until[name] = time.monotonic() + px / 1000

    async def pttl(self, name: str) -> int:
        left = int((self.until.get(name, 0.0) - time.monotonic()) * 1000)
        return left if left > 0 else -2


async def _burst(*providers: LLMProvider, each: int = 3) -> None:
    await asyncio.gather(*(p.complete(MESSAGES) for p in providers for _ in range(each)))


async def test_one_call_at_a_time_across_roles():
    box = _box()
    fast, quality = _Counting(box, role="llm.fast"), _Counting(box, role="llm.quality")
    await _burst(fast, quality)
    assert box["peak"] > 1  # 문이 없으면 겹친다

    box.update(_box())
    attach_gates([fast, quality], None, "t", per_key=False)
    await _burst(fast, quality)
    assert (box["peak"], box["calls"]) == (1, 6)  # 역할이 달라도 한 줄이다


async def test_servers_share_one_line_through_redis():
    box, redis = _box(), _FakeRedis()
    server_a, server_b = _Counting(box), _Counting(box)
    attach_gates([server_a], redis, "t", per_key=False)  # 서버마다 문은 따로, Redis 는 같다
    attach_gates([server_b], redis, "t", per_key=False)
    await _burst(server_a, server_b)
    assert (box["peak"], box["calls"]) == (1, 6)
    # 잠금은 호출의 제한 시간보다 길게 잡는다(부르는 중에 저절로 풀리지 않게)
    assert set(redis.asked) == {("t:llm-gate", 5 + HOLD_MARGIN_S)}


async def test_no_model_call_when_redis_is_down():
    box, redis = _box(), _FakeRedis()
    llm = _Counting(box)
    attach_gates([llm], redis, "t", per_key=False)
    redis.down = True
    with pytest.raises(ProviderError):
        await llm.complete(MESSAGES)
    assert box["calls"] == 0  # 문을 못 얻었으면 부르지 않는다

    redis.down = False
    assert await llm.complete(MESSAGES) == "답"  # 문이 잠긴 채 남지 않았다


async def test_gate_is_returned_after_failure_and_cancel():
    box, redis = _box(), _FakeRedis()
    bad, good = _Counting(box, fail=True), _Counting(box)
    attach_gates([bad, good], redis, "t", per_key=False)
    with pytest.raises(ProviderError):
        await bad.complete(MESSAGES)

    cancelled = asyncio.create_task(good.complete(MESSAGES))
    await asyncio.sleep(0.005)  # 모델을 부르는 중에 끊는다
    cancelled.cancel()
    with pytest.raises(asyncio.CancelledError):
        await cancelled

    assert await asyncio.wait_for(good.complete(MESSAGES), timeout=1) == "답"
    assert box["now"] == 0 and good.waiting == 0


async def test_redis_lock_is_given_back_when_cut_while_taking_it():
    redis = _FakeRedis()
    redis.reply_delay = 0.05
    gate = LlmGate(redis, "t:llm-gate")
    taking = asyncio.create_task(gate.acquire(5))
    await asyncio.sleep(0.01)  # Redis 는 이미 잡았고 답을 기다리는 중에 끊는다
    taking.cancel()
    with pytest.raises(asyncio.CancelledError):
        await taking
    assert redis.owner == {}  # 잡힌 채 남지 않았다
    redis.reply_delay = 0.0
    await asyncio.wait_for(gate.acquire(5), timeout=1)
    await gate.release()


async def test_redis_lock_is_given_back_on_second_try():
    redis = _FakeRedis()
    gate = LlmGate(redis, "t:llm-gate")
    await gate.acquire(5)
    redis.down = True
    asyncio.get_running_loop().call_later(0.01, setattr, redis, "down", False)
    real = _FakeLock.do_release

    async def slow_first(self: _FakeLock, token: bytes) -> None:  # 첫 번째는 끊긴 채, 두 번째는 살아난 뒤에
        try:
            await real(self, token)
        except ConnectionError:
            await asyncio.sleep(0.02)
            raise

    _FakeLock.do_release = slow_first  # type: ignore[method-assign]
    try:
        await gate.release()
    finally:
        _FakeLock.do_release = real  # type: ignore[method-assign]
    assert redis.owner == {}


async def test_waiting_in_line_is_not_counted_as_slow():
    box = _box()
    primary, fallback = _Counting(box, role="llm.fast"), _Counting(box, role="llm.fb")
    llm = FailoverLLMProvider(primary, fallback, SlowRule(ratio=0.01, min_s=0.05, count=2))  # 0.05초 넘으면 느림
    attach_gates([llm], None, "t", per_key=False)
    await asyncio.gather(*(llm.complete(MESSAGES) for _ in range(8)))  # 한 건 0.02초, 줄 끝은 0.16초쯤 기다린다
    assert (llm.slow_switched, fallback.calls) == (0, 0)


async def test_speaker_judge_gives_up_when_the_line_is_long():
    llm = _Counting(_box(), role="llm.fast")
    attach_gates([llm], None, "t", per_key=False)
    await llm.gate.acquire(5)  # 긴 호출(사전 리포트)이 줄을 잡고 있다
    try:
        judge = LlmJudge(llm, timeout_s=0.05)
        assert await asyncio.wait_for(judge.judge(SpeakerContext(text="네 그렇습니다")), timeout=2) is None
    finally:
        await llm.gate.release()
    assert llm.waiting == 0


async def test_per_key_lines():
    everything, key1, key2 = _box(), _box(), _box()
    pool = KeyPoolLLMProvider([_Counting(everything, key1, key_env="KEY_1"), _Counting(everything, key2, key_env="KEY_2")])
    other = _Counting(everything, key1, role="llm.fast", key_env="KEY_1")  # 다른 역할이 같은 키를 쓴다
    redis = _FakeRedis()
    attach_gates([pool, other], redis, "t", per_key=True)
    await asyncio.gather(*(p.complete(MESSAGES) for p in (pool, other) for _ in range(6)))
    assert key1["peak"] == 1 and key2["peak"] == 1  # 같은 키로는 하나씩
    assert everything["peak"] == 2 and everything["calls"] == 12  # 키가 둘이라 두 줄이 같이 돈다
    assert {name for name, _ in redis.asked} == {"t:llm-gate:KEY_1", "t:llm-gate:KEY_2"}


def test_pre_report_calls_the_model_one_at_a_time(settings, providers):
    """들여온 그래프는 그대로(핵심 이력 · 검증 내용 · 면접 종류를 동시에 요청)인데, 모델에는 하나씩 간다."""
    mock_backend.reset()
    answers = {
        "KeyCareerOutput": {"items": [{"title": "동아리 회장", "summary": "일정을 다시 짰다"}]},
        "VerificationOutput": {"items": [{"issue": "본인이 한 일", "reason": "역할이 흐리다"}]},
    }
    body = {"applicant_id": "A-NEW-001", "detail_type": "OPEN_RECRUIT"}

    def run(serial: str) -> dict:
        box = _box()
        s = Settings(backend=settings.backend, live=settings.live, audio=settings.audio,
                     providers=ProviderSettings(llm_serial=serial))
        container = Container(s, providers=dataclasses.replace(providers, llm_quality=_Counting(box, answers=answers)))
        with TestClient(create_app(container=container)) as c:
            r = c.post("/new_grad/pre_report", json=body, headers=KEY)
        assert r.status_code == 200, r.text
        return box

    assert run("off")["peak"] > 1
    box = run("process")
    assert box["peak"] == 1 and box["calls"] >= 4  # 면접 종류 둘 × (핵심 이력 + 검증 내용)


def test_container_wires_one_redis_gate(settings, providers):
    s = Settings(backend=settings.backend, live=settings.live, audio=settings.audio,
                 providers=ProviderSettings(llm_serial="redis"))
    container = Container(s, providers=providers)  # STATE_STORE=memory 여도 잠금용 Redis 연결을 만든다(붙는 것은 처음 쓸 때)
    gate = container.providers.llm_quality.gate
    assert gate is not None and gate is container.providers.llm_fast.gate
    assert gate._redis is container._redis is not None and gate._name == "ia:llm-gate"
    assert Container(settings, providers=build_plain()).providers.llm_quality.gate is None  # 기본은 끔


def build_plain():
    from pathlib import Path

    from app.providers.registry import build_providers
    return build_providers(Path(__file__).resolve().parents[1] / "config" / "providers.yaml", env={})

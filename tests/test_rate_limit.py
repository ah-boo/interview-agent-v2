"""LLM 의 429(호출이 너무 잦다)와 호출 간 최소 간격(app/providers/base.py · serial.py, 2026-12-28)."""

from __future__ import annotations

import asyncio
import email.utils
import time

import httpx
import openai
import pytest
from langchain_core.messages import HumanMessage
from pydantic import ValidationError

from app.providers import base
from app.providers.base import LLMProvider, ProviderError, RoleConfig, _retry_after
from app.providers.failover import FailoverLLMProvider, SlowRule
from app.providers.keypool import KeyPoolLLMProvider
from app.providers.serial import attach_gates
from app.settings.sections import ProviderSettings
from tests.test_llm_serial import _FakeRedis

MESSAGES = [HumanMessage(content="안녕하세요")]
STEPS = (0.1, 0.2, 0.4)
TICK = 0.04  # Windows 의 시계는 15.6ms 씩 뛴다: 잰 시간은 두 칸 넘게 짧게 나올 수 있다


def _error(status: int = 429, **headers: str) -> openai.APIStatusError:
    response = httpx.Response(status, headers={k.replace("_", "-"): v for k, v in headers.items()},
                              request=httpx.Request("POST", "http://llm.test"))
    return (openai.RateLimitError if status == 429 else openai.InternalServerError)("오류", response=response, body=None)


class _Model:
    """정해 준 차례대로 오류를 내고, 다 쓰면 답한다. 부른 때와 끝난 때를 적는다."""

    def __init__(self, *errors: Exception) -> None:
        self.errors = list(errors)
        self.spans: list[tuple[float, float]] = []

    async def ainvoke(self, _: object) -> HumanMessage:
        started = time.monotonic()
        await asyncio.sleep(0.01)
        self.spans.append((started, time.monotonic()))
        if self.errors:
            raise self.errors.pop(0)
        return HumanMessage(content="답")

    @property
    def rests(self) -> list[float]:
        """앞 호출이 끝난 때부터 다음 호출까지."""
        return [b[0] - a[1] for a, b in zip(self.spans, self.spans[1:])]


class _Llm(LLMProvider):
    def __init__(self, model: _Model, **config: object) -> None:
        super().__init__(RoleConfig(**{"role": "llm.test", "impl": "t", "timeout_s": 5, "max_retries": 0,
                                       "backoff_base_s": 0, **config}))
        self.fake = model

    def chat_model(self):  # noqa: ANN201
        return self.fake


@pytest.fixture(autouse=True)
def _short_rests(monkeypatch):
    monkeypatch.setattr(base, "RATE_LIMIT_RESTS_S", STEPS)


@pytest.mark.parametrize("line", [False, True])
async def test_429_rests_longer_each_time_and_is_not_a_failure(line):
    model = _Model(_error(), _error(), _error())
    llm = _Llm(model)  # 재시도 0번이어도 429 는 쉬었다가 다시 부른다
    if line:
        attach_gates([llm], None, "t", per_key=False)
    assert await llm.complete(MESSAGES) == "답"
    assert [r >= want - TICK for r, want in zip(model.rests, STEPS)] == [True] * 3
    assert (llm.failures, llm.health) == (0, "OK")


async def test_429_that_does_not_end_fails_without_opening_the_breaker():
    model = _Model(*[_error()] * 4)
    llm = _Llm(model, max_retries=2)
    with pytest.raises(ProviderError):
        await llm.complete(MESSAGES)
    assert len(model.spans) == 4 and llm.health == "OK"  # 세 번 쉬고 그만둔다
    assert await llm.complete(MESSAGES) == "답"  # 다음 호출은 막히지 않는다


async def test_retry_after_is_followed_unless_too_long():
    model = _Model(_error(retry_after="0.15"))
    assert await _Llm(model).complete(MESSAGES) == "답"
    assert model.rests[0] >= 0.15 - TICK

    model = _Model(_error(retry_after="600"))  # 잠긴 동안 붙잡고 있지 않는다: 백엔드가 나중에 다시 한다
    with pytest.raises(ProviderError):
        await _Llm(model, timeout_s=3600).complete(MESSAGES)
    assert len(model.spans) == 1


def test_retry_after_forms():
    assert 25 < _retry_after(_error(retry_after=email.utils.formatdate(time.time() + 30, usegmt=True))) <= 30
    assert [_retry_after(_error(retry_after=v)) for v in ("", "soon", "0", "-3", "nan", "inf")] == [None] * 6
    assert _retry_after(RuntimeError("답이 없는 오류")) is None


async def test_short_calls_do_not_wait_past_their_timeout():
    model = _Model(_error(retry_after="0.6"))
    with pytest.raises(ProviderError):
        await _Llm(model).complete(MESSAGES, timeout_s=0.5)  # 면접 중의 짧은 호출
    assert len(model.spans) == 1


async def test_rests_add_up_to_the_timeout():
    """첫 쉼(0.1초)은 제한 안이지만 둘째(0.2초)까지 더하면 넘는다: 한 번만 더 부르고 그만둔다(꼬리 질문 12초에 5 + 10초)."""
    model = _Model(_error(), _error())
    with pytest.raises(ProviderError):
        await _Llm(model).complete(MESSAGES, timeout_s=0.25)
    assert len(model.spans) == 2


@pytest.mark.parametrize("shared", [False, True])
@pytest.mark.parametrize("errors, timeout_s, calls, rest", [
    ([_error(retry_after="0.3")], 0.2, 1, 0.3),  # 제한보다 오래 쉬라고 한다
    ([_error()] * 4, 5, 4, STEPS[2]),  # 세 번 쉬고도 429
    ([_error(retry_after="600")], 5, 1, STEPS[0]),  # 너무 오래 쉬라고 한다: 줄은 첫 단계만큼만 쉰다
])
async def test_the_line_rests_even_when_the_call_gives_up(shared, errors, timeout_s, calls, rest):
    model = _Model(*errors)
    llm = _Llm(model)
    attach_gates([llm], _FakeRedis() if shared else None, "t", per_key=False)
    with pytest.raises(ProviderError):
        await llm.complete(MESSAGES, timeout_s=timeout_s)
    assert len(model.spans) == calls
    await llm.complete(MESSAGES)  # 뒤에 선 다른 호출
    assert model.rests[-1] >= rest - TICK


async def test_key_pool_leaves_the_limited_key():
    locked, free = _Model(*[_error(retry_after="600")] * 9), _Model()
    pool = KeyPoolLLMProvider([_Llm(locked), _Llm(free)])
    results = [r for _ in range(4) for r in await asyncio.gather(*(pool.complete(MESSAGES) for _ in range(2)),
                                                                 return_exceptions=True)]
    assert (len(locked.spans), results.count("답")) == (1, 7)  # 처음 한 번만 잠긴 키로 갔다


async def test_429_on_the_probe_closes_the_breaker():
    model = _Model(*[_error(500)] * 3, _error())
    llm = _Llm(model, max_retries=2, cooldown_s=0.05)
    with pytest.raises(ProviderError):
        await llm.complete(MESSAGES)
    assert llm.health == "DOWN"
    await asyncio.sleep(0.1)
    probe = asyncio.create_task(llm.complete(MESSAGES))
    await asyncio.sleep(0.05)  # 시험 호출이 429 를 받고 쉬는 중
    assert (llm.health, await llm.complete(MESSAGES), await probe) == ("OK", "답", "답")


async def test_other_errors_still_open_the_breaker():
    llm = _Llm(_Model(*[_error(500)] * 3), max_retries=2)
    with pytest.raises(ProviderError):
        await llm.complete(MESSAGES)
    assert (llm.failures, llm.health) == (3, "DOWN")


@pytest.mark.parametrize("shared", [False, True])
async def test_the_whole_line_rests_after_429(shared):
    """한 호출이 429 를 받으면 뒤에 선 호출(다른 서버의 것도)도 쉰 뒤에 나간다."""
    model, redis = _Model(_error(retry_after="0.2")), _FakeRedis() if shared else None
    a, b = _Llm(model), _Llm(model)
    if shared:
        attach_gates([a], redis, "t", per_key=False)
        attach_gates([b], redis, "t", per_key=False)
    else:
        attach_gates([a, b], None, "t", per_key=False)
    await asyncio.gather(a.complete(MESSAGES), b.complete(MESSAGES))
    assert len(model.spans) == 3 and model.rests[0] >= 0.2 - TICK


@pytest.mark.parametrize("shared", [False, True])
async def test_min_interval_between_calls(shared):
    model, redis = _Model(), _FakeRedis() if shared else None
    a, b = _Llm(model), _Llm(model)
    for group in ([[a], [b]] if shared else [[a, b]]):
        attach_gates(group, redis, "t", per_key=False, interval_s=0.1)
    await asyncio.gather(*(p.complete(MESSAGES) for p in (a, b, a, b)))
    assert len(model.spans) == 4 and min(model.rests) >= 0.1 - TICK


async def test_line_is_free_when_cut_while_resting():
    for redis in (None, _FakeRedis()):
        model = _Model()
        llm = _Llm(model)
        attach_gates([llm], redis, "t", per_key=False, interval_s=0.1)
        await llm.complete(MESSAGES)
        with pytest.raises(asyncio.TimeoutError):  # 쉬는 동안 부른 쪽이 그만둔다
            await asyncio.wait_for(llm.complete(MESSAGES), timeout=0.02)
        assert await asyncio.wait_for(llm.complete(MESSAGES), timeout=1) == "답"
        assert len(model.spans) == 2 and model.rests[0] >= 0.1 - TICK


async def test_resting_is_not_counted_as_slow():
    primary, other = _Llm(_Model(_error(), _error())), _Llm(_Model())
    llm = FailoverLLMProvider(primary, other, SlowRule(ratio=0.01, min_s=0.2, count=1))  # 쉰 0.3초를 세면 느린 것이 된다
    assert await llm.complete(MESSAGES) == "답"
    assert (llm.slow_switched, llm.switched, other.calls) == (0, 0, 0)


def test_interval_needs_the_line():
    assert ProviderSettings(llm_serial="process", llm_min_interval_s=2).llm_min_interval_s == 2
    for bad in ({"llm_min_interval_s": 2, "llm_serial": "off"}, {"llm_min_interval_s": -1, "llm_serial": "process"}):
        with pytest.raises(ValidationError):
            ProviderSettings(**bad)

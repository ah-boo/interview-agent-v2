"""대신 쓸 모델(fallback), 키 여러 개(pool), 느린 모델 넘기기(tests/test_providers.py 에서 나눔)."""

from __future__ import annotations

import asyncio

import pytest
from langchain_core.messages import HumanMessage, SystemMessage

from app.providers import registry
from app.providers.base import ProviderError
from app.providers.fake_llm import FakeLLMProvider
from tests.conftest import ROOT

YAML = ROOT / "config" / "providers.yaml"


# ---------- 대신 쓸 모델(fallback) ----------
_FALLBACK_ENV = {
    "PROVIDERS__LLM__QUALITY__OPTIONS__FAIL_EVERY": "1",  # 원래 모델은 늘 실패한다
    "PROVIDERS__LLM__QUALITY__MAX_RETRIES": "0",
    "PROVIDERS__LLM__QUALITY__BACKOFF_BASE_S": "0.001",
    "PROVIDERS__LLM__QUALITY__COOLDOWN_S": "0.2",
    "PROVIDERS__LLM__QUALITY__FALLBACK__IMPL": "fake",
    "PROVIDERS__LLM__QUALITY__FALLBACK__MODEL": "fake-second",
}
_ASK = [SystemMessage(content="<task>none</task>"), HumanMessage(content="안녕")]


def test_no_fallback_setting_keeps_the_plain_provider():
    p = registry.build_providers(YAML, env={})
    assert isinstance(p.llm_quality, FakeLLMProvider) and isinstance(p.llm_fast, FakeLLMProvider)


def test_fallback_setting_inherits_limits_but_not_options():
    p = registry.build_providers(YAML, env=_FALLBACK_ENV)
    from app.providers.failover import FailoverLLMProvider

    q = p.llm_quality
    assert isinstance(q, FailoverLLMProvider) and isinstance(p.llm_fast, FakeLLMProvider)  # 적은 역할만 감싼다
    assert q.fallback.config.role == "llm.quality.fallback" and q.fallback.model == "fake-second"
    assert q.fallback.config.timeout_s == q.primary.config.timeout_s == 600  # 적지 않은 값은 원래 모델을 따른다
    assert q.fallback.config.options == {}  # 주소 · 키 이름 · fail_every 같은 options 는 따르지 않는다


async def test_failing_primary_is_answered_by_the_fallback_and_recovers():
    q = registry.build_providers(YAML, env=_FALLBACK_ENV).llm_quality
    assert q.model == "fake-llm" and q.health == "OK"
    for _ in range(3):
        assert await q.complete(_ASK)  # 원래 모델이 실패해도 답이 온다
    assert q.switched == 3 and q.last_used == "fallback" and q.model == "fake-second"
    assert q.primary.health == "DOWN" and q.using_fallback and q.health == "DEGRADED"
    before = q.primary.failures
    await q.complete(_ASK)  # 쉬는 동안에는 원래 모델을 두드리지 않고 바로 넘어간다
    assert q.primary.failures == before and q.primary.skipped == 1
    # 원래 모델이 돌아오면 쉬는 시간이 끝난 뒤의 시험 호출로 되돌아온다
    q.primary._model.fail_every = 0
    await asyncio.sleep(0.25)
    await q.complete(_ASK)
    assert q.last_used == "primary" and q.model == "fake-llm" and q.health == "OK" and not q.using_fallback


async def test_both_models_failing_raises():
    env = dict(_FALLBACK_ENV, **{"PROVIDERS__LLM__QUALITY__FALLBACK__OPTIONS__FAIL_EVERY": "1"})
    q = registry.build_providers(YAML, env=env).llm_quality
    with pytest.raises(ProviderError):
        await q.complete(_ASK)

# ---------- 키 여러 개(api_key_envs) ----------
def test_one_key_name_is_the_plain_provider_and_two_make_a_pool():
    from app.providers.keypool import KeyPoolLLMProvider

    one = registry.build_providers(YAML, env={"PROVIDERS__LLM__QUALITY__OPTIONS__API_KEY_ENVS": "KEY_A"}).llm_quality
    assert isinstance(one, FakeLLMProvider) and one.config.options["api_key_env"] == "KEY_A"
    two = registry.build_providers(YAML, env={"PROVIDERS__LLM__QUALITY__OPTIONS__API_KEY_ENVS": "KEY_A, KEY_B"}).llm_quality
    assert isinstance(two, KeyPoolLLMProvider) and len(two.members) == 2
    assert [m.config.options["api_key_env"] for m in two.members] == ["KEY_A", "KEY_B"]
    assert [m.config.role for m in two.members] == ["llm.quality#1", "llm.quality#2"]
    assert all("api_key_envs" not in m.config.options for m in two.members)
    assert two.model == "fake-llm" and two.health == "OK"


async def test_pool_runs_one_call_per_key_at_a_time():
    env = {"PROVIDERS__LLM__QUALITY__OPTIONS__API_KEY_ENVS": "KEY_A,KEY_B", "PROVIDERS__LLM__QUALITY__MAX_CONCURRENCY": "1",
           "PROVIDERS__LLM__QUALITY__OPTIONS__LATENCY_MS": "60"}
    pool = registry.build_providers(YAML, env=env).llm_quality
    started = asyncio.get_event_loop().time()
    await asyncio.gather(*[pool.complete(_ASK) for _ in range(4)])
    took = asyncio.get_event_loop().time() - started
    assert [m.calls for m in pool.members] == [2, 2] and pool.calls == 4  # 두 키에 고르게 나뉜다
    assert 0.1 <= took < 0.23  # 키마다 하나씩이라 4건이 두 번에 끝난다(하나씩이면 0.24초, 한꺼번에면 0.06초)


async def test_pool_avoids_a_key_that_is_resting():
    env = {"PROVIDERS__LLM__QUALITY__OPTIONS__API_KEY_ENVS": "KEY_A,KEY_B", "PROVIDERS__LLM__QUALITY__MAX_RETRIES": "0",
           "PROVIDERS__LLM__QUALITY__COOLDOWN_S": "30"}
    pool = registry.build_providers(YAML, env=env).llm_quality
    pool.members[0]._model.fail_every = 1
    failed = 0
    for _ in range(8):
        try:
            await pool.complete(_ASK)
        except ProviderError:
            failed += 1
    assert failed == 3 and pool.members[0].health == "DOWN" and pool.health == "DEGRADED"  # 세 번 실패한 키는 쉰다
    before = pool.members[1].calls
    for _ in range(4):
        await pool.complete(_ASK)  # 쉬는 키로는 보내지 않는다
    assert pool.members[1].calls == before + 4 and pool.members[0].skipped == 0


async def test_pool_and_fallback_work_together():
    env = dict(_FALLBACK_ENV, **{"PROVIDERS__LLM__QUALITY__OPTIONS__API_KEY_ENVS": "KEY_A,KEY_B"})
    q = registry.build_providers(YAML, env=env).llm_quality
    assert len(q.primary.members) == 2 and isinstance(q.fallback, FakeLLMProvider)  # 대신 쓸 모델은 options 를 따르지 않아 키 하나다
    assert await q.complete(_ASK) and q.last_used == "fallback"  # 원래 모델의 두 키가 모두 실패해도 답이 온다

# ---------- 느리면 대신 쓸 모델로(failover) ----------
_SLOW_ENV = {
    "PROVIDERS__LLM__FAST__OPTIONS__LATENCY_MS": "80",  # 원래 모델은 답은 하는데 느리다
    "PROVIDERS__LLM__FAST__FALLBACK__IMPL": "fake",
    "PROVIDERS__LLM__FAST__FALLBACK__MODEL": "fake-second",
    "PROVIDERS__LLM__FAST__FAILOVER__SLOW_MIN_S": "0.01",
    "PROVIDERS__LLM__FAST__FAILOVER__SLOW_RATIO": "0.1",
    "PROVIDERS__LLM__FAST__FAILOVER__SLOW_COUNT": "2",
    "PROVIDERS__LLM__FAST__FAILOVER__SLOW_HOLD_S": "0.3",
}


def test_slow_limit_follows_the_call_timeout():
    f = registry.build_providers(YAML, env={"PROVIDERS__LLM__FAST__FALLBACK__IMPL": "fake"}).llm_fast
    assert (f.slow.ratio, f.slow.min_s, f.slow.count, f.slow.hold_s) == (0.5, 2.0, 3, 60.0)  # 적지 않으면 이 값이다
    assert f._slow_limit(12) == 6 and f._slow_limit(4) == 2 and f._slow_limit(3) == 2  # 꼬리 질문 · 다듬기 · 화자 판정
    assert f._slow_limit(None) == 5  # 제한 시간을 주지 않은 호출은 역할의 제한 시간(10초)으로 본다
    off = registry.build_providers(YAML, env={"PROVIDERS__LLM__FAST__FALLBACK__IMPL": "fake",
                                              "PROVIDERS__LLM__FAST__FAILOVER__SLOW_RATIO": "0"}).llm_fast
    assert off._slow_limit(12) == 0
    with pytest.raises(ValueError):
        registry.build_providers(YAML, env={"PROVIDERS__LLM__FAST__FALLBACK__IMPL": "fake", "PROVIDERS__LLM__FAST__FAILOVER__NOPE": "1"})


async def test_slow_primary_hands_over_to_the_fallback_and_comes_back():
    f = registry.build_providers(YAML, env=_SLOW_ENV).llm_fast
    await f.complete(_ASK, timeout_s=0.5)  # 0.08초 > 기준 0.05초(제한 시간 0.5초의 0.1): 느리다(첫 번째)
    assert f.last_used == "primary" and not f.slow_hold and f.health == "OK"
    await f.complete(_ASK, timeout_s=0.5)  # 두 번째: 이제부터 대신 쓸 모델로 보낸다
    assert f.slow_hold and f.using_fallback and f.health == "DEGRADED" and f.slow_switched == 1
    calls = f.primary.calls
    for _ in range(3):
        await f.complete(_ASK, timeout_s=0.5)
    assert f.primary.calls == calls and f.last_used == "fallback" and f.model == "fake-second"  # 그동안 원래 모델은 부르지 않는다

    # 시간이 지나면 다음 호출 하나가 원래 모델로 나간다. 아직 느리면 바로 다시 넘어간다
    await asyncio.sleep(0.32)
    await f.complete(_ASK, timeout_s=0.5)
    assert f.primary.calls == calls + 1 and f.slow_hold and f.slow_switched == 2

    # 원래 모델이 빨라지면 돌아온다
    f.primary._model.latency_ms = 0
    await asyncio.sleep(0.32)
    await f.complete(_ASK, timeout_s=0.5)
    assert f.last_used == "primary" and not f.slow_hold and f.health == "OK" and f.model == "fake-llm"


async def test_a_fast_call_resets_the_slow_count():
    f = registry.build_providers(YAML, env=_SLOW_ENV).llm_fast
    await f.complete(_ASK, timeout_s=0.5)  # 느리다(1)
    await f.complete(_ASK, timeout_s=5.0)  # 같은 0.08초라도 제한 시간이 5초인 호출에는 느리지 않다(기준 0.5초): 다시 센다
    await f.complete(_ASK, timeout_s=0.5)  # 느리다(1)
    assert not f.slow_hold and f.last_used == "primary"

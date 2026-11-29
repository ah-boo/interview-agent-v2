"""provider 레지스트리, 설정 교체, 제한·재시도, HTTP 어댑터의 요청 모양."""

from __future__ import annotations

import asyncio
import json

import httpx
import pytest
from langchain_core.messages import HumanMessage, SystemMessage

from app.audio.wav import wav_to_pcm16
from app.providers import registry
from app.providers.base import ProviderError, RoleConfig, SttRequest
from app.providers.fake_llm import FakeLLMProvider, parse_prompt
from app.providers.fake_stt import FakeSTTProvider
from app.providers.whisper_http import WhisperHttpSTTProvider
from app.prompts import live as live_prompts
from tests.conftest import ROOT

YAML = ROOT / "config" / "providers.yaml"


def test_default_config_is_all_fake():
    p = registry.build_providers(YAML, env={})
    assert (p.llm_fast.impl, p.llm_quality.impl, p.stt_live.impl, p.stt_post.impl) == ("fake",) * 4
    assert p.embedding is None
    assert p.llm_fast.config.max_concurrency == 16 and p.stt_post.config.max_concurrency == 2


def test_env_overrides_yaml(monkeypatch):
    env = {
        "PROVIDERS__LLM__FAST__IMPL": "openai_compatible",
        "PROVIDERS__LLM__FAST__MODEL": "inhouse-chat",
        "PROVIDERS__LLM__FAST__OPTIONS__BASE_URL": "http://llm.internal/v1",
        "PROVIDERS__LLM__FAST__MAX_CONCURRENCY": "3",
        "PROVIDERS__STT__LIVE__IMPL": "whisper_http",
        "PROVIDERS__STT__LIVE__OPTIONS__BASE_URL": "http://hub.internal",
        "PROVIDERS__EMBEDDING__DEFAULT__IMPL": "fake",
        "UNRELATED": "x",
    }
    p = registry.build_providers(YAML, env=env)
    assert p.llm_fast.impl == "openai_compatible" and p.llm_fast.model == "inhouse-chat"
    assert p.llm_fast.config.max_concurrency == 3  # 숫자로 읽힌다
    assert p.llm_quality.impl == "fake"  # 다른 역할은 그대로
    assert isinstance(p.stt_live, WhisperHttpSTTProvider)
    assert p.embedding is not None


def test_openai_compatible_wraps_chat_openai(monkeypatch):
    p = registry.build_providers(YAML, env={
        "PROVIDERS__LLM__FAST__IMPL": "openai_compatible", "PROVIDERS__LLM__FAST__MODEL": "inhouse-chat",
        "PROVIDERS__LLM__FAST__OPTIONS__BASE_URL": "http://llm.internal/v1"})
    monkeypatch.setenv("LLM_API_KEY", "k")
    try:
        chat = p.llm_fast.chat_model()  # 네트워크 호출 없음
    except ImportError as exc:  # 이 PC의 실행 정책이 openai SDK의 네이티브 모듈(jiter)을 막는 경우
        pytest.skip(f"openai SDK를 불러올 수 없는 환경: {exc}")
    assert type(chat).__name__ == "ChatOpenAI" and "llm.internal" in str(chat.openai_api_base)


async def test_openai_http_calls_chat_completions(monkeypatch):
    seen: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"], seen["auth"], seen["dept"] = str(request.url), request.headers["authorization"], request.headers["x-dept"]
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, json={"choices": [{"message": {"role": "assistant", "content": "다듬은 문장."}}]})

    monkeypatch.setenv("LLM_API_KEY", "k1")
    p = registry.build_providers(YAML, env={
        "PROVIDERS__LLM__FAST__IMPL": "openai_http", "PROVIDERS__LLM__FAST__MODEL": "inhouse-chat",
        "PROVIDERS__LLM__FAST__OPTIONS__BASE_URL": "http://llm.internal/v1",
        "PROVIDERS__LLM__FAST__OPTIONS__HEADERS__X-DEPT": "people",
        "PROVIDERS__LLM__FAST__OPTIONS__MAX_TOKENS": "256"})
    p.llm_fast.chat_model().transport = httpx.MockTransport(handler)
    text = await p.llm_fast.complete(live_prompts.build_refine(utterance="어 네 맞습니다"))
    assert text == "다듬은 문장."
    assert seen["url"] == "http://llm.internal/v1/chat/completions" and seen["auth"] == "Bearer k1"
    assert seen["dept"] == "people"
    body = seen["body"]
    assert body["model"] == "inhouse-chat" and body["max_tokens"] == 256 and body["stream"] is False
    assert [m["role"] for m in body["messages"]] == ["system", "user"]
    assert "<task>refine</task>" in body["messages"][0]["content"]


def test_unknown_impl_and_unknown_key_fail_loudly(tmp_path):
    with pytest.raises(ValueError, match="알 수 없는 llm impl"):
        registry.build_providers(YAML, env={"PROVIDERS__LLM__FAST__IMPL": "nope"})
    bad = tmp_path / "p.yaml"
    bad.write_text("llm:\n  fast: {impl: fake, modle: typo}\n", encoding="utf-8")
    with pytest.raises(ValueError, match="모르는 키"):
        registry.build_providers(bad, env={})


def test_register_custom_impl():
    registry.register("stt", "custom_for_test", "app.providers.fake_stt:FakeSTTProvider")
    try:
        p = registry.build_providers(YAML, env={"PROVIDERS__STT__POST__IMPL": "custom_for_test"})
        assert isinstance(p.stt_post, FakeSTTProvider)
    finally:
        registry.STT_IMPLS.pop("custom_for_test")


async def test_fake_llm_answers_by_task_tag_and_is_deterministic():
    llm = FakeLLMProvider(RoleConfig(role="llm.fast", impl="fake", model="fake-llm"))
    messages = live_prompts.build_refine(utterance="어 그 캡스톤에서는 제가 제가 펌웨어를 맡았습니다")
    task, tags = parse_prompt(messages)
    assert task == "refine" and "캡스톤" in tags["utterance"]
    first, second = await llm.complete(messages), await llm.complete(messages)
    assert first == second == "캡스톤에서는 제가 펌웨어를 맡았습니다."
    unknown = await llm.complete([SystemMessage(content="<task>nope</task>"), HumanMessage(content="x")])
    assert "응답 규칙이 없습니다" in unknown


async def test_fake_stt_walks_script_per_session():
    stt = FakeSTTProvider(RoleConfig(role="stt.live", impl="fake"))
    a1 = await stt.transcribe(SttRequest(pcm=b"\0" * 3200, session="a"))
    b1 = await stt.transcribe(SttRequest(pcm=b"\0" * 3200, session="b"))
    a2 = await stt.transcribe(SttRequest(pcm=b"\0" * 3200, session="a"))
    assert a1.text == b1.text and a1.text != a2.text
    stt.reset_session("a")
    assert (await stt.transcribe(SttRequest(pcm=b"\0" * 3200, session="a"))).text == a1.text


async def test_retry_then_success_and_final_failure():
    cfg = RoleConfig(role="stt.live", impl="fake", max_retries=2, backoff_base_s=0.001, options={"fail_every": 2})
    stt = FakeSTTProvider(cfg)
    await stt.transcribe(SttRequest(pcm=b"\0\0"))  # 1번째 성공
    result = await stt.transcribe(SttRequest(pcm=b"\0\0"))  # 2번째 실패 → 재시도로 성공
    assert result.text and stt.failures == 1 and stt.health == "OK"
    always = FakeSTTProvider(RoleConfig(role="stt.live", impl="fake", max_retries=1, backoff_base_s=0.001,
                                        options={"fail_every": 1}))
    with pytest.raises(ProviderError):
        await always.transcribe(SttRequest(pcm=b"\0\0"))
    assert always.failures == 2 and always.health == "DEGRADED"


async def test_breaker_stops_calling_dead_model_then_probes_and_recovers():
    import asyncio

    from app.providers.base import ProviderDown

    stt = FakeSTTProvider(RoleConfig(role="stt.live", impl="fake", max_retries=5, backoff_base_s=0.001, cooldown_s=0.15,
                                     options={"fail_every": 1}))
    with pytest.raises(ProviderError):
        await stt.transcribe(SttRequest(pcm=b"\0\0"))
    assert stt.failures == 3 and stt.health == "DOWN"  # 세 번 실패하면 남은 재시도를 하지 않는다
    with pytest.raises(ProviderDown):  # 쉬는 동안에는 부르지 않고 바로 실패한다
        await stt.transcribe(SttRequest(pcm=b"\0\0"))
    assert stt.failures == 3 and stt.skipped == 1

    await asyncio.sleep(0.2)  # 쉬는 시간이 지나면 한 번만 시험한다(재시도 없이). 실패하면 다시 쉰다
    with pytest.raises(ProviderError):
        await stt.transcribe(SttRequest(pcm=b"\0\0"))
    assert stt.failures == 4
    with pytest.raises(ProviderDown):
        await stt.transcribe(SttRequest(pcm=b"\0\0"))

    stt.config.options["fail_every"] = 0  # 모델이 살아났다
    await asyncio.sleep(0.2)
    assert (await stt.transcribe(SttRequest(pcm=b"\0\0"))).text
    assert stt.health == "OK"
    assert (await stt.transcribe(SttRequest(pcm=b"\0\0"))).text  # 다시 평소처럼 부른다


async def test_breaker_lets_only_one_probe_through():
    import asyncio

    from app.providers.base import ProviderDown

    stt = FakeSTTProvider(RoleConfig(role="stt.live", impl="fake", max_retries=2, backoff_base_s=0.001, cooldown_s=0.05,
                                     options={"fail_every": 1}))
    with pytest.raises(ProviderError):
        await stt.transcribe(SttRequest(pcm=b"\0\0"))
    stt.config.options.update(fail_every=0, latency_ms=100)
    await asyncio.sleep(0.1)
    probe = asyncio.create_task(stt.transcribe(SttRequest(pcm=b"\0\0", session="a")))
    await asyncio.sleep(0.01)
    with pytest.raises(ProviderDown):  # 시험 호출이 나가 있는 동안 다른 호출은 기다리지 않고 실패한다
        await stt.transcribe(SttRequest(pcm=b"\0\0", session="b"))
    assert (await probe).text and stt.health == "OK"


async def test_breaker_can_be_turned_off():
    stt = FakeSTTProvider(RoleConfig(role="stt.live", impl="fake", max_retries=4, backoff_base_s=0.001, cooldown_s=0,
                                     options={"fail_every": 1}))
    with pytest.raises(ProviderError):
        await stt.transcribe(SttRequest(pcm=b"\0\0"))
    assert stt.failures == 5 and stt.skipped == 0


async def test_semaphore_limits_concurrency():
    import asyncio

    llm = FakeLLMProvider(RoleConfig(role="llm.fast", impl="fake", max_concurrency=2, options={"latency_ms": 30}))
    messages = live_prompts.build_refine(utterance="네 맞습니다")
    peak = 0

    async def watch() -> None:
        nonlocal peak
        for _ in range(20):
            peak = max(peak, llm.waiting)
            await asyncio.sleep(0.005)

    await asyncio.gather(watch(), *(llm.complete(messages) for _ in range(6)))
    assert peak >= 3 and llm.calls == 6  # 6개 중 2개만 동시에 돌고 나머지는 기다렸다


async def test_whisper_http_request_shape_is_configurable(monkeypatch):
    seen: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["auth"] = request.headers.get("x-api-key")
        seen["body"] = request.content
        return httpx.Response(200, json={"result": {"text": " 안녕하세요 "}})

    monkeypatch.setenv("HUB_KEY", "secret")
    stt = WhisperHttpSTTProvider(RoleConfig(role="stt.live", impl="whisper_http", model="whisper-large-v3", options={
        "base_url": "http://hub.internal/", "path": "/stt/v2/transcribe", "api_key_env": "HUB_KEY",
        "auth_header": "X-Api-Key", "auth_prefix": "", "file_field": "audio", "model_field": "model_id",
        "extra_fields": {"response_format": "json"}, "response_text_path": "result.text"}))
    stt._client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    result = await stt.transcribe(SttRequest(pcm=b"\x01\x00" * 1600, prompt="STM32"))
    assert result.text == "안녕하세요"
    assert seen["url"] == "http://hub.internal/stt/v2/transcribe" and seen["auth"] == "secret"
    body = seen["body"]
    assert b'name="audio"; filename="chunk.wav"' in body and b'name="model_id"' in body and b"whisper-large-v3" in body
    assert b'name="language"' in body and b'name="prompt"' in body and b"RIFF" in body
    wav = body[body.index(b"RIFF"):]
    assert wav_to_pcm16(wav[:44 + 3200])[1] == 16000


async def test_whisper_http_drops_known_hallucination(monkeypatch):
    stt = WhisperHttpSTTProvider(RoleConfig(role="stt.live", impl="whisper_http", model="m",
                                            options={"base_url": "http://x"}))
    stt._client = httpx.AsyncClient(transport=httpx.MockTransport(
        lambda r: httpx.Response(200, content=json.dumps({"text": "시청해주셔서 감사합니다"}).encode(),
                                 headers={"content-type": "application/json"})))
    assert (await stt.transcribe(SttRequest(pcm=b"\0\0"))).text == ""


async def test_queue_timeout_raises_busy_without_retry():
    import asyncio

    from app.providers.base import ProviderBusy

    stt = FakeSTTProvider(RoleConfig(role="stt.live", impl="fake", max_concurrency=1, max_retries=3,
                                     options={"latency_ms": 200}))
    slow = asyncio.create_task(stt.transcribe(SttRequest(pcm=b"\0\0", session="a")))
    await asyncio.sleep(0.01)
    with pytest.raises(ProviderBusy):
        await stt.transcribe(SttRequest(pcm=b"\0\0", session="b"), queue_timeout_s=0.05)  # 자리가 안 난다
    assert (await slow).text and stt.failures == 0 and stt.waiting == 0  # 밀린 것은 실패로 세지 않는다
    assert (await stt.transcribe(SttRequest(pcm=b"\0\0", session="b"), queue_timeout_s=1.0)).text  # 자리가 나면 된다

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

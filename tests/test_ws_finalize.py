"""방 마무리 → 사후 STT → refined-transcript 콜백과 음성 버리기(tests/test_ws.py 에서 나눔)."""

from __future__ import annotations

import pytest
from starlette.websockets import WebSocketDisconnect

from app.demo import synth
from app.demo.script import DEMO_SCRIPT
from tests.conftest import INTERNAL
from tests.test_ws import (ROOM, SECRET, _close_sockets, connect, recv, recv_until, send_audio,  # noqa: F401 - 소켓 정리 픽스처
                           wait_for)


def test_finalize_flushes_then_post_stt_calls_back_and_discards_audio(client, container):
    mic = connect(client, audio=True)
    recv_until(mic, lambda e: e["type"] == "status")
    send_audio(mic, [(2.0, 1.0), (4.0, 1.0), (2.0, 1.0)])
    recv_until(mic, lambda e: e["type"] == "transcript.final" and e["seq"] == 3)
    mic.send_json({"type": "utterance.fix", "seq": 2, "speaker": "INTERVIEWER"})  # 사람이 고친 화자는 보정본에도 남아야 한다
    recv_until(mic, lambda e: e["type"] == "transcript.updated")
    for frame in synth.frames(synth.speech(3.0, seed=9)):  # 말이 끝나기 전에 방이 끝난다
        mic.send_bytes(frame)
    wait_for(lambda: container.audio_store.total_bytes() >= 32000 * 12)

    r = client.post(f"/internal/v1/rooms/{ROOM}/finalize", json={"postStt": True}, headers=INTERNAL)
    assert r.status_code == 202
    assert r.json() == {"flushed": True, "postSttScheduled": True, "audioRetention": "MEMORY_ONLY"}
    # flush: 끝나지 않은 마지막 말도 실시간 전사로 저장된 뒤에 응답이 온다
    assert [b["items"][0]["seq"] for b in container.backend.of("utterances", ROOM)][-1] == 4
    # 방이 끝나면 단말은 1000으로 닫힌다
    with pytest.raises(WebSocketDisconnect) as exc:
        for _ in range(50):
            recv(mic)
    assert exc.value.code == 1000

    wait_for(lambda: len(container.backend.of("refined-transcript", ROOM)) == 1)
    body = container.backend.of("refined-transcript", ROOM)[0]
    assert body["sttModel"] == "fake-whisper"
    items = body["items"]
    assert [i["seq"] for i in items] == [1, 2, 3, 4]
    assert [i["rawText"] for i in items] == [t for _, t in DEMO_SCRIPT[:4]]
    assert (items[1]["speaker"], items[1]["speakerMethod"]) == ("INTERVIEWER", "MANUAL")
    assert items[2]["matchedQuestionId"] == "EQI2026120600007001" and items[2]["speakerMethod"] == "QUESTION_MATCH"
    assert set(items[0]) == {"seq", "speaker", "speakerMethod", "rawText", "refinedText", "startMs", "endMs",
                             "matchedQuestionId"}
    # 사후 STT가 끝나면 음성과 방 상태를 버린다
    wait_for(lambda: container.audio_store.total_bytes() == 0 and ROOM not in container.rooms.sessions)
    assert container.backend.of("events", ROOM) == []  # POST_STT_FAILED 없음


def test_finalize_without_post_stt_discards_audio_immediately(client, container):
    mic = connect(client, audio=True)
    recv_until(mic, lambda e: e["type"] == "status")
    send_audio(mic, [(2.0, 1.0)])
    recv_until(mic, lambda e: e["type"] == "transcript.final")
    r = client.post(f"/internal/v1/rooms/{ROOM}/finalize", json={"postStt": False}, headers=INTERNAL)
    assert r.json() == {"flushed": True, "postSttScheduled": False, "audioRetention": "MEMORY_ONLY"}
    assert container.audio_store.total_bytes() == 0 and container.backend.of("refined-transcript") == []


def test_post_stt_failure_holds_audio_and_retries_until_model_recovers(client, container):
    live = container.settings.live
    live.post_stt_max_attempts, live.post_stt_hold_minutes, live.post_stt_retry_interval_s = 1, 1, 0.3
    stt = container.providers.stt_post
    stt.config.max_retries, stt.config.cooldown_s = 0, 0.05
    mic = connect(client, audio=True)
    recv_until(mic, lambda e: e["type"] == "status")
    send_audio(mic, [(2.0, 1.0)])
    recv_until(mic, lambda e: e["type"] == "transcript.final")
    stt.config.options["fail_every"] = 1  # 면접이 끝날 때 Whisper가 죽어 있다
    r = client.post(f"/internal/v1/rooms/{ROOM}/finalize", json={"postStt": True}, headers=INTERNAL)
    assert r.json()["postSttScheduled"] is True
    wait_for(lambda: len(container.backend.of("events", ROOM)) == 1, timeout=15)
    event = container.backend.of("events", ROOM)[0]
    assert event["type"] == "POST_STT_FAILED" and event["data"]["willRetry"] is True and event["data"]["holdMinutes"] == 1
    assert container.audio_store.total_bytes() > 0  # 음성을 버리지 않고 붙잡고 있다
    stt.config.options["fail_every"] = 0  # 모델이 살아났다
    wait_for(lambda: len(container.backend.of("refined-transcript")) == 1, timeout=15)
    wait_for(lambda: container.audio_store.total_bytes() == 0)  # 성공하면 놓아 준다
    assert len(container.backend.of("events", ROOM)) == 1


def test_post_stt_gives_up_after_hold_time_and_discards_audio(client, container):
    live = container.settings.live
    live.post_stt_max_attempts, live.post_stt_hold_minutes, live.post_stt_retry_interval_s = 1, 1, 0.2
    stt = container.providers.stt_post
    stt.config.max_retries, stt.config.cooldown_s = 0, 0.05
    mic = connect(client, audio=True)
    recv_until(mic, lambda e: e["type"] == "status")
    send_audio(mic, [(2.0, 1.0)])
    recv_until(mic, lambda e: e["type"] == "transcript.final")
    stt.config.options["fail_every"] = 1
    client.post(f"/internal/v1/rooms/{ROOM}/finalize", json={"postStt": True}, headers=INTERNAL)
    wait_for(lambda: len(container.backend.of("events", ROOM)) == 1, timeout=15)
    live.post_stt_hold_minutes = 0  # 설정은 시작할 때 읽었으므로 이 값으로는 안 끝난다. 아래에서 시각을 당긴다
    import app.live.post_stt as post_stt

    real = post_stt.time.monotonic
    post_stt.time.monotonic = lambda: real() + 120  # 붙잡는 시간이 지난 것으로
    try:
        wait_for(lambda: len(container.backend.of("events", ROOM)) == 2, timeout=15)
    finally:
        post_stt.time.monotonic = real
    assert container.backend.of("events", ROOM)[1]["data"]["willRetry"] is False
    wait_for(lambda: container.audio_store.total_bytes() == 0)
    assert container.backend.of("refined-transcript") == []


def test_post_stt_failure_reports_event_and_still_discards_audio(client, container):
    container.settings.live.post_stt_max_attempts = 1
    container.settings.live.post_stt_hold_minutes = 0  # 붙잡지 않는 설정
    mic = connect(client, audio=True)
    recv_until(mic, lambda e: e["type"] == "status")
    send_audio(mic, [(2.0, 1.0)])
    recv_until(mic, lambda e: e["type"] == "transcript.final")
    container.providers.stt_post.config.options["fail_every"] = 1  # 사후 STT가 계속 실패
    container.providers.stt_post.config.max_retries = 0
    r = client.post(f"/internal/v1/rooms/{ROOM}/finalize", json={"postStt": True}, headers=INTERNAL)
    assert r.json()["postSttScheduled"] is True
    wait_for(lambda: len(container.backend.of("events", ROOM)) == 1, timeout=15)
    assert container.backend.of("events", ROOM)[0]["type"] == "POST_STT_FAILED"
    wait_for(lambda: container.audio_store.total_bytes() == 0)
    assert container.backend.of("refined-transcript") == []

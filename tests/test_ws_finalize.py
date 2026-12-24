"""방 마무리 → 사후 STT → refined-transcript 콜백과 음성 버리기(tests/test_ws.py 에서 나눔)."""

from __future__ import annotations

import pytest
from starlette.websockets import WebSocketDisconnect

from app.demo import synth
from app.demo.script import DEMO_SCRIPT
from app.providers.base import SttResult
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


def test_restarted_agent_continues_after_the_saved_transcript(client, container):
    """면접 도중 Agent 가 다시 켜졌다(백엔드에 5번 · 60초까지 저장돼 있다): 번호와 시각을 그 뒤부터 잇고, 보정 전사는 그 뒤에 붙인다."""
    container.backend.context_overrides[ROOM] = {"lastSeq": 5, "lastEndMs": 60000}
    mic = connect(client, audio=True)
    recv_until(mic, lambda e: e["type"] == "status")
    send_audio(mic, [(2.0, 1.0), (2.0, 1.0)])
    assert recv_until(mic, lambda e: e["type"] == "transcript.final")[-1]["seq"] == 6  # 1번부터 다시 시작해 앞 대화를 덮지 않는다
    recv_until(mic, lambda e: e["type"] == "transcript.final" and e["seq"] == 7)
    assert recv(connect(client, audio=False))["lastSeq"] == 7  # 뒤에 붙은 화면도 이어진 번호를 안다(빈 곳을 채울 수 있다)
    client.post(f"/internal/v1/rooms/{ROOM}/finalize", json={"postStt": True}, headers=INTERNAL)
    saved = [i for b in container.backend.of("utterances", ROOM) for i in b["items"]]
    assert [i["seq"] for i in saved] == [6, 7] and saved[0]["startMs"] >= 60000
    wait_for(lambda: len(container.backend.of("refined-transcript", ROOM)) == 1)
    body = container.backend.of("refined-transcript", ROOM)[0]
    assert body["afterSeq"] == 5 and [i["seq"] for i in body["items"]] == [6, 7]
    assert body["items"][0]["startMs"] >= 60000 and body["items"][0]["startMs"] == saved[0]["startMs"]


def test_restart_with_audio_left_in_the_store_retranscribes_the_whole_interview(client, container):
    """음성을 파일에 두면 죽기 전의 음성이 남는다: 사후 STT 는 그것까지 받아 적으므로 뒤에 붙이지 않고 1번부터 통째로 바꾼다(앞부분이 두 번 들어가지 않게)."""
    client.portal.call(container.audio_store.append, str(ROOM), b"\0" * 32000)  # 다시 켜지기 전의 음성 1초
    container.backend.context_overrides[ROOM] = {"lastSeq": 5, "lastEndMs": 60000}
    mic = connect(client, audio=True)
    recv_until(mic, lambda e: e["type"] == "status")
    send_audio(mic, [(2.0, 1.0)])
    assert recv_until(mic, lambda e: e["type"] == "transcript.final")[-1]["seq"] == 6  # 실시간 번호는 그대로 잇는다
    client.post(f"/internal/v1/rooms/{ROOM}/finalize", json={"postStt": True}, headers=INTERNAL)
    wait_for(lambda: len(container.backend.of("refined-transcript", ROOM)) == 1)
    body = container.backend.of("refined-transcript", ROOM)[0]
    assert body["afterSeq"] == 0 and body["items"][0]["seq"] == 1 and 1000 <= body["items"][0]["startMs"] < 60000


def test_whole_interview_retranscription_keeps_the_speaker_fixed_by_hand(client, container):
    """통째로 다시 받아 적을 때도 사람이 고친 화자는 그 말에 물려준다. 남아 있던 음성(8초)과 저장된 말의 끝(5초)이 달라 두 시각이 어긋난다."""
    client.portal.call(container.audio_store.append, str(ROOM), b"\0" * 32000 * 8)
    container.backend.context_overrides[ROOM] = {"lastSeq": 5, "lastEndMs": 5000}
    mic = connect(client, audio=True)
    recv_until(mic, lambda e: e["type"] == "status")
    send_audio(mic, [(2.0, 1.0), (4.0, 1.0), (2.0, 1.0)])
    recv_until(mic, lambda e: e["type"] == "transcript.final" and e["seq"] == 8)
    mic.send_json({"type": "utterance.fix", "seq": 7, "speaker": "INTERVIEWER"})  # 가운데 말(답)을 면접위원으로 고친다
    recv_until(mic, lambda e: e["type"] == "transcript.updated")
    client.post(f"/internal/v1/rooms/{ROOM}/finalize", json={"postStt": True}, headers=INTERNAL)
    wait_for(lambda: len(container.backend.of("refined-transcript", ROOM)) == 1)
    items = container.backend.of("refined-transcript", ROOM)[0]["items"]
    assert [i["speakerMethod"] == "MANUAL" for i in items] == [False, True, False] and items[1]["speaker"] == "INTERVIEWER"


def test_shutdown_during_post_stt_tells_the_backend_no_transcript_will_come(client, container):
    """사후 STT 를 다시 시도하려고 기다리는 중에 서버를 끈다: 백엔드는 다시 청하지 않으므로, 오지 않는다고 알리고 끈다."""
    live = container.settings.live
    live.post_stt_max_attempts, live.post_stt_hold_minutes, live.post_stt_retry_interval_s = 1, 1, 30
    stt = container.providers.stt_post
    stt.config.max_retries, stt.config.cooldown_s = 0, 0.05
    mic = connect(client, audio=True)
    recv_until(mic, lambda e: e["type"] == "status")
    send_audio(mic, [(2.0, 1.0)])
    recv_until(mic, lambda e: e["type"] == "transcript.final")
    stt.config.options["fail_every"] = 1
    client.post(f"/internal/v1/rooms/{ROOM}/finalize", json={"postStt": True}, headers=INTERNAL)
    wait_for(lambda: len(container.backend.of("events", ROOM)) == 1, timeout=15)  # 붙잡고 다시 시도한다는 알림
    client.portal.call(container.rooms.shutdown)
    wait_for(lambda: len(container.backend.of("events", ROOM)) == 2)
    assert container.backend.of("events", ROOM)[1]["data"]["willRetry"] is False
    assert container.audio_store.total_bytes() == 0


def test_long_speech_without_a_pause_is_split_before_the_backend_limit(client, container, monkeypatch):
    """쉬지 않고 길게 말하면 한 발화가 끝없이 길어진다: 글자 수 상한에 닿으면 다음 번호로 넘긴다(백엔드 칸에서 잘려 사라지지 않게)."""
    import app.live.post_stt as post_stt
    import app.live.session as session

    lines = [t for _, t in DEMO_SCRIPT[:3]]
    limit = len(lines[0]) + len(lines[1]) + 5  # 첫 두 조각은 한 발화, 셋째 조각은 다음 발화가 되게
    monkeypatch.setattr(session, "MAX_UTTERANCE_CHARS", limit)
    monkeypatch.setattr(post_stt, "MAX_UTTERANCE_CHARS", limit)
    container.settings.audio.post_max_chunk_ms = container.settings.audio.max_chunk_ms  # 보정 때도 같은 자리에서 잘리게
    mic = connect(client, audio=True)
    recv_until(mic, lambda e: e["type"] == "status")
    send_audio(mic, [(container.settings.audio.max_chunk_ms / 1000 * 2.5, 1.0)])  # 쉬지 않고: 강제로 잘린 세 조각
    recv_until(mic, lambda e: e["type"] == "transcript.final" and e["seq"] == 2)
    client.post(f"/internal/v1/rooms/{ROOM}/finalize", json={"postStt": True}, headers=INTERNAL)
    saved = [i for b in container.backend.of("utterances", ROOM) for i in b["items"]]
    assert [i["rawText"] for i in saved] == [f"{lines[0]} {lines[1]}", lines[2]]
    wait_for(lambda: len(container.backend.of("refined-transcript", ROOM)) == 1)
    items = container.backend.of("refined-transcript", ROOM)[0]["items"]
    assert [i["rawText"] for i in items] == [f"{lines[0]} {lines[1]}", lines[2]]
    assert items[0]["endMs"] <= items[1]["startMs"]


def test_finalize_with_nothing_recorded_tells_the_backend_no_transcript_will_come(client, container):
    """마이크가 붙은 적이 없는 방: 다시 받아 적을 것이 없다고 알린다(백엔드가 실시간 전사로 만든 리포트로 메일을 보내게)."""
    r = client.post(f"/internal/v1/rooms/{ROOM}/finalize", json={"postStt": True}, headers=INTERNAL)
    assert r.json()["postSttScheduled"] is False
    wait_for(lambda: len(container.backend.of("events", ROOM)) == 1)
    event = container.backend.of("events", ROOM)[0]
    assert event["type"] == "POST_STT_FAILED" and event["data"]["willRetry"] is False


def test_finalize_without_post_stt_discards_audio_immediately(client, container):
    mic = connect(client, audio=True)
    recv_until(mic, lambda e: e["type"] == "status")
    send_audio(mic, [(2.0, 1.0)])
    recv_until(mic, lambda e: e["type"] == "transcript.final")
    r = client.post(f"/internal/v1/rooms/{ROOM}/finalize", json={"postStt": False}, headers=INTERNAL)
    assert r.json() == {"flushed": True, "postSttScheduled": False, "audioRetention": "MEMORY_ONLY"}
    assert container.audio_store.total_bytes() == 0 and container.backend.of("refined-transcript") == []
    assert container.backend.of("events", ROOM) == []  # 다시 받아 적기를 청하지 않았으면 알리지 않는다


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


def test_backend_down_holds_audio_and_resends_the_same_transcript(client, container):
    """백엔드가 보정 전사를 받지 못하면 음성을 붙잡고, 다시 시도할 때는 STT를 다시 돌리지 않고 만든 글만 다시 올린다."""
    live = container.settings.live
    live.post_stt_max_attempts, live.post_stt_hold_minutes, live.post_stt_retry_interval_s = 1, 1, 0.3
    mic = connect(client, audio=True)
    recv_until(mic, lambda e: e["type"] == "status")
    send_audio(mic, [(2.0, 1.0)])
    recv_until(mic, lambda e: e["type"] == "transcript.final")
    stt, calls = container.providers.stt_post, []
    real = stt.transcribe

    async def counted(request):
        calls.append(1)
        container.backend.fail = True  # 받아 적는 사이 백엔드가 멈췄다
        return await real(request)

    stt.transcribe = counted
    client.post(f"/internal/v1/rooms/{ROOM}/finalize", json={"postStt": True}, headers=INTERNAL)
    wait_for(lambda: calls and not container.outbox.healthy, timeout=15)  # 올리지 못했고, 실패 알림도 못 나간다
    assert container.audio_store.total_bytes() > 0 and container.backend.of("refined-transcript") == []
    container.backend.fail = False  # 백엔드가 살아났다
    wait_for(lambda: len(container.backend.of("refined-transcript", ROOM)) == 1, timeout=15)
    wait_for(lambda: container.audio_store.total_bytes() == 0)
    assert len(calls) == 1  # 음성은 한 번만 받아 적었다


def test_no_speech_reports_once_and_sends_no_empty_transcript(client, container):
    """받아 적은 말이 하나도 없으면 빈 보정 전사를 올리지 않고(백엔드가 거절한다) 다시 오지 않는다고 알린다."""
    mic = connect(client, audio=True)
    recv_until(mic, lambda e: e["type"] == "status")
    send_audio(mic, [(2.0, 1.0)])
    recv_until(mic, lambda e: e["type"] == "transcript.final")

    async def silent(request):  # 다시 받아 적으니 말이 없다
        return SttResult(text="")

    container.providers.stt_post._transcribe = silent
    client.post(f"/internal/v1/rooms/{ROOM}/finalize", json={"postStt": True}, headers=INTERNAL)
    wait_for(lambda: len(container.backend.of("events", ROOM)) == 1, timeout=15)
    event = container.backend.of("events", ROOM)[0]
    assert event["type"] == "POST_STT_FAILED" and event["data"]["willRetry"] is False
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

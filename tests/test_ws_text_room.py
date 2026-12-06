"""새 DB 구상의 글자 방 ID(`ERM…`). 숫자 방과 같이 돌고, 입장권에 든 모양 그대로 돌려준다(API 명세 17장)."""

from __future__ import annotations

from app.live.ticket import make_ticket
from tests.test_ws import SECRET, _close_sockets, connect, recv, recv_until, send_audio, wait_for  # noqa: F401 - 소켓 정리 픽스처


def test_text_room_id_is_accepted_and_echoed_as_is(client, container):
    """새 DB 구상의 글자 방 ID(`ERM…`, 3단계 7번). 숫자 방과 같이 돌고, 입장권에 든 모양 그대로 돌려준다."""
    room = "ERM2026120500000001"
    mic = connect(client, audio=True, room=room)  # type: ignore[arg-type]
    assert recv(mic)["roomId"] == room
    send_audio(mic, [(2.0, 1.0), (4.0, 1.0)])
    recv_until(mic, lambda e: e["type"] == "transcript.final" and e["seq"] == 2)
    wait_for(lambda: len(container.backend.of("utterances", room)) == 2)
    assert container.backend.of("utterances", 9001) == []
    other = connect(client, audio=True, room=room, ticket=make_ticket(SECRET, room_id=9001, audio=True))  # type: ignore[arg-type]
    assert recv(other)["code"] == "TICKET_INVALID"  # 다른 방의 입장권


def test_text_question_id_asked_is_forwarded(client, container):
    """손으로 누른 '물었음'의 질문 ID 는 글자(`EQI…`)다. 버리지 않고 백엔드에 그대로 알린다(빈 글자 · 참거짓은 버린다)."""
    room = "ERM2026120500000002"
    mic = connect(client, audio=True, room=room)  # type: ignore[arg-type]
    recv_until(mic, lambda e: e["type"] == "status")
    mic.send_json({"type": "question.asked", "questionId": ""})
    mic.send_json({"type": "question.asked", "questionId": True})
    mic.send_json({"type": "question.asked", "questionId": " EQI2026120500001061 "})
    wait_for(lambda: len(container.backend.of("events", room)) == 1)
    assert container.backend.of("events", room)[0] == {
        "type": "QUESTION_ASKED", "message": "면접관이 질문을 했다고 표시함", "data": {"questionId": "EQI2026120500001061", "seq": 0}}
    mic.send_json({"type": "ping"})
    assert recv_until(mic, lambda e: e["type"] == "pong")
    assert len(container.backend.of("events", room)) == 1


def test_question_asked_from_listener_is_ignored(client, container):
    """듣기만 하는 면접위원의 '물었음'은 메인 면접위원의 표시로 넘기지 않는다. 마이크 단말이 보낸 것만 넘긴다(API 명세 17.3)."""
    room = "ERM2026120500000003"
    mic = connect(client, audio=True, room=room)  # type: ignore[arg-type]
    recv_until(mic, lambda e: e["type"] == "status")
    listener = connect(client, audio=False, room=room)  # type: ignore[arg-type]
    assert recv(listener)["audio"] is False
    listener.send_json({"type": "question.asked", "questionId": "EQI2026120500001062"})
    listener.send_json({"type": "ping"})
    assert recv_until(listener, lambda e: e["type"] == "pong")
    mic.send_json({"type": "question.asked", "questionId": "EQI2026120500001063"})
    wait_for(lambda: len(container.backend.of("events", room)) == 1)
    assert container.backend.of("events", room)[0]["data"]["questionId"] == "EQI2026120500001063"
    mic.send_json({"type": "ping"})
    assert recv_until(mic, lambda e: e["type"] == "pong")
    assert len(container.backend.of("events", room)) == 1

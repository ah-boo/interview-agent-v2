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

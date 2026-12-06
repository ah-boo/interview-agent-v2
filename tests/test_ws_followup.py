"""방 정보의 followUp(관리자가 정한 꼬리 질문 설정)이 실시간 꼬리 질문에 반영되는지."""

from __future__ import annotations

from tests.test_ws import ROOM, _close_sockets, connect, recv_until, send_audio, wait_for  # noqa: F401 - 소켓 정리 픽스처


def test_room_follow_up_settings_limit_live_suggestions(client, container, caplog):
    """방 정보에 followUp 이 있으면 실시간 꼬리 질문이 그 지침·금지 질문·개수를 따른다(없는 방은 위의 테스트)."""
    import logging

    guideline, ban = "본인의 역할을 사실로 확인한다", "통신 프로토콜의 세부는 묻지 않는다"
    container.backend.context_overrides[ROOM] = {"followUp": {"prompt": guideline, "count": 1, "ban": ban}}
    seen: list[dict] = []
    real = container.graphs.followup

    async def spy(**kwargs):
        seen.append(kwargs)
        return await real(**kwargs)

    container.graphs.followup = spy
    with caplog.at_level(logging.DEBUG):
        mic = connect(client, audio=True)
        recv_until(mic, lambda e: e["type"] == "status")
        send_audio(mic, [(2.0, 1.0), (4.0, 2.0)])  # 질문·답 → 꼬리 질문 추천
        followup = recv_until(mic, lambda e: e["type"] == "followup.suggested")[-1]
        assert len(followup["items"]) == 1 and followup["items"][0]["id"] == "f-2-1"  # count 가 상한
        assert "프로토콜" not in followup["items"][0]["text"]
        assert seen[-1]["admin"] == {"guideline": guideline, "ban": ban, "count": 1}

        # 범위 밖의 count 는 1~3으로 맞춘다. "꼬리 질문 지금 만들기"(followup.request)도 같은 설정을 따른다
        container.backend.context_overrides[ROOM] = {"followUp": {"prompt": guideline, "count": 8, "ban": ""}}
        mic.send_json({"type": "question.added"})  # 방 정보를 다시 읽게 한다
        wait_for(lambda: container.rooms.sessions[str(ROOM)].context.follow_up.count == 8)
        mic.send_json({"type": "followup.request"})
        again = recv_until(mic, lambda e: e["type"] == "followup.suggested")[-1]
        assert seen[-1]["admin"]["count"] == 3 and 1 <= len(again["items"]) <= 3
        mic.close()
    # 지침 글과 금지 질문 글은 로그에 남기지 않는다
    assert guideline not in caplog.text and ban not in caplog.text

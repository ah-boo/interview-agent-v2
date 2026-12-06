"""방 정보의 followUp(관리자가 정한 꼬리 질문 설정)이 실시간 꼬리 질문에 반영되는지."""

from __future__ import annotations

from app.demo.data import DEMO_QUESTIONS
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


def test_asked_text_question_ids_are_passed_as_already_asked(client, container):
    """손으로 누른 '물었음'(글자 ID `EQI…`)과 말로 맞춘 질문은 꼬리 질문을 만들 때 "이미 물은 것"으로 넘긴다(같은 질문을 다시 추천하지 않게)."""
    seen: list[dict] = []
    real = container.graphs.followup

    async def spy(**kwargs):
        seen.append(kwargs)
        return await real(**kwargs)

    container.graphs.followup = spy
    pressed = DEMO_QUESTIONS[3]  # 대본에 없는 질문: 손으로만 표시한다
    mic = connect(client, audio=True)
    recv_until(mic, lambda e: e["type"] == "status")
    mic.send_json({"type": "question.asked", "questionId": pressed["id"]})
    wait_for(lambda: pressed["id"] in container.rooms.sessions[str(ROOM)].asked_question_ids)
    send_audio(mic, [(2.0, 1.0), (4.0, 1.0), (2.0, 1.0), (4.0, 2.0)])  # 질문 · 답 · (준비된 질문과 비슷한) 질문 · 답
    recv_until(mic, lambda e: e["type"] == "followup.suggested" and e["basedOnSeq"] == 4)
    session = container.rooms.sessions[str(ROOM)]
    assert DEMO_QUESTIONS[0]["id"] in session.asked_question_ids  # 말로 맞춘 질문도 글자 ID 그대로
    assert pressed["text"] in seen[-1]["asked"] and DEMO_QUESTIONS[0]["text"] in seen[-1]["asked"]
    assert DEMO_QUESTIONS[4]["text"] not in seen[-1]["asked"]  # 묻지 않은 질문은 넘기지 않는다
    mic.close()


def test_room_persona_reaches_live_suggestions(client, container):
    """방 정보에 persona 가 있으면 실시간 꼬리 질문에 실린다(API 명세 5장). 없는 방은 실리지 않는다."""
    persona = {"name": "행동 탐색형", "interviewStyle": "실제로 있었던 사례로 묻는다", "followUpGuide": "모호하면 본인의 행동을 묻는다"}
    container.backend.context_overrides[ROOM] = {"persona": persona}
    seen: list[dict] = []
    real = container.graphs.followup

    async def spy(**kwargs):
        seen.append(kwargs)
        return await real(**kwargs)

    container.graphs.followup = spy
    mic = connect(client, audio=True)
    recv_until(mic, lambda e: e["type"] == "status")
    send_audio(mic, [(2.0, 1.0), (4.0, 2.0)])  # 질문·답 → 꼬리 질문 추천
    followup = recv_until(mic, lambda e: e["type"] == "followup.suggested")[-1]
    assert seen[-1]["persona"]["name"] == "행동 탐색형" and seen[-1]["persona"]["followUpGuide"].startswith("모호하면")
    assert all(item["text"].startswith("[행동 탐색형] ") for item in followup["items"])  # 가짜 모델은 이름을 앞에 붙인다

    # 방 정보에서 페르소나가 빠지면 다음 추천부터 실리지 않는다
    container.backend.context_overrides[ROOM] = {"persona": None}
    mic.send_json({"type": "question.added"})  # 방 정보를 다시 읽게 한다
    wait_for(lambda: container.rooms.sessions[str(ROOM)].context.persona is None)
    mic.send_json({"type": "followup.request"})
    again = recv_until(mic, lambda e: e["type"] == "followup.suggested")[-1]
    assert seen[-1]["persona"] is None and all(not item["text"].startswith("[") for item in again["items"])
    mic.close()

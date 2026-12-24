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


def test_listed_questions_are_passed_as_not_to_be_suggested_again(client, container):
    """면접위원 목록의 질문은 물은 것도 아직 묻지 않은 것도 꼬리 질문을 만들 때 "다시 내지 않을 것"으로 넘긴다(같은 질문을 추천하지 않게)."""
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
    assert DEMO_QUESTIONS[4]["text"] in seen[-1]["asked"]  # 묻지 않은 질문도 넘긴다: 곧 물을 질문과 같은 추천을 내지 않게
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


def test_prepared_follow_ups_are_suggested_without_the_model(client, container):
    """준비된 질문이 물어지면(말로 맞음 · 화면에서 누름) 숨겨 둔 예상 꼬리 질문을 모델 없이 PREPARED 로 추천한다(API 명세 3.2)."""
    spoken, pressed = DEMO_QUESTIONS[0], DEMO_QUESTIONS[3]
    hidden = [{"id": "EQI2026120600008001", "text": "그 역할에서 직접 결정한 것은 무엇이었나요?"},
              {"id": "EQI2026120600008002", "text": "결혼 계획이 있으신가요?"},  # 금지 항목: 내보내지 않는다
              {"id": "EQI2026120600008003"}, "모양이 어긋난 것"]  # 방 정보를 막지 않고 버린다
    later = {"id": "EQI2026120600008004", "text": "그 피드백을 받고 무엇을 바꾸셨나요?"}
    container.backend.context_overrides[ROOM] = {"questions": [
        {**spoken, "followUps": hidden}, {**pressed, "followUps": [later]}, DEMO_QUESTIONS[1]]}
    calls: list[dict] = []
    real = container.graphs.followup

    async def spy(**kwargs):
        calls.append(kwargs)
        return await real(**kwargs)

    container.graphs.followup = spy
    mic = connect(client, audio=True)
    recv_until(mic, lambda e: e["type"] == "status")

    # 화면에서 누름: 받아 적은 말이 없어 기준 번호는 0 이다. 다시 눌러도 한 번만 온다
    mic.send_json({"type": "question.asked", "questionId": pressed["id"]})
    first = recv_until(mic, lambda e: e["type"] == "followup.suggested")[-1]
    assert first == {"type": "followup.suggested", "basedOnSeq": 0, "items": [
        {"id": f"p-{later['id']}", "text": later["text"], "rationale": "", "origin": "PREPARED", "preparedQuestionId": later["id"]}]}
    assert not calls  # 미리 만든 추천은 모델을 부르지 않는다
    mic.send_json({"type": "question.asked", "questionId": pressed["id"]})

    # 말로 맞음(3번째 말이 준비된 질문과 비슷하다): question.matched 다음에 그 말의 번호로 온다
    send_audio(mic, [(2.0, 1.0), (4.0, 1.0), (2.0, 1.0), (4.0, 2.0)])
    events = recv_until(mic, lambda e: e["type"] == "followup.suggested" and e["basedOnSeq"] == 4)
    prepared = [e for e in events if e["type"] == "followup.suggested" and e["items"][0]["origin"] == "PREPARED"]
    assert [(e["basedOnSeq"], [i["id"] for i in e["items"]]) for e in prepared] == [(3, ["p-EQI2026120600008001"])]
    kinds = [e["type"] for e in events]
    assert kinds.index("question.matched") < kinds.index("followup.suggested")
    assert hidden[0]["text"] in calls[-1]["suggested"]  # 답을 듣고 만드는 추천이 같은 질문을 또 내지 않게 넘긴다

    # 백엔드 저장: 그 말(3번)의 저장이 먼저, 추천에는 예상 꼬리 질문의 id 를 싣고 모델 이름은 싣지 않는다
    wait_for(lambda: len(container.backend.of("follow-ups", ROOM)) >= 3)
    saved = [b for b in container.backend.of("follow-ups", ROOM) if b["items"][0]["origin"] == "PREPARED"]
    assert [(b["basedOnSeq"], b["model"], b["items"][0]["clientId"], b["items"][0]["preparedQuestionId"]) for b in saved] == [
        (0, None, f"p-{later['id']}", later["id"]), (3, None, "p-EQI2026120600008001", "EQI2026120600008001")]
    names = [n for n, r, b in container.backend.calls if str(r) == str(ROOM)
             and (n == "follow-ups" or any(i["seq"] == 3 for i in b.get("items", []) if "seq" in i))]
    assert names.index("utterances") < [i for i, n in enumerate(names) if n == "follow-ups"][1]

    # 면접위원이 그 추천을 말로 물으면 다른 추천처럼 followup.matched 가 온다(후보에 들어 있다)
    session = container.rooms.sessions[str(ROOM)]
    assert any(c.ref == "p-EQI2026120600008001" for c in session.matcher.candidates)
    mic.close()


def test_current_question_and_check_points_reach_live_suggestions(client, container):
    """지금 질문과 그 질문 유형의 확인할 점이 꼬리 질문 입력에 들어간다. 즉석 질문이면 그 말과 확인할 점 모두(API 명세 5장)."""
    spoken = DEMO_QUESTIONS[0]  # 질문 유형 "프로젝트"
    points = [{"questionTypeName": "프로젝트", "title": "맡은 범위", "detail": "혼자 한 것과 함께 한 것"},
              {"questionTypeName": "직무", "title": "기초", "detail": "원리를 자기 말로 설명하는지"}]
    container.backend.context_overrides[ROOM] = {"checkPoints": points}
    seen: list[dict] = []
    real = container.graphs.followup

    async def spy(**kwargs):
        seen.append(kwargs)
        return await real(**kwargs)

    container.graphs.followup = spy
    mic = connect(client, audio=True)
    recv_until(mic, lambda e: e["type"] == "status")
    send_audio(mic, [(2.0, 1.0), (4.0, 2.0)])  # 준비된 질문이 아닌 묻는 말("자기소개 부탁드립니다") · 답
    recv_until(mic, lambda e: e["type"] == "followup.suggested" and e["basedOnSeq"] == 2)
    session = container.rooms.sessions[str(ROOM)]
    assert seen[-1]["current_question"] == session.utterances[1].refined_text and seen[-1]["check_points"] == points
    send_audio(mic, [(2.0, 1.0), (4.0, 2.0)])  # 준비된 질문과 비슷한 말 · 답
    recv_until(mic, lambda e: e["type"] == "followup.suggested" and e["basedOnSeq"] == 4)
    assert seen[-1]["current_question"] == spoken["text"] and seen[-1]["check_points"] == points[:1]
    # 화면에서 다음 질문을 누르면 그 질문이 지금 질문이 된다. 앞 답으로 다시 만들 때는 그 답을 들을 때의 질문으로 만든다
    mic.send_json({"type": "question.asked", "questionId": DEMO_QUESTIONS[3]["id"]})
    wait_for(lambda: session.followups.current.text == DEMO_QUESTIONS[3]["text"])
    made = len(seen)
    mic.send_json({"type": "followup.request"})
    wait_for(lambda: len(seen) > made)  # 가짜 모델은 같은 답을 내 중복으로 걸러진다: 이벤트가 아니라 입력을 본다
    assert seen[-1]["current_question"] == spoken["text"] and seen[-1]["check_points"] == points[:1]
    mic.close()


async def test_spoken_next_question_stops_the_running_generation():
    """말로 다음 질문을 시작하면 지난 답으로 만들던 것을 그만둔다. 묻는 말이 아니거나 화면에서 누른 것, 직접 청한 것은 둔다."""
    import asyncio
    from types import SimpleNamespace

    from app.live.followups import CurrentQuestion, FollowUpScheduler
    from app.schemas.backend import ContextQuestion

    question = ContextQuestion(id="EQI1", category="경험", text="맡으신 역할이 무엇이었나요?")
    sched = FollowUpScheduler(SimpleNamespace(context=SimpleNamespace(questions=[question])))
    cases = [  # (직접 청한 것인가, 부르는 값, 그만두는가, 그 뒤의 지금 질문)
        (False, {"text": "그때 팀원은 몇 명이었죠"}, True, CurrentQuestion("그때 팀원은 몇 명이었죠")),
        (False, {"text": "네 알겠습니다"}, False, CurrentQuestion("그때 팀원은 몇 명이었죠")),
        (False, {"question_id": "EQI1"}, False, CurrentQuestion(question.text, "경험")),  # 화면에서 누름
        (False, {"text": "그 역할에서 직접 결정한 것은요", "follow_up": True}, True,
         CurrentQuestion("그 역할에서 직접 결정한 것은요", "경험")),  # 추천을 말로 물음: 질문 유형을 물려받는다
        (True, {"text": "맡으신 역할이 무엇이었나요", "question_id": "EQI1"}, False, CurrentQuestion(question.text, "경험")),
    ]
    for explicit, call, stopped, current in cases:
        sched._running, sched._explicit = asyncio.create_task(asyncio.sleep(30)), explicit
        sched.now_asking(**call)
        await asyncio.sleep(0)
        assert sched._running.cancelled() is stopped and sched.current == current, call
        sched.cancel()


async def test_answer_keeps_the_question_it_was_heard_with():
    """답으로 추천을 만들 때의 지금 질문은 그 답을 들을 때의 것이다. 답을 듣고 누른 질문은, 말로 물은 것이 안 맞았던 답에만 붙는다."""
    from types import SimpleNamespace

    from app.live.followups import CurrentQuestion, FollowUpScheduler
    from app.schemas.backend import ContextQuestion

    q1 = ContextQuestion(id="EQI1", category="경험", text="맡으신 역할이 무엇이었나요?")
    q2 = ContextQuestion(id="EQI2", category="직무", text="그 구조를 고른 까닭이 무엇인가요?")
    adopted = ContextQuestion(id="EFR1", source="FOLLOW_UP", category="꼬리 질문", text="그때 직접 결정한 것은요?")
    sched = FollowUpScheduler(SimpleNamespace(context=SimpleNamespace(questions=[q1, q2, adopted]),
                                              live=SimpleNamespace(followup_debounce_s=30)))
    answer = lambda seq: sched.on_final(SimpleNamespace(seq=seq, speaker="CANDIDATE"))  # noqa: E731

    sched.now_asking("맡으신 역할이 무엇이었나요", "EQI1")
    answer(2)
    sched.now_asking(question_id="EQI2")  # 준비된 질문의 답을 듣고 다음 질문을 눌렀다: 2번 답은 앞 질문의 것이다
    assert sched.question_for(2) == CurrentQuestion(q1.text, "경험") and sched.current.text == q2.text
    sched.now_asking("그 구조를 고른 까닭이 무엇인가요", "EQI2")  # 말로 다음 질문을 한 뒤에도 같다
    assert sched.question_for(2).text == q1.text

    sched.now_asking("혹시 그 일을 하면서 어려웠던 점은 무엇인가요")  # 준비된 질문과 안 맞은 말
    answer(5)
    sched.now_asking(question_id="EQI1")  # 답을 듣고 눌렀다: 5번 답은 누른 질문의 것으로 본다
    assert sched.question_for(5) == CurrentQuestion(q1.text, "경험")

    sched.now_asking("그때 직접 결정한 것은요", "EFR1")  # 채택한 꼬리 질문: 질문 유형을 물려받는다
    assert sched.current == CurrentQuestion(adopted.text, "경험")
    sched.cancel()


async def test_suggestion_is_saved_even_if_stopped_while_sending():
    """추천을 화면에 보내는 중에 그만두게 돼도(다음 질문을 말함) 백엔드 저장은 이미 맡겨져 있다."""
    import asyncio
    from types import SimpleNamespace

    from app.live.followups import FollowUpScheduler
    from app.schemas.backend import RoomContext

    saved: list = []
    sending = asyncio.Event()

    async def emit(_event):
        sending.set()
        await asyncio.sleep(30)

    async def followup(**_kwargs):
        return [SimpleNamespace(text="그때 직접 결정한 것은 무엇인가요?", rationale="역할")]

    utt = SimpleNamespace(seq=2, speaker="CANDIDATE", refined_text="제가 설계를 맡았습니다")
    session = SimpleNamespace(
        room_id="ERM1", utterances={2: utt}, context=RoomContext(room_id="ERM1"), asked_question_ids=set(), emit=emit,
        live=SimpleNamespace(followup_min_chars=0, followup_context_utterances=8, followup_timeout_s=5),
        matcher=SimpleNamespace(add=lambda _c: None),
        deps=SimpleNamespace(graphs=SimpleNamespace(followup=followup), providers=SimpleNamespace(llm_fast=SimpleNamespace(model="m")),
                             outbox=SimpleNamespace(save_followups=lambda _room, body: saved.append(body))))
    sched = FollowUpScheduler(session)
    sched._start(2, explicit=False)
    await asyncio.wait_for(sending.wait(), 2)
    sched.now_asking("그 구조를 고른 까닭이 무엇인가요")  # 말로 다음 질문: 만들던 것을 그만둔다
    await asyncio.sleep(0)
    assert sched._running.cancelled() and [i.client_id for i in saved[0].items] == ["f-2-1"]

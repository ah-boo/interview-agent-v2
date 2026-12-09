"""고른 예상 꼬리질문만 다시 만들기(API 명세 4.1.1. 2026-12-09): 그래프와 REST 모양."""

from __future__ import annotations

import json

from app.graphs.follow_ups_again import build_follow_ups_again_graph
from app.graphs.runner import GraphRunner
from app.schemas.internal import FollowUpRedoRequest
from tests.conftest import INTERNAL, ScriptedLLM

KEEP = "그렇게 판단한 근거는 무엇이었나요?"
REQUEST = {
    "track": "EXPERIENCED", "interviewType": "JOB", "jobTitle": "SW개발",
    "candidate": {"profile": {"jobTitle": "SW개발", "projects": [{"name": "센서 수집 펌웨어", "role": "통신 설계"}]}},
    "questions": [
        {"text": "센서 수집 펌웨어에서 맡은 역할을 설명해 주세요.", "intent": "역할 확인", "keep": [KEEP], "count": 1},
        {"text": "통신 프로토콜을 설계한 과정을 말씀해 주세요.", "count": 2},
    ],
}


async def test_fake_model_makes_the_asked_count_without_repeating_kept_ones(providers, blind):
    out = await GraphRunner(providers, blind).follow_ups_again(FollowUpRedoRequest.model_validate(REQUEST))
    assert [len(q.follow_ups) for q in out.questions] == [1, 2]
    assert KEEP not in out.questions[0].follow_ups
    assert len(set(out.questions[1].follow_ups)) == 2
    assert blind.check_obj([f for q in out.questions for f in q.follow_ups]) == []


async def test_drops_kept_repeated_banned_and_extra_ones_and_survives_a_failed_call(blind):
    answer = json.dumps({"items": [
        {"order": 1, "followUps": [KEEP, "센서 수집 펌웨어에서 맡은 역할을 설명해 주세요.", "아버지 직업은 무엇인가요?",
                                   "데이터가 빠질 때는 어떻게 했나요?", "넘치는 것"]},
        {"order": 9, "followUps": ["없는 질문의 것"]}]})
    req = FollowUpRedoRequest.model_validate(REQUEST)
    llm = ScriptedLLM([answer])
    out = (await build_follow_ups_again_graph(llm, blind).ainvoke({"request": req}))["response"]
    # 그대로 둘 것과 같은 것, 원래 질문과 같은 것, 금지 항목이 있는 것, 수를 넘는 것, 없는 질문의 것은 뺀다
    assert [q.follow_ups for q in out.questions] == [["데이터가 빠질 때는 어떻게 했나요?"], []]
    system, user = llm.chat.seen[0][0].content, llm.chat.seen[0][1].content
    assert "<task>briefing.follow_ups_again</task>" in system and "keep" in user and KEEP in user
    # 형식이 틀린 답 두 번이면 빈 배열로 돌려준다(질문 수는 그대로)
    failed = (await build_follow_ups_again_graph(ScriptedLLM(["x", "y"]), blind).ainvoke({"request": req}))["response"]
    assert [q.follow_ups for q in failed.questions] == [[], []]


def test_follow_ups_again_contract_shape(client):
    r = client.post("/internal/v1/briefings/follow-ups", json=REQUEST, headers=INTERNAL)
    assert r.status_code == 200
    body = r.json()
    assert set(body) == {"questions", "model"} and [set(q) for q in body["questions"]] == [{"followUps"}, {"followUps"}]
    assert [len(q["followUps"]) for q in body["questions"]] == [1, 2]


def test_follow_ups_again_auth_and_validation(client):
    assert client.post("/internal/v1/briefings/follow-ups", json=REQUEST).status_code == 401
    for bad in ({"questions": []}, {"track": "SENIOR"},
                {"questions": [{"text": "질문", "count": 0}]}, {"questions": [{"text": "", "count": 1}]}):
        r = client.post("/internal/v1/briefings/follow-ups", json={**REQUEST, **bad}, headers=INTERNAL)
        assert r.status_code == 400 and r.json()["code"] == "VALIDATION_FAILED"

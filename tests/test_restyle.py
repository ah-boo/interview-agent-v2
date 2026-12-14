"""만든 질문의 말투만 바꾸기(API 명세 4.1.2. 2026-12-15): 그래프와 REST 모양."""

from __future__ import annotations

import json

import pytest

from app.graphs.restyle import RestyleFailed, build_restyle_graph
from app.graphs.runner import GraphRunner
from app.schemas.internal import RestyleRequest
from tests.conftest import INTERNAL, ScriptedLLM

REQUEST = {
    "track": "NEW_GRAD", "interviewType": "PERSONALITY",
    "persona": {"name": "상황 가정형", "interviewStyle": "가상의 상황을 주고 어떻게 할지 묻는다.", "questionLength": "SHORT"},
    "questions": [
        {"text": "[전통형] 팀 과제에서 맡은 일을 말씀해 주세요.", "followUps": ["그렇게 판단한 근거는 무엇이었나요?"]},
        {"text": "갈등을 조정한 경험을 말씀해 주세요.", "followUps": []},
    ],
}


async def test_fake_model_keeps_count_and_order_and_swaps_the_persona_mark(providers, blind):
    out = await GraphRunner(providers, blind).restyle(RestyleRequest.model_validate(REQUEST))
    assert [q.text for q in out.questions] == ["[상황 가정형] 팀 과제에서 맡은 일을 말씀해 주세요.", "[상황 가정형] 갈등을 조정한 경험을 말씀해 주세요."]
    assert [len(q.follow_ups) for q in out.questions] == [1, 0]
    assert out.questions[0].follow_ups[0].startswith("[상황 가정형] ")


async def test_keeps_the_original_for_empty_or_banned_text_and_fails_on_a_wrong_count(blind):
    req = RestyleRequest.model_validate(REQUEST)
    answer = json.dumps({"items": [
        {"order": 1, "text": "아버지 직업은 무엇인가요?", "followUps": ["  왜   그렇게 판단했나요? "]},
        {"order": 2, "text": "", "followUps": []}]})
    llm = ScriptedLLM([answer])
    out = (await build_restyle_graph(llm, blind).ainvoke({"request": req}))["response"]
    assert [q.text for q in out.questions] == [REQUEST["questions"][0]["text"], REQUEST["questions"][1]["text"]]
    assert out.questions[0].follow_ups == ["왜 그렇게 판단했나요?"]
    system, user = llm.chat.seen[0][0].content, llm.chat.seen[0][1].content
    assert "<task>briefing.restyle</task>" in system and "상황 가정형" in user and "profile" not in user
    short = json.dumps({"items": [{"order": 1, "text": "질문", "followUps": []}, {"order": 2, "text": "질문", "followUps": []}]})
    with pytest.raises(RestyleFailed):
        await build_restyle_graph(ScriptedLLM([short]), blind).ainvoke({"request": req})


def test_restyle_contract_shape_and_errors(client):
    r = client.post("/internal/v1/briefings/restyle", json=REQUEST, headers=INTERNAL)
    assert r.status_code == 200
    body = r.json()
    assert set(body) == {"questions", "model"} and [set(q) for q in body["questions"]] == [{"text", "followUps"}] * 2
    assert client.post("/internal/v1/briefings/restyle", json=REQUEST).status_code == 401
    for bad in ({"questions": []}, {"persona": None}, {"questions": [{"text": "", "followUps": []}]}):
        r = client.post("/internal/v1/briefings/restyle", json={**REQUEST, **bad}, headers=INTERNAL)
        assert r.status_code == 400 and r.json()["code"] == "VALIDATION_FAILED"

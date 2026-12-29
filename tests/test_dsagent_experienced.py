"""들여온 새 Agent 코드(app/dsagent): 경력 사전 리포트 · 질문 (API 명세 18.5).

백엔드는 dsagent 의 mock_backend(예시 지원자 A-EXP-001), 모델은 fake 다. 신입과 다른 것만 본다:
사전 리포트가 면접 종류 하나만 만드는 것, 질문마다 붙는 첫 질문 지수, 경력 유형 검사.
키 · 오류 모양 · 블라인드의 공통 길은 tests/test_dsagent_new_grad.py 가 본다.
"""

from __future__ import annotations

from typing import Any

import pytest

from app.dsagent import mock_backend
from app.dsagent.llm import GAP
from tests.test_dsagent_new_grad import EXISTING, KEY, _ByTask, _client_with

EXPERIENCED = "A-EXP-001"


def _body(**extra: Any) -> dict:
    return {"applicant_id": EXPERIENCED, "detail_type": "CORP_CAREER", "interview_type": "JOB", **extra}


@pytest.fixture(autouse=True)
def _clean_mock():
    mock_backend.reset()


# ---------- 흐름(fake 모델) ----------

def test_pre_report_makes_only_the_requested_interview_type(client):
    r = client.post("/experienced/pre_report", json=_body(), headers=KEY)
    assert r.status_code == 200, r.text
    body = r.json()
    assert "reports" not in body  # 신입과 달리 한 건을 감싸지 않고 준다
    assert (body["applicant_id"], body["interview_type"], body["used_jd"]) == (EXPERIENCED, "JOB", True)
    assert body["generation_key"] == {"applicant_type": "EXPERIENCED", "detail_type": "CORP_CAREER", "interview_type": "JOB"}
    assert body["key_careers"][0]["title"] and body["key_careers"][0]["evidence"]
    priorities = [item["priority"] for item in body["verification_items"]]
    assert priorities and priorities == sorted(priorities)
    assert "GET /jobs/JOB-SW/jd" in mock_backend.calls

    # HR면접(PERSONALITY)은 JD 를 읽지 않는다
    mock_backend.reset()
    r = client.post("/experienced/pre_report", json=_body(interview_type="PERSONALITY"), headers=KEY)
    assert (r.status_code, r.json()["interview_type"], r.json()["used_jd"]) == (200, "PERSONALITY", False)
    assert not [call for call in mock_backend.calls if "/jd" in call]


def test_pre_questions_have_first_question_index_and_persona_versions(client):
    r = client.post("/experienced/pre_questions", json=_body(), headers=KEY)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] in ("OK", "SHORT") and body["used_jd"] is True
    assert [q["order"] for q in body["questions"]] == list(range(1, len(body["questions"]) + 1))
    for q in body["questions"]:
        assert q["question"] and q["rationale"] and q["evaluation_guide"]
        assert 0 <= q["first_question_index"]["score"] <= 100 and q["first_question_index"]["reason"]
        assert [v["persona_id"] for v in q["persona_versions"]] == ["P-TECH", "P-CULTURE"]
    # fake 는 순서대로 90, 80, … 을 준다: 지수가 질문의 order 로 제자리에 붙는다
    assert [q["first_question_index"]["score"] for q in body["questions"]] == [90 - 10 * i for i in range(len(body["questions"]))]
    assert [s["status"] for s in body["persona_statuses"]] == ["OK", "OK"]


def test_regenerate_and_persona_only(client):
    r = client.post("/experienced/regenerate_question", json=_body(questions=EXISTING, target_question_id="Q-2"), headers=KEY)
    assert r.status_code == 200, r.text
    q = r.json()["question"]
    assert (q["order"], q["question"]) == (2, "(재생성) 팀원과 생각이 달랐던 적이 있나요?")
    assert 0 <= q["first_question_index"]["score"] <= 100 and len(q["persona_versions"]) == 2  # 신입에는 없는 칸

    r = client.post("/experienced/regenerate_follow_up", headers=KEY,
                    json=_body(questions=EXISTING, target_question_id="Q-1", target_follow_up_order=2))
    assert r.status_code == 200, r.text
    assert (r.json()["follow_up_id"], r.json()["text"]) == ("F-1-2", "(재생성) 그중 본인이 직접 한 일은 무엇인가요?")

    r = client.post("/experienced/persona_questions", json=_body(questions=EXISTING), headers=KEY)
    assert r.status_code == 200, r.text
    assert [(x["question_id"], len(x["persona_versions"])) for x in r.json()["questions"]] == [("Q-1", 2), ("Q-2", 2)]


# ---------- 키와 오류 ----------

def test_key_and_errors(client):
    assert client.post("/experienced/pre_report", json=_body(), headers={}).status_code == 401
    # 경력 경로에 신입 유형을 보내면 422, 면접 종류가 빠지면 400(신입 사전 리포트는 면접 종류를 받지 않는다)
    r = client.post("/experienced/pre_report", json=_body(detail_type="OPEN_RECRUIT"), headers=KEY)
    assert (r.status_code, r.json()["code"]) == (422, "INVALID_TYPE_COMBINATION")
    r = client.post("/experienced/pre_report", json={"applicant_id": EXPERIENCED, "detail_type": "CORP_CAREER"}, headers=KEY)
    assert (r.status_code, r.json()["code"]) == (400, "VALIDATION_FAILED")
    # 신입 지원자를 경력 경로로 물으면 없는 지원자다
    r = client.post("/experienced/pre_report", json=_body(applicant_id="A-NEW-001"), headers=KEY)
    assert (r.status_code, r.json()["code"]) == (404, "NOT_FOUND")
    # 들여오지 않은 면접 뒤 리포트 경로는 없다
    assert client.post("/experienced/evaluation_report", json={"interview_id": "I-EXP-001"}, headers=KEY).status_code == 404


# ---------- 첫 질문 지수와 블라인드(실제 호출 길) ----------

_QUESTIONS = {"questions": [
    {"question": "결제 플랫폼 응답 시간을 어떻게 줄였나요?", "rationale": "근무 경력", "follow_ups": ["측정은 어떻게 했나요?"]},
    {"question": "파트 리더로 무엇을 했나요?", "rationale": "근무 경력", "follow_ups": []},
]}
_PERSONA = {"items": [{"question_id": "1", "question": "응답 시간 개선을 설명해 주세요.", "follow_ups": ["측정 방법은요?"]},
                      {"question_id": "2", "question": "리더 역할을 설명해 주세요.", "follow_ups": []}]}


def test_missing_first_question_index_fails_the_whole_call(settings, providers):
    # 지수가 질문 하나라도 빠지면 그 호출 전체가 실패다(백엔드가 다시 시도한다. API 명세 18.5)
    llm = _ByTask({"QuestionsOutput": _QUESTIONS, "PersonaOutput": _PERSONA,
                   "FirstQuestionIndexOutput": {"items": [{"order": 1, "score": 80, "reason": "경험으로 시작하기 쉽다"}]}})
    with _client_with(settings, providers, llm) as c:
        r = c.post("/experienced/pre_questions", json=_body(), headers=KEY)
    assert (r.status_code, r.json()["code"]) == (502, "INVALID_LLM_OUTPUT")
    assert "결제" not in r.text


def test_applicant_pk_and_banned_reason_do_not_get_through(settings, providers, blind, monkeypatch):
    # 경력도 JD 의 job_id 가 지원자 pk 와 같은 값이다(API 명세 18.5): 지시문에 pk 가 실리면 안 된다
    monkeypatch.setitem(mock_backend.GET_RESPONSES[f"/applicants/{EXPERIENCED}"], "job_id", EXPERIENCED)
    monkeypatch.setitem(mock_backend.GET_RESPONSES, f"/jobs/{EXPERIENCED}/jd",
                        {**mock_backend.GET_RESPONSES["/jobs/JOB-SW/jd"], "job_id": EXPERIENCED})
    index = {"items": [{"order": 1, "score": 80, "reason": "경험으로 시작하기 쉽다"},
                       {"order": 2, "score": 55, "reason": "배경 설명이 먼저 필요하다"}]}
    llm = _ByTask({"QuestionsOutput": _QUESTIONS, "PersonaOutput": _PERSONA, "FirstQuestionIndexOutput": index})
    with _client_with(settings, providers, llm) as c:
        r = c.post("/experienced/pre_questions", json=_body(), headers=KEY)
    assert r.status_code == 200, r.text
    assert [q["first_question_index"]["score"] for q in r.json()["questions"]] == [80, 55]
    assert f"GET /jobs/{EXPERIENCED}/jd" in mock_backend.calls
    assert all(EXPERIENCED not in str(m.content) for seen in llm.chat.seen for m in seen)
    assert blind.check_obj(r.json()) == []

    # 지수의 까닭에 금지 항목이 들면 그 지수는 버려지고, 지수가 빠진 것이 되어 호출이 실패한다(다시 시도로 넘어간다)
    index["items"][1]["reason"] = "결혼 여부를 먼저 물어야 한다"
    llm = _ByTask({"QuestionsOutput": _QUESTIONS, "PersonaOutput": _PERSONA, "FirstQuestionIndexOutput": index})
    with _client_with(settings, providers, llm) as c:
        r = c.post("/experienced/pre_questions", json=_body(), headers=KEY)
    assert (r.status_code, r.json()["code"]) == (502, "INVALID_LLM_OUTPUT")
    assert "결혼" not in r.text


def test_gap_months_rule_is_sent_only_with_the_applicant(settings, providers):
    # 병역은 AI 에 보내지 않는데 공백 계산에는 들어간다: 날짜와 견줘 "이력이 맞지 않는다"고 쓰지 않게 한다. 병역 이야기는 규칙에도 없다
    llm = _ByTask({"QuestionsOutput": _QUESTIONS, "PersonaOutput": _PERSONA, "FirstQuestionIndexOutput": {"items": [
        {"order": 1, "score": 80, "reason": "경험으로 시작하기 쉽다"}, {"order": 2, "score": 55, "reason": "배경 설명이 먼저 필요하다"}]}})
    with _client_with(settings, providers, llm) as c:
        assert c.post("/experienced/pre_questions", json=_body(), headers=KEY).status_code == 200
    systems = [str(m[0].content) for m in llm.chat.seen]
    assert all(GAP in s for s in systems if '"title": "QuestionsOutput"' in s)
    assert any(GAP in s for s in systems) and not all(GAP in s for s in systems)
    assert not any(word in GAP for word in ("병역", "군 복무", "군복무"))


def test_long_months_are_sent_as_years_and_raw_values_are_not_copied(settings, providers, monkeypatch):
    profile = mock_backend.GET_RESPONSES[f"/applicants/{EXPERIENCED}"]["profile"]
    monkeypatch.setitem(profile, "시스템 계산", {"총 경력(개월)": 179, "최대 공백 기간(개월)": 24, "졸업 후 경과(개월)": 11})
    llm = _ByTask({"CareerSummaryOutput": {"headline": "한 줄", "items": []}})
    with _client_with(settings, providers, llm) as c:
        assert c.post("/experienced/career_summary", json={"applicant_id": EXPERIENCED}, headers=KEY).status_code == 200
    system, user = (str(m.content) for m in llm.chat.seen[0][:2])
    assert '"총 경력(개월)": "14년 11개월"' in user and '"최대 공백 기간(개월)": "2년"' in user and '"졸업 후 경과(개월)": 11' in user
    assert "'Y' · 'N' 은 뜻으로 풀고" in system
    # 인용 · 이름표 · 항목 이름은 글자가 달라지면 코드가 뺀다. 풀어 쓰라는 규칙이 여기에 걸리면 안 된다
    assert "인용(quote · quotes)과 그 위치(source), 이름표(label), 항목 이름(item_name)" in system


def test_generation_setting_takes_up_to_twenty_questions():
    """경력은 질문을 20개까지 만든다(2026-12-29). 들여온 schemas/backend_data.py 의 위 끝을 20 으로 고친 것을 지킨다."""
    from pydantic import ValidationError

    from app.dsagent.schemas.backend_data import GenerationSetting

    assert GenerationSetting(max_questions=20).max_questions == 20
    with pytest.raises(ValidationError):
        GenerationSetting(max_questions=21)

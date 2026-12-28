"""학력 · 경력 요약 (app/dsagent/career_summary.py. API 명세 18.7). 백엔드는 mock_backend, 모델은 fake 다."""

from __future__ import annotations

import pytest

from app.dsagent import mock_backend
from tests.test_dsagent_new_grad import _ByTask, _client_with

KEY = {"X-API-Key": "dev-internal-key"}


@pytest.fixture(autouse=True)
def _clean_mock():
    mock_backend.reset()


@pytest.mark.parametrize(
    ("path", "applicant", "labels"),
    [
        ("/new_grad/career_summary", "A-NEW-001", ["경력", "대내외활동"]),
        ("/experienced/career_summary", "A-EXP-001", ["근무경력", "연구경력"]),
    ],
)
def test_one_headline_and_only_allowed_lines(client, path, applicant, labels):
    response = client.post(path, json={"applicant_id": applicant}, headers=KEY)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["applicant_id"] == applicant and body["headline"]
    # fake 답에 끼워 둔 "학력" 줄과 빈 줄은 빠지고, 거꾸로 온 줄은 이름표 순서로 모인다
    assert [item["label"] for item in body["items"]] == labels
    # 지원자 조회 하나만 읽는다(면접 종류 · JD · 질문 유형은 보지 않는다)
    assert [call for call in mock_backend.calls if "prompts" not in call] == [f"GET /applicants/{applicant}"]


def test_key_and_errors(client):
    body = {"applicant_id": "A-EXP-001"}
    assert client.post("/experienced/career_summary", json=body).status_code == 401
    # 신입 경로에 경력 지원자: 백엔드 조회가 없다고 답한다
    assert client.post("/new_grad/career_summary", json=body, headers=KEY).status_code == 404
    missing = client.post("/experienced/career_summary", json={**body, "applicant_id": "NOPE"}, headers=KEY)
    assert missing.status_code == 404


# ---------- 검수와 블라인드(답을 정해 주는 모델로 실제 호출 길) ----------

def _line(label: str, text: str) -> dict:
    return {"label": label, "text": text}


def test_review_keeps_six_allowed_lines_and_never_sends_the_previous_interview(settings, providers, blind, monkeypatch):
    profile = mock_backend.GET_RESPONSES["/applicants/A-EXP-001"]["profile"]
    monkeypatch.setitem(profile, "앞선 기술면접 결과", {"강점": "꼼꼼하다는 평가"})
    monkeypatch.setitem(profile, "가족사항", "삼 남매 중 첫째")
    llm = _ByTask({"CareerSummaryOutput": {"items": [
        _line("연구경력", "연구 1"), _line(" 근무경력 ", "근무 1"), _line("수상경력", "빠질 줄"),
        _line("근무경력", "결혼 뒤 옮긴 회사"), _line("근무경력", "근무 2"), _line("근무경력", "근무 3"),
        _line("근무경력", "근무 4"), _line("근무경력", "근무 5"), _line("근무경력", "근무 6"),
    ]}})
    with _client_with(settings, providers, llm) as c:
        r = c.post("/experienced/career_summary", json={"applicant_id": "A-EXP-001"}, headers=KEY)
    assert r.status_code == 200, r.text
    body = r.json()
    # 한 줄 요약 없이 줄만 온 답도 받는다. 금지 항목이 든 줄 · 없는 이름표의 줄은 빠지고, 여섯 줄을 이름표끼리 모은다
    assert body["headline"] == ""
    assert [item["text"] for item in body["items"]] == ["근무 1", "근무 2", "근무 3", "근무 4", "근무 5", "연구 1"]
    assert blind.check_obj(body) == []
    user = str(llm.chat.seen[0][1].content)
    assert "꼼꼼하다는 평가" not in user and "가족사항" not in user and "A-EXP-001" not in user


def test_new_grad_label_written_as_the_source_name_is_accepted_and_an_empty_answer_is_an_error(settings, providers):
    llm = _ByTask({"CareerSummaryOutput": {"headline": "한 줄", "items": [_line("경력사항", "인턴 한 줄")]}})
    with _client_with(settings, providers, llm) as c:
        r = c.post("/new_grad/career_summary", json={"applicant_id": "A-NEW-001"}, headers=KEY)
    assert r.json()["items"] == [_line("경력", "인턴 한 줄")]

    empty = _ByTask({"CareerSummaryOutput": {"headline": " ", "items": [_line("학력", "빠질 줄")]}})
    with _client_with(settings, providers, empty) as c:
        r = c.post("/new_grad/career_summary", json={"applicant_id": "A-NEW-001"}, headers=KEY)
    assert (r.status_code, r.json()["code"]) == (502, "EMPTY_RESULT")

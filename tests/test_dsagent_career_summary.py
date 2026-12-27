"""학력 · 경력 요약 (app/dsagent/career_summary.py. API 명세 18.7). 백엔드는 mock_backend, 모델은 fake 다."""

from __future__ import annotations

import pytest

from app.dsagent import mock_backend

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

"""들여온 새 Agent 코드(app/dsagent): 신입 사전 리포트 · 질문 (API 명세 18장).

백엔드는 dsagent 의 mock_backend(예시 지원자 A-NEW-001), 모델은 fake 다.
블라인드와 오류 메시지는 답을 정해 주는 모델(_ByTask)로 실제 호출 길을 지나게 해서 본다.
"""

from __future__ import annotations

import dataclasses
import json
from typing import Any

import pytest
from fastapi.testclient import TestClient
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage
from langchain_core.outputs import ChatGeneration, ChatResult

from app.container import Container
from app.dsagent import mock_backend
from app.main import create_app
from app.providers.base import LLMProvider, RoleConfig

KEY = {"X-API-Key": "dev-internal-key"}
NEW_GRAD = "A-NEW-001"
EXISTING = [
    {
        "question_id": "Q-1",
        "order": 1,
        "question_type_code": "ACHIEVEMENT",
        "question": "동아리 회장으로 일정이 밀렸을 때 어떻게 하셨나요?",
        "follow_ups": [
            {"follow_up_id": "F-1-1", "text": "역할은 어떤 기준으로 다시 나눴나요?"},
            {"follow_up_id": "F-1-2", "text": "그중 본인이 직접 한 일은 무엇인가요?"},
        ],
    },
    {"question_id": "Q-2", "order": 2, "question": "팀원과 생각이 달랐던 적이 있나요?", "follow_ups": []},
]


def _body(**extra: Any) -> dict:
    return {"applicant_id": NEW_GRAD, "detail_type": "OPEN_RECRUIT", "interview_type": "PERSONALITY", **extra}


@pytest.fixture(autouse=True)
def _clean_mock():
    mock_backend.reset()


class _ByTaskModel(BaseChatModel):
    """지시문 끝의 JSON 스키마 이름(답의 모양)을 보고 정해 둔 답을 준다. 동시에 불려도 순서를 타지 않는다."""

    answers: dict[str, str] = {}
    seen: list[list[BaseMessage]] = []

    @property
    def _llm_type(self) -> str:
        return "by-task"

    def _generate(self, messages: list[BaseMessage], stop: Any = None, run_manager: Any = None,
                  **kwargs: Any) -> ChatResult:
        self.seen.append(messages)
        system = str(messages[0].content)
        text = next((answer for name, answer in self.answers.items() if f'"title": "{name}"' in system), "답 없음")
        return ChatResult(generations=[ChatGeneration(message=AIMessage(content=text))])


class _ByTask(LLMProvider):
    def __init__(self, answers: dict[str, Any]) -> None:
        super().__init__(RoleConfig(role="llm.test", impl="by-task", model="by-task", max_retries=0))
        self.chat = _ByTaskModel(answers={k: v if isinstance(v, str) else json.dumps(v, ensure_ascii=False)
                                          for k, v in answers.items()}, seen=[])

    def chat_model(self) -> BaseChatModel:
        return self.chat


def _client_with(settings, providers, llm: LLMProvider) -> TestClient:
    container = Container(settings, providers=dataclasses.replace(providers, llm_quality=llm))
    return TestClient(create_app(container=container))


# ---------- 흐름(fake 모델) ----------

def test_pre_report_makes_every_interview_type(client):
    r = client.post("/new_grad/pre_report", json={"applicant_id": NEW_GRAD, "detail_type": "OPEN_RECRUIT"}, headers=KEY)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["applicant_id"] == NEW_GRAD
    assert [(x["interview_type"], x["used_jd"]) for x in body["reports"]] == [("PERSONALITY", False), ("JOB", True)]
    for report in body["reports"]:
        assert report["generation_key"]["detail_type"] == "OPEN_RECRUIT"
        assert report["key_careers"][0]["title"] and report["key_careers"][0]["evidence"]
        priorities = [item["priority"] for item in report["verification_items"]]
        assert priorities and priorities == sorted(priorities)  # fake 는 거꾸로 준다: 검수가 다시 정렬한다
    assert "GET /jobs/JOB-SW/jd" in mock_backend.calls

    # 질문 유형이 없는 면접 종류는 건너뛴다(예시: 인턴은 JOB 이 없다)
    r = client.post("/new_grad/pre_report", json={"applicant_id": NEW_GRAD, "detail_type": "INTERN"}, headers=KEY)
    assert [x["interview_type"] for x in r.json()["reports"]] == ["PERSONALITY"]


def test_pre_questions_with_persona_versions(client):
    r = client.post("/new_grad/pre_questions", json=_body(interview_type="JOB"), headers=KEY)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] in ("OK", "SHORT") and body["used_jd"] is True
    assert [q["order"] for q in body["questions"]] == list(range(1, len(body["questions"]) + 1))
    for q in body["questions"]:
        assert q["question"] and q["rationale"] and q["evaluation_guide"] and q["question_type_code"]
        assert 1 <= len(q["follow_ups"]) <= 4  # fake 는 설정보다 2개 더 준다: 검수가 자른다
        assert [v["persona_id"] for v in q["persona_versions"]] == ["P-TECH", "P-CULTURE"]
        assert len(q["persona_versions"][0]["follow_ups"]) == len(q["follow_ups"])
    assert [s["status"] for s in body["persona_statuses"]] == ["OK", "OK"]


def test_regenerate_and_persona_only(client):
    r = client.post("/new_grad/regenerate_question", json=_body(questions=EXISTING, target_question_id="Q-2"), headers=KEY)
    assert r.status_code == 200, r.text
    q = r.json()["question"]
    assert (q["order"], q["question"]) == (2, "(재생성) 팀원과 생각이 달랐던 적이 있나요?")
    assert "first_question_index" not in q and len(q["persona_versions"]) == 2

    r = client.post("/new_grad/regenerate_follow_up", headers=KEY,
                    json=_body(questions=EXISTING, target_question_id="Q-1", target_follow_up_order=2))
    assert r.status_code == 200, r.text
    assert (r.json()["follow_up_id"], r.json()["text"]) == ("F-1-2", "(재생성) 그중 본인이 직접 한 일은 무엇인가요?")
    assert len(r.json()["persona_versions"]) == 2

    r = client.post("/new_grad/persona_questions", json=_body(questions=EXISTING), headers=KEY)
    assert r.status_code == 200, r.text
    assert [(x["question_id"], len(x["persona_versions"])) for x in r.json()["questions"]] == [("Q-1", 2), ("Q-2", 2)]
    assert r.json()["questions"][0]["persona_versions"][0]["question"] == f"[기술 심층형] {EXISTING[0]['question']}"


# ---------- 키와 오류 ----------

def test_key_and_errors(client):
    body = {"applicant_id": NEW_GRAD, "detail_type": "OPEN_RECRUIT"}
    for headers in ({}, {"X-API-Key": "wrong"}):
        r = client.post("/new_grad/pre_report", json=body, headers=headers)
        assert (r.status_code, r.json()["code"]) == (401, "UNAUTHORIZED")
    assert client.post("/new_grad/pre_report", json=body, headers={"X-Internal-Key": "dev-internal-key"}).status_code == 200
    # 옛 경로도 두 헤더를 받는다
    assert client.get("/internal/v1/stats", headers=KEY).status_code == 200

    r = client.post("/new_grad/pre_report", json={**body, "detail_type": "CORP_CAREER"}, headers=KEY)
    assert (r.status_code, r.json()["code"], r.json()["details"]) == (422, "INVALID_TYPE_COMBINATION", {})
    r = client.post("/new_grad/pre_report", json={**body, "applicant_id": "없는-지원자"}, headers=KEY)
    assert (r.status_code, r.json()["code"]) == (404, "NOT_FOUND")
    r = client.post("/new_grad/pre_report", json={"applicant_id": NEW_GRAD}, headers=KEY)
    assert (r.status_code, r.json()["code"]) == (400, "VALIDATION_FAILED")
    r = client.post("/new_grad/regenerate_question", json=_body(questions=EXISTING, target_question_id="Q-9"), headers=KEY)
    assert (r.status_code, r.json()["code"]) == (422, "TARGET_NOT_FOUND")


# ---------- 블라인드와 오류 메시지(실제 호출 길) ----------

def test_blind_filters_input_and_drops_banned_output(settings, providers, blind, monkeypatch):
    profile = mock_backend.GET_RESPONSES[f"/applicants/{NEW_GRAD}"]["profile"]
    monkeypatch.setitem(profile, "가족사항", "삼 남매 중 첫째")
    monkeypatch.setitem(profile, "에세이", "동아리 회장을 맡았습니다. 부모님의 권유로 지원했습니다.")
    llm = _ByTask({
        "QuestionsOutput": {"questions": [
            {"question": "동아리 회장으로 무엇을 했나요?", "rationale": "대내외활동",
             "follow_ups": ["가장 어려웠던 일은 무엇인가요?", "부모님은 뭐라고 하셨나요?"]},
            {"question": "결혼 계획이 있으신가요?", "rationale": "근거 없음", "follow_ups": []},
        ]},
        "PersonaOutput": {"items": [{"question_id": "1", "question": "회장 일을 설명해 주세요.",
                                     "follow_ups": ["어려웠던 일은요?"]}]},
    })
    with _client_with(settings, providers, llm) as c:
        r = c.post("/new_grad/pre_questions", json=_body(), headers=KEY)
    assert r.status_code == 200, r.text
    body = r.json()

    # 결과: 금지 항목이 든 질문과 꼬리질문은 빠진다
    assert [q["question"] for q in body["questions"]] == ["동아리 회장으로 무엇을 했나요?"]
    assert body["questions"][0]["follow_ups"] == ["가장 어려웠던 일은 무엇인가요?"]
    assert body["status"] == "SHORT" and len(body["questions"][0]["persona_versions"]) == 2
    assert blind.check_obj(body) == []

    # 넣기 전: 금지 키는 지우고 금지 항목이 든 문장은 가린다. 우리 규칙과 JSON 스키마가 지시문 끝에 붙는다
    system, user = (str(m.content) for m in llm.chat.seen[0])
    assert "가족사항" not in user and "부모님" not in user
    assert all(NEW_GRAD not in str(m.content) for seen in llm.chat.seen for m in seen)  # 지원자 pk(접수번호)는 AI 에 가지 않는다
    assert "동아리 회장을 맡았습니다." in user and blind.mask in user
    assert "가린 자리다" in system and '"title": "QuestionsOutput"' in system


def test_applicant_pk_in_jd_does_not_reach_the_model(settings, providers, monkeypatch):
    # 신입은 JD 의 job_id 가 지원자 pk 와 같은 값이다(API 명세 18.1): 직무면접 지시문에 pk 가 실리면 안 된다
    monkeypatch.setitem(mock_backend.GET_RESPONSES[f"/applicants/{NEW_GRAD}"], "job_id", NEW_GRAD)
    monkeypatch.setitem(mock_backend.GET_RESPONSES, f"/jobs/{NEW_GRAD}/jd",
                        {**mock_backend.GET_RESPONSES["/jobs/JOB-SW/jd"], "job_id": NEW_GRAD})
    llm = _ByTask({
        "QuestionsOutput": {"questions": [{"question": "어떤 도구를 만들었나요?", "rationale": "대내외활동", "follow_ups": []}]},
        "PersonaOutput": {"items": [{"question_id": "1", "question": "만든 도구를 설명해 주세요.", "follow_ups": []}]},
    })
    with _client_with(settings, providers, llm) as c:
        r = c.post("/new_grad/pre_questions", json=_body(interview_type="JOB"), headers=KEY)
    assert r.status_code == 200, r.text
    assert f"GET /jobs/{NEW_GRAD}/jd" in mock_backend.calls
    users = [str(m.content) for seen in llm.chat.seen for m in seen]
    assert any("[지원 직무 JD]" in u for u in users)  # JD 는 실제로 들어갔다
    assert all(NEW_GRAD not in u for u in users)


def test_jd_with_only_a_title_is_sent_as_no_jd(settings, providers, monkeypatch):
    # 맞는 JD 가 없으면 백엔드는 직무 이름만 준다: 빈 JD 를 넣지 않고 직무 이름과 "JD 이야기를 쓰지 않는다"만 넣는다
    job_id = mock_backend.GET_RESPONSES[f"/applicants/{NEW_GRAD}"]["job_id"]
    monkeypatch.setitem(mock_backend.GET_RESPONSES, f"/jobs/{job_id}/jd", {
        "job_id": job_id, "title": "회로설계", "responsibilities": "", "requirements": "", "preferred": "", "introduction": ""})
    llm = _ByTask({
        "QuestionsOutput": {"questions": [{"question": "어떤 도구를 만들었나요?", "rationale": "대내외활동", "follow_ups": []}]},
        "PersonaOutput": {"items": [{"question_id": "1", "question": "만든 도구를 설명해 주세요.", "follow_ups": []}]},
    })
    with _client_with(settings, providers, llm) as c:
        r = c.post("/new_grad/pre_questions", json=_body(interview_type="JOB"), headers=KEY)
    assert r.status_code == 200, r.text
    system, user = next((str(m[0].content), str(m[1].content)) for m in llm.chat.seen if '"title": "QuestionsOutput"' in str(m[0].content))
    assert "[지원 직무 JD]" not in user and user.endswith("[지원 직무 · 부서]\n회로설계")
    assert "JD 라는 말도 결과에 쓰지 않는다" in system


def test_masked_marks_lose_their_brackets_in_the_result(settings, providers):
    # 옮기지 말라고 해도 모델이 가린 표시를 옮긴다. 지우면 조사만 남으므로 괄호만 벗긴다. 자료의 다른 괄호는 그대로다
    llm = _ByTask({
        "QuestionsOutput": {"questions": [
            {"question": "[학교]에서 맡은 연구를 설명해 주세요.", "rationale": "연구경력 > [학교] 회로 연구실, [학술지] 1편",
             "follow_ups": ["[지원자]님이 직접 한 부분은 무엇인가요?"]}]},
        "PersonaOutput": {"items": [{"question_id": "1", "question": "[학교] 연구를 말씀해 주세요.", "follow_ups": []}]},
    })
    with _client_with(settings, providers, llm) as c:
        r = c.post("/new_grad/pre_questions", json=_body(), headers=KEY)
    q = r.json()["questions"][0]
    assert q["question"] == "학교에서 맡은 연구를 설명해 주세요."
    assert q["rationale"] == "연구경력 > 학교 회로 연구실, [학술지] 1편"
    assert q["follow_ups"] == ["지원자님이 직접 한 부분은 무엇인가요?"]
    assert "[학교]" not in r.text and "[지원자]" not in r.text


def test_backend_answer_in_wrong_shape_is_502_without_values(client, monkeypatch, caplog):
    # 백엔드가 준 값의 모양이 어긋나면 500 이 아니라 502 로 답하고, 받은 값(지원자 글)은 답에도 로그에도 싣지 않는다
    monkeypatch.setitem(mock_backend.GET_RESPONSES[f"/applicants/{NEW_GRAD}"], "attachments", [{"text": "자기소개서 비밀 글"}])
    with caplog.at_level("WARNING"):
        r = client.post("/new_grad/pre_report", json={"applicant_id": NEW_GRAD, "detail_type": "OPEN_RECRUIT"}, headers=KEY)
    assert (r.status_code, r.json()["code"]) == (502, "BACKEND_REJECTED")
    assert "비밀" not in r.text and "비밀" not in caplog.text


def test_empty_internal_key_lets_nobody_in(settings, providers):
    settings.security = settings.security.model_copy(update={"internal_api_key": ""})
    with TestClient(create_app(container=Container(settings, providers=providers))) as c:
        for headers in ({}, {"X-API-Key": ""}):
            assert c.post("/new_grad/pre_report", json=_body(), headers=headers).status_code == 401


def test_error_message_has_no_model_text(settings, providers):
    with _client_with(settings, providers, _ByTask({"KeyCareerOutput": "지원자의 비밀 이야기(JSON 아님)",
                                                   "VerificationOutput": {"items": []}})) as c:
        r = c.post("/new_grad/pre_report", json={"applicant_id": NEW_GRAD, "detail_type": "INTERN"}, headers=KEY)
    assert (r.status_code, r.json()["code"]) == (502, "GENERATION_FAILED")
    assert "비밀" not in r.text and "StructuredOutputError" in r.json()["message"]

    # 답 전체가 한 건인데 금지 항목이 들었으면 쓰지 않는다
    with _client_with(settings, providers, _ByTask({"FollowUpRegenerateOutput": {"text": "결혼은 하셨나요?"}})) as c:
        r = c.post("/new_grad/regenerate_follow_up", headers=KEY,
                   json=_body(questions=EXISTING, target_question_id="Q-1", target_follow_up_order=1))
    assert (r.status_code, r.json()["code"]) == (502, "GENERATION_FAILED")
    assert "결혼" not in r.text


# ---------- 질문 유형마다 설정한 수만큼(2026-12-28. app/dsagent/per_type.py) ----------

def test_pre_questions_makes_the_set_count_for_every_type(client):
    r = client.post("/new_grad/pre_questions", json=_body(), headers=KEY)
    assert r.status_code == 200, r.text
    body = r.json()
    # 견본: 유형 3개 × 설정 3개. 우선순위가 높은 유형부터 3개씩
    codes = [q["question_type_code"] for q in body["questions"]]
    assert codes == ["CAREER_GAP"] * 3 + ["ACHIEVEMENT"] * 3 + ["COLLABORATION"] * 3
    assert [q["order"] for q in body["questions"]] == list(range(1, 10))
    assert body["status"] == "OK" and body["shortages"] == []


def test_short_types_come_back_with_the_reason(settings, providers):
    def q(code: str | None, text: str) -> dict:
        return {"question_type_code": code, "question": text, "rationale": "근거"}

    llm = _ByTask({
        "QuestionsOutput": {
            "questions": [q("ACHIEVEMENT", "성과 하나"), q("ETC", "모르는 유형"), q(None, "유형 없음")]
            + [q("CAREER_GAP", f"공백 {n}") for n in range(1, 5)],  # 4개: 설정(3)에서 자른다
            "shortages": [{"question_type_code": "ACHIEVEMENT", "reason": "지원자 정보에 수치로 적은 성과가 한 건뿐입니다."}],
        },
        "PersonaOutput": {"items": [{"question_id": str(n), "question": f"판 {n}"} for n in range(1, 5)]},
    })
    with _client_with(settings, providers, llm) as c:
        r = c.post("/new_grad/pre_questions", json=_body(), headers=KEY)
    assert r.status_code == 200, r.text
    body = r.json()

    assert [x["question"] for x in body["questions"]] == ["공백 1", "공백 2", "공백 3", "성과 하나"]  # 유형을 모르는 질문은 버린다
    assert body["status"] == "SHORT"
    assert body["target"] == 9  # 유형 3개 × 설정 3: 백엔드가 이 값으로 목표 수를 맞춘다
    assert body["shortages"] == [
        {"question_type_code": "ACHIEVEMENT", "question_type_name": "성과 검증", "made": 1, "target": 3,
         "reason": "지원자 정보에 수치로 적은 성과가 한 건뿐입니다."},
        {"question_type_code": "COLLABORATION", "question_type_name": "협업 경험", "made": 0, "target": 3,
         "reason": "이유가 적혀 있지 않습니다."},
    ]
    # 신입 전용 프롬프트(prompts/question/NEW_GRAD/default.md)로 물었다
    system = next(str(m[0].content) for m in llm.chat.seen if '"title": "QuestionsOutput"' in str(m[0].content))
    assert "질문 생성 유형마다 질문을 3개씩" in system and '"shortages"' in system


def test_type_written_loosely_still_counts_and_empty_reasons_do_not_fail(settings, providers):
    """모델이 유형 code 를 빈칸 · 소문자 · 유형 이름으로 적어도 그 유형으로 세고, 이유 칸이 비어 와도 질문을 버리지 않는다."""
    llm = _ByTask({
        "QuestionsOutput": {
            "questions": [
                {"question_type_code": " career_gap ", "question": "공백 하나", "rationale": "근거"},
                {"question_type_code": "성과 검증", "question": "성과 하나", "rationale": "근거"},
            ],
            "shortages": [
                {"question_type_code": "achievement ", "reason": "성과가 한 건뿐입니다."},
                {"question_type_code": None, "reason": None},
                {"question_type_code": "COLLABORATION", "reason": None},
            ],
        },
        "PersonaOutput": {"items": [{"question_id": str(n), "question": f"판 {n}"} for n in range(1, 3)]},
    })
    with _client_with(settings, providers, llm) as c:
        r = c.post("/new_grad/pre_questions", json=_body(), headers=KEY)
    assert r.status_code == 200, r.text
    body = r.json()

    assert [(x["question_type_code"], x["question"]) for x in body["questions"]] == [
        ("CAREER_GAP", "공백 하나"), ("ACHIEVEMENT", "성과 하나"),
    ]
    assert [(s["question_type_code"], s["made"], s["reason"]) for s in body["shortages"]] == [
        ("CAREER_GAP", 1, "이유가 적혀 있지 않습니다."),
        ("ACHIEVEMENT", 1, "성과가 한 건뿐입니다."),
        ("COLLABORATION", 0, "이유가 적혀 있지 않습니다."),
    ]


def test_shortages_may_come_as_null():
    from app.dsagent.per_type import PerTypeQuestionsOutput

    assert PerTypeQuestionsOutput.model_validate({"questions": [], "shortages": None}).shortages == []

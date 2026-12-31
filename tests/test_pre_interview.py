"""면접 전 엔드포인트: 사전 리포트, 사전 질문(페르소나별 버전 포함), 재생성, 페르소나 적용. (신입 /new_grad, 경력 /experienced)"""

from app import llm, mock_backend
from app.config import settings
from app.graphs.shared import steps
from app.schemas.backend_data import GenerationSetting, QuestionTypeRule
from app.schemas.llm_output import PersonaOutput, QuestionDraft, QuestionsOutput
from tests import fakes
from tests.conftest import REAL_GENERATE

NEW_GRAD = "A-NEW-001"  # 신입
EXPERIENCED = "A-EXP-001"  # 경력

# 화면에 있는 기존 질문 (재생성과 페르소나 적용은 이 목록을 요청 본문으로 받습니다)
EXISTING_QUESTIONS = [
    {
        "question_id": "Q-1",
        "order": 1,
        "question_type_code": "ACHIEVEMENT",
        "question": "결제 플랫폼 응답 시간을 40% 줄인 과정을 설명해 주세요.",
        "follow_ups": [
            {"follow_up_id": "F-1-1", "text": "개선 전후를 어떻게 측정하셨나요?"},
            {"follow_up_id": "F-1-2", "text": "그중 본인이 직접 한 일은 무엇인가요?"},
        ],
    },
    {
        "question_id": "Q-2",
        "order": 2,
        "question_type_code": "CAREER_GAP",
        "question": "A사 퇴사 후 B사 입사 전까지 어떤 일을 하셨나요?",
        "follow_ups": [{"text": "그 기간에 새로 익힌 것이 있나요?"}],  # 꼬리질문 pk가 없는 경우
    },
]


def experienced_body(**extra) -> dict:
    """경력 직무면접의 재생성·페르소나 적용 요청 본문"""
    body = {
        "applicant_id": EXPERIENCED,
        "detail_type": "CORP_CAREER",
        "interview_type": "JOB",
        "questions": EXISTING_QUESTIONS,
    }
    return {**body, **extra}


def new_grad_body(**extra) -> dict:
    body = {
        "applicant_id": NEW_GRAD,
        "detail_type": "OPEN_RECRUIT",
        "interview_type": "PERSONALITY",
        "questions": EXISTING_QUESTIONS,
    }
    return {**body, **extra}


def tasks_called() -> list[str]:
    return [task for task, _ in fakes.llm_calls]


# ---------------------------------------------------------------------------
# 신입 사전 리포트: 면접 유형을 받지 않고, 있는 유형을 모두 만든다
# ---------------------------------------------------------------------------


def test_신입_사전리포트는_있는_면접유형을_모두_만든다(client):
    response = client.post("/new_grad/pre_report", json={"applicant_id": NEW_GRAD, "detail_type": "OPEN_RECRUIT"})
    assert response.status_code == 200, response.text
    reports = response.json()["reports"]

    # 공채는 인성면접·직무면접이 둘 다 있음 → 리포트 2개 (인성 → 직무 순서)
    assert [report["interview_type"] for report in reports] == ["PERSONALITY", "JOB"]
    assert [report["used_jd"] for report in reports] == [False, True]  # JD는 직무면접 리포트에만
    for report in reports:
        assert report["generation_key"]["applicant_type"] == "NEW_GRAD"
        assert report["generation_key"]["detail_type"] == "OPEN_RECRUIT"
        assert report["key_careers"][0]["evidence"]
        assert [item["priority"] for item in report["verification_items"]] == [1, 2, 3]  # 우선순위순 정렬

    # 지원자 정보 1회, 질문 생성 유형은 면접 유형마다 1회씩, JD 1회
    assert sorted(mock_backend.calls) == [
        "GET /applicants/A-NEW-001",
        "GET /jobs/JOB-SW/jd",
        "GET /question-type-rules",
        "GET /question-type-rules",
    ]
    # 면접 유형마다 핵심 이력 1회 + 검증 내용 1회
    assert sorted(tasks_called()) == ["key_career", "key_career", "verification", "verification"]


def test_신입_사전리포트는_없는_면접유형을_건너뛴다(client):
    # Mock 백엔드는 "인턴은 직무면접이 없다"고 가정합니다 (질문 생성 유형이 빈 목록)
    response = client.post("/new_grad/pre_report", json={"applicant_id": NEW_GRAD, "detail_type": "INTERN"})
    assert response.status_code == 200, response.text
    reports = response.json()["reports"]

    assert [report["interview_type"] for report in reports] == ["PERSONALITY"]
    assert "GET /jobs/JOB-SW/jd" not in mock_backend.calls  # 직무면접이 없으니 JD도 조회하지 않음


def test_신입_핵심이력_프롬프트는_면접유형별로_다르다(client):
    client.post("/new_grad/pre_report", json={"applicant_id": NEW_GRAD, "detail_type": "OPEN_RECRUIT"})
    system_messages = [system for task, system, _ in fakes.llm_prompts if task == "key_career"]
    assert any("신입 인성면접" in system for system in system_messages)
    assert any("신입 직무면접" in system for system in system_messages)


# ---------------------------------------------------------------------------
# 경력 사전 리포트: 요청에서 받은 면접 유형 하나만 만든다
# ---------------------------------------------------------------------------


def test_경력_사전리포트_직무면접은_JD를_조회한다(client):
    response = client.post(
        "/experienced/pre_report",
        json={"applicant_id": EXPERIENCED, "detail_type": "CORP_CAREER", "interview_type": "JOB"},
    )
    assert response.status_code == 200, response.text
    body = response.json()

    assert body["used_jd"] is True
    assert body["generation_key"] == {
        "applicant_type": "EXPERIENCED",
        "detail_type": "CORP_CAREER",
        "interview_type": "JOB",
    }
    assert [item["priority"] for item in body["verification_items"]] == [1, 2, 3]
    assert sorted(mock_backend.calls) == [
        "GET /applicants/A-EXP-001",
        "GET /jobs/JOB-SW/jd",
        "GET /question-type-rules",
    ]
    assert sorted(tasks_called()) == ["key_career", "verification"]
    assert "경력 직무면접" in fakes.llm_prompts[0][1] or "경력 직무면접" in fakes.llm_prompts[1][1]


def test_경력_사전리포트_인성면접은_JD를_조회하지_않는다(client):
    response = client.post(
        "/experienced/pre_report",
        json={"applicant_id": EXPERIENCED, "detail_type": "CORP_CAREER", "interview_type": "PERSONALITY"},
    )
    assert response.status_code == 200, response.text
    assert response.json()["used_jd"] is False
    assert "GET /jobs/JOB-SW/jd" not in mock_backend.calls


# ---------------------------------------------------------------------------
# 유형 값 확인
# ---------------------------------------------------------------------------


def test_신입_엔드포인트에_경력의_상세유형을_보내면_거절한다(client):
    response = client.post("/new_grad/pre_report", json={"applicant_id": NEW_GRAD, "detail_type": "CORP_CAREER"})
    assert response.status_code == 422
    assert response.json()["code"] == "INVALID_TYPE_COMBINATION"


def test_경력_엔드포인트로_신입_지원자를_찾으면_404(client):
    # 지원자 정보 조회는 지원자 유형을 함께 보내므로, 유형이 다르면 찾지 못합니다
    response = client.post(
        "/experienced/pre_report",
        json={"applicant_id": NEW_GRAD, "detail_type": "CORP_CAREER", "interview_type": "JOB"},
    )
    assert response.status_code == 404
    assert response.json()["code"] == "NOT_FOUND"


# ---------------------------------------------------------------------------
# 사전 질문
# ---------------------------------------------------------------------------


def test_경력_사전질문은_첫질문지수까지_만든다(client):
    response = client.post(
        "/experienced/pre_questions",
        json={"applicant_id": EXPERIENCED, "detail_type": "CORP_CAREER", "interview_type": "JOB"},
    )
    assert response.status_code == 200, response.text
    body = response.json()

    assert body["status"] == "OK"
    assert len(body["questions"]) == 3  # 생성 설정의 질문 수
    for order, question in enumerate(body["questions"], start=1):
        assert question["order"] == order and question["priority"] == order
        assert question["rationale"] and question["evaluation_guide"]
        assert len(question["follow_ups"]) == 2  # 생성 설정의 꼬리질문 수로 잘림
        assert 0 <= question["first_question_index"]["score"] <= 100
    # 가짜 LLM은 유형마다 질문 하나씩을 줍니다 → 우선순위 순서로 정렬됨
    assert [question["question_type_code"] for question in body["questions"]] == [
        "CAREER_GAP",
        "ACHIEVEMENT",
        "COLLABORATION",
    ]
    assert "GET /generation-settings" in mock_backend.calls
    # 질문 1회 → 첫 질문 지수 1회 → 페르소나마다 1회
    assert tasks_called() == ["question", "first_question_index", "persona_question", "persona_question"]


def test_사전질문은_질문마다_페르소나별_버전을_함께_만든다(client):
    response = client.post(
        "/experienced/pre_questions",
        json={"applicant_id": EXPERIENCED, "detail_type": "CORP_CAREER", "interview_type": "JOB"},
    )
    body = response.json()

    assert "GET /personas" in mock_backend.calls  # 페르소나 pk를 받지 않고 전체 목록을 조회
    assert [(status["persona_id"], status["status"]) for status in body["persona_statuses"]] == [
        ("P-TECH", "OK"),
        ("P-CULTURE", "OK"),
    ]
    for question in body["questions"]:
        versions = question["persona_versions"]
        assert [version["persona_id"] for version in versions] == ["P-TECH", "P-CULTURE"]  # 페르소나 목록의 순서
        assert versions[0]["persona_name"] == "기술 심층형"
        assert versions[0]["question"] == f"[기술 심층형] {question['question']}"
        # 페르소나별 꼬리질문은 기본 꼬리질문과 개수와 순서가 같음
        assert versions[0]["follow_ups"] == [f"[기술 심층형] {text}" for text in question["follow_ups"]]
        assert question["first_question_index"]  # 첫 질문 지수도 그대로 있음


def test_사전질문의_페르소나_프롬프트는_면접유형에_따라_기준이_달라진다(client):
    for interview_type in ("PERSONALITY", "JOB"):
        client.post(
            "/new_grad/pre_questions",
            json={"applicant_id": NEW_GRAD, "detail_type": "OPEN_RECRUIT", "interview_type": interview_type},
        )
    system_messages = [system for task, system, _ in fakes.llm_prompts if task == "persona_question"]

    personality = [system for system in system_messages if "인성면접 질문입니다" in system]
    job = [system for system in system_messages if "직무면접 질문입니다" in system]
    assert len(personality) == 2 and len(job) == 2  # 면접 유형마다 페르소나 2개씩
    assert not any("직무면접 질문입니다" in system for system in personality)  # 다른 유형의 기준은 들어가지 않음


def break_persona(monkeypatch, persona_id: str) -> None:
    """가짜 LLM이 그 페르소나에 대해서만 짝이 맞지 않는 답(질문 0건)을 주게 합니다."""
    normal = fakes.ANSWER_MAKERS["persona_question"]

    def broken(v):
        return PersonaOutput(items=[]) if v["persona"].persona_id == persona_id else normal(v)

    monkeypatch.setitem(fakes.ANSWER_MAKERS, "persona_question", broken)


def test_한_페르소나가_실패해도_기본질문과_나머지_페르소나는_돌려준다(client, monkeypatch):
    break_persona(monkeypatch, "P-CULTURE")
    response = client.post(
        "/experienced/pre_questions",
        json={"applicant_id": EXPERIENCED, "detail_type": "CORP_CAREER", "interview_type": "JOB"},
    )
    assert response.status_code == 200, response.text
    body = response.json()

    statuses = {status["persona_id"]: status for status in body["persona_statuses"]}
    assert statuses["P-TECH"]["status"] == "OK" and statuses["P-TECH"]["error"] is None
    assert statuses["P-CULTURE"]["status"] == "FAILED" and "질문 id" in statuses["P-CULTURE"]["error"]

    assert len(body["questions"]) == 3  # 기본 질문은 그대로
    for question in body["questions"]:
        assert [version["persona_id"] for version in question["persona_versions"]] == ["P-TECH"]
    assert tasks_called().count("persona_question") == 3  # P-TECH 1회 + P-CULTURE 2회(한 번 더 시도)


def test_등록된_페르소나가_없으면_기본질문만_만든다(client, monkeypatch):
    monkeypatch.setitem(mock_backend.GET_RESPONSES, "/personas", [])
    response = client.post(
        "/new_grad/pre_questions",
        json={"applicant_id": NEW_GRAD, "detail_type": "OPEN_RECRUIT", "interview_type": "PERSONALITY"},
    )
    assert response.status_code == 200, response.text
    body = response.json()

    assert body["persona_statuses"] == []
    assert all(question["persona_versions"] == [] for question in body["questions"])
    assert tasks_called() == ["question"]


def make_drafts(*type_codes: str) -> QuestionsOutput:
    """질문 유형 코드를 받은 순서대로 질문 초안을 만듭니다. (가짜 LLM의 답)"""
    return QuestionsOutput(
        questions=[
            QuestionDraft(question_type_code=code, question=f"{code} 질문 {n}", rationale="근거")
            for n, code in enumerate(type_codes, start=1)
        ]
    )


def test_신입은_순위_묶음마다_설정한_수만큼_남긴다(client, monkeypatch):
    # 생성 설정의 질문 수는 3개, 묶음은 셋(순위 1 · 2 · 3). 묶음마다 3개까지만 남고, 유형을 알 수 없는 질문은 빠집니다
    answer = make_drafts(*["COLLABORATION"] * 3, *["CAREER_GAP"] * 4, "없는 유형", *["ACHIEVEMENT"] * 3)
    monkeypatch.setitem(fakes.ANSWER_MAKERS, "question", lambda v: answer)
    body = client.post(
        "/new_grad/pre_questions",
        json={"applicant_id": NEW_GRAD, "detail_type": "OPEN_RECRUIT", "interview_type": "PERSONALITY"},
    ).json()

    assert body["status"] == "OK"
    assert [question["question_type_code"] for question in body["questions"]] == (
        ["CAREER_GAP"] * 3 + ["ACHIEVEMENT"] * 3 + ["COLLABORATION"] * 3
    )
    assert [question["order"] for question in body["questions"]] == list(range(1, 10))


def test_신입은_한_묶음이라도_모자라면_SHORT(client, monkeypatch):
    answer = make_drafts(*["CAREER_GAP"] * 5, *["ACHIEVEMENT"] * 3, "COLLABORATION")
    monkeypatch.setitem(fakes.ANSWER_MAKERS, "question", lambda v: answer)
    body = client.post(
        "/new_grad/pre_questions",
        json={"applicant_id": NEW_GRAD, "detail_type": "OPEN_RECRUIT", "interview_type": "PERSONALITY"},
    ).json()
    assert body["status"] == "SHORT" and len(body["questions"]) == 7


def test_같은_순위의_유형들은_한_묶음으로_센다():
    rules = [QuestionTypeRule(code=c, name=c, priority=p) for c, p in [("A", 1), ("B", 1), ("C", 2)]]
    drafts = make_drafts("A", "B", "A", "C", "C").questions
    questions, status = steps.review_questions(rules, GenerationSetting(max_questions=2), drafts, per_group=True)
    assert [question.question_type_code for question in questions] == ["A", "B", "C", "C"]
    assert status == "OK"


def test_신입_질문_프롬프트는_묶음마다_만들라고_지시한다(client):
    client.post(
        "/new_grad/pre_questions",
        json={"applicant_id": NEW_GRAD, "detail_type": "OPEN_RECRUIT", "interview_type": "PERSONALITY"},
    )
    system = next(system for task, system, _ in fakes.llm_prompts if task == "question")
    assert "묶음마다 질문을 3개씩" in system and "모두 합하면 9개" in system
    assert "2순위 묶음: 성과 검증(ACHIEVEMENT)" in system


def test_상위_우선순위_유형만으로_총_질문수를_채울_수_있다(client, monkeypatch):
    # 생성 설정의 질문 수는 3개. LLM이 최상위 유형(CAREER_GAP, 우선순위 1)으로 4개를 만든 경우
    answer = make_drafts("CAREER_GAP", "CAREER_GAP", "CAREER_GAP", "CAREER_GAP")
    monkeypatch.setitem(fakes.ANSWER_MAKERS, "question", lambda v: answer)

    response = client.post(
        "/experienced/pre_questions",
        json={"applicant_id": EXPERIENCED, "detail_type": "CORP_CAREER", "interview_type": "PERSONALITY"},
    )
    body = response.json()

    assert body["status"] == "OK"
    assert [question["question_type_code"] for question in body["questions"]] == ["CAREER_GAP"] * 3
    assert [question["question"] for question in body["questions"]] == [
        "CAREER_GAP 질문 1",
        "CAREER_GAP 질문 2",
        "CAREER_GAP 질문 3",
    ]


def test_상위_유형으로_모자랄_때만_하위_유형의_질문이_남는다(client, monkeypatch):
    # LLM이 순서를 뒤섞어 줘도: 우선순위 1(CAREER_GAP) 2개 → 우선순위 2(ACHIEVEMENT) 1개 순으로 3개만 남고,
    # 우선순위 3(COLLABORATION)과 ACHIEVEMENT 의 두 번째 질문은 빠집니다
    answer = make_drafts("COLLABORATION", "ACHIEVEMENT", "CAREER_GAP", "ACHIEVEMENT", "CAREER_GAP")
    monkeypatch.setitem(fakes.ANSWER_MAKERS, "question", lambda v: answer)

    response = client.post(
        "/experienced/pre_questions",
        json={"applicant_id": EXPERIENCED, "detail_type": "CORP_CAREER", "interview_type": "PERSONALITY"},
    )
    questions = response.json()["questions"]

    assert [question["question"] for question in questions] == [
        "CAREER_GAP 질문 3",
        "CAREER_GAP 질문 5",
        "ACHIEVEMENT 질문 2",
    ]
    assert [question["order"] for question in questions] == [1, 2, 3]


def test_질문_프롬프트는_상위_우선순위부터_채우라고_지시한다(client):
    client.post(
        "/experienced/pre_questions",
        json={"applicant_id": EXPERIENCED, "detail_type": "CORP_CAREER", "interview_type": "PERSONALITY"},
    )
    system = next(system for task, system, _ in fakes.llm_prompts if task == "question")
    assert "한 유형에서 여러 개를 만들어도 됩니다" in system
    assert "다음 우선순위의 유형으로 내려갑니다" in system
    assert "only_when_short" not in system and "유형 하나에 질문 하나" not in system


def test_신입_사전질문은_꼬리질문은_있고_첫질문지수는_없다(client):
    response = client.post(
        "/new_grad/pre_questions",
        json={"applicant_id": NEW_GRAD, "detail_type": "OPEN_RECRUIT", "interview_type": "PERSONALITY"},
    )
    assert response.status_code == 200, response.text
    questions = response.json()["questions"]

    assert all(question["follow_ups"] for question in questions)  # 사전 꼬리질문은 신입·경력 모두
    assert all("first_question_index" not in question for question in questions)  # 항목 자체가 없음
    assert all(len(question["persona_versions"]) == 2 for question in questions)  # 페르소나별 버전은 신입도 만듦
    assert tasks_called() == ["question", "persona_question", "persona_question"]  # 첫 질문 지수 호출 없음


# ---------------------------------------------------------------------------
# 질문 한 건 재생성: 기존 질문은 요청 본문으로 받고, 대상 질문 하나만 새로 만든다
# ---------------------------------------------------------------------------


def test_경력_질문_재생성은_대상_질문_하나만_새로_만든다(client):
    response = client.post("/experienced/regenerate_question", json=experienced_body(target_question_id="Q-2"))
    assert response.status_code == 200, response.text
    body = response.json()
    question = body["question"]

    assert body["target_question_id"] == "Q-2" and body["used_jd"] is True
    assert question["question"] == "(재생성) A사 퇴사 후 B사 입사 전까지 어떤 일을 하셨나요?"
    # 순서, 우선순위, 질문 유형은 LLM의 답이 아니라 대상 질문의 값을 이어받음
    assert (question["order"], question["priority"], question["question_type_code"]) == (2, 2, "CAREER_GAP")
    assert len(question["follow_ups"]) == 2  # 생성 설정의 꼬리질문 수로 잘림
    assert question["rationale"] and question["evaluation_guide"]
    assert 0 <= question["first_question_index"]["score"] <= 100  # 경력은 첫 질문 지수도 다시 매김

    # 새 질문의 페르소나별 버전도 함께
    assert [version["persona_id"] for version in question["persona_versions"]] == ["P-TECH", "P-CULTURE"]
    assert question["persona_versions"][0]["question"] == f"[기술 심층형] {question['question']}"
    assert len(question["persona_versions"][0]["follow_ups"]) == 2
    assert [status["status"] for status in body["persona_statuses"]] == ["OK", "OK"]

    # 기존 질문은 본문으로 받았으므로 백엔드에서 질문을 조회하지 않음
    assert sorted(mock_backend.calls) == [
        "GET /applicants/A-EXP-001",
        "GET /generation-settings",
        "GET /jobs/JOB-SW/jd",
        "GET /personas",
        "GET /question-type-rules",
    ]
    assert tasks_called() == ["question_regenerate", "first_question_index", "persona_question", "persona_question"]


def test_질문_재생성_프롬프트에는_기존_질문과_교체할_질문이_들어간다(client):
    client.post("/experienced/regenerate_question", json=experienced_body(target_question_id="Q-2"))
    prompts_of = {task: user for task, _, user in fakes.llm_prompts}

    regenerate_prompt = prompts_of["question_regenerate"]
    existing_part, target_part = regenerate_prompt.split("[교체할 질문]")
    assert "결제 플랫폼 응답 시간을 40% 줄인 과정" in existing_part  # 겹치지 않게 하려고 기존 질문을 모두 보여 줌
    assert "A사 퇴사 후 B사 입사 전까지" in existing_part
    assert "CAREER_GAP" in target_part and "A사 퇴사 후 B사 입사 전까지" in target_part

    # 첫 질문 지수는 나머지 기존 질문(Q-1)과 견주어 매기도록 함께 보여 주고, 교체되는 옛 질문은 뺍니다
    index_prompt = prompts_of["first_question_index"]
    assert "결제 플랫폼 응답 시간을 40% 줄인 과정" in index_prompt
    assert "(재생성) A사 퇴사 후" in index_prompt
    assert index_prompt.count("A사 퇴사 후 B사 입사 전까지") == 1


def test_신입_질문_재생성에는_첫질문지수가_없다(client):
    response = client.post("/new_grad/regenerate_question", json=new_grad_body(target_question_id="Q-1"))
    assert response.status_code == 200, response.text
    body = response.json()

    assert body["used_jd"] is False  # 인성면접
    assert "first_question_index" not in body["question"]
    assert len(body["question"]["persona_versions"]) == 2
    assert tasks_called() == ["question_regenerate", "persona_question", "persona_question"]


def test_재생성_대상이_본문에_없으면_거절한다(client):
    response = client.post("/experienced/regenerate_question", json=experienced_body(target_question_id="Q-999"))
    assert response.status_code == 422 and response.json()["code"] == "TARGET_NOT_FOUND"
    assert mock_backend.calls == [] and tasks_called() == []  # 백엔드와 LLM을 부르기 전에 거절


def test_기존_질문과_같은_문장이_나오면_한번_더_시도하고_실패로_알린다(client, monkeypatch):
    same_as_existing = QuestionDraft(question="결제 플랫폼 응답 시간을  40% 줄인 과정을 설명해 주세요.", rationale="근거")
    monkeypatch.setitem(fakes.ANSWER_MAKERS, "question_regenerate", lambda v: same_as_existing)

    response = client.post("/experienced/regenerate_question", json=experienced_body(target_question_id="Q-2"))
    assert response.status_code == 502 and response.json()["code"] == "NOT_REGENERATED"
    assert tasks_called() == ["question_regenerate", "question_regenerate"]


# ---------------------------------------------------------------------------
# 꼬리질문 한 건 재생성
# ---------------------------------------------------------------------------


def test_꼬리질문_재생성은_대상_꼬리질문_하나만_새로_만든다(client):
    body = experienced_body(target_question_id="Q-1", target_follow_up_order=2)
    response = client.post("/experienced/regenerate_follow_up", json=body)
    assert response.status_code == 200, response.text
    result = response.json()

    assert (result["target_question_id"], result["target_follow_up_order"]) == ("Q-1", 2)
    assert result["follow_up_id"] == "F-1-2"  # 요청에 있던 꼬리질문 pk를 그대로 돌려줌
    assert result["text"] == "(재생성) 그중 본인이 직접 한 일은 무엇인가요?"
    # 새 꼬리질문의 페르소나별 버전도 함께
    assert [(version["persona_id"], version["text"]) for version in result["persona_versions"]] == [
        ("P-TECH", "[기술 심층형] (재생성) 그중 본인이 직접 한 일은 무엇인가요?"),
        ("P-CULTURE", "[컬처핏형] (재생성) 그중 본인이 직접 한 일은 무엇인가요?"),
    ]
    assert [status["status"] for status in result["persona_statuses"]] == ["OK", "OK"]

    assert sorted(mock_backend.calls) == ["GET /applicants/A-EXP-001", "GET /jobs/JOB-SW/jd", "GET /personas"]
    assert tasks_called() == ["follow_up_regenerate", "persona_question", "persona_question"]

    user_prompt = next(user for task, _, user in fakes.llm_prompts if task == "follow_up_regenerate")
    existing_part, target_part = user_prompt.split("[교체할 꼬리질문]")
    assert "개선 전후를 어떻게 측정하셨나요?" in existing_part  # 같은 질문의 다른 꼬리질문도 보여 줌
    assert "그중 본인이 직접 한 일은 무엇인가요?" in target_part


def test_꼬리질문_pk가_없어도_순서로_재생성할_수_있다(client):
    body = new_grad_body(target_question_id="Q-2", target_follow_up_order=1)
    response = client.post("/new_grad/regenerate_follow_up", json=body)
    assert response.status_code == 200, response.text
    result = response.json()

    assert result["follow_up_id"] is None
    assert result["text"] == "(재생성) 그 기간에 새로 익힌 것이 있나요?"
    assert len(result["persona_versions"]) == 2


def test_없는_순서의_꼬리질문은_거절한다(client):
    # Q-2 의 꼬리질문은 1개뿐
    body = experienced_body(target_question_id="Q-2", target_follow_up_order=2)
    response = client.post("/experienced/regenerate_follow_up", json=body)
    assert response.status_code == 422 and response.json()["code"] == "TARGET_NOT_FOUND"
    assert mock_backend.calls == []

    # 순서는 1부터 (요청 형식 오류)
    body = experienced_body(target_question_id="Q-2", target_follow_up_order=0)
    assert client.post("/experienced/regenerate_follow_up", json=body).status_code == 422


# ---------------------------------------------------------------------------
# 페르소나 적용: 기본 질문은 그대로 두고 페르소나별 버전만 다시 만든다
# ---------------------------------------------------------------------------


def test_페르소나_적용은_본문의_질문을_모든_페르소나로_다시_쓴다(client):
    response = client.post("/experienced/persona_questions", json=experienced_body())
    assert response.status_code == 200, response.text
    body = response.json()

    # 질문은 본문으로 받고, 페르소나 pk는 받지 않음 → 백엔드 조회는 페르소나 목록 1회뿐
    assert mock_backend.calls == ["GET /personas"]
    assert body["generation_key"] == {
        "applicant_type": "EXPERIENCED",
        "detail_type": "CORP_CAREER",
        "interview_type": "JOB",
    }
    assert [(question["question_id"], question["order"]) for question in body["questions"]] == [("Q-1", 1), ("Q-2", 2)]
    for question, original in zip(body["questions"], EXISTING_QUESTIONS):
        versions = question["persona_versions"]
        assert [version["persona_id"] for version in versions] == ["P-TECH", "P-CULTURE"]
        assert versions[0]["question"] == f"[기술 심층형] {original['question']}"
        assert versions[0]["follow_ups"] == [f"[기술 심층형] {follow_up['text']}" for follow_up in original["follow_ups"]]
    assert [status["status"] for status in body["persona_statuses"]] == ["OK", "OK"]
    assert tasks_called() == ["persona_question", "persona_question"]  # 페르소나마다 1회


def test_페르소나_적용에서_한_페르소나가_실패해도_나머지는_돌려준다(client, monkeypatch):
    break_persona(monkeypatch, "P-CULTURE")
    body = client.post("/experienced/persona_questions", json=experienced_body()).json()

    statuses = {status["persona_id"]: status["status"] for status in body["persona_statuses"]}
    assert statuses == {"P-TECH": "OK", "P-CULTURE": "FAILED"}
    for question in body["questions"]:
        assert [version["persona_id"] for version in question["persona_versions"]] == ["P-TECH"]


def test_페르소나_적용은_페르소나나_질문이_없으면_거절한다(client, monkeypatch):
    # 본문에 질문이 없음 (요청 형식 오류)
    response = client.post("/experienced/persona_questions", json=experienced_body(questions=[]))
    assert response.status_code == 422 and mock_backend.calls == []

    # 등록된 페르소나가 없음
    monkeypatch.setitem(mock_backend.GET_RESPONSES, "/personas", [])
    response = client.post("/experienced/persona_questions", json=experienced_body())
    assert response.status_code == 422 and response.json()["code"] == "NO_PERSONAS"
    assert tasks_called() == []


def test_재생성과_페르소나_적용도_유형이_맞지_않으면_거절한다(client):
    # 신입 엔드포인트에 경력의 상세 유형 → 백엔드를 부르기 전에 거절
    wrong = new_grad_body(detail_type="CORP_CAREER", target_question_id="Q-1", target_follow_up_order=1)
    for path in ("/new_grad/regenerate_question", "/new_grad/regenerate_follow_up", "/new_grad/persona_questions"):
        response = client.post(path, json=wrong)
        assert response.status_code == 422 and response.json()["code"] == "INVALID_TYPE_COMBINATION", path
    assert mock_backend.calls == []


def test_LLM_접속정보가_없으면_페르소나_적용_전체가_오류다(client, monkeypatch):
    # 접속 정보가 없는 것은 페르소나 하나의 실패가 아니므로 200(FAILED 목록)이 아니라 오류로 알립니다
    monkeypatch.setattr(llm, "generate", REAL_GENERATE)
    monkeypatch.setattr(settings, "llm_base_url", "")
    monkeypatch.setattr(settings, "llm_model", "")
    response = client.post("/experienced/persona_questions", json=experienced_body())
    assert response.status_code == 502
    assert response.json()["code"] == "LLM_NOT_CONFIGURED"


# ---------------------------------------------------------------------------
# 인증, 엔드포인트 목록
# ---------------------------------------------------------------------------


def test_API_키를_설정하면_헤더가_필요하다(client, monkeypatch):
    monkeypatch.setattr(settings, "service_api_key", "secret")
    body = {"applicant_id": EXPERIENCED, "detail_type": "CORP_CAREER", "interview_type": "JOB"}
    assert client.post("/experienced/pre_report", json=body).status_code == 401
    assert client.post("/experienced/pre_report", json=body, headers={"X-API-Key": "secret"}).status_code == 200


def test_신입에는_실시간과_평가리포트_엔드포인트가_없다(client):
    paths = set(client.get("/openapi.json").json()["paths"])
    assert paths == {
        "/new_grad/pre_report",
        "/new_grad/pre_questions",
        "/new_grad/regenerate_question",
        "/new_grad/regenerate_follow_up",
        "/new_grad/persona_questions",
        "/experienced/pre_report",
        "/experienced/pre_questions",
        "/experienced/regenerate_question",
        "/experienced/regenerate_follow_up",
        "/experienced/persona_questions",
        "/experienced/evaluation_report",
        "/experienced/evaluation_report/jobs/{job_id}",
        "/prompts/refresh",
        "/health",
    }

"""신입 면접 종류별 요약(KIND_SUMMARY)과 확인할 점에서 만드는 질문(CHECK_POINTS) — API 명세 4.1, 2026-12-14."""

from __future__ import annotations

import json

from app.demo.data import DEMO_PROFILE
from app.graphs.briefing import build_briefing_graph
from app.graphs.runner import GraphRunner
from app.schemas.internal import BriefingRequest
from tests.conftest import ScriptedLLM

_TYPES = [
    {"name": "협업과 갈등 조정", "description": "팀에서 갈등을 푼 방식", "target": "ALL", "fallback": "팀에서 의견이 갈렸던 때를 말씀해 주세요."},
    {"name": "실패와 회복", "description": "실패에서 배운 것", "target": "ALL", "fallback": "가장 크게 실패했던 경험을 말씀해 주세요."},
    {"name": "지원 동기", "description": "지원 동기", "target": "ALL"},
]


def _request(parts: list[str], count: int = 2, kind: list[dict] | None = None, persona: dict | None = None,
             points: list[dict] | None = None) -> BriefingRequest:
    body = {"track": "NEW_GRAD", "interviewType": "PERSONALITY", "jobTitle": "SW개발",
            "candidate": {"profile": DEMO_PROFILE}, "questionCount": {"jd": 0, "resume": count},
            "questionSetting": {"ban": "", "types": _TYPES}, "parts": parts, "predictedFollowUps": 1,
            "summary": {"headline": "공통 요약"}}
    if kind is not None:
        body["kindSummary"] = {"items": kind}
    if persona:
        body["persona"] = persona
    if points is not None:
        body["checkPoints"] = points
    return BriefingRequest.model_validate(body)


def _tasks(llm: ScriptedLLM) -> list[str]:
    return [m[0].content.split("</task>")[0].replace("<task>", "").strip() for m in llm.chat.seen]


async def test_kind_summary_one_item_per_type_in_type_order(providers, blind):
    out = await GraphRunner(providers, blind).briefing(_request(["KIND_SUMMARY"]))
    assert [i.question_type_name for i in out.kind_summary.items] == [t["name"] for t in _TYPES]
    assert all(i.summary for i in out.kind_summary.items)
    assert out.questions == [] and out.check_points == []
    assert out.to_wire()["kindSummary"]["items"][0]["questionTypeName"] == "협업과 갈등 조정"
    assert out.kind_summary.career is not None and out.kind_summary.career.headline


async def test_kind_summary_career_is_kept_or_dropped_when_blind(blind):
    ok = {"career": {"headline": " 화학공학 석사 ", "text": "박막 공정 실험을 2년 맡았다고 적었다."}, "items": []}
    out = (await build_briefing_graph(ScriptedLLM([json.dumps(ok)]), blind).ainvoke({"request": _request(["KIND_SUMMARY"])}))["response"]
    assert out.kind_summary.career.headline == "화학공학 석사"
    bad = {"career": {"headline": "기혼 지원자", "text": "결혼 후에도 근무 의사가 있다."}, "items": []}
    out = (await build_briefing_graph(ScriptedLLM([json.dumps(bad)]), blind).ainvoke({"request": _request(["KIND_SUMMARY"])}))["response"]
    assert out.kind_summary.career is None


async def test_kind_summary_drops_unknown_types_duplicates_and_blind_items(blind):
    items = [{"questionTypeName": "실패와 회복", "summary": "재수강 뒤 A를 받았다.", "sources": ["학력사항.성적"]},
             {"questionTypeName": "없는 유형", "summary": "무시", "sources": []},
             {"questionTypeName": "실패와 회복", "summary": "두 번째 칸", "sources": []},
             {"questionTypeName": "협업과 갈등 조정", "summary": "결혼 후에도 근무 의사가 있다.", "sources": []}]
    llm = ScriptedLLM([json.dumps({"items": items})])
    out = (await build_briefing_graph(llm, blind).ainvoke({"request": _request(["KIND_SUMMARY"])}))["response"]
    assert _tasks(llm)[0] == "briefing.kind_summary"
    assert [(i.question_type_name, i.summary) for i in out.kind_summary.items] == [("실패와 회복", "재수강 뒤 A를 받았다.")]


async def test_check_points_then_one_question_per_check_point(providers, blind):
    kind = [{"questionTypeName": "실패와 회복", "summary": "…"}, {"questionTypeName": "협업과 갈등 조정", "summary": "…"},
            {"questionTypeName": "지원 동기", "summary": "…"}]
    out = await GraphRunner(providers, blind).briefing(_request(["QUESTIONS", "CHECK_POINTS"], count=2, kind=kind))
    # 확인할 점은 질문 유형의 순서로, 요약에 들어간 유형마다 하나. 질문으로 쓰지 않은 것도 돌려준다
    assert [p.question_type_name for p in out.check_points] == ["협업과 갈등 조정", "실패와 회복", "지원 동기"]
    assert [q.category for q in out.questions] == ["협업과 갈등 조정", "실패와 회복"]
    assert not any(q.fallback for q in out.questions) and all(len(q.follow_ups) == 1 for q in out.questions)
    assert out.summary.headline == ""  # 요약은 만들지 않았다


async def test_check_points_only_for_types_in_kind_summary(providers, blind):
    out = await GraphRunner(providers, blind).briefing(
        _request(["QUESTIONS", "CHECK_POINTS"], count=5, kind=[{"questionTypeName": "지원 동기", "summary": "…"}]))
    assert [p.question_type_name for p in out.check_points] == ["지원 동기"]
    assert len(out.questions) == 1  # 모자라도 더 만들지 않는다


async def test_check_question_missing_uses_type_fallback(blind):
    points = {"checkPoints": [{"questionTypeName": t["name"], "title": f"{t['name']} 확인", "detail": "d"} for t in _TYPES]}
    questions = {"questions": [{"order": 2, "text": "실패에서 무엇을 바꿨나요?", "intent": "i"}]}
    llm = ScriptedLLM([json.dumps(points), json.dumps(questions)])
    out = (await build_briefing_graph(llm, blind).ainvoke(
        {"request": _request(["QUESTIONS", "CHECK_POINTS"], count=3)}))["response"]
    assert _tasks(llm)[:2] == ["briefing.check_points", "briefing.check_questions"]
    assert [(q.category, q.fallback) for q in out.questions] == [
        ("협업과 갈등 조정", True), ("실패와 회복", False)]  # 지원 동기는 대체 질문이 없어 빠진다
    assert out.questions[0].text == _TYPES[0]["fallback"]


async def test_check_questions_carry_score_answer_types_and_guide(blind):
    """확인할 점에서 만든 질문은 첫 질문 지수(0 ~ 100) · 예상 답변 유형 · 평가 가이드를 함께 준다(2026-12-15). 대체 질문은 비운다."""
    points = {"checkPoints": [{"questionTypeName": t["name"], "title": f"{t['name']} 확인", "detail": "d"} for t in _TYPES]}
    questions = {"questions": [
        {"order": 2, "text": "실패에서 무엇을 바꿨나요?", "intent": "i", "firstScore": 140.4,
         "answerTypes": ["  경험을   설명 ", "경험을 설명", "", "결혼 계획을 말함", "a", "b", "c"], "guide": ["판단 근거를 말하는가"]},
        {"order": 3, "text": "왜 지원했나요?", "intent": "i", "firstScore": "모름"}]}
    llm = ScriptedLLM([json.dumps(points), json.dumps(questions)])
    out = (await build_briefing_graph(llm, blind).ainvoke(
        {"request": _request(["QUESTIONS", "CHECK_POINTS"], count=3)}))["response"]
    fallback, failure, motive = out.questions
    assert fallback.fallback and fallback.first_score is None and fallback.answer_types == [] and fallback.guide == []
    assert failure.first_score == 100
    assert failure.answer_types == ["경험을 설명", "a", "b", "c"]  # 빈 줄 · 겹친 줄 · 금지 항목 빼고 넷까지
    assert failure.guide == ["판단 근거를 말하는가"]
    assert motive.first_score is None and motive.answer_types == []
    wire = out.to_wire()["questions"][1]
    assert wire["firstScore"] == 100 and wire["answerTypes"][0] == "경험을 설명" and wire["guide"] == ["판단 근거를 말하는가"]


async def test_fake_check_questions_fill_the_new_fields(providers, blind):
    out = await GraphRunner(providers, blind).briefing(_request(["QUESTIONS", "CHECK_POINTS"], count=2))
    assert all(q.first_score is not None and q.answer_types and q.guide for q in out.questions)


async def test_check_questions_carry_persona(providers, blind):
    out = await GraphRunner(providers, blind).briefing(
        _request(["QUESTIONS", "CHECK_POINTS"], count=1, persona={"name": "차분한 탐색형"}))
    assert out.questions[0].text.startswith("[차분한 탐색형]")


async def test_without_new_parts_nothing_changes(providers, blind):
    out = await GraphRunner(providers, blind).briefing(_request(["QUESTIONS"], count=3))
    assert out.kind_summary is None and out.check_points == [] and len(out.questions) == 3


async def test_summary_and_check_points_in_one_request(providers, blind):
    """백엔드의 면접 종류별 리포트: 요약과 확인할 점을 한 번에 만든다(질문은 만들지 않는다)."""
    out = await GraphRunner(providers, blind).briefing(_request(["KIND_SUMMARY", "CHECK_POINTS"]))
    names = [t["name"] for t in _TYPES]
    assert [i.question_type_name for i in out.kind_summary.items] == names
    assert [p.question_type_name for p in out.check_points] == names and all(p.title and p.detail for p in out.check_points)
    assert out.questions == []


async def test_questions_from_given_check_points(blind):
    """질문은 실려 온 확인할 점에서 만든다: 확인할 점을 새로 만들지 않고, 그 순서대로 하나씩."""
    points = [{"questionTypeName": "실패와 회복", "title": "재수강의 까닭", "detail": "d1"},
              {"questionTypeName": "지원 동기", "title": "지원 계기", "detail": "d2"},
              {"questionTypeName": "협업과 갈등 조정", "title": "팀장 역할", "detail": "d3"}]
    llm = ScriptedLLM([])
    out = (await build_briefing_graph(llm, blind).ainvoke(
        {"request": _request(["QUESTIONS"], count=2, points=points)}))["response"]
    assert _tasks(llm)[0] == "briefing.check_questions" and "briefing.check_points" not in _tasks(llm)
    assert [q.category for q in out.questions] == ["실패와 회복", "지원 동기"]
    assert out.check_points == []  # 만들지 않은 것은 돌려주지 않는다


async def test_empty_given_check_points_make_no_questions(providers, blind):
    out = await GraphRunner(providers, blind).briefing(_request(["QUESTIONS"], count=3, points=[]))
    assert out.questions == []


async def test_check_points_follow_rank_groups_and_fill_only(blind):
    """확인할 점의 차례(질문을 고를 차례): 순위 순, 같은 순위 안에서는 모델이 둔 차례, 모자랄 때만은 맨 뒤(2026-12-14)."""
    req = _request(["CHECK_POINTS"])
    req.question_setting.types[0].rank, req.question_setting.types[0].only_fill = 1, True
    req.question_setting.types[1].rank = 2
    req.question_setting.types[2].rank = 1
    names = [t["name"] for t in _TYPES]
    llm = ScriptedLLM([json.dumps({"checkPoints": [{"questionTypeName": n, "title": f"{n} 제목", "detail": "d"} for n in names]},
                                  ensure_ascii=False)])
    out = (await build_briefing_graph(llm, blind).ainvoke({"request": req}))["response"]
    assert [p.question_type_name for p in out.check_points] == [names[2], names[1], names[0]]


async def test_check_points_and_questions_see_jd_only_when_given(blind):
    """직무 기술서(jdText)가 오면 확인할 점 · 질문 프롬프트에 <jd> 가 들어가고, 면접 종류별 요약에는 넣지 않는다(2026-12-18)."""
    points = {"checkPoints": [{"questionTypeName": t["name"], "title": f"{t['name']} 확인", "detail": "d"} for t in _TYPES]}
    questions = {"questions": [{"order": i, "text": f"질문 {i}에서 무엇을 하셨나요?", "intent": "i"} for i in range(1, 4)]}
    for jd, expected in (("[직무] 시험 직무\n[담당업무]\n회로 설계", True), ("", False)):
        llm = ScriptedLLM([json.dumps({"items": []}), json.dumps(points), json.dumps(questions)])
        req = _request(["KIND_SUMMARY", "CHECK_POINTS", "QUESTIONS"], count=3)
        req.jd_text = jd
        await build_briefing_graph(llm, blind).ainvoke({"request": req})
        prompts = {_tasks(llm)[i]: "".join(str(m.content) for m in msgs) for i, msgs in enumerate(llm.chat.seen)}
        assert "</jd>" not in prompts["briefing.kind_summary"]
        assert ("</jd>" in prompts["briefing.check_points"]) is expected
        assert ("</jd>" in prompts["briefing.check_questions"]) is expected
        # JD 가 없으면 자료 태그뿐 아니라 규칙도 붙지 않는다(지금까지의 프롬프트와 같다)
        assert ("추가 규칙(직무 기술서)" in prompts["briefing.check_points"]) is expected
        assert ("추가 규칙(직무 기술서)" in prompts["briefing.check_questions"]) is expected
        assert "직무 기술서" not in prompts["briefing.kind_summary"]
        if expected:
            assert "회로 설계" in prompts["briefing.check_questions"]
        else:
            assert "직무 기술서" not in prompts["briefing.check_points"] + prompts["briefing.check_questions"]


def test_job_interview_uses_jd_actively_and_others_only_when_related():
    """기술면접(JOB)의 확인할 점은 JD 를 적극적으로 쓰고(절반 정도), 그 밖의 면접은 유형의 purpose 와 관계있을 때만 쓴다(2026-12-18)."""
    from app.prompts.briefing_kind import build_check_points

    def system(interview_type: str, jd: str) -> str:
        msgs = build_check_points(track="EXPERIENCED", interview_type=interview_type, job_title="", profile={}, kind_summary=[],
                                  question_setting=None, jd_text=jd)
        return "".join(str(m.content) for m in msgs)

    job, hr = system("JOB", "[직무] 시험"), system("PERSONALITY", "[직무] 시험")
    assert "적극적으로 쓴다" in job and "절반 정도" in job and "관계있을 때만" not in job
    assert "관계있을 때만" in hr and "적극적으로 쓴다" not in hr
    assert "직무 기술서" not in system("JOB", "")

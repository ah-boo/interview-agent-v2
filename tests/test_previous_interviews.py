"""앞 면접의 결과(previousInterviews)를 확인할 점 · 질문 프롬프트에 싣는다 — API 명세 4.1, 2026-12-21(경력 HR면접을 기술면접 뒤에 만든다)."""

from __future__ import annotations

import json

from app.demo.data import DEMO_PROFILE
from app.graphs.briefing import build_briefing_graph
from app.prompts import briefing_kind as prompts
from app.prompts.common import GUARD
from app.schemas.internal import BriefingRequest
from tests.conftest import INTERNAL, ScriptedLLM

_TYPES = [
    {"name": "협업과 갈등 조정", "purpose": "팀에서 갈등을 푼 방식", "target": "ALL", "fallback": "팀에서 의견이 갈렸던 때를 말씀해 주세요."},
    {"name": "지원 동기", "purpose": "지원 동기", "target": "ALL"},
]
_PREVIOUS = [{
    "interviewType": "JOB", "interviewTypeName": "기술면접", "headline": "설계 경험을 구체적으로 설명함",
    "overallComment": "맡은 범위는 더 확인이 필요함",
    "strengths": ["회로 설계 과정을 순서대로 설명함"],
    "concerns": ["팀 안에서 맡은 범위가 분명하지 않음", "아버지가 같은 업계에 있다고 말함"],
    "nextRoundChecks": ["일정이 밀렸을 때 조율한 방식"],
    "checkResults": [
        {"title": "검증 범위", "status": "CONFIRMED", "finding": "검증 계획을 직접 세웠다고 설명함"},
        {"title": "협업 방식", "status": "PARTIAL", "finding": "역할 분담만 말함"},
        {"title": "가정 환경 확인", "status": "NOT_CONFIRMED", "finding": ""},
    ],
}]


def _body(parts: list[str], previous: list[dict] | None = None) -> dict:
    body = {"track": "EXPERIENCED", "interviewType": "PERSONALITY", "jobTitle": "회로설계",
            "candidate": {"profile": DEMO_PROFILE}, "questionCount": {"jd": 0, "resume": 2},
            "questionSetting": {"ban": "", "types": _TYPES}, "parts": parts}
    if previous is not None:
        body["previousInterviews"] = previous
    return body


def _prompts(llm: ScriptedLLM) -> dict[str, str]:
    return {m[0].content.split("</task>")[0].replace("<task>", "").strip(): "".join(str(x.content) for x in m) for m in llm.chat.seen}


def _scripted() -> ScriptedLLM:
    points = {"checkPoints": [{"questionTypeName": t["name"], "title": f"{t['name']} 확인", "detail": "d"} for t in _TYPES]}
    questions = {"questions": [{"order": i, "text": f"질문 {i}에서 무엇을 하셨나요?", "intent": "i"} for i in (1, 2)]}
    return ScriptedLLM([json.dumps({"items": []}), json.dumps(points), json.dumps(questions)])


def test_request_without_previous_interviews_reads_as_empty_list():
    assert BriefingRequest.model_validate(_body(["QUESTIONS"])).previous_interviews == []
    assert BriefingRequest.model_validate(_body(["QUESTIONS"]) | {"previousInterviews": None}).previous_interviews == []
    # 모르는 칸 · 모르는 상태 값이 와도 받는다
    req = BriefingRequest.model_validate(_body(["QUESTIONS"], [{"interviewType": "ETC", "새칸": 1, "checkResults": [{"title": "t", "status": "LATER"}]}]))
    assert req.previous_interviews[0].check_results[0].status == "LATER"


def test_prompts_without_previous_interviews_are_unchanged():
    """앞 면접이 없으면 지시문에 아무것도 붙지 않는다: 지시문은 바탕 글 그대로이고, 자료는 칸을 주지 않았을 때와 같다."""
    common = {"track": "EXPERIENCED", "interview_type": "PERSONALITY", "job_title": "", "profile": {"a": "b"}, "question_setting": None}
    for task, version, base, build, extra in (
            (prompts.CHECK_POINTS_TASK, prompts.CHECK_POINTS_VERSION, prompts._CHECK_POINTS, prompts.build_check_points, {"kind_summary": []}),
            (prompts.CHECK_QUESTIONS_TASK, prompts.CHECK_QUESTIONS_VERSION, prompts._CHECK_QUESTIONS, prompts.build_check_questions,
             {"check_points": [{"order": 1, "questionTypeName": "n", "title": "t", "detail": "d"}]})):
        plain = build(**common, **extra)
        for empty in ([], None):
            same = build(**common, **extra, previous_interviews=empty)
            assert [m.content for m in same] == [m.content for m in plain]
        assert plain[0].content == f"<task>{task}</task>\n<prompt_version>{version}</prompt_version>\n{base.strip()}\n{GUARD}"
        text = "".join(str(m.content) for m in plain)
        assert "previous_interviews" not in text and "앞 면접" not in text


async def test_previous_interviews_reach_check_points_and_questions_only(blind):
    """앞 면접이 오면 확인할 점 · 질문 프롬프트에 규칙과 <previous_interviews> 가 붙고, 면접 종류별 요약에는 넣지 않는다. 금지 항목이 든 줄은 빠진다."""
    llm = _scripted()
    req = BriefingRequest.model_validate(_body(["KIND_SUMMARY", "CHECK_POINTS", "QUESTIONS"], _PREVIOUS))
    out = (await build_briefing_graph(llm, blind).ainvoke({"request": req}))["response"]
    seen = _prompts(llm)
    assert "previous_interviews" not in seen["briefing.kind_summary"] and "앞 면접" not in seen["briefing.kind_summary"]
    for task in ("briefing.check_points", "briefing.check_questions"):
        text = seen[task]
        assert "추가 규칙(앞 면접)" in text and "</previous_interviews>" in text
        assert "<prompt_version>v5</prompt_version>" in text
        assert "사실로 단정해 쓰지 않는다" in text and "CONFIRMED" in text
        # 실린 것: 확인하지 못한 것과 확인된 것 모두(확인된 것은 다시 묻지 않게)
        for kept in ("기술면접", "팀 안에서 맡은 범위가 분명하지 않음", "일정이 밀렸을 때 조율한 방식", "협업 방식", "PARTIAL", "검증 범위"):
            assert kept in text
        # 금지 항목(가족)이 든 줄은 빠진다
        assert "아버지" not in text and "가정 환경" not in text
    assert "우선해서 확인할 점으로 고른다" in seen["briefing.check_points"]
    assert "이어서 묻는다" in seen["briefing.check_questions"]
    assert len(out.check_points) == 2 and len(out.questions) == 2
    assert blind.check_obj([out.model_dump()]) == []


async def test_previous_interviews_with_only_blind_lines_are_not_sent(blind):
    """금지 항목을 빼고 남은 것이 없으면 앞 면접이 오지 않은 것과 같다."""
    llm = _scripted()
    req = BriefingRequest.model_validate(_body(["CHECK_POINTS", "QUESTIONS"], [
        {"interviewType": "JOB", "interviewTypeName": "기술면접", "concerns": ["어머니와 함께 산다고 말함"], "strengths": ["", "  "]}]))
    await build_briefing_graph(llm, blind).ainvoke({"request": req})
    assert all("previous_interviews" not in text and "앞 면접" not in text for text in _prompts(llm).values())


async def test_fake_llm_answers_with_previous_interviews(providers, blind):
    """가짜 모델의 응답 규칙이 새 태그가 붙은 프롬프트에서도 돈다."""
    req = BriefingRequest.model_validate(_body(["CHECK_POINTS", "QUESTIONS"], _PREVIOUS))
    out = (await build_briefing_graph(providers.llm_quality, blind).ainvoke({"request": req}))["response"]
    assert [p.question_type_name for p in out.check_points] == [t["name"] for t in _TYPES]
    assert len(out.questions) == 2 and all(q.text for q in out.questions)


def test_briefing_api_takes_previous_interviews_and_keeps_response_shape(client, blind):
    for parts in (["CHECK_POINTS"], ["QUESTIONS"]):
        body = _body(parts, _PREVIOUS)
        if parts == ["QUESTIONS"]:
            body["checkPoints"] = [{"questionTypeName": t["name"], "title": f"{t['name']} 확인", "detail": "d"} for t in _TYPES]
        r = client.post("/internal/v1/briefings", json=body, headers=INTERNAL)
        assert r.status_code == 200
        out = r.json()
        assert set(out) == {"summary", "questions", "excluded", "model", "kindSummary", "checkPoints"}
        if parts == ["CHECK_POINTS"]:
            assert out["checkPoints"] and set(out["checkPoints"][0]) == {"questionTypeName", "title", "detail"}
        else:
            assert len(out["questions"]) == 2
            assert set(out["questions"][0]) == {"source", "category", "text", "intent", "fallback", "followUps", "firstScore", "answerTypes", "guide"}
        assert blind.check_obj(out) == []

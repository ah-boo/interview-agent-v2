"""그래프를 한 번만 컴파일해 두고 부르는 창구. API와 방 파이프라인은 이것만 쓴다."""

from __future__ import annotations

from typing import Any

from app.blind.filter import BlindFilter
from app.graphs.briefing import build_briefing_graph
from app.graphs.evaluation import build_evaluation_graph
from app.graphs.follow_ups_again import build_follow_ups_again_graph
from app.graphs.followup import FollowUpCandidate, build_followup_graph, build_followup_test_graph
from app.graphs.refine import build_refine_graph
from app.graphs.report import build_report_graph
from app.graphs.restyle import build_restyle_graph
from app.graphs.rule_test import build_rule_test_graph
from app.providers.registry import ProviderSet
from app.schemas.internal import (
    BriefingRequest,
    BriefingResponse,
    EvaluationRequest,
    EvaluationResponse,
    FollowUpRedoRequest,
    FollowUpRedoResponse,
    FollowUpTestRequest,
    FollowUpTestResponse,
    ReportRequest,
    ReportResponse,
    RestyleRequest,
    RestyleResponse,
    RuleTestRequest,
    RuleTestResponse,
)


class GraphRunner:
    def __init__(self, providers: ProviderSet, blind: BlindFilter, *, dedupe_threshold: float = 0.7) -> None:
        self.providers = providers
        # 면접 전후(품질 우선)는 llm.quality, 면접 중(속도 우선)은 llm.fast
        self._briefing = build_briefing_graph(providers.llm_quality, blind)
        # 고른 예상 꼬리질문만 다시 만들기: 사전 리포트의 예상 꼬리질문과 같은 모델(2026-12-09)
        self._follow_ups_again = build_follow_ups_again_graph(providers.llm_quality, blind)
        # 말투만 바꾸기: 짧은 일이라 빠른 모델(2026-12-15)
        self._restyle = build_restyle_graph(providers.llm_fast, blind)
        self._evaluation = build_evaluation_graph(providers.llm_quality, blind)
        self._report = build_report_graph(providers.llm_quality, blind)
        self._refine = build_refine_graph(providers.llm_fast)
        self._followup = build_followup_graph(providers.llm_fast, blind, dedupe_threshold)
        # 테스트는 실시간 꼬리 질문과 같은 모델(llm.fast)로 만들어야 면접 중의 결과와 가깝다
        self._followup_test = build_followup_test_graph(providers.llm_fast, blind, dedupe_threshold)
        # 대상 조건은 사전 리포트의 질문을 만들 때 쓰이므로 같은 모델(llm.quality)로 판단해 본다
        self._rule_test = build_rule_test_graph(providers.llm_quality, blind)

    async def briefing(self, request: BriefingRequest) -> BriefingResponse:
        return (await self._briefing.ainvoke({"request": request}))["response"]

    async def follow_ups_again(self, request: FollowUpRedoRequest) -> FollowUpRedoResponse:
        """고른 예상 꼬리질문만 다시 만든다(질문 · 요약은 만들지 않는다). 아무것도 남기지 않는다."""
        return (await self._follow_ups_again.ainvoke({"request": request}))["response"]

    async def restyle(self, request: RestyleRequest) -> RestyleResponse:
        """만든 질문의 말투만 페르소나에 맞게 바꾼다(API 명세 4.1.2)."""
        return (await self._restyle.ainvoke({"request": request}))["response"]

    async def evaluation(self, request: EvaluationRequest) -> EvaluationResponse:
        return (await self._evaluation.ainvoke({"request": request}))["response"]

    async def report(self, request: ReportRequest) -> ReportResponse:
        return (await self._report.ainvoke({"request": request}))["response"]

    async def refine(self, raw: str, *, glossary: list[str] | None = None, timeout_s: float | None = None) -> str:
        out = await self._refine.ainvoke({"raw": raw, "glossary": glossary or [], "timeout_s": timeout_s})
        return out["refined"]

    async def followup(self, *, qa: list[dict[str, Any]], candidate_brief: str, asked: list[str],
                       suggested: list[str] | None = None, job_title: str = "",
                       admin: dict[str, Any] | None = None, persona: dict[str, Any] | None = None,
                       timeout_s: float | None = None) -> list[FollowUpCandidate]:
        """admin 은 방 정보의 관리자 설정(`admin_settings()` 로 만든다). None 이면 설정 없이 만든다.

        persona 는 방 정보의 페르소나(받은 모양 그대로의 dict). None 이면 표현을 바꾸지 않는다.
        """
        out = await self._followup.ainvoke({"qa": qa, "candidate_brief": candidate_brief, "asked": asked,
                                            "suggested": suggested or [], "admin": admin, "persona": persona,
                                            "job_title": job_title, "timeout_s": timeout_s})
        return out["items"]

    async def followup_test(self, request: FollowUpTestRequest) -> FollowUpTestResponse:
        """저장하기 전의 지침으로 샘플 답변의 꼬리 질문을 만든다. 방 상태를 읽지도 남기지도 않는다."""
        out = await self._followup_test.ainvoke({
            "answer": request.answer, "guideline": request.prompt, "ban": request.ban, "count": request.count,
            "track": request.track, "interview_type_name": request.interview_type_name})
        return FollowUpTestResponse(items=[item.text for item in out["items"]])

    async def rule_test(self, request: RuleTestRequest) -> RuleTestResponse:
        """저장하기 전의 대상 조건 글에 지원자가 해당하는지 판단한다. 아무것도 남기지 않는다."""
        out = await self._rule_test.ainvoke({
            "rule": request.rule, "track": request.track,
            "applicants": [a.to_wire() for a in request.applicants]})
        return RuleTestResponse(items=out["items"])

"""사전 리포트 요청에 실려 오는 앞 면접의 결과(API 명세 4.1 의 previousInterviews. 2026-12-21).

경력 HR면접(PERSONALITY)의 확인할 점 · 질문을 만들 때 백엔드가 그 지원자의 끝난 기술면접(JOB)의 AI 리포트에서 옮겨 싣는다.
참고 자료라 느슨하게 받는다: 면접 종류 · 상태는 글자로 받아 모르는 값이 와도 요청을 물리치지 않는다.
"""

from __future__ import annotations

from pydantic import Field

from app.schemas.common import CamelModel


class PreviousCheckResult(CamelModel):
    """앞 면접의 확인할 점 하나가 확인됐는가. status 는 CONFIRMED | PARTIAL | NOT_CONFIRMED."""

    title: str = ""
    status: str = ""
    finding: str = ""


class PreviousInterview(CamelModel):
    interview_type: str = ""  # JOB 등
    interview_type_name: str = ""  # 화면에 쓰는 이름(예: 기술면접)
    headline: str = ""
    overall_comment: str = ""
    strengths: list[str] = Field(default_factory=list)
    concerns: list[str] = Field(default_factory=list)
    next_round_checks: list[str] = Field(default_factory=list)
    check_results: list[PreviousCheckResult] = Field(default_factory=list)

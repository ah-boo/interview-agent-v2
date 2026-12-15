"""AI 리포트의 확인할 점 결과(API 명세 4.3 의 checkResults. 2026-12-16). 리포트의 나머지 타입은 internal.py 에 있다."""

from __future__ import annotations

from enum import Enum

from pydantic import Field

from app.schemas.common import CamelModel


class CheckStatus(str, Enum):
    CONFIRMED = "CONFIRMED"
    PARTIAL = "PARTIAL"
    NOT_CONFIRMED = "NOT_CONFIRMED"


class CheckResult(CamelModel):
    """면접 전에 만든 확인할 점 하나가 면접에서 확인됐는가. 지원자를 평가하는 값이 아니다."""

    question_type_name: str = ""
    title: str = ""
    status: CheckStatus = CheckStatus.NOT_CONFIRMED
    finding: str = ""
    quote: str = ""
    seqs: list[int] = Field(default_factory=list)

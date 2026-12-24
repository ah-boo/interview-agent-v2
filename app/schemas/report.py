"""AI 리포트의 확인할 점 결과(API 명세 4.3 의 checkResults. 2026-12-16), 요청의 리포트 설정 · 물은 질문과 DETAILED 에서 모델이 답하는 모양(2026-12-25).

리포트의 나머지 타입은 internal.py 에 있다.
"""

from __future__ import annotations

from enum import Enum

from pydantic import BaseModel, Field

from app.dsagent.schemas.api import ReportSection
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


# ---------- 요청의 리포트 설정 · 물은 질문 (API 명세 4.3. 에이전트 관리 > 리포트 작성과 같은 모양) ----------
class ReportItem(CamelModel):
    id: str = ""
    name: str = ""
    description: str = ""


class ReportInclude(CamelModel):
    """리포트 항목마다 정리할 내용. 끈 것은 모델이 써도 비운다."""

    good: bool = False
    bad: bool = False
    quote: bool = False
    unknown: bool = False


class ReportSetting(CamelModel):
    items: list[ReportItem] = Field(default_factory=list)
    include: ReportInclude = Field(default_factory=ReportInclude)
    prompt: str = ""  # 리포트 작성 지침


class AskedQuestion(CamelModel):
    kind: str = "PREPARED"  # PREPARED(준비된 질문) · FOLLOW_UP(꼬리 질문)
    text: str = ""


# ---------- DETAILED 에서 모델이 답하는 모양 (프롬프트 prompts/evaluation_overview · evaluation_report) ----------
class ReportOverview(BaseModel):
    headline: str = Field(default="", description="한 줄 총평")
    overall_comment: str = Field(default="", description="전체 의견. 6~10문장")
    strengths: list[str] = Field(default_factory=list, description="강점")
    concerns: list[str] = Field(default_factory=list, description="우려")
    next_round_checks: list[str] = Field(default_factory=list, description="다음 면접에서 확인할 점")


class ReportCheck(BaseModel):
    """사전 리포트의 verification_items 한 건이 면접에서 확인됐는가."""

    order: int = Field(default=0, description="verification_items 의 order 그대로")
    status: str = Field(default="", description="CONFIRMED(확인됨) | PARTIAL(일부 확인) | NOT_CONFIRMED(확인 안 됨)")
    finding: str = Field(default="", description="무엇이 확인됐고 무엇이 남았는지 1~2문장. 거짓이나 과장이라고 단정하지 않는다")
    quote: str = Field(default="", description="근거가 된 지원자의 말에서 그대로 옮긴 한 구절. 없으면 빈 글")
    seqs: list[int] = Field(default_factory=list, description="근거가 된 지원자(CANDIDATE) 발화의 seq. 없으면 빈 배열")


class ReportBody(BaseModel):
    sections: list[ReportSection] = Field(default_factory=list, description="리포트 생성 지침의 items 마다 하나, 같은 차례")
    verification_results: list[ReportCheck] = Field(default_factory=list, description="사전 리포트의 verification_items 마다 하나")

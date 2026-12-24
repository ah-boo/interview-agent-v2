"""백엔드 → Agent 내부 REST 스키마 (API 명세 4장)."""

from __future__ import annotations

from typing import Any

from pydantic import Field, field_validator

from app.schemas.common import (
    AudioRetention,
    CamelModel,
    InterviewType,
    ReportBasis,
    ReportDetail,
    WireId,
    Speaker,
    Track,
)
from app.schemas.report import AskedQuestion, CheckResult, ReportSetting


# ---------- 공통 조각 ----------
class CheckPoint(CamelModel):
    """면접에서 물어 확인할 것 하나(API 명세 4.3 의 checkPoints). 백엔드가 면접 전에 만든 것을 리포트 요청에 싣는다."""

    question_type_name: str = ""
    title: str = ""
    detail: str = ""


class TranscriptLine(CamelModel):
    seq: int
    speaker: Speaker = Speaker.UNKNOWN
    text: str = ""


class PersonaSetting(CamelModel):
    """이 면접에 적용할 페르소나(API 명세 5장 방 정보의 persona). 실시간 꼬리질문의 표현에 반영한다."""

    name: str = ""
    description: str = ""  # 면접위원이 고를 때 보는 한 줄 설명
    interview_style: str = ""  # 면접 스타일: 질문을 어떻게 묻는지에 대한 지시문
    question_length: str = ""  # SHORT · MEDIUM · LONG
    follow_up_guide: str = ""  # 꼬리 질문 가이드(경우별 여러 줄)
    guard: str = ""  # 이 페르소나만의 지침(지켜야 할 선)


# ---------- 4.2 evaluations ----------
class Criterion(CamelModel):
    code: str
    name: str = ""
    description: str = ""
    max_score: int = Field(default=5, ge=1)


class EvaluationRequest(CamelModel):
    track: Track
    interview_type: InterviewType
    job_title: str = ""
    jd_text: str = ""
    criteria: list[Criterion] = Field(default_factory=list)
    transcript: list[TranscriptLine] = Field(default_factory=list)
    briefing_summary: dict[str, Any] | None = None


class CriterionScore(CamelModel):
    criterion_code: str
    score: int
    rationale: str = ""
    evidence_seqs: list[int] = Field(default_factory=list)


class EvaluationResponse(CamelModel):
    scores: list[CriterionScore]
    overall_comment: str = ""
    model: str


# ---------- 4.3 reports ----------
class AiEvaluationInput(CamelModel):
    scores: list[dict[str, Any]] = Field(default_factory=list)
    overall_comment: str = ""


class PreviousRound(CamelModel):
    type: str = ""
    headline: str = ""
    check_points: list[str] = Field(default_factory=list)


class ReportRequest(CamelModel):
    track: Track
    detail: ReportDetail
    basis: ReportBasis = ReportBasis.LIVE
    interview_type: InterviewType
    job_title: str = ""
    jd_text: str = ""
    transcript: list[TranscriptLine] = Field(default_factory=list)
    briefing_summary: dict[str, Any] | None = None
    ai_evaluation: AiEvaluationInput | None = None
    previous_rounds: list[PreviousRound] = Field(default_factory=list)
    check_points: list[CheckPoint] = Field(default_factory=list)  # 면접 전에 만든 확인할 점. 있으면 checkResults 를 만든다
    # 아래 셋은 2026-12-25 더함(모두 선택). 관리자가 정한 리포트 작성대로 쓴다
    applicant_detail_type: str = ""  # 그 면접의 에이전트의 상세 유형. 프롬프트를 고를 때만 쓴다
    report_setting: ReportSetting | None = None
    asked_questions: list[AskedQuestion] = Field(default_factory=list)  # 면접위원이 물었음으로 표시한 질문


class QaHighlight(CamelModel):
    question: str = ""
    answer_summary: str = ""
    seqs: list[int] = Field(default_factory=list)


class Competency(CamelModel):
    """리포트 항목 하나. item_id · name · description 은 요청의 리포트 항목 그대로다(2026-12-25)."""

    item_id: str = ""
    name: str = ""
    description: str = ""
    assessment: str = ""  # 잘 드러난 부분
    weakness: str = ""  # 미흡했던 부분
    undetermined: str = ""  # 판단할 수 없는 까닭
    evidence: list[str] = Field(default_factory=list)  # 지원자가 실제로 한 말


class CareerCheck(CamelModel):
    claim: str = ""
    finding: str = ""


class ReportContent(CamelModel):
    headline: str = ""
    overall_comment: str = ""
    strengths: list[str] = Field(default_factory=list)
    concerns: list[str] = Field(default_factory=list)
    qa_highlights: list[QaHighlight] = Field(default_factory=list)
    # 아래는 DETAILED에서만 채운다. BRIEF에서는 빈 배열
    competencies: list[Competency] = Field(default_factory=list)
    career_checks: list[CareerCheck] = Field(default_factory=list)
    next_round_checks: list[str] = Field(default_factory=list)
    risks: list[str] = Field(default_factory=list)
    check_results: list[CheckResult] = Field(default_factory=list)


class ReportResponse(CamelModel):
    content: ReportContent
    model: str


# ---------- 4.4 finalize ----------
class FinalizeRequest(CamelModel):
    post_stt: bool = True


class FinalizeResponse(CamelModel):
    flushed: bool
    post_stt_scheduled: bool
    audio_retention: AudioRetention


# ---------- blind/check (API 명세 4장. 처음에는 이 레포에서 정했다: docs/open-questions.md) ----------
class BlindCheckRequest(CamelModel):
    texts: list[str] = Field(default_factory=list)


class BlindViolationOut(CamelModel):
    topic: str
    label: str
    matched: str
    rule_type: str


class BlindCheckItem(CamelModel):
    index: int
    clean: bool
    violations: list[BlindViolationOut] = Field(default_factory=list)


class BlindCheckResponse(CamelModel):
    clean: bool
    rules_version: str
    results: list[BlindCheckItem]


# ---------- follow-ups/test (새 목업 v2 기준 제안. 에이전트 관리 > 꼬리 질문 추천 탭의 "테스트") ----------
class FollowUpTestRequest(CamelModel):
    answer: str = Field(min_length=1, max_length=5000)  # 관리자가 적은 샘플 답변
    prompt: str = Field(default="", max_length=2000)  # AI에게 주는 지침(저장하기 전의 값)
    count: int = Field(default=2, ge=1, le=3)  # 한 번에 추천할 꼬리 질문 수
    ban: str = Field(default="", max_length=2000)  # 금지 질문(면접 중)
    track: Track
    interview_type_name: str = Field(default="", max_length=200)  # 면접 종류의 이름(글자 그대로 프롬프트에 들어간다)

    @field_validator("answer")
    @classmethod
    def _answer_not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("답변이 비어 있습니다.")
        return value


class FollowUpTestResponse(CamelModel):
    items: list[str] = Field(default_factory=list)  # 꼬리 질문 문장. 많아야 count 개


class HealthModel(CamelModel):
    """역할 하나가 지금 쓰는 모델(새 목업 v2 기준 제안). 주소와 키는 넣지 않는다."""

    role: str  # llm.fast | llm.quality | stt.live | stt.post
    impl: str  # 구현 이름. fake 면 가짜 모델
    model: str


class HealthResponse(CamelModel):
    status: str = "UP"
    llm: str
    stt: str
    # 모델을 불러 본 결과로 본 상태(ServiceStatus: OK | DEGRADED | DOWN. API 명세 4장). 백엔드의 시스템 상태 화면이 LLM 과 음성 인식을 따로 보여 준다.
    # 연속으로 실패한 횟수로 정하므로, 아직 한 번도 부르지 않은 모델은 OK 다
    llm_status: str = "OK"
    stt_status: str = "OK"
    models: list[HealthModel] = []

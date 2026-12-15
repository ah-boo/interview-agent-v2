"""백엔드 → Agent 내부 REST 스키마 (API 명세 4장)."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import Field, field_validator

from app.schemas.common import (
    AudioRetention,
    CamelModel,
    InterviewType,
    QuestionSource,
    ReportBasis,
    ReportDetail,
    WireId,
    Speaker,
    Track,
)


# ---------- 공통 조각 ----------
class TimelineItem(CamelModel):
    period: str = ""
    text: str = ""


class BriefingSummary(CamelModel):
    headline: str = ""
    key_points: list[str] = Field(default_factory=list)
    strengths: list[str] = Field(default_factory=list)
    check_points: list[str] = Field(default_factory=list)
    timeline: list[TimelineItem] = Field(default_factory=list)


class KindSummaryItem(CamelModel):
    """신입 면접 종류별 요약의 한 칸: 질문 유형 하나에 지원자 정보에 적힌 사실 1 ~ 2문장과 근거 항목(API 명세 4.1. 2026-12-14)."""

    question_type_name: str = ""
    summary: str = ""
    sources: list[str] = Field(default_factory=list)  # 「지원자 정보.항목」 이름


class KindSummary(CamelModel):
    items: list[KindSummaryItem] = Field(default_factory=list)


class CheckPoint(CamelModel):
    """면접에서 물어 확인할 것 하나. 질문 유형마다 하나(API 명세 4.1 의 CHECK_POINTS. 2026-12-14)."""

    question_type_name: str = ""
    title: str = ""
    detail: str = ""


class BankQuestion(CamelModel):
    # 질문 은행 ID. 백엔드는 글자(`QBK…`)를 보낸다(2026-12-06, API 명세 9.5)
    id: WireId
    category: str = ""
    text: str


class TranscriptLine(CamelModel):
    seq: int
    speaker: Speaker = Speaker.UNKNOWN
    text: str = ""


# ---------- 4.1 briefings ----------
class CandidateInput(CamelModel):
    profile: dict[str, Any] = Field(default_factory=dict)


class QuestionCount(CamelModel):
    jd: int = Field(default=4, ge=0, le=20)
    resume: int = Field(default=6, ge=0, le=20)


class QuestionTypeSetting(CamelModel):
    """에이전트 관리에서 정한 질문 유형 하나. 백엔드가 사용 중인 것만 우선순위 순으로 보낸다."""

    name: str
    description: str = ""
    criteria: str = ""  # 질문 생성 기준
    target: str = "ALL"  # RULE(대상 조건에 해당하는 지원자) | ALL(모든 지원자)
    rule: str = ""  # 「지원자 정보.항목」을 넣은 대상 조건 글. ALL 이면 ""
    unsure: str = "SKIP"  # 해당하는지 판단하기 어려울 때: SKIP(질문을 만들지 않음) | ASK(만듦)
    examples: str = ""  # 질문 예시
    fallback: str = ""  # 대체 질문(이 유형의 질문을 만들지 못했을 때 넣는다)
    ban: str = ""  # 이 유형의 금지 질문
    # 2026-12-14(API 명세 4.1): 확인하려는 것 · 순위(같은 수면 같은 순위 묶음) · 묶음 이름 · 모자랄 때만
    purpose: str = ""
    rank: int | None = None  # 없으면 보낸 순서
    group: str = ""
    only_fill: bool = False


class QuestionSetting(CamelModel):
    """그 면접에 맞는 에이전트의 질문 유형과 공통 금지 질문(API 명세 4.1의 questionSetting)."""

    ban: str = ""
    types: list[QuestionTypeSetting] = Field(default_factory=list)


class PersonaSetting(CamelModel):
    """이 면접에 적용할 페르소나(API 명세 4.1의 persona). 질문과 예상 꼬리질문의 표현에 반영한다."""

    name: str = ""
    description: str = ""  # 면접위원이 고를 때 보는 한 줄 설명
    interview_style: str = ""  # 면접 스타일: 질문을 어떻게 묻는지에 대한 지시문
    question_length: str = ""  # SHORT · MEDIUM · LONG
    follow_up_guide: str = ""  # 꼬리 질문 가이드(경우별 여러 줄)
    guard: str = ""  # 이 페르소나만의 지침(지켜야 할 선)


class BriefingRequest(CamelModel):
    track: Track
    interview_type: InterviewType
    job_title: str = ""
    jd_text: str = ""
    candidate: CandidateInput = Field(default_factory=CandidateInput)
    question_bank: list[BankQuestion] = Field(default_factory=list)
    question_count: QuestionCount = Field(default_factory=QuestionCount)
    question_setting: QuestionSetting | None = None  # 없으면 지금까지와 같이 만든다
    # 이번에 필요한 부분: ["SUMMARY"] 또는 ["QUESTIONS"]. 없거나 비어 있으면 둘 다. 필요 없는 부분은 만들지 않고 비워서 돌려준다
    parts: list[str] | None = None
    # 질문만 만들 때 백엔드가 실어 보내는 저장된 요약(이력서 질문을 만들 때 참고한다). 없으면 요약 없이 만든다
    summary: BriefingSummary | None = None
    # 이 면접에 적용할 페르소나. 없으면 표현을 바꾸지 않는다
    persona: PersonaSetting | None = None
    # 지원자의 유형 코드와 그 이름(API 명세 4.1. 백엔드의 고정 목록. 모르는 코드가 와도 받는다). 요약 · 질문의 참고 정보로만 쓴다. 없으면 싣지 않는다
    applicant_type: str | None = None
    applicant_type_name: str | None = None
    # 질문마다 미리 만들 예상 꼬리질문의 수. 없거나 0이면 만들지 않는다(백엔드는 실시간 기능을 쓰지 않는 면접에서만 보낸다)
    predicted_follow_ups: int | None = Field(default=None, ge=0, le=10)
    # 확인할 점만 만들 때(parts 에 CHECK_POINTS, KIND_SUMMARY 없이) 백엔드가 싣는 그 면접 종류의 요약. 없으면 대상 조건을 직접 판단한다
    kind_summary: KindSummary | None = None
    # 신입 질문을 저장된 확인할 점에서 만들 때 백엔드가 싣는다(parts = ["QUESTIONS"]). 앞에서부터 확인할 점 하나에 질문 하나
    check_points: list[CheckPoint] | None = None

    @property
    def applicant_type_label(self) -> str:
        """프롬프트에 실을 유형 글자: 이름이 있으면 이름, 없으면 코드, 둘 다 없으면 빈 글."""
        return (self.applicant_type_name or "").strip() or (self.applicant_type or "").strip()

    def wants(self, part: str) -> bool:
        """그 부분("SUMMARY" | "QUESTIONS")을 만들어야 하는가."""
        parts = [p.upper() for p in (self.parts or []) if p]
        return not parts or part in parts

    def asks(self, part: str) -> bool:
        """그 부분("KIND_SUMMARY" | "CHECK_POINTS")을 parts 에 적어 요청했는가. 적지 않으면 만들지 않는다(경력 · 앞의 요청은 그대로)."""
        return part in [p.upper() for p in (self.parts or []) if p]

    @property
    def from_check_points(self) -> bool:
        """질문을 확인할 점에서 만드는가: 확인할 점이 실려 왔거나 이번에 함께 만든다."""
        return self.wants("QUESTIONS") and (self.check_points is not None or self.asks("CHECK_POINTS"))


class GeneratedQuestion(CamelModel):
    source: QuestionSource
    category: str = ""
    text: str
    intent: str = ""
    fallback: bool = False  # 질문 유형의 대체 질문을 넣은 것인가
    follow_ups: list[str] = Field(default_factory=list)  # 예상 꼬리질문(요청의 predictedFollowUps 만큼. 없으면 빈 배열)
    # 신입 확인할 점에서 만든 질문만(2026-12-15. v9 목업의 질문 상세). 대체 질문 · 그 밖의 길은 null · 빈 배열
    first_score: int | None = None  # 첫 질문 지수 0 ~ 100: 면접의 첫 질문으로 얼마나 알맞은가
    answer_types: list[str] = Field(default_factory=list)  # 예상 답변 유형(0 ~ 4개)
    guide: list[str] = Field(default_factory=list)  # 평가 가이드(0 ~ 4개)


class BriefingResponse(CamelModel):
    summary: BriefingSummary
    questions: list[GeneratedQuestion]
    kind_summary: KindSummary | None = None  # parts 에 KIND_SUMMARY 일 때만
    check_points: list[CheckPoint] = Field(default_factory=list)  # parts 에 CHECK_POINTS 일 때만(질문으로 쓰지 않은 것도)
    excluded: list[str] = Field(default_factory=list)
    model: str


# ---------- 4.1.1 briefings/follow-ups (2026-12-09) ----------
class FollowUpRedoQuestion(CamelModel):
    """예상 꼬리질문을 다시 만들 질문 하나: 질문 글, 그대로 둘 꼬리질문(겹치지 않게), 새로 만들 수."""

    text: str = Field(min_length=1, max_length=2000)
    intent: str = Field(default="", max_length=2000)
    keep: list[str] = Field(default_factory=list, max_length=10)
    count: int = Field(default=1, ge=1, le=10)


class FollowUpRedoRequest(CamelModel):
    """고른 예상 꼬리질문만 다시 만든다(API 명세 4.1.1). 질문 · 요약은 만들지 않는다."""

    track: Track
    interview_type: InterviewType
    job_title: str = ""
    candidate: CandidateInput = Field(default_factory=CandidateInput)
    persona: PersonaSetting | None = None
    questions: list[FollowUpRedoQuestion] = Field(min_length=1, max_length=50)


class FollowUpRedoItem(CamelModel):
    follow_ups: list[str] = Field(default_factory=list)  # 요청의 count 까지. 만들지 못하면 그보다 적거나 빈 배열


class FollowUpRedoResponse(CamelModel):
    questions: list[FollowUpRedoItem]  # 요청의 questions 와 같은 순서 · 같은 수
    model: str


# ---------- 4.1.2 briefings/restyle (2026-12-15) ----------
class RestyleQuestion(CamelModel):
    """말투를 바꿀 질문 하나와 그 예상 꼬리질문."""

    text: str = Field(min_length=1, max_length=2000)
    follow_ups: list[str] = Field(default_factory=list, max_length=10)


class RestyleRequest(CamelModel):
    """이미 만든 질문 · 예상 꼬리질문의 말투만 페르소나에 맞게 바꾼다(API 명세 4.1.2). 지원자 정보는 받지 않는다."""

    track: Track
    interview_type: InterviewType
    persona: PersonaSetting
    questions: list[RestyleQuestion] = Field(min_length=1, max_length=50)


class RestyleItem(CamelModel):
    text: str
    follow_ups: list[str] = Field(default_factory=list)  # 요청과 같은 수


class RestyleResponse(CamelModel):
    questions: list[RestyleItem]  # 요청의 questions 와 같은 순서 · 같은 수
    model: str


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


class QaHighlight(CamelModel):
    question: str = ""
    answer_summary: str = ""
    seqs: list[int] = Field(default_factory=list)


class Competency(CamelModel):
    name: str = ""
    assessment: str = ""
    evidence: list[str] = Field(default_factory=list)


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


# ---------- question-types/rule-test (에이전트 관리 > 질문 유형의 대상 조건 "테스트") ----------
class RuleTestValue(CamelModel):
    source: str = Field(default="", max_length=100)  # 지원자 정보의 이름(예: 학력사항)
    field: str = Field(default="", max_length=100)  # 항목의 이름(예: 환산학점)
    values: list[str] = Field(default_factory=list, max_length=50)  # 그 항목의 값. 여러 줄이면 여럿


class RuleTestApplicant(CamelModel):
    key: str = Field(min_length=1, max_length=20)  # 백엔드가 붙인 임시 키. 이름·번호가 아니다
    data: list[RuleTestValue] = Field(default_factory=list, max_length=200)


class RuleTestRequest(CamelModel):
    rule: str = Field(min_length=1, max_length=1000)  # 저장하기 전의 대상 조건 글
    track: Track
    applicants: list[RuleTestApplicant] = Field(min_length=1, max_length=30)

    @field_validator("rule")
    @classmethod
    def _rule_not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("대상 조건이 비어 있습니다.")
        return value


class RuleTestItem(CamelModel):
    key: str
    result: Literal["HIT", "MISS", "UNKNOWN"]  # 해당 | 해당 없음 | 판단 불가
    reason: str = ""  # 판단의 근거 한 줄


class RuleTestResponse(CamelModel):
    items: list[RuleTestItem] = Field(default_factory=list)  # 요청의 지원자마다 하나, 같은 순서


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

"""백엔드 조회 API가 돌려주는 데이터의 모양.

필드명은 백엔드와 합의하기 전의 제안입니다. 합의가 바뀌면 이 파일의 필드명만 고치면 됩니다.
응답에 여기 없는 필드가 더 있어도 버리지 않고 그대로 보존합니다. (extra="allow")
"""

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.dsagent.domain import ApplicantDetailType, ApplicantType, InterviewType
from app.dsagent.schemas.common import KeyCareer, Speaker, VerificationItem


class BackendModel(BaseModel):
    model_config = ConfigDict(extra="allow")


# ---------------------------------------------------------------------------
# 면접 전에 쓰는 데이터
# ---------------------------------------------------------------------------


class Attachment(BackendModel):
    """경력 지원자의 첨부파일 한 개 (글자는 백엔드가 뽑아서 줍니다)"""

    file_name: str
    text: str = ""


class Applicant(BackendModel):
    """지원자 정보 조회 결과 (지원자 유형 + 지원자 pk로 조회)

    지원자 유형·상세 유형·면접 유형은 여기 없습니다. 백엔드가 엔드포인트를 호출할 때 따로 알려 줍니다.
    """

    applicant_id: str
    job_id: str | None = None  # 지원 직무 pk (JD 조회에 씀)
    profile: dict[str, Any] = Field(default_factory=dict)  # 기본사항, 학력, 경력, 에세이 등 본문
    attachments: list[Attachment] = Field(default_factory=list)


class QuestionTypeRule(BackendModel):
    """질문 생성 유형 및 우선순위 한 건 (DB 관리)"""

    code: str  # 유형 식별자. 검증 내용과 질문이 이 코드로 유형에 연결됩니다
    name: str
    description: str = ""
    generation_criteria: str = ""  # 질문 생성 기준
    priority: int = 100  # 작을수록 먼저. 우선순위가 높은 유형부터 질문을 만들고, 모자랄 때만 다음 유형으로 내려갑니다
    examples: list[str] = Field(default_factory=list)
    banned_questions: list[str] = Field(default_factory=list)


class JobDescription(BackendModel):
    """지원 직무 JD (지원 직무 pk로 조회). 직무면접일 때만 씁니다."""

    job_id: str
    title: str = ""
    responsibilities: str = ""  # 담당 업무
    requirements: str = ""  # 자격 요건
    preferred: str = ""  # 우대 사항


class GenerationSetting(BackendModel):
    """면접 유형별 생성 설정"""

    # 원본은 le=10. 경력은 20개까지 받는다(2026-12-29 고객 요청. 신입은 백엔드가 10까지만 보낸다)
    max_questions: int = Field(default=5, ge=1, le=20)  # 질문 수
    max_follow_ups: int = Field(default=2, ge=0, le=4)  # 질문당 사전 꼬리질문 수
    banned_questions: list[str] = Field(default_factory=list)


class StoredFollowUp(BackendModel):
    """백엔드에 저장된 사전 꼬리질문 한 건 (질문 아래에 순서대로 들어 있습니다)"""

    follow_up_id: str | None = None  # 꼬리질문 pk. 페르소나 결과를 원본 꼬리질문에 연결할 때 그대로 돌려줍니다
    text: str  # 꼬리질문 내용


class StoredQuestion(BackendModel):
    """백엔드에 저장된 사전 질문 한 건. 면접 방 컨텍스트 조회(10번)의 questions 가 이 모양의 목록입니다."""

    question_id: str
    applicant_id: str
    interview_type: InterviewType
    order: int = 0
    question_type_code: str | None = None
    question: str
    rationale: str = ""
    priority: int = 0
    follow_ups: list[StoredFollowUp] = Field(default_factory=list)  # 사전 꼬리질문 (순서대로)
    evaluation_guide: str = ""


class Persona(BackendModel):
    """면접위원 페르소나. 페르소나 목록 조회(16번)는 이 모양의 목록을, 단건 조회(6번)는 하나를 돌려줍니다.

    면접 유형(인성/직무)에 따라 달라지는 기준은 여기 두지 않고 프롬프트(persona_question)에 적습니다.
    """

    persona_id: str
    name: str
    style: str = ""  # 면접 스타일
    question_length: str = ""  # 질문 길이
    follow_up_guide: str = ""  # 꼬리질문 가이드
    banned_rules: list[str] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# 프롬프트 (DB 관리)
# ---------------------------------------------------------------------------


class StoredPrompt(BackendModel):
    """DB에 저장된 프롬프트 한 건 (작업 이름으로 조회하면 그 작업의 프롬프트가 목록으로 옵니다)

    세 유형 칸으로 "어느 조합에 쓰는 프롬프트인지"를 나타냅니다. 비워 두면(null) "모든 값에 적용"입니다.
        셋 다 채움                    → 그 조합 전용
        지원자 유형 + 면접 유형만 채움  → 그 지원자 유형·면접 유형의 모든 상세 유형에 적용
        지원자 유형만 채움             → 그 지원자 유형 전체에 적용
        셋 다 비움                    → 기본 프롬프트
    """

    applicant_type: ApplicantType | None = None
    detail_type: ApplicantDetailType | None = None
    interview_type: InterviewType | None = None
    system: str  # system 메시지 (역할과 규칙)
    user: str  # user 메시지 (실제 데이터가 들어가는 부분)


# ---------------------------------------------------------------------------
# 면접 중·후에 쓰는 데이터 (경력)
# ---------------------------------------------------------------------------


class FollowUpGuideline(BackendModel):
    """꼬리질문 지침 (DB 관리). 실시간 꼬리질문 추천에 씁니다."""

    instructions: str = ""
    count: int = Field(default=2, ge=1, le=3)  # 한 번에 추천할 수
    apply_persona_tone: bool = True  # 페르소나 말투 반영 여부
    banned_questions: list[str] = Field(default_factory=list)


class ReportItem(BackendModel):
    name: str
    criteria: str = ""


class ReportGuideline(BackendModel):
    """리포트 생성 지침 (DB 관리). 평가 리포트에 씁니다."""

    items: list[ReportItem] = Field(default_factory=list)  # 리포트 항목
    include: list[str] = Field(default_factory=list)  # 잘한 점, 미흡한 점, 답변 인용, 판단 불가
    instructions: str = ""


class StoredPreReport(BackendModel):
    """백엔드에 저장된 사전 리포트"""

    applicant_id: str
    interview_type: InterviewType
    key_careers: list[KeyCareer] = Field(default_factory=list)
    verification_items: list[VerificationItem] = Field(default_factory=list)


class LiveContext(BackendModel):
    """면접 방 실시간 처리에 필요한 묶음 (면접 pk로 조회)"""

    interview_id: str
    applicant_id: str
    detail_type: ApplicantDetailType  # 지원자 상세 유형 (백엔드가 판단)
    interview_type: InterviewType  # 면접 유형 (백엔드가 판단)
    persona_id: str | None = None
    questions: list[StoredQuestion] = Field(default_factory=list)


class TicketInfo(BackendModel):
    """면접 방 티켓 검증 결과"""

    valid: bool
    can_send_audio: bool = False
    interviewer_id: str | None = None


class AskedQuestion(BackendModel):
    """면접에서 실제로 물은 질문 한 건"""

    kind: Literal["PREPARED", "FOLLOW_UP", "IMPROMPTU"] = "PREPARED"  # 사전 질문 / 꼬리질문 / 즉석 질문
    question_id: str | None = None
    text: str


class SpeakerFix(BackendModel):
    """면접 중 사람이 화자를 고친 기록"""

    seq: int
    speaker: Speaker
    text: str = ""


class ReportContext(BackendModel):
    """평가 리포트에 필요한 면접 기록 (면접 pk로 조회)"""

    interview_id: str
    applicant_id: str
    detail_type: ApplicantDetailType  # 지원자 상세 유형 (백엔드가 판단)
    interview_type: InterviewType  # 면접 유형 (백엔드가 판단)
    asked_questions: list[AskedQuestion] = Field(default_factory=list)
    speaker_fixes: list[SpeakerFix] = Field(default_factory=list)

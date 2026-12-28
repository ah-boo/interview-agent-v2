"""이 서버 엔드포인트의 요청·응답 모양. (백엔드가 보내고 받는 JSON)

AI가 만든 결과는 백엔드가 DB에 저장하므로, 응답은 모두 정해진 구조로만 나갑니다.
항목마다 붙인 description 이 곧 명세입니다. 같은 설명이 API 문서(/docs)와 설계서의 「입력·출력 명세」에 그대로 쓰입니다.
항목을 바꾸면 설계서의 명세와 백엔드의 저장 구조도 함께 바뀌어야 합니다.

신입(/new_grad/...)과 경력(/experienced/...)은 엔드포인트가 따로라서 요청·응답 모델도 따로 있습니다.
지원자 유형은 경로로 정해지므로 요청에 넣지 않습니다. 상세 유형과 면접 유형은 백엔드가 판단해서 보냅니다.

    차이 요약
                        신입                                   경력
    사전 리포트 요청     applicant_id, detail_type              applicant_id, detail_type, interview_type
                        (면접 유형 없음 → 있는 유형 모두 생성)
    사전 리포트 응답     면접 유형별 리포트 목록                  리포트 하나
    사전 질문 응답       질문에 첫 질문 지수 없음                 질문마다 첫 질문 지수 있음
    질문 재생성 응답     질문에 첫 질문 지수 없음                 질문에 첫 질문 지수 있음
    꼬리질문 재생성      요청·응답 모양이 같음
    페르소나 적용        요청·응답 모양이 같음
    실시간·평가 리포트   없음                                   있음

사전 질문, 질문 재생성, 꼬리질문 재생성은 페르소나별 버전까지 한 번에 만들어 돌려줍니다.
재생성과 페르소나 적용은 기존 질문을 백엔드에서 조회하지 않고, 요청 본문(questions)으로 받습니다.
"""

from typing import Literal

from pydantic import BaseModel, Field

from app.dsagent.domain import ApplicantDetailType, GenerationKey, InterviewType
from app.dsagent.schemas.common import KeyCareer, VerificationItem

# 여러 모델에서 같은 설명을 쓰는 항목
APPLICANT_ID = "지원자 pk"
NEW_GRAD_DETAIL_TYPE = "지원자 상세 유형 (백엔드가 판단). OPEN_RECRUIT(공채), INTERN(인턴), SCHOLARSHIP(장학생)"
EXPERIENCED_DETAIL_TYPE = (
    "지원자 상세 유형 (백엔드가 판단). NEW_PHD(신입박사), CORP_CAREER(기업경력), "
    "CORP_CAREER_PHD(기업경력+박사), CORP_CAREER_MASTER(기업경력+석사)"
)
ANY_DETAIL_TYPE = "지원자 상세 유형 (백엔드가 판단). 엔드포인트의 지원자 유형(신입/경력)에 속한 값이어야 합니다"
INTERVIEW_TYPE = "면접 유형. PERSONALITY(인성면접) 또는 JOB(직무면접)"
GENERATION_KEY = "이 결과를 만들 때 쓴 생성 기준 조합 (지원자 유형, 상세 유형, 면접 유형)"

# ---------------------------------------------------------------------------
# 사전 리포트
# ---------------------------------------------------------------------------


class PreReport(BaseModel):
    """면접 유형 하나에 대한 사전 리포트"""

    interview_type: InterviewType = Field(description=INTERVIEW_TYPE)
    generation_key: GenerationKey = Field(description=GENERATION_KEY)
    used_jd: bool = Field(description="지원 직무 JD를 썼는지. 직무면접이면 true, 인성면접이면 false")
    key_careers: list[KeyCareer] = Field(description="핵심 이력 목록")
    verification_items: list[VerificationItem] = Field(description="검증해야 할 내용 목록. 우선순위가 높은 것부터")


class NewGradPreReportRequest(BaseModel):
    """POST /new_grad/pre_report  (면접 유형을 받지 않습니다)"""

    applicant_id: str = Field(description=APPLICANT_ID)
    detail_type: ApplicantDetailType = Field(description=NEW_GRAD_DETAIL_TYPE)


class NewGradPreReportResponse(BaseModel):
    applicant_id: str = Field(description=APPLICANT_ID)
    reports: list[PreReport] = Field(description="이 지원자에게 있는 면접 유형마다 하나씩. 인성면접, 직무면접 순서")


class ExperiencedPreReportRequest(BaseModel):
    """POST /experienced/pre_report"""

    applicant_id: str = Field(description=APPLICANT_ID)
    detail_type: ApplicantDetailType = Field(description=EXPERIENCED_DETAIL_TYPE)
    interview_type: InterviewType = Field(description=INTERVIEW_TYPE)


class ExperiencedPreReportResponse(PreReport):
    applicant_id: str = Field(description=APPLICANT_ID)


# ---------------------------------------------------------------------------
# 사전 질문
# ---------------------------------------------------------------------------


class PreQuestionsRequest(BaseModel):
    """POST /new_grad/pre_questions,  POST /experienced/pre_questions  (요청 모양은 같습니다)"""

    applicant_id: str = Field(description=APPLICANT_ID)
    detail_type: ApplicantDetailType = Field(description=ANY_DETAIL_TYPE)
    interview_type: InterviewType = Field(description=INTERVIEW_TYPE)


class PersonaVersion(BaseModel):
    """질문 한 건을 페르소나 하나의 말투로 다시 쓴 것. 질문 아래에 페르소나마다 하나씩 붙습니다."""

    persona_id: str = Field(description="페르소나 pk")
    persona_name: str = Field(description="페르소나 이름")
    question: str = Field(description="페르소나 말투로 바꾼 질문")
    follow_ups: list[str] = Field(
        default_factory=list,
        description="페르소나 말투로 바꾼 사전 꼬리질문. 기본 꼬리질문(follow_ups)과 개수와 순서가 같습니다",
    )


class PersonaStatus(BaseModel):
    """페르소나 하나에 대한 생성 결과. 실패한 페르소나를 알 수 있게 응답에 함께 넣습니다."""

    persona_id: str = Field(description="페르소나 pk")
    persona_name: str = Field(description="페르소나 이름")
    status: Literal["OK", "FAILED"] = Field(
        description="OK: 생성됨. FAILED: 이 페르소나만 실패 (기본 질문과 다른 페르소나의 결과는 그대로 돌려줍니다)"
    )
    error: str | None = Field(default=None, description="FAILED 일 때의 실패 이유. OK 이면 null")


PERSONA_VERSIONS = "페르소나별 버전. 생성에 성공한 페르소나마다 하나씩, 페르소나 목록의 순서. 페르소나가 없으면 빈 목록"
PERSONA_STATUSES = "페르소나별 생성 결과 (OK 또는 FAILED). 페르소나 목록의 순서. 등록된 페르소나가 없으면 빈 목록"


class GeneratedQuestion(BaseModel):
    """사전 질문 한 건 (신입·경력 공통 항목)"""

    order: int = Field(description="질문 순서. 1부터")
    question_type_code: str | None = Field(
        default=None, description="이 질문을 만든 질문 생성 유형의 코드. 맞는 유형이 없으면 null"
    )
    question: str = Field(description="사전 질문")
    rationale: str = Field(description="질문 선정 근거")
    priority: int = Field(description="우선순위. 작을수록 먼저이며 order 와 같은 값입니다")
    follow_ups: list[str] = Field(
        default_factory=list, description="사전 꼬리질문 목록 (순서대로). 개수는 생성 설정의 꼬리질문 수 이하"
    )
    evaluation_guide: str = Field(default="", description="질문별 평가 가이드")
    persona_versions: list[PersonaVersion] = Field(default_factory=list, description=PERSONA_VERSIONS)


class FirstQuestionIndex(BaseModel):
    """첫 질문 지수 (경력만). 정의는 first_question_index 프롬프트에서 관리합니다."""

    score: int = Field(ge=0, le=100, description="첫 질문 지수. 0~100")
    reason: str = Field(default="", description="그 점수를 준 이유")


class ExperiencedQuestion(GeneratedQuestion):
    """경력의 사전 질문 = 공통 항목 + 첫 질문 지수"""

    first_question_index: FirstQuestionIndex = Field(description="첫 질문 지수")


QUESTION_STATUS = "OK: 생성 설정의 질문 수만큼 만듦. SHORT: 그보다 적게 만들어짐 (지원자 정보로 만들 내용이 모자람)"


class QuestionShortage(BaseModel):
    """설정한 수를 채우지 못한 질문 유형 한 건 (신입만. 2026-12-28 에 우리가 더했다: app/dsagent/per_type.py)"""

    question_type_code: str = Field(description="질문 생성 유형의 코드")
    question_type_name: str = Field(description="질문 생성 유형의 이름")
    made: int = Field(description="이 유형으로 만든 질문 수")
    target: int = Field(description="이 유형의 목표 질문 수 (생성 설정의 질문 수)")
    reason: str = Field(description="채우지 못한 이유 한 문장. AI 가 적지 않았으면 고정 문구")


class NewGradPreQuestionsResponse(BaseModel):
    applicant_id: str = Field(description=APPLICANT_ID)
    interview_type: InterviewType = Field(description=INTERVIEW_TYPE)
    generation_key: GenerationKey = Field(description=GENERATION_KEY)
    status: Literal["OK", "SHORT"] = Field(description=QUESTION_STATUS)
    used_jd: bool = Field(description="지원 직무 JD를 썼는지. 직무면접이면 true")
    questions: list[GeneratedQuestion] = Field(description="사전 질문 목록. 우선순위가 높은 것부터")
    persona_statuses: list[PersonaStatus] = Field(default_factory=list, description=PERSONA_STATUSES)
    shortages: list[QuestionShortage] = Field(
        default_factory=list, description="질문 수를 채우지 못한 유형 목록 (우선순위 순). 다 채웠으면 빈 목록"
    )
    target: int = Field(default=0, description="이번에 목표로 한 전체 질문 수 (유형 수 × 생성 설정의 질문 수)")


class ExperiencedPreQuestionsResponse(BaseModel):
    applicant_id: str = Field(description=APPLICANT_ID)
    interview_type: InterviewType = Field(description=INTERVIEW_TYPE)
    generation_key: GenerationKey = Field(description=GENERATION_KEY)
    status: Literal["OK", "SHORT"] = Field(description=QUESTION_STATUS)
    used_jd: bool = Field(description="지원 직무 JD를 썼는지. 직무면접이면 true")
    questions: list[ExperiencedQuestion] = Field(description="사전 질문 목록. 우선순위가 높은 것부터. 질문마다 첫 질문 지수 포함")
    persona_statuses: list[PersonaStatus] = Field(default_factory=list, description=PERSONA_STATUSES)


# ---------------------------------------------------------------------------
# 재생성과 페르소나 적용이 함께 쓰는 입력: 화면에 있는 기존 질문
#
#   에이전트 서버는 생성 결과를 저장하지 않으므로, 기존 질문은 백엔드가 요청 본문에 실어 보냅니다.
#   질문은 질문 pk(question_id)로, 꼬리질문은 질문 안에서의 순서(1부터)로 가리킵니다.
# ---------------------------------------------------------------------------


class ExistingFollowUp(BaseModel):
    """기존 사전 꼬리질문 한 건"""

    follow_up_id: str | None = Field(
        default=None, description="꼬리질문 pk. 있으면 꼬리질문 재생성 응답에 그대로 돌려줍니다. 없으면 생략"
    )
    text: str = Field(description="꼬리질문 문장")


class ExistingQuestion(BaseModel):
    """기존 사전 질문 한 건 (기본 질문. 페르소나 버전이 아닙니다)"""

    question_id: str = Field(description="질문 pk. 응답에 그대로 돌려줍니다")
    order: int = Field(description="질문 순서")
    question_type_code: str | None = Field(default=None, description="질문 생성 유형 코드. 없으면 null")
    question: str = Field(description="질문 문장")
    follow_ups: list[ExistingFollowUp] = Field(default_factory=list, description="사전 꼬리질문 목록 (순서대로)")


EXISTING_QUESTIONS = "화면에 있는 이 면접 유형의 기존 질문 전체 (질문마다 사전 꼬리질문 포함). 1건 이상"
TARGET_QUESTION_ID = "대상 질문의 pk. questions 안에 있는 질문이어야 합니다"

# ---------------------------------------------------------------------------
# 질문 한 건 재생성
#   대상 질문 하나만 새로 만듭니다. 선정 근거, 사전 꼬리질문, 평가 가이드, 페르소나별 버전도 함께 새로 만들고,
#   경력은 첫 질문 지수도 다시 매깁니다. 질문 유형과 순서는 대상 질문의 것을 그대로 이어받습니다.
# ---------------------------------------------------------------------------


class RegenerateQuestionRequest(BaseModel):
    """POST /new_grad/regenerate_question,  POST /experienced/regenerate_question"""

    applicant_id: str = Field(description=APPLICANT_ID)
    detail_type: ApplicantDetailType = Field(description=ANY_DETAIL_TYPE)
    interview_type: InterviewType = Field(description=INTERVIEW_TYPE)
    questions: list[ExistingQuestion] = Field(min_length=1, description=EXISTING_QUESTIONS)
    target_question_id: str = Field(description="재생성할 " + TARGET_QUESTION_ID)


class NewGradRegenerateQuestionResponse(BaseModel):
    applicant_id: str = Field(description=APPLICANT_ID)
    interview_type: InterviewType = Field(description=INTERVIEW_TYPE)
    generation_key: GenerationKey = Field(description=GENERATION_KEY)
    target_question_id: str = Field(description="재생성한 질문의 pk (요청 값 그대로). 백엔드는 이 질문을 응답의 question 으로 교체합니다")
    used_jd: bool = Field(description="지원 직무 JD를 썼는지. 직무면접이면 true")
    question: GeneratedQuestion = Field(description="새로 만든 질문. order, priority, question_type_code 는 대상 질문의 값과 같습니다")
    persona_statuses: list[PersonaStatus] = Field(default_factory=list, description=PERSONA_STATUSES)


class ExperiencedRegenerateQuestionResponse(NewGradRegenerateQuestionResponse):
    question: ExperiencedQuestion = Field(
        description="새로 만든 질문 (첫 질문 지수 포함). order, priority, question_type_code 는 대상 질문의 값과 같습니다"
    )


# ---------------------------------------------------------------------------
# 꼬리질문 한 건 재생성  (신입·경력 요청·응답 모양이 같습니다)
#   대상 질문 아래의 꼬리질문 하나만 새로 만들고, 그 꼬리질문의 페르소나별 버전도 함께 만듭니다.
# ---------------------------------------------------------------------------


class RegenerateFollowUpRequest(BaseModel):
    """POST /new_grad/regenerate_follow_up,  POST /experienced/regenerate_follow_up"""

    applicant_id: str = Field(description=APPLICANT_ID)
    detail_type: ApplicantDetailType = Field(description=ANY_DETAIL_TYPE)
    interview_type: InterviewType = Field(description=INTERVIEW_TYPE)
    questions: list[ExistingQuestion] = Field(min_length=1, description=EXISTING_QUESTIONS)
    target_question_id: str = Field(description="재생성할 꼬리질문이 달린 " + TARGET_QUESTION_ID)
    target_follow_up_order: int = Field(ge=1, description="재생성할 꼬리질문의 순서. 그 질문의 follow_ups 안에서 1부터 셉니다")


class PersonaFollowUpVersion(BaseModel):
    """새 꼬리질문을 페르소나 하나의 말투로 다시 쓴 것"""

    persona_id: str = Field(description="페르소나 pk")
    persona_name: str = Field(description="페르소나 이름")
    text: str = Field(description="페르소나 말투로 바꾼 꼬리질문")


class RegenerateFollowUpResponse(BaseModel):
    applicant_id: str = Field(description=APPLICANT_ID)
    interview_type: InterviewType = Field(description=INTERVIEW_TYPE)
    generation_key: GenerationKey = Field(description=GENERATION_KEY)
    target_question_id: str = Field(description="꼬리질문이 달린 질문의 pk (요청 값 그대로)")
    target_follow_up_order: int = Field(description="재생성한 꼬리질문의 순서 (요청 값 그대로)")
    follow_up_id: str | None = Field(default=None, description="재생성한 꼬리질문의 pk (요청에 있던 값 그대로). 요청에 없었으면 null")
    text: str = Field(description="새로 만든 꼬리질문")
    persona_versions: list[PersonaFollowUpVersion] = Field(
        default_factory=list, description="새 꼬리질문의 " + PERSONA_VERSIONS
    )
    persona_statuses: list[PersonaStatus] = Field(default_factory=list, description=PERSONA_STATUSES)


# ---------------------------------------------------------------------------
# 페르소나 적용  (신입·경력 요청·응답 모양이 같습니다)
#   기본 질문은 그대로 두고 페르소나별 버전만 다시 만듭니다.
#   예: 페르소나를 추가하거나 고친 뒤, 사전 질문 생성에서 특정 페르소나만 실패한 뒤.
# ---------------------------------------------------------------------------


class PersonaQuestionsRequest(BaseModel):
    """POST /new_grad/persona_questions,  POST /experienced/persona_questions"""

    applicant_id: str = Field(description=APPLICANT_ID)
    detail_type: ApplicantDetailType = Field(description=ANY_DETAIL_TYPE)
    interview_type: InterviewType = Field(description=INTERVIEW_TYPE)
    questions: list[ExistingQuestion] = Field(min_length=1, description=EXISTING_QUESTIONS)


class PersonaQuestionItem(BaseModel):
    """기존 질문 한 건의 페르소나별 버전"""

    question_id: str = Field(description="질문 pk (요청 값 그대로)")
    order: int = Field(description="질문 순서 (요청 값 그대로)")
    persona_versions: list[PersonaVersion] = Field(default_factory=list, description=PERSONA_VERSIONS)


class PersonaQuestionsResponse(BaseModel):
    applicant_id: str = Field(description=APPLICANT_ID)
    interview_type: InterviewType = Field(description=INTERVIEW_TYPE)
    generation_key: GenerationKey = Field(description=GENERATION_KEY)
    questions: list[PersonaQuestionItem] = Field(description="요청의 질문마다 한 건. 요청의 순서 그대로")
    persona_statuses: list[PersonaStatus] = Field(description="페르소나별 생성 결과 (OK 또는 FAILED). 페르소나 목록의 순서")


# ---------------------------------------------------------------------------
# 평가 리포트 (경력만)
# ---------------------------------------------------------------------------


class EvaluationReportRequest(BaseModel):
    """POST /experienced/evaluation_report"""

    interview_id: str = Field(description="면접 pk")
    callback_url: str | None = Field(
        default=None, description="있으면 작업이 끝났을 때 이 주소로 작업 결과(JobResponse)를 POST 합니다"
    )


class ReportSection(BaseModel):
    """리포트 항목 하나에 대한 서술"""

    item_name: str = Field(description="리포트 항목 이름 (리포트 생성 지침의 항목 이름과 같습니다)")
    strengths: str = Field(default="", description="잘 드러난 점")
    weaknesses: str = Field(default="", description="미흡한 점")
    quotes: list[str] = Field(default_factory=list, description="근거가 된 답변 인용")
    undetermined: str = Field(default="", description="판단할 수 없는 경우 그 이유")


class VerificationResult(BaseModel):
    """사전 리포트의 검증 내용이 면접에서 확인됐는지"""

    issue: str = Field(description="검증해야 할 내용 (사전 리포트의 issue)")
    status: Literal["CONFIRMED", "PARTIAL", "NOT_CONFIRMED"] = Field(
        description="CONFIRMED: 확인됨. PARTIAL: 일부 확인. NOT_CONFIRMED: 확인 안 됨"
    )
    quote: str = Field(default="", description="근거가 된 답변 인용")


class DialogueTurn(BaseModel):
    """대화 한 차례"""

    speaker: Literal["INTERVIEWER", "CANDIDATE"] = Field(description="INTERVIEWER: 면접위원. CANDIDATE: 지원자")
    text: str = Field(description="발화 내용")


class EvaluationReport(BaseModel):
    interview_id: str = Field(description="면접 pk")
    applicant_id: str = Field(description=APPLICANT_ID)
    interview_type: InterviewType = Field(description=INTERVIEW_TYPE)
    sections: list[ReportSection] = Field(description="리포트 항목별 서술. 리포트 생성 지침의 항목 순서")
    verification_results: list[VerificationResult] = Field(description="검증해야 할 내용별 확인 결과")
    dialogue: list[DialogueTurn] = Field(description="면접 전체 대화. 음성을 다시 받아 적고 화자를 다시 나눈 결과")


class JobResponse(BaseModel):
    """평가 리포트 작업의 상태와 결과"""

    job_id: str = Field(description="작업 pk. 작업 조회에 씁니다")
    status: Literal["PENDING", "RUNNING", "SUCCEEDED", "FAILED"] = Field(
        description="PENDING: 대기. RUNNING: 생성 중. SUCCEEDED: 완료. FAILED: 실패"
    )
    result: EvaluationReport | None = Field(default=None, description="평가 리포트. SUCCEEDED 일 때만 들어 있습니다")
    error_code: str | None = Field(default=None, description="FAILED 일 때의 오류 코드")
    error_message: str | None = Field(default=None, description="FAILED 일 때의 오류 설명")

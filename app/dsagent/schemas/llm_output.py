"""LLM이 돌려줘야 하는 답의 모양. 작업(프롬프트)마다 하나씩 있습니다.

LLM에게 "이 JSON 형식으로만 답하라"고 강제할 때 이 모델들을 씁니다.
프롬프트 파일(prompts/<작업>/...)을 고쳐 출력 항목을 바꾸면 여기 모델도 같이 고쳐야 합니다.

    작업(프롬프트 폴더)        출력 모델
    key_career             →  KeyCareerOutput
    verification           →  VerificationOutput
    question               →  QuestionsOutput
    question_regenerate    →  QuestionDraft            (질문 한 건)
    follow_up_regenerate   →  FollowUpRegenerateOutput (꼬리질문 한 건)
    first_question_index   →  FirstQuestionIndexOutput
    persona_question       →  PersonaOutput
    live_refine            →  RefineOutput
    live_detect            →  DetectOutput
    live_followup          →  FollowUpOutput
    report_diarize         →  DiarizeOutput
    evaluation_report      →  ReportOutput
"""

from pydantic import BaseModel, Field

from app.dsagent.schemas.api import DialogueTurn, ReportSection, VerificationResult
from app.dsagent.schemas.common import KeyCareer, Speaker, VerificationItem

# ----- 사전 리포트 -----


class KeyCareerOutput(BaseModel):
    items: list[KeyCareer]


class VerificationOutput(BaseModel):
    items: list[VerificationItem]


# ----- 사전 질문 -----


class QuestionDraft(BaseModel):
    """LLM이 만든 질문 초안. 순서·우선순위·개수 제한은 코드(검수 단계)가 정합니다."""

    question_type_code: str | None = None
    question: str
    rationale: str
    follow_ups: list[str] = Field(default_factory=list)
    evaluation_guide: str = ""


class QuestionsOutput(BaseModel):
    questions: list[QuestionDraft]


class FollowUpRegenerateOutput(BaseModel):
    """재생성한 사전 꼬리질문 한 건"""

    text: str


class FirstQuestionIndexItem(BaseModel):
    order: int  # 어느 질문의 지수인지 (질문의 order)
    score: int = Field(ge=0, le=100)
    reason: str = ""


class FirstQuestionIndexOutput(BaseModel):
    items: list[FirstQuestionIndexItem]


# ----- 페르소나 적용 -----


class PersonaQuestionDraft(BaseModel):
    """LLM이 페르소나 말투로 다시 쓴 질문 한 건."""

    question_id: str  # 원본 질문을 가리키는 값 (프롬프트에 넣은 값을 그대로 돌려줘야 합니다)
    question: str  # 다시 쓴 질문
    follow_ups: list[str] = Field(default_factory=list)  # 다시 쓴 사전 꼬리질문 (원본과 같은 개수, 같은 순서)


class PersonaOutput(BaseModel):
    items: list[PersonaQuestionDraft]


# ----- 실시간 질문 -----


class RefineOutput(BaseModel):
    refined_text: str  # 다듬은 문장
    speaker: Speaker  # 면접위원인지 지원자인지


class DetectOutput(BaseModel):
    is_question: bool  # 질문인지 (진행 발언이면 false)
    matched_id: str | None = None  # 일치하는 후보 질문의 id
    confidence: float = Field(default=0.0, ge=0.0, le=1.0)  # 확신도


class FollowUpDraft(BaseModel):
    text: str
    rationale: str = ""


class FollowUpOutput(BaseModel):
    items: list[FollowUpDraft]


# ----- 평가 리포트 -----


class DiarizeOutput(BaseModel):
    turns: list[DialogueTurn]


class ReportOutput(BaseModel):
    sections: list[ReportSection]
    verification_results: list[VerificationResult]

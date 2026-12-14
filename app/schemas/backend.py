"""Agent → 백엔드 내부 REST 스키마 (API 명세 5장)."""

from __future__ import annotations

from typing import Any

from pydantic import Field, field_validator

from app.schemas.common import CamelModel, FollowUpOrigin, InterviewMode, InterviewType, RoomStatus, Speaker, Track, WireId
from app.schemas.internal import BankQuestion, PersonaSetting


class ContextQuestion(CamelModel):
    id: WireId
    source: str = ""
    category: str = ""
    text: str


class FollowUpConfig(CamelModel):
    """방 정보의 `followUp`: 관리자가 에이전트 관리 > 꼬리 질문 추천에서 정한 값(새 목업 v2 기준 제안).

    범위를 여기서 막지 않는다(방 정보를 못 읽으면 면접이 멈춘다). count 는 쓰는 곳에서 1~3으로 맞춘다.
    """

    prompt: str = ""  # AI에게 주는 지침
    count: int | None = None  # 한 번에 추천하는 꼬리 질문 수. 없으면 기존 상한을 쓴다
    ban: str = ""  # 금지 질문(면접 중)


class RoomContext(CamelModel):
    room_id: WireId
    interview_id: WireId | None = None
    status: RoomStatus = RoomStatus.LIVE
    track: Track = Track.NEW_GRAD
    interview_type: InterviewType = InterviewType.JOB
    mode: InterviewMode = InterviewMode.OFFLINE
    job_title: str = ""
    jd_text: str = ""
    candidate_brief: str = ""
    questions: list[ContextQuestion] = Field(default_factory=list)
    question_bank: list[BankQuestion] = Field(default_factory=list)
    follow_up: FollowUpConfig | None = None  # 없거나 null 이면 관리자 설정 없이 만든다
    # 이 면접에 적용되는 페르소나(API 명세 5장). 꼬리 질문의 표현에 반영한다. 없거나 null 이면 반영하지 않는다
    persona: PersonaSetting | None = None

    @field_validator("persona", mode="before")
    @classmethod
    def _lenient_persona(cls, value: Any) -> Any:
        """방 정보를 못 읽으면 면접이 멈춘다. 페르소나의 모양이 어긋나도 막지 않는다: 글자인 칸만 받고, 받을 것이 없으면 없는 것으로 본다."""
        if not isinstance(value, dict):
            return None
        kept = {k: v for k, v in value.items() if isinstance(v, str)}
        return kept or None


class UtteranceItem(CamelModel):
    seq: int
    speaker: Speaker
    speaker_method: str  # API 명세의 SpeakerMethod 문자열(RULE은 나가기 전에 바뀐다)
    raw_text: str
    refined_text: str
    start_ms: int
    end_ms: int
    matched_question_id: WireId | None = None


class UtterancesRequest(CamelModel):
    items: list[UtteranceItem]


class FollowUpItem(CamelModel):
    client_id: str
    text: str
    rationale: str = ""
    origin: FollowUpOrigin = FollowUpOrigin.ANSWER  # 꼬리 질문의 출처(제안 필드)


class FollowUpsRequest(CamelModel):
    based_on_seq: int
    items: list[FollowUpItem]
    model: str | None = None  # 추천을 만든 모델 이름(llm.fast. 백엔드가 추천 줄에 남긴다. 2026-12-15)


class RefinedTranscriptRequest(CamelModel):
    stt_model: str
    items: list[UtteranceItem]


class BackendEvent(CamelModel):
    type: str  # POST_STT_FAILED | AUDIO_DROPPED | QUESTION_ASKED
    message: str = ""
    data: dict[str, Any] = Field(default_factory=dict)

"""Agent → 백엔드 내부 REST 스키마 (API 명세 5장)."""

from __future__ import annotations

from typing import Any

from pydantic import Field

from app.schemas.common import CamelModel, FollowUpOrigin, InterviewMode, InterviewType, RoomStatus, Speaker, Track, WireId
from app.schemas.internal import BankQuestion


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


class RefinedTranscriptRequest(CamelModel):
    stt_model: str
    items: list[UtteranceItem]


class BackendEvent(CamelModel):
    type: str  # POST_STT_FAILED | AUDIO_DROPPED | QUESTION_ASKED
    message: str = ""
    data: dict[str, Any] = Field(default_factory=dict)

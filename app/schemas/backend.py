"""Agent → 백엔드 내부 REST 스키마 (API 명세 5장)."""

from __future__ import annotations

from typing import Any

from pydantic import Field, field_validator

from app.schemas.common import CamelModel, FollowUpOrigin, InterviewMode, InterviewType, RoomStatus, Speaker, Track, WireId
from app.schemas.internal import CheckPoint, PersonaSetting


class ContextFollowUp(CamelModel):
    """준비된 질문에 딸린, 아직 숨겨 둔 예상 꼬리 질문(API 명세 5장. 2026-12-24)."""

    id: WireId
    text: str


class ContextQuestion(CamelModel):
    id: WireId
    source: str = ""
    category: str = ""
    text: str
    follow_ups: list[ContextFollowUp] = Field(default_factory=list)  # PREPARED 추천으로 보낸다. 없으면 보내지 않는다

    @field_validator("follow_ups", mode="before")
    @classmethod
    def _lenient_follow_ups(cls, value: Any) -> Any:
        """방 정보를 못 읽으면 면접이 멈춘다. 모양이 어긋난 예상 꼬리 질문은 막지 않고 버린다."""
        if not isinstance(value, list):
            return []
        return [v for v in value if isinstance(v, dict) and isinstance(v.get("id"), (int, str))
                and not isinstance(v.get("id"), bool) and isinstance(v.get("text"), str) and v["text"].strip()]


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
    follow_up: FollowUpConfig | None = None  # 없거나 null 이면 관리자 설정 없이 만든다
    # 이 면접에 적용되는 페르소나(API 명세 5장). 꼬리 질문의 표현에 반영한다. 없거나 null 이면 반영하지 않는다
    persona: PersonaSetting | None = None
    # 면접 전에 만든 확인할 점(API 명세 5장. 2026-12-24). 꼬리 질문을 만들 때 입력으로 넣는다. 없으면 넣지 않는다
    check_points: list[CheckPoint] = Field(default_factory=list)
    # 그 방에 저장된 실시간 전사의 마지막 seq 와 그 말의 endMs(API 명세 5장). 면접 도중 Agent 가 다시 켜지면 그 뒤부터 잇는다
    last_seq: int = 0
    last_end_ms: int = 0

    @field_validator("check_points", mode="before")
    @classmethod
    def _lenient_check_points(cls, value: Any) -> Any:
        """모양이 어긋난 확인할 점은 방 정보를 막지 않고 버린다: 글자인 칸만 받고, 제목도 내용도 없으면 뺀다."""
        items = [{k: v for k, v in item.items() if isinstance(v, str)}
                 for item in (value if isinstance(value, list) else []) if isinstance(item, dict)]
        return [i for i in items if (i.get("title") or "").strip() or (i.get("detail") or "").strip()]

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
    prepared_question_id: WireId | None = None  # PREPARED 일 때 그 예상 꼬리 질문의 id(백엔드가 id 로 먼저 찾는다)


class FollowUpsRequest(CamelModel):
    based_on_seq: int
    items: list[FollowUpItem]
    model: str | None = None  # 추천을 만든 모델 이름(llm.fast. 백엔드가 추천 줄에 남긴다. 2026-12-15)

    def to_wire(self) -> dict:
        out = super().to_wire()
        for item in out["items"]:
            if item.get("preparedQuestionId") is None:
                item.pop("preparedQuestionId", None)  # 답을 듣고 만든 추천에는 싣지 않는다(API 명세 5장)
        return out


class RefinedTranscriptRequest(CamelModel):
    stt_model: str
    items: list[UtteranceItem]
    # 이 번호까지의 실시간 전사는 그대로 두고 그 뒤에 items 를 붙인다(API 명세 5장). 0 이면 통째로 바꾼다
    after_seq: int = 0


class BackendEvent(CamelModel):
    type: str  # POST_STT_FAILED | AUDIO_DROPPED | QUESTION_ASKED
    message: str = ""
    data: dict[str, Any] = Field(default_factory=dict)

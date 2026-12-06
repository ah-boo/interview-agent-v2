"""API 명세 공통 타입: camelCase 모델과 열거형 (docs/contract/api-contract.md 1장)."""

from __future__ import annotations

from enum import Enum

from pydantic import BaseModel, ConfigDict
from pydantic.alias_generators import to_camel


class CamelModel(BaseModel):
    """JSON은 camelCase, 파이썬 코드는 snake_case."""

    model_config = ConfigDict(
        alias_generator=to_camel,
        populate_by_name=True,
        extra="ignore",
        use_enum_values=True,
    )

    def to_wire(self) -> dict:
        return self.model_dump(by_alias=True, mode="json")


# 방 · 면접 · 질문 ID. 지금은 숫자이고, 새 DB 구상에서는 글자(`ERM…` · `EIV…` · `EQI…`)가 된다(3단계 7번).
# 바꾸는 동안 둘 다 받고, 받은 모양 그대로 돌려보낸다(pydantic 의 union 은 숫자는 숫자로, 글자는 글자로 둔다).
WireId = int | str


class Track(str, Enum):
    NEW_GRAD = "NEW_GRAD"
    EXPERIENCED = "EXPERIENCED"


class InterviewType(str, Enum):
    JOB = "JOB"
    PERSONALITY = "PERSONALITY"


class InterviewMode(str, Enum):
    OFFLINE = "OFFLINE"
    ONLINE = "ONLINE"


class RoomStatus(str, Enum):
    CREATED = "CREATED"
    LIVE = "LIVE"
    ENDED = "ENDED"


class Speaker(str, Enum):
    INTERVIEWER = "INTERVIEWER"
    CANDIDATE = "CANDIDATE"
    UNKNOWN = "UNKNOWN"


class SpeakerMethod(str, Enum):
    """API 명세의 SpeakerMethod. 규칙 판정(RULE)도 API 명세에 있는 값이다.

    밖으로 나갈 때는 `wire_speaker_method()`가 RULE을 설정값(기본 RULE, API 명세에 있는 값)으로 내보낸다.
    """

    MANUAL = "MANUAL"
    QUESTION_MATCH = "QUESTION_MATCH"
    LLM = "LLM"
    CHANNEL = "CHANNEL"
    NONE = "NONE"
    RULE = "RULE"  # 말투 규칙으로 판정(밖으로 나가는 값은 SPEAKER_RULE_WIRE_METHOD 로 바꿀 수 있다)


def wire_speaker_method(method: SpeakerMethod | str, rule_as: str = "RULE") -> str:
    value = method.value if isinstance(method, SpeakerMethod) else str(method)
    return rule_as if value == SpeakerMethod.RULE.value else value


class FollowUpOrigin(str, Enum):
    """추천한 꼬리 질문의 출처(새 목업 v2 기준 제안 값. 화면의 FOLLOW_UP_ORIGIN 과 이름이 같다)."""

    PREPARED = "PREPARED"  # 미리 만든 예상 꼬리 질문을 추천함(방 정보에 예상 꼬리 질문이 오지 않아 아직 내보내지 않는다)
    ANSWER = "ANSWER"  # 지원자의 답변에서 만듦


class QuestionSource(str, Enum):
    JD = "JD"
    RESUME = "RESUME"
    BANK = "BANK"
    FOLLOW_UP = "FOLLOW_UP"
    MANUAL = "MANUAL"


class ReportBasis(str, Enum):
    LIVE = "LIVE"
    REFINED = "REFINED"


class ReportDetail(str, Enum):
    BRIEF = "BRIEF"
    DETAILED = "DETAILED"


class AudioRetention(str, Enum):
    MEMORY_ONLY = "MEMORY_ONLY"
    KEEP = "KEEP"


class ErrorBody(CamelModel):
    code: str
    message: str
    details: dict = {}

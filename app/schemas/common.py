"""API 명세 공통 타입: camelCase 모델과 열거형 (docs/contract/api-contract.md 1장)."""

from __future__ import annotations

from enum import Enum

from typing import Any

from pydantic import BaseModel, ConfigDict, model_validator
from pydantic.alias_generators import to_camel


class CamelModel(BaseModel):
    """JSON은 camelCase, 파이썬 코드는 snake_case."""

    model_config = ConfigDict(
        alias_generator=to_camel,
        populate_by_name=True,
        extra="ignore",
        use_enum_values=True,
    )

    @model_validator(mode="before")
    @classmethod
    def _null_means_absent(cls, data: Any) -> Any:
        """null 로 온 칸은 오지 않은 것으로 본다(기본값을 쓴다).

        백엔드(Jackson)는 값이 없는 칸을 null 로 보낸다(예: 사전 리포트 요청의 jdText). 글자 칸이 null 을 받지 못해
        요청 전체가 400 이 되던 것을 막는다(2026-12-06. 실제 백엔드와 붙여 보고 찾았다). 꼭 있어야 하는 칸이 null 이면 "없다"는 오류가 난다.
        """
        if isinstance(data, dict):
            return {k: v for k, v in data.items() if v is not None}
        return data

    def to_wire(self) -> dict:
        return self.model_dump(by_alias=True, mode="json")


# 방 · 면접 · 질문 ID. 백엔드는 새 DB 구상의 글자(`ERM…` · `EIV…` · `EQI…`)를 보낸다(2026-12-06).
# 옛 숫자도 받고, 받은 모양 그대로 돌려보낸다(pydantic 의 union 은 숫자는 숫자로, 글자는 글자로 둔다).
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

    PREPARED = "PREPARED"  # 미리 만든 예상 꼬리 질문을 추천함(방 정보의 questions[].followUps. 모델을 부르지 않는다)
    ANSWER = "ANSWER"  # 지원자의 답변에서 만듦


class QuestionSource(str, Enum):
    JD = "JD"
    RESUME = "RESUME"
    BANK = "BANK"  # 없앤 예전 값(질문 은행. 2026-12-15 없앰). 받을 수는 있게 남긴다(API 명세 1장 QuestionSource)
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

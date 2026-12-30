"""여러 곳에서 함께 쓰는 작은 모델."""

from enum import StrEnum

from pydantic import BaseModel, Field


class Speaker(StrEnum):
    """면접 대화의 화자"""

    INTERVIEWER = "INTERVIEWER"  # 면접위원
    CANDIDATE = "CANDIDATE"  # 지원자


class Evidence(BaseModel):
    """생성 결과의 근거. 지원자 정보의 어디에서 나왔는지 남깁니다."""

    source: str = Field(description="근거가 된 지원자 정보 위치. 예: 경력 > A사, 첨부파일 > 포트폴리오.pdf")
    quote: str = Field(description="근거가 된 원문 발췌")


class KeyCareer(BaseModel):
    """핵심 이력 한 건 (사전 리포트)"""

    title: str = Field(description="핵심 이력의 제목. 예: B사 플랫폼 개발 파트 리더")
    summary: str = Field(description="핵심 이력 요약")
    evidence: list[Evidence] = Field(default_factory=list, description="근거 목록")


class VerificationItem(BaseModel):
    """검증해야 할 내용 한 건 (사전 리포트)"""

    question_type_code: str | None = Field(
        default=None, description="연결된 질문 생성 유형 코드. 맞는 유형이 없으면 null"
    )
    issue: str = Field(description="면접에서 확인해야 할 내용")
    reason: str = Field(description="확인이 필요한 이유")
    priority: int = Field(default=100, description="작을수록 먼저. 질문 생성 유형의 우선순위를 따릅니다")
    evidence: list[Evidence] = Field(default_factory=list, description="근거 목록")

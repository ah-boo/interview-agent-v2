"""생성 기준 체계: 지원자 유형 - 지원자 상세 유형 - 면접 유형.

이 세 값의 조합(GenerationKey)으로 "어떤 프롬프트 파일을 쓸지"와
"DB에서 어떤 기준(질문 유형·우선순위, 꼬리질문 지침, 리포트 지침, 생성 설정)을 가져올지"가 정해집니다.

세 값은 이 서버가 판단하지 않습니다. 백엔드가 정해서 알려 줍니다.

    지원자 유형    엔드포인트 경로로 정해집니다          /new_grad/...  또는  /experienced/...
    상세 유형      백엔드가 엔드포인트를 호출할 때 보냅니다  (요청의 detail_type)
    면접 유형      백엔드가 엔드포인트를 호출할 때 보냅니다  (요청의 interview_type)
                  단, 신입 사전 리포트는 면접 유형을 받지 않고 있는 유형을 모두 만듭니다.
"""

from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.dsagent.errors import DomainError


class ApplicantType(StrEnum):
    """지원자 유형"""

    NEW_GRAD = "NEW_GRAD"  # 신입
    EXPERIENCED = "EXPERIENCED"  # 경력


class ApplicantDetailType(StrEnum):
    """지원자 상세 유형"""

    # 신입
    OPEN_RECRUIT = "OPEN_RECRUIT"  # 공채
    INTERN = "INTERN"  # 인턴
    SCHOLARSHIP = "SCHOLARSHIP"  # 장학생
    # 경력
    NEW_PHD = "NEW_PHD"  # 신입박사
    CORP_CAREER = "CORP_CAREER"  # 기업경력
    CORP_CAREER_PHD = "CORP_CAREER_PHD"  # 기업경력+박사
    CORP_CAREER_MASTER = "CORP_CAREER_MASTER"  # 기업경력+석사


class InterviewType(StrEnum):
    """면접 유형"""

    PERSONALITY = "PERSONALITY"  # 인성면접
    JOB = "JOB"  # 직무면접


# 지원자 유형마다 가질 수 있는 상세 유형
DETAIL_TYPES = {
    ApplicantType.NEW_GRAD: {
        ApplicantDetailType.OPEN_RECRUIT,
        ApplicantDetailType.INTERN,
        ApplicantDetailType.SCHOLARSHIP,
    },
    ApplicantType.EXPERIENCED: {
        ApplicantDetailType.NEW_PHD,
        ApplicantDetailType.CORP_CAREER,
        ApplicantDetailType.CORP_CAREER_PHD,
        ApplicantDetailType.CORP_CAREER_MASTER,
    },
}


class GenerationKey(BaseModel):
    """생성 기준을 찾는 키 (지원자 유형, 상세 유형, 면접 유형)."""

    model_config = ConfigDict(frozen=True)

    applicant_type: ApplicantType = Field(description="지원자 유형. NEW_GRAD(신입) 또는 EXPERIENCED(경력)")
    detail_type: ApplicantDetailType = Field(
        description="지원자 상세 유형. 신입: OPEN_RECRUIT, INTERN, SCHOLARSHIP / "
        "경력: NEW_PHD, CORP_CAREER, CORP_CAREER_PHD, CORP_CAREER_MASTER"
    )
    interview_type: InterviewType = Field(description="면접 유형. PERSONALITY(인성면접) 또는 JOB(직무면접)")

    @model_validator(mode="after")
    def _check_combination(self) -> "GenerationKey":
        # 예: 신입인데 상세 유형이 '기업경력'이면 잘못된 조합
        if self.detail_type not in DETAIL_TYPES[self.applicant_type]:
            raise ValueError(f"{self.applicant_type} 지원자에게 없는 상세 유형입니다: {self.detail_type}")
        return self

    def as_query_params(self) -> dict[str, str]:
        """백엔드 조회 API에 붙이는 쿼리 파라미터."""
        return {
            "applicantType": self.applicant_type.value,
            "detailType": self.detail_type.value,
            "interviewType": self.interview_type.value,
        }


def make_key(
    applicant_type: ApplicantType, detail_type: ApplicantDetailType, interview_type: InterviewType
) -> GenerationKey:
    """생성 기준 키를 만듭니다. 조합이 맞지 않으면(예: 신입 엔드포인트에 '기업경력') 요청 오류로 알립니다."""
    try:
        return GenerationKey(applicant_type=applicant_type, detail_type=detail_type, interview_type=interview_type)
    except ValueError:
        raise DomainError(
            f"{applicant_type.value} 지원자에게 없는 상세 유형입니다: {detail_type.value}",
            code="INVALID_TYPE_COMBINATION",
        ) from None


def check_detail_type(applicant_type: ApplicantType, detail_type: ApplicantDetailType) -> None:
    """상세 유형이 그 지원자 유형의 것인지만 확인합니다. (면접 유형을 아직 모를 때 씁니다. 예: 페르소나 적용)"""
    if detail_type not in DETAIL_TYPES[applicant_type]:
        raise DomainError(
            f"{applicant_type.value} 지원자에게 없는 상세 유형입니다: {detail_type.value}",
            code="INVALID_TYPE_COMBINATION",
        )

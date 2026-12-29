"""지원자 자료가 들어오는 문의 블라인드(2026-12-29). 우리가 쓴 파일이다(들여온 파일은 고치지 않는다).

원본의 `backend.get_applicant` 를 바꿔 끼워, 백엔드에서 받은 지원자 자료를 이 서버의 블라인드 규칙
(config/blind_rules.yaml)으로 거른 뒤 그래프에 준다: 금지 칸(성별 · 나이 등의 키)은 값과 함께 지우고,
글 안에서 금지 항목이 든 문장은 가린다. 사전 리포트 · 질문 · 다시 만들기 · 학력 경력 요약이 모두 이 조회 하나로
지원자를 읽으므로 여기 한 곳이면 된다. 모델 호출부(llm.py)에는 두지 않는다(사용자 결정: 호출부는 호출만 한다).

하지 않는 것: 지원자 pk(applicant_id · job_id)는 그대로 둔다(JD 를 그 값으로 찾는다). 결과(모델이 쓴 글)는 검사하지 않는다.
"""

from __future__ import annotations

from app.blind.filter import BlindFilter
from app.dsagent import backend
from app.dsagent.domain import ApplicantType
from app.dsagent.schemas.backend_data import Applicant

_blind: BlindFilter | None = None


def install(blind: BlindFilter) -> None:
    """Container 가 만들어질 때마다 불린다(app/dsagent/__init__.py)."""
    global _blind
    _blind = blind
    backend.get_applicant = _get_applicant


async def _get_applicant(applicant_type: ApplicantType, applicant_id: str) -> Applicant:
    """원본의 backend.get_applicant 대신 쓴다: 같은 조회를 한 뒤 프로필과 첨부 글을 거른다."""
    data = await backend._request("GET", f"/applicants/{applicant_id}", params={"applicantType": applicant_type.value})
    applicant = Applicant.model_validate(data).model_dump()  # 모양이 어긋나면 원본과 같은 오류(502)가 먼저 난다
    filtered, _ = _blind.filter_profile({"profile": applicant["profile"], "attachments": applicant["attachments"]})
    return Applicant.model_validate({**applicant, **filtered})

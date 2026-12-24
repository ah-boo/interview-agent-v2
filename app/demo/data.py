"""데모 데이터: 백엔드 없이(fake backend) 방을 돌릴 때 쓰는 context."""

from __future__ import annotations

from typing import Any

DEMO_JD = (
    "임베디드 SW 개발, C/C++ 펌웨어 설계와 구현, RTOS 기반 태스크 설계, 디바이스 드라이버 개발, "
    "코드 리뷰와 단위 테스트, 하드웨어 팀과의 협업"
)

# 준비된 질문의 ID 는 백엔드와 같은 글자(`EQI` + 날짜 8자리 + 번호 8자리. 2026-12-06 부터. 앞에는 숫자 7001~ 이었다)
DEMO_QUESTIONS: list[dict[str, Any]] = [
    {"id": "EQI2026120600007001", "source": "RESUME", "category": "프로젝트", "text": "캡스톤 프로젝트에서 맡은 역할은 무엇이었나요?"},
    {"id": "EQI2026120600007002", "source": "RESUME", "category": "프로젝트", "text": "프로젝트에서 가장 어려웠던 문제와 해결 방법을 설명해 주세요."},
    {"id": "EQI2026120600007003", "source": "JD", "category": "직무", "text": "RTOS 환경에서 태스크 간 동기화는 어떻게 처리하나요?"},
    {"id": "EQI2026120600007004", "source": "JD", "category": "직무", "text": "코드 리뷰에서 받은 피드백 중 기억에 남는 것은 무엇인가요?"},
    {"id": "EQI2026120600007005", "source": "RESUME", "category": "경력", "text": "인턴 기간에 맡았던 업무를 소개해 주세요."},
]

DEMO_BRIEF = (
    "임베디드 프로젝트 경험이 뚜렷한 SW 지원자. 캡스톤에서 펌웨어 담당, STM32 기반 센서 수집 모듈 개발, "
    "반도체 장비 업체 인턴 2개월."
)

# 방 정보의 followUp 예시(에이전트 관리 > 꼬리 질문 추천의 기본값). demo_context 에 넘기면 방 정보에 실린다
DEMO_FOLLOW_UP: dict[str, Any] = {
    "prompt": "답변에서 구체적이지 않은 부분을 찾아 사실과 본인의 역할을 확인하는 질문을 만든다.",
    "count": 2,
    "ban": "전 직장의 영업 비밀에 해당하는 내용은 묻지 않는다.",
}


def demo_context(room_id: str, follow_up: dict[str, Any] | None = None) -> dict[str, Any]:
    """follow_up 을 주면 방 정보에 followUp 으로 싣는다. 기본은 싣지 않는다(관리자 설정이 없는 방)."""
    extra = {"followUp": follow_up} if follow_up is not None else {}
    return extra | {
        "roomId": room_id, "interviewId": 501, "status": "LIVE", "track": "NEW_GRAD", "interviewType": "JOB",
        "mode": "OFFLINE", "jobTitle": "SW개발", "jdText": DEMO_JD, "candidateBrief": DEMO_BRIEF,
        "questions": DEMO_QUESTIONS,
    }

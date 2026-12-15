"""데모 데이터: 백엔드 없이(fake backend) 방을 돌릴 때 쓰는 context와 브리핑 요청 예시."""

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

DEMO_PROFILE: dict[str, Any] = {
    # 대상 조건의 「지원자 정보.항목」과 같은 이름(API 명세 4.1)
    "기본사항": {"지원직군": "SW개발", "최종학력": "학사"},
    "학력사항": [{"학력": "학사", "입학년월": "2020-03", "졸업년월": "2026-02", "졸업여부": "졸업", "학교명": "한국대학교",
                  "전공명": "전자공학", "만점학점": "4.5", "환산학점": "3.9"}],
    "입력과목": [{"전공과목명": "자료구조"}, {"전공과목명": "운영체제"}, {"전공과목명": "임베디드시스템"}],
    "에세이": {"에세이주제1": "지원동기", "에세이1": "하드웨어와 맞닿은 소프트웨어를 만들고 싶어 지원했습니다. 동아리에서 3년간 펌웨어를 개발했습니다."},
    "대내외활동": [{"활동구분": "프로젝트", "시작년월": "2025-03", "종료년월": "2025-06", "활동명": "스마트 팜 센서 노드 캡스톤", "활동상세설명": "STM32 기반 센서 수집 펌웨어와 통신 프로토콜을 설계했습니다."}],
    "경력사항": [{"근무처": "에이비씨테크", "직무": "펌웨어 인턴", "인턴여부": "Y", "경력상세설명": "장비 제어 보드의 로그 수집 기능을 개발했습니다."}],
    "어학및자격사항": [{"자격종류": "정보처리기사"}],
    "시스템 계산": {"최대 공백 기간(개월)": 0, "졸업 후 경과(개월)": 10},
}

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


def demo_briefing_request() -> dict[str, Any]:
    return {
        "track": "NEW_GRAD", "interviewType": "JOB", "jobTitle": "SW개발", "jdText": DEMO_JD,
        "candidate": {"profile": DEMO_PROFILE}, "questionCount": {"jd": 4, "resume": 6},
    }

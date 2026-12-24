"""Mock 백엔드: 백엔드가 준비되기 전에 쓰는 예시 데이터.

.env 의 USE_MOCK_BACKEND=true 일 때만 쓰입니다. 실제 백엔드를 붙인 뒤에는 이 파일을 지워도 됩니다.
(지울 때는 app/backend.py 의 `if settings.use_mock_backend:` 두 줄과 import 도 함께 지우세요.)

아래 데이터는 "백엔드가 이런 JSON을 돌려주면 된다"는 응답 예시이기도 합니다.

    들어 있는 예시
      지원자     A-NEW-001 (신입),  A-EXP-001 (경력)
                 상세 유형과 면접 유형은 지원자 정보에 없습니다. 엔드포인트를 호출할 때 보냅니다.
      지원 직무   JOB-SW
      질문       A-EXP-001: Q-1, Q-2 (직무면접. 면접 방 컨텍스트가 돌려줍니다)
      페르소나    P-TECH (기술 심층형),  P-CULTURE (컬처핏형)
      면접       I-EXP-001 (A-EXP-001 의 직무면접),  티켓 "mock-ticket"
"""

import copy
from typing import Any

from app.dsagent.errors import BackendNotFound

# 테스트에서 "어떤 API를 불렀는지", "무엇을 저장했는지" 확인하려고 남기는 기록
calls: list[str] = []
saved_utterances: list[dict] = []
saved_follow_ups: list[dict] = []

VALID_TICKET = "mock-ticket"

# ---------------------------------------------------------------------------
# GET 응답 예시:  경로 → 응답 JSON
# ---------------------------------------------------------------------------

GET_RESPONSES: dict[str, Any] = {
    # 1. 지원자 정보 조회 (쿼리 파라미터 applicantType 과 짝이 맞아야 합니다. 아래 APPLICANT_TYPES 참고)
    "/applicants/A-NEW-001": {
        "applicant_id": "A-NEW-001",
        "job_id": "JOB-SW",
        "profile": {
            "기본사항": {"지원 직무": "SW 개발"},
            "학력": [{"학교": "한국대학교", "전공": "컴퓨터공학", "기간": "2021-03 ~ 2025-02"}],
            "대내외활동": [{"활동": "교내 알고리즘 동아리 회장", "기간": "2023-03 ~ 2024-02"}],
            "에세이": "팀 프로젝트에서 일정이 밀렸을 때 역할을 다시 나눠 마감 안에 끝낸 경험이 있습니다.",
        },
    },
    "/applicants/A-EXP-001": {
        "applicant_id": "A-EXP-001",
        "job_id": "JOB-SW",
        "profile": {
            "기본사항": {"지원 직무": "SW 개발"},
            "근무 경력": [
                {"회사": "A사", "역할": "백엔드 개발", "기간": "2019-03 ~ 2022-06"},
                {"회사": "B사", "역할": "플랫폼 개발 파트 리더", "기간": "2022-11 ~ 재직 중"},
            ],
        },
        "attachments": [
            {"file_name": "경력기술서.pdf", "text": "B사에서 결제 플랫폼 응답 시간을 40% 줄였습니다."}
        ],
    },
    # 2. 질문 생성 유형 및 우선순위 조회
    #    예시에서는 어떤 조합이든 같은 값을 돌려줍니다. 단, "인턴은 직무면접이 없다"고 가정해
    #    detailType=INTERN & interviewType=JOB 이면 빈 목록을 돌려줍니다. (아래 handle 함수)
    "/question-type-rules": [
        {
            "code": "CAREER_GAP",
            "name": "경력 공백",
            "description": "경력 사이의 공백 기간을 확인",
            "generation_criteria": "공백 기간에 무엇을 했는지 묻는다",
            "priority": 1,
        },
        {
            "code": "ACHIEVEMENT",
            "name": "성과 검증",
            "description": "수치로 적은 성과의 근거와 본인 기여도를 확인",
            "generation_criteria": "성과 수치의 측정 방법과 본인 역할을 묻는다",
            "priority": 2,
        },
        {
            "code": "COLLABORATION",
            "name": "협업 경험",
            "description": "갈등 상황과 해결 방식",
            "generation_criteria": "구체적 사례를 묻는다",
            "priority": 3,
        },
    ],
    # 3. 지원 직무 JD 조회
    "/jobs/JOB-SW/jd": {
        "job_id": "JOB-SW",
        "title": "SW 개발",
        "responsibilities": "대규모 트래픽 서비스 백엔드 개발과 운영",
        "requirements": "분산 시스템 설계 경험, 장애 대응 경험",
        "preferred": "결제·정산 도메인 경험",
    },
    # 4. 생성 설정 조회
    "/generation-settings": {
        "max_questions": 3,
        "max_follow_ups": 2,
        "banned_questions": ["가족 관계를 묻는 질문"],
    },
    # 16. 페르소나 목록 조회 (전체)
    "/personas": [
        {
            "persona_id": "P-TECH",
            "name": "기술 심층형",
            "style": "근거와 수치를 끝까지 파고든다",
            "question_length": "두 문장 이내",
            "follow_up_guide": "왜 그 방법을 골랐는지 묻는다",
            "banned_rules": ["전 직장의 영업 비밀을 묻지 않는다"],
        },
        {
            "persona_id": "P-CULTURE",
            "name": "컬처핏형",
            "style": "편안한 말투로 경험과 가치관을 묻는다",
            "question_length": "한 문장",
            "follow_up_guide": "그때의 생각과 느낌을 묻는다",
            "banned_rules": [],
        },
    ],
    # 7. 꼬리질문 지침 조회
    "/follow-up-guidelines": {
        "instructions": "답변에서 빠진 수치와 본인 역할을 묻는다",
        "count": 2,
        "apply_persona_tone": True,
        "banned_questions": ["전 직장의 영업 비밀"],
    },
    # 8. 리포트 생성 지침 조회
    "/report-guidelines": {
        "items": [
            {"name": "직무 전문성", "criteria": "문제 해결 과정이 구체적인가"},
            {"name": "협업", "criteria": "동료와 일한 방식이 드러나는가"},
        ],
        "include": ["잘한 점", "미흡한 점", "답변 인용", "판단 불가"],
        "instructions": "점수, 등급, 합격 여부는 쓰지 않는다",
    },
    # 9. 사전 리포트 조회
    "/applicants/A-EXP-001/pre-report": {
        "applicant_id": "A-EXP-001",
        "interview_type": "JOB",
        "key_careers": [
            {
                "title": "B사 플랫폼 개발 파트 리더",
                "summary": "결제 플랫폼 성능 개선을 이끌었습니다.",
                "evidence": [{"source": "첨부파일 > 경력기술서.pdf", "quote": "응답 시간을 40% 줄였습니다"}],
            }
        ],
        "verification_items": [
            {
                "question_type_code": "ACHIEVEMENT",
                "issue": "응답 시간 40% 개선에서 본인이 한 일",
                "reason": "팀 성과와 개인 기여가 구분되지 않습니다",
                "priority": 2,
                "evidence": [{"source": "첨부파일 > 경력기술서.pdf", "quote": "응답 시간을 40% 줄였습니다"}],
            }
        ],
    },
    # 14. 면접 기록 조회
    "/interviews/I-EXP-001/report-context": {
        "interview_id": "I-EXP-001",
        "applicant_id": "A-EXP-001",
        "detail_type": "CORP_CAREER",
        "interview_type": "JOB",
        "asked_questions": [
            {"kind": "PREPARED", "question_id": "Q-1", "text": "결제 플랫폼 응답 시간을 40% 줄인 과정을 설명해 주세요."},
            {"kind": "FOLLOW_UP", "question_id": None, "text": "캐시 적용 전후를 어떻게 측정하셨나요?"},
        ],
        "speaker_fixes": [],
    },
}

# 6. 페르소나 조회 (페르소나별): 위의 페르소나 목록에서 하나씩 꺼내 줍니다
for _persona in GET_RESPONSES["/personas"]:
    GET_RESPONSES[f"/personas/{_persona['persona_id']}"] = _persona

# 백엔드에 저장돼 있는 A-EXP-001 의 직무면접 사전 질문 (질문마다 사전 꼬리질문 포함).
# 면접 방 컨텍스트(10번)가 이 질문들을 돌려줍니다.
EXPERIENCED_QUESTIONS = [
    {
        "question_id": "Q-1",
        "applicant_id": "A-EXP-001",
        "interview_type": "JOB",
        "order": 1,
        "question_type_code": "ACHIEVEMENT",
        "question": "결제 플랫폼 응답 시간을 40% 줄인 과정을 설명해 주세요.",
        "rationale": "경력기술서의 성과 수치",
        "priority": 1,
        "follow_ups": [
            {"follow_up_id": "F-1-1", "text": "개선 전후를 어떻게 측정하셨나요?"},
            {"follow_up_id": "F-1-2", "text": "그중 본인이 직접 한 일은 무엇인가요?"},
        ],
        "evaluation_guide": "구체적 수치와 본인 역할이 드러나는지 봅니다.",
    },
    {
        "question_id": "Q-2",
        "applicant_id": "A-EXP-001",
        "interview_type": "JOB",
        "order": 2,
        "question_type_code": "CAREER_GAP",
        "question": "A사 퇴사 후 B사 입사 전까지 어떤 일을 하셨나요?",
        "rationale": "2022-06 ~ 2022-11 사이 경력 공백",
        "priority": 2,
        "follow_ups": [{"follow_up_id": "F-2-1", "text": "그 기간에 새로 익힌 것이 있나요?"}],
        "evaluation_guide": "공백 기간의 활동이 구체적인지 봅니다.",
    },
]

# 10. 면접 방 컨텍스트 조회
GET_RESPONSES["/interviews/I-EXP-001/live-context"] = {
    "interview_id": "I-EXP-001",
    "applicant_id": "A-EXP-001",
    "detail_type": "CORP_CAREER",
    "interview_type": "JOB",
    "persona_id": "P-TECH",
    "questions": EXPERIENCED_QUESTIONS,
}


# 15. 프롬프트 조회:  작업 이름 → 그 작업에 등록된 프롬프트 목록
#     비어 있으면 "DB에 등록된 프롬프트 없음" → 서버는 prompts/ 폴더의 파일을 씁니다.
#     DB 프롬프트를 시험해 보려면 아래 예시의 주석(#)을 풀어 보세요.
PROMPTS: dict[str, list[dict]] = {
    # "key_career": [
    #     {
    #         "applicant_type": "EXPERIENCED",   # 경력 전체에 적용 (상세 유형·면접 유형은 비움)
    #         "detail_type": None,
    #         "interview_type": None,
    #         "system": "당신은 채용 지원 AI입니다. 지원자 정보에서 핵심 이력을 뽑습니다. 지정한 JSON 형식으로만 답합니다.",
    #         "user": "[지원자 정보]\n{{ applicant | to_json }}\n\n핵심 이력을 items 로 답하세요.",
    #     }
    # ],
}

# 지원자로 조회하는 API(지원자 정보, 사전 리포트)는 지원자 유형을 함께 받습니다. 유형이 맞지 않으면 "없는 지원자"로 답합니다.
APPLICANT_TYPES = {"A-NEW-001": "NEW_GRAD", "A-EXP-001": "EXPERIENCED"}


# ---------------------------------------------------------------------------
# 요청 처리
# ---------------------------------------------------------------------------


def handle(method: str, path: str, params: dict | None, body: dict | None) -> Any:
    """app/backend.py 가 실제 HTTP 호출 대신 부르는 함수."""
    calls.append(f"{method} {path}")

    params = params or {}

    if method == "GET":
        # 1, 9. 지원자로 조회하는 API: 지원자 유형(applicantType)이 맞는지 확인
        #    경로 예: /applicants/A-EXP-001 , /applicants/A-EXP-001/pre-report
        parts = path.split("/")
        applicant_id = parts[2] if len(parts) > 2 and parts[1] == "applicants" else ""
        if applicant_id in APPLICANT_TYPES and params.get("applicantType") != APPLICANT_TYPES[applicant_id]:
            raise BackendNotFound(f"(Mock) {params.get('applicantType')} 지원자 중에 {applicant_id} 가 없습니다")

        # 2. 질문 생성 유형 조회: 인턴은 직무면접이 없다고 가정 → 빈 목록
        if path == "/question-type-rules" and params.get("detailType") == "INTERN" and params.get("interviewType") == "JOB":
            return []

        # 15. 프롬프트 조회: 등록된 것이 없으면 빈 목록
        if path.startswith("/prompts/"):
            return copy.deepcopy(PROMPTS.get(path.removeprefix("/prompts/"), []))

        if path not in GET_RESPONSES:
            raise BackendNotFound(f"(Mock) 데이터가 없습니다: {path}")
        return copy.deepcopy(GET_RESPONSES[path])  # 원본 예시가 바뀌지 않게 복사본을 줍니다

    # 11. 면접 방 티켓 검증
    if path.endswith("/ticket/verify"):
        return {"valid": (body or {}).get("ticket") == VALID_TICKET, "can_send_audio": True, "interviewer_id": "U-1"}

    # 12. 발화 저장
    if path.endswith("/utterances"):
        saved_utterances.append(body or {})
        return None

    # 13. 추천 꼬리질문 저장
    if path.endswith("/follow-ups"):
        saved_follow_ups.append(body or {})
        return None

    raise BackendNotFound(f"(Mock) 없는 API입니다: {method} {path}")


def reset() -> None:
    """기록을 비웁니다. (테스트용)"""
    calls.clear()
    saved_utterances.clear()
    saved_follow_ups.clear()

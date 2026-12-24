"""오류 종류.

여기 있는 오류가 발생하면 app/main.py 가  {"code": "...", "message": "..."}  형식으로 응답합니다.
code 는 백엔드가 오류 종류를 구분할 때 쓰는 문자열입니다.
"""


class AgentError(Exception):
    """모든 오류의 부모. 직접 쓰기보다 아래 세부 오류를 씁니다."""

    status_code = 500  # HTTP 상태 코드
    code = "INTERNAL_ERROR"

    def __init__(self, message: str, *, code: str | None = None, status_code: int | None = None):
        super().__init__(message)
        self.message = message
        if code:
            self.code = code
        if status_code:
            self.status_code = status_code


class BackendError(AgentError):
    """백엔드 API 호출이 실패했을 때"""

    status_code = 502
    code = "BACKEND_ERROR"


class BackendNotFound(BackendError):
    """백엔드에 해당 데이터(지원자, 질문, 페르소나 등)가 없을 때"""

    status_code = 404
    code = "NOT_FOUND"


class DomainError(AgentError):
    """요청이 생성 기준과 맞지 않을 때 (예: 지원자에게 없는 면접 유형)"""

    status_code = 422
    code = "INVALID_REQUEST"


class GenerationError(AgentError):
    """LLM·음성 인식 호출이 실패했거나 결과가 쓸 수 없을 때"""

    status_code = 502
    code = "GENERATION_FAILED"

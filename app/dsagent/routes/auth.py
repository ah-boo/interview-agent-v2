"""엔드포인트 공통 확인: 호출하는 쪽(백엔드)이 맞는 키를 보냈는지.

새 Agent 의 `app/routes/auth.py` 를 바꿔 쓴 파일이다. 원본은 키가 비어 있으면 확인을 건너뛰지만,
여기서는 이 서버의 서버 사이 키로 늘 확인한다(API 명세 18장). 헤더는 X-API-Key 와 X-Internal-Key 를 모두 받는다.
"""

from app.api.internal import require_internal_key as check_api_key

__all__ = ["check_api_key"]

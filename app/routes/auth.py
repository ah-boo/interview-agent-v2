"""엔드포인트 공통 확인: 호출하는 쪽(백엔드)이 맞는 키를 보냈는지."""

from fastapi import Header, HTTPException

from app.config import settings


def check_api_key(x_api_key: str | None = Header(default=None)) -> None:
    """.env 에 SERVICE_API_KEY 가 있으면, 요청의 X-API-Key 헤더가 같은 값인지 확인합니다.

    SERVICE_API_KEY 가 비어 있으면 확인하지 않습니다.
    """
    if settings.service_api_key and x_api_key != settings.service_api_key:
        raise HTTPException(status_code=401, detail="X-API-Key가 올바르지 않습니다")

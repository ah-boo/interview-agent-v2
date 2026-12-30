"""운영용 엔드포인트 (신입·경력 공통).

    POST /prompts/refresh    기억해 둔 DB 프롬프트를 지웁니다 → 다음 생성부터 새 프롬프트를 씁니다.

언제 쓰나
    관리자 화면에서 프롬프트를 고치면 원래는 최대 PROMPT_CACHE_SEC(기본 60초) 뒤에 반영됩니다.
    백엔드가 프롬프트를 저장한 직후 이 엔드포인트를 호출하면 바로 반영됩니다. 호출하지 않아도 60초 뒤에는 반영됩니다.
"""

from fastapi import APIRouter, Depends

from app import prompts
from app.routes.auth import check_api_key

router = APIRouter(tags=["운영"], dependencies=[Depends(check_api_key)])


@router.post("/prompts/refresh", summary="프롬프트 다시 불러오기")
async def refresh_prompts() -> dict:
    prompts.clear_cache()
    return {"status": "ok"}

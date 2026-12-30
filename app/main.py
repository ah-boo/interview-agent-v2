"""서버의 시작점.

신입과 경력의 엔드포인트는 완전히 나뉘어 있습니다.

    신입   /new_grad/...       → app/routes/new_grad.py
             POST /new_grad/pre_report            사전 리포트 (있는 면접 유형 모두)
             POST /new_grad/pre_questions         사전 질문 (+ 페르소나별 버전)
             POST /new_grad/regenerate_question   질문 한 건 재생성
             POST /new_grad/regenerate_follow_up  꼬리질문 한 건 재생성
             POST /new_grad/persona_questions     페르소나별 버전만 다시 만들기

    경력   /experienced/...    → app/routes/experienced.py , app/live/websocket.py
             POST /experienced/pre_report                       사전 리포트
             POST /experienced/pre_questions                    사전 질문 (+ 첫 질문 지수, 페르소나별 버전)
             POST /experienced/regenerate_question              질문 한 건 재생성
             POST /experienced/regenerate_follow_up             꼬리질문 한 건 재생성
             POST /experienced/persona_questions                페르소나별 버전만 다시 만들기
             WS   /experienced/live/{interview_id}              실시간 꼬리질문
             POST /experienced/evaluation_report                평가 리포트 요청
             GET  /experienced/evaluation_report/jobs/{job_id}  평가 리포트 작업 조회

    공통   GET  /health             상태 확인
           POST /prompts/refresh    고친 프롬프트를 바로 반영   → app/routes/admin.py

실행:      uvicorn app.main:app --port 8000
API 문서:  http://localhost:8000/docs
"""

import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from app.config import settings
from app.errors import AgentError
from app.live.websocket import router as experienced_live_router
from app.routes.admin import router as admin_router
from app.routes.experienced import router as experienced_router
from app.routes.new_grad import router as new_grad_router

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")

app = FastAPI(title="DSInterview Agent Server", version="0.6.0")

app.include_router(new_grad_router)  # 신입
app.include_router(experienced_router)  # 경력 (HTTP)
app.include_router(experienced_live_router)  # 경력 (WebSocket)
app.include_router(admin_router)  # 운영 (프롬프트 다시 불러오기)


@app.exception_handler(AgentError)
async def handle_agent_error(request: Request, error: AgentError) -> JSONResponse:
    """코드에서 AgentError 가 발생하면 {"code", "message"} 형식으로 응답합니다. (app/errors.py)"""
    return JSONResponse(status_code=error.status_code, content={"code": error.code, "message": error.message})


@app.get("/health", summary="상태 확인")
async def health() -> dict:
    """서버가 떠 있는지와, 접속 정보가 채워졌는지를 알려 줍니다. (실제 연결 확인은 app/check_connections.py)"""
    return {
        "status": "ok",
        "llmConfigured": bool(settings.llm_base_url and settings.llm_model),
        "sttConfigured": bool(settings.stt_base_url and settings.stt_model),
        "mockBackend": settings.use_mock_backend,
        "promptSource": settings.prompt_source,
    }

"""FastAPI 앱. 실행: `uvicorn app.main:app --port 8000`"""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.errors import install_error_handlers
from app.api.internal import health_router, router as internal_router
from app.container import Container
from app.dsagent.career_summary import router as career_summary_router
from app.dsagent.routes.experienced import router as experienced_router
from app.dsagent.routes.new_grad import router as new_grad_router
from app.live.ws import router as ws_router
from app.settings import Settings


def create_app(settings: Settings | None = None, container: Container | None = None) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        c = container or Container(settings)
        logging.basicConfig(level=c.settings.server.log_level,
                            format="%(asctime)s %(levelname)s %(name)s %(message)s")
        # httpx 는 요청마다 주소를 INFO 로 적는다. 백엔드 조회 주소에 지원자 번호가 들어 있어 로그에 남기지 않는다
        logging.getLogger("httpx").setLevel(logging.WARNING)
        app.state.container = c
        await c.startup()
        try:
            yield
        finally:
            await c.shutdown()

    app = FastAPI(title="interview-agent", version="0.1.0", lifespan=lifespan)
    cors = (container.settings if container else settings or Settings()).server.cors_origin_list
    app.add_middleware(CORSMiddleware, allow_origins=cors, allow_methods=["*"], allow_headers=["*"],
                       allow_credentials=True)
    install_error_handlers(app)
    app.include_router(health_router)
    app.include_router(internal_router)
    app.include_router(ws_router)
    app.include_router(new_grad_router)  # 신입 사전 리포트 · 질문(새 Agent. API 명세 18장)
    app.include_router(experienced_router)  # 경력 사전 리포트 · 질문(새 Agent. API 명세 18.5)
    app.include_router(career_summary_router)  # 신입 · 경력 학력 · 경력 요약(우리가 더함. API 명세 18.7)
    return app


app = create_app()

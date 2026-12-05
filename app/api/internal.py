"""백엔드 → Agent 내부 REST (API 명세 4장). 모두 동기 호출이고 상태를 남기지 않는다(finalize만 방 상태를 건드린다)."""

from __future__ import annotations

import hmac

from fastapi import APIRouter, Depends, Request

from app.api.errors import ApiError
from app.container import Container
from app.schemas.internal import (
    BlindCheckItem,
    BlindCheckRequest,
    BlindCheckResponse,
    BlindViolationOut,
    BriefingRequest,
    BriefingResponse,
    EvaluationRequest,
    EvaluationResponse,
    FinalizeRequest,
    FinalizeResponse,
    FollowUpTestRequest,
    FollowUpTestResponse,
    HealthModel,
    HealthResponse,
    ReportRequest,
    ReportResponse,
    RuleTestRequest,
    RuleTestResponse,
)

health_router = APIRouter()


def get_container(request: Request) -> Container:
    return request.app.state.container


def require_internal_key(request: Request) -> None:
    expected = get_container(request).settings.security.internal_api_key
    given = request.headers.get("X-Internal-Key", "")
    if not hmac.compare_digest(given.encode(), expected.encode()):
        raise ApiError(401, "UNAUTHORIZED", "X-Internal-Key가 없거나 올바르지 않습니다.")


router = APIRouter(prefix="/internal/v1", dependencies=[Depends(require_internal_key)])


@health_router.get("/health", response_model=HealthResponse)
async def health(c: Container = Depends(get_container)) -> HealthResponse:
    p = c.providers
    roles = (("llm.fast", p.llm_fast), ("llm.quality", p.llm_quality), ("stt.live", p.stt_live), ("stt.post", p.stt_post))
    # 관리 화면의 "AI 모델"(보기 전용)이 읽는다. 설정의 주소·키·옵션은 내보내지 않는다
    models = [HealthModel(role=role, impl=x.config.impl, model=x.config.model or x.config.impl) for role, x in roles]
    return HealthResponse(status="UP", llm=p.llm_quality.impl, stt=p.stt_live.impl, models=models)


@router.post("/briefings", response_model=BriefingResponse)
async def briefings(body: BriefingRequest, c: Container = Depends(get_container)) -> BriefingResponse:
    return await c.graphs.briefing(body)


@router.post("/evaluations", response_model=EvaluationResponse)
async def evaluations(body: EvaluationRequest, c: Container = Depends(get_container)) -> EvaluationResponse:
    return await c.graphs.evaluation(body)


@router.post("/reports", response_model=ReportResponse)
async def reports(body: ReportRequest, c: Container = Depends(get_container)) -> ReportResponse:
    return await c.graphs.report(body)


@router.post("/follow-ups/test", response_model=FollowUpTestResponse)
async def follow_ups_test(body: FollowUpTestRequest, c: Container = Depends(get_container)) -> FollowUpTestResponse:
    """에이전트 관리 > 꼬리 질문 추천 탭의 "테스트"(제안). 저장하기 전의 지침으로 샘플 답변의 꼬리 질문을 만든다."""
    return await c.graphs.followup_test(body)


@router.post("/question-types/rule-test", response_model=RuleTestResponse)
async def question_types_rule_test(body: RuleTestRequest, c: Container = Depends(get_container)) -> RuleTestResponse:
    """에이전트 관리 > 질문 유형의 대상 조건 "테스트". 저장하기 전의 조건 글에 지원자가 해당하는지 판단한다."""
    return await c.graphs.rule_test(body)


@router.post("/rooms/{room_id}/finalize", response_model=FinalizeResponse, status_code=202)
async def finalize(room_id: int, body: FinalizeRequest | None = None,
                   c: Container = Depends(get_container)) -> FinalizeResponse:
    flushed, scheduled = await c.rooms.finalize(room_id, body.post_stt if body else True)
    return FinalizeResponse(flushed=flushed, post_stt_scheduled=scheduled,
                            audio_retention=c.settings.audio.retention)


@router.post("/blind/check", response_model=BlindCheckResponse)
async def blind_check(body: BlindCheckRequest, c: Container = Depends(get_container)) -> BlindCheckResponse:
    results = []
    for i, hits in enumerate(c.blind.check_texts(body.texts)):
        results.append(BlindCheckItem(index=i, clean=not hits, violations=[
            BlindViolationOut(topic=v.topic, label=v.label, matched=v.matched, rule_type=v.rule_type) for v in hits]))
    return BlindCheckResponse(clean=all(r.clean for r in results), rules_version=c.blind.rules.version,
                              results=results)


@router.get("/stats")
async def stats(c: Container = Depends(get_container)) -> dict:
    """운영·부하 테스트용(API 명세 4장): 방 수, 큐 깊이, provider 호출 수. 백엔드의 운영 현황이 읽는다."""
    return c.rooms.stats()

"""백엔드 → Agent 내부 REST (API 명세 4장). 모두 동기 호출이고 상태를 남기지 않는다(finalize만 방 상태를 건드린다)."""

from __future__ import annotations

import hmac

from fastapi import APIRouter, Depends, Request

from app.api.errors import ApiError
from app.container import Container
from app.graphs.restyle import RestyleFailed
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
    FollowUpRedoRequest,
    FollowUpRedoResponse,
    FollowUpTestRequest,
    FollowUpTestResponse,
    HealthModel,
    HealthResponse,
    ReportRequest,
    ReportResponse,
    RestyleRequest,
    RestyleResponse,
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
    # 역할 둘 가운데 나쁜 쪽을 싣는다(LLM: 빠른 모델 · 품질 모델, 음성 인식: 실시간 · 사후). 방 화면의 status 이벤트와 같은 값(provider.health)이다
    return HealthResponse(status="UP", llm=p.llm_quality.impl, stt=p.stt_live.impl, models=models,
                          llm_status=_worst(p.llm_fast.health, p.llm_quality.health),
                          stt_status=_worst(p.stt_live.health, p.stt_post.health))


_SEVERITY = {"OK": 0, "DEGRADED": 1, "DOWN": 2}


def _worst(*states: str) -> str:
    """OK < DEGRADED < DOWN 가운데 가장 나쁜 것. 모르는 값은 DEGRADED 로 본다."""
    return max((s if s in _SEVERITY else "DEGRADED" for s in states), key=_SEVERITY.__getitem__)


@router.post("/briefings", response_model=BriefingResponse)
async def briefings(body: BriefingRequest, c: Container = Depends(get_container)) -> BriefingResponse:
    return await c.graphs.briefing(body)


@router.post("/briefings/follow-ups", response_model=FollowUpRedoResponse)
async def briefings_follow_ups(body: FollowUpRedoRequest, c: Container = Depends(get_container)) -> FollowUpRedoResponse:
    """관리자 지원자 팝업에서 고른 예상 꼬리질문만 다시 만든다(API 명세 4.1.1. 2026-12-09)."""
    return await c.graphs.follow_ups_again(body)


@router.post("/briefings/restyle", response_model=RestyleResponse)
async def briefings_restyle(body: RestyleRequest, c: Container = Depends(get_container)) -> RestyleResponse:
    """신입 페르소나 묶음: 만든 질문의 말투만 바꾼다(API 명세 4.1.2. 2026-12-15). 수를 맞추지 못하면 502 RESTYLE_FAILED."""
    try:
        return await c.graphs.restyle(body)
    except RestyleFailed as e:
        raise ApiError(502, "RESTYLE_FAILED", "질문의 말투를 바꾸지 못했습니다.", {"reason": str(e)}) from e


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
async def finalize(room_id: str, body: FinalizeRequest | None = None,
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

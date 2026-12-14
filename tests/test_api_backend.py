"""REST API 명세 모양(camelCase)과 백엔드 클라이언트·재시도 큐."""

from __future__ import annotations

import asyncio
import json

import httpx

from app.backend.client import FakeBackendClient, HttpBackendClient
from app.backend.outbox import BackendOutbox
from app.demo.data import demo_briefing_request
from app.schemas.backend import BackendEvent, FollowUpItem, FollowUpsRequest, UtteranceItem, UtterancesRequest
from app.settings import BackendSettings
from tests.conftest import INTERNAL
from tests.test_graphs_live import CRITERIA, TRANSCRIPT


def test_health_needs_no_key(client):
    r = client.get("/health")
    body = r.json()
    assert r.status_code == 200 and (body["status"], body["llm"], body["stt"]) == ("UP", "fake", "fake")
    # 역할마다 지금 쓰는 모델(이름과 구현만. 주소와 키는 없다)
    assert body["models"] == [
        {"role": "llm.fast", "impl": "fake", "model": "fake-llm"},
        {"role": "llm.quality", "impl": "fake", "model": "fake-llm"},
        {"role": "stt.live", "impl": "fake", "model": "fake-whisper"},
        {"role": "stt.post", "impl": "fake", "model": "fake-whisper"}]


def test_health_reports_llm_and_stt_status_separately(client, container):
    """/health 의 llmStatus · sttStatus(API 명세 4장): 모델을 불러 본 결과로 따로 알린다. 역할 둘 가운데 나쁜 쪽이다."""
    from app.api.internal import _worst
    from app.providers.base import DOWN_AFTER

    body = client.get("/health").json()
    assert (body["llmStatus"], body["sttStatus"]) == ("OK", "OK")  # 아직 실패가 없다

    p = container.providers
    p.llm_quality._consecutive_failures = 1  # 품질 모델이 한 번 실패했다: LLM 만 느림
    body = client.get("/health").json()
    assert (body["status"], body["llmStatus"], body["sttStatus"]) == ("UP", "DEGRADED", "OK")

    p.stt_live._consecutive_failures = DOWN_AFTER  # 실시간 음성 인식이 연달아 실패했다: 음성 인식만 내려감
    body = client.get("/health").json()
    assert (body["llmStatus"], body["sttStatus"]) == ("DEGRADED", "DOWN")

    assert _worst("OK", "OK") == "OK" and _worst("OK", "DOWN") == "DOWN" and _worst("DEGRADED", "이상한 값") == "DEGRADED"


def test_internal_key_required(client):
    for headers in ({}, {"X-Internal-Key": "wrong"}):
        r = client.post("/internal/v1/briefings", json=demo_briefing_request(), headers=headers)
        assert r.status_code == 401
        assert r.json() == {"code": "UNAUTHORIZED", "message": "X-Internal-Key가 없거나 올바르지 않습니다.", "details": {}}


def test_validation_error_uses_contract_shape(client):
    r = client.post("/internal/v1/briefings", json={"track": "SENIOR"}, headers=INTERNAL)
    body = r.json()
    assert r.status_code == 400 and body["code"] == "VALIDATION_FAILED" and set(body) == {"code", "message", "details"}
    assert {"field": "track", "message": body["details"]["errors"][0]["message"]} in body["details"]["errors"]
    assert client.get("/internal/v1/nope", headers=INTERNAL).json()["code"] == "NOT_FOUND"


def test_briefing_contract_shape(client):
    r = client.post("/internal/v1/briefings", json=demo_briefing_request(), headers=INTERNAL)
    assert r.status_code == 200
    body = r.json()
    # kindSummary · checkPoints 는 신입이 parts 로 요청할 때만 채운다(2026-12-14). 요청하지 않으면 null · []
    assert set(body) == {"summary", "questions", "excluded", "model", "kindSummary", "checkPoints"}
    assert body["kindSummary"] is None and body["checkPoints"] == []
    assert set(body["summary"]) == {"headline", "keyPoints", "strengths", "checkPoints", "timeline"}
    assert set(body["summary"]["timeline"][0]) == {"period", "text"}
    # firstScore · answerTypes · guide 는 신입 확인할 점에서 만든 질문만 채운다(2026-12-15). 그 밖에는 null · []
    assert all(set(q) == {"source", "category", "text", "intent", "fallback", "followUps", "firstScore", "answerTypes", "guide"}
               for q in body["questions"])
    assert all(q["firstScore"] is None and q["answerTypes"] == [] and q["guide"] == [] for q in body["questions"])
    assert not any(q["fallback"] for q in body["questions"])  # 질문 유형을 보내지 않으면 대체 질문은 없다
    assert len(body["questions"]) == 10 and body["model"] == "fake-llm"


def test_evaluation_contract_shape(client):
    r = client.post("/internal/v1/evaluations", headers=INTERNAL, json={
        "track": "NEW_GRAD", "interviewType": "JOB", "jobTitle": "SW개발", "jdText": "...", "criteria": CRITERIA,
        "transcript": TRANSCRIPT, "briefingSummary": {}})
    assert r.status_code == 200
    body = r.json()
    assert set(body) == {"scores", "overallComment", "model"}
    assert all(set(s) == {"criterionCode", "score", "rationale", "evidenceSeqs"} for s in body["scores"])
    assert all(isinstance(s["score"], int) for s in body["scores"])


def test_report_contract_shape(client):
    base = {"track": "EXPERIENCED", "basis": "REFINED", "interviewType": "JOB", "jobTitle": "SW개발", "jdText": "...",
            "transcript": TRANSCRIPT, "briefingSummary": {}, "aiEvaluation": {"scores": [], "overallComment": ""},
            "previousRounds": [{"type": "JOB", "headline": "...", "checkPoints": []}]}
    keys = {"headline", "overallComment", "strengths", "concerns", "qaHighlights", "competencies", "careerChecks",
            "nextRoundChecks", "risks"}
    brief = client.post("/internal/v1/reports", headers=INTERNAL, json=base | {"detail": "BRIEF"}).json()
    assert set(brief) == {"content", "model"} and set(brief["content"]) == keys
    assert set(brief["content"]["qaHighlights"][0]) == {"question", "answerSummary", "seqs"}
    assert brief["content"]["competencies"] == [] and brief["content"]["nextRoundChecks"] == []
    detailed = client.post("/internal/v1/reports", headers=INTERNAL, json=base | {"detail": "DETAILED"}).json()
    assert set(detailed["content"]["competencies"][0]) == {"name", "assessment", "evidence"}
    assert detailed["content"]["nextRoundChecks"] and detailed["content"]["risks"]


def test_finalize_unknown_room_is_a_noop_202(client):
    r = client.post("/internal/v1/rooms/4242/finalize", json={"postStt": True}, headers=INTERNAL)
    assert r.status_code == 202
    assert r.json() == {"flushed": True, "postSttScheduled": False, "audioRetention": "MEMORY_ONLY"}
    assert client.post("/internal/v1/rooms/4242/finalize", headers=INTERNAL).status_code == 202  # 본문 없이도 된다


def test_cors_allows_frontend_origin(client):
    r = client.options("/health", headers={"Origin": "http://localhost:5173", "Access-Control-Request-Method": "GET"})
    assert r.headers["access-control-allow-origin"] == "http://localhost:5173"


# ---------- 꼬리 질문 테스트(새 목업 v2 기준 제안) ----------
FOLLOW_UP_TEST = {
    "answer": "캡스톤에서는 제가 펌웨어를 맡았습니다. 센서 데이터를 수집하는 모듈을 STM32 보드에 올리고 통신 프로토콜을 설계했습니다.",
    "prompt": "답변에서 구체적이지 않은 부분을 찾아 사실과 본인의 역할을 확인하는 질문을 만든다.",
    "count": 2, "ban": "전 직장의 영업 비밀에 해당하는 내용은 묻지 않는다.", "track": "EXPERIENCED",
    "interviewTypeName": "직무 면접"}


def test_follow_ups_test_contract_shape(client, container):
    for count in (1, 2, 3):
        r = client.post("/internal/v1/follow-ups/test", json={**FOLLOW_UP_TEST, "count": count}, headers=INTERNAL)
        assert r.status_code == 200
        body = r.json()
        assert set(body) == {"items"} and len(body["items"]) == count
        assert all(isinstance(q, str) and q.endswith("?") for q in body["items"])
        assert container.blind.check_obj(body["items"]) == []
    # 방 상태와 백엔드 저장에 아무것도 남기지 않는다
    assert container.backend.of("follow-ups", 9001) == []


def test_follow_ups_test_auth_and_validation(client):
    assert client.post("/internal/v1/follow-ups/test", json=FOLLOW_UP_TEST).status_code == 401
    for bad in ({"count": 0}, {"count": 4}, {"answer": "   "}, {"track": "SENIOR"}):
        r = client.post("/internal/v1/follow-ups/test", json={**FOLLOW_UP_TEST, **bad}, headers=INTERNAL)
        body = r.json()
        assert r.status_code == 400 and body["code"] == "VALIDATION_FAILED" and set(body) == {"code", "message", "details"}
        assert body["details"]["errors"][0]["field"] == next(iter(bad))
    # prompt · ban · interviewTypeName · count 는 비워도 된다(count 는 2)
    r = client.post("/internal/v1/follow-ups/test", headers=INTERNAL,
                    json={"answer": FOLLOW_UP_TEST["answer"], "track": "NEW_GRAD"})
    assert r.status_code == 200 and len(r.json()["items"]) == 2


# ---------- 백엔드 클라이언트 ----------
def _utterances() -> UtterancesRequest:
    return UtterancesRequest(items=[UtteranceItem(seq=12, speaker="CANDIDATE", speaker_method="LLM", raw_text="r",
                                                  refined_text="f", start_ms=1, end_ms=2)])


async def test_room_context_follow_up_is_optional(container):
    """방 정보의 followUp(관리자의 꼬리 질문 설정): 있으면 읽고, 없거나 null 이면 None. 범위 밖 count 로 막히지 않는다."""
    from app.demo.data import DEMO_FOLLOW_UP, demo_context
    from app.schemas.backend import RoomContext

    assert (await container.backend.get_context(9001)).follow_up is None  # fake 방 정보의 기본: 없음
    assert RoomContext.model_validate(demo_context(9001) | {"followUp": None}).follow_up is None
    container.backend.context_overrides[9002] = demo_context(9002, DEMO_FOLLOW_UP)
    got = (await container.backend.get_context(9002)).follow_up
    assert (got.prompt, got.count, got.ban) == (DEMO_FOLLOW_UP["prompt"], 2, DEMO_FOLLOW_UP["ban"])
    assert got.to_wire() == DEMO_FOLLOW_UP  # 필드 이름: prompt, count, ban
    partial = RoomContext.model_validate(demo_context(9003) | {"followUp": {"count": 9, "extra": 1}}).follow_up
    assert (partial.prompt, partial.count, partial.ban) == ("", 9, "")


async def test_http_backend_client_follows_contract_paths():
    seen: list[tuple[str, str, str | None, dict | None]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content) if request.content else None
        seen.append((request.method, request.url.path, request.headers.get("x-internal-key"), body))
        if request.method == "GET":
            return httpx.Response(200, json={"roomId": 9001, "interviewId": 501, "status": "LIVE", "track": "EXPERIENCED",
                                             "interviewType": "JOB", "mode": "ONLINE", "jobTitle": "SW", "jdText": "jd",
                                             "candidateBrief": "b", "questions": [{"id": 1, "source": "JD", "category": "c",
                                                                                  "text": "q"}], "questionBank": []})
        return httpx.Response(204)

    client = HttpBackendClient(BackendSettings(mode="http", base_url="http://backend:8080/"), "key-1",
                               transport=httpx.MockTransport(handler))
    ctx = await client.get_context(9001)
    assert ctx.interview_id == 501 and ctx.track == "EXPERIENCED" and ctx.questions[0].text == "q"
    await client.save_utterances(9001, _utterances())
    await client.save_followups(9001, FollowUpsRequest(based_on_seq=13, items=[FollowUpItem(client_id="f-13-1", text="t")]))
    await client.post_event(9001, BackendEvent(type="QUESTION_ASKED", message="m", data={"questionId": 7001}))
    await client.close()
    assert [(m, p) for m, p, _, _ in seen] == [
        ("GET", "/internal/v1/rooms/9001/context"), ("POST", "/internal/v1/rooms/9001/utterances"),
        ("POST", "/internal/v1/rooms/9001/follow-ups"), ("POST", "/internal/v1/rooms/9001/events")]
    assert all(key == "key-1" for _, _, key, _ in seen)
    assert seen[1][3] == {"items": [{"seq": 12, "speaker": "CANDIDATE", "speakerMethod": "LLM", "rawText": "r",
                                     "refinedText": "f", "startMs": 1, "endMs": 2, "matchedQuestionId": None}]}
    assert seen[2][3] == {"basedOnSeq": 13, "items": [{"clientId": "f-13-1", "text": "t", "rationale": "", "origin": "ANSWER"}],
                          "model": None}  # model 은 선택(2026-12-15)
    assert seen[3][3] == {"type": "QUESTION_ASKED", "message": "m", "data": {"questionId": 7001}}


async def test_outbox_retries_until_backend_recovers():
    backend = FakeBackendClient()
    backend.fail = True
    outbox = BackendOutbox(backend, BackendSettings(retry_base_delay_s=0.01, retry_max_attempts=6))
    outbox.save_utterances(9001, _utterances())  # 바로 돌아온다(면접 흐름을 막지 않는다)
    await asyncio.sleep(0.05)
    assert backend.calls == [] and outbox.pending == 1 and not outbox.healthy
    backend.fail = False
    assert await outbox.drain(timeout_s=2.0)
    assert len(backend.of("utterances", 9001)) == 1 and outbox.healthy and outbox.dropped == 0
    await outbox.stop()


async def test_outbox_gives_up_after_max_attempts():
    backend = FakeBackendClient()
    backend.fail = True
    outbox = BackendOutbox(backend, BackendSettings(retry_base_delay_s=0.001, retry_max_attempts=3))
    outbox.post_event(1, BackendEvent(type="AUDIO_DROPPED"))
    assert await outbox.drain(timeout_s=2.0)
    assert outbox.dropped == 1 and backend.calls == []
    await outbox.stop()


# ---------- 대상 조건 테스트 ----------
RULE_TEST = {
    "rule": "「학력사항.환산학점」이 4.0 이상인 지원자", "track": "NEW_GRAD",
    "applicants": [{"key": "1", "data": [{"source": "학력사항", "field": "환산학점", "values": ["4.2"]}]},
                   {"key": "2", "data": []}]}


def test_rule_test_contract_shape(client, container):
    r = client.post("/internal/v1/question-types/rule-test", json=RULE_TEST, headers=INTERNAL)
    assert r.status_code == 200
    body = r.json()
    assert set(body) == {"items"} and [i["key"] for i in body["items"]] == ["1", "2"]
    assert all(set(i) == {"key", "result", "reason"} and i["result"] in ("HIT", "MISS", "UNKNOWN") for i in body["items"])
    assert body["items"][1]["result"] == "UNKNOWN"  # 값이 없는 지원자는 판단 불가
    assert container.blind.check_obj(body) == []


def test_rule_test_auth_and_validation(client):
    assert client.post("/internal/v1/question-types/rule-test", json=RULE_TEST).status_code == 401
    for bad in ({"rule": "   "}, {"track": "SENIOR"}, {"applicants": []}):
        r = client.post("/internal/v1/question-types/rule-test", json={**RULE_TEST, **bad}, headers=INTERNAL)
        body = r.json()
        assert r.status_code == 400 and body["code"] == "VALIDATION_FAILED"
        assert body["details"]["errors"][0]["field"] == next(iter(bad))


def test_null_fields_are_read_as_absent(client):
    """백엔드(Jackson)는 값이 없는 칸을 null 로 보낸다. null 은 오지 않은 것으로 보고 기본값을 쓴다(2026-12-06 실제 연결에서 400 이 났다)."""
    body = {"track": "EXPERIENCED", "interviewType": "JOB", "jobTitle": None, "jdText": None, "questionCount": None,
            "questionBank": None, "persona": None, "parts": None, "summary": None, "applicantType": None,
            "candidate": {"profile": {"projects": [{"title": "제어기", "text": "펌웨어를 맡았다"}]}}}
    r = client.post("/internal/v1/briefings", json=body, headers=INTERNAL)
    assert r.status_code == 200 and r.json()["questions"]
    # 꼭 있어야 하는 칸이 null 이면 형식 오류다(어느 칸인지 알려 준다)
    bad = client.post("/internal/v1/briefings", json={**body, "track": None}, headers=INTERNAL)
    assert bad.status_code == 400 and bad.json()["details"]["errors"][0]["field"] == "track"

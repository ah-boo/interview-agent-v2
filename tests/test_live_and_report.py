"""면접 중(실시간 질문)과 면접 후(평가 리포트). 둘 다 경력에만 있습니다. (/experienced/...)"""

import struct
import time

import pytest
from starlette.websockets import WebSocketDisconnect

from app import mock_backend
from app.graphs.experienced import evaluation_report
from app.live import audio
from tests import fakes

INTERVIEW = "I-EXP-001"
TICKET = "mock-ticket"
RATE = 16000


# ----- 테스트용 음성 만들기 -----


def tone(ms: int) -> bytes:
    """소리가 나는 구간 (큰 값과 작은 값을 번갈아 넣은 PCM16)"""
    samples = RATE * ms // 1000
    return struct.pack(f"<{samples}h", *([5000, -5000] * (samples // 2)))


def silence(ms: int) -> bytes:
    return bytes(RATE * ms // 1000 * 2)


def speech(ms: int = 400) -> bytes:
    """발화 한 번 = 소리 + 구간이 닫힐 만큼의 무음"""
    return tone(ms) + silence(800)


def receive_until(ws, event_type: str) -> dict:
    """원하는 종류의 이벤트가 올 때까지 받습니다."""
    for _ in range(20):
        event = ws.receive_json()
        if event["type"] == event_type:
            return event
    raise AssertionError(f"{event_type} 이벤트가 오지 않았습니다")


# ---------------------------------------------------------------------------
# 발화 구간 나누기
# ---------------------------------------------------------------------------


def test_무음을_기준으로_발화_구간을_나눈다():
    segmenter = audio.Segmenter()
    segments = segmenter.feed(silence(200) + speech(400) + speech(300))
    assert len(segments) == 2
    assert segments[0][1] == 200  # 첫 구간의 시작 시각(ms)


# ---------------------------------------------------------------------------
# 실시간 질문
# ---------------------------------------------------------------------------


def test_질문을_감지하고_답변_뒤에_꼬리질문을_추천한다(client):
    fakes.stt_script.extend(
        [
            "결제 플랫폼 응답 시간을 40% 줄인 과정을 설명해 주세요.",  # 면접위원이 사전 질문 Q-1 을 읽음
            "캐시 계층을 새로 넣고 쿼리를 정리해서 응답 시간을 줄였습니다",  # 지원자 답변
        ]
    )
    with client.websocket_connect(f"/experienced/live/{INTERVIEW}") as ws:
        ws.send_json({"type": "auth", "ticket": TICKET})
        ready = ws.receive_json()
        assert ready["type"] == "ready" and ready["audio"] is True

        # 면접위원 발화 → 사전 질문 Q-1 로 감지
        ws.send_bytes(speech())
        assert receive_until(ws, "question.matched")["questionId"] == "Q-1"
        final = receive_until(ws, "transcript.final")
        assert final["speaker"] == "INTERVIEWER" and final["matchedQuestionId"] == "Q-1"

        # 지원자 발화 → 잠시 뒤 꼬리질문 추천
        ws.send_bytes(speech())
        final = receive_until(ws, "transcript.final")
        assert final["speaker"] == "CANDIDATE" and final["seq"] == 2
        suggested = receive_until(ws, "followup.suggested")
        assert len(suggested["items"]) == 2  # 꼬리질문 지침의 추천 개수
        assert suggested["items"][0]["questionId"] == "Q-1"
        assert suggested["basedOnSeq"] == 2

        # 화자 정정
        ws.send_json({"type": "utterance.fix", "seq": 2, "speaker": "INTERVIEWER"})
        assert receive_until(ws, "transcript.updated")["speakerMethod"] == "MANUAL"

        ws.send_json({"type": "ping"})
        assert receive_until(ws, "pong")

    assert len(mock_backend.saved_utterances) == 3  # 발화 2건 + 화자 정정 1건
    assert len(mock_backend.saved_follow_ups) == 1
    assert {lane for _, lane in fakes.llm_calls} == {"live"}  # 면접 중 호출은 모두 실시간
    assert audio.has_audio(INTERVIEW)  # 전체 음성이 보관됨


def test_틀린_티켓은_거절한다(client):
    with client.websocket_connect(f"/experienced/live/{INTERVIEW}") as ws:
        ws.send_json({"type": "auth", "ticket": "wrong"})
        assert ws.receive_json()["code"] == "INVALID_TICKET"
        with pytest.raises(WebSocketDisconnect) as closed:
            ws.receive_json()
        assert closed.value.code == 4401


def test_음성을_보내는_단말은_한_방에_하나다(client):
    with client.websocket_connect(f"/experienced/live/{INTERVIEW}") as first:
        first.send_json({"type": "auth", "ticket": TICKET})
        assert first.receive_json()["type"] == "ready"

        with client.websocket_connect(f"/experienced/live/{INTERVIEW}") as second:
            second.send_json({"type": "auth", "ticket": TICKET})
            assert second.receive_json()["code"] == "AUDIO_ALREADY_CONNECTED"

        with client.websocket_connect(f"/experienced/live/{INTERVIEW}") as listener:
            listener.send_json({"type": "auth", "ticket": TICKET, "listenOnly": True})
            assert listener.receive_json()["audio"] is False


# ---------------------------------------------------------------------------
# 평가 리포트
# ---------------------------------------------------------------------------


def wait_for_job(client, job_id: str) -> dict:
    for _ in range(100):
        job = client.get(f"/experienced/evaluation_report/jobs/{job_id}").json()
        if job["status"] in ("SUCCEEDED", "FAILED"):
            return job
        time.sleep(0.02)
    raise AssertionError("작업이 끝나지 않았습니다")


def test_평가리포트를_작업으로_만든다(client):
    audio.save_chunk(INTERVIEW, tone(500))  # 면접 음성이 보관돼 있다고 가정
    fakes.stt_script.append("결제 플랫폼 응답 시간을 줄인 과정을 설명해 주세요.\n캐시 계층을 넣었습니다.")

    accepted = client.post("/experienced/evaluation_report", json={"interview_id": INTERVIEW})
    assert accepted.status_code == 202
    job = wait_for_job(client, accepted.json()["job_id"])
    assert job["status"] == "SUCCEEDED", job

    report = job["result"]
    assert [section["item_name"] for section in report["sections"]] == ["직무 전문성", "협업"]  # 리포트 생성 지침의 항목
    assert report["verification_results"][0]["status"] == "PARTIAL"
    assert [turn["speaker"] for turn in report["dialogue"]] == ["INTERVIEWER", "CANDIDATE"]
    assert [task for task, _ in fakes.llm_calls] == ["report_diarize", "evaluation_report"]
    assert {lane for _, lane in fakes.llm_calls} == {"batch"}  # 면접 후 호출은 실시간이 아님


def test_음성이_없으면_평가리포트_작업이_실패한다(client):
    accepted = client.post("/experienced/evaluation_report", json={"interview_id": INTERVIEW})
    job = wait_for_job(client, accepted.json()["job_id"])
    assert job["status"] == "FAILED" and job["error_code"] == "AUDIO_NOT_FOUND"


def test_실시간과_평가리포트는_백엔드가_준_유형으로_기준을_정한다(client, monkeypatch):
    """상세 유형·면접 유형은 요청이 아니라 백엔드의 면접 기록 응답에서 옵니다."""
    audio.save_chunk(INTERVIEW, tone(500))
    seen_keys = []
    real_generate = fakes.fake_generate

    async def spy(task, output_schema, *, key=None, live=False, **variables):
        seen_keys.append(key)
        return await real_generate(task, output_schema, key=key, live=live, **variables)

    monkeypatch.setattr(evaluation_report.llm, "generate", spy)
    accepted = client.post("/experienced/evaluation_report", json={"interview_id": INTERVIEW})
    assert wait_for_job(client, accepted.json()["job_id"])["status"] == "SUCCEEDED"

    assert {(key.applicant_type, key.detail_type, key.interview_type) for key in seen_keys} == {
        ("EXPERIENCED", "CORP_CAREER", "JOB")
    }
    assert "GET /applicants/A-EXP-001" not in mock_backend.calls  # 지원자 정보는 다시 조회하지 않음

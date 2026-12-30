"""면접 방 WebSocket 연결 처리   (WS /experienced/live/{interview_id}, 경력만)

연결 순서
    1. 화면이 연결한 뒤 첫 메시지로 인증 정보를 보냅니다.
           {"type": "auth", "ticket": "<백엔드가 발급한 티켓>", "listenOnly": false}
    2. 서버가 백엔드로 티켓을 확인하고 준비됐다고 알립니다.
           {"type": "ready", "sttModel": "...", "llmModel": "...", "lastSeq": 0, "audio": true}
    3. 음성을 보내는 단말은 PCM16(모노, 16kHz) 조각을 바이너리로 계속 보냅니다.
       한 방에서 음성을 보내는 단말은 하나이고, 나머지는 listenOnly=true 로 붙어 보기만 합니다.

연결을 끊을 때 쓰는 종료 코드
    4401  인증 실패 (첫 메시지가 auth 가 아님, 티켓이 틀림)
    4403  경력 면접이 아님 (백엔드가 준 상세 유형이 경력의 유형이 아님)
    4409  이미 음성을 보내는 단말이 있음 (listenOnly=true 로 다시 붙으면 됩니다)

화면이 보내는 메시지
    {"type": "role", "value": "INTERVIEWER" | "CANDIDATE" | "AUTO"}     화자 고정 / 자동
    {"type": "utterance.fix", "seq": 3, "speaker": "CANDIDATE"}          발화의 화자를 고침
    {"type": "question.asked", "questionId": "Q-1"}                      사전 질문을 물었다고 표시
    {"type": "followup.request"}                                         꼬리질문을 지금 추천해 달라
    {"type": "ping"}                                                     연결 확인 (pong 으로 답함)
"""

import asyncio
import json

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from app import backend
from app.config import settings
from app.errors import AgentError
from app.live.room import LiveRoom, get_or_create_room, leave_room
from app.schemas.common import Speaker

router = APIRouter()

AUTH_TIMEOUT_SEC = 10  # 연결 후 이 시간 안에 auth 메시지가 와야 합니다
SPEAKERS = (Speaker.INTERVIEWER.value, Speaker.CANDIDATE.value)


async def reject(websocket: WebSocket, close_code: int, error_code: str, message: str) -> None:
    """이유를 알려 주고 연결을 끊습니다."""
    await websocket.send_json({"type": "error", "code": error_code, "message": message})
    await websocket.close(code=close_code)


@router.websocket("/experienced/live/{interview_id}")
async def live_endpoint(websocket: WebSocket, interview_id: str) -> None:
    await websocket.accept()

    # ----- 1. 첫 메시지(auth) 받기 -----
    try:
        auth = await asyncio.wait_for(websocket.receive_json(), timeout=AUTH_TIMEOUT_SEC)
    except (TimeoutError, WebSocketDisconnect, ValueError, KeyError):
        await websocket.close(code=4401)
        return
    if auth.get("type") != "auth" or not auth.get("ticket"):
        await reject(websocket, 4401, "AUTH_REQUIRED", "첫 메시지는 auth 여야 합니다")
        return

    # ----- 2. 티켓 확인, 방 찾기(없으면 만들기) -----
    try:
        ticket = await backend.verify_live_ticket(interview_id, auth["ticket"])
        if not ticket.valid:
            await reject(websocket, 4401, "INVALID_TICKET", "티켓이 올바르지 않습니다")
            return
        room = await get_or_create_room(interview_id)
    except AgentError as error:
        close_code = 4403 if error.code == "INVALID_TYPE_COMBINATION" else 4401
        await reject(websocket, close_code, error.code, error.message)
        return

    # ----- 3. 음성을 보낼 단말인지 정하기 (한 방에 하나) -----
    wants_audio = ticket.can_send_audio and not auth.get("listenOnly", False)
    if wants_audio and room.audio_owner is not None:
        await reject(websocket, 4409, "AUDIO_ALREADY_CONNECTED", "이미 음성을 보내는 단말이 있습니다")
        return
    if wants_audio:
        room.audio_owner = websocket
    room.connections.add(websocket)

    await websocket.send_json(
        {
            "type": "ready",
            "sttModel": settings.stt_model,
            "llmModel": settings.llm_model,
            "lastSeq": room.seq,  # 화면은 이 번호보다 앞선 발화를 백엔드에서 다시 읽어 채웁니다
            "audio": wants_audio,
        }
    )

    # ----- 4. 연결이 끊길 때까지 메시지 받기 -----
    try:
        while True:
            message = await websocket.receive()
            if message["type"] == "websocket.disconnect":
                break

            # 바이너리 = 음성 조각
            if message.get("bytes") is not None:
                if room.audio_owner is websocket:  # 음성 소유 단말이 보낸 것만 받습니다
                    await room.feed_audio(message["bytes"])
                continue

            # 글자 = JSON 메시지
            try:
                data = json.loads(message.get("text") or "{}")
            except json.JSONDecodeError:
                continue
            await handle_message(room, websocket, data)
    except WebSocketDisconnect:
        pass
    finally:
        await leave_room(room, websocket)


async def handle_message(room: LiveRoom, websocket: WebSocket, data: dict) -> None:
    """화면이 보낸 JSON 메시지 하나를 처리합니다."""
    kind = data.get("type")

    if kind == "ping":
        await websocket.send_json({"type": "pong"})

    elif kind == "role":
        # 화자 고정: 지금부터 들어오는 말은 전부 이 사람의 말로 봅니다. AUTO 면 다시 자동 판단.
        value = data.get("value")
        room.fixed_speaker = Speaker(value) if value in SPEAKERS else None

    elif kind == "utterance.fix":
        if data.get("speaker") in SPEAKERS:
            await room.fix_speaker(int(data.get("seq", 0)), Speaker(data["speaker"]))

    elif kind == "question.asked":
        room.mark_question_asked(str(data.get("questionId", "")))

    elif kind == "followup.request":
        try:
            await room.recommend_followups(requested_by_user=True)
        except AgentError as error:
            await websocket.send_json({"type": "error", "code": error.code, "message": error.message})

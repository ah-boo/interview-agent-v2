"""음성 인식(Whisper large-v3) 호출.

이 프로젝트의 모든 음성 인식은 이 파일의 transcribe() 하나로 지나갑니다.

    text = await stt.transcribe(pcm)      # pcm: 음성 데이터(bytes)  →  text: 받아 적은 글

쓰이는 곳 (둘 다 경력에만 있습니다)
    - 실시간 질문 (면접 중) : 발화 한 구간씩 받아 적기          app/live/room.py
    - 평가 리포트 (면접 후) : 면접 전체 음성을 다시 받아 적기    app/graphs/experienced/evaluation_report.py

======================================================================
★ 직접 채울 곳
----------------------------------------------------------------------
1) 접속 정보는 코드가 아니라 `.env` 파일에 넣습니다. (설명: app/config.py)

       STT_BASE_URL    Whisper 서버 주소 (OpenAI 호환, 보통 /v1 로 끝남)
       STT_API_KEY     API 키 (필요 없으면 EMPTY)
       STT_MODEL       모델 이름 (서버에 등록된 이름 그대로)
       STT_LANGUAGE    인식 언어 (기본 ko)

2) 서버의 요청 형식이 다르면  →  아래 transcribe() 의 ★ 부분을 수정

넣은 뒤 확인:  python -m app.check_connections
======================================================================

음성 형식
    화면이 보내는 음성은 PCM16, 모노, 16kHz 입니다. (샘플레이트는 .env 의 AUDIO_SAMPLE_RATE)
    Whisper 서버에는 WAV 파일로 바꿔서 보냅니다.
"""

import io
import wave

import httpx

from app.config import settings
from app.errors import GenerationError


def pcm_to_wav(pcm: bytes) -> bytes:
    """날것의 PCM16 음성에 WAV 헤더를 붙입니다. (서버가 파일 형식을 알 수 있게)"""
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as wav_file:
        wav_file.setnchannels(1)  # 모노
        wav_file.setsampwidth(2)  # 16비트 = 2바이트
        wav_file.setframerate(settings.audio_sample_rate)
        wav_file.writeframes(pcm)
    return buffer.getvalue()


async def transcribe(pcm: bytes) -> str:
    """음성을 글로 옮깁니다. 말이 없으면 빈 문자열을 돌려줍니다."""
    if not settings.stt_base_url or not settings.stt_model:
        raise GenerationError(
            "음성 인식 접속 정보가 없습니다. .env 파일의 STT_BASE_URL 과 STT_MODEL 을 채워 주세요.",
            code="STT_NOT_CONFIGURED",
        )

    # ----------------------------------------------------------------------
    # ★ 여기부터가 Whisper 서버에 보내는 요청입니다. (OpenAI 호환 형식)
    #
    #   POST {STT_BASE_URL}/audio/transcriptions
    #   헤더  Authorization: Bearer {STT_API_KEY}
    #   본문  multipart/form-data
    #           file      = 음성 파일 (WAV)
    #           model     = 모델 이름
    #           language  = 언어 코드
    #   응답  {"text": "받아 적은 글"}
    #
    #   서버 형식이 다르면 url, headers, data, 그리고 응답에서 글을 꺼내는 부분을 맞춰 고치세요.
    # ----------------------------------------------------------------------
    url = settings.stt_base_url.rstrip("/") + "/audio/transcriptions"
    headers = {"Authorization": f"Bearer {settings.stt_api_key}"}
    files = {"file": ("audio.wav", pcm_to_wav(pcm), "audio/wav")}
    data = {
        "model": settings.stt_model,  # ★ .env 의 STT_MODEL
        "language": settings.stt_language,  # ★ .env 의 STT_LANGUAGE
        # "prompt": "면접 대화입니다.",   # (선택) 자주 나오는 용어를 적어 주면 인식률이 올라갑니다
        # "temperature": "0",            # (선택) 0 이면 같은 음성에 같은 결과
    }

    try:
        async with httpx.AsyncClient(timeout=settings.stt_timeout_sec) as client:
            response = await client.post(url, headers=headers, files=files, data=data)
            response.raise_for_status()
    except httpx.HTTPError as error:
        raise GenerationError(f"음성 인식 호출 실패: {error}", code="STT_FAILED") from error

    # ★ 응답에서 받아 적은 글 꺼내기. 응답 모양이 다르면 이 줄을 고치세요.
    return response.json().get("text", "").strip()

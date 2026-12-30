"""접속 정보 확인 스크립트.

.env 에 LLM, Whisper 정보를 넣은 뒤 실제로 연결되는지 확인합니다.

    실행:  python -m app.check_connections

하는 일
    1. LLM     : 짧은 질문을 보내고 JSON 형식의 답이 오는지 확인 (구조화 출력 방식이 맞는지 여기서 드러납니다)
    2. Whisper : 1초짜리 무음을 보내고 응답이 오는지 확인

자주 나오는 실패와 고칠 곳
    연결 실패 / 시간 초과        →  주소(LLM_BASE_URL, STT_BASE_URL)와 방화벽
    401, 403                    →  API 키 (LLM_API_KEY, STT_API_KEY)
    404, model not found        →  모델 이름 (LLM_MODEL, STT_MODEL), 주소 끝의 /v1
    LLM 답의 형식 오류           →  LLM_STRUCTURED_METHOD 를 다른 값으로 (json_schema → function_calling → json_mode)
"""

import asyncio

from pydantic import BaseModel

from app import llm, stt
from app.config import settings


class Greeting(BaseModel):
    """LLM 확인용으로 받을 답의 모양"""

    message: str


async def check_llm() -> bool:
    print(f"[LLM] 주소={settings.llm_base_url or '(비어 있음)'}  모델={settings.llm_model or '(비어 있음)'}")
    try:
        answer = await llm.call_model(Greeting, "지정한 JSON 형식으로만 답합니다.", "message 에 '연결 확인'이라고 답하세요.")
    except Exception as error:
        print(f"[LLM] 실패: {error}")
        return False
    print(f"[LLM] 성공: {answer.message}")
    return True


async def check_stt() -> bool:
    print(f"[Whisper] 주소={settings.stt_base_url or '(비어 있음)'}  모델={settings.stt_model or '(비어 있음)'}")
    one_second_of_silence = bytes(settings.audio_sample_rate * 2)
    try:
        text = await stt.transcribe(one_second_of_silence)
    except Exception as error:
        print(f"[Whisper] 실패: {error}")
        return False
    print(f"[Whisper] 성공: 응답을 받았습니다 (무음이라 글은 비어 있는 것이 정상입니다: '{text}')")
    return True


async def main() -> None:
    llm_ok = await check_llm()
    stt_ok = await check_stt()
    print()
    print("결과:", "LLM 정상" if llm_ok else "LLM 확인 필요", "/", "Whisper 정상" if stt_ok else "Whisper 확인 필요")


if __name__ == "__main__":
    asyncio.run(main())

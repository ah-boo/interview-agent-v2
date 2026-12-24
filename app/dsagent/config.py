"""설정 파일.

접속 정보(LLM, Whisper, 백엔드)는 전부 이 파일을 통해 읽습니다.
값은 코드에 직접 쓰지 말고 프로젝트 폴더의 `.env` 파일에 넣으세요. (`.env.example` 을 복사해서 시작)

    예)  .env 파일 안에   LLM_BASE_URL=http://llm.example:8000/v1   이라고 쓰면
         아래 Settings 의  llm_base_url  에 그 값이 들어옵니다. (대소문자 구분 없음)

★ 표시가 붙은 항목이 직접 채워야 하는 곳입니다.
"""

from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # ------------------------------------------------------------------
    # ★ 1. LLM (Gemma 4)                     → 실제 호출 코드는 app/llm.py
    # ------------------------------------------------------------------
    # ★ LLM 서버 주소. OpenAI 호환 API의 기본 주소이며 보통 "/v1" 로 끝납니다.
    #   예) http://<서버 IP>:<포트>/v1      (뒤에 /chat/completions 는 붙이지 않습니다)
    llm_base_url: str = ""

    # ★ LLM API 키. 키가 필요 없는 사내 서버라면 아무 글자나 넣으면 됩니다. (예: EMPTY)
    llm_api_key: str = "EMPTY"

    # ★ 모델 이름. 서버에 등록된 이름과 글자 하나까지 같아야 합니다.
    #   확인 방법: GET {llm_base_url}/models 응답의 "id" 값
    llm_model: str = ""

    # 답변의 무작위성. 낮을수록 같은 입력에 같은 답이 나옵니다. (0.0 ~ 1.0)
    llm_temperature: float = 0.2

    # LLM 호출 한 번을 기다리는 최대 시간(초)
    llm_timeout_sec: float = 120.0

    # ★ 구조화 출력 방식. LLM이 JSON 형식으로 답하게 만드는 방법이며, 서빙 엔진이 지원하는 것을 고릅니다.
    #   json_schema       : JSON 스키마를 강제 (vLLM 등 대부분의 OpenAI 호환 서버에서 권장)
    #   function_calling  : 툴 호출 기능으로 받기 (모델·서버가 툴 호출을 지원할 때)
    #   json_mode         : "JSON으로 답해" 수준의 느슨한 방식 (위 둘이 안 될 때)
    llm_structured_method: str = "json_schema"

    # 답변 형식이 틀렸거나 호출이 실패했을 때 다시 시도하는 횟수
    llm_max_retries: int = 2

    # 면접 전·후 작업(사전 리포트, 사전 질문, 페르소나, 평가 리포트)이 동시에 쓰는 LLM 호출 수.
    # 면접 중 실시간 호출은 이 제한을 받지 않습니다. 모델 서버 성능에 맞춰 조정하세요.
    batch_llm_concurrency: int = 2

    # 실시간 호출이 진행 중일 때, 면접 전·후 호출이 시작을 미루고 기다리는 최대 시간(초)
    batch_yield_max_sec: float = 20.0

    # ------------------------------------------------------------------
    # ★ 2. 음성 인식 (Whisper large-v3)        → 실제 호출 코드는 app/stt.py
    # ------------------------------------------------------------------
    # ★ Whisper 서버 주소. OpenAI 호환 API의 기본 주소입니다.
    #   예) http://<서버 IP>:<포트>/v1      (뒤에 /audio/transcriptions 는 붙이지 않습니다)
    stt_base_url: str = ""

    # ★ Whisper API 키. 필요 없으면 아무 글자나 넣으면 됩니다.
    stt_api_key: str = "EMPTY"

    # ★ Whisper 모델 이름. 서버에 등록된 이름과 같아야 합니다.
    stt_model: str = ""

    # 인식할 언어. 한국어 면접이므로 ko
    stt_language: str = "ko"

    # 음성 인식 호출 한 번을 기다리는 최대 시간(초)
    stt_timeout_sec: float = 120.0

    # ------------------------------------------------------------------
    # 3. 백엔드 (데이터 조회 API)              → 실제 호출 코드는 app/backend.py
    # ------------------------------------------------------------------
    # True  : Mock 백엔드 사용 (app/mock_backend.py 의 예시 데이터)
    # False : 아래 주소의 실제 백엔드를 호출합니다.
    use_mock_backend: bool = True
    backend_base_url: str = "http://localhost:8080"
    backend_api_prefix: str = "/internal/v1"  # 모든 백엔드 API 경로 앞에 붙는 공통 경로
    backend_api_key: str = ""  # 값이 있으면 X-API-Key 헤더로 보냅니다
    backend_timeout_sec: float = 10.0

    # ------------------------------------------------------------------
    # 4. 이 서버 자체
    # ------------------------------------------------------------------
    # 값이 있으면 이 서버를 호출하는 쪽(백엔드)이 X-API-Key 헤더에 같은 값을 넣어야 합니다.
    service_api_key: str = ""

    # ------------------------------------------------------------------
    # 5. 프롬프트                               → app/prompts.py
    # ------------------------------------------------------------------
    # 프롬프트를 어디서 가져올지
    #   backend : DB의 프롬프트를 백엔드 API로 조회해서 씁니다. 맞는 것이 없거나 조회가 실패하면 파일을 씁니다. (기본값)
    #             관리자 화면에서 프롬프트를 고치면 재배포 없이 반영됩니다.
    #   file    : 파일만 씁니다. 백엔드에 프롬프트 조회 API가 아직 없을 때 쓰세요.
    prompt_source: str = "backend"

    # DB에서 가져온 프롬프트를 기억해 두는 시간(초). 고친 프롬프트는 최대 이 시간 뒤에 반영됩니다.
    # 바로 반영하려면 백엔드가 저장 직후 POST /prompts/refresh 를 호출하면 됩니다.
    prompt_cache_sec: float = 60.0

    # 기본 프롬프트 파일 폴더 (DB에 맞는 프롬프트가 없을 때 사용)
    prompt_dir: Path = Path("./prompts")

    # ------------------------------------------------------------------
    # 6. 실시간 질문(면접 중) 세부 값. 실제 모델을 붙인 뒤 조정하세요.
    # ------------------------------------------------------------------
    audio_dir: Path = Path("./data/audio")  # 면접 음성을 쌓는 폴더 (평가 리포트가 다시 읽음)
    audio_sample_rate: int = 16000  # 화면이 보내는 음성의 샘플레이트 (PCM16, 모노)

    vad_rms_threshold: int = 500  # 이 값보다 소리가 크면 "말하는 중"으로 봅니다
    vad_silence_ms: int = 700  # 이만큼 조용하면 발화가 끝난 것으로 봅니다
    vad_max_segment_ms: int = 15000  # 발화가 이보다 길면 강제로 끊습니다

    detect_auto_threshold: float = 0.8  # 질문 감지 확신도가 이 이상이면 자동으로 '물었음' 처리
    detect_confirm_threshold: float = 0.5  # 이 이상이면 면접위원에게 "이 질문을 하셨나요?" 확인

    followup_debounce_sec: float = 2.5  # 지원자 답변 뒤 이만큼 조용하면 꼬리질문을 추천
    followup_min_answer_chars: int = 40  # 답변이 이보다 짧으면 추천하지 않음


# 프로젝트 어디서나  `from app.config import settings`  로 가져다 씁니다.
settings = Settings()

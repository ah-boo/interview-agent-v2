# interview-agent

면접 지원 서비스의 **Agent(AI) 서버**다. 세 레포(frontend · backend · agent) 중 AI와 음성을 맡는다.

- 면접 전: 지원자 프로필(블라인드 제외본)과 JD로 사전 리포트(요약)와 질문을 만든다.
- 면접 중: 브라우저가 보내는 마이크 음성을 말소리 단위로 잘라 Whisper로 전사하고, LLM으로 다듬고, 화자(면접관/지원자)를 판정하고, 준비된 질문·제안한 꼬리질문과 자동 매칭하고(말로 물으면 "물었음"·채택), 꼬리질문을 제안한다(사담에는 만들지 않는다). 준비된 질문이 물어지면 면접 전에 만들어 둔 예상 꼬리질문을 먼저 제안하고, 답을 듣고 만드는 것에는 지금 질문과 확인할 점을 함께 본다(2026-12-24).
- 면접 후: 보고서(경력 DETAILED. 관리자가 정한 리포트 작성대로 쓴다(2026-12-25). 신입은 면접 방이 없어 BRIEF 요청이 오지 않는다)를 만들고(AI 참고 평가는 2026-12-06 부터 백엔드가 부르지 않는다. 경로와 그래프는 남아 있다), 방 전체 음성을 다시 전사한 보정 전사를 백엔드에 돌려준다.

DB에는 닿지 않는다. 저장은 모두 백엔드가 한다. API는 [docs/contract/api-contract.md](docs/contract/api-contract.md)의 3·4·5장과 18장을 그대로 따른다.

스택: Python 3.12, FastAPI, LangChain / LangGraph. 모델(사내 LLM, Whisper large-v3)은 `app/providers/` 인터페이스 뒤에 있고, **기본값은 fake 구현**이라 모델·백엔드·Redis 없이 전체 흐름이 돈다.

## 빠른 시작 (fake로)

```bash
python -m venv .venv
.venv/Scripts/python -m pip install -r requirements-dev.txt     # 리눅스·맥: .venv/bin/python

.venv/Scripts/python -m pytest                                  # 테스트
.venv/Scripts/python -m uvicorn app.main:app --port 8000        # 서버(.env 를 만들었으면 --env-file .env 를 붙인다)

curl http://localhost:8000/health                               # {"status":"UP","llm":"fake","stt":"fake","llmStatus":"OK","sttStatus":"OK",...}
.venv/Scripts/python scripts/ws_demo_client.py --turns 6 --finalize   # 합성 음성을 보내고 이벤트를 출력
.venv/Scripts/python scripts/load_test.py --rooms 20            # 방 20개 부하 테스트(서버를 따로 띄운다)
.venv/Scripts/python scripts/eval_speaker.py                    # 화자 판정 정확도 표
.venv/Scripts/python scripts/eval_followup.py                   # 저장된 대화로 꼬리 질문을 방식별로 나란히
```

fake일 때 일어나는 일: fake STT는 음성 내용을 읽지 못하므로 `app/demo/script.py`의 면접 대본을 청크마다 한 줄씩 돌려준다. fake LLM은 프롬프트의 `<task>` 태그를 보고 규칙으로 모양이 맞는 결과를 낸다(품질이 아니라 흐름 확인용). fake 백엔드는 데모 context를 돌려주고 저장 요청은 로그로만 남긴다. 사전 리포트 · 질문(`/new_grad` · `/experienced`)은 fake 일 때 모델을 부르지 않고 `app/dsagent/fake_answers.py` 의 정해진 답과 `app/dsagent/mock_backend.py` 의 예시 지원자(신입 `A-NEW-001`, 경력 `A-EXP-001`)로 돈다. 면접 뒤 리포트도 `app/dsagent/fake_answers.py` 의 답을 쓴다.

사내 모델을 붙이는 법은 [docs/providers.md](docs/providers.md), 설치와 실행 상세는 [docs/setup.md](docs/setup.md).

## 환경변수

값이 없으면 개발 기본값으로 돈다. 아래 표의 값은 `.env` 파일에서도 읽는다(`.env.example` 참고). **모델 설정(`PROVIDERS__…`)과 모델 키(`LLM_API_KEY` · `STT_API_KEY` 등)는 환경변수에서만 읽는다.** `.env` 에 적었으면 서버를 `--env-file .env` 로 띄운다. 안 붙이면 오류 없이 fake 모델로 돈다.

| 변수 | 기본값 | 설명 |
| --- | --- | --- |
| `ROOM_TICKET_SECRET` | `dev-room-ticket-secret-change-me-32bytes!!` | 방 입장권(JWT HS256) 비밀키. 백엔드와 같은 값 |
| `INTERNAL_API_KEY` | `dev-internal-key` | 내부 API의 `X-Internal-Key`. 백엔드와 같은 값 |
| `APP_CORS_ORIGINS` | `http://localhost:5173` | CORS 허용 출처(쉼표로 구분) |
| `APP_LOG_LEVEL` | `INFO` | 로그 수준 |
| `APP_INSTANCE_ID` | (무작위) | 서버가 여러 대일 때 인스턴스 이름 |
| `BACKEND_MODE` | `fake` | `fake`(단독 실행) \| `http`. 사전 리포트 · 질문이 지원자 자료를 읽어 오는 곳도 이 값이 정한다(`fake` 면 Agent 안의 예시 지원자) |
| `BACKEND_BASE_URL` | `http://localhost:8080` | 백엔드 주소(`/internal/v1`은 붙이지 않는다) |
| `BACKEND_PROMPT_SOURCE` | `backend` | 사전 리포트 · 질문 · 면접 뒤 리포트의 프롬프트를 읽는 곳. `backend`(백엔드의 프롬프트 표를 먼저 묻고 없으면 파일) \| `file`(파일만). [docs/prompts.md](docs/prompts.md) |
| `PROVIDERS_FILE` | `config/providers.yaml` | 모델 설정 파일 |
| `PROVIDERS__<종류>__<역할>__<키>` | - | 모델 설정 덮어쓰기. 예: `PROVIDERS__LLM__FAST__IMPL=openai_compatible` |
| `LLM_API_KEY`, `STT_API_KEY` | - | 모델 API 키(`options.api_key_env`로 이름을 바꿀 수 있다) |
| `PROVIDERS__LLM__<역할>__OPTIONS__API_KEY_ENVS` | - | LLM 키를 여러 개로 나눠 부를 때 키가 든 환경변수 이름들(쉼표). 예: `LLM_API_KEY,LLM_API_KEY_2`. 하나만 적으면 키 하나로 돈다(`docs/providers.md`) |
| `PROVIDERS__LLM__<역할>__FALLBACK__IMPL` · `__MODEL` · `__OPTIONS__BASE_URL` · `__OPTIONS__API_KEY_ENV` | - | 대신 쓸 모델. 주 모델이 실패하거나 느릴 때 이 모델로 보낸다. 적지 않으면 넘어가지 않는다 |
| `PROVIDERS__LLM__<역할>__FAILOVER__SLOW_RATIO` · `__SLOW_MIN_S` · `__SLOW_COUNT` · `__SLOW_HOLD_S` | `0.5` · `2` · `3` · `60` | 느려서 넘어가는 기준: 호출의 제한 시간 × 비율(적어도 그 초)보다 느린 것이 그 횟수만큼 이어지면 그 초 동안 대신 쓸 모델로 보낸다. 비율이 0 이면 끈다 |
| `STATE_STORE`, `STATE_EVENT_BUS` | `memory` | `memory`(서버 한 대) \| `redis`(여러 대) |
| `STATE_REDIS_URL` | `redis://localhost:6379/0` | Redis 주소 |
| `STATE_REDIS_SENTINELS`, `STATE_REDIS_SENTINEL_MASTER` | - , `mymaster` | 값이 있으면 Sentinel로 붙는다 |
| `AUDIO_RETENTION` | `MEMORY_ONLY` | `MEMORY_ONLY`(저장 안 함) \| `KEEP`(파일로 보관) |
| `AUDIO_STORE` | `memory` | `memory` \| `file` |
| `AUDIO_MAX_MINUTES_PER_ROOM` | `90` | 방마다 모아 두는 음성 상한(분) |
| `AUDIO_MIN_SILENCE_MS`, `AUDIO_MAX_CHUNK_MS`, `AUDIO_VAD_THRESHOLD_DB` … | `700`, `15000`, `-40` | 청크 기준. 전체는 [docs/audio-pipeline.md](docs/audio-pipeline.md) |
| `LLM_SERIAL` | `off` | LLM 을 한 번에 하나만 부른다. `off` \| `process`(이 서버 안에서) \| `redis`(모든 서버 통틀어, `STATE_REDIS_*` 로 붙는다). 사내 LLM 은 동시에 부르면 잠긴다. [docs/concurrency.md](docs/concurrency.md) 2장 |
| `LLM_SERIAL_PER` | `all` | `all`(전체가 한 줄) \| `key`(키마다 한 줄. 잠김이 키 단위일 때만) |
| `LLM_MIN_INTERVAL_S` | `0` | 앞 LLM 호출이 끝난 때부터 다음 호출까지의 최소 간격(초). `0` 은 끔. `LLM_SERIAL` 을 켜야 쓸 수 있다. 분당 호출 수를 막는 사내 LLM 에 쓴다 |
| `LIVE_MAX_ROOMS` | `40` | 인스턴스 하나가 받는 방 수 상한 |
| `LIVE_STT_QUEUE_SOFT`, `LIVE_STT_QUEUE_HARD` | `3`, `8` | 방별 큐 역압 기준. [docs/concurrency.md](docs/concurrency.md) |
| `LIVE_MAX_CHUNK_WAIT_S` | `20` | 이보다 오래 기다린 청크는 실시간 전사를 건너뛴다(사후 STT가 채운다) |
| `LIVE_REFINE_TIMEOUT_S`, `LIVE_FOLLOWUP_DEBOUNCE_S` | `4.0`, `1.5` | 다듬기 제한 시간, 꼬리질문 대기 시간 |
| `LIVE_FOLLOWUP_TIMEOUT_S` | `12.0` | 꼬리 질문 추천의 제한 시간(2026-11-29: 20 → 12). 느림 기준은 이 값 × `SLOW_RATIO` 다 |
| `LIVE_POST_STT_CONCURRENT_ROOMS` | `2` | 사후 STT를 동시에 돌리는 방 수 |
| `LIVE_POST_STT_HOLD_MINUTES`, `LIVE_POST_STT_RETRY_INTERVAL_S` | `30`, `60` | 사후 STT가 실패하면 음성을 붙잡고 다시 시도하는 시간과 간격. `0`이면 실패 즉시 버린다 |
| `SPEAKER_CHAIN` | `manual,channel,question_match,rule,llm` | 화자 판정 순서. [docs/speaker-separation.md](docs/speaker-separation.md) |
| `SPEAKER_QUESTION_MATCH_THRESHOLD`, `MATCHING_THRESHOLD` | `0.55`, `0.55` | 질문 유사도 기준 |
| `BLIND_RULES_FILE` | `config/blind_rules.yaml` | 금지 항목 규칙. [docs/blind-rules.md](docs/blind-rules.md) |

전체 목록과 기본값의 원본은 `app/settings/sections.py`다.

## 폴더 구조

```
app/
  main.py          FastAPI 앱
  container.py     객체 조립(설정 → provider, 그래프, 방 관리자)
  settings/        섹션별 설정(환경변수)
  schemas/         API 명세 타입: common(열거형), internal(4장), report(4.3 의 checkResults), backend(5장), ws(3장)
  api/             내부 REST(4장)와 오류 형식
  providers/       LLM·STT·Embedding 인터페이스, 레지스트리, 구현(fake, openai_compatible, openai_http, whisper_http)
  prompts/         작업별 프롬프트(버전 포함)
  graphs/          LangGraph 그래프: refine, followup, evaluation, report(사전 리포트 · 질문은 dsagent/)
  blind/           블라인드/금지 항목 규칙과 필터
  audio/           VAD, 청크 분할, AudioStore(memory | file)
  speaker/         화자 판정 체인
  matching/        질문 매칭(문자 n-gram TF-IDF, 임베딩 선택)
  live/            WebSocket, 방 파이프라인, 꼬리질문, 사후 STT, 입장권
  state/           RoomStateStore, EventBus (memory | redis)
  backend/         백엔드 클라이언트(http | fake)와 재시도 큐
  demo/            데모 대본·데이터·합성 PCM
  dsagent/         새 Agent 에서 들여온 코드: 신입 · 경력 사전 리포트 · 질문(API 명세 18장). 안의 README.md 참고
config/            providers.yaml, blind_rules.yaml
prompts/           새 Agent 의 프롬프트 파일(작업별 폴더. app/dsagent 가 읽는다)
scripts/           make_ticket, ws_demo_client, load_test, eval_speaker, eval_followup, gen_speaker_fixture, sync_dsagent
tests/             pytest (fixtures/ 에 화자 평가용 합성 대화)
docs/              설계·운영 문서, contract/ 에 API 명세 복사본
.opencode/skills/  OpenCode용 작업 절차
AGENTS.md          OpenCode가 읽는 규칙
```

## 문서

| 문서 | 내용 |
| --- | --- |
| [docs/architecture.md](docs/architecture.md) | 구성 요소와 데이터 흐름 |
| [docs/setup.md](docs/setup.md) | 설치, 실행, 반입 |
| [docs/providers.md](docs/providers.md) | 사내 LLM·Whisper 붙이는 절차와 확인 항목 |
| [docs/audio-pipeline.md](docs/audio-pipeline.md) | 청크 기준, 지연 예산, 메모리 추정, 저장 방식 전환 |
| [docs/speaker-separation.md](docs/speaker-separation.md) | 화자분리 없이 화자를 정하는 방법, 측정 결과, 권장 |
| [docs/concurrency.md](docs/concurrency.md) | 동시 20개 방: 설정, 부하 테스트 결과, 증설 기준, Redis |
| [docs/blind-rules.md](docs/blind-rules.md) | 블라인드/금지 질문 규칙과 바꾸는 법 |
| [docs/prompts.md](docs/prompts.md) | 프롬프트 목록과 규칙 |
| [docs/open-questions.md](docs/open-questions.md) | 가정으로 구현한 것과 바꿀 위치, API 명세의 선택 항목을 반영한 기록(6장) |
| [docs/contract/api-contract.md](docs/contract/api-contract.md) | API 명세(세 레포 공통 원본의 복사본) |
| [app/dsagent/README.md](app/dsagent/README.md) | 새 Agent 에서 들여온 코드: 원본과 다른 점, 다시 받는 법 |
| [docs/licenses.md](docs/licenses.md) | 오픈소스 라이선스 목록 |

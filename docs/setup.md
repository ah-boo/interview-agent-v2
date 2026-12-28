# 설치와 실행

> 다루는 것: 개발 PC에서 띄우기, 사내망 반입, 백엔드·프론트와 같이 띄우기, 서버 여러 대.

## 1. 개발 PC (모델·백엔드·Redis 없이)

필요한 것: Python 3.12.

```bash
python -m venv .venv
.venv/Scripts/python -m pip install -r requirements-dev.txt      # 리눅스·맥: .venv/bin/python
.venv/Scripts/python -m pytest
.venv/Scripts/python -m uvicorn app.main:app --port 8000 --reload
```

기본 설정은 fake 모델, fake 백엔드, 메모리 상태다. 확인:

```bash
curl http://localhost:8000/health
curl -X POST http://localhost:8000/internal/v1/blind/check -H "X-Internal-Key: dev-internal-key" \
     -H "Content-Type: application/json" -d '{"texts": ["결혼은 하셨나요?"]}'
curl -X POST http://localhost:8000/new_grad/pre_report -H "X-API-Key: dev-internal-key" \
     -H "Content-Type: application/json" -d '{"applicant_id": "A-NEW-001", "detail_type": "OPEN_RECRUIT"}'
.venv/Scripts/python scripts/ws_demo_client.py --turns 6 --finalize
```

- 경로에 한글·공백이 있으면 명령의 경로를 따옴표로 감싼다.
- Windows 콘솔에서 한글이 깨지면 `set PYTHONIOENCODING=utf-8`(PowerShell: `$env:PYTHONIOENCODING="utf-8"`).
- Windows의 앱 실행 정책(Smart App Control 등)이 파이썬 네이티브 모듈을 막는 PC에서는 `openai` SDK의 `jiter`를 불러오지 못할 수 있다(이 레포를 만든 PC에서 한 번 발생). fake와 `openai_http` 구현은 이 모듈을 쓰지 않는다.

## 2. 사내망 반입

- 반입할 패키지 목록은 `requirements.lock.txt`(간접 의존성 포함, Python 3.12 기준 `pip freeze`)다. 사내 pip 미러에 이 목록을 올린다. 서버가 리눅스면 리눅스용 wheel을 받아야 한다(`numpy`, `pydantic_core`, `orjson`, `jiter`, `tiktoken`, `xxhash`, `zstandard`, `ormsgpack`, `uuid_utils`, `regex`, `MarkupSafe` 등이 네이티브 wheel이다).
- 미러에서 설치: `pip install --index-url <사내 미러> -r requirements.txt`
- `langchain-openai`(와 `openai`, `tiktoken`, `jiter`)를 반입하기 어렵다면 `openai_http` 구현만 쓰면 된다. 그 경우 `requirements.txt`에서 `langchain-openai`를 빼도 fake와 `openai_http`는 돈다(`openai_compatible`만 못 쓴다).
- 반입 뒤에는 외부로 나갈 수 없다. `AGENTS.md`와 `.opencode/skills/`가 작업 규칙과 절차를 담고 있다.

## 3. 백엔드·프론트와 같이 띄우기

| 설정 | 값 |
| --- | --- |
| `BACKEND_MODE` | `http` |
| `BACKEND_BASE_URL` | `http://localhost:8080` (백엔드 주소) |
| `INTERNAL_API_KEY` | 백엔드의 값과 같게 |
| `ROOM_TICKET_SECRET` | 백엔드의 값과 같게(32바이트 이상) |
| `APP_CORS_ORIGINS` | 프론트 주소(기본 `http://localhost:5173`) |

- 포트는 8000이다(API 명세의 `agentWsUrl`이 `ws://localhost:8000/ws/v1/rooms/{roomId}`).
- 백엔드가 아직 없으면 `BACKEND_MODE=fake`로 두고 `scripts/make_ticket.py --room 9001 --audio`로 입장권을 만들어 프론트에 넣어 볼 수 있다.
- 면접 방의 다듬기 · 화자 판정 · 꼬리 질문은 `llm.fast` 를 쓴다. `llm.quality` 만 실제 모델로 바꿔 두면 면접 방은 fake 모델로 돈다. 지금 무엇이 붙어 있는지는 `GET /health` 의 `models` 로 본다.
- 셋을 붙여 방 하나를 돌려 본 것(2026-12-24)과 걸린 시간은 [open-questions.md](open-questions.md)에 있다. 그때 받아 적기는 fake STT 였다(fake STT 는 소리를 읽지 않고 정해 둔 대본을 차례로 낸다).

## 4. 사내 모델 연결

[providers.md](providers.md)를 따른다. 요약: `config/providers.yaml`(또는 `PROVIDERS__…` 환경변수)에서 `impl`, `model`, `options.base_url`을 바꾸고 키를 환경변수에 넣는다. `PROVIDERS__…` 와 키를 `.env` 에 적었으면 `.venv/Scripts/python -m uvicorn app.main:app --port 8000 --env-file .env` 로 띄운다(안 붙이면 오류 없이 fake 모델로 돈다). 붙었는지는 `GET /health` 의 `models` 로 본다.

사내 LLM 은 키마다 호출 제한이 있다(2026-11-29). 붙일 때 같이 정한다(넣는 줄은 [providers.md](providers.md)):

- 키를 하나로 돌릴지 둘로 돌릴지(`API_KEY_ENVS`), 키마다 동시에 부르는 수(`MAX_CONCURRENCY`. 기본 16 · 4 는 사내 제한보다 클 수 있다).
- 주 모델이 실패하거나 느릴 때 대신 쓸 모델(`FALLBACK`)과 느림 기준(`FAILOVER`). 면접 중의 꼬리 질문 · 다듬기 · 화자 판정이 넘어가게 하려면 `llm.fast` 에 적는다.
- 백엔드가 동시에 만드는 수(`app.jobs.generation-parallel` · `app.briefing.night.parallel`)를 키의 수와 같게 맞춘다. 아래의 `LLM_SERIAL` 을 켰으면 1 로 둔다(`LLM_SERIAL_PER=key` 일 때만 키의 수).

사내 LLM 은 동시에 부르면 10분쯤 잠긴다(2026-12-24). **LLM 을 한 번에 하나만 부르게 켠다**(설명과 같이 맞출 백엔드 값은 [concurrency.md](concurrency.md) 2장):

```
LLM_SERIAL=redis                 # 서버가 하나뿐이면 process
LLM_MIN_INTERVAL_S=1             # 앞 호출이 끝나고 다음 호출까지(초). 하나씩 불러도 429 가 나서 둔다. 1 은 사내 시험으로 정한 값(2026-12-28)
# LLM_SERIAL_PER=key             # 잠김이 키 단위인 것을 확인했을 때만(키마다 한 줄)
STATE_REDIS_URL=redis://<host>:6379/0      # Sentinel 이면 아래 5장의 STATE_REDIS_SENTINELS …
```

처음 켤 때 볼 것(실제 Redis 로는 확인하지 못했다):

- 시작 로그에 `LLM 을 한 번에 하나만 부른다: redis, 줄=all, 간격=1초` 가 찍히는지.
- 사전 리포트를 하나 만들어, 모델 호출이 하나씩 나가는지(모델 서버의 기록)와 잠기지 않는지.
- 로그의 `429: … 초 쉬고 다시 부른다` 가 몇 번 나오는지. 신입 한 명에 서너 번 넘게 나면 `LLM_MIN_INTERVAL_S` 를 2 로 늘린다(2초 대신 1초로 두어 버는 시간은 한 명에 17초쯤인데, 429 한 번에 줄 전체가 5초 이상 쉰다. 계산으로 정한 기준이다). `429: 더 기다리지 않는다` 가 나오면 그 요청은 실패하고 백엔드가 5분 뒤 다시 한다.
- 서버 두 대에 요청을 하나씩 보내 서로 기다리는지. Redis 에 `<STATE_KEY_PREFIX>:llm-gate` 열쇠가 부르는 동안만 있는지.
- Redis 를 잠깐 끊으면 요청이 502 로 실패하고(모델을 부르지 않는다), 다시 붙으면 되는지.
- 백엔드의 Agent 대기 시간(`briefing-seconds`)을 올렸는지. 백엔드 서버가 여러 대이거나 면접 방과 겹치면 줄을 서다 시간 초과로 실패할 수 있다.

## 5. 서버 여러 대

```
STATE_STORE=redis
STATE_EVENT_BUS=redis
STATE_REDIS_URL=redis://<host>:6379/0
# Sentinel이면:
STATE_REDIS_SENTINELS=host1:26379,host2:26379,host3:26379
STATE_REDIS_SENTINEL_MASTER=mymaster
STATE_REDIS_PASSWORD=<비밀번호>
APP_INSTANCE_ID=agent-1          # 인스턴스마다 다르게
```

- 로드밸런서는 WebSocket을 지원해야 하고, `/ws/v1/rooms/{roomId}`는 경로 해시로 같은 방을 같은 인스턴스에 보내는 것을 권한다([architecture.md](architecture.md) 6장).
- uvicorn 작업자(`--workers`)를 여러 개 띄우는 것도 "서버 여러 대"와 같다: 프로세스마다 메모리가 따로이므로 Redis가 있어야 한다. Redis 없이 한 대로 쓸 때는 `--workers 1`.
- Redis 연결은 실제 Redis로 검증하지 못했다. 처음 붙일 때 확인할 것: 두 인스턴스에 단말을 하나씩 붙여 이벤트가 양쪽에 오는지, 마이크 단말 두 개가 서로 다른 인스턴스에서 4409로 막히는지, 다른 인스턴스로 보낸 `finalize`가 처리되는지.

## 6. 운영에서 볼 것

| 경로 | 내용 |
| --- | --- |
| `GET /health` | `{"status":"UP","llm":"<impl>","stt":"<impl>","llmStatus":"OK","sttStatus":"OK","models":[…]}`. `llmStatus`·`sttStatus`는 그 역할들 가운데 나쁜 쪽(`OK` · `DEGRADED` · `DOWN`)이고, `models`는 역할마다 쓰는 구현과 모델 이름이다 |
| `GET /internal/v1/stats` (`X-Internal-Key`) | 방 수, 방별 큐 깊이, provider 호출·실패·대기 수, 백엔드 재시도 큐 길이. 운영용 경로이고 API 명세 4장에 있다(백엔드의 운영 현황 화면이 읽는다) |

로그에는 방 번호·seq·오류만 남긴다. 지원자 자료와 전사 내용은 남기지 않는다(fake 백엔드의 데모 로그 제외).

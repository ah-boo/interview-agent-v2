# DSInterview Agent Server

FastAPI + LangGraph 로 만든 DSInterview AI 에이전트 서버입니다.
엔드포인트 하나가 LangGraph 그래프 하나를 실행하고, 데이터는 DB에 직접 붙지 않고 백엔드 조회 API로만 가져옵니다.

신입과 경력은 엔드포인트가 완전히 나뉘어 있습니다.

**신입** (`app/routes/new_grad.py`)

| 엔드포인트 | 요청 | 만드는 것 | 그래프 |
| --- | --- | --- | --- |
| `POST /new_grad/pre_report` | `applicant_id`, `detail_type` | 있는 면접 유형마다: 핵심 이력, 검증해야 할 내용 | `app/graphs/new_grad/pre_report.py` |
| `POST /new_grad/pre_questions` | `applicant_id`, `detail_type`, `interview_type` | 사전 질문, 선정 근거, 우선순위, 사전 꼬리질문, 평가 가이드 + 질문마다 페르소나별 버전 | `app/graphs/new_grad/pre_question.py` |
| `POST /new_grad/regenerate_question` | 위 3개 + `questions`(기존 질문), `target_question_id` | 질문 한 건 재생성 + 그 페르소나별 버전 | `app/graphs/shared/regenerate.py` |
| `POST /new_grad/regenerate_follow_up` | 위 + `target_follow_up_order` | 꼬리질문 한 건 재생성 + 그 페르소나별 버전 | `app/graphs/shared/regenerate.py` |
| `POST /new_grad/persona_questions` | `applicant_id`, `detail_type`, `interview_type`, `questions`(기존 질문) | 페르소나별 버전만 다시 만들기 | `app/graphs/shared/persona.py` |

**경력** (`app/routes/experienced.py`)

| 엔드포인트 | 요청 | 만드는 것 | 그래프 |
| --- | --- | --- | --- |
| `POST /experienced/pre_report` | `applicant_id`, `detail_type`, `interview_type` | 핵심 이력, 검증해야 할 내용 | `app/graphs/experienced/pre_report.py` |
| `POST /experienced/pre_questions` | `applicant_id`, `detail_type`, `interview_type` | 사전 질문, 선정 근거, 우선순위, 사전 꼬리질문, 평가 가이드, 첫 질문 지수 + 질문마다 페르소나별 버전 | `app/graphs/experienced/pre_question.py` |
| `POST /experienced/regenerate_question` | 위 3개 + `questions`(기존 질문), `target_question_id` | 질문 한 건 재생성 (첫 질문 지수 포함) + 그 페르소나별 버전 | `app/graphs/shared/regenerate.py` |
| `POST /experienced/regenerate_follow_up` | 위 + `target_follow_up_order` | 꼬리질문 한 건 재생성 + 그 페르소나별 버전 | `app/graphs/shared/regenerate.py` |
| `POST /experienced/persona_questions` | `applicant_id`, `detail_type`, `interview_type`, `questions`(기존 질문) | 페르소나별 버전만 다시 만들기 | `app/graphs/shared/persona.py` |
| `WS /experienced/live/{interview_id}` | (WebSocket) | 받아 적기, 질문 감지, 실시간 꼬리질문 추천 | `app/live/`, `app/graphs/experienced/live_turn.py` |
| `POST /experienced/evaluation_report` | `interview_id` | 인터뷰 평가 리포트 (작업으로 접수) | `app/graphs/experienced/evaluation_report.py` |
| `GET /experienced/evaluation_report/jobs/{job_id}` | | 평가 리포트 작업 상태·결과 | `app/jobs.py` |

**신입과 경력의 차이**

| | 신입 | 경력 |
| --- | --- | --- |
| 사전 리포트의 면접 유형 | 받지 않음. 있는 유형을 모두 생성 | 요청에서 받은 유형 하나 |
| 사전 꼬리질문 | 생성 | 생성 |
| 페르소나별 버전 (사전 질문에 포함) | 생성 | 생성 |
| 질문·꼬리질문 한 건 재생성 | 있음 | 있음 (질문 재생성 때 첫 질문 지수도 다시 매김) |
| 첫 질문 지수 | 없음 | 생성 |
| 실시간 꼬리질문 | 없음 | 있음 |
| 인터뷰 평가 리포트 | 없음 | 있음 |

**사전 질문을 만드는 규칙**: 질문 생성 유형을 우선순위가 높은 것부터 보고, 그 유형으로 만들 수 있는 만큼 만듭니다.
모자랄 때만 다음 우선순위의 유형으로 내려가고, 생성 설정의 총 질문 수가 차면 멈춥니다.
우선순위가 가장 높은 유형 하나로 총 질문 수를 다 채워도 됩니다. (프롬프트 `question` + 검수 코드 `review_questions`)

신입은 다릅니다. 생성 설정의 질문 수를 전체가 아니라 **순위 묶음(우선순위가 같은 유형들)마다** 셉니다.
묶음이 4개이고 질문 수가 10이면 최대 40개입니다. LLM 호출은 그대로 한 번입니다. (프롬프트 `question/NEW_GRAD`)

**페르소나별 버전은 사전 질문과 함께 만듭니다.** `pre_questions` 한 번의 호출에서 기본 질문을 만든 뒤,
등록된 페르소나 전체에 대해 질문과 사전 꼬리질문을 그 말투로 다시 써서 질문마다 `persona_versions` 로 붙입니다.
페르소나 pk는 받지 않습니다. 한 페르소나가 실패해도 기본 질문과 다른 페르소나의 결과는 그대로 돌려주고,
실패한 페르소나는 `persona_statuses` 에 `FAILED` 로 남습니다. LLM 호출이 페르소나 수만큼 늘어납니다.
면접 유형에 따라 달라지는 페르소나 기준은 프롬프트 `persona_question` 에 적습니다.

**재생성은 한 건 단위입니다.** 질문 하나(`regenerate_question`) 또는 꼬리질문 하나(`regenerate_follow_up`)만 새로 만들고,
그 페르소나별 버전도 함께 돌려줍니다. 에이전트 서버는 생성 결과를 저장하지 않으므로 화면에 있는 기존 질문은
백엔드가 요청 본문(`questions`)에 실어 보냅니다. 질문은 질문 pk로, 꼬리질문은 질문 안에서의 순서(1부터)로 가리킵니다.
재생성한 질문은 대상 질문의 유형과 순서를 그대로 이어받습니다.

**`persona_questions` 는 페르소나별 버전만 다시 만드는 엔드포인트입니다.** 기본 질문은 그대로 둡니다.
페르소나를 추가하거나 고친 뒤, 또는 사전 질문 생성에서 특정 페르소나만 실패한 뒤에 씁니다.

**응답은 모두 정해진 구조로 나갑니다.** AI가 만든 결과를 백엔드가 DB에 저장하기 때문입니다.
항목별 설명은 `app/schemas/api.py` 와 API 문서(`/docs`)에 있고, 설계서의 「입력·출력 명세」와 같은 내용입니다.

**유형 값은 백엔드가 정합니다.** 이 서버는 판단하지 않고 받은 값을 그대로 씁니다.

| 값 | 어디서 오는가 |
| --- | --- |
| 지원자 유형 (신입/경력) | 엔드포인트 경로 (`/new_grad`, `/experienced`) |
| 상세 유형 `detail_type` | 요청 본문. 실시간·평가 리포트는 백엔드의 면접 방 컨텍스트·면접 기록 응답 |
| 면접 유형 `interview_type` | 요청 본문 (신입 사전 리포트는 제외). 실시간·평가 리포트는 위와 같음 |

상세 유형 값: 신입 `OPEN_RECRUIT`(공채), `INTERN`(인턴), `SCHOLARSHIP`(장학생) /
경력 `NEW_PHD`(신입박사), `CORP_CAREER`(기업경력), `CORP_CAREER_PHD`(기업경력+박사), `CORP_CAREER_MASTER`(기업경력+석사)

면접 유형 값: `PERSONALITY`(인성면접), `JOB`(직무면접)


## ★ 직접 채울 곳

LLM과 Whisper 접속 정보는 비어 있습니다. **값은 `.env` 파일에만 넣으면 됩니다.** 코드는 서버 형식이 다를 때만 고칩니다.

### 1. `.env` 에 값 넣기 (`.env.example` 을 `.env` 로 복사한 뒤)

| 항목 | 넣을 값 | 예 |
| --- | --- | --- |
| `LLM_BASE_URL` | LLM 서버 주소. OpenAI 호환 API의 기본 주소, 보통 `/v1` 로 끝남 | `http://10.0.0.5:8000/v1` |
| `LLM_API_KEY` | API 키. 필요 없으면 `EMPTY` 그대로 | `EMPTY` |
| `LLM_MODEL` | 모델 이름. 서버에 등록된 이름 그대로 (`GET {LLM_BASE_URL}/models` 로 확인) | |
| `LLM_STRUCTURED_METHOD` | JSON으로 답하게 하는 방식. `json_schema` / `function_calling` / `json_mode` 중 서버가 지원하는 것 | `json_schema` |
| `STT_BASE_URL` | Whisper 서버 주소. OpenAI 호환 API의 기본 주소 | `http://10.0.0.6:8001/v1` |
| `STT_API_KEY` | API 키. 필요 없으면 `EMPTY` 그대로 | `EMPTY` |
| `STT_MODEL` | Whisper 모델 이름. 서버에 등록된 이름 그대로 | |

항목별 자세한 설명은 `app/config.py` 에 있습니다. Whisper 정보는 경력의 실시간 질문과 평가 리포트에만 쓰이므로,
면접 전 엔드포인트(사전 리포트, 사전 질문, 페르소나)만 먼저 돌릴 때는 비워 둬도 됩니다.

### 2. 넣은 뒤 연결 확인

```bash
python -m app.check_connections
```

LLM에 짧은 질문을, Whisper에 1초짜리 무음을 보내 응답이 오는지 확인합니다.
실패했을 때 어디를 고칠지는 `app/check_connections.py` 맨 위에 적어 두었습니다.

### 3. 서버 형식이 다를 때만 코드 수정

| 상황 | 고칠 곳 |
| --- | --- |
| LLM 서버가 추가 헤더·옵션을 요구 | `app/llm.py` 의 `create_model()` 안 ★ 주석 (주석을 풀고 값만 넣으면 됨) |
| LLM 서버가 OpenAI 호환이 아님 | `app/llm.py` 의 `call_model()` 을 사내 호출 방식으로 교체 |
| Whisper 서버의 요청·응답 형식이 다름 | `app/stt.py` 의 `transcribe()` 안 ★ 주석 |

코드에서 `★` 를 검색하면 채울 곳이 모두 나옵니다.


## 실행

```bash
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env                                    # 그리고 ★ 항목을 채웁니다
uvicorn app.main:app --port 8000                        # 워커는 1개로 (아래 '알아 둘 점')
```

백엔드가 아직 없어도 됩니다. `.env` 의 `USE_MOCK_BACKEND=true`(기본값)이면 `app/mock_backend.py` 의 예시 데이터를 씁니다.

```bash
# 신입 사전 리포트: 면접 유형 없이 호출 → 있는 유형 모두 생성
curl -X POST localhost:8000/new_grad/pre_report -H 'content-type: application/json' \
  -d '{"applicant_id":"A-NEW-001","detail_type":"OPEN_RECRUIT"}'

# 신입 사전 질문
curl -X POST localhost:8000/new_grad/pre_questions -H 'content-type: application/json' \
  -d '{"applicant_id":"A-NEW-001","detail_type":"OPEN_RECRUIT","interview_type":"PERSONALITY"}'

# 경력 사전 리포트
curl -X POST localhost:8000/experienced/pre_report -H 'content-type: application/json' \
  -d '{"applicant_id":"A-EXP-001","detail_type":"CORP_CAREER","interview_type":"JOB"}'

# 경력 사전 질문 (첫 질문 지수 포함)
curl -X POST localhost:8000/experienced/pre_questions -H 'content-type: application/json' \
  -d '{"applicant_id":"A-EXP-001","detail_type":"CORP_CAREER","interview_type":"JOB"}'

# 아래 셋은 기존 질문을 요청 본문으로 받습니다. 예시 본문: examples/existing_questions.json
# (본문에 재생성 대상까지 들어 있습니다. 엔드포인트마다 필요한 항목만 읽고 나머지는 무시합니다)

# 질문 한 건 재생성 (Q-1 을 새 질문으로)
curl -X POST localhost:8000/experienced/regenerate_question -H 'content-type: application/json' \
  -d @examples/existing_questions.json

# 꼬리질문 한 건 재생성 (Q-1 의 2번째 꼬리질문을 새 꼬리질문으로)
curl -X POST localhost:8000/experienced/regenerate_follow_up -H 'content-type: application/json' \
  -d @examples/existing_questions.json

# 페르소나별 버전만 다시 만들기
curl -X POST localhost:8000/experienced/persona_questions -H 'content-type: application/json' \
  -d @examples/existing_questions.json
```

예시 데이터: 지원자 `A-NEW-001`(신입), `A-EXP-001`(경력) / 질문 `Q-1`, `Q-2`(경력 직무) /
페르소나 `P-TECH`, `P-CULTURE` / 면접 `I-EXP-001`, 티켓 `mock-ticket`.
예시에서는 "인턴은 직무면접이 없다"고 가정해, `detail_type` 이 `INTERN` 이면 신입 사전 리포트가 인성면접 것만 나옵니다.

API 문서는 `http://localhost:8000/docs`, 테스트는 `pytest` (모델 서버 없이 실행됩니다).


## 코드 읽는 순서

모든 파일 맨 위에 "이 파일이 하는 일"을 적어 두었습니다. 아래 순서로 보면 전체가 이어집니다.

1. `app/main.py` : 엔드포인트 전체 목록.
2. `app/routes/new_grad.py`, `app/routes/experienced.py` : 각 엔드포인트는 그래프의 `run()` 을 한 번 부릅니다.
3. `app/graphs/experienced/pre_report.py` : 가장 단순한 그래프. 맨 위 흐름 그림 → 단계 함수 → 그래프 조립 순서로 읽습니다.
   나머지 그래프도 같은 모양입니다.
4. `app/graphs/shared/steps.py` : 신입·경력 그래프가 함께 쓰는 단계의 실제 내용 (LLM 호출, 검수).
5. `app/graphs/new_grad/pre_report.py` : 면접 유형을 받지 않고 있는 유형을 모두 만드는 방법.
6. `app/llm.py` : 그래프가 LLM을 부르는 방법 (`llm.generate(...)`). ★ 채울 곳.
7. `app/prompts.py` 와 `prompts/` 폴더 : 프롬프트를 고르는 규칙(DB 먼저, 없으면 파일)과 기본 프롬프트.
8. `app/backend.py` : 백엔드 API 15개 (번호는 1~16번이고 5번은 없습니다). 함수 하나가 API 하나입니다.
9. `app/live/room.py` : 실시간 질문의 처리 순서 (가장 긴 파일).
10. `app/stt.py` : Whisper 호출. ★ 채울 곳.


## 폴더 구조

```
app/
  main.py                 서버의 시작점. 엔드포인트 전체 목록
  routes/                 엔드포인트
    new_grad.py             신입  (/new_grad/...)
    experienced.py          경력  (/experienced/...)
    admin.py                운영용 (고친 프롬프트 바로 반영)
    auth.py                 호출 키 확인
  graphs/                 LangGraph 그래프
    new_grad/               신입 전용
      pre_report.py           사전 리포트 (있는 면접 유형 모두)
      pre_question.py         사전 질문 + 페르소나별 버전
    experienced/            경력 전용
      pre_report.py           사전 리포트
      pre_question.py         사전 질문 + 첫 질문 지수 + 페르소나별 버전
      live_turn.py            실시간 질문 (발화 한 건 처리, 꼬리질문 추천)
      evaluation_report.py    평가 리포트
    shared/                 신입·경력 공통
      steps.py                함께 쓰는 단계 함수 (핵심 이력, 검증 내용, 질문 생성, 검수, 첫 질문 지수)
      persona.py              페르소나별 버전 만들기 + 페르소나 적용 그래프
      regenerate.py           질문 한 건 재생성, 꼬리질문 한 건 재생성
  live/                   실시간 질문의 연결·음성 처리 (경력)
    websocket.py            WebSocket 연결과 메시지
    room.py                 면접 방 (처리 순서와 상태)
    audio.py                음성 보관, 발화 구간 나누기
  config.py               ★ 설정. 접속 정보 항목 설명
  llm.py                  ★ LLM 호출 (모든 LLM 호출이 지나는 곳)
  stt.py                  ★ Whisper 호출
  check_connections.py    접속 정보 확인 스크립트
  backend.py              백엔드 API 호출 (함수 하나 = API 하나)
  mock_backend.py         백엔드가 없을 때 쓰는 예시 데이터
  prompts.py              프롬프트 고르기·채우기 (DB 먼저, 없으면 파일)
  domain.py               지원자 유형·상세 유형·면접 유형, 생성 기준 키
  errors.py               오류 종류
  jobs.py                 평가 리포트 작업 관리
  schemas/                데이터의 모양 (Pydantic 모델)
    api.py                  이 서버의 요청·응답 (신입용, 경력용). 항목별 설명 = 입력·출력 명세
    backend_data.py         백엔드가 주는 데이터
    llm_output.py           LLM이 돌려줘야 하는 답
    common.py               함께 쓰는 작은 모델
prompts/                  기본 프롬프트 파일 (작업마다 폴더 하나)
examples/                 요청 본문 예시 (재생성, 페르소나 적용)
tools/                    보조 스크립트 (export_prompts_for_db.py: DB 등록용 프롬프트 정리)
tests/                    테스트 (fakes.py 에 테스트용 가짜 LLM·음성 인식)
```

신입·경력 그래프 파일은 따로지만, 단계의 실제 내용은 `graphs/shared/steps.py` 한 곳에 있습니다.
같은 로직을 두 군데에 복사해 두면 한쪽만 고치는 실수가 생기기 때문입니다.
신입과 경력의 결과가 달라지는 것은 생성 기준 키에 따라 프롬프트 파일과 DB 기준이 달라지기 때문입니다.


## 생성 기준과 프롬프트

모든 생성은 **지원자 유형 - 지원자 상세 유형 - 면접 유형** 조합(`app/domain.py` 의 `GenerationKey`)으로 기준을 찾습니다.
세 값은 백엔드가 정해서 보내 줍니다.

| 관리 위치 | 항목 |
| --- | --- |
| DB (백엔드 API로 조회) | 질문 생성 유형 및 우선순위, 꼬리질문 지침, 리포트 생성 지침, 생성 설정, **프롬프트** |
| 파일 (`prompts/`) | 기본 프롬프트. DB에 맞는 프롬프트가 없을 때 씁니다 |

### 프롬프트를 재배포 없이 고치기

프롬프트는 DB에 두고 백엔드 API(15번 프롬프트 조회)로 가져옵니다. 관리자 화면에서 고치면 재배포 없이 반영됩니다.

- **쓰는 순서**: DB에 맞는 프롬프트가 있으면 그것을, 없으면 `prompts/` 폴더의 파일을 씁니다.
- **반영 시점**: 최대 60초 뒤(`PROMPT_CACHE_SEC`). 백엔드가 저장 직후 `POST /prompts/refresh` 를 호출하면 바로 반영됩니다.
- **안전장치**: 프롬프트 조회가 실패하면 마지막으로 받은 것(없으면 파일)을 쓰고, DB 프롬프트의 문법이 틀렸거나
  없는 변수를 썼으면 파일 프롬프트로 대신합니다. 잘못 고친 프롬프트 때문에 생성이 멈추지 않습니다.
- **백엔드에 프롬프트 API가 아직 없을 때**: `.env` 에 `PROMPT_SOURCE=file` 로 두면 파일만 씁니다.
  (`backend` 로 둬도 API가 404를 주면 파일을 쓰지만, 매번 조회를 시도합니다)

재배포가 필요한 경우는 두 가지입니다.

- 프롬프트의 **출력 항목**을 바꿀 때: LLM 답의 모양(`app/schemas/llm_output.py`)이 코드에 있기 때문입니다.
- 프롬프트에 **새 변수**가 필요할 때: 아래 표에 없는 값은 코드가 넘겨 주지 않습니다.

### DB에 넣을 프롬프트 만들기

`prompts/` 폴더의 기본 프롬프트를 DB 등록용으로 정리하는 스크립트가 있습니다.

```bash
python tools/export_prompts_for_db.py        # 결과: ./prompt_seed/ 폴더
```

- `dsinterview_prompts_seed.json` : DB 등록용 데이터. 프롬프트 한 건이 한 행 (`task`, 유형 세 칸, `system`, `user`)
- `DSInterview 프롬프트 DB 등록 목록.md` : 사람이 읽고 검토하는 목록

파일 프롬프트를 고친 뒤 다시 실행하면 같은 모양으로 새로 만들어집니다.

### 프롬프트를 고르는 규칙 (DB와 파일이 같습니다)

조합에 가장 구체적으로 맞는 것을 씁니다.

| 순위 | DB (유형 칸) | 파일 |
| --- | --- | --- |
| 1 | 지원자 유형 + 상세 유형 + 면접 유형 모두 지정 | `prompts/<작업>/<지원자 유형>/<상세 유형>/<면접 유형>.md` |
| 2 | 지원자 유형 + 면접 유형 지정 (상세 유형 비움) | `prompts/<작업>/<지원자 유형>/<면접 유형>.md` |
| 3 | 지원자 유형만 지정 | `prompts/<작업>/<지원자 유형>/default.md` |
| 4 | 아무것도 지정하지 않음 (기본) | `prompts/<작업>/default.md` |

### 프롬프트에서 쓸 수 있는 변수

프롬프트는 system 메시지와 user 메시지 두 부분이고, `{{ 변수 }}` 자리에 값이 들어갑니다 (Jinja2 문법).
`{{ 변수 | to_json }}` 은 값을 JSON 글자로 바꿔 넣습니다. 표에 없는 변수를 쓰면 그 프롬프트는 쓰이지 않고 파일로 대신합니다.

| 작업 | 쓰이는 곳 | 쓸 수 있는 변수 | 답의 모양 (`app/schemas/llm_output.py`) |
| --- | --- | --- | --- |
| `key_career` | 사전 리포트: 핵심 이력 | `applicant`, `jd`(인성면접이면 비어 있음) | `KeyCareerOutput` |
| `verification` | 사전 리포트: 검증해야 할 내용 | `applicant`, `rules` | `VerificationOutput` |
| `question` | 사전 질문 | `applicant`, `rules`, `setting`, `jd` | `QuestionsOutput` |
| `question_regenerate` | 질문 한 건 재생성 | `applicant`, `rules`, `setting`, `jd`, `existing_questions`(기존 질문 전체), `target`(교체할 질문) | `QuestionDraft` |
| `follow_up_regenerate` | 꼬리질문 한 건 재생성 | `applicant`, `jd`, `question`(질문 문장), `follow_ups`(기존 꼬리질문 문장들), `target`(교체할 꼬리질문 문장) | `FollowUpRegenerateOutput` |
| `first_question_index` | 첫 질문 지수 (경력): 사전 질문, 질문 재생성 | `questions`(`order`, `question_type_code`, `question`) | `FirstQuestionIndexOutput` |
| `persona_question` | 페르소나별 버전: 사전 질문, 재생성, 페르소나 적용 | `persona`, `questions`(`question_id`, `question`, `follow_ups`), `interview_type`(`PERSONALITY` 또는 `JOB`) | `PersonaOutput` |
| `live_refine` | 실시간: 문장 다듬기·화자 나누기 | `raw_text`, `role_hint`, `recent` | `RefineOutput` |
| `live_detect` | 실시간: 질문 감지 | `utterance`, `candidates` | `DetectOutput` |
| `live_followup` | 실시간: 꼬리질문 추천 | `current_question`, `answer`, `verification_items`, `guideline`, `persona` | `FollowUpOutput` |
| `report_diarize` | 평가 리포트: 화자 다시 나누기 | `transcript`, `speaker_fixes`, `asked_questions` | `DiarizeOutput` |
| `evaluation_report` | 평가 리포트: 리포트 작성 | `dialogue`, `guideline`, `pre_report`, `asked_questions` | `ReportOutput` |

`key_career` 는 파일에 지원자 유형·면접 유형별 4종(신입 인성, 신입 직무, 경력 인성, 경력 직무)이 들어 있습니다.
`persona_question` 은 기본 프롬프트 1건 안에 인성면접 기준과 직무면접 기준을 나눠 적어 두었습니다 (`{% if interview_type == "JOB" %}`).
인성용과 직무용을 따로 등록해도 됩니다. 생성 기준 키로 고르므로 위 규칙이 그대로 적용됩니다.


## 알아 둘 점

- **검증 범위**: 테스트는 Mock 백엔드와 테스트용 가짜 LLM·음성 인식으로 그래프 흐름, 검수 로직, 프롬프트 파일을 확인합니다.
  LLM·Whisper 호출 코드는 OpenAI 호환 응답을 흉내 낸 임시 서버로만 확인했고, 실제 Gemma 4, Whisper, 백엔드에는 붙여 보지 않았습니다.
  프롬프트 품질도 실제 모델로 조정해야 합니다.
- **워커는 1개**: 면접 방 상태와 평가 리포트 작업을 프로세스 메모리에 둡니다. 워커를 여러 개 띄우면
  같은 면접의 연결이 서로 다른 프로세스로 갈 수 있습니다.
- **음성 보관**: 면접 음성은 `AUDIO_DIR/<interview_id>.pcm` 에 쌓이고 평가 리포트가 이 파일을 다시 받아 적습니다.
  보관 기간·삭제 정책은 정해지지 않았습니다.
- **발화 구간 나누기**는 소리 크기 기준의 단순한 방식입니다 (`app/live/audio.py`).
- **경로·필드명**: 백엔드 API 경로(`app/backend.py`)와 필드명(`app/schemas/backend_data.py`)은 합의 전 제안 값입니다.
- **Mock 백엔드 지우기**: 실제 백엔드를 붙인 뒤에는 `app/mock_backend.py` 와 `app/backend.py` 의 관련 두 줄을 지워도 됩니다.

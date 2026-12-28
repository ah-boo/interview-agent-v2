# 모델 연결 (provider)

> 다루는 것: 역할과 구현, 사내 LLM·Whisper를 붙이는 절차, 붙일 때 확인할 항목.
>
> 상태: LLM 은 사전 리포트 · 질문과 면접 중 · 뒤의 기능 모두 2026-12-24 ~ 25 에 OpenAI 형식의 외부 모델을 실제로 불러 끝까지 돌려 봤다. STT 는 fake 구현으로만 실행해 봤다. **이 레포에서 사내 LLM과 DS API Hub Whisper는 접근할 수 없어 실제 호출을 확인하지 못했다**(신입 이식분은 사내에 들여가 사내 LLM 으로 돌려 봤고, 동시에 부르면 잠기는 것이 나왔다: [concurrency.md](concurrency.md) 2장). HTTP 구현은 가짜 서버(httpx MockTransport)로 요청·응답 모양만 테스트했다.

## 1. 역할

`config/providers.yaml`에 역할별로 적는다. 역할마다 모델, 동시 실행 수, 제한 시간, 재시도를 따로 둔다.

| 역할 | 쓰는 곳 | 기본 동시 실행 | 기본 제한 시간 | 재시도 |
| --- | --- | ---: | ---: | ---: |
| `llm.fast` | 다듬기, 화자 판정, 꼬리질문 (면접 중), 꼬리 질문 테스트 | 16 | 10초 | 1 |
| `llm.quality` | 사전 리포트 · 질문(`app/dsagent/`), 보고서, 평가(백엔드는 2026-12-06 부터 부르지 않는다) | 4 | 600초 | 2 |
| `stt.live` | 면접 중 청크 전사 | 8 | 20초 | 2 |
| `stt.post` | 면접 뒤 방 전체 재전사 | 2 | 120초 | 2 |
| `embedding.default` | 질문 매칭(선택, 기본 `none`) | - | - | - |

- 동시 실행 수는 **프로세스 전역** 세마포어다(방이 몇 개든 그 역할의 호출은 이 수를 넘지 않는다). 사내 모델 서버가 받을 수 있는 동시 요청 수에 맞춘다.
- 재시도는 지수 백오프(`backoff_base_s` × 2ⁿ)다. 다 실패하면 `ProviderError`.
- LLM 의 429 는 실패로 세지 않고 쉬었다가 다시 부른다(5 · 10 · 20초, `Retry-After` 가 있으면 그 값. [concurrency.md](concurrency.md) 2장).
- 차단기: 연속으로 3번 실패하면(`health`가 `DOWN`) `cooldown_s`(기본 30초) 동안 모델을 부르지 않고 바로 실패한다(`ProviderDown`). 쉬는 시간이 지나면 호출 하나만 재시도 없이 시험해 보고, 성공하면 다시 평소대로 부른다. `cooldown_s: 0`이면 끈다. 죽은 모델을 청크마다 제한 시간까지 기다리면 방의 큐만 밀리기 때문이다.
- `llm.fast`와 `llm.quality`에 같은 모델을 써도 된다. 나눈 이유는 면접 중 호출이 보고서 생성에 밀리지 않게 하기 위해서다.

## 2. 구현

| 종류 | impl | 파일 | 설명 |
| --- | --- | --- | --- |
| LLM | `fake` | `fake_llm.py`, `fake_responses.py` | 프롬프트의 `<task>`를 보고 규칙으로 답한다. `options.latency_ms`로 지연 흉내. 사전 리포트 · 질문과 면접 뒤 리포트는 fake 일 때 이 구현을 부르지 않고 `app/dsagent/fake_answers.py` 의 답을 쓴다(지연 흉내 · 호출 수 · `LLM_SERIAL` 이 걸리지 않는다) |
| LLM | `openai_compatible` | `openai_compatible.py` | langchain-openai의 `ChatOpenAI`. OpenAI 형식 API |
| LLM | `openai_http` | `openai_http.py` | 같은 형식을 httpx로 직접 부른다(openai SDK 불필요). 경로·인증 헤더·응답 위치를 options로 바꿀 수 있다 |
| STT | `fake` | `fake_stt.py` | 데모 대본(`app/demo/script.py`)을 청크마다 한 줄씩 |
| STT | `whisper_http` | `whisper_http.py` | OpenAI 형식 `/v1/audio/transcriptions` multipart. 경로·필드 이름·인증 헤더·응답 위치를 options로 바꿀 수 있다 |
| 임베딩 | `fake`, `openai_compatible` | `embedding.py` | 해시 임베딩(확인용), OpenAI 형식 `/embeddings` |

모든 LLM 구현은 LangChain `BaseChatModel`을 돌려주고(`chat_model()`), 그래프는 `LLMProvider.complete()`로 부른다.

## 대신 쓸 모델 (2026-11-29)

LLM 역할(`llm.fast`, `llm.quality`)마다 대신 쓸 모델을 하나 둘 수 있다(`fallback`). 키와 주소는 다른 모델과 같이 환경변수로만 준다(`.env` 에 적었으면 서버를 `--env-file .env` 로 띄운다). 화면이나 DB 에 두지 않는다.

- 넘어가는 때: 원래 모델이 재시도를 다 쓰고도 실패했을 때, 연속 3번 실패해 쉬는 동안(`cooldown_s`).
- **느려도 넘어간다**(면접 중의 꼬리 질문 · 다듬기 · 화자 판정은 늦게 오면 쓸모가 없다): 호출이 "그 호출의 제한 시간 × `slow_ratio`"(적어도 `slow_min_s` 초)보다 오래 걸린 것이 `slow_count` 번 이어지면 `slow_hold_s` 초 동안 대신 쓸 모델로 보낸다. 그 뒤 호출 하나가 원래 모델로 나가, 빠르면 돌아오고 또 느리면 바로 다시 넘어간다.
  - 기본값: `slow_ratio` 0.5, `slow_min_s` 2, `slow_count` 3, `slow_hold_s` 60. 지금의 제한 시간으로는 꼬리 질문 6초(`LIVE_FOLLOWUP_TIMEOUT_S` 12초의 절반), 다듬기 2초, 화자 판정 2초가 기준이다.
  - 값은 사내에서 원래 모델의 평소 속도를 보고 맞춘다: `PROVIDERS__LLM__FAST__FAILOVER__SLOW_RATIO=0.5` 처럼 역할마다 적는다. `SLOW_RATIO=0` 이면 느림으로는 넘어가지 않는다.
  - 걸린 시간에는 동시 호출 자리를 기다린 시간도 들어간다(모델이 밀려서 늦는 것도 느린 것으로 본다).
  - 면접 중의 실시간 호출은 `llm.fast` 역할을 쓴다. 실시간에서 넘어가게 하려면 `llm.fast` 에 대신 쓸 모델을 적어야 한다(`llm.quality` 에만 적으면 사전 리포트 · 평가 · 보고서만 넘어간다).
- 넘어가지 않는 때: 동시 호출 자리를 얻지 못했을 때(모델이 밀린 것), 모델은 답했는데 형식이 틀렸을 때(같은 모델로 다시 묻는다).
- 돌아오는 때: 쉬는 시간이 끝난 뒤의 시험 호출 하나가 원래 모델에서 성공하면.
- `fallback` 에 적지 않은 값(`max_concurrency`, `timeout_s`, `max_retries` 등)은 원래 모델의 값을 따른다. `options`(주소, 키의 환경변수 이름)는 따르지 않으므로 따로 적는다.
- 응답의 `model` 에는 그 답을 만든 모델의 이름이 들어간다. 넘어갈 때마다 로그에 한 줄 남는다.
- 아직 없는 것: 시스템 상태 화면에 "지금 대신 쓰는 모델로 돌고 있다"를 보여 주는 것(`/health` 의 `models` 는 설정의 모델만 보여 주고, 지금 넘어가 있는지는 싣지 않는다), 화면에서 모델을 고정하는 스위치.
- 대신 쓸 모델이 같은 프롬프트로 형식에 맞는 답을 내는지는 사내에서 확인해야 한다.

## 키 여러 개로 나눠 부르기 (2026-11-29)

사내 LLM 은 키마다 호출 제한이 있다. 키를 하나로 돌릴지 둘로 돌릴지는 환경변수로 고른다. 키 값은 환경변수에만 둔다.

```bash
# 키 하나(지금까지와 같다)
LLM_API_KEY=<키>

# 키 둘: 이름을 쉼표로 잇는다. 역할마다 따로 적는다
PROVIDERS__LLM__QUALITY__OPTIONS__API_KEY_ENVS=LLM_API_KEY,LLM_API_KEY_2
PROVIDERS__LLM__QUALITY__MAX_CONCURRENCY=1      # 키마다 동시에 부르는 수. 1 이면 키 둘로 동시에 2개
LLM_API_KEY=<키 1>
LLM_API_KEY_2=<키 2>
```

- 이름을 둘 이상 적으면 키마다 provider 를 하나씩 만들어 덜 바쁜 키로 보낸다(`app/providers/keypool.py`). 동시 호출 수 · 재시도 · 연속 실패 뒤 쉬기가 키마다 따로 돈다.
- 동시에 나가는 호출은 많아야 "키의 수 × `max_concurrency`" 다. 사내 제한에 맞추려면 `max_concurrency` 를 같이 본다(기본은 `llm.quality` 4, `llm.fast` 16).
- 사내 LLM 은 동시에 부르면 잠긴다(2026-12-24). 역할 · 키 · 서버를 통틀어 한 번에 하나만(또는 키마다 하나만) 부르게 하는 것은 `max_concurrency` 가 아니라 `LLM_SERIAL` · `LLM_SERIAL_PER` 이다(`app/providers/serial.py`, [concurrency.md](concurrency.md) 2장).
- 연속 실패로 쉬는 키로는 보내지 않는다. 429 를 받은 키는 쉴 시간(`Retry-After` 나 5 · 10 · 20초)이 지날 때까지 뒤로 미룬다. 한 키로 간 호출이 실패해도 그 호출을 다른 키로 다시 보내지는 않는다.
- 백엔드가 동시에 만드는 수(`app.jobs.generation-parallel` · `app.briefing.night.parallel`)를 키의 수와 같게 맞춘다(키 둘이면 2). `LLM_SERIAL` 을 켰으면 1 로 둔다(`LLM_SERIAL_PER=key` 일 때만 키의 수).
- 대신 쓸 모델(`fallback`)은 `options` 를 따르지 않으므로 키를 따로 적는다. 키를 여러 개 쓰려면 `fallback.options.api_key_envs` 에 적는다.
- 키를 나눠 쓰는 것이 사내 정책으로 허용되는지는 Hub 담당에게 확인한다(공통 문서 `05-open-questions.md` 64번).

## 3. 설정 방법

YAML을 고치거나 환경변수로 덮어쓴다(`.env` 에 적기만 해서는 읽히지 않는다. 서버를 `--env-file .env` 로 띄운다). 환경변수 이름은 `PROVIDERS__<종류>__<역할>__<키>[__<하위 키>]`이고 값은 YAML 규칙으로 읽는다(숫자·불리언 인식).

```bash
# 사내 LLM (OpenAI 형식)
PROVIDERS__LLM__FAST__IMPL=openai_compatible          # 또는 openai_http
PROVIDERS__LLM__FAST__MODEL=<모델 이름>
PROVIDERS__LLM__FAST__OPTIONS__BASE_URL=http://<host>/v1
PROVIDERS__LLM__QUALITY__IMPL=openai_compatible
PROVIDERS__LLM__QUALITY__MODEL=<모델 이름>
PROVIDERS__LLM__QUALITY__OPTIONS__BASE_URL=http://<host>/v1
LLM_API_KEY=<키>

# 대신 쓸 모델(선택. LLM 역할마다). 원래 모델이 재시도를 다 쓰고도 실패하거나 연속 실패로 쉬는 동안 이 모델로 보낸다
PROVIDERS__LLM__FAST__FALLBACK__IMPL=openai_compatible
PROVIDERS__LLM__FAST__FALLBACK__MODEL=<대신 쓸 모델 이름>
PROVIDERS__LLM__FAST__FALLBACK__OPTIONS__BASE_URL=http://<다른 host>/v1
PROVIDERS__LLM__FAST__FALLBACK__OPTIONS__API_KEY_ENV=LLM_FALLBACK_API_KEY
PROVIDERS__LLM__QUALITY__FALLBACK__IMPL=openai_compatible
PROVIDERS__LLM__QUALITY__FALLBACK__MODEL=<대신 쓸 모델 이름>
PROVIDERS__LLM__QUALITY__FALLBACK__OPTIONS__BASE_URL=http://<다른 host>/v1
PROVIDERS__LLM__QUALITY__FALLBACK__OPTIONS__API_KEY_ENV=LLM_FALLBACK_API_KEY
LLM_FALLBACK_API_KEY=<키>

# Whisper (DS API Hub)
PROVIDERS__STT__LIVE__IMPL=whisper_http
PROVIDERS__STT__LIVE__MODEL=whisper-large-v3
PROVIDERS__STT__LIVE__OPTIONS__BASE_URL=http://<host>
PROVIDERS__STT__POST__IMPL=whisper_http
PROVIDERS__STT__POST__MODEL=whisper-large-v3
PROVIDERS__STT__POST__OPTIONS__BASE_URL=http://<host>
STT_API_KEY=<키>
```

키는 환경변수에만 둔다. YAML에는 변수 이름(`options.api_key_env`)만 쓴다.
YAML의 역할 키에 오타가 있으면 시작할 때 오류가 난다(모르는 키 거부).

### `openai_compatible` / `openai_http` options

| 키 | 기본 | 설명 |
| --- | --- | --- |
| `base_url` | (필수) | 예: `http://llm.internal/v1` |
| `api_key_env` | `LLM_API_KEY` | 키가 든 환경변수 이름 |
| `headers` | - | 요청마다 붙일 헤더 |
| `temperature` | `0.2` | |
| `max_tokens` | - | |
| `extra_body` | - | 게이트웨이가 요구하는 추가 본문 |
| `path` (`openai_http`만) | `/chat/completions` | |
| `auth_header`, `auth_prefix` (`openai_http`만) | `Authorization`, `Bearer ` | |
| `response_text_path` (`openai_http`만) | `choices.0.message.content` | 응답에서 글자가 있는 위치 |
| `verify_ssl` (`openai_http`만) | `true` | 사설 인증서면 `false` 또는 CA 파일 경로 |

### `whisper_http` options

| 키 | 기본 | 설명 |
| --- | --- | --- |
| `base_url` | (필수) | |
| `path` | `/v1/audio/transcriptions` | |
| `api_key_env` | `STT_API_KEY` | |
| `auth_header`, `auth_prefix` | `Authorization`, `Bearer ` | |
| `headers` | - | 추가 헤더 |
| `file_field`, `model_field`, `language_field`, `prompt_field` | `file`, `model`, `language`, `prompt` | multipart 필드 이름. 빈 문자열이면 보내지 않는다(`file_field` 제외) |
| `extra_fields` | - | 그대로 보낼 필드. 예: `{response_format: json, temperature: 0}` |
| `response_text_path` | `text` | 응답 JSON에서 글자가 있는 위치(점으로 구분). 응답이 글자 그대로면 그대로 쓴다 |
| `drop_phrases` | 유튜브 맺음말 3종 | 무음에서 Whisper가 지어내는 문장. 결과가 이것과 같으면 빈 글자로 본다 |
| `verify_ssl` | `true` | |

보내는 오디오는 청크마다 WAV 한 개다(PCM16, 16kHz, 모노, 최대 15초·사후 28초).

## 4. DS API Hub Whisper를 붙일 때

**실제 규격을 확인하지 못했다.** OpenAI 형식이라고 가정하고 만들었고, 다른 부분은 아래 순서로 맞춘다.

1. Hub 문서에서 확인한다: 주소와 경로, 인증 방식(헤더 이름·형식), 요청이 multipart인지 JSON(base64)인지, 필드 이름, 응답 JSON 모양, 받는 오디오 형식(WAV/PCM, 표본화율), 한 요청의 최대 길이·크기, 동시 요청 한도, 응답 시간.
2. multipart이고 이름만 다르면 → `options`만 바꾼다(코드 수정 없음).
3. 본문이 JSON(base64)이거나 응답이 비동기(작업 id를 받고 조회)면 → **`app/providers/whisper_http.py` 한 파일만** 고친다: `_build_request`(요청 만들기), `_extract_text`(응답에서 글자 꺼내기), 필요하면 `_transcribe`. 인터페이스(`SttRequest` → `SttResult`)는 그대로 둔다.
4. 확인한다.

| 확인 항목 | 방법 | 맞추는 곳 |
| --- | --- | --- |
| 한국어로 전사되는가 | `ws_demo_client.py` 대신 실제 마이크(프론트)로 | `language_field`, `extra_fields` |
| 청크 하나(10초)의 응답 시간 | 로그의 지연, `/internal/v1/stats` | `stt.live.timeout_s`, [concurrency.md](concurrency.md)의 계산 |
| 동시 요청 한도 | Hub 담당 확인 | `stt.live.max_concurrency`, `stt.post.max_concurrency` |
| 고유명사 힌트(`prompt`)를 받는가 | 직무 용어가 든 문장으로 | `prompt_field`(안 받으면 빈 문자열) |
| 무음·잡음에서 지어내는 문장 | 조용한 방에서 1분 | `drop_phrases`, `AUDIO_VAD_THRESHOLD_DB` |
| 문장 부호가 붙는가 | 결과 확인 | 안 붙으면 다듬기에 더 의존한다. 질문 매칭의 문장 분리는 부호가 있을 때만 동작한다 |
| 28초 청크를 받는가 | 사후 STT 실행 | `AUDIO_POST_MAX_CHUNK_MS` |
| 화자 정보를 주는가 | 응답 확인 | 준다면 `ChannelJudge`에 연결할 수 있다([speaker-separation.md](speaker-separation.md)) |

## 5. 사내 LLM을 붙일 때

| 확인 항목 | 맞추는 곳 |
| --- | --- |
| OpenAI 형식 `/chat/completions`인가, 경로가 다른가 | `openai_http`의 `path` |
| 인증 헤더 형식 | `auth_header`, `auth_prefix`, `headers` |
| system 메시지를 받는가 | 안 받으면 `openai_http.py`의 `_payload`에서 system을 user 앞에 합친다 |
| 응답 시간(다듬기 한 문장, 보고서 한 건) | `llm.fast.timeout_s`, `LIVE_REFINE_TIMEOUT_S`, 백엔드의 호출 제한 시간 |
| 동시 요청 한도 | `max_concurrency` |
| 문맥 길이 | 60분 면접 전사 전체를 한 번에 넣는다(나누지 않는다). 안 들어가면 `app/graphs/report.py`, `evaluation.py`에 나누는 단계가 필요하다([open-questions.md](open-questions.md)) |
| JSON을 잘 지키는가 | `call_structured`가 검증하고 한 번 다시 시킨다. 자주 실패하면 프롬프트를 고치거나 `extra_body`로 JSON 모드를 켠다 |
| 추론 과정(thinking)을 본문에 섞어 내는가 | JSON 추출은 첫 JSON 객체를 찾으므로 대개 통과한다. 다듬기는 글 전체를 쓰므로 섞이면 안 된다(`refine` 그래프의 길이 검사에서 걸러져 raw가 쓰인다) |

붙인 뒤에는 `python scripts/eval_speaker.py`를 다시 돌린다. `llm.fast`가 fake가 아니면 LLM 화자 판정(⑤)까지 포함해 잰다.

## 6. 새 구현을 더할 때

`.opencode/skills/add-provider/SKILL.md`를 따른다. 요약: 파일 하나 + `app/providers/registry.py`의 표 한 줄 + 테스트.

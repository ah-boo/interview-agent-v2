# app/dsagent: 새 Agent 에서 들여온 코드

사내 다른 팀이 만든 새 Agent(dsinterview-agent)의 코드를 **원본 모양 그대로** 들여온 폴더다.
지금 들여온 것은 신입과 경력의 사전 리포트 · 질문이다(API 명세 18장. 경력은 18.5, 2026-12-24 더함). 경력의 면접 중(실시간)은 이 폴더로 들여오지 않고 우리 면접 방(`app/live/`)에 내용만 얹었다(2026-12-24. 아래 "원본에서 들여오지 않은 것"). 면접 뒤 리포트도 통째로 옮기지 않고 우리 리포트 그래프(`app/graphs/report.py`)가 이 폴더의 모델 호출 · 프롬프트 읽기를 쓴다(2026-12-25).

## 흐름

```
백엔드 ─ POST /new_grad/... · /experienced/... (지원자 pk 와 유형. 다시 만들기 · 페르소나 판은 지금의 질문도) ─> routes/ ─> graphs/
   ^                                                                        │
   └── GET /internal/v1/... (지원자 · 질문 유형 · JD · 생성 설정 · 페르소나 · 프롬프트) ──┘  backend.py
                                                                            │
        프롬프트(저장소 맨 위 prompts/ 폴더) ─> llm.generate() ─> 코드로 검수 ─> 응답
```

2026-12-24 에 지운 옛 경로(`/internal/v1/briefings`)와 방향이 반대다. 옛 경로는 백엔드가 자료를 모아 보냈다.

## 파일

| 파일 | 출처 | 고칠 때 |
| --- | --- | --- |
| `config.py` `domain.py` `errors.py` `backend.py` `mock_backend.py` `prompts.py` `graphs/` `routes/new_grad.py` `schemas/` | 원본 그대로. import 의 `app.` 만 `app.dsagent.` 으로 바꿨다 | 여기서 고치지 않는다. `scripts/sync_dsagent.py` 로 다시 받는다. **예외 두 파일(2026-12-28 사용자 결정)**: `graphs/new_grad/pre_question.py`(② · ③ 단계가 `per_type.py` 를 부른다)와 `schemas/api.py`(`QuestionShortage` 와 신입 질문 응답의 `shortages`)는 여기서 고쳤다. 다시 받으면 덮어써지므로 그 두 곳을 다시 적용한다(안 하면 `tests/test_dsagent_new_grad.py` 의 유형별 질문 수 테스트가 실패한다). **2026-12-29**: `schemas/backend_data.py` 의 `GenerationSetting.max_questions` 위 끝을 10 → 20 으로 고쳤다(고객 요청: 경력 질문 20개까지. 신입은 백엔드가 10까지만 보낸다). 다시 받으면 이것도 다시 적용한다(안 하면 `tests/test_dsagent_experienced.py` 의 질문 수 범위 테스트가 실패한다) |
| 저장소 맨 위 `prompts/` | 원본의 프롬프트 파일 그대로. `evaluation_overview/`(면접 뒤 리포트의 총평. 2026-12-25)와 `career_summary/`(사전 리포트의 학력 · 경력 요약. 2026-12-27), `question/NEW_GRAD/`(신입 질문: 유형마다 설정한 수만큼. 2026-12-28) 셋만 우리가 썼다 | 위와 같다. 우리가 쓴 셋은 여기서 고친다(백엔드의 `db/prompt/prompts-ours.json` 도 함께) |
| `__init__.py` | 우리가 씀 | 이 서버의 설정 · 모델 · 블라인드 필터를 잇는다(`connect()`) |
| `prompt_guard.py` | 우리가 씀 | 프롬프트 표의 글을 안전하게 쓴다: 틀에 값만 넘기기, 샌드박스, 틀린 줄 건너뛰기, 오류면 파일로. `llm.py` 가 `prompts.render` 대신 이것을 부른다 |
| `blind_guard.py` | 우리가 씀(2026-12-29) | 지원자 자료가 들어오는 문의 블라인드: 원본의 `backend.get_applicant` 를 바꿔 끼워 금지 칸을 지우고 금지 항목이 든 문장을 가린 뒤 그래프에 준다 |
| `llm.py` | 원본의 `app/llm.py` 를 다시 씀 | 모델 호출만 한다(프롬프트 고르기 → 모델 부르기 → 답 모양 검증). 아래 "원본과 다른 점" |
| `routes/auth.py` | 원본의 `app/routes/auth.py` 를 다시 씀 | 이 서버의 서버 사이 키로 늘 확인한다 |
| `routes/experienced.py` | 원본의 `app/routes/experienced.py` 에서 면접 전 다섯 경로만 옮겨 적음 | 원본은 면접 뒤 리포트까지 한 파일이다. 면접 뒤 리포트의 경로는 들여오지 않았다: 백엔드는 지금처럼 `POST /internal/v1/reports` 를 부른다(API 명세 4.3 · 18.6) |
| `career_summary.py` | 우리가 씀(원본에 없는 작업. 2026-12-27) | 학력 · 경력 요약: `POST /new_grad/career_summary` · `/experienced/career_summary`(API 명세 18.7). 지원자 조회 하나만 읽고 LLM 을 한 번 부른다(「앞선 기술면접 결과」 항목은 빼고 보낸다). 답의 모양과 경로가 이 파일에 함께 있다. 이 경로가 있는 Agent 를 백엔드보다 먼저 배포한다 |
| `per_type.py` | 우리가 씀(2026-12-28) | 신입 질문을 질문 유형마다 설정한 수만큼 만든다: 유형마다 그 수에서 자르고, 모자란 유형을 AI 가 적은 이유와 함께 돌려준다(API 명세 18.2 `shortages`). 원본은 전체에서 그 수만큼 우선순위가 높은 유형부터 채우고, 경력은 그대로 그 방식이다. 프롬프트는 신입 전용 `prompts/question/NEW_GRAD/default.md`(우리가 씀. 백엔드의 `db/prompt/prompts-ours.json` 에도 같은 글) |
| `fake_answers.py` | 원본의 `tests/fakes.py` 에서 가져옴. 면접 뒤 리포트의 두 답(`evaluation_overview` · `evaluation_report`)과 `career_summary` 는 우리가 더했다 | fake 모델일 때의 답 |

폴더 밖에서 잇는 곳: `app/main.py`(라우터 등록), `app/container.py`(`connect()` 호출), `app/api/errors.py`(오류를 `{code, message, details}` 로), `app/api/internal.py`(`X-API-Key` 도 받는 키 검사).

원본에서 들여오지 않은 것: 경력의 면접 중 · 면접 뒤(`graphs/experienced/live_turn.py` · `evaluation_report.py`, 실시간 `live/`, `stt.py`, `jobs.py`)와 그 프롬프트, `main.py`, `routes/admin.py`, 테스트. 면접 중은 통째로 옮기지 않고 우리 면접 방(`app/live/`)에 내용만 얹었다(2026-12-24. API 명세 18.6): 준비된 질문이 물어지면 면접 전에 만든 예상 꼬리 질문을 모델 없이 먼저 추천하고, 답을 듣고 만드는 꼬리 질문의 입력에 지금 질문과 확인할 점을 넣는다(`docs/architecture.md` 4장, `docs/prompts.md`). 얹지 않은 것: 면접 중 호출을 다른 호출보다 앞세우기, 질문 맞추기를 AI 로 하기, 원본의 면접 중 프롬프트(`live_refine` 등). 면접 뒤 리포트도 프롬프트(`evaluation_report`)와 입력만 우리 리포트 그래프(`app/graphs/report.py`)에 얹었다(2026-12-25).

경력이 신입과 다른 것: 사전 리포트는 요청에서 받은 면접 종류 하나만 만든다. 질문에는 첫 질문 지수(`first_question_index`)가 붙고 AI 를 한 번 더 부른다. 지수가 질문 하나라도 빠지면 그 호출 전체가 502 `INVALID_LLM_OUTPUT` 이고 백엔드가 다시 시도한다.

## 원본과 다른 점

- **모델 호출**: 원본은 `.env` 의 `LLM_*` 로 모델에 직접 붙고 JSON 스키마를 강제한다. 여기서는 이 레포의 provider(`config/providers.yaml`)로 부르고, 지시문 끝에 JSON 스키마를 붙인 뒤 받은 글을 검증한다. 동시 실행 제한 · 제한 시간 · 다시 시도 · 대체 모델은 provider 의 것이다. 그래프가 모델을 동시에 요청하는 것(`asyncio.gather`, `Send`)은 원본 그대로 두고, 사내처럼 동시에 부르면 안 되는 곳에서는 provider 의 문(`LLM_SERIAL`, `app/providers/serial.py`)이 하나씩 내보낸다.
- **호출부에는 규칙 · 블라인드를 두지 않는다(2026-12-29 사용자 결정)**: `llm.py` 는 호출부라 규칙 · 제약 · 자료 거르기를 두지 않는다. 지시문에 코드가 붙이는 것은 답의 모양(JSON 스키마)뿐이다. 그 전에 여기서 하던 것은 성격대로 다른 자리에 둔다.
  - **다시 넣은 것 — 들어오는 자료의 블라인드**: `blind_guard.py` 가 지원자 조회(`backend.get_applicant`)를 바꿔 끼워, 금지 칸(`config/blind_rules.yaml` 의 `profile_keys`)을 지우고 프로필 · 첨부 글에서 금지 항목이 든 문장을 가린다. 가리고 나니 가린 표시만 남은 값(그래서 비게 된 줄 · 묶음)은 싣지 않는다. 사전 리포트 · 질문 · 다시 만들기 · 학력 경력 요약이 모두 이 조회 하나로 지원자를 읽는다.
  - **넣지 않기로 한 것 — 결과 검사**: 모델이 쓴 글에서 금지 항목이 든 항목을 빼던 것. 들어오는 자료를 가리고 프롬프트에 금지 주제를 쓰지 말라는 문장이 있어 우선 두지 않는다. 사내 실제 자료로 만든 질문을 `/internal/v1/blind/check` 에 넣어 걸리는 것이 나오면 그때 정한다.
  - **그대로 두기로 한 것 — 지원자 pk**: 접수번호가 든 지원자 pk 는 빼지 않는다(2026-12-29 사용자 결정). 프롬프트가 `applicant` · `jd` 를 통째로 찍어 AI 지시문에 들어간다. 번호만으로는 사람을 알 수 없고 블라인드 항목이 아니다. 막아야 하게 되면 `prompt_guard.py` 가 틀에 값을 넘기는 자리에서 뺀다.
  - **백엔드로 옮긴 것(2026-12-29 사용자 결정: 규칙을 다시 붙이지 않고 자료를 만드는 쪽에서 고친다)**: 개월 수를 몇 년 몇 개월로 바꾸기 · 0 인 계산값은 `없음` 으로 싣기 · `Y` · `N` 을 사람 말로 바꾸기 · 가린 자리를 괄호 없는 말(`학교` 등)로 넣고 그 말만 남은 항목(그래서 비게 된 줄 · 묶음)은 싣지 않기(backend `agentconfig.service.ApplicantSources` · `ProfileMask`, API 명세 4.1). Agent 는 받은 값을 그대로 쓴다.
  - **아직 자리가 없는 것**: 늘 붙이던 규칙(자료 안의 지시 따르지 않기 · 직무와 무관한 개인 사항 쓰지 않기), 빈 JD 다루기(`NO_JD`. 자료만으로는 못 고친다: 백엔드는 이름만 보내는데 프롬프트가 빈 칸째 찍는다), 병역이 낀 최대 공백 기간 읽는 법(`GAP`)(`docs/open-questions.md`).
- **오류 메시지 · 로그**: 모델의 답이나 지원자 자료를 싣지 않는다(메시지는 백엔드에 실패 사유로 남는다). 다만 지원자 pk 는 들어갈 수 있다: 백엔드 조회가 실패했을 때의 조회 경로, `NO_INTERVIEW_TYPE` 의 메시지(원본 그대로).
- **키 검사**: 키가 비어 있어도 건너뛰지 않는다. `X-API-Key` 와 `X-Internal-Key` 를 모두 받는다.
- **오류 모양**: 이 서버의 형식 `{code, message, details}` 다. 요청 모양이 틀리면 422 가 아니라 400 `VALIDATION_FAILED` 다.
- **설정**: `config.py` 의 값을 따로 채우지 않는다. 백엔드 주소 · 키 · mock 여부는 이 서버의 값(`BACKEND_BASE_URL`, `INTERNAL_API_KEY`, `BACKEND_MODE`)에 맞춘다. `BACKEND_MODE=fake` 면 `mock_backend.py` 의 예시 자료(신입 `A-NEW-001`, 경력 `A-EXP-001`)를 쓴다. 조회 제한 시간은 `config.py` 의 값(10초)이고 `.env` 의 `BACKEND_TIMEOUT_SEC` 로 바꾼다(이 서버의 `BACKEND_TIMEOUT_S` 와 다른 값이다). 조회 주소 앞의 `/internal/v1` 은 `BACKEND_API_PREFIX` 다. `config.py` 의 `LLM_*` · `STT_*` · `SERVICE_API_KEY` · `USE_MOCK_BACKEND` 는 쓰이지 않는다.
- **프롬프트 조회**: 원본대로 백엔드의 `GET /internal/v1/prompts/{작업}` 을 먼저 묻고 없으면 파일을 쓴다(2026-12-24 켬. `BACKEND_PROMPT_SOURCE`, 기본 `backend`). 원본의 채우기(`prompts.fill`)는 샌드박스 없는 Jinja 이고 그래프가 값을 객체째 넘긴다. 그래서 `prompt_guard.py` 가 틀(`prompts._jinja`)을 샌드박스로, 조회(`backend.get_prompts`)를 틀린 줄을 건너뛰는 것으로 바꿔 끼우고, 틀에는 값만 넘긴다. `prompts.py` · `backend.py` 는 고치지 않았다. **새 판을 받을 때**: 프롬프트 파일이 객체의 기능을 부르면(`{{ x.model_dump() }}` 등) 채우다 오류가 난다. 칸 읽기 · `to_json` · `if` · `for` 만 쓴다. 원본의 `POST /prompts/refresh`(기억해 둔 것 지우기)는 들여오지 않았다: 고치는 화면이 없고 60초 뒤에는 반영된다.

## 새 판을 받을 때

```bash
.venv/Scripts/python scripts/sync_dsagent.py <새 Agent 폴더>
.venv/Scripts/python -m pytest
```

원본의 `app/llm.py` · `app/routes/auth.py` · `app/routes/experienced.py` · `tests/fakes.py` 가 바뀌었으면 사람이 보고 우리 파일에 옮긴다.
범위를 넓힐 때는 스크립트의 파일 목록과 `fake_answers.py` 에 더한다.

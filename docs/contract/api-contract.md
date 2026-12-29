# API 명세 (세 레포 공통)

> 다루는 것: 프론트 ↔ 백엔드 REST, 프론트 ↔ Agent WebSocket, 백엔드 ↔ Agent 내부 API.
>
> 이 파일이 원본이다. 각 레포의 `docs/contract/api-contract.md`는 이 파일의 복사본이며, API 명세를 바꿀 때는 세 레포에 같은 내용을 같은 날 반영한다(절차는 [06-collaboration.md](06-collaboration.md)).

## 0. 한눈에

```
브라우저(Vue) ──REST /api/v1 (JWT)──────────────▶ 백엔드(Spring)  ── JPA ──▶ Oracle
     │                                              │  ▲
     │                                  내부 REST   │  │ 내부 REST (콜백)
     │                              X-Internal-Key  ▼  │
     └──WebSocket /ws/v1/rooms/{id} (입장권)────▶ Agent(FastAPI) ──▶ 사내 LLM / Whisper
                                                     │
                                                   Redis (방 상태, 이벤트 중계)
```

| 구간 | 프로토콜 | 인증 | 기본 주소(로컬) |
| --- | --- | --- | --- |
| 프론트 → 백엔드 | REST JSON | `Authorization: Bearer <accessToken>` | `http://localhost:8080/api/v1` |
| 프론트 → Agent | WebSocket | 백엔드가 발급한 방 입장권(ticket) | `ws://localhost:8000/ws/v1/rooms/{roomId}` |
| 백엔드 → Agent | REST JSON | `X-Internal-Key` | `http://localhost:8000/internal/v1` |
| Agent → 백엔드 | REST JSON | `X-Internal-Key` | `http://localhost:8080/internal/v1` |

신입 · 경력의 사전 리포트 · 질문은 새 Agent 의 약속(18장)을 따른다(2026-12-24). 그 경로만 헤더가 `X-API-Key`, 본문이 snake_case 다.

역할 원칙:

- **백엔드가 기록의 주인이다.** DB에 쓰는 것은 백엔드뿐이다. Agent는 DB에 닿지 않는다.
- **Agent는 AI만 한다.** 요약·질문·채점·보고서 API는 입력을 받아 결과를 돌려주는 순수 함수처럼 동작한다(상태 없음). 사전 리포트 · 질문(18장)은 만드는 동안 백엔드 조회(18.3)로 자료를 읽지만 기억하는 것은 없다. 실시간 방만 상태가 있고, 그 상태는 Redis에 둔다.
- 오래 걸리는 AI 작업(사전 리포트 · 질문 만들기, 면접 뒤의 AI 리포트)은 백엔드가 그 기능의 표에 상태를 두고 스스로 돌린다(다시 시도 포함). 프론트는 그 화면의 응답에서 상태를 읽는다(10 · 11 · 12 · 17장).

## 1. 공통 규칙

- JSON 필드는 camelCase. 시각은 ISO-8601 오프셋 포함(`2026-11-13T14:00:00+09:00`). 새 DB 설계의 표는 id 가 글자다(머리글자 3 + 날짜 8자리 + 번호 8자리. 예: 경력 면접 `EIV…`, 면접 방 `ERM…`, 질문 `EQI…`, 꼬리 질문 추천 `EFR…`, 받아 적은 말 `EUT…`). 그 밖의 표(사용자 등)는 숫자(Long)다.
- 목록 응답은 `{ "items": [...], "page": 0, "size": 20, "total": 132 }`. 페이지가 없는 목록은 `{ "items": [...] }`.
- 오류 응답(모든 구간 공통):

```json
{ "code": "CANDIDATE_NOT_FOUND", "message": "면접자를 찾을 수 없습니다.", "details": {} }
```

| HTTP | 쓰는 경우 |
| --- | --- |
| 400 | 입력 형식 오류 (`VALIDATION_FAILED`) |
| 401 | 토큰 없음·만료 (`UNAUTHORIZED`, `TOKEN_EXPIRED`) |
| 403 | 권한 없음 (`FORBIDDEN`) |
| 404 | 대상 없음 (`*_NOT_FOUND`) |
| 409 | 상태 충돌 (`ROOM_ALREADY_LIVE`, `INTERVIEW_ALREADY_EXISTS` 등) |
| 502 | Agent·모델 호출 실패 (`AGENT_UNAVAILABLE`, `MODEL_FAILED`) |

### 열거형

| 이름 | 값 |
| --- | --- |
| `Track` | `NEW_GRAD`(신입), `EXPERIENCED`(경력) |
| `InterviewType` | `JOB`(직무), `PERSONALITY`(인성). 신입도 경력도 면접은 이 두 가지다(2026-11-18 확인. `PT`와 `PORTFOLIO`는 없앴다). Agent 와 주고받는 값(4 · 5 · 15 · 18장)은 늘 이 둘이고, 신입의 면접 종류 코드도 이 값 그대로다(`JOB` 기술면접 · `PERSONALITY` 임원면접). **경력의 면접 종류 코드는 따로다(2026-12-24 사용자 결정): `TECH`(기술면접) · `HR`(HR면접).** 프론트 ↔ 백엔드(7 · 11 · 12 · 17장)의 `interviewType`, 채용 시스템이 주는 면접 종류 코드, DB 에 저장하는 값이 경력에서는 이 코드다. 백엔드가 Agent 로 보낼 때만 `TECH` → `JOB`, `HR` → `PERSONALITY` 로 바꾸고, Agent 는 `TECH` · `HR` 을 알지 못한다 |
| `InterviewMode` | `OFFLINE`(대면), `ONLINE`(화상) |
| `RoomStatus` | `CREATED`, `LIVE`, `ENDED` |
| `Speaker` | `INTERVIEWER`, `CANDIDATE`, `UNKNOWN` |
| `SpeakerMethod` | `MANUAL`(면접관이 지정), `QUESTION_MATCH`(질문 유사도), `RULE`(말투·문형 규칙), `LLM`(문맥 판정), `CHANNEL`(마이크·트랙 분리), `NONE`(판정하지 못함. 2026-12-06: 정한 값이 아니다. 저장할 때는 비우고, 화면은 방법을 붙이지 않는다) |
| `QuestionSource` | `QUESTION_TYPE`(에이전트의 질문 유형으로 만든 준비된 질문. 17장), `FOLLOW_UP`(예상 꼬리 질문 · 채택한 답변 추천). `JD` · `RESUME` · `BANK` · `MANUAL` 은 없앤 예전 면접(2.6)의 값이라 17장의 질문에는 나오지 않는다 |
| `ReportBasis` | `LIVE`(실시간 전사 기반 초안), `REFINED`(사후 STT 보정본 기반) |
| `ReportDetail` | `BRIEF`(신입), `DETAILED`(경력) |
| `UserRole` | `ADMIN`, `INTERVIEWER` |
| `ApplicantType` | 면접자 유형의 코드. 프로그램에 고정한 일곱 가지다(2026-12-15. 코드 관리를 없앴다. 16장) — 신입: `SCHOLARSHIP`(장학생), `OPEN`(공채), `INTERN`(인턴). 경력: `CAREER`(기업경력), `PHD`(신입박사), `CAREER_MASTER`(기업경력+석사), `CAREER_PHD`(기업경력+박사). 받는 쪽은 모르는 코드가 와도 죽지 않는다. 모르면 null. **경력의 넷은 지원자에게 붙는 유형(화면 표시용)이고, 에이전트 유형은 둘뿐이다(2026-12-29 고객 요청. 7장)**: `PHD` = 신입박사(석사), `CAREER` = 기업체 |
| `ServiceStatus` | `OK`, `DEGRADED`(느리거나 일부 실패), `DOWN` |

## 2. 프론트 → 백엔드 (`/api/v1`)

### 2.1 인증

- **직원 ID(2026-12-18)**: 필드 이름 `employeeNo`(주소의 `{employeeNo}` 포함)는 그대로 두지만 값은 **녹스아이디**다. 사내 시스템이 계정을 녹스아이디로 넘겨, 서버는 사내 `USERS.KNOX_ID` 로 사람을 찾는다(재직 · 휴직자만. 퇴직자는 없는 사람이다. 2026-12-19). **계정을 저장할 때는 밖에서 받은 글자(채용 시스템 · 올린 파일 · 설정)를 그대로 넣지 않고 USERS 에서 찾은 녹스아이디(USERS 의 값)만 넣는다. 이름 · 부서 · 메일은 저장하지 않고 그 ID 로 USERS 에서 읽는다(2026-12-19 사용자 규칙).** 화면 글자는 "Knox ID" 다. 지원자 번호(`applicantNo` · `applicantId`)는 그대로다.

| 메서드 | 경로 | 설명 |
| --- | --- | --- |
| POST | `/auth/dev-login` | **local 프로파일 전용.** `{ "employeeNo": "E1001" }` → 토큰 |
| GET | `/auth/sso/login` | **ad 프로파일.** AD SSO로 보냄 (자리만 있음) |
| POST | `/auth/refresh` | `{ "refreshToken" }` → 새 토큰 |
| POST | `/auth/logout` | refresh 토큰 폐기 |
| GET | `/me` | 로그인한 사용자 |

```json
// 토큰 응답
{ "accessToken": "...", "refreshToken": "...", "expiresIn": 1800,
  "user": { "kind": "USER", "employeeNo": "E1001", "name": "김서연", "department": "People팀", "role": "ADMIN", "adminVia": "PERSON",
            "hasGrant": false, "roleAt": "...", "roleBy": null, "grant": null } }   // user 는 8.2 의 User(me 없음)
```

- (2026-12-06) 로그인 · 토큰은 사람을 **녹스아이디**로 가리킨다(2026-12-18. 필드 이름은 `employeeNo` 그대로). 들어오려면 사내 사람 정보(`USERS.KNOX_ID`, 재직 · 휴직자만. 2026-12-19)에 있어야 하고(없으면 401 `UNAUTHORIZED` "등록되지 않은 계정입니다." 2026-12-19), 지금 쓸 수 있는 권한 줄(개인 관리자 · 부서 관리자 · 면접위원)이 있어야 한다(없으면 403 `GRANT_NONE`. 8.3). `dev-login` 의 값은 앞뒤 빈칸만 빼고 대소문자는 바꾸지 않는다(찾을 때 대소문자를 가리지 않고, 토큰은 `USERS` 의 값으로 만든다). refresh 토큰도 녹스아이디로 이어지고, access 토큰(JWT)의 `sub` 가 녹스아이디다(토큰 안은 서버만 읽는다). 응답 `user` 는 8.2 의 `User` 와 같은 모양이다(2026-12-06. 숫자 `id` · `jobCodes` 를 뺐다).

### 2.2 채용(공고)과 직무

> **없앴다(2026-12-06).** 옛 면접 표(`IV_INTERVIEW` · `IV_CANDIDATE` · `IV_ROOM` 등)와 함께 이 절의 경로를 모두 없앴다. 채용은 신입의 채용 시즌(10.4), 경력의 불러오기(11장)로 바뀌었다.

### 2.3 면접자 업로드와 목록

> **없앴다(2026-12-06).** 옛 면접 표(`IV_INTERVIEW` · `IV_CANDIDATE` · `IV_ROOM` 등)와 함께 이 절의 경로를 모두 없앴다. 지원자는 신입의 지원자 파일(10장), 경력의 불러오기(11장)로 들어온다.

### 2.4 면접관 매칭

> **없앴다(2026-12-06).** 옛 면접 표(`IV_INTERVIEW` · `IV_CANDIDATE` · `IV_ROOM` 등)와 함께 이 절의 경로를 모두 없앴다. 면접위원은 신입의 면접 일정 파일(10장), 경력의 면접 일정(11장)에서 온다.

### 2.5 면접

> **없앴다(2026-12-06).** 옛 면접 표(`IV_INTERVIEW` · `IV_CANDIDATE` · `IV_ROOM` 등)와 함께 이 절의 경로를 모두 없앴다. 경력 면접은 면접 키(`EIV…`. 11장의 `interviewId`)로 가리키고 면접 방은 17장이다. 신입은 조 면접(12.1)이다. 면접마다 페르소나를 고르는 `PUT /interviews/{id}/persona` 도 없앴다.

### 2.6 사전 리포트(브리핑)와 질문

> **없앴다(2026-12-06).** 옛 면접 표(`IV_INTERVIEW` · `IV_CANDIDATE` · `IV_ROOM` 등)와 함께 이 절의 경로를 모두 없앴다. 사전 리포트와 질문은 신입(10장) · 경력(11장)의 화면이 보여 주고, 면접 방의 질문 목록과 물었음 표시는 17장이다. 질문 피드백(`/interviews/{id}/question-feedback`)과 질문 직접 추가(`POST /interviews/{id}/questions`)는 다시 만들지 않았다.

### 2.7 면접 방

> **없앴다(2026-12-06).** 옛 면접 표(`IV_INTERVIEW` · `IV_CANDIDATE` · `IV_ROOM` 등)와 함께 이 절의 경로를 모두 없앴다. 경력 면접 방은 같은 경로를 글자 id 로 다시 만들었다(17장). 신입은 실시간 기능을 쓰지 않아 면접 방이 없다.

### 2.8 평가와 보고서

> **없앴다(2026-12-06).** 옛 면접 표(`IV_INTERVIEW` · `IV_CANDIDATE` · `IV_ROOM` 등)와 함께 이 절의 경로를 모두 없앴다. 면접 뒤의 AI 리포트와 메일은 경력의 면접 평가(11장) · 내 면접(12.2)에서 본다. 면접위원이 적는 내 평가는 2026-12-16 에 없앴다. AI 참고 평가(점수 · 등급)와 AI 작업 조회(`/ai-jobs/{jobId}`)는 없앴다.

### 2.9 그 밖

| 메서드 | 경로 | 설명 |
| --- | --- | --- |
| GET | `/health` | `{ "status": "UP", "agent": "UP" }` (인증 없음) |

- 없앴다(2026-12-06): `GET /dashboard/summary`, `POST /question-bank/from-question/{questionId}`(옛 면접의 질문을 담던 것).
- 없앴다(2026-12-15): 질문 은행의 네 경로 `GET /question-bank`, `GET /question-bank/fields`, `POST /question-bank`, `DELETE /question-bank/{id}`(9.5. 질문 은행 표를 없앴다).

### 2.10 응답 모양 보충

> **없앴다(2026-12-06).** 옛 면접 표(`IV_INTERVIEW` · `IV_CANDIDATE` · `IV_ROOM` 등)와 함께 이 절의 경로를 모두 없앴다. 남은 경로의 모양은 각 장에 적었다. 생성 응답의 HTTP 코드는 202로 적힌 것 외에는 200, 삭제는 204다.

### 2.11 관리자 집계 (ADMIN)

> **없앴다(2026-12-06).** 옛 면접 표(`IV_INTERVIEW` · `IV_CANDIDATE` · `IV_ROOM` 등)와 함께 이 절의 경로를 모두 없앴다. 운영 현황판 · AI 품질 · 면접관 편차(`/admin/operations` · `/admin/quality` · `/admin/interviewer-stats`)는 새 표로 다시 만들 때 이 문서에 먼저 넣는다.

### 2.12 면접 페르소나

> **화면 이름은 "질문 스타일"이다(2026-12-18 고객 요청 "페르소나 → 질문스타일").** 화면 글자와 사용자에게 보이는 오류 문구만 바꿨다. API 경로 · 필드(`persona`, `personaId`, `/personas`), DB(`ITV_PERSONA_MST`), 코드, Agent 프롬프트의 이름은 그대로 "페르소나"이고, 이 문서도 그 이름으로 적는다.

**이미 만든 질문을 어떻게 물을지 바꾸는 규칙**이다. 사용 중인 페르소나마다 기본 질문을 그 말투로 바꾼 페르소나 묶음을 미리 만들고, 면접위원은 페르소나 칩으로 골라 본다(2026-12-15. 면접위원이 질문을 다시 만드는 기능은 없앴다). 질문을 만드는 기준(질문 유형)은 바꾸지 않는다. 말투는 모든 페르소나가 정중한 존댓말로 같고, 리포트 항목과 금지 질문 검사도 모든 페르소나에서 같다. 관리자가 페르소나 메뉴에서 만들고 고친다(2026-12-04 새 목업에 맞춰 칸을 바꿈).

| 메서드 | 경로 | 설명 |
| --- | --- | --- |
| GET | `/personas` | 전체 목록(쓰지 않는 것 포함. 지운 것은 빠진다), 만든 순서 |
| GET | `/admin/personas/badge-colors` | `{ "items": [{ "code", "name", "light", "dark" }], "next" }` 고를 수 있는 배지 색(프로그램에 고정한 열 가지, 순서대로. 2026-12-15)과 새로 만들 때 미리 골라 둘 색. `light` · `dark` 는 밝은 화면 · 어두운 화면의 색(RGB "20 40 160") (ADMIN) |
| POST | `/admin/personas` | `{ "name", "description", "tone", "interviewStyle", "questionLength"?, "followUpGuide"?, "guard"?, "enabled"? }` 새 페르소나. 목록 맨 아래에 들어간다 (ADMIN) |
| PATCH | `/admin/personas/{id}` | `{ "enabled" }` 만 보내면 사용만 바꾼다. `name` 을 보내면 글 칸과 `tone` 을 모두 바꾼다(POST 와 같은 검사. `tone` 을 빼면 지금 색). 이때 읽은 때의 `updatedAt` 을 함께 보내면 그 사이 다른 사람이 고쳤는지 본다(2026-12-15) (ADMIN) |
| DELETE | `/admin/personas/{id}` | 지운다(목록에서 사라지고 칩에 나오지 않는다. 같은 이름을 다시 쓸 수 있다) (ADMIN) |

```json
// Persona
{ "id": "PSN2026120400000002", "name": "행동 탐색형", "tone": "GREEN",
  "description": "\"~했던 경험을 말해 주세요\"로 실제 사례를 끝까지 파고듭니다.",
  "interviewStyle": "질문 주제를 실제로 있었던 사례로 바꿔 묻고, 상황 · 과제 · 행동 · 결과 중 빠진 단계를 다시 묻는다.",
  "questionLength": "LONG",
  "followUpGuide": "답변이 모호하면 …
성과가 과해 보이면 …
답변이 충분하면 …",
  "guard": "가정이 아니라 실제로 있었던 일만 묻는다.",
  "enabled": true, "updatedAt": "2026-12-15T10:00:00+09:00" }
```

- `id`: 페르소나 ID. 숫자가 아니라 글자다(2026-12-05): `PSN` + 만든 날짜 8자리(YYYYMMDD) + 번호 8자리, 19자. 서버가 붙이고 바꾸지 못한다. 페르소나를 가리키는 값(`personaId`, 페르소나 요약의 `id`)도 모두 이 글자다(2.5 · 7장 · 12장). 뜻을 읽거나 셈하지 않고 그대로 주고받는다.
- 필수: `name`(20자까지), `description`(120자까지), `tone`, `interviewStyle`. `followUpGuide` · `guard` 는 비워도 된다. `enabled` 는 `false` 를 보내지 않으면 `true`.
- **사용 중인 페르소나는 다섯 개까지**(2026-12-15. 12/14 설계 3-2-4, 12/10 미팅 "페르소나는 5개 이하"). 사용 중인 페르소나마다 신입 · 경력의 페르소나 묶음을 미리 만들기 때문이다. 사용 중(`enabled`)인 것이 이미 다섯일 때:
  - POST(켠 채로 더하기)와 `name` 을 보낸 PATCH(수정 창에서 꺼진 것을 켜고 저장)는 막지 않는다. 글 칸은 저장하고 `enabled` 만 `false` 로 둔다. 응답의 `enabled` 가 보낸 값과 다르면 화면은 "사용 중인 페르소나가 다섯 개라 사용 안 함으로 저장했습니다. 사용 여부를 조정해 주세요"를 알린다.
  - `{ "enabled": true }` 만 보낸 PATCH(목록의 스위치로 켜기)는 409 `PERSONA_LIMIT` 이고 바뀌지 않는다.
  - 끄는 것과 켜져 있는 것을 고치는 것은 언제나 된다. 두 관리자가 같은 때 켜면 여섯이 될 수 있다(잠그지 않는다).
- `updatedAt`: 마지막으로 고친 때(초 단위). PATCH 에 `name` 과 함께 보내면 지금 값과 견주어, 다르면 409 `PERSONA_CHANGED`(그 사이 다른 사람이 고쳤거나 지웠다 · 켜고 껐다). 보내지 않으면 견주지 않는다. `{ "enabled" }` 만 보내는 PATCH 는 견주지 않는다.
- `interviewStyle`: 면접 스타일. AI 에게 그대로 주는 지시문이다("~를 묻고, ~하면 ~를 다시 묻는다").
- `questionLength`: 질문 길이 `SHORT`(짧게) · `MEDIUM`(보통) · `LONG`(자세히). 그 밖의 값이나 없으면 `MEDIUM`.
- `followUpGuide`: 꼬리 질문 가이드(경우별 여러 줄). `guard`: 이 페르소나만의 지침.
- `tone`: 이름 배지의 색 코드. `NAVY` 남색 · `GREEN` 초록 · `GRAY` 회색 · `TEAL` 청록 · `SKY` 하늘 · `VIOLET` 보라 · `PLUM` 자주 · `OLIVE` 올리브 · `BROWN` 갈색 · `SLATE` 청회색. 관리자가 고르고, 같은 색을 여러 페르소나가 써도 된다. 이 열 가지는 프로그램에 고정한 값이다(2026-12-15. 코드 관리를 없앴다. 16장). 색을 늘리려면 백엔드와 화면의 목록을 함께 고친다. 화면은 색 값(밝은 화면 · 어두운 화면 RGB)을 화면에 적어 둔 표로 그린다. `badge-colors` 의 `next` 는 고를 수 있는 색 가운데 지금 페르소나 수 번째 색이다(끝나면 처음부터. 고를 수 있는 색이 없으면 `null`).
- 어느 페르소나든 지울 수 있다(견본도). 지운 페르소나는 어느 목록에도 나오지 않고, 그 `id` 로 읽거나 고치면 404 `PERSONA_NOT_FOUND` 다. 이름이 겹치는지는 지우지 않은 것끼리만 본다(지운 이름은 다시 쓸 수 있다). 사용 중인 페르소나를 하나 이상 남겨야 한다는 규칙은 없다. 모두 끄면 페르소나 칩이 없고 기본 질문만 보인다.
- 처음 값: 견본 다섯(전통형, 행동 탐색형, 상황 가정형, 기술 심층형, 컬처핏형)을 표가 비어 있을 때 백엔드가 넣는다.
- 오류: `PERSONA_NOT_FOUND`(404), `PERSONA_NAME_REQUIRED`(400) "페르소나명을 적어 주세요.", `PERSONA_DESCRIPTION_REQUIRED`(400) "설명을 적어 주세요.", `PERSONA_STYLE_REQUIRED`(400) "면접 스타일을 적어 주세요.", `TEXT_TOO_LONG`(400) "페르소나명은 20자까지 적을 수 있습니다." / "설명은 120자까지 적을 수 있습니다.", `BADGE_COLOR_INVALID`(400) "쓸 수 없는 배지 색입니다."(PATCH 에서 지금 색과 같으면 검사하지 않는다), `PERSONA_NAME_TAKEN`(409), `PERSONA_LIMIT`(409. 스위치로 켤 때만) "사용 중인 페르소나는 다섯 개까지입니다. 다른 페르소나의 사용을 먼저 꺼 주세요.", `PERSONA_CHANGED`(409) "다른 사람이 이 페르소나를 먼저 고쳤습니다. 창을 닫고 다시 열어 주세요."(둘 다 2026-12-15), `PERSONA_IN_USE`(409. 2026-12-15 부터 나오지 않는다) 면접에 고를 때의 오류(`PERSONA_LOCKED`, `PERSONA_NOT_AVAILABLE`)는 2.5.
- 없앤 것(2026-12-04): `questionType` · `followUpType` · `fit` · `recommended` · `custom`, `PERSONA_LAST_ONE` · `PERSONA_BUILT_IN`. 면접의 기본 선택은 질문 다시 만들기 작업 때 정리할 때까지 "쓰는 것 가운데 만든 순서가 가장 앞선 것"이다.
- **반영 상태**(2026-12-05): frontend(모의 서버 포함), backend(표 `ITV_PERSONA_MST`. 글자 ID · 지움 표시), Agent 로 가는 `persona`(5장 방 정보 · 18.3) 모두 이 모양이다. PERSONA_IN_USE 는 2026-12-15 부터 나오지 않는다: 면접위원이 이 페르소나로 다시 만든 질문 묶음이 있을 때 났는데, 그 묶음을 신입 · 경력 모두 없앴다(경력 11.3 "페르소나 묶음"). 페르소나 묶음에 쓰인 페르소나도 지울 수 있다(지우면 칩에서 빠진다). 2026-12-06 에 면접마다 고르는 2.5 를 없애 "시작 · 끝난 면접" 조건은 없앴다.

### 2.13 시스템 상태

| 메서드 | 경로 | 설명 |
| --- | --- | --- |
| GET | `/system/status` | 서비스 연결 상태, 지금 요청하면 기다리는 시간, AI 작업 대기열, 일별 면접 세션. 로그인한 사용자 모두 |

```json
{ "checkedAt": "...",
  "services": [ { "key": "LLM", "name": "LLM", "detail": "질문 · 꼬리질문 · 보고서", "status": "DEGRADED", "note": "응답이 평소보다 느립니다." } ],
  "waits": [ { "key": "REPORT", "label": "AI 리포트 만들기", "seconds": 45, "usual": 30 } ],
  "queue": [ { "key": "REPORT", "label": "AI 리포트", "waiting": 3, "running": 2 } ],
  "dailySessions": [ { "date": "2026-11-18", "count": 5 } ] }
```

- `services[].key`: `BACKEND`, `DB`, `AGENT`, `STT`, `LLM`. `status`는 `ServiceStatus`. `STT`와 `LLM`은 Agent `/health` 응답의 `sttStatus`·`llmStatus`를 따르고, 그 값이 없으면 `AGENT`의 상태를 따른다.
- `waits`: 경력 면접의 AI 리포트(`key: REPORT`)를 최근에 다 만든 것이 면접을 끝낸 때부터 다 만들 때까지 걸린 시간의 평균(초. 기다린 시간 포함). `seconds`는 가장 최근 5건, `usual`은 가장 최근 50건. 다 만든 것이 없으면 빈 목록이다(2026-12-06. 앞에는 AI 작업 종류마다였다. 사전 리포트 · 질문 만들기는 신입 · 경력이 스스로 돌려 여기에 없고, 저녁 자동 생성(14장)에서 본다).
- `queue`: AI 리포트의 기다림(`PENDING` · `RETRY`. `waiting`)과 하는 중(`RUNNING`. `running`) 수. 항목은 늘 하나다.
- `dailySessions`: 오늘을 포함한 최근 7일에 시작한 경력 면접 방(17장)의 수(날짜 오름차순). 0건인 날도 넣어 항상 7개다. 마지막이 오늘이다.
- `DB`가 `DOWN`이면 `waits`·`queue`·`dailySessions`는 빈 목록이다.

### 2.14 아직 명세에 없는 화면 시안

프런트엔드의 모의 서버에만 있는 것이다. 만들기로 정해지면 이 문서에 먼저 넣는다.

- 관리 > AI 모델에서 모델 바꾸기(보기는 13장에 있다): Agent가 실행 중에 모델을 바꾸는 기능이 먼저 필요하다.

## 3. 프론트 ↔ Agent WebSocket (`/ws/v1/rooms/{roomId}`)

방마다 여러 단말이 붙을 수 있다(면접관 여러 명의 노트북). 마이크를 보내는 단말은 방에 하나(`audio: true` 입장권)이고, 나머지는 듣기만 한다. 모든 서버 → 클라이언트 이벤트는 방의 모든 단말에 간다(서버가 여러 대여도 Redis로 중계).

### 3.1 클라이언트 → 서버

| 형식 | 내용 |
| --- | --- |
| 텍스트(JSON) | `{ "type": "auth", "ticket": "<JWT>" }` 연결 후 5초 안에 첫 메시지로 보낸다 |
| 바이너리 | 오디오 프레임. **PCM 16비트 리틀엔디언, 모노, 16kHz.** 프레임 길이는 자유(권장 100ms = 3200바이트). `audio: true` 단말만 |
| 텍스트 | `{ "type": "role", "role": "INTERVIEWER" \| "CANDIDATE" \| "AUTO" }` 지금부터의 말을 누구 것으로 볼지. `AUTO`면 자동 판정으로 돌아간다 |
| 텍스트 | `{ "type": "question.asked", "questionId": "EQI2026120600000001" }` 면접관이 화면에서 "이 질문 했음"을 누름. 마이크 단말만 보낸다. 마이크 단말이 아닌 연결이 보낸 것은 Agent 가 버린다(2026-12-06. 17.3) |
| 텍스트 | `{ "type": "question.added", "questionId": "EFR2026120600000003" }` 면접 중에 질문을 더했음(꼬리질문 채택). Agent가 질문 목록을 다시 읽어 이 질문도 말로 인식한다 |
| 텍스트 | `{ "type": "followup.request" }` 지금까지의 대화로 꼬리질문을 바로 요청 |
| 텍스트 | `{ "type": "utterance.fix", "seq": 12, "speaker": "CANDIDATE" }` 화자를 사람이 고침 |
| 텍스트 | `{ "type": "ping" }` |

### 3.2 서버 → 클라이언트

```json
{ "type": "ready", "roomId": "ERM2026120600000001", "audio": true, "sttModel": "whisper-large-v3", "llmModel": "...", "lastSeq": 0 }
{ "type": "transcript.partial", "seq": 13, "text": "그때 가장 어려웠던 건" }
{ "type": "transcript.final", "seq": 13, "speaker": "CANDIDATE", "speakerMethod": "LLM",
  "rawText": "...", "refinedText": "...", "startMs": 201000, "endMs": 214500 }
{ "type": "transcript.updated", "seq": 12, "speaker": "CANDIDATE", "speakerMethod": "MANUAL" }
{ "type": "question.matched", "seq": 14, "questionId": "EQI2026120600000001", "similarity": 0.83 }
{ "type": "followup.suggested", "basedOnSeq": 13, "items": [ { "id": "f-13-1", "text": "...", "rationale": "...", "origin": "ANSWER" } ] }
{ "type": "followup.suggested", "basedOnSeq": 14, "items": [ { "id": "p-EQI2026120600000005", "text": "...", "rationale": "", "origin": "PREPARED", "preparedQuestionId": "EQI2026120600000005" } ] }
{ "type": "followup.matched", "seq": 15, "id": "f-13-1", "similarity": 0.81 }
{ "type": "status", "stt": "OK", "llm": "OK", "queueDepth": 0, "audioConnected": true }
{ "type": "error", "code": "STT_FAILED", "message": "...", "retryable": true }
{ "type": "pong" }
```

- `transcript.partial`은 다듬기 전의 임시 글자다. 같은 `seq`의 `transcript.final`이 오면 바꿔 그린다.
- `seq`는 방 안에서 1부터 늘어난다. 재접속하면 `ready.lastSeq`와 백엔드의 `/rooms/{id}/utterances?afterSeq=`로 빈 구간을 채운다.
- 오류 코드: `TICKET_INVALID`, `TICKET_EXPIRED`, `AUDIO_ALREADY_CONNECTED`, `ROOM_NOT_LIVE`, `STT_FAILED`, `LLM_FAILED`, `BACKEND_UNAVAILABLE`, `OVERLOADED`.
- 닫힘 코드: 4401(인증 실패), 4409(마이크 단말 중복), 4429(인스턴스가 받는 방 수 초과), 1000(정상. 방이 마무리(finalize)되면 Agent가 모든 단말을 1000으로 닫는다).
- `status`의 `stt`·`llm` 값: `OK` | `DEGRADED`(직전 호출 실패) | `DOWN`(연속 실패). `queueDepth`는 그 방에서 아직 끝나지 않은 발화 조각 수.
- `status`의 `audioConnected`: 마이크 단말이 붙어 있는가. 듣기 전용 단말이 붙을 때 한 번 온다. 마이크 단말이 한 번도 붙지 않은 방에서도 `false` 로 온다(2026-12-24. 앞에는 오지 않아 화면이 마이크를 이어 받을 수 없었다).
- 마이크 단말의 자리는 그 연결이 살아 있는 동안 지켜진다(2026-12-24). 소리를 보내지 않아도(음소거) 다른 단말이 `audio: true` 로 붙으면 4409 다. 앞에는 소리가 30초 넘게 오지 않으면 자리가 풀렸다.
- `OVERLOADED` 오류는 방의 큐가 밀려 청크를 건너뛸 때 온다(연결은 유지된다). 건너뛴 구간은 사후 STT가 채운다.
- `followup.suggested`의 `items[].id`는 `f-<기준 seq>-<번호>` 형식이고, 백엔드 follow-ups의 `clientId`와 같다. `origin` 은 15.2 에 있다.
- **미리 만든 예상 꼬리 질문의 추천**(`origin: PREPARED`. 2026-12-24 더함): 준비된 질문을 물은 것으로 잡히면(`question.matched`, 또는 마이크 단말이 보낸 `question.asked`) Agent 가 모델을 부르지 않고 그 질문의 숨겨 둔 예상 꼬리 질문(5장 방 정보의 `questions[].followUps`)을 한 묶음으로 보낸다.
  - 항목의 `id` 는 `p-<예상 꼬리 질문 id>` 다. 같은 예상 꼬리 질문은 늘 같은 id 라, Agent 가 다시 켜져 한 번 더 보내도 받는 쪽은 같은 것으로 안다(화면은 이미 가진 id 면 바꿔 끼우고, 백엔드는 이미 받은 `clientId` 를 다시 저장하지 않는다).
  - `preparedQuestionId` 는 그 예상 꼬리 질문의 질문 id(17.1 Question 의 `id`)다. `ANSWER` 항목에는 없다.
  - `basedOnSeq` 는 그 질문을 물은 말의 `seq`(`question.matched` 의 `seq`)다. 화면에서 눌렀으면(`question.asked`) 그때까지의 마지막 `seq` 이고, 아직 받아 적은 말이 없으면 0 이다.
  - `rationale` 은 빈 글이다. 관리자가 정한 추천 수(`followUp.count`. 15.3)는 걸지 않는다.
  - 금지 항목이 든 글은 보내지 않는다. 한 방에서 같은 예상 꼬리 질문은 한 번만 보낸다(Agent 가 다시 켜지면 한 번 더 올 수 있다).
  - 면접위원이 그 추천을 말로 물으면 다른 추천과 같이 `followup.matched` 가 온다(`id` 는 `p-…`).
- `roomId` · `questionId` 는 글자다(2026-12-06. 17장의 방 id `ERM…`, 질문 id `EQI…` 또는 채택한 꼬리 질문 `EFR…`. 앞에는 숫자였다).
- `question.matched`의 `questionId`는 방 정보(5장 context)의 `questions[].id` 가운데 하나다.
- `followup.matched`는 면접관이 제안된 꼬리질문을 누르지 않고 (비슷하게) 말로 물었을 때 온다. `id`는 `followup.suggested`의 `items[].id`, `seq`는 그 말의 발화 번호다. 한 후보에 한 번만 온다. 한 말이 준비된 질문과 꼬리질문 후보 모두와 기준 이상으로 비슷하면 더 비슷한 쪽의 이벤트 하나만 온다(같으면 `question.matched`). 받은 프론트(마이크를 보내는 단말)는 누른 것과 같이 `POST /follow-ups/{id}/use`로 질문 목록에 올리고 "물었음"으로 표시한다.

## 4. 백엔드 → Agent (`/internal/v1`, `X-Internal-Key`)

모두 동기 호출이고 상태를 남기지 않는다. 백엔드는 트랙별 제한 시간으로 부른다(`app.agent` 설정. 경력의 면접 뒤 보고서는 3600초. 신입은 면접 뒤 보고서를 만들지 않는다).

사전 리포트 · 질문 · 다시 만들기는 신입 18.2 의 `/new_grad/…`, 경력 18.5 의 `/experienced/…` 다섯 경로가 한다(2026-12-24): 사전 리포트는 `pre_report`, 질문 전체는 `pre_questions`, 고른 질문 · 예상 꼬리질문만 다시 만들기는 `regenerate_question` · `regenerate_follow_up`, 질문과 함께 오지 않은 질문 스타일별 판은 `persona_questions` 다. **옛 경로 4.1 ~ 4.1.2(`/internal/v1/briefings` 아래 셋)는 백엔드 · Agent 에서 모두 지웠다(2026-12-24).** 면접 중 · 면접 뒤(4.2 ~ 4.4 와 5장)는 그대로다.

| 메서드 | 경로 | 설명 |
| --- | --- | --- |
| GET | `/health` (접두사 없음) | `{ "status": "UP", "llm": "fake", "stt": "fake" }`. 선택 항목 `llmStatus`·`sttStatus`(`ServiceStatus`)가 있으면 백엔드의 시스템 상태(2.13)가 그 값을 쓴다. Agent 는 모델을 불러 본 결과로 싣는다(2026-12-06): 연달아 실패한 횟수로 `OK` · `DEGRADED` · `DOWN` 을 정하고, LLM 은 빠른 모델 · 품질 모델, 음성 인식은 실시간 · 사후 가운데 나쁜 쪽이다. 아직 한 번도 부르지 않은 모델은 `OK` 다 |
| POST | `/internal/v1/evaluations` | AI 참고 평가. 2026-12-06 부터 백엔드는 부르지 않는다(AI 참고 평가를 없앴다. Agent 의 경로는 남아 있다) |
| POST | `/internal/v1/reports` | 면접 후 보고서 |
| POST | `/internal/v1/rooms/{roomId}/finalize` | 방 마무리(남은 음성 처리, 사후 STT 예약). `202`. `roomId` 는 글자(`ERM…`) |
| POST | `/internal/v1/blind/check` | `{ "texts": [] }` → `{ clean, rulesVersion, results[{ index, clean, violations[{ topic, label, matched, ruleType }] }] }` (검수·테스트용) |
| GET | `/internal/v1/stats` | 운영·부하 테스트용: 방 수, 큐 깊이, provider 호출 수 |
| POST | `/internal/v1/follow-ups/test` | 꼬리 질문 추천 테스트(15장) |

### 4.1 사전 리포트 · 질문의 옛 경로 (2026-12-24 없앰)

`POST /internal/v1/briefings`(사전 리포트와 질문), `POST /internal/v1/briefings/follow-ups`(4.1.1. 고른 예상 꼬리질문만 다시 만들기), `POST /internal/v1/briefings/restyle`(4.1.2. 질문 · 예상 꼬리질문의 말투만 페르소나에 맞게 바꾸기)은 더 없다. 백엔드의 호출과 요청 · 응답 클래스, Agent 의 경로 · 그래프 · 프롬프트를 지웠고, 4.1.2 의 오류 코드 `RESTYLE_FAILED` 도 나오지 않는다. 부르면 404 `NOT_FOUND` 다.

| 옛 것 | 지금(신입 18.2 · 경력 18.5) |
| --- | --- |
| 4.1 의 공통 요약 · 면접 종류별 요약 · 확인할 점(`parts` 의 `SUMMARY` · `KIND_SUMMARY` · `CHECK_POINTS`) | `pre_report` |
| 4.1 의 질문(`parts: ["QUESTIONS"]`) | `pre_questions`(질문 스타일별 판도 함께 온다) |
| 4.1.1 고른 예상 꼬리질문만 다시 만들기 | `regenerate_follow_up`(고른 질문은 `regenerate_question`) |
| 4.1.2 말투 바꾸기(페르소나 묶음) | `pre_questions` 와 함께 오는 질문 스타일별 판, 함께 오지 않은 것은 `persona_questions` |
| 요청에 실어 보내던 `candidate` · `questionSetting` · `persona` · JD | Agent 가 18.3 의 조회로 받아 간다 |
| 요청의 `previousInterviews`(경력 HR면접이 보는 기술면접의 결과) | 지원자 조회의 `profile` 에 「앞선 기술면접 결과」 항목(18.5) |

다른 절이 "4.1 의 …"로 가리키는 모양과 규칙은 여기에 남긴다.

- **`candidate.profile`(2026-12-16 바꿈)**: 지금은 18.3 의 지원자 조회가 `profile` 로 준다(경력은 18.5). 대상 조건의 「지원자 정보.항목」과 **같은 이름**으로 싣는다. 7장의 `ApplicantSource` 목록(`GET /agents/{id}/applicant-sources`)의 `name` 이 키, 그 안의 `fields[].name` 이 항목의 키다. 전에는 `education` · `essays` · `projects` 같은 영어 묶음이라 조건에 적은 항목의 절반 가까이가 가지 않았다.
  - `rows` 가 `one` · `calc` 인 것은 객체, `many` 는 객체의 배열(순서대로). 값은 글자다(날짜 `YYYY-MM-DD`, 년월 `YYYY-MM`). 여부는 `Y` · `N` 대신 사람 말로 싣는다(2026-12-29): `재직여부`는 `재직 중` · `퇴사`, 이름이 `여부`로 끝나는 그 밖의 항목과 `대표경력` · `석박사통합` · `최종학력`은 `예` · `아니오`. AI 가 "재직여부는 N입니다"처럼 그대로 옮기기 때문이다. 시스템 계산은 0 이면 `없음`, 12 미만이면 정수, 12 이상이면 `11년 8개월` 같은 글자다(AI 가 "140개월"로 옮기지 않게).
  - 비어 있는 항목과 줄이 없는 지원자 정보는 싣지 않는다(= 지원자가 적지 않았다). 자격 점수 · 만점의 0 도 빈 것으로 본다.
  - 싣지 않는 것: 목록에 없는 것(이름 · 지원자 번호 · 블라인드 · 병역 · 지역 · 자격 취득번호)과 `toAgent: false` 인 것(지금은 없다).
  - 학교명은 목록에 없고 싣지도 않는다. 경력 첨부파일은 글을 제대로 뽑은 파일만 그 글을 싣는다(2026-12-23 사용자 결정. 그전에는 학교명을 싣고 첨부파일 글은 싣지 않았다).
  - 글 안에 남은 지원자 이름 · 학교명 · 연락처는 백엔드가 `지원자` · `학교` · `연락처` 라는 말로 바꿔 보낸다(`agentconfig.service.ProfileMask`. 2026-12-29 부터 괄호를 치지 않는다: `[학교]` 로 보내면 AI 가 지원자가 그렇게 적은 것으로 읽는다). 바꾸고 나니 그 말만 남은 항목(예: 수상단체가 학교명뿐. 문장 부호가 붙어 있어도 같다)은 싣지 않고, 그래서 비게 된 줄 · 묶음도 싣지 않는다. 줄이거나 영어로 적은 학교명, 집 주소처럼 가리지 못하는 것이 있어 Agent 도 결과에 쓰지 않는다.
  - 시스템 계산은 백엔드가 만드는 날을 기준으로 계산한다: `최대 공백 기간(개월)`(학업 · 군 복무 · 근무 · 연구 기간 사이의 가장 긴 빈 기간. 마지막 기간 뒤는 세지 않는다), `졸업 후 경과(개월)`(가장 늦은 졸업부터. 재학 · 졸업예정이면 0 = `없음`), `총 경력(개월)`(경력만. 근무 기간의 합). 날짜가 빠져 계산할 수 없으면 싣지 않는다. 값이 0 이면 `없음` 으로 싣는다(2026-12-29 부터: 숫자 0 은 AI 가 "공백 0개월"을 날짜와 견줘 맞지 않는다고 쓰고, 아예 빼면 계산하지 못한 것과 구분되지 않아 AI 가 날짜로 직접 센다). 군 복무는 계산에만 쓰고 그 값은 보내지 않는다.
- **`persona`**: 2.12 의 칸 가운데 `name` · `description` · `interviewStyle` · `questionLength` · `followUpGuide` · `guard` 다(색과 사용 여부는 보내지 않는다). 방 정보(5장)의 `persona` 가 이 모양이다.
- **확인할 점 한 줄(`checkPoints[]`)**: `{ "questionTypeName": "협업과 갈등 조정", "title": "...", "detail": "..." }`. `questionTypeName` 은 질문 유형 이름, `title` 은 제목, `detail` 은 무엇을 물어 확인할지다. 4.3 요청의 `checkPoints` 가 이 모양이다.
- **저장된 요약(`summary`)**: `{ "headline": "...", "keyPoints": [], "strengths": [], "checkPoints": [], "timeline": [ { "period": "...", "text": "..." } ] }`. 2026-12-24 전에 만든 사전 리포트 줄에 이 모양으로 저장돼 있다. 10.2 · 10.3 이 "4.1 의 `keyPoints` · `checkPoints`"라고 하는 것이 이 칸이다.
- **질문의 `fallback` · `firstScore` · `answerTypes` · `guide`**: 옛 응답 `questions[]` 의 칸으로, 백엔드가 질문 줄에 저장한다(9.4, 10.3). 2026-12-24 부터 무엇을 채우는지는 18.2 · 18.5 에 적었다.
- **앞 면접의 결과를 옮기는 규칙(18.5 가 가리킨다)**: 끝난 기술면접의 AI 리포트(4.3 `ReportContent`)에서 한 줄 평 · 종합 의견 · 강점 · 우려 · 다음 면접에서 확인할 것 · 확인 결과(제목 · 상태 · 내용)를 옮긴다. 글은 줄마다 300자, 목록은 5줄, 확인 결과는 10줄까지다. 받아 적은 대화 · 지원자 이름 · 면접위원 이름은 싣지 않는다.

### 4.2 `POST /internal/v1/evaluations`

```json
// 요청
{ "track": "NEW_GRAD", "interviewType": "JOB", "jobTitle": "...", "jdText": "...",
  "criteria": [ { "code": "PROBLEM_SOLVING", "name": "문제 해결", "description": "...", "maxScore": 5 } ],
  "transcript": [ { "seq": 1, "speaker": "INTERVIEWER", "text": "..." } ],
  "briefingSummary": { } }
// 응답
{ "scores": [ { "criterionCode": "PROBLEM_SOLVING", "score": 4, "rationale": "...", "evidenceSeqs": [12] } ],
  "overallComment": "...", "model": "..." }
```

근거 발화가 없는 평가 항목은 `scores`에서 빠지고, 어떤 항목을 뺐는지는 `overallComment`에 적힌다. 받는 쪽은 `scores`에 모든 항목이 있다고 가정하지 않는다.

### 4.3 `POST /internal/v1/reports`

```json
// 요청
{ "track": "EXPERIENCED", "detail": "DETAILED", "basis": "REFINED", "interviewType": "JOB", "applicantDetailType": "CORP_CAREER",
  "jobTitle": "...", "jdText": "...",
  "transcript": [ ], "briefingSummary": { }, "aiEvaluation": { "scores": [], "overallComment": "" },
  "previousRounds": [ { "type": "JOB", "headline": "...", "checkPoints": [] } ],
  "checkPoints": [ { "questionTypeName": "협업과 갈등 조정", "title": "...", "detail": "..." } ],
  "reportSetting": { "items": [ { "id": "RPI2026122500000001", "name": "직무 전문성", "description": "맡은 일을 구조적으로 설명하는가" } ],
                     "include": { "good": true, "bad": true, "quote": true, "unknown": false }, "prompt": "리포트 작성 지침" },
  "askedQuestions": [ { "kind": "PREPARED", "text": "..." }, { "kind": "FOLLOW_UP", "text": "..." } ] }
// checkPoints: 면접 전에 만든 그 면접 종류의 확인할 점(4.1 의 checkPoints 와 같은 모양. 2026-12-16 더함). 없으면 빈 배열
// aiEvaluation · previousRounds 는 2026-12-06 부터 백엔드가 보내지 않는다(선택 항목)
// applicantDetailType · reportSetting · askedQuestions 는 2026-12-25 더함(모두 선택. 아래 "2026-12-25")
// 응답
{ "content": { /* ReportContent */ }, "model": "..." }
```

```json
// ReportContent
{ "headline": "한 줄 총평",
  "overallComment": "간단한 코멘트 (BRIEF는 3~5문장)",
  "strengths": ["..."], "concerns": ["..."],
  "qaHighlights": [ { "question": "...", "answerSummary": "...", "seqs": [12, 13] } ],   // BRIEF 에서만 채운다(2026-12-25)
  // 아래는 DETAILED에서만 채운다. BRIEF에서는 빈 배열
  "competencies": [ { "itemId": "RPI2026122500000001", "name": "직무 전문성", "description": "맡은 일을 구조적으로 설명하는가",
                      "assessment": "잘 드러난 부분", "weakness": "미흡했던 부분", "undetermined": "판단할 수 없는 까닭", "evidence": ["지원자의 말"] } ],
  "careerChecks": [ ],   // 2026-12-25 부터 만들지 않는다(늘 빈 배열)
  "nextRoundChecks": ["다음 차수에서 확인할 점"],
  "risks": [ ],          // 2026-12-25 부터 만들지 않는다(늘 빈 배열)
  "checkResults": [ { "questionTypeName": "협업과 갈등 조정", "title": "...", "status": "CONFIRMED", "finding": "면접에서 드러난 내용", "quote": "지원자의 말", "seqs": [13] } ] }
```

- `checkResults`(2026-12-16 더함): 요청의 `checkPoints` 하나에 하나씩, 같은 차례로 온다(`DETAILED` 에서만. `checkPoints` 가 비면 빈 배열). `questionTypeName` · `title` 은 요청의 것 그대로다.
  - `status`: `CONFIRMED`(확인됨) · `PARTIAL`(일부 확인) · `NOT_CONFIRMED`(확인 안 됨). 지원자를 평가하는 값이 아니라, 그 점을 면접에서 확인할 만큼 답이 있었는지다.
  - `seqs` 는 근거가 된 지원자의 발화 번호다. 전사에 없는 번호는 빼고, 남는 번호가 없거나 `quote` 가 그 번호의 답에 없으면 `quote` 가 든 발화의 번호로 바꾼다(2026-12-25). 번호 없이 `quote` 만으로 근거가 되려면 열 자 이상이고 지원자의 답 한 곳에만 나온 말이어야 한다(2026-12-27. "네, 그렇습니다" 같은 맞장구는 어느 답에나 있다). 그래도 근거가 없으면 `NOT_CONFIRMED` 로 바꾼다. `quote` 는 그 발화에 실제로 있는 글만 싣고, 없으면 빈 글이다.

- `content` 의 `headline` · `overallComment` 와 `competencies` 의 `assessment` · `weakness` · `evidence` 에 글이 하나도 없으면 백엔드는 실패로 보고 다시 시도한다(2026-12-24). 리포트 항목의 이름 · 기준 · "판단할 답변이 없었습니다"는 AI 가 쓴 글이 아니라 세지 않는다(2026-12-25). Agent 도 총평(`headline` · `overallComment`)이 비었거나, 리포트 항목 · 확인할 점이 있는데 AI 가 둘 다 비워 보내면 502 `GENERATION_FAILED` 로 답한다.

**2026-12-25: `DETAILED` 는 관리자가 정한 리포트 작성(7장)대로 쓴다.** 화면의 모양과 DB 칸은 바뀌지 않는다.

- AI 를 두 번 부른다. 총평(`headline` · `overallComment` · `strengths` · `concerns` · `nextRoundChecks`. 프롬프트 작업 이름 `evaluation_overview`)과 리포트 항목 · 확인할 점(`competencies` · `checkResults`. `evaluation_report`)이다. 두 프롬프트는 18.3 의 프롬프트 조회로 고른다(지원자 유형 `EXPERIENCED` · `applicantDetailType` · `interviewType`). `applicantDetailType` 은 그 면접의 에이전트의 상세 유형(18.5 의 값)이고, 없거나 모르는 값이면 모든 유형의 프롬프트를 쓴다.
- `qaHighlights` · `careerChecks` · `risks` 는 `DETAILED` 에서 만들지 않는다(빈 배열). 화면과 백엔드가 읽지 않던 값이다.
- `reportSetting`: 그 면접의 에이전트의 리포트 작성(7.2 의 `items` · `include` · `prompt`. 고친 사람과 때는 싣지 않는다).
  - `competencies` 는 `items` 하나에 하나씩, 같은 차례로 온다. `itemId` · `name` · `description` 은 요청의 `id` · `name` · `description` 그대로다.
  - `assessment` 는 잘 드러난 부분, `weakness` 는 미흡했던 부분, `undetermined` 는 대화에 판단할 근거가 없을 때 그 까닭, `evidence` 는 근거가 된 지원자의 말이다.
  - `include` 에서 끈 것은 AI 가 써도 비운다(`good` → `assessment`, `bad` → `weakness`, `unknown` → `undetermined`, `quote` → `evidence`).
  - `evidence` 는 받아 적은 대화에서 지원자가 실제로 한 말에 있는 글만 남긴다(AI 가 지어내거나 고쳐 옮긴 인용은 뺀다). 띄어쓰기 · 문장부호 · 따옴표는 달라도 되고 이어진 두 발화에 걸쳐도 된다. 여섯 글자가 안 되는 인용은 뺀다. 면접위원이 아닌 발화(말한 사람을 모르는 발화 포함)를 지원자의 말로 본다. `checkResults` 의 `quote` 도 같다.
  - AI 가 빠뜨렸거나 아무 글도 쓰지 않은 항목은 글 없이 온다. `include.unknown` 이 켜져 있으면 `undetermined` 에 "면접에서 이 항목을 판단할 답변이 없었습니다."를 싣는다.
  - `reportSetting` 이 없거나 `items` 가 비면 `competencies` 는 빈 배열이다(에이전트에는 리포트 항목이 하나 이상 있어, 백엔드는 늘 싣는다).
  - `prompt`(작성 지침)는 AI 에 그대로 간다. 점수 · 등급 · 합격 여부를 쓰지 않는다는 규칙은 지침과 상관없이 Agent 가 붙인다. 블라인드 규칙은 2026-12-29 부터 지시문에 붙이지 않는다(18장 머리말). 결과에서 금지 항목이 든 문장을 가리는 것은 그대로다(가린 뒤에 인용을 실제 발화와 견주므로, 금지 항목이 든 인용은 근거에서 빠진다).
- `askedQuestions`: 그 면접의 면접위원들이 "물었음"으로 표시한 질문이다. `kind` 는 `PREPARED`(준비된 질문) · `FOLLOW_UP`(꼬리 질문), `text` 는 질문 글이다. 같은 질문은 한 번만, 물은 차례대로 싣는다. 글은 질문 스타일을 입히기 전의 기본 글이라 면접위원이 실제로 한 말과 다를 수 있다. AI 가 대화에서 질문을 찾을 때 참고만 한다. 표시가 없으면 빈 배열이다.
- `checkResults` 의 규칙은 그대로다(위).

### 4.4 `POST /internal/v1/rooms/{roomId}/finalize`

```json
// 요청
{ "postStt": true }
// 응답 202
{ "flushed": true, "postSttScheduled": true, "audioRetention": "MEMORY_ONLY" }
```

`finalize`는 남은 음성의 처리와 저장을 끝낸 뒤 응답한다(백엔드가 응답 직후 초안 기준 리포트를 만들기 때문. 17.4). Agent는 메모리(또는 설정된 저장소)에 모아 둔 방 전체 음성으로 사후 STT를 돌리고, 끝나면 5.3의 콜백을 부른 뒤 음성을 버린다(`audio.retention` 설정이 `MEMORY_ONLY`일 때).

## 5. Agent → 백엔드 (`/internal/v1`, `X-Internal-Key`)

| 메서드 | 경로 | 설명 |
| --- | --- | --- |
| GET | `/internal/v1/rooms/{roomId}/context` | 방을 열 때 한 번 읽는다 |
| POST | `/internal/v1/rooms/{roomId}/utterances` | 확정 전사 저장(묶음). `(roomId, seq)`가 같으면 덮어쓴다 |
| POST | `/internal/v1/rooms/{roomId}/follow-ups` | 꼬리질문 후보 저장 |
| PUT | `/internal/v1/rooms/{roomId}/refined-transcript` | 사후 STT 보정 전사 전체. `seq`는 1부터 다시 매긴다(실시간 전사의 seq와 다를 수 있다). 받으면 백엔드가 보정 전사를 통째로 바꾸고, 방이 끝났으면 `REFINED` 리포트를 다시 만든다(17.4). `afterSeq`(선택. 2026-12-24)가 있으면 그 번호까지의 실시간 전사는 그대로 두고(보정 전사 쪽에 옮겨 적는다) 그 뒤에 `items` 를 붙인다. 이때 `items` 의 `seq` 는 `afterSeq` 다음부터다. 같은 요청이 다시 와도 결과가 같다: 앞에 받은 것과 글이 같으면 리포트를 다시 만들지 않는다(메일도 다시 나가지 않는다. 리포트가 실패로 끝나 있을 때만 다시 만든다). Agent 는 백엔드가 받았다고 답한 뒤에 음성을 지운다. 이 호출만 답을 60초까지 기다린다(다른 콜백은 5초. `BACKEND_REFINED_TIMEOUT_S`. 연결은 이 호출도 5초) |
| POST | `/internal/v1/rooms/{roomId}/events` | `{ "type": "POST_STT_FAILED" \| "AUDIO_DROPPED" \| "QUESTION_ASKED", "message", "data" }`. `POST_STT_FAILED` 의 `data.willRetry` 가 `false` 면 보정 전사가 오지 않는다(끝내 실패했다 · 모아 둔 음성이 없다 · 받아 적은 말이 없다 · 받아 적는 도중에 Agent 를 껐다): 백엔드는 실시간 전사로 만든 리포트로 메일을 보낸다(17.4. 2026-12-24). `true` 면 Agent 가 음성을 붙잡고 다시 시도하는 중이다 |

```json
// GET context 응답
{ "roomId": "ERM2026120600000001", "interviewId": "EIV2026120600000001", "status": "LIVE", "track": "EXPERIENCED", "interviewType": "JOB", "mode": "OFFLINE",
  "jobTitle": "SW개발", "jdText": "...",
  "candidateBrief": "블라인드 처리된 지원자 요약 텍스트 (사전 리포트 headline + keyPoints. 경력은 2026-12-24 부터 그 면접 종류의 핵심 이력에서 옮긴 것: 11.2)",
  "questions": [ { "id": "EQI2026120600000001", "source": "QUESTION_TYPE", "category": "프로젝트", "text": "...",
                   "followUps": [ { "id": "EQI2026120600000005", "text": "..." } ] } ],
  "checkPoints": [ { "questionTypeName": "협업과 갈등 조정", "title": "...", "detail": "..." } ],
  "lastSeq": 0, "lastEndMs": 0,
  "persona": { "name": "행동 탐색형", "description": "...", "interviewStyle": "...", "questionLength": "LONG", "followUpGuide": "...", "guard": "..." } }
```

`questionBank`(그 면접의 에이전트에 달린 질문 은행의 질문)는 2026-12-15 에 없앴다(질문 은행 표를 없앴다. 9.5). 사전 리포트 요청(4.1)의 `questionBank` 도 함께 없앴다. Agent 의 화자 판정은 준비된 질문(`questions`)과 방금 제안한 꼬리질문만 견준다.

`persona`(선택)는 이 면접에 적용되는 페르소나다. Agent는 면접 중에 추천하는 꼬리질문의 묻는 방식에 반영한다(2026-12-06 반영. 실제 모델로 확인한 것은 아니다): `followUpGuide` 와 `interviewStyle` 을 따르고 `guard` 를 넘지 않는다. 한 질문은 한 문장으로 두고(`questionLength` 는 따르지 않는다), 관리자가 정한 `followUp` 의 지침 · 금지 질문과 어긋나면 그것을 따른다. 모양이 어긋난 `persona` 는 없는 것으로 본다.

2026-12-24 에 방 정보에 더한 값이다(경력 면접 중에 내용을 얹는 일. 18.6). 모두 선택이고, 없으면 앞과 똑같이 돈다. 백엔드는 싣는다(2026-12-24). Agent 는 `questions[].followUps` · `checkPoints` · `lastSeq` · `lastEndMs` 를 모두 쓴다(2026-12-24).

- `questions[].followUps`: 그 준비된 질문에 딸린 예상 꼬리 질문 가운데 메인 면접위원의 목록에서 아직 숨겨 둔 것(17.3). `id` 는 그 예상 꼬리 질문의 질문 id(`EQI…`), `text` 는 기본 글이다(질문 스타일의 글이 아니다). 없거나 비면 미리 만든 추천을 하지 않는다. 이미 채택해 보이는 예상 꼬리 질문은 앞과 같이 `questions` 에 따로 온다(`source: FOLLOW_UP`). Agent 는 `followUps` 를 `PREPARED` 추천으로 보낸다(3.2).
- `checkPoints`: 면접 전에 만든 그 면접 종류의 확인할 점. 리포트 요청(4.3)의 `checkPoints` 와 같은 값 · 같은 모양이다. 없으면 빈 배열. Agent 는 답을 듣고 만드는 꼬리 질문(`ANSWER`)의 입력에 넣는다: 면접위원이 지금 묻고 있는 질문이 준비된 질문이면 `questionTypeName` 이 그 질문의 `category` 와 같은 것만, 아니거나 같은 것이 없으면 모두 넣는다.
- `lastSeq` · `lastEndMs`: 그 방에 저장된 실시간 전사의 마지막 `seq` 와 그 말의 `endMs`. 없으면 0. 면접 도중 Agent 가 다시 켜졌을 때 그 뒤 번호부터 이어 가려는 값이다(번호가 1부터 다시 시작해 앞 대화를 덮지 않게). Agent 는 방을 열 때 이 값 뒤부터 `seq` 와 시각을 잇고, 보정 전사에는 그 `lastSeq` 를 `afterSeq` 로 싣는다(2026-12-24).
- 한 발화의 글(`rawText` · `refinedText`)은 1,000자까지 저장한다. Agent 는 쉬지 않고 이어지는 말을 900자쯤에서 다음 `seq` 의 발화로 나눠 보낸다(2026-12-24. 실시간 · 보정 전사 모두). 그래도 넘으면 백엔드가 뒤를 자르고 경고 로그를 남긴다.

- 2026-12-06 부터 `roomId` · `interviewId` · `questions[].id` · `matchedQuestionId` 는 글자다(17장). `questions` 는 그 방의 메인 면접위원(17.2)에게 보이는 질문 가운데 숨기지 않은 것이다. 저장 응답은 utterances · follow-ups `{ saved }`, refined-transcript `{ saved, jobId }`(`jobId` 는 늘 null), events `{ ok }`. follow-ups 는 방 안에서 이미 받은 `clientId` 를 다시 받으면 새로 저장하지 않고 `saved` 에 세지 않는다(2026-12-06). 받아 적은 말의 `matchedQuestionId` 가 준비된 질문(`EQI…`)이 아니면(채택한 추천 `EFR…` 등) 말에는 남기지 않는다. 메인 면접위원의 물었음 표시는 준비된 질문과 그 방의 꼬리 질문 추천(`EFR…`)에만 남기고, 모르는 ID 는 버린다(2026-12-06). 받아 적은 말은 표가 받는 값으로 맞춰 저장한다(2026-12-07): 모르는 `speaker` 는 `UNKNOWN`, 모르는 `speakerMethod` 와 `NONE` 은 비운다. `rawText` 가 비어 있으면 `refinedText` 를 원문으로 두고, 둘 다 비어 있는 줄은 저장하지 않으며 `saved` 에 세지 않는다(요청은 200 이다). 다만 refined-transcript 에 말이 있는 줄이 하나도 없으면 400 `VALIDATION_FAILED` 로 거절하고 있던 전사를 그대로 둔다(2026-12-24).
- `matchedQuestionId` 가 있는 확정 전사와 `QUESTION_ASKED` 이벤트(`data: { questionId, seq }`)는 메인 면접위원의 "물었음"으로 남는다(17.3).
- follow-ups 항목의 `preparedQuestionId`(선택. 2026-12-24 더함): `origin` 이 `PREPARED` 일 때 그 예상 꼬리 질문의 질문 id 다. 백엔드는 메인 면접위원의 목록에서 그 id 의 예상 꼬리 질문을 먼저 찾고, 없으면 앞과 같이 글이 같은 것을 찾는다. 둘 다 없으면 `ANSWER` 로 저장한다. `ANSWER` 항목에 온 값은 읽지 않는다. 미리 만든 추천은 모델을 부르지 않으므로 `model` 을 보내지 않는다. 백엔드는 `PREPARED` 로 저장하는 추천을 그 예상 꼬리 질문의 부모 질문에 잇고, 지시문 판을 남기지 않는다(9.3).

```json
// POST utterances 요청
{ "items": [ { "seq": 12, "speaker": "CANDIDATE", "speakerMethod": "LLM", "rawText": "...", "refinedText": "...",
               "startMs": 184200, "endMs": 191800, "matchedQuestionId": null } ] }
// POST follow-ups 요청
{ "basedOnSeq": 13, "model": "fast-model", "items": [ { "clientId": "f-13-1", "text": "...", "rationale": "...", "origin": "ANSWER" } ] }
// POST follow-ups 요청: 미리 만든 예상 꼬리 질문(2026-12-24 더함)
{ "basedOnSeq": 14, "items": [ { "clientId": "p-EQI2026120600000005", "text": "...", "rationale": "", "origin": "PREPARED", "preparedQuestionId": "EQI2026120600000005" } ] }
// PUT refined-transcript 요청
{ "sttModel": "whisper-large-v3", "items": [ { "seq": 1, "speaker": "INTERVIEWER", "speakerMethod": "QUESTION_MATCH",
               "rawText": "...", "refinedText": "...", "startMs": 0, "endMs": 5200, "matchedQuestionId": "EQI2026120600000001" } ] }
// PUT refined-transcript 요청: 면접 도중 Agent 가 다시 켜졌을 때(2026-12-24 더함). 12번까지의 실시간 전사는 그대로 두고 그 뒤에 붙인다
{ "sttModel": "whisper-large-v3", "afterSeq": 12, "items": [ { "seq": 13, "speaker": "CANDIDATE", "speakerMethod": "LLM",
               "rawText": "...", "refinedText": "...", "startMs": 731000, "endMs": 742000, "matchedQuestionId": null } ] }
```

신입 사전 리포트 · 질문을 만드는 동안 Agent 가 읽는 조회(지원자, 질문 유형, JD, 생성 설정, 페르소나)는 18.3 에 있다(2026-12-24).

## 6. 흐름 요약

### 면접 전

1. 신입: 관리자가 채용 시즌에 지원자 파일 · 면접 일정 파일을 올린다(10장). 경력: 채용 시스템에서 지원자 정보와 면접 일정을 불러온다(11장).
2. 백엔드가 지원자마다 사전 리포트, 지원자 × 면접 종류마다 기본 질문 묶음을 만든다(Agent `/new_grad/…` · `/experienced/…`. 18장. 실패하면 스스로 다시 시도). 경력의 HR면접 것은 기술면접이 끝난 뒤에 그 AI 리포트를 실어 만든다(2026-12-21. 11.3).

### 면접 중

0. 신입은 실시간 기능을 쓰지 않는다. 조 면접 화면(12.1)에서 준비된 질문과 예상 꼬리질문을 보며 진행한다.
1. 경력 면접위원이 방에 들어간다: `POST /interviews/{EIV…}/room` → `POST /rooms/{ERM…}/ticket` → Agent WebSocket 연결, `auth`(17장).
2. `POST /rooms/{id}/start`(면접일에만). 마이크 단말이 PCM을 보낸다. 마이크 입장권을 받은 사람이 메인 면접위원이 된다.
3. Agent: 말소리 구간으로 자름 → Whisper → LLM 다듬기 → 화자 판정 → `transcript.final`. 면접관 말이면 준비된 질문·제안한 꼬리질문과 유사도 비교 → `question.matched` 또는 `followup.matched`. 지원자 답이 끝나면 꼬리질문 생성 → `followup.suggested`. 준비된 질문을 물은 것으로 잡히면 그 질문의 숨겨 둔 예상 꼬리 질문을 `PREPARED` 추천으로 바로 보낸다(3.2. 2026-12-24).
4. Agent는 확정 전사와 꼬리질문 후보를 백엔드에 저장(5장). 면접위원마다 질문 목록 · 물었음 · 채택이 따로다(17.3).
5. 면접위원 메모는 없다(2026-12-16. 내 메모를 없앴다). 끝난 면접의 대화 전체는 12.2 의 `transcript` 로 본다.

### 면접 후

1. `POST /rooms/{id}/end` → 백엔드가 AI 리포트 줄을 기다림(`PENDING`)으로 넣고, 작업이 Agent `finalize` 를 부른 뒤 `LIVE` 전사로 리포트를 만든다(17.4). 에이전트가 없거나 꺼져 있거나 실시간 기능을 끈 면접은 만들지 않는다(`SKIPPED`).
2. Agent가 사후 STT를 끝내면 `PUT refined-transcript` → 백엔드가 보정 전사를 바꾸고 `REFINED` 리포트를 다시 만든다. 그 리포트가 만들어지면 면접위원에게 메일을 보낸다(메일 설정이 켜져 있을 때). 사후 STT가 끝내 안 되거나 받아 적은 말이 없으면 Agent가 `POST_STT_FAILED`(`willRetry: false`)로 알리고, 백엔드는 `LIVE` 리포트로 메일을 보낸다(2026-12-24).
3. 관리자는 경력 > 면접 평가(11장), 면접위원은 내 면접(12.2)에서 리포트 · 메일 상태를 본다.

## 7. 에이전트 관리 (제안. 새 목업 v2 기준, 세 레포 합의 전)

아직 세 레포가 합의하지 않은 제안이다. 화면의 모의 서버(`interview-frontend` 의 `src/mocks/server.js`)와 같은 모양으로 백엔드(`agentconfig` 패키지)에 먼저 만들었다. 합의하면서 바뀔 수 있다.

- **에이전트 = 면접 종류 하나.** 구분(`track`) → 유형(`applicantType`) → 면접 종류 여러 개. 면접 종류마다 질문 유형, 질문 생성 설정, 꼬리 질문 추천, 리포트 작성 설정을 가진다.
- 에이전트 유형은 정해진 다섯 가지다(2026-12-29 고객 요청. 앞에는 일곱이었다): 신입 `OPEN` 공채 · `INTERN` 인턴 · `SCHOLARSHIP` 장학생, 경력 `PHD` 신입박사(석사) · `CAREER` 기업체. **경력 지원자의 유형 넷(신입박사 · 기업경력 · 기업경력+박사 · 기업경력+석사)은 채용 담당자 · 면접위원 화면에 그대로 보이는 정보이고(11장), 에이전트는 둘로 묶어 관리한다**: 지원자 유형이 `PHD` 이거나 유형이 없으면 `PHD`(신입박사(석사)) 에이전트를, `CAREER` · `CAREER_PHD` · `CAREER_MASTER` 이면 `CAREER`(기업체) 에이전트를 쓴다. 사전 리포트 · 질문 · 면접 일정 맞추기 · 면접 방 · AI 리포트가 모두 이 에이전트를 따른다. 에이전트의 `applicantType` 에는 `PHD` · `CAREER` 만 온다(화면 이름은 신입박사(석사) · 기업체. 지원자의 `applicantType` 이름과 다르다). 유형마다 면접 종류 둘(신입 `JOB` · `PERSONALITY`, 경력 `TECH` · `HR`. 2026-12-24)로 시작한다. 처음 이름은 구분마다 다르다: 신입은 기술면접 · 임원면접, **경력은 기술면접 · HR면접**(2026-12-17 고객 요청. 이름은 관리자가 고칠 수 있으므로 화면은 서버가 준 이름을 쓴다). 질문 유형은 빈 채로 시작한다.
- **면접 종류의 순서(2026-12-18 바꿈. 사용자 결정)**: 면접 종류를 한 화면 · 한 파일에 늘어놓는 곳은 모두 **직무(신입 `JOB` · 경력 `TECH`) → 인성(신입 `PERSONALITY` · 경력 `HR`) → 그 밖의 면접 종류(더한 순서)** 다. 면접은 대개 직무를 먼저 보고 인성을 보기 때문이다. 서버가 한 곳에서 정한다: 에이전트 목록(`GET /agents`. 유형 안의 순서 `order`), 지원자 목록의 `interviewKinds[]` · `questions[]` · `schedules[]`, 지원자 한 명의 `interviews[]`, 신입 면접 일정의 `kinds[]` · 조 순서 · 일정 파일 칸, 엑셀에 넣을 줄(신입 질문 `kinds` · 지원자마다의 `interviews[]`, 신입 일정 `files[]`). 앞에는 인성 → 직무였다(에이전트 ID 순). 화면은 서버가 준 순서를 그대로 쓴다.
- 경로의 기준은 `/api/v1`. **모두 ADMIN 만** 쓴다(아니면 `403 FORBIDDEN`). 없는 에이전트는 `404 AGENT_NOT_FOUND`.
- 이 절의 입력 오류 코드는 `VALIDATION` 이다(다른 절의 `VALIDATION_FAILED` 와 다르다. 합의할 때 하나로 맞춘다).
- 글 칸은 앞뒤 공백을 떼고 저장한다. 비어 있는 글은 응답에서 `""` 이다.
- **ID 는 글자다**(2026-12-05. 새 DB 구상 `agent-db.md`): 에이전트 `AGT`, 질문 유형 `QTP`, 리포트 항목 `RPI` + 만든 날짜 8자리 + 번호 8자리(예 `AGT2026120500000001`). 경로의 `{id}` · `{questionTypeId}`, 요청의 `agentId` · `ids` 도 글자다. 전에는 숫자였다.
- **지우면 줄이 남고 지움 표시만 된다**(면접 종류, 질문 유형, 리포트 항목). 지운 것은 없는 것과 같다(목록에 없고 404). 지운 이름 · 코드는 다시 쓸 수 있다.
- 2026-12-14에 목업(참고 목업 v4 · v9의 한 화면 에이전트 관리)과 12/14 DB 설계(`agent.md`)에 맞춰 바꾼 것: 질문 유형에 `purpose` · `rank` · `group` · `onlyFill`, 순서 저장에 `ranks`. `Agent.order` 는 유형 안에서 에이전트 ID 순(= 더한 순서)으로 셈한다(칸 `sort_order` 없앰. 응답 모양은 같다). `everUsed` 는 그대로 두었다가 2026-12-15 에 없앴다(7.2). `QuestionPrep` 의 `banAt` · `banBy` 와 `setting.savedAt` · `savedBy` 는 생성 설정 줄 하나의 마지막 저장(같은 값)이다(따로 남기던 칸 넷 없앰).
- 2026-12-05에 목업과 새 DB 구상에 맞춰 바꾼 것: 질문 유형의 대상 조건이 조건 목록에서 글 한 덩이(`target` · `rule` · `unsure` · `testedRule`. `testedRule` 은 2026-12-15 에 없앴다)로, 질문 생성 설정에서 기본 페르소나(`personaId` · `personaOff`)가 빠짐, 리포트 항목이 `id` 를 주고받음, 글 길이 오류 `TEXT_TOO_LONG`, 경로 넷(`applicant-sources`, `question-types/test` · `importable` · `import`)을 더함.

### 7.1 경로

| 메서드 | 경로 | 요청 | 응답 |
| --- | --- | --- | --- |
| GET | `/agents` | | `{ items: [Agent] }` 구분(신입 → 경력), 유형, 유형 안의 순서대로 |
| GET | `/agents/{id}` | | `Agent` |
| POST | `/agents` | `{ track, applicantType, name, code, liveEnabled, copyFrom }` | `Agent`(사용 여부 N) |
| PATCH | `/agents/{id}` | `{ name, code, liveEnabled, enabled }` 가운데 보낸 것만 | `Agent` |
| DELETE | `/agents/{id}` | | `{ "ok": true }` |
| GET | `/agents/{id}/question-types` | | `QuestionPrep` |
| PUT | `/agents/{id}/question-ban` | `{ ban }` | `QuestionPrep` |
| PUT | `/agents/{id}/question-setting` | `{ maxQuestions, maxFollowUps }` | `QuestionPrep` |
| POST | `/agents/{id}/question-types` | `QuestionTypeInput` | `QuestionType`(우선순위 맨 아래) |
| PUT | `/agents/{id}/question-types/{questionTypeId}` | `QuestionTypeInput` | `QuestionType` |
| DELETE | `/agents/{id}/question-types/{questionTypeId}` | | `204` |
| POST | `/agents/{id}/question-types/order` | `{ ids: [전체를 새 순서로], ranks: { "질문 유형 id": 순위 } }` | `QuestionPrep` |
| GET | `/agents/{id}/applicant-sources` | | `{ items: [ApplicantSource] }` 대상 조건에서 고를 수 있는 지원자 정보와 항목 |
| GET | `/agents/{id}/question-types/importable` | | `{ groups: [{ agentId, label, items: [QuestionType] }] }` |
| GET | `/agents/{id}/follow-up` | | `FollowUpSetting` |
| GET | `/agents/{id}/follow-up/default` | | `{ prompt, count, ban }` |
| PUT | `/agents/{id}/follow-up` | `{ prompt, count, ban }` | `FollowUpSetting` |
| POST | `/agents/{id}/follow-up/test` | `{ answer, setting: { prompt, count, ban } }` | `{ items: ["꼬리 질문 글"] }` |
| GET | `/agents/{id}/report` | | `ReportSetting` |
| GET | `/agents/{id}/report/default` | | `{ items, include, prompt }` |
| PUT | `/agents/{id}/report` | `{ items: [{ id, name, description }], include, prompt }` | `ReportSetting` |

### 7.2 응답 모양

```json
// Agent
{ "id": "AGT2026120500000009", "track": "EXPERIENCED", "applicantType": "CAREER", "interviewType": "HR", "name": "HR면접", "order": 1,
  "liveEnabled": true, "enabled": true,
  "questionTypes": [ { "id": "QTP2026120500000041", "name": "지원 동기와 기대", "enabled": true } ],
  "maxQuestions": 5, "maxFollowUps": 2, "followUpCount": 2, "reportItemCount": 3,
  "use": { "applicants": 0, "interviews": 0, "any": false }, "last": false }

// QuestionPrep
{ "ban": "", "banAt": null, "banBy": null,
  "items": [ QuestionType ],
  "setting": { "maxQuestions": 5, "maxFollowUps": 2, "savedAt": null, "savedBy": null },
  "limits": { "maxQuestions": { "min": 1, "max": 10 }, "maxFollowUps": { "min": 0, "max": 4 } } }
// maxQuestions 의 뜻(2026-12-28): 신입(NEW_GRAD)은 사용 중인 질문 유형마다 만드는 질문 수다(유형이 3개이고 5면 15개까지). 경력은 면접 종류 하나의 전체 질문 수다.
// limits.maxQuestions 는 에이전트의 구분마다 다르다(2026-12-29 고객 요청): 신입 1~10(위 예), 경력 1~20. 화면은 이 값으로 입력 범위를 정한다.

// QuestionType
{ "id": "QTP2026120500000041", "name": "...", "description": "...", "criteria": "...", "purpose": "개인 역할, 협업",
  "rank": 2, "group": "경험 심층형", "onlyFill": false,
  "target": "RULE", "rule": "「학력사항.환산학점」이 4.0 이상인 지원자", "unsure": "SKIP",
  "examples": "", "fallback": "", "ban": "", "enabled": true, "updatedAt": "2026-11-28T10:00:00+09:00", "updatedBy": "관리자 이름" }

// ApplicantSource
{ "key": "applicant_education", "name": "학력사항", "rows": "many", "toAgent": true,
  "fields": [ { "key": "gpa_converted", "name": "환산학점", "type": "num", "hint": "" } ] }

// FollowUpSetting
{ "prompt": "...", "count": 2, "ban": "", "updatedAt": null, "updatedBy": null }

// ReportSetting
{ "items": [ { "id": "RPI2026120500000007", "name": "직무 역량", "description": "..." } ],
  "include": { "good": true, "bad": true, "quote": true, "unknown": false },
  "prompt": "...", "updatedAt": null, "updatedBy": null }
```

- `Agent.interviewType` 은 면접 종류 코드, `name` 은 화면에 보이는 이름, `order` 는 유형 안의 순서다. `questionTypes` 는 우선순위 순이다.
- `Agent.followUpCount` 는 면접 중 한 번에 추천하는 꼬리 질문 수(`FollowUpSetting.count`), `reportItemCount` 는 리포트 항목 수다.
- `Agent.use` 는 이 면접 종류가 쓰인 곳이다: 이 면접 종류로 질문을 만든 지원자 수, 면접 일정 수(2026-12-15 질문 은행의 질문 수 `bank` 를 없앴다). `applicants` 는 이 면접 종류의 질문 묶음이 있는 지원자 수(신입 + 경력), `interviews` 는 이 면접 종류에 맞춰진 경력 면접 일정 수다(신입 면접 일정은 면접 종류를 가리키지 않아 세지 않는다). 둘 가운데 하나라도 있으면 지우기와 코드 바꾸기가 409 `AGENT_IN_USE` 다. `last` 는 유형의 마지막 면접 종류인가.
- `everUsed`(사용 여부를 켠 적이 있는가)는 2026-12-15 에 없앴다(DB 칸 `agent.has_been_enabled` 를 없앴다). 질문을 만들고 보여 주는 면접 종류는 이제 "사용 중(`enabled`)이거나 이 면접 종류로 만든 질문이 있는(`use.applicants` 가 1 이상)" 것이다: 신입 · 경력 지원자의 질문, 경력 면접 일정의 `kindMissing`(17장). 사용 여부를 꺼도 이미 만든 질문은 계속 보인다.
- `QuestionPrep.items` 의 순서가 보이는 순서이고, 우선순위는 `rank` 다(1부터, 순서대로 줄지 않고 하나씩만 는다. 같은 수면 같은 순위 묶음). `group` 은 묶음 이름으로 같은 `rank` 의 질문 유형은 같은 값이다. `onlyFill` 은 모자랄 때만, `purpose` 는 확인하려는 것(18.3 의 질문 유형 조회로 Agent 에 간다). `limits` 는 화면이 질문 수의 범위를 읽는 곳이다(백엔드 설정 `app.agent-config.*`).
- `QuestionType.target` 은 `RULE`(조건에 해당하는 지원자) · `ALL`(모든 지원자). `rule` 은 「지원자 정보.항목」을 넣은 대상 조건 글이고 `ALL` 이면 `""`. `unsure` 는 판단이 애매할 때 `SKIP`(질문을 만들지 않음) · `ASK`(질문을 만듦). `testedRule`(마지막으로 실제 지원자로 테스트한 대상 조건 글)은 2026-12-15 에 없앴다(대상 조건 테스트를 없앴다. 아래). `onlyFill` · `unsure` · `fallback` · `group` 은 저장하고 화면에 보일 뿐, 18.3 의 질문 유형 조회에 싣지 않아 2026-12-24 부터 질문 만들기에 쓰이지 않는다.
- `ApplicantSource`: `key` 는 지원자 정보(표)의 키, `rows` 는 지원자 한 명에 한 줄(`one`) · 여러 줄(`many`) · 시스템 계산(`calc`). `toAgent`(2026-12-16 더함)는 그 값이 Agent 로 가는가다. `false`(2026-12-23 부터 없다. 그전에는 경력 첨부파일)면 조건에 적을 수는 있지만 AI 가 보지 못해 화면이 그렇게 알린다. `true` 인 것은 4.1 의 `candidate.profile` 에 같은 이름으로 실린다. `fields[].type` 은 값의 종류 `date` · `num` · `code` · `text` · `calc`. 구분(신입 · 경력)에 따라 목록이 다르고 마지막 묶음이 시스템 계산(`key: "calc"`)이다. 이름 · 학교명(2026-12-23 뺌) · 블라인드 항목 · 연결용 키는 목록에 없다.
- 저장한 적 없는 꼬리 질문 추천 · 리포트 작성 설정은 기본값이고 `updatedAt` · `updatedBy` 가 `null` 이다(서버가 기본값으로 채운 줄). `.../default` 의 응답에는 그 두 값이 없고 리포트 항목의 `id` 도 없다.
- `updatedBy` · `banBy` · `savedBy` 는 저장한 사람의 이름이다(DB 에는 녹스아이디를 남기고 읽을 때 이름을 찾는다. 사용자 목록에 없는 녹스아이디면(퇴사 등) `"-"`. 2026-12-05. 전에는 ID 그대로). 저장한 적이 없으면 `null` 이다(DB 에는 그 자리에 `SYSTEM` 이 들어 있다).

### 7.3 규칙과 오류

**면접 종류 추가 (`POST /agents`)**

- `copyFrom` 은 `{ agentId, parts }` 또는 `null`. `parts` 는 `"QUESTION"`(질문 유형 · 질문 생성 설정 · 공통 금지 질문), `"FOLLOW_UP"`, `"REPORT"` 가운데 고른 것이고, 보내지 않으면 셋 다다. 복사한 질문 유형(대상 조건 · 순위 · 묶음 이름 포함)과 리포트 항목은 새 `id` 를 받는다. 복사하지 않은 부분은 기본값으로 채운다(질문 유형은 빈 채).
- `liveEnabled` 를 보내지 않으면 복사 원본의 값, 복사하지 않으면 `false`.
- 신입(`track` 이 `NEW_GRAD`)은 면접 방이 없어 면접 AI 를 쓰지 않는다(2026-12-15): POST · PATCH 에 `liveEnabled: true` 를 보내면 `400 VALIDATION` "신입 면접 종류는 면접 AI를 쓰지 않습니다." 화면은 신입에서 이 스위치를 보이지 않는다.
- 신입의 코드는 시스템이 `KIND_` + 에이전트 ID 의 날짜 · 번호 16자리로 붙인다(예 에이전트 `AGT2026120500000031` → `KIND_2026120500000031`. 보낸 `code` 는 쓰지 않는다. 2026-12-05. 전에는 `KIND{id}`).
- `applicantType` 은 에이전트 유형 다섯(신입 `OPEN` · `INTERN` · `SCHOLARSHIP`, 경력 `PHD` · `CAREER`. 2026-12-29) 가운데 하나여야 하고, `track` 은 그 유형의 구분(신입 셋은 `NEW_GRAD`, 경력 둘은 `EXPERIENCED`)과 같아야 한다. 지원자에게만 붙는 `CAREER_PHD` · `CAREER_MASTER` 로는 만들 수 없다. 아니면 400 `VALIDATION`. 유형을 늘리려면 프로그램을 고친다(2026-12-15). 경력은 `code` 가 필수이고 대문자로 바꿔 저장한다.
- 검사 순서와 오류:

| 상태 | code | 메시지 |
| --- | --- | --- |
| 400 | `VALIDATION` | 구분과 유형을 확인해 주세요. |
| 400 | `VALIDATION` | 면접 종류 코드를 적어 주세요. (경력인데 `code` 가 빔) |
| 400 | `VALIDATION` | 면접 종류 이름을 적어 주세요. |
| 400 | `VALIDATION` | 면접 종류 이름은 20자까지 쓸 수 있습니다. |
| 409 | `AGENT_NAME_DUPLICATE` | 같은 유형에 같은 이름의 면접 종류가 있습니다. |
| 400 | `VALIDATION` | 면접 종류 코드는 영문 대문자 · 숫자 · _ · - 로 30자까지 적어 주세요. |
| 409 | `AGENT_CODE_DUPLICATE` | 같은 유형에 같은 코드의 면접 종류가 있습니다. |
| 404 | `AGENT_NOT_FOUND` | 에이전트를 찾을 수 없습니다. (`copyFrom.agentId`) |
| 400 | `COPY_TRACK_MISMATCH` | 신입과 경력은 참고하는 지원자 정보가 달라 서로 복사할 수 없습니다. |

**고치기 (`PATCH /agents/{id}`)**

- 보낸 것만 바꾼다.
- 이름 · 코드의 검사는 추가와 같다(자기 자신은 빼고 본다).
- `400 VALIDATION` "신입의 면접 종류 코드는 시스템이 정합니다.", `409 AGENT_IN_USE` "이 면접 종류로 만든 질문이나 면접 일정이 있어 코드를 바꿀 수 없습니다."(쓰인 곳이 있는데 코드를 다른 값으로 바꿀 때).

**지우기 (`DELETE /agents/{id}`)**

- 면접 종류와 그 설정(질문 유형, 질문 생성 설정, 꼬리 질문 추천, 리포트 작성, 리포트 항목)을 함께 지움 표시한다.
- `409 AGENT_LAST` "유형마다 면접 종류가 하나는 있어야 합니다.", `409 AGENT_IN_USE` "이 면접 종류로 만든 질문(n명) · 면접 일정(n건)이 있어 지울 수 없습니다. 대신 사용 여부를 N으로 바꿔 주세요."(0 인 것은 빼고 적는다).

**질문 준비**

- `QuestionTypeInput`: `{ name, description, criteria, purpose, group, onlyFill, target, rule, unsure, examples, fallback, ban, enabled }`(2026-12-14 `purpose` · `group` · `onlyFill` 더함. `rank` 는 순서 저장으로 정하고 이 입력에서는 받지 않는다). `onlyFill` 은 `true` 가 아니면 `false`. `group` 을 저장하면 같은 `rank` 의 다른 질문 유형도 그 이름으로 바뀐다. `target` 은 `"ALL"` 이 아니면 `"RULE"`, `unsure` 는 `"ASK"` 가 아니면 `"SKIP"`, `enabled` 는 `false` 가 아니면 `true`. `target` 이 `ALL` 이면 `rule` 은 비워 저장한다. `testedRule` 을 보내도 무시한다(2026-12-15).
- 설정은 저장한 뒤에 만드는 질문부터 쓰인다. 이미 만든 질문은 바뀌지 않는다. 질문 유형(사용 중인 것, 우선순위 순)과 금지 질문은 Agent 가 18.3 의 조회로 받아 간다(2026-12-24. 그전에는 사전 리포트 요청에 실어 보냈다). 리포트 작성 설정(항목 · 정리할 내용 · 지침)은 경력의 면접 뒤 리포트 요청에 실어 보낸다(4.3 의 `reportSetting`. 2026-12-25).
- 쓸 수 없는 항목이나 모호한 표현이 `rule` 에 있어도 서버는 막지 않는다(화면이 저장 전에 묻는다).

| 상태 | code | 메시지 |
| --- | --- | --- |
| 400 | `VALIDATION` | 질문 유형 이름, 설명, 질문 생성 기준을 채워 주세요. |
| 400 | `VALIDATION` | 대상 조건을 적어 주세요. (`target` 이 `ALL` 이 아닌데 `rule` 이 빔) |
| 400 | `TEXT_TOO_LONG` | {칸 이름} {n}자까지 적을 수 있습니다. (아래 글 길이) |
| 409 | `QUESTION_TYPE_EXISTS` | 같은 이름의 질문 유형이 이미 있습니다. (같은 에이전트 안에서) |
| 404 | `QUESTION_TYPE_NOT_FOUND` | 질문 유형을 찾을 수 없습니다. (다른 에이전트의 질문 유형, 지운 질문 유형도) |
| 400 | `VALIDATION` | 질문 유형 순서를 다시 확인해 주세요. (`ids` 에 빠지거나 남는 id) |
| 400 | `VALIDATION` | 질문 유형의 순위를 다시 확인해 주세요. (`ranks` 가 첫 줄 1, 다음 줄은 앞과 같거나 하나 크게가 아님) |
| 400 | `VALIDATION` | 질문은 1~10개, 예상 꼬리 질문은 0~4개 사이에서 정해 주세요. (경력 에이전트는 "1~20개". 2026-12-29) |

- 글 길이(DB 칸의 길이. 넘으면 `400 TEXT_TOO_LONG`): 질문 유형 이름 100자 · 설명 500자 · 확인하려는 것 200자 · 묶음 이름 50자 · 대상 조건 1,000자 · 질문 예시 1,000자 · 대체 질문 500자 · 금지 질문 1,000자, 공통 금지 질문 1,000자, 꼬리 질문 추천의 금지 질문 1,000자, 리포트 항목 이름 100자 · 기준 500자. 질문 생성 기준 · 꼬리 질문 지침 · 리포트 작성 지침은 긴 글(CLOB)이고 백엔드가 4,000자까지만 받는다(넘으면 `400 TEXT_TOO_LONG`).
- 새 질문 유형과 가져온 질문 유형은 맨 아래, 순위도 맨 아래 하나 더다. `order` 의 `ranks` 를 보내지 않으면 한 줄에 한 순위다. 순서를 저장하면 같은 순위의 묶음 이름을 묶음의 첫(비어 있지 않은) 값으로 맞춘다.
- 질문 유형을 지우면 남은 것의 순서와 순위를 1부터 빈틈없이 다시 매긴다(묶음은 그대로).

**대상 조건에서 고르는 항목 (`GET applicant-sources`)**

- 표로 두지 않고 서버 코드가 준다. 화면은 이 목록으로 「지원자 정보.항목」을 넣고, 목록에 없는 항목을 적으면 저장 전에 알린다.

**대상 조건 테스트 (2026-12-15 없앰)**

- 2026-12-15 결정으로 에이전트 관리의 "실제 지원자로 테스트"를 없앴다. 경로 `POST /agents/{id}/question-types/test`, 그 오류(`NO_APPLICANTS` 등), 백엔드 → Agent `POST /internal/v1/question-types/rule-test`, 질문 유형의 `testedRule` 은 더 없다.

**다른 면접 종류에서 가져오기 (`GET importable`)**

- 가져올 수 있는 것은 같은 구분의 다른 면접 종류(다른 유형 포함)에 있는 질문 유형이다(같은 구분이면 지원자 정보가 같다). `groups[].label` 은 "유형 이름 · 면접 종류 이름", 질문 유형이 없는 면접 종류는 빠진다.
- 2026-12-15: `POST import` 를 없앴다. 가져오기도 다른 고치기처럼 저장 줄로 저장한다. 화면은 고른 것을 우선순위 맨 아래에 "새로 추가"(하나씩 새 순위, `group` 은 비움)로 붙이고, "저장"을 누를 때 `POST question-types` 로 만든다. 그래서 `items` 는 `QuestionType` 의 고칠 칸을 모두 내려 준다(`id` · `rank` · `updatedAt` 은 원본 것이라 화면이 쓰지 않는다).
- 같은 이름이 있으면 화면이 " (가져옴)", 그래도 있으면 " (가져옴 2)" … 를 붙인다(앞서 붙은 것은 떼고 붙이며, 100자를 넘으면 앞 이름을 줄인다). 저장할 때 이름이 겹치면 `POST question-types` 의 검사대로 막힌다.

**꼬리 질문 추천**

- `PUT follow-up`: `prompt` 가 비면 `400 VALIDATION` "AI에게 주는 지침을 적어 주세요." `ban` 이 1,000자를 넘으면 `400 TEXT_TOO_LONG`. `count` 는 1~3 으로 맞춘다(숫자가 아니거나 0 이면 1). `usePersonaTone`(페르소나 반영)은 2026-12-15 에 없앴다(DB 칸 `follow_up_setting.use_persona_tone` 을 없앴다. 보내도 무시한다). 면접 중 꼬리 질문 추천은 그 면접의 질문 묶음에 페르소나가 있으면 늘 그것을 따른다(5장 context 의 `persona`).
- 기본값: 지침 "답변에서 구체적이지 않은 부분을 찾아 사실과 본인의 역할을 확인하는 질문을 만든다.", 2개, 금지 질문은 경력만 "전 직장의 영업 비밀에 해당하는 내용은 묻지 않는다."
- `POST follow-up/test`: 저장하기 전의 값(`setting`)으로 꼬리 질문을 만들어 본다. 저장하지 않는다. `setting.count` 는 1~3 으로 맞추고, 응답의 글은 그 수까지다.
  - `409 LIVE_DISABLED` "면접 AI를 쓰지 않는 에이전트는 실시간 꼬리 질문이 없어 테스트할 수 없습니다.", `400 VALIDATION` "샘플 답변을 적어 주세요.", Agent 호출 실패는 `502`(`AGENT_UNAVAILABLE`, `MODEL_FAILED`).
  - 글은 Agent 가 만든다: 백엔드 → Agent `POST /internal/v1/follow-ups/test` (`X-Internal-Key`). 지원자 정보는 보내지 않는다.

```json
// POST /internal/v1/follow-ups/test 요청
{ "answer": "샘플 답변", "prompt": "지침", "count": 2, "ban": "", "track": "EXPERIENCED", "interviewTypeName": "기술면접" }
// 응답
{ "items": ["꼬리 질문 글"] }
```

**리포트 작성**

- `PUT report` 의 검사 순서:

| 상태 | code | 메시지 |
| --- | --- | --- |
| 400 | `VALIDATION` | 리포트 항목의 이름을 채워 주세요. (항목이 없거나 이름이 빈 항목이 있음) |
| 400 | `TEXT_TOO_LONG` | 리포트 항목 이름은 100자까지 · 리포트 항목의 기준은 500자까지 적을 수 있습니다. |
| 409 | `REPORT_ITEM_EXISTS` | 같은 이름의 리포트 항목이 있습니다. |
| 400 | `VALIDATION` | 리포트 항목마다 정리할 내용을 하나 이상 골라 주세요. (`include` 가 모두 `false`) |
| 400 | `VALIDATION` | 리포트 작성 지침을 적어 주세요. |
| 400 | `VALIDATION` | 리포트 항목은 30개까지 둘 수 있습니다. |

- 리포트 항목은 `id` 를 주고받는다(2026-12-05): 이 에이전트에 있던 `id` 면 그 항목을 고치고(순서 · 이름 · 기준), `id` 가 없거나 모르는 `id` 면 새 항목이다(다른 에이전트의 것 · 기본값 포함. 같은 `id` 를 두 번 보내면 둘째부터 새 항목). 보내지 않은 항목은 지움 표시한다. 순서가 리포트에 나오는 순서다. 경력 면접 평가가 항목 `id` 를 가리키므로 이름을 고쳐도 평가가 남는다.
- 기본값: `include` 는 `good` · `bad` · `quote` 켬, `unknown` 끔. 지침 "점수나 등급은 매기지 않는다. 리포트 항목마다 잘 드러난 부분과 미흡했던 부분을 서술하고 근거가 된 답변을 인용한다. 합격 여부 판단은 쓰지 않는다." 리포트 항목은 경력의 `TECH` 면 보유 역량 및 업무 경험 및 성과 · 보유기술/자격증/외국어 · 조직적응 · 종합의견, 신입의 `JOB` 이면 직무 역량 · 문제 해결 · 협업과 소통, 그 밖의 경력은 직무 및 경력에 대한 이해 · 성격/문화적 적합성/열정/소통 · 지식/경험/창의성 · 종합의견, 그 밖의 신입은 협업과 소통 · 태도와 책임감 · 가치관.

## 8. 사용자와 권한 (제안. 새 목업 v2 기준, 세 레포 합의 전)

아직 세 레포가 합의하지 않은 제안이다. 화면의 모의 서버(`interview-frontend` 의 `src/mocks/server.js`)와 같은 모양으로 백엔드(`user` 패키지)에 먼저 만들었다. 합의하면서 바뀔 수 있다.

- 경로의 기준은 `/api/v1`. 날짜는 `YYYY-MM-DD`, "오늘"은 서버의 업무 시간대(`app.time-zone`, 기본 Asia/Seoul)의 날짜다.
- 역할은 둘이다: `ADMIN`(관리자), `INTERVIEWER`(면접위원). 화면에는 하나로 보인다(관리자 권한이 있으면 `ADMIN`).
- (2026-12-06) 권한의 원본은 권한 표 `ITV_PERM_ASGN`(옛 이름 `permission_assignment`. 새 DB 구상 `system-db.md` 2절 · 3.2절)다. 관리자는 개인 관리자 줄(받은 곳 `MANUAL`) 또는 그 사람의 부서 관리자 줄, 면접위원 권한은 받은 곳(신입 일정 · 경력 일정)마다 줄 하나다. 처음 관리자는 백엔드 설정 `app.permission.initial-admins`(녹스아이디)로 서버가 뜰 때 넣는다.

### 8.1 경로

| 메서드 | 경로 | 요청 | 응답 |
| --- | --- | --- | --- |
| GET | `/admin/users` | | `{ items: [Department · User] }` 관리자 부서(부서 이름 순) 먼저, 그다음 관리자, 그 안에서는 이름 순(한글). 사람은 지금 쓸 수 있는 개인 관리자 줄이나 면접위원 줄이 있는 사람만 나온다(8.3). 읽기 전에 면접위원 권한을 다시 맞춘다. **ADMIN** |
| GET | `/admin/users/lookup?employeeNo=` | | `{ employeeNo, name, department }` 인사 정보에서 찾은 한 사람. **ADMIN** |
| POST | `/admin/users` | `{ employeeNo, role }` (`role` 은 `ADMIN` 만) 또는 `{ departmentCode, role }`(2026-12-06 더함) | `User` 또는 `Department`. 관리자 추가(사람 또는 부서). **ADMIN** |
| GET | `/admin/departments?q=` | | `{ items: [{ code, name, memberCount, admin }] }` 부서 이름 · 코드로 찾기(8개까지. `q` 가 비면 빈 목록). `admin` 은 이미 관리자 권한이 있는 부서인가. 2026-12-06 더함. **ADMIN** |
| DELETE | `/admin/departments/{code}` | | 204. 그 부서의 관리자 권한을 뺀다. 2026-12-06 더함. **ADMIN** |
| PATCH | `/admin/users/{employeeNo}` | `{ role }` | `User` + `listed`. 역할 바꾸기(= 개인 관리자 권한 주기 · 빼기). 2026-12-06 숫자 `{id}` 에서 사번으로, 2026-12-18 녹스아이디로 바꿈. **ADMIN** |

- `/admin/users…` 는 관리자가 아니면 `403 FORBIDDEN`.
- 2.1 인증의 응답(로그인 · 토큰 갱신의 `user`, `GET /me`)은 `User` 와 같은 모양이다(`me` 는 없다). 2026-12-06 에 숫자 `id` · 담당 직무 `jobCodes` 를 뺐다(사람은 녹스아이디로 가리킨다. 새 DB 구상에 칸이 없다).

### 8.2 응답 모양

```json
// User (사용자 목록의 한 줄, 추가 · 역할 바꾸기의 응답, 로그인 응답의 user · GET /me). 사람은 녹스아이디로 가리킨다(2026-12-06 사번, 2026-12-18 녹스아이디)
{
  "kind": "USER",                           // 목록의 줄 종류. 사람은 USER
  "employeeNo": "E1002", "name": "박준호", "department": "SW개발1그룹",   // 이름 · 부서는 사내 사람 정보(USERS)에서. 없으면 "-"
  "role": "INTERVIEWER",                    // 관리자 권한(개인 · 부서)이 있으면 ADMIN
  "adminVia": null,                         // 관리자 권한을 받은 곳: PERSON(개인) · DEPARTMENT(부서로만) · null(관리자 아님)
  "hasGrant": true,                         // (2026-12-06 더함) 지금 쓸 수 있는 면접위원 권한 줄이 있는가(역할과 상관없이). 관리자 권한을 빼면 면접위원으로 남는가
  "roleAt": "2026-11-27T10:00:00+09:00",   // 그 역할의 권한 줄을 넣은 때(아래)
  "roleBy": "김서연",                        // 그 줄을 넣은 사람의 이름. 서버가 넣은 줄(SYSTEM)이면 null
  "grant": Grant,                           // 면접위원 권한. 관리자는 null
  "me": false                               // 지금 로그인한 본인인가. 목록 · 추가 · 역할 바꾸기의 응답에만 있다(로그인 응답과 /me 에는 없다)
}
// 역할 바꾸기의 응답에는 "listed": true | false 가 더 붙는다: 바꾼 뒤에도 목록에 사람으로 나오는가(관리자 권한을 뺀 사람이 맡은 면접이 없으면 빠진다)

// Department (2026-12-06 더함. 관리자 권한이 있는 부서. 사용자 목록의 맨 앞에 한 줄씩, 부서 추가의 응답)
{
  "kind": "DEPARTMENT", "code": "D2001", "name": "SW개발1그룹", "department": "SW개발1그룹", "role": "ADMIN",
  "memberCount": 3,                         // 그 부서에 든 사람 수
  "roleAt": "2026-12-06T10:00:00+09:00", "roleBy": "김서연",   // 준 때와 준 관리자의 이름
  "me": false                               // 내가 그 부서에 들어 있는가
}

// Grant (면접위원 권한)
{
  "newGradLast": "2026-12-01",      // 신입 면접 가운데 마지막 면접일. 없으면 null
  "experiencedLast": "2026-12-03",  // 경력 면접 가운데 마지막 면접일. 없으면 null
  "lastDate": "2026-12-03",         // 둘 가운데 늦은 날
  "newGradExpiresOn": "2026-12-04", // (2026-12-06 더함) 받은 곳별 만료일. 그 곳의 줄이 없으면 null
  "experiencedExpiresOn": "2026-12-06",
  "expiresOn": "2026-12-06",        // 만료일 = lastDate + 3일(둘 가운데 늦은 쪽). 이날까지 쓸 수 있다
  "sources": ["NEW_GRAD_SCHEDULE", "EXPERIENCED_SCHEDULE"],   // 지금 쓸 수 있는 권한 줄의 받은 곳
  "daysLeft": 8,                    // 오늘부터 만료일까지 남은 날. 만료일 당일이 0
  "state": "ACTIVE"
}
// 지금 쓸 수 있는 면접위원 권한 줄이 없는 면접위원. 이런 사람은 목록에 나오지 않고 로그인도 막히므로,
// 로그인 막기를 끈 때(app.grant.enforce-on-login=false)만 보인다
{ "sources": [], "state": "NONE" }
```

- `sources` 의 값: `NEW_GRAD_SCHEDULE`(신입 면접 일정) · `EXPERIENCED_SCHEDULE`(경력 면접 일정) · `MANUAL`(관리자가 줌). 2026-12-06 에 새 DB 구상의 이름으로 바꿨다(앞에는 `NEW_GRAD` · `EXPERIENCED`). 면접위원 권한은 일정으로만 생기므로 `MANUAL` 은 나오지 않는다.
- (2026-12-06) 받은 곳별 마지막 면접일(`newGradLast` · `experiencedLast`)은 그 곳의 권한 줄의 끝(만료일 다음 날 0시)에서 거꾸로 센 날이다. 끝난 줄의 곳은 `null` 이고 `sources` 에서도 빠진다.

| `state` | 뜻 |
| --- | --- |
| `ACTIVE` | 사용 중 |
| `SOON` | 곧 만료. 만료일까지 3일 안(`0 <= daysLeft <= 3`) |
| `NONE` | 지금 쓸 수 있는 면접위원 권한이 없다(받은 적이 없거나 기한이 지나 줄을 지웠다) |

- 없앴다(2026-12-06): `REVOKED`(회수됨). 기한이 지난 권한 줄은 지우므로(새 DB 구상 `system-db.md` 2절 4번) 남지 않는다.

### 8.3 규칙과 오류

**면접위원 권한** (2026-12-06 권한 표로 바꿈)

- 받은 곳(신입 일정 `NEW_GRAD_SCHEDULE` · 경력 일정 `EXPERIENCED_SCHEDULE`)마다 권한 줄 하나. 줄의 끝 = 그 곳에서 맡은 **마지막 면접일 + 3일**의 다음 날 0시이고, 만료일(`expiresOn`)은 그 전날이다(만료일 당일까지 쓴다). 신입 줄과 경력 줄이 따로라 늦은 쪽까지 쓴다. 숫자는 백엔드 설정(`app.grant.days`, `app.grant.soon-days`)이다.
- 줄은 사용자 목록을 읽을 때와 로그인(토큰 갱신 포함)할 때 면접 일정으로 만들거나 끝을 다시 계산한다(등록 · 수정아이디 `SYSTEM`). 일정이 바뀌면 만료일도 바뀐다(면접이 늘면 늘고 당겨지면 준다). 면접에서 모두 빠진 사람의 줄은 그대로 둔다. 이미 끝난 일정으로는 줄을 다시 만들지 않는다.
- 끝난 줄(끝 ≤ 지금)은 쓸 수 없고, 서버가 지운다(`app.permission.expire-poll-millis` 마다. 지운 줄은 서버 로그에 남는다).
- 상태는 저장하지 않고 읽을 때 지금 시각으로 계산한다.
- 관리자는 이 규칙을 받지 않는다(`grant: null`). 면접위원을 관리자로 바꾸면 기한이 없어지고, 관리자를 면접위원으로 바꾸면 남아 있는 면접위원 줄로 다시 본다(없으면 `NONE`).
- **마지막 면접일을 읽는 곳**: 신입은 지우지 않은 채용 시즌(마감했는지는 보지 않는다. 2026-12-23)의 평가위원조에 든 면접위원과 그 조의 면접일(10장), 경력은 면접 일정의 면접위원과 면접일(11장)이다(`user.service.GrantSource` 의 구현 둘). 사람은 녹스아이디로 가리킨다. 사용자 표는 없다(2026-12-06 없앰): 일정에 든 사람은 면접위원 권한 줄이 생겨 목록 · 로그인에 나온다.

**목록에 나오는 사람 · 역할을 정한 때와 사람** (2026-12-06)

- 사람 줄은 지금 쓸 수 있는 **개인 관리자 줄** 또는 **면접위원 줄**이 있는 사람이다. 기한이 지나 줄이 지워진 사람, 관리자 권한을 뺐는데 맡은 면접이 없는 사람은 나오지 않는다(다음에 면접 일정에 들어가면 다시 나온다). 부서로만 관리자인 사람은 사람 줄로 나오지 않고 부서 줄로 보인다(면접위원 줄도 있으면 사람 줄에 `adminVia: DEPARTMENT` 로 나온다).
- `roleAt` · `roleBy` 는 그 사람의 지금 역할을 준 권한 줄의 등록일 · 등록아이디다: 개인 관리자면 개인 관리자 줄, 부서로만 관리자면 그 부서 줄, 면접위원이면 지금 쓸 수 있는 면접위원 줄 가운데 먼저 넣은 줄. 등록아이디는 녹스아이디라 이름(USERS)으로 바꿔 주고, 서버가 넣은 줄(`SYSTEM`)이면 `null` 이다.

**로그인 막기** (`POST /auth/dev-login`, `GET /auth/sso/login`, `POST /auth/refresh`. 2026-12-06 부터 관리자 권한도 없고 면접위원 권한 줄도 없는 사람 모두)

| 상태 | code | 메시지 |
| --- | --- | --- |
| 403 | `GRANT_NONE` | 맡은 면접이 없어 면접위원 권한이 없습니다. 면접 일정에 들어가면 권한이 생깁니다. (지금 쓸 수 있는 면접위원 권한 줄이 없음) |

- 없앴다(2026-12-06): `GRANT_EXPIRED`. 기한이 지난 줄은 지우므로 받은 적이 없는 사람과 같이 `GRANT_NONE` 이다.

- 백엔드 설정 `app.grant.enforce-on-login=false` 로 끌 수 있다.

**인사 정보 찾기 · 관리자 추가** (Knox ID 는 앞뒤 공백만 떼고 대소문자는 바꾸지 않는다(2026-12-18). 검사 순서대로)

| 상태 | code | 메시지 |
| --- | --- | --- |
| 409 | `USER_EXISTS` | 이미 관리자입니다. (개인 관리자 줄이 있는 사람) / 이미 목록에 있는 면접위원입니다. 목록에서 눌러 관리자로 바꿔 주세요. (면접위원 줄이 있는 사람). 2026-12-06 에 "목록에 나오는 사람"으로 바꿨다(앞에는 사용자 표에 있는 사람) |
| 404 | `HR_NOT_FOUND` | 인사 정보에서 찾을 수 없는 Knox ID 입니다(재직 · 휴직 중인 사람만 찾습니다). |
| 400 | `ROLE_INVALID` | 면접위원은 면접 일정이 들어오면 저절로 추가됩니다. 여기서는 관리자만 추가합니다. (추가만. `role` 이 `ADMIN` 이 아님) |

- 이름과 부서는 사내 사람 정보(`USERS`)에서 가져온다(백엔드 `user.service.PersonDirectory`). 기본(`app.hr.mode=db`. 2026-12-18)은 같은 DB 계정의 `USERS` · `DEPARTMENT` 표를 녹스아이디로 읽고 재직 · 휴직 중인 사람만 찾는다(2026-12-19 휴직자는 재직처럼 본다). 로컬 · 테스트는 그 표에 지어낸 견본(백엔드 리소스 `people/sample-people.tsv`)을 넣는다(`app.hr.mode=fake` 는 DB 없이 같은 견본을 읽는다). 견본 가운데 권한 줄이 없는 사람은 `E1010`~`E1013` 이다(테스트 전용 `T9101` · `T9102` 도 있다).
- 추가한 사람의 `roleAt` · `roleBy` 는 넣은 개인 관리자 줄의 등록일 · 추가한 관리자의 이름이다.

**역할 바꾸기** (검사 순서대로)

| 상태 | code | 메시지 |
| --- | --- | --- |
| 404 | `USER_NOT_FOUND` | 사용자를 찾을 수 없습니다. (목록에 나오지 않는 Knox ID) |
| 400 | `ROLE_INVALID` | 역할을 골라 주세요. (`ADMIN`, `INTERVIEWER` 가 아님) |
| 409 | `SELF_ROLE` | 내 역할은 스스로 바꿀 수 없습니다. 다른 관리자에게 요청해 주세요. |
| 409 | `LAST_ADMIN` | 관리자가 한 명은 있어야 합니다. (하나 남은 관리자를 면접위원으로 바꿀 때) |

- 관리자로 바꾸면 `roleAt` · `roleBy` 가 넣은 개인 관리자 줄의 등록일 · 바꾼 관리자의 이름이 되고, 면접위원으로 바꾸면 남은 면접위원 줄로 다시 본다. 바꾼 역할은 그 사용자가 다음에 토큰을 받을 때(로그인 · 토큰 갱신)부터 적용된다.
- (2026-12-06) 관리자로 바꾸기 = 개인 관리자 줄(`ADMIN`, `MANUAL`, 기한 없음)을 준다. 면접위원으로 바꾸기 = 그 줄을 지운다. 관리자 추가(사람)도 개인 관리자 줄을 준다. `LAST_ADMIN` 은 개인 관리자 줄이 있는 다른 사람과, 사람이 든 관리자 부서를 센다.
- (2026-12-06 더함) 부서로 관리자 권한을 받은 사람(`adminVia: DEPARTMENT`)은 여기서 바꾸지 않는다: 관리자로 바꾸면 409 `ALREADY_ADMIN` "부서(…)로 이미 관리자 권한이 있습니다.", 면접위원으로 바꾸면 409 `DEPT_ADMIN` "부서(…)로 받은 관리자 권한입니다. 목록에서 그 부서 줄을 빼 주세요." `LAST_ADMIN` 은 부서로 받은 관리자도 센다.

**부서에 관리자 권한 주기 (2026-12-06 더함. 새 DB 구상 `system-db.md` 2절 · 3.2절, 목업과 같다)**

- 부서에 준 권한은 표 `ITV_PERM_ASGN` 에 부서 코드로 한 줄(받은 곳 `MANUAL`, 기한 없음) 남는다. 그 부서에 든 사람은 모두 관리자다(개인으로 받은 줄과 합친다). 역할은 다음에 토큰을 받을 때부터 바뀐다(이미 받은 access 토큰에는 만료 전까지 옛 역할이 남는다).
- 사람의 부서 코드가 권한을 받은 부서 코드와 **정확히 같을 때만** 그 부서 사람으로 본다. 상위 부서에 줘도 하위 부서 사람은 들지 않는다(화면 안내와 같다). 부서 코드는 사내 `DEPARTMENT` 에 있는 값만 받고(없으면 404 `DEPARTMENT_NOT_FOUND`. 앞뒤 공백만 떼고 대소문자는 가린다), 길이는 120자까지다(사내 정의. 2026-12-19).
- 부서는 사내 `DEPARTMENT`, 사람의 부서는 사내 `USERS` 의 부서코드에서 읽는다(백엔드 `user.service.PersonDirectory`). 기본(`app.hr.mode=db`. 2026-12-18)은 같은 DB 계정의 `USERS` · `DEPARTMENT` 표를 읽고, 로컬 · 테스트에서는 그 표에 지어낸 견본 부서(백엔드 리소스 `people/sample-departments.tsv`. 예 `D3001` HW설계팀)가 들어 있다.
- `memberCount` 는 사내 사람 정보에서 그 부서에 든 사람 수다(부서 코드가 같은 재직 · 휴직자. 하위 부서 사람은 세지 않는다).
- 사람을 관리자로 추가할 때 그 사람의 부서가 이미 관리자 부서이면 409 `ALREADY_ADMIN`.

| 상태 | code | 메시지 |
| --- | --- | --- |
| 404 | `DEPARTMENT_NOT_FOUND` | 부서를 찾을 수 없습니다. (추가) / 관리자 권한이 있는 부서가 아닙니다. (빼기) |
| 409 | `DEPARTMENT_EXISTS` | 이미 관리자 권한이 있는 부서입니다. |
| 409 | `SELF_ROLE` | 내 권한은 스스로 바꿀 수 없습니다. 다른 관리자에게 요청해 주세요. (빼기. 내가 그 부서로만 관리자일 때) |
| 409 | `LAST_ADMIN` | 관리자가 한 명은 있어야 합니다. (빼기. 그 부서를 빼면 관리자가 없을 때) |

**내 메모**

- 없앴다(2026-12-16): `GET · PUT /interviews/{id}/my-memo` 와 표 `experienced_interviewer_memo`. 면접 방 · 면접 후 화면에서 내 메모를 없앴다.

## 9. 기존 API에 더한 값 (제안. 새 목업 v2 기준, 세 레포 합의 전)

> 2026-12-06: 9.1 · 9.2 · 9.3 · 9.7 이 더한 값은 17장의 경력 면접 방에 그대로 있다(id 만 글자로 바뀌었다). 9.4 의 2.6 질문은 17장의 질문이다.

- 새 목업 화면이 **이미 있는 API**에서 읽는 값 가운데 백엔드가 주지 않던 것을 더했다. 모두 **추가**다: 기존 필드 · 경로 · 열거형은 그대로이고, 새 값을 읽지 않는 쪽은 영향을 받지 않는다.
- 예외는 9.2 하나다. 면접 시작(`POST /rooms/{id}/start`)에 오류가 하나 늘었다(설정으로 끌 수 있다).
- 세 레포가 합의하면 해당 절(2.6 · 2.7 · 2.9 · 4.1 · 5)로 옮긴다.

### 9.1 방을 끝낸 사람 `endedBy` (2.7 방)

- `Room` 응답(`POST /interviews/{id}/room`, `GET /rooms/{id}`, `POST /rooms/{id}/start`, `POST /rooms/{id}/end`)에 `endedBy`: 면접을 끝낸 사용자의 이름. 끝나지 않았으면 `null`.
- `POST /rooms/{id}/end` 를 부른 사용자를 저장한다. 이 값이 생기기 전에 끝난 방과 끝낸 사용자를 찾을 수 없는 방도 `null`.
- 2026-12-06: 같은 방식으로 `startedBy`(면접을 시작한 사용자의 이름. 시작 전이면 `null`)를 더했다. 둘 다 DB 에는 사람 ID(2026-12-18 부터 **녹스아이디**)로 저장하고 응답에서 이름으로 바꾼다(17장).

```json
{ "id": "ERM2026120600000001", "interviewId": "EIV2026120600000001", "status": "ENDED", "createdAt": "...", "startedAt": "...", "startedBy": "가상이름", "endedAt": "...",
  "endedBy": "가상이름", "lastSeq": 42, "refined": false }
```

### 9.2 면접일에만 시작 `INTERVIEW_NOT_TODAY` (2.7 방)

`POST /rooms/{id}/start` 의 검사 순서:

| 상태 | code | 메시지 |
| --- | --- | --- |
| 409 | `ROOM_ALREADY_LIVE` | 이미 진행 중인 방입니다. (기존) |
| 409 | `ROOM_ALREADY_ENDED` | 이미 종료된 방입니다. (기존) |
| 409 | `INTERVIEW_NOT_TODAY` | 면접일에만 면접을 시작할 수 있습니다. (추가) |

- 면접일 = 그 면접의 일정(`scheduledAt`)의 날짜. 한국 시간의 오늘과 날짜만 견준다(시각은 보지 않는다).
- 일정이 없는 면접(`scheduledAt: null`)은 면접일이 오늘이 아닌 것으로 본다(409).
- 방을 만들고 읽는 것, 입장권, 종료는 날짜를 보지 않는다.
- 백엔드 설정 `app.room.start-only-on-interview-day=false` 로 끌 수 있다(기본 `true`).

### 9.3 꼬리 질문의 출처 `origin` (2.7 방, 5 Agent → 백엔드)

- `FollowUp` 응답(`GET /rooms/{id}/follow-ups`)에 `origin`: `PREPARED`(질문을 만들 때 미리 붙여 둔 예상 꼬리 질문) | `ANSWER`(지원자의 답변을 듣고 만든 것).
- Agent 가 저장을 부탁할 때(`POST /internal/v1/rooms/{roomId}/follow-ups`) 항목마다 `origin` 을 보낼 수 있다. 보내지 않으면 `ANSWER` 로 저장한다. 두 값이 아니면 400.
- 같은 요청에 `model`(선택. 추천을 만든 모델 이름, Agent 는 `llm.fast`)을 보낸다(2026-12-15). 백엔드는 추천 줄에 모델 이름(100자까지)과 지시문 판(서버 글자 `follow-up-v1`)을 남긴다. 없거나 null 이면 모델 이름은 비운다. 미리 만든 추천(`PREPARED`)은 모델을 부르지 않으므로 모델 이름도 지시문 판도 비운다(2026-12-24. 5장). 화면 응답은 바뀌지 않는다. AI 리포트에도 지시문 판(지금 `interview-report-v4`. 2026-12-25)을 남긴다(12/14 설계 공통 규칙 B4).
- 이 값이 생기기 전에 저장된 꼬리 질문은 응답에서 `ANSWER` 로 준다.
- `PREPARED` 항목은 그 예상 꼬리 질문의 id `preparedQuestionId` 를 함께 보낸다(2026-12-24 더함. 5장). `FollowUp` 응답에도 같은 이름으로 온다(17.1).

```json
{ "basedOnSeq": 12, "items": [ { "clientId": "p-EQI2026120600000005", "text": "...", "rationale": "", "origin": "PREPARED", "preparedQuestionId": "EQI2026120600000005" } ] }
```

### 9.4 질문의 `fallback` · `expected` (2.6 질문, 4.1 사전 리포트)

- `Question` 응답에 두 값을 더했다.
  - `fallback`(boolean): 대체 질문인가. AI가 질문을 만들지 못해 질문 유형에 적어 둔 대체 질문을 넣은 것. 기본 `false`.
  - `expected`(boolean): 예상 꼬리 질문인가. 질문을 만들 때 미리 붙여 둔 꼬리 질문(`source: FOLLOW_UP`, `category: "예상 꼬리질문"`)이면 `true`. 저장하지 않고 응답을 만들 때 계산한다.
- Agent 의 사전 리포트 응답(4.1)의 `questions[]` 항목에 `fallback`(boolean)이 오면 그 질문에 저장한다. 없으면 `false`. 새 Agent 의 응답(18.2 · 18.5)에는 이 칸이 없어 2026-12-24 부터 만드는 질문은 `false` 다.
- 면접 중에 채택한 꼬리 질문, 직접 더한 질문, 이 값이 생기기 전에 저장된 질문은 `fallback: false`.

### 9.5 질문 은행 (2026-12-15 없앰)

2026-12-15 결정으로 질문 은행과 그 표(`question_bank`)를 없앴다. 경로(`/question-bank` 아래 넷), 오류 코드(`BANK_*`, `QUESTION_BANK_NOT_FOUND`), 분야 고정값(SW · AI · HW), 에이전트의 `use.bank`, 방 정보(5장)와 사전 리포트 요청(4.1)의 `questionBank` 는 더 없다.

### 9.6 방 정보(context)의 꼬리 질문 설정 `followUp` (5 Agent → 백엔드)

- `GET /internal/v1/rooms/{roomId}/context` 응답에 `followUp` 을 더했다: 그 면접에 맞는 에이전트(면접 종류)의 꼬리 질문 추천 설정(7장의 `GET /agents/{id}/follow-up`). 저장한 적이 없으면 그 기본값이다. 맞는 에이전트가 없으면 `null`.

```json
"followUp": { "prompt": "AI에게 주는 지침", "count": 2, "ban": "금지 질문" }
```

- 에이전트 찾기: 면접의 `track` + 지원자의 유형(`applicantType` 의 이름을 유형 코드로) + 면접의 종류(`interviewType` 의 이름을 면접 종류 코드로). 에이전트의 사용 여부 · 면접 AI 사용 여부는 여기서 보지 않는다.
- `null` 이 되는 경우: 신입 지원자의 유형을 모를 때(`applicantType: null`. 경력은 유형이 없어도 신입박사(석사) 에이전트로 찾는다. 2026-12-29), 유형이 그 `track` 의 것이 아닐 때, 그 유형에 그 코드(신입 `JOB` · `PERSONALITY`, 경력 `TECH` · `HR`)의 면접 종류가 없을 때.
- 유형 코드 `CAREER_PHD`(기업경력+박사)의 지원자는 `CAREER`(기업체) 에이전트로 찾아진다(2026-12-29. 7장. 앞에는 `CAREER_PHD` 에이전트가 따로 있었다).
- 이 응답에 지원자의 이름 · 번호 등 블라인드 항목은 더하지 않았다.
- 입장권의 `LIVE_DISABLED` 판단: 2026-12-06 부터 그 면접의 에이전트를 본다(17장). 에이전트가 맞춰져 있고 사용 중(`enabled`)이며 실시간 기능을 쓰면(`liveEnabled`) 입장권을 주고, 아니면 `409 LIVE_DISABLED` 다. 앞에는 백엔드 설정 `app.live.*`(구분별)로 정했는데 그 설정은 없앴다.

---

### 9.7 꼬리 질문을 채택한 방법 `method` (2.7 방)

- `POST /follow-ups/{id}/use` 에 본문(선택)을 **더했다**: `{ "method": "CLICK" | "SPOKEN" }`(2026-12-05). `CLICK` 은 면접위원이 눌러서(숫자 키 포함), `SPOKEN` 은 말로 물어 저절로(`followup.matched` 를 받은 프런트가 올릴 때) 채택한 것이다.
- 본문이나 `method` 가 없으면 `CLICK` 으로 본다(앞의 프런트가 그대로 돈다). 다른 값이면 `400 VALIDATION_FAILED`.
- 응답은 그대로다(Question). 백엔드는 경력 면접이면 채택 기록(`ITV_EXP_FLW_ADPT.ADPT_MTHD`)에 그 값을 남긴다. 같은 사람이 같은 후보를 다시 채택하면 처음의 값을 그대로 둔다.

## 10. 관리자 신입 (제안. 새 목업 v2 기준, 세 레포 합의 전)

관리자 > 신입 화면의 API 다. 새 목업(v2)의 가짜 서버가 쓰던 경로와 응답 모양을 그대로 옮겼다.
모두 `ADMIN` 만 쓴다(면접위원은 403 `FORBIDDEN`). 백엔드 패키지는 `newgrad` 다.

- **채용 시즌(10.4. 2026-12-05)**: 지원자 · 면접 일정 · 질문은 채용 시즌 하나에 속한다. 10.1의 경로는 모두 앞에 `/seasons/{seasonId}` 를 붙여 부른다(`/new-grad/seasons/{seasonId}/applicant-files` 등). 시즌 없이 `/new-grad/…` 로 부르면 기본 시즌(10.4)으로 처리한다(옮기는 동안만 둔다).
- 지원자 정보는 엑셀 파일 8종으로 올린다(기본사항, 학력사항, 입력과목, 어학및자격사항, 수상경력, 대내외활동, 경력사항, 에세이). 모두 (채용 시즌, 접수번호)로 이어진다. 지원자 목록 = 기본사항의 줄. 저장은 새 DB 구상의 표 9개에 줄 단위로 한다(신입 지원자 `ITV_NEW_APLCNT_MST` + 정보마다 한 표. 2026-12-05).
- 면접 일정은 엑셀 파일 2종으로 올린다(지원자 일정, 면접위원). 두 파일은 평가위원조로 이어지고, 조와 그 면접일은 평가위원조 표(`ITV_NEW_INTVR_GRP`)에 둔다.
- 엑셀의 첫 행이 열 이름이다. 열 이름 ↔ 값의 키는 `newgrad-columns.yml` 에 있다(지원자 8종은 고객 DB 구조의 칸 이름 또는 한국어 이름, 일정 2종은 일정 엑셀의 열 이름). 표에 없는 열은 읽지 않는다.
- **블라인드**: 생년월일, 국적, 학교지역, 면접위원 파일의 생년월일은 읽지 않고 저장하지 않는다. 사전 리포트의 `excluded` 에 이름만 남는다.
- **병역(2026-12-15 사용자 결정. 블라인드에서 뺐다)**: 병역 칸 8개는 DB 에 저장만 한다. 어느 응답에도 나오지 않고 Agent 로도 보내지 않으며, `excluded` 에도 없다.
- 질문과 사전 리포트는 신입의 표에 두고 새 Agent 로 만든다(18장. 옛 `BRIEFING` 작업은 쓰지 않는다): 사전 리포트는 지원자마다 한 번 부르고, 질문은 지원자 × 면접 종류(7장의 에이전트)마다 만든다. 만드는 질문 수는 그 에이전트의 질문 생성 설정(`maxQuestions`, `maxFollowUps`)이다.

### 10.1 경로

| 메서드 | 경로 | 설명 |
| --- | --- | --- |
| GET | `/new-grad/applicant-files` | 지원자 파일 8종의 올린 기록 |
| POST | `/new-grad/applicant-files` | 지원자 파일 하나 올리기(multipart: `file`, `table`. 2026-12-14 `applicantType` 없앰) |
| GET | `/new-grad/applicants?q=&applicantType=&applyDivision=&jobCategory=&majorField=&briefState=&questionState=&interviewType=&page=&size=` | 지원자 목록과 질문 생성 결과(`interviewType`: 질문 탭의 면접 종류. 2026-12-14) |
| GET | `/new-grad/applicants/{applicantNo}?personaId=` | 지원자 한 명: 사전 리포트와 면접 종류마다 질문(`personaId`: 그 페르소나의 질문으로. 2026-12-15) |
| POST | `/new-grad/applicants/{applicantNo}/questions/regenerate` | 그 지원자의 질문 다시 만들기(사전 리포트가 없거나 "다시 만들 것"이면 사전 리포트도). body `{ interviewType? }` |
| POST | `/new-grad/applicants/{applicantNo}/pre-interview-report/regenerate` | 그 지원자의 사전 리포트만 다시 만들기(질문은 그대로. 2026-12-09 더함). body 없음 |
| POST | `/new-grad/pre-interview-reports/regenerate-missing` | 사전 리포트가 미생성 · 실패인 지원자 모두: 사전 리포트를 만들고 이어서 질문을 다시 만든다(2026-12-16 더함). body `{ interviewType? }`(2026-12-18 더함. 주면 그 면접 종류만) |
| POST | `/new-grad/questions/regenerate-check` | 확인이 필요한 지원자 모두 다시 만들기. body `{ startAt?, interviewType? }`(`startAt`: 없으면 지금, 있으면 그 시각으로 예약. `interviewType`: 2026-12-18 더함. 주면 그 면접 종류만. 예약은 면접 종류마다 하나) |
| GET | `/new-grad/questions/regenerate-plan` | 예약해 둔 "모두 다시 만들기"(2026-12-18: 면접 종류마다 하나. 응답에 `plans[]`) |
| DELETE | `/new-grad/questions/regenerate-plan?interviewType=` | 예약 취소(204). `interviewType`(2026-12-18 더함. 선택): 주면 그 면접 종류의 예약만, 안 주면 그 시즌의 예약을 모두 취소한다 |
| GET | `/new-grad/questions/export?date=&interviewTypes=&followUps=&countOnly=` | 면접 질문 엑셀에 넣을 줄 |
| GET | `/new-grad/schedule-files` | 일정 파일 네 칸(면접 종류 × 파일)의 올린 기록 |
| POST | `/new-grad/schedule-files` | 일정 파일 올리기(multipart: `file`, `kind` = `APPLICANT` \| `INTERVIEWER`, `interviewType` = `PERSONALITY` \| `JOB`. 2026-12-14 `applicantType` 없앰. 2026-12-21 `file` 을 여러 번 보내 같은 면접 종류 · 같은 파일 종류의 파일 여러 개를 함께 올린다. 하나만 보내도 된다) |
| GET | `/new-grad/schedule?interviewType=` | 조 목록, 조가 없는 지원자, 요약. `interviewType` = `PERSONALITY` \| `JOB` \| `ALL` |
| GET | `/new-grad/schedule/members?q=&groupCode=&interviewType=` | 조에 넣을 면접위원 찾기 |
| GET | `/new-grad/schedule/applicants?q=&interviewType=` | 조에 넣을 지원자 찾기 |
| PUT | `/new-grad/schedule/groups/{interviewType}/{groupCode}` | 조 하나(면접 종류 + 조 코드)의 면접위원과 지원자를 통째로 바꾸기 |
| GET | `/new-grad/schedule/export?date=&interviewType=` | 일정 엑셀에 넣을 줄(올리는 양식과 같은 열). `interviewType` = `PERSONALITY` \| `JOB` \| `ALL` |

### 10.2 응답 모양

올린 기록(`upload`): 올린 때와 올린 사람만이다. 올린 적이 없으면 `null`.

```json
{ "uploadedAt": "2026-11-28T09:00:00+09:00", "uploadedBy": "김서연" }
```

- **올린 기록을 따로 저장하지 않는다(2026-12-05)**: `GET …/applicant-files` 의 `upload` 는 그 시즌 · 그 정보의 줄에서 읽는다. `uploadedAt` · `uploadedBy` = 가장 늦게 넣은 줄의 때 · 사람(이름. 사용자 목록에 없는 녹스아이디면 `"-"`, 서버가 넣거나 바꾼 줄이면 `null`. 화면은 "자동"으로 보인다. 2026-12-15). 일정 파일 네 칸도 같다(그 시즌 · 그 면접 종류의 지원자 일정 · 면접위원 일정 줄에서 읽는다. 조 고치기로 넣은 줄도 센다).
- 2026-12-06: `upload` 에서 `fileName` · `rows`(줄 수) · `kept` · `edits` · `editedAt` · `editedBy` 를 뺐다(새 DB 구상에 올린 기록 표가 없다). 파일 이름 · 줄 수 · 그대로 둔 수는 **올린 직후의 응답(`POST`)에만** 있다: `fileName`, `rows`(올린 뒤 그 정보의 줄 수), `kept`(면접일이 지나 앞의 내용을 그대로 둔 지원자 수. 일정 파일은 0). 화면에서 고친 횟수는 남기지 않는다.
- `GET /new-grad/applicant-files` → `{ items: [{ table, name, upload }], applicantCount, orphanRows }`. `orphanRows` 는 기본사항에 없는 접수번호의 줄 수(다른 일곱 정보를 합쳐서).
- `POST /new-grad/applicant-files` → `{ table, name, uploadedAt, uploadedBy, fileName, rows, kept, unmatchedRounds }`. `unmatchedRounds`(2026-12-21 더함): 기본사항이면 채용차수로 유형을 찾지 못해(짝이 없거나 빈 차수) 공채로 본 줄 수(파일의 줄을 센다), 다른 정보면 0. `POST /new-grad/schedule-files` → `{ interviewType, interviewTypeName, kind, name, uploadedAt, uploadedBy, fileName, fileNames, rows, kept, keptGroups }`(`keptGroups` 는 면접일이 지나 바꾸지 않은 조 수: 파일에 그 조의 줄이 있었거나 파일에 든 지원자가 그 조에 있던 지난 조. `kept` 는 0). 2026-12-21: `fileNames`(올린 파일 이름들, 보낸 순서)를 더했고, `fileName` 은 그 이름들을 " · "로 이은 글이다. `rows` 는 올린 파일들의 줄을 합친 수다(그 전에는 올린 뒤 그 정보의 줄 수. 이제 파일에 없는 조를 그대로 두므로 저장된 줄 전체 수와 다르다). 2026-12-14 두 응답에서 `applicantType` · `applicantTypes` · `keptOtherRows` 를 뺐다(채용 시즌마다 유형이 하나라 유형마다 바꾸기가 없다).
- `GET /new-grad/schedule-files` → `{ items: [{ interviewType, interviewTypeName, kind, name, upload }] }`. 네 칸이 직무(지원자 일정 · 면접위원) → 인성 순서로 온다(2026-12-18).
- **면접 일정은 채용 시즌 · 면접 종류마다 따로다(2026-12-05. 새 DB 구상 `new-grad-schedule-db.md`)**: 면접 종류는 임원면접(`PERSONALITY`) · 기술면접(`JOB`)이고, 파일 안의 열이 아니라 파일을 넣은 칸(`interviewType`)이 정한다. 같은 조 코드라도 임원 A1 과 기술 A1 은 다른 조다. 일정 경로의 `interviewType` 을 주지 않으면 `PERSONALITY` 로 본다(조회의 `ALL` 은 두 면접 종류를 함께). 모르는 값이면 400 `INTERVIEW_TYPE_INVALID`. 앞 판의 `PUT /new-grad/schedule/groups/{groupCode}`(면접 종류 없음)는 임원면접의 조로 처리하고, 프런트가 새 경로로 바뀌면 없앤다.

지원자 목록 `GET /new-grad/applicants` → `{ items, page, size, total, questionSummary, briefSummary, applyDivisions, jobCategories, majorFields, interviewKinds }`.
`interviewType`(2026-12-14 더함. 질문 탭의 면접 종류 탭): 주면 `questionState=CHECK` 는 **그 면접 종류**가 확인이 필요한 지원자만 남긴다(그 면접 종류가 없는 지원자는 빠진다). `questionState=OK` 는 그 면접 종류의 질문 상태가 `OK` 인 지원자만 남긴다(2026-12-16). `questionSummary` 와 줄(`items[].questions[]`, 모든 면접 종류)은 주지 않을 때와 같다.
`interviewKinds`(2026-12-14 더함): 그 시즌 지원자에게 있는 면접 종류마다 `{ interviewType, name, total, ok, check, running, generated, byStatus, locked, scheduled, regenTargets, briefTargets, briefFilling }`(거르기 전. 에이전트 순서 = 직무 → 인성. 2026-12-18). 질문 탭의 면접 종류 탭 · 요약 카드와 지원자 탭의 요약에 쓴다.
- 2026-12-18 더함(면접 종류마다 따로 만들기의 단추가 쓴다. 셋 다 거르기 전 시즌 전체):
  - `regenTargets`: 그 면접 종류를 골라 "모두 다시 만들기"(`regenerate-check` 의 `interviewType`)를 누르면 접수될 지원자 수. 확인이 필요하고(`check` 와 같은 뜻) 만들 수 있는 면접 종류이고 만드는 중이 아닌 것이다. `check` 는 만들 수 없는 면접 종류(코드가 `JOB` · `PERSONALITY` 가 아니다)도 세므로 단추의 수는 이것을 쓴다.
  - `briefTargets`: 그 면접 종류를 골라 "사전 리포트가 없는 지원자 모두 만들기"(`regenerate-missing` 의 `interviewType`)를 누르면 잡힐 지원자 수. 사전 리포트의 공통 부분이 미생성 · 실패이거나 그 면접 종류의 리포트가 미생성 · 실패고, 그 면접 종류가 잠기지 않았고 만드는 중이 아닌 지원자다.
  - `briefFilling`: 그 면접 종류를 골라 누른 것이 지금 차례로 만들고 있는가. 면접 종류를 고르지 않고 누른 것은 `briefSummary.filling` 만 `true` 다(`briefSummary.filling` 은 어느 것이든 돌고 있으면 `true`).
  - `scheduled`(2026-12-16 더함): 그 면접 종류의 면접 일정이 있는 지원자 수(줄의 `schedules[].date` 가 있는 지원자).
`briefSummary`(2026-12-16 더함. 지원자 탭의 요약 "사전 리포트 생성 상태"): `{ total, ready, running, failed, none, filling }`. `filling`(신입만): 미생성 · 실패를 차례로 만들고 있는가(10.3 의 "사전 리포트가 없는 지원자 모두 만들기"). 거르기 전 시즌 전체의 지원자 수이고, 지원자마다의 상태는 줄의 `briefState` 와 같은 규칙이다(`ready` = `READY`).
  - `total`: 그 면접 종류가 있는 지원자 수. `ok` · `check` · `running`: 그 면접 종류가 정상 · 확인 필요 · 만드는 중(다시 시도 기다림 포함)인 지원자 수.
  - `generated`: 그 면접 종류의 질문을 다 만든 적이 있는(지금 쓰는 질문이 있는) 지원자 수. `byStatus` · `locked`: `questionSummary` 와 같은 모양으로 그 면접 종류의 것.
`applyDivision`(2026-12-05): 지원부문이 그 값과 같은 지원자만 남긴다. `applyDivisions` 는 그 시즌 지원자 전체의 지원부문(거르기 전. 빈 값은 빼고 가나다순)이고, 화면의 지원부문 고르기에 쓴다.
`jobCategory` · `majorField` · `briefState`(2026-12-16 더함. 지원자 탭의 고르기): 지원 직군 · 전공계열이 그 값과 같은 지원자만, 사전 리포트 생성 상태(`READY` · `RUNNING` · `FAILED` · `NONE`. 줄의 `briefState` 와 같은 규칙)가 그 값인 지원자만 남긴다. `NOT_READY` 는 `READY` 가 아닌 모두다(화면의 고르기는 생성 `READY` · 미생성 `NOT_READY` 두 가지). 다른 거르기와 함께 주면 모두 맞는 지원자만 남는다. `jobCategories` · `majorFields` 는 그 시즌 지원자 전체의 지원 직군 · 전공계열(거르기 전. 빈 값은 빼고 가나다순)이다.

```json
{ "closed": false, "lastInterviewDate": "2026-11-30", "applicantNo": "NG-2026-0001", "name": "한도윤", "applicantType": "OPEN",
  "applyDivision": "가상사업부", "jobGroup": "연구개발직", "jobCategory": "회로설계", "majorField": "전기전자", "finalEducation": "학사",
  "counts": { "education": 1, "course": 4, "certificate": 1, "award": 1, "activity": 1, "career": 0, "essay": 1 },
  "questions": [ { "interviewType": "PERSONALITY", "interviewTypeName": "임원면접", "kindOff": false, "status": "OK", "count": 5, "target": 5,
                   "reason": "", "locked": false, "interviewDate": "2026-11-30", "generatedAt": "2026-11-28T09:11:06+09:00", "round": 0,
                   "check": false, "attempts": 1, "maxAttempts": 3, "nextRetryAt": null, "showingPrevious": false,
                   "needsRegeneration": false, "regenerationCause": null, "missingAttachments": [], "changedAttachments": [] } ],
  "questionState": "OK",
  "briefState": "READY", "scheduleState": "PARTIAL",
  "schedules": [ { "interviewType": "PERSONALITY", "name": "임원면접", "date": "2026-11-30" }, { "interviewType": "JOB", "name": "기술면접", "date": null } ] }
```

- **지원자 상태(2026-12-14 더함. 목록에만)**: 화면의 지원자 탭이 "사전 리포트 · 질문 · 면접 일정" 세 칸으로 보인다(질문 칸은 `questionState` 와 `questions[]` 로 그린다).
  - `briefState`: 사전 리포트. `READY`(있음. 지금 쓰는 줄이 있다) · `RUNNING`(만드는 중이거나 다시 시도를 기다린다) · `FAILED`(만들지 못했고 지금 쓰는 줄이 없다) · `NONE`(만든 적 없다).
  - `schedules[]`: 그 지원자의 면접 종류(`questions[]` 와 같은 순서)마다 `{ interviewType, name, date }`. `date` 는 그 면접 종류의 지원자 일정 파일에 적힌 면접일(`YYYY-MM-DD`). 다른 면접 종류의 날로 대신하지 않는다(`questions[].interviewDate` 와 다르다). 없으면 null.
  - `scheduleState`: `ALL`(모든 면접 종류에 일정이 있다) · `PARTIAL`(일부만) · `NONE`(없다).
- `closed`: 면접일이 지났다(면접일 다음 날부터). `lastInterviewDate`: 지원자 일정 파일의 면접일(없으면 null).
- `questions[]`: 그 유형에 등록된 면접 종류(사용 여부가 Y이거나, N이라도 그 면접 종류로 만든 질문이 있는 것. 7.2)마다 하나, 순서대로.
- `status`: `OK`(정상) · `SHORT`(개수 부족) · `FALLBACK`(대체 질문이 섞임) · `FAILED`(실패) · `NONE`(만들기 전) · `RUNNING`(만드는 중) · `RETRY`(오류가 나서 다시 시도를 기다린다. 2026-12-05).
  가장 최근에 만들려던 것의 상태다. `count` · `target` · `generatedAt` 은 지금 쓰는 질문(다 만든 가장 최근 것)의 값이라, 다시 만드는 중 · 실패여도 앞의 질문이 있으면 그 값이 온다.
  신입의 `target` 은 만들기 시작할 때의 "사용 중인 질문 유형 수 × 설정의 질문 수"다(2026-12-28. 사용 중인 유형이 없으면 설정의 질문 수). `SHORT` 일 때 `reason` 에는 전체 수와 함께 모자란 유형마다 `[유형 이름 만든 수/목표 수] AI 가 적은 이유` 가 온다. 1000자를 넘으면 뒤쪽 유형은 이유 대신 `(이유 생략)` 을 붙인다.
- `attempts` · `maxAttempts` · `nextRetryAt`(2026-12-05): 가장 최근에 만들려던 것의 시도 횟수, 최대 시도 횟수(지금 3), 다음에 다시 시도할 때(`RETRY` 일 때만. 아니면 null). 오류가 나면 5분 뒤에 같은 것으로 다시 시도하고, 3번 모두 실패하면 `FAILED` 다. 값은 서버 설정(`app.new-grad.generation.*`)이다.
- `showingPrevious`: `FAILED` 인데 앞에 다 만든 질문이 있어 그것을 보여 주는 중이다.
- `partialRunning`(2026-12-09 더함. 지원자 팝업의 `interviews[]` 에만): 고른 질문만 다시 만드는 중이다(10.3). 그동안 `status` 와 `questions[]` 는 지금 쓰는 질문의 것이다. 어느 질문을 골랐는지는 주지 않는다(화면이 기억한다). 아니면 `false`.
- `needsRegeneration` · `regenerationCause`: 지금 쓰는 질문을 만든 뒤에 지원자 정보가 바뀌었다(지원자 파일을 다시 올려 그 지원자의 줄이 달라졌다). 까닭은 `APPLICANT_INFO_CHANGED`. 질문은 그대로 보이고, 저녁 자동 생성이 다시 만든다. 아니면 `false` · null. 기본사항을 다시 올려 유형이 바뀐 지원자는 "다시 만들 것"이 아니라 지우고 새로 만든다(2026-12-21. 10.3 다시 올리기).
- `locked`: 면접일이 지났다(다시 만들 수 없다). **면접일 당일에는 잠기지 않는다**(2026-12-16 사용자 결정: 당일에 급하게 다시 만들 수 있어야 한다. 앞에는 당일부터 잠겼다). 일정이 없는 지원자는 잠기지 않는다. 면접일이 오늘인데 질문이 하나도 없으면(`NONE`, 또는 질문이 0개인 `FAILED`) `reason` 에 오늘이 면접일임을 적는다. `kindOff`: 쓰다가 끈 면접 종류(다시 만들 수 없다).
- `check`: 확인이 필요하다 = `SHORT` · `FALLBACK` · `FAILED` · `NONE` 이고 잠기지 않았고 `kindOff` 가 아니다.
- `questionState`: `RUNNING`(만드는 중이거나 다시 시도를 기다리는 것이 있다) · `CHECK`(확인이 필요한 것이 있다) · `OK`. 쿼리 `questionState=CHECK` 는 확인이 필요한 지원자만, `questionState=OK`(2026-12-16 더함. 신입. 질문 탭의 "질문 상태" 고르기)는 정상인 지원자만 남긴다.
- `questionSummary`(거르기 전 전체): `{ total, ok, check, running, generated, byStatus: { OK, SHORT, FALLBACK, FAILED, NONE, RUNNING, RETRY, SKIPPED }, locked, lastBatchAt, nextBatchAt }`. `running` 은 `questionState` 가 `RUNNING` 인 지원자 수다.
  - `generated`(2026-12-14 더함): 질문을 다 만든 적이 있는(지금 쓰는 질문이 있는) 지원자 × 면접 종류 수.
  `lastBatchAt` · `nextBatchAt` 는 항상 null 이고 화면이 쓰지 않는다(저녁 자동 생성의 때는 14장의 `GET /admin/night-batch` 가 준다. 2026-11-30). `byStatus.SKIPPED` 는 신입에서는 항상 0 이고, 경력에서는 쓰지 않는 면접 종류라 질문을 만들지 않은 수다(11.3. 2026-12-05).

지원자 한 명 `GET /new-grad/applicants/{applicantNo}`(다시 만들기의 응답도 같은 모양) → `{ applicant, brief, briefInfo, interviews, questionState }`.

```json
{ "applicant": { "…": "목록의 한 줄에서 questions · questionState · briefState · scheduleState · schedules 를 뺀 것" },
  "brief": { "headline": "전자공학 학사 · 회로설계 지원 · 학점 3.9 / 4.5", "points": ["…"], "checks": ["…"],
             "history": [ { "label": "학력", "text": "학사 · 한빛대학교 전자공학 · 2019-03 ~ 2027-02(졸업예정) · 학점 3.9 / 4.5" } ],
             "excluded": ["생년월일", "국적", "학교지역"], "finalEducation": "학사 졸업예정", "totalCareer": "인턴 8개월",
             "careerSummary": [ { "label": "학력", "text": "학사 · 한빛대학교 전자공학 · 2019-03 ~ 2027-02(졸업예정) · 학점 3.9 / 4.5" },
                                { "label": "경력", "text": "누리전자(2025-07 ~ 2026-02): 전원 회로 시험 자동화 인턴" } ] },
  "briefInfo": { "regeneratedAt": null, "regeneratedBy": "", "changedAttachments": [], "stale": false,
                 "status": "SUCCEEDED", "generatedAt": "2026-11-28T09:10:41+09:00", "attempts": 1, "maxAttempts": 3, "nextRetryAt": null,
                 "showingPrevious": false, "needsRegeneration": false, "regenerationCause": null, "reason": "" },
  "interviews": [ { "interviewType": "PERSONALITY", "interviewTypeName": "임원면접",
                    "agent": { "id": "AGT2026120500000001", "track": "NEW_GRAD", "applicantType": "OPEN", "interviewType": "PERSONALITY", "name": "임원면접", "enabled": true, "liveEnabled": false },
                    "target": 5, "maxFollowUps": 2, "locked": false, "interviewDate": "2026-11-30", "round": 0, "regeneratedBy": "",
                    "generatedAt": "2026-11-28T09:11:06+09:00", "reason": "", "status": "OK", "defaultPersona": null,
                    "personaId": null, "personaStale": false, "note": "", "personas": [ { "id": "PSN2026120100000001", "name": "전통형", "tone": "blue", "state": "READY" } ],
                    "attempts": 1, "maxAttempts": 3, "nextRetryAt": null, "lastAttemptedAt": "2026-11-28T09:10:58+09:00",
                    "showingPrevious": false, "needsRegeneration": false, "regenerationCause": null,
                    "missingAttachments": [], "changedAttachments": [], "check": false,
                    "kindSummary": { "status": "SUCCEEDED", "generatedAt": "2026-11-28T09:10:52+09:00", "reason": "",
                                     "career": { "headline": "…", "text": "…" },
                                     "items": [ { "questionTypeName": "협업과 갈등 조정", "summary": "…", "sources": ["대내외활동.활동내용"],
                                                  "checkPoint": { "title": "…", "detail": "…" } } ] },
                    "questions": [ { "id": "NGI2026112800000914", "order": 1, "text": "…", "followUps": ["…", "…"], "typeName": "직무", "priority": 1, "basis": [], "fallback": false,
                                     "checkPoint": { "title": "…", "detail": "…" }, "firstScore": 63, "answerTypes": ["…"], "guide": ["…"], "rationale": "…" } ] } ],
  "questionState": "OK" }
```

- `brief.history` 는 올린 줄에서 그대로 만든다(학력, 경력, 대내외활동, 수상, 어학 · 자격). `points` · `checks` 는 AI 가 만든 요약(4.1 의 `keyPoints` · `checkPoints`)이고, 아직 만들지 않았거나 2026-12-24 부터 만든 리포트면 빈 배열이다. `headline` 은 AI 요약의 것이고, 없으면 올린 줄로 만든다. 기본사항이 없으면 `brief` 가 null 이다.
- `brief.careerSummary`(2026-12-27 더함. 18.7): 사전 리포트의 "학력 · 경력 요약"에 보이는 줄 `[{ label, text }]`. 앞에는 `history` 의 학력 줄이 그대로 오고(학교명은 AI 에 보내지 않아 AI 가 쓰지 않는다), 그 뒤에 AI 가 경력 · 대내외활동을 항목마다 한 줄로 줄여 쓴 줄이 온다. 이때 `headline` 도 AI 가 쓴 한 줄이다. 아직 만들지 않았거나 만들지 못했으면, 또는 AI 가 한 줄 요약만 쓰고 줄은 쓰지 않았으면 `null` 이고(뒤의 경우에도 `headline` 은 AI 가 쓴 것이다), 화면은 `history` 의 경력 · 대내외활동 줄(경력 지원자는 근무경력 · 연구경력 줄)을 보인다. 화면이 보이는 모양(2026-12-28. 현업이 준 양식에 맞춤. 값은 그대로다): 맨 위에 `history` 의 이름표로 센 건수 한 줄(`활동 1건, 수상 1건`. 신입은 경력 · 활동 · 수상, 경력 지원자는 근무경력 · 연구경력. 0건은 적지 않는다), 그 아래 AI 가 쓴 줄을 `이름(기간) : 한 일`로 보인다(AI 가 기간을 적지 못한 줄은 `이름 : 한 일`. `careerSummary` 가 `null` 이라 `history` 의 줄을 보일 때는 가져온 꼴 그대로 두고 기간 표기만 바꾼다). 학력 줄 · `headline` · 줄 앞의 `label` 은 보이지 않고(최종학력은 `finalEducation` 으로 머리줄에 있다), 기간은 `2024.03~2025.12` 꼴로 화면에서 바꾼다.
- `brief.finalEducation` · `totalCareer`(2026-12-15 더함. 사전 리포트 칸 맨 위에 보인다): 올린 줄에서 서버가 만든 글.
  - `finalEducation`: 학력 줄 가운데 가장 높은 학력(박사 > 석사 > 학사 > 전문학사 > 그 밖)의 "학력 졸업여부"(예 `학사 졸업예정`). 학력 줄이 없으면 기본사항의 최종학력, 그것도 없으면 `""`.
  - `totalCareer`: 경력 줄의 입사년월 ~ 퇴직년월(재직 중이거나 퇴직년월이 없으면 이번 달까지)을 더한 기간 `n년 m개월` · `m개월`. 경력 줄이 모두 인턴이면 앞에 `인턴 `을 붙인다. 날짜가 없어 기간을 셀 수 없으면 `n건`, 경력 줄이 없으면 `없음`.
- `briefInfo.regeneratedAt` · `regeneratedBy`: 화면에서 다시 만든 적이 있으면 그 때와 사람(질문을 다시 만든 것과 사전 리포트만 다시 만든 것 가운데 늦은 쪽. 2026-12-09). `changedAttachments` · `stale` 은 경력에서 쓰는 값이라 신입은 항상 `[]` · `false`.
- `briefInfo` 의 사전 리포트 상태(2026-12-05): 사전 리포트는 지원자마다 하나이고 질문보다 먼저 만든다. `status`: `NONE`(만들기 전) · `RUNNING` · `RETRY` · `SUCCEEDED` · `FAILED`(가장 최근에 만들려던 것). `generatedAt` 은 지금 쓰는 리포트를 만든 때(없으면 null), `attempts` · `maxAttempts` · `nextRetryAt` · `showingPrevious` · `needsRegeneration` · `regenerationCause` 는 질문의 것과 같은 뜻이다. `reason` 은 실패 · 다시 시도의 까닭. 지금 쓰는 사전 리포트가 하나도 없으면 질문도 만들지 않고 실패로 둔다(2026-12-16).
- `interviews[]` 의 `questions[]` 는 지금 쓰는 질문이다(다시 만드는 중 · 실패여도 앞의 것이 보인다). 질문의 `id` 는 글자다(`NGI` + 날짜 8자리 + 번호 8자리. 2026-12-05. 앞에는 숫자였다). `typeName` 은 만든 때의 질문 유형 이름, `priority` 는 그 유형의 우선순위(유형을 찾지 못하면 순서), `basis` 는 참고한 지원자 정보(아직 늘 `[]`).
- `briefInfo.locked` · `lockedDate`(2026-12-09 더함): 사전 리포트만 다시 만들 수 없는가와 그 까닭이 된 면접일. 잠긴 면접 종류(`interviews[].locked`)가 있고 다시 만들 수 있는(잠기지 않았고 쓰는) 면접 종류가 하나도 없으면 `true` 다. `lockedDate` 는 잠긴 면접 종류 가운데 가장 이른 면접일(없으면 null)이고, 일부만 잠겼을 때도 온다. 마감한 시즌도 `true` 다.
- `interviews[].briefChanged`(2026-12-09 더함): 그 면접 종류의 지금 질문이 사전 리포트를 따로 다시 만들기 **전에** 만든 것인가. 지금 쓰는 사전 리포트가 화면에서 따로 다시 만든 것이고 질문이 그 리포트로 만든 것이 아니면 `true`. 질문을 통째로 다시 만들면 그 묶음은 지금 리포트로 만든 것이 되어 `false` 다. 고른 질문(또는 예상 꼬리 질문)만 다시 만들면 고르지 않은 것은 앞의 묶음에서 그대로 옮겨 오므로 앞의 묶음을 따른다(그 앞이 `true` 면 계속 `true`. 2026-12-10 바뀜). 질문을 모두 골라 다시 만든 것은 통째와 같다.
- `interviews[].round`: 사람이 "다시 만들기"로 만든 횟수(저녁 자동 생성이 다시 만든 것은 세지 않는다). `regeneratedBy`: 마지막으로 다시 만들기를 누른 사람의 이름.
- `interviews[].lastAttemptedAt`: 마지막으로 시도한 때(서버의 줄에서 차례를 기다리는 동안에는 맡은 서버가 새로 적는다. 2026-12-25). (질문 유형별 판단 결과 `judgments` 는 2026-12-11 없앴다. 늘 `[]` 였고 화면이 읽지 않았으며, 저장할 DB 표도 지웠다.)
- `interviews[].target` · `maxFollowUps`: 만들기를 접수할 때의 에이전트 설정(만든 적이 없으면 지금 설정). `round`: 화면에서 다시 만든 횟수.
- `questions[]`: `followUps` 는 예상 꼬리 질문의 글(순서대로)이고, `typeName` · `priority` · `basis` 는 위와 같다. `defaultPersona` 는 항상 null 이다.
- 면접 종류의 `kindOff` 는 쓰다가 끈 것일 때만 `true` 로 온다(아니면 필드가 없다).
- **면접 종류별 리포트: 요약과 확인할 점(2026-12-14 더함)**: 사전 리포트의 공통 부분(`brief`. 지원자마다 하나) 다음에, 면접 종류마다 "면접 종류별 리포트"를 만든다(표 `ITV_NEW_TYPE_RPT`. 2026-12-15 부터 요약과 확인할 점은 그 줄의 JSON 칸 `SUMM_ITM` · `CHK_PNT` 에 둔다). 질문 유형마다 요약 한 칸과 확인할 점 하나가 짝이다. 질문의 `checkPoint` 는 묶음을 만들 때 쓴 리포트에서 질문 유형이 같은 것이다(응답 모양은 그대로).
  - `interviews[].kindSummary`: `{ status, generatedAt, reason, items[{ questionTypeName, summary, sources[], checkPoint }] }`. `status` 는 `briefInfo.status` 와 같은 값(`NONE` · `RUNNING` · `RETRY` · `SUCCEEDED` · `FAILED`, 가장 최근에 만들려던 것), `items` 는 지금 쓰는 것(없으면 `[]`. 질문 유형의 순서), `reason` 은 실패 · 다시 시도의 까닭. `career`(2026-12-15 더함): 그 면접 종류에서 볼 학력 · 경력 요약 `{ headline, text }`(4.1 의 `kindSummary.career`). 지금 쓰는 리포트에 없으면(이 날 전에 만든 것 포함) null 이고, 화면은 그때 `brief` 의 학력 · 경력을 보인다. `summary` 는 지원자 정보에 적힌 사실, `checkPoint` 는 면접에서 물어 확인할 것 `{ title, detail }`(만들지 못한 칸은 `null`)이다.
    - **신입: 핵심 이력과 검증해야 할 내용(2026-12-24 더함. 새 Agent 가 만든다. 18장)**: `kindSummary.keyCareers[{ title, summary, evidence[{ source, quote }] }]` 와 `kindSummary.verificationItems[{ questionTypeId, questionTypeName, issue, reason, priority, evidence[{ source, quote }] }]`(우선순위가 높은 것부터. 맞는 질문 유형이 없으면 `questionTypeId` 는 null, `questionTypeName` 은 `""`). 이 날부터 만든 신입 리포트는 이 둘에 내용이 있고 `career` 는 null 이다. `items` 는 화면을 바꿀 때까지 검증해야 할 내용을 옮겨 둔 것이다(`summary` 는 `""`, `sources` 는 근거의 `source`, `checkPoint` 는 `{ title: issue, detail: reason }`). 공통 요약이 없어져 `brief.points` · `brief.checks` 는 빈 배열이다. 그전에 만든 리포트는 두 배열이 `[]` 다(옛 모양을 새 모양으로 바꾸지 않는다. 다시 만들면 채워진다). 경력도 같은 날부터 같은 모양이다(11.2).
  - `questions[].checkPoint`: 그 질문의 바탕 확인할 점 `{ title, detail }`. 대체 질문 · 확인할 점 없이 만든 질문은 `null` 이다. 고른 질문만 다시 만들면 옮겨 온 질문은 앞의 확인할 점을 그대로 가리킨다.
  - `questions[].firstScore` · `answerTypes` · `guide`(2026-12-15 더함): Agent 응답(4.1)의 같은 칸을 저장한 것. 첫 질문 지수(0 ~ 100 또는 `null`), 예상 답변 유형 · 평가 가이드(글 배열, 없으면 `[]`). 확인할 점에서 만든 준비된 질문에만 있다(대체 질문 · 칸을 더하기 전에 만든 질문은 `null` · `[]`). 고른 질문만 다시 만들면 옮겨 온 질문은 앞의 값을 그대로 가진다. 관리자의 질문 상세(신입 질문 탭)가 쓴다. 2026-12-24 부터 만든 질문에 무엇이 오는지는 아래 `rationale` 줄에 적었다. 면접위원 화면의 질문 상세 팝업도 값이 있는 칸을 보인다(12.1. 2026-12-23).
  - `questions[].rationale`(2026-12-24 더함): 질문 선정 근거. 새 Agent(18.2 `pre_questions`)가 질문마다 쓴 글이다(이 질문을 고른 까닭). 앞의 방식으로 만든 질문은 `null`. 새 Agent 로 만든 질문은 `firstScore` 가 `null`, `answerTypes` 가 `[]` 이고 `guide` 는 한 문단(원소 하나)이며 대체 질문이 없다(`fallback` 은 늘 false). `checkPoint` 는 앞과 같이 같은 질문 유형의 검증해야 할 내용이다(질문을 거기서 만든 것은 아니다). 면접위원 경로(12.1)의 질문 줄에도 함께 온다.
- **페르소나 질문(2026-12-15 더함. 질문 상세의 페르소나 칩)**:
  - `interviews[].personas[]`: 사용 중인 페르소나마다(만든 순서) `{ id, name, tone, state }`. `state`: `READY`(지금 쓰는 기본 질문으로 만든 페르소나 질문이 있다) · `RUNNING`(만드는 중 · 다시 시도 기다림) · `FAILED`(만들지 못했다) · `NONE`(아직 없다). 지금 쓰는 기본 질문이 없거나 사용하지 않는 면접 종류면 빈 배열.
  - `personaId` 쿼리: 주면 각 면접 종류의 `questions[]` 가 그 페르소나의 질문(지금 쓰는 페르소나 묶음)이고 `interviews[].personaId` 가 그 값이다. 그 페르소나의 질문이 아직 없으면 `questions[]` 는 빈 배열이고 `note` 에 까닭("만드는 중입니다." 등)을 둔다. 만드는 중 · 실패라도 앞의 기본 질문으로 만든 페르소나 질문이 있으면 그것을 보이고 `personaStale: true`. 주지 않으면 기본 질문이고 `personaId` 는 null, `personaStale` 은 false, `note` 는 "". 없는 페르소나면 404 `PERSONA_NOT_FOUND`, 사용하지 않는 페르소나면 400 `PERSONA_NOT_AVAILABLE`.
  - 페르소나 질문의 `id` 는 그 묶음의 질문 id 이고 `defaultQuestionId` 가 짝인 기본 질문 id 다(기본 질문이면 null). 순서 · 유형 · `checkPoint` · `firstScore` · `answerTypes` · `guide` · `rationale` · `fallback` 은 기본 질문과 같고 `text` · `followUps` 만 다르다. 고르기 · 다시 만들기는 기본 질문에서만 한다(페르소나 질문의 id 는 받지 않는다: 409 `QUESTION_CHANGED`).
  - 만드는 순서(2026-12-24 바뀜): 지원자마다 `pre_report` 한 번(공통 부분과 면접 종류별 리포트를 함께 채운다) → 학력 · 경력 요약(18.7. 못 만들어도 실패로 치지 않는다) → 면접 종류마다 `pre_questions`. 질문 묶음을 만들 때 공통 부분이나 그 면접 종류의 리포트가 없거나 "다시 만들 것"이면 함께 만든다. 공통 부분은 있고 그 면접 종류의 리포트만 끝내 실패하면 질문은 만든다. 앞에 만든 그 면접 종류의 리포트가 있으면 그것을 쓰고, 없으면 `checkPoint` 는 `null` 이다.
  - `briefInfo.status` 는 공통 부분과 면접 종류별 리포트를 묶은 것이다: 하나라도 만드는 중 · 다시 시도 기다림이면 그 값, 아니면 공통 부분의 값.
  - "사전 리포트만 다시 만들기"(10.3)는 잠기지 않은 것(공통 부분과 면접 종류별 리포트)을 모두 새로 만든다. 면접 종류별 리포트는 그 면접 종류의 질문이 잠기면(`interviews[].locked`) 잠기고, 공통 부분은 면접 종류 가운데 하나라도 잠기면 잠긴다. `briefInfo.locked` 는 모두 잠겼을 때(또는 마감한 시즌) `true` 다. 일부만 잠겼으면 잠기지 않은 것만 만든다.
  - `briefChanged` 는 공통 부분이나 그 면접 종류의 리포트 가운데 하나라도 화면에서 따로 다시 만든 뒤의 것이 아닌 질문이면 `true` 다.
  - `brief.points` · `checks` 는 2026-12-24 전에 만든 리포트에만 내용이 있고(공통 부분의 AI 요약), 새 Agent 로 만든 리포트는 빈 배열이다. 질문 탭 지원자 팝업 · 면접위원 화면이 쓴다.

다시 만들기: `POST /new-grad/questions/regenerate-check` → `{ applicants, sets, startAt, interviewType }`(지원자 수, 지원자 × 면접 종류 수, 예약한 시작 시각. 지금 만들었으면 `startAt: null`. `interviewType`: 고른 면접 종류 코드, 고르지 않았으면 `null`. 2026-12-18 더함).

사전 리포트가 없는 지원자 모두 만들기(2026-12-16 더함): `POST /new-grad/pre-interview-reports/regenerate-missing`(body 없음 또는 `{ interviewType? }`) → `{ applicants, sets, skippedLocked, interviewType }`(`interviewType`: 고른 면접 종류 코드, 고르지 않았으면 `null`. 2026-12-18 더함).
- 대상: 사전 리포트 상태가 `NONE`(미생성) · `FAILED`(실패)인 지원자. 만드는 중(`RUNNING`)인 지원자는 뺀다.
- 만드는 것: 사전 리포트를 만들고, 이어서 잠기지 않은 **모든** 면접 종류의 질문을 다시 만든다(질문이 정상이어도. 사전 리포트가 없던 지원자의 질문은 믿지 않는다).
- 모든 면접 종류가 잠긴 지원자(면접일이 지났다)는 건너뛰고 `skippedLocked` 에 센다. `applicants` · `sets` 는 누른 때의 대상 지원자 수와 지원자 × 면접 종류 수다.
- 한꺼번에 접수하지 않는다: 첫 지원자만 바로 접수하고 나머지는 한 명씩 차례로(면접일이 가까운 지원자부터) 접수한다. 차례로 만드는 동안 목록 응답의 `briefSummary.filling` 이 `true` 다. 접수할 것은 서버 메모리에만 있어 서버가 멈추면 남은 지원자는 접수되지 않는다(다시 누르면 남은 지원자만 잡힌다). 한 번 누른 것에서 같은 지원자는 한 번만 접수한다.
- 만들 지원자가 없으면 409 `BRIEF_NOTHING`, 마감한 시즌이면 409 `SEASON_CLOSED`.
- **면접 종류를 골라 만들기(2026-12-18 더함. 사용자 결정: 사전 리포트도 질문도 직무 · 인성을 따로 만든다)**: body 에 `interviewType`(면접 종류 코드. 예 `JOB`)을 주면 그 면접 종류만 만든다.
  - 대상: 사전 리포트의 공통 부분이 `NONE` · `FAILED` 이거나 **그 면접 종류의 리포트**가 미생성 · 실패인 지원자 가운데, 그 면접 종류가 잠기지 않았고 만드는 중이 아닌 지원자(목록의 `interviewKinds[].briefTargets` 와 같은 수).
  - 만드는 것: 공통 부분은 없거나 실패일 때만 만들고(쓸 수 있으면 그대로 쓴다), **그 면접 종류의 리포트와 그 면접 종류의 질문만** 만든다. 다른 면접 종류의 리포트 · 질문은 건드리지 않는다. `sets` 는 `applicants` 와 같다.
  - 그 면접 종류가 잠긴 지원자는 건너뛰고 `skippedLocked` 에 센다. 신입의 면접 종류 코드가 아니면 400 `VALIDATION`.
  - 적어 두는 것은 시즌 × 면접 종류마다 하나다(고르지 않고 누른 것까지 서로 바꾸지 않는다. 직무를 누르고 이어서 인성을 눌러도 둘 다 끝까지 돈다). 같은 면접 종류로 다시 누르면 그 면접 종류의 것만 새로 잡는다. 도는 동안 `interviewKinds[].briefFilling` 이 `true` 다.
  - `interviewType` 을 주지 않으면 앞과 같다(모든 면접 종류).
- **사전 리포트를 만들지 못하면 질문도 만들지 않는다**(2026-12-16 사용자 결정. 모든 기본 질문 만들기에 같다. 앞에는 리포트 없이 질문을 만들었다): 그 질문 묶음은 다시 시도 없이 `FAILED` 가 되고 `reason` 은 "사전 리포트를 만들지 못해 질문을 만들지 않았습니다." 다. 고른 질문만 다시 만들기는 해당하지 않는다.

- 한꺼번에 접수하지 않는다(2026-11-29): 접수할 것을 예약으로 적어 두고 서버가 차례로 접수한다. `applicants` · `sets` 는 누른 때에 확인이 필요한 수다.
- body 가 없거나 `startAt` 이 없으면 지금부터 차례로 만든다(`startAt: null`). 첫 하나는 이 요청에서 바로 접수하고, 나머지는 앞의 것이 끝나는 대로 접수한다.
- `startAt`(`"HH:mm"`, 업무 시간대)을 주면 지금은 접수하지 않고 그 시각부터 만든다. 오늘 그 시각이 지났으면 내일 그 시각이다. `applicants` · `sets` 는 예약할 때 확인이 필요한 수다. 예약은 채용 시즌 × 면접 종류마다 하나만 둔다(2026-12-18. 앞에는 시즌마다 하나였다. 같은 면접 종류로 다시 예약하면 그 종류의 것만 바뀐다. 시즌을 마감하거나 지우면 예약도 모두 없어진다).
- 예약한 시각부터 서버가 면접일이 가까운 것부터 차례로 접수한다. 한꺼번에 접수하지 않고, 만드는 중인 신입 질문이 동시 수(`app.briefing.night.parallel`. 지금 1. 사내 LLM 은 한 번에 하나만 부른다. Agent 의 LLM 키를 늘릴 때만 `app.jobs.generation-parallel` 과 같이 올린다)보다 적을 때만 모자란 만큼 접수한다. 한 예약에서 같은 것은 한 번만 접수한다(실패해도 다시 하지 않는다). 더 접수할 것이 없으면 그 예약이 지워진다. 동시 수는 예약 모두에 하나이고, 시작한 예약이 여럿이면(직무 · 인성) 번갈아 하나씩 접수한다.
- `GET /new-grad/questions/regenerate-plan` → `{ plans: [{ interviewType, startAt, requestedAt, requestedBy, started }], startAt, requestedAt, requestedBy, started, interviewType }`. `plans` 는 면접 종류마다 예약 하나(2026-12-18 더함. 직무 → 인성 → 그 밖의 차례. 예약이 없으면 빈 배열)이고 `started` 는 시작 시각이 지나 지금 차례로 만들고 있는가(지금 바로 누른 것은 처음부터 `true`)다. 남은 것이 없으면 그 예약이 지워진다. 맨 위의 다섯 칸은 앞의 모양을 읽는 화면을 위해 남겼다: 가장 먼저 시작하는 예약의 값이고(시각이 같으면 직무), 예약이 하나도 없으면 다섯 다 `null` 이다. 새 화면은 `plans` 를 쓴다. `DELETE` 는 남은 것을 접수하지 않게 한다(이미 접수한 것은 그대로 돈다).
- **면접 종류를 골라 다시 만들기(2026-12-18 더함. 사용자 결정)**: body 에 `interviewType`(면접 종류 코드. 예 `JOB`)을 주면 그 면접 종류의 것만 센다 · 접수한다(`applicants` · `sets` 도 그 면접 종류의 수. 목록의 `interviewKinds[].regenTargets` 와 같다). 다른 면접 종류의 리포트 · 질문은 건드리지 않는다.
  - 이때는 **그 면접 종류의 리포트(`ITV_NEW_TYPE_RPT`)를 먼저 다시 만들고, 새 리포트로 질문을 만든다**(쓸 수 있는 리포트가 있어도 새로 만든다. 그 면접 종류의 리포트를 이미 만드는 중이면 그것을 기다려 쓴다). 사전 리포트의 공통 부분은 쓸 수 있으면 그대로 쓰고, 없거나 실패했거나 "다시 만들 것"일 때만 만든다. `interviewType` 을 주지 않으면 다시 만들 것이 있는 면접 종류마다 예약을 하나씩 만든다 · 바꾼다(종류마다 위와 같이 그 종류의 리포트부터 다시 만든다. 다시 만들 것이 없는 종류의 예약은 그대로 둔다. 응답의 `interviewType` 은 `null`).
  - **예약은 면접 종류마다 하나다**(2026-12-18 사용자 결정 "직무 · 인성별로". 표 `ITV_NEW_REGEN_SCHD`: 채용 시즌 × 면접 종류. 앞의 시즌 줄 예약 칸은 없앴다). 직무 예약과 인성 예약은 함께 있을 수 있고 서로 건드리지 않는다: 직무를 다시 예약 · 취소해도 인성 예약은 그대로이고, 각 예약은 자기 면접 종류의 것만 접수한다. "이 예약을 한 뒤에 접수한 것은 다시 접수하지 않는다"도 예약마다 자기 요청 시각으로 본다.
  - `GET …/regenerate-plan` 의 `plans[]` 가 면접 종류마다의 예약이다: `{ interviewType, startAt, requestedAt, requestedBy, started }`. 화면은 면접 종류의 단추마다 그 종류의 예약을 보여 주고 취소한다.
  - `DELETE …/regenerate-plan?interviewType=JOB`: 그 면접 종류의 예약만 취소한다(그 종류의 예약이 없으면 아무것도 하지 않고 204). `interviewType` 을 주지 않으면 그 시즌의 예약을 모두 취소한다.
- 오류: `400 VALIDATION`(시각이 `HH:mm` 이 아니다. 2026-12-18: `interviewType` 이 신입의 면접 종류 코드가 아니다), `409 QUESTION_NOTHING`(다시 만들 것이 없다. 예약도 하지 않는다. 면접 종류를 골랐으면 그 면접 종류에 없다).
- 지원자 한 명의 다시 만들기(`POST /new-grad/applicants/{applicantNo}/questions/regenerate`)는 예약과 상관없이 바로 접수된다.

질문 엑셀 `GET /new-grad/questions/export`: 질문 상태가 정상(`OK`) · 개수 부족(`SHORT`) · 대체 질문(`FALLBACK`)인 지원자 × 면접 종류의 만들어진 질문을, 한 줄에 질문 하나(2026-12-29 고객 요청 · 사용자 결정. 앞에는 정상만 내려갔다). 그 상태는 "질문 상태" 열에 화면의 말(정상 · 개수 부족 · 대체 질문)로 적는다. 실패 · 만들기 전 · 만드는 중인 면접 종류는 빠진다(실패했지만 지난 결과가 보이는 것, 고른 질문만 다시 만드는 중이라 앞의 질문이 보이는 것도 빠진다). 화면이 이 줄로 엑셀 파일을 만든다.

```json
{ "date": null, "days": [ { "date": "2026-11-30", "applicants": 10 } ], "kinds": [ { "code": "PERSONALITY", "name": "임원면접" } ],
  "types": ["PERSONALITY", "JOB"], "applicants": 30, "questions": 300, "excluded": { "check": 0, "running": 0, "other": 0 },
  "fileName": "면접질문_신입_전체_20261128.xlsx",
  "sheetName": "면접 질문", "columns": ["번호", "면접일", "조", "순번", "접수번호", "지원자", "유형", "지원 직군", "면접 종류", "질문 상태", "질문 순서", "질문 유형", "질문", "예상 꼬리 질문 1", "참고한 지원자 정보", "만든 때"],
  "rows": [[1, "2026-11-30", "C1", 1, "NG-2026-0021", "…", "공채", "회로설계", "임원면접", "정상", 1, "직무", "…", "…", "", "2026-11-28 09:11"]],
  "widths": [6, 11, 7, 6, 12, 9, 7, 16, 10, 10, 8, 18, 60, 40, 22, 16] }
```

- `date`: 그 면접일의 지원자만(없으면 전체). `interviewTypes`: 쉼표로 이은 면접 종류 코드(없으면 모두). `followUps=N` 이면 예상 꼬리 질문 열을 뺀다. `countOnly=Y` 면 `fileName` 까지만 준다(`sheetName` · `columns` · `rows` · `widths` 없음).
- `excluded`: 받을 질문이 없어 빠진 면접 종류가 있는 지원자 수(`check` 실패 · 만들기 전, `running` 만드는 중 — 고른 질문만 다시 만드는 중 포함, `other` 그 밖). 줄 순서: 면접일 → 조 → 순번 → 면접 종류 → 질문 순서. 일정이 없는 지원자는 맨 뒤에 접수번호 순.
- "유형" 열은 `ApplicantType` 의 한국어 이름이다(공채, 인턴, 장학생). "참고한 지원자 정보" 열은 항상 빈칸이다.

면접 일정 `GET /new-grad/schedule` → `{ interviewType, kinds, grantedInterviewers, items, unassigned, summary }`. `interviewType`: 본 면접 종류(`ALL` 포함). `kinds[]`: 면접 종류마다 조의 수 `{ interviewType, name, groups }`. `grantedInterviewers`: 두 면접 종류의 조에 든 면접위원 수(녹스아이디마다 한 번). 2026-12-06 에 `version` 을 없앴다(동시에 고치기는 조마다의 `updatedAt` 으로 본다. 아래 조 고치기). 조 하나(`PUT /new-grad/schedule/groups/{interviewType}/{groupCode}` 의 응답도 같다):

```json
{ "interviewType": "PERSONALITY", "interviewTypeName": "임원면접", "groupCode": "C1", "date": "2026-11-30", "locked": false, "updatedAt": "2026-11-28T10:00:00+09:00", "updatedBy": "김서연",
  "applicants": [ { "order": 1, "applicantNo": "NG-2026-0021", "name": "…", "applyDivision": "가상사업부", "jobCategory": "회로설계", "majorField": "전기전자", "known": true } ],
  "interviewers": [ { "memberNo": 1, "employeeNo": "E1002", "name": "박준호", "company": "", "department": "SW개발1팀", "knoxId": "", "attended": false } ] }
```

- 조의 `date` 는 조마다 하나다(평가위원조 표의 면접일). 지원자 일정 파일의 면접일자에서 오고, 화면에서 지원자를 모두 빼도 그 조와 날짜는 남는다. 면접위원 파일에만 있는 조는 `null` 이다. `locked`: 면접일이 지난 조(고칠 수 없다. 오늘의 조는 고칠 수 있다). `updatedAt` · `updatedBy`: 그 조를 마지막으로 고친 때 · 사람(이름. 조 고치기, 또는 일정 파일을 올려 그 조의 줄이 바뀐 때. 사용자 목록에 없는 녹스아이디면 `"-"`, 서버가 고쳤으면 `null`). 조 고치기에 `updatedAt` 을 그대로 실어 보낸다(견주는 값이라 밀리초까지 준다. 예: `2026-11-28T10:00:00.123+09:00`).
- `known`: 그 지원자가 지원자 목록(기본사항)에 있는가. 순서: 날짜(없는 조는 맨 뒤) → 면접 종류(직무 → 인성. 2026-12-18 바꿈) → 조 코드(숫자는 숫자로 견준다. `A2` 가 `A10` 보다 앞). 지원자의 이름 · 지원부문 · 지원직군 · 전공계열은 지원자 목록에서 읽는다(목록에 없는 접수번호는 일정 파일에 적혔던 이름만 있고 나머지는 빈칸). `interviewers[]` 의 이름 · 부서는 사용자 목록에서 읽고(없는 녹스아이디는 이름 `"-"`), `memberNo` 는 조 안에서 녹스아이디 순으로 매긴 번호, `company` 는 `app.new-grad.default-company` 다(파일의 평가위원번호 · 회사명 · 이름은 저장하지 않는다). `attended`(2026-12-18 더함): 그 면접위원이 면접일에 그 조의 조 면접 화면에 들어왔는가(12.1 참석 기록. `ITV_NEW_INTVR_SCHD.ATND_YN`). 아직이면 `false` 다(불참이라는 뜻이 아니다). 내려받는 일정 엑셀에는 넣지 않는다.
- `unassigned[]`: 지원자 목록에는 있는데 그 면접 종류의 어느 조에도 없는 지원자 `{ applicantNo, name, applyDivision, jobCategory, majorField, missingKinds: [{ interviewType, name }] }`. `missingKinds`: 그 사람이 조가 없는 면접 종류. `ALL` 로 볼 때는 조가 하나라도 있는 면접 종류만 본다(아직 올리지 않은 면접 종류 때문에 모두가 "조 없음"이 되지 않게).
- `summary`: `{ days, groups, applicants, interviewers, unknownApplicants, unassignedApplicants, lockedGroups }`. 본 면접 종류의 것이고, 지원자 · 면접위원은 접수번호 · 녹스아이디마다 한 번만 센다.
- `GET /new-grad/schedule/members` → `{ items: [{ employeeNo, name, department, company, knoxId, sameDay: ["C2"] }] }`. `q` 가 비면 빈 목록. 찾는 곳: 그 시즌 일정의 면접위원(두 면접 종류), 면접위원인 사용자, 그리고 `q` 가 사내 사람 정보(`user.service.PersonDirectory`)의 녹스아이디와 같을 때(대소문자는 가리지 않는다) 그 사람. `sameDay`: `interviewType` · `groupCode` 의 조와 같은 날 들어 있는 다른 조(다른 면접 종류의 조 포함).
- `GET /new-grad/schedule/applicants` → `{ items: [{ applicantNo, name, applyDivision, jobCategory, majorField, groupCode, order, locked }] }`. `groupCode` · `order` 는 그 면접 종류(`interviewType`)에서 지금 든 조와 순번이고, 조가 없으면 null. 찾는 곳: 지원자 목록 + 일정에만 있는 지원자. 두 찾기 모두 `app.new-grad.search-limit`(기본 8)건까지.
- `GET /new-grad/schedule/export` → `{ date, files: [{ interviewType, kind, name, fileName, columns: ["번호", …], rows: [[1, …]] }] }`. 그 면접 종류의 두 파일(`ALL` 이면 네 파일)이다. 올리는 양식과 같은 열이고, 번호는 받는 파일 안에서 1부터 다시 매긴다. 파일 이름은 `면접일정_임원_지원자_전체.xlsx` 꼴이다. 저장하지 않는 열은 양식에만 있고 값은 빈칸이다: 면접위원 파일의 평가위원아이디 · 사번 · 구분 · 생년월일 · 직급명 · 최종로그아웃 · 마감여부. 지원자 파일의 부문 · 직군 · 전공계열은 지원자 목록의 값이다.

### 10.3 규칙과 오류

- **지원자의 유형은 기본사항의 채용차수로 지원자마다 정한다(2026-12-21 사용자 결정. 2026-12-14 ~ 12-20 에는 채용 시즌의 유형이었다)**: 기본사항을 올릴 때 서버가 줄마다 "채용차수" 값으로 신입 유형(`OPEN` · `INTERN` · `SCHOLARSHIP`)을 정해 지원자 표에 저장한다. 한 시즌에 여러 유형이 섞인다. 차수와 유형의 짝은 서버 설정(backend `newgrad-columns.yml` 의 `round-types`)에 있고, 값은 공백을 떼고 대소문자를 가리지 않고 비교한다. **짝이 없는 차수나 빈 칸은 공채(`OPEN`)로 본다**(파일을 거절하지 않는다. 그 수는 응답의 `unmatchedRounds`). 파일의 "유형" 값은 여전히 읽지 않는다. 응답 · 화면의 지원자 `applicantType` 은 이렇게 정한 유형이고, 질문 · 사전 리포트는 지원자의 유형 + 면접 종류의 에이전트로 만든다. 다시 올려 차수가 바뀌어 유형이 달라지면 앞의 사전 리포트 · 질문을 지우고 새로 만든다(아래 "유형이 바뀐 지원자").
- **다시 올리기(2026-12-14 바뀜)**: 같은 정보의 지원자 파일을 다시 올리면 그 시즌 · 그 정보의 표 **전체**를 새 파일의 줄로 바꾼다(한 트랜잭션. 넣은 줄의 등록 · 수정 칸은 올린 사람 · 때). 기본사항에 없는 접수번호의 앞 줄도 지운다. 다른 정보의 표는 그대로다.
  - 면접일이 지난 지원자의 줄은 앞의 것을 그대로 둔다(새 파일에 없어도 지우지 않고, 새 파일의 그 지원자 줄은 넣지 않는다. 응답의 `kept`).
  - **유형이 바뀐 지원자(2026-12-21 사용자 결정)**: 기본사항을 다시 올려 채용차수가 바뀌어 유형이 달라진 지원자는 사전 리포트 · 면접 종류별 리포트 · 질문(페르소나 묶음 포함)을 모두 지우고 처음 올린 지원자처럼 새로 만든다. 앞 유형의 에이전트로 만든 것이라 새 유형에서 쓰지 않는다. 사전 리포트 · 질문 상태가 `NONE`(미생성)이 되고, 저녁 자동 생성 · "사전 리포트가 없는 지원자 모두 만들기" · 지원자의 다시 만들기가 새 유형으로 만든다. 유형이 그대로면 줄이 달라져도 `needsRegeneration` 만 켠다.
  - 어느 파일이든 먼저 올릴 수 있다(2026-12-14 "기본사항을 먼저 올린다"와 409 `APPLICANT_BASIC_FIRST` 를 없앴다). 기본사항에 없는 접수번호의 줄은 받아 두고 `orphanRows` 로 센다.
- **마감한 시즌에는 올릴 수 없다**(409 `SEASON_CLOSED`). 지원자 파일을 올려도 상태는 바뀌지 않는다(상태는 면접 날짜로만 바뀐다. 2026-12-15).
- **줄의 순서 번호(2026-12-05)**: 여러 줄인 정보(학력사항 ~ 경력사항)는 지원자 안에서 순서 번호로 줄을 가린다. 파일의 순서 칸(순서 · 입력순서 · 경력입력순서)이 있으면 그 값을 쓰고, 비었거나 같은 지원자 안에서 겹치면 그 지원자의 가장 큰 번호 다음 번호를 매긴다. 입력과목 · 어학및자격사항은 순서 칸이 없어 파일의 줄 순서대로 1부터 매긴다. 에세이는 지원자당 한 줄이다(같은 접수번호가 여러 줄이면 마지막 줄).
- **값 맞추기(2026-12-05)**: 년월 칸은 `YYYYMM` 으로 저장하고 `YYYY-MM` 으로 돌려준다(숫자 6자리로 읽을 수 없으면 비운다). 여부 칸(지원학력여부 · 인턴여부)은 `Y` · `N` 으로 맞춘다. 글자 칸은 표의 길이까지만 저장한다. 숫자 칸의 값이 표의 자릿수를 넘으면 파일을 받지 않는다(400 `VALUE_OUT_OF_RANGE`. 글에 줄 번호 · 열 · 값).
- **유형 칸 · 유형을 골라 올리기는 없앴다(2026-12-14)**: 기본사항 파일의 "유형" 칸은 읽지 않는다(코드 그룹 `NEW_GRAD_APPLICANT_TYPE_RULE` 도 지웠다). 올리기의 `applicantType` 은 받지 않는다(보내도 보지 않는다). 400 `APPLICANT_TYPE_INVALID` · `APPLICANT_TYPE_MISMATCH` 도 없앴다.
- **일정 파일 여러 개 · 다시 올리기(2026-12-21 바뀜. 사용자 결정)**: 글린포에서 일정 파일이 면접 차수마다 따로 온다(65 인성 · 65 직무 · 66 인성 ...). 화면에서 파일마다 면접 종류를 고르고, 같은 면접 종류 · 같은 파일 종류의 파일들을 요청 하나(`file` 여러 번)로 보낸다. 서버는 그 파일들의 줄을 모두 합쳐 넣는다.
  - **파일에 든 조만 바꾼다**: 그 시즌 · 그 면접 종류 · 그 파일 종류에서 새 파일들에 든 조의 앞 줄을 지우고 새 줄을 넣는다. **파일에 없는 조는 그대로 둔다**(나눠 올려도 앞서 올린 차수의 조가 남는다). 조를 통째로 없애려면 화면에서 고친다. 지원자 일정 파일에 든 지원자가 다른 조에 있었으면 그 줄도 지운다(지원자는 면접 종류마다 한 조).
  - 다른 차수의 파일에 같은 평가위원조 코드가 있으면 한 조로 합친다(면접 차수 칸은 없다). 실제 파일에서 조 코드는 차수마다 겹치지 않는다(2026-12-22 사용자 확인).
  - 파일 가운데 하나라도 틀리면(열 없음, 녹스아이디 없음, 면접일 섞임 등) 아무것도 넣지 않는다. 파일이 둘 이상이면 어느 파일인지 적는다: 파일을 합쳐 보는 검사(녹스아이디 · 면접일 섞임 · 시간 · 길이 · 파일 사이 같은 접수번호)는 줄 앞에 파일 이름을 붙이고(예: `66_인성_면접위원.xlsx 3행`), 파일 하나를 읽다 난 오류(열 없음 · 빈 칸 · 날짜 등)는 글 앞에 `66_인성_면접위원.xlsx: ` 를 붙인다.
  - **같은 접수번호가 여러 파일에 나오면 받지 않는다**(400 `DUPLICATE_IN_FILE`. 글 예: `SY-1001(65_인성_지원자.xlsx 2행, 66_인성_지원자.xlsx 3행)`. 2026-12-22 PR 검토 뒤 사용자 결정). 받으면 뒤 파일의 조로 조용히 들어가고 앞 파일의 조가 빌 수 있어서다.
  - 2026-12-14 ~ 12-21 에는 그 파일 종류의 줄 **전체**를 새 파일의 줄로 바꿨다(12/14 DB 설계 `new-grad-schedule.md` 2절 1). 유형마다 바꾸기 · `applicantType` · `APPLICANT_TYPE_MISMATCH` 는 2026-12-14 에 없앴다. 지원자 일정을 바꿔 지원자가 없어진 조는 면접위원도 없으면 없어지고, 면접위원이 남았으면 면접일이 비워진다.
  - 같은 평가위원조 코드는 한 조다(면접 종류가 다르면 다른 조다).
  - **일정 파일의 줄(2026-12-05)**: 다시 올리면 바꿀 줄을 실제로 지우고 새로 넣는다(다른 면접 종류의 줄은 건드리지 않는다).
    - **면접일이 지난 조는 그대로 둔다**: 그 조의 앞 줄을 지우지 않고, 새 파일에 그 조(와 그 조에 든 지원자)의 줄이 있어도 버린다. 그 조에 이 파일 종류의 앞 줄이 없어도 그대로다(예: 지원자 일정만 올린 채 면접일이 지난 조에 면접위원을 더하지 않는다. 2026-12-22 PR 검토 뒤 사용자 결정). 응답의 `keptGroups` 는 그렇게 바꾸지 않은 조 수다: 파일에 그 조의 줄이 있었거나, 파일에 든 지원자가 그 조에 있던 지난 조를 센다(2026-12-22 글 바로잡음).
    - 조의 면접일은 지원자 일정 파일의 면접일자다. **한 조에 다른 면접일이 섞이면 파일을 받지 않는다**(400 `SCHEDULE_GROUP_DATE_MIXED`).
    - 시간 칸은 "오전" · "오후"만 받는다(빈칸은 된다. 그 밖의 글자면 400 `TIME_SLOT_INVALID`). 화면에는 내지 않고 엑셀로 돌려줄 때 쓴다.
    - 순번(평가조)은 조 안에서 겹치지 않는다. 파일의 값이 1 이상이고 서로 다르면 그대로 쓰고, 아니면 그 조의 순번을 1부터 다시 매긴다.
    - 저장하는 것: 지원자 일정은 접수번호 · 평가위원조 · 평가조 · 시간 · 이름(지원자 목록에 없는 접수번호일 때만 쓴다), 면접위원은 평가위원조 · 녹스아이디(2026-12-19 부터 사용자 ID 한 칸. 파일의 글자가 아니라 사내 USERS 에서 찾은 값으로 저장한다). 나머지 열은 읽지만 저장하지 않는다(면접위원의 이름 · 부서명은 사내 `USERS` 에서 읽는다).
    - **일정이 바뀌면(파일 올리기 · 조 고치기) 그 시즌의 면접 시작일 · 종료일(`interviewStartDate` · `interviewEndDate`, 10.4)을 다시 넣고 상태를 맞춘다**: 그 시즌 조 가운데 가장 이른 · 늦은 면접일(2026-12-15).
- 지원자 파일을 올리면 기본사항의 접수번호마다 그 시즌의 지원자 한 명이 된다. 프로필은 8종의 줄로 만든다.
- 파일을 올리는 것만으로는 질문을 만들지 않는다(`app.new-grad.generate-on-upload=false`. 파일 8개를 하나씩 올리기 때문이다). 처음에는 모두 `NONE` 이고, 다시 만들기로 만든다. 설정을 켜면 올릴 때마다 아직 만든 적이 없는 것을 접수한다.
- **다시 만들기**: `interviewType` 을 주면 그 면접 종류(정상이어도), 안 주면 확인이 필요한 면접 종류 모두. 응답은 접수한 뒤의 모습(`RUNNING`)이다. 신입은 AI 작업(`BRIEFING`)을 거치지 않고 자기 표(사전 리포트 · 질문 묶음)에 상태를 두고 만든다(2026-12-05). 사전 리포트는 없거나 "다시 만들 것"일 때만 함께 다시 만든다. 만드는 중이거나 다시 시도를 기다리는 면접 종류는 받지 않는다(409 `QUESTION_RUNNING`).
  - **고른 질문만 다시 만들기(2026-12-06 더함)**: body `{ interviewType, questionIds: ["질문 id", …] }`. 그 면접 종류의 지금 질문(`interviews[].questions[]`) 가운데 고른 질문(과 그 질문의 예상 꼬리 질문)만 새로 만들고 나머지는 그대로 둔다. 사전 리포트는 다시 만들지 않는다. **예상 꼬리 질문만 고를 수도 있다(2026-12-09 더함)**: `questionIds` 에 `"질문 id#f순번"`(순번은 그 질문의 `followUps[]` 의 0부터 자리)을 넣으면 그 꼬리 질문만 새로 만들고 질문과 나머지 꼬리 질문은 그대로 둔다(신입은 2026-12-24 부터 아래의 새 Agent 경로다). 질문과 그 질문의 꼬리 질문을 함께 고르면 질문과 함께 새로 만든다. 새로 만든 꼬리 질문은 `questions[].followRegenerated[]`(`followUps` 와 같은 순서 · 같은 수)가 `true` 다(질문과 함께 새로 나온 꼬리 질문도 `true`). `questionIds` 가 없거나 비어 있으면 앞과 같다.
    - **기다리지 않는다(2026-12-09 바뀜. 그전에는 요청 안에서 Agent 를 불러 끝난 모습을 돌려줬다)**: 접수한 뒤의 지원자 팝업을 돌려준다. 그 면접 종류는 `partialRunning: true` 이고 `status` · `questions[]` 는 앞의 질문 그대로다(`RUNNING` 이 아니다). 다 만들면 고른 질문을 바꾼 새 묶음이 지금 쓰는 묶음이 되고 `partialRunning` 이 `false` 가 된다. 화면은 다시 읽어 바뀐 것을 본다. `round` 는 접수할 때 1 오른다. 바뀐 질문의 `regenerated` 가 `true` 다(12.1 과 같은 뜻. 관리자 화면의 `questions[]` 에도 더했다).
    - **새 Agent 로 하나씩 만든다(2026-12-24 바뀜. 18.2)**: 고른 질문마다 `/new_grad/regenerate_question` 을, 고른 꼬리 질문마다 `/new_grad/regenerate_follow_up` 을 차례로 한 번씩 부른다(그 면접 종류의 지금 질문 전체를 함께 보낸다. 앞에서 새로 만든 글도 넣어 보낸다. 4.1 · 4.1.1 은 부르지 않는다). 다시 만든 질문의 순서 · 질문 유형은 앞의 것 그대로이고, 선정 근거 · 예상 꼬리 질문 · 평가 가이드는 새로 온다. 만들지 못한 것(Agent 가 두 번 만들어도 앞과 같은 글인 것 포함)은 앞의 것을 그대로 두고, 하나도 만들지 못했을 때만 그 묶음이 실패다.
    - 만드는 동안(`partialRunning`) 그 면접 종류의 다시 만들기(통째 · 고른 질문)는 409 `QUESTION_RUNNING` 이다. 사전 리포트만 다시 만들기는 막지 않는다(고른 질문은 접수할 때의 지금 쓰는 사전 리포트로 만든다).
    - `interviewType` 이 없으면 400 `VALIDATION`. 지금 정상으로 만들어진 질문(`OK` · `SHORT` · `FALLBACK`)이 없거나 고른 id 가 그 질문이 아니면 409 `QUESTION_CHANGED`(화면은 지원자를 새로 읽는다). `"질문 id#f순번"` 의 질문이 지금 질문이 아니거나 그런 순번의 꼬리 질문이 없어도 같은 409 다. 잠김 · 만드는 중 · 없는 면접 종류는 앞과 같은 409.
    - 질문의 순서와 수는 그대로다. 고른 것마다 Agent 를 하나씩 불러 그 자리의 글만 바꾼다(2026-12-24. 질문 유형도 그대로다. 그 전에는 새로 만든 묶음에서 같은 질문 유형의 것을 가져왔다). 고른 것 가운데 만들지 못한 것은 앞의 글을 그대로 두고, 하나도 만들지 못하면(Agent 오류, 서버가 멈춤) 그 면접 종류가 `FAILED` · `showingPrevious: true` 가 되고 앞의 질문이 그대로 쓰인다(다시 시도하지 않는다. 2026-12-09 전에는 502 `REGEN_FAILED` 였다).
- **사전 리포트만 다시 만들기(2026-12-09 더함)**: `POST …/applicants/{applicantNo}/pre-interview-report/regenerate`(body 없음). 그 지원자의 사전 리포트만 새로 만들고 질문은 그대로 둔다. 응답은 접수한 뒤의 지원자 팝업(`briefInfo.status` 가 `RUNNING`)이고, 끝나면 그 리포트가 지금 쓰는 것이 된다(질문을 저절로 다시 만들지 않는다. 그 전에 만든 질문은 `briefChanged`).
  - 잠긴 면접 종류가 있고 다시 만들 수 있는 면접 종류가 하나도 없으면 409 `BRIEF_LOCKED`(일부만 잠겼으면 잠기지 않은 것만 만든다), 이미 만드는 중이거나 다시 시도를 기다리면 409 `BRIEF_RUNNING`, 마감한 시즌이면 409 `SEASON_CLOSED`.
  - 관리자 화면의 지원자 팝업은 면접 종류 하나를 골라 질문을 만들 때("질문 만들기" · "질문 다시 만들기" · 고른 질문 다시 만들기) 사전 리포트를 함께 만들지 않는다(사전 리포트가 없거나 "다시 만들 것"일 때만 함께. 앞 줄의 규칙 그대로). 사전 리포트는 이 경로로 따로 다시 만든다.
- **지원자 정보를 다시 올렸을 때**(2026-12-05): 그 정보의 줄이 달라진 지원자의 사전 리포트 · 질문은 `needsRegeneration` 이 되고(질문은 그대로 보인다) 저녁 자동 생성이 다시 만든다. 기본사항에서 빠진 지원자의 사전 리포트 · 질문은 지워지고, 그 지원자가 다시 들어와도 되살아나지 않는다(`NONE`).
- **저녁 자동 생성**: 마감하지 않은 모든 채용 시즌에서 아직 만들지 않은 것(`NONE`)과 다시 만들 것(`needsRegeneration`)을 면접일이 가까운 것부터 만든다. 실패한 것(`FAILED`)은 다시 만들지 않는다(화면의 "다시 만들기"로 만든다).
- 지금 질문을 만들 수 있는 면접 종류는 코드가 `JOB` · `PERSONALITY` 인 것뿐이다(기존 면접의 `interviewType`). 신입에 새로 더한 면접 종류(코드 `KIND_` + 번호)는 `FAILED`("맞는 면접 종류가 없습니다…")로 보이고 다시 만들 수 없다.
- 신입의 질문은 **질문 유형마다 설정의 질문 수만큼** 만든다(2026-12-28. 앞에는 전체에서 그 수만큼, 우선순위가 높은 유형부터 채웠다). 목표 수는 "사용 중인 질문 유형 수 × 설정의 질문 수"이고, Agent 가 그보다 많이 주면 앞에서부터 그 수까지만 저장한다. 적게 주면 `SHORT` 이고 Agent 가 유형마다 적어 준 이유(18.2 `shortages`)를 `reason` 에 남긴다.
- **조 고치기**: body `{ updatedAt, sourceUpdatedAt: { "조 코드": "수정일" }, interviewers: [{ employeeNo }], applicants: ["접수번호"](순번대로) }`(2026-12-06. 앞의 `version` 을 바꿨다). `updatedAt`(선택)은 화면이 `GET /new-grad/schedule` 에서 읽은 **그 조의** `updatedAt` 이다. `sourceUpdatedAt` 은 다른 조에서 지원자를 데려올 때 **데려오는 조마다** 화면이 읽은 그 조의 `updatedAt` 이다. 하나라도 지금과 다르면(데려오는 조의 값을 보내지 않은 것도) 저장하지 않고 409 `SCHEDULE_CHANGED` "다른 사람이 먼저 고쳤습니다. 다시 읽어 주세요."로 답한다. 화면은 일정을 다시 읽은 뒤 다시 고친다. 조마다 따로 보므로 다른 조를 고친 것은 걸리지 않는다. 저장하면 이 조와 데려온 조의 `updatedAt` 이 바뀐다. `updatedAt` 을 보내지 않으면 확인하지 않는다. 그 조를 통째로 바꾼다. 같은 면접 종류의 다른 조에 있던 지원자를 넣으면 그 조에서 빠지고 그 조의 순번을 다시 매긴다(다른 면접 종류의 조는 건드리지 않는다). 그 조의 지원자 일정 · 면접위원 일정 줄을 지우고 새로 넣는다. 지원자의 시간(오전 · 오후)은 있던 값을 그대로 둔다.
- 일정에 든 면접위원은 사내 `USERS`(재직 · 휴직)에 있어야 한다. 없으면 일정 파일은 400 `KNOX_ID_NOT_FOUND`, 조 고치기는 400 `MEMBER_NOT_FOUND` 로 받지 않는다. 면접위원 권한(8장)의 근거에 신입 조의 면접일이 더해진다(`app.new-grad.grant-source`). 지우지 않은 채용 시즌의 조를 읽는다(두 면접 종류 모두. 2026-12-23 부터 마감한 시즌도).

| 상태 | code | 언제 |
| --- | --- | --- |
| 400 | `NOT_EXCEL` | 파일 이름이 `.xlsx` · `.xls` 가 아니다 |
| 400 | `VALIDATION` | `table` · `kind` 가 틀렸다 / 다시 만들기의 `interviewType` 이 그 지원자의 면접 종류가 아니다 / 조에 같은 사람이 두 번 / 내려받을 면접 종류가 없다 |
| 400 | `FILE_UNREADABLE` · `FILE_EMPTY` · `FILE_TOO_LARGE` | 파일을 열 수 없다(DRM · 암호 포함) / 읽을 줄이 없다 / `app.new-grad.max-rows` 를 넘었다 |
| 400 | `HEADER_MISSING` | 꼭 있어야 하는 열(접수번호, 평가위원조, 녹스아이디)이 없다. `details.missingHeaders`. 면접위원 파일의 사번 열은 읽지 않는다(2026-12-18) |
| 400 | `SCHEDULE_FILE_WRONG_KIND` | 일정 파일을 다른 쪽에 올렸다: `kind` 가 `APPLICANT` 인데 열 이름이 면접위원 양식이거나 그 반대다(2026-12-22 더함. 그 전에는 `HEADER_MISSING`). 글에 파일 이름과 맞는 쪽을 적는다(예: "65_직무_면접위원.xlsx: 지원자 일정 파일이 아니라 면접위원 파일로 보입니다 … 면접위원 부분에 넣어 주세요."). 어느 양식도 아니면 `HEADER_MISSING` 그대로다 |
| 400 | `KNOX_ID_MISSING` | 면접위원 파일에 평가위원조는 있는데 녹스아이디가 빈 줄이 있다(건너뛰지 않고 받지 않는다. 글에 줄 번호. 2026-12-18 더함) |
| 400 | `KNOX_ID_NOT_FOUND` | 면접위원 파일에 사내 사람 정보(재직 · 휴직)에서 찾을 수 없는 녹스아이디가 있다. 파일을 받지 않는다(글에 줄 번호와 녹스아이디. 앞의 10건과 전체 건수. 면접일이 지나 그대로 두는 조의 줄은 보지 않는다. 2026-12-19 더함) |
| 400 | `INTERVIEW_DATE_INVALID` | 지원자 일정 파일의 면접일자를 날짜로 읽을 수 없다(파일을 받지 않는다. 글에 줄 번호와 값) |
| 400 | `INTERVIEW_TYPE_INVALID` | 일정 경로의 `interviewType` 이 `PERSONALITY` · `JOB`(조회는 `ALL` 도)이 아니다 |
| 400 | `SCHEDULE_GROUP_DATE_MIXED` · `TIME_SLOT_INVALID` | 지원자 일정 파일의 한 조에 다른 면접일이 섞였다 / 시간 칸이 오전 · 오후가 아니다(파일을 받지 않는다). 면접일이 섞인 조는 어느 자리끼리 다른지 적는다(예: `A1(65_인성_지원자.xlsx 2행 2026-12-28, 66_인성_지원자.xlsx 3행 2026-12-29)`. 파일이 하나면 행만. 2026-12-22) |
| 400 | `VALUE_OUT_OF_RANGE` | 지원자 파일의 숫자 칸(학점 · 점수 등)의 값이 표의 자릿수를 넘는다 / 일정 파일의 접수번호 · 평가위원조 · 녹스아이디가 표의 길이를 넘는다(파일을 받지 않는다. 글에 줄 번호 · 열 이름) |
| 404 · 409 | `SEASON_NOT_FOUND` · `SEASON_CLOSED` | 채용 시즌(10.4) |
| 400 | `DUPLICATE_IN_FILE` | 기본사항 · 지원자 일정 · 에세이 파일 안에 같은 접수번호가 두 번 이상 나온다(파일을 받지 않는다. 글에 접수번호와 줄 번호. 에세이는 2026-12-15 더함). 지원자 일정 파일을 여러 개 올릴 때는 파일 사이에 겹쳐도 받지 않는다(글에 파일 이름과 줄. 2026-12-22) |
| 400 | `APPLICANT_NO_TOO_LONG` | 접수번호가 20자보다 길다(어느 파일이든. 잘리면 다른 지원자와 겹칠 수 있어 받지 않는다. 글에 줄 번호와 값. 2026-12-15) |
| 400 | `MEMBER_NOT_FOUND` · `APPLICANT_NOT_FOUND` | 조에 넣으려는 면접위원 · 지원자를 찾을 수 없다 |
| 404 | `APPLICANT_NOT_FOUND` | 지원자 목록에 없는 접수번호 |
| 404 | `GROUP_NOT_FOUND` | 없는 조 |
| 404 | `SCHEDULE_DAY_NOT_FOUND` | 그 날의 면접 일정(지원자)이 없다 |
| 409 | `SCHEDULE_LOCKED` | 면접일이 지난 조를 고치거나, 지난 조의 지원자를 옮기려 했다 |
| 409 | `SCHEDULE_CHANGED` | 조를 고치려는데 화면이 읽은 뒤에 다른 사람이 그 조나 지원자를 데려오는 조를 먼저 고쳤다(보낸 `updatedAt` · `sourceUpdatedAt` 이 지금과 다르다). "다른 사람이 먼저 고쳤습니다. 다시 읽어 주세요." 일정을 다시 읽는다 |
| 409 | `QUESTION_LOCKED` | 면접일이 지나 질문을 다시 만들 수 없다(면접일 당일에는 만들 수 있다. 2026-12-16 바뀜) |
| 409 | `QUESTION_NO_AGENT` | 쓰지 않는 면접 종류이거나 코드가 `JOB` · `PERSONALITY` 가 아니다 |
| 409 | `QUESTION_RUNNING` | 이미 만드는 중이거나 다시 시도를 기다리는 중이다 |
| 409 | `QUESTION_NOTHING` | 다시 만들 질문이 없다 |
| 409 | `QUESTION_EXPORT_EMPTY` | 받을 수 있는(질문 상태가 정상 · 개수 부족 · 대체 질문인) 질문이 없다 |
| 409 | `QUESTION_CHANGED` | 고른 질문만 다시 만들려는데 고른 id 가 지금 질문이 아니다(2026-12-06 더함) |
| 502 | `REGEN_FAILED` | (2026-12-09 부터 쓰지 않는다: 고른 질문만 다시 만들기는 기다리지 않고, 실패는 그 면접 종류의 `FAILED` 로 보인다) |
| 409 | `BRIEF_NOTHING` | 사전 리포트를 만들 지원자가 없다(2026-12-16 더함) |
| 409 | `BRIEF_LOCKED` | 면접일이 지나 사전 리포트를 다시 만들 수 있는 면접 종류가 없다(2026-12-09 더함) |
| 409 | `BRIEF_RUNNING` | 이미 사전 리포트를 만드는 중이거나 다시 시도를 기다리는 중이다(2026-12-09 더함) |

- **페르소나 묶음(2026-12-15 더함. 12/14 설계 6-2 의 3 · 6-3 의 1)**:
  - 기본 질문 묶음이 결과(`OK` · `SHORT` · `FALLBACK`)를 내 지금 쓰는 줄이 되면, 같은 트랜잭션에서 사용 중인 페르소나마다 페르소나 묶음을 넣는다. 질문 수 · 순서 · 유형은 기본 묶음과 같고 **말투만** 다르며 줄마다 짝인 기본 질문을 가리킨다. 결과는 `OK` · `FAILED` 뿐이고, 최대 시도 횟수는 질문과 같다.
  - **글은 새 Agent 가 질문과 함께 준다(2026-12-24 바뀜. 18.2 의 `persona_versions`)**: 모든 줄의 글이 온 페르소나의 묶음은 그 자리에서 `OK` 로 넣는다. 글이 오지 않았거나 모자란 페르소나의 묶음은 만드는 중으로 두고 `/new_grad/persona_questions` 로 따로 만든다(한 번 부르면 그 기본 묶음의 만드는 중인 페르소나 묶음을 모두 채운다. 이 경로는 사용 중인 페르소나를 언제나 모두 만든다).
  - 기본 묶음은 **페르소나 없이** 만든다(2026-12-15 바뀜. 그전에는 사용 중인 첫 페르소나로 만들었다).
  - 고른 질문만 다시 만들면 새 기본 묶음에서 다시 만든 질문(과 그 꼬리질문)만 새 말투 글을 쓰고(다시 만들 때 함께 온다), 나머지는 그 페르소나의 앞 묶음에서 옮겨 적는다. 앞 묶음이 없는 페르소나는 묶음 전체를 따로 만든다.
  - 저녁 자동 생성: 잠기지 않은 면접의 지금 쓰는 기본 묶음에 사용 중인 페르소나의 묶음이 없으면(새로 더하거나 다시 켠 페르소나, 이 기능 전에 만든 질문) 그 페르소나 묶음만 만든다. 만들다 실패한 것은 다시 고르지 않는다.
  - 기본 묶음이 그사이 다시 만들어졌으면 끝난 페르소나 묶음은 지금 쓰는 줄이 되지 않는다. 페르소나를 끄거나 지워도 만든 묶음은 남는다. 지원자 목록 · 요약 · 확인 필요는 기본 묶음만 센다.

### 10.4 채용 시즌 (2026-12-05. 새 DB 구상 `new-grad-db.md` 와 목업의 채용 시즌 화면)

신입의 지원자 · 면접 일정 · 질문은 **채용 시즌** 하나에 속한다(예 "2026년 하반기 신입 채용"). 관리자가 시즌을 만들고 그 안에서 파일을 올린다. 모두 `ADMIN` 만 쓴다.

| 메서드 | 경로 | 설명 |
| --- | --- | --- |
| GET | `/new-grad/seasons` | 채용 시즌 목록(지우지 않은 시즌. 최근에 만든 것부터. 마감한 시즌은 면접 종료일 + 30일이 지나면 빠진다) → `{ items: [시즌] }` |
| POST | `/new-grad/seasons` | 시즌 만들기. body `{ name }` → 시즌(201). 연도 · 반기(`year` · `half`)는 2026-12-15, 유형(`applicantType`)은 2026-12-21 에 없앴다(보내도 무시한다) |
| GET | `/new-grad/seasons/{seasonId}` | 시즌 하나(지운 시즌은 404) |
| POST | `/new-grad/seasons/{seasonId}/close` | 마감 → 시즌 |
| DELETE | `/new-grad/seasons/{seasonId}` | 지우기(지움 표시) → `{ id }` |

```json
{ "id": "NGR2026120500000001", "name": "2026년 하반기 신입 채용",
  "status": "OPEN", "statusName": "면접 진행", "interviewStartDate": "2026-12-10", "interviewEndDate": "2026-12-15", "autoClosed": false, "listUntil": null,
  "createdAt": "2026-12-05T09:00:00+09:00", "createdBy": "김서연", "updatedAt": "2026-12-05T09:00:00+09:00", "updatedBy": "김서연",
  "applicants": 450, "applicantTypes": ["OPEN", "INTERN"], "groups": 12, "interviewers": 36,
  "firstDate": "2026-12-10", "lastDate": "2026-12-15", "upcomingApplicants": 450 }
```

- `id`: 글자 ID. `NGR` + 만든 날짜 8자리 + 번호 8자리.
- 시즌의 유형 `applicantType`(2026-12-14 더함)은 2026-12-21 에 없앴다(사용자 결정: 등록 팝업에서 뺐다. DB 칸 `ITV_NEW_RECRT_MST.APLCNT_TYPE` 도 없앴다). 유형은 지원자마다 채용차수로 정한다(10.3). `applicantTypes` 는 그 시즌 지원자에 든 유형 코드를 `OPEN` → `INTERN` → `SCHOLARSHIP` 순서로 준다(지원자가 없으면 `[]`).
- 연도 · 반기(`year` · `half` · `halfName`)는 2026-12-15 에 없앴다(사용자 결정: 등록 팝업에서 뺐다. DB 칸 `recruitment_year` · `recruitment_half` 도 없앴다).
- `status`(2026-12-15 사용자 결정. 면접 날짜로만 바뀐다): `READY`(면접 준비. 면접 시작일 전이거나 일정이 없다) · `OPEN`(면접 진행. 오늘이 면접 시작일 ~ 종료일) · `CLOSED`(마감. 종료일 다음 날, 또는 관리자가 직접). 만들면 `READY`. 코드는 그대로 두고 이름만 바꿨다(그전에는 준비 중 · 진행 중, 기본사항을 처음 올리면 `OPEN`).
- `interviewStartDate` · `interviewEndDate`(2026-12-15. `closedAt` 을 대신한다. `YYYY-MM-DD`): 그 시즌 조 가운데 가장 이른 · 늦은 면접일. 면접 일정이 바뀔 때마다(일정 파일 올리기 · 조 고치기) 서버가 다시 넣는다. 일정이 없으면 `null`. 관리자가 직접 마감해도 바뀌지 않는다(상태만 마감. 2026-12-15 사용자 결정). `firstDate` · `lastDate` 는 일정에서 센 실제 면접일이다.
- `autoClosed`: 서버가 자동으로 마감했다(마감이고 수정아이디가 `SYSTEM`). `listUntil`: 마감한 시즌이 보이는 마지막 날(면접 종료일 + 30일. 일정 없이 마감했으면 마감한 날 + 30일. `YYYY-MM-DD`. 2026-12-15 바뀜: 그전에는 마감한 때 + 30일). 그 다음 날 서버가 시즌을 지운다(아래 자동 삭제). 마감하지 않았으면 `null`.
- `createdBy` · `updatedBy`: 이름(DB 에는 녹스아이디를 남기고 읽을 때 찾는다. 사용자 목록에 없는 녹스아이디면 `"-"`, 서버가 넣거나 바꾼 줄이면 `null`. 화면은 "자동"으로 보인다. 2026-12-15).
- `applicants` · `applicantTypes`: 지원자 수와 그 시즌에 든 유형 코드. `groups` · `interviewers` · `firstDate` · `lastDate` · `upcomingApplicants`(면접일이 오늘이거나 뒤인 지원자 수): 면접 일정에서 센다.

규칙:

- 이름은 60자까지, 지우지 않은 시즌끼리 겹치지 않는다. 화면은 이름을 미리 채우지 않는다(2026-12-15).
- **자동 상태 바꾸기 · 자동 마감(2026-12-15 바뀜)**: 서버 작업이 하루 한 번 업무 시간대 00:10 에(서버가 뜬 직후에도 한 번) 마감하지 않은 시즌의 상태를 날짜로 맞춘다. 면접 시작일이 되면 면접 진행, 종료일 다음 날이면 마감(종료일 하루까지는 면접 진행. 수정아이디 `SYSTEM`, `autoClosed: true`). 일정을 다시 올려 날짜가 바뀌면 마감 전에는 상태도 다시 맞춘다(면접 진행이 면접 준비로 돌아갈 수 있다. 종료일이 이미 지났으면 그때는 면접 진행으로 두고 다음 작업이 마감한다). 관리자가 먼저 마감하면 상태만 마감이 되고 날짜는 그대로다. 마감한 시즌은 이 작업이 건드리지 않는다. `app.new-grad.auto-close=false` 로 끌 수 있다(자동 삭제도 함께 꺼진다).
- **자동 삭제(2026-12-15 사용자 결정)**: 마감한 시즌은 면접 종료일 + 30일이 지나면(`listUntil` 다음 날) 서버가 지운다. 아래 "지우기"와 같다(시즌 줄의 지움 표시만. 수정아이디 `SYSTEM`).
- **마감**: 마감한 시즌은 보기만 된다. 그 시즌의 올리기 · 조 고치기 · 질문 다시 만들기 · 예약은 409 `SEASON_CLOSED`. **다시 열기는 없다.** 마감하면 예약해 둔 "모두 다시 만들기"를 없앤다.
- **지우기**: 줄을 지우지 않고 시즌에 지움 표시만 한다(`DEL_YN = Y`. 지운 사람 · 때는 수정아이디 · 수정일). 그 아래의 지원자 · 일정 · 질문 줄은 그대로 두고(지움 표시도 하지 않는다), 지운 시즌은 어느 경로로도 열리지 않는다(404 `SEASON_NOT_FOUND`). 준비 중 · 진행 중 · 마감 어느 쪽이든 지울 수 있다.
- **기본 시즌(옮기는 동안만)**: 시즌 없이 `/new-grad/…` 로 부르면 이름이 `app.new-grad.default-season-name` 인 시즌으로 처리한다. 서버가 뜰 때 시즌이 하나도 없으면(지운 시즌도 없으면) 그 이름으로 만든다(등록아이디 `SYSTEM`. 2026-12-23: 지우거나 이름을 바꾼 기본 시즌은 다시 만들지 않는다). 프런트가 시즌 화면으로 바뀌면 시즌 없는 경로와 이 설정을 없앤다.
- **질문 만들기 · 예약 · 질문 엑셀(`…/questions/…`)도 모든 시즌에서 된다(2026-12-05).** 사전 리포트 · 질문 · 예약은 시즌마다 따로다(접수번호가 같아도 시즌이 다르면 다른 지원자다). 마감한 시즌에서는 볼 수만 있다: 질문은 모두 잠기고(`locked`), 다시 만들기 · 예약 · 예약 취소는 409 `SEASON_CLOSED`. 오류 코드 `SEASON_NOT_SUPPORTED_YET` 은 없앴다.
- **면접위원 화면(12.1)도 시즌별이다(2026-12-05)**: 볼 수 있는 시즌(12.1)의 조를 시즌 · 면접 종류 · 조 코드로 연다. 시즌 없는 앞 판의 경로(`/me/new-grad/groups/{code}…`)는 없앴다. 질문의 면접일은 그 면접 종류의 일정에 없으면 다른 면접 종류의 면접일을 쓴다.

| 상태 | code | 언제 |
| --- | --- | --- |
| 400 | `SEASON_NAME_REQUIRED` · `SEASON_NAME_TOO_LONG` | 이름이 비었다 / 60자를 넘는다 |
| ~~400~~ | ~~`SEASON_TYPE_INVALID`~~ | 2026-12-21 에 없앴다(시즌의 유형이 없다) |
| 404 | `SEASON_NOT_FOUND` | 없는(또는 지운) 시즌 |
| 409 | `SEASON_NAME_TAKEN` | 지우지 않은 시즌에 같은 이름이 있다 |
| 409 | `SEASON_ALREADY_CLOSED` | 이미 마감한 시즌을 마감하려 했다 |
| 409 | `SEASON_CLOSED` | 마감한 시즌의 내용을 바꾸려 했다 |

## 11. 관리자 경력 (제안. 새 목업 v2 기준, 세 레포 합의 전)

관리자 > 경력 화면의 API 다. 새 목업(v2)의 가짜 서버가 쓰던 경로와 응답 모양을 그대로 옮겼다.
모두 `ADMIN` 만 쓴다(면접위원은 403 `FORBIDDEN`). 백엔드 패키지는 `experienced` 다.

- 경력은 엑셀을 올리지 않고 채용 시스템에서 **가져온다**. 가져오는 곳은 교체 지점(`ExperiencedSource`)이고, 구현은 둘이다: 지어낸 견본(`app.experienced.source=fake`. 기본)과 채용 시스템의 뷰를 읽는 것(`view`. 첨부파일 원본은 파일 API 로 받는다). 뷰 · 칸 · 파일 API 의 모양은 지어낸 것이라 사내에서 맞춘다(backend `docs/experienced-view.md`). prod 는 견본이면 뜨지 않는다.
- 가져오는 정보는 9종이다: 지원자 기본, 학력, 근무경력, 연구경력, 어학자격, 면담/지원활동, 지원동기, 첨부파일, 면접 일정. 모두 지원자 ID로 이어진다. 면접 일정은 받은 DB 구조에 없는 제안 값이다.
- **없는 지원자는 새로 받고, 수정된 지원자는 지우고 새로 만든다**(2026-12-17. 앞에는 새 지원자만 받았다): 채용 시스템의 뷰에서 기준일(수정일이 있으면 수정일, 없으면 등록일. 시각까지)이 읽는 범위(처음에는 최근 1년(`app.experienced.initial-window-days`), 그 뒤에는 최근 7일(`app.experienced.sync-window-days`. 마지막 성공이 그보다 오래됐으면 그때부터)) 안인 지원자를 모두 읽어 우리 쪽과 **내용을 비교한다**(기준일은 읽는 범위만 거른다. 수정됐는지는 내용으로 가른다). 우리 쪽에 없으면 새로 받고(`NEW`), 받은 내용이 하나라도 다르면 그 지원자의 첨부파일 · 사전 리포트 · 질문을 모두 지우고 새 지원자처럼 다시 만들며(`UPDATED`), 그 밖에는 건너뛴다(`EXISTS`). **지원자 정보 받기와 면접 일정 받기는 따로 돈다**: 한 번 누르면(또는 정해진 때에) 차례로 돌고, 기록과 성공 · 실패가 따로 남는다. 면접 일정은 받는 날이거나 그 뒤의 것만 읽어 비교한다(11.3).
- **유형은 서버가 정한다**(2026-12-05): 채용 시스템의 경력유형은 받지 않고, 처음 받을 때 학력(졸업한 학위) · 근무경력으로 `PHD` · `CAREER` · `CAREER_PHD` · `CAREER_MASTER` 가운데 하나를 정한다. 맞는 유형이 없으면 유형이 없는 지원자다(11.3).
- **블라인드**: 성별, 국적 칸(`app.experienced.blind-columns`)은 저장하지 않는다. 사전 리포트의 `excluded` 에 이름만 남는다. 병역(병역구분 · 병역기간)은 2026-12-15 블라인드에서 빼 저장만 한다(응답 · Agent 에는 주지 않는다).
- 일정의 면접위원은 녹스아이디로 사내 사람 정보(`USERS`. 재직 · 휴직)에서 찾고, 한 명이라도 없으면 아무것도 저장하지 않고 멈춘다(409 `EXP_INTERVIEWER_NOT_FOUND`. 11.3). 계정을 새로 만들지 않는다. 면접 배정이 면접위원 권한(8장)의 근거가 된다.
- 질문과 사전 리포트는 신입(10장)과 같은 방식이다: 지원자 × 면접 종류(7장의 에이전트)마다 경력의 표에 상태를 두고 새 Agent(18.5)로 만든다(옛 `BRIEFING` 작업은 쓰지 않는다. 11.3).
- 첨부파일은 원본에서 글자를 뽑는다. 추출기도 교체 지점(`AttachmentExtractor`)이고, 지금 구현은 견본(`app.experienced.extractor=fake`) 하나다. 제대로 뽑은 글은 화면에 보여 주고 **질문 생성과 사전 리포트에도 쓴다**(2026-12-23 사용자 결정. 이름 · 학교명 · 연락처를 가려 Agent 가 읽어 가는 지원자 조회의 `profile` 「첨부파일」에 싣는다. 18.5). 이 부분은 사내에서 먼저 만든 것(여러 형식의 파일 → 파일마다 정규식으로 개인정보 블라인드 → LLM 으로 사전 리포트와 질문)을 기반으로 이어서 만든다(2026-11-30 인수인계에서 정함).
- 면접 뒤 AI 리포트는 11.2 에서 본다. 메일은 설정(`app.mail.mode`. 기본 `off`)을 켜면 그 면접의 면접위원에게 AI 리포트를 보낸다(11.2). 사내 메일 구현(`knox`)은 사내에서 채운다(backend `docs/mail.md`).

### 11.1 경로

| 메서드 | 경로 | 설명 |
| --- | --- | --- |
| GET | `/experienced/applicant-sync` | 가져온 정보마다 건수, 마지막으로 불러온 기록과 그 결과(새로 받은 지원자) |
| POST | `/experienced/applicant-sync` | 지금 불러온다(지원자 정보 받기 → 면접 일정 받기. 없는 지원자는 새로 받고 수정된 지원자는 정보를 바꾼다. 2026-12-17). 응답은 위와 같은 모양. 불러오는 중이면 409 `IMPORT_RUNNING`. 서버도 매일 저녁 7시 30분에 같은 일을 스스로 한다(2026-12-17. 그 기록의 `lastSync.by` 는 "시스템"). 둘 가운데 하나가 실패하면 그 오류로 답하고(502 `EXP_SOURCE_FAILED` 등) 다른 하나의 결과는 남는다 |
| GET | `/experienced/applicants?q=&applicantType=&applyDeptName=&briefState=&questionState=&needsCheck=&interviewType=&page=&size=` | 지원자 목록, 질문 생성 결과, 첨부파일 요약(`interviewType`: 질문 탭의 면접 종류. 2026-12-15) |
| GET | `/experienced/applicants/{applicantId}?personaId=` | 지원자 한 명: 사전 리포트, 면접 종류마다 질문, 첨부파일마다 추출 결과(`personaId`: 그 페르소나의 질문으로. 2026-12-15) |
| POST | `/experienced/applicants/{applicantId}/questions/regenerate` | 그 지원자의 질문 다시 만들기(지금 쓰는 사전 리포트가 없으면 사전 리포트도). body `{ interviewType? }` |
| POST | `/experienced/applicants/{applicantId}/pre-interview-report/regenerate` | 그 지원자의 사전 리포트만 다시 만들기(질문은 그대로. 2026-12-09 더함). body 없음 |
| POST | `/experienced/questions/regenerate-check` | 확인이 필요한 지원자 모두 다시 만들기 → `{ applicants, sets, interviewType }`. body 없음 또는 `{ interviewType? }`(2026-12-18 더함. 주면 그 면접 종류만. 11.3) |
| POST | `/experienced/applicants/{applicantId}/attachments/re-extract` | 첨부파일 다시 추출. body `{ seq? }` |
| POST | `/experienced/attachments/re-extract-check` | 확인이 필요한 첨부파일 모두 다시 추출 |
| GET | `/experienced/schedule?q=&date=&from=&to=&page=&size=` | 가져온 면접 일정(보기만 한다). 기간 · 페이지는 2026-12-07 더함 |
| GET | `/experienced/reports?q=&state=&page=&size=` | 끝난 면접마다 AI 리포트 · 메일의 상태 |
| GET | `/experienced/reports/{interviewId}` | 끝난 면접 한 건: AI 리포트 내용과 면접위원마다 메일 상태 |

### 11.2 응답 모양

가져오기 `GET` · `POST /experienced/applicant-sync`:

```json
{ "items": [{ "table": "exp_applicant", "name": "지원자 기본", "rows": 24 }],
  "lastSync": { "importId": "EXI2026120500000002", "at": "2026-12-05T09:00:00+09:00", "by": "김서연",
                "applicants": 24, "added": 2, "updated": 1, "existing": 21, "skipped": 21, "untyped": 0, "attachments": 4, "interviews": 46, "scheduleAlerts": 0, "kept": 8 },
  "applicantCount": 24, "untypedCount": 1, "hiddenCount": 0,
  "results": [{ "applicantId": "EX-2026-0023", "name": "류소민", "result": "NEW", "applicantType": "CAREER" }],
  "lastScheduleSync": { "importId": "EXI2026120500000003", "at": "2026-12-05T09:00:02+09:00", "by": "김서연", "interviews": 46, "scheduleAlerts": 0 },
  "lastFailure": null,
  "running": false }
```

- `items[].table`: `exp_applicant` · `exp_education` · `exp_work_career` · `exp_research_career` · `exp_language_cert` · `exp_activity` · `exp_motivation`(지원동기. 2026-12-05 더함) · `exp_attachment` · `exp_interview`.
- `lastSync` 는 성공한 가장 최근의 **지원자 정보 받기**다(2026-12-17 부터 면접 일정 받기는 `lastScheduleSync`). 불러온 적이 없으면 `null`.
  - `importId`: 불러오기 기록의 ID(`EXI` + 날짜 8자리 + 번호 8자리). `by`: 불러오기를 누른 관리자의 이름(작업이 불러왔으면 `시스템`, 사내 사람 정보(`USERS`)에 없으면 `-`).
  - `applicants`: 이번에 채용 시스템에서 읽은 지원자 수(기준일이 읽는 범위 안인 지원자)(2026-12-05 부터. 앞에는 가져온 뒤의 지원자 수였다. 우리 쪽 지원자 수는 `applicantCount`).
  - `added`: 새로 받은 지원자 수. `updated`(2026-12-17 더함): 수정되어 정보를 바꾼 지원자 수. `existing`: 바뀐 것이 없어(또는 면접일이 지났거나 면접을 시작해) 건너뛴 지원자 수. `skipped`(2026-12-06 더함): `existing` 과 같은 값의 새 이름(목업이 쓰는 이름. `existing` 은 프런트가 옮긴 뒤 지운다). `untyped`: 새로 받거나 수정된 지원자 가운데 유형을 정할 수 없는 지원자 수. `attachments`: 새로 받거나 수정된 지원자의 첨부파일 수(수정된 지원자는 모두 지우고 다시 넣으므로 그 지원자의 전부를 센다). `interviews`: 받은 면접 일정 수(성공한 가장 최근의 면접 일정 받기의 값. `lastScheduleSync.interviews` 와 같다).
  - `scheduleAlerts`(2026-12-05 더함): 성공한 가장 최근의 면접 일정 받기가 끝났을 때 맞춘 결과가 `MATCHED` 가 아닌 면접 일정 수(아래 `matchStatus`).
  - `kept`: 면접일이 지나 면접 일정을 그대로 두는 지원자 수(지금 기준으로 센다).
- `lastScheduleSync`(2026-12-17 더함): 성공한 가장 최근의 **면접 일정 받기** `{ importId, at, by, interviews, scheduleAlerts }`. 받은 적이 없으면 `null`. `interviews` 는 받은 면접 일정 수(면접일이 받는 날이거나 그 뒤인 것).
- `untypedCount`(2026-12-06 더함): 지금 목록에 보이는 지원자 가운데 유형이 없는 지원자 수(2026-12-29: 유형이 없어도 신입박사(석사) 에이전트로 질문 · 사전 리포트를 만든다. 화면은 수만 보이고 알림 줄은 뺐다). `hiddenCount`(2026-12-06 더함): 아래 "30일 뒤 숨기기"로 목록에서 빠진 지원자 수. `applicantCount` · `items[].rows` 는 숨긴 지원자를 빼고 센다.
- **30일 뒤 숨기기(2026-12-06. 목업과 같다)**: 마지막 면접일 + 30일이 지난 지원자는 경력의 목록 · 면접 일정 · AI 리포트 · 면접위원 화면 어디에도 나오지 않는다(지원자 한 명 · 면접 하나를 주소로 열어도 404). 줄은 지우지 않고 읽을 때 뺀다. 날 수는 백엔드 설정 `app.experienced.hide-days`(기본 30). 유형이 없는 지원자도 같다(2026-12-29. 일정이 신입박사(석사) 에이전트로 맞춰진다. 앞에는 숨기지 않았다). **마지막 면접일은 맞춰진 일정(`matchStatus` 가 `MATCHED`)만으로 센다(2026-12-07. 새 DB 구상 `experienced-db.md` 2절 4번)**: 겹친 일정(`DUPLICATE`) · 그 유형에 없는 면접 종류의 일정(`UNKNOWN_KIND`)은 세지 않는다. 그런 일정만 있는 지원자는 숨기지 않고, 마지막 면접일이 지났는지로 거는 잠금(`closed`, 첨부파일 · 질문의 `locked`)도 걸리지 않는다.
- `results[]`: 성공한 가장 최근의 지원자 정보 받기에서 새로 받은 지원자(`NEW`)와 수정된 지원자(`UPDATED`. 2026-12-17 더함)마다 한 줄. 새로 받은 지원자 먼저, 그 안에서는 지원자 ID 순. `applicantType` 은 그때 정한 유형 코드(유형이 없으면 `null`). 불러온 적이 없으면 빈 배열. 건너뛴 지원자(`EXISTS`)는 싣지 않는다(수는 `lastSync.existing`).
- `lastFailure`: 지원자 정보 받기 · 면접 일정 받기 가운데 가장 최근 것이 실패한 쪽이 있으면 `{ importId, kind, at, by, reason }`(둘 다 실패했으면 더 최근 것), 아니면 `null`. `kind`(2026-12-17 더함): `APPLICANT`(지원자 정보) · `SCHEDULE`(면접 일정). 실패한 받기는 아무것도 바꾸지 않는다(그 받기만 되돌린다). `running`: 둘 가운데 하나라도 불러오는 중이면 `true`.
- `running`: 지금 불러오는 중인가.

지원자 목록 `GET /experienced/applicants` → `{ items, page, size, total, questionSummary, briefSummary, attachmentSummary, checkCount, interviewKinds }`.

- **화면을 신입과 같은 구성으로(2026-12-15 사용자 결정)**: 지원자 탭 · 질문 탭을 나누고, 지원자 탭의 목록에 지원자 상태(사전 리포트 · 질문 · 면접 일정)를 보인다. 그래서 신입(10.2)의 것을 더한다.
  - `interviewType`(쿼리): 질문 탭의 면접 종류. 주면 `questionState=CHECK` 거르기가 그 면접 종류의 것이다(10.2 와 같다).
  - 고르기(2026-12-16 더함. 신입 10.2 와 같다): `applyDeptName`(지원부서 이름. 같은 값만), `briefState`(`READY` · `RUNNING` · `FAILED` · `NONE`, `NOT_READY` 는 `READY` 가 아닌 모두), `questionState=OK`(정상인 지원자만. `interviewType` 을 주면 그 면접 종류의 질문 상태가 `OK` 인 지원자만). 응답의 `applyDepts`(글의 목록)는 거르기 전 전체의 지원부서 이름이다(화면의 고를 값).
  - `interviewKinds`: 지원자에게 있는 면접 종류마다 `{ interviewType, name, total, ok, check, running, generated, byStatus, locked, scheduled, regenTargets }`(거르기 전. 에이전트 순서 = 기술면접 → HR면접. 2026-12-18). 10.2 와 같은 모양이다(경력에는 `briefTargets` · `briefFilling` 이 없다). `regenTargets`(2026-12-18 더함): 그 면접 종류를 골라 "모두 다시 만들기"를 누르면 접수될 지원자 수(10.2 와 같은 뜻). `scheduled`(2026-12-16 더함)는 그 면접 종류에 맞춰진(MATCHED) 면접 일정이 있는 지원자 수다.
  - `briefSummary`(2026-12-16 더함): `{ total, ready, running, failed, none }`. 10.2 와 같은 모양이고, 거르기 전 전체(숨기지 않는 지원자)의 수다. 유형이 없는 지원자도 다른 지원자와 같이 센다(2026-12-29. 앞에는 만들지 않아 `none` 이었다).
  - `items[]` 에 `briefState` · `schedules[]` · `scheduleState`(10.2 와 같은 모양): `briefState` 는 지원자마다 하나인 사전 리포트의 상태, `schedules[].date` 는 그 면접 종류에 맞춰진(`MATCHED`) 면접 일정의 날짜(없으면 null).

- `applicantType=NONE`(2026-12-06 더함): 유형이 없는 지원자만. 그 밖의 값은 그 유형의 지원자만(앞과 같다).
- `items[]`: `{ closed, lastInterviewDate, applicantId, name, isNew, applicantType(서버가 정한 유형 코드. 유형이 없으면 빈 글), applyDeptCode, applyDeptName, finalEducation{ level, majorName, integratedPhd } | null, mainCareer{ companyName, jobDuty, employed } | null, counts{ education, work, research, certificate, activity, attachment }, attachments, questions[], questionState }`
  - `isNew`(2026-12-16 더함. 목록에만): 그 지원자를 처음 받은 날(지원자 줄을 만든 날)과 그다음 날까지 `true`. 화면이 이름 옆에 NEW 로 보인다. 다시 가져와도 처음 받은 날은 바뀌지 않는다. **목록의 순서(2026-12-16 바뀜)**: 처음 받은 때가 최신인 지원자가 먼저, 같으면 지원자ID 순서(앞에는 지원자ID 순서).
- `closed`: 마지막 면접일이 지났는가(다음 날부터). 일정이 없으면 `false`.
- `questions[]` · `questionState` · `questionSummary` 는 10.2 와 같은 모양이다(2026-12-05 부터 경력도 `RETRY` 상태와 `attempts` · `maxAttempts` · `nextRetryAt` · `showingPrevious` 를 쓴다. `needsRegeneration` 은 늘 `false`, `regenerationCause` 는 늘 `null` 이다: 경력은 "다시 만들 것" 표시를 두지 않고 다시 추출이 끝나면 바로 다시 만든다).
  - `status` 의 `SKIPPED`: 쓰지 않는(`enabled` = false) 면접 종류라 질문을 만들지 않았다. `check` 는 `false` 다. **2026-12-17 부터 면접 일정이 없어도 질문을 만든다**(앞에는 맞춰진 면접 일정이 없으면 `SKIPPED` 였다). `regenerationCause` 는 그대로 늘 `null` 이다(수정된 지원자는 표시 없이 바로 다시 만든다).
  - `missingAttachments`(2026-12-05 부터 채운다): 그 질문에 쓴 사전 리포트가 쓰지 못한 첨부파일의 파일 이름(추출 실패 · 글자 적음 · 받기 실패). `changedAttachments`: 그 사전 리포트를 만든 뒤에 추출 결과가 바뀐 첨부파일의 파일 이름(다시 추출이 끝나면 바로 다시 만들므로 보통 비어 있다. 면접일이 된 면접 종류가 있어 다시 만들지 않은 지원자에게는 남는다).
- `attachments`(그 지원자의 첨부파일 요약): `{ total, ok, low, failed, running, locked, issues, check, state, reason }`. `state`: `NONE`(첨부파일 없음) · `RUNNING` · `CHECK` · `OK`. 면접일이 지난 지원자는 `locked` 이고, 잘못 추출된 파일이 있어도 `check` 는 0이다(`issues` 에 그 수가 남는다).
- `attachmentSummary`(전체): `{ total, byStatus{ OK, LOW, FAILED, RUNNING }, byMethod{ TEXT, OCR }, check, running, noFile, locked, lockedIssues, lastExtractAt }`. `check` · `running` · `noFile` · `locked` · `lockedIssues` 는 지원자 수다.
- `checkCount`: 질문이나 첨부파일에 확인이 필요한 지원자 수. `needsCheck=Y` 로 그 지원자만 본다.
- 요약 셋은 거르기 전 전체의 것이다.

지원자 한 명 `GET /experienced/applicants/{applicantId}` → `{ applicant, brief, briefInfo, interviews[], questionState, attachments[], attachmentState }`.

- `brief` · `briefInfo` · `interviews[]` 는 10.2 와 같은 모양이다. `brief.history` 의 label 은 학력 · 근무경력 · 연구경력 · 활동 · 첨부파일이다.
  - `briefInfo.locked` · `lockedDate` · `interviews[].briefChanged`(2026-12-09 더함)는 10.2 와 같은 뜻이다. 경력은 면접일이 지난 지원자(`applicant.closed`)도 `locked` 다.
  - `brief.careerSummary`(2026-12-27 더함. 18.7): 10.2 와 같다. AI 가 쓰는 줄의 label 은 근무경력 · 연구경력이다.
  - `brief.finalEducation` · `totalCareer`(2026-12-15 더함. 10.2 와 같은 자리): `finalEducation` 은 학력 줄 가운데 가장 높은 학위(박사(석박사통합 포함) > 석사 > 학사 > 전문학사 > 그 밖)의 "학위 졸업여부"(예 `박사 졸업`), 학력 줄이 없으면 `""`. `totalCareer` 는 근무경력 줄의 입사일 ~ 퇴사일(재직 중이거나 퇴사일이 없으면 이번 달까지)을 더한 기간 `n년 m개월` · `m개월`(연구경력은 세지 않는다. 경력에는 인턴 구분이 없다). 날짜가 없어 셀 수 없으면 `n건`, 근무경력 줄이 없으면 `없음`.
  - `briefInfo`(2026-12-05 바뀜. 새 DB 구상 `experienced-db.md` 3.13 · 3.14절): 사전 리포트의 상태(`status` · `generatedAt` · `attempts` · `maxAttempts` · `nextRetryAt` · `showingPrevious` · `reason`)를 10.2 와 같은 뜻으로 준다. `needsRegeneration` 은 늘 `false`, `regenerationCause` 는 늘 `null` 이다. `missingAttachments`(더함): 지금 쓰는 사전 리포트가 쓰지 못한 첨부파일의 파일 이름. `changedAttachments`: 지금 쓰는 사전 리포트를 만든 뒤에 추출 결과가 바뀐 첨부파일의 파일 이름, `stale` 은 그것이 하나라도 있는가.
  - `interviews[].questions[]` 의 `id` 는 글자다(`EQI` + 날짜 8자리 + 번호 8자리. 2026-12-05. 앞에는 그 면접의 질문 번호(숫자)였다). `lastAttemptedAt` 은 마지막으로 시도한 때다(서버의 줄에서 차례를 기다리는 동안에는 맡은 서버가 새로 적는다. 2026-12-25).
  - `interviews[].round` 는 사람이 "다시 만들기"로 만든 횟수다(다시 추출로 다시 만든 것은 세지 않는다). `regeneratedBy` 는 누른 사람의 이름(녹스아이디를 저장하고 이름은 사내 사람 정보(`USERS`)에서 찾는다).
  - **면접 종류별 리포트: 요약과 확인할 점(2026-12-15 더함. 신입 10.2 와 같다)**: 공통 사전 리포트 다음에 면접 종류마다 면접 종류별 리포트를 만들고(표 `ITV_EXP_TYPE_RPT`. 요약 · 확인할 점은 JSON 칸 `SUMM_ITM` · `CHK_PNT`. 2026-12-15), 질문은 그 확인할 점 하나에서 하나씩 만든다. `interviews[].kindSummary` · `questions[].checkPoint` 와 `briefInfo.status`(공통 부분과 면접 종류별 리포트를 묶은 값) · `briefChanged`(면접 종류별 리포트도 본다)는 10.2 와 같은 뜻이다.
    - 경력만의 것: 면접 종류별 리포트는 그 면접 종류의 기본 질문을 만들 때 함께 만든다(없을 때, 또는 공통 사전 리포트를 새로 만드는 중일 때. 다시 추출해 첨부파일의 글이 달라지면, 잠긴 면접 종류가 하나도 없을 때만 공통 사전 리포트와 면접 종류별 리포트를 함께 다시 만든다. 하나라도 잠겼으면 모두 그대로 둔다. 11.3). 질문만 다시 만들 때는 지금 것을 그대로 쓴다. 만든 까닭은 질문 묶음과 같은 값(`FIRST` · `ATTACHMENT_CHANGED` · `MANUAL` · `PREVIOUS_INTERVIEW`)이다.
    - 이 날 전에 만든 질문은 `checkPoint` 가 `null` 이고, 면접 종류별 리포트가 없으면 `kindSummary.status` 는 `NONE` 이다(다시 만들면 채워진다).
    - **경력: 핵심 이력과 검증해야 할 내용(2026-12-24 더함. 새 Agent 가 만든다. 18.5)**: `kindSummary.keyCareers` · `kindSummary.verificationItems` 가 10.2 와 같은 모양으로 온다. 이 날부터 만든 경력 리포트는 이 둘에 내용이 있고 `career` 는 null, `items` 는 검증해야 할 내용을 옮겨 둔 것이다(10.2 와 같다). 만드는 순서도 바뀌었다: 공통 사전 리포트 줄(`ITV_EXP_PRE_RPT`)은 상태와 그때의 첨부파일을 적고 학력 · 경력 요약(18.7)만 AI 에 시켜 내용 칸(`CONT`)에 넣으며(2026-12-27. 앞에는 AI 를 부르지 않았다. 끝내 못 만들면 요약 없이 끝낸다), 면접 종류별 리포트 줄이 각자 `/experienced/pre_report` 를 한 번 부른다. 그래서 `brief.points` · `brief.checks` 는 빈 배열이고 `brief.headline` 은 학력 · 경력으로 만든 한 줄이다. `briefInfo` · `briefState` · 다시 만들기 · 잠김은 그대로다.
    - 면접 중 · 면접 뒤로 가는 값(2026-12-24): 면접 방의 `candidateBrief`(5장)와 면접 뒤 리포트 요청의 `briefingSummary`(4.3)는 그 면접 종류의 핵심 이력에서 옮긴 `{ headline, keyPoints[] }` 다(첫 이력의 제목이 `headline`, 이력마다 "제목: 요약" 한 줄). 리포트 요청의 `checkPoints` 는 검증해야 할 내용을 옮긴 것이다(`title` = `issue`, `detail` = `reason`). 그전에 만든 리포트면 앞의 공통 요약 · 확인할 점 그대로다.
  - `questions[].firstScore` · `answerTypes` · `guide`(2026-12-15 더함. 신입 10.2 와 같다): 첫 질문 지수(0 ~ 100 또는 `null`), 예상 답변 유형 · 평가 가이드(글 배열, 없으면 `[]`). 확인할 점에서 만든 준비된 질문에만 있다(대체 질문 · 꼬리 질문 · 칸을 더하기 전에 만든 질문은 `null` · `[]`). 고른 질문만 다시 만들면 옮겨 온 질문은 앞의 값을 그대로 가진다.
  - `questions[].rationale`(2026-12-24 더함. 신입 10.2 와 같다): 질문 선정 근거. 새 Agent(18.5 `pre_questions`)가 질문마다 쓴 글이다(이 질문을 고른 까닭). 앞의 방식으로 만든 질문은 `null`(고른 것만 다시 만든 질문에는 새 근거가 온다. 11.3). 새 Agent 로 만든 질문은 `firstScore` 가 Agent 가 매긴 첫 질문 지수이고(신입과 달리 경력에는 있다), `answerTypes` 가 `[]`, `guide` 는 한 문단(원소 하나)이며 대체 질문이 없다(`fallback` 은 늘 false). `checkPoint` 는 앞과 같이 같은 질문 유형의 검증해야 할 내용이다(질문을 거기서 만든 것은 아니다). 페르소나 질문과 면접위원 경로(12.2)의 질문 줄에도 함께 온다.
  - **페르소나 질문(2026-12-15 더함. 신입 10.2 "페르소나 질문"과 같다)**: `interviews[].personas[]`(`{ id, name, tone, state }`) · `personaId` · `personaStale` · `note` 와 `personaId` 쿼리, 질문의 `defaultQuestionId` 는 10.2 와 같은 뜻이다. 고르기 · 다시 만들기는 기본 질문에서만 한다(페르소나 질문의 id 는 409 `QUESTION_CHANGED`). 없는 페르소나면 404 `PERSONA_NOT_FOUND`, 사용하지 않는 페르소나면 400 `PERSONA_NOT_AVAILABLE`.
- `attachments[]`: `{ attachmentId, seq, docType, fileName, fileSize, kind, method, status, extractionStatus, reason, text, chars, check, round, reextractedBy, extractedAt, locked, issue }`
  - `attachmentId`(2026-12-05 더함): 첨부파일 ID(`EXA` + 날짜 8자리 + 번호 8자리).
  - `extractionStatus`(2026-12-05 더함): 저장된 상태 여섯 가지 그대로. `WAITING`(원본을 받기 전) · `DOWNLOAD_FAILED`(원본 받기 실패) · `RUNNING`(추출 중) · `OK` · `LOW` · `FAILED`(추출 실패). `status` 는 앞과 같은 네 가지다: 받기 전은 `RUNNING`, 받기 실패는 `FAILED` 로 보인다.
  - `kind`: `WORD` · `PPT` · `PDF` · `IMAGE` · `OTHER`(지원하지 않는 형식). `method`: `TEXT`(텍스트 추출) · `OCR`.
  - `status`: `OK`(정상) · `LOW`(글자 적음) · `FAILED`(실패) · `RUNNING`(추출 중). `reason` 은 정상이 아닌 까닭의 글이다. 다시 추출이 실패해 앞의 글을 그대로 두었으면 `OK` 여도 그 까닭이 온다(2026-12-16 더함. 아래 "다시 추출").
  - `text`: 뽑은 글(실패 · 추출 중이면 빈 글). `chars`: 빈칸을 뺀 글자 수. `round`: 화면에서 다시 추출한 횟수.
  - `issue`: 글자 적음 · 실패인가. `check`: 확인이 필요한가(`issue` 이고 `locked` 가 아니다).

면접 일정 `GET /experienced/schedule` → `{ items, days[{ date, count }], total, dayCount, byType[{ interviewType, interviewTypeName, count }], kindMissing, unscheduled[], applicantCount, lastSync, lastScheduleSync(2026-12-17 더함. 11.2 의 가져오기와 같은 모양: 성공한 가장 최근의 면접 일정 받기), interviewerCount, matched, page, size }`.

- **기간 · 페이지(2026-12-07 더함)**: 일정이 많으면 "전체"가 일정 전부(수천 건, 수 MB)를 한 번에 보냈다.
  - `from` · `to`(`YYYY-MM-DD`, 둘 다 선택): 그 날짜들 사이(두 날 포함)의 일정만. `date` 를 주면 `date` 가 먼저다(그날만). 날짜 꼴이 아니면 맞는 줄이 없다(`date` 와 같다).
  - `page`(0부터) · `size`: 거른 일정(`q` · `date` · `from` · `to`)을 시각 순으로 줄 세운 뒤 그 쪽만 `items` 에 싣는다. `size` 는 1 ~ 200(없거나 0 이하면 20, 넘으면 200). **`page` · `size` 를 둘 다 주지 않으면 앞과 같이 거른 일정 모두를 싣는다**(그때 `page` 는 0, `size` 는 `matched`).
  - `matched`: 거른 일정의 수(쪽으로 자르기 전). `total` 은 앞과 같이 거르기 전 전체 일정의 수다.
  - `days` 는 앞과 같이 `q` 에만 맞춘 날마다의 수다(`date` · `from` · `to` 로 거르기 전).

- `items[]`: `{ interviewId, applicant{ applicantId, name, applicantType, applyDeptCode, applyDeptName }, interviewType, interviewTypeName, kindMissing, matchStatus, date, startTime, endTime, scheduledAt, endedAt, room, interviewers[{ employeeNo, name, department, knoxId, attended }], status }`
- `interviewId` 는 **경력 면접 키(`EIV…`)** 다(2026-12-06. 앞에는 옛 면접의 숫자 id 였다). 면접 방(17장) · 질문 API 가 이 키를 쓴다. `status` 는 그 면접의 방에서 온다: 방이 없거나 시작 전이면 `SCHEDULED`, 진행 중이면 `IN_PROGRESS`, 끝났으면 `DONE`.
- `status`: `SCHEDULED`(시작 전) · `IN_PROGRESS`(면접 방에서 시작함) · `DONE`(면접 방에서 끝냄). 아무도 시작하지 않은 면접은 면접 시간이 지나도 `SCHEDULED` 다.
- `kindMissing`: 그 지원자의 유형에 면접 종류 코드와 맞는 면접 종류가 없다(또는 사용 여부가 N이고 그 면접 종류로 만든 질문도 없다. 2026-12-15 전에는 "한 번도 쓰지 않은 면접 종류"였다).
- `matchStatus`(2026-12-05 더함. 새 DB 구상 `experienced-db.md` 3.11절): 불러올 때 지원자의 유형(이 속한 에이전트 유형. 7장. 2026-12-29) + 면접 종류 코드로 면접 종류(에이전트)를 맞춘 결과. `MATCHED`(맞춤) · `DUPLICATE`(같은 지원자의 같은 면접 종류에 맞춘 일정이 이미 있다. 빠른 일정 하나만 맞춘다. 겹친 일정은 줄만 보이고 면접은 만들지 않는다. **다시 등록된 면접(2026-12-18 사용자 결정)**: 같은 지원자 · 같은 면접 종류 코드로 다른 면접ID 의 일정이 오면, 면접 시각이 지났지만(끝 시각, 없으면 시작 시각이 받는 때보다 앞이다. 날짜가 아니라 시각으로 본다) 진행하지 않은 일정은 뒤에 잡힌 일정으로 바꾸고(옛 일정은 지움 표시. 뒤 일정이 함께 오는 동안에는 채용 쪽에 남아 다시 와도 받지 않는다. 뒤 일정이 빠지고 옛 일정만 오면 되살린다), 진행한 면접(면접 방을 시작했거나 면접위원이 한 명이라도 참석했다. "면접 시작"을 누르지 않고 면접을 본 경우를 지키려는 것이다)이 있으면 새로 온 일정은 받지 않는다(저장하지 않는다. 받은 일정 수 `lastSync.interviews` 에도 세지 않는다). 진행하지 않은 일정이 같은 면접ID 로 면접 날짜만 바뀌어 오면 면접일이 지났어도 그 날짜로 고친다. 그래서 `DUPLICATE` 는 대개 둘 다 진행하지 않았고 면접 시각도 지나지 않은 일정이 겹쳤을 때 남는다(시작 시각이 같은 겹침, 받기를 거른 날의 겹침은 지난 뒤에도 남는다).) · `UNKNOWN_KIND`(그 유형에 없는 면접 종류) · `NO_TYPE`(지원자의 유형을 정하지 못함. **2026-12-29 부터 새로 생기지 않는다**: 유형이 없는 지원자의 일정도 신입박사(석사) 에이전트로 맞춘다. 앞에 저장된 줄에만 남는다) · `NO_APPLICANT`(우리 쪽에 없는 지원자). `interviewTypeName` · `kindMissing` 은 일정에 맞춰 저장한 면접 종류로 정한다(2026-12-07. 면접 방 · 질문이 쓰는 것과 같다). 맞추지 못한 일정은 앞과 같이 읽을 때 유형 + 면접 종류 코드로 찾는다.
- `interviewers[]` 의 `name` · `department` 는 저장하지 않고 사내 사람 정보(`USERS`)에서 찾는다(2026-12-05. 없으면 `name` 은 `"-"`, `department` 는 빈 글자). `attended`(2026-12-18 더함): 그 면접위원이 면접일에 그 면접의 면접 방에 들어왔는가(12.1 참석 기록. `ITV_EXP_INTV_SCHD_INTVR.ATND_YN`). 아직이면 `false` 다(불참이라는 뜻이 아니다). 일정 한 줄을 쓰는 응답(관리자 면접 일정 · 리포트 목록, 면접위원의 내 면접)에 모두 나간다. `endTime` 은 끝 시각이 없거나 시작보다 늦지 않으면 빈 글자다.
- `days` 는 `q` 에 맞는 날만(`date` 로 거르기 전), 나머지 숫자는 전체의 것이다. `unscheduled` 는 일정이 없는 지원자다.

면접 평가 `GET /experienced/reports` → `{ items, page, size, total, counts{ ended, reportDone, mailDone, running, check, skipped }, applicantCount }`. 끝난 면접(`DONE`)만 나온다.

- `items[]`: `{ interviewId, applicant, interviewType, interviewTypeName, scheduledAt, endedAt, room, report, mail{ total, sent, failed, retrying }, state }`
- `report`(작업 상태): `{ status, attempts, maxAttempts, doneAt, error, nextRetryAt, skipReason }`
  - `status`: `PENDING`(시작 전) · `RUNNING` · `RETRY`(실패해 `nextRetryAt` 에 다시 한다) · `SUCCEEDED` · `FAILED`(`maxAttempts` 번 모두 실패) · `SKIPPED`(만들지 않음. `skipReason`: `NO_AGENT` · `AGENT_OFF` · `LIVE_OFF`). 2026-12-06 부터 경력의 AI 리포트 표(면접마다 한 줄)에 상태를 두고 백엔드가 스스로 만든다(17.4). `maxAttempts` 는 서버 설정(`app.experienced.report.max-attempts`, 기본 3). `doneAt` 은 리포트를 다 만든 때다.
  - `skipReason`: `NO_AGENT` · `AGENT_OFF` · `LIVE_OFF`. 면접 뒤의 작업이 하나도 접수되지 않은 면접에서만 `SKIPPED` 가 된다.
- `state`: `RUNNING` · `DONE`(리포트가 만들어졌고, 메일을 보내는 설정이면 모두에게 보냈다) · `CHECK`(리포트 작업이나 메일이 실패했다) · `SKIPPED`.
- `mail`: 면접위원 수(`total`)와 보낸 수 · 실패한 수 · 다시 보낼 때를 기다리는 수. `counts.mailDone` 은 모두에게 보낸 면접의 수다.
  메일은 경력 면접만, 면접 뒤 다시 받아 적은 전사로 만든 리포트(REFINED)가 저장된 뒤에 보낸다. 다시 받아 적은 전사가 오지 않는다고 Agent 가 알리면(`POST_STT_FAILED` · `willRetry` false) 면접 중에 받아 적은 말로 만든 리포트로 보낸다(2026-12-24). 메일 설정이 꺼져 있으면(`app.mail.mode=off`. 기본) `sent` · `failed` · `retrying` 은 늘 0이다.

끝난 면접 한 건 `GET /experienced/reports/{interviewId}` → 일정의 한 줄 + `{ state, mail, agent, report, mails[] }`.

- `report`: 위의 작업 상태 + `{ model, content }`. `content` 는 만들어진 뒤에만 있다: `{ headline, overall, items[{ name, description, good, weak, quote, unknown }], checks[{ title, typeName, status, finding, quote }], basis{ interviewers, questions, asked } }`.
  - `basis`(2026-12-06 뜻을 적음): `interviewers` 는 그 면접의 면접위원 수, `questions` 는 면접위원마다의 질문 목록(17.3: 준비된 질문 + 채택한 꼬리 질문)에 나온 서로 다른 질문 수(같은 질문은 한 번), `asked` 는 그 가운데 면접위원이 자기 목록에서 물었음으로 표시한 질문 수다.
  기존 리포트(2.8)의 내용을 옮긴 것이다: `overall` = `overallComment`, `items` = `competencies`(`good` = `assessment`, `quote` = `evidence` 의 첫 줄, `weak` = `weakness`, `unknown` = `undetermined`, `description` = `description`. 2026-12-25 부터 리포트 항목마다 하나다: 4.3). 글이 없는 칸(리포트 작성에서 끈 칸, 2026-12-25 앞에 만든 리포트의 `weak` · `unknown`)은 `null`, `description` 은 빈 글이다. 모든 항목의 `weak` · `unknown` 이 비어 있으면 화면은 `good` 을 "잘 드러남"이 아니라 "평가"로 보인다(2026-12-24).
  `checks`(2026-12-16 더함)는 4.3 의 `checkResults` 를 옮긴 것이다: 면접 전에 만든 확인할 점이 면접에서 확인됐는가. `status` 는 `CONFIRMED` · `PARTIAL` · `NOT_CONFIRMED`, `quote` 는 없으면 `null`. 확인할 점이 없었거나 이 기능 전에 만든 리포트는 빈 배열이다.
- `mails[]`: 면접위원 한 줄 + 작업 상태(`report` 와 같은 모양).
  - `status`: `PENDING`(다시 받아 적은 전사로 리포트가 만들어지기를 기다리거나, 보낼 차례를 기다린다) · `RUNNING`(보내는 중) · `RETRY`(실패해 `nextRetryAt` 에 다시 보낸다) · `SUCCEEDED`(`doneAt` 에 보냈다) · `FAILED`(`maxAttempts` 번 모두 실패했다. 받는 사람의 메일 주소가 사내 사람 정보에 없을 때도 같다. `error` 에 까닭) · `SKIPPED`.
  - `skipReason`: `MAIL_OFF`(메일 설정이 꺼져 있다) · `NO_REPORT`(리포트를 만들지 않는 면접이다).
  - 2026-12-05 부터 경력의 메일 발송 표(`experienced-db.md` 3.25절. 면접 × 면접위원마다 한 줄)에서 읽는다. 줄이 없는 면접위원은 `PENDING`(또는 위의 `SKIPPED`)이다.

### 11.3 규칙과 오류

- **불러오기**(2026-12-05. 새 DB 구상 `experienced-db.md` 2절):
  - **한 번에 하나만 돈다.** 불러오는 중이면 409 `IMPORT_RUNNING`. 불러오던 서버가 멈춰 30분 넘게 "불러오는 중"으로 남은 기록은 실패로 돌리고 새로 시작한다.
  - **지원자 정보 받기**(2026-12-17 바뀜. 앞에는 새 지원자만 받았다): 채용 시스템에서 기준일(수정일이 있으면 수정일, 없으면 등록일)이 읽는 범위 안인 지원자와 그 지원자의 정보 일곱 가지(지원자 기본 ~ 지원동기) · 첨부파일 목록을 읽어 우리 쪽 지원자(지운 것 포함)와 비교한다. 읽는 범위는 처음에는 최근 1년(`app.experienced.initial-window-days`), 그 뒤에는 최근 7일(`app.experienced.sync-window-days`. 마지막 성공이 그보다 오래됐으면 그때부터)다.
    - 우리 쪽에 없으면 새로 받는다(`NEW`).
    - 있고, **받은 내용(정보 일곱 가지와 첨부파일 목록)이 우리 DB 의 것과 하나라도 다르면** 수정된 지원자다(`UPDATED`). 기준일이 아니라 내용으로 가른다: 서버가 우리 DB 의 그 지원자 정보와 받은 정보를 순서대로 칸마다 비교한다(기준일 · 데이터기준일은 비교하지 않는다. 블라인드 칸은 저장하지 않아 비교에 없다). 수정된 지원자는 **첨부파일 · 사전 리포트 · 질문(페르소나 묶음 포함)을 모두 지우고** 정보 일곱 가지를 새 내용으로 바꾼 뒤, 새 지원자처럼 첨부파일을 모두 다시 받고 사전 리포트와 질문을 새로 만든다(만든 까닭 `FIRST`). 만드는 동안에는 앞의 사전 리포트 · 질문이 보이지 않는다.
    - 그 밖에는 건너뛴다(`EXISTS`): 내용이 같다(기준일만 바뀌어도 건너뛴다). 또는 **면접일이 지났거나 면접 방을 시작한 면접이 하나라도 있는 지원자**다(보던 사전 리포트 · 질문이 바뀌지 않게 수정된 내용을 받지 않는다. `BRIEF_LOCKED` 와 같은 기준).
    - 이번에 읽히지 않은 지원자는 그대로 둔다(지우지 않는다).
  - **받은 값은 자르지 않는다**(2026-12-17): 채용 시스템의 값이 우리 칸보다 길면 저장하지 않고 409 `EXP_VALUE_TOO_LONG` 으로 멈춘다(그 불러오기는 실패로 남고, `lastFailure.reason` 에 어느 지원자 · 면접의 어느 칸이 몇 자인지 적힌다). 칸 크기를 맞춘 뒤 다시 가져온다.
  - **유형 판정**: 박사 졸업 + 근무경력 → `CAREER_PHD`, 석사 졸업(박사 졸업 없음) + 근무경력 → `CAREER_MASTER`, 둘 다 없음 + 근무경력 → `CAREER`, 박사 졸업 + 근무경력 없음 → `PHD`, 그 밖은 유형 없음. 학위는 졸업여부가 "졸업"인 줄만 인정한다(수료 · 재학 · 중퇴는 아니다). 석박사통합은 박사로 본다. 근무경력은 줄이 하나라도 있으면 있음이다(연구경력은 아니다). 유형은 받을 때(새로 받을 때와 수정된 정보를 받을 때) 정한다.
  - 유형이 없는 지원자도 정보는 저장한다. 유형은 화면에 "유형 없음"으로 보이고, 질문과 사전 리포트는 신입박사(석사) 에이전트(`PHD`)로 만든다(2026-12-29 고객 요청. 앞에는 만들지 않았다).
  - **에이전트는 둘로 묶는다(2026-12-29 고객 요청. 7장)**: 위에서 정한 유형은 그대로 저장하고 화면에 보인다. 에이전트를 찾을 때만 `PHD` · 유형 없음 → `PHD`(신입박사(석사)), `CAREER` · `CAREER_PHD` · `CAREER_MASTER` → `CAREER`(기업체)로 바꾼다.
  - **면접 일정 받기**(2026-12-17: 지원자 정보 받기와 따로 돈다. 지원자 정보 받기가 실패해도 돈다): **면접일이 받는 날이거나 그 뒤인 일정만 읽어** 우리 쪽과 견준다(지난 일정은 읽지 않는다. 처음 들여올 때는 `app.experienced.schedule-past-days` 로 앞당길 수 있다). 아직 우리 쪽에 없는 지원자의 일정은 `NO_APPLICANT` 로 두었다가 지원자가 들어온 뒤의 면접 일정 받기 때 잇는다. 면접ID로 견주어 바뀐 일정은 고치고, 새 일정은 넣고, 오지 않은 일정은 지운다(지움 표시). 다만 받은 일정이 0건인데 지울 일정이 있으면 지우지 않고 502 `EXP_SOURCE_FAILED` 로 멈춘다(2026-12-23). **면접일이 지났거나 면접 방을 시작한 일정은 바꾸지 않는다**(오지 않아도 지우지 않는다. 진행하지 않은(면접 방을 시작하지 않은) 일정이 다시 등록되면 예외다(2026-12-18): 같은 면접ID 로 면접 날짜가 바뀌어 오면 그 날짜로 고치고, 면접 시각이 지난 뒤 같은 지원자 · 같은 면접 종류의 뒤 일정이 다른 면접ID 로 오면 옛 일정을 지움 표시한다. 11.3 `matchStatus`. 앞에는 지원자의 마지막 면접일이 지났는지로 보았다. 이제 일정마다 본다). 면접위원은 빠진 사람을 지우고 새 사람을 넣는다(남는 사람의 줄은 그대로 둔다. 2026-12-17). 필수 칸(면접ID · 지원자ID · 면접 종류 · 면접일 · 시작 시각)이 빈 줄과 면접ID가 겹친 줄은 받지 않는다.
  - 지원자 정보 받기와 면접 일정 받기는 저마다 한 트랜잭션이다(2026-12-17). 실패하면 그 받기만 모두 되돌리고 기록만 실패로 남는다(`lastFailure`).
- **사전 리포트와 질문 만들기**(2026-12-05 바뀜. 새 DB 구상 `experienced-db.md` 2절 9번. 신입과 같은 방식으로 자기 표에 상태와 다시 시도를 둔다. AI 작업 `BRIEFING` 을 거치지 않는다):
  - **사전 리포트**는 지원자마다 하나다. 유형이 정해진 지원자의 첨부파일이 모두 끝난 상태(추출 완료 · 글자 적음 · 추출 실패 · 받기 실패)가 되면 만든다. 그때의 첨부파일을 남긴다(쓴 파일과 추출 회차, 못 쓴 파일과 그 까닭).
  - **질문**은 지원자의 유형에 있는, 쓰는 면접 종류마다 만든다(2026-12-17 바뀜: **면접 일정이 없어도 만든다.** 앞에는 일정이 맞춰진 면접 종류에만 만들었다). 사전 리포트가 끝난 뒤에(성공 · 실패) 만들고, 기본 질문이 끝나면 페르소나 묶음도 만든다.
  - **수정된 지원자**(2026-12-17): 다시 불러와 정보가 바뀌면 앞의 첨부파일 · 사전 리포트 · 질문(페르소나 묶음 포함)을 모두 지우고(지움 표시) 새 지원자처럼 처음부터 만든다(까닭 `FIRST`). 첨부파일을 모두 다시 받아 추출이 끝난 뒤에 만든다.
  - **다시 추출이 끝나면** 사전 리포트와 기본 질문을 스스로 다시 만든다(새 줄이 지금 쓰는 줄이 되고 앞의 줄은 지난 줄로 남는다). 2026-12-16 바뀜:
    - 쓰는 파일이나 **추출한 글이 앞과 달라졌을 때만** 다시 만든다. 글이 같으면 사전 리포트와 질문을 그대로 둔다.
    - 질문이 잠긴 면접 종류가 **하나라도** 있으면(면접일이 지났거나 면접을 시작했다. 당일은 잠기지 않는다) 사전 리포트와 질문을 모두 그대로 둔다(`BRIEF_LOCKED` 와 같은 규칙). 앞에는 잠긴 면접 종류의 질문만 그대로 두고 사전 리포트는 다시 만들었다.
    - 사전 리포트나 질문을 만드는 중에 추출이 끝나면, 만들기가 끝난 뒤에 다시 견주어 다시 만든다. 앞에는 건너뛰어 옛 질문이 남았다.
  - 오류가 나면 `maxAttempts`(기본 3)번까지 5분 뒤에 다시 시도한다(`RETRY`). 만드는 중인 채 30분을 넘긴 줄은 오류로 친다(서버의 줄에서 차례를 기다리는 것은 멈춘 것이 아니다. 2026-12-25). 설정은 `app.experienced.generation.*` 다.
  - **HR면접은 기술면접 뒤에 만든다(2026-12-21 더함. 사용자 결정)**: HR면접(`HR`)의 면접 종류별 리포트 · 질문은 그 지원자의 기술면접(`TECH`)이 끝나기를 기다렸다가, 기술면접의 AI 리포트를 지원자 조회의 `profile` 에 실어(18.5 의 「앞선 기술면접 결과」. 2026-12-24 전에는 4.1 의 `previousInterviews`) 만든다. 사전 리포트의 공통 부분과 기술면접의 것은 지금까지와 같이 바로 만든다. 신입은 그대로다.
    - 기다리는 때: 그 지원자에게 짝이 맞은(`MATCHED`) 기술면접 일정이 있고, 그 면접이 끝나지 않았고, 예정한 끝 시각이 지나지 않았고, HR면접 일정이 없거나 기술면접보다 뒤일 때(기술면접을 시작했으면 예정한 끝 시각이 지나도 끝날 때까지 기다린다). 기술면접이 끝난 뒤 그 AI 리포트 작업이 끝날 때까지(성공 또는 끝내 실패)도 이어서 기다린다. 그 밖에는(기술면접 일정이 없다 · HR면접이 먼저다 · 기술면접을 하지 않고 끝 시각이 지났다) 기다리지 않고 지금까지와 같이 만든다.
    - 만드는 때: 기술면접의 AI 리포트 작업이 끝났을 때(성공하면 실어서, 끝내 실패하면 없이). 그때 HR면접 것이 이미 있어도 잠기지 않았으면 면접 종류별 리포트와 질문을 다시 만든다(까닭 `PREVIOUS_INTERVIEW`). 잠겼으면(면접일 다음 날부터 · 면접을 시작했다) 그대로 둔다. 기다리는 동안 예정한 끝 시각이 지난 것은 다음 불러오기 때 만든다.
    - 사람이 누르는 "다시 만들기"(지원자 하나 · 한꺼번에)는 기다리지 않고 바로 만든다. 끝난 기술면접의 AI 리포트가 있으면 싣는다.
    - 화면에 주는 값: 지원자 상세의 `interviews[]`(11.2)와 면접위원의 면접 하나(12.2)에 `waitingFor`(기다리는 면접 종류의 코드. 지금은 `"TECH"` 또는 `null`. 2026-12-24 에 `"JOB"` 에서 바꿈. 기다리는 동안 그 면접 종류의 `status` 는 `NONE` 이다)와 `previousInterview`(HR면접에만. 그 지원자의 끝난 기술면접 AI 리포트의 요약 `{ interviewType, interviewTypeName, endedAt, headline, strengths[], concerns[], nextRoundChecks[] }`. 리포트가 없으면 `null`. 지금의 값이다: 질문을 만들 때 실은 값을 따로 저장하지 않는다). 지원자 목록 줄의 면접 종류별 질문 상태(`items[].questions[]`)에도 `waitingFor` 를 싣는다. 기다리는 것은 "확인 필요"가 아니다: `check` · 확인 필요 수 · `regenTargets` · 한꺼번에 만들기의 확인(`regenerate-check`)에 넣지 않는다.
    - `app.experienced.hr-after-job`(기본 true)로 끈다. 끄면 지금까지와 같이 한꺼번에 만든다.
  - 스스로 만드는 것은 `app.experienced.generate-on-sync`(기본 true)로 끈다. 정해진 때에 한꺼번에 만드는 자동 생성은 없다(`lastBatchAt` · `nextBatchAt` 은 `null`).
  - 면접 방(17장)은 이 기본 질문 묶음을 바로 읽는다(2026-12-06. 앞에는 옛 면접의 질문으로 옮겨 적었다).
  - **첨부파일에서 제대로 뽑은 글을 Agent 로 보낸다**(2026-12-23. 이름 · 학교명 · 연락처를 가린다. 18.5). 어느 파일을 쓸 수 있었는지도 남긴다. 그전에 만든 리포트와 질문은 저절로 다시 만들지 않는다.
- **다시 만들기의 고른 질문만(2026-12-06 더함)**: 10.3 의 "고른 질문만 다시 만들기"와 같다.
  - **고른 질문만 다시 만들기(2026-12-06 더함)**: body `{ interviewType, questionIds: ["질문 id", …] }`. 그 면접 종류의 지금 질문(`interviews[].questions[]`) 가운데 고른 질문(과 그 질문의 예상 꼬리 질문)만 새로 만들고 나머지는 그대로 둔다. 사전 리포트는 다시 만들지 않는다. **예상 꼬리 질문만 고를 수도 있다(2026-12-09 더함)**: `questionIds` 에 `"질문 id#f순번"`(순번은 그 질문의 `followUps[]` 의 0부터 자리)을 넣으면 그 꼬리 질문만 새로 만들고 질문과 나머지 꼬리 질문은 그대로 둔다(경력도 2026-12-24 부터 아래의 새 Agent 경로다). 질문과 그 질문의 꼬리 질문을 함께 고르면 질문과 함께 새로 만든다. 새로 만든 꼬리 질문은 `questions[].followRegenerated[]`(`followUps` 와 같은 순서 · 같은 수)가 `true` 다(질문과 함께 새로 나온 꼬리 질문도 `true`). `questionIds` 가 없거나 비어 있으면 앞과 같다.
    - **기다리지 않는다(2026-12-09 바뀜)**: 10.3 과 같다. 접수한 뒤의 지원자 팝업을 돌려주고, 만드는 동안 그 면접 종류는 `partialRunning: true` 이며 앞의 질문이 그대로 보인다. 다 만들면 새 묶음이 지금 쓰는 질문이 되고 면접 방(17장)도 그것을 바로 읽는다.
    - `interviewType` 이 없으면 400 `VALIDATION`. 지금 정상으로 만들어진 질문(`OK` · `SHORT` · `FALLBACK`)이 없거나 고른 id 가 그 질문이 아니면 409 `QUESTION_CHANGED`(화면은 지원자를 새로 읽는다). `"질문 id#f순번"` 의 질문이 지금 질문이 아니거나 그런 순번의 꼬리 질문이 없어도 같은 409 다. 잠김 · 만드는 중 · 없는 면접 종류는 앞과 같은 409.
    - **새 Agent 로 하나씩 만든다(2026-12-24 바뀜. 18.5. 10.3 과 같다)**: 고른 질문마다 `/experienced/regenerate_question` 을, 고른 꼬리 질문마다 `/experienced/regenerate_follow_up` 을 차례로 한 번씩 부른다(그 면접 종류의 지금 질문 전체를 함께 보낸다. 앞에서 새로 만든 글도 넣어 보낸다. 4.1 · 4.1.1 은 부르지 않는다). 질문의 순서와 수, 다시 만든 질문의 질문 유형은 앞의 것 그대로이고, 선정 근거 · 예상 꼬리 질문 · 평가 가이드 · 첫 질문 지수는 새로 온다(고르지 않은 질문의 지수는 그대로다). 고른 것 가운데 만들지 못한 것(Agent 가 두 번 만들어도 앞과 같은 글인 것 포함)은 앞의 것을 그대로 두고, 하나도 만들지 못하면(Agent 오류, 서버가 멈춤) 그 면접 종류가 `FAILED` · `showingPrevious: true` 가 되고 앞의 질문이 그대로 쓰인다(다시 시도하지 않는다. 2026-12-09 전에는 502 `REGEN_FAILED` 였다).
- **페르소나 묶음(2026-12-15 더함. 10.3 "페르소나 묶음"과 같다)**: 기본 질문 묶음이 지금 쓰는 줄이 되면 사용 중인 페르소나마다 말투만 바꾼 페르소나 묶음을 만든다. 기본 묶음은 **페르소나 없이** 만든다(그전에는 사용 중인 첫 페르소나로 만들었다). **글은 새 Agent 가 질문과 함께 준다(2026-12-24 바뀜. 18.5 의 `persona_versions`)**: 모든 줄의 글이 온 페르소나의 묶음은 그 자리에서 `OK` 로 넣고 Agent 를 따로 부르지 않는다. 글이 오지 않았거나 모자란 페르소나의 묶음과 나중에 켠 질문 스타일의 묶음은 만드는 중으로 두고 `/experienced/persona_questions` 로 따로 만든다(2026-12-24. 한 번 부르면 그 기본 묶음의 만드는 중인 페르소나 묶음을 모두 채운다. 판이 오지 않은 페르소나의 묶음은 다시 시도한다. 4.1.2 는 없앴다). 고른 질문만 다시 만든 뒤의 묶음은 새로 만든 줄의 글이 함께 오므로 그 자리에서 넣고, 나머지 줄은 앞 페르소나 묶음의 글을 줄마다 옮겨 적는다.
  - 경력만의 것: 정해진 때의 자동 생성이 없어서, **불러오기**(`POST /experienced/applicant-sync`)의 끝에 잠기지 않은 면접의 지금 쓰는 기본 묶음에 사용 중인 페르소나의 묶음이 없으면(새로 켠 페르소나, 이 기능 전에 만든 질문) 그 페르소나 묶음만 만든다. 만들다 실패한 것은 다시 고르지 않는다(`generate-on-sync` 가 꺼져 있으면 하지 않는다).
  - 지원자 목록 · 요약 · 확인 필요는 기본 묶음만 센다. 면접위원 묶음(면접위원이 다시 만든 질문)은 2026-12-15 에 없앴다(DB 에서 지웠다. 그 질문을 가리키던 면접 방 기록은 옮겨 적은 원래 질문으로 다시 잇는다).
- **사전 리포트만 다시 만들기(2026-12-09 더함)**: 10.3 의 같은 이름의 규칙과 같다(`POST /experienced/applicants/{applicantId}/pre-interview-report/regenerate`). 질문이 잠긴 면접 종류가 있거나 면접일이 지난 지원자면 409 `BRIEF_LOCKED`, 공통 부분이나 면접 종류별 리포트를 만드는 중이면 409 `BRIEF_RUNNING`. 공통 부분과 함께 질문을 만들 수 있는 면접 종류(코드가 `TECH` · `HR` 이고 쓰는 것. 면접 일정은 없어도 된다)의 면접 종류별 리포트도 다시 만든다(2026-12-15). 다시 추출이 끝난 뒤의 자동 다시 만들기(사전 리포트와 질문을 함께)는 그대로다.
- **질문 잠금**: 그 면접 종류의 면접일이 지났거나, 면접을 시작했거나, 지원자의 마지막 면접일이 지났으면 다시 만들 수 없다. **면접일 당일에는 면접을 시작하기 전까지 잠기지 않는다**(2026-12-16 사용자 결정. 신입과 같다. 앞에는 당일부터 잠겼다). 가져올 때의 자동 생성도 당일 것을 만든다.
- 지금 질문을 만들 수 있는 면접 종류는 코드가 `TECH` · `HR` 인 것뿐이다(2026-12-24 바꿈. 앞에는 `JOB` · `PERSONALITY`). 그 밖의 코드는 `FAILED`("맞는 면접 종류가 없습니다")로 보이고, 그 코드의 일정은 면접을 만들지 않는다.
- **첨부파일**(2026-12-05. 새 DB 구상 `experienced-db.md` 2절 5번): 불러올 때 새로 받거나 수정된 지원자의 목록을 받기 전(`WAITING`)으로 넣는다. 원본 파일은 불러오기가 끝난 뒤 하나씩 받아 파일 저장소에 두고(DB 에 넣지 않는다) 글자를 뽑는다. 받지 못하면 `DOWNLOAD_FAILED`. 바뀐 것이 없는 지원자의 파일은 다시 받지 않는다.
- **다시 추출**: 받아 둔 원본으로 다시 뽑는다. 원본이 없으면(받기 실패) 파일부터 다시 받는다. `round`(다시 추출한 횟수)가 1 늘고 `reextractedBy` 에 누른 사람의 이름이 나온다(녹스아이디를 저장하고 이름은 사내 사람 정보(`USERS`)에서 찾는다. 없으면 `-`).
  - 앞에 뽑은 글이 있는데 다시 추출이 실패하거나, 정상이던 파일이 글자 적음으로 나오면 **앞의 글과 상태를 그대로 두고** `reason` 에 까닭을 적는다(2026-12-16 더함). `round` · `reextractedBy` · `extractedAt` 은 이번 시도의 것이다.
  - 오래 남은 추출을 실패로 돌리는 30분(`app.experienced.extract-stuck-minutes`)은 접수한 때가 아니라 추출을 **실제로 시작한 때**부터 센다(2026-12-16 바뀜). 순서를 기다리는 파일은 실패로 돌리지 않는다.
- 첨부파일 추출: 추출은 요청 스레드 밖에서 돈다(`app.experienced.extract-async`). 뽑힌 글자가 `app.experienced.low-chars`(기본 50)보다 적으면 `LOW` 다.

| 상태 | code | 언제 |
| --- | --- | --- |
| 400 | `VALIDATION` | 다시 만들 면접 종류가 그 유형에 없다 |
| 404 | `APPLICANT_NOT_FOUND` | 가져온 지원자가 아니다 |
| 404 | `ATTACHMENT_NOT_FOUND` | 그 지원자에게 그 순번의 첨부파일이 없다 |
| 404 | `EXP_REPORT_NOT_FOUND` | 끝난 면접이 아니다 |
| 409 | `QUESTION_LOCKED` | 면접일이 지났거나 면접을 시작해 질문을 다시 만들 수 없다(면접일 당일이어도 면접을 시작하기 전에는 만들 수 있다. 2026-12-16 바뀜) |
| 409 | `QUESTION_NO_AGENT` | 없거나 쓰지 않는 면접 종류다 |
| 409 | `QUESTION_NO_SCHEDULE` | (2026-12-17 없앰: 면접 일정이 없어도 질문을 만든다) |
| 409 | `QUESTION_RUNNING` | 이미 만드는 중이거나 다시 시도를 기다리는 중이다 |
| 409 | `QUESTION_NOTHING` | 다시 만들 질문이 없다 |
| 409 | `QUESTION_CHANGED` | 고른 질문만 다시 만들려는데 고른 id 가 지금 질문이 아니다(2026-12-06 더함) |
| 502 | `REGEN_FAILED` | (2026-12-09 부터 쓰지 않는다: 고른 질문만 다시 만들기는 기다리지 않고, 실패는 그 면접 종류의 `FAILED` 로 보인다) |
| 409 | `BRIEF_LOCKED` | 질문이 잠긴 면접 종류가 있거나 면접일이 지난 지원자라 사전 리포트를 다시 만들 수 없다(2026-12-09 더함) |
| 409 | `BRIEF_RUNNING` | 이미 사전 리포트를 만드는 중이거나 다시 시도를 기다리는 중이다(2026-12-09 더함) |
| 409 | `APPLICANT_CLOSED` | 면접일이 지난 지원자의 첨부파일은 다시 추출할 수 없다 |
| 409 | `EXTRACT_RUNNING` | 이미 추출하는 중이다 |
| 409 | `EXTRACT_NOTHING` | 다시 추출할 첨부파일이 없다 |
| 409 | `IMPORT_RUNNING` | 지원자 정보를 불러오는 중이다(한 번에 하나만 돈다) |
| 502 | `EXP_SOURCE_FAILED` | 가져오는 곳에서 받지 못했다. 받은 면접 일정이 0건인데 우리 쪽에 지울 일정이 있을 때도 이 오류다(있던 일정은 그대로 둔다) |
| 409 | `EXP_VALUE_TOO_LONG` | 채용 시스템에서 받은 값이 우리 칸보다 길다. 자르지 않고 멈춘다(2026-12-17 더함) |
| 409 | `EXP_VALUE_MISSING` | 채용 시스템의 면접위원에 녹스아이디(`knox_id`)가 비었다. 빼지 않고 멈춘다(글에 면접 키. 2026-12-18 더함) |
| 409 | `EXP_INTERVIEWER_NOT_FOUND` | 채용 시스템의 면접위원 녹스아이디가 사내 사람 정보(재직 · 휴직)에 없다. 면접 일정 받기는 아무것도 저장하지 않고 멈춘다(지원자 정보 받기는 따로 돌아, 그쪽이 저장한 것은 남는다. 글에 지원자ID · 면접 종류 · 녹스아이디. 앞의 10건과 전체 건수). 찾은 사람은 대소문자를 가리지 않고 USERS 의 값으로 저장한다(2026-12-19 더함) |
| 409 | `EXP_RECRUITER_NOT_FOUND` | 채용 시스템의 채용담당자(`recruiter_code`. 녹스아이디로 내려온다)가 사내 사람 정보(재직 · 휴직)에 없다. 지원자 정보 받기는 아무것도 저장하지 않고 멈춘다(면접 일정 받기는 따로 돈다. 글에 지원자ID · 값). 이미 받은 지원자 · 면접일이 지난 지원자의 채용담당자도 함께 검사하므로, 퇴직한 채용담당자가 한 명이라도 있으면 채용 시스템에서 고칠 때까지 지원자 정보 받기 전체가 멈춘다. 빈 값은 그대로 받는다(2026-12-19 더함) |

## 12. 면접위원 (제안. 새 목업 v2 기준, 세 레포 합의 전)

면접위원 화면이 쓰는 API. 경로는 모두 `/api/v1/me/...` 이고, **로그인한 사람의 녹스아이디로 거른다**(역할을 보지 않는다. 관리자도 자기가 면접위원으로 들어 있는 것만 본다).
주인 패키지: 신입은 `newgrad`, 경력은 `experienced`(면접위원이 다시 만드는 질문은 2026-12-15 에 없앴다. 옛 `myquestion` 은 2026-12-06 에 없앴다).

### 12.1 신입: 내 조와 조 면접

| 메서드 | 경로 | 하는 일 |
| --- | --- | --- |
| GET | `/me/new-grad/groups` | 내가 평가위원으로 들어 있는 조: 볼 수 있는 채용 시즌 모두에서(날짜 → 시즌 → 면접 종류 → 조 코드 순) `{ items[] }` |
| GET | `/me/new-grad/seasons/{seasonId}/groups/{type}/{code}` | 조 하나. 위의 한 줄 + `locked` |
| GET | `/me/new-grad/seasons/{seasonId}/groups/{type}/{code}/applicants/{applicantNo}?personaId=` | 그 조의 지원자 한 명의 사전 리포트와 그 조의 면접 종류의 질문(`personaId`: 그 페르소나의 질문으로. 2026-12-15) |
| GET | `/me/new-grad/seasons/{seasonId}/groups/{type}/{code}/asked` | 그 조에서 내가 해 둔 "물었음" 표시(2026-12-05 더함) |
| PUT | `/me/new-grad/seasons/{seasonId}/groups/{type}/{code}/applicants/{applicantNo}/asked` | 표시 하나를 켜고 끈다(2026-12-05 더함) → 그 조의 내 표시 |
| POST | `/me/new-grad/seasons/{seasonId}/groups/{type}/{code}/enter` | 조 면접 화면에 들어왔음을 알린다(2026-12-17 더함) → 204. 면접일이면 내 참석을 기록한다 |
| POST | `/me/new-grad/seasons/{seasonId}/groups/{type}/{code}/presence` | 조 면접 화면에 "지금 있다"고 알리고 그 조 면접위원의 참석 · 접속 중을 받는다(2026-12-18 더함) → `{ onlineSeconds, interviewers[] }` |

- **조는 시즌 · 면접 종류 · 조 코드로 가린다(2026-12-05)**: `{type}` 은 면접 종류 코드(`PERSONALITY` · `JOB`)다. 같은 조 코드라도 임원 A1 과 기술 A1 은 다른 조이고, 시즌이 다르면 다른 조다.
  - 면접위원이 볼 수 있는 시즌은 마감하지 않은 시즌과, **신입 면접위원 권한이 남아 있으면 마감한 시즌도**다(2026-12-23 사용자 결정 "마감과는 별개로 권한에 저장된것을 기준으로". 권한은 마지막 면접일 3일 뒤까지. 8장). 권한이 끝난 뒤의 마감한 시즌과 지운 시즌은 404 `SEASON_NOT_OPEN`. 목록에도 볼 수 있는 시즌의 조만 온다.
- 조: `{ seasonId, seasonName, interviewType, interviewTypeName, groupCode, date, locked, interviewers[{ employeeNo, name, department }], applicants[{ order, applicantNo, name, applyDivision, jobCategory, majorField }] }`.
  `locked` 는 면접일이 지난 조(면접일 다음 날부터)다. 목록의 줄에는 `locked` 가 없다. 면접일을 아직 모르는 조는 `date` 가 `null` 이고 목록의 맨 뒤에 온다.
- 지원자: `{ applicant, brief, interviews[] }`.
  - `applicant`: 조의 지원자 한 줄 + `{ applicantType, finalEducation }`. 지원자 정보(기본사항)가 올라오지 않았으면 유형은 `OPEN`, `brief` 는 `null` 이다.
  - `brief`: 관리자 신입(10장)의 사전 리포트와 같다.
  - `interviews[]`: **그 조의 면접 종류 하나**(인성 조에서는 임원면접, 직무 조에서는 기술면접. 그 유형에 그 면접 종류가 없으면 빈 배열) `{ interviewType, interviewTypeName, agent, kindSummary, questions[], regen, note, defaultPersona, personas[], personaId, personaStale }`.
    - `kindSummary`: 그 면접 종류의 면접 종류별 요약(10.2 와 같은 모양. 2026-12-14 더함).
    - `questions[]`: 관리자 화면(10.2)의 생성 결과와 같은 질문이다(같은 모양. `checkPoint` · `firstScore` · `answerTypes` · `guide` · `defaultQuestionId` 포함). id 는 글자다(`NGI` + 날짜 8자리 + 번호 8자리).
      - **면접위원의 다시 만들기를 없앴다(2026-12-15. 12/14 설계 6-4)**: 앞의 `persona` · `followPersonas[]` 칸은 오지 않는다. `regenerated` · `followRegenerated[]` 는 관리자가 고른 질문만 다시 만든 표시로 10.2 와 같이 온다. 늘 기본 질문(또는 고른 페르소나의 질문)이 보인다.
    - `regen`: 늘 `null` 이다(2026-12-15. 앞에는 내가 다시 만든 기록이었다).
    - **페르소나 칩(2026-12-15 더함)**: `personas[]` · `personaId` · `personaStale` 과 `personaId` 쿼리는 관리자 질문 상세(10.2 "페르소나 질문")와 같다. 화면은 칩으로 고르고, 고른 페르소나는 DB 에 두지 않는다(브라우저가 기억한다). 페르소나 질문은 읽기만 한다. 없는 페르소나면 404 `PERSONA_NOT_FOUND`, 사용하지 않는 페르소나면 400 `PERSONA_NOT_AVAILABLE`.
    - `note`: 질문이 없을 때의 까닭(만들기 전 · 만드는 중 · 실패). 있으면 빈 글.
    - `defaultPersona`: 2026-12-15 부터 늘 `null` 이다(기본 질문을 페르소나 없이 만든다. 10.3 "페르소나 묶음"). 그전에는 사용 중인 첫 페르소나였다.
- **면접위원의 신입 질문 다시 만들기 · 처음 질문으로는 없앴다(2026-12-15)**: `POST …/questions/regenerate` · `POST …/questions/reset` 경로가 없다(404). 질문은 관리자 화면(10장)에서만 다시 만든다. 경력(12.2)도 같은 날 없앴다.
- **물었음 표시(2026-12-05 더함. 새 DB 구상 `new-grad-generation-db.md` 3.4절의 `ITV_NEW_QST_ASK`)**: 면접위원마다 따로다(같은 조의 다른 면접위원 · 관리자에게 보이지 않는다). 앞에는 화면이 브라우저에만 두었다.
  - **표시는 늘 기본 질문에 붙는다(2026-12-15)**: 페르소나 질문의 id 를 보내도 짝인 기본 질문(`defaultQuestionId`)에 붙는다. 그래서 칩을 바꿔도 같은 표시가 보인다(화면은 페르소나 질문의 `defaultQuestionId` 로 표시를 찾는다).
  - 응답(읽기 · 바꾸기 모두): `{ items: { "접수번호": ["질문 id", "질문 id#꼬리 순번", …] } }`. 지금 쓰는 기본 질문에 한 표시만 온다(질문 id 는 기본 질문의 id). 예상 꼬리 질문은 `질문 id#순번`(순번은 그 질문의 `followUps[]` 에서 0부터). 표시가 없는 지원자는 빠진다.
  - 바꾸기 요청: `{ interviewType, questionId, followUp, asked }`. `followUp` 은 예상 꼬리 질문이면 0부터의 순번, 질문이면 `null`(또는 없음). `asked` 는 켜면 `true`, 끄면 `false`. `interviewType` 은 보내지 않으면 그 조의 면접 종류로 본다(다르면 400 `INTERVIEW_TYPE_INVALID`).
  - 꼬리 질문을 켜면 위 질문도 함께 켜고, 질문을 끄면 그 꼬리 질문의 표시도 함께 끈다.
  - 지금 쓰는 기본 질문(또는 그 짝인 페르소나 질문)이 아니거나(그 사이 관리자가 다시 만들었다) 없는 꼬리 순번이면 409 `QUESTION_CHANGED`. 화면은 지원자와 표시를 새로 읽는다.
  - 면접일과 상관없이 표시는 읽고 바꿀 수 있다(2026-12-15 사용자 결정: 면접 당일에만 받는 규칙은 두지 않는다).
- **참석 기록(2026-12-17 더함)**: 면접위원이 **면접일에** 면접 방에 들어오면 서버가 그 사람의 참석을 DB 에 남긴다(신입 `ITV_NEW_INTVR_SCHD.ATND_YN`, 경력 `ITV_EXP_INTV_SCHD_INTVR.ATND_YN`). 2026-12-18 부터 응답에 낸다: 관리자 일정 응답의 `interviewers[].attended`(10.2 · 11.2)와 아래 "접속 중".
  - 신입: 조 면접 화면이 열릴 때 `POST …/enter` 를 부른다(요청 본문 없음. 여러 번 불러도 같다). 조 준비 화면은 부르지 않는다. 통신이 끊기거나 5xx 이면 조용히 다시 보내고, 전날 열어 둔 화면을 면접일에 이어 쓰면 사람이 누르거나 화면으로 돌아올 때 다시 부른다. 열어 둔 사이에 면접 날짜가 바로잡힐 수 있어, 같은 날에도 사람이 쓰는 동안 10분에 한 번까지 다시 부른다. 경력: `POST /interviews/{EIV}/room`(17.1)이 같은 일을 한다.
  - 면접일이 아니면 기록하지 않고 똑같이 204 로 답한다. 이미 참석이면 그대로 둔다. **불참이라는 값은 없다**: 비어 있으면 아직 들어오지 않은 것이다.
  - 내가 들어가는 조가 아니면 404 `GROUP_NOT_FOUND`, 볼 수 없는 시즌이면 404 `SEASON_NOT_OPEN`. 화면은 이 호출이 실패해도 알리지 않고 그대로 쓴다.
- **접속 중(2026-12-18 더함. 사용자 요청: 면접 방에서 어느 면접위원이 들어왔는지 보고, 나중에 관리에도 쓴다)**: 화면이 "지금 있다"고 알리는 호출 하나가 내 기록을 남기고 그 방 면접위원 모두의 참석 · 접속 중을 돌려준다. Agent 를 거치지 않는다(실시간 기능을 쓰지 않는 면접 · 신입 조 면접도 같다).
  - 신입 `POST /me/new-grad/seasons/{seasonId}/groups/{type}/{code}/presence`, 경력 `POST /me/experienced/interviews/{id}/presence`(12.2). 요청 본문 없음. 화면은 **들어올 때 한 번, 그 뒤 20초쯤마다** 부른다(화면이 가려져 있어도. 화면을 닫으면 멈춘다).
  - 응답(두 구분이 같다): `{ onlineSeconds, interviewers: [ { employeeNo, name, attended, online, me } ] }`(녹스아이디 순).

    ```json
    { "onlineSeconds": 60,
      "interviewers": [ { "employeeNo": "E1002", "name": "박준호", "attended": true, "online": true, "me": true },
                        { "employeeNo": "E1007", "name": "김서연", "attended": true, "online": false, "me": false },
                        { "employeeNo": "E1011", "name": "-", "attended": false, "online": false, "me": false } ] }
    ```

    - `attended`: 면접일에 그 방에 들어온 적이 있는가(위의 참석 기록). `online`: 접속 중인가. 그 사람의 화면이 마지막으로 알린 때부터 `onlineSeconds` 초(`app.presence.online-seconds`. 기본 60) 안이면 `true` 다. `online` 이면 `attended` 다. `me`: 나인가. `name` 은 사내 사람 정보에서 찾는다(없으면 `"-"`). 그 밖의 사람 정보(부서 · 녹스아이디)는 주지 않는다.
    - 화면 표시: `online` → "접속 중", `attended` 이고 `online` 이 아님 → "참석(자리 비움)", 둘 다 아님 → "미접속". 경력에는 주 면접위원 값이 없다(DB 에 그런 칸이 없다. `main` 은 주지 않는다).
  - 기록: 내 일정 줄의 마지막 참석 일시(`LAST_ATND_DT`. 신입 `ITV_NEW_INTVR_SCHD`, 경력 `ITV_EXP_INTV_SCHD_INTVR`)를 지금으로 바꾼다. **면접일에만, 참석한 줄만** 바꾼다(줄을 만들지 않는다. 수정아이디 · 수정일은 바꾸지 않는다). 다른 날에는 아무것도 기록하지 않고 읽은 값만 돌려준다(모두 `online: false`).
    - 신입: 아직 참석이 아니면 이 호출이 참석도 남긴다(`enter` 와 같다). 그래서 화면은 `presence` 만 불러도 된다. `enter` 는 그대로 쓸 수 있다(앞 판의 화면).
    - 경력: 참석은 앞과 같이 방 열기(`POST /interviews/{EIV}/room`. 17장)가 남긴다. 화면은 방을 연 뒤에 `presence` 를 부른다(방을 열기 전에 부르면 `attended: false` · `online: false` 로 읽기만 한다).
  - **신입은 조마다 본다(시즌 × 면접 종류 × 조)**: 한 조가 지원자 여럿을 잇달아 보므로 지원자마다 기록하지 않는다. 같은 면접위원이 기술 A1 과 임원 A1 에 모두 들어 있으면 따로 기록한다.
  - 볼 수 있는 사람은 그 화면과 같다. 신입: 내가 들어가는 조가 아니면 404 `GROUP_NOT_FOUND`, 볼 수 없는 시즌이면 404 `SEASON_NOT_OPEN`. 경력: 없는 면접은 404 `INTERVIEW_NOT_FOUND`, 그 면접의 면접위원이 아니면 403(면접 방과 같다. 관리자도 면접위원이 아니면 안 된다).
  - 일정을 다시 받거나 조를 고쳐도 남는 사람의 값은 그대로 둔다. **면접 날짜가 바뀌면 참석과 함께 비운다**(참석 기록과 같은 규칙). 일정 다시 받기의 "달라졌는가" 비교에는 넣지 않는다.
  - 화면은 이 호출이 실패해도 알리지 않고 다음 차례에 다시 부른다.

### 12.2 경력: 내 면접

| 메서드 | 경로 | 하는 일 |
| --- | --- | --- |
| GET | `/me/experienced/interviews` | 내가 면접위원인 면접(시각 순) `{ items[] }` |
| GET | `/me/experienced/interviews/{id}?personaId=` | 면접 하나: 사전 리포트, 준비된 질문, 끝난 뒤에는 AI 리포트(`personaId`: 그 페르소나의 질문으로. 2026-12-15) |
| POST | `/me/experienced/interviews/{id}/presence` | 면접 방에 "지금 있다"고 알리고 그 면접 면접위원의 참석 · 접속 중을 받는다(2026-12-18 더함. 12.1 접속 중) → `{ onlineSeconds, interviewers[] }` |
| GET | `/me/experienced/interview-key?interviewType=&applicantId=` | 면접 종류 코드와 지원자 번호로 그 면접의 키를 찾는다 `{ interviewId }` (2026-12-18. 화면 주소 `/interviews/exp/{면접 종류 코드}/{지원자 번호}`(끝에 `/room` · `/review`)가 쓴다) |

- 없앴다(2026-12-16): `PUT /me/experienced/interviews/{id}/evaluation`(끝난 면접에 내 평가 적기)과 면접 하나의 `myEvaluation`, 오류 `EVAL_TOO_LONG` · `EVAL_NOT_DONE`. 면접위원의 면접 후 평가 입력을 없앴고 표 `experienced_interview_evaluation` 도 없앴다.

- `{id}` 는 경력 면접 키(11장의 `interviewId`, `EIV…`)다. 면접 방 · 질문(17장)이 같은 키를 쓴다.
- **면접 키 찾기(2026-12-18 사용자 결정)**: 경력 면접 화면의 주소는 면접 키 대신 **면접 종류 코드와 지원자 번호**로 만든다(글로벌인재채용이 두 값을 함께 써서, 주소를 따로 주고받지 않고 바로가기를 만든다). 면접 전 `/interviews/exp/{interviewType}/{applicantId}`, 면접 방은 끝에 `/room`, 면접 후는 끝에 `/review`. 화면은 이 API 로 면접 키를 찾은 뒤 위의 면접 하나를 읽는다. API 의 `{id}`(면접 하나 · 면접 방 · 질문)는 그대로 면접 키다.
  - `interviewType`: 채용 시스템이 준 면접 종류 코드 그대로(11장 일정 한 줄의 `interviewType`. 예 `TECH` · `HR`). `applicantId`: 지원자 번호. 둘 다 꼭 준다(없으면 400 `VALIDATION_FAILED`).
  - 지원자 한 명에게 같은 종류의 면접은 하나다. 겹쳐 들어온 일정은 하나만 짝이 맞고(`MATCHED`) 나머지는 `DUPLICATE` 로 남으므로(11.3), 짝이 맞은 일정을 먼저 고른다(없으면 남은 일정을 본다). 그래도 둘 이상이면 고르지 않고 409 `EXP_INTERVIEW_AMBIGUOUS`. 그래서 겹친(`DUPLICATE`) 일정은 이 주소로 열 수 없고, 내 면접 목록(화면)은 그 줄을 "겹친 일정"으로 보이며 열지 않는다.
  - 그런 일정이 없으면(아직 가져오지 않았다) 404 `EXP_INTERVIEW_NOT_READY`. 있지만 내가 면접위원이 아니면 404 `MY_INTERVIEW_NOT_FOUND`.
- 목록의 한 줄: 관리자 경력의 일정 한 줄(11.2) + `report`(끝난 면접의 리포트 작업 상태, 아니면 `null`).
- 면접 하나: 일정 한 줄 + `{ agent, brief, kindSummary, myPersona, defaultPersona, regen, defaultRenewed, personas[], personaId, personaStale, durationMinutes, followUp{ pick, max }, regenLocked, startableToday, questions[], questionNote, waitingFor, previousInterview, report, myMail, transcript }`(`waitingFor` · `previousInterview` 는 11.3).
  - `transcript`(2026-12-16 더함. 끝난 면접에만, 아니면 `null`): 대화 전체 `[Utterance]`(17장의 모양). 그 면접 방의 지금 쓰는 전사(보정 전사가 있으면 그것)를 `seq` 순으로 준다. 방이 없으면 빈 목록. 면접 후 화면이 보여 준다.
  - 없앴다(2026-12-16): `myMemo`(내 메모. 8장).
  - `startableToday`(2026-12-06 더함): 날짜 규칙으로 지금 면접을 시작할 수 있는가. 면접일에만 시작하는 규칙(17.5 의 `INTERVIEW_NOT_TODAY`, 백엔드 설정 `app.room.start-only-on-interview-day`)이 켜져 있으면 면접일이 오늘일 때만 `true`, 꺼져 있으면 늘 `true` 다. 화면은 이 값으로 "면접 시작" 단추를 켜고 끈다(날짜를 따로 계산하지 않는다). 방의 상태(이미 진행 중 · 끝남)는 보지 않는다.
  - `brief`: 그 지원자의 지금 쓰는 사전 리포트(11.2 와 같은 것).
  - `kindSummary`(2026-12-15 더함. 신입 12.1 과 같다): 그 면접의 면접 종류의 면접 종류별 요약(10.2 · 11.2 의 `interviews[].kindSummary` 와 같은 모양). 면접 종류(에이전트)를 찾지 못하면 `null`. 화면은 관리자의 지원자 상세와 같은 사전 리포트(최종학력 · 총경력, 학력 · 경력 요약, 면접 중 핵심 검증사항, 면접 종류별 요약. 2026-12-28 순서 바꿈)를 그린다.
  - `regen`: 늘 `null` 이다(2026-12-15. 앞에는 내가 다시 만든 기록이었다).
  - `defaultRenewed`: 늘 `false` 다(2026-12-15. 앞에는 내가 다시 만든 뒤에 기본 질문이 새로 만들어졌는가였다).
  - `myPersona`: `defaultPersona` 와 같다(2026-12-15. 앞에는 마지막으로 다시 만들 때 고른 페르소나였다).
  - **페르소나 칩(2026-12-15 더함)**: `personas[]` · `personaId` · `personaStale` 과 `personaId` 쿼리는 관리자 지원자 상세(11.2 "페르소나 질문")와 같다. `personaId` 를 주면 `questions[]` 가 그 페르소나의 질문이고(질문마다 `defaultQuestionId` 가 짝인 기본 질문), 그 페르소나의 질문이 없으면 빈 배열과 그 까닭(`questionNote`)이다. 화면은 칩으로 고르고, 고른 페르소나는 DB 에 두지 않는다(브라우저가 기억한다). 없는 페르소나면 404 `PERSONA_NOT_FOUND`, 사용하지 않는 페르소나면 400 `PERSONA_NOT_AVAILABLE`. `defaultPersona`: 기본 질문 묶음을 만들 때 쓴 페르소나(없으면 `null`. 2026-12-06). 2026-12-15 부터 기본 질문은 페르소나 없이 만들므로 새로 만든 기본 질문이면 `null` 이다(11.3 "페르소나 묶음").
  - `followUp.pick`: 그 에이전트의 꼬리 질문 추천 수. `followUp.max`: 질문 하나에 자동으로 추천하는 횟수(`app.experienced.follow-up-max`, 기본 2. 문서에 정해진 값이 없어 설정으로 뒀다).
  - `regenLocked`: 면접이 시작됐다(진행 중 · 완료). 2026-12-15 부터 화면은 쓰지 않는다.
  - `questions[]`: 12.1 의 질문 + `{ baseText, rewritten }`. Agent 가 만든 문장을 그대로 쓰므로 `baseText` 는 `text` 와 같고 `rewritten` 은 false 다. `checkPoint` · `firstScore` · `answerTypes` · `guide` 는 2026-12-15 부터 준다(11.2 와 같다). `defaultQuestionId` 는 기본 질문이면 `null`, 페르소나 질문이면 짝인 기본 질문의 id 다. 기본 질문의 `id` 는 글자(`EQI…`)이고 면접 방의 질문 id 와 같다(2026-12-06). 앞의 `persona` · `followPersonas[]` 칸은 2026-12-15 부터 오지 않는다. `regenerated` · `followRegenerated[]` 는 관리자가 고른 질문만 다시 만든 표시로 11.2 와 같이 온다.
  - `questionNote`: 질문이 없을 때의 까닭.
  - `report`: 끝난 면접에만. 11.2 의 `report`(작업 상태 + `model`, `content`). `myMail`: 끝난 면접에만. 내게 보내는 메일의 작업 상태(11.2 의 `mails[]` 한 줄에서 면접위원 칸을 뺀 것).
- **면접위원의 경력 질문 다시 만들기 · 처음 질문으로는 없앴다(2026-12-15. 신입 12.1 과 같다)**: `POST …/questions/regenerate` · `POST …/questions/reset` 경로가 없다(404). 질문은 관리자 화면(11장)에서만 다시 만든다. 앞에 면접위원이 다시 만든 질문(면접위원 묶음)은 2026-12-15 에 DB 에서 지웠다(그 질문에 한 물었음 표시도). 늘 기본 질문(또는 고른 페르소나의 질문)이 보인다.
- **면접 중 · 뒤의 기록(2026-12-06)**: 면접 방 · 받아 적은 말 · 꼬리 질문 추천 · 채택 · 물었음은 경력의 표가 원본이다(17장). 면접 방의 질문 목록은 모든 면접위원이 기본 질문 묶음이다(2026-12-15. 앞에는 내가 다시 만든 묶음이 있으면 그 질문이었다). 물었음 · 채택은 면접위원마다 따로다.

### 12.3 규칙과 오류

- 면접위원의 질문 다시 만들기는 신입 · 경력 모두 없앴다(2026-12-15). 아래 표의 `REGEN_LOCKED` · `REGEN_NO_AGENT` · `REGEN_FAILED` 와 (경력) `QUESTION_CHANGED` 는 더 나오지 않는다(지난 기록으로 둔다).

| 상태 | code | 언제 |
| --- | --- | --- |
| 400 | `INTERVIEW_TYPE_INVALID` | (신입) 그 유형에 없는 면접 종류이거나 그 조의 면접 종류가 아니다 |
| 400 | `PERSONA_NOT_AVAILABLE` | 쓰지 않는 페르소나다 |
| 404 | `PERSONA_NOT_FOUND` | (2026-12-15) 칩으로 고른 페르소나가 없다 |
| 404 | `SEASON_NOT_OPEN` | (신입) 지웠거나, 마감했고 신입 면접위원 권한도 끝난 채용 시즌이다 |
| 404 | `GROUP_NOT_FOUND` | 내가 들어가는 조가 아니다 |
| 404 | `GROUP_APPLICANT_NOT_FOUND` | 그 조의 지원자가 아니다 |
| 404 | `MY_INTERVIEW_NOT_FOUND` | 내가 면접위원인 면접이 아니다 |
| 404 | `EXP_INTERVIEW_NOT_READY` | 면접 키 찾기: 그 지원자 · 그 면접 종류의 면접 일정이 없다(아직 가져오지 않았다) |
| 409 | `EXP_INTERVIEW_AMBIGUOUS` | 면접 키 찾기: 그 지원자 · 그 면접 종류의 면접 일정을 하나로 정할 수 없다(짝이 맞은 일정이 둘 이상이거나, 짝이 맞은 일정 없이 둘 이상) |
| 409 | `QUESTION_CHANGED` | (신입) 물었음 표시를 하려는 질문이 지금 쓰는 기본 질문(또는 그 짝인 페르소나 질문)이 아니다. (경력. 2026-12-06 더함) 다시 만들려고 고른 질문이 지금 내게 보이는 질문이 아니다 |
| 409 | `REGEN_LOCKED` | (경력) 면접이 시작된 뒤에는 질문을 바꿀 수 없다 |
| 409 | `REGEN_NO_AGENT` | (경력) 면접 종류가 없거나 꺼져 있다 |
| 502 | `REGEN_FAILED` | (경력) Agent 가 질문을 만들지 못했다 |

## 13. 시스템 관리 > AI 모델, 보기 전용 (제안. 새 목업 v2 기준, 세 레포 합의 전)

역할마다 지금 쓰는 모델을 보여 주기만 한다. 모델은 Agent 의 설정(`config/providers.yaml`)으로 정해지고, 화면에서 바꾸는 기능은 없다. 백엔드는 저장하는 것 없이 Agent `/health` 의 `models` 를 옮긴다.

| 메서드 | 경로 | 응답 |
| --- | --- | --- |
| GET | `/admin/models` | 아래 모양. **ADMIN** |

```json
{ "checkedAt": "2026-11-28T14:00:00+09:00", "agentStatus": "OK",
  "items": [ { "role": "llm.fast", "kind": "LLM", "model": "fake-llm", "impl": "fake", "fake": true, "status": "OK" } ] }
```

- `agentStatus`: `ServiceStatus`. Agent 에 닿지 못하면 `DOWN` 이고 `items` 는 비어 있다. Agent 가 `models` 를 주지 않아도 `items` 는 비어 있다.
- `items[].role`: `llm.fast`(면접 중: 다듬기 · 화자 판정 · 꼬리 질문), `llm.quality`(면접 전후: 사전 리포트와 질문 · 리포트), `stt.live`(면접 중 받아 적기), `stt.post`(면접 뒤 전체 다시 받아 적기).
- `items[].kind`: `LLM` | `STT`. `role` 이 `stt.` 로 시작하면 `STT`.
- `items[].model`, `impl`: Agent 설정의 모델 이름과 구현 이름. `fake` 는 `impl` 이 `fake` 일 때 `true`(가짜 모델).
- `items[].status`: `ServiceStatus`. 2.13 과 같은 규칙이다(`LLM` 은 `llmStatus`, `STT` 는 `sttStatus`, 그 값이 없으면 Agent 의 상태).
- 모델의 주소, 키, 옵션은 주지 않는다.

Agent `/health` 응답에 더한 값(4장):

```json
{ "status": "UP", "llm": "fake", "stt": "fake",
  "models": [ { "role": "llm.fast", "impl": "fake", "model": "fake-llm" } ] }
```

---

## 14. 시스템 관리 > 시스템 상태의 저녁 자동 생성 (제안. 새 목업 v2 기준, 세 레포 합의 전)

신입의 질문 · 사전 리포트는 저녁에 만든다(2026-11-29). 그 일이 켜져 있는지, 얼마나 만들었고 얼마나 남았는지를 시스템 상태 화면에 보여 준다. 관리자만 쓴다.

| 메서드 | 경로 | 설명 |
| --- | --- | --- |
| GET | `/admin/night-batch` | 저녁 자동 생성의 상태 |

```json
{ "enabled": true, "start": "21:00", "end": "06:00", "parallel": 1, "inWindow": false,
  "pending": 30, "active": 0, "pausedAfterFailure": false, "nextStart": "2026-11-29T21:00+09:00",
  "window": { "from": "2026-11-28T21:00+09:00", "to": "2026-11-29T06:00+09:00", "succeeded": 120, "failed": 3, "running": 0,
              "lastSucceededAt": "2026-11-29T02:14:08+09:00" } }
```

- `enabled` · `start` · `end` · `parallel`: 설정값(`app.briefing.night.*`). 시각은 업무 시간대다. `parallel` 은 동시에 만드는 수(1 또는 2).
- `inWindow`: 지금이 그 시간대 안이고 켜져 있다.
- `pending`: 저녁 자동 생성이 만들 것의 수(신입의 지원자 × 면접 종류). 아직 만든 적이 없는 것, 지원자 정보가 바뀌어 다시 만들 것, 기본 질문은 있는데 사용 중인 페르소나의 묶음이 빠진 것을 센다. 면접일이 지난 것, 만들었다가 실패한 것은 빠진다. 면접일 당일 것은 든다(2026-12-16).
- `active`: 지금 만드는 중인 신입 질문 묶음의 수(페르소나 묶음도 센다. 다시 시도를 기다리는 것은 세지 않는다).
- `pausedAfterFailure`: 방금 끝난 작업이 실패여서 잠깐 쉬는 중이다(`failure-pause-minutes`).
- `window`: 가장 최근의 시간대. 지금이 시간대 안이면 이번 시간대(`to` 는 지금), 밖이면 방금 끝난 시간대다. `succeeded` · `failed` · `running` 은 그 시간대에 접수된 신입 기본 질문 묶음의 수다(`running` 에는 다시 시도를 기다리는 것도 든다). 저녁 자동 생성이 접수한 것만 따로 세지 않으므로 그 시간에 화면에서 누른 것도 들어간다. 경력의 것은 들지 않는다.
- `window.lastSucceededAt`(2026-11-30): 그 시간대에 접수되어 만들어진 신입 기본 질문 묶음 가운데 가장 늦게 만들어진 시각. 없으면 null.
- `nextStart`(2026-11-30): 다음 시간대가 시작하는 시각. 지금이 시간대 안이거나 꺼져 있으면 null.
- 관리자 > 신입 > 지원자 · 질문의 "면접 질문" 카드도 이 API 를 읽어 도는 시간, 지난밤(마지막으로 만든 때와 건수), 다음(시작 시각과 `pending`)을 보여 준다(2026-11-30). 경력 화면은 읽지 않는다.
- 예약해 둔 "모두 다시 만들기"는 10장의 `GET /new-grad/questions/regenerate-plan` 으로 읽는다.

---

## 15. Agent 가 먼저 만든 것 (제안. 새 목업 v2 기준, 세 레포 합의 전)

새 화면(목업 v2)에 맞춰 Agent가 먼저 만든 것이다. 세 레포가 합의하면 위의 해당 절(3.2, 4장, 5장)로 옮긴다. 모두 더하기만 했고 기존 경로와 필드는 그대로다.

### 15.1 `POST /internal/v1/follow-ups/test` (백엔드 → Agent, `X-Internal-Key`)

에이전트 관리 > 꼬리 질문 추천 탭의 "테스트"다. 관리자가 적은 샘플 답변과 저장하기 전의 지침으로 꼬리 질문을 만들어 돌려준다. 동기 호출이고 방 상태와 백엔드 저장에 아무것도 남기지 않는다. 인증과 오류 형식은 4장의 다른 경로와 같다.

```json
// 요청
{ "answer": "캡스톤에서는 제가 펌웨어를 맡았습니다. ...",
  "prompt": "답변에서 구체적이지 않은 부분을 찾아 사실과 본인의 역할을 확인하는 질문을 만든다.",
  "count": 2, "ban": "전 직장의 영업 비밀에 해당하는 내용은 묻지 않는다.",
  "track": "EXPERIENCED", "interviewTypeName": "기술면접" }
// 응답 200
{ "items": [ "꼬리 질문 문장", "꼬리 질문 문장" ] }
```

| 항목 | 타입 | 필수 | 설명 |
| --- | --- | --- | --- |
| `answer` | string(1~5000자, 공백만은 안 됨) | 예 | 샘플 답변 |
| `prompt` | string(2000자까지) | 아니오(없으면 빈 글) | "AI에게 주는 지침" |
| `count` | int(1~3) | 아니오(없으면 2) | "한 번에 추천할 꼬리 질문 수" |
| `ban` | string(2000자까지) | 아니오(없으면 빈 글) | "금지 질문 (면접 중)". 여기에 해당하는 질문은 만들지 않는다 |
| `track` | `NEW_GRAD` \| `EXPERIENCED` | 예 | 구분 |
| `interviewTypeName` | string(200자까지) | 아니오(없으면 빈 글) | 면접 종류의 이름. 글자 그대로 프롬프트에 들어간다 |

- 응답의 `items`는 꼬리 질문 문장의 배열이고 많아야 `count`개다. 금지 항목(블라인드)이 든 후보와 서로 겹치는 후보를 빼므로 `count`보다 적거나 빈 배열일 수 있다.
- 오류: 입력이 틀리면 400 `VALIDATION_FAILED`, 키가 틀리면 401 `UNAUTHORIZED`, 모델 호출이 실패하거나 출력이 형식에 맞지 않으면 502 `MODEL_FAILED`.
- 실시간 꼬리 질문과 같은 모델 역할(`llm.fast`)로 만든다. 페르소나는 요청에 없어 테스트 결과에는 반영하지 않는다.

### 15.2 꼬리 질문의 출처 `origin`

추천한 꼬리 질문마다 출처를 붙인다. 값은 화면의 `FOLLOW_UP_ORIGIN`과 같다: `PREPARED`(미리 만든 예상 꼬리 질문을 추천함) | `ANSWER`(지원자의 답변에서 만듦).

```json
// 3.2 서버 → 클라이언트
{ "type": "followup.suggested", "basedOnSeq": 13,
  "items": [ { "id": "f-13-1", "text": "...", "rationale": "...", "origin": "ANSWER" } ] }
// 5장 POST /internal/v1/rooms/{roomId}/follow-ups 요청
{ "basedOnSeq": 13, "items": [ { "clientId": "f-13-1", "text": "...", "rationale": "...", "origin": "ANSWER" } ] }
```

- Agent 는 `ANSWER` 와 `PREPARED` 를 보낸다(2026-12-24. 앞에는 `ANSWER` 만 보냈다). `PREPARED` 로 추천하는 길: 방 정보의 `questions[].followUps`(5장), 추천 항목의 `preparedQuestionId` 와 id `p-<예상 꼬리 질문 id>`(3.2 · 5장). 화면은 그 추천을 `preparedQuestionId` 로 내 목록의 예상 꼬리 질문과 잇는다(17.1). 백엔드 · Agent · 화면을 붙여 방 하나를 돌려 봤다(2026-12-24. 모델은 실제, 받아 적기는 가짜 대본).
- 화면의 가짜 소켓도 Agent 와 같은 이름 `preparedQuestionId` 를 싣는다.

### 15.3 방 정보의 `followUp` (Agent → 백엔드 `GET /internal/v1/rooms/{roomId}/context` 응답)

관리자가 에이전트 관리 > 꼬리 질문 추천 탭에서 저장한 값을 방 정보에 싣는다. Agent는 이 값을 면접 중의 실시간 꼬리 질문에 쓴다. 7.1의 "테스트"와 같은 지침 문장으로 프롬프트에 들어가므로 테스트 결과와 면접 중 결과가 같은 지침을 따른다.

```json
// GET context 응답에 더하는 항목
{ "roomId": 9001, "...": "...",
  "followUp": { "prompt": "답변에서 구체적이지 않은 부분을 찾아 사실과 본인의 역할을 확인하는 질문을 만든다.",
                "count": 2, "ban": "전 직장의 영업 비밀에 해당하는 내용은 묻지 않는다." } }
```

| 항목 | 타입 | 필수 | 설명 |
| --- | --- | --- | --- |
| `followUp` | object \| null | 아니오 | 없거나 `null`이면 Agent는 관리자 설정 없이 지금까지와 같이 만든다(한 번에 3개까지) |
| `followUp.prompt` | string | 아니오(없으면 빈 글) | "AI에게 주는 지침" |
| `followUp.count` | int | 아니오(없으면 3개까지) | "한 번에 추천할 꼬리 질문 수". 한 번의 `followup.suggested`에 싣는 수의 상한이다(답을 듣고 만드는 `ANSWER` 추천의 상한. 미리 만든 `PREPARED` 묶음에는 걸지 않는다. 2026-12-24). Agent는 1~3 밖의 값을 오류로 보지 않고 1~3 안으로 맞춘다 |
| `followUp.ban` | string | 아니오(없으면 빈 글) | "금지 질문 (면접 중)". 여기에 해당하는 질문은 만들지 않는다 |

- 답변이 끝났을 때의 자동 추천과 `followup.request`("꼬리 질문 지금 만들기") 모두 이 값을 따른다.
- Agent는 방 정보를 다시 읽을 때(`question.added`, 모르는 질문 id의 `question.asked`, 방 상태 확인) 이 값도 새로 읽는다.
- 금지 항목(블라인드)이 든 후보, 이미 한 질문·이미 추천한 것과 겹치는 후보를 빼므로 `count`보다 적게 나갈 수 있다.
- 질문 스타일(페르소나)은 이 항목이 아니라 방 정보의 `persona`(5장)로 오고, 있으면 늘 따른다(켜고 끄는 스위치는 2026-12-15 에 없앴다). "질문 하나에 자동으로 추천하는 횟수"는 이 항목에 없고 Agent 도 쓰지 않는다.

### 15.4 `GET /health` 의 `models` (백엔드 → Agent, 인증 없음)

관리 화면의 "AI 모델"(보기 전용)이 읽는 값이다. 역할마다 지금 쓰는 모델을 준다. 기존 `status`·`llm`·`stt`는 그대로다.

```json
{ "status": "UP", "llm": "fake", "stt": "fake",
  "models": [ { "role": "llm.fast", "impl": "fake", "model": "fake-llm" },
              { "role": "llm.quality", "impl": "fake", "model": "fake-llm" },
              { "role": "stt.live", "impl": "fake", "model": "fake-whisper" },
              { "role": "stt.post", "impl": "fake", "model": "fake-whisper" } ] }
```

- `role`: `llm.fast`(면접 중: 다듬기 · 화자 판정 · 꼬리 질문), `llm.quality`(면접 전후: 사전 리포트와 질문 · 리포트), `stt.live`(면접 중 받아 적기), `stt.post`(면접 뒤 전체 다시 받아 적기). 항상 이 순서로 네 개다.
- `impl`: 설정(`config/providers.yaml`)의 구현 이름. `fake`면 가짜 모델이다.
- `model`: 설정의 모델 이름. 비어 있으면 `impl`과 같은 값.
- 모델의 주소, 키, 옵션은 넣지 않는다.

## 16. 시스템 관리 > 코드 관리 (2026-12-15 없앰)

2026-12-15 합의로 코드 관리 메뉴와 그 표(`common_code_group` · `common_code`)를 없앴다. 이 장의 경로(`GET /codes`, `GET /code-groups/{groupCode}/codes`, `/admin/code-groups` 아래 다섯)와 오류 코드(`CODE_*`)는 더 없다.

- 코드 값은 그대로다. 화면에 보이는 이름 · 순서 · 상태 배지 색은 화면이 적어 둔 표로 보인다(모르는 값은 코드 글자 그대로).
- 프로그램이 값 목록으로 쓰던 것은 백엔드에 고정했다: 지원자 유형(1장 `ApplicantType`. 구분 포함), 페르소나 배지 색(2.12 `tone`. `GET /admin/personas/badge-colors` 는 그대로 있다). 질문 은행 분야는 질문 은행과 함께 없앴다(9.5). 값을 바꾸려면 프로그램을 고친다.

## 17. 경력 면접 방 (2026-12-06. 새 DB 구상 `experienced-db.md` 의 면접 중 · 뒤의 표, 세 레포 합의 전)

옛 면접 방(2.7)을 경력의 표로 다시 만든 것이다. 경로는 2.7 과 같고 id 가 글자다. 신입은 실시간 기능을 쓰지 않아 면접 방이 없다. 주인 패키지는 backend `experienced`.

| id | 머리글자 | 무엇 |
| --- | --- | --- |
| 면접 | `EIV` | 경력 면접 일정 한 줄(11장의 `interviewId`) |
| 방 | `ERM` | 면접 방(면접마다 하나) |
| 질문 | `EQI` | 기본 질문 묶음의 질문(2026-12-15 부터. 앞에는 내가 다시 만든 묶음의 질문도) |
| 꼬리 질문 추천 | `EFR` | Agent 가 추천한 꼬리 질문. 채택하면 질문 목록에 이 id 로 나온다 |
| 받아 적은 말 | `EUT` | 확정 전사(응답에는 `seq` 로 나온다) |

### 17.1 경로

권한: 그 면접의 면접위원(일정의 면접위원 녹스아이디)만. 관리자도 면접위원이 아니면 `403 FORBIDDEN` 이다.

| 메서드 | 경로 | 설명 |
| --- | --- | --- |
| POST | `/interviews/{EIV}/room` | 방 만들기(이미 있으면 그 방) → Room. 면접일에 끝나지 않은 방이면 부른 면접위원의 참석을 기록한다(2026-12-17. 12.1 참석 기록) |
| GET | `/rooms/{ERM}` | Room |
| POST | `/rooms/{ERM}/start` | `CREATED → LIVE`(면접일에만. 9.2) → Room |
| POST | `/rooms/{ERM}/end` | `LIVE → ENDED` → Room. AI 리포트 작업을 넣는다(17.4) |
| POST | `/rooms/{ERM}/ticket` | `{ "audio": true }` → Ticket. 실시간 기능을 쓰지 않는 면접 종류면 `409 LIVE_DISABLED`, 끝난 방이면 `409 ROOM_ALREADY_ENDED` |
| GET | `/rooms/{ERM}/utterances?afterSeq=` | `{ items[Utterance] }` 지금 쓰는 전사(보정 전사가 있으면 그것) |
| GET | `/rooms/{ERM}/follow-ups` | `{ items[FollowUp] }` |
| POST | `/follow-ups/{EFR}/use` | `{ "method": "CLICK" \| "SPOKEN" }`(선택. 기본 `CLICK`) → Question. 나만 채택한다 |
| GET | `/interviews/{EIV}/questions?personaId=` | `{ items[Question] }` 내게 보이는 질문. `personaId`(2026-12-15): 글만 그 페르소나의 것으로(id 는 기본 질문 그대로) |
| PATCH | `/questions/{EQI 또는 EFR}` | `{ "interviewId": "EIV…", "asked": true \| false, "askedAtSeq"?: 12 }` → Question. 내 물었음만 바꾼다. `interviewId` 는 꼭 |

```json
// Room
{ "id": "ERM2026120600000001", "interviewId": "EIV2026120600000001", "status": "LIVE",
  "createdAt": "...", "startedAt": "...", "startedBy": "가상이름", "endedAt": null, "endedBy": null, "lastSeq": 12, "refined": false }
// Ticket
{ "ticket": "<JWT, 5분>", "agentWsUrl": "ws://localhost:8000/ws/v1/rooms/ERM2026120600000001", "expiresIn": 300 }
// Utterance
{ "seq": 12, "speaker": "CANDIDATE", "speakerMethod": "LLM", "rawText": "...", "refinedText": "...",
  "startMs": 184200, "endMs": 191800, "matchedQuestionId": "EQI2026120600000001", "source": "LIVE" }
// FollowUp
{ "id": "EFR2026120600000003", "clientId": "f-13-1", "basedOnSeq": 13, "text": "...", "rationale": "...",
  "origin": "ANSWER", "preparedQuestionId": null, "used": false, "usedMethod": null, "questionId": null, "createdAt": "..." }
// Question
{ "id": "EQI2026120600000001", "interviewId": "EIV2026120600000001", "source": "QUESTION_TYPE", "category": "프로젝트",
  "intent": "", "text": "...", "orderNo": 1, "fallback": false, "expected": false, "hidden": false,
  "parentQuestionId": null, "asked": true, "askedAtSeq": 12 }
```

- 입장권 JWT(HS256, 비밀키 `ROOM_TICKET_SECRET` 은 백엔드와 Agent 가 공유) 클레임: `sub`(녹스아이디. 2026-12-06 사용자 id 에서 사번으로, 2026-12-18 녹스아이디로 바꿈. Agent 는 글자로 받기만 한다), `name`, `roomId`(글자 `ERM…`), `audio`(boolean), `exp`. 발급 시각(`iat`)은 넣지 않는다: 두 서버의 시계가 조금만 달라도 거절된다(2026-12-24).
- Utterance 의 `source`: `LIVE`(면접 중 실시간으로 받아 적은 말) · `POST`(면접 뒤 보정 전사. 5.3 의 콜백이 오면 방의 `refined` 가 `true` 가 되고, 그 뒤로 받아 적은 말 목록은 `POST` 만 준다).
- `startedBy` · `endedBy`: 방을 시작한 · 끝낸 사람의 이름(9.1). DB 에는 녹스아이디로 저장하고 응답에서 이름으로 바꾼다. 시작 · 끝나기 전, 그 녹스아이디의 사용자를 찾을 수 없을 때, 시간이 지나 서버가 끝냈을 때는 `null`. `refined`: 보정 전사가 들어왔는가.
- FollowUp 의 `origin`: `ANSWER`(답을 듣고 Agent 가 추천) · `PREPARED`(준비된 질문의 예상 꼬리 질문을 Agent 가 골라 추천. 15.2). `used` · `questionId` 는 **나의** 채택이다: 채택했으면 `true` 와, 질문 목록에 나오는 id(`PREPARED` 는 그 예상 꼬리 질문의 `EQI`, `ANSWER` 는 추천 자체의 `EFR`). `usedMethod`(2026-12-24 더함)는 내가 채택한 방법 `CLICK` | `SPOKEN`(9.7), 채택하지 않았으면 `null` 이다. 방에 다시 들어온 화면이 "말로 물어 자동으로 채택됨"을 다시 보여 준다.
- FollowUp 의 `preparedQuestionId`(2026-12-24 더함): `PREPARED` 추천이 가리키는 예상 꼬리 질문의 id(`EQI…`). 채택하기 전에도 온다. `ANSWER` 면 `null` 이다. 화면은 추천과 내 목록의 예상 꼬리 질문을 글이 아니라 이 id 로 맞춘다(질문 스타일을 고르면 글이 다르다): 아직 숨겨 둔 것이면 그 질문의 부모 아래에 내가 고른 질문 스타일의 글로 추천을 그리고, 채택해 보이게 됐으면 추천을 한 번 더 그리지 않는다.
- Question 의 `source`: `QUESTION_TYPE`(준비된 질문) · `FOLLOW_UP`(예상 꼬리 질문, 또는 채택한 `ANSWER` 추천). `parentQuestionId`: 예상 꼬리 질문은 부모 질문 id, 채택한 `ANSWER` 추천은 `null` 이다(화면은 그 추천의 `basedOnSeq` 바로 전에 물은 질문 아래에 붙인다. 손으로 표시한 물었음과 꼬리의 꼬리까지 따르려고 부모를 굳혀 주지 않는다. 2026-12-06 에 앞의 "둘 다 부모 질문 id"를 바로잡음). `expected`: 준비된 예상 꼬리 질문인가. `hidden`: 화면에 보이지 않는 것(아래).

### 17.2 메인 면접위원

- 마이크 입장권(`audio: true`)을 받은 면접위원이 그 방의 메인 면접위원이 된다. 이미 메인이 있으면 방이 `LIVE` 가 아닐 때만 바뀐다(진행 중에 다른 사람이 마이크 입장권을 받아도 메인은 그대로다).
- Agent 가 읽는 방 정보(5장 context)의 `questions` 는 메인 면접위원에게 보이는 질문이다. Agent 가 알려 주는 물었음(17.3)도 메인 면접위원의 것으로 남는다.

### 17.3 면접위원마다 따로인 것

- **질문 목록**: 그 지원자 × 면접 종류의 기본 질문 묶음(2026-12-15 부터 모든 면접위원이 같다. 앞에는 내가 다시 만든 묶음이 있으면 그 질문). 질문 id 는 12.2 의 기본 질문 `questions[].id` 와 같다.
- **페르소나(2026-12-15 더함)**: `personaId` 를 주면 준비된 질문 · 예상 꼬리 질문의 `text` 만 그 페르소나의 말투로 바꾼 글이다. id · 순서 · 물었음 · 채택은 기본 질문 그대로라 Agent 의 질문 맞추기(메인 면접위원의 목록은 기본 글)와 다른 면접위원의 표시가 섞이지 않는다. 그 페르소나의 질문이 없거나(만드는 중 · 실패 · 쓰지 않는 페르소나) 없는 페르소나면 오류 없이 기본 글이다(면접 중에 막히지 않게). 채택한 `ANSWER` 추천은 바꾸지 않는다.
- **예상 꼬리 질문**: 실시간 기능을 쓰는 면접에서는 처음에 숨겨 둔다(`hidden: true`). Agent 가 그것을 `PREPARED` 추천으로 보내고 내가 채택하면 내 목록에서 보인다. 실시간 기능을 쓰지 않으면 처음부터 보인다. 숨겨 둔 것은 방 정보의 `questions[].followUps` 로 Agent 에 간다(5장. 2026-12-24 명세에 더함).
- **채택**: `POST /follow-ups/{EFR}/use` 는 나의 채택만 남긴다(같은 추천을 다시 채택하면 그대로). `ANSWER` 추천을 채택하면 내 질문 목록 끝에 `EFR` id 의 질문으로 나온다.
- **물었음**: `PATCH /questions/{id}` 는 `interviewId`(그 질문이 나오는 면접의 키 `EIV…`)를 꼭 보낸다(2026-12-06. 같은 질문이 여러 면접에 나올 수 있어서다). 없으면 400 `VALIDATION`, 내가 면접위원인 면접이 아니면 404 `MY_INTERVIEW_NOT_FOUND`, 그 면접의 내 질문 목록에 없는 id 면 404 `QUESTION_NOT_FOUND`. `asked` 는 나의 표시만 바꾼다. `false` 면 표시를 지운다. `askedAtSeq` 가 없으면 지금까지의 마지막 `seq` 로 남긴다. Agent 의 `matchedQuestionId`(확정 전사)와 `QUESTION_ASKED` 이벤트는 메인 면접위원의 물었음으로 남는다(이미 있으면 그대로). 그래서 WS `question.asked` 는 마이크 단말(마이크 입장권을 받은 메인 면접위원)만 보내고, Agent 도 마이크 단말이 보낸 것만 받는다(2026-12-06). 듣기만 하는 면접위원의 표시는 그 사람의 PATCH 로 그 사람 것만 남는다.

### 17.4 면접 뒤의 AI 리포트와 메일

- 방을 끝내면 그 면접의 AI 리포트 줄을 `PENDING` 으로 넣는다. 에이전트가 없거나(`NO_AGENT`) 꺼져 있거나(`AGENT_OFF`) 실시간 기능을 껐으면(`LIVE_OFF`) `SKIPPED` 다.
- 백엔드가 줄을 가져가(`RUNNING`), 다시 받아 적은 전사가 아직 없으면 시도할 때마다 Agent `finalize`(4.4)를 부르고(이미 마무리한 방이면 다시 처리하지 않는다. 정리까지 끝난 방이면 보정 전사가 오지 않는다는 알림 `POST_STT_FAILED` 만 다시 보낸다), 지금 쓰는 전사로 Agent `/reports`(4.3, `detail: DETAILED`, 보정 전사가 있으면 `basis: REFINED` 아니면 `LIVE`)를 부른다. 실패하면 `RETRY` 로 두고 정해 둔 횟수까지 다시 한다(`app.experienced.report.*`: 기본 3번, 300초 뒤, `RUNNING` 인 채 30분이 지나면 멈춘 것으로 본다. 이 서버가 아직 Agent 의 답을 기다리는 줄은 빼고).
- 보정 전사(5장 refined-transcript)가 들어오면 끝난 방의 리포트 줄을 다시 `PENDING` 으로 두고 `REFINED` 로 다시 만든다. 앞에 받은 것과 같은 글이면 다시 만들지 않는다(리포트가 실패로 끝나 있을 때만 만든다. 5장).
- `REFINED` 리포트가 만들어지면 면접위원마다 메일 줄을 넣고 보낸다(`app.mail` 이 켜져 있을 때. 꺼져 있으면 11.2 의 `MAIL_OFF`). 다시 시도는 `app.mail.max-attempts` · `retry-delay-seconds`.
- 보정 전사가 오지 않을 때(2026-12-24): Agent 가 `POST_STT_FAILED` 의 `data.willRetry: false` 로 알리면(5장) 면접위원마다 메일 줄을 넣는다(메일 줄이 이미 있으면 그대로 둔다). 메일은 그 면접의 리포트가 `SUCCEEDED` 일 때만 나간다: 리포트를 만드는 중이면 끝날 때까지 기다린다. 이 메일의 본문에는 면접 중에 받아 적은 대화 내용으로 만들었다고 적는다(보정 전사로 만든 리포트의 메일과 문구가 다르다). 그 알림이 백엔드에 닿지 못하면(Agent 가 죽었거나 백엔드가 오래 멈췄다) 메일은 나가지 않는다.
- 리포트 · 메일의 상태는 11.2(관리자 경력 > 면접 평가)와 12.2(내 면접)에서 본다. AI 리포트는 합격 · 불합격을 정하지 않는다.

### 17.5 오류

| 상태 | code | 언제 |
| --- | --- | --- |
| 400 | `VALIDATION_FAILED` | 채택 방법이 `CLICK` · `SPOKEN` 이 아니다 |
| 400 | `VALIDATION` | 물었음 표시(`PATCH /questions/{id}`)에 `interviewId` 가 없다 |
| 403 | `FORBIDDEN` | 그 면접의 면접위원이 아니다 |
| 404 | `INTERVIEW_NOT_FOUND` · `ROOM_NOT_FOUND` · `QUESTION_NOT_FOUND` · `FOLLOW_UP_NOT_FOUND` | 대상이 없다 |
| 404 | `MY_INTERVIEW_NOT_FOUND` | 물었음 표시에서 내가 면접위원인 면접이 아니다(없는 면접 포함) |
| 409 | `INTERVIEW_NOT_TODAY` | 면접일이 아닌 날 시작하려 했다(백엔드 설정 `app.room.start-only-on-interview-day`) |
| 409 | `ROOM_ALREADY_LIVE` · `ROOM_NOT_LIVE` · `ROOM_ALREADY_ENDED` | 방의 상태가 맞지 않는다 |
| 409 | `LIVE_DISABLED` | 실시간 기능을 쓰지 않는 면접 종류에 입장권을 달라고 했다 |

## 18. 신입 · 경력 사전 리포트 · 질문: 새 Agent (2026-12-24)

다른 팀이 만든 새 Agent 를 신입 사전 리포트 · 질문부터 옮긴다. **새 Agent 의 약속을 그대로 따르고, 다른 점은 백엔드가 맞춘다.** 18.3 의 조회는 백엔드에, 18.2 의 경로는 Agent 에 있다(2026-12-24). 백엔드는 신입의 사전 리포트(`/new_grad/pre_report`), 처음부터 만드는 질문(`/new_grad/pre_questions`. 함께 온 페르소나별 판도 저장한다), 고른 질문 · 예상 꼬리질문만 다시 만들기(`/new_grad/regenerate_question` · `/new_grad/regenerate_follow_up`), 판이 오지 않은 페르소나의 질문(`/new_grad/persona_questions`)을 모두 18.2 로 만든다(2026-12-24). 경력도 면접 전 다섯 작업을 18.5 로 만든다(2026-12-24). 옛 경로 4.1 ~ 4.1.2 는 지웠다(2026-12-24).

지금까지와 다른 점:

- **자료를 주는 방향이 반대다.** 백엔드는 지원자 pk 와 유형만 보내고(18.2), Agent 가 필요한 자료를 백엔드에 다시 묻는다(18.3). 백엔드는 Agent 의 답을 기다리는 동안 이 조회에 답한다.
- **글자 모양**: 이 장의 본문 칸 이름은 snake_case, 조회의 쿼리 이름은 camelCase 다. 다른 장은 그대로다.
- **인증 헤더**: 두 방향 모두 `X-API-Key` 다. 값은 지금의 서버 사이 키와 같다. 백엔드는 `/internal/v1/**` 에서 `X-Internal-Key` 나 `X-API-Key` 가운데 하나가 맞으면 받는다. Agent 도 두 이름 가운데 하나가 맞으면 받고, 키가 비어 있어도 검사를 건너뛰지 않는다.
- **질문 유형은 이름이 아니라 코드로 잇는다.** `question_type_code` 는 에이전트 관리의 질문 유형 ID(`QTP…`)다.
- **블라인드는 Agent 가 지원자 자료를 받을 때 한 번 한다(2026-12-29).** Agent 는 지원자 조회의 답에서 금지 칸을 지우고 프로필 · 첨부 글의 금지 항목이 든 문장을 가린 뒤 쓴다. 모델 호출부는 프롬프트를 채워 부르기만 한다(사용자 결정): 지원자 pk 빼기, 결과에서 금지 항목이 든 항목 빼기, 지시문 뒤에 규칙 붙이기는 하지 않는다. 그래서 **지원자 pk(접수번호가 들어 있다)는 AI 지시문에 들어가고**(그대로 두기로 했다. 2026-12-29 사용자 결정), 결과는 AI 가 쓴 그대로 온다. 금지 항목 때문에 질문이 빠져 `SHORT` 가 되거나 다시 만들기가 `GENERATION_FAILED` 가 되는 일은 없다. 약속의 모양에는 드러나지 않는다.

### 18.1 값

| 값 | 뜻 |
| --- | --- |
| `applicant_id` | 신입은 `채용 시즌 ID` + `:` + `접수번호`(예: `NGR2026120500000001:NG-2026-0001`). 백엔드는 첫 `:` 에서 나눈다. Agent 는 이 값을 조회 경로에 그대로 넣으므로, 접수번호에 `/` · `?` · `#` · `%` 가 있는 지원자는 보내지 않고 실패로 남긴다 |
| `detail_type` · `detailType` | 신입 유형. Agent 쪽 코드는 `OPEN_RECRUIT`(공채) · `INTERN`(인턴) · `SCHOLARSHIP`(장학생). 우리 코드 `OPEN` 만 다르다. **백엔드가 보낼 때 `OPEN` → `OPEN_RECRUIT`, 조회를 받을 때 `OPEN_RECRUIT` → `OPEN` 으로 바꾼다.** DB · 화면 · 2장 ~ 17장의 값은 그대로 `OPEN` 이다 |
| `interview_type` · `interviewType` | `PERSONALITY` · `JOB`(1장의 `InterviewType` 과 같다). 관리자가 더한 면접 종류(`KIND_…`)는 지금처럼 만들지 않는다 |
| `applicantType` | 신입은 늘 `NEW_GRAD`. Agent 가 경로(`/new_grad`)로 정해 조회에 붙인다 |
| `question_type_code` · `code` | 에이전트 관리의 질문 유형 ID |
| `persona_id` | 면접 페르소나 ID(`PSN…`) |
| `job_id` | 백엔드가 정하는 값이고 Agent 는 뜻을 보지 않고 JD 조회에 그대로 돌려보낸다. **신입은 `applicant_id` 와 같은 값이다**(신입 JD 는 지원자의 지원부문 · 지원직군으로 찾는다) |
| `generation_key` | Agent 가 응답마다 붙이는 `{ applicant_type, detail_type, interview_type }`. 요청 값을 되돌려 준 것이다 |

### 18.2 백엔드 → Agent (접두사 없음, `X-API-Key`)

모두 동기 호출이고 Agent 는 결과를 저장하지 않는다. 백엔드가 받아서 저장하고 질문 · 꼬리질문의 pk 를 붙인다.

| 메서드 | 경로 | 하는 일 |
| --- | --- | --- |
| POST | `/new_grad/pre_report` | 사전 리포트. 그 유형에 있는 면접 종류마다 핵심 이력과 검증해야 할 내용 |
| POST | `/new_grad/pre_questions` | 면접 종류 하나의 기본 질문과 페르소나별 판 |
| POST | `/new_grad/regenerate_question` | 질문 한 건만 다시 만들기(선정 근거 · 꼬리질문 · 평가 가이드 · 페르소나별 판 포함) |
| POST | `/new_grad/regenerate_follow_up` | 꼬리질문 한 건만 다시 만들기(페르소나별 판 포함) |
| POST | `/new_grad/persona_questions` | 기본 질문은 두고 페르소나별 판만 다시 만들기 |

**사전 리포트** `POST /new_grad/pre_report`

```json
{ "applicant_id": "NGR2026120500000001:NG-2026-0001", "detail_type": "OPEN_RECRUIT" }
```

```json
{
  "applicant_id": "NGR2026120500000001:NG-2026-0001",
  "reports": [
    {
      "interview_type": "PERSONALITY",
      "generation_key": { "applicant_type": "NEW_GRAD", "detail_type": "OPEN_RECRUIT", "interview_type": "PERSONALITY" },
      "used_jd": false,
      "key_careers": [
        { "title": "캡스톤 프로젝트 팀장", "summary": "…",
          "evidence": [ { "source": "대내외활동 > 캡스톤", "quote": "…" } ] }
      ],
      "verification_items": [
        { "question_type_code": "QTP2026120500000041", "issue": "…", "reason": "…", "priority": 1,
          "evidence": [ { "source": "에세이 > 1번", "quote": "…" } ] }
      ]
    }
  ]
}
```

- 면접 종류는 보내지 않는다. Agent 가 `PERSONALITY`, `JOB` 순서로 질문 유형 조회(18.3)를 불러, 유형이 하나라도 오는 종류만 만든다. 둘 다 비면 422 `NO_INTERVIEW_TYPE`.
- `used_jd` 는 `JOB` 이면 `true` 다. 맞는 JD 가 없어 직무 이름만 받은 때에도 `true` 이므로, 실제로 JD 를 썼는지는 백엔드가 자기 기록으로 안다.
- `verification_items` 는 우선순위가 높은(숫자가 작은) 것부터다. `question_type_code` 는 맞는 유형이 없으면 `null`, `priority` 는 그 유형의 순위다.
- 공통 요약(4.1 의 `summary`)과 질문 유형별 요약(`kindSummary`)은 없다.
- 백엔드는 지원자마다 한 번 부르고 받은 `reports` 를 면접 종류별 리포트에 나눠 저장한다(화면에는 10.2 의 `kindSummary.keyCareers` · `verificationItems`). 면접 종류 하나만 다시 만들 때도 이 경로를 부르고 그 면접 종류의 것만 쓴다. 응답에 없는 면접 종류는 빈 리포트로 저장하고, `reports` 가 비었으면 실패로 본다. 실패하면 백엔드가 정한 횟수만큼 다시 부른다.

**질문** `POST /new_grad/pre_questions`

```json
{ "applicant_id": "NGR2026120500000001:NG-2026-0001", "detail_type": "OPEN_RECRUIT", "interview_type": "JOB" }
```

```json
{
  "applicant_id": "NGR2026120500000001:NG-2026-0001",
  "interview_type": "JOB",
  "generation_key": { "applicant_type": "NEW_GRAD", "detail_type": "OPEN_RECRUIT", "interview_type": "JOB" },
  "status": "OK",
  "used_jd": true,
  "questions": [
    {
      "order": 1,
      "question_type_code": "QTP2026120500000041",
      "question": "…",
      "rationale": "…",
      "priority": 1,
      "follow_ups": ["…", "…"],
      "evaluation_guide": "…",
      "persona_versions": [
        { "persona_id": "PSN2026120100000001", "persona_name": "차분한 면접위원", "question": "…", "follow_ups": ["…", "…"] }
      ]
    }
  ],
  "persona_statuses": [
    { "persona_id": "PSN2026120100000001", "persona_name": "차분한 면접위원", "status": "OK", "error": null }
  ],
  "shortages": [
    { "question_type_code": "QTP2026120500000042", "question_type_name": "프로젝트 경험 검증형", "made": 3, "target": 5, "reason": "지원자 자료에 프로젝트 경험이 한 건뿐입니다." }
  ]
}
```

- **신입은 질문 유형마다 생성 설정의 질문 수(`max_questions`)만큼 만든다**(2026-12-28. 우리가 바꾼 것이다. 앞에는 전체에서 그 수만큼, 우선순위가 높은 유형부터 채웠다). 유형이 3개이고 설정이 5면 15개까지다. 한 유형에서 더 많이 나오면 그 수에서 자르고, 유형을 알 수 없는 질문은 버린다. 질문 유형이 하나도 없으면 앞의 방식(전체에서 그 수만큼)으로 만든다.
- `status`: `OK` 는 모든 유형이 그 수를 채운 것, `SHORT` 는 모자란 유형이 있는 것이다. 하나도 못 만들면 502 `EMPTY_RESULT`.
- `shortages`(2026-12-28 더함): 모자란 유형마다 하나, 우선순위 순이다. `made` 는 만든 수, `target` 은 목표 수, `reason` 은 AI 가 적은 못 만든 이유 한 문장이다(AI 가 적지 않았으면 "이유가 적혀 있지 않습니다."). 다 채웠으면 빈 목록이다. 경력 응답(18.5)에는 없다.
- 질문은 우선순위가 높은 유형부터 적는다. `order` 와 `priority` 는 같은 값이고 1부터다.
- `rationale` 은 질문 선정 근거다. `follow_ups` 의 수는 생성 설정의 꼬리질문 수 이하다.
- `persona_versions` 는 만들기에 성공한 페르소나마다 하나씩, 페르소나 목록(18.3)의 순서다. 그 안의 `follow_ups` 는 기본 꼬리질문과 수와 순서가 같다(n번째끼리 짝).
- 페르소나 하나가 실패해도 기본 질문과 다른 페르소나의 판은 온다. `persona_statuses` 에서 `FAILED` 인 것을 보고 `persona_questions` 로 다시 만든다. 쓰는 페르소나가 없으면 둘 다 빈 목록이다.
- 신입에는 첫 질문 지수, 답변 유형, 대체 질문 표시가 없다.

**다시 만들기 · 페르소나별 판** 세 경로는 그 면접 종류의 지금 기본 질문 전체를 `questions` 로 싣는다(페르소나별 판은 싣지 않는다).

| 칸 | 타입 | 필수 | 설명 |
| --- | --- | --- | --- |
| `applicant_id` · `detail_type` · `interview_type` | string | 필수 | 위와 같다 |
| `questions[].question_id` | string | 필수 | 질문 pk. 응답에 그대로 돌아온다 |
| `questions[].order` | int | 필수 | 질문 순서 |
| `questions[].question_type_code` | string \| null | 선택 | 다시 만든 질문이 이 유형을 이어받는다 |
| `questions[].question` | string | 필수 | 질문 글 |
| `questions[].follow_ups[]` | `{ follow_up_id?, text }` | 선택 | 꼬리질문(순서대로). `follow_up_id` 를 실으면 꼬리질문 다시 만들기 응답에 돌아온다 |
| `target_question_id` | string | 두 다시 만들기에 필수 | 다시 만들 질문(또는 다시 만들 꼬리질문이 달린 질문)의 pk. `questions` 안에 있어야 한다 |
| `target_follow_up_order` | int | 꼬리질문 다시 만들기에 필수 | 그 질문의 `follow_ups` 안에서 1부터 센 순서 |

| 경로 | 응답 |
| --- | --- |
| `/new_grad/regenerate_question` | `{ applicant_id, interview_type, generation_key, target_question_id, used_jd, question, persona_statuses }`. `question` 은 위 `questions[]` 의 한 건과 같은 모양이고 `order` · `priority` · `question_type_code` 는 대상 질문의 값 그대로다 |
| `/new_grad/regenerate_follow_up` | `{ applicant_id, interview_type, generation_key, target_question_id, target_follow_up_order, follow_up_id, text, persona_versions[{ persona_id, persona_name, text }], persona_statuses }`. `follow_up_id` 는 요청에 없었으면 `null` |
| `/new_grad/persona_questions` | `{ applicant_id, interview_type, generation_key, questions[{ question_id, order, persona_versions }], persona_statuses }`. `questions` 는 요청의 순서 그대로다 |

- 대상이 `questions` 안에 없으면 422 `TARGET_NOT_FOUND`, 두 번 시도해도 전과 같은 글이면 502 `NOT_REGENERATED`.
- `persona_questions` 는 쓰는 페르소나가 없으면 422 `NO_PERSONAS`. 백엔드는 `OK` 인 페르소나의 판만 바꿔 넣는다.

### 18.3 Agent → 백엔드 (`/internal/v1`, `X-API-Key`)

Agent 가 만드는 동안 읽는 조회다. 모두 GET 이고 10초 안에 답한다. 없는 것은 404, 요청이 틀리면 400, 잠깐의 장애는 5xx 로 구분한다. 응답에 표에 없는 칸이 더 있으면 Agent 는 버리지 않고 프롬프트에 함께 넣는다.

| 경로 | 언제 | 응답 |
| --- | --- | --- |
| `/applicants/{applicantId}?applicantType=` | 페르소나별 판만 다시 만들기를 뺀 모든 작업 | `{ applicant_id, job_id, profile, attachments }` |
| `/question-type-rules?applicantType=&detailType=&interviewType=` | 사전 리포트, 질문, 질문 다시 만들기 | 배열. `{ code, name, description, generation_criteria, priority, examples[], banned_questions[], purpose, target_condition }` |
| `/jobs/{jobId}/jd` | `JOB` 일 때만(페르소나별 판만 다시 만들기는 부르지 않는다) | `{ job_id, title, responsibilities, requirements, preferred, introduction, recommended_courses }` |
| `/generation-settings?applicantType=&detailType=&interviewType=` | 질문, 질문 다시 만들기 | `{ max_questions, max_follow_ups, banned_questions[] }` |
| `/personas` | 질문, 두 다시 만들기, 페르소나별 판 | 배열. `{ persona_id, name, style, question_length, follow_up_guide, banned_rules[], description }` |
| `/prompts/{task}` | 모든 작업(작업 이름마다 60초에 한 번) | 배열. `{ applicant_type, detail_type, interview_type, system, user }` |

- **지원자**: `profile` 은 지금 4.1 의 `candidate.profile` 과 같은 것이다(에이전트 관리의 대상 조건에 든 항목만, 이름 · 학교명 · 연락처는 가린 값). 구조는 백엔드가 정하고 Agent 는 받은 그대로 프롬프트에 넣는다. `attachments` 는 신입은 빈 배열이다. 없는 지원자는 404 `APPLICANT_NOT_FOUND`. `applicantType` 은 `NEW_GRAD` · `EXPERIENCED` 를 받고(경력은 18.5. 2026-12-24 더함) 그 밖의 값은 400 이다(유형을 받는 다른 조회도 같다).
- **질문 유형**: 그 구분 × 유형 × 면접 종류의 에이전트가 쓰는 유형만, `priority` 는 순위(작을수록 먼저)다. `examples` · `banned_questions` 는 여러 줄 글을 줄마다 나눈 것이다. `purpose`(확인하려는 것)와 `target_condition`(이 유형을 쓸 지원자의 조건 글. 모든 지원자면 빈 글)은 우리가 더 싣는 칸이다. 에이전트가 없거나 꺼져 있으면 빈 배열이다(그 면접 종류는 만들지 않는다).
- **JD**: 신입 JD 표에서 지원자의 지원부문 · 지원직군이 같은 줄을 준다(`title` 지원직군, `responsibilities` 담당업무, `requirements` 필요역량, `preferred` 우대역량. 더 싣는 칸: `introduction` 직무 소개, `recommended_courses` 추천 과목). **맞는 줄이 없으면 404 가 아니라 `title`(지원직군)만 채우고 나머지는 빈 글로 답한다.** 그래야 JD 가 없어도 기술면접 질문이 만들어진다.
- **생성 설정**: 그 에이전트의 질문 수(신입 1 ~ 10, 경력 1 ~ 20. 2026-12-29: 경력만 20까지로 늘렸다. Agent 는 20까지 받는다), 예상 꼬리질문 수(0 ~ 4), 공통 금지 질문(줄마다)이다. 질문 수는 신입이면 질문 유형마다 만드는 수이고(2026-12-28. 18.2), 경력이면 전체 수다. 에이전트가 없거나 꺼져 있으면 404 `AGENT_NOT_FOUND`.
- **페르소나**: 사용 중인 것만, 화면의 순서대로다. 페르소나별 결과는 이 순서로 나온다. 없으면 빈 배열이다. `question_length` 는 코드(`SHORT` · `MEDIUM` · `LONG`)가 아니라 글(한 문장 / 두 문장 안팎 / 상황 설명을 붙여 세 문장 안팎)로 준다. `banned_rules` 는 지켜야 할 것을 줄마다 나눈 것이고, `description` 은 더 싣는 칸이다.
- **프롬프트(2026-12-24 더함)**: 프롬프트 표(`ITV_PROMPT_MST`)에서 작업 이름(`TASK_ID`)이 `task` 인 줄을 지운 것만 빼고 모두 준다(새로 넣은 것이 앞). 유형 세 칸은 표에 든 값 그대로다(Agent 쪽 값이다: `NEW_GRAD` · `EXPERIENCED`, `JOB` · `PERSONALITY`. 빈 칸은 `null` 이고 "모두"를 뜻한다). `system` · `user` 는 시스템 · 사용자 프롬프트다. 없으면 404 가 아니라 빈 배열이다.
  - Agent 는 세 칸이 가장 구체적으로 맞는 줄 하나를 골라 쓴다(지원자 유형 + 상세 유형 + 면접 유형 → 지원자 유형 + 면접 유형 → 지원자 유형 → 모두). 같은 조합이 둘이면 앞의 것(새로 넣은 것)이다. 유형 칸에 Agent 가 모르는 값이 든 줄(예: 면접 종류에 경력의 우리 코드 `TECH`)은 그 줄만 건너뛴다.
  - 맞는 줄이 없거나, 그 글에 값을 채우다 오류가 나거나(없는 변수 · 틀린 문법 · 허용하지 않는 접근 · 그 밖의 어떤 오류든), 채운 글이 비어 있으면 함께 배포된 파일의 프롬프트를 쓴다. 표의 글 때문에 만들기가 멈추지 않는다.
  - 표의 글에는 값만 넘긴다(글 · 수 · 목록 · 사전). 값을 채우는 틀은 샌드박스라 글이 Agent 의 코드를 부르거나 받은 값을 고칠 수 없다. 다만 아주 큰 글을 만들어 내는 글(같은 글자를 수억 번 되풀이)은 막지 못한다: 표는 믿을 수 있는 사람만 고친다.
  - Agent 는 받은 것을 60초 동안 기억한다. 표를 고치면 길어야 60초 뒤에 반영된다. 조회가 실패하면 앞에 받아 둔 것을 계속 쓰고(조회가 될 때까지), 받아 둔 것이 없으면 파일을 쓴다. 이때는 AI 를 부를 때마다 조회를 다시 해 보므로 백엔드가 답하지 않으면 그만큼(조회 제한 시간) 늦어진다. `BACKEND_PROMPT_SOURCE=file` 이면 이 조회를 부르지 않고 파일만 쓴다.

### 18.4 규칙과 오류

- 백엔드의 작업 줄 · 다시 시도 · 저녁 자동 · 예약 · 상태 표시는 지금 그대로다(10장). 부르는 경로와 저장하는 모양만 바뀐다.
- 질문 한 번에 Agent 는 AI 를 "1 + 페르소나 수"만큼 부른다. 백엔드는 서버마다 한 번에 하나씩 부르고(2026-12-25), 제한 시간은 설정이다(기본 300초). 백엔드의 줄에서 기다린 시간은 들지 않지만 Agent 안에서 기다린 시간은 든다: LLM 을 한 번에 하나만 부르는 줄(`LLM_SERIAL`), 호출 사이의 최소 간격(`LLM_MIN_INTERVAL_S`), LLM 이 429 를 줬을 때 쉬는 시간(한 호출에 세 번까지. `Retry-After` 가 없으면 5 · 10 · 20초). 사내 LLM 에 맞춰 이 값을 켜면 백엔드의 `briefing-seconds` 도 함께 늘린다(600 을 권한다. agent `docs/concurrency.md` 2장).
- 오류 본문은 1장과 같은 `{ "code", "message", "details" }` 다. `details` 는 요청 모양이 틀렸을 때만 어긋난 칸이 들고 그 밖에는 `{}` 다. `message` 에 AI 의 답이나 지원자 자료는 싣지 않는다(지원자 pk 는 들어갈 수 있다: 백엔드 조회가 실패했을 때의 조회 경로, `NO_INTERVIEW_TYPE` 의 메시지).

| 상태 | code | 언제 |
| --- | --- | --- |
| 400 | `VALIDATION_FAILED` | 요청 본문의 모양이 틀리다(빠진 칸, 없는 값) |
| 401 | `UNAUTHORIZED` | 키가 없거나 틀리다 |
| 404 | `NOT_FOUND` | 백엔드 조회가 404 를 줬다(없는 지원자 등) |
| 422 | `INVALID_TYPE_COMBINATION` | 신입 경로에 신입 것이 아닌 `detail_type` |
| 422 | `NO_INTERVIEW_TYPE` | 그 유형에 질문 유형이 든 면접 종류가 하나도 없다 |
| 422 | `JOB_ID_MISSING` | `JOB` 인데 지원자 응답에 `job_id` 가 없다 |
| 422 | `TARGET_NOT_FOUND` · `NO_PERSONAS` | 18.2 |
| 502 | `BACKEND_REJECTED` · `BACKEND_UNAVAILABLE` | 백엔드 조회가 4xx(404 밖)이거나 답의 모양이 맞지 않음 · 5xx 나 연결 실패 |
| 502 | `GENERATION_FAILED` · `EMPTY_RESULT` · `NOT_REGENERATED` · `LLM_NOT_CONFIGURED` | AI 호출이 실패했거나 쓸 결과가 없다 |
| 502 | `INVALID_LLM_OUTPUT` | 첫 질문 지수가 빠진 질문이 있다(경력. 18.5) |

백엔드의 다시 시도는 지금 규칙(10장) 그대로다.

### 18.5 경력: 면접 전 다섯 작업 (2026-12-24 더함)

경력의 사전 리포트 · 질문 · 다시 만들기도 신입과 같은 방식으로 옮겼다(2026-12-24). 백엔드의 조회(18.3 이 `EXPERIENCED` 를 받는다)와 Agent 의 `/experienced/…` 다섯 경로가 있고, 백엔드는 다섯 경로를 모두 부른다: 사전 리포트 `pre_report`, 질문 전체 `pre_questions`, 고른 질문 `regenerate_question`, 고른 예상 꼬리질문 `regenerate_follow_up`, 질문과 함께 오지 않은 질문 스타일별 판 `persona_questions`. 옛 경로 4.1 ~ 4.1.2 는 지웠다. 여기 적지 않은 것은 18.1 ~ 18.4 와 같다.

**값**

| 값 | 경력에서의 뜻 |
| --- | --- |
| `applicant_id` | 지원자 번호(`ITV_EXP_APLCNT_MST.APLCNT_NO`) 그대로다. `/` · `?` · `#` · `%` 가 든 지원자는 보내지 않고 실패로 남긴다(신입과 같다). Agent 는 이 값을 조회에 쓴다. 2026-12-29 부터 AI 지시문에서 빼지 않는다(18장 머리말) |
| `applicantType` | 늘 `EXPERIENCED`. Agent 가 경로(`/experienced`)로 정해 조회에 붙인다 |
| `detail_type` · `detailType` | 경력 유형. **백엔드가 보낼 때와 조회를 받을 때 바꾼다**: `CAREER` ↔ `CORP_CAREER`(기업경력), `CAREER_PHD` ↔ `CORP_CAREER_PHD`(기업경력+박사), `CAREER_MASTER` ↔ `CORP_CAREER_MASTER`(기업경력+석사), `PHD` ↔ `NEW_PHD`(신입박사). DB · 화면 · 11장의 값은 그대로다. **백엔드는 지원자의 유형이 아니라 그 지원자가 쓰는 에이전트의 유형을 보낸다(2026-12-29. 7장)**: 그래서 실제로 가는 값은 `NEW_PHD`(신입박사 · 유형을 정하지 못한 지원자)와 `CORP_CAREER`(기업 경력이 든 셋) 둘뿐이다. Agent 의 코드 넷은 그대로 두고, 나머지 둘을 조회로 받으면 `CAREER` 에이전트의 것을 돌려준다 |
| `interview_type` · `interviewType` | `JOB`(기술면접) · `PERSONALITY`(HR면접). 백엔드가 경력 코드 `TECH` · `HR` 을 이 값으로 바꿔 보내고, 조회(18.3)에서 받은 값은 `JOB` → `TECH`, `PERSONALITY` → `HR` 로 바꿔서 찾는다(1장. 2026-12-24) |
| `job_id` | 경력도 `applicant_id` 와 같은 값이다(JD 를 그 지원자의 코드 넷으로 찾는다) |

**경로** (백엔드 → Agent. 접두사 없음, `X-API-Key`)

| 메서드 | 경로 | 신입과 다른 점 |
| --- | --- | --- |
| POST | `/experienced/pre_report` | **면접 종류마다 한 번** 부른다. 요청에 `interview_type` 이 있다 |
| POST | `/experienced/pre_questions` | 질문마다 첫 질문 지수 `first_question_index` 가 붙는다 |
| POST | `/experienced/regenerate_question` | 다시 만든 질문에 첫 질문 지수가 붙는다 |
| POST | `/experienced/regenerate_follow_up` | 없음 |
| POST | `/experienced/persona_questions` | 없음 |

**사전 리포트** `POST /experienced/pre_report`

```json
{ "applicant_id": "EX-2026-0023", "detail_type": "CORP_CAREER", "interview_type": "JOB" }
```

```json
{
  "applicant_id": "EX-2026-0023",
  "interview_type": "JOB",
  "generation_key": { "applicant_type": "EXPERIENCED", "detail_type": "CORP_CAREER", "interview_type": "JOB" },
  "used_jd": true,
  "key_careers": [ { "title": "…", "summary": "…", "evidence": [ { "source": "근무경력 > …", "quote": "…" } ] } ],
  "verification_items": [ { "question_type_code": "QTP2026120500000051", "issue": "…", "reason": "…", "priority": 1, "evidence": [] } ]
}
```

- 응답은 18.2 의 `reports[]` 한 건에 `applicant_id` 를 붙인 모양이다(`reports` 로 감싸지 않는다).
- 백엔드는 그 유형에 에이전트가 있고 켜진 면접 종류마다 한 번씩 부른다. Agent 는 질문 유형이 비어 있어도 422 를 주지 않으므로, 에이전트가 없거나 꺼진 면접 종류는 백엔드가 부르지 않는다.
- 핵심 이력을 한 건도 못 만들면 502 `EMPTY_RESULT` 다.
- 백엔드의 저장(2026-12-24): 받은 것을 그 면접 종류의 리포트 줄(`ITV_EXP_TYPE_RPT`)에 그대로 넣는다(핵심 이력은 `CARR_SUMM`, 검증해야 할 내용은 `CHK_PNT`. 화면에는 11.2 의 `kindSummary.keyCareers` · `verificationItems`). 값은 자르지 않는다. `used_jd` · `generation_key` 는 저장하지 않고, 쓴 모델 이름은 오지 않아 비운다. 공통 줄(`ITV_EXP_PRE_RPT`)은 그때의 첨부파일을 적고 학력 · 경력 요약(18.7)만 AI 에 시켜 내용 칸(`CONT`)에 넣는다(2026-12-27. 앞에는 AI 를 부르지 않았다. 끝내 만들지 못하면 요약 없이 끝낸다). 면접 종류별 줄은 그 뒤에 돈다. 오류는 정한 횟수만큼 다시 시도한다(지원자 번호를 주소에 넣을 수 없는 것, 에이전트가 없거나 꺼진 것은 다시 시도하지 않는다).

**질문** `POST /experienced/pre_questions`

요청과 응답은 18.2 의 `/new_grad/pre_questions` 와 같고, `questions[]` 마다 아래 칸이 더 있다.

```json
"first_question_index": { "score": 72, "reason": "…" }
```

- `score` 는 그 질문이 면접을 여는 첫 질문으로 얼마나 알맞은지를 0 ~ 100 으로 매긴 값이고 `reason` 은 그 까닭 한 문장이다. 백엔드는 `score` 를 질문의 첫 질문 지수로 저장한다(화면에는 11.2 의 `firstScore`).
- Agent 는 AI 를 "2 + 페르소나 수"만큼 부른다(질문, 첫 질문 지수, 페르소나마다). 지수가 질문 하나라도 빠지면 그 호출 전체가 502 `INVALID_LLM_OUTPUT` 이고, 백엔드는 다시 시도한다.
- `/experienced/regenerate_question` 의 응답 `question` 에도 같은 칸이 있다. 다시 만든 질문의 지수만 새로 매기고 다른 질문의 지수는 그대로다.
- 경력에도 답변 유형, 대체 질문 표시는 없다.
- 백엔드의 저장(2026-12-24): 사전 리포트가 끝난 뒤 지원자 × 면접 종류마다 한 번 부른다(질문 전체를 만들 때. 면접 종류별 리포트를 만들지 못했어도 부른다). 받은 질문을 `order` 순으로 에이전트의 질문 수까지 기본 묶음(`ITV_EXP_QST_DTL`)에 넣는다: 질문 글, 질문 유형(`question_type_code` 가 그 에이전트의 질문 유형일 때만 잇는다), 선정 근거 `rationale` → `RATNL`, 평가 가이드 → `EVAL_GUIDE`, 첫 질문 지수의 `score` → `FIRST_QST_SCORE`(0 ~ 100 으로 맞춘다. `reason` 은 저장하지 않는다. 화면에 자리가 없다), 꼬리질문(에이전트의 예상 꼬리 질문 수까지). **DB 칸보다 긴 글은 잘라 넣는다(질문 · 꼬리질문 · 선정 근거 · 평가 가이드 모두 1,000자).** 질문이 질문 수보다 적으면 묶음의 결과는 `SHORT` 다. 함께 온 `persona_versions` 는 모든 줄의 글이 온 페르소나만(그 페르소나의 `persona_statuses` 가 `OK` 일 때) 그 페르소나 묶음으로 바로 넣는다(11.3). `status` · `used_jd` · `generation_key` · `priority` 는 저장하지 않고, 쓴 모델 이름은 오지 않아 비운다. 묶음의 프롬프트 버전은 `new-agent-questions-v1`. 화면에는 11.2 의 `questions[]`(`rationale` · `firstScore` · `guide`).
- 다시 만들기의 저장(2026-12-24): 세 경로의 요청 · 응답은 18.2 의 것과 같은 모양이다(`applicant_id` 는 지원자 번호, `interview_type` 은 `JOB` · `PERSONALITY`, 질문 · 꼬리질문의 pk 는 그 줄의 ID. 다시 만든 질문에만 첫 질문 지수가 더 온다). 고른 것마다 한 번씩 차례로 부르고(11.3), 다시 만든 질문은 그 자리에 질문 글 · 선정 근거 · 평가 가이드 · 첫 질문 지수 · 꼬리질문을 위와 같은 규칙으로 새로 넣는다(질문 유형 · 순서는 그대로). 함께 온 `persona_versions` 로 페르소나 묶음도 그 자리에서 넣는다: 고르지 않은 줄은 앞 페르소나 묶음의 글을 옮겨 적고, 꼬리질문의 판은 수가 기본과 같을 때만 쓴다. `persona_questions` 는 한 번의 호출로 그 기본 묶음의 만드는 중인 페르소나 묶음을 모두 채우고(같은 기본 묶음에는 한 번에 하나만 돈다), 판이 오지 않은 페르소나의 묶음과 호출 실패는 정한 횟수만큼 다시 시도한다. 고른 것만 다시 만든 묶음은 다시 시도하지 않는다. 묶음의 프롬프트 버전은 모두 `new-agent-questions-v1` 이다.

**조회** (Agent → 백엔드. 18.3 의 다섯 경로가 `applicantType=EXPERIENCED` 를 받는다)

- **지원자**: `profile` 은 지금 4.1 의 경력 `candidate.profile` 과 같은 것이다(이름 · 지원자 번호 · 학교명 · 병역은 없고, 글 속의 이름 · 학교명 · 연락처는 가린 값). **첨부파일에서 뽑은 글은 지금처럼 `profile` 의 「첨부파일」(문서유형 · 내용)에 든다. `attachments` 는 빈 배열이고 파일 이름은 보내지 않는다.** 없는 지원자는 404 `APPLICANT_NOT_FOUND`.
  - **HR면접이 보는 기술면접의 결과(2026-12-24 정함. 11.3 "HR면접은 기술면접 뒤에")**: 새 요청에는 4.1 의 `previousInterviews` 자리가 없어, 끝난 기술면접의 AI 리포트가 있으면 `profile` 에 「앞선 기술면접 결과」 항목으로 싣는다: `{ "면접": 기술면접 이름, "한 줄 평", "종합 의견", "강점": [], "우려": [], "다음 면접에서 확인할 것": [], "확인 결과": [ { "확인할 점", "결과", "내용" } ] }`. `결과` 는 코드가 아니라 이름(`확인됨` · `일부 확인` · `확인 안 됨`)으로 싣는다(2026-12-27. 코드를 주면 AI 가 선정 근거에 `PARTIAL` 을 그대로 적었다). 고르는 규칙 · 길이(글 300자, 목록 5줄, 확인 결과 10줄) · 싣지 않는 것(받아 적은 대화, 이름)은 4.1 과 같고, 다른 글처럼 이름 · 학교명 · 연락처를 가린다. 기술면접이 끝나지 않았거나 AI 리포트가 없거나 설정(`app.experienced.hr-after-job`)을 껐으면 이 항목이 없다. Agent 코드는 이 항목을 따로 다루지 않는다(지원자 자료의 하나로 AI 가 읽는다). 조회에 면접 종류가 없어 기술면접 것을 만들 때도 같은 값이 가지만, 결과가 생기는 것은 기술면접이 끝난 뒤(그 질문이 잠긴 뒤)다.
- **질문 유형 · 생성 설정**: 구분이 경력인 그 유형 × 면접 종류의 에이전트 것이다. 모양과 규칙은 18.3 과 같다. 백엔드는 받은 `detailType` · `interviewType` 을 위 표대로 우리 코드로 바꾸고 에이전트 유형으로 묶어 찾는다(`CORP_CAREER` · `JOB` → `CAREER` · `TECH`. `CORP_CAREER_PHD` · `CORP_CAREER_MASTER` 도 `CAREER`. 2026-12-29). 우리 코드로 물어도 같은 답이다.
- **JD**: 경력 JD 표(`ITV_EXP_JD_MST`)에서 지원자의 사업부 · 대 · 중 · 소직무 코드 넷이 모두 같은 줄(여럿이면 가장 늦게 고친 것)을 준다. `title` 은 "소직무 이름 (사업부 이름 · 대직무 이름 · 중직무 이름)", `responsibilities` 담당업무, `requirements` 필요역량, `preferred` 우대역량이다. **맞는 줄이 없으면 404 가 아니라 `title` 에 지원부서 이름(없으면 빈 글)만 채우고 나머지는 빈 글로 답한다.** `introduction` · `recommended_courses` 는 경력에서는 늘 빈 글이다. JD 는 기술면접(`JOB`)에만 쓰인다(지운 옛 경로에서는 면접 종류와 상관없이 실었다). `/jobs/{jobId}/jd` 의 주소에는 신입 · 경력 구분이 없어, 백엔드는 `jobId` 가 경력 지원자 번호이면 경력 JD 를, 아니면 신입(`시즌 ID:접수번호`)으로 찾는다.
- **페르소나**: 18.3 과 같다(신입 · 경력이 같은 목록을 쓴다).

**오류**: 18.4 와 같다. 경력 경로에 경력 것이 아닌 `detail_type` 을 보내면 422 `INVALID_TYPE_COMBINATION`, 첫 질문 지수가 빠지면 502 `INVALID_LLM_OUTPUT` 이다.

백엔드의 작업 줄 · 다시 시도 · 자동 만들기(첨부파일이 다 끝나면 시작, HR면접은 기술면접 뒤, 잠김) · 사전 리포트가 쓴 첨부파일 기록은 지금 그대로다(11.3).

### 18.6 아직 적지 않은 것

- **경력의 면접 중**: 새 Agent 의 경로(`WS /experienced/live/…`)를 통째로 옮기지 않는다(2026-12-24). 우리 면접 방(3장 · 5장 · 17장)의 흐름을 그대로 두고 없는 내용만 얹는다.
  - 얹는 것(2026-12-24. 백엔드는 모두 싣고 받는다. Agent 는 미리 만든 추천 · `checkPoints` · `lastSeq` · `lastEndMs` 를 모두 쓴다. 화면은 미리 만든 추천을 id 로 잇는다. 셋을 붙여 방 하나를 돌려 봤다: 모델은 실제, 받아 적기는 가짜 대본): 방 정보의 `checkPoints` · `questions[].followUps` · `lastSeq` · `lastEndMs`(5장), 미리 만든 예상 꼬리 질문의 `PREPARED` 추천과 `preparedQuestionId`(3.2 · 5장 · 17.1).
  - 옮기지 않는 것: 새 Agent 의 면접 중 경로와 그때 읽고 쓰는 백엔드 경로(꼬리 질문 지침, 저장된 사전 리포트, 방 정보, 입장권 확인, 발화 · 꼬리 질문 저장, 페르소나 하나). 같은 값은 우리 방 정보와 저장 경로(5장)로 오간다.
- **경력의 면접 뒤 리포트**: 새 Agent 의 경로(`/experienced/evaluation_report`)를 통째로 옮기지 않는다(2026-12-25). 우리 흐름(4.3 · 4.4 · 17.4: 말소리 구간으로 다시 받아 적기, 사람이 고친 화자, 두 번 만들기, 메일)을 그대로 두고 없는 내용만 얹는다.
  - 얹는 것(2026-12-25): 관리자가 정한 리포트 작성(리포트 항목 · 항목마다 정리할 내용 · 작성 지침)대로 쓰기, 실제로 물은 질문, 프롬프트 표의 `evaluation_overview`(총평) · `evaluation_report`(리포트 항목 · 확인할 점) 프롬프트. 4.3 의 `reportSetting` · `askedQuestions` · `applicantDetailType` 과 `competencies` 의 `itemId` · `description` · `weakness` · `undetermined`.
  - 옮기지 않는 것: 음성을 60초씩 잘라 통째로 다시 받아 적기, AI 로 화자 다시 나누기(`report_diarize`), Agent 가 백엔드에 물어 오는 조회(리포트 지침 · 저장된 사전 리포트 · 면접 자료)와 작업 조회 · 콜백. 같은 값은 4.3 의 요청에 실려 온다.
- 화면이 받는 경력 응답은 11.2 에 적었다(2026-12-24. 사전 리포트의 `keyCareers` · `verificationItems`, 질문의 `rationale`). 질문 선정 근거는 저장하고(`ITV_EXP_QST_DTL.RATNL`), 첫 질문 지수의 까닭(`reason`)은 저장하지 않는다(2026-12-24 정함).

### 18.7 학력 · 경력 요약 (2026-12-27 더함)

사전 리포트의 "학력 · 경력 요약"을 AI 가 쓴다(2026-12-27 사용자 결정: 지원자마다 한 번. 면접 종류마다 만들지 않는다). 새 Agent 의 원본에는 없는 작업이라 우리가 더했다. 프롬프트 작업 이름은 `career_summary` 이고, 프롬프트 표에는 유형 칸이 모두 비어 있는 줄 하나를 둔다(신입 · 경력이 같은 프롬프트를 쓴다).

| 메서드 | 경로 | 하는 일 |
| --- | --- | --- |
| POST | `/new_grad/career_summary` | 신입 지원자의 한 줄 요약과 경력 · 대내외활동 줄 |
| POST | `/experienced/career_summary` | 경력 지원자의 한 줄 요약과 근무경력 · 연구경력 줄 |

요청은 지원자 pk 하나다(18.1 · 18.5 의 `applicant_id`). 유형은 받지 않는다: 신입인지 경력인지는 경로가 알려 주고, 상세 유형 · 면접 종류에 따라 달라지는 것이 없다.

```json
{ "applicant_id": "EX-2026-0004" }
```

```json
{
  "applicant_id": "EX-2026-0004",
  "headline": "화학공학 석사 · 반도체 공정기술 경력",
  "items": [ { "label": "근무경력", "text": "한빛반도체(2016-07 ~ 재직 중): 식각 공정 불량 분석과 수율 개선" } ]
}
```

- Agent 는 지원자 조회(18.3) 하나만 읽고 AI 를 한 번 부른다. 면접 종류 · JD · 질문 유형은 보지 않는다.
- `items[].label` 은 신입 `경력` · `대내외활동`, 경력 `근무경력` · `연구경력` 가운데 하나다. 다른 이름표의 줄과 글이 빈 줄은 Agent 가 빼고, 줄은 여섯 개까지만 두며 이름표끼리 모아 보낸다. 수상 · 자격 · 어학은 줄로 쓰지 않는다. `headline` 은 빈 글일 수 있다(줄만 온 답).
- 경력 지원자의 자료에 함께 오는 「앞선 기술면접 결과」(18.5)는 이 작업에 쓰지 않는다: Agent 가 AI 에 보내기 전에 뺀다(요약에 평가가 섞이지 않게).
- 학력 줄은 만들지 않는다. 학교명을 AI 에 보내지 않으므로(4.1) 학력 줄은 백엔드가 가져온 줄 그대로 쓴다.
- `headline` 과 `items` 가 모두 비면 502 `EMPTY_RESULT` 다. 그 밖의 오류는 18.4 와 같다.
- 백엔드는 공통 사전 리포트를 만들 때(지원자마다 한 번) 부르고, 그 줄의 내용 칸(`ITV_NEW_PRE_RPT.CONT` · `ITV_EXP_PRE_RPT.CONT`)에 `{ headline, career[{ label, text }] }` 로 저장한다(새 칸은 없다). 그래서 **Agent 를 백엔드보다 먼저 배포한다**(이 경로가 없는 Agent 이면 경력은 다시 시도하느라 지원자마다 늦어진다).
- 경력: 요약을 만들지 못하면 사전 리포트의 다시 시도 규칙(11.3)대로 다시 부른다. 마지막 시도에서도 못 만들면 요약 없이 끝낸다: 사전 리포트를 실패로 치지 않고 내용 칸을 비워 두며, 화면은 가져온 줄을 보인다. 다시 해도 안 되는 오류(지원자 번호를 주소에 넣을 수 없음)는 다시 시도하지 않고 바로 요약 없이 끝낸다.
- 신입: `pre_report` 가 된 뒤에 부르고, 요약을 만들지 못하면 다시 시도하지 않고 요약 없이 끝낸다(공통 줄 하나가 `pre_report` 의 다시 시도도 함께 세므로, 요약이 그 횟수를 쓰지 않게 한다). `pre_report` 가 실패해 다시 시도할 때는 요약을 부르지 않는다.
- 화면이 받는 값은 `brief.headline` · `brief.careerSummary` 다(10.2 · 11.2).

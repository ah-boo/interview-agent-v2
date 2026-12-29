# 가정으로 구현한 것, 확인하지 못한 것

> 다루는 것: 정해지지 않아 가정으로 만든 부분과 그것이 바뀌면 고칠 위치, 실제로 확인하지 못한 것, API 명세에 제안할 것, API 명세의 선택 항목을 반영한 기록.
>
> 정해지면 이 문서에서 해당 줄을 지우고 코드·문서를 고친다.

## 1. 확인하지 못한 것과 확인한 것

| 항목 | 지금 상태 | 처음 확인할 때 볼 문서 |
| --- | --- | --- |
| 사내 LLM 실제 호출 | 못 했다. `openai_http`는 가짜 서버로 요청 모양만 테스트했다. `openai_compatible`(ChatOpenAI)은 객체가 만들어지는 것까지만 확인했다. 2026-12-24: 사전 리포트 · 질문은 OpenAI 형식의 외부 모델을 실제로 불러 끝까지 돌려 봤다. 신입 이식분은 사내에 들여가 사내 LLM 으로 돌려 봤고, 동시에 부르면 10분쯤 잠기는 것이 나왔다 | [providers.md](providers.md) 5장 |
| 신입 질문을 유형마다 설정한 수만큼(2026-12-28. `app/dsagent/per_type.py`) | fake 모델과 정해 둔 답으로만 확인했다. 실제 모델로는 돌리지 않았다. 한 번의 호출로 "유형 수 × 질문 수"개(유형 5개 · 5개면 25개)를 받으므로 사내 모델의 답 길이 제한(`max_tokens`) · 제한 시간 · 걸리는 시간을 봐야 한다. 답이 중간에 끊기면 그 호출은 형식 오류로 실패한다. 모델이 유형 코드를 틀리게 적은 질문은 버린다(모두 틀리면 앞의 방식대로 전체에서 그 수만큼 남긴다) | [prompts.md](prompts.md), [app/dsagent/README.md](../app/dsagent/README.md) |
| 경력 질문을 20개까지(2026-12-29. 들여온 `app/dsagent/schemas/backend_data.py` 의 위 끝 10 → 20) | 외부 모델로 한 번 돌려 봤다(가짜 지원자 한 명, `LLM_SERIAL=process`): 기술면접 20 → 18개, HR면접 20 → 13개로 둘 다 `SHORT` 였고 오류는 없었다. 질문 호출 한 번(질문 + 첫 질문 지수 + 스타일 다섯 개)에 2분 33초 · 약 3분. 사내 LLM 으로는 못 했다. 볼 것: 한 번의 호출로 20개(질문 · 선정 근거 · 꼬리질문 · 평가 가이드)를 받으므로 답 길이 제한(`max_tokens`), 백엔드가 기다리는 시간(경력 300초), 첫 질문 지수가 하나라도 빠지면 요청 전체가 실패하는 것, 스타일마다 20개를 다시 쓸 때 개수가 어긋나면 그 스타일이 실패하는 것 | [prompts.md](prompts.md), [app/dsagent/README.md](../app/dsagent/README.md) |
| 새 Agent 경로에서 호출부(`app/dsagent/llm.py`)에서 뺀 것의 남은 자리(2026-12-29) | 들어오는 자료의 블라인드는 지원자 조회에 다시 넣었다(`app/dsagent/blind_guard.py`). 결과 검사는 두지 않기로 했다: 사내 실제 자료로 만든 질문을 `/internal/v1/blind/check` 에 넣어 걸리는 것이 나오면 그때 정한다. **그대로 두기로 한 것(2026-12-29 사용자 결정)**: 접수번호가 든 지원자 pk 는 모델에 그대로 간다(프롬프트가 `applicant` 를 통째로 찍는다). **실제 모델로 돌려 본 결과(2026-12-29, 신입 셋 · 경력 둘)**: 빈 JD · 긴 개월 수 · `Y` · `N` · `[학교]` · 공백 0개월이 모두 결과 글에 다시 나왔고, 금지 주제 · 병역 · 접수번호는 나오지 않았다. **백엔드로 옮긴 것(2026-12-29 사용자 결정: 규칙을 다시 붙이지 않고 자료를 만드는 쪽에서 고친다)**: 개월 수를 몇 년 몇 개월로 바꾸기 · 0 인 계산값은 `없음` 으로 싣기 · `Y` · `N` 을 사람 말로 바꾸기 · 가린 자리를 괄호 없는 말(`학교` 등)로 넣고 그 말만 남은 항목(그래서 비게 된 줄 · 묶음)은 싣지 않기(backend `agentconfig.service.ApplicantSources` · `ProfileMask`, API 명세 4.1). **아직 자리가 없는 것**: 지원자 자료 안의 지시를 따르지 말라는 말이 없다. 맞는 JD 가 없으면 이름만 든 JD 가 들어가 "JD 가 비어 있다"는 말이 나온다(프롬프트 문장이 필요하다). 병역이 든 최대 공백 기간(0 이 아닌 값)을 모델이 날짜와 견줘 "맞지 않는다"고 쓸 수 있다. **들어오는 자료에 다시 켠 금지어 기준이 직무 글을 가리는 경우가 있다(2026-12-29 검토에서 돌려 봄)**: "300 cm 웨이퍼" · "50kg 로봇팔" · "국외동향" · "출산율 예측"이 든 문장, 전공명 "부동산학과" · "여성학과" · "종교학과", 기업명 "여성가족부". 이름 뒤에 글자가 붙은 "지원자매니저"는 "자매"로 잡힌다. 기준은 임시라(People 팀이 정한다) 그때 allow 목록과 함께 고친다 | [app/dsagent/README.md](../app/dsagent/README.md), [blind-rules.md](blind-rules.md), [prompts.md](prompts.md) |
| DS API Hub Whisper 실제 호출 | 못 했다. 규격을 모른다. `whisper_http`는 가짜 서버로 multipart 모양만 테스트했다 | [providers.md](providers.md) 4장 |
| 실제 Redis (pub/sub, 잠금, Sentinel) | 못 했다(Redis 없음). `RedisRoomStateStore`, `RedisEventBus`는 가짜 Redis 객체로 코드 경로만 돌려 봤고, `build_redis_client`(연결·Sentinel)는 실행해 본 적이 없다. 인스턴스 두 대의 동작은 메모리 구현을 공유시켜 흉내 낸 테스트로만 확인했다 | [setup.md](setup.md) 5장 |
| LLM 을 한 번에 하나만(`LLM_SERIAL`), 호출 간격(`LLM_MIN_INTERVAL_S`), 429 때 쉬기 | `process` 는 외부 모델로 확인했다(2026-12-24, 호출이 하나씩 나간다). `redis`(서버 사이 잠금 · 간격)는 가짜 Redis 객체로, 429 는 가짜 모델로 코드 경로만 봤다. 사내 게이트웨이의 분당 한도와 `Retry-After` 를 주는지는 모른다. 사내 LLM 이 이것으로 잠기지 않는지, 잠김이 키 단위인지(`LLM_SERIAL_PER=key` 를 쓸 수 있는지), 끊은 호출을 사내 LLM 이 계속 처리해 다음 호출과 겹치는지, 서버가 여러 대일 때 한 서버가 줄을 독차지하는지는 모른다 | [concurrency.md](concurrency.md) 2장, [setup.md](setup.md) 4장 |
| 실제 백엔드와의 연동 | **확인했다(2026-11-13, 로컬).** 백엔드(local, H2)와 함께 띄워 context 조회 → 전사·꼬리질문 저장 → finalize → 사후 STT → refined-transcript 콜백 → 백엔드의 AI 평가·보고서(LIVE, REFINED)까지 돌렸다. 모델은 fake였다. 2026-12-06 에 다시 붙여 보고 `null`로 오는 칸(`jdText` 등) 때문에 요청이 400 이 되던 것을 찾아 고쳤다 | API 명세 5장 |
| 실제 음성(VAD 임계값, 청크 경계) | 못 했다. 합성 소리로만 확인했다 | [audio-pipeline.md](audio-pipeline.md) |
| 실제 면접 대화의 화자 판정 정확도 | 못 했다. 합성 대화 수치만 있다 | [speaker-separation.md](speaker-separation.md) |
| 프롬프트 품질 | 못 봤다. 사전 리포트 · 질문(새 Agent)과 면접 중 · 뒤의 것을 2026-12-24 ~ 25 에 외부 모델로 돌려 모양과 흐름만 봤다 | [prompts.md](prompts.md) 4장 |
| 프로세스 메모리 사용량 | 재지 않았다. 음성 크기의 계산값만 있다 | [audio-pipeline.md](audio-pipeline.md) 6장 |
| 실제 모델 지연에서의 동시 20개 방 | fake 지연(가정값)으로만 쟀다 | [concurrency.md](concurrency.md) |
| 리눅스 서버에서의 실행 | Windows 개발 PC에서만 돌렸다 | [setup.md](setup.md) |

## 2. 가정한 것과 바꿀 위치

| 가정 | 바뀌면 고칠 곳 |
| --- | --- |
| 사내 LLM은 OpenAI 형식(`/chat/completions`)이다 | `config/providers.yaml`의 options. 많이 다르면 `app/providers/openai_http.py`의 `_payload`, `_extract` |
| DS API Hub Whisper는 OpenAI 형식 multipart(`/v1/audio/transcriptions`)이고 청크마다 WAV 한 개를 동기로 받는다 | options. 다르면 `app/providers/whisper_http.py`의 `_build_request`, `_extract_text`, `_transcribe` |
| Whisper는 화자를 나눠 주지 않는다 | 준다면 `app/speaker/chain.py`의 `ChannelJudge`에 잇는다(`SpeakerContext.channel_speaker`) |
| Whisper는 문장 부호를 붙여 준다(질문 매칭의 문장 분리가 부호에 기댄다) | 안 붙으면 `app/matching/tfidf.py`의 `split_sentences`를 어미 기준으로 바꾸거나, 다듬은 글로 매칭한다 |
| 경력 화상 면접(Knox Teams)은 브라우저가 PCM을 보낸다(신입은 면접 방이 없어 음성을 보내지 않는다. 6장) | 트랙이 나뉘어 오면 `app/live/ws.py`(수신), `ChannelJudge`. Teams가 서버로 직접 보내면 수신부가 새로 필요하다 |
| 방마다 마이크 단말은 하나, 모노 한 채널이다 | 마이크 2개·2채널이면 API 명세 3.1(프레임 형식)과 `app/audio/` |
| 입장권은 HS256, 클레임 `sub`·`name`·`roomId`·`audio`·`exp` | `app/live/ticket.py` |
| 방 상태가 `LIVE`일 때만 오디오를 받는다. `CREATED`면 2초마다 백엔드 context를 다시 읽어 확인한다 | `app/live/session.py`의 `accepting_audio` |
| `finalize` 뒤 방의 단말을 닫힘 코드 1000으로 닫는다 | `app/live/manager.py`의 `_finalize_local` |
| `finalize` 응답은 남은 음성 처리(최대 20초)와 백엔드 저장 내보내기(그 뒤 최대 5초)가 끝난 뒤 돌려준다. 백엔드가 응답을 받고 바로 LIVE 기준 리포트를 만들기 시작하기 때문이다 | `LIVE_FINALIZE_FLUSH_TIMEOUT_S` |
| 보정 전사의 seq는 1부터 다시 매긴다(실시간 전사의 seq와 다를 수 있다). 백엔드는 전사를 통째로 바꾸고 `REFINED` 리포트를 다시 만든다(API 명세 5장). 면접 도중 Agent 가 다시 켜졌으면 그 전의 실시간 전사 뒤에 붙인다(`afterSeq`): 그 앞부분은 다시 받아 적지 못하고 실시간 전사 그대로다 | `app/live/post_stt.py`의 `build_refined_transcript` |
| 사후 STT가 실패하면 음성을 30분 동안 메모리에 붙잡고 다시 시도한 뒤 지운다(`MEMORY_ONLY`, 디스크에 쓰지 않음). "녹음을 저장하지 않는다"는 원칙에서 이 시간이 허용되는지 현업·보안 확인이 필요하다 | `LIVE_POST_STT_HOLD_MINUTES`(0이면 즉시 지움), `app/live/post_stt.py`의 `run_post_stt` |
| 꼬리질문은 지원자 말이 끝나고 1.5초 조용하면 만든다. 그 전에 다음 말이 시작되면 만들지 않는다. 이어진 지원자 말이 20자보다 짧으면(맞장구 등) 만들지 않는다 | `LIVE_FOLLOWUP_DEBOUNCE_S`, `LIVE_FOLLOWUP_MIN_CHARS`, `app/live/followups.py` |
| 꼬리질문 id는 `f-<기준 seq>-<번호>` | `app/live/followups.py` |
| 60분 면접 전사 전체가 LLM 문맥에 한 번에 들어간다 | 안 들어가면 `app/graphs/evaluation.py`, `report.py`에 나누어 요약하는 단계 |
| 평가 근거는 면접관이 아닌 발화(`CANDIDATE`, `UNKNOWN`)만 인정한다 | `app/graphs/evaluation.py`의 `validate` |
| 백엔드는 값이 없는 칸을 `null`로 보낸다. `null`로 온 칸은 오지 않은 것으로 보고 기본값을 쓴다(꼭 있어야 하는 칸이 `null`이면 형식 오류) | `app/schemas/common.py`의 `CamelModel` |
| 블라인드 기준은 임시(일반 원칙) | `config/blind_rules.yaml` ([blind-rules.md](blind-rules.md)) |
| 실시간·보정 전사는 블라인드로 가리지 않는다(기록이므로) | 가려야 하면 `app/live/session.py`, `post_stt.py`에 단계 추가 |
| 방의 음성과 대화 문맥은 주인 인스턴스의 메모리에만 둔다(인스턴스가 죽으면 그 방의 사후 STT는 못 한다) | 견뎌야 하면 `AudioStore`를 공유 저장소 구현으로, 문맥은 백엔드의 `/rooms/{id}/utterances`에서 복구 |
| 백엔드 저장 재시도 큐는 메모리에 있다(6회, 최대 2000건). 서버를 정상으로 끌 때는 남은 것을 10초까지 기다려 보낸다(2026-12-24. `Container.shutdown`). 그 안에 못 보냈거나 서버가 죽으면 사라진다 | `app/backend/outbox.py`, `BACKEND_RETRY_*` |
| 녹음은 저장하지 않는다 | [audio-pipeline.md](audio-pipeline.md) 7장 |

## 3. API 명세에 없어 이 레포가 정한 것

아래 가운데 `blind/check` 응답, `status`의 `stt`·`llm` 값과 `queueDepth`, `OVERLOADED` 오류의 뜻, 닫힘 코드 4429, 근거 없는 평가 항목, 보정 전사의 seq, `/internal/v1/stats`는 API 명세 3·4·5장에 반영됐다.

| 항목 | 정한 내용 |
| --- | --- |
| `POST /internal/v1/blind/check` 응답 | `{ clean, rulesVersion, results: [{ index, clean, violations: [{ topic, label, matched, ruleType }] }] }` |
| `status` 이벤트의 `stt`·`llm` 값 | `OK` \| `DEGRADED`(직전 호출 실패) \| `DOWN`(연속 3회 실패). API 명세 3.2에 세 값이 모두 있다 |
| `status.queueDepth` | 그 방에서 아직 끝나지 않은 발화 조각 수(기다리는 것 + 처리 중인 것) |
| `GET /internal/v1/stats` | 운영·부하 테스트용 추가 경로(`X-Internal-Key`). 방 수, 큐 깊이, provider 호출 수 |
| 평가에서 근거가 없는 항목 | `scores`에서 **뺀다.** `overallComment` 끝에 "근거가 부족해 점수를 내지 않은 항목: …"을 붙인다 |
| `ROOM_NOT_LIVE` | 방이 `ENDED`면 오류 뒤 닫힘 코드 1000. `CREATED`면 연결은 유지하고 오디오만 받지 않는다 |
| 닫힘 코드 4429 | 인스턴스가 받는 방 수(`LIVE_MAX_ROOMS`)를 넘는 마이크 단말이 붙을 때 |
| `POST /internal/v1/follow-ups/test` (새 목업 v2 기준 제안, 합의 전) | 꼬리 질문 추천 탭의 "테스트". 요청 `{ answer, prompt, count(1~3), ban, track, interviewTypeName }` → 응답 `{ items: [string] }`. API 명세 15.1 |
| 꼬리 질문의 `origin` (새 목업 v2 기준 제안, 합의 전) | `followup.suggested`의 `items[]`와 백엔드 follow-ups 저장 요청의 `items[]`에 `origin`을 더했다. 2026-12-24 부터 `PREPARED` 도 보낸다: 준비된 질문이 물어지면 방 정보의 `questions[].followUps`(숨겨 둔 예상 꼬리 질문)를 모델 없이 추천하고 `preparedQuestionId` 를 싣는다(API 명세 3.2 · 5장 · 15.2). 방 정보의 `checkPoints` 는 답을 듣고 만드는 꼬리 질문의 입력에 넣는다(2026-12-24. "지금 질문"과 함께. `docs/architecture.md` 4장). `lastSeq` · `lastEndMs` 는 면접 도중 Agent 가 다시 켜졌을 때 발화 번호와 시각을 잇는 데 쓴다. 화면도 그 id 로 잇는다(2026-12-24). 실제 백엔드 · 화면과 붙여 방 하나를 돌려 봤다(2026-12-24. 모델은 외부의 실제 모델, 받아 적기는 fake STT 에 그 방의 질문에 맞춘 가상 대화 8줄): 말로 물은 준비된 질문이 잡히고, 미리 만든 추천이 붙고, 그 추천을 말로 물으면 채택되고, 답 뒤에 답변 추천이 붙었다. 질문이 끝나고 미리 만든 추천까지 약 1.5초, 답이 끝나고 답변 추천까지 7 ~ 8초(그중 꼬리 질문 호출이 6 ~ 7초)였다. 아직 묻지 않은 준비된 질문과 겹치는 추천이 한 번 나왔다(고치지 않음). 실제 STT · 사내 LLM 으로는 보지 않았다 |
| 방 정보의 `followUp` (새 목업 v2 기준 제안, 합의 전) | 방 정보(context) 응답의 `followUp: { prompt, count, ban } \| null`을 읽어 실시간 꼬리 질문에 쓴다. 지침과 금지 질문은 프롬프트에 들어가고, `count`(1~3으로 맞춘다)는 한 번에 추천하는 수의 상한이다. 없거나 `null`이면 설정 없이 3개까지 만든다. "질문 하나에 자동으로 추천하는 횟수"를 세는 규칙은 Agent에 없다(지원자의 답이 끝날 때마다 만든다). API 명세 15.3 |
| `/health`의 `models` (합의 전) | 모델 역할별 구현 · 모델 이름 목록(`role`, `impl`, `model`). API 명세 15.4 |
| `OVERLOADED` 오류 이벤트 | 방의 큐가 밀려 청크를 건너뛸 때(연결은 유지, 5초에 한 번) |

## 4. API 변경 제안 (합의 전, 구현하지 않았다)

| 제안 | 이유 | 지금의 우회 |
| --- | --- | --- |
| 평가 응답의 `score`를 `null` 허용 | "근거가 없어 점수를 내지 않음"을 항목별로 표시할 수 있다 | 항목을 빼고 총평에 적는다 |
| 면접 중 추가·채택된 질문을 백엔드가 Agent에 알리는 방법(백엔드 → Agent 알림, 또는 주기적 context 재조회 규칙) | 프런트를 거치지 않고 더해진 질문의 id를 Agent가 모른다 | 프런트가 `question.added`를 보내거나 `question.asked`로 모르는 id가 오면 context를 다시 읽는다 |
| 방이 끝났음을 알리는 이벤트(예: `room.ended`) | 지금은 닫힘 코드 1000으로만 안다 | 닫힘 코드 |
| 2채널 오디오(면접관 마이크 / 지원자 소리) 프레임 형식 | 화자를 채널로 정할 수 있다([speaker-separation.md](speaker-separation.md) 5장) | 모노만 받는다 |

## 5. 현업·다른 팀에 확인할 것

| 누구에게 | 무엇을 |
| --- | --- |
| DS API Hub 담당 | Whisper API 규격, 동시 요청 한도, 응답 시간, 최대 길이, 화자 정보·단어 시각 제공 여부 |
| 사내 LLM 담당 | API 형식, 문맥 길이, 동시 요청 한도, 응답 시간, JSON 모드 지원 |
| People팀(현업) | 블라인드·금지 질문 기준, 녹음 보관 정책, 면접실 마이크 구성, 화자 오류 허용 수준, 그룹 면접 여부 |
| Knox Teams 담당 | 화상 면접 음성을 받는 방법(참가자별 트랙) |
| 인프라 | Redis(Sentinel) 접속 정보, 로드밸런서의 WebSocket·경로 해시 지원, 서버 메모리 |

## 6. API 명세의 선택 항목 (2026-11-18 회의 반영)

아직 만들지 않은 것은 없다(2026-12-06). 2026-12-24 ~ 25 에 외부 모델로 방 하나를 처음부터 끝까지 돌려 흐름은 봤지만, 실제 모델에서 요약 · 질문이 얼마나 달라지는지는 보지 못했다. 모르는 요청 항목은 `CamelModel`의 `extra="ignore"`로 무시한다.

| 항목 | API 명세 | 지금 | 있는 곳 |
| --- | --- | --- | --- |
| 사전 리포트 요청의 `applicantType` · `applicantTypeName` | 4.1 | 없앴다(2026-12-24): 옛 브리핑 경로와 함께 지웠다. 새 Agent 경로는 요청의 유형 코드로 질문 유형 · 설정을 백엔드에서 받아 온다(API 명세 18장) | `app/dsagent/` |
| 사전 리포트 응답의 `summary.checkItems` | - | 만들지 않고 명세에서 없앴다(2026-12-06): 모양을 정한 2.6절이 없어졌고 백엔드 · 화면이 읽지 않는다. 확인할 점은 `checkPoints`다 | - |
| 방 정보(context)의 `persona`를 면접 중 꼬리질문에 반영 | 5장 | 반영했다(2026-12-06): `followUpGuide` · `interviewStyle`을 따르고 `guard`를 넘지 않는다. 한 질문은 한 문장을 지킨다. 관리자 설정(`followUp`)이 페르소나보다 앞선다. 모양이 어긋난 값은 없는 것으로 본다 | `RoomContext.persona`(`app/schemas/backend.py`), `_PERSONA_RULE`(`app/prompts/live.py`), `app/graphs/followup.py`, `app/live/followups.py` |
| 사전 리포트 요청의 `previousInterviews`(앞 면접의 결과) | 4.1 | 없앴다(2026-12-24): 옛 브리핑 경로와 함께 지웠다. 경력 HR면접이 보는 기술면접의 결과는 지원자 조회의 `profile` 에 「앞선 기술면접 결과」 항목으로 온다(API 명세 18.5). 실제 모델이 확인하지 못한 것을 우선하는지는 보지 못했다 | `app/dsagent/` |
| `/health`의 `llmStatus`·`sttStatus` | 4장, 2.13 | 싣는다(2026-12-06): provider의 `health`(연달아 실패한 횟수)로 정하고 역할 둘 가운데 나쁜 쪽이다. 아직 부르지 않은 모델은 `OK`다 | `HealthResponse`(`app/schemas/internal.py`), `health`와 `_worst`(`app/api/internal.py`) |

함께 알아 둘 것:

- 실시간 기능을 쓰지 않는 면접(에이전트의 `liveEnabled` 가 꺼진 면접. 신입은 면접 방이 없다)은 방 정보 조회·WebSocket·`finalize` 호출이 오지 않고 사전 리포트 · 질문 요청만 온다. "예상 꼬리 질문 수"(`maxFollowUps`, 0~4)는 요청에 싣지 않고 Agent 가 생성 설정 조회로 읽어 간다(2026-12-24. API 명세 18.3. 전에는 `predictedFollowUps` 로 보냈다).
- fake 백엔드의 데모 방(`app/demo/data.py`)은 `track`이 `NEW_GRAD`다. Agent는 트랙으로 실시간 기능을 막지 않으므로 단독 실행 데모는 그대로 돈다.
- 연속으로 실패한 모델을 잠시 부르지 않는 차단기는 있다(`app/providers/base.py`, [providers.md](providers.md)). 주 모델이 실패하거나 느릴 때 대신 쓸 모델로 넘어가는 것도 있다(`app/providers/failover.py`. 값을 환경변수로 줘야 돈다).

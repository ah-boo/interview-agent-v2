---
name: dsinterview-skills
description: DSInterview(면접 지원 서비스) 프로젝트에서 하려는 일에 맞는 작업 절차(skill)를 골라 준다. "어떤 스킬 써야 해", "쓸 만한 스킬 알려 줘", "스킬 목록", "이 작업에 맞는 절차" 같은 요청에 쓴다. 세 레포(frontend, backend, agent)의 skill 을 일의 종류별로 안내한다.
---

# dsinterview-skills

이 프로젝트의 작업 절차(skill)는 레포마다 `.opencode/skills/<이름>/SKILL.md` 에 있다. 하려는 일에 맞는 것을 고른다.

이 파일은 세 레포에 같은 내용으로 들어 있다. 원본은 공통 문서의 `18-claude-skills.md` 다(표가 다르면 그 문서가 맞다). 외부 PC 의 Claude Code 에서 쓰던 같은 이름의 스킬을 사내(OpenCode)용으로 옮긴 것이다(2026-11-29).

## 1. 순서

1. **하려는 일을 파악한다**: 사용자가 말한 일이 2번 표의 어느 줄인지 본다. 일을 말하지 않았으면 2번 표를 짧게 보여 주고 무엇을 하려는지 묻는다.
2. **어느 레포의 일인지 본다**: skill 은 그 레포 안에서만 불린다. 다른 레포의 일이면 그 레포에서 하라고 알린다.
3. **안내하거나 따른다**: 일을 시킨 것이면 고른 skill 의 `SKILL.md` 를 읽고 그 순서대로 한다. 물어본 것이면 skill 이름과 고른 이유를 한두 줄로 답한다.
4. **맞는 것이 없으면** skill 없이 `AGENTS.md` 의 규칙대로 한다. 억지로 끼워 맞추지 않는다. 같은 일이 되풀이되면 새 skill 로 적어 두자고 제안한다.

## 2. 일의 종류별 skill

### 화면 (interview-frontend)

| 하려는 일 | skill |
| --- | --- |
| 이미 있는 화면을 다듬기 · 검토하기 | `dsinterview-ui` |
| 새 화면이나 큰 화면 구역 더하기 | `add-screen` |
| 화면에서 새 API 부르기 | `add-api-call` |
| 면접 방(실시간) 고치기 | `work-on-live-room` |

### 서버 (interview-backend)

| 하려는 일 | skill |
| --- | --- |
| API 경로 더하기 | `add-api-endpoint` |
| 표(엔티티)를 더하거나 바꾸기 | `add-entity-and-migration` |
| DB 표 · 칸을 쓰기 전에 뜻 찾기(이름을 추측하지 않는다) | `find-db-column` |
| 여러 표를 묶는 목록 · 검색 · 집계 조회 만들기(MyBatis) | `add-query-mapper` |
| 지원자 정보를 가져오는 곳 더하기 | `add-candidate-source` |

### AI · 음성 (interview-agent)

| 하려는 일 | skill |
| --- | --- |
| 새 AI 작업(프롬프트 + 그래프) 더하기 | `add-graph` |
| LLM · STT 구현을 더하거나 사내 모델로 바꾸기 | `add-provider` |
| 청크 기준, 지연, 큐 한계, 음성 보관 바꾸기 | `tune-audio-pipeline` |
| 금지 항목(블라인드) 기준 바꾸기 | `update-blind-rules` |

### 세 레포 공통

| 하려는 일 | skill |
| --- | --- |
| 경로 · 필드 · 열거형 · 이벤트 바꾸기(API 문서를 바꾸는 일) | `change-api-contract` |
| 기존 사내 코드의 기능 옮기기 | `port-legacy-feature` |
| 문서(`docs/`) 쓰기 · 고치기 | skill 없이 한다 |

## 3. 목록이 바뀌면

skill 을 더하거나 이름을 바꾸면 공통 문서의 `18-claude-skills.md` 를 먼저 고치고, 세 레포의 이 파일도 같이 고친다.

# interview-agent-v2 오픈소스 라이선스 목록

- 기준 파일: `requirements.lock.txt`(pip freeze, 간접 의존 포함 62개), `requirements.txt`(실행 직접 의존 14개), `requirements-dev.txt`(개발 직접 의존 2개)
- 패키지 수: 62개 (직접 의존 16개, 간접 의존 46개). 실행 56개, 개발 6개

## 1. 직접 의존 (requirements.txt, requirements-dev.txt에 적힌 것)

| 패키지 | 버전 | 라이선스 | 구분(실행/개발) |
| --- | --- | --- | --- |
| fastapi | 0.162.5 | MIT | 실행 |
| httpx | 0.28.1 | BSD-3-Clause | 실행 |
| Jinja2 | 3.1.6 | BSD-3-Clause | 실행 |
| langchain-core | 1.8.0 | MIT | 실행 |
| langchain-openai | 1.7.4 | MIT | 실행 |
| langgraph | 1.2.21 | MIT | 실행 |
| numpy | 2.5.4 | BSD-3-Clause AND 0BSD AND MIT AND Zlib AND CC0-1.0 | 실행 |
| pydantic | 2.14.3 | MIT | 실행 |
| pydantic-settings | 2.16.3 | MIT | 실행 |
| PyJWT | 2.15.1 | MIT | 실행 |
| PyYAML | 6.0.3 | MIT | 실행 |
| redis | 8.1.0 | MIT | 실행 |
| uvicorn | 0.54.0 | BSD-3-Clause | 실행 |
| websockets | 17.4 | BSD-3-Clause | 실행 |
| pytest | 9.2.0 | MIT | 개발 |
| pytest-asyncio | 1.5.0 | Apache-2.0 | 개발 |

## 2. 간접 의존 (requirements.lock.txt에만 있는 것)

| 패키지 | 버전 | 라이선스 | 구분(실행/개발) |
| --- | --- | --- | --- |
| annotated-doc | 0.0.6 | MIT | 실행 |
| annotated-types | 0.8.0 | MIT | 실행 |
| anyio | 4.16.0 | MIT | 실행 |
| certifi | 2026.10.23 | MPL-2.0 | 실행 |
| charset-normalizer | 3.5.2 | MIT | 실행 |
| click | 8.5.1 | BSD-3-Clause | 실행 |
| colorama | 0.4.6 | BSD License | 개발 |
| distro | 1.9.0 | Apache License, Version 2.0 | 실행 |
| h11 | 0.16.0 | MIT | 실행 |
| httpcore | 1.0.9 | BSD-3-Clause | 실행 |
| httpcore2 | 2.16.0 | BSD-3-Clause | 실행 |
| httpx2 | 2.16.0 | BSD-3-Clause | 실행 |
| idna | 3.20 | BSD-3-Clause | 실행 |
| iniconfig | 2.3.1 | MIT | 개발 |
| jiter | 0.19.0 | MIT | 실행 |
| jsonpatch | 1.47 | BSD-3-Clause | 실행 |
| jsonpointer | 3.12 | BSD-3-Clause | 실행 |
| langchain-protocol | 0.0.21 | MIT | 실행 |
| langgraph-checkpoint | 4.3.1 | MIT | 실행 |
| langgraph-prebuilt | 1.1.1 | MIT | 실행 |
| langgraph-sdk | 0.4.14 | MIT | 실행 |
| langsmith | 0.14.17 | MIT | 실행 |
| MarkupSafe | 3.0.4 | BSD-3-Clause | 실행 |
| openai | 3.50.0 | Apache-2.0 | 실행 |
| opentelemetry-api | 1.45.2 | Apache-2.0 | 실행 |
| orjson | 3.13.0 | MPL-2.0 AND (Apache-2.0 OR MIT) | 실행 |
| ormsgpack | 1.13.1 | Apache-2.0 OR MIT | 실행 |
| packaging | 26.3 | Apache-2.0 OR BSD-2-Clause | 실행 |
| pluggy | 1.7.0 | MIT | 개발 |
| pydantic_core | 2.50.4 | MIT | 실행 |
| Pygments | 2.21.0 | BSD-2-Clause | 개발 |
| python-dotenv | 1.2.4 | BSD-3-Clause | 실행 |
| regex | 2026.11.9 | Apache-2.0 AND CNRI-Python | 실행 |
| requests | 2.34.2 | Apache-2.0 | 실행 |
| requests-toolbelt | 1.0.0 | Apache 2.0 | 실행 |
| sniffio | 1.3.1 | MIT OR Apache-2.0 | 실행 |
| starlette | 1.10.0 | BSD-3-Clause | 실행 |
| tenacity | 9.2.1 | Apache-2.0 | 실행 |
| tiktoken | 0.14.0 | MIT License (License 칸에 든 본문의 첫 줄) | 실행 |
| truststore | 0.10.5 | MIT | 실행 |
| typing-inspection | 0.4.5 | MIT | 실행 |
| typing_extensions | 4.16.0 | PSF-2.0 | 실행 |
| urllib3 | 2.8.0 | MIT | 실행 |
| uuid_utils | 0.19.0 | BSD-3-Clause | 실행 |
| xxhash | 4.1.0 | BSD-2-Clause | 실행 |
| zstandard | 0.25.0 | BSD-3-Clause | 실행 |

## 3. 라이선스별 개수

메타데이터에 적힌 글자 그대로 센 것이다. 같은 라이선스가 다른 글자로 적힌 경우가 있다(예: `Apache-2.0`, `Apache License, Version 2.0`, `Apache 2.0`).

| 라이선스 | 전체 | 그중 실행 |
| --- | --- | --- |
| MIT | 27 | 24 |
| BSD-3-Clause | 16 | 16 |
| Apache-2.0 | 5 | 4 |
| BSD-2-Clause | 2 | 1 |
| MPL-2.0 | 1 | 1 |
| BSD License | 1 | 0 |
| Apache License, Version 2.0 | 1 | 1 |
| BSD-3-Clause AND 0BSD AND MIT AND Zlib AND CC0-1.0 | 1 | 1 |
| MPL-2.0 AND (Apache-2.0 OR MIT) | 1 | 1 |
| Apache-2.0 OR MIT | 1 | 1 |
| Apache-2.0 OR BSD-2-Clause | 1 | 1 |
| Apache-2.0 AND CNRI-Python | 1 | 1 |
| Apache 2.0 | 1 | 1 |
| MIT OR Apache-2.0 | 1 | 1 |
| MIT License (License 칸에 든 본문의 첫 줄) | 1 | 1 |
| PSF-2.0 | 1 | 1 |
| 합계 | 62 | 56 |

## 4. 카피레프트(GPL, AGPL, LGPL, MPL, EPL, CDDL)

MPL-2.0이 2개 있다. GPL, AGPL, LGPL, EPL, CDDL은 없다.

- certifi 2026.10.23: MPL-2.0 (실행, 간접 의존)
- orjson 3.13.0: MPL-2.0 AND (Apache-2.0 OR MIT) (실행, 간접 의존)

## 5. 자료를 얻은 방법과 불확실한 점

- 이름과 버전은 `requirements.lock.txt`에서 읽었다. 라이선스는 `interview-agent/.venv/Lib/site-packages/*.dist-info/METADATA`에서 읽었다(`interview-agent-v2`가 아니라 옆 폴더 `interview-agent`의 가상 환경이다). 2026-12-24 에 더한 둘(Jinja2 · MarkupSafe)은 이 레포의 `.venv` 에서 읽었다. 62개 모두 lock 파일과 같은 버전으로 설치돼 있었다.
- 읽은 칸의 순서: `License-Expression` → 한 줄짜리 `License` → `Classifier: License ::`. 각각 43개, 16개, 2개다(Jinja2 는 Classifier 가 `BSD License` 뿐이라, 함께 든 LICENSE 파일의 BSD-3-Clause 로 적었다). 나머지 1개(`tiktoken`)는 `License` 칸에 라이선스 본문 전체가 들어 있어 그 첫 줄을 적었다.
- 확인 못 함: 0개.
- 구분(실행/개발)은 설치된 메타데이터의 `Requires-Dist`를 따라가 정했다. `requirements.txt`의 14개에서 닿는 것은 실행, `requirements-dev.txt`의 pytest·pytest-asyncio에서만 닿는 것은 개발이다. extra 조건이 붙은 의존은 따라가지 않았다.
- 불확실한 점: 메타데이터에 적힌 값만 봤고 LICENSE 파일 본문은 확인하지 않았다. `Classifier`만 있는 패키지는 "BSD License"처럼 조항 수가 없는 이름이다(colorama). lock 파일은 Windows에서 만든 것이라, 리눅스 서버에서는 `colorama`가 빠지는 등 목록이 조금 다를 수 있다(lock 파일 머리말에 적혀 있다). numpy 같은 바이너리 휠 안에 묶인 라이브러리의 라이선스는 numpy의 `License-Expression`에 적힌 것까지만 반영됐다.

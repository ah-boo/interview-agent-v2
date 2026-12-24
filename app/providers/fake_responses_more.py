"""가짜 모델의 응답 규칙 가운데 fake_responses.py 가 400줄을 넘어 나눈 것(2026-12-09 부터 새 작업은 여기에 더한다).

규칙을 등록하는 방법은 fake_responses.py 와 같다(@responder). fake_llm.py 가 이 모듈을 읽어 등록한다.
지금은 규칙이 없다: 여기 있던 리포트의 확인할 점은 app/dsagent/fake_answers.py 의 evaluation_report 로 옮겼다(2026-12-25).
"""

from __future__ import annotations

from app.providers.fake_responses import responder  # noqa: F401 - 새 규칙이 쓴다

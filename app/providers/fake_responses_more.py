"""가짜 모델의 응답 규칙 가운데 fake_responses.py 가 400줄을 넘어 나눈 것(2026-12-09 부터 새 작업은 여기에 더한다).

규칙을 등록하는 방법은 fake_responses.py 와 같다(@responder). fake_llm.py 가 이 모듈을 읽어 등록한다.
"""

from __future__ import annotations

from app.providers.fake_responses import _PREDICTED_FOLLOW_UPS, _json, _load, _persona_mark, responder


@responder("briefing.follow_ups_again")
def _briefing_follow_ups_again(tags: dict[str, str]) -> str:
    """질문마다 count 만큼, keep 에 없는 예상 꼬리질문을 낸다(질문마다 시작하는 문장을 달리하고 사전 리포트 때와 다른 자리부터 고른다)."""
    mark = _persona_mark(tags)
    items = []
    for q in _load(tags, "questions", []):
        order = int(q.get("order", 0))
        keep = {k[len(mark):] if mark and k.startswith(mark) else k for k in q.get("keep", [])}
        pool = [_PREDICTED_FOLLOW_UPS[(order + 3 + i) % len(_PREDICTED_FOLLOW_UPS)] for i in range(len(_PREDICTED_FOLLOW_UPS))]
        picks = [p for p in pool if p not in keep][: int(q.get("count", 1))]
        items.append({"order": order, "followUps": [mark + p for p in picks]})
    return _json({"items": items})

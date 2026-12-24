"""가짜 모델의 응답 규칙 가운데 fake_responses.py 가 400줄을 넘어 나눈 것(2026-12-09 부터 새 작업은 여기에 더한다).

규칙을 등록하는 방법은 fake_responses.py 와 같다(@responder). fake_llm.py 가 이 모듈을 읽어 등록한다.
"""

from __future__ import annotations

from app.providers.fake_responses import _json, _keywords, _lines, _load, responder


@responder("report.detailed.checks")
def _report_checks(tags: dict[str, str]) -> str:
    """확인할 점의 낱말이 지원자의 말에 나오면 확인된 것으로 본다(둘 이상이면 CONFIRMED, 하나면 PARTIAL)."""
    answers = [ln for ln in _lines(tags.get("transcript", "")) if ln["speaker"] == "CANDIDATE"]
    items = []
    for p in _load(tags, "check_points", []):
        words = _keywords(f"{p.get('title', '')} {p.get('detail', '')}", 6)
        best = max(answers, key=lambda a: sum(w in a["text"] for w in words), default=None)
        hits = sum(w in best["text"] for w in words) if best else 0
        item = {"order": p.get("order"), "status": "NOT_CONFIRMED", "finding": "", "seqs": [], "quote": ""}
        if hits:
            item |= {"status": "CONFIRMED" if hits > 1 else "PARTIAL", "finding": "면접에서 관련 경험을 설명했습니다.",
                     "seqs": [best["seq"]], "quote": best["text"][:60]}
        items.append(item)
    return _json({"items": items})

"""가짜 모델의 응답 규칙 가운데 fake_responses.py 가 400줄을 넘어 나눈 것(2026-12-09 부터 새 작업은 여기에 더한다).

규칙을 등록하는 방법은 fake_responses.py 와 같다(@responder). fake_llm.py 가 이 모듈을 읽어 등록한다.
"""

from __future__ import annotations

from app.providers.fake_responses import (
    _PREDICTED_FOLLOW_UPS,
    _json,
    _keywords,
    _lines,
    _load,
    _persona_mark,
    _profile,
    responder,
)


def _profile_fact(profile: dict, i: int) -> tuple[str, str]:
    """(사실 한 문장, 근거 항목). 지원자 자료에서 i 번째로 쓸 만한 것을 돌려 가며 고른다.
    근거 항목은 "지원자 정보.항목" 화면 이름이다(신입 지원자 정보의 이름. 백엔드 ApplicantSources 와 같다. 2026-12-16)."""
    facts: list[tuple[str, str]] = []
    for p in profile.get("projects") or []:
        facts.append((f"'{p.get('title', '')}' 활동을 했다고 적었다.", "대내외활동.활동상세설명"))
    for c in profile.get("careers") or []:
        facts.append((f"{c.get('company', '')}에서 {c.get('role', '')}로 일했다고 적었다.", "경력사항.직무"))
    for e in profile.get("essays") or []:
        facts.append((f"자기소개서 '{e.get('title', '')}'에 경험을 적었다.", "에세이.에세이1"))
    for e in profile.get("education") or []:
        facts.append((f"{e.get('major', '')} 전공({e.get('degree', '')})이다.", "학력사항.전공명"))
    if not facts:
        return "지원자 정보에 이 유형과 관계있는 사실이 적지 않다.", ""
    return facts[i % len(facts)]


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


@responder("briefing.restyle")
def _briefing_restyle(tags: dict[str, str]) -> str:
    """앞의 페르소나 표시를 떼고 이 페르소나 표시를 붙인다(2026-12-15). 수 · 순서는 그대로."""
    mark = _persona_mark(tags)

    def styled(text: str) -> str:
        if text.startswith("[") and "] " in text:
            text = text.split("] ", 1)[1]
        return mark + text

    items = [{"order": int(q.get("order", 0)), "text": styled(q.get("text", "")),
              "followUps": [styled(f) for f in q.get("followUps", [])]} for q in _load(tags, "questions", [])]
    return _json({"items": items})


@responder("briefing.kind_summary")
def _briefing_kind_summary(tags: dict[str, str]) -> str:
    """질문 유형마다 한 칸: 지원자 자료에서 돌려 가며 고른 사실 한 문장과 근거 항목(2026-12-14)."""
    profile = _profile(tags)
    items = []
    for i, t in enumerate(_load(tags, "question_types", [])):
        fact, source = _profile_fact(profile, i)
        items.append({"questionTypeName": t.get("name", ""), "summary": f"{t.get('name', '')}: {fact}",
                      "sources": [source] if source else []})
    # 면접 종류별 학력 · 경력 요약(2026-12-15): 직무는 학력 · 경력, 인성은 활동을 앞에 둔다
    edu = (profile.get("education") or [{}])[-1]
    acts = [p.get("title", "") for p in profile.get("projects") or [] if p.get("title")]
    jobs = [f"{c.get('company', '')} {c.get('role', '')}".strip() for c in profile.get("careers") or []]
    major = f"{edu.get('major', '')} {edu.get('degree', '')}".strip()
    if tags.get("interview_type", "") == "JOB":
        head, body = major or "학력 정보 없음", " · ".join(filter(None, [major, *jobs])) or "적은 학력 · 경력이 없다."
    else:
        head, body = f"활동 {len(acts)}건" + (f" · 경력 {len(jobs)}건" if jobs else ""), " · ".join(acts[:2]) or "적은 활동이 없다."
    return _json({"career": {"headline": head, "text": body}, "items": items})


@responder("briefing.check_points")
def _briefing_check_points(tags: dict[str, str]) -> str:
    """면접 종류별 요약의 칸(없으면 질문 유형)마다 확인할 점 하나(2026-12-14)."""
    kind = _load(tags, "kind_summary", [])
    names = [k.get("questionTypeName", "") for k in kind] or [t.get("name", "") for t in _load(tags, "question_types", [])]
    return _json({"checkPoints": [{"questionTypeName": n, "title": f"{n}에서 본인이 한 범위",
                                   "detail": f"{n}와 관계있는 경험에서 본인이 직접 맡은 일과 그 결과를 확인한다."} for n in names if n]})


# 확인할 점 질문의 문장(차례마다 돌려 쓴다. 2026-12-15: 한 문장만 쓰면 서로 너무 비슷해 겹친 질문으로 빠졌다)
_CHECK_TEMPLATES = [
    "{}와 관련해 직접 맡았던 일과 그 결과를 구체적으로 말씀해 주세요.",
    "{}에 해당하는 경험 가운데 하나를 골라, 그때 본인이 내린 판단과 이유를 설명해 주세요.",
    "{}에서 가장 어려웠던 점은 무엇이었고, 그것을 어떻게 풀었나요?",
    "{}와 관계있는 일에서 다른 사람과 의견이 달랐던 때가 있다면, 어떻게 맞췄는지 들려주세요.",
    "{}를 돌아볼 때 지금 다시 한다면 무엇을 다르게 하시겠습니까?",
]


@responder("briefing.check_questions")
def _briefing_check_questions(tags: dict[str, str]) -> str:
    """확인할 점마다 질문 하나(2026-12-14). 페르소나가 왔으면 이름을 앞에 붙인다."""
    mark = _persona_mark(tags)
    return _json({"questions": [{"order": int(c.get("order", 0)), "intent": c.get("detail", ""),
                                 "text": mark + _CHECK_TEMPLATES[(int(c.get("order", 1)) - 1) % len(_CHECK_TEMPLATES)].format(c.get("questionTypeName", "")),
                                 # 2026-12-15: 첫 질문 지수(차례마다 다르게) · 예상 답변 유형 · 평가 가이드
                                 "firstScore": max(40, 92 - 11 * int(c.get("order", 1))),
                                 "answerTypes": ["경험을 구체적으로 설명", "팀 성과 위주로 설명", "자기소개서에 쓴 내용을 다시 말함"],
                                 "guide": ["본인이 직접 한 일과 판단 근거를 설명하는가", "결과를 숫자나 사실로 말하는가"]}
                                for c in _load(tags, "check_points", [])]})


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

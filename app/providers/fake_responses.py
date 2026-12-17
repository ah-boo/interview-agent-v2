"""fake LLM의 작업별 응답 규칙.

품질이 아니라 흐름 확인용이다: 프롬프트의 `<task>`를 보고, 입력 태그에서 재료를 뽑아 모양이 맞는 결과를 낸다.
같은 입력에는 항상 같은 출력이 나온다. 새 작업을 더하면 여기에 `@responder("작업이름")` 함수를 하나 더한다.
"""

from __future__ import annotations

import json
import re
from typing import Any, Callable

Responder = Callable[[dict[str, str]], str]
RESPONDERS: dict[str, Responder] = {}

_LINE_RE = re.compile(r"^\[(\d+)\]\s+(\w+):\s?(.*)$")
# 군말. "그"는 다른 군말 바로 뒤에 올 때만 지운다("어 그 캡스톤" → "캡스톤", "그 프로젝트"는 그대로)
_FILLERS = re.compile(r"(?<![가-힣])((어|음|으음|아|저기|뭐랄까)(?![가-힣])[\s,.…]*)+(그(?![가-힣])\s*)?")
_QUESTION_END = re.compile(r"(\?|까요|나요|가요|습니까|주세요|주시겠어요|을까요|던가요|셨어요|었죠|였죠)[\s.?!]*$")


def responder(task: str) -> Callable[[Responder], Responder]:
    def deco(fn: Responder) -> Responder:
        RESPONDERS[task] = fn
        return fn
    return deco


def _json(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=False)


def _load(tags: dict[str, str], name: str, default: Any) -> Any:
    try:
        return json.loads(tags.get(name, "") or "null") or default
    except json.JSONDecodeError:
        return default


def _join(sep: str, *parts: str) -> str:
    return sep.join(p for p in parts if p)


def _profile(tags: dict[str, str]) -> dict[str, Any]:
    """<profile>(지원자 정보 이름 → 항목 이름 → 값. API 명세 4.1)을 가짜 응답이 쓰기 좋은 묶음으로. 신입과 경력은 이름이 다르다."""
    raw = _load(tags, "profile", {})

    def rows(*names: str) -> list[dict[str, str]]:
        found = [raw[n] for n in names if raw.get(n)]
        return [r for v in found for r in (v if isinstance(v, list) else [v]) if isinstance(r, dict)]

    essays = [{"title": e.get(f"에세이주제{n}", ""), "text": e[f"에세이{n}"]}
              for e in rows("에세이") for n in range(1, 5) if e.get(f"에세이{n}")]
    return {
        "education": [{"school": e.get("학교명", ""), "major": e.get("전공명") or e.get("전공", ""),
                       "degree": e.get("학력") or e.get("구분", "")} for e in rows("학력사항", "학력")],
        "courses": [c["전공과목명"] for c in rows("입력과목") if c.get("전공과목명")],
        "essays": essays,
        "projects": [{"title": p.get("활동명") or p.get("연구제목", ""), "text": p.get("활동상세설명") or p.get("연구내용", ""),
                      "period": _join(" ~ ", p.get("시작년월") or p.get("시작일", ""), p.get("종료년월") or p.get("종료일", ""))}
                     for p in rows("대내외활동", "연구경력")],
        "careers": [{"company": c.get("근무처") or c.get("기업명", ""), "role": c.get("직무") or c.get("직책", ""),
                     "period": _join(" ~ ", c.get("입사일", ""), c.get("퇴사일", "")),
                     "text": c.get("경력상세설명") or c.get("담당업무", "")} for c in rows("경력사항", "근무경력")],
        "certificates": [c.get("자격종류") or c.get("종류", "") for c in rows("어학및자격사항", "어학자격")],
    }


def _lines(text: str) -> list[dict[str, Any]]:
    out = []
    for ln in text.splitlines():
        m = _LINE_RE.match(ln.strip())
        if m:
            out.append({"seq": int(m.group(1)), "speaker": m.group(2), "text": m.group(3)})
    return out


def _first_sentence(text: str, limit: int = 60) -> str:
    s = re.split(r"(?<=[.!?。])\s+|\n", text.strip())[0] if text.strip() else ""
    return s[:limit]


def _short(text: str, limit: int = 50) -> str:
    text = text.strip()
    return text if len(text) <= limit else text[:limit].rstrip() + "…"


# ---------- 브리핑 ----------
@responder("briefing.summary")
def _briefing_summary(tags: dict[str, str]) -> str:
    profile = _profile(tags)
    job = tags.get("job_title", "") or "해당 직무"
    projects = profile.get("projects") or []
    careers = profile.get("careers") or []
    essays = profile.get("essays") or []
    edu = profile.get("education") or []
    key_points: list[str] = []
    for e in edu[:1]:
        key_points.append(f"{e.get('major', '')} 전공 ({e.get('degree', '')})".strip())
    key_points += [f"프로젝트: {p.get('title', '')}" for p in projects[:2]]
    key_points += [f"경력: {c.get('company', '')} {c.get('role', '')} ({c.get('period', '')})" for c in careers[:2]]
    key_points += [f"{e.get('title', '')}: {_first_sentence(e.get('text', ''))}" for e in essays[:2]]
    focus = (projects[0].get("title") if projects else None) or (careers[0].get("role") if careers else None)
    headline = f"{focus} 경험이 있는 {job} 지원자" if focus else f"{job} 지원자"
    strengths = [f"자격: {c}" for c in (profile.get("certificates") or [])[:2]]
    strengths += [f"수강 과목: {', '.join((profile.get('courses') or [])[:3])}"] if profile.get("courses") else []
    checks = [f"'{p.get('title', '')}'에서 본인이 맡은 범위 확인 필요" for p in projects[:2]]
    checks += [f"{c.get('company', '')} 재직 중 실제 담당 업무 확인 필요" for c in careers[:1]]
    timeline = [{"period": c.get("period", ""), "text": f"{c.get('company', '')} {c.get('role', '')}".strip()}
                for c in careers if c.get("period")]
    timeline += [{"period": p["period"], "text": p.get("title", "")} for p in projects if p.get("period")]
    return _json({"headline": headline, "keyPoints": [k for k in key_points if k.strip()] or ["자료가 적음"],
                  "strengths": strengths or ["자료에서 뚜렷한 강점을 찾지 못함"],
                  "checkPoints": checks or ["지원 동기와 직무 이해도 확인 필요"], "timeline": timeline})


def _count(tags: dict[str, str], default: int) -> int:
    try:
        return max(0, int(tags.get("count", default)))
    except ValueError:
        return default


def _by_types(tags: dict[str, str], questions: list[dict[str, str]]) -> list[dict[str, str]]:
    """질문 유형이 왔으면 category 를 유형 이름으로 돌려 가며 붙인다(앞 유형부터). 없으면 그대로."""
    names = [t.get("name", "") for t in _load(tags, "question_types", []) if t.get("name")]
    if names:
        questions = [{**q, "category": names[i % len(names)]} for i, q in enumerate(questions)]
    # 페르소나가 왔으면 질문 앞에 그 이름을 붙여, 가짜 모델에서도 페르소나가 반영된 것이 보이게 한다(실제 모델은 이름을 적지 않는다)
    mark = _persona_mark(tags)
    return [{**q, "text": mark + q["text"]} for q in questions] if mark else questions


def _persona_mark(tags: dict[str, str]) -> str:
    name = (_load(tags, "persona", {}) or {}).get("name", "")
    return f"[{name}] " if name else ""


_PREDICTED_FOLLOW_UPS = [
    "그 일에서 본인이 직접 맡은 부분은 어디까지였나요?",
    "그렇게 판단한 근거는 무엇이었나요?",
    "결과를 수치로 말하면 어느 정도였나요?",
    "가장 어려웠던 점과 그것을 어떻게 풀었는지 말씀해 주세요.",
    "지금 다시 한다면 무엇을 다르게 하시겠습니까?",
]


@responder("briefing.follow_ups")
def _briefing_follow_ups(tags: dict[str, str]) -> str:
    """질문마다 count 만큼 서로 다른 예상 꼬리질문을 낸다(질문마다 시작하는 문장을 달리한다)."""
    n = _count(tags, 2)
    mark = _persona_mark(tags)
    items = []
    for q in _load(tags, "questions", []):
        order = int(q.get("order", 0))
        picks = [_PREDICTED_FOLLOW_UPS[(order + i) % len(_PREDICTED_FOLLOW_UPS)] for i in range(min(n, len(_PREDICTED_FOLLOW_UPS)))]
        items.append({"order": order, "followUps": [mark + p for p in picks]})
    return _json({"items": items})


@responder("briefing.jd_questions")
def _briefing_jd(tags: dict[str, str]) -> str:
    n = _count(tags, 4)
    phrases = [p.strip(" -•·\t") for p in re.split(r"[,.\n/;]", tags.get("jd", ""))]
    phrases = [p for p in phrases if 2 <= len(p) <= 30]
    questions: list[dict[str, str]] = []
    for p in phrases[:n]:
        questions.append({"source": "JD", "category": "직무", "intent": f"JD 요건 '{_short(p, 20)}' 확인",
                          "text": f"{p}와 관련해 직접 해 본 경험을 구체적으로 설명해 주세요."})
    while len(questions) < n:
        questions.append({"source": "JD", "category": "직무", "intent": "직무 이해도 확인",
                          "text": f"{tags.get('job_title', '이')} 직무에서 중요하다고 보는 역량 {len(questions) + 1}가지를 설명해 주세요."})
    return _json({"questions": _by_types(tags, questions[:n])})


@responder("briefing.resume_questions")
def _briefing_resume(tags: dict[str, str]) -> str:
    n = _count(tags, 6)
    profile = _profile(tags)
    questions: list[dict[str, str]] = []
    for p in profile.get("projects") or []:
        questions.append({"source": "RESUME", "category": "프로젝트", "intent": "기여도 확인",
                          "text": f"'{p.get('title', '')}'에서 본인이 맡은 역할과 기여를 설명해 주세요."})
    for c in profile.get("careers") or []:
        questions.append({"source": "RESUME", "category": "경력", "intent": "담당 업무 확인",
                          "text": f"{c.get('company', '')}에서 {c.get('role', '')}로 일하며 가장 어려웠던 일은 무엇이었나요?"})
    for e in profile.get("essays") or []:
        questions.append({"source": "RESUME", "category": "자기소개서", "intent": "서술 내용 확인",
                          "text": f"자기소개서의 '{e.get('title', '')}'에 쓴 내용을 사례를 들어 설명해 주세요."})
    for course in profile.get("courses") or []:
        questions.append({"source": "RESUME", "category": "전공", "intent": "기초 지식 확인",
                          "text": f"{course} 과목에서 배운 것 중 실제로 써 본 내용을 설명해 주세요."})
    while len(questions) < n:
        questions.append({"source": "RESUME", "category": "공통", "intent": "지원 동기 확인",
                          "text": f"지원하신 이유를 경험과 연결해 설명해 주세요. ({len(questions) + 1})"})
    return _json({"questions": _by_types(tags, questions[:n])})


_MORE_QUESTIONS = [
    "{job} 직무를 준비하면서 가장 공을 들인 경험을 설명해 주세요.",
    "최근에 새로 배운 것 하나와 그것을 어떻게 익혔는지 말씀해 주세요.",
    "함께 일하던 사람과 의견이 달랐던 때 어떻게 풀었는지 설명해 주세요.",
    "일이 계획대로 되지 않았던 때와 그때 내린 판단을 말씀해 주세요.",
    "입사한 뒤 1년 안에 해 보고 싶은 일을 구체적으로 말씀해 주세요.",
    "스스로 부족하다고 느끼는 점과 그것을 채우려고 하는 일을 말씀해 주세요.",
]


@responder("briefing.more_questions")
def _briefing_more(tags: dict[str, str]) -> str:
    """모자란 수만큼 서로 다른 질문을 낸다(같은 문장을 되풀이하면 마무리의 겹침 검사에서 빠진다)."""
    n = _count(tags, 2)
    job = tags.get("job_title", "") or "이"
    questions = [{"source": "RESUME", "category": "공통", "intent": "모자란 질문 채우기",
                  "text": _MORE_QUESTIONS[i % len(_MORE_QUESTIONS)].format(job=job) + ("" if i < len(_MORE_QUESTIONS) else f" ({i + 1})")}
                 for i in range(n)]
    return _json({"questions": _by_types(tags, questions)})


# ---------- 면접 중 ----------
def refine_text(text: str) -> str:
    out = _FILLERS.sub("", text)
    out = re.sub(r"\b(\S+)(\s+\1\b)+", r"\1", out)  # 같은 낱말 반복
    out = re.sub(r"\s+", " ", out).strip()
    if out and out[-1] not in ".?!":
        out += "?" if _QUESTION_END.search(out) else "."
    return out or text.strip()


@responder("refine")
def _refine(tags: dict[str, str]) -> str:
    return refine_text(tags.get("utterance", ""))


@responder("speaker.judge")
def _speaker(tags: dict[str, str]) -> str:
    text = tags.get("utterance", "").strip()
    recent = _lines(tags.get("recent", ""))
    if _QUESTION_END.search(text):
        return _json({"speaker": "INTERVIEWER", "confidence": 0.7})
    if recent and recent[-1]["speaker"] == "INTERVIEWER":
        return _json({"speaker": "CANDIDATE", "confidence": 0.7})
    return _json({"speaker": "UNKNOWN", "confidence": 0.3})


_ENDING = re.compile(r"(니다|어요|아요|세요|는데|지만|으며|면서|해서|하고)$")
_PARTICLE = re.compile(r"(에서는|에서|으로|에게|은|는|이|가|을|를|의|도|로|와|과|에)$")
_FOLLOWUP_TEMPLATES = [
    ("'{kw}'은(는) 구체적으로 어떻게 진행하셨나요?", "'{kw}'의 실제 수행 내용 확인"),
    ("'{kw}'에서 본인이 직접 결정한 것은 무엇이었나요?", "'{kw}'에서의 본인 기여 확인"),
    ("'{kw}'의 결과는 어떤 기준으로 확인하셨나요?", "'{kw}'의 검증 방법 확인"),
    ("'{kw}' 때문에 가장 어려웠던 점은 무엇이었나요?", "'{kw}'에서의 문제 해결 확인"),
]


def _keywords(text: str, k: int = 2) -> list[str]:
    """글에서 긴 낱말 k개(서술어는 빼고 조사는 뗀다)."""
    words = [_PARTICLE.sub("", w) for w in re.findall(r"[가-힣A-Za-z0-9]{2,}", text) if not _ENDING.search(w)]
    seen: list[str] = []
    for w in sorted(set(words), key=lambda w: (-len(w), words.index(w))):
        if len(w) >= 2 and w not in seen:
            seen.append(w)
    return seen[:k]


@responder("followup")
def _followup(tags: dict[str, str]) -> str:
    lines = _lines(tags.get("qa", ""))
    answers = [ln for ln in lines if ln["speaker"] == "CANDIDATE"]
    last = answers[-1] if answers else {"seq": 0, "text": ""}
    items = []
    for i, kw in enumerate(_keywords(last["text"], 3)):
        text, why = _FOLLOWUP_TEMPLATES[(last["seq"] + i) % len(_FOLLOWUP_TEMPLATES)]
        items.append({"text": text.format(kw=kw), "rationale": why.format(kw=kw)})
    if len(items) < 2:
        items.append({"text": "그 과정에서 가장 어려웠던 점과 해결한 방법은 무엇이었나요?", "rationale": "문제 해결 과정 확인"})
    # 페르소나가 왔으면 질문 앞에 그 이름을 붙여, 가짜 모델에서도 반영된 것이 보이게 한다(실제 모델은 이름을 적지 않는다)
    mark = _persona_mark(tags)
    if "count" not in tags:  # 방 정보에 관리자 설정이 없다
        return _json({"items": [{**it, "text": mark + it["text"]} for it in items[:3]]})
    # 관리자 설정이 있다: <ban>에 적힌 낱말이 든 후보를 빼고 <count>개까지 낸다(followup.test 와 같은 규칙)
    try:
        count = max(1, min(3, int(tags.get("count") or 3)))
    except ValueError:
        count = 3
    banned = _keywords(tags.get("ban", ""), 20)
    items += [{"text": text, "rationale": why} for text, why in _FOLLOWUP_TEST_FALLBACKS[1:]]
    items = [it for it in items if not any(b in it["text"] for b in banned)]
    return _json({"items": [{**it, "text": mark + it["text"]} for it in items[:count]]})


_FOLLOWUP_TEST_FALLBACKS = [
    ("그 과정에서 가장 어려웠던 점과 해결한 방법은 무엇이었나요?", "문제 해결 과정 확인"),
    ("그 일에서 본인이 직접 맡은 범위는 어디까지였나요?", "본인의 역할 확인"),
    ("그 결과를 어떤 사실로 확인할 수 있나요?", "결과의 근거 확인"),
]


@responder("followup.test")
def _followup_test(tags: dict[str, str]) -> str:
    """꼬리 질문 테스트: 답변의 낱말로 count 개를 만든다. <ban>에 적힌 낱말이 든 후보는 뺀다."""
    try:
        count = max(1, min(3, int(tags.get("count", "2") or 2)))
    except ValueError:
        count = 2
    banned = _keywords(tags.get("ban", ""), 20)
    items = []
    for i, kw in enumerate(_keywords(tags.get("answer", ""), 3)):
        text, why = _FOLLOWUP_TEMPLATES[i % len(_FOLLOWUP_TEMPLATES)]
        items.append({"text": text.format(kw=kw), "rationale": why.format(kw=kw)})
    items += [{"text": text, "rationale": why} for text, why in _FOLLOWUP_TEST_FALLBACKS]
    items = [it for it in items if not any(b in it["text"] for b in banned)]
    return _json({"items": items[:count]})


# ---------- 평가 ----------
@responder("evaluation")
def _evaluation(tags: dict[str, str]) -> str:
    criteria = _load(tags, "criteria", [])
    answers = [ln for ln in _lines(tags.get("transcript", "")) if ln["speaker"] == "CANDIDATE"]
    scores = []
    for i, c in enumerate(criteria):
        if not answers:
            scores.append({"criterionCode": c.get("code", ""), "score": None, "rationale": "근거가 되는 지원자 발화가 없음",
                           "evidenceSeqs": []})
            continue
        picked = [answers[(i + j) % len(answers)] for j in range(min(2, len(answers)))]
        length = sum(len(a["text"]) for a in picked)
        score = min(int(c.get("maxScore", 5)), 3 + (1 if length > 80 else 0))
        scores.append({"criterionCode": c.get("code", ""), "score": score,
                       "rationale": f"{c.get('name', '')} 항목은 \"{_short(picked[0]['text'], 40)}\" 등의 답변을 근거로 보았습니다.",
                       "evidenceSeqs": sorted({a["seq"] for a in picked})})
    comment = f"지원자 발화 {len(answers)}건을 기준으로 한 참고 평가입니다." if answers else "평가할 지원자 발화가 없습니다."
    return _json({"scores": scores, "overallComment": comment})


# ---------- 보고서 ----------
def _qa_pairs(lines: list[dict[str, Any]], limit: int) -> list[dict[str, Any]]:
    pairs = []
    for i, ln in enumerate(lines[:-1]):
        nxt = lines[i + 1]
        if ln["speaker"] == "INTERVIEWER" and nxt["speaker"] == "CANDIDATE":
            pairs.append({"question": _short(ln["text"], 80), "answerSummary": _short(nxt["text"], 100),
                          "seqs": [ln["seq"], nxt["seq"]]})
    return pairs[:limit]


def _overview(tags: dict[str, str], detailed: bool) -> str:
    lines = _lines(tags.get("transcript", ""))
    answers = [ln for ln in lines if ln["speaker"] == "CANDIDATE"]
    job = tags.get("job_title", "").strip() or "해당 직무"
    # 경력은 job_title 로 면접 종류 이름(기술면접 · HR면접)이 온다. "면접"을 한 번 더 붙이지 않는다
    interview = job if job.endswith("면접") else f"{job} 면접"
    sentences = [f"{interview} 대화 {len(lines)}건(지원자 발화 {len(answers)}건)을 바탕으로 한 보고서입니다.",
                 "지원자는 질문에 자신의 경험을 들어 답했습니다.",
                 "아래 문답과 근거 발화 번호를 함께 확인해 주세요."]
    if detailed:
        sentences += ["역량별 분석과 이력 검증은 별도 항목에 정리했습니다.", "평가는 면접관의 판단을 돕는 참고 자료입니다.",
                      "근거가 부족한 항목은 다음 차수 확인점으로 넘겼습니다."]
    return _json({
        "headline": f"{interview} 요약 (전사 기준: {tags.get('basis', 'LIVE')})",
        "overallComment": " ".join(sentences),
        "strengths": [f"경험을 구체적으로 설명함: \"{_short(a['text'], 40)}\"" for a in answers[:2]] or ["확인된 강점 없음"],
        "concerns": ["답이 짧았던 질문은 추가 확인이 필요합니다."],
        "qaHighlights": _qa_pairs(lines, 8 if detailed else 5),
    })


@responder("report.brief")
def _report_brief(tags: dict[str, str]) -> str:
    return _overview(tags, detailed=False)


@responder("report.detailed.overview")
def _report_overview(tags: dict[str, str]) -> str:
    return _overview(tags, detailed=True)


@responder("report.detailed.competencies")
def _report_competencies(tags: dict[str, str]) -> str:
    answers = [ln for ln in _lines(tags.get("transcript", "")) if ln["speaker"] == "CANDIDATE"]
    scores = (_load(tags, "ai_evaluation", {}) or {}).get("scores") or [{"criterionCode": "직무 역량"}]
    out = []
    for i, s in enumerate(scores[:6]):
        ev = [f"[{a['seq']}] {_short(a['text'], 60)}" for a in answers[i:i + 2]]
        out.append({"name": s.get("criterionName") or s.get("criterionCode", "역량"),
                    "assessment": s.get("rationale") or "면접 답변에서 관찰한 내용을 근거와 함께 정리했습니다.",
                    "evidence": ev})
    return _json({"competencies": out})


@responder("report.detailed.career")
def _report_career(tags: dict[str, str]) -> str:
    summary = _load(tags, "briefing_summary", {})
    transcript = tags.get("transcript", "")
    checks = []
    for claim in (summary.get("keyPoints") or [])[:5]:
        hit = any(k in transcript for k in _keywords(claim, 2))
        checks.append({"claim": claim, "finding": "면접에서 관련 답변이 있었음" if hit else "면접에서 다루지 않음"})
    return _json({"careerChecks": checks})


@responder("report.detailed.next")
def _report_next(tags: dict[str, str]) -> str:
    prev = _load(tags, "previous_rounds", [])
    checks = [f"이전 차수({r.get('type', '')}) 확인점 재확인: {cp}" for r in prev for cp in (r.get("checkPoints") or [])[:2]]
    checks.append("답이 얕았던 주제를 사례 중심으로 다시 확인")
    return _json({"nextRoundChecks": checks, "risks": ["전사 기반 자동 분석이므로 면접관 확인이 필요합니다."]})

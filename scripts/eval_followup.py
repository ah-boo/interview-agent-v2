"""저장된 대화로 꼬리 질문을 다시 만들어 방식별로 나란히 낸다(면접 방과 같은 입력 · 같은 그래프 · 같은 검사).

  python scripts/eval_followup.py                                # 합성 대화(tests/fixtures/speaker_dialogue.json), 답 10곳
  python scripts/eval_followup.py --dialogue room.json --limit 0 --out result.md
  python scripts/eval_followup.py --env-file .env --out result.md   # .env 에 적은 실제 모델로(서버의 --env-file 과 같다)

대화 파일: {"utterances": [{speaker, text, questionId?}], "questions": [{id, text, category?}], "context"?: {방 정보에 더 실을 칸}}
  - `context` 에는 API 명세 5장 방 정보의 칸을 적는다(candidateBrief · jobTitle · followUp · persona · checkPoints).
  - `questionId` 는 그 말이 물은 준비된 질문이다(이미 한 질문으로 넘어가고, 지금 질문이 된다).
  - 지금 질문은 면접 방과 같이 잡는다: 준비된 질문을 물은 말, 아니면 면접위원의 묻는 말 그 자체.
    질문의 `category`(질문 유형 이름)가 확인할 점의 `questionTypeName` 과 같은 것만 입력에 들어간다.
지원자의 답이 끝난 자리(다음 말이 지원자가 아니고, 이어진 답이 `LIVE_FOLLOWUP_MIN_CHARS` 이상)마다 만든다.
방식은 `VARIANTS` 에 더한다: 면접 방이 만든 입력을 받아 고친 입력을 돌려주는 함수다.
`llm.fast` 가 fake 면 정해 둔 답이 나온다. 틀이 도는지만 보고, 견주는 것은 실제 모델로 한다.
`llm.quality` 만 실제 모델이면 `--role quality` 로 그 모델을 쓴다(면접 방은 늘 `llm.fast` 다).
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time
from pathlib import Path
from typing import Any, Callable

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.blind.filter import BlindFilter  # noqa: E402
from app.blind.rules import BlindRules  # noqa: E402
from app.graphs.runner import GraphRunner  # noqa: E402
from app.live.deps import Utterance  # noqa: E402
from app.live.followups import answer_chars, current_after, followup_inputs  # noqa: E402
from app.providers.registry import build_providers  # noqa: E402
from app.schemas.backend import RoomContext  # noqa: E402
from app.schemas.common import Speaker, SpeakerMethod  # noqa: E402
from app.settings import Settings  # noqa: E402

FIXTURE = ROOT / "tests" / "fixtures" / "speaker_dialogue.json"
CANDIDATE, INTERVIEWER = Speaker.CANDIDATE.value, Speaker.INTERVIEWER.value

# 방식 이름 → 면접 방이 만든 입력을 고치는 함수. "지금"은 면접 방이 지금 보내는 그대로다
VARIANTS: dict[str, Callable[[dict[str, Any]], dict[str, Any]]] = {
    # 지금 질문 · 확인할 점을 넣기 전의 입력(2026-12-24 앞. 지시문도 그때와 같다)
    "앞": lambda inputs: {**inputs, "current_question": "", "check_points": []},
    "지금": lambda inputs: inputs,
}


async def run(data: dict, graphs: GraphRunner, settings: Settings, *, limit: int = 0,
              variants: dict[str, Callable[[dict[str, Any]], dict[str, Any]]] | None = None) -> list[dict]:
    """대화를 처음부터 따라가며 답이 끝난 자리마다 방식별로 만든다. 결과: [{seq, question, answer, results{방식: …}}]"""
    variants = variants or VARIANTS
    live = settings.live
    context = RoomContext.model_validate(
        {"roomId": "eval", "questions": data.get("questions", []), **data.get("context", {})})
    questions = {str(q.id): q for q in context.questions}  # 대화 파일의 질문 id 를 방 정보의 것과 같은 모양으로
    current = None  # 지금 질문(면접 방의 FollowUpScheduler.current 와 같은 규칙)
    items = data["utterances"]
    utterances: dict[int, Utterance] = {}
    asked_ids: set = set()
    suggested: dict[str, list[str]] = {name: [] for name in variants}  # 방식마다 따로 쌓는다(이미 추천한 것)
    rows: list[dict] = []
    for seq, u in enumerate(items, 1):
        utterances[seq] = Utterance(seq, u["speaker"], SpeakerMethod.MANUAL, u["text"], u["text"], 0, 0)
        question = questions.get(str(u.get("questionId")))
        if question is not None:
            asked_ids.add(question.id)
        if u["speaker"] == INTERVIEWER:
            current = current_after(current, u["text"], question)
        answer_goes_on = seq < len(items) and items[seq]["speaker"] == CANDIDATE
        if u["speaker"] != CANDIDATE or answer_goes_on or answer_chars(utterances, seq) < live.followup_min_chars:
            continue
        base = followup_inputs(utterances, seq, context, asked_ids, live.followup_context_utterances, current)
        asked_now = [x for x in items[:seq] if x["speaker"] == INTERVIEWER]
        row = {"seq": seq, "question": asked_now[-1]["text"] if asked_now else "", "answer": _answer(items, seq),
               "results": {}}
        for name, change in variants.items():
            started = time.monotonic()
            try:
                got = await graphs.followup(**change(dict(base)), suggested=suggested[name][-12:],
                                            timeout_s=live.followup_timeout_s)
            except Exception as exc:  # noqa: BLE001 - 한 곳이 실패해도 나머지를 본다
                row["results"][name] = {"error": type(exc).__name__, "seconds": round(time.monotonic() - started, 1)}
                continue
            suggested[name] += [i.text for i in got]
            row["results"][name] = {"items": [{"text": i.text, "rationale": i.rationale} for i in got],
                                    "seconds": round(time.monotonic() - started, 1)}
        rows.append(row)
        if limit and len(rows) >= limit:
            break
    return rows


def _answer(items: list[dict], seq: int) -> str:
    """seq 에서 거슬러 올라가며 이어진 지원자의 말."""
    parts: list[str] = []
    for u in reversed(items[:seq]):
        if u["speaker"] != CANDIDATE:
            break
        parts.insert(0, u["text"])
    return " ".join(parts)


def render(rows: list[dict], *, title: str) -> str:
    lines = [f"# 꼬리 질문 견주기: {title}", ""]
    for row in rows:
        lines += [f"## 발화 {row['seq']}", "", f"- 질문: {row['question']}", f"- 답: {row['answer']}", "",
                  "| 방식 | 걸린 초 | 추천 | 근거 |", "| --- | ---: | --- | --- |"]
        for name, result in row["results"].items():
            found = result.get("items")
            if found is None:
                lines.append(f"| {name} | {result['seconds']} | (실패: {result['error']}) | |")
            elif not found:
                lines.append(f"| {name} | {result['seconds']} | (없음) | |")
            for item in found or []:
                cells = [item["text"], item["rationale"]]
                lines.append(f"| {name} | {result['seconds']} | " + " | ".join(c.replace("|", "/") for c in cells) + " |")
        lines.append("")
    return "\n".join(lines)


async def main_async(args: argparse.Namespace) -> None:
    if args.env_file:
        from dotenv import load_dotenv  # uvicorn --env-file 이 쓰는 것과 같은 패키지

        load_dotenv(args.env_file, override=True)
    settings = Settings()
    providers = build_providers(settings.providers.providers_file)
    if args.role == "quality":
        providers.llm_fast = providers.llm_quality
    blind = BlindFilter(BlindRules.load(settings.blind.rules_file), settings.blind.mask_text)
    graphs = GraphRunner(providers, blind, dedupe_threshold=settings.matching.dedupe_threshold)
    data = json.loads(Path(args.dialogue).read_text(encoding="utf-8"))
    rows = await run(data, graphs, settings, limit=args.limit)
    fake = " (fake: 정해 둔 답)" if providers.llm_fast.impl == "fake" else ""
    text = render(rows, title=f"{Path(args.dialogue).name} · 답 {len(rows)}곳 · llm.fast {providers.llm_fast.model}{fake}")
    if args.out:
        Path(args.out).write_text(text + "\n", encoding="utf-8")
        print(f"{args.out} 에 적음: 답 {len(rows)}곳, 방식 {', '.join(VARIANTS)}")
    else:
        sys.stdout.reconfigure(encoding="utf-8")
        print(text)


def main() -> None:
    p = argparse.ArgumentParser(description="저장된 대화로 꼬리 질문을 방식별로 만들어 나란히 낸다")
    p.add_argument("--dialogue", default=str(FIXTURE), help="대화 파일(JSON)")
    p.add_argument("--limit", type=int, default=10, help="만들 자리 수(0 이면 끝까지)")
    p.add_argument("--out", help="결과를 적을 파일(마크다운). 없으면 화면에 낸다")
    p.add_argument("--env-file", help="먼저 읽을 환경변수 파일(실제 모델 설정)")
    p.add_argument("--role", choices=["fast", "quality"], default="fast", help="꼬리 질문을 만들 모델 역할")
    asyncio.run(main_async(p.parse_args()))


if __name__ == "__main__":
    main()

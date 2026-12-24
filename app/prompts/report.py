"""면접 후 보고서 프롬프트: BRIEF(한 번). DETAILED 는 prompts/evaluation_overview · evaluation_report 파일(또는 프롬프트 표)이다(2026-12-25)."""

from __future__ import annotations

from typing import Any

from langchain_core.messages import BaseMessage

from app.prompts.common import FAIRNESS, JSON_ONLY, build_messages, small_talk_rule, tag, transcript_block

BRIEF_TASK = "report.brief"
VERSION = "v3"  # v3(2026-12-17): 사담 규칙에서 면접 이름을 뺐다. v2: PERSONALITY 가 아니면 사담은 보고서에 옮기지 않는다

_COMMON = f"""
너는 면접 보고서를 쓴다. 읽는 사람은 채용 담당자와 다음 차수 면접관이다.
- <transcript>(면접 대화)에 있는 내용만 쓴다. 대괄호 안의 숫자는 발화 번호(seq)다.
- 평가는 면접관의 몫이다. 단정하지 말고 관찰한 사실과 근거를 쓴다.
- {FAIRNESS}
{JSON_ONLY}
"""

_OVERVIEW_FORMAT = (
    '형식: {"headline": "", "overallComment": "", "strengths": [""], "concerns": [""], '
    '"qaHighlights": [{"question": "", "answerSummary": "", "seqs": [1, 2]}]}'
)

_BRIEF = _COMMON + f"""
짧은 보고서(BRIEF)를 쓴다. headline은 한 줄 총평, overallComment는 3~5문장, strengths와 concerns는 각각 2~4개,
qaHighlights는 중요한 문답 3~5개(질문, 답 요약, 해당 seq)다.
{_OVERVIEW_FORMAT}
"""


def _with_rule(instructions: str, ctx: dict[str, Any]) -> str:
    return instructions + small_talk_rule(ctx.get("interview_type", ""), "그런 발화는 문답·강점·우려·근거로 옮기지 않는다.")


def _base_parts(ctx: dict[str, Any]) -> list[str]:
    return [
        tag("track", ctx.get("track", "")), tag("interview_type", ctx.get("interview_type", "")),
        tag("basis", ctx.get("basis", "")), tag("job_title", ctx.get("job_title", "")),
        tag("jd", ctx.get("jd_text", "")), tag("briefing_summary", ctx.get("briefing_summary") or {}),
        tag("ai_evaluation", ctx.get("ai_evaluation") or {}),
        tag("previous_rounds", ctx.get("previous_rounds") or []),
        tag("transcript", transcript_block(ctx.get("transcript") or [])),
    ]


def build_brief(ctx: dict[str, Any]) -> list[BaseMessage]:
    return build_messages(BRIEF_TASK, VERSION, _with_rule(_BRIEF, ctx), *_base_parts(ctx))

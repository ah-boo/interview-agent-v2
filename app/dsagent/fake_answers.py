"""fake LLM 의 작업별 답. provider 가 fake 일 때 llm.generate() 가 쓴다.

새 Agent 의 `tests/fakes.py` 에서 가져왔다. 프롬프트에 넣은 값(variables)을 보고 형식이 맞는 고정된 답을 만든다.
내용의 품질은 의미가 없다. 일부러 순서를 뒤집거나 많이 만들어, 검수 단계(정렬 · 자르기)가 도는지 보게 한다.
작업을 더 들여오면 원본에서 그 작업의 함수를 옮기고 ANSWER_MAKERS 에 더한다.
"""

from app.dsagent.domain import ApplicantType
from app.dsagent.schemas.api import ReportSection
from app.dsagent.schemas.common import Evidence, KeyCareer, VerificationItem
from app.providers.fake_responses import _keywords, _short
from app.schemas.report import ReportBody, ReportCheck, ReportOverview
from app.dsagent.schemas.llm_output import (
    FirstQuestionIndexItem,
    FirstQuestionIndexOutput,
    FollowUpRegenerateOutput,
    KeyCareerOutput,
    PersonaOutput,
    PersonaQuestionDraft,
    QuestionDraft,
    QuestionsOutput,
    VerificationOutput,
)


def key_career(v: dict) -> KeyCareerOutput:
    title = "핵심 이력 (JD 기준)" if v.get("jd") else "핵심 이력"
    evidence = [Evidence(source="지원자 정보", quote="(가짜 답)")]
    return KeyCareerOutput(items=[KeyCareer(title=title, summary="대표 이력입니다.", evidence=evidence)])


def verification(v: dict) -> VerificationOutput:
    # 일부러 우선순위의 반대 순서로 돌려줘서, 검수 단계가 다시 정렬하는지 확인한다
    return VerificationOutput(
        items=[
            VerificationItem(question_type_code=rule.code, issue=f"{rule.name} 확인", reason="확인 필요")
            for rule in reversed(v["rules"])
        ]
    )


def question(v: dict) -> QuestionsOutput:
    # 일부러 꼬리질문을 설정보다 많이 만들어서, 검수 단계가 자르는지 확인한다
    too_many = v["setting"].max_follow_ups + 2
    # 신입은 질문 유형마다 설정한 수만큼 만든다(2026-12-28. app/dsagent/per_type.py). 경력은 유형마다 하나
    new_grad = getattr(v.get("key"), "applicant_type", None) == ApplicantType.NEW_GRAD
    each = v["setting"].max_questions if new_grad else 1
    return QuestionsOutput(
        questions=[
            QuestionDraft(
                question_type_code=rule.code,
                question=f"{rule.name}에 대해 말씀해 주세요." + ("" if nth == 1 else f" ({nth}번째)"),
                rationale=rule.generation_criteria,
                follow_ups=[f"{rule.name} 꼬리질문 {n}" for n in range(1, too_many + 1)],
                evaluation_guide=f"{rule.name}: 구체적 사례가 드러나는지 봅니다.",
            )
            for rule in v["rules"]
            for nth in range(1, each + 1)
        ]
    )


def question_regenerate(v: dict) -> QuestionDraft:
    target = v["target"]
    return QuestionDraft(
        question_type_code="LLM이 고른 엉뚱한 유형",  # 코드가 대상 질문의 유형으로 바꿔 놓는지 확인하려고 일부러 넣는다
        question=f"(재생성) {target.question}",
        rationale="다른 각도에서 확인",
        follow_ups=[f"재생성 꼬리질문 {n}" for n in range(1, v["setting"].max_follow_ups + 3)],
        evaluation_guide="구체적 사례가 드러나는지 봅니다.",
    )


def follow_up_regenerate(v: dict) -> FollowUpRegenerateOutput:
    return FollowUpRegenerateOutput(text=f"(재생성) {v['target']}")


def first_question_index(v: dict) -> FirstQuestionIndexOutput:
    return FirstQuestionIndexOutput(
        items=[
            FirstQuestionIndexItem(order=q["order"], score=90 - 10 * i, reason="(가짜 답)")
            for i, q in enumerate(v["questions"])
        ]
    )


def persona_question(v: dict) -> PersonaOutput:
    name = v["persona"].name
    return PersonaOutput(
        items=[
            PersonaQuestionDraft(
                question_id=q.question_id,
                question=f"[{name}] {q.question}",
                follow_ups=[f"[{name}] {text}" for text in q.follow_ups],
            )
            for q in v["questions"]
        ]
    )


def _answers(variables: dict) -> list[dict]:
    return [line for line in variables["dialogue"] if line["speaker"] == "CANDIDATE"]


def evaluation_overview(variables: dict) -> ReportOverview:
    """면접 뒤 리포트의 총평. 대화 수를 적어, 어떤 대화로 만들었는지 가짜 답에서도 보이게 한다."""
    lines, answers = variables["dialogue"], _answers(variables)
    return ReportOverview(
        headline=f"면접 요약 (대화 {len(lines)}건)",
        overall_comment=f"면접 대화 {len(lines)}건(지원자 발화 {len(answers)}건)을 바탕으로 한 리포트입니다. "
        "지원자는 질문에 자신의 경험을 들어 답했습니다. 리포트 항목마다의 정리와 근거를 함께 확인해 주세요.",
        strengths=[f"경험을 구체적으로 설명함: \"{_short(a['text'], 40)}\"" for a in answers[:2]] or ["확인된 강점 없음"],
        concerns=["답이 짧았던 질문은 추가 확인이 필요합니다."],
        next_round_checks=["답이 얕았던 주제를 사례 중심으로 다시 확인"],
    )


def evaluation_report(variables: dict) -> ReportBody:
    """리포트 항목마다 지원자의 말을 하나씩 근거로 삼고, 확인할 점은 그 낱말이 지원자의 말에 나오는지로 정한다."""
    answers = _answers(variables)
    sections = []
    for n, item in enumerate(variables["guideline"]["items"]):
        said = answers[n % len(answers)] if answers else None
        sections.append(ReportSection(
            item_name=item["name"],
            strengths=f"{item['name']}: 경험을 사례로 설명했습니다." if said else "",
            weaknesses="본인이 맡은 범위는 더 확인이 필요합니다." if said else "",
            quotes=[_short(said["text"], 60).rstrip("…")] if said else [],
            undetermined="" if said else "면접에서 이 항목을 다룬 답변이 없었습니다.",
        ))
    checks = []
    for point in variables["pre_report"]["verification_items"]:
        words = _keywords(f"{point['issue']} {point['reason']}", 6)
        best = max(answers, key=lambda a: sum(w in a["text"] for w in words), default=None)
        hits = sum(w in best["text"] for w in words) if best else 0
        check = ReportCheck(order=point["order"], status="NOT_CONFIRMED")
        if hits:
            check = ReportCheck(order=point["order"], status="CONFIRMED" if hits > 1 else "PARTIAL",
                                finding="면접에서 관련 경험을 설명했습니다.", seqs=[best["seq"]], quote=best["text"][:60])
        checks.append(check)
    return ReportBody(sections=sections, verification_results=checks)


def career_summary(v: dict):
    """학력 · 경력 요약. 일부러 없는 이름표의 줄과 빈 줄을 끼우고 이름표를 거꾸로 적어, 검수 단계가 빼고 모으는지 보게 한다."""
    from app.dsagent.career_summary import CareerLine, CareerSummaryOutput  # 경로가 든 파일이라 맨 위에서 들이면 서로 물린다

    lines = [CareerLine(label=label, text=f"{label} 한 줄 요약") for label in reversed(v["labels"])]
    lines += [CareerLine(label="학력", text="빠져야 하는 줄"), CareerLine(label=v["labels"][0], text=" ")]
    return CareerSummaryOutput(headline="학력 · 경력 한 줄 요약", items=lines)


ANSWER_MAKERS = {
    "career_summary": career_summary,
    "key_career": key_career,
    "verification": verification,
    "question": question,
    "question_regenerate": question_regenerate,
    "follow_up_regenerate": follow_up_regenerate,
    "first_question_index": first_question_index,
    "persona_question": persona_question,
    "evaluation_overview": evaluation_overview,
    "evaluation_report": evaluation_report,
}

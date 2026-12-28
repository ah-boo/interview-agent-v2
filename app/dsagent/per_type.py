"""신입 질문을 질문 유형마다 설정한 수만큼 만든다(2026-12-28 사용자 결정. 원본에 없는 우리 파일).

원본(`graphs/shared/steps.py` 의 make_question_drafts · review_questions)은 전체에서 설정한 수만큼, 우선순위가 높은 유형부터 채운다.
경력은 그 방식을 그대로 쓰고, 신입 질문 그래프(`graphs/new_grad/pre_question.py`)만 이 파일의 두 함수를 부른다.

    make_drafts   질문 초안과 함께 "그 수를 채우지 못한 유형의 이유"를 받는다 (prompts/question/NEW_GRAD/default.md)
    review        유형마다 설정한 수에서 자르고, 모자란 유형을 이유와 함께 돌려준다
"""

from pydantic import BaseModel, ConfigDict, Field

from app.dsagent import llm
from app.dsagent.domain import GenerationKey
from app.dsagent.graphs.shared import steps
from app.dsagent.schemas.api import GeneratedQuestion, QuestionShortage
from app.dsagent.schemas.backend_data import Applicant, GenerationSetting, JobDescription, QuestionTypeRule
from app.dsagent.schemas.llm_output import QuestionDraft, QuestionsOutput

NO_REASON = "이유가 적혀 있지 않습니다."


class ShortageNote(BaseModel):
    """LLM 이 적은, 설정한 수를 채우지 못한 유형 한 건."""

    question_type_code: str
    reason: str = ""


class PerTypeQuestionsOutput(QuestionsOutput):
    # 스키마 이름을 원본과 같게 둔다: 모델이 보는 지시문과 테스트의 답 고르기가 이 이름을 쓴다
    model_config = ConfigDict(title="QuestionsOutput")

    shortages: list[ShortageNote] = Field(default_factory=list)


async def make_drafts(
    key: GenerationKey,
    applicant: Applicant,
    rules: list[QuestionTypeRule],
    setting: GenerationSetting,
    jd: JobDescription | None,
) -> tuple[list[QuestionDraft], dict[str, str]]:
    """질문 초안 생성 (LLM). 돌려주는 값: (질문 초안, 유형 code → 그 수를 채우지 못한 이유)"""
    output = await llm.generate(
        "question", PerTypeQuestionsOutput, key=key, applicant=applicant, rules=rules, setting=setting, jd=jd
    )
    reasons = {note.question_type_code: note.reason.strip() for note in output.shortages if note.reason.strip()}
    return output.questions, reasons


def review(
    rules: list[QuestionTypeRule], setting: GenerationSetting, drafts: list[QuestionDraft], reasons: dict[str, str]
) -> tuple[list[GeneratedQuestion], str, list[QuestionShortage]]:
    """사전 질문 검수 (코드). 유형마다 설정한 수(setting.max_questions)까지 남긴다.

    돌려주는 값: (질문 목록, 상태, 모자란 유형 목록)   상태는 모자란 유형이 있으면 "SHORT", 없으면 "OK"
    """
    drafts = [draft for draft in drafts if draft.question.strip()]
    ordered_rules = sorted(rules, key=lambda rule: rule.priority)
    by_type = {
        rule.code: [draft for draft in drafts if draft.question_type_code == rule.code] for rule in ordered_rules
    }

    if not any(by_type.values()):
        # 유형이 없거나 모델이 유형을 하나도 적지 않았다: 나눌 수 없으니 원본 방식(전체에서 설정한 수)으로 남긴다
        questions, status = steps.review_questions(rules, setting, drafts)
        shortages = [_shortage(rule, 0, setting, reasons) for rule in ordered_rules]
        return questions, "SHORT" if shortages else status, shortages

    kept: list[QuestionDraft] = []
    shortages: list[QuestionShortage] = []
    for rule in ordered_rules:
        mine = by_type[rule.code][: setting.max_questions]  # 유형을 알 수 없는 질문과 넘치는 질문은 여기서 빠진다
        kept.extend(mine)
        if len(mine) < setting.max_questions:
            shortages.append(_shortage(rule, len(mine), setting, reasons))

    questions = []
    for order, draft in enumerate(kept, start=1):
        follow_ups = [text.strip() for text in draft.follow_ups if text.strip()]
        questions.append(
            GeneratedQuestion(
                order=order,
                question_type_code=draft.question_type_code,
                question=draft.question.strip(),
                rationale=draft.rationale.strip(),
                priority=order,  # 정렬한 순서가 곧 우선순위
                follow_ups=follow_ups[: setting.max_follow_ups],
                evaluation_guide=draft.evaluation_guide.strip(),
            )
        )
    return questions, "SHORT" if shortages else "OK", shortages


def _shortage(
    rule: QuestionTypeRule, made: int, setting: GenerationSetting, reasons: dict[str, str]
) -> QuestionShortage:
    return QuestionShortage(
        question_type_code=rule.code,
        question_type_name=rule.name,
        made=made,
        target=setting.max_questions,
        reason=reasons.get(rule.code) or NO_REASON,
    )

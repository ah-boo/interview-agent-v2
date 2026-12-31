"""신입 그래프와 경력 그래프가 함께 쓰는 단계 함수.

엔드포인트와 그래프 파일은 신입·경력으로 나뉘어 있지만, "핵심 이력을 만든다", "질문을 검수한다" 같은
단계의 내용은 같습니다. 같은 내용을 두 군데에 복사해 두면 한쪽만 고치는 실수가 생기므로 여기에 모았습니다.

신입과 경력의 결과가 달라지는 이유는 이 함수들이 아니라 넘겨받는 값에 있습니다.
    - 생성 기준 키(key)가 다름  →  프롬프트 파일이 달라짐 (prompts/<작업>/NEW_GRAD/... , EXPERIENCED/...)
    - DB에서 가져온 질문 유형·생성 설정이 다름

    사전 리포트용   make_key_careers, make_verification_items, review_pre_report, build_pre_report
    사전 질문용     make_question_drafts, review_questions, add_first_question_indexes(경력만)
    공통           load_jd_if_job_interview
"""

import asyncio

from app import backend, llm
from app.domain import GenerationKey, InterviewType
from app.errors import DomainError, GenerationError
from app.schemas.api import ExperiencedQuestion, FirstQuestionIndex, GeneratedQuestion, PreReport
from app.schemas.backend_data import Applicant, GenerationSetting, JobDescription, QuestionTypeRule
from app.schemas.common import KeyCareer, VerificationItem
from app.schemas.llm_output import (
    FirstQuestionIndexOutput,
    KeyCareerOutput,
    QuestionDraft,
    QuestionsOutput,
    VerificationOutput,
)

# ---------------------------------------------------------------------------
# 공통
# ---------------------------------------------------------------------------


async def load_jd_if_job_interview(applicant: Applicant, interview_type: InterviewType) -> JobDescription | None:
    """직무면접이면 JD를 조회하고, 인성면접이면 조회하지 않고 None 을 돌려줍니다."""
    if interview_type != InterviewType.JOB:
        return None
    if not applicant.job_id:
        raise DomainError("직무면접인데 지원자 정보에 지원 직무(job_id)가 없습니다", code="JOB_ID_MISSING")
    return await backend.get_job_description(applicant.job_id)


# ---------------------------------------------------------------------------
# 사전 리포트
# ---------------------------------------------------------------------------


async def make_key_careers(key: GenerationKey, applicant: Applicant, jd: JobDescription | None) -> list[KeyCareer]:
    """핵심 이력 생성 (LLM). 프롬프트는 지원자 유형·면접 유형별로 다릅니다. (prompts/key_career/)"""
    output = await llm.generate(
        "key_career",
        KeyCareerOutput,
        key=key,
        applicant=applicant,
        jd=jd,  # 인성면접이면 None → 프롬프트에서 JD 부분이 빠집니다
    )
    return output.items


async def make_verification_items(
    key: GenerationKey, applicant: Applicant, rules: list[QuestionTypeRule]
) -> list[VerificationItem]:
    """검증해야 할 내용 생성 (LLM). (prompts/verification/)"""
    output = await llm.generate("verification", VerificationOutput, key=key, applicant=applicant, rules=rules)
    return output.items


def review_pre_report(
    rules: list[QuestionTypeRule], key_careers: list[KeyCareer], verification_items: list[VerificationItem]
) -> tuple[list[KeyCareer], list[VerificationItem]]:
    """사전 리포트 검수 (코드). 규칙으로 확인할 수 있는 것은 LLM에 맡기지 않습니다."""
    priority_of = {rule.code: rule.priority for rule in rules}

    # 검증 내용: 빈 항목을 빼고, 연결된 질문 유형의 우선순위를 붙여 정렬합니다.
    items = [item for item in verification_items if item.issue.strip()]
    for item in items:
        if item.question_type_code not in priority_of:
            item.question_type_code = None  # LLM이 없는 유형 코드를 지어냈으면 지웁니다
        item.priority = priority_of.get(item.question_type_code, 999)
    items.sort(key=lambda item: item.priority)

    # 핵심 이력: 빈 항목을 빼고, 한 건도 없으면 실패로 처리합니다.
    careers = [career for career in key_careers if career.title.strip()]
    if not careers:
        raise GenerationError("핵심 이력이 한 건도 생성되지 않았습니다", code="EMPTY_RESULT")

    return careers, items


async def build_pre_report(
    key: GenerationKey, applicant: Applicant, rules: list[QuestionTypeRule], jd: JobDescription | None
) -> PreReport:
    """면접 유형 하나의 사전 리포트를 처음부터 끝까지 만듭니다. (핵심 이력 + 검증 내용 → 검수)

    신입 사전 리포트가 면접 유형마다 이 함수를 한 번씩 부릅니다.
    """
    # 핵심 이력과 검증 내용은 서로 상관없으니 동시에 만듭니다.
    key_careers, verification_items = await asyncio.gather(
        make_key_careers(key, applicant, jd),
        make_verification_items(key, applicant, rules),
    )
    key_careers, verification_items = review_pre_report(rules, key_careers, verification_items)
    return PreReport(
        interview_type=key.interview_type,
        generation_key=key,
        used_jd=jd is not None,
        key_careers=key_careers,
        verification_items=verification_items,
    )


# ---------------------------------------------------------------------------
# 사전 질문
# ---------------------------------------------------------------------------


async def make_question_drafts(
    key: GenerationKey,
    applicant: Applicant,
    rules: list[QuestionTypeRule],
    setting: GenerationSetting,
    jd: JobDescription | None,
) -> list[QuestionDraft]:
    """질문 초안 생성 (LLM). 질문·선정 근거·사전 꼬리질문·평가 가이드를 한 번에 받습니다. (prompts/question/)"""
    output = await llm.generate(
        "question", QuestionsOutput, key=key, applicant=applicant, rules=rules, setting=setting, jd=jd
    )
    return output.questions


def review_questions(
    rules: list[QuestionTypeRule], setting: GenerationSetting, drafts: list[QuestionDraft], per_group: bool = False
) -> tuple[list[GeneratedQuestion], str]:
    """사전 질문 검수 (코드). 개수와 순서는 LLM의 답을 믿지 않고 규칙대로 맞춥니다.

    규칙: 우선순위가 높은 질문 유형의 질문부터 총 질문 수(생성 설정)만큼 남깁니다.
          한 유형에서 여러 개가 나와도 되고, 상위 유형만으로 총 질문 수를 다 채워도 됩니다.
          하위 유형의 질문은 상위 유형으로 다 채우지 못했을 때만 남습니다.
    per_group=True (신입): 질문 수를 전체가 아니라 순위 묶음(priority 가 같은 유형들)마다 셉니다.
          어느 묶음인지 알 수 없는 질문(유형 코드가 틀린 것)은 뺍니다. 모든 묶음이 다 차야 "OK" 입니다.

    돌려주는 값: (질문 목록, 상태)   상태는 "OK" 또는 "SHORT"(설정한 질문 수보다 적음)
    """
    rule_of = {rule.code: rule for rule in rules}

    drafts = [draft for draft in drafts if draft.question.strip()]
    if not drafts:
        raise GenerationError("질문이 한 건도 생성되지 않았습니다", code="EMPTY_RESULT")

    # 정렬 기준: (1) 질문 유형의 우선순위 (유형을 알 수 없는 질문은 맨 뒤)  (2) LLM이 준 순서
    def sort_key(indexed_draft: tuple[int, QuestionDraft]) -> tuple[int, int]:
        index, draft = indexed_draft
        rule = rule_of.get(draft.question_type_code or "")
        priority = rule.priority if rule else 999
        return (priority, index)

    ordered = [draft for _, draft in sorted(enumerate(drafts), key=sort_key)]
    groups = {rule.priority for rule in rules} if per_group else set()
    if groups:
        kept: list[QuestionDraft] = []
        made = dict.fromkeys(groups, 0)  # 순위 묶음 → 남긴 질문 수
        for draft in ordered:
            rule = rule_of.get(draft.question_type_code or "")
            if rule is not None and made[rule.priority] < setting.max_questions:
                made[rule.priority] += 1
                kept.append(draft)
        if not kept:
            raise GenerationError("질문 유형에 맞는 질문이 한 건도 생성되지 않았습니다", code="EMPTY_RESULT")
        ordered = kept
    else:
        ordered = ordered[: setting.max_questions]  # 총 질문 수에서 자름 → 하위 유형의 남는 질문이 빠집니다

    questions = []
    for order, draft in enumerate(ordered, start=1):
        follow_ups = [text.strip() for text in draft.follow_ups if text.strip()]
        questions.append(
            GeneratedQuestion(
                order=order,
                question_type_code=draft.question_type_code if draft.question_type_code in rule_of else None,
                question=draft.question.strip(),
                rationale=draft.rationale.strip(),
                priority=order,  # 정렬한 순서가 곧 우선순위
                follow_ups=follow_ups[: setting.max_follow_ups],  # 질문당 사전 꼬리질문 수 제한
                evaluation_guide=draft.evaluation_guide.strip(),
            )
        )

    target = setting.max_questions * (len(groups) or 1)
    status = "OK" if len(questions) >= target else "SHORT"
    return questions, status


async def add_first_question_indexes(
    key: GenerationKey, questions: list[GeneratedQuestion], shown_together: list = ()
) -> list[ExperiencedQuestion]:
    """첫 질문 지수 생성 (LLM, 경력만). 질문 정보 + 첫 질문 지수 프롬프트. (prompts/first_question_index/)

    questions        지수를 매길 질문. 돌려주는 목록도 이 순서입니다.
    shown_together   지수는 쓰지 않지만 견주어 보라고 프롬프트에 함께 보여 주는 질문.
                     질문 한 건을 재생성할 때 나머지 기존 질문을 여기에 넣습니다.
    """
    # 프롬프트에는 지수를 매기는 데 필요한 항목만 같은 모양으로 넣습니다.
    shown = [
        {
            "order": question.order,
            "question_type_code": question.question_type_code,
            "question": question.question,
        }
        for question in sorted([*questions, *shown_together], key=lambda question: question.order)
    ]
    output = await llm.generate("first_question_index", FirstQuestionIndexOutput, key=key, questions=shown)
    index_of = {item.order: item for item in output.items}  # 질문 순서(order) → 지수

    with_index = []
    for question in questions:
        item = index_of.get(question.order)
        if item is None:  # LLM이 어떤 질문의 지수를 빠뜨렸으면 실패로 처리합니다
            raise GenerationError(f"첫 질문 지수가 빠진 질문이 있습니다: order={question.order}", code="INVALID_LLM_OUTPUT")
        with_index.append(
            ExperiencedQuestion(
                **question.model_dump(),
                first_question_index=FirstQuestionIndex(score=item.score, reason=item.reason),
            )
        )
    return with_index

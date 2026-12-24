"""fake LLM 의 작업별 답. provider 가 fake 일 때 llm.generate() 가 쓴다.

새 Agent 의 `tests/fakes.py` 에서 가져왔다. 프롬프트에 넣은 값(variables)을 보고 형식이 맞는 고정된 답을 만든다.
내용의 품질은 의미가 없다. 일부러 순서를 뒤집거나 많이 만들어, 검수 단계(정렬 · 자르기)가 도는지 보게 한다.
작업을 더 들여오면 원본에서 그 작업의 함수를 옮기고 ANSWER_MAKERS 에 더한다.
"""

from app.dsagent.schemas.common import Evidence, KeyCareer, VerificationItem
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
    return QuestionsOutput(
        questions=[
            QuestionDraft(
                question_type_code=rule.code,
                question=f"{rule.name}에 대해 말씀해 주세요.",
                rationale=rule.generation_criteria,
                follow_ups=[f"{rule.name} 꼬리질문 {n}" for n in range(1, too_many + 1)],
                evaluation_guide=f"{rule.name}: 구체적 사례가 드러나는지 봅니다.",
            )
            for rule in v["rules"]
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


ANSWER_MAKERS = {
    "key_career": key_career,
    "verification": verification,
    "question": question,
    "question_regenerate": question_regenerate,
    "follow_up_regenerate": follow_up_regenerate,
    "first_question_index": first_question_index,
    "persona_question": persona_question,
}

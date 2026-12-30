"""테스트용 가짜 LLM과 가짜 음성 인식.

실제 모델 서버 없이 그래프의 흐름, 검수 로직, 프롬프트 파일이 맞물리는지를 확인하려고 씁니다.
앱 코드(app/)는 이 파일을 쓰지 않습니다. 테스트가 app.llm.generate 와 app.stt.transcribe 를
아래 함수로 바꿔 끼웁니다. (tests/conftest.py)

가짜 LLM은 프롬프트에 넣은 값(variables)을 보고 형식에 맞는 고정된 답을 만듭니다. 내용의 품질은 의미가 없습니다.
"""

from typing import Any

from app import prompts
from app.schemas.api import DialogueTurn, ReportSection, VerificationResult
from app.schemas.common import Evidence, KeyCareer, Speaker, VerificationItem
from app.schemas.llm_output import (
    DetectOutput,
    DiarizeOutput,
    FirstQuestionIndexItem,
    FirstQuestionIndexOutput,
    FollowUpDraft,
    FollowUpOutput,
    FollowUpRegenerateOutput,
    KeyCareerOutput,
    PersonaOutput,
    PersonaQuestionDraft,
    QuestionDraft,
    QuestionsOutput,
    RefineOutput,
    ReportOutput,
    VerificationOutput,
)

# 기록: 테스트가 "어떤 작업을 어떤 순서로 불렀는지" 확인하는 데 씁니다
llm_calls: list[tuple[str, str]] = []  # (작업 이름, "live" 또는 "batch")
llm_prompts: list[tuple[str, str, str]] = []  # (작업 이름, system 메시지, user 메시지)
stt_script: list[str] = []  # 가짜 음성 인식이 순서대로 돌려줄 문장


def reset() -> None:
    llm_calls.clear()
    llm_prompts.clear()
    stt_script.clear()


# ---------------------------------------------------------------------------
# 가짜 음성 인식
# ---------------------------------------------------------------------------


async def fake_transcribe(pcm: bytes) -> str:
    return stt_script.pop(0) if stt_script else "테스트 발화"


# ---------------------------------------------------------------------------
# 가짜 LLM: 작업마다 답을 만드는 함수
# ---------------------------------------------------------------------------


def key_career(v: dict) -> KeyCareerOutput:
    title = "핵심 이력 (JD 기준)" if v.get("jd") else "핵심 이력"
    evidence = [Evidence(source="지원자 정보", quote="(가짜 답)")]
    return KeyCareerOutput(items=[KeyCareer(title=title, summary="대표 이력입니다.", evidence=evidence)])


def verification(v: dict) -> VerificationOutput:
    # 일부러 우선순위의 반대 순서로 돌려줘서, 검수 단계가 다시 정렬하는지 확인합니다
    return VerificationOutput(
        items=[
            VerificationItem(question_type_code=rule.code, issue=f"{rule.name} 확인", reason="확인 필요")
            for rule in reversed(v["rules"])
        ]
    )


def question(v: dict) -> QuestionsOutput:
    # 일부러 꼬리질문을 설정보다 많이 만들어서, 검수 단계가 자르는지 확인합니다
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
        question_type_code="LLM이 고른 엉뚱한 유형",  # 코드가 대상 질문의 유형으로 바꿔 놓는지 확인하려고 일부러 넣습니다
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


def looks_like_question(text: str) -> bool:
    return text.endswith("?") or text.endswith("주세요.")


def live_refine(v: dict) -> RefineOutput:
    text = v["raw_text"].strip()
    speaker = Speaker.INTERVIEWER if looks_like_question(text) else Speaker.CANDIDATE
    return RefineOutput(refined_text=text, speaker=speaker)


def live_detect(v: dict) -> DetectOutput:
    for candidate in v["candidates"]:
        if candidate["text"][:10] in v["utterance"]:  # 앞 10글자가 같으면 같은 질문으로 봅니다
            return DetectOutput(is_question=True, matched_id=candidate["id"], confidence=0.95)
    return DetectOutput(is_question=looks_like_question(v["utterance"]), matched_id=None, confidence=0.0)


def live_followup(v: dict) -> FollowUpOutput:
    count = v["guideline"].count
    return FollowUpOutput(items=[FollowUpDraft(text=f"더 구체적으로 설명해 주세요. ({n})") for n in range(1, count + 1)])


def report_diarize(v: dict) -> DiarizeOutput:
    lines = [line.strip() for line in v["transcript"].splitlines() if line.strip()]
    speakers = ["INTERVIEWER", "CANDIDATE"]
    return DiarizeOutput(turns=[DialogueTurn(speaker=speakers[i % 2], text=line) for i, line in enumerate(lines)])


def evaluation_report(v: dict) -> ReportOutput:
    return ReportOutput(
        sections=[ReportSection(item_name=item.name, strengths="(가짜 답)") for item in v["guideline"].items],
        verification_results=[
            VerificationResult(issue=item.issue, status="PARTIAL") for item in v["pre_report"].verification_items
        ],
    )


ANSWER_MAKERS = {
    "key_career": key_career,
    "verification": verification,
    "question": question,
    "question_regenerate": question_regenerate,
    "follow_up_regenerate": follow_up_regenerate,
    "first_question_index": first_question_index,
    "persona_question": persona_question,
    "live_refine": live_refine,
    "live_detect": live_detect,
    "live_followup": live_followup,
    "report_diarize": report_diarize,
    "evaluation_report": evaluation_report,
}


async def fake_generate(task: str, output_schema, *, key=None, live: bool = False, **variables: Any):
    """app.llm.generate 대신 쓰입니다. 프롬프트 파일은 실제로 렌더링해서 변수 누락을 잡아냅니다."""
    system, user = await prompts.render(task, key, **variables)
    llm_calls.append((task, "live" if live else "batch"))
    llm_prompts.append((task, system, user))
    answer = ANSWER_MAKERS[task](variables)
    return output_schema.model_validate(answer.model_dump())

"""질문 한 건 재생성, 꼬리질문 한 건 재생성.   신입·경력이 함께 씁니다.

엔드포인트
    POST /new_grad/regenerate_question      POST /experienced/regenerate_question
    POST /new_grad/regenerate_follow_up     POST /experienced/regenerate_follow_up

화면에 있는 질문 가운데 하나(또는 그 아래 꼬리질문 하나)만 새로 만듭니다. 나머지는 건드리지 않습니다.
에이전트 서버는 생성 결과를 저장하지 않으므로, 기존 질문은 백엔드가 요청 본문(questions)에 실어 보냅니다.
새로 만든 것의 페르소나별 버전도 같은 응답에 함께 만들어 돌려줍니다.

(1) 질문 한 건 재생성
        ① load_data ─> ② make_question ─┬─(경력)─> ③ add_first_question_index ─> ④ add_persona_versions ─> 끝
                                        └─(신입)──────────────────────────────> ④ add_persona_versions ─> 끝

        ① load_data                  지원자 정보, 질문 생성 유형, 생성 설정, (직무면접이면) JD, 페르소나 목록
        ② make_question              지원자 정보 + 질문 유형 + 생성 설정 + 기존 질문 + 질문 재생성 프롬프트
                                     질문 유형과 순서는 대상 질문의 것을 그대로 이어받습니다. (코드가 정합니다)
        ③ add_first_question_index   경력만. 새 질문의 첫 질문 지수를 다시 매깁니다.
        ④ add_persona_versions       새 질문의 페르소나별 버전

(2) 꼬리질문 한 건 재생성
        ① load_data ─> ② make_follow_up ─> ③ add_persona_versions ─> 끝

        ① load_data              지원자 정보, (직무면접이면) JD, 페르소나 목록
        ② make_follow_up         지원자 정보 + 질문 + 기존 꼬리질문 + 꼬리질문 재생성 프롬프트
        ③ add_persona_versions   새 꼬리질문의 페르소나별 버전
"""

import asyncio
from typing import TypedDict

from langgraph.graph import END, START, StateGraph

from app.dsagent import backend, llm
from app.dsagent.domain import ApplicantType, GenerationKey, make_key
from app.dsagent.errors import DomainError, GenerationError
from app.dsagent.graphs.shared import persona, steps
from app.dsagent.schemas.api import (
    ExistingQuestion,
    ExperiencedRegenerateQuestionResponse,
    GeneratedQuestion,
    NewGradRegenerateQuestionResponse,
    PersonaFollowUpVersion,
    PersonaStatus,
    RegenerateFollowUpRequest,
    RegenerateFollowUpResponse,
    RegenerateQuestionRequest,
)
from app.dsagent.schemas.backend_data import Applicant, GenerationSetting, JobDescription, Persona, QuestionTypeRule
from app.dsagent.schemas.llm_output import FollowUpRegenerateOutput, QuestionDraft

MAX_ATTEMPTS = 2  # 기존 것과 똑같은 문장이 나오면 한 번 더 시도합니다


def find_target(questions: list[ExistingQuestion], target_question_id: str) -> ExistingQuestion:
    """요청 본문의 질문들 가운데 재생성 대상 질문을 찾습니다."""
    for question in questions:
        if question.question_id == target_question_id:
            return question
    raise DomainError(f"questions 안에 대상 질문이 없습니다: {target_question_id}", code="TARGET_NOT_FOUND")


def same_text(a: str, b: str) -> bool:
    """띄어쓰기만 다른 문장은 같은 문장으로 봅니다."""
    return "".join(a.split()) == "".join(b.split())


# ===========================================================================
# (1) 질문 한 건 재생성
# ===========================================================================


class QuestionState(TypedDict, total=False):
    # 입력
    applicant_type: ApplicantType
    applicant_id: str
    key: GenerationKey
    existing: list[ExistingQuestion]  # 요청 본문의 기존 질문 전체
    target: ExistingQuestion  # 그 가운데 재생성할 질문
    # ① load_data 가 채움
    applicant: Applicant
    rules: list[QuestionTypeRule]
    setting: GenerationSetting
    jd: JobDescription | None
    personas: list[Persona]
    # ② make_question 이 채우고, ③ ④ 가 덧붙임 (경력이면 ③ 뒤부터 ExperiencedQuestion)
    question: GeneratedQuestion
    # ④ add_persona_versions 가 채움
    persona_statuses: list[PersonaStatus]


async def load_question_data(state: QuestionState) -> QuestionState:
    """① 필요한 데이터를 백엔드에서 불러옵니다. 기존 질문은 요청 본문으로 받았으므로 조회하지 않습니다."""
    key = state["key"]
    applicant = await backend.get_applicant(state["applicant_type"], state["applicant_id"])

    rules, setting, jd, personas = await asyncio.gather(
        backend.get_question_type_rules(key),
        backend.get_generation_setting(key),
        steps.load_jd_if_job_interview(applicant, key.interview_type),
        backend.get_personas(),
    )
    return {"applicant": applicant, "rules": rules, "setting": setting, "jd": jd, "personas": personas}


async def make_question(state: QuestionState) -> QuestionState:
    """② 대상 질문을 대신할 새 질문 한 건을 만듭니다. (prompts/question_regenerate/)"""
    target, existing, setting = state["target"], state["existing"], state["setting"]

    draft = None
    for _ in range(MAX_ATTEMPTS):
        draft = await llm.generate(
            "question_regenerate",
            QuestionDraft,
            key=state["key"],
            applicant=state["applicant"],
            rules=state["rules"],
            setting=setting,
            jd=state["jd"],
            existing_questions=existing,
            target=target,
        )
        if not draft.question.strip():
            raise GenerationError("재생성한 질문이 비어 있습니다", code="EMPTY_RESULT")
        if not any(same_text(draft.question, question.question) for question in existing):
            break  # 기존 질문과 다른 문장이 나왔습니다
    else:
        raise GenerationError("재생성한 질문이 기존 질문과 같습니다", code="NOT_REGENERATED")

    # 순서, 우선순위, 질문 유형은 LLM의 답을 쓰지 않고 대상 질문의 값을 이어받습니다.
    follow_ups = [text.strip() for text in draft.follow_ups if text.strip()]
    question = GeneratedQuestion(
        order=target.order,
        question_type_code=target.question_type_code,
        question=draft.question.strip(),
        rationale=draft.rationale.strip(),
        priority=target.order,
        follow_ups=follow_ups[: setting.max_follow_ups],  # 질문당 사전 꼬리질문 수 제한
        evaluation_guide=draft.evaluation_guide.strip(),
    )
    return {"question": question}


async def add_first_question_index(state: QuestionState) -> QuestionState:
    """③ (경력만) 새 질문의 첫 질문 지수를 매깁니다.

    지수는 다른 질문과 견주어 매기는 값이라, 나머지 기존 질문도 함께 보여 주고 새 질문의 지수만 씁니다.
    """
    new_question = state["question"]
    others = [question for question in state["existing"] if question.question_id != state["target"].question_id]
    with_index = await steps.add_first_question_indexes(
        state["key"], questions=[new_question], shown_together=others
    )
    return {"question": with_index[0]}


async def add_question_persona_versions(state: QuestionState) -> QuestionState:
    """④ 새 질문의 페르소나별 버전을 만듭니다."""
    questions, statuses = await persona.add_versions(state["key"], state["personas"], [state["question"]])
    return {"question": questions[0], "persona_statuses": statuses}


def next_after_make_question(state: QuestionState) -> str:
    """② 다음: 경력이면 첫 질문 지수로, 신입이면 바로 페르소나별 버전으로 갑니다."""
    if state["applicant_type"] == ApplicantType.EXPERIENCED:
        return "add_first_question_index"
    return "add_persona_versions"


question_builder = StateGraph(QuestionState)
question_builder.add_node("load_data", load_question_data)
question_builder.add_node("make_question", make_question)
question_builder.add_node("add_first_question_index", add_first_question_index)
question_builder.add_node("add_persona_versions", add_question_persona_versions)

question_builder.add_edge(START, "load_data")
question_builder.add_edge("load_data", "make_question")
question_builder.add_conditional_edges(
    "make_question", next_after_make_question, ["add_first_question_index", "add_persona_versions"]
)
question_builder.add_edge("add_first_question_index", "add_persona_versions")
question_builder.add_edge("add_persona_versions", END)

question_graph = question_builder.compile()


async def run_question(
    applicant_type: ApplicantType, body: RegenerateQuestionRequest
) -> NewGradRegenerateQuestionResponse | ExperiencedRegenerateQuestionResponse:
    """질문 재생성 엔드포인트가 부르는 함수."""
    key = make_key(applicant_type, body.detail_type, body.interview_type)
    target = find_target(body.questions, body.target_question_id)

    state = await question_graph.ainvoke(
        {
            "applicant_type": applicant_type,
            "applicant_id": body.applicant_id,
            "key": key,
            "existing": body.questions,
            "target": target,
        }
    )

    is_experienced = applicant_type == ApplicantType.EXPERIENCED
    response_model = ExperiencedRegenerateQuestionResponse if is_experienced else NewGradRegenerateQuestionResponse
    return response_model(
        applicant_id=body.applicant_id,
        interview_type=body.interview_type,
        generation_key=key,
        target_question_id=target.question_id,
        used_jd=state["jd"] is not None,
        question=state["question"],
        persona_statuses=state["persona_statuses"],
    )


# ===========================================================================
# (2) 꼬리질문 한 건 재생성
# ===========================================================================


class FollowUpState(TypedDict, total=False):
    # 입력
    applicant_type: ApplicantType
    applicant_id: str
    key: GenerationKey
    target: ExistingQuestion  # 꼬리질문이 달린 질문
    target_index: int  # 그 질문의 follow_ups 안에서 재생성할 꼬리질문의 위치 (0부터)
    # ① load_data 가 채움
    applicant: Applicant
    jd: JobDescription | None
    personas: list[Persona]
    # ② make_follow_up 이 채움
    text: str
    # ③ add_persona_versions 가 채움
    persona_versions: list[PersonaFollowUpVersion]
    persona_statuses: list[PersonaStatus]


async def load_follow_up_data(state: FollowUpState) -> FollowUpState:
    """① 필요한 데이터를 백엔드에서 불러옵니다."""
    applicant = await backend.get_applicant(state["applicant_type"], state["applicant_id"])
    jd, personas = await asyncio.gather(
        steps.load_jd_if_job_interview(applicant, state["key"].interview_type),
        backend.get_personas(),
    )
    return {"applicant": applicant, "jd": jd, "personas": personas}


async def make_follow_up(state: FollowUpState) -> FollowUpState:
    """② 대상 꼬리질문을 대신할 새 꼬리질문 한 건을 만듭니다. (prompts/follow_up_regenerate/)"""
    target = state["target"]
    existing_texts = [follow_up.text for follow_up in target.follow_ups]

    for _ in range(MAX_ATTEMPTS):
        output = await llm.generate(
            "follow_up_regenerate",
            FollowUpRegenerateOutput,
            key=state["key"],
            applicant=state["applicant"],
            jd=state["jd"],
            question=target.question,
            follow_ups=existing_texts,
            target=existing_texts[state["target_index"]],
        )
        text = output.text.strip()
        if not text:
            raise GenerationError("재생성한 꼬리질문이 비어 있습니다", code="EMPTY_RESULT")
        if not any(same_text(text, existing) for existing in existing_texts):
            return {"text": text}  # 기존 꼬리질문과 다른 문장이 나왔습니다

    raise GenerationError("재생성한 꼬리질문이 기존 꼬리질문과 같습니다", code="NOT_REGENERATED")


async def add_follow_up_persona_versions(state: FollowUpState) -> FollowUpState:
    """③ 새 꼬리질문의 페르소나별 버전을 만듭니다.

    사전 질문과 같은 페르소나 프롬프트를 쓰려고 "질문 + 새 꼬리질문 하나"를 넘기고, 결과에서 꼬리질문만 씁니다.
    """
    source = persona.SourceQuestion(question_id="1", question=state["target"].question, follow_ups=[state["text"]])
    runs = await persona.rewrite_for_all_personas(state["key"], state["personas"], [source])

    versions = [
        PersonaFollowUpVersion(
            persona_id=run.persona.persona_id,
            persona_name=run.persona.name,
            text=run.drafts[0].follow_ups[0].strip(),
        )
        for run in runs
        if run.ok
    ]
    return {"persona_versions": versions, "persona_statuses": [run.status() for run in runs]}


follow_up_builder = StateGraph(FollowUpState)
follow_up_builder.add_node("load_data", load_follow_up_data)
follow_up_builder.add_node("make_follow_up", make_follow_up)
follow_up_builder.add_node("add_persona_versions", add_follow_up_persona_versions)

follow_up_builder.add_edge(START, "load_data")
follow_up_builder.add_edge("load_data", "make_follow_up")
follow_up_builder.add_edge("make_follow_up", "add_persona_versions")
follow_up_builder.add_edge("add_persona_versions", END)

follow_up_graph = follow_up_builder.compile()


async def run_follow_up(applicant_type: ApplicantType, body: RegenerateFollowUpRequest) -> RegenerateFollowUpResponse:
    """꼬리질문 재생성 엔드포인트가 부르는 함수."""
    key = make_key(applicant_type, body.detail_type, body.interview_type)
    target = find_target(body.questions, body.target_question_id)

    target_index = body.target_follow_up_order - 1  # 요청은 1부터, 목록은 0부터
    if target_index >= len(target.follow_ups):
        raise DomainError(
            f"대상 질문에 {body.target_follow_up_order}번째 꼬리질문이 없습니다 (꼬리질문 {len(target.follow_ups)}개)",
            code="TARGET_NOT_FOUND",
        )

    state = await follow_up_graph.ainvoke(
        {
            "applicant_type": applicant_type,
            "applicant_id": body.applicant_id,
            "key": key,
            "target": target,
            "target_index": target_index,
        }
    )
    return RegenerateFollowUpResponse(
        applicant_id=body.applicant_id,
        interview_type=body.interview_type,
        generation_key=key,
        target_question_id=target.question_id,
        target_follow_up_order=body.target_follow_up_order,
        follow_up_id=target.follow_ups[target_index].follow_up_id,
        text=state["text"],
        persona_versions=state["persona_versions"],
        persona_statuses=state["persona_statuses"],
    )

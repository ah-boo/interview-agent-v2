"""페르소나별 질문 만들기.   신입·경력이 함께 씁니다.

만드는 것:  질문과 사전 꼬리질문을 페르소나마다 그 말투로 다시 쓴 "페르소나별 버전"

이 파일을 쓰는 곳은 네 군데입니다.
    1. 사전 질문 생성        질문을 만든 직후 페르소나별 버전까지 함께 만듭니다   → add_versions()
    2. 질문 한 건 재생성      새 질문의 페르소나별 버전을 함께 만듭니다          → add_versions()
    3. 꼬리질문 한 건 재생성   새 꼬리질문의 페르소나별 버전을 함께 만듭니다       → rewrite_for_all_personas()
    4. 페르소나 적용 엔드포인트 (POST /new_grad/persona_questions, POST /experienced/persona_questions)
                            기본 질문은 그대로 두고 페르소나별 버전만 다시 만듭니다  → 이 파일 아래쪽의 그래프

페르소나는 pk를 받지 않고, 백엔드의 페르소나 목록 조회로 받은 전체에 대해 만듭니다.
면접 유형(인성/직무)에 따라 달라지는 페르소나 기준은 프롬프트(persona_question)에 적습니다.
그래서 프롬프트에 면접 유형(interview_type)을 넘기고, 프롬프트도 생성 기준 키로 고릅니다.

LLM 호출 수 = 페르소나 수  (페르소나 하나당 1회, 동시에 실행. 넘겨받은 질문 전체를 한 번에 다시 씁니다)
한 페르소나가 실패해도 다른 페르소나의 결과는 그대로 씁니다. 실패한 페르소나는 persona_statuses 에 FAILED 로 남습니다.
"""

import asyncio
from dataclasses import dataclass, field
from typing import TypedDict

from langgraph.graph import END, START, StateGraph

from app.dsagent import backend, llm
from app.dsagent.domain import ApplicantType, GenerationKey, make_key
from app.dsagent.errors import AgentError, DomainError
from app.dsagent.schemas.api import (
    GeneratedQuestion,
    PersonaQuestionItem,
    PersonaQuestionsRequest,
    PersonaQuestionsResponse,
    PersonaStatus,
    PersonaVersion,
)
from app.dsagent.schemas.backend_data import Persona
from app.dsagent.schemas.llm_output import PersonaOutput, PersonaQuestionDraft

MAX_ATTEMPTS = 2  # 페르소나 하나당 시도 횟수

# ---------------------------------------------------------------------------
# 핵심: 질문 목록을 모든 페르소나의 말투로 다시 쓰기
# ---------------------------------------------------------------------------


@dataclass
class SourceQuestion:
    """다시 쓸 원본 질문 한 건 (프롬프트에 들어가는 모양)"""

    question_id: str  # 원본을 가리키는 값. 저장된 질문이면 질문 pk, 방금 만든 질문이면 순서("1", "2", ...)
    question: str
    follow_ups: list[str] = field(default_factory=list)


@dataclass
class PersonaRun:
    """페르소나 하나에 대한 실행 결과"""

    persona: Persona
    drafts: list[PersonaQuestionDraft] | None = None  # 원본과 같은 순서. 실패하면 None
    error: str | None = None  # 실패 이유

    @property
    def ok(self) -> bool:
        return self.drafts is not None

    def status(self) -> PersonaStatus:
        return PersonaStatus(
            persona_id=self.persona.persona_id,
            persona_name=self.persona.name,
            status="OK" if self.ok else "FAILED",
            error=self.error,
        )


async def rewrite_for_all_personas(
    key: GenerationKey, personas: list[Persona], sources: list[SourceQuestion]
) -> list[PersonaRun]:
    """원본 질문들을 페르소나마다 다시 씁니다. 결과는 페르소나 목록의 순서와 같습니다."""
    if not personas or not sources:
        return []
    return list(await asyncio.gather(*(rewrite_for_one_persona(key, persona, sources) for persona in personas)))


async def rewrite_for_one_persona(key: GenerationKey, persona: Persona, sources: list[SourceQuestion]) -> PersonaRun:
    """페르소나 하나의 말투로 원본 질문 전체를 다시 씁니다. (prompts/persona_question/)

    결과의 질문 개수·순서와 꼬리질문 개수가 원본과 같은지 코드로 확인하고,
    다르면 한 번 더 시도한 뒤 이 페르소나만 실패로 표시합니다.
    """
    error = ""
    for _ in range(MAX_ATTEMPTS):
        try:
            output = await llm.generate(
                "persona_question",
                PersonaOutput,
                key=key,
                persona=persona,
                questions=sources,
                interview_type=key.interview_type.value,  # 프롬프트가 인성/직무 기준을 나눠 적을 때 씁니다
            )
        except AgentError as llm_error:
            if llm_error.code == "LLM_NOT_CONFIGURED":
                raise  # 접속 정보가 없는 것은 이 페르소나만의 실패가 아니므로, 요청 전체를 오류로 알립니다
            error = llm_error.message
            continue

        error = find_problem(output.items, sources)
        if not error:
            return PersonaRun(persona=persona, drafts=output.items)

    return PersonaRun(persona=persona, error=error)


def find_problem(drafts: list[PersonaQuestionDraft], sources: list[SourceQuestion]) -> str:
    """LLM 결과가 원본 질문과 짝이 맞는지 확인합니다. 문제가 없으면 빈 문자열."""
    expected_ids = [source.question_id for source in sources]
    actual_ids = [draft.question_id for draft in drafts]
    if actual_ids != expected_ids:
        return f"질문 id의 개수 또는 순서가 다릅니다: 원본={expected_ids}, 결과={actual_ids}"

    for draft, source in zip(drafts, sources):
        if not draft.question.strip():
            return f"빈 질문이 있습니다: {draft.question_id}"
        if len(draft.follow_ups) != len(source.follow_ups):
            return f"꼬리질문 개수가 다릅니다: {draft.question_id}"
        if any(not text.strip() for text in draft.follow_ups):
            return f"빈 꼬리질문이 있습니다: {draft.question_id}"
    return ""


def versions_of(runs: list[PersonaRun], index: int) -> list[PersonaVersion]:
    """원본의 index 번째 질문에 대한 페르소나별 버전을 모읍니다. (성공한 페르소나만)"""
    versions = []
    for run in runs:
        if run.ok:
            draft = run.drafts[index]
            versions.append(
                PersonaVersion(
                    persona_id=run.persona.persona_id,
                    persona_name=run.persona.name,
                    question=draft.question.strip(),
                    follow_ups=[text.strip() for text in draft.follow_ups],
                )
            )
    return versions


async def add_versions(
    key: GenerationKey, personas: list[Persona], questions: list[GeneratedQuestion]
) -> tuple[list[GeneratedQuestion], list[PersonaStatus]]:
    """방금 만든 질문들에 페르소나별 버전을 붙여 돌려줍니다. (사전 질문 생성, 질문 재생성이 씁니다)

    돌려주는 값: (persona_versions 가 채워진 질문 목록, 페르소나별 생성 결과)
    방금 만든 질문에는 아직 pk가 없으므로, 프롬프트에는 순서(order)를 원본을 가리키는 값으로 넣습니다.
    """
    sources = [
        SourceQuestion(question_id=str(question.order), question=question.question, follow_ups=question.follow_ups)
        for question in questions
    ]
    runs = await rewrite_for_all_personas(key, personas, sources)

    with_versions = [
        question.model_copy(update={"persona_versions": versions_of(runs, index)})
        for index, question in enumerate(questions)
    ]
    return with_versions, [run.status() for run in runs]


# ---------------------------------------------------------------------------
# 페르소나 적용 엔드포인트의 그래프
#
#     ① load_personas ─> ② apply_personas ─> 끝
#
#     ① load_personas    페르소나 목록 조회 API. 기존 질문은 요청 본문으로 받았으므로 조회하지 않습니다.
#     ② apply_personas   페르소나 정보 + 질문 정보 + 면접 유형 + 페르소나 질문 생성 프롬프트
# ---------------------------------------------------------------------------


class State(TypedDict, total=False):
    # 입력
    key: GenerationKey
    sources: list[SourceQuestion]  # 요청 본문의 기존 질문
    # ① load_personas 가 채움
    personas: list[Persona]
    # ② apply_personas 가 채움
    runs: list[PersonaRun]


async def load_personas(state: State) -> State:
    """① 등록된 페르소나 전체를 백엔드에서 불러옵니다."""
    personas = await backend.get_personas()
    if not personas:
        raise DomainError("등록된 페르소나가 없습니다", code="NO_PERSONAS")
    return {"personas": personas}


async def apply_personas(state: State) -> State:
    """② 기존 질문 전체를 페르소나마다 다시 씁니다."""
    runs = await rewrite_for_all_personas(state["key"], state["personas"], state["sources"])
    return {"runs": runs}


builder = StateGraph(State)
builder.add_node("load_personas", load_personas)
builder.add_node("apply_personas", apply_personas)

builder.add_edge(START, "load_personas")
builder.add_edge("load_personas", "apply_personas")
builder.add_edge("apply_personas", END)

graph = builder.compile()


async def run(applicant_type: ApplicantType, body: PersonaQuestionsRequest) -> PersonaQuestionsResponse:
    """엔드포인트가 부르는 함수."""
    key = make_key(applicant_type, body.detail_type, body.interview_type)
    sources = [
        SourceQuestion(
            question_id=question.question_id,
            question=question.question,
            follow_ups=[follow_up.text for follow_up in question.follow_ups],
        )
        for question in body.questions
    ]
    state = await graph.ainvoke({"key": key, "sources": sources})
    runs = state["runs"]

    return PersonaQuestionsResponse(
        applicant_id=body.applicant_id,
        interview_type=body.interview_type,
        generation_key=key,
        questions=[
            PersonaQuestionItem(
                question_id=question.question_id, order=question.order, persona_versions=versions_of(runs, index)
            )
            for index, question in enumerate(body.questions)
        ],
        persona_statuses=[run.status() for run in runs],
    )

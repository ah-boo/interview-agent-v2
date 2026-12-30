"""경력 평가 리포트 그래프   (엔드포인트: POST /experienced/evaluation_report, 면접 후)

만드는 것:  인터뷰 평가 리포트 (항목별 서술 + 검증 내용 확인 결과)

흐름
    ① load_data ─> ② transcribe ─> ③ split_speakers ─> ④ write_report ─> 끝

    ① load_data        면접 기록, 리포트 생성 지침(DB), 사전 리포트를 불러옵니다
    ② transcribe       면접 전체 음성을 Whisper로 다시 받아 적습니다
    ③ split_speakers   받아 적은 글을 면접위원·지원자의 말로 다시 나눕니다 (LLM)
    ④ write_report     대화 + 사전 리포트 + 물은 질문 + 리포트 생성 지침으로 리포트를 씁니다 (LLM)

면접 중에 받아 적은 내용은 쓰지 않습니다. 정확도를 위해 전체 음성을 다시 받아 적은 내용으로만 만듭니다.
점수·등급·합격 여부는 쓰지 않습니다. (프롬프트와 리포트 생성 지침으로 고정)
"""

import asyncio
from typing import TypedDict

from langgraph.graph import END, START, StateGraph

from app import backend, llm, stt
from app.config import settings
from app.domain import ApplicantType, GenerationKey, make_key
from app.errors import DomainError, GenerationError
from app.live import audio
from app.schemas.api import DialogueTurn, EvaluationReport
from app.schemas.backend_data import ReportContext, ReportGuideline, StoredPreReport
from app.schemas.llm_output import DiarizeOutput, ReportOutput

STT_CHUNK_SEC = 60  # 전체 음성을 이 길이(초)로 잘라서 받아 적습니다
SPLIT_CHUNK_CHARS = 3000  # 받아 적은 글을 이 글자 수로 잘라서 화자를 나눕니다


class State(TypedDict, total=False):
    # 입력
    interview_id: str
    # ① load_data 가 채움
    context: ReportContext
    key: GenerationKey
    guideline: ReportGuideline
    pre_report: StoredPreReport
    # ② transcribe 가 채움
    transcript: str
    # ③ split_speakers 가 채움
    dialogue: list[DialogueTurn]
    # ④ write_report 가 채움
    report: EvaluationReport


# ---------------------------------------------------------------------------
# 단계(노드)
# ---------------------------------------------------------------------------


async def load_data(state: State) -> State:
    """① 필요한 데이터를 백엔드에서 불러옵니다."""
    interview_id = state["interview_id"]

    # 면접 기록에 지원자 pk, 상세 유형, 면접 유형이 함께 들어 있습니다. (백엔드가 판단해서 줍니다)
    context = await backend.get_report_context(interview_id)
    key = make_key(ApplicantType.EXPERIENCED, context.detail_type, context.interview_type)

    if not audio.has_audio(interview_id):
        raise DomainError(f"면접 음성이 없습니다: {interview_id}", code="AUDIO_NOT_FOUND", status_code=409)

    guideline, pre_report = await asyncio.gather(
        backend.get_report_guideline(key),
        backend.get_pre_report(ApplicantType.EXPERIENCED, context.applicant_id, context.interview_type),
    )
    return {"context": context, "key": key, "guideline": guideline, "pre_report": pre_report}


async def transcribe(state: State) -> State:
    """② 면접 전체 음성을 다시 받아 적습니다."""
    pcm = await asyncio.to_thread(audio.load_all, state["interview_id"])  # 큰 파일 읽기는 별도 스레드에서
    chunk_bytes = STT_CHUNK_SEC * settings.audio_sample_rate * 2  # 60초 분량의 바이트 수

    texts = []
    for start in range(0, len(pcm), chunk_bytes):
        text = await stt.transcribe(pcm[start : start + chunk_bytes])
        if text:
            texts.append(text)

    if not texts:
        raise GenerationError("받아 적은 내용이 없습니다", code="EMPTY_TRANSCRIPT")
    return {"transcript": "\n".join(texts)}


async def split_speakers(state: State) -> State:
    """③ 화자를 다시 나눕니다. 글이 길면 잘라서 여러 번 호출합니다. (prompts/report_diarize/)"""
    turns: list[DialogueTurn] = []
    for chunk in split_text(state["transcript"], SPLIT_CHUNK_CHARS):
        output = await llm.generate(
            "report_diarize",
            DiarizeOutput,
            key=state["key"],
            transcript=chunk,
            speaker_fixes=state["context"].speaker_fixes,  # 면접 중 사람이 고친 화자 (참고용)
            asked_questions=state["context"].asked_questions,  # 실제로 물은 질문 (참고용)
        )
        turns.extend(output.turns)
    return {"dialogue": merge_same_speaker(turns)}


async def write_report(state: State) -> State:
    """④ 리포트를 씁니다. (prompts/evaluation_report/)"""
    context = state["context"]
    output = await llm.generate(
        "evaluation_report",
        ReportOutput,
        key=state["key"],
        dialogue=state["dialogue"],
        guideline=state["guideline"],
        pre_report=state["pre_report"],
        asked_questions=context.asked_questions,
    )
    report = EvaluationReport(
        interview_id=context.interview_id,
        applicant_id=context.applicant_id,
        interview_type=context.interview_type,
        sections=output.sections,
        verification_results=output.verification_results,
        dialogue=state["dialogue"],
    )
    return {"report": report}


# ---------------------------------------------------------------------------
# 도우미
# ---------------------------------------------------------------------------


def split_text(text: str, max_chars: int) -> list[str]:
    """글을 줄 단위로 묶어 max_chars 를 넘지 않는 덩어리들로 나눕니다."""
    chunks: list[str] = []
    lines: list[str] = []
    size = 0
    for line in text.splitlines():
        if lines and size + len(line) > max_chars:
            chunks.append("\n".join(lines))
            lines, size = [], 0
        lines.append(line)
        size += len(line) + 1
    if lines:
        chunks.append("\n".join(lines))
    return chunks


def merge_same_speaker(turns: list[DialogueTurn]) -> list[DialogueTurn]:
    """같은 사람이 연달아 한 말을 하나로 합칩니다. (덩어리 경계에서 끊긴 말을 잇기 위해)"""
    merged: list[DialogueTurn] = []
    for turn in turns:
        text = turn.text.strip()
        if not text:
            continue
        if merged and merged[-1].speaker == turn.speaker:
            merged[-1] = DialogueTurn(speaker=turn.speaker, text=f"{merged[-1].text} {text}")
        else:
            merged.append(DialogueTurn(speaker=turn.speaker, text=text))
    return merged


# ---------------------------------------------------------------------------
# 그래프 조립
# ---------------------------------------------------------------------------

builder = StateGraph(State)
builder.add_node("load_data", load_data)
builder.add_node("transcribe", transcribe)
builder.add_node("split_speakers", split_speakers)
builder.add_node("write_report", write_report)

builder.add_edge(START, "load_data")
builder.add_edge("load_data", "transcribe")
builder.add_edge("transcribe", "split_speakers")
builder.add_edge("split_speakers", "write_report")
builder.add_edge("write_report", END)

graph = builder.compile()


# ---------------------------------------------------------------------------
# 엔드포인트가 부르는 함수
# ---------------------------------------------------------------------------


async def run(interview_id: str) -> EvaluationReport:
    state = await graph.ainvoke({"interview_id": interview_id})
    return state["report"]

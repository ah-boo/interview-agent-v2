"""면접 방: 면접 하나의 실시간 처리 상태를 들고 있는 객체. (경력만)

음성이 들어오면 아래 순서로 처리합니다.

    음성 조각 ─> 파일에 보관 ─> 발화 구간으로 자르기 ─> (구간마다)
        ① Whisper로 받아 적기
        ② 문장 다듬기 + 화자 나누기                          ┐ app/graphs/experienced/live_turn.py
        ③ 면접위원의 말이면: 어떤 질문인지 감지               ┘
        ④ 지원자의 말이면: 답변으로 모아 두고, 조용해지면 꼬리질문 추천
        ⑤ 결과를 화면에 보내고(WebSocket 이벤트) 백엔드에 저장

화면에 보내는 이벤트의 이름과 필드는 12월 14일 「에이전트 흐름도 및 아키텍처」의 규약을 따릅니다.

주의: 방 상태는 이 프로세스의 메모리에만 있습니다. 서버 프로세스(워커)를 여러 개 띄우면
     같은 면접의 연결이 서로 다른 프로세스로 갈 수 있으니, 워커는 1개로 띄우세요.
"""

import asyncio
import logging
import uuid
from dataclasses import dataclass

from fastapi import WebSocket

from app import backend, stt
from app.config import settings
from app.errors import AgentError
from app.domain import ApplicantType, make_key
from app.graphs.experienced import live_turn
from app.live import audio
from app.schemas.backend_data import FollowUpGuideline, LiveContext, Persona, StoredPreReport
from app.schemas.common import Speaker, VerificationItem
from app.schemas.llm_output import DetectOutput

logger = logging.getLogger(__name__)

RECENT_COUNT = 6  # 화자 판단에 참고로 넘기는 직전 발화 수


@dataclass
class Utterance:
    """확정된 발화 한 건"""

    seq: int  # 면접 안에서의 발화 번호 (1부터)
    speaker: Speaker
    speaker_method: str  # 화자를 정한 방법: LLM(자동) / FIXED_ROLE(화자 고정) / MANUAL(사람이 고침)
    raw_text: str  # 받아 적은 그대로
    refined_text: str  # 다듬은 문장
    start_ms: int
    end_ms: int
    matched_question_id: str | None = None  # 감지된 사전 질문 pk

    def to_event(self) -> dict:
        """화면에 보내고 백엔드에 저장하는 모양 (camelCase)"""
        return {
            "type": "transcript.final",
            "seq": self.seq,
            "speaker": self.speaker.value,
            "speakerMethod": self.speaker_method,
            "rawText": self.raw_text,
            "refinedText": self.refined_text,
            "startMs": self.start_ms,
            "endMs": self.end_ms,
            "matchedQuestionId": self.matched_question_id,
            "source": "LIVE",
        }


class LiveRoom:
    def __init__(
        self,
        context: LiveContext,
        key,
        guideline: FollowUpGuideline,
        pre_report: StoredPreReport,
        persona: Persona | None,
    ) -> None:
        # ----- 방을 만들 때 백엔드에서 한 번 불러온 데이터 -----
        self.context = context  # 면접 정보와 사전 질문 목록
        self.key = key  # 생성 기준 키
        self.guideline = guideline  # 꼬리질문 지침 (DB)
        self.pre_report = pre_report  # 사전 리포트 (검증 내용)
        self.persona = persona  # 면접위원이 고른 페르소나

        # ----- 연결 -----
        self.connections: set[WebSocket] = set()  # 이 방에 붙어 있는 화면들
        self.audio_owner: WebSocket | None = None  # 음성을 보내는 단말 (한 방에 하나)
        self.fixed_speaker: Speaker | None = None  # 면접위원이 화자를 고정했으면 그 값

        # ----- 대화 진행 상태 -----
        self.seq = 0  # 마지막 발화 번호
        self.utterances: list[Utterance] = []
        self.asked_question_ids: set[str] = set()  # 이미 물은 사전 질문
        self.suggested_followups: dict[str, str] = {}  # 화면에 떠 있는 추천 꼬리질문 {id: 문장}
        self.current_question_id: str | None = None  # 지금 답하고 있는 질문 (즉석 질문이면 None)
        self.current_question = ""
        self.answer_parts: list[str] = []  # 현재 질문에 대한 지원자 답변 조각들
        self.last_answer_seq = 0

        # ----- 음성 처리 -----
        self.segmenter = audio.Segmenter()
        self.segment_queue: asyncio.Queue = asyncio.Queue()  # 받아 적기를 기다리는 발화 구간
        self.worker = asyncio.create_task(self._process_segments_forever())  # 구간을 순서대로 처리하는 작업
        self.followup_timer: asyncio.Task | None = None  # "조용해지면 꼬리질문 추천" 타이머

    @property
    def interview_id(self) -> str:
        return self.context.interview_id

    # -----------------------------------------------------------------------
    # 화면으로 이벤트 보내기
    # -----------------------------------------------------------------------

    async def broadcast(self, event: dict) -> None:
        """이 방에 붙어 있는 모든 화면에 이벤트를 보냅니다."""
        for websocket in list(self.connections):
            try:
                await websocket.send_json(event)
            except Exception:  # 이미 끊긴 화면이면 그냥 넘어갑니다
                pass

    async def send_error(self, error: AgentError) -> None:
        await self.broadcast({"type": "error", "code": error.code, "message": error.message})

    # -----------------------------------------------------------------------
    # 음성 받기
    # -----------------------------------------------------------------------

    async def feed_audio(self, chunk: bytes) -> None:
        """화면이 보낸 음성 조각을 보관하고, 끝난 발화 구간이 있으면 처리 대기열에 넣습니다."""
        await asyncio.to_thread(audio.save_chunk, self.interview_id, chunk)
        for segment in self.segmenter.feed(chunk):
            self.segment_queue.put_nowait(segment)

    async def _process_segments_forever(self) -> None:
        """대기열의 발화 구간을 하나씩 순서대로 처리합니다. (순서가 바뀌면 대화가 뒤섞이므로 한 번에 하나)"""
        while True:
            pcm, start_ms, end_ms = await self.segment_queue.get()
            try:
                await self._process_segment(pcm, start_ms, end_ms)
            except AgentError as error:
                await self.send_error(error)
            except Exception:  # 한 구간의 실패가 방 전체를 멈추지 않게 합니다
                logger.exception("발화 처리 실패 (면접 %s)", self.interview_id)
                await self.broadcast({"type": "error", "code": "INTERNAL_ERROR", "message": "발화 처리에 실패했습니다"})
            finally:
                self.segment_queue.task_done()

    # -----------------------------------------------------------------------
    # 발화 구간 하나 처리 (이 파일의 핵심)
    # -----------------------------------------------------------------------

    async def _process_segment(self, pcm: bytes, start_ms: int, end_ms: int) -> None:
        # ① 받아 적기
        raw_text = await stt.transcribe(pcm)
        if not raw_text.strip():
            return  # 말이 아니면(잡음) 버립니다

        self.seq += 1
        seq = self.seq
        await self.broadcast({"type": "transcript.partial", "seq": seq, "text": raw_text})

        # ②③ 문장 다듬기 + 화자 나누기, 면접위원의 말이면 질문 감지까지
        recent = [
            {"speaker": utterance.speaker.value, "text": utterance.refined_text}
            for utterance in self.utterances[-RECENT_COUNT:]
        ]
        refined, detection = await live_turn.process_utterance(
            self.key, raw_text, self.fixed_speaker, recent, self._candidate_questions()
        )

        utterance = Utterance(
            seq=seq,
            speaker=refined.speaker,
            speaker_method="FIXED_ROLE" if self.fixed_speaker else "LLM",
            raw_text=raw_text,
            refined_text=refined.refined_text,
            start_ms=start_ms,
            end_ms=end_ms,
        )
        self.utterances.append(utterance)

        if utterance.speaker == Speaker.INTERVIEWER:
            # ③ 면접위원의 말: 질문 감지 결과를 반영
            await self._apply_detection(utterance, detection)
        else:
            # ④ 지원자의 말: 답변으로 모아 두고 타이머를 다시 맞춥니다
            self.answer_parts.append(utterance.refined_text)
            self.last_answer_seq = seq
            self._restart_followup_timer()

        # ⑤ 화면에 보내고 백엔드에 저장
        await self.broadcast(utterance.to_event())
        await self._save_to_backend(backend.save_utterance(self.interview_id, utterance.to_event()))

    # -----------------------------------------------------------------------
    # 질문 감지
    # -----------------------------------------------------------------------

    def _candidate_questions(self) -> list[dict]:
        """감지 후보: 아직 묻지 않은 사전 질문 + 화면에 떠 있는 추천 꼬리질문"""
        candidates = [
            {"id": question.question_id, "text": question.question, "kind": "PREPARED"}
            for question in self.context.questions
            if question.question_id not in self.asked_question_ids
        ]
        for followup_id, text in self.suggested_followups.items():
            candidates.append({"id": followup_id, "text": text, "kind": "FOLLOW_UP"})
        return candidates

    async def _apply_detection(self, utterance: Utterance, detection: DetectOutput | None) -> None:
        """질문 감지 결과에 따라 '현재 질문'을 바꾸고 화면에 알립니다."""
        if detection is None or not detection.is_question:
            return  # "네, 알겠습니다" 같은 진행 발언이면 아무것도 하지 않습니다

        matched_id = detection.matched_id
        confidence = detection.confidence

        # (가) 확신도 높음 → 자동 처리
        if matched_id and confidence >= settings.detect_auto_threshold:
            if matched_id in self.suggested_followups:
                # 추천 꼬리질문을 말로 물었음 → 그 꼬리질문이 현재 질문이 됩니다
                followup_text = self.suggested_followups.pop(matched_id)
                self._set_current_question(None, followup_text)
                await self.broadcast(
                    {"type": "followup.matched", "seq": utterance.seq, "id": matched_id, "similarity": confidence}
                )
            else:
                # 사전 질문을 물었음 → '물었음' 처리
                utterance.matched_question_id = matched_id
                self.mark_question_asked(matched_id)
                await self.broadcast(
                    {"type": "question.matched", "seq": utterance.seq, "questionId": matched_id, "similarity": confidence}
                )

        # (나) 애매함 → 화면에서 "이 질문을 하셨나요?" 확인. 맞으면 화면이 question.asked 를 보냅니다.
        elif matched_id and confidence >= settings.detect_confirm_threshold:
            self._set_current_question(None, utterance.refined_text)
            await self.broadcast(
                {"type": "question.candidate", "seq": utterance.seq, "questionId": matched_id, "similarity": confidence}
            )

        # (다) 맞는 후보 없음 → 즉석 질문. 이 발화 자체를 현재 질문으로 씁니다.
        else:
            self._set_current_question(None, utterance.refined_text)
            await self.broadcast({"type": "question.impromptu", "seq": utterance.seq, "text": utterance.refined_text})

    def _set_current_question(self, question_id: str | None, text: str) -> None:
        """현재 질문을 바꿉니다. 새 질문이 시작됐으니 모아 둔 답변과 타이머를 비웁니다."""
        self.current_question_id = question_id
        self.current_question = text
        self.answer_parts.clear()
        self._cancel_followup_timer()

    def mark_question_asked(self, question_id: str) -> None:
        """사전 질문을 '물었음'으로 표시하고 현재 질문으로 잡습니다. (자동 감지 또는 화면에서 직접 표시)"""
        for question in self.context.questions:
            if question.question_id == question_id:
                self.asked_question_ids.add(question_id)
                self._set_current_question(question_id, question.question)
                return

    # -----------------------------------------------------------------------
    # 꼬리질문 추천
    # -----------------------------------------------------------------------

    def _cancel_followup_timer(self) -> None:
        if self.followup_timer:
            self.followup_timer.cancel()
            self.followup_timer = None

    def _restart_followup_timer(self) -> None:
        """지원자가 말할 때마다 타이머를 다시 맞춥니다. 말이 이어지는 동안에는 추천하지 않기 위해서입니다."""
        self._cancel_followup_timer()
        self.followup_timer = asyncio.create_task(self._recommend_after_silence())

    async def _recommend_after_silence(self) -> None:
        await asyncio.sleep(settings.followup_debounce_sec)  # 이 시간 동안 새 발화가 없으면 답변이 끝난 것으로 봅니다
        self.followup_timer = None
        try:
            await self.recommend_followups(requested_by_user=False)
        except AgentError as error:
            await self.send_error(error)

    async def recommend_followups(self, *, requested_by_user: bool) -> None:
        """꼬리질문을 추천해 화면에 보냅니다.

        requested_by_user=True : 면접위원이 화면에서 직접 요청 (답변이 짧아도 추천)
        requested_by_user=False: 지원자 답변 뒤 자동 추천
        """
        answer = " ".join(self.answer_parts).strip()

        if not self.current_question or not answer:
            if requested_by_user:
                await self.broadcast({"type": "error", "code": "NO_CONTEXT", "message": "현재 질문이나 답변이 아직 없습니다"})
            return
        if not requested_by_user and len(answer) < settings.followup_min_answer_chars:
            return  # 답변이 너무 짧으면 자동 추천은 하지 않습니다

        drafts = await live_turn.recommend_followups(
            self.key,
            self.current_question,
            answer,
            self._verification_items_for_current_question(),
            self.guideline,
            self.persona,
        )
        if not drafts:
            return

        items = []
        for draft in drafts:
            followup_id = f"F-{uuid.uuid4().hex[:12]}"
            self.suggested_followups[followup_id] = draft.text  # 말로 물었을 때 감지할 수 있게 기억해 둡니다
            items.append(
                {
                    "id": followup_id,
                    "text": draft.text,
                    "rationale": draft.rationale,
                    "origin": "LIVE",
                    "questionId": self.current_question_id,
                }
            )

        payload = {"basedOnSeq": self.last_answer_seq, "items": items}
        await self.broadcast({"type": "followup.suggested", **payload})
        await self._save_to_backend(backend.save_follow_ups(self.interview_id, payload))

    def _verification_items_for_current_question(self) -> list[VerificationItem]:
        """현재 질문과 같은 질문 유형의 검증 내용을 고릅니다. 없으면 전체를 넘깁니다."""
        all_items = self.pre_report.verification_items
        for question in self.context.questions:
            if question.question_id == self.current_question_id and question.question_type_code:
                linked = [item for item in all_items if item.question_type_code == question.question_type_code]
                if linked:
                    return linked
        return all_items

    # -----------------------------------------------------------------------
    # 화자 정정 (면접위원이 화면에서 고침)
    # -----------------------------------------------------------------------

    async def fix_speaker(self, seq: int, speaker: Speaker) -> None:
        for utterance in self.utterances:
            if utterance.seq == seq:
                utterance.speaker = speaker
                utterance.speaker_method = "MANUAL"
                await self.broadcast(
                    {"type": "transcript.updated", "seq": seq, "speaker": speaker.value, "speakerMethod": "MANUAL"}
                )
                # 같은 seq 로 다시 저장 → 백엔드가 덮어씁니다
                await self._save_to_backend(backend.save_utterance(self.interview_id, utterance.to_event()))
                return

    # -----------------------------------------------------------------------
    # 기타
    # -----------------------------------------------------------------------

    async def _save_to_backend(self, save_call) -> None:
        """백엔드 저장이 실패해도 실시간 처리는 계속합니다. (기록만 남김)"""
        try:
            await save_call
        except AgentError as error:
            logger.warning("백엔드 저장 실패 (면접 %s): %s", self.interview_id, error.message)

    async def close(self) -> None:
        """방을 닫습니다. 처리 중이던 발화를 마저 끝낸 뒤 작업들을 멈춥니다."""
        for segment in self.segmenter.flush():
            self.segment_queue.put_nowait(segment)
        await self.segment_queue.join()  # 대기열이 빌 때까지 기다림
        self.worker.cancel()
        self._cancel_followup_timer()


# ---------------------------------------------------------------------------
# 방 목록: 면접 pk → 방
# ---------------------------------------------------------------------------

_rooms: dict[str, LiveRoom] = {}
_rooms_lock: asyncio.Lock | None = None  # 두 화면이 동시에 붙을 때 방이 두 개 생기지 않게 합니다


async def get_or_create_room(interview_id: str) -> LiveRoom:
    """방이 있으면 그 방을, 없으면 백엔드에서 필요한 데이터를 불러와 새로 만듭니다."""
    global _rooms_lock
    if _rooms_lock is None:
        _rooms_lock = asyncio.Lock()

    async with _rooms_lock:
        if interview_id in _rooms:
            return _rooms[interview_id]

        # 면접 방 컨텍스트에 지원자 pk, 상세 유형, 면접 유형, 사전 질문이 함께 들어 있습니다.
        context = await backend.get_live_context(interview_id)
        key = make_key(ApplicantType.EXPERIENCED, context.detail_type, context.interview_type)

        guideline, pre_report = await asyncio.gather(
            backend.get_follow_up_guideline(key),
            backend.get_pre_report(ApplicantType.EXPERIENCED, context.applicant_id, context.interview_type),
        )
        persona = await backend.get_persona(context.persona_id) if context.persona_id else None

        room = LiveRoom(context, key, guideline, pre_report, persona)
        _rooms[interview_id] = room
        return room


async def leave_room(room: LiveRoom, websocket: WebSocket) -> None:
    """화면 하나가 나갑니다. 마지막 화면이 나가면 방을 닫습니다."""
    room.connections.discard(websocket)
    if room.audio_owner is websocket:
        room.audio_owner = None
    if not room.connections:
        _rooms.pop(room.interview_id, None)
        await room.close()

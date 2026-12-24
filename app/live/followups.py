"""꼬리질문 생성 시점 관리.

준비된 질문이 물어지면 그 질문의 숨겨 둔 예상 꼬리 질문을 모델 없이 바로 추천한다(PREPARED).
면접위원이 지금 묻고 있는 질문("지금 질문")을 기억해, 그 질문과 같은 유형의 확인할 점을 입력에 넣는다.
지원자 발화가 확정되고 `followup_debounce_s` 동안 새 말소리가 없으면 "답이 끝났다"고 보고 꼬리질문을 만든다.
면접관이 `followup.request`를 보내면 기다리지 않고 바로 만든다. 한 방에서 동시에 하나만 만든다.
"""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from app.graphs.followup import admin_settings
from app.matching.matcher import KIND_FOLLOWUP, MatchCandidate
from app.schemas import ws as events
from app.schemas.backend import ContextQuestion, FollowUpItem, FollowUpsRequest, RoomContext
from app.schemas.common import FollowUpOrigin, Speaker
from app.speaker.rules import asks

if TYPE_CHECKING:
    from app.live.deps import Utterance
    from app.live.session import RoomSession

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class CurrentQuestion:
    """면접위원이 지금 묻고 있는 질문. category 는 준비된 질문의 질문 유형 이름(모르면 빈 글)."""

    text: str
    category: str = ""


def current_after(current: CurrentQuestion | None, text: str,
                  question: ContextQuestion | None = None) -> CurrentQuestion | None:
    """면접위원의 말 text 뒤의 지금 질문. question 은 그 말이 물은 준비된 질문(말로 맞았거나 화면에서 눌렀다).

    준비된 질문이 아니어도 묻는 말이면 그 말이 지금 질문이다(즉석 질문). 묻는 말이 아니면("네 알겠습니다") 그대로 둔다.
    """
    if question is not None:
        return CurrentQuestion(question.text, question.category)
    return CurrentQuestion(text.strip()) if asks(text) else current


def answer_chars(utterances: dict[int, "Utterance"], seq: int) -> int:
    """seq에서 거슬러 올라가며 이어진 지원자 발화의 글자 수."""
    total = 0
    for s in sorted((q for q in utterances if q <= seq), reverse=True):
        if utterances[s].speaker != Speaker.CANDIDATE.value:
            break
        total += len(utterances[s].refined_text)
    return total


def followup_inputs(utterances: dict[int, "Utterance"], seq: int, context: RoomContext,
                    limit: int, current: CurrentQuestion | None = None) -> dict[str, Any]:
    """seq 까지의 대화로 꼬리 질문 그래프에 넣을 값을 만든다. 면접 방과 scripts/eval_followup.py 가 함께 쓴다."""
    seqs = sorted(q for q in utterances if q <= seq)[-limit:]
    qa = [{"seq": q, "speaker": utterances[q].speaker, "text": utterances[q].refined_text} for q in seqs]
    # 다시 내지 않을 질문: 면접위원 목록의 질문은 아직 묻지 않은 것도 넣는다(숨겨 둔 예상 꼬리 질문까지).
    # 물은 것만 넣었더니 곧 물을 준비된 질문과 같은 추천이 나왔다(2026-12-24 방 하나를 돌려 본 결과)
    asked = [t for q in context.questions for t in (q.text, *(f.text for f in q.follow_ups))]
    asked += [u.refined_text for u in utterances.values() if u.speaker == Speaker.INTERVIEWER.value][-20:]
    # 관리자가 정한 지침·금지 질문·한 번에 추천하는 수(방 정보의 followUp). 없으면 설정 없이 만든다
    config = context.follow_up
    admin = admin_settings(config.prompt, config.ban, config.count) if config is not None else None
    # 이 면접에 적용되는 페르소나(방 정보의 persona). 없으면 표현을 바꾸지 않는다
    persona = context.persona.to_wire() if context.persona is not None else None
    # 확인할 점: 지금 질문의 질문 유형을 알면 그 유형의 것만, 모르거나 그 유형의 것이 없으면 모두
    points = [p.to_wire() for p in context.check_points]
    if current is not None and current.category:
        points = [p for p in points if p["questionTypeName"] == current.category] or points
    return {"qa": qa, "candidate_brief": context.candidate_brief, "asked": asked, "admin": admin,
            "persona": persona, "job_title": context.job_title,
            "current_question": current.text if current is not None else "", "check_points": points}


class FollowUpScheduler:
    def __init__(self, session: "RoomSession") -> None:
        self.s = session
        self._timer: asyncio.Task | None = None
        self._running: asyncio.Task | None = None
        self._explicit = False  # 지금 만드는 것이 면접위원이 직접 청한 것인가(followup.request)
        self.current: CurrentQuestion | None = None  # 지금 질문
        self._heard: tuple[int, CurrentQuestion | None] | None = None  # 마지막 답의 번호와, 그 답을 들을 때의 지금 질문
        self.suggested: list[str] = []
        self.matched: set[str] = set()  # 면접관이 말로 물은 꼬리질문의 id(followup.matched를 한 번만 내기 위해)
        self.prepared_sent: set[int | str] = set()  # 이미 추천한 예상 꼬리 질문의 id(한 방에서 한 번만)
        self._counts: dict[int, int] = {}

    def cancel(self) -> None:
        for task in (self._timer, self._running):
            if task is not None and not task.done():
                task.cancel()
        self._timer = self._running = None

    def speech_started(self) -> None:
        """새 말소리가 들리면 대기 중인 타이머를 물린다(답이 이어지는 중일 수 있다)."""
        if self._timer is not None and not self._timer.done():
            self._timer.cancel()
            self._timer = None

    def on_final(self, utt: "Utterance") -> None:
        self.speech_started()
        if utt.speaker == Speaker.CANDIDATE.value:
            self._heard = (utt.seq, self.current)
            self._timer = asyncio.create_task(self._debounced(utt.seq))

    def now_asking(self, text: str = "", question_id: Any = None, *, follow_up: bool = False) -> None:
        """면접위원이 물은 것으로 지금 질문을 바꾼다. text 는 말로 물었을 때의 그 말(화면에서 눌렀으면 빈 글).

        follow_up 이면 text 는 말로 물은 추천 꼬리 질문이다: 앞 질문에 이어 묻는 것이라 질문 유형을 물려받는다.
        채택해 목록에 오른 꼬리 질문(source 가 FOLLOW_UP)도 같다: 그 category 는 질문 유형 이름이 아니다.
        """
        before = self.current
        question = None if follow_up else next((q for q in self.s.context.questions if q.id == question_id), None)
        if follow_up or (question is not None and question.source == "FOLLOW_UP"):
            self.current = CurrentQuestion(question.text if question else text, before.category if before else "")
        else:
            self.current = current_after(before, text, question)
        # 답을 듣고 나서 화면에서 누른 것: 말로 물은 것이 준비된 질문과 맞지 않았던 답이면 그 답의 질문으로 본다.
        # 그 답이 이미 준비된 질문의 답이면(질문 유형을 안다) 다음 질문을 누른 것이라 그 답은 그대로 둔다
        heard = self._heard
        if not text and question is not None and heard and heard[1] is before and not (before and before.category):
            self._heard = (heard[0], self.current)
        # 말로 다음 질문을 시작했다: 지난 답으로 만들던 것은 그만둔다(늦게 나와 봐야 지난 이야기고, LLM 줄만 잡는다).
        # 화면에서 누른 것은 답을 듣고 나서 누를 수도 있어 그만두지 않는다. 직접 청한 것도 둔다
        if text and self.current is not before and not self._explicit and self._running is not None \
                and not self._running.done():
            self._running.cancel()

    async def suggest_prepared(self, question_id: int | str, seq: int) -> None:
        """준비된 질문이 물어졌다: 그 질문의 숨겨 둔 예상 꼬리 질문을 모델을 부르지 않고 추천한다(API 명세 3.2).

        id 는 `p-<예상 꼬리 질문 id>` 로 늘 같다(다시 켜져 또 보내도 받는 쪽이 같은 것으로 안다). 관리자의 추천 수는 걸지 않는다.
        """
        s = self.s
        question = next((q for q in s.context.questions if q.id == question_id), None)
        # 면접 전에 만든 글도 모델이 낸 글이다: 내보내기 전에 금지 항목을 본다
        fresh = [f for f in (question.follow_ups if question else [])
                 if f.id not in self.prepared_sent and not s.deps.blind.check_obj(f.text)]
        if not fresh:
            return
        self.prepared_sent.update(f.id for f in fresh)
        origin = FollowUpOrigin.PREPARED.value
        out = [{"id": f"p-{f.id}", "text": f.text, "rationale": "", "origin": origin, "preparedQuestionId": f.id}
               for f in fresh]
        self.suggested += [o["text"] for o in out]  # 답을 듣고 만드는 추천이 같은 질문을 또 내지 않게
        s.matcher.add([MatchCandidate(KIND_FOLLOWUP, o["text"], ref=o["id"]) for o in out])
        # 저장을 먼저 맡긴다: 보내는 중에 그만두게 돼도 화면에 간 추천은 백엔드가 안다(채택은 저장된 것만 된다)
        s.deps.outbox.save_followups(s.room_id, FollowUpsRequest(based_on_seq=seq, items=[
            FollowUpItem(client_id=o["id"], text=o["text"], origin=origin, prepared_question_id=o["preparedQuestionId"])
            for o in out]))
        await s.emit(events.followup_suggested(seq, out))

    def question_for(self, seq: int) -> CurrentQuestion | None:
        """seq 의 답으로 추천을 만들 때의 지금 질문: 그 답을 들을 때의 것이다(그 뒤에 다음 질문으로 넘어갔어도)."""
        return self._heard[1] if self._heard and self._heard[0] == seq else self.current

    def request_now(self) -> None:
        seqs = sorted(self.s.utterances)
        if not seqs:
            return
        answers = [q for q in seqs if self.s.utterances[q].speaker == Speaker.CANDIDATE.value]
        self._start(answers[-1] if answers else seqs[-1], explicit=True)

    async def _debounced(self, seq: int) -> None:
        await asyncio.sleep(self.s.live.followup_debounce_s)
        if self.s.chunker.in_speech or self.s.queue_depth > 0:  # 타이머 자신은 작업자 밖에서 돈다
            return  # 말이 이어지고 있다: 다음 확정 때 다시 잡힌다
        self._start(seq, explicit=False)

    def _start(self, seq: int, *, explicit: bool) -> None:
        if self._running is not None and not self._running.done():
            if not explicit:
                return
            self._running.cancel()
        self._explicit = explicit
        self._running = asyncio.create_task(self._generate(seq, explicit))

    async def _generate(self, seq: int, explicit: bool) -> None:
        s = self.s
        if not explicit and answer_chars(s.utterances, seq) < s.live.followup_min_chars:
            return
        inputs = followup_inputs(s.utterances, seq, s.context, s.live.followup_context_utterances, self.question_for(seq))
        try:
            # 바깥 제한: 자리 · LLM 문(LLM_SERIAL)에서 줄 선 시간까지 넣어 끊는다(몇 분 뒤의 꼬리 질문은 쓸모가 없다)
            items = await asyncio.wait_for(
                s.deps.graphs.followup(**inputs, suggested=self.suggested[-12:],
                                       timeout_s=s.live.followup_timeout_s),
                timeout=s.live.followup_timeout_s + 0.5)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 - 꼬리질문 실패는 전사에 영향을 주지 않는다
            log.warning("room %s 꼬리질문 생성 실패: %r", s.room_id, exc)
            await s.emit(events.error(events.LLM_FAILED, "꼬리질문을 만들지 못했습니다.", True))
            return
        if not items:
            return
        first = self._counts.get(seq, 0) + 1  # 같은 seq로 다시 만들어도 id가 겹치지 않게 번호를 잇는다
        self._counts[seq] = first + len(items) - 1
        origin = FollowUpOrigin.ANSWER.value  # 답을 듣고 만든 것. 미리 만든 것은 suggest_prepared 가 낸다
        out = [{"id": f"f-{seq}-{i}", "text": it.text, "rationale": it.rationale, "origin": origin}
               for i, it in enumerate(items, first)]
        self.suggested += [o["text"] for o in out]
        s.matcher.add([MatchCandidate(KIND_FOLLOWUP, o["text"], ref=o["id"]) for o in out])
        s.deps.outbox.save_followups(s.room_id, FollowUpsRequest(  # 저장을 먼저(위 suggest_prepared 와 같은 까닭)
            based_on_seq=seq, model=s.deps.providers.llm_fast.model or None, items=[FollowUpItem(client_id=o["id"], text=o["text"], rationale=o["rationale"],
                                                  origin=o["origin"]) for o in out]))
        await s.emit(events.followup_suggested(seq, out))

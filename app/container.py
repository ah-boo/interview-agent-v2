"""앱이 쓰는 객체를 한곳에서 조립한다. 테스트는 `Settings`를 바꿔 넣어 새 컨테이너를 만든다."""

from __future__ import annotations

import logging
import uuid
from typing import Any

from app import dsagent
from app.audio.store import AudioStore, EncryptHook, build_audio_store
from app.backend.client import BackendClient, build_backend
from app.backend.outbox import BackendOutbox
from app.blind.filter import BlindFilter
from app.blind.rules import BlindRules
from app.graphs.runner import GraphRunner
from app.live.deps import LiveDeps
from app.live.hub import LocalHub
from app.live.manager import RoomManager
from app.providers.registry import ProviderSet, build_providers
from app.providers.serial import attach_gates
from app.settings import Settings
from app.state.event_bus import EventBus
from app.state.factory import build_redis_client, build_state
from app.state.room_store import RoomStateStore

log = logging.getLogger(__name__)


class Container:
    def __init__(self, settings: Settings | None = None, *, providers: ProviderSet | None = None,
                 backend: BackendClient | None = None, audio_store: AudioStore | None = None,
                 audio_encrypt: EncryptHook | None = None,
                 shared_state: tuple[RoomStateStore, EventBus] | None = None) -> None:
        self.settings = settings or Settings()
        s = self.settings
        self.instance_id = s.server.instance_id or uuid.uuid4().hex[:8]
        self.providers = providers or build_providers(s.providers.providers_file)
        self.blind = BlindFilter(BlindRules.load(s.blind.rules_file), s.blind.mask_text)
        self.graphs = GraphRunner(self.providers, self.blind, dedupe_threshold=s.matching.dedupe_threshold)
        self.backend = backend or build_backend(s.backend, s.security.internal_api_key)
        self.outbox = BackendOutbox(self.backend, s.backend)
        if shared_state is not None:  # 테스트: 여러 인스턴스가 같은 상태·버스를 쓰는 상황을 한 프로세스에서 흉내 낸다
            self.state, self.bus, self._redis = shared_state[0], shared_state[1], None
        else:
            self.state, self.bus, self._redis = build_state(s.state)
        serial = s.providers.llm_serial
        if serial != "off":  # LLM 을 한 번에 하나만(app/providers/serial.py)
            if serial == "redis" and self._redis is None:
                self._redis = build_redis_client(s.state)
            attach_gates([self.providers.llm_fast, self.providers.llm_quality],
                         self._redis if serial == "redis" else None, s.state.key_prefix,
                         per_key=s.providers.llm_serial_per == "key", interval_s=s.providers.llm_min_interval_s)
        # 저장 방식으로 바꿀 때 암호화가 필요하면 audio_encrypt에 bytes -> bytes 함수를 넘긴다
        self.audio_store = audio_store or build_audio_store(s.audio, encrypt=audio_encrypt)
        self.hub = LocalHub(self.bus, s.state.key_prefix)
        self.rooms = RoomManager(LiveDeps(
            settings=s, providers=self.providers, graphs=self.graphs, blind=self.blind, backend=self.backend,
            outbox=self.outbox, state=self.state, bus=self.bus, audio_store=self.audio_store,
            instance_id=self.instance_id))
        dsagent.connect(s, self.providers, self.blind)  # 들여온 새 Agent 코드(신입 사전 리포트 · 질문)

    async def startup(self) -> None:
        p = self.settings.providers
        if p.llm_serial != "off":  # 로그 설정이 끝난 뒤라 여기서 알린다
            log.info("LLM 을 한 번에 하나만 부른다: %s, 줄=%s, 간격=%g초", p.llm_serial, p.llm_serial_per, p.llm_min_interval_s)
        self.outbox.start()
        await self.audio_store.purge_expired()

    async def shutdown(self) -> None:
        await self.rooms.shutdown()
        # 서버를 정상으로 끌 때: 백엔드에 보낼 것(받아 적은 말 · 추천 · 알림)이 남았으면 잠깐 기다린다. 큐는 메모리에만 있어 끄면 사라진다
        if not await self.outbox.drain(10.0):
            log.warning("끄는 동안 백엔드에 보내지 못한 저장이 %d건 남았다(버린다).", self.outbox.pending)
        await self.outbox.stop()
        await self.backend.close()
        await self.bus.close()
        await self.state.close()
        redis: Any = self._redis
        if redis is not None:
            await redis.aclose()

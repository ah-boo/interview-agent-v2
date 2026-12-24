"""백엔드 클라이언트 (API 명세 5장). Agent는 DB에 닿지 않고, 저장은 모두 이 인터페이스로 백엔드에 맡긴다.

- `HttpBackendClient`: 실제 백엔드(`BACKEND_MODE=http`)
- `FakeBackendClient`: 단독 실행·테스트용(`BACKEND_MODE=fake`). context는 데모 데이터, 저장은 메모리와 로그에만
"""

from __future__ import annotations

import logging
from abc import ABC, abstractmethod
from typing import Any

import httpx

from app.demo.data import demo_context
from app.schemas.backend import (
    BackendEvent,
    FollowUpsRequest,
    RefinedTranscriptRequest,
    RoomContext,
    UtterancesRequest,
)
from app.settings import BackendSettings

log = logging.getLogger(__name__)


class BackendError(Exception):
    pass


class BackendClient(ABC):
    @abstractmethod
    async def get_context(self, room_id: str) -> RoomContext:
        ...

    @abstractmethod
    async def save_utterances(self, room_id: str, body: UtterancesRequest) -> None:
        ...

    @abstractmethod
    async def save_followups(self, room_id: str, body: FollowUpsRequest) -> None:
        ...

    @abstractmethod
    async def put_refined_transcript(self, room_id: str, body: RefinedTranscriptRequest) -> None:
        ...

    @abstractmethod
    async def post_event(self, room_id: str, body: BackendEvent) -> None:
        ...

    async def close(self) -> None:  # noqa: B027
        ...


class HttpBackendClient(BackendClient):
    def __init__(self, settings: BackendSettings, internal_key: str,
                 transport: httpx.AsyncBaseTransport | None = None) -> None:
        # 답을 오래 기다리는 것이지 연결을 오래 기다리는 것이 아니다: 백엔드에 붙지 못하면 다른 호출처럼 빨리 실패한다
        self._refined_timeout = httpx.Timeout(settings.refined_timeout_s, connect=settings.timeout_s)
        self._client = httpx.AsyncClient(
            base_url=settings.base_url.rstrip("/") + "/internal/v1", timeout=settings.timeout_s,
            headers={"X-Internal-Key": internal_key}, transport=transport)

    async def _send(self, method: str, path: str, body: Any = None, timeout: httpx.Timeout | None = None) -> httpx.Response:
        try:
            extra: dict[str, Any] = {} if timeout is None else {"timeout": timeout}
            response = await self._client.request(method, path, json=body, **extra)
            response.raise_for_status()
            return response
        except httpx.HTTPError as exc:
            raise BackendError(f"{method} {path} 실패: {exc!r}") from exc

    async def get_context(self, room_id: str) -> RoomContext:
        return RoomContext.model_validate((await self._send("GET", f"/rooms/{room_id}/context")).json())

    async def save_utterances(self, room_id: str, body: UtterancesRequest) -> None:
        await self._send("POST", f"/rooms/{room_id}/utterances", body.to_wire())

    async def save_followups(self, room_id: str, body: FollowUpsRequest) -> None:
        await self._send("POST", f"/rooms/{room_id}/follow-ups", body.to_wire())

    async def put_refined_transcript(self, room_id: str, body: RefinedTranscriptRequest) -> None:
        await self._send("PUT", f"/rooms/{room_id}/refined-transcript", body.to_wire(), self._refined_timeout)

    async def post_event(self, room_id: str, body: BackendEvent) -> None:
        await self._send("POST", f"/rooms/{room_id}/events", body.to_wire())

    async def close(self) -> None:
        await self._client.aclose()


class FakeBackendClient(BackendClient):
    """백엔드 없이 돌릴 때. 받은 요청은 `calls`에 쌓인다(테스트가 들여다본다)."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, str, dict[str, Any]]] = []
        self.context_overrides: dict[int | str, dict[str, Any]] = {}  # 방 ID 는 숫자로 넣어도 된다
        self.fail = False  # True면 저장이 실패한다(재시도 큐 확인용)

    def _record(self, name: str, room_id: str, body: dict[str, Any]) -> None:
        if self.fail:
            raise BackendError(f"fake backend: {name} 실패(설정됨)")
        self.calls.append((name, room_id, body))
        log.info("[fake-backend] %s room=%s %s", name, room_id, str(body)[:200])

    def of(self, name: str, room_id: int | str | None = None) -> list[dict[str, Any]]:
        return [b for n, r, b in self.calls if n == name and (room_id is None or str(r) == str(room_id))]

    async def get_context(self, room_id: str) -> RoomContext:
        if self.fail:
            raise BackendError("fake backend: context 실패(설정됨)")
        override = next((v for k, v in self.context_overrides.items() if str(k) == str(room_id)), {})
        data = demo_context(room_id) | override
        return RoomContext.model_validate(data)

    async def save_utterances(self, room_id: str, body: UtterancesRequest) -> None:
        self._record("utterances", room_id, body.to_wire())

    async def save_followups(self, room_id: str, body: FollowUpsRequest) -> None:
        self._record("follow-ups", room_id, body.to_wire())

    async def put_refined_transcript(self, room_id: str, body: RefinedTranscriptRequest) -> None:
        self._record("refined-transcript", room_id, body.to_wire())

    async def post_event(self, room_id: str, body: BackendEvent) -> None:
        self._record("events", room_id, body.to_wire())


def build_backend(settings: BackendSettings, internal_key: str) -> BackendClient:
    return HttpBackendClient(settings, internal_key) if settings.mode == "http" else FakeBackendClient()

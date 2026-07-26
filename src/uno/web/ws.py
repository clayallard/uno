"""WebSocket push channel for online rooms.

Room mutations run synchronously in FastAPI's threadpool while sockets
live on the event loop, so delivery crosses threads exactly one way: the
:class:`RoomSocketHub` (the service's ``notify`` callback, invoked under
the room lock) hands each connection its own view with
``loop.call_soon_threadsafe`` into a bounded per-connection queue.  A
client that cannot drain its queue is disconnected and resyncs over GET
when it reconnects.  This design is single-process by construction; never
run uvicorn with multiple workers.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import threading
from urllib.parse import urlsplit

from fastapi import WebSocket, WebSocketDisconnect
from starlette.concurrency import run_in_threadpool

from .rooms import RoomAuthError, RoomNotFoundError, RoomService

AUTH_TIMEOUT_SECONDS = 10.0
MAX_CLIENT_MESSAGE_BYTES = 4_096
MAX_QUEUED_MESSAGES = 64
MAX_CONNECTIONS = 200

_POLICY_VIOLATION = 1008
_TRY_AGAIN_LATER = 1013

# Queue sentinel: close the socket without sending anything further.
_CLOSE = object()


class _SocketConnection:
    """One authenticated socket: a token plus a loop-bound message queue."""

    def __init__(
        self,
        code: str,
        token: str,
        loop: asyncio.AbstractEventLoop,
        max_queue: int = MAX_QUEUED_MESSAGES,
    ) -> None:
        self.code = code
        self.token = token
        self.loop = loop
        self.queue: asyncio.Queue[object] = asyncio.Queue(maxsize=max_queue)

    def enqueue_threadsafe(self, message: object) -> None:
        """Deliver from any thread; drop the connection if it is full."""

        try:
            self.loop.call_soon_threadsafe(self._put, message)
        except RuntimeError:
            # The loop is closing; the socket is already on its way out.
            return

    def _put(self, message: object) -> None:
        try:
            self.queue.put_nowait(message)
        except asyncio.QueueFull:
            # The client is too slow to keep its view current; force a
            # reconnect, after which it resyncs with a fresh GET.
            with contextlib.suppress(asyncio.QueueEmpty):
                self.queue.get_nowait()
            with contextlib.suppress(asyncio.QueueFull):
                self.queue.put_nowait(_CLOSE)


class RoomSocketHub:
    """Connection registry and the RoomService broadcast sink."""

    def __init__(self, max_connections: int = MAX_CONNECTIONS) -> None:
        self._lock = threading.Lock()
        self._connections: dict[str, set[_SocketConnection]] = {}
        self._max_connections = max_connections

    def register(self, connection: _SocketConnection) -> bool:
        with self._lock:
            current = sum(
                len(connections) for connections in self._connections.values()
            )
            if current >= self._max_connections:
                return False
            self._connections.setdefault(connection.code, set()).add(connection)
            return True

    def unregister(self, connection: _SocketConnection) -> bool:
        """Drop the connection; True if it was the token's last socket."""

        with self._lock:
            connections = self._connections.get(connection.code)
            if connections is None:
                return True
            connections.discard(connection)
            if not connections:
                del self._connections[connection.code]
                return True
            return not any(
                entry.token == connection.token for entry in connections
            )

    def deliver(
        self,
        code: str,
        messages: dict[str, dict[str, object]] | None,
        reason: str | None = None,
    ) -> None:
        """RoomService ``notify`` callback; runs under the room lock in a
        worker thread, so it only enqueues and never blocks."""

        with self._lock:
            connections = list(self._connections.get(code, ()))
        for connection in connections:
            if messages is None:
                connection.enqueue_threadsafe(
                    {
                        "type": "room_closed",
                        "reason": reason or "closed",
                    }
                )
                connection.enqueue_threadsafe(_CLOSE)
            elif connection.token in messages:
                connection.enqueue_threadsafe(
                    {"type": "view", "view": messages[connection.token]}
                )
            else:
                # The seat no longer exists (kick/leave); tell the client
                # and drop the socket.
                connection.enqueue_threadsafe({"type": "removed"})
                connection.enqueue_threadsafe(_CLOSE)


def _origin_allowed(websocket: WebSocket) -> bool:
    """Same-origin check: browsers always send Origin on WebSockets."""

    origin = websocket.headers.get("origin")
    if origin is None:
        return True
    host = websocket.headers.get("host")
    if not host:
        return False
    try:
        parsed = urlsplit(origin)
    except ValueError:
        return False
    return parsed.scheme in ("http", "https") and parsed.netloc == host


async def room_websocket_endpoint(
    websocket: WebSocket,
    code: str,
    rooms: RoomService,
    hub: RoomSocketHub,
) -> None:
    if not _origin_allowed(websocket):
        await websocket.close(code=_POLICY_VIOLATION)
        return
    await websocket.accept()

    # The token arrives as the first client message rather than a query
    # parameter so it cannot leak into tunnel or proxy logs.
    try:
        raw = await asyncio.wait_for(
            websocket.receive_text(), timeout=AUTH_TIMEOUT_SECONDS
        )
    except (TimeoutError, WebSocketDisconnect):
        await _close_quietly(websocket, _POLICY_VIOLATION)
        return
    token = _parse_auth_token(raw)
    if token is None:
        await websocket.send_json(
            {"type": "auth_error", "detail": "expected an auth message"}
        )
        await _close_quietly(websocket, _POLICY_VIOLATION)
        return

    try:
        view = await run_in_threadpool(rooms.get_view, code, token)
    except (RoomNotFoundError, RoomAuthError) as error:
        await websocket.send_json({"type": "auth_error", "detail": str(error)})
        await _close_quietly(websocket, _POLICY_VIOLATION)
        return

    connection = _SocketConnection(
        view["code"], token, asyncio.get_running_loop()
    )
    # Register before announcing presence: every broadcast from this
    # instant on reaches the queue, so the client never has a view gap.
    if not hub.register(connection):
        await _close_quietly(websocket, _TRY_AGAIN_LATER)
        return
    connection.queue.put_nowait({"type": "auth_ok", "view": view})
    try:
        await run_in_threadpool(
            rooms.mark_connected, connection.code, token, True
        )
        sender = asyncio.create_task(_send_messages(websocket, connection))
        receiver = asyncio.create_task(_receive_messages(websocket))
        done, pending = await asyncio.wait(
            (sender, receiver), return_when=asyncio.FIRST_COMPLETED
        )
        for task in pending:
            task.cancel()
        for task in pending:
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await task
    finally:
        last_socket = hub.unregister(connection)
        if last_socket:
            # The room may have closed or the seat may have been revoked
            # (kick) mid-session; disconnecting is then a no-op. The
            # downgrade is shielded because the server (or a test portal)
            # can cancel this handler mid-cleanup — the seat must never
            # stay marked connected after its socket is gone.
            downgrade = asyncio.ensure_future(
                run_in_threadpool(
                    rooms.mark_connected, connection.code, token, False
                )
            )
            downgrade.add_done_callback(_retrieve_silently)
            with contextlib.suppress(
                asyncio.CancelledError, RoomNotFoundError, RoomAuthError
            ):
                await asyncio.shield(downgrade)


def _retrieve_silently(task: asyncio.Future[object]) -> None:
    """Mark a detached task's exception retrieved.

    When the handler is cancelled while awaiting the shielded downgrade,
    nothing awaits the inner future anymore; without this, a room that
    closed in that same instant would log "exception was never retrieved".
    """

    if not task.cancelled():
        task.exception()


async def _send_messages(
    websocket: WebSocket, connection: _SocketConnection
) -> None:
    while True:
        message = await connection.queue.get()
        if message is _CLOSE:
            await _close_quietly(websocket, _TRY_AGAIN_LATER)
            return
        await websocket.send_json(message)


async def _receive_messages(websocket: WebSocket) -> None:
    while True:
        try:
            raw = await websocket.receive_text()
        except WebSocketDisconnect:
            return
        if len(raw) > MAX_CLIENT_MESSAGE_BYTES:
            await _close_quietly(websocket, _POLICY_VIOLATION)
            return
        message = _parse_json_object(raw)
        if message is None:
            continue
        if message.get("type") == "ping":
            await websocket.send_json({"type": "pong"})
        # Every other message type is deliberately ignored.


async def _close_quietly(websocket: WebSocket, close_code: int) -> None:
    with contextlib.suppress(RuntimeError):
        await websocket.close(code=close_code)


def _parse_auth_token(raw: str) -> str | None:
    if len(raw) > MAX_CLIENT_MESSAGE_BYTES:
        return None
    message = _parse_json_object(raw)
    if message is None or message.get("type") != "auth":
        return None
    token = message.get("token")
    return token if isinstance(token, str) and token else None


def _parse_json_object(raw: str) -> dict[str, object] | None:
    try:
        parsed = json.loads(raw)
    except ValueError:
        return None
    return parsed if isinstance(parsed, dict) else None

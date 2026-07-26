"""WebSocket contract tests for the online room push channel."""

from __future__ import annotations

import asyncio
import itertools
import time
from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from uno.web.app import create_app
from uno.web.rooms import RoomService
from uno.web.session import GameService
from uno.web.ws import _CLOSE, RoomSocketHub, _SocketConnection


@pytest.fixture
def client() -> Iterator[TestClient]:
    counter = itertools.count(1)
    rooms = RoomService(seed_source=lambda: next(counter))
    # Entering the client keeps one portal (and the app lifespan) alive for
    # the whole test. Without it every WebSocket session tears its portal
    # down at context exit, abandoning the endpoint's disconnect handling
    # mid-flight — presence updates then race teardown and usually lose.
    with TestClient(create_app(GameService(), rooms)) as live_client:
        yield live_client


def _auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _create_room(client: TestClient, name: str = "Clay") -> dict[str, object]:
    response = client.post("/api/rooms", json={"name": name})
    assert response.status_code == 201, response.text
    return response.json()


def _ws_path(code: str) -> str:
    return f"/api/rooms/{code}/ws"


def _authenticate(ws, token: str) -> dict[str, object]:
    ws.send_json({"type": "auth", "token": token})
    message = ws.receive_json()
    assert message["type"] == "auth_ok", message
    return message["view"]


def test_socket_authenticates_and_announces_presence(
    client: TestClient,
) -> None:
    created = _create_room(client)
    code = created["code"]
    token = created["player_token"]

    with client.websocket_connect(_ws_path(code)) as ws:
        view = _authenticate(ws, token)
        assert view["your_seat"] == 0
        assert view["events"] == []
        assert view["recent_events"] == []
        # The presence broadcast follows and shows the seat connected.
        presence = ws.receive_json()
        assert presence["type"] == "view"
        assert presence["view"]["players"][0]["connected"] is True
        assert presence["view"]["events"] is None


def test_socket_rejects_bad_tokens_and_unknown_rooms(
    client: TestClient,
) -> None:
    created = _create_room(client)

    with client.websocket_connect(_ws_path(created["code"])) as ws:
        ws.send_json({"type": "auth", "token": "not-a-token"})
        message = ws.receive_json()
        assert message["type"] == "auth_error"
        with pytest.raises(WebSocketDisconnect) as info:
            ws.receive_json()
        assert info.value.code == 1008

    with client.websocket_connect(_ws_path("ZZZZZZ")) as ws:
        ws.send_json({"type": "auth", "token": created["player_token"]})
        message = ws.receive_json()
        assert message["type"] == "auth_error"
        with pytest.raises(WebSocketDisconnect):
            ws.receive_json()

    with client.websocket_connect(_ws_path(created["code"])) as ws:
        ws.send_json({"type": "hello"})
        message = ws.receive_json()
        assert message["type"] == "auth_error"
        with pytest.raises(WebSocketDisconnect):
            ws.receive_json()


def test_socket_rejects_cross_origin_handshakes(client: TestClient) -> None:
    created = _create_room(client)

    with (
        pytest.raises(WebSocketDisconnect) as info,
        client.websocket_connect(
            _ws_path(created["code"]),
            headers={"Origin": "https://evil.example"},
        ) as ws,
    ):
        ws.receive_json()
    assert info.value.code == 1008

    # A same-origin handshake (matching the Host header) is accepted.
    with client.websocket_connect(
        _ws_path(created["code"]),
        headers={"Origin": "http://testserver"},
    ) as ws:
        _authenticate(ws, created["player_token"])


def test_mutations_push_fresh_views_to_every_connected_seat(
    client: TestClient,
) -> None:
    created = _create_room(client)
    code = created["code"]
    host_token = created["player_token"]

    with client.websocket_connect(_ws_path(code)) as host_ws:
        _authenticate(host_ws, host_token)
        host_ws.receive_json()  # own presence broadcast

        joined = client.post(f"/api/rooms/{code}/join", json={"name": "Ana"})
        assert joined.status_code == 200
        ana_token = joined.json()["player_token"]
        push = host_ws.receive_json()
        assert push["type"] == "view"
        assert [p["name"] for p in push["view"]["players"]] == ["Clay", "Ana"]
        assert push["view"]["your_seat"] == 0
        assert push["view"]["events"] is None

        with client.websocket_connect(_ws_path(code)) as ana_ws:
            _authenticate(ana_ws, ana_token)
            ana_ws.receive_json()  # own presence broadcast
            presence = host_ws.receive_json()
            assert presence["view"]["players"][1]["connected"] is True

            started = client.post(
                f"/api/rooms/{code}/start", headers=_auth(host_token)
            )
            assert started.status_code == 200

            host_push = host_ws.receive_json()["view"]
            ana_push = ana_ws.receive_json()["view"]
            assert host_push["phase"] == "playing"
            assert host_push["your_seat"] != ana_push["your_seat"]
            # The starting broadcast carries the opening transition for
            # both seats identically; hands stay per-seat.
            assert host_push["recent_events"] == ana_push["recent_events"]
            assert host_push["hand"] != ana_push["hand"]
            current = host_push["current_player"]
            for push_view in (host_push, ana_push):
                assert push_view["events"] is None
                has_turn = push_view["your_seat"] == current
                assert bool(push_view["legal_actions"]) == has_turn

            # An accepted action reaches both sockets with its events.
            acting_token = (
                host_token if current == host_push["your_seat"] else ana_token
            )
            view = client.get(
                f"/api/rooms/{code}", headers=_auth(acting_token)
            ).json()
            action = view["legal_actions"][0]
            accepted = client.post(
                f"/api/rooms/{code}/actions",
                json={"revision": view["revision"], "action_id": action["id"]},
                headers=_auth(acting_token),
            )
            assert accepted.status_code == 200
            for ws in (host_ws, ana_ws):
                update = ws.receive_json()
                assert update["type"] == "view"
                assert update["view"]["events"] is None
                assert update["view"]["recent_events"]


def test_ping_pong_and_unknown_messages(client: TestClient) -> None:
    created = _create_room(client)

    with client.websocket_connect(_ws_path(created["code"])) as ws:
        _authenticate(ws, created["player_token"])
        ws.receive_json()  # presence
        ws.send_json({"type": "gibberish", "payload": "x"})
        ws.send_text("not json at all")
        ws.send_json({"type": "ping"})
        assert ws.receive_json() == {"type": "pong"}


def test_kicked_player_socket_is_told_and_closed(client: TestClient) -> None:
    created = _create_room(client)
    code = created["code"]
    host_token = created["player_token"]
    joined = client.post(f"/api/rooms/{code}/join", json={"name": "Ana"})
    ana_token = joined.json()["player_token"]

    with client.websocket_connect(_ws_path(code)) as ana_ws:
        _authenticate(ana_ws, ana_token)
        ana_ws.receive_json()  # presence

        kicked = client.delete(
            f"/api/rooms/{code}/players/1", headers=_auth(host_token)
        )
        assert kicked.status_code == 200
        message = ana_ws.receive_json()
        assert message["type"] == "removed"
        with pytest.raises(WebSocketDisconnect):
            ana_ws.receive_json()


def test_closing_the_room_notifies_all_sockets(client: TestClient) -> None:
    created = _create_room(client)
    code = created["code"]
    host_token = created["player_token"]
    joined = client.post(f"/api/rooms/{code}/join", json={"name": "Ana"})
    ana_token = joined.json()["player_token"]

    with (
        client.websocket_connect(_ws_path(code)) as host_ws,
        client.websocket_connect(_ws_path(code)) as ana_ws,
    ):
        _authenticate(host_ws, host_token)
        _authenticate(ana_ws, ana_token)
        # Drain presence broadcasts (one per connection event).
        host_ws.receive_json()
        host_ws.receive_json()
        ana_ws.receive_json()

        closed = client.delete(f"/api/rooms/{code}", headers=_auth(host_token))
        assert closed.status_code == 204
        for ws in (host_ws, ana_ws):
            assert ws.receive_json() == {
                "type": "room_closed",
                "reason": "closed",
            }
            with pytest.raises(WebSocketDisconnect):
                ws.receive_json()


def test_disconnect_marks_the_seat_disconnected(client: TestClient) -> None:
    created = _create_room(client)
    code = created["code"]
    token = created["player_token"]

    with client.websocket_connect(_ws_path(code)) as ws:
        _authenticate(ws, token)
        ws.receive_json()
        view = client.get(f"/api/rooms/{code}", headers=_auth(token)).json()
        assert view["players"][0]["connected"] is True

    # Generous under load: the disconnect handler is prompt, but a busy
    # machine (parallel suites, browsers) can starve the portal thread.
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        view = client.get(f"/api/rooms/{code}", headers=_auth(token)).json()
        if view["players"][0]["connected"] is False:
            break
        time.sleep(0.01)
    else:
        pytest.fail("socket disconnect did not update room presence")


def test_slow_consumers_are_dropped_via_the_bounded_queue() -> None:
    async def scenario() -> None:
        hub = RoomSocketHub()
        connection = _SocketConnection(
            "ABCDEF", "token", asyncio.get_running_loop(), max_queue=2
        )
        hub.register(connection)
        for index in range(5):
            hub.deliver("ABCDEF", {"token": {"revision": index}})
        # Let the call_soon_threadsafe callbacks run.
        await asyncio.sleep(0)
        drained = []
        while not connection.queue.empty():
            drained.append(connection.queue.get_nowait())
        assert _CLOSE in drained
        assert hub.unregister(connection) is True

    asyncio.run(scenario())

"""HTTP contract tests for the online room API."""

from __future__ import annotations

import itertools
import json
import re

import pytest
from fastapi.testclient import TestClient

from uno.web.app import create_app
from uno.web.rooms import RoomService
from uno.web.session import GameService


@pytest.fixture
def client() -> TestClient:
    counter = itertools.count(1)
    rooms = RoomService(seed_source=lambda: next(counter))
    return TestClient(create_app(GameService(), rooms))


def _auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _create_room(client: TestClient, name: str = "Clay") -> dict[str, object]:
    response = client.post("/api/rooms", json={"name": name})
    assert response.status_code == 201, response.text
    return response.json()


def _join(client: TestClient, code: str, name: str) -> dict[str, object]:
    response = client.post(f"/api/rooms/{code}/join", json={"name": name})
    assert response.status_code == 200, response.text
    return response.json()


def _get(client: TestClient, code: str, token: str) -> dict[str, object]:
    response = client.get(f"/api/rooms/{code}", headers=_auth(token))
    assert response.status_code == 200, response.text
    return response.json()


def _start_two_player_room(
    client: TestClient,
) -> tuple[str, str, str, dict[str, object]]:
    created = _create_room(client)
    code = created["code"]
    host_token = created["player_token"]
    ana_token = _join(client, code, "Ana")["player_token"]
    started = client.post(f"/api/rooms/{code}/start", headers=_auth(host_token))
    assert started.status_code == 200, started.text
    return code, host_token, ana_token, started.json()


def _tokens_by_seat(
    client: TestClient, code: str, tokens: list[str]
) -> dict[int, str]:
    return {_get(client, code, token)["your_seat"]: token for token in tokens}


def _preferred_action(view: dict[str, object]) -> dict[str, object]:
    for kind in ("play", "draw", "pass"):
        for action in view["legal_actions"]:
            if action["kind"] == kind:
                return action
    raise AssertionError("the current player has no available action")


def _finish_round(
    client: TestClient, code: str, tokens: list[str]
) -> dict[str, object]:
    seat_tokens = _tokens_by_seat(client, code, tokens)
    view = _get(client, code, tokens[0])
    for _ in range(5_000):
        if view["phase"] != "playing":
            return _get(client, code, tokens[0])
        token = seat_tokens[view["current_player"]]
        current = _get(client, code, token)
        action = _preferred_action(current)
        response = client.post(
            f"/api/rooms/{code}/actions",
            json={"revision": current["revision"], "action_id": action["id"]},
            headers=_auth(token),
        )
        assert response.status_code == 200, response.text
        view = response.json()
    raise AssertionError("round did not finish")


def test_create_room_returns_code_token_and_no_store_headers(
    client: TestClient,
) -> None:
    response = client.post("/api/rooms", json={"name": "Clay"})

    assert response.status_code == 201
    assert response.headers["cache-control"] == "no-store"
    assert "default-src 'self'" in response.headers["content-security-policy"]
    body = response.json()
    assert re.fullmatch(r"[A-Z]{6}", body["code"])
    assert len(body["player_token"]) >= 32
    assert body["phase"] == "lobby"
    assert body["match"] == {"mode": "casual"}


def test_room_creation_never_accepts_a_seed(client: TestClient) -> None:
    """The no-seed rule: with remote humans a known seed reconstructs
    every hidden hand, so the field must not even exist."""

    for payload in (
        {"name": "Clay", "seed": 7},
        {"name": "Clay", "seed": None},
    ):
        response = client.post("/api/rooms", json=payload)
        assert response.status_code == 422

    setup = _create_room(client)
    response = client.patch(
        f"/api/rooms/{setup['code']}/setup",
        json={"revision": 0, "seed": 3},
        headers=_auth(setup["player_token"]),
    )
    assert response.status_code == 422


def test_join_error_paths(client: TestClient) -> None:
    created = _create_room(client)
    code = created["code"]

    assert (
        client.post("/api/rooms/QQQQQQ/join", json={"name": "Bo"}).status_code
        == 404
    )
    assert (
        client.post(f"/api/rooms/{code}/join", json={"name": ""}).status_code
        == 422
    )
    _join(client, code, "Ana")
    duplicate = client.post(f"/api/rooms/{code}/join", json={"name": "ana"})
    assert duplicate.status_code == 422

    client.post(
        f"/api/rooms/{code}/start", headers=_auth(created["player_token"])
    )
    playing = client.post(f"/api/rooms/{code}/join", json={"name": "Late"})
    assert playing.status_code == 409


def test_room_views_require_bearer_tokens(client: TestClient) -> None:
    created = _create_room(client)
    code = created["code"]

    assert client.get(f"/api/rooms/{code}").status_code == 403
    assert (
        client.get(f"/api/rooms/{code}", headers=_auth("wrong")).status_code
        == 403
    )
    assert (
        client.get("/api/rooms/ZZZZZZ", headers=_auth("x")).status_code == 404
    )
    view = _get(client, code, created["player_token"])
    assert view["your_seat"] == 0
    assert view["recent_events"] == []


def test_setup_configures_seats_rules_and_match_mode(
    client: TestClient,
) -> None:
    created = _create_room(client)
    code = created["code"]
    host_token = created["player_token"]
    _join(client, code, "Ana")

    response = client.patch(
        f"/api/rooms/{code}/setup",
        json={
            "revision": _get(client, code, host_token)["revision"],
            "seats": [
                {"kind": "human", "seat": 0},
                {"kind": "bot", "bot": "greedy", "name": "Botty"},
                {"kind": "human", "seat": 1},
            ],
            "match_mode": "koth",
            "preset": "official",
            "stacking": "same",
        },
        headers=_auth(host_token),
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert [p["name"] for p in body["players"]] == ["Clay", "Botty", "Ana"]
    assert body["match"]["mode"] == "koth"
    assert body["rules"]["deck_rule"] == "finite"
    assert body["rules"]["stacking_rule"] == "same_type"

    overrides_only = client.patch(
        f"/api/rooms/{code}/setup",
        json={"revision": body["revision"], "deck": "finite"},
        headers=_auth(host_token),
    )
    assert overrides_only.status_code == 422

    ana_view = client.patch(
        f"/api/rooms/{code}/setup",
        json={"revision": body["revision"], "match_mode": "casual"},
        headers=_auth(_join(client, code, "Bo")["player_token"]),
    )
    assert ana_view.status_code == 403

    stale = client.patch(
        f"/api/rooms/{code}/setup",
        json={"revision": body["revision"] + 10, "match_mode": "casual"},
        headers=_auth(host_token),
    )
    assert stale.status_code == 409
    assert "current_revision" in stale.json()


def test_start_and_action_authorization_semantics(
    client: TestClient,
) -> None:
    code, host_token, ana_token, started = _start_two_player_room(client)
    seat_tokens = _tokens_by_seat(client, code, [host_token, ana_token])
    current = started["current_player"]
    acting = seat_tokens[current]
    waiting = next(t for s, t in seat_tokens.items() if s != current)

    wrong_turn = client.post(
        f"/api/rooms/{code}/actions",
        json={"revision": started["revision"], "action_id": "a0"},
        headers=_auth(waiting),
    )
    assert wrong_turn.status_code == 403

    stale = client.post(
        f"/api/rooms/{code}/actions",
        json={"revision": started["revision"] + 5, "action_id": "a0"},
        headers=_auth(acting),
    )
    assert stale.status_code == 409
    assert stale.json()["current_revision"] == started["revision"]

    bad_action = client.post(
        f"/api/rooms/{code}/actions",
        json={"revision": started["revision"], "action_id": "a999"},
        headers=_auth(acting),
    )
    assert bad_action.status_code == 400

    view = _get(client, code, acting)
    accepted = client.post(
        f"/api/rooms/{code}/actions",
        json={
            "revision": view["revision"],
            "action_id": _preferred_action(view)["id"],
        },
        headers=_auth(acting),
    )
    assert accepted.status_code == 200
    assert accepted.json()["revision"] == view["revision"] + 1

    double_start = client.post(
        f"/api/rooms/{code}/start", headers=_auth(host_token)
    )
    assert double_start.status_code == 409


def test_per_seat_views_never_leak_other_hands_or_seeds(
    client: TestClient,
) -> None:
    code, host_token, ana_token, _ = _start_two_player_room(client)

    host_view = _get(client, code, host_token)
    ana_view = _get(client, code, ana_token)

    for view, other in ((host_view, ana_view), (ana_view, host_view)):
        own = view["players"][view["your_seat"]]
        assert len(view["hand"]) == own["card_count"]
        for player in view["players"]:
            assert "hand" not in player
        encoded = json.dumps(view)
        for forbidden in (
            '"seed"',
            '"hands"',
            '"draw_pile"',
            '"rng_state"',
            '"bot_rngs"',
            '"player_token"',
            '"token"',
        ):
            assert forbidden not in encoded
        # The other player's exact hand must not appear in this view.
        if other["hand"]:
            assert json.dumps(other["hand"]) not in encoded

    current_seat = host_view["current_player"]
    for view in (host_view, ana_view):
        has_turn = view["your_seat"] == current_seat
        assert bool(view["legal_actions"]) == has_turn


def test_full_online_round_through_the_api_with_rematch(
    client: TestClient,
) -> None:
    code, host_token, ana_token, _ = _start_two_player_room(client)

    early_rematch = client.post(
        f"/api/rooms/{code}/rematch", headers=_auth(host_token)
    )
    assert early_rematch.status_code == 409

    final = _finish_round(client, code, [host_token, ana_token])
    assert final["phase"] == "finished"
    assert final["winner"] is not None

    rematch = client.post(
        f"/api/rooms/{code}/rematch", headers=_auth(host_token)
    )
    assert rematch.status_code == 200
    assert rematch.json()["phase"] == "playing"

    non_host = client.post(
        f"/api/rooms/{code}/rematch", headers=_auth(ana_token)
    )
    assert non_host.status_code in (403, 409)


def test_kick_leave_and_close_room(client: TestClient) -> None:
    created = _create_room(client)
    code = created["code"]
    host_token = created["player_token"]
    ana_token = _join(client, code, "Ana")["player_token"]
    bo_token = _join(client, code, "Bo")["player_token"]

    forbidden = client.delete(
        f"/api/rooms/{code}/players/0", headers=_auth(ana_token)
    )
    assert forbidden.status_code == 403

    view = _get(client, code, host_token)
    stale_kick = client.delete(
        f"/api/rooms/{code}/players/1?revision={view['revision'] + 5}",
        headers=_auth(host_token),
    )
    assert stale_kick.status_code == 409

    kicked = client.delete(
        f"/api/rooms/{code}/players/1?revision={view['revision']}",
        headers=_auth(host_token),
    )
    assert kicked.status_code == 200
    assert [p["name"] for p in kicked.json()["players"]] == ["Clay", "Bo"]
    assert (
        client.get(f"/api/rooms/{code}", headers=_auth(ana_token)).status_code
        == 403
    )

    left = client.post(f"/api/rooms/{code}/leave", headers=_auth(bo_token))
    assert left.status_code == 204
    assert (
        client.get(f"/api/rooms/{code}", headers=_auth(bo_token)).status_code
        == 403
    )

    not_host_close = client.delete(f"/api/rooms/{code}", headers=_auth("nope"))
    assert not_host_close.status_code == 403

    closed = client.delete(f"/api/rooms/{code}", headers=_auth(host_token))
    assert closed.status_code == 204
    assert (
        client.get(f"/api/rooms/{code}", headers=_auth(host_token)).status_code
        == 404
    )


def test_koth_match_fields_are_public_over_the_api(
    client: TestClient,
) -> None:
    created = _create_room(client)
    code = created["code"]
    host_token = created["player_token"]
    ana_token = _join(client, code, "Ana")["player_token"]
    setup = client.patch(
        f"/api/rooms/{code}/setup",
        json={
            "revision": _get(client, code, host_token)["revision"],
            "match_mode": "koth",
        },
        headers=_auth(host_token),
    )
    assert setup.status_code == 200
    start = client.post(f"/api/rooms/{code}/start", headers=_auth(host_token))
    assert start.status_code == 200
    body = start.json()
    assert body["match"]["mode"] == "koth"
    assert sorted(body["match"]["rotation"]) == [0, 1]
    assert body["match"]["king_seat"] in (0, 1)
    assert body["players"][body["match"]["king_seat"]]["is_king"] is True

    final = _finish_round(client, code, [host_token, ana_token])
    last = final["match"]["last_round"]
    assert last["winner_seat"] == final["winner"]
    assert isinstance(last["defended"], bool)


def test_meta_exposes_match_modes(client: TestClient) -> None:
    body = client.get("/api/meta").json()
    assert body["match_modes"] == ["casual", "koth"]


def test_local_game_api_is_unchanged_by_room_routes(
    client: TestClient,
) -> None:
    response = client.post(
        "/api/games",
        json={"bots": [{"bot": "greedy"}], "seed": 7},
    )
    assert response.status_code == 201
    assert "player_token" not in response.json()


def test_spectator_join_and_role_switch_are_token_authorized(
    client: TestClient,
) -> None:
    created = _create_room(client)
    code = created["code"]
    watcher = client.post(
        f"/api/rooms/{code}/join",
        json={"name": "Watcher", "spectator": True},
    )
    assert watcher.status_code == 200, watcher.text
    body = watcher.json()
    token = body["player_token"]
    assert body["your_role"] == "spectator"
    assert body["your_seat"] is None
    assert body["hand"] == []

    claimed = client.patch(
        f"/api/rooms/{code}/role",
        json={"role": "player"},
        headers=_auth(token),
    )
    assert claimed.status_code == 200, claimed.text
    assert claimed.json()["your_role"] == "player"
    assert claimed.json()["your_seat"] == 1

    watched = client.patch(
        f"/api/rooms/{code}/role",
        json={"role": "spectator"},
        headers=_auth(token),
    )
    assert watched.status_code == 200, watched.text
    assert watched.json()["your_role"] == "spectator"
    assert watched.json()["legal_actions"] == []

    invalid = client.patch(
        f"/api/rooms/{code}/role",
        json={"role": "spectator", "extra": True},
        headers=_auth(token),
    )
    assert invalid.status_code == 422


def test_room_creation_rate_limit_is_process_local_and_has_headers(
    client: TestClient,
) -> None:
    for index in range(5):
        response = client.post("/api/rooms", json={"name": f"Host {index}"})
        assert response.status_code == 201, response.text
    limited = client.post("/api/rooms", json={"name": "Host six"})
    assert limited.status_code == 429
    assert limited.headers["retry-after"] == "5"
    assert limited.headers["cache-control"] == "no-store"

"""HTTP contract tests for the local browser game."""

import pytest
from fastapi.testclient import TestClient

from uno.web.app import build_parser, create_app
from uno.web.session import AutoplayLimitError, GameService


@pytest.fixture
def client() -> TestClient:
    return TestClient(create_app(GameService()))


def _create(
    client: TestClient,
    *,
    seed: int | None = 42,
    bots: list[str] | None = None,
    **overrides: object,
) -> dict[str, object]:
    body: dict[str, object] = {
        "bots": bots or ["greedy", "aggressive"],
        "seed": seed,
        **overrides,
    }
    response = client.post("/api/games", json=body)
    assert response.status_code == 201, response.text
    return response.json()


def _without_game_id(view: dict[str, object]) -> dict[str, object]:
    return {key: value for key, value in view.items() if key != "game_id"}


def _all_keys(value: object) -> set[str]:
    if isinstance(value, dict):
        return set(value) | {
            nested for child in value.values() for nested in _all_keys(child)
        }
    if isinstance(value, list):
        return {nested for child in value for nested in _all_keys(child)}
    return set()


def test_root_health_metadata_and_security_headers(client: TestClient) -> None:
    root = client.get("/")
    styles = client.get("/assets/styles.css")
    script = client.get("/assets/app.js")
    health = client.get("/api/health")
    metadata = client.get("/api/meta")

    assert root.status_code == 200
    assert "Uno Table" in root.text
    for expected in (
        'id="home-screen"',
        "Ready to deal?",
        'id="player-count-input"',
        '<option value="10">10 players</option>',
        'id="toggle-log-button"',
        'id="show-log-input"',
    ):
        assert expected in root.text
    assert styles.status_code == 200
    assert styles.headers["content-type"].startswith("text/css")
    assert script.status_code == 200
    assert "javascript" in script.headers["content-type"]
    assert root.headers["x-frame-options"] == "DENY"
    assert "default-src 'self'" in root.headers["content-security-policy"]
    assert health.json() == {"status": "ok"}
    assert health.headers["cache-control"] == "no-store"
    assert metadata.json()["bots"] == [
        "random",
        "greedy",
        "aggressive",
        "defensive",
        "color",
    ]


def test_same_seed_produces_same_public_game_view(client: TestClient) -> None:
    first = _create(client, seed=901)
    second = _create(client, seed=901)

    assert first["game_id"] != second["game_id"]
    assert _without_game_id(first) == _without_game_id(second)


def test_game_view_contains_no_complete_or_hidden_state(
    client: TestClient,
) -> None:
    view = _create(client)
    keys = _all_keys(view)

    assert len(view["hand"]) == view["players"][0]["card_count"]
    assert all("hand" not in player for player in view["players"][1:])
    for forbidden in (
        "rng_state",
        "bot_rngs",
        "hands",
        "draw_pile",
        "discard_history",
        "pending_winner",
        "seed",
    ):
        assert forbidden not in keys


def test_action_revision_is_atomic_and_rejects_double_submit(
    client: TestClient,
) -> None:
    view = _create(client)
    game_id = view["game_id"]
    action_id = view["legal_actions"][0]["id"]

    accepted = client.post(
        f"/api/games/{game_id}/actions",
        json={"revision": 0, "action_id": action_id},
    )
    stale = client.post(
        f"/api/games/{game_id}/actions",
        json={"revision": 0, "action_id": action_id},
    )

    assert accepted.status_code == 200
    assert accepted.json()["revision"] == 1
    assert stale.status_code == 409
    assert stale.json()["current_revision"] == 1
    assert client.get(f"/api/games/{game_id}").json() == accepted.json()


def test_invalid_action_does_not_advance_revision(client: TestClient) -> None:
    view = _create(client)
    game_id = view["game_id"]

    response = client.post(
        f"/api/games/{game_id}/actions",
        json={"revision": 0, "action_id": "a999"},
    )

    assert response.status_code == 400
    assert client.get(f"/api/games/{game_id}").json()["revision"] == 0


def test_custom_rules_map_to_engine_configuration(client: TestClient) -> None:
    view = _create(
        client,
        preset="official",
        deck="infinite",
        decks=3,
        stacking="any",
        wd4="always",
        draw_rule="until-playable",
    )

    assert view["rules"] == {
        "deck_rule": "infinite",
        "num_decks": 3,
        "stacking_rule": "any_draw",
        "wd4_rule": "always_playable",
        "draw_rule": "draw_to_match",
        "hand_size": 7,
    }


def test_official_preset_keeps_every_unoverridden_axis(
    client: TestClient,
) -> None:
    view = _create(client, preset="official")

    assert view["rules"] == {
        "deck_rule": "finite",
        "num_decks": 1,
        "stacking_rule": "off",
        "wd4_rule": "no_color_match",
        "draw_rule": "draw_one_may_play",
        "hand_size": 7,
    }


def test_api_accepts_nine_bots_for_a_ten_player_round(
    client: TestClient,
) -> None:
    view = _create(client, seed=428, bots=["random"] * 9)

    assert len(view["players"]) == 10
    assert [player["bot_name"] for player in view["players"][1:]] == [  # type: ignore[index]
        "random"
    ] * 9


@pytest.mark.parametrize(
    "body",
    [
        {"bots": [], "seed": 1},
        {"bots": ["random"] * 10, "seed": 1},
        {"bots": ["unknown"], "seed": 1},
        {"bots": ["greedy"], "seed": True},
        {"bots": ["greedy"], "seed": 1, "surprise": "field"},
        {"bots": ["greedy"], "seed": 1, "decks": 0},
    ],
)
def test_create_rejects_invalid_or_coerced_options(
    client: TestClient, body: dict[str, object]
) -> None:
    assert client.post("/api/games", json=body).status_code == 422


def test_delete_removes_bearer_session(client: TestClient) -> None:
    view = _create(client)
    game_id = view["game_id"]

    assert client.delete(f"/api/games/{game_id}").status_code == 204
    assert client.get(f"/api/games/{game_id}").status_code == 404
    assert client.delete(f"/api/games/{game_id}").status_code == 404


def test_unknown_session_is_404_for_read_and_action(
    client: TestClient,
) -> None:
    assert client.get("/api/games/not-a-game").status_code == 404
    assert (
        client.post(
            "/api/games/not-a-game/actions",
            json={"revision": 0, "action_id": "a0"},
        ).status_code
        == 404
    )


@pytest.mark.parametrize(
    "body",
    [
        {"revision": True, "action_id": "a0"},
        {"revision": 0, "action_id": "play-red"},
        {"revision": 0, "action_id": "a0", "extra": 1},
    ],
)
def test_action_request_rejects_coercion_and_extra_fields(
    client: TestClient, body: dict[str, object]
) -> None:
    game_id = _create(client)["game_id"]

    assert (
        client.post(f"/api/games/{game_id}/actions", json=body).status_code
        == 422
    )


def test_autoplay_limit_returns_controlled_service_error() -> None:
    class FailingService(GameService):
        def create_game(
            self, *args: object, **kwargs: object
        ) -> dict[str, object]:
            raise AutoplayLimitError("test limit")

    client = TestClient(create_app(FailingService()))

    response = client.post(
        "/api/games",
        json={"bots": ["greedy"], "seed": 1},
    )

    assert response.status_code == 503
    assert response.json() == {
        "detail": "bot turns exceeded the server safety limit"
    }


def test_server_defaults_to_localhost_only() -> None:
    args = build_parser().parse_args([])

    assert args.host == "127.0.0.1"
    assert args.port == 8000


@pytest.mark.parametrize("value", ["random", "auto", "0"])
def test_server_accepts_an_automatic_local_port(value: str) -> None:
    args = build_parser().parse_args(["--port", value])

    assert args.port == 0


def test_browser_style_first_play_policy_finishes_a_round(
    client: TestClient,
) -> None:
    view = _create(client, seed=73, bots=["greedy", "aggressive"])

    for _ in range(1_000):
        if view["status"] != "playing":
            break
        actions = view["legal_actions"]
        plays = [action for action in actions if action["kind"] == "play"]
        chosen = (plays or actions)[0]
        response = client.post(
            f"/api/games/{view['game_id']}/actions",
            json={
                "revision": view["revision"],
                "action_id": chosen["id"],
            },
        )
        assert response.status_code == 200, response.text
        view = response.json()
    else:
        pytest.fail("web game did not terminate within the action cap")

    assert view["status"] in {"won", "lost"}
    assert view["winner"] in {0, 1, 2}
    assert view["legal_actions"] == []

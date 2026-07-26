"""HTTP contract tests for the local browser game."""

import pytest
from fastapi.testclient import TestClient

from uno.engine import Card, CardType, Color, card_points
from uno.engine.cards import DISTINCT_CARDS, card_weight_key
from uno.web.app import PUBLIC_URL_ENV, build_parser, create_app
from uno.web.session import AutoplayLimitError, GameService


@pytest.fixture
def client() -> TestClient:
    return TestClient(create_app(GameService()))


def _bots(*strategies: str) -> list[dict[str, str]]:
    return [{"bot": strategy} for strategy in strategies]


def _card_weights(**overrides: float) -> dict[str, float]:
    return {
        card_weight_key(card): overrides.get(card_weight_key(card), 0)
        for card in DISTINCT_CARDS
    }


def _card_from_json(serialized: dict[str, object]) -> Card:
    color = serialized["color"]
    number = serialized["number"]
    return Card(
        CardType(serialized["type"]),
        Color(color) if isinstance(color, str) else None,
        number if isinstance(number, int) else None,
    )


def _create(
    client: TestClient,
    *,
    seed: int | None = 42,
    bots: list[dict[str, object]] | None = None,
    **overrides: object,
) -> dict[str, object]:
    body: dict[str, object] = {
        "bots": bots or _bots("greedy", "aggressive"),
        "seed": seed,
        **overrides,
    }
    response = client.post("/api/games", json=body)
    assert response.status_code == 201, response.text
    return response.json()


def _cyclic_from_human(view: dict[str, object]) -> list[dict[str, object]]:
    players = view["players"]
    human_seat = view["human_seat"]
    count = len(players)
    return [
        players[(human_seat + offset) % count] for offset in range(1, count)
    ]


def _without_game_id(view: dict[str, object]) -> dict[str, object]:
    return {key: value for key, value in view.items() if key != "game_id"}


def _without_recent_events(view: dict[str, object]) -> dict[str, object]:
    return {key: value for key, value in view.items() if key != "recent_events"}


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
        'id="home-link"',
        'id="home-button"',
        'id="room-code-value"',
        'id="spectator-perspective-input"',
        "Ready to deal?",
        'id="human-name-input"',
        'id="add-opponent-button"',
        'id="toggle-log-button"',
        'id="show-log-input"',
        'id="shuffle-seats-input"',
        'id="local-match-mode-control"',
        'id="local-crown-input"',
        'id="lobby-crown-input"',
        'id="lobby-seat-order-input"',
        'id="color-choice-context"',
        'id="color-choice-direction-label"',
        'id="winner-home-button"',
        'id="winner-claim-seat-button"',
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


def test_browser_client_reenables_hand_cards_after_action_response(
    client: TestClient,
) -> None:
    """The successful-action unlock must rerender button disabled state."""

    script = client.get("/assets/app.js").text

    assert "setBusy(false, { rerenderHand: true });" in script


def test_browser_client_lets_the_local_player_name_themselves(
    client: TestClient,
) -> None:
    """The human is a named row in the local setup, like the bots."""

    root = client.get("/").text
    script = client.get("/assets/app.js").text
    styles = client.get("/assets/styles.css").text

    # The human sits in the setup Players list with an editable name field.
    assert "opponent-row--human" in root
    assert ".opponent-row--human" in styles
    # The chosen name is submitted on create and prefilled on "Change setup".
    assert "human_name: humanName" in script
    assert 'elements["human-name-input"].value = payload.human_name' in script


def test_browser_client_preserves_room_transitions_and_closes_rematch_modal(
    client: TestClient,
) -> None:
    script = client.get("/assets/app.js").text

    remember = script.index(
        "state.roomTransitionHints.set(expectedRevision, transition);"
    )
    request = script.index("const view = await roomApi(", remember)
    assert remember < request
    assert (
        'if (game.status === "playing" && elements["winner-dialog"].open)'
        in script
    )


def test_browser_client_syncs_the_board_with_flight_landings(
    client: TestClient,
) -> None:
    """Playback starts from the pre-action view and advances per landing."""

    script = client.get("/assets/app.js").text
    styles = client.get("/assets/styles.css").text

    # Half-speed default: one card flight takes 500 ms at the 1x setting.
    assert "const BASE_FLIGHT_DURATION_MS = 500;" in script
    # The transition snapshots the whole pre-action view for playback.
    assert "previousGame: state.game," in script
    assert "state.authoritativeGame = game;" in script
    assert "preparePlaybackHand(game, transition);" in script
    assert "state.game = playbackStartView(game, transition);" in script
    assert "renderTable(state.game);" in script
    assert "state.game = game;" in script
    # The selected hand instance leaves immediately, while the flight keeps
    # it tracked until the server transition lands.
    assert "state.playbackOutgoingHandId = outgoingHandId;" in script
    assert "hand = hand.filter((entry) => entry.id !== outgoingHandId);" in script
    assert "playedHandId," in script
    # Board elements advance exactly when each flight lands.
    assert "onLand: () => {" in script
    assert (
        "renderDiscardCard(event.card, event.declared_color || null);" in script
    )
    assert "updateSeatCount(event.player, nextCount);" in script
    assert "updatePenaltyDisplay(landedPending);" in script
    assert "appendLogEvent(event);" in script
    # Drawn cards stay concealed in the hand until their flight lands.
    assert "hand-card--concealed" in script
    assert ".hand-card--concealed" in styles
    # The private hand is advanced by the matching draw/play landing, so a
    # penalty card cannot appear in the final hand at playback start.
    assert "removeCardFromPlaybackHand(\n              event.card,\n              outgoingHandId,\n            );" in script
    assert "state.game.hand = [...state.game.hand, entry.card];" in script
    # Incremental card-count updates preserve the points suffix in match mode.
    assert "function seatCountText(cardCount, score = null)" in script
    assert "seatCountText(\n      count,\n      player?.score,\n    )" in script
    # Playback uses one fixed entry order and identifies future cards by their
    # stable hand IDs, including when a drawn card duplicates a played card.
    assert "state.playbackRemovedHandIds.has(entry.id)" in script
    assert "function playbackHandEntryIdsMissingFrom(previousEntries, entries)" in script
    assert "state.playbackRemovedHandIds.add(removedId);" in script
    # Opening bot turns replay from an empty discard plus the flip card.
    assert "openingTransition(game)" in script
    assert "transition.openingCard" in script
    # The acknowledged drawn card lands center stage and returns from it.
    assert "drawnStagePoint()" in script
    assert "transition.keptCard" in script


def test_browser_client_keeps_the_hand_inert_until_playback_lands(
    client: TestClient,
) -> None:
    """The hand must not light up before its turn reaches the screen.

    A view arrives with the human's legal actions already in it, but playback
    is still replaying the moves that led to it, so the board on screen is the
    pre-action one. Rendering the hand from that view highlighted the playable
    cards while the bots were still animating (reported 2026-07-13).

    The wild-color glow leaked the same way and had to be caught separately: it
    was switched on as the wild card landed, so a bot declaring yellow lit up
    the hand's yellow cards several bot turns early (reported 2026-07-13).
    """

    script = client.get("/assets/app.js").text

    # One rule drives every hand affordance: playback has landed, and the
    # server sent actions, which it only does for the seat whose turn it is.
    assert (
        "const live = !state.playback && game.legal_actions.length > 0;"
        in script
    )
    # Both the playable ring and the wild-color glow wait for that moment.
    assert "const available = live ? game.legal_actions : [];" in script
    assert (
        "const indicatorColor = live ? declaredWildColor(game) : null;"
        in script
    )
    # No landing may push a highlight into the hand mid-flight.
    assert "applyHandWildHighlight" not in script
    # Draw, pass, and the cards themselves stay locked for the same window.
    assert "state.playback ||" in script

    render_game = script.index("async function renderGame(")
    raised = script.index("state.playback = animate;", render_game)
    played = script.index("await playRecentEvents(", raised)
    released = script.index("state.playback = false;", played)
    rerendered = script.index("renderHand();", released)

    # Raised before playback starts, released only after it lands, and the
    # hand is rendered again on the far side so the turn can light up.
    assert raised < played < released < rerendered


def test_browser_client_closes_setup_before_opening_playback(
    client: TestClient,
) -> None:
    """The setup and winner overlays close on the create response itself.

    renderGame awaits the whole opening playback, so closing afterwards left
    the modal covering the table for seconds (reported 2026-07-12).
    """

    script = client.get("/assets/app.js").text

    create_index = script.index('await api("/api/games"')
    setup_close = script.index(
        'elements["setup-dialog"].close();', create_index
    )
    winner_close = script.index(
        'elements["winner-dialog"].close();', create_index
    )
    playback = script.index(
        "await renderGame(game, openingTransition(game));", create_index
    )
    assert setup_close < playback
    assert winner_close < playback


def test_browser_client_shows_wild_declared_color_at_a_glance(
    client: TestClient,
) -> None:
    """A declared wild color rings the discard and lights matching hand cards.

    The board still announces the color the moment the wild lands, but the
    hand's glow now waits for the player's own turn: lighting it on the landing
    told them a color was coming while the bots were still playing it out
    (reported 2026-07-13).
    """

    script = client.get("/assets/app.js").text
    styles = client.get("/assets/styles.css").text

    # The table shows the wild top card and its declared color together, and
    # keeps announcing it as each flight lands.
    assert "renderDiscardCard(game.top_card, game.active_color);" in script
    assert (
        "renderDiscardCard(event.card, event.declared_color || null);" in script
    )
    assert "pile-declared-color" in script
    assert '.pile--discard[data-declared-color="R"]' in styles
    assert ".pile-declared-color" in styles
    # Matching hand cards still light up, but only on the player's own turn.
    assert (
        "const indicatorColor = live ? declaredWildColor(game) : null;"
        in script
    )
    assert ".hand-card--wild-match" in styles
    assert '.hand-card--wild-match .card[data-legal="true"]' in styles


def test_browser_client_heads_the_log_with_the_opening_flip(
    client: TestClient,
) -> None:
    """The card the round opened on leads the log, and costs no move number."""

    view = _create(client)
    script = client.get("/assets/app.js").text
    styles = client.get("/assets/styles.css").text

    # The flip is public and already in the view the log renders from.
    assert view["starting_card"]["type"] == "number"  # type: ignore[index]
    assert "log.append(startingCardItem(state.game.starting_card));" in script
    # During the opening it waits for its own flight, like every move below it.
    assert "appendStartingCard(transition.openingCard);" in script

    # Nobody played it, so it counts as neither a move nor a numbered entry:
    # the rendered-move counter advances only for real events, the flip is
    # tracked separately, and the <ol> drops it from the list numbering.
    assert "state.logDom.count += 1;" in script
    assert "state.logDom.hasStart = true;" in script
    assert "setEventCount(state.logDom.count);" in script
    rule = styles.index(".event-log .event-log__start {")
    assert "display: block" in styles[rule : styles.index("}", rule)]


def test_browser_client_keeps_the_whole_hand_reachable_on_a_short_window(
    client: TestClient,
) -> None:
    """The hand's scroll box must never be laid out past the bottom of the app.

    The desktop shell is a fixed 100dvh grid that never page-scrolls, so the
    hard 390px floor under the table pushed the hand zone below .play-layout,
    which clips. The hand's own scroll box then ended off-screen, and no amount
    of scrolling inside it could bring the last row into view — it took a window
    under roughly 780px tall, which is where a scaled 1080p laptop lands
    (reported 2026-07-13).
    """

    styles = client.get("/assets/styles.css").text

    column = styles.index(".game-column {")
    # The hand's row is auto, so it always gets its height; the table takes
    # the rest and compresses, which it is laid out to do.
    assert (
        "grid-template-rows: minmax(0, 1fr) auto;"
        in styles[column : styles.index("}", column)]
    )

    stage = styles.index(".table-stage {")
    # A floor here would overflow that row and reach the hand zone again.
    assert "min-height: 0;" in styles[stage : styles.index("}", stage)]

    # Under 900px wide the shell page-scrolls instead, so its floors are safe.
    narrow = styles.index("@media (max-width: 900px)")
    assert "overflow: visible;" in styles[narrow : narrow + 600]


def test_browser_client_shows_the_invite_link_before_the_lobby(
    client: TestClient,
) -> None:
    """The online screen offers the link, so it precedes hosting a room.

    The link is the bare menu address: a guest opens it, chooses Online, and
    types the room code of whichever lobby they were invited to.
    """

    root = client.get("/").text
    script = client.get("/assets/app.js").text
    styles = client.get("/assets/styles.css").text

    for expected in (
        'id="invite-link-row"',
        'id="invite-link"',
        'id="invite-hint"',
        'id="copy-invite-button"',
    ):
        assert expected in root
    # The panel sits on the online screen, ahead of the join and host forms.
    assert root.index('id="invite-link-row"') < root.index(
        'id="join-room-form"'
    )
    assert root.index('id="join-room-form"') < root.index('id="host-room-form"')
    # Every entry point copies the origin alone, with no room code appended.
    assert "async function copyInviteLink()" in script
    assert "await navigator.clipboard.writeText(origin);" in script
    assert "share_path" not in script
    assert (
        'elements["copy-invite-button"].addEventListener("click", copyInviteLink);'
        in script
    )
    assert (
        'elements["copy-link-button"].addEventListener("click", copyInviteLink);'
        in script
    )
    # Showing the online screen refreshes the link, and the server's configured
    # public URL outranks the address the page happens to be loaded from.
    assert "renderInviteLink();" in script
    assert "const configured = state.meta?.public_url;" in script
    assert ".invite-panel" in styles


def test_browser_client_exposes_online_lobby_spectator_and_koth_flow(
    client: TestClient,
) -> None:
    root = client.get("/").text
    script = client.get("/assets/app.js").text
    styles = client.get("/assets/styles.css").text

    for expected in (
        'id="home-online-button"',
        'id="join-code-input"',
        'id="join-spectator-input"',
        'id="lobby-screen"',
        'id="lobby-mode-control"',
        'id="lobby-spectators"',
        'id="winner-scoreboard"',
    ):
        assert expected in root
    for expected in (
        'const ROOM_STORAGE_KEY = "uno.online.room.v1";',
        "new WebSocket(",
        'type: "auth"',
        "/role`,",
        "enqueueRoomView",
        "spectator",
    ):
        assert expected in script
    assert "King of the Hill" in root
    for expected in (
        ".online-screen",
        ".lobby-player",
        '.seat[data-king="true"]',
        ".winner-scoreboard",
    ):
        assert expected in styles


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

    human_seat = view["human_seat"]
    assert len(view["hand"]) == view["players"][human_seat]["card_count"]
    assert all(
        "hand" not in player
        for player in view["players"]
        if player["seat"] != human_seat
    )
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


def test_view_exposes_acknowledgement_and_transition_fields(
    client: TestClient,
) -> None:
    view = _create(client)

    assert view["drawn_card"] is None
    assert view["recent_events"] == view["events"]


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
    fetched = client.get(f"/api/games/{game_id}").json()
    assert fetched["recent_events"] == []
    assert _without_recent_events(fetched) == _without_recent_events(
        accepted.json()
    )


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
        "card_weights": None,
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
        "card_weights": None,
    }


def test_local_koth_with_bots_preserves_match_state_on_rematch(
    client: TestClient,
) -> None:
    view = _create(
        client,
        seed=73,
        bots=_bots("greedy", "aggressive"),
        match_mode="koth",
        crown_rule="winner",
    )

    assert view["match"]["mode"] == "koth"
    assert view["match"]["crown_rule"] == "winner"
    assert view["match"]["king_seat"] is None
    assert all(player["score"] == 0 for player in view["players"])

    for _ in range(1_000):
        if view["status"] != "playing":
            break
        actions = view["legal_actions"]
        plays = [action for action in actions if action["kind"] == "play"]
        chosen = (plays or actions)[0]
        response = client.post(
            f"/api/games/{view['game_id']}/actions",
            json={"revision": view["revision"], "action_id": chosen["id"]},
        )
        assert response.status_code == 200, response.text
        view = response.json()
    else:
        pytest.fail("local KOTH round did not terminate within the action cap")

    assert view["status"] in {"won", "lost"}
    assert view["match"]["king_seat"] == view["winner"]
    # No one held the crown this round, so winning it pays nothing: points
    # come only from winning while already King.
    assert view["players"][view["winner"]]["score"] == 0

    rematch = client.post(f"/api/games/{view['game_id']}/rematch")
    assert rematch.status_code == 200, rematch.text
    next_round = rematch.json()
    assert next_round["status"] == "playing"
    assert next_round["match"]["crown_rule"] == "winner"
    assert next_round["match"]["king_seat"] == view["winner"]
    assert next_round["players"][view["winner"]]["score"] == 0


def test_local_points_options_round_trip_and_validate(
    client: TestClient,
) -> None:
    view = _create(
        client,
        seed=73,
        match_mode="points",
        point_limit=500,
    )

    assert view["round"] == 1
    assert view["match"] == {
        "mode": "points",
        "point_limit": 500,
        "match_winner_seat": None,
        "last_round": None,
    }
    assert all(player["score"] == 0 for player in view["players"])

    defaulted = _create(client, seed=74, match_mode="points")
    assert defaulted["match"]["point_limit"] == 500

    for point_limit in (-5, 1_000_001):
        response = client.post(
            "/api/games",
            json={"match_mode": "points", "point_limit": point_limit},
        )
        assert response.status_code == 422


def test_create_accepts_hand_size_and_custom_card_weights(
    client: TestClient,
) -> None:
    weights = _card_weights(R5=4, wild=2)
    view = _create(client, hand_size=1, card_weights=weights)

    assert view["rules"]["hand_size"] == 1
    assert view["rules"]["card_weights"] == weights
    assert len(view["hand"]) == 1
    assert all(
        card_weight_key(_card_from_json(serialized)) in {"R5", "wild"}
        for serialized in view["hand"]
    )


def test_create_rejects_invalid_card_weight_mappings(
    client: TestClient,
) -> None:
    weights = _card_weights(R5=4, wild=2)
    missing = dict(weights)
    del missing["B9"]
    unknown = {**weights, "not-a-card": 1}

    for invalid in (missing, unknown):
        response = client.post("/api/games", json={"card_weights": invalid})
        assert response.status_code == 422

    fractional = client.post(
        "/api/games",
        json={"deck": "finite", "card_weights": _card_weights(R5=1.5)},
    )
    assert fractional.status_code == 422

    wilds_only = client.post(
        "/api/games",
        json={"card_weights": _card_weights(wild=4, wild_draw_four=4)},
    )
    assert wilds_only.status_code == 422


def test_local_points_accepts_the_extended_limit_range_and_endless_mode(
    client: TestClient,
) -> None:
    limited = _create(client, match_mode="points", point_limit=25)
    endless = _create(client, match_mode="points", point_limit=0)

    assert limited["match"]["point_limit"] == 25
    assert endless["match"]["point_limit"] is None
    response = client.post(
        "/api/games",
        json={"match_mode": "points", "point_limit": 1_000_001},
    )
    assert response.status_code == 422


def test_local_points_last_round_includes_every_final_hand(
    client: TestClient,
) -> None:
    view = _create(
        client,
        seed=73,
        bots=_bots("greedy", "aggressive"),
        match_mode="points",
    )

    for _ in range(1_000):
        if view["status"] != "playing":
            break
        actions = view["legal_actions"]
        plays = [action for action in actions if action["kind"] == "play"]
        response = client.post(
            f"/api/games/{view['game_id']}/actions",
            json={
                "revision": view["revision"],
                "action_id": (plays or actions)[0]["id"],
            },
        )
        assert response.status_code == 200, response.text
        view = response.json()
    else:
        pytest.fail(
            "local points round did not terminate within the action cap"
        )

    last_round = view["match"]["last_round"]
    assert [hand["seat"] for hand in last_round["hands"]] == [0, 1, 2]
    winner_hand = last_round["hands"][view["winner"]]
    assert winner_hand == {"seat": view["winner"], "cards": [], "points": 0}
    for hand in last_round["hands"]:
        assert hand["points"] == sum(
            card_points(_card_from_json(serialized))
            for serialized in hand["cards"]
        )


def test_api_accepts_nine_bots_for_a_ten_player_round(
    client: TestClient,
) -> None:
    view = _create(client, seed=428, bots=_bots(*["random"] * 9))

    assert len(view["players"]) == 10
    assert [player["bot_name"] for player in _cyclic_from_human(view)] == (
        ["random"] * 9
    )
    assert [player["name"] for player in _cyclic_from_human(view)] == [
        f"Bot {index}" for index in range(1, 10)
    ]


def test_named_bots_shuffled_seats_and_random_starter(
    client: TestClient,
) -> None:
    roster = [
        {"bot": "greedy", "name": "Alpha"},
        {"bot": "aggressive", "name": "Beta"},
        {"bot": "defensive", "name": "Gamma"},
    ]

    plain = _create(client, seed=0, bots=roster)
    shuffled = _create(client, seed=0, bots=roster, shuffle_seats=True)

    assert [player["name"] for player in _cyclic_from_human(plain)] == [
        "Alpha",
        "Beta",
        "Gamma",
    ]
    assert {player["name"] for player in _cyclic_from_human(shuffled)} == {
        "Alpha",
        "Beta",
        "Gamma",
    }
    assert [player["name"] for player in _cyclic_from_human(shuffled)] != [
        "Alpha",
        "Beta",
        "Gamma",
    ]
    assert plain["players"][plain["human_seat"]]["name"] == "You"
    assert plain["current_player"] == plain["human_seat"]


def test_create_game_names_the_human_seat(client: TestClient) -> None:
    default_view = _create(client)
    assert default_view["players"][default_view["human_seat"]]["name"] == "You"

    named = _create(client, human_name="  Test Player  ")
    assert named["players"][named["human_seat"]]["name"] == "Test Player"
    assert named["players"][named["human_seat"]]["kind"] == "human"

    blank = _create(client, human_name="   ")
    assert blank["players"][blank["human_seat"]]["name"] == "You"


@pytest.mark.parametrize(
    "body",
    [
        {"bots": [], "seed": 1},
        {"bots": [{"bot": "random"}] * 10, "seed": 1},
        {"bots": [{"bot": "unknown"}], "seed": 1},
        {"bots": ["greedy"], "seed": 1},
        {"bots": [{"bot": "greedy"}], "seed": True},
        {"bots": [{"bot": "greedy", "name": "x" * 25}], "seed": 1},
        {"bots": [{"bot": "greedy", "name": 7}], "seed": 1},
        {"bots": [{"bot": "greedy", "surprise": 1}], "seed": 1},
        {"bots": [{"bot": "greedy"}], "seed": 1, "shuffle_seats": "yes"},
        {"bots": [{"bot": "greedy"}], "seed": 1, "human_name": "x" * 25},
        {"bots": [{"bot": "greedy"}], "seed": 1, "human_name": 7},
        {"bots": [{"bot": "greedy"}], "seed": 1, "surprise": "field"},
        {"bots": [{"bot": "greedy"}], "seed": 1, "decks": 0},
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
        json={"bots": [{"bot": "greedy"}], "seed": 1},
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
    view = _create(client, seed=73, bots=_bots("greedy", "aggressive"))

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


def test_meta_has_no_public_url_until_one_is_configured(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv(PUBLIC_URL_ENV, raising=False)
    client = TestClient(create_app(GameService()))

    assert client.get("/api/meta").json()["public_url"] is None


def test_meta_publishes_the_configured_public_origin() -> None:
    client = TestClient(
        create_app(
            GameService(), public_url="https://uno.example.com/lobby?a=1"
        )
    )

    body = client.get("/api/meta").json()

    assert body["public_url"] == "https://uno.example.com"


def test_meta_public_url_falls_back_to_the_environment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(PUBLIC_URL_ENV, "https://uno.example.com:8443")
    client = TestClient(create_app(GameService()))

    assert (
        client.get("/api/meta").json()["public_url"]
        == "https://uno.example.com:8443"
    )


def test_meta_ignores_an_unusable_public_url() -> None:
    client = TestClient(create_app(GameService(), public_url="uno.example.com"))

    assert client.get("/api/meta").json()["public_url"] is None


def test_parser_normalizes_the_public_url_and_rejects_junk() -> None:
    args = build_parser().parse_args(
        ["--public-url", "https://uno.example.com/"]
    )

    assert args.public_url == "https://uno.example.com"
    assert build_parser().parse_args([]).public_url is None

    with pytest.raises(SystemExit):
        build_parser().parse_args(["--public-url", "ftp://uno.example.com"])

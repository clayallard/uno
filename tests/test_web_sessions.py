"""Direct tests for the in-memory web game session boundary."""

from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor

import pytest

from uno.engine import (
    DEFAULT_RULES,
    OFFICIAL_RULES,
    DrawCard,
    PlayCard,
    legal_actions,
    step,
)
from uno.web.session import (
    AutoplayLimitError,
    GameNotFoundError,
    GameService,
    InvalidActionError,
    InvalidGameOptionsError,
    RevisionConflictError,
)


def _bots(*strategies: str) -> tuple[dict[str, str], ...]:
    return tuple({"bot": strategy} for strategy in strategies)


def _without_id(view: dict[str, object]) -> dict[str, object]:
    return {key: value for key, value in view.items() if key != "game_id"}


def _without_recent_events(view: dict[str, object]) -> dict[str, object]:
    return {key: value for key, value in view.items() if key != "recent_events"}


def _cyclic_from_human(view: dict[str, object]) -> list[dict[str, object]]:
    """Return the non-human players clockwise from the human's seat."""

    players = view["players"]
    human_seat = view["human_seat"]
    count = len(players)  # type: ignore[arg-type]
    return [
        players[(human_seat + offset) % count]  # type: ignore[index,operator]
        for offset in range(1, count)
    ]


def test_create_returns_a_human_turn_and_only_public_state() -> None:
    view = GameService().create_game(_bots("greedy", "defensive"), 714)

    assert len(view["game_id"]) >= 32  # type: ignore[arg-type]
    assert view["revision"] == 0
    assert "seed" not in view
    assert view["current_player"] == view["human_seat"]
    assert view["status"] == "playing"
    assert view["legal_actions"]
    human = view["players"][view["human_seat"]]  # type: ignore[index]
    assert human["name"] == "You"
    assert human["kind"] == "human"
    assert human["bot_name"] is None
    assert [player["bot_name"] for player in _cyclic_from_human(view)] == [
        "greedy",
        "defensive",
    ]
    assert [player["name"] for player in _cyclic_from_human(view)] == [
        "Bot 1",
        "Bot 2",
    ]

    encoded = json.dumps(view)
    for private_key in (
        '"hands"',
        '"draw_pile"',
        '"rng_state"',
        '"bot_rngs"',
        '"pending_winner"',
    ):
        assert private_key not in encoded


def test_same_seed_and_bots_produce_the_same_public_game() -> None:
    service = GameService()

    first = service.create_game(_bots("random", "color", "aggressive"), 991)
    second = service.create_game(_bots("random", "color", "aggressive"), 991)

    assert first["game_id"] != second["game_id"]
    assert _without_id(first) == _without_id(second)


def test_generated_seed_remains_private() -> None:
    view = GameService().create_game(_bots("random"), None)

    assert "seed" not in view


def test_starting_player_is_seed_derived_and_varies() -> None:
    service = GameService()
    seats = {
        service.create_game(
            _bots("greedy", "aggressive", "defensive"),
            seed,
        )["human_seat"]
        for seed in range(30)
    }

    # Engine seat zero always starts, so a varying human seat is exactly a
    # varying starting player around the fixed table cycle.
    assert len(seats) > 1


def test_view_exposes_the_public_opening_flip_card() -> None:
    service = GameService()

    for seed in range(12):
        view = service.create_game(_bots("greedy", "defensive"), seed)
        starting = view["starting_card"]
        assert starting["type"] == "number"  # type: ignore[index]
        played = [
            event
            for event in view["events"]  # type: ignore[union-attr]
            if event["kind"] == "card_played"
        ]
        if played:
            # The discard advanced from the flip through each opening play.
            assert view["top_card"] == played[-1]["card"]
        else:
            assert view["top_card"] == starting


def test_opening_bot_turns_are_played_before_create_returns() -> None:
    view = GameService().create_game(_bots("greedy", "defensive"), 5)

    assert view["human_seat"] != 0
    assert view["turn_count"] > 0  # type: ignore[operator]
    assert (
        view["current_player"] == view["human_seat"]
        or view["winner"] is not None
    )
    assert view["recent_events"]


def test_unshuffled_seats_follow_the_submitted_clockwise_order() -> None:
    view = GameService().create_game(
        (
            {"bot": "greedy", "name": "Alpha"},
            {"bot": "aggressive", "name": "Beta"},
            {"bot": "defensive", "name": "Gamma"},
        ),
        11,
    )

    assert [player["name"] for player in _cyclic_from_human(view)] == [
        "Alpha",
        "Beta",
        "Gamma",
    ]
    assert [player["bot_name"] for player in _cyclic_from_human(view)] == [
        "greedy",
        "aggressive",
        "defensive",
    ]


def test_shuffled_seats_are_deterministic_and_can_differ() -> None:
    service = GameService()
    roster = (
        {"bot": "greedy", "name": "Alpha"},
        {"bot": "aggressive", "name": "Beta"},
        {"bot": "defensive", "name": "Gamma"},
    )

    plain = service.create_game(roster, 0)
    shuffled = service.create_game(roster, 0, shuffle_seats=True)
    repeated = service.create_game(roster, 0, shuffle_seats=True)

    assert _without_id(shuffled) == _without_id(repeated)
    assert [player["name"] for player in _cyclic_from_human(plain)] == [
        "Alpha",
        "Beta",
        "Gamma",
    ]
    assert [player["name"] for player in _cyclic_from_human(shuffled)] != [
        "Alpha",
        "Beta",
        "Gamma",
    ]
    # Shuffling seats never renames anyone: names travel with their bot.
    shuffled_players = _cyclic_from_human(shuffled)
    assert {player["name"] for player in shuffled_players} == {
        "Alpha",
        "Beta",
        "Gamma",
    }
    by_name = {
        player["name"]: player["bot_name"] for player in shuffled_players
    }
    assert by_name == {
        "Alpha": "greedy",
        "Beta": "aggressive",
        "Gamma": "defensive",
    }


def test_bot_names_default_trim_and_deduplicate_nothing() -> None:
    view = GameService().create_game(
        (
            {"bot": "greedy"},
            {"bot": "random", "name": "  Zippy  "},
            {"bot": "defensive", "name": "   "},
        ),
        21,
    )

    assert [player["name"] for player in _cyclic_from_human(view)] == [
        "Bot 1",
        "Zippy",
        "Bot 3",
    ]


def test_service_supports_a_full_ten_player_table() -> None:
    view = GameService().create_game(_bots(*["random"] * 9), 428)

    assert len(view["players"]) == 10  # type: ignore[arg-type]
    assert [player["bot_name"] for player in _cyclic_from_human(view)] == (
        ["random"] * 9
    )
    assert [player["name"] for player in _cyclic_from_human(view)] == [
        f"Bot {index}" for index in range(1, 10)
    ]


def test_wild_color_choices_are_distinct_atomic_actions() -> None:
    view = GameService().create_game(_bots("random"), 0)
    wild_actions = [
        action
        for action in view["legal_actions"]  # type: ignore[union-attr]
        if action.get("card", {}).get("type")  # type: ignore[union-attr]
        in {"wild", "wild_draw_four"}
    ]

    assert wild_actions
    assert len({action["id"] for action in wild_actions}) == len(wild_actions)
    for card_type in {action["card"]["type"] for action in wild_actions}:
        declared = {
            action["declared_color"]
            for action in wild_actions
            if action["card"]["type"] == card_type
        }
        assert declared == {"R", "Y", "G", "B"}


def test_official_draw_exposes_the_human_play_or_pass_micro_phase() -> None:
    service = GameService()
    initial = service.create_game(_bots("random"), 1, OFFICIAL_RULES)
    draw = next(
        action
        for action in initial["legal_actions"]  # type: ignore[union-attr]
        if action["kind"] == "draw"
    )

    drawn = service.submit_action(
        initial["game_id"],  # type: ignore[arg-type]
        0,
        draw["id"],
    )

    assert drawn["current_player"] == drawn["human_seat"]
    assert {action["kind"] for action in drawn["legal_actions"]} == {  # type: ignore[union-attr]
        "play",
        "pass",
    }
    assert drawn["drawn_card"] is not None
    assert all(
        action["card"] == drawn["drawn_card"]
        for action in drawn["legal_actions"]  # type: ignore[union-attr]
        if action["kind"] == "play"
    )
    assert drawn["draw_pile_size"] is not None
    assert drawn["rules"] == {
        "deck_rule": "finite",
        "num_decks": 1,
        "stacking_rule": "off",
        "wd4_rule": "no_color_match",
        "draw_rule": "draw_one_may_play",
        "hand_size": 7,
    }


def test_default_forced_draw_waits_for_the_human_acknowledgement() -> None:
    service = GameService()

    for seed in range(500):
        initial = service.create_game(_bots("random"), seed, DEFAULT_RULES)
        if initial["status"] != "playing":
            continue
        game_id = initial["game_id"]
        session = service._sessions[game_id]  # type: ignore[index]
        draw = next(
            action
            for action in initial["legal_actions"]  # type: ignore[union-attr]
            if action["kind"] == "draw"
        )
        drawn_state, _ = step(session.state, DrawCard())
        available = legal_actions(drawn_state)
        if len(available) == 1 and isinstance(available[0], PlayCard):
            break
    else:
        pytest.fail("could not find a forced non-wild draw")

    human_seat = initial["human_seat"]
    drawn = service.submit_action(
        game_id,  # type: ignore[arg-type]
        initial["revision"],  # type: ignore[arg-type]
        draw["id"],  # type: ignore[index]
    )

    # The server no longer plays the forced card silently: the human stays
    # on turn with the drawn card exposed and exactly one play to confirm.
    assert drawn["current_player"] == human_seat
    assert drawn["drawn_card"] is not None
    assert [
        action["kind"]
        for action in drawn["legal_actions"]  # type: ignore[union-attr]
    ] == ["play"]
    assert drawn["legal_actions"][0]["card"] == drawn["drawn_card"]  # type: ignore[index]
    assert any(
        event["kind"] == "cards_drawn" and event["player"] == human_seat
        for event in drawn["recent_events"]  # type: ignore[union-attr]
    )
    assert not any(
        event["kind"] == "card_played" and event["player"] == human_seat
        for event in drawn["recent_events"]  # type: ignore[union-attr]
    )

    resolved = service.submit_action(
        game_id,  # type: ignore[arg-type]
        drawn["revision"],  # type: ignore[arg-type]
        drawn["legal_actions"][0]["id"],  # type: ignore[index]
    )

    assert resolved["drawn_card"] is None
    assert service._sessions[game_id].state.drawn_card is None  # type: ignore[index]
    assert any(
        event["kind"] == "card_played" and event["player"] == human_seat
        for event in resolved["recent_events"]  # type: ignore[union-attr]
    )


def test_drawn_card_is_absent_outside_the_post_draw_phase() -> None:
    view = GameService().create_game(_bots("greedy", "defensive"), 714)

    assert view["drawn_card"] is None


def test_recent_events_cover_only_the_latest_transition() -> None:
    service = GameService()
    initial = service.create_game(_bots("greedy"), 20)
    game_id = initial["game_id"]

    assert initial["recent_events"] == initial["events"]

    first = service.submit_action(
        game_id,  # type: ignore[arg-type]
        0,
        initial["legal_actions"][0]["id"],  # type: ignore[index]
    )

    recent = first["recent_events"]
    assert recent
    assert first["events"][-len(recent) :] == recent  # type: ignore[index]
    assert len(first["events"]) == len(initial["events"]) + len(recent)  # type: ignore[arg-type]

    fetched = service.get_game(game_id)  # type: ignore[arg-type]

    assert fetched["recent_events"] == []
    assert _without_recent_events(fetched) == _without_recent_events(first)


def test_public_event_history_is_not_capped() -> None:
    service = GameService()
    view = service.create_game(_bots("random"), 1)
    all_events = list(view["events"])  # type: ignore[arg-type]

    for _ in range(200):
        if len(all_events) > 50 or view["status"] != "playing":
            break
        actions = view["legal_actions"]
        plays = [action for action in actions if action["kind"] == "play"]  # type: ignore[union-attr]
        action = plays[0] if plays else actions[0]  # type: ignore[index]
        view = service.submit_action(
            view["game_id"],  # type: ignore[arg-type]
            view["revision"],  # type: ignore[arg-type]
            action["id"],
        )
        all_events.extend(view["recent_events"])  # type: ignore[arg-type]

    assert len(all_events) > 50
    assert view["events"] == all_events

    fetched = service.get_game(view["game_id"])  # type: ignore[arg-type]
    assert fetched["events"] == all_events
    assert fetched["recent_events"] == []


def test_submit_is_atomic_and_rejects_stale_or_unknown_actions() -> None:
    service = GameService()
    initial = service.create_game(_bots("greedy"), 20)
    action_id = initial["legal_actions"][0]["id"]  # type: ignore[index]

    updated = service.submit_action(
        initial["game_id"],  # type: ignore[arg-type]
        initial["revision"],  # type: ignore[arg-type]
        action_id,
    )

    assert updated["revision"] == 1
    with pytest.raises(RevisionConflictError) as stale:
        service.submit_action(
            initial["game_id"],  # type: ignore[arg-type]
            initial["revision"],  # type: ignore[arg-type]
            action_id,
        )
    assert stale.value.current_revision == 1

    before_invalid = service.get_game(initial["game_id"])  # type: ignore[arg-type]
    with pytest.raises(InvalidActionError):
        service.submit_action(
            initial["game_id"],  # type: ignore[arg-type]
            1,
            "not-an-action",
        )
    with pytest.raises(InvalidActionError):
        service.submit_action(
            initial["game_id"],  # type: ignore[arg-type]
            1,
            "a00",
        )
    assert service.get_game(initial["game_id"]) == before_invalid  # type: ignore[arg-type]


def test_concurrent_duplicate_submission_commits_exactly_once() -> None:
    service = GameService()
    initial = service.create_game(_bots("greedy"), 82)
    game_id = initial["game_id"]
    action_id = initial["legal_actions"][0]["id"]  # type: ignore[index]

    def submit() -> dict[str, object]:
        return service.submit_action(game_id, 0, action_id)  # type: ignore[arg-type]

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = (pool.submit(submit), pool.submit(submit))

    successes = []
    conflicts = []
    for future in futures:
        try:
            successes.append(future.result())
        except RevisionConflictError as error:
            conflicts.append(error)

    assert len(successes) == 1
    assert len(conflicts) == 1
    assert service.get_game(game_id)["revision"] == 1  # type: ignore[arg-type]


def test_autoplay_limit_rolls_back_the_entire_transaction() -> None:
    service = GameService(max_bot_actions=1)
    # Seed 3 seats the human at engine seat zero, so creation needs no
    # opening bot turns and the submit itself must exceed the limit.
    initial = service.create_game(
        _bots("greedy", "aggressive", "defensive"),
        3,
    )
    assert initial["human_seat"] == 0
    game_id = initial["game_id"]
    action_id = initial["legal_actions"][0]["id"]  # type: ignore[index]
    session = service._sessions[game_id]  # type: ignore[index]
    state_before = session.state
    rng_states_before = tuple(
        rng.getstate() for rng in session.bot_rngs if rng is not None
    )

    with pytest.raises(AutoplayLimitError):
        service.submit_action(game_id, 0, action_id)  # type: ignore[arg-type]

    assert _without_recent_events(
        service.get_game(game_id)  # type: ignore[arg-type]
    ) == _without_recent_events(initial)
    assert session.state == state_before
    assert (
        tuple(rng.getstate() for rng in session.bot_rngs if rng is not None)
        == rng_states_before
    )


@pytest.mark.parametrize(
    "bots",
    [
        (),
        ({"bot": "random"},) * 10,
        ({"bot": "unknown"},),
        "random",
        ("random",),
        ({"name": "No strategy"},),
        ({"bot": "greedy", "name": 7},),
        ({"bot": "greedy", "name": "x" * 25},),
        ({"bot": "greedy", "surprise": "key"},),
    ],
)
def test_create_rejects_invalid_bot_rosters(bots: object) -> None:
    with pytest.raises(InvalidGameOptionsError):
        GameService().create_game(bots, 1)  # type: ignore[arg-type]


@pytest.mark.parametrize("seed", [True, 1.5, "1"])
def test_create_rejects_non_integer_seeds(seed: object) -> None:
    with pytest.raises(InvalidGameOptionsError):
        GameService().create_game(_bots("random"), seed)  # type: ignore[arg-type]


def test_create_rejects_non_boolean_shuffle_flags() -> None:
    with pytest.raises(InvalidGameOptionsError):
        GameService().create_game(
            _bots("random"),
            1,
            shuffle_seats="yes",  # type: ignore[arg-type]
        )


def test_delete_removes_the_session() -> None:
    service = GameService()
    game_id = service.create_game(_bots("random"), 10)["game_id"]

    service.delete_game(game_id)  # type: ignore[arg-type]

    with pytest.raises(GameNotFoundError):
        service.get_game(game_id)  # type: ignore[arg-type]
    with pytest.raises(GameNotFoundError):
        service.delete_game(game_id)  # type: ignore[arg-type]


def test_service_can_play_a_complete_three_opponent_round() -> None:
    service = GameService()
    view = service.create_game(
        _bots("greedy", "aggressive", "defensive"),
        440,
        DEFAULT_RULES,
    )

    for _ in range(2_000):
        if view["status"] != "playing":
            break
        actions = view["legal_actions"]
        plays = [action for action in actions if action["kind"] == "play"]  # type: ignore[index]
        action = plays[0] if plays else actions[0]  # type: ignore[index]
        view = service.submit_action(
            view["game_id"],  # type: ignore[arg-type]
            view["revision"],  # type: ignore[arg-type]
            action["id"],
        )
    else:
        pytest.fail("seeded web game did not finish in 2,000 human actions")

    assert view["status"] in {"won", "lost"}
    assert view["winner"] in {0, 1, 2, 3}
    assert view["legal_actions"] == []
    winner_flags = [player["is_winner"] for player in view["players"]]  # type: ignore[union-attr]
    assert winner_flags.count(True) == 1
    assert view["players"][view["winner"]]["is_winner"] is True  # type: ignore[index]
    # The engine advances current_player past the winner before ending, so a
    # finished round must not highlight anyone as the current turn.
    assert all(
        player["is_current"] is False
        for player in view["players"]  # type: ignore[union-attr]
    )

    terminal = view.copy()
    with pytest.raises(InvalidActionError):
        service.submit_action(
            view["game_id"],  # type: ignore[arg-type]
            view["revision"],  # type: ignore[arg-type]
            "a0",
        )
    assert _without_recent_events(
        service.get_game(view["game_id"])  # type: ignore[arg-type]
    ) == _without_recent_events(terminal)

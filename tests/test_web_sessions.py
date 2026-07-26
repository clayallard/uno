"""Direct tests for the in-memory web game session boundary."""

from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace

import pytest

from uno.engine import (
    DEFAULT_RULES,
    OFFICIAL_RULES,
    DrawCard,
    PlayCard,
    card_points,
    legal_actions,
    step,
)
from uno.engine.cards import Card, CardType, Color
from uno.web.session import (
    AutoplayLimitError,
    GameNotFoundError,
    GameService,
    GameStateError,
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


@pytest.mark.parametrize("crown_rule", ["rotation", "winner"])
def test_koth_with_bots_exposes_crown_and_supports_rematches(
    crown_rule: str,
) -> None:
    service = GameService()
    view = service.create_game(
        _bots("greedy", "aggressive"),
        73,
        match_mode="koth",
        crown_rule=crown_rule,
    )

    assert view["match"]["mode"] == "koth"
    assert view["match"]["crown_rule"] == crown_rule
    assert len(view["match"]["rotation"]) == 3
    assert all(player["score"] == 0 for player in view["players"])

    for _ in range(1_000):
        if view["status"] != "playing":
            break
        actions = view["legal_actions"]
        plays = [action for action in actions if action["kind"] == "play"]
        chosen = (plays or actions)[0]
        view = service.submit_action(
            view["game_id"], view["revision"], chosen["id"]
        )
    else:
        pytest.fail("local KOTH round did not terminate within the action cap")

    assert view["status"] in {"won", "lost"}
    assert view["match"]["last_round"]["winner_seat"] == view["winner"]
    if crown_rule == "winner":
        # The first round has no king, so its winner takes the crown but
        # scores nothing: only a win made while crowned is worth a point.
        assert view["match"]["king_seat"] == view["winner"]
        assert view["players"][view["winner"]]["score"] == 0

    next_round = service.rematch(view["game_id"])
    assert next_round["status"] == "playing"
    assert next_round["match"]["crown_rule"] == crown_rule

    with pytest.raises(GameStateError):
        service.rematch(next_round["game_id"])


def test_points_scores_the_other_hands_and_carries_across_rematches() -> None:
    service = GameService()
    view = service.create_game(
        _bots("greedy", "aggressive"),
        73,
        match_mode="points",
        point_limit=5_000,
    )

    assert view["round"] == 1
    assert view["match"] == {
        "mode": "points",
        "point_limit": 5_000,
        "match_winner_seat": None,
        "last_round": None,
    }
    assert all(player["score"] == 0 for player in view["players"])

    for _ in range(1_000):
        if view["status"] != "playing":
            break
        actions = view["legal_actions"]
        plays = [action for action in actions if action["kind"] == "play"]
        chosen = (plays or actions)[0]
        view = service.submit_action(
            view["game_id"], view["revision"], chosen["id"]
        )
    else:
        pytest.fail(
            "local points round did not terminate within the action cap"
        )

    game_id = view["game_id"]
    session = service._sessions[game_id]
    winner = view["winner"]
    expected = sum(
        card_points(card)
        for seat, hand in enumerate(session.state.hands)
        if seat != winner
        for card in hand
    )
    last_round = view["match"]["last_round"]
    assert last_round["winner_seat"] == winner
    assert last_round["points"] == expected
    assert last_round["match_over"] is False
    assert [hand["seat"] for hand in last_round["hands"]] == [0, 1, 2]
    assert last_round["hands"][winner] == {
        "seat": winner,
        "cards": [],
        "points": 0,
    }
    assert last_round["hands"][-1]["points"] == sum(
        card_points(card) for card in session.state.hands[-1]
    )
    assert view["players"][winner]["score"] == expected

    next_round = service.rematch(game_id)
    assert next_round["round"] == 2
    assert next_round["players"][winner]["score"] == expected


def test_points_match_over_rematch_resets_scores_and_endless_never_ends() -> (
    None
):
    service = GameService()
    view = service.create_game(
        _bots("greedy", "aggressive"),
        73,
        match_mode="points",
        point_limit=0,
    )

    for _ in range(1_000):
        if view["status"] != "playing":
            break
        actions = view["legal_actions"]
        plays = [action for action in actions if action["kind"] == "play"]
        chosen = (plays or actions)[0]
        view = service.submit_action(
            view["game_id"], view["revision"], chosen["id"]
        )
    else:
        pytest.fail(
            "local points round did not terminate within the action cap"
        )

    game_id = view["game_id"]
    session = service._sessions[game_id]
    winner = view["winner"]
    session.scores[winner] = 9_999
    session.round_scored = False
    service._record_round_result(session)
    endless = service.get_game(game_id)
    assert endless["match"]["point_limit"] is None
    assert endless["match"]["last_round"]["match_over"] is False

    session.point_limit = 50
    session.scores[winner] = 50
    session.round_scored = False
    service._record_round_result(session)
    assert session.match_winner_seat == winner

    reset = service.rematch(game_id)
    assert reset["round"] == 2
    assert reset["match"]["match_winner_seat"] is None
    assert all(player["score"] == 0 for player in reset["players"])


@pytest.mark.parametrize("point_limit", [-5, 1_000_001])
def test_points_rejects_invalid_point_limits(point_limit: int) -> None:
    with pytest.raises(InvalidGameOptionsError):
        GameService().create_game(_bots("greedy"), 73, point_limit=point_limit)


@pytest.mark.parametrize("point_limit", [0, 1, 50, 1_000_000])
def test_points_accepts_valid_point_limits(point_limit: int) -> None:
    view = GameService().create_game(
        _bots("greedy"), 73, match_mode="points", point_limit=point_limit
    )
    assert view["match"]["point_limit"] == (point_limit or None)


def test_points_defaults_to_a_500_point_limit() -> None:
    view = GameService().create_game(_bots("greedy"), 73, match_mode="points")

    assert view["match"]["point_limit"] == 500


def test_a_rematch_starts_the_event_log_over() -> None:
    """The log belongs to the round, not the match.

    Rematches appended to the previous round's log, so it grew for as long as
    the match ran (reported 2026-07-13). An online room's deal already started
    a fresh log; the local table now does the same.
    """

    service = GameService()
    view = service.create_game(_bots("greedy", "aggressive"), 73)

    for _ in range(1_000):
        if view["status"] != "playing":
            break
        actions = view["legal_actions"]
        plays = [action for action in actions if action["kind"] == "play"]
        chosen = (plays or actions)[0]
        view = service.submit_action(
            view["game_id"], view["revision"], chosen["id"]
        )
    else:
        pytest.fail("the round did not terminate within the action cap")

    finished = view["events"]
    assert len(finished) > 1

    next_round = service.rematch(view["game_id"])

    # The new log holds this deal's opening turns and nothing that came before.
    assert next_round["events"] == next_round["recent_events"]
    assert len(next_round["events"]) < len(finished)  # type: ignore[arg-type]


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


def test_human_name_defaults_trims_and_flows_to_the_human_seat() -> None:
    service = GameService()

    default_view = service.create_game(_bots("greedy"), 714)
    human = default_view["players"][default_view["human_seat"]]  # type: ignore[index]
    assert human["name"] == "You"

    named = service.create_game(_bots("greedy"), 714, human_name="  Test Player  ")
    assert named["players"][named["human_seat"]]["name"] == "Test Player"  # type: ignore[index]

    blank = service.create_game(_bots("greedy"), 714, human_name="   ")
    assert blank["players"][blank["human_seat"]]["name"] == "You"  # type: ignore[index]

    with pytest.raises(InvalidGameOptionsError):
        service.create_game(_bots("greedy"), 714, human_name="x" * 25)

    with pytest.raises(InvalidGameOptionsError):
        service.create_game(_bots("greedy"), 714, human_name=123)  # type: ignore[arg-type]


def test_a_rematch_keeps_the_players_name() -> None:
    service = GameService()
    view = service.create_game(
        _bots("greedy", "aggressive"), 73, human_name="Test Player"
    )
    assert view["players"][view["human_seat"]]["name"] == "Test Player"  # type: ignore[index]

    for _ in range(1_000):
        if view["status"] != "playing":
            break
        actions = view["legal_actions"]
        plays = [action for action in actions if action["kind"] == "play"]
        chosen = (plays or actions)[0]
        view = service.submit_action(
            view["game_id"], view["revision"], chosen["id"]
        )
    else:
        pytest.fail("the round did not terminate within the action cap")

    next_round = service.rematch(view["game_id"])
    human = next_round["players"][next_round["human_seat"]]  # type: ignore[index]
    assert human["name"] == "Test Player"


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
        "card_weights": None,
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


def test_web_boundary_resolves_a_final_draw_card_penalty(state_factory) -> None:
    service = GameService()
    view = service.create_game(_bots("random"), 1)
    session = service._sessions[view["game_id"]]  # type: ignore[index]
    pending = state_factory(
        hand=(Card(CardType.NUMBER, Color.RED, 1),),
        hands=((), (Card(CardType.NUMBER, Color.BLUE, 2),)),
        current_player=1,
        pending_draw=2,
        pending_type=CardType.DRAW_TWO,
        pending_winner=0,
    )

    resolved, events = service._autoplay(
        pending,
        session.bots,
        session.bot_rngs,
        session.human_seat,
    )

    assert resolved.winner == 0
    assert resolved.pending_draw == 0
    assert len(resolved.hands[1]) == len(pending.hands[1]) + 2
    assert events[-1].winner == 0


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
    # A large starting hand across a full table guarantees a long round: the
    # winner must play every one of those cards, so the log clears 50 entries
    # regardless of how efficiently the bots happen to play a given seed.
    rules = replace(DEFAULT_RULES, hand_size=15)
    view = service.create_game(
        _bots("random", "greedy", "aggressive"), 1, rules
    )
    all_events = list(view["events"])  # type: ignore[arg-type]

    for _ in range(400):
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

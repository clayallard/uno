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


def _without_id(view: dict[str, object]) -> dict[str, object]:
    return {key: value for key, value in view.items() if key != "game_id"}


def test_create_returns_a_human_turn_and_only_public_state() -> None:
    view = GameService().create_game(("greedy", "defensive"), 714)

    assert len(view["game_id"]) >= 32  # type: ignore[arg-type]
    assert view["revision"] == 0
    assert "seed" not in view
    assert view["human_seat"] == 0
    assert view["current_player"] == 0
    assert view["status"] == "playing"
    assert view["legal_actions"]
    assert [player["bot_name"] for player in view["players"]] == [  # type: ignore[index]
        None,
        "greedy",
        "defensive",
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

    first = service.create_game(("random", "color", "aggressive"), 991)
    second = service.create_game(("random", "color", "aggressive"), 991)

    assert first["game_id"] != second["game_id"]
    assert _without_id(first) == _without_id(second)


def test_generated_seed_remains_private() -> None:
    view = GameService().create_game(("random",), None)

    assert "seed" not in view


def test_opening_bot_turns_are_played_before_create_returns() -> None:
    view = GameService().create_game(("greedy", "defensive"), 3)

    assert view["turn_count"] > 0  # type: ignore[operator]
    assert view["current_player"] == 0 or view["winner"] is not None


def test_service_supports_a_full_ten_player_table() -> None:
    bot_names = ("random",) * 9

    view = GameService().create_game(bot_names, 428)

    assert len(view["players"]) == 10  # type: ignore[arg-type]
    assert [player["bot_name"] for player in view["players"][1:]] == list(  # type: ignore[index]
        bot_names
    )


def test_wild_color_choices_are_distinct_atomic_actions() -> None:
    view = GameService().create_game(("random",), 0)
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
    initial = service.create_game(("random",), 1, OFFICIAL_RULES)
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

    assert drawn["current_player"] == 0
    assert {action["kind"] for action in drawn["legal_actions"]} == {  # type: ignore[union-attr]
        "play",
        "pass",
    }
    assert drawn["draw_pile_size"] is not None
    assert drawn["rules"] == {
        "deck_rule": "finite",
        "num_decks": 1,
        "stacking_rule": "off",
        "wd4_rule": "no_color_match",
        "draw_rule": "draw_one_may_play",
        "hand_size": 7,
    }


def test_default_draw_automatically_plays_an_unambiguous_card() -> None:
    service = GameService()

    for seed in range(500):
        initial = service.create_game(("random",), seed, DEFAULT_RULES)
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

    updated = service.submit_action(
        game_id,  # type: ignore[arg-type]
        initial["revision"],  # type: ignore[arg-type]
        draw["id"],  # type: ignore[index]
    )

    assert service._sessions[game_id].state.drawn_card is None  # type: ignore[index]
    assert any(
        event["kind"] == "cards_drawn" and event["player"] == 0
        for event in updated["events"]  # type: ignore[union-attr]
    )
    assert any(
        event["kind"] == "card_played" and event["player"] == 0
        for event in updated["events"]  # type: ignore[union-attr]
    )


def test_submit_is_atomic_and_rejects_stale_or_unknown_actions() -> None:
    service = GameService()
    initial = service.create_game(("greedy",), 20)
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
    initial = service.create_game(("greedy",), 82)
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
    initial = service.create_game(
        ("greedy", "aggressive", "defensive"),
        440,
    )
    game_id = initial["game_id"]
    action_id = initial["legal_actions"][0]["id"]  # type: ignore[index]
    session = service._sessions[game_id]  # type: ignore[index]
    state_before = session.state
    rng_states_before = tuple(rng.getstate() for rng in session.bot_rngs)

    with pytest.raises(AutoplayLimitError):
        service.submit_action(game_id, 0, action_id)  # type: ignore[arg-type]

    assert service.get_game(game_id) == initial  # type: ignore[arg-type]
    assert session.state == state_before
    assert (
        tuple(rng.getstate() for rng in session.bot_rngs) == rng_states_before
    )


@pytest.mark.parametrize(
    "bots",
    [(), ("random",) * 10, ("unknown",), "random"],
)
def test_create_rejects_invalid_bot_rosters(bots: object) -> None:
    with pytest.raises(InvalidGameOptionsError):
        GameService().create_game(bots, 1)  # type: ignore[arg-type]


@pytest.mark.parametrize("seed", [True, 1.5, "1"])
def test_create_rejects_non_integer_seeds(seed: object) -> None:
    with pytest.raises(InvalidGameOptionsError):
        GameService().create_game(("random",), seed)  # type: ignore[arg-type]


def test_delete_removes_the_session() -> None:
    service = GameService()
    game_id = service.create_game(("random",), 10)["game_id"]

    service.delete_game(game_id)  # type: ignore[arg-type]

    with pytest.raises(GameNotFoundError):
        service.get_game(game_id)  # type: ignore[arg-type]
    with pytest.raises(GameNotFoundError):
        service.delete_game(game_id)  # type: ignore[arg-type]


def test_service_can_play_a_complete_three_opponent_round() -> None:
    service = GameService()
    view = service.create_game(
        ("greedy", "aggressive", "defensive"),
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

    terminal = view.copy()
    with pytest.raises(InvalidActionError):
        service.submit_action(
            view["game_id"],  # type: ignore[arg-type]
            view["revision"],  # type: ignore[arg-type]
            "a0",
        )
    assert service.get_game(view["game_id"]) == terminal  # type: ignore[arg-type]

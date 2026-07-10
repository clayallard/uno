"""Information hiding and deterministic replay guarantees."""

import random
from dataclasses import replace

import pytest

from uno.engine.actions import DrawCard, Pass, PlayCard
from uno.engine.cards import Card, CardType, Color
from uno.engine.game import (
    IllegalActionError,
    legal_actions,
    new_game,
    observe,
    step,
)
from uno.engine.rules import (
    DEFAULT_RULES,
    DeckRule,
    DrawRule,
    Rules,
)
from uno.engine.state import CardsDrawn


def test_observation_contains_own_hand_and_public_counts_only(
    state_factory,
) -> None:
    hands = (
        (
            Card(CardType.NUMBER, Color.RED, 1),
            Card(CardType.WILD),
        ),
        (Card(CardType.NUMBER, Color.BLUE, 2),),
        (
            Card(CardType.SKIP, Color.GREEN),
            Card(CardType.NUMBER, Color.YELLOW, 3),
            Card(CardType.WILD_DRAW_FOUR),
        ),
    )
    state = state_factory(
        hand=hands[1],
        hands=hands,
        current_player=1,
        direction=-1,
        pending_draw=2,
        pending_type=CardType.DRAW_TWO,
    )

    observation = observe(state, 0)

    assert observation.player == 0
    assert observation.hand == hands[0]
    assert observation.hand_counts == (2, 1, 3)
    assert observation.top_card == state.top_card
    assert observation.active_color == state.active_color
    assert observation.direction == -1
    assert observation.pending_draw == 2
    assert observation.pending_type is CardType.DRAW_TWO
    assert observation.current_player == 1
    assert observation.discard_pile == state.discard_history
    assert observation.rules == state.rules
    assert not hasattr(observation, "hands")
    assert not hasattr(observation, "draw_pile")
    assert not hasattr(observation, "rng_state")
    assert not hasattr(observation, "pending_winner")


def test_drawn_card_is_visible_only_to_current_owner(
    state_factory,
) -> None:
    drawn = Card(CardType.NUMBER, Color.RED, 2)
    hands = (
        (drawn, Card(CardType.NUMBER, Color.BLUE, 1)),
        (Card(CardType.NUMBER, Color.GREEN, 3),),
    )
    state = state_factory(
        hand=hands[0],
        hands=hands,
        drawn_card=drawn,
    )

    assert observe(state, 0).drawn_card == drawn
    assert observe(state, 1).drawn_card is None


@pytest.mark.parametrize(
    ("deck_rule", "expected_size"),
    [(DeckRule.INFINITE, None), (DeckRule.FINITE, 93)],
)
def test_observation_reports_only_finite_draw_pile_size(
    deck_rule: DeckRule, expected_size: int | None
) -> None:
    rules = replace(DEFAULT_RULES, deck_rule=deck_rule)
    state = new_game(rules, 2, seed=1)
    opening_penalty = 2 if state.top_card.type is CardType.DRAW_TWO else 0
    if deck_rule is DeckRule.FINITE:
        expected_size -= opening_penalty

    observation = observe(state, 0)

    assert observation.draw_pile_size == expected_size
    assert not hasattr(observation, "draw_pile")


@pytest.mark.parametrize("player", [-1, 3, True, 1.5, "0"])
def test_observe_rejects_invalid_player(player: object) -> None:
    state = new_game(DEFAULT_RULES, 3, seed=2)

    with pytest.raises(ValueError):
        observe(state, player)  # type: ignore[arg-type]


def test_draw_event_reveals_count_but_not_card_identity(
    state_factory,
) -> None:
    state = state_factory(hand=())

    _, events = step(state, DrawCard())

    event = events[-1]
    assert isinstance(event, CardsDrawn)
    assert event.player == 0
    assert event.count == 1
    assert not hasattr(event, "cards")
    assert not hasattr(event, "card")


def test_observation_keeps_public_history_after_physical_reshuffle(
    state_factory,
) -> None:
    blue_one = Card(CardType.NUMBER, Color.BLUE, 1)
    green_two = Card(CardType.NUMBER, Color.GREEN, 2)
    top = Card(CardType.NUMBER, Color.RED, 5)
    history = (blue_one, green_two, top)
    rules = replace(
        DEFAULT_RULES,
        deck_rule=DeckRule.FINITE,
        draw_rule=DrawRule.DRAW_ONE_PASS,
    )
    state = state_factory(
        hand=(),
        rules=rules,
        draw_pile=(),
        discard_pile=history,
        discard_history=history,
    )

    next_state, _ = step(state, DrawCard())

    assert next_state.discard_pile == (top,)
    assert next_state.discard_history == history
    assert observe(next_state, 0).discard_pile == history


@pytest.mark.parametrize("deck_rule", list(DeckRule))
def test_repeating_a_step_from_same_state_is_bit_identical(
    deck_rule: DeckRule,
) -> None:
    rules = replace(
        DEFAULT_RULES,
        deck_rule=deck_rule,
        draw_rule=DrawRule.DRAW_ONE_PASS,
    )
    state = new_game(rules, 3, seed=991)

    first = step(state, DrawCard())
    second = step(state, DrawCard())

    assert first == second
    assert state.turn_count == 0


def test_global_random_calls_do_not_influence_engine_draws() -> None:
    rules = replace(DEFAULT_RULES, draw_rule=DrawRule.DRAW_ONE_PASS)
    state = new_game(rules, 3, seed=100)
    expected = step(state, DrawCard())

    random.seed(999_999)
    for _ in range(100):
        random.random()

    assert step(state, DrawCard()) == expected


def test_illegal_action_does_not_perturb_later_draw() -> None:
    rules = replace(DEFAULT_RULES, draw_rule=DrawRule.DRAW_ONE_PASS)
    state = new_game(rules, 3, seed=123)
    expected = step(state, DrawCard())

    with pytest.raises(IllegalActionError):
        step(state, Pass())

    assert step(state, DrawCard()) == expected


@pytest.mark.parametrize(
    "rules",
    [
        Rules(
            deck_rule=DeckRule.INFINITE,
            draw_rule=DrawRule.DRAW_ONE_MAY_PLAY,
        ),
        Rules(
            deck_rule=DeckRule.FINITE,
            draw_rule=DrawRule.DRAW_TO_MATCH,
        ),
    ],
)
def test_seeded_action_replay_produces_identical_states_and_events(
    rules: Rules,
) -> None:
    first = new_game(rules, 4, seed=444)
    second = new_game(rules, 4, seed=444)
    chooser = random.Random(81)

    for _ in range(500):
        assert first == second
        first_actions = legal_actions(first)
        second_actions = legal_actions(second)
        assert first_actions == second_actions
        if not first_actions:
            break

        plays = [
            action for action in first_actions if isinstance(action, PlayCard)
        ]
        candidates = plays or list(first_actions)
        action = chooser.choice(candidates)
        first, first_events = step(first, action)
        second, second_events = step(second, action)
        assert first_events == second_events
    else:
        pytest.fail("deterministic replay exceeded 500 actions")

    assert first.winner == second.winner


@pytest.mark.parametrize("deck_rule", list(DeckRule))
def test_different_seeds_produce_different_initial_states(
    deck_rule: DeckRule,
) -> None:
    rules = replace(DEFAULT_RULES, deck_rule=deck_rule)

    assert new_game(rules, 4, seed=1) != new_game(rules, 4, seed=2)

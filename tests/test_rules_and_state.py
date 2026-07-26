"""Configuration, state, observation, and event value tests."""

import random
from dataclasses import FrozenInstanceError

import pytest

from uno.engine.actions import DrawCard, Pass, PlayCard
from uno.engine.cards import DEFAULT_CARD_WEIGHTS, Card, CardType, Color
from uno.engine.rules import (
    DEFAULT_RULES,
    OFFICIAL_RULES,
    DeckRule,
    DrawRule,
    Rules,
    StackingRule,
    Wd4Rule,
)
from uno.engine.state import (
    CardPlayed,
    CardsDrawn,
    DeckReshuffled,
    DirectionReversed,
    GameEnded,
    GameState,
    Observation,
    TurnSkipped,
)

RED_FIVE = Card(CardType.NUMBER, Color.RED, 5)
BLUE_TWO = Card(CardType.NUMBER, Color.BLUE, 2)


def test_rule_presets_pin_every_variant_axis() -> None:
    assert (
        Rules(
            deck_rule=DeckRule.INFINITE,
            num_decks=1,
            stacking_rule=StackingRule.SAME_TYPE,
            wd4_rule=Wd4Rule.ALWAYS_PLAYABLE,
            draw_rule=DrawRule.DRAW_ONE_FORCE_PLAY,
            hand_size=7,
        )
        == DEFAULT_RULES
    )
    assert (
        Rules(
            deck_rule=DeckRule.FINITE,
            num_decks=1,
            stacking_rule=StackingRule.OFF,
            wd4_rule=Wd4Rule.NO_COLOR_MATCH,
            draw_rule=DrawRule.DRAW_ONE_MAY_PLAY,
            hand_size=7,
        )
        == OFFICIAL_RULES
    )


@pytest.mark.parametrize(
    ("field", "value", "error"),
    [
        ("deck_rule", "finite", TypeError),
        ("stacking_rule", "off", TypeError),
        ("wd4_rule", "always_playable", TypeError),
        ("draw_rule", "draw_one_pass", TypeError),
        ("num_decks", 0, ValueError),
        ("num_decks", True, ValueError),
        ("hand_size", 0, ValueError),
        ("hand_size", True, ValueError),
    ],
)
def test_rules_reject_invalid_configuration(
    field: str, value: object, error: type[Exception]
) -> None:
    with pytest.raises(error):
        Rules(**{field: value})  # type: ignore[arg-type]


@pytest.mark.parametrize(
    "weights",
    [
        DEFAULT_CARD_WEIGHTS[:-1],
        (True, *DEFAULT_CARD_WEIGHTS[1:]),
        (-1, *DEFAULT_CARD_WEIGHTS[1:]),
        (float("nan"), *DEFAULT_CARD_WEIGHTS[1:]),
        (float("inf"), *DEFAULT_CARD_WEIGHTS[1:]),
        (0,) * len(DEFAULT_CARD_WEIGHTS),
        (0,) * 52 + (4, 4),
    ],
)
def test_rules_reject_invalid_card_weights(weights: tuple[float, ...]) -> None:
    with pytest.raises(ValueError):
        Rules(card_weights=weights)


def test_finite_rules_reject_fractional_card_weights() -> None:
    weights = (1.5, *DEFAULT_CARD_WEIGHTS[1:])

    with pytest.raises(ValueError, match="whole numbers"):
        Rules(deck_rule=DeckRule.FINITE, card_weights=weights)


def test_infinite_rules_accept_and_normalize_float_card_weights() -> None:
    weights = tuple(float(weight) for weight in DEFAULT_CARD_WEIGHTS)
    rules = Rules(card_weights=weights)

    assert rules.card_weights == weights


def test_actions_are_hashable_atomic_values() -> None:
    wild = Card(CardType.WILD)

    assert PlayCard(wild, Color.GREEN) == PlayCard(wild, Color.GREEN)
    assert (
        len(
            {
                PlayCard(wild, Color.RED),
                PlayCard(wild, Color.BLUE),
                DrawCard(),
                Pass(),
            }
        )
        == 4
    )


def make_state(**overrides: object) -> GameState:
    values: dict[str, object] = {
        "rules": DEFAULT_RULES,
        "hands": ((RED_FIVE,), (BLUE_TWO,)),
        "draw_pile": (),
        "discard_pile": (BLUE_TWO,),
        "active_color": Color.BLUE,
        "current_player": 0,
        "direction": 1,
        "pending_draw": 0,
        "pending_type": None,
        "drawn_card": None,
        "winner": None,
        "turn_count": 0,
        "rng_state": random.Random(3).getstate(),
        "pending_winner": None,
    }
    values.update(overrides)
    return GameState(**values)  # type: ignore[arg-type]


def test_game_state_normalizes_zones_and_exposes_derived_values() -> None:
    state = make_state(
        hands=[[RED_FIVE], [BLUE_TWO]],
        draw_pile=[RED_FIVE],
        discard_pile=[BLUE_TWO],
    )

    assert state.hands == ((RED_FIVE,), (BLUE_TWO,))
    assert state.draw_pile == (RED_FIVE,)
    assert state.discard_pile == (BLUE_TWO,)
    assert state.top_card == BLUE_TWO
    assert state.num_players == 2
    assert not state.is_terminal


@pytest.mark.parametrize(
    "overrides",
    [
        {"hands": ()},
        {"discard_pile": ()},
        {"current_player": 2},
        {"direction": 0},
        {"pending_draw": -1},
        {"pending_type": CardType.DRAW_TWO},
        {"pending_draw": 2, "pending_type": None},
        {"pending_draw": 2, "pending_type": CardType.SKIP},
        {"drawn_card": BLUE_TWO},
        {"winner": 2},
        {"pending_winner": 2},
        {"winner": 0, "pending_winner": 1},
        {"turn_count": -1},
    ],
)
def test_game_state_rejects_broken_invariants(
    overrides: dict[str, object],
) -> None:
    with pytest.raises(ValueError):
        make_state(**overrides)


def test_game_state_is_frozen() -> None:
    state = make_state()

    with pytest.raises(FrozenInstanceError):
        state.current_player = 1


def test_observation_normalizes_public_data_and_own_hand() -> None:
    observation = Observation(
        player=0,
        hand=[RED_FIVE],
        top_card=BLUE_TWO,
        active_color=Color.BLUE,
        direction=1,
        pending_draw=0,
        pending_type=None,
        hand_counts=[1, 7],
        current_player=0,
        draw_pile_size=None,
        discard_pile=[BLUE_TWO],
        rules=DEFAULT_RULES,
        drawn_card=RED_FIVE,
    )

    assert observation.hand == (RED_FIVE,)
    assert observation.hand_counts == (1, 7)
    assert observation.discard_pile == (BLUE_TWO,)
    assert not hasattr(observation, "hands")
    assert not hasattr(observation, "draw_pile")
    assert not hasattr(observation, "rng_state")


@pytest.mark.parametrize(
    "overrides",
    [
        {"player": 2},
        {"current_player": 2},
        {"direction": 0},
        {"hand_counts": (2, 7)},
        {"hand_counts": (1, -1)},
        {"draw_pile_size": -1},
        {"discard_pile": ()},
        {"top_card": RED_FIVE},
        {"drawn_card": BLUE_TWO},
    ],
)
def test_observation_rejects_inconsistent_public_view(
    overrides: dict[str, object],
) -> None:
    values: dict[str, object] = {
        "player": 0,
        "hand": (RED_FIVE,),
        "top_card": BLUE_TWO,
        "active_color": Color.BLUE,
        "direction": 1,
        "pending_draw": 0,
        "pending_type": None,
        "hand_counts": (1, 7),
        "current_player": 0,
        "draw_pile_size": None,
        "discard_pile": (BLUE_TWO,),
        "rules": DEFAULT_RULES,
        "drawn_card": None,
    }
    values.update(overrides)

    with pytest.raises(ValueError):
        Observation(**values)  # type: ignore[arg-type]


def test_events_are_typed_immutable_values() -> None:
    events = (
        CardPlayed(0, RED_FIVE, None),
        CardsDrawn(1, 2),
        TurnSkipped(1),
        DirectionReversed(-1),
        DeckReshuffled(),
        GameEnded(0),
    )

    assert len(set(events)) == 6
    with pytest.raises(FrozenInstanceError):
        events[1].count = 3

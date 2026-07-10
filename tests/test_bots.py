"""Focused tests for the baseline bot roster."""

from __future__ import annotations

import random

import pytest

from uno.bots import (
    BOT_FACTORIES,
    BOT_NAMES,
    AggressiveBot,
    ColorControlBot,
    DefensiveBot,
    GreedyBot,
    RandomBot,
    available_bots,
    create_bot,
)
from uno.engine.actions import Action, DrawCard, Pass, PlayCard
from uno.engine.cards import Card, CardType, Color
from uno.engine.game import is_terminal, legal_actions, new_game, observe, step
from uno.engine.rules import DEFAULT_RULES
from uno.engine.state import Observation

RED_ONE = Card(CardType.NUMBER, Color.RED, 1)
BLUE_ONE = Card(CardType.NUMBER, Color.BLUE, 1)
GREEN_ONE = Card(CardType.NUMBER, Color.GREEN, 1)
GREEN_THREE = Card(CardType.NUMBER, Color.GREEN, 3)
GREEN_FOUR = Card(CardType.NUMBER, Color.GREEN, 4)
RED_NINE = Card(CardType.NUMBER, Color.RED, 9)
RED_REVERSE = Card(CardType.REVERSE, Color.RED)
RED_DRAW_TWO = Card(CardType.DRAW_TWO, Color.RED)
WILD = Card(CardType.WILD)
WD4 = Card(CardType.WILD_DRAW_FOUR)


def make_observation(
    hand: tuple[Card, ...],
    *,
    hand_counts: tuple[int, ...] | None = None,
    top_card: Card = RED_ONE,
    active_color: Color | None = Color.RED,
    drawn_card: Card | None = None,
) -> Observation:
    counts = hand_counts or (len(hand), 5, 6)
    return Observation(
        player=0,
        hand=hand,
        top_card=top_card,
        active_color=active_color,
        direction=1,
        pending_draw=0,
        pending_type=None,
        hand_counts=counts,
        current_player=0,
        draw_pile_size=None,
        discard_pile=(top_card,),
        rules=DEFAULT_RULES,
        drawn_card=drawn_card,
    )


def wild_actions(card: Card = WILD) -> tuple[PlayCard, ...]:
    return tuple(PlayCard(card, color) for color in Color)


def test_random_bot_is_uniform_over_the_supplied_actions() -> None:
    obs = make_observation((RED_ONE,))
    actions: tuple[Action, ...] = (
        PlayCard(RED_ONE),
        DrawCard(),
        Pass(),
    )
    expected = random.Random(14).choice(actions)

    actual = RandomBot().act(obs, actions, random.Random(14))

    assert actual == expected


def test_greedy_dumps_points_and_hoards_a_playable_wild() -> None:
    hand = (RED_NINE, RED_REVERSE, WILD, GREEN_THREE, GREEN_FOUR)
    obs = make_observation(hand)
    actions = (
        PlayCard(RED_NINE),
        PlayCard(RED_REVERSE),
        *wild_actions(),
        DrawCard(),
    )

    chosen = GreedyBot().act(obs, actions, random.Random(2))

    assert chosen == PlayCard(RED_REVERSE)


def test_greedy_declares_the_majority_color_when_only_a_wild_plays() -> None:
    hand = (WILD, GREEN_ONE, GREEN_THREE, RED_NINE)
    obs = make_observation(hand)
    actions = (*wild_actions(), DrawCard())

    chosen = GreedyBot().act(obs, actions, random.Random(2))

    assert chosen == PlayCard(WILD, Color.GREEN)


def test_aggressive_escalates_from_draw_two_to_wd4_near_a_threat() -> None:
    hand = (RED_DRAW_TWO, WD4, GREEN_ONE, GREEN_THREE)
    calm = make_observation(hand, hand_counts=(4, 4, 6))
    threatened = make_observation(hand, hand_counts=(4, 2, 6))
    actions = (PlayCard(RED_DRAW_TWO), *wild_actions(WD4), DrawCard())

    calm_choice = AggressiveBot().act(calm, actions, random.Random(3))
    threat_choice = AggressiveBot().act(threatened, actions, random.Random(3))

    assert calm_choice == PlayCard(RED_DRAW_TWO)
    assert threat_choice == PlayCard(WD4, Color.GREEN)


def test_defensive_spends_the_cheapest_number_and_safest_action() -> None:
    hand = (BLUE_ONE, RED_NINE, RED_REVERSE, WILD)
    obs = make_observation(hand)
    mixed_actions = (
        PlayCard(RED_NINE),
        PlayCard(BLUE_ONE),
        PlayCard(RED_REVERSE),
        *wild_actions(),
        DrawCard(),
    )

    cheap_choice = DefensiveBot().act(obs, mixed_actions, random.Random(5))
    insurance_choice = DefensiveBot().act(
        obs,
        (PlayCard(RED_REVERSE), *wild_actions(), DrawCard()),
        random.Random(5),
    )

    assert cheap_choice == PlayCard(BLUE_ONE)
    assert insurance_choice == PlayCard(RED_REVERSE)


def test_defensive_banks_a_drawn_action_when_passing_is_allowed() -> None:
    hand = (RED_REVERSE, GREEN_THREE, GREEN_FOUR)
    obs = make_observation(hand, drawn_card=RED_REVERSE)
    actions = (PlayCard(RED_REVERSE), Pass())

    chosen = DefensiveBot().act(obs, actions, random.Random(5))

    assert chosen == Pass()


def test_defensive_attacks_only_when_an_opponent_is_close() -> None:
    hand = (BLUE_ONE, RED_DRAW_TWO, WD4, GREEN_THREE, GREEN_FOUR)
    threatened = make_observation(hand, hand_counts=(5, 7, 1))
    actions = (
        PlayCard(BLUE_ONE),
        PlayCard(RED_DRAW_TWO),
        *wild_actions(WD4),
        DrawCard(),
    )

    chosen = DefensiveBot().act(threatened, actions, random.Random(5))

    assert chosen == PlayCard(WD4, Color.GREEN)


def test_color_control_spends_wild_early_on_its_deepest_color() -> None:
    hand = (WILD, WD4, GREEN_ONE, GREEN_THREE, GREEN_FOUR, RED_NINE)
    obs = make_observation(hand)
    actions = (
        PlayCard(RED_NINE),
        *wild_actions(WILD),
        *wild_actions(WD4),
        DrawCard(),
    )

    chosen = ColorControlBot().act(obs, actions, random.Random(8))

    assert chosen == PlayCard(WILD, Color.GREEN)


def test_color_control_switches_to_a_deeper_playable_suit() -> None:
    green_two = Card(CardType.NUMBER, Color.GREEN, 2)
    red_two = Card(CardType.NUMBER, Color.RED, 2)
    hand = (RED_NINE, green_two, GREEN_THREE, GREEN_FOUR)
    obs = make_observation(hand, top_card=red_two)
    actions = (PlayCard(RED_NINE), PlayCard(green_two), DrawCard())

    chosen = ColorControlBot().act(obs, actions, random.Random(8))

    assert chosen == PlayCard(green_two)


def test_all_five_strategies_make_distinct_signature_choices() -> None:
    hand = (
        BLUE_ONE,
        GREEN_ONE,
        GREEN_THREE,
        GREEN_FOUR,
        RED_REVERSE,
        RED_DRAW_TWO,
        WILD,
    )
    obs = make_observation(hand)
    actions: tuple[Action, ...] = (
        PlayCard(RED_REVERSE),
        PlayCard(RED_DRAW_TWO),
        PlayCard(BLUE_ONE),
        PlayCard(GREEN_ONE),
        *wild_actions(),
        DrawCard(),
    )
    choices = {
        "random": RandomBot().act(obs, actions, random.Random(17)),
        "greedy": GreedyBot().act(obs, actions, random.Random(1)),
        "aggressive": AggressiveBot().act(obs, actions, random.Random(1)),
        "defensive": DefensiveBot().act(obs, actions, random.Random(1)),
        "color": ColorControlBot().act(obs, actions, random.Random(1)),
    }

    assert choices == {
        "random": DrawCard(),
        "greedy": PlayCard(RED_REVERSE),
        "aggressive": PlayCard(RED_DRAW_TWO),
        "defensive": PlayCard(BLUE_ONE),
        "color": PlayCard(WILD, Color.GREEN),
    }
    assert len(set(choices.values())) == 5


@pytest.mark.parametrize(
    "bot_type",
    [RandomBot, GreedyBot, AggressiveBot, DefensiveBot, ColorControlBot],
)
def test_bots_reject_an_empty_legal_action_list(bot_type: type) -> None:
    obs = make_observation((RED_ONE,))

    with pytest.raises(ValueError, match="without legal actions"):
        bot_type().act(obs, (), random.Random(1))


def test_registry_exposes_stable_cli_names_and_fresh_bots() -> None:
    assert BOT_NAMES == (
        "random",
        "greedy",
        "aggressive",
        "defensive",
        "color",
    )
    assert tuple(BOT_FACTORIES) == BOT_NAMES
    assert available_bots() == BOT_NAMES
    assert isinstance(create_bot("random"), RandomBot)
    assert create_bot("greedy") is not create_bot("greedy")

    with pytest.raises(ValueError, match="unknown bot 'reckless'"):
        create_bot("reckless")


def test_registered_bots_finish_a_seeded_round() -> None:
    bots = tuple(create_bot(name) for name in BOT_NAMES)
    rngs = tuple(random.Random(100 + seat) for seat in range(len(bots)))
    state = new_game(DEFAULT_RULES, len(bots), seed=73)

    while not is_terminal(state) and state.turn_count < 1_000:
        player = state.current_player
        actions = legal_actions(state)
        action = bots[player].act(observe(state, player), actions, rngs[player])
        assert action in actions
        state, _ = step(state, action)

    assert state.winner is not None

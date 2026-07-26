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
from uno.engine.cards import WILD_TYPES, Card, CardType, Color
from uno.engine.game import is_terminal, legal_actions, new_game, observe, step
from uno.engine.rules import DEFAULT_RULES
from uno.engine.state import Observation

RED_ONE = Card(CardType.NUMBER, Color.RED, 1)
BLUE_ONE = Card(CardType.NUMBER, Color.BLUE, 1)
GREEN_ONE = Card(CardType.NUMBER, Color.GREEN, 1)
GREEN_THREE = Card(CardType.NUMBER, Color.GREEN, 3)
GREEN_FOUR = Card(CardType.NUMBER, Color.GREEN, 4)
RED_NINE = Card(CardType.NUMBER, Color.RED, 9)
YELLOW_FIVE = Card(CardType.NUMBER, Color.YELLOW, 5)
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
    pending_draw: int = 0,
    pending_type: CardType | None = None,
) -> Observation:
    counts = hand_counts or (len(hand), 5, 6)
    return Observation(
        player=0,
        hand=hand,
        top_card=top_card,
        active_color=active_color,
        direction=1,
        pending_draw=pending_draw,
        pending_type=pending_type,
        hand_counts=counts,
        current_player=0,
        draw_pile_size=None,
        discard_pile=(top_card,),
        rules=DEFAULT_RULES,
        drawn_card=drawn_card,
    )


def wild_actions(card: Card = WILD) -> tuple[PlayCard, ...]:
    return tuple(PlayCard(card, color) for color in Color)


def test_random_bot_plays_a_random_card_and_draws_only_when_stuck() -> None:
    obs = make_observation((RED_ONE,))

    # A playable card is always preferred over idly drawing or passing.
    with_draw: tuple[Action, ...] = (PlayCard(RED_ONE), DrawCard(), Pass())
    assert RandomBot().act(obs, with_draw, random.Random(14)) == PlayCard(
        RED_ONE
    )

    # Among several plays the choice is uniform over the plays alone; drawing
    # is never one of the options while a move exists.
    plays = (PlayCard(RED_ONE), PlayCard(BLUE_ONE), PlayCard(GREEN_ONE))
    expected = random.Random(3).choice(plays)
    assert (
        RandomBot().act(obs, (*plays, DrawCard()), random.Random(3)) == expected
    )

    # Only with nothing playable does it fall back to drawing (or passing).
    assert RandomBot().act(obs, (DrawCard(), Pass()), random.Random(1)) in (
        DrawCard(),
        Pass(),
    )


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


def test_color_control_holds_wilds_instead_of_wasting_them() -> None:
    # A wild would only re-declare a color; with a colored card in play the
    # bot keeps both the Wild and the Wild Draw Four in reserve.
    hand = (WILD, WD4, GREEN_ONE, GREEN_THREE, GREEN_FOUR, RED_NINE)
    obs = make_observation(hand)
    actions = (
        PlayCard(RED_NINE),
        *wild_actions(WILD),
        *wild_actions(WD4),
        DrawCard(),
    )

    chosen = ColorControlBot().act(obs, actions, random.Random(8))

    assert chosen == PlayCard(RED_NINE)


def test_color_control_switches_to_a_deeper_playable_suit() -> None:
    green_two = Card(CardType.NUMBER, Color.GREEN, 2)
    red_two = Card(CardType.NUMBER, Color.RED, 2)
    hand = (RED_NINE, green_two, GREEN_THREE, GREEN_FOUR)
    obs = make_observation(hand, top_card=red_two)
    actions = (PlayCard(RED_NINE), PlayCard(green_two), DrawCard())

    chosen = ColorControlBot().act(obs, actions, random.Random(8))

    assert chosen == PlayCard(green_two)


def test_rule_based_strategies_make_distinct_signature_choices() -> None:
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
        "greedy": GreedyBot().act(obs, actions, random.Random(1)),
        "aggressive": AggressiveBot().act(obs, actions, random.Random(1)),
        "defensive": DefensiveBot().act(obs, actions, random.Random(1)),
        "color": ColorControlBot().act(obs, actions, random.Random(1)),
    }

    assert choices == {
        "greedy": PlayCard(RED_REVERSE),
        "aggressive": PlayCard(RED_DRAW_TWO),
        "defensive": PlayCard(BLUE_ONE),
        # Color no longer burns the Wild here; it plays into its deepest suit.
        "color": PlayCard(GREEN_ONE),
    }
    assert len(set(choices.values())) == 4

    # Random holds its wild too: with colored plays available it plays one of
    # them, never the wild.
    for seed in range(20):
        pick = RandomBot().act(obs, actions, random.Random(seed))
        assert isinstance(pick, PlayCard)
        assert pick.card.type not in WILD_TYPES


def test_no_strategy_wastes_a_wild_when_a_colored_card_can_be_played() -> None:
    # Active color is red and the bot holds a red card plus wilds. Playing a
    # wild would only re-declare red — the classic waste — so every rule-based
    # strategy plays the colored card and keeps its wilds.
    hand = (RED_NINE, WILD, WD4, GREEN_THREE)
    obs = make_observation(hand)
    actions = (
        PlayCard(RED_NINE),
        *wild_actions(WILD),
        *wild_actions(WD4),
        DrawCard(),
    )

    for bot in (
        RandomBot(),
        GreedyBot(),
        AggressiveBot(),
        DefensiveBot(),
        ColorControlBot(),
    ):
        chosen = bot.act(obs, actions, random.Random(1))
        assert isinstance(chosen, PlayCard)
        assert chosen.card.type not in WILD_TYPES, (
            f"{type(bot).__name__} wasted a wild"
        )


def test_bots_deflect_a_pending_draw_rather_than_swallowing_it() -> None:
    # A +2 is coming in; a bot holding a matching draw card stacks it onto the
    # next player (a defensive use of the attack card) instead of drawing.
    hand = (RED_DRAW_TWO, GREEN_THREE, GREEN_FOUR)
    obs = make_observation(
        hand,
        top_card=RED_DRAW_TWO,
        pending_draw=2,
        pending_type=CardType.DRAW_TWO,
    )
    actions = (PlayCard(RED_DRAW_TWO), DrawCard())

    for bot in (
        RandomBot(),
        GreedyBot(),
        AggressiveBot(),
        DefensiveBot(),
        ColorControlBot(),
    ):
        chosen = bot.act(obs, actions, random.Random(4))
        assert chosen == PlayCard(RED_DRAW_TWO), (
            f"{type(bot).__name__} ate the penalty instead of deflecting it"
        )


def test_no_strategy_declares_a_wild_color_it_does_not_hold() -> None:
    # Active color is yellow and the bot holds NO yellow, only a forced wild.
    # Every strategy must declare a color it actually holds (green or red) —
    # never yellow (re-declaring the color it lacks) nor an empty blue.
    hand = (WD4, GREEN_ONE, GREEN_THREE, RED_NINE)
    obs = make_observation(
        hand, top_card=YELLOW_FIVE, active_color=Color.YELLOW
    )
    actions = (*wild_actions(WD4), DrawCard())

    roster = (
        RandomBot(),
        GreedyBot(),
        AggressiveBot(),
        DefensiveBot(),
        ColorControlBot(),
    )
    for bot in roster:
        for seed in range(30):
            chosen = bot.act(obs, actions, random.Random(seed))
            assert isinstance(chosen, PlayCard)
            assert chosen.declared_color in (Color.GREEN, Color.RED), (
                f"{type(bot).__name__} declared {chosen.declared_color} "
                "it does not hold"
            )


def test_all_wild_hand_changes_the_color_instead_of_re_declaring_it() -> None:
    # With nothing but wilds, re-declaring the active color reads as a wasted
    # wild; every strategy declares a different color instead.
    hand = (WILD, WD4)
    obs = make_observation(
        hand, top_card=YELLOW_FIVE, active_color=Color.YELLOW
    )
    actions = (*wild_actions(WILD), *wild_actions(WD4), DrawCard())

    roster = (
        RandomBot(),
        GreedyBot(),
        AggressiveBot(),
        DefensiveBot(),
        ColorControlBot(),
    )
    for bot in roster:
        for seed in range(30):
            chosen = bot.act(obs, actions, random.Random(seed))
            assert isinstance(chosen, PlayCard)
            assert chosen.declared_color is not Color.YELLOW, (
                f"{type(bot).__name__} re-declared the active color"
            )


def test_defensive_deflects_with_a_plus_two_and_banks_the_wild_draw_four() -> (
    None
):
    # Given both, the defensive bot deflects the penalty with the cheaper +2
    # and keeps the premium Wild Draw Four — using draw cards on defense
    # without overdoing it.
    hand = (RED_DRAW_TWO, WD4, GREEN_THREE)
    obs = make_observation(
        hand,
        top_card=RED_DRAW_TWO,
        pending_draw=2,
        pending_type=CardType.DRAW_TWO,
    )
    actions = (PlayCard(RED_DRAW_TWO), *wild_actions(WD4), DrawCard())

    chosen = DefensiveBot().act(obs, actions, random.Random(5))

    assert chosen == PlayCard(RED_DRAW_TWO)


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

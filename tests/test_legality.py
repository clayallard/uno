"""Table-driven action legality and post-draw phase tests."""

from dataclasses import replace

import pytest

from uno.engine.actions import DrawCard, Pass, PlayCard
from uno.engine.cards import Card, CardType, Color
from uno.engine.game import legal_actions
from uno.engine.rules import (
    DEFAULT_RULES,
    DrawRule,
    StackingRule,
    Wd4Rule,
)
from uno.engine.state import GameState

RED_FIVE = Card(CardType.NUMBER, Color.RED, 5)


@pytest.mark.parametrize(
    ("top", "candidate", "playable"),
    [
        (RED_FIVE, Card(CardType.NUMBER, Color.RED, 1), True),
        (RED_FIVE, Card(CardType.SKIP, Color.RED), True),
        (RED_FIVE, Card(CardType.NUMBER, Color.BLUE, 5), True),
        (RED_FIVE, Card(CardType.NUMBER, Color.BLUE, 7), False),
        (
            Card(CardType.SKIP, Color.RED),
            Card(CardType.SKIP, Color.BLUE),
            True,
        ),
        (
            Card(CardType.REVERSE, Color.YELLOW),
            Card(CardType.REVERSE, Color.GREEN),
            True,
        ),
        (
            Card(CardType.DRAW_TWO, Color.BLUE),
            Card(CardType.DRAW_TWO, Color.YELLOW),
            True,
        ),
        (
            Card(CardType.SKIP, Color.RED),
            Card(CardType.REVERSE, Color.BLUE),
            False,
        ),
    ],
)
def test_colored_card_matching_matrix(
    state_factory,
    top: Card,
    candidate: Card,
    playable: bool,
) -> None:
    state = state_factory(hand=(candidate,), top=top)

    assert (PlayCard(candidate) in legal_actions(state)) is playable
    assert DrawCard() in legal_actions(state)


def test_active_color_after_wild_controls_colored_legality(
    state_factory,
) -> None:
    green = Card(CardType.NUMBER, Color.GREEN, 2)
    red = Card(CardType.NUMBER, Color.RED, 2)
    state = state_factory(
        hand=(green, red),
        top=Card(CardType.WILD),
        active_color=Color.GREEN,
    )

    actions = legal_actions(state)
    assert PlayCard(green) in actions
    assert PlayCard(red) not in actions


def test_unset_opening_wild_color_allows_every_color(
    state_factory,
) -> None:
    hand = tuple(
        Card(CardType.NUMBER, color, number)
        for number, color in enumerate(Color)
    )
    state = state_factory(
        hand=hand,
        top=Card(CardType.WILD),
        active_color=None,
    )

    actions = legal_actions(state)
    assert all(PlayCard(card) in actions for card in hand)


@pytest.mark.parametrize("card_type", [CardType.WILD, CardType.WILD_DRAW_FOUR])
def test_wilds_have_exactly_four_atomic_color_variants(
    state_factory, card_type: CardType
) -> None:
    card = Card(card_type)
    state = state_factory(hand=(card, card))

    plays = [
        action
        for action in legal_actions(state)
        if isinstance(action, PlayCard)
    ]
    assert plays == [PlayCard(card, color) for color in Color]
    assert len(plays) == len(set(plays))


def test_non_wild_cannot_declare_a_color(state_factory) -> None:
    state = state_factory(hand=(RED_FIVE,))

    assert PlayCard(RED_FIVE) in legal_actions(state)
    assert PlayCard(RED_FIVE, Color.BLUE) not in legal_actions(state)


@pytest.mark.parametrize(
    ("active_color", "other_cards", "playable"),
    [
        (Color.RED, (), True),
        (Color.RED, (Card(CardType.NUMBER, Color.BLUE, 1),), True),
        (Color.RED, (Card(CardType.NUMBER, Color.RED, 1),), False),
        (None, (Card(CardType.NUMBER, Color.RED, 1),), True),
    ],
)
def test_strict_wd4_depends_on_active_color_cards_in_hand(
    state_factory,
    active_color: Color | None,
    other_cards: tuple[Card, ...],
    playable: bool,
) -> None:
    wd4 = Card(CardType.WILD_DRAW_FOUR)
    rules = replace(DEFAULT_RULES, wd4_rule=Wd4Rule.NO_COLOR_MATCH)
    state = state_factory(
        hand=(*other_cards, wd4),
        rules=rules,
        active_color=active_color,
    )

    variants = {PlayCard(wd4, color) for color in Color}
    assert variants.issubset(legal_actions(state)) is playable


@pytest.mark.parametrize(
    ("stacking", "expected_cards"),
    [
        (StackingRule.OFF, set()),
        (StackingRule.SAME_TYPE, {CardType.DRAW_TWO}),
        (
            StackingRule.ANY_DRAW,
            {CardType.DRAW_TWO, CardType.WILD_DRAW_FOUR},
        ),
    ],
)
def test_pending_draw_only_allows_configured_stack_responses(
    state_factory,
    stacking: StackingRule,
    expected_cards: set[CardType],
) -> None:
    draw_two = Card(CardType.DRAW_TWO, Color.BLUE)
    wd4 = Card(CardType.WILD_DRAW_FOUR)
    ordinary = Card(CardType.NUMBER, Color.RED, 5)
    rules = replace(DEFAULT_RULES, stacking_rule=stacking)
    state = state_factory(
        hand=(draw_two, wd4, ordinary),
        top=Card(CardType.DRAW_TWO, Color.RED),
        rules=rules,
        pending_draw=2,
        pending_type=CardType.DRAW_TWO,
    )

    actions = legal_actions(state)
    played_types = {
        action.card.type for action in actions if isinstance(action, PlayCard)
    }
    assert played_types == expected_cards
    assert actions[-1] == DrawCard()


def test_same_type_wd4_penalty_does_not_accept_draw_two(
    state_factory,
) -> None:
    draw_two = Card(CardType.DRAW_TWO, Color.RED)
    wd4 = Card(CardType.WILD_DRAW_FOUR)
    state = state_factory(
        hand=(draw_two, wd4),
        top=wd4,
        pending_draw=4,
        pending_type=CardType.WILD_DRAW_FOUR,
    )

    actions = legal_actions(state)
    assert PlayCard(draw_two) not in actions
    assert all(PlayCard(wd4, color) in actions for color in Color)


def test_strict_wd4_still_applies_during_any_draw_stacking(
    state_factory,
) -> None:
    wd4 = Card(CardType.WILD_DRAW_FOUR)
    red = Card(CardType.NUMBER, Color.RED, 1)
    rules = replace(
        DEFAULT_RULES,
        stacking_rule=StackingRule.ANY_DRAW,
        wd4_rule=Wd4Rule.NO_COLOR_MATCH,
    )
    state = state_factory(
        hand=(wd4, red),
        top=Card(CardType.DRAW_TWO, Color.RED),
        rules=rules,
        pending_draw=2,
        pending_type=CardType.DRAW_TWO,
    )

    assert legal_actions(state) == (DrawCard(),)


@pytest.mark.parametrize(
    ("draw_rule", "include_pass"),
    [
        (DrawRule.DRAW_ONE_FORCE_PLAY, False),
        (DrawRule.DRAW_ONE_MAY_PLAY, True),
        (DrawRule.DRAW_TO_MATCH, False),
    ],
)
def test_post_draw_phase_only_allows_drawn_card_and_optional_pass(
    state_factory,
    draw_rule: DrawRule,
    include_pass: bool,
) -> None:
    drawn = Card(CardType.NUMBER, Color.RED, 2)
    other_playable = Card(CardType.NUMBER, Color.RED, 8)
    rules = replace(DEFAULT_RULES, draw_rule=draw_rule)
    state = state_factory(
        hand=(other_playable, drawn),
        rules=rules,
        drawn_card=drawn,
    )

    expected = (PlayCard(drawn), Pass()) if include_pass else (PlayCard(drawn),)
    assert legal_actions(state) == expected


def test_drawn_wild_post_draw_phase_keeps_atomic_color_choice(
    state_factory,
) -> None:
    wild = Card(CardType.WILD)
    state = state_factory(hand=(wild,), drawn_card=wild)

    assert legal_actions(state) == tuple(
        PlayCard(wild, color) for color in Color
    )


def test_terminal_state_has_no_legal_actions(state_factory) -> None:
    state = state_factory(hand=(), winner=0)

    assert legal_actions(state) == ()


def test_nonterminal_states_in_each_phase_have_an_action(
    state_factory,
) -> None:
    drawn = Card(CardType.WILD)
    states: tuple[GameState, ...] = (
        state_factory(hand=()),
        state_factory(
            hand=(Card(CardType.NUMBER, Color.BLUE, 1),),
            pending_draw=2,
            pending_type=CardType.DRAW_TWO,
        ),
        state_factory(hand=(drawn,), drawn_card=drawn),
        state_factory(
            hand=(Card(CardType.NUMBER, Color.BLUE, 3),),
            hands=(
                (Card(CardType.NUMBER, Color.BLUE, 3),),
                (),
                (Card(CardType.NUMBER, Color.GREEN, 4),),
            ),
            pending_draw=4,
            pending_type=CardType.WILD_DRAW_FOUR,
            pending_winner=1,
        ),
    )

    assert all(legal_actions(state) for state in states)

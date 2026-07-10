"""Card effects, turn arithmetic, events, and illegal action handling."""

from dataclasses import replace

import pytest

from uno.engine.actions import DrawCard, Pass, PlayCard
from uno.engine.cards import Card, CardType, Color
from uno.engine.game import IllegalActionError, legal_actions, step
from uno.engine.rules import DEFAULT_RULES, StackingRule
from uno.engine.state import (
    CardPlayed,
    CardsDrawn,
    DirectionReversed,
    TurnSkipped,
)


def test_number_play_returns_a_new_state_and_public_event(
    state_factory,
) -> None:
    played = Card(CardType.NUMBER, Color.RED, 3)
    kept = Card(CardType.NUMBER, Color.BLUE, 8)
    state = state_factory(hand=(played, kept), turn_count=9)

    next_state, events = step(state, PlayCard(played))

    assert state.hands[0] == (played, kept)
    assert state.top_card != played
    assert next_state.hands[0] == (kept,)
    assert next_state.top_card == played
    assert next_state.active_color is Color.RED
    assert next_state.current_player == 1
    assert next_state.turn_count == 10
    assert events == (CardPlayed(0, played, None),)


def test_playing_one_of_two_equal_cards_removes_exactly_one(
    state_factory,
) -> None:
    duplicate = Card(CardType.NUMBER, Color.RED, 5)
    state = state_factory(hand=(duplicate, duplicate))

    next_state, _ = step(state, PlayCard(duplicate))

    assert next_state.hands[0] == (duplicate,)


@pytest.mark.parametrize(
    (
        "num_players",
        "current_player",
        "direction",
        "skipped",
        "next_player",
    ),
    [
        (2, 0, 1, 1, 0),
        (3, 0, 1, 1, 2),
        (4, 0, 1, 1, 2),
        (3, 0, -1, 2, 1),
        (4, 1, -1, 0, 3),
    ],
)
def test_skip_turn_arithmetic(
    state_factory,
    num_players: int,
    current_player: int,
    direction: int,
    skipped: int,
    next_player: int,
) -> None:
    skip = Card(CardType.SKIP, Color.RED)
    hands = tuple(
        (skip, Card(CardType.NUMBER, Color.BLUE, player))
        if player == current_player
        else (Card(CardType.NUMBER, Color.GREEN, player),)
        for player in range(num_players)
    )
    state = state_factory(
        hand=hands[current_player],
        hands=hands,
        current_player=current_player,
        direction=direction,
    )

    next_state, events = step(state, PlayCard(skip))

    assert next_state.current_player == next_player
    assert next_state.direction == direction
    assert events == (
        CardPlayed(current_player, skip, None),
        TurnSkipped(skipped),
    )


@pytest.mark.parametrize(
    (
        "num_players",
        "current_player",
        "direction",
        "next_direction",
        "next_player",
        "skipped",
    ),
    [
        (2, 0, 1, -1, 0, 1),
        (2, 1, -1, 1, 1, 0),
        (3, 0, 1, -1, 2, None),
        (4, 0, 1, -1, 3, None),
        (4, 1, -1, 1, 2, None),
    ],
)
def test_reverse_turn_arithmetic_and_two_player_skip(
    state_factory,
    num_players: int,
    current_player: int,
    direction: int,
    next_direction: int,
    next_player: int,
    skipped: int | None,
) -> None:
    reverse = Card(CardType.REVERSE, Color.RED)
    hands = tuple(
        (reverse, Card(CardType.NUMBER, Color.BLUE, player))
        if player == current_player
        else (Card(CardType.NUMBER, Color.GREEN, player),)
        for player in range(num_players)
    )
    state = state_factory(
        hand=hands[current_player],
        hands=hands,
        current_player=current_player,
        direction=direction,
    )

    next_state, events = step(state, PlayCard(reverse))

    assert next_state.direction == next_direction
    assert next_state.current_player == next_player
    expected = [
        CardPlayed(current_player, reverse, None),
        DirectionReversed(next_direction),
    ]
    if skipped is not None:
        expected.append(TurnSkipped(skipped))
    assert events == tuple(expected)


def test_draw_two_creates_penalty_and_absorption_clears_it(
    state_factory,
) -> None:
    draw_two = Card(CardType.DRAW_TWO, Color.RED)
    state = state_factory(hand=(draw_two, Card(CardType.NUMBER, Color.BLUE, 7)))

    pending, play_events = step(state, PlayCard(draw_two))
    victim_size = len(pending.hands[1])

    assert pending.current_player == 1
    assert pending.pending_draw == 2
    assert pending.pending_type is CardType.DRAW_TWO
    assert play_events == (CardPlayed(0, draw_two, None),)

    resolved, draw_events = step(pending, DrawCard())
    assert len(resolved.hands[1]) == victim_size + 2
    assert resolved.current_player == 2
    assert resolved.pending_draw == 0
    assert resolved.pending_type is None
    assert draw_events == (CardsDrawn(1, 2),)


def test_any_draw_stacking_mixes_types_and_accumulates_penalty(
    state_factory,
) -> None:
    draw_two = Card(CardType.DRAW_TWO, Color.RED)
    wd4 = Card(CardType.WILD_DRAW_FOUR)
    rules = replace(DEFAULT_RULES, stacking_rule=StackingRule.ANY_DRAW)
    hands = (
        (draw_two, Card(CardType.NUMBER, Color.BLUE, 1)),
        (wd4, Card(CardType.NUMBER, Color.GREEN, 2)),
        (Card(CardType.NUMBER, Color.YELLOW, 3),),
    )
    state = state_factory(hand=hands[0], hands=hands, rules=rules)

    after_two, _ = step(state, PlayCard(draw_two))
    after_four, events = step(after_two, PlayCard(wd4, Color.BLUE))

    assert after_four.current_player == 2
    assert after_four.pending_draw == 6
    assert after_four.pending_type is CardType.WILD_DRAW_FOUR
    assert after_four.active_color is Color.BLUE
    assert events == (CardPlayed(1, wd4, Color.BLUE),)


@pytest.mark.parametrize("card_type", [CardType.WILD, CardType.WILD_DRAW_FOUR])
def test_wild_play_sets_declared_color(
    state_factory, card_type: CardType
) -> None:
    wild = Card(card_type)
    state = state_factory(hand=(wild, Card(CardType.NUMBER, Color.BLUE, 7)))

    next_state, events = step(state, PlayCard(wild, Color.GREEN))

    assert next_state.active_color is Color.GREEN
    assert next_state.top_card == wild
    assert events == (CardPlayed(0, wild, Color.GREEN),)
    if card_type is CardType.WILD_DRAW_FOUR:
        assert next_state.pending_draw == 4
    else:
        assert next_state.pending_draw == 0


@pytest.mark.parametrize(
    "action",
    [
        Pass(),
        PlayCard(Card(CardType.NUMBER, Color.BLUE, 9)),
        PlayCard(Card(CardType.NUMBER, Color.RED, 5), Color.BLUE),
        PlayCard(Card(CardType.WILD)),
    ],
)
def test_illegal_action_raises_without_changing_state(
    state_factory, action
) -> None:
    red_five = Card(CardType.NUMBER, Color.RED, 5)
    state = state_factory(hand=(red_five,))
    before = state

    with pytest.raises(IllegalActionError):
        step(state, action)

    assert state == before
    assert legal_actions(state) == legal_actions(before)

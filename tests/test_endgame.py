"""Winner detection and deferred terminal draw-card penalties."""

from dataclasses import replace

import pytest

from uno.engine.actions import DrawCard, PlayCard
from uno.engine.cards import Card, CardType, Color
from uno.engine.game import is_terminal, legal_actions, step
from uno.engine.rules import DEFAULT_RULES, DeckRule, StackingRule
from uno.engine.state import CardPlayed, CardsDrawn, GameEnded


def test_playing_an_ordinary_last_card_ends_immediately(
    state_factory,
) -> None:
    last = Card(CardType.NUMBER, Color.RED, 5)
    state = state_factory(hand=(last,))

    terminal, events = step(state, PlayCard(last))

    assert terminal.hands[0] == ()
    assert terminal.winner == 0
    assert terminal.pending_winner is None
    assert is_terminal(terminal)
    assert terminal.is_terminal
    assert legal_actions(terminal) == ()
    assert events == (CardPlayed(0, last, None), GameEnded(0))


@pytest.mark.parametrize(
    ("last", "declared_color", "penalty"),
    [
        (Card(CardType.DRAW_TWO, Color.RED), None, 2),
        (Card(CardType.WILD_DRAW_FOUR), Color.GREEN, 4),
    ],
)
def test_final_draw_card_penalty_resolves_before_game_ends(
    state_factory,
    last: Card,
    declared_color: Color | None,
    penalty: int,
) -> None:
    victim_stack = (
        Card(CardType.DRAW_TWO, Color.BLUE)
        if last.type is CardType.DRAW_TWO
        else Card(CardType.WILD_DRAW_FOUR)
    )
    hands = (
        (last,),
        (victim_stack, Card(CardType.NUMBER, Color.BLUE, 1)),
        (Card(CardType.NUMBER, Color.GREEN, 2),),
    )
    rules = replace(DEFAULT_RULES, stacking_rule=StackingRule.SAME_TYPE)
    state = state_factory(hand=hands[0], hands=hands, rules=rules)

    pending, play_events = step(
        state, PlayCard(last, declared_color=declared_color)
    )

    assert pending.hands[0] == ()
    assert pending.winner is None
    assert pending.pending_winner == 0
    assert pending.pending_draw == penalty
    assert pending.current_player == 1
    assert not is_terminal(pending)
    assert legal_actions(pending) == (DrawCard(),)
    assert play_events == (CardPlayed(0, last, declared_color),)

    victim_size = len(pending.hands[1])
    terminal, draw_events = step(pending, DrawCard())

    assert len(terminal.hands[1]) == victim_size + penalty
    assert terminal.pending_draw == 0
    assert terminal.pending_type is None
    assert terminal.pending_winner is None
    assert terminal.winner == 0
    assert is_terminal(terminal)
    assert legal_actions(terminal) == ()
    assert draw_events == (CardsDrawn(1, penalty), GameEnded(0))


def test_exhausted_finite_penalty_still_resolves_pending_winner(
    state_factory,
) -> None:
    rules = replace(DEFAULT_RULES, deck_rule=DeckRule.FINITE)
    hands = (
        (),
        (Card(CardType.NUMBER, Color.BLUE, 1),),
        (Card(CardType.NUMBER, Color.GREEN, 2),),
    )
    top = Card(CardType.WILD_DRAW_FOUR)
    state = state_factory(
        hand=hands[1],
        hands=hands,
        rules=rules,
        current_player=1,
        top=top,
        draw_pile=(),
        discard_pile=(top,),
        pending_draw=4,
        pending_type=CardType.WILD_DRAW_FOUR,
        pending_winner=0,
    )

    terminal, events = step(state, DrawCard())

    assert terminal.hands == state.hands
    assert terminal.winner == 0
    assert terminal.pending_winner is None
    assert events == (CardsDrawn(1, 0), GameEnded(0))

"""Shared construction helpers for focused engine scenarios."""

from collections.abc import Callable
from dataclasses import replace

import pytest

from uno.engine.cards import Card, CardType, Color
from uno.engine.game import new_game
from uno.engine.rules import DEFAULT_RULES, Rules
from uno.engine.state import GameState

StateFactory = Callable[..., GameState]

_UNSET = object()


@pytest.fixture
def state_factory() -> StateFactory:
    """Build a focused state while retaining a genuine seeded RNG state."""

    def make_state(
        *,
        hand: tuple[Card, ...],
        top: Card | None = None,
        rules: Rules = DEFAULT_RULES,
        num_players: int = 3,
        current_player: int = 0,
        direction: int = 1,
        active_color: Color | None | object = _UNSET,
        hands: tuple[tuple[Card, ...], ...] | None = None,
        draw_pile: tuple[Card, ...] | None = None,
        discard_pile: tuple[Card, ...] | None = None,
        discard_history: tuple[Card, ...] | None = None,
        pending_draw: int = 0,
        pending_type: CardType | None = None,
        drawn_card: Card | None = None,
        winner: int | None = None,
        pending_winner: int | None = None,
        turn_count: int = 0,
        seed: int = 9182,
    ) -> GameState:
        top = top or Card(CardType.NUMBER, Color.RED, 5)
        if hands is not None:
            num_players = len(hands)
        base = new_game(rules, num_players, seed)

        if hands is None:
            mutable_hands: list[tuple[Card, ...]] = []
            for player in range(num_players):
                filler = Card(
                    CardType.NUMBER,
                    tuple(Color)[(player + 1) % len(Color)],
                    (player + 1) % 10,
                )
                mutable_hands.append((filler, filler))
            mutable_hands[current_player] = tuple(hand)
            hands = tuple(mutable_hands)

        actual_discard = discard_pile or (top,)
        actual_color = top.color if active_color is _UNSET else active_color
        return replace(
            base,
            hands=hands,
            draw_pile=base.draw_pile if draw_pile is None else draw_pile,
            discard_pile=actual_discard,
            discard_history=(
                actual_discard if discard_history is None else discard_history
            ),
            active_color=actual_color,
            current_player=current_player,
            direction=direction,
            pending_draw=pending_draw,
            pending_type=pending_type,
            drawn_card=drawn_card,
            winner=winner,
            pending_winner=pending_winner,
            turn_count=turn_count,
        )

    return make_state

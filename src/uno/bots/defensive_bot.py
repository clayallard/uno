"""Resource-conserving rule-based policy."""

from __future__ import annotations

import random
from collections.abc import Sequence

from uno.engine.actions import Action, Pass, PlayCard
from uno.engine.cards import CardType
from uno.engine.state import Observation

from .base import (
    choose_play,
    conserve_wilds,
    draw_or_pass,
    opponent_is_close,
    play_actions,
    require_actions,
)


class DefensiveBot:
    """Spend cheap numbers, banking action cards until an opponent threatens."""

    def act(
        self,
        obs: Observation,
        legal_actions: Sequence[Action],
        rng: random.Random,
    ) -> Action:
        require_actions(legal_actions)
        plays = play_actions(legal_actions)

        # Defense first: a pending draw is deflected onto the next player with
        # a matching draw card rather than swallowed. A plain +2 goes before a
        # Wild Draw Four so the premium card is kept whenever it can be.
        if obs.pending_draw and plays:
            return choose_play(
                obs,
                plays,
                rng,
                lambda action: (
                    int(action.card.type is CardType.DRAW_TWO),
                    action.card.points,
                ),
            )

        numbers = tuple(
            action for action in plays if action.card.type is CardType.NUMBER
        )
        threatened = opponent_is_close(obs)

        if threatened and plays:
            attack_priority = {
                CardType.WILD_DRAW_FOUR: 7,
                CardType.DRAW_TWO: 6,
                CardType.SKIP: 5,
                CardType.REVERSE: 4,
                CardType.NUMBER: 3,
                CardType.WILD: 2,
            }
            return choose_play(
                obs,
                conserve_wilds(obs, plays),
                rng,
                lambda action: (
                    attack_priority[action.card.type],
                    -_number(action),
                ),
            )

        if numbers:
            return choose_play(
                obs,
                numbers,
                rng,
                lambda action: (-_number(action),),
            )

        for action in legal_actions:
            if isinstance(action, Pass):
                return action

        conservative_priority = {
            CardType.REVERSE: 5,
            CardType.SKIP: 4,
            CardType.DRAW_TWO: 3,
            CardType.WILD: 2,
            CardType.WILD_DRAW_FOUR: 1,
            CardType.NUMBER: 0,
        }
        if plays:
            return choose_play(
                obs,
                conserve_wilds(obs, plays),
                rng,
                lambda action: (conservative_priority[action.card.type],),
            )
        return draw_or_pass(legal_actions)


def _number(action: PlayCard) -> int:
    return action.card.number if action.card.number is not None else 0

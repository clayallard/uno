"""Suit-depth and tempo rule-based policy."""

from __future__ import annotations

import random
from collections.abc import Sequence

from uno.engine.actions import Action, PlayCard
from uno.engine.cards import WILD_TYPES, CardType
from uno.engine.state import Observation

from .base import (
    choose_play,
    color_counts,
    draw_or_pass,
    play_actions,
    require_actions,
)


class ColorControlBot:
    """Spend wilds early, then keep play on the deepest color in hand."""

    def act(
        self,
        obs: Observation,
        legal_actions: Sequence[Action],
        rng: random.Random,
    ) -> Action:
        require_actions(legal_actions)
        plays = play_actions(legal_actions)
        if not plays:
            return draw_or_pass(legal_actions)

        wilds = tuple(
            action for action in plays if action.card.type in WILD_TYPES
        )
        if wilds:
            return choose_play(
                obs,
                wilds,
                rng,
                lambda action: (int(action.card.type is CardType.WILD),),
            )

        counts = color_counts(obs.hand)

        def score(action: PlayCard) -> tuple[int, ...]:
            color = action.card.color
            assert color is not None
            return (
                counts[color],
                int(color is obs.active_color),
                action.card.points,
            )

        return choose_play(obs, plays, rng, score)

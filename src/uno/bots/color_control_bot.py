"""Suit-depth and tempo rule-based policy."""

from __future__ import annotations

import random
from collections.abc import Sequence

from uno.engine.actions import Action, PlayCard
from uno.engine.state import Observation

from .base import (
    choose_play,
    color_counts,
    conserve_wilds,
    draw_or_pass,
    play_actions,
    require_actions,
)


class ColorControlBot:
    """Keep play on the deepest color in hand, holding wilds until needed."""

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

        counts = color_counts(obs.hand)

        def score(action: PlayCard) -> tuple[int, ...]:
            color = action.card.color
            if color is None:
                # A wild only survives conservation when it is the sole play;
                # rank it below any colored option.
                return (-1, 0, action.card.points)
            return (
                counts[color],
                int(color is obs.active_color),
                action.card.points,
            )

        return choose_play(obs, conserve_wilds(obs, plays), rng, score)

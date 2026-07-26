"""Point-dumping rule-based policy."""

from __future__ import annotations

import random
from collections.abc import Sequence

from uno.engine.actions import Action
from uno.engine.cards import WILD_TYPES
from uno.engine.state import Observation

from .base import choose_play, draw_or_pass, play_actions, require_actions


class GreedyBot:
    """Dump high-point cards while keeping wilds until no colored play exists."""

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

        # Greedy is the pure hoarder: it holds every wild until nothing colored
        # can be played, which already avoids the wasteful re-declare and beats
        # dumping a Wild Draw Four it cannot aim.
        colored = tuple(
            action for action in plays if action.card.type not in WILD_TYPES
        )
        candidates = colored or plays
        return choose_play(
            obs,
            candidates,
            rng,
            lambda action: (action.card.points,),
        )

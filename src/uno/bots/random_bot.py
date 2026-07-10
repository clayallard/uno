"""Uniform random baseline policy."""

from __future__ import annotations

import random
from collections.abc import Sequence

from uno.engine.actions import Action
from uno.engine.state import Observation

from .base import require_actions


class RandomBot:
    """Choose uniformly from every legal action, including Draw and Pass."""

    def act(
        self,
        obs: Observation,
        legal_actions: Sequence[Action],
        rng: random.Random,
    ) -> Action:
        del obs
        require_actions(legal_actions)
        return rng.choice(legal_actions)

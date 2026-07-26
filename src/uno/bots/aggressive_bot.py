"""Attack-oriented rule-based policy."""

from __future__ import annotations

import random
from collections.abc import Sequence

from uno.engine.actions import Action, PlayCard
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


class AggressiveBot:
    """Play attacks first and escalate to WD4 against a two-card threat."""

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

        # Hold plain wilds as a resource; a Wild Draw Four still comes out as
        # an attack (a threat, or to answer a pending draw).
        candidates = conserve_wilds(obs, plays)
        threatened = opponent_is_close(obs)

        def score(action: PlayCard) -> tuple[int, ...]:
            if threatened:
                priority = {
                    CardType.WILD_DRAW_FOUR: 7,
                    CardType.DRAW_TWO: 6,
                    CardType.SKIP: 5,
                    CardType.REVERSE: 4,
                    CardType.WILD: 3,
                    CardType.NUMBER: 2,
                }
            else:
                priority = {
                    CardType.DRAW_TWO: 7,
                    CardType.SKIP: 6,
                    CardType.WILD_DRAW_FOUR: 5,
                    CardType.WILD: 4,
                    CardType.REVERSE: 3,
                    CardType.NUMBER: 2,
                }
            return (priority[action.card.type], action.card.points)

        return choose_play(obs, candidates, rng, score)

"""Careless-but-not-dumb random baseline policy."""

from __future__ import annotations

import random
from collections.abc import Sequence

from uno.engine.actions import Action, PlayCard
from uno.engine.cards import WILD_TYPES, Card
from uno.engine.state import Observation

from .base import color_counts, draw_or_pass, play_actions, require_actions

# Each color the bot HOLDS keeps this floor of weight when a wild's color is
# rolled, so a color it holds only one of is not drowned out.
WILD_COLOR_FLOOR = 1


class RandomBot:
    """Play a random *colored* card; hold wilds until nothing colored plays.

    Careless about *which* card it plays, but never dumb about wilds: a wild
    is kept as a resource while any colored card can be played, so one never
    comes out just to re-declare a color. When a wild is finally forced, its
    color is declared from the colors the bot actually holds (weighted by how
    many), never a color it lacks — and if the hand is somehow all wilds, it
    at least changes the color rather than re-declaring the active one.
    """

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

        colored = [
            action for action in plays if action.card.type not in WILD_TYPES
        ]
        if colored:
            return rng.choice(colored)

        # Only wilds are playable. Collapse each wild's per-color variants to a
        # single choice, then declare a sensible color.
        distinct_wilds: list[Card] = []
        for action in plays:
            if action.card not in distinct_wilds:
                distinct_wilds.append(action.card)
        wild_card = rng.choice(distinct_wilds)
        legal_colors = [
            action.declared_color
            for action in plays
            if action.card == wild_card and action.declared_color is not None
        ]

        counts = color_counts(obs.hand)
        held = [color for color in legal_colors if counts[color] > 0]
        if held:
            weights = [WILD_COLOR_FLOOR + counts[color] for color in held]
            color = rng.choices(held, weights=weights, k=1)[0]
        else:
            changers = [
                color for color in legal_colors if color is not obs.active_color
            ]
            color = rng.choice(changers or legal_colors)
        return PlayCard(wild_card, color)

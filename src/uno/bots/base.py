"""Bot contract and small helpers shared by rule-based strategies."""

from __future__ import annotations

import random
from collections import Counter
from collections.abc import Callable, Sequence
from typing import Protocol

from uno.engine.actions import Action, DrawCard, Pass, PlayCard
from uno.engine.cards import WILD_TYPES, Card, CardType, Color
from uno.engine.state import Observation


class Bot(Protocol):
    """A policy that chooses from actions already validated by the engine."""

    def act(
        self,
        obs: Observation,
        legal_actions: Sequence[Action],
        rng: random.Random,
    ) -> Action:
        """Choose one legal action using only visible information."""


def require_actions(legal_actions: Sequence[Action]) -> None:
    """Reject calls made after a game ends or with an invalid action list."""

    if not legal_actions:
        raise ValueError("a bot cannot act without legal actions")


def play_actions(legal_actions: Sequence[Action]) -> tuple[PlayCard, ...]:
    """Return the card-play subset of an engine-provided action sequence."""

    return tuple(
        action for action in legal_actions if isinstance(action, PlayCard)
    )


def color_counts(hand: Sequence[Card]) -> Counter[Color]:
    """Count non-wild cards by color."""

    return Counter(card.color for card in hand if card.color is not None)


def majority_color(
    hand: Sequence[Card], fallback: Color | None = None
) -> Color:
    """Return the most common hand color with a stable, useful tie break."""

    counts = color_counts(hand)
    if not counts:
        return fallback if fallback is not None else Color.RED

    largest = max(counts.values())
    leaders = tuple(color for color in Color if counts[color] == largest)
    if fallback in leaders:
        return fallback
    return leaders[0]


def opponent_is_close(obs: Observation, threshold: int = 2) -> bool:
    """Return whether any opponent has at most ``threshold`` cards."""

    return any(
        count <= threshold
        for player, count in enumerate(obs.hand_counts)
        if player != obs.player
    )


def conserve_wilds(
    obs: Observation, plays: Sequence[PlayCard]
) -> tuple[PlayCard, ...]:
    """Return the plays a competent bot should weigh, holding wilds in reserve.

    A wild is a premium card, and burning one just to re-declare a color you
    could already have matched is the classic waste. So a plain Wild is offered
    only when nothing colored can be played, and a Wild Draw Four is held too
    unless it is earning its keep as an attack — deflecting a pending draw, or
    hitting an opponent who is close to going out. Colored plays are always
    left on the table. When only wilds are playable, every option is returned
    so the caller is never left without a move.
    """

    colored = tuple(
        action for action in plays if action.card.type not in WILD_TYPES
    )
    if not colored:
        return tuple(plays)
    wd4_earns_its_keep = obs.pending_draw > 0 or opponent_is_close(obs)
    attacking_wd4 = tuple(
        action
        for action in plays
        if action.card.type is CardType.WILD_DRAW_FOUR and wd4_earns_its_keep
    )
    return colored + attacking_wd4


def choose_play(
    obs: Observation,
    candidates: Sequence[PlayCard],
    rng: random.Random,
    score: Callable[[PlayCard], tuple[int, ...]],
) -> PlayCard:
    """Choose the highest-scoring play and declare a sensible wild color."""

    if not candidates:
        raise ValueError("choose_play requires at least one card play")

    if color_counts(obs.hand):
        preferred_color = majority_color(obs.hand, obs.active_color)
    else:
        # A hand of only wilds has no color to follow up on, so re-declaring
        # the active color just reads as a wasted wild; at least change it.
        preferred_color = next(
            (color for color in Color if color is not obs.active_color),
            obs.active_color,
        )
    colored_wilds = tuple(
        action
        for action in candidates
        if action.card.type not in WILD_TYPES
        or action.declared_color is preferred_color
    )
    choices = colored_wilds or tuple(candidates)
    best_score = max(score(action) for action in choices)
    best = tuple(action for action in choices if score(action) == best_score)
    return rng.choice(best)


def draw_or_pass(legal_actions: Sequence[Action]) -> Action:
    """Choose the non-play transition available in the current micro-phase."""

    for action_type in (DrawCard, Pass):
        for action in legal_actions:
            if isinstance(action, action_type):
                return action
    raise ValueError("legal actions contain neither a play, draw, nor pass")

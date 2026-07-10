"""Bot contract and small helpers shared by rule-based strategies."""

from __future__ import annotations

import random
from collections import Counter
from collections.abc import Callable, Sequence
from typing import Protocol

from uno.engine.actions import Action, DrawCard, Pass, PlayCard
from uno.engine.cards import WILD_TYPES, Card, Color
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


def choose_play(
    obs: Observation,
    candidates: Sequence[PlayCard],
    rng: random.Random,
    score: Callable[[PlayCard], tuple[int, ...]],
) -> PlayCard:
    """Choose the highest-scoring play and declare a sensible wild color."""

    if not candidates:
        raise ValueError("choose_play requires at least one card play")

    preferred_color = majority_color(obs.hand, obs.active_color)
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

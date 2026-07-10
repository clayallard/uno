"""Atomic actions accepted by the Uno state transition function."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TypeAlias

from .cards import Card, Color


@dataclass(frozen=True, slots=True)
class PlayCard:
    """Play one card, atomically declaring a color when it is wild."""

    card: Card
    declared_color: Color | None = None


@dataclass(frozen=True, slots=True)
class DrawCard:
    """Draw according to the active draw rule or absorb a penalty."""


@dataclass(frozen=True, slots=True)
class Pass:
    """Keep a drawn card and end the post-draw decision phase."""


Action: TypeAlias = PlayCard | DrawCard | Pass


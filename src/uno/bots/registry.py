"""Stable names and factories for selecting bot policies."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from types import MappingProxyType
from typing import Final

from .aggressive_bot import AggressiveBot
from .base import Bot
from .color_control_bot import ColorControlBot
from .defensive_bot import DefensiveBot
from .greedy_bot import GreedyBot
from .random_bot import RandomBot

type BotFactory = Callable[[], Bot]

BOT_FACTORIES: Final[Mapping[str, BotFactory]] = MappingProxyType(
    {
        "random": RandomBot,
        "greedy": GreedyBot,
        "aggressive": AggressiveBot,
        "defensive": DefensiveBot,
        "color": ColorControlBot,
    }
)
BOT_NAMES: Final[tuple[str, ...]] = tuple(BOT_FACTORIES)


def available_bots() -> tuple[str, ...]:
    """Return bot names in their stable CLI display order."""

    return BOT_NAMES


def create_bot(name: str) -> Bot:
    """Construct a bot by its CLI-facing name."""

    try:
        factory = BOT_FACTORIES[name]
    except KeyError:
        choices = ", ".join(BOT_NAMES)
        raise ValueError(
            f"unknown bot {name!r}; choose from: {choices}"
        ) from None
    return factory()

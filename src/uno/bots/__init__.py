"""Rule-based Uno opponents."""

from .aggressive_bot import AggressiveBot
from .base import Bot
from .coalition_bot import CoalitionBot
from .color_control_bot import ColorControlBot
from .defensive_bot import DefensiveBot
from .greedy_bot import GreedyBot
from .random_bot import RandomBot
from .registry import (
    BOT_FACTORIES,
    BOT_NAMES,
    BotFactory,
    available_bots,
    create_bot,
)

__all__ = [
    "BOT_FACTORIES",
    "BOT_NAMES",
    "AggressiveBot",
    "Bot",
    "BotFactory",
    "CoalitionBot",
    "ColorControlBot",
    "DefensiveBot",
    "GreedyBot",
    "RandomBot",
    "available_bots",
    "create_bot",
]

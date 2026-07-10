"""Configuration axes for Uno rule variants."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum


class DeckRule(str, Enum):
    """How cards are sourced during a round."""

    INFINITE = "infinite"
    FINITE = "finite"


class StackingRule(str, Enum):
    """Which draw cards may answer a pending draw penalty."""

    OFF = "off"
    SAME_TYPE = "same_type"
    ANY_DRAW = "any_draw"


class Wd4Rule(str, Enum):
    """When a Wild Draw Four is legal."""

    ALWAYS_PLAYABLE = "always_playable"
    NO_COLOR_MATCH = "no_color_match"


class DrawRule(str, Enum):
    """What happens after a player chooses to draw."""

    DRAW_ONE_FORCE_PLAY = "draw_one_force_play"
    DRAW_ONE_MAY_PLAY = "draw_one_may_play"
    DRAW_ONE_PASS = "draw_one_pass"
    DRAW_TO_MATCH = "draw_to_match"


@dataclass(frozen=True, slots=True)
class Rules:
    """A complete, immutable rule configuration for one round."""

    deck_rule: DeckRule = DeckRule.INFINITE
    num_decks: int = 1
    stacking_rule: StackingRule = StackingRule.SAME_TYPE
    wd4_rule: Wd4Rule = Wd4Rule.ALWAYS_PLAYABLE
    draw_rule: DrawRule = DrawRule.DRAW_ONE_FORCE_PLAY
    hand_size: int = 7

    def __post_init__(self) -> None:
        enum_fields = (
            ("deck_rule", self.deck_rule, DeckRule),
            ("stacking_rule", self.stacking_rule, StackingRule),
            ("wd4_rule", self.wd4_rule, Wd4Rule),
            ("draw_rule", self.draw_rule, DrawRule),
        )
        for name, value, enum_type in enum_fields:
            if not isinstance(value, enum_type):
                raise TypeError(f"{name} must be a {enum_type.__name__}")
        if (
            not isinstance(self.num_decks, int)
            or isinstance(self.num_decks, bool)
            or self.num_decks < 1
        ):
            raise ValueError("num_decks must be a positive integer")
        if (
            not isinstance(self.hand_size, int)
            or isinstance(self.hand_size, bool)
            or self.hand_size < 1
        ):
            raise ValueError("hand_size must be a positive integer")

    @property
    def deck(self) -> DeckRule:
        """Short read-only alias for ``deck_rule``."""

        return self.deck_rule

    @property
    def stacking(self) -> StackingRule:
        """Short read-only alias for ``stacking_rule``."""

        return self.stacking_rule

    @property
    def wd4(self) -> Wd4Rule:
        """Short read-only alias for ``wd4_rule``."""

        return self.wd4_rule


DEFAULT_RULES = Rules()

OFFICIAL_RULES = Rules(
    deck_rule=DeckRule.FINITE,
    stacking_rule=StackingRule.OFF,
    wd4_rule=Wd4Rule.NO_COLOR_MATCH,
    draw_rule=DrawRule.DRAW_ONE_MAY_PLAY,
)


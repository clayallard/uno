"""Shared command-line parsing for configurable Uno rules."""

from __future__ import annotations

import argparse
from dataclasses import replace

from uno.engine import (
    DEFAULT_RULES,
    OFFICIAL_RULES,
    DeckRule,
    DrawRule,
    Rules,
    StackingRule,
    Wd4Rule,
)

_DECK_RULES = {
    "infinite": DeckRule.INFINITE,
    "finite": DeckRule.FINITE,
}
_STACKING_RULES = {
    "off": StackingRule.OFF,
    "same": StackingRule.SAME_TYPE,
    "any": StackingRule.ANY_DRAW,
}
_WD4_RULES = {
    "always": Wd4Rule.ALWAYS_PLAYABLE,
    "strict": Wd4Rule.NO_COLOR_MATCH,
}
_DRAW_RULES = {
    "force-play": DrawRule.DRAW_ONE_FORCE_PLAY,
    "may-play": DrawRule.DRAW_ONE_MAY_PLAY,
    "end-turn": DrawRule.DRAW_ONE_PASS,
    "until-playable": DrawRule.DRAW_TO_MATCH,
}


def add_rule_arguments(parser: argparse.ArgumentParser) -> None:
    """Add the rule flags shared by both console applications."""

    group = parser.add_argument_group("rules")
    group.add_argument(
        "--preset",
        choices=("default", "official"),
        default="default",
        help="base ruleset (default: %(default)s)",
    )
    group.add_argument(
        "--deck",
        choices=tuple(_DECK_RULES),
        default=None,
        help="override the deck source",
    )
    group.add_argument(
        "--decks",
        type=_positive_int,
        default=None,
        metavar="N",
        help="physical deck count for finite games",
    )
    group.add_argument(
        "--stacking",
        choices=tuple(_STACKING_RULES),
        default=None,
        help="override draw-card stacking",
    )
    group.add_argument(
        "--wd4",
        choices=tuple(_WD4_RULES),
        default=None,
        help="override Wild Draw Four legality",
    )
    group.add_argument(
        "--draw-rule",
        choices=tuple(_DRAW_RULES),
        default=None,
        help="override voluntary draw behavior",
    )


def rules_from_args(args: argparse.Namespace) -> Rules:
    """Build a ``Rules`` value from parsed shared CLI arguments."""

    rules = OFFICIAL_RULES if args.preset == "official" else DEFAULT_RULES
    overrides: dict[str, object] = {}
    if args.deck is not None:
        overrides["deck_rule"] = _DECK_RULES[args.deck]
    if args.decks is not None:
        overrides["num_decks"] = args.decks
    if args.stacking is not None:
        overrides["stacking_rule"] = _STACKING_RULES[args.stacking]
    if args.wd4 is not None:
        overrides["wd4_rule"] = _WD4_RULES[args.wd4]
    if args.draw_rule is not None:
        overrides["draw_rule"] = _DRAW_RULES[args.draw_rule]
    return replace(rules, **overrides)


def _positive_int(value: str) -> int:
    number = int(value)
    if number < 1:
        raise argparse.ArgumentTypeError("must be a positive integer")
    return number

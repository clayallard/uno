"""Tests for rule flags shared by the console applications."""

import argparse

import pytest

from uno.cli.options import add_rule_arguments, rules_from_args
from uno.engine import (
    DEFAULT_RULES,
    OFFICIAL_RULES,
    DeckRule,
    DrawRule,
    StackingRule,
    Wd4Rule,
)


def _parse(arguments: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    add_rule_arguments(parser)
    return parser.parse_args(arguments)


def test_default_and_official_presets() -> None:
    assert rules_from_args(_parse([])) == DEFAULT_RULES
    assert rules_from_args(_parse(["--preset", "official"])) == OFFICIAL_RULES


def test_explicit_flags_override_only_selected_preset_axes() -> None:
    rules = rules_from_args(
        _parse(
            [
                "--preset",
                "official",
                "--deck",
                "infinite",
                "--decks",
                "3",
                "--stacking",
                "any",
                "--wd4",
                "always",
                "--draw-rule",
                "until-playable",
            ]
        )
    )

    assert rules.deck_rule is DeckRule.INFINITE
    assert rules.num_decks == 3
    assert rules.stacking_rule is StackingRule.ANY_DRAW
    assert rules.wd4_rule is Wd4Rule.ALWAYS_PLAYABLE
    assert rules.draw_rule is DrawRule.DRAW_TO_MATCH


def test_deck_count_must_be_positive() -> None:
    with pytest.raises(SystemExit):
        _parse(["--decks", "0"])

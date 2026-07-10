"""Focused tests for the interactive Uno command."""

from __future__ import annotations

from collections.abc import Sequence
from io import StringIO

import pytest
from rich.console import Console

import uno.cli.play as play_cli
from uno.cli.play import (
    _group_legal_actions,
    build_parser,
    card_label,
    choose_human_action,
    render_events,
    run_game,
)
from uno.engine import (
    COLORS,
    DEFAULT_RULES,
    Action,
    Card,
    CardPlayed,
    CardsDrawn,
    CardType,
    Color,
    DrawCard,
    Pass,
    PlayCard,
)


def _recording_console() -> Console:
    return Console(
        file=StringIO(),
        force_terminal=False,
        color_system=None,
        width=100,
    )


def test_parser_accepts_bots_seed_and_shared_rule_flags() -> None:
    args = build_parser().parse_args(
        [
            "--bots",
            "random",
            "defensive",
            "--seed",
            "42",
            "--deck",
            "finite",
            "--stacking",
            "any",
        ]
    )

    assert args.bots == ["random", "defensive"]
    assert args.seed == 42
    assert args.deck == "finite"
    assert args.stacking == "any"


def test_grouped_menu_keeps_every_prevalidated_wild_variant() -> None:
    wild = Card(CardType.WILD)
    variants = tuple(PlayCard(wild, color) for color in COLORS)

    options = _group_legal_actions((*variants, DrawCard()))

    assert len(options) == 2
    assert options[0].actions == variants
    assert options[1].actions == (DrawCard(),)


def test_wild_selection_returns_the_existing_legal_color_variant() -> None:
    wild = Card(CardType.WILD_DRAW_FOUR)
    variants = tuple(PlayCard(wild, color) for color in COLORS)
    responses = iter(("1", "3"))
    console = _recording_console()

    selected = choose_human_action(
        (*variants, DrawCard()),
        console,
        lambda _prompt: next(responses),
    )

    assert selected is variants[2]
    output = console.file.getvalue()
    assert output.count("Play Wild Draw Four") == 1
    assert "Choose a color" in output


def test_action_prompt_retries_until_selection_is_in_range() -> None:
    responses = iter(("no", "0", "2"))
    console = _recording_console()

    selected = choose_human_action(
        (DrawCard(), Pass()),
        console,
        lambda _prompt: next(responses),
    )

    assert selected == Pass()
    assert console.file.getvalue().count("Enter a number from 1 to 2.") == 2


def test_seed_reproduces_engine_bot_and_narration_results() -> None:
    def first_legal(actions: Sequence[Action], _console: Console) -> Action:
        return actions[0]

    first_console = _recording_console()
    second_console = _recording_console()

    first = run_game(
        ("greedy", "aggressive"),
        DEFAULT_RULES,
        42,
        first_console,
        first_legal,
    )
    second = run_game(
        ("greedy", "aggressive"),
        DEFAULT_RULES,
        42,
        second_console,
        first_legal,
    )

    assert first == second
    assert first_console.file.getvalue() == second_console.file.getvalue()


def test_bot_draw_narration_never_contains_a_card_identity() -> None:
    console = _recording_console()

    render_events((CardsDrawn(player=1, count=4),), ("greedy",), console)

    output = console.file.getvalue()
    assert "greedy bot drew 4 cards." in output
    assert "Red" not in output
    assert "Yellow" not in output
    assert "Green" not in output
    assert "Blue" not in output


def test_public_wild_play_narrates_card_and_declared_color() -> None:
    console = _recording_console()
    wild = Card(CardType.WILD)

    render_events(
        (CardPlayed(player=1, card=wild, declared_color=Color.BLUE),),
        ("aggressive",),
        console,
    )

    assert (
        "aggressive bot played Wild and chose Blue." in console.file.getvalue()
    )


@pytest.mark.parametrize(
    ("error", "expected_status", "message"),
    [
        (EOFError(), 0, "Input closed; game stopped."),
        (KeyboardInterrupt(), 130, "Game interrupted."),
    ],
)
def test_main_handles_closed_or_interrupted_input_without_traceback(
    monkeypatch: pytest.MonkeyPatch,
    error: BaseException,
    expected_status: int,
    message: str,
) -> None:
    console = _recording_console()

    def stop_game(**_kwargs: object) -> None:
        raise error

    monkeypatch.setattr(play_cli, "run_game", stop_game)

    status = play_cli.main(["--bots", "random"], console=console)

    assert status == expected_status
    assert message in console.file.getvalue()


def test_main_rejects_more_than_three_bots() -> None:
    with pytest.raises(SystemExit) as exc_info:
        play_cli.main(
            [
                "--bots",
                "random",
                "greedy",
                "aggressive",
                "defensive",
            ]
        )

    assert exc_info.value.code == 2


@pytest.mark.parametrize(
    ("card", "label"),
    [
        (Card(CardType.NUMBER, Color.RED, 7), "Red 7"),
        (Card(CardType.SKIP, Color.YELLOW), "Yellow Skip"),
        (Card(CardType.REVERSE, Color.GREEN), "Green Reverse"),
        (Card(CardType.DRAW_TWO, Color.BLUE), "Blue Draw Two"),
        (Card(CardType.WILD), "Wild"),
        (Card(CardType.WILD_DRAW_FOUR), "Wild Draw Four"),
    ],
)
def test_card_labels_are_clear(card: Card, label: str) -> None:
    assert card_label(card) == label

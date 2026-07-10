"""Headless, reproducible evaluation arena for Uno bots."""

from __future__ import annotations

import argparse
import random
import time
from dataclasses import dataclass
from typing import Final

from rich.console import Console
from rich.table import Table

from uno.bots import BOT_NAMES, create_bot
from uno.engine import (
    Rules,
    is_terminal,
    legal_actions,
    new_game,
    observe,
)
from uno.engine.game import _step_known_legal

from .options import add_rule_arguments, rules_from_args

DEFAULT_MAX_STEPS: Final = 100_000


@dataclass(frozen=True, slots=True)
class ArenaResult:
    """Aggregate measurements from one arena batch."""

    labels: tuple[str, ...]
    bot_names: tuple[str, ...]
    wins: tuple[int, ...]
    games: int
    unresolved: int
    total_steps: int
    elapsed_seconds: float

    @property
    def average_steps(self) -> float:
        return self.total_steps / self.games

    @property
    def games_per_minute(self) -> float:
        return self.games * 60 / self.elapsed_seconds


def run_arena(
    bot_names: tuple[str, ...],
    games: int,
    rules: Rules,
    seed: int = 0,
    max_steps: int = DEFAULT_MAX_STEPS,
) -> ArenaResult:
    """Run a deterministic batch, rotating every contender through each seat."""

    _validate_run(bot_names, games, max_steps)
    labels = _contender_labels(bot_names)
    wins = [0] * len(bot_names)
    unresolved = 0
    total_steps = 0
    started = time.perf_counter()

    for game_index in range(games):
        seat_to_contender = _seat_rotation(len(bot_names), game_index)
        bots = tuple(
            create_bot(bot_names[index]) for index in seat_to_contender
        )
        policy_rngs = tuple(
            random.Random(_policy_seed(seed, game_index, index))
            for index in seat_to_contender
        )
        state = new_game(rules, len(bot_names), seed + game_index)

        while not is_terminal(state) and state.turn_count < max_steps:
            player = state.current_player
            actions = legal_actions(state)
            action = bots[player].act(
                observe(state, player),
                actions,
                policy_rngs[player],
            )
            if action not in actions:
                raise RuntimeError(
                    f"{bot_names[seat_to_contender[player]]} returned "
                    f"an illegal action: {action!r}"
                )
            state, _ = _step_known_legal(state, action)

        total_steps += state.turn_count
        if state.winner is None:
            unresolved += 1
        else:
            wins[seat_to_contender[state.winner]] += 1

    elapsed = max(time.perf_counter() - started, 1e-12)
    return ArenaResult(
        labels=labels,
        bot_names=bot_names,
        wins=tuple(wins),
        games=games,
        unresolved=unresolved,
        total_steps=total_steps,
        elapsed_seconds=elapsed,
    )


def build_parser() -> argparse.ArgumentParser:
    """Build the ``uno-arena`` argument parser."""

    parser = argparse.ArgumentParser(
        prog="uno-arena",
        description="Run reproducible headless Uno bot matches.",
    )
    parser.add_argument(
        "--bots",
        nargs="+",
        choices=BOT_NAMES,
        default=("random", "greedy"),
        metavar="BOT",
        help="two to ten contenders (default: random greedy)",
    )
    parser.add_argument(
        "--games",
        type=_positive_int,
        default=1_000,
        help="number of games (default: %(default)s)",
    )
    parser.add_argument(
        "--seed",
        type=int,
        default=0,
        help="first engine seed (default: %(default)s)",
    )
    parser.add_argument(
        "--max-steps",
        type=_positive_int,
        default=DEFAULT_MAX_STEPS,
        help=argparse.SUPPRESS,
    )
    add_rule_arguments(parser)
    return parser


def main(argv: list[str] | None = None) -> int:
    """Run the arena console command."""

    parser = build_parser()
    args = parser.parse_args(argv)
    bot_names = tuple(args.bots)
    if not 2 <= len(bot_names) <= 10:
        parser.error("--bots requires between 2 and 10 contenders")

    result = run_arena(
        bot_names=bot_names,
        games=args.games,
        rules=rules_from_args(args),
        seed=args.seed,
        max_steps=args.max_steps,
    )
    render_result(result, Console())
    return 0


def render_result(result: ArenaResult, console: Console) -> None:
    """Render an arena result without including output time in the benchmark."""

    table = Table(title="Uno arena")
    table.add_column("Contender")
    table.add_column("Strategy")
    table.add_column("Wins", justify="right")
    table.add_column("Win rate", justify="right")
    for label, bot_name, wins in zip(
        result.labels, result.bot_names, result.wins, strict=True
    ):
        table.add_row(
            label,
            bot_name,
            f"{wins:,}",
            f"{wins / result.games:.2%}",
        )
    console.print(table)
    console.print(
        f"Games: {result.games:,}  "
        f"Average steps: {result.average_steps:,.1f}  "
        f"Games/min: {result.games_per_minute:,.0f}"
    )
    if result.unresolved:
        console.print(
            f"Unresolved at step cap: {result.unresolved:,}",
            style="yellow",
        )


def _contender_labels(bot_names: tuple[str, ...]) -> tuple[str, ...]:
    totals = {name: bot_names.count(name) for name in bot_names}
    seen: dict[str, int] = {}
    labels: list[str] = []
    for name in bot_names:
        seen[name] = seen.get(name, 0) + 1
        label = name if totals[name] == 1 else f"{name}#{seen[name]}"
        labels.append(label)
    return tuple(labels)


def _seat_rotation(num_players: int, game_index: int) -> tuple[int, ...]:
    offset = game_index % num_players
    return tuple((seat + offset) % num_players for seat in range(num_players))


def _policy_seed(seed: int, game_index: int, contender: int) -> int:
    return seed * 1_000_003 + game_index * 10_007 + contender * 101 + 17


def _validate_run(
    bot_names: tuple[str, ...], games: int, max_steps: int
) -> None:
    if not 2 <= len(bot_names) <= 10:
        raise ValueError("bot_names must contain between 2 and 10 entries")
    unknown = tuple(name for name in bot_names if name not in BOT_NAMES)
    if unknown:
        raise ValueError(f"unknown bot names: {unknown!r}")
    if games < 1:
        raise ValueError("games must be positive")
    if max_steps < 1:
        raise ValueError("max_steps must be positive")


def _positive_int(value: str) -> int:
    number = int(value)
    if number < 1:
        raise argparse.ArgumentTypeError("must be a positive integer")
    return number


if __name__ == "__main__":
    raise SystemExit(main())

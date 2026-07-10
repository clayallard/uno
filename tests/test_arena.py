"""Tests for fair and reproducible arena orchestration."""

from uno.cli.arena import (
    _contender_labels,
    _seat_rotation,
    run_arena,
)
from uno.engine import DEFAULT_RULES


def test_duplicate_contenders_receive_stable_labels() -> None:
    assert _contender_labels(("random", "greedy", "random")) == (
        "random#1",
        "greedy",
        "random#2",
    )


def test_seat_rotation_moves_every_contender_through_every_seat() -> None:
    rotations = tuple(_seat_rotation(3, game) for game in range(3))

    assert rotations == ((0, 1, 2), (1, 2, 0), (2, 0, 1))
    assert all(
        sorted(rotation[seat] for rotation in rotations) == [0, 1, 2]
        for seat in range(3)
    )


def test_seeded_arena_results_are_reproducible() -> None:
    arguments = {
        "bot_names": ("greedy", "aggressive", "random"),
        "games": 12,
        "rules": DEFAULT_RULES,
        "seed": 91,
    }

    first = run_arena(**arguments)
    second = run_arena(**arguments)

    assert first.wins == second.wins
    assert first.unresolved == second.unresolved
    assert first.total_steps == second.total_steps
    assert sum(first.wins) + first.unresolved == first.games

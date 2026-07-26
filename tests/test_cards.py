"""Card model and standard deck composition tests."""

from collections import Counter
from dataclasses import FrozenInstanceError

import pytest

from uno.engine.cards import (
    DEFAULT_CARD_WEIGHTS,
    DISTINCT_CARDS,
    STANDARD_DECK,
    Card,
    CardType,
    Color,
    build_deck,
    card_points,
    card_weight_key,
)


def test_standard_deck_has_exact_official_multiplicities() -> None:
    counts = Counter(STANDARD_DECK)

    assert len(STANDARD_DECK) == 108
    assert len(counts) == 54
    assert tuple(counts) == DISTINCT_CARDS

    for color in Color:
        assert counts[Card(CardType.NUMBER, color, 0)] == 1
        for number in range(1, 10):
            assert counts[Card(CardType.NUMBER, color, number)] == 2
        for card_type in (
            CardType.SKIP,
            CardType.REVERSE,
            CardType.DRAW_TWO,
        ):
            assert counts[Card(card_type, color)] == 2

    assert counts[Card(CardType.WILD)] == 4
    assert counts[Card(CardType.WILD_DRAW_FOUR)] == 4


def test_card_weight_keys_and_defaults_match_the_standard_deck() -> None:
    keys = tuple(card_weight_key(card) for card in DISTINCT_CARDS)

    assert len(keys) == len(DISTINCT_CARDS) == 54
    assert len(set(keys)) == 54
    assert sum(DEFAULT_CARD_WEIGHTS) == 108
    assert Counter(
        card
        for card, weight in zip(
            DISTINCT_CARDS, DEFAULT_CARD_WEIGHTS, strict=True
        )
        for _ in range(weight)
    ) == Counter(STANDARD_DECK)


@pytest.mark.parametrize("num_decks", [1, 2, 5])
def test_build_deck_multiplies_every_card(num_decks: int) -> None:
    deck = build_deck(num_decks)

    assert len(deck) == 108 * num_decks
    assert Counter(deck) == Counter(
        {
            card: count * num_decks
            for card, count in Counter(STANDARD_DECK).items()
        }
    )


@pytest.mark.parametrize("num_decks", [0, -1, True, 1.5, "2"])
def test_build_deck_rejects_invalid_count(num_decks: object) -> None:
    with pytest.raises(ValueError):
        build_deck(num_decks)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("card", "expected"),
    [
        (Card(CardType.NUMBER, Color.RED, 0), 0),
        (Card(CardType.NUMBER, Color.YELLOW, 9), 9),
        (Card(CardType.SKIP, Color.GREEN), 20),
        (Card(CardType.REVERSE, Color.BLUE), 20),
        (Card(CardType.DRAW_TWO, Color.RED), 20),
        (Card(CardType.WILD), 50),
        (Card(CardType.WILD_DRAW_FOUR), 50),
    ],
)
def test_card_point_values(card: Card, expected: int) -> None:
    assert card_points(card) == expected
    assert card.points == expected


@pytest.mark.parametrize(
    ("args", "error"),
    [
        ((CardType.NUMBER,), ValueError),
        ((CardType.NUMBER, Color.RED, -1), ValueError),
        ((CardType.NUMBER, Color.RED, 10), ValueError),
        ((CardType.NUMBER, Color.RED, True), ValueError),
        ((CardType.SKIP,), ValueError),
        ((CardType.REVERSE, Color.RED, 1), ValueError),
        ((CardType.WILD, Color.RED), ValueError),
        ((CardType.WILD_DRAW_FOUR, Color.BLUE), ValueError),
        (("number", Color.RED, 1), TypeError),
        ((CardType.NUMBER, "R", 1), TypeError),
    ],
)
def test_card_rejects_impossible_shapes(
    args: tuple[object, ...], error: type[Exception]
) -> None:
    with pytest.raises(error):
        Card(*args)  # type: ignore[arg-type]


def test_card_is_an_immutable_value() -> None:
    card = Card(CardType.NUMBER, Color.RED, 1)

    with pytest.raises(FrozenInstanceError):
        card.number = 2

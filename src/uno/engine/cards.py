"""Uno cards and the standard 108-card deck composition."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum


class Color(StrEnum):
    """The four colors a non-wild Uno card can have."""

    RED = "R"
    YELLOW = "Y"
    GREEN = "G"
    BLUE = "B"


COLORS: tuple[Color, ...] = tuple(Color)


class CardType(StrEnum):
    """The kinds of cards in a standard Uno deck."""

    NUMBER = "number"
    SKIP = "skip"
    REVERSE = "reverse"
    DRAW_TWO = "draw_two"
    WILD = "wild"
    WILD_DRAW_FOUR = "wild_draw_four"


COLORED_ACTION_TYPES: tuple[CardType, ...] = (
    CardType.SKIP,
    CardType.REVERSE,
    CardType.DRAW_TWO,
)
WILD_TYPES = frozenset({CardType.WILD, CardType.WILD_DRAW_FOUR})
DRAW_TYPES = frozenset({CardType.DRAW_TWO, CardType.WILD_DRAW_FOUR})


@dataclass(frozen=True, slots=True)
class Card:
    """A physical card identity, without any declared wild color."""

    type: CardType
    color: Color | None = None
    number: int | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.type, CardType):
            raise TypeError("type must be a CardType")
        if self.color is not None and not isinstance(self.color, Color):
            raise TypeError("color must be a Color or None")

        if self.type is CardType.NUMBER:
            if self.color is None:
                raise ValueError("number cards must have a color")
            if (
                not isinstance(self.number, int)
                or isinstance(self.number, bool)
                or not 0 <= self.number <= 9
            ):
                raise ValueError("number cards must have a number from 0 to 9")
            return

        if self.number is not None:
            raise ValueError("only number cards may have a number")
        if self.type in COLORED_ACTION_TYPES and self.color is None:
            raise ValueError("colored action cards must have a color")
        if self.type in WILD_TYPES and self.color is not None:
            raise ValueError("wild cards cannot have a printed color")

    @property
    def points(self) -> int:
        """Return the official point value of this card."""

        return card_points(self)


def _single_deck() -> tuple[Card, ...]:
    cards: list[Card] = []
    for color in COLORS:
        cards.append(Card(CardType.NUMBER, color, 0))
        for number in range(1, 10):
            cards.extend((Card(CardType.NUMBER, color, number),) * 2)
        for card_type in COLORED_ACTION_TYPES:
            cards.extend((Card(card_type, color),) * 2)
    cards.extend((Card(CardType.WILD),) * 4)
    cards.extend((Card(CardType.WILD_DRAW_FOUR),) * 4)
    return tuple(cards)


STANDARD_DECK: tuple[Card, ...] = _single_deck()
"""One standard 108-card deck, including duplicate physical cards."""

DISTINCT_CARDS: tuple[Card, ...] = tuple(dict.fromkeys(STANDARD_DECK))
"""The 54 distinct card identities used by downstream hand encodings."""


def card_weight_key(card: Card) -> str:
    """Stable string key for one of the 54 distinct card identities."""

    if card.type is CardType.NUMBER:
        assert card.color is not None
        assert card.number is not None
        return f"{card.color.value}{card.number}"
    if card.type in COLORED_ACTION_TYPES:
        assert card.color is not None
        return f"{card.color.value}-{card.type.value}"
    return card.type.value


DEFAULT_CARD_WEIGHTS: tuple[int, ...] = tuple(
    STANDARD_DECK.count(card) for card in DISTINCT_CARDS
)
"""One standard deck's copy count for each member of ``DISTINCT_CARDS``."""


def build_deck(num_decks: int = 1) -> tuple[Card, ...]:
    """Return ``num_decks`` concatenated standard decks."""

    if (
        not isinstance(num_decks, int)
        or isinstance(num_decks, bool)
        or num_decks < 1
    ):
        raise ValueError("num_decks must be a positive integer")
    return STANDARD_DECK * num_decks


def card_points(card: Card) -> int:
    """Return the official point value for ``card``."""

    if card.type is CardType.NUMBER:
        assert card.number is not None
        return card.number
    if card.type in WILD_TYPES:
        return 50
    return 20

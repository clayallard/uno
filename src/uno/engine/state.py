"""Immutable game state, player observations, and transition events."""

from __future__ import annotations

from dataclasses import dataclass

from .cards import DRAW_TYPES, Card, CardType, Color
from .rules import Rules


@dataclass(frozen=True, slots=True)
class GameState:
    """The complete immutable state needed to continue a round."""

    rules: Rules
    hands: tuple[tuple[Card, ...], ...]
    draw_pile: tuple[Card, ...]
    discard_pile: tuple[Card, ...]
    active_color: Color | None
    current_player: int
    direction: int
    pending_draw: int
    pending_type: CardType | None
    drawn_card: Card | None
    winner: int | None
    turn_count: int
    rng_state: object
    pending_winner: int | None = None
    discard_history: tuple[Card, ...] = ()

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "hands",
            tuple(tuple(hand) for hand in self.hands),
        )
        object.__setattr__(self, "draw_pile", tuple(self.draw_pile))
        object.__setattr__(self, "discard_pile", tuple(self.discard_pile))
        history = tuple(self.discard_history) or self.discard_pile
        object.__setattr__(self, "discard_history", history)

        if not self.hands:
            raise ValueError("hands must contain at least one player")
        if not self.discard_pile:
            raise ValueError("discard_pile must contain a top card")
        if self.discard_history[-1] != self.discard_pile[-1]:
            raise ValueError("discard_history must end with the top card")
        if not 0 <= self.current_player < len(self.hands):
            raise ValueError("current_player is out of range")
        if self.direction not in (-1, 1):
            raise ValueError("direction must be +1 or -1")
        if (
            not isinstance(self.pending_draw, int)
            or isinstance(self.pending_draw, bool)
            or self.pending_draw < 0
        ):
            raise ValueError("pending_draw must be a non-negative integer")
        if self.pending_draw == 0 and self.pending_type is not None:
            raise ValueError("pending_type must be None without a pending draw")
        if self.pending_draw > 0 and self.pending_type not in DRAW_TYPES:
            raise ValueError("a pending draw must identify a draw-card type")
        if (
            self.drawn_card is not None
            and self.drawn_card not in self.hands[self.current_player]
        ):
            raise ValueError("drawn_card must be in the current player's hand")
        if self.winner is not None and not 0 <= self.winner < len(self.hands):
            raise ValueError("winner is out of range")
        if self.pending_winner is not None and not (
            0 <= self.pending_winner < len(self.hands)
        ):
            raise ValueError("pending_winner is out of range")
        if self.pending_winner is not None and (
            self.pending_draw == 0 or self.hands[self.pending_winner]
        ):
            raise ValueError(
                "pending_winner requires an empty hand and a pending draw"
            )
        if self.winner is not None and self.pending_winner is not None:
            raise ValueError("winner and pending_winner cannot both be set")
        if (
            not isinstance(self.turn_count, int)
            or isinstance(self.turn_count, bool)
            or self.turn_count < 0
        ):
            raise ValueError("turn_count must be a non-negative integer")

    @property
    def num_players(self) -> int:
        return len(self.hands)

    @property
    def top_card(self) -> Card:
        return self.discard_pile[-1]

    @property
    def is_terminal(self) -> bool:
        return self.winner is not None


@dataclass(frozen=True, slots=True)
class Observation:
    """The public state plus one player's private information."""

    player: int
    hand: tuple[Card, ...]
    top_card: Card
    active_color: Color | None
    direction: int
    pending_draw: int
    pending_type: CardType | None
    hand_counts: tuple[int, ...]
    current_player: int
    draw_pile_size: int | None
    discard_pile: tuple[Card, ...]
    rules: Rules
    drawn_card: Card | None

    def __post_init__(self) -> None:
        object.__setattr__(self, "hand", tuple(self.hand))
        object.__setattr__(self, "hand_counts", tuple(self.hand_counts))
        object.__setattr__(self, "discard_pile", tuple(self.discard_pile))
        if not 0 <= self.player < len(self.hand_counts):
            raise ValueError("player is out of range")
        if not 0 <= self.current_player < len(self.hand_counts):
            raise ValueError("current_player is out of range")
        if self.direction not in (-1, 1):
            raise ValueError("direction must be +1 or -1")
        if any(count < 0 for count in self.hand_counts):
            raise ValueError("hand counts cannot be negative")
        if self.hand_counts[self.player] != len(self.hand):
            raise ValueError(
                "the observing player's hand count must match hand"
            )
        if self.draw_pile_size is not None and self.draw_pile_size < 0:
            raise ValueError("draw_pile_size cannot be negative")
        if not self.discard_pile or self.discard_pile[-1] != self.top_card:
            raise ValueError("top_card must be the last discarded card")
        if self.drawn_card is not None and self.drawn_card not in self.hand:
            raise ValueError(
                "drawn_card must be in the observing player's hand"
            )


@dataclass(frozen=True, slots=True)
class CardPlayed:
    player: int
    card: Card
    declared_color: Color | None


@dataclass(frozen=True, slots=True)
class CardsDrawn:
    player: int
    count: int


@dataclass(frozen=True, slots=True)
class TurnSkipped:
    player: int


@dataclass(frozen=True, slots=True)
class DirectionReversed:
    direction: int


@dataclass(frozen=True, slots=True)
class DeckReshuffled:
    pass


@dataclass(frozen=True, slots=True)
class GameEnded:
    winner: int


type Event = (
    CardPlayed
    | CardsDrawn
    | TurnSkipped
    | DirectionReversed
    | DeckReshuffled
    | GameEnded
)

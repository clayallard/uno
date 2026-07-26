"""Human-safe JSON serialization for local web game sessions."""

from __future__ import annotations

from collections.abc import Mapping, Sequence

from uno.engine import (
    Action,
    Card,
    CardPlayed,
    CardsDrawn,
    DeckReshuffled,
    DirectionReversed,
    DrawCard,
    Event,
    GameEnded,
    Observation,
    Pass,
    PlayCard,
    Rules,
    TurnSkipped,
)
from uno.engine.cards import DISTINCT_CARDS, card_weight_key


def serialize_card(card: Card) -> dict[str, object]:
    """Return the stable public representation of a card."""

    return {
        "type": card.type.value,
        "color": card.color.value if card.color is not None else None,
        "number": card.number,
    }


def serialize_rules(rules: Rules) -> dict[str, object]:
    """Return every rule axis needed to explain the current round."""

    return {
        "deck_rule": rules.deck_rule.value,
        "num_decks": rules.num_decks,
        "stacking_rule": rules.stacking_rule.value,
        "wd4_rule": rules.wd4_rule.value,
        "draw_rule": rules.draw_rule.value,
        "hand_size": rules.hand_size,
        "card_weights": (
            {
                card_weight_key(card): weight
                for card, weight in zip(
                    DISTINCT_CARDS, rules.card_weights, strict=True
                )
            }
            if rules.card_weights is not None
            else None
        ),
    }


def serialize_action(action: Action, index: int) -> dict[str, object]:
    """Serialize one server-enumerated atomic action."""

    result: dict[str, object] = {"id": f"a{index}"}
    if isinstance(action, PlayCard):
        result.update(
            {
                "kind": "play",
                "card": serialize_card(action.card),
                "declared_color": (
                    action.declared_color.value
                    if action.declared_color is not None
                    else None
                ),
            }
        )
    elif isinstance(action, DrawCard):
        result["kind"] = "draw"
    else:
        assert isinstance(action, Pass)
        result["kind"] = "pass"
    return result


def serialize_event(event: Event) -> dict[str, object]:
    """Serialize an engine event, which contains public information only."""

    if isinstance(event, CardPlayed):
        return {
            "kind": "card_played",
            "player": event.player,
            "card": serialize_card(event.card),
            "declared_color": (
                event.declared_color.value
                if event.declared_color is not None
                else None
            ),
        }
    if isinstance(event, CardsDrawn):
        return {
            "kind": "cards_drawn",
            "player": event.player,
            "count": event.count,
        }
    if isinstance(event, TurnSkipped):
        return {"kind": "turn_skipped", "player": event.player}
    if isinstance(event, DirectionReversed):
        return {
            "kind": "direction_reversed",
            "direction": event.direction,
        }
    if isinstance(event, DeckReshuffled):
        return {"kind": "deck_reshuffled"}
    if isinstance(event, GameEnded):
        return {"kind": "game_ended", "winner": event.winner}
    raise TypeError(f"unsupported event type: {type(event).__name__}")


def serialize_room_game(
    *,
    observation: Observation | None,
    include_private: bool,
    actions: Sequence[Action],
    events: Sequence[Event] | None,
    recent_events: Sequence[Event],
    winner: int | None,
    turn_count: int,
) -> dict[str, object]:
    """Serialize the game section of an online room view.

    ``observation`` is the caller's own observation, or a public projection
    (any seat's observation with ``include_private`` false) for players who
    joined between rounds; private fields are then omitted entirely.
    """

    if observation is None:
        return {
            "hand": [],
            "drawn_card": None,
            "top_card": None,
            "starting_card": None,
            "active_color": None,
            "direction": 1,
            "pending_draw": 0,
            "pending_type": None,
            "draw_pile_size": None,
            "current_player": None,
            "turn_count": 0,
            "legal_actions": [],
            "events": (
                [serialize_event(event) for event in events]
                if events is not None
                else None
            ),
            "recent_events": [
                serialize_event(event) for event in recent_events
            ],
            "winner": None,
        }
    return {
        "hand": (
            [serialize_card(card) for card in observation.hand]
            if include_private
            else []
        ),
        "drawn_card": (
            serialize_card(observation.drawn_card)
            if include_private and observation.drawn_card is not None
            else None
        ),
        "top_card": serialize_card(observation.top_card),
        "starting_card": serialize_card(observation.discard_pile[0]),
        "active_color": (
            observation.active_color.value
            if observation.active_color is not None
            else None
        ),
        "direction": observation.direction,
        "pending_draw": observation.pending_draw,
        "pending_type": (
            observation.pending_type.value
            if observation.pending_type is not None
            else None
        ),
        "draw_pile_size": observation.draw_pile_size,
        "current_player": observation.current_player,
        "turn_count": turn_count,
        "legal_actions": [
            serialize_action(action, index)
            for index, action in enumerate(actions)
        ],
        "events": (
            [serialize_event(event) for event in events]
            if events is not None
            else None
        ),
        "recent_events": [serialize_event(event) for event in recent_events],
        "winner": winner,
    }


def serialize_game_view(
    *,
    game_id: str,
    revision: int,
    human_seat: int,
    human_name: str = "You",
    seat_bots: Sequence[str | None],
    seat_names: Sequence[str | None],
    observation: Observation,
    actions: Sequence[Action],
    events: Sequence[Event],
    recent_events: Sequence[Event],
    winner: int | None,
    turn_count: int,
    match_mode: str = "casual",
    crown_rule: str = "rotation",
    rotation: Sequence[int] = (),
    king_id: int | None = None,
    scores: Mapping[int, int] | None = None,
    last_round: Mapping[str, object] | None = None,
    point_limit: int = 500,
    match_winner_seat: int | None = None,
    round_index: int = 1,
) -> dict[str, object]:
    """Build a response exclusively from a human observation and public data."""

    players: list[dict[str, object]] = []
    match_scores = scores or {}
    for seat, card_count in enumerate(observation.hand_counts):
        is_human = seat == human_seat
        players.append(
            {
                "seat": seat,
                "name": human_name if is_human else seat_names[seat],
                "kind": "human" if is_human else "bot",
                "bot_name": None if is_human else seat_bots[seat],
                "card_count": card_count,
                "is_current": winner is None
                and seat == observation.current_player,
                "is_winner": seat == winner,
                "is_king": match_mode == "koth" and seat == king_id,
                "score": (
                    match_scores.get(seat)
                    if match_mode in {"koth", "points"}
                    else None
                ),
            }
        )

    status = "playing"
    if winner is not None:
        status = "won" if winner == human_seat else "lost"

    match: dict[str, object] = {"mode": match_mode}
    if match_mode == "koth":
        match.update(
            {
                "crown_rule": crown_rule,
                "king_seat": king_id,
                "rotation": list(rotation),
                "last_round": dict(last_round)
                if last_round is not None
                else None,
            }
        )
    elif match_mode == "points":
        match.update(
            {
                "point_limit": point_limit or None,
                "match_winner_seat": match_winner_seat,
                "last_round": dict(last_round)
                if last_round is not None
                else None,
            }
        )

    return {
        "game_id": game_id,
        "revision": revision,
        "round": round_index,
        "status": status,
        "human_seat": human_seat,
        "players": players,
        "hand": [serialize_card(card) for card in observation.hand],
        "drawn_card": (
            serialize_card(observation.drawn_card)
            if observation.drawn_card is not None
            else None
        ),
        "top_card": serialize_card(observation.top_card),
        # The round's opening flip; public info the browser needs to replay
        # the opening bot turns from an empty table.
        "starting_card": serialize_card(observation.discard_pile[0]),
        "active_color": (
            observation.active_color.value
            if observation.active_color is not None
            else None
        ),
        "direction": observation.direction,
        "pending_draw": observation.pending_draw,
        "pending_type": (
            observation.pending_type.value
            if observation.pending_type is not None
            else None
        ),
        "draw_pile_size": observation.draw_pile_size,
        "current_player": observation.current_player,
        "turn_count": turn_count,
        "legal_actions": [
            serialize_action(action, index)
            for index, action in enumerate(actions)
        ],
        "events": [serialize_event(event) for event in events],
        "recent_events": [serialize_event(event) for event in recent_events],
        "winner": winner,
        "rules": serialize_rules(observation.rules),
        "match": match,
    }

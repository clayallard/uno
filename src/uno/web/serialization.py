"""Human-safe JSON serialization for local web game sessions."""

from __future__ import annotations

from collections.abc import Sequence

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


def serialize_game_view(
    *,
    game_id: str,
    revision: int,
    bot_names: Sequence[str],
    observation: Observation,
    actions: Sequence[Action],
    events: Sequence[Event],
    winner: int | None,
    turn_count: int,
) -> dict[str, object]:
    """Build a response exclusively from a human observation and public data."""

    players: list[dict[str, object]] = []
    for seat, card_count in enumerate(observation.hand_counts):
        bot_name = None if seat == 0 else bot_names[seat - 1]
        if bot_name is None:
            bot_display_name = None
        elif bot_name == "color":
            bot_display_name = "Color Control"
        else:
            bot_display_name = bot_name.title()
        players.append(
            {
                "seat": seat,
                "name": ("You" if seat == 0 else f"{bot_display_name} Bot"),
                "kind": "human" if seat == 0 else "bot",
                "bot_name": bot_name,
                "card_count": card_count,
                "is_current": seat == observation.current_player,
                "is_winner": seat == winner,
            }
        )

    status = "playing"
    if winner is not None:
        status = "won" if winner == 0 else "lost"

    return {
        "game_id": game_id,
        "revision": revision,
        "status": status,
        "human_seat": 0,
        "players": players,
        "hand": [serialize_card(card) for card in observation.hand],
        "top_card": serialize_card(observation.top_card),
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
        "winner": winner,
        "rules": serialize_rules(observation.rules),
    }

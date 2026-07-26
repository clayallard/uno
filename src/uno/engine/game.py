"""Pure functions implementing Uno setup, legality, and transitions."""

from __future__ import annotations

import random
from dataclasses import replace

from .actions import Action, DrawCard, Pass, PlayCard
from .cards import (
    COLORS,
    DISTINCT_CARDS,
    DRAW_TYPES,
    STANDARD_DECK,
    WILD_TYPES,
    Card,
    CardType,
    build_deck,
)
from .rules import DeckRule, DrawRule, Rules, StackingRule, Wd4Rule
from .state import (
    CardPlayed,
    CardsDrawn,
    DeckReshuffled,
    DirectionReversed,
    Event,
    GameEnded,
    GameState,
    Observation,
    TurnSkipped,
)


class IllegalActionError(ValueError):
    """Raised when an action is not legal in the supplied state."""


def new_game(rules: Rules, num_players: int, seed: int) -> GameState:
    """Create a deterministic initial state for one Uno round."""

    if not isinstance(rules, Rules):
        raise TypeError("rules must be a Rules instance")
    if (
        not isinstance(num_players, int)
        or isinstance(num_players, bool)
        or not 2 <= num_players <= 10
    ):
        raise ValueError("num_players must be between 2 and 10")
    if not isinstance(seed, int) or isinstance(seed, bool):
        raise TypeError("seed must be an integer")

    rng = random.Random(seed)
    hands: list[list[Card]] = [[] for _ in range(num_players)]

    if rules.deck_rule is DeckRule.INFINITE:
        for _ in range(rules.hand_size):
            for hand in hands:
                if rules.card_weights is None:
                    hand.append(rng.choice(STANDARD_DECK))
                else:
                    hand.append(
                        rng.choices(
                            DISTINCT_CARDS, weights=rules.card_weights, k=1
                        )[0]
                    )
        top_card = (
            _sample_opening_card(rng)
            if rules.card_weights is None
            else _sample_weighted_opening_card(rng, rules.card_weights)
        )
        draw_pile: list[Card] = []
    else:
        draw_pile = (
            list(build_deck(rules.num_decks))
            if rules.card_weights is None
            else [
                card
                for card, weight in zip(
                    DISTINCT_CARDS, rules.card_weights, strict=True
                )
                for _ in range(int(weight) * rules.num_decks)
            ]
        )
        cards_needed = num_players * rules.hand_size + 1
        if len(draw_pile) < cards_needed:
            raise ValueError(
                "finite deck does not contain enough cards to deal the game"
            )
        rng.shuffle(draw_pile)
        for _ in range(rules.hand_size):
            for hand in hands:
                hand.append(draw_pile.pop())
        top_card = _flip_finite_opening_card(
            draw_pile,
            rng,
            allow_colored_actions=rules.card_weights is not None,
        )

    return GameState(
        rules=rules,
        hands=tuple(tuple(hand) for hand in hands),
        draw_pile=tuple(draw_pile),
        discard_pile=(top_card,),
        active_color=top_card.color,
        current_player=0,
        direction=1,
        pending_draw=0,
        pending_type=None,
        drawn_card=None,
        winner=None,
        turn_count=0,
        rng_state=rng.getstate(),
        pending_winner=None,
        discard_history=(top_card,),
    )


def legal_actions(state: GameState) -> tuple[Action, ...]:
    """Enumerate every legal atomic action for the current player."""

    if state.winner is not None:
        return ()
    if state.pending_winner is not None:
        return (DrawCard(),)

    hand = state.hands[state.current_player]
    if state.drawn_card is not None:
        actions = list(_play_variants(state.drawn_card))
        if state.rules.draw_rule is DrawRule.DRAW_ONE_MAY_PLAY:
            actions.append(Pass())
        return tuple(actions)

    actions: list[Action] = []
    if state.pending_draw:
        for card in _unique_cards(hand):
            if _is_stackable(card, state, hand):
                actions.extend(_play_variants(card))
        actions.append(DrawCard())
        return tuple(actions)

    for card in _unique_cards(hand):
        if _is_normally_playable(card, state, hand):
            actions.extend(_play_variants(card))
    actions.append(DrawCard())
    return tuple(actions)


def step(
    state: GameState, action: Action
) -> tuple[GameState, tuple[Event, ...]]:
    """Apply one legal action and return a new state plus public events."""

    actions = legal_actions(state)
    if action not in actions:
        raise IllegalActionError(
            f"illegal action {action!r}; legal actions are {actions!r}"
        )
    return _step_known_legal(state, action)


def _step_known_legal(
    state: GameState, action: Action
) -> tuple[GameState, tuple[Event, ...]]:
    """Apply an action already checked against ``legal_actions(state)``."""

    rng = random.Random.__new__(random.Random)
    rng.setstate(state.rng_state)

    if isinstance(action, PlayCard):
        next_state, events = _step_play(state, action)
    elif isinstance(action, DrawCard):
        next_state, events = _step_draw(state, rng)
    else:
        next_state = replace(
            state,
            current_player=_advance(state, state.current_player),
            drawn_card=None,
        )
        events = ()

    next_state = replace(
        next_state,
        turn_count=state.turn_count + 1,
        rng_state=rng.getstate(),
    )
    return next_state, events


def observe(state: GameState, player: int) -> Observation:
    """Return what one player is allowed to know about ``state``."""

    if (
        not isinstance(player, int)
        or isinstance(player, bool)
        or not 0 <= player < state.num_players
    ):
        raise ValueError("player is out of range")

    draw_pile_size = (
        None
        if state.rules.deck_rule is DeckRule.INFINITE
        else len(state.draw_pile)
    )
    visible_drawn = state.drawn_card if player == state.current_player else None
    return Observation(
        player=player,
        hand=state.hands[player],
        top_card=state.top_card,
        active_color=state.active_color,
        direction=state.direction,
        pending_draw=state.pending_draw,
        pending_type=state.pending_type,
        hand_counts=tuple(len(hand) for hand in state.hands),
        current_player=state.current_player,
        draw_pile_size=draw_pile_size,
        discard_pile=state.discard_history,
        rules=state.rules,
        drawn_card=visible_drawn,
    )


def is_terminal(state: GameState) -> bool:
    """Return whether the round has a winner."""

    return state.winner is not None


def _sample_opening_card(rng: random.Random) -> Card:
    card = rng.choice(STANDARD_DECK)
    while card.type is not CardType.NUMBER:
        card = rng.choice(STANDARD_DECK)
    return card


def _sample_weighted_opening_card(
    rng: random.Random, weights: tuple[float, ...]
) -> Card:
    cards_and_weights = tuple(
        (card, weight)
        for card, weight in zip(DISTINCT_CARDS, weights, strict=True)
        if card.type not in WILD_TYPES
    )
    cards, non_wild_weights = zip(*cards_and_weights, strict=True)
    return rng.choices(cards, weights=non_wild_weights, k=1)[0]


def _flip_finite_opening_card(
    draw_pile: list[Card],
    rng: random.Random,
    *,
    allow_colored_actions: bool = False,
) -> Card:
    if not any(card.type not in WILD_TYPES for card in draw_pile):
        raise ValueError(
            "the shuffled deck could not flip a non-wild opening card; "
            "add more non-wild cards to the distribution"
        )
    rejected: list[Card] = []
    while draw_pile:
        card = draw_pile.pop()
        if card.type not in WILD_TYPES and (
            allow_colored_actions or card.type is CardType.NUMBER
        ):
            if rejected:
                draw_pile.extend(rejected)
                rng.shuffle(draw_pile)
            return card
        rejected.append(card)
    raise ValueError("finite deck has no valid opening card after the deal")


def _unique_cards(hand: tuple[Card, ...]) -> tuple[Card, ...]:
    return tuple(dict.fromkeys(hand))


def _play_variants(card: Card) -> tuple[PlayCard, ...]:
    if card.type in WILD_TYPES:
        return tuple(PlayCard(card, color) for color in COLORS)
    return (PlayCard(card),)


def _is_normally_playable(
    card: Card, state: GameState, hand: tuple[Card, ...]
) -> bool:
    if card.type is CardType.WILD_DRAW_FOUR:
        return _wd4_is_legal(state, hand)
    if card.type is CardType.WILD:
        return True
    if state.active_color is None or card.color is state.active_color:
        return True

    top_card = state.top_card
    if card.type is CardType.NUMBER:
        return (
            top_card.type is CardType.NUMBER and card.number == top_card.number
        )
    return card.type is top_card.type


def _wd4_is_legal(state: GameState, hand: tuple[Card, ...]) -> bool:
    if state.rules.wd4_rule is Wd4Rule.ALWAYS_PLAYABLE:
        return True
    if state.active_color is None:
        return True
    return not any(card.color is state.active_color for card in hand)


def _is_stackable(card: Card, state: GameState, hand: tuple[Card, ...]) -> bool:
    if card.type not in DRAW_TYPES:
        return False
    if state.rules.stacking_rule is StackingRule.OFF:
        return False
    if (
        state.rules.stacking_rule is StackingRule.SAME_TYPE
        and card.type is not state.pending_type
    ):
        return False
    if card.type is CardType.WILD_DRAW_FOUR:
        return _wd4_is_legal(state, hand)
    return True


def _advance(state: GameState, player: int, steps: int = 1) -> int:
    return (player + state.direction * steps) % state.num_players


def _step_play(
    state: GameState, action: PlayCard
) -> tuple[GameState, tuple[Event, ...]]:
    player = state.current_player
    hands = list(state.hands)
    hand = list(hands[player])
    hand.remove(action.card)
    hands[player] = tuple(hand)

    active_color = (
        action.declared_color
        if action.card.type in WILD_TYPES
        else action.card.color
    )
    next_state = replace(
        state,
        hands=tuple(hands),
        discard_pile=(*state.discard_pile, action.card),
        discard_history=(*state.discard_history, action.card),
        active_color=active_color,
        drawn_card=None,
    )
    events: list[Event] = [
        CardPlayed(player, action.card, action.declared_color)
    ]

    if action.card.type in DRAW_TYPES:
        amount = 2 if action.card.type is CardType.DRAW_TWO else 4
        next_state = replace(
            next_state,
            current_player=_advance(state, player),
            pending_draw=state.pending_draw + amount,
            pending_type=action.card.type,
        )
        if not hand:
            next_state = replace(next_state, pending_winner=player)
        return next_state, tuple(events)

    if action.card.type is CardType.SKIP:
        skipped = _advance(state, player)
        next_state = replace(
            next_state,
            current_player=_advance(state, player, 2),
        )
        events.append(TurnSkipped(skipped))
    elif action.card.type is CardType.REVERSE:
        new_direction = -state.direction
        next_state = replace(next_state, direction=new_direction)
        events.append(DirectionReversed(new_direction))
        if state.num_players == 2:
            skipped = (player + new_direction) % state.num_players
            next_state = replace(next_state, current_player=player)
            events.append(TurnSkipped(skipped))
        else:
            next_state = replace(
                next_state,
                current_player=(player + new_direction) % state.num_players,
            )
    else:
        next_state = replace(
            next_state,
            current_player=_advance(state, player),
        )

    if not hand:
        next_state = replace(next_state, winner=player)
        events.append(GameEnded(player))
    return next_state, tuple(events)


def _step_draw(
    state: GameState, rng: random.Random
) -> tuple[GameState, tuple[Event, ...]]:
    player = state.current_player

    if state.pending_draw:
        next_state, _, events = _draw_many(state, state.pending_draw, rng)
        winner = state.pending_winner
        next_state = replace(
            next_state,
            current_player=_advance(state, player),
            pending_draw=0,
            pending_type=None,
            drawn_card=None,
            winner=winner,
            pending_winner=None,
        )
        if winner is not None:
            return next_state, (*events, GameEnded(winner))
        return next_state, events

    draw_rule = state.rules.draw_rule
    if draw_rule is DrawRule.DRAW_TO_MATCH:
        return _draw_to_match(state, rng)

    next_state, drawn, events = _draw_many(state, 1, rng)
    if draw_rule is DrawRule.DRAW_ONE_PASS or not drawn:
        next_state = replace(
            next_state,
            current_player=_advance(state, player),
            drawn_card=None,
        )
        return next_state, events

    card = drawn[-1]
    if _is_normally_playable(card, next_state, next_state.hands[player]):
        return replace(next_state, drawn_card=card), events

    next_state = replace(
        next_state,
        current_player=_advance(state, player),
        drawn_card=None,
    )
    return next_state, events


def _draw_to_match(
    state: GameState, rng: random.Random
) -> tuple[GameState, tuple[Event, ...]]:
    player = state.current_player
    next_state = state
    drawn: list[Card] = []
    events: list[Event] = []

    while True:
        next_state, card, draw_events = _draw_one(next_state, rng)
        events.extend(draw_events)
        if card is None:
            next_state = replace(
                next_state,
                current_player=_advance(state, player),
                drawn_card=None,
            )
            break
        drawn.append(card)
        if _is_normally_playable(card, next_state, next_state.hands[player]):
            next_state = replace(next_state, drawn_card=card)
            break

    events.append(CardsDrawn(player, len(drawn)))
    return next_state, tuple(events)


def _draw_many(
    state: GameState, count: int, rng: random.Random
) -> tuple[GameState, tuple[Card, ...], tuple[Event, ...]]:
    next_state = state
    drawn: list[Card] = []
    events: list[Event] = []
    for _ in range(count):
        next_state, card, draw_events = _draw_one(next_state, rng)
        events.extend(draw_events)
        if card is None:
            break
        drawn.append(card)
    events.append(CardsDrawn(state.current_player, len(drawn)))
    return next_state, tuple(drawn), tuple(events)


def _draw_one(
    state: GameState, rng: random.Random
) -> tuple[GameState, Card | None, tuple[Event, ...]]:
    events: list[Event] = []
    if state.rules.deck_rule is DeckRule.INFINITE:
        card = (
            rng.choice(STANDARD_DECK)
            if state.rules.card_weights is None
            else rng.choices(
                DISTINCT_CARDS, weights=state.rules.card_weights, k=1
            )[0]
        )
        draw_pile = state.draw_pile
        discard_pile = state.discard_pile
    else:
        pile = list(state.draw_pile)
        discard = list(state.discard_pile)
        if not pile and len(discard) > 1:
            top_card = discard[-1]
            pile = discard[:-1]
            rng.shuffle(pile)
            discard = [top_card]
            events.append(DeckReshuffled())
        if not pile:
            return state, None, tuple(events)
        card = pile.pop()
        draw_pile = tuple(pile)
        discard_pile = tuple(discard)

    hands = list(state.hands)
    hands[state.current_player] = (*hands[state.current_player], card)
    next_state = replace(
        state,
        hands=tuple(hands),
        draw_pile=draw_pile,
        discard_pile=discard_pile,
    )
    return next_state, card, tuple(events)

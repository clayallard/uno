"""Infinite sampling and finite physical-card conservation."""

from collections import Counter
from dataclasses import replace

from uno.engine.actions import DrawCard, PlayCard
from uno.engine.cards import STANDARD_DECK, Card, CardType
from uno.engine.game import legal_actions, new_game, step
from uno.engine.rules import DEFAULT_RULES, DeckRule, DrawRule, Rules
from uno.engine.state import DeckReshuffled, GameState


def all_physical_cards(state: GameState) -> Counter[Card]:
    return Counter(
        card
        for zone in (*state.hands, state.draw_pile, state.discard_pile)
        for card in zone
    )


def test_infinite_draws_are_seeded_iid_standard_cards_without_reshuffle() -> (
    None
):
    rules = replace(
        DEFAULT_RULES,
        deck_rule=DeckRule.INFINITE,
        draw_rule=DrawRule.DRAW_ONE_PASS,
    )
    state = new_game(rules, 3, seed=712)
    samples: list[Card] = []

    for _ in range(2_000):
        player = state.current_player
        before = len(state.hands[player])
        state, events = step(state, DrawCard())
        assert len(state.hands[player]) == before + 1
        samples.append(state.hands[player][-1])
        assert not any(isinstance(event, DeckReshuffled) for event in events)
        assert state.draw_pile == ()

    standard_cards = set(STANDARD_DECK)
    assert set(samples) <= standard_cards
    type_counts = Counter(card.type for card in samples)
    assert set(type_counts) == set(CardType)
    number_ratio = type_counts[CardType.NUMBER] / len(samples)
    wild_ratio = (
        type_counts[CardType.WILD] + type_counts[CardType.WILD_DRAW_FOUR]
    ) / len(samples)
    assert 0.64 < number_ratio < 0.77
    assert 0.04 < wild_ratio < 0.11


def test_finite_card_conservation_through_reshuffles_and_play() -> None:
    rules = Rules(
        deck_rule=DeckRule.FINITE,
        stacking_rule=DEFAULT_RULES.stacking_rule,
        wd4_rule=DEFAULT_RULES.wd4_rule,
        draw_rule=DrawRule.DRAW_ONE_PASS,
        hand_size=7,
    )
    state = new_game(rules, 4, seed=19)
    expected = Counter(STANDARD_DECK)
    for _ in range(2_000):
        assert all_physical_cards(state) == expected
        actions = legal_actions(state)
        if not actions:
            break
        plays = [action for action in actions if isinstance(action, PlayCard)]
        action = plays[0] if plays else DrawCard()
        state, events = step(state, action)
    else:
        raise AssertionError("finite conservation rollout did not terminate")

    assert all_physical_cards(state) == expected
    assert state.winner is not None

"""Seeded game setup and opening-discard behavior."""

from collections import Counter
from dataclasses import replace

import pytest

from uno.engine.actions import DrawCard, PlayCard
from uno.engine.cards import STANDARD_DECK, CardType, build_deck
from uno.engine.game import legal_actions, new_game
from uno.engine.rules import DEFAULT_RULES, DeckRule, Rules


@pytest.mark.parametrize("num_players", [2, 3, 4, 10])
@pytest.mark.parametrize("deck_rule", list(DeckRule))
def test_new_game_deals_every_player_and_is_seeded(
    num_players: int, deck_rule: DeckRule
) -> None:
    rules = replace(DEFAULT_RULES, deck_rule=deck_rule)
    state = new_game(rules, num_players, seed=2048)

    assert state == new_game(rules, num_players, seed=2048)
    assert state.num_players == num_players
    assert len(state.discard_pile) == 1
    assert state.top_card.type is not CardType.WILD_DRAW_FOUR
    assert state.winner is None
    assert state.pending_winner is None
    assert state.pending_draw == 0
    assert state.pending_type is None
    assert state.drawn_card is None
    assert state.turn_count == 0
    assert all(
        len(hand) == rules.hand_size
        for player, hand in enumerate(state.hands)
        if not (state.top_card.type is CardType.DRAW_TWO and player == 0)
    )
    if state.top_card.type is CardType.DRAW_TWO:
        assert len(state.hands[0]) == rules.hand_size + 2

    if deck_rule is DeckRule.INFINITE:
        assert state.draw_pile == ()
    else:
        all_cards = (
            card
            for zone in (*state.hands, state.draw_pile, state.discard_pile)
            for card in zone
        )
        assert Counter(all_cards) == Counter(build_deck(rules.num_decks))


@pytest.mark.parametrize("num_players", [1, 11, 0, -1, True, 2.5])
def test_new_game_rejects_invalid_player_count(num_players: object) -> None:
    with pytest.raises(ValueError):
        new_game(DEFAULT_RULES, num_players, 1)  # type: ignore[arg-type]


@pytest.mark.parametrize("seed", [True, 1.5, "1", None])
def test_new_game_rejects_non_integer_seed(seed: object) -> None:
    with pytest.raises(TypeError):
        new_game(DEFAULT_RULES, 2, seed)  # type: ignore[arg-type]


def test_finite_setup_rejects_a_deal_larger_than_the_deck() -> None:
    rules = Rules(deck_rule=DeckRule.FINITE, hand_size=54)

    with pytest.raises(ValueError, match="enough cards"):
        new_game(rules, 2, seed=1)


def _find_opening(
    card_type: CardType, deck_rule: DeckRule, num_players: int = 4
):
    rules = replace(DEFAULT_RULES, deck_rule=deck_rule)
    for seed in range(10_000):
        state = new_game(rules, num_players, seed)
        if state.top_card.type is card_type:
            return state
    raise AssertionError(f"no {card_type} opening found for {deck_rule}")


@pytest.mark.parametrize("deck_rule", list(DeckRule))
def test_opening_number_starts_with_player_zero(deck_rule: DeckRule) -> None:
    state = _find_opening(CardType.NUMBER, deck_rule)

    assert state.current_player == 0
    assert state.direction == 1
    assert state.active_color is state.top_card.color


@pytest.mark.parametrize("deck_rule", list(DeckRule))
def test_opening_skip_skips_player_zero(deck_rule: DeckRule) -> None:
    state = _find_opening(CardType.SKIP, deck_rule)

    assert state.current_player == 1
    assert state.direction == 1


@pytest.mark.parametrize("deck_rule", list(DeckRule))
def test_opening_reverse_changes_direction_and_starts_last_player(
    deck_rule: DeckRule,
) -> None:
    state = _find_opening(CardType.REVERSE, deck_rule)

    assert state.current_player == state.num_players - 1
    assert state.direction == -1


@pytest.mark.parametrize("deck_rule", list(DeckRule))
def test_opening_wild_leaves_color_unset(deck_rule: DeckRule) -> None:
    state = _find_opening(CardType.WILD, deck_rule)

    assert state.current_player == 0
    assert state.active_color is None
    colored_cards = [card for card in state.hands[0] if card.color is not None]
    assert colored_cards
    assert all(PlayCard(card) in legal_actions(state) for card in colored_cards)


@pytest.mark.parametrize("deck_rule", list(DeckRule))
def test_opening_draw_two_is_resolved_without_a_stack_response(
    deck_rule: DeckRule,
) -> None:
    state = _find_opening(CardType.DRAW_TWO, deck_rule)

    assert len(state.hands[0]) == state.rules.hand_size + 2
    assert state.current_player == 1
    assert state.pending_draw == 0
    assert state.pending_type is None
    assert legal_actions(state) != (DrawCard(),)


@pytest.mark.parametrize("deck_rule", list(DeckRule))
def test_opening_card_is_never_wild_draw_four(deck_rule: DeckRule) -> None:
    rules = replace(DEFAULT_RULES, deck_rule=deck_rule)

    for seed in range(300):
        state = new_game(rules, 4, seed)
        assert state.top_card.type is not CardType.WILD_DRAW_FOUR
        if deck_rule is DeckRule.FINITE:
            cards = (
                card
                for zone in (
                    *state.hands,
                    state.draw_pile,
                    state.discard_pile,
                )
                for card in zone
            )
            assert Counter(cards) == Counter(STANDARD_DECK)


def test_custom_hand_size_and_multiple_finite_decks_are_honored() -> None:
    rules = Rules(
        deck_rule=DeckRule.FINITE,
        num_decks=3,
        hand_size=11,
    )
    state = new_game(rules, 6, seed=52)

    opening_penalty = 2 if state.top_card.type is CardType.DRAW_TWO else 0
    assert len(state.hands[0]) == 11 + opening_penalty
    assert all(len(hand) == 11 for hand in state.hands[1:])
    cards = (
        card
        for zone in (*state.hands, state.draw_pile, state.discard_pile)
        for card in zone
    )
    assert Counter(cards) == Counter(build_deck(3))

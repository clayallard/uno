"""Deterministic randomized games over the complete configurable-rule grid."""

import itertools
import random
from collections import Counter

import pytest

from uno.engine.actions import PlayCard
from uno.engine.cards import STANDARD_DECK, CardType
from uno.engine.game import legal_actions, new_game, step
from uno.engine.rules import (
    DeckRule,
    DrawRule,
    Rules,
    StackingRule,
    Wd4Rule,
)

RULE_GRID = tuple(
    Rules(
        deck_rule=deck,
        stacking_rule=stacking,
        wd4_rule=wd4,
        draw_rule=draw,
    )
    for deck, stacking, wd4, draw in itertools.product(
        DeckRule,
        StackingRule,
        Wd4Rule,
        DrawRule,
    )
)


def rules_id(rules: Rules) -> str:
    return "-".join(
        (
            rules.deck_rule.value,
            rules.stacking_rule.value,
            rules.wd4_rule.value,
            rules.draw_rule.value,
        )
    )


def assert_state_invariants(state) -> None:
    assert state.direction in (-1, 1)
    assert 0 <= state.current_player < state.num_players
    assert state.pending_draw >= 0
    assert (state.pending_draw == 0) is (state.pending_type is None)
    if state.pending_type is not None:
        assert state.pending_type in (
            CardType.DRAW_TWO,
            CardType.WILD_DRAW_FOUR,
        )
    if state.drawn_card is not None:
        assert state.drawn_card in state.hands[state.current_player]
        assert state.pending_draw == 0
    if state.pending_winner is not None:
        assert state.hands[state.pending_winner] == ()
        assert state.pending_draw > 0
    if state.winner is not None:
        assert state.hands[state.winner] == ()

    if state.rules.deck_rule is DeckRule.INFINITE:
        assert state.draw_pile == ()
        assert all(
            card in STANDARD_DECK
            for zone in (*state.hands, state.discard_pile)
            for card in zone
        )
    else:
        cards = Counter(
            card
            for zone in (
                *state.hands,
                state.draw_pile,
                state.discard_pile,
            )
            for card in zone
        )
        assert cards == Counter(STANDARD_DECK)


@pytest.mark.parametrize("seed", [0, 17, 103])
@pytest.mark.parametrize("rules", RULE_GRID, ids=rules_id)
def test_randomized_game_across_full_rule_grid(rules: Rules, seed: int) -> None:
    state = new_game(rules, num_players=4, seed=seed)
    chooser = random.Random(seed ^ 0x5EED)

    for _ in range(5_000):
        assert_state_invariants(state)
        actions = legal_actions(state)
        if state.winner is not None:
            assert actions == ()
            return

        assert actions
        assert len(actions) == len(set(actions))
        plays = [action for action in actions if isinstance(action, PlayCard)]
        if plays and chooser.random() >= 0.10:
            candidates = plays
        else:
            candidates = list(actions)
        action = chooser.choice(candidates)
        prior_turn_count = state.turn_count

        state, events = step(state, action)

        assert state.turn_count == prior_turn_count + 1
        assert isinstance(events, tuple)

    pytest.fail(
        "play-preferring randomized game exceeded 5,000 actions: "
        f"{rules_id(rules)}, seed={seed}, "
        f"hand sizes={tuple(map(len, state.hands))}"
    )

"""Controlled draws, post-draw micro-phases, and finite exhaustion."""

from dataclasses import replace

from uno.engine.actions import DrawCard, Pass, PlayCard
from uno.engine.cards import Card, CardType, Color
from uno.engine.game import legal_actions, step
from uno.engine.rules import DEFAULT_RULES, DeckRule, DrawRule, Wd4Rule
from uno.engine.state import CardsDrawn, DeckReshuffled

RED_FIVE = Card(CardType.NUMBER, Color.RED, 5)
BLUE_SEVEN = Card(CardType.NUMBER, Color.BLUE, 7)


def finite_rules(draw_rule: DrawRule, **changes):
    return replace(
        DEFAULT_RULES,
        deck_rule=DeckRule.FINITE,
        draw_rule=draw_rule,
        **changes,
    )


def test_force_play_draw_enters_microphase_then_plays(
    state_factory,
) -> None:
    drawn = Card(CardType.NUMBER, Color.RED, 2)
    state = state_factory(
        hand=(BLUE_SEVEN,),
        rules=finite_rules(DrawRule.DRAW_ONE_FORCE_PLAY),
        draw_pile=(Card(CardType.NUMBER, Color.GREEN, 1), drawn),
    )

    after_draw, events = step(state, DrawCard())

    assert after_draw.current_player == 0
    assert after_draw.hands[0] == (BLUE_SEVEN, drawn)
    assert after_draw.drawn_card == drawn
    assert legal_actions(after_draw) == (PlayCard(drawn),)
    assert events == (CardsDrawn(0, 1),)

    after_play, _ = step(after_draw, PlayCard(drawn))
    assert after_play.current_player == 1
    assert after_play.drawn_card is None
    assert after_play.turn_count == state.turn_count + 2


def test_force_play_unplayable_draw_is_kept_and_turn_ends(
    state_factory,
) -> None:
    drawn = Card(CardType.NUMBER, Color.BLUE, 2)
    state = state_factory(
        hand=(BLUE_SEVEN,),
        rules=finite_rules(DrawRule.DRAW_ONE_FORCE_PLAY),
        draw_pile=(drawn,),
    )

    next_state, events = step(state, DrawCard())

    assert next_state.hands[0] == (BLUE_SEVEN, drawn)
    assert next_state.current_player == 1
    assert next_state.drawn_card is None
    assert events == (CardsDrawn(0, 1),)


def test_strict_drawn_wd4_is_unplayable_when_holding_active_color(
    state_factory,
) -> None:
    red = Card(CardType.NUMBER, Color.RED, 1)
    wd4 = Card(CardType.WILD_DRAW_FOUR)
    rules = finite_rules(
        DrawRule.DRAW_ONE_FORCE_PLAY,
        wd4_rule=Wd4Rule.NO_COLOR_MATCH,
    )
    state = state_factory(hand=(red,), rules=rules, draw_pile=(wd4,))

    next_state, _ = step(state, DrawCard())

    assert next_state.hands[0] == (red, wd4)
    assert next_state.current_player == 1
    assert next_state.drawn_card is None


def test_may_play_draw_offers_pass_and_pass_keeps_card(
    state_factory,
) -> None:
    drawn = Card(CardType.NUMBER, Color.RED, 2)
    state = state_factory(
        hand=(BLUE_SEVEN,),
        rules=finite_rules(DrawRule.DRAW_ONE_MAY_PLAY),
        draw_pile=(drawn,),
    )

    after_draw, _ = step(state, DrawCard())
    assert legal_actions(after_draw) == (PlayCard(drawn), Pass())

    after_pass, events = step(after_draw, Pass())
    assert after_pass.hands[0] == (BLUE_SEVEN, drawn)
    assert after_pass.current_player == 1
    assert after_pass.drawn_card is None
    assert events == ()


def test_draw_one_pass_ends_turn_even_when_card_is_playable(
    state_factory,
) -> None:
    drawn = Card(CardType.NUMBER, Color.RED, 2)
    state = state_factory(
        hand=(BLUE_SEVEN,),
        rules=finite_rules(DrawRule.DRAW_ONE_PASS),
        draw_pile=(drawn,),
    )

    next_state, events = step(state, DrawCard())

    assert next_state.hands[0] == (BLUE_SEVEN, drawn)
    assert next_state.current_player == 1
    assert next_state.drawn_card is None
    assert events == (CardsDrawn(0, 1),)


def test_draw_to_match_is_atomic_and_stops_on_first_playable_card(
    state_factory,
) -> None:
    blue_one = Card(CardType.NUMBER, Color.BLUE, 1)
    green_four = Card(CardType.NUMBER, Color.GREEN, 4)
    red_nine = Card(CardType.NUMBER, Color.RED, 9)
    state = state_factory(
        hand=(BLUE_SEVEN,),
        rules=finite_rules(DrawRule.DRAW_TO_MATCH),
        draw_pile=(red_nine, green_four, blue_one),
    )

    next_state, events = step(state, DrawCard())

    assert next_state.hands[0] == (
        BLUE_SEVEN,
        blue_one,
        green_four,
        red_nine,
    )
    assert next_state.current_player == 0
    assert next_state.drawn_card == red_nine
    assert next_state.draw_pile == ()
    assert legal_actions(next_state) == (PlayCard(red_nine),)
    assert events == (CardsDrawn(0, 3),)


def test_empty_finite_deck_draws_zero_and_advances(
    state_factory,
) -> None:
    state = state_factory(
        hand=(BLUE_SEVEN,),
        rules=finite_rules(DrawRule.DRAW_ONE_FORCE_PLAY),
        draw_pile=(),
        discard_pile=(RED_FIVE,),
    )

    next_state, events = step(state, DrawCard())

    assert next_state.hands == state.hands
    assert next_state.current_player == 1
    assert next_state.drawn_card is None
    assert events == (CardsDrawn(0, 0),)


def test_empty_draw_pile_reshuffles_discard_minus_top_deterministically(
    state_factory,
) -> None:
    blue_one = Card(CardType.NUMBER, Color.BLUE, 1)
    green_two = Card(CardType.NUMBER, Color.GREEN, 2)
    state = state_factory(
        hand=(BLUE_SEVEN,),
        rules=finite_rules(DrawRule.DRAW_ONE_FORCE_PLAY),
        draw_pile=(),
        discard_pile=(blue_one, green_two, RED_FIVE),
    )

    first, first_events = step(state, DrawCard())
    second, second_events = step(state, DrawCard())

    assert first == second
    assert first_events == second_events
    assert first.discard_pile == (RED_FIVE,)
    assert len(first.draw_pile) == 1
    assert len(first.hands[0]) == len(state.hands[0]) + 1
    assert first_events == (DeckReshuffled(), CardsDrawn(0, 1))


def test_draw_to_match_exhaustion_keeps_all_cards_and_ends_turn(
    state_factory,
) -> None:
    blue_one = Card(CardType.NUMBER, Color.BLUE, 1)
    green_two = Card(CardType.NUMBER, Color.GREEN, 2)
    state = state_factory(
        hand=(BLUE_SEVEN,),
        rules=finite_rules(DrawRule.DRAW_TO_MATCH),
        draw_pile=(),
        discard_pile=(blue_one, green_two, RED_FIVE),
    )

    next_state, events = step(state, DrawCard())

    assert next_state.current_player == 1
    assert next_state.drawn_card is None
    assert len(next_state.hands[0]) == 3
    assert next_state.draw_pile == ()
    assert next_state.discard_pile == (RED_FIVE,)
    assert events == (DeckReshuffled(), CardsDrawn(0, 2))


def test_partial_finite_penalty_draws_available_cards_then_clears(
    state_factory,
) -> None:
    available = Card(CardType.NUMBER, Color.BLUE, 1)
    state = state_factory(
        hand=(BLUE_SEVEN,),
        rules=finite_rules(DrawRule.DRAW_ONE_MAY_PLAY),
        draw_pile=(available,),
        discard_pile=(RED_FIVE,),
        pending_draw=4,
        pending_type=CardType.WILD_DRAW_FOUR,
    )

    next_state, events = step(state, DrawCard())

    assert next_state.hands[0] == (BLUE_SEVEN, available)
    assert next_state.current_player == 1
    assert next_state.pending_draw == 0
    assert next_state.pending_type is None
    assert events == (CardsDrawn(0, 1),)

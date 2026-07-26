"""King of the Hill team play: the challengers against the crown."""

from __future__ import annotations

import random
from collections.abc import Sequence

import pytest

from uno.bots import CoalitionBot, GreedyBot, create_bot
from uno.bots.coalition_bot import CLOSE_TO_WINNING
from uno.engine.actions import Action, DrawCard, PlayCard
from uno.engine.cards import Card, CardType, Color
from uno.engine.game import legal_actions, new_game, observe, step
from uno.engine.rules import DEFAULT_RULES
from uno.engine.state import Observation
from uno.web.rooms import RoomService
from uno.web.session import GameService

RED_FIVE = Card(CardType.NUMBER, Color.RED, 5)
RED_NINE = Card(CardType.NUMBER, Color.RED, 9)
RED_SKIP = Card(CardType.SKIP, Color.RED)
RED_REVERSE = Card(CardType.REVERSE, Color.RED)
RED_DRAW_TWO = Card(CardType.DRAW_TWO, Color.RED)
BLUE_DRAW_TWO = Card(CardType.DRAW_TWO, Color.BLUE)
WD4 = Card(CardType.WILD_DRAW_FOUR)

BOT_SEAT = 0
RNG = random.Random(7)


class _Recorder:
    """A base policy that reports the choices it was offered."""

    def __init__(self) -> None:
        self.offered: tuple[Action, ...] = ()

    def act(
        self,
        obs: Observation,
        legal_actions: Sequence[Action],
        rng: random.Random,
    ) -> Action:
        del obs, rng
        self.offered = tuple(legal_actions)
        return legal_actions[0]


def _observe(
    hand: tuple[Card, ...],
    counts: tuple[int, ...],
    *,
    direction: int = 1,
    top_card: Card = RED_FIVE,
    pending_draw: int = 0,
    pending_type: CardType | None = None,
) -> Observation:
    """Observe a table from the bot's seat, which always sits at zero."""

    return Observation(
        player=BOT_SEAT,
        hand=hand,
        top_card=top_card,
        active_color=top_card.color,
        direction=direction,
        pending_draw=pending_draw,
        pending_type=pending_type,
        hand_counts=(len(hand), *counts[1:]),
        current_player=BOT_SEAT,
        draw_pile_size=40,
        discard_pile=(top_card,),
        rules=DEFAULT_RULES,
        drawn_card=None,
    )


def _plays(*cards: Card) -> tuple[PlayCard, ...]:
    return tuple(PlayCard(card) for card in cards)


def _decide(
    obs: Observation,
    actions: Sequence[Action],
    king_seat: int,
    base: object | None = None,
) -> Action:
    bot = CoalitionBot(base or GreedyBot(), king_seat)
    return bot.act(obs, actions, random.Random(1))


def test_a_challenger_aims_its_draw_two_at_the_king() -> None:
    """The seat about to eat the pile is the one the coalition wants hit."""

    hand = (RED_DRAW_TWO, RED_FIVE)
    actions = (*_plays(RED_DRAW_TWO, RED_FIVE), DrawCard())

    at_the_king = _decide(_observe(hand, (2, 5, 5)), actions, king_seat=1)
    at_a_teammate = _decide(_observe(hand, (2, 5, 5)), actions, king_seat=2)

    assert at_the_king == PlayCard(RED_DRAW_TWO)
    assert at_a_teammate == PlayCard(RED_FIVE)


def test_a_challenger_spends_a_skip_on_the_king_not_a_teammate() -> None:
    hand = (RED_SKIP, RED_FIVE)
    actions = (*_plays(RED_SKIP, RED_FIVE), DrawCard())

    at_the_king = _decide(_observe(hand, (2, 5, 5)), actions, king_seat=1)
    at_a_teammate = _decide(_observe(hand, (2, 5, 5)), actions, king_seat=2)

    assert at_the_king == PlayCard(RED_SKIP)
    assert at_a_teammate == PlayCard(RED_FIVE)


def test_a_challenger_reverses_the_turn_away_from_a_king_about_to_win() -> None:
    """With no attack in hand, sending play back still denies the crown."""

    hand = (RED_REVERSE, RED_FIVE)
    actions = (*_plays(RED_REVERSE, RED_FIVE), DrawCard())
    obs = _observe(hand, (2, 1, 5))

    assert _decide(obs, actions, king_seat=1) == PlayCard(RED_REVERSE)


def test_a_challenger_lets_a_teammate_on_their_last_card_play() -> None:
    """Attacking the seat that can go out would hand the round back."""

    hand = (RED_DRAW_TWO, RED_SKIP, RED_FIVE)
    actions = (*_plays(RED_DRAW_TWO, RED_SKIP, RED_FIVE), DrawCard())
    obs = _observe(hand, (3, 1, 5))

    assert _decide(obs, actions, king_seat=2) == PlayCard(RED_FIVE)


def test_a_challenger_draws_rather_than_bury_a_teammate_who_can_win() -> None:
    """With nothing harmless to play, taking a card is the team's best move."""

    hand = (RED_DRAW_TWO, RED_SKIP)
    actions = (*_plays(RED_DRAW_TWO, RED_SKIP), DrawCard())
    obs = _observe(hand, (2, 1, 5))

    assert _decide(obs, actions, king_seat=2) == DrawCard()


def test_a_challenger_still_takes_its_own_win() -> None:
    """A challenger's win denies the crown as surely as a teammate's."""

    actions = (PlayCard(RED_DRAW_TWO), DrawCard())
    obs = _observe((RED_DRAW_TWO,), (1, 1, 5))

    assert _decide(obs, actions, king_seat=2) == PlayCard(RED_DRAW_TWO)


def test_a_challenger_does_not_hand_a_winning_king_the_turn() -> None:
    """Every attack beats a quiet card once the crown is one card away."""

    hand = (RED_SKIP, RED_FIVE)
    actions = (*_plays(RED_SKIP, RED_FIVE), DrawCard())
    obs = _observe(hand, (2, 1, 5))

    assert _decide(obs, actions, king_seat=1) == PlayCard(RED_SKIP)


def test_the_direction_of_play_decides_who_an_attack_lands_on() -> None:
    """Reversed play puts the other neighbor next, and the coalition sees it."""

    hand = (RED_DRAW_TWO, RED_FIVE)
    actions = (*_plays(RED_DRAW_TWO, RED_FIVE), DrawCard())
    counts = (2, 5, 5)

    clockwise = _observe(hand, counts, direction=1)
    counterclockwise = _observe(hand, counts, direction=-1)

    # Seat 2 is the king: only counterclockwise play puts them next in line.
    assert _decide(clockwise, actions, king_seat=2) == PlayCard(RED_FIVE)
    assert _decide(counterclockwise, actions, king_seat=2) == PlayCard(
        RED_DRAW_TWO
    )


def test_a_challenger_stacks_a_pending_pile_onto_the_king() -> None:
    obs = _observe(
        (RED_DRAW_TWO, RED_FIVE),
        (2, 5, 5),
        top_card=BLUE_DRAW_TWO,
        pending_draw=2,
        pending_type=CardType.DRAW_TWO,
    )
    actions = (PlayCard(RED_DRAW_TWO), DrawCard())

    assert _decide(obs, actions, king_seat=1) == PlayCard(RED_DRAW_TWO)


def test_a_challenger_eats_a_pile_rather_than_stack_it_on_a_teammate() -> None:
    """Taking the damage keeps the coalition's best challenger alive."""

    obs = _observe(
        (RED_DRAW_TWO, RED_FIVE, RED_NINE),
        (3, CLOSE_TO_WINNING, 5),
        top_card=BLUE_DRAW_TWO,
        pending_draw=2,
        pending_type=CardType.DRAW_TWO,
    )
    actions = (PlayCard(RED_DRAW_TWO), DrawCard())

    assert _decide(obs, actions, king_seat=2) == DrawCard()


def test_a_challenger_passes_a_pile_to_the_furthest_teammate() -> None:
    """Damage belongs on the challenger least likely to take the crown."""

    obs = _observe(
        (RED_DRAW_TWO, RED_FIVE),
        (2, 9, 5),
        top_card=BLUE_DRAW_TWO,
        pending_draw=2,
        pending_type=CardType.DRAW_TWO,
    )
    actions = (PlayCard(RED_DRAW_TWO), DrawCard())

    assert _decide(obs, actions, king_seat=2) == PlayCard(RED_DRAW_TWO)


def test_the_king_plays_its_own_game() -> None:
    """On the throne a bot is on its own, with every legal action open."""

    recorder = _Recorder()
    hand = (RED_DRAW_TWO, RED_SKIP, RED_FIVE)
    actions = (*_plays(RED_DRAW_TWO, RED_SKIP, RED_FIVE), DrawCard())
    obs = _observe(hand, (3, 1, 5))

    CoalitionBot(recorder, BOT_SEAT).act(obs, actions, RNG)

    assert recorder.offered == actions


def test_the_wrapped_strategy_still_picks_among_the_coalition_moves() -> None:
    """Team play narrows the choices; the personality makes the choice."""

    recorder = _Recorder()
    hand = (RED_DRAW_TWO, RED_SKIP, RED_FIVE)
    actions = (*_plays(RED_DRAW_TWO, RED_SKIP, RED_FIVE), DrawCard())
    obs = _observe(hand, (3, 1, 5))

    _decide(obs, actions, king_seat=2, base=recorder)

    # Seat 1 can go out next turn, so nothing that touches them is offered.
    assert recorder.offered == (PlayCard(RED_FIVE),)


def test_a_wild_keeps_every_declared_color_on_the_table() -> None:
    """Color choice is the strategy's call: team play never prunes it."""

    recorder = _Recorder()
    hand = (WD4, RED_FIVE)
    wilds = tuple(PlayCard(WD4, color) for color in Color)
    actions = (*wilds, PlayCard(RED_FIVE), DrawCard())
    obs = _observe(hand, (2, 1, 5))

    _decide(obs, actions, king_seat=1, base=recorder)

    # The king is one card from going out, so every WD4 color beats a number.
    assert recorder.offered == wilds


@pytest.mark.parametrize("seats", [2, 3, 4, 5])
def test_a_coalition_bot_only_ever_returns_a_legal_action(seats: int) -> None:
    """Fuzz every seat of a real game against every wrapped strategy."""

    for strategy in ("random", "greedy", "aggressive", "defensive", "color"):
        for seed in range(15):
            state = new_game(DEFAULT_RULES, seats, seed)
            king_seat = seed % seats
            bots = [
                CoalitionBot(create_bot(strategy), king_seat)
                for _ in range(seats)
            ]
            rng = random.Random(seed)
            for _ in range(500):
                if state.winner is not None:
                    break
                actions = legal_actions(state)
                seat = state.current_player
                chosen = bots[seat].act(observe(state, seat), actions, rng)
                assert chosen in actions
                state, _ = step(state, chosen)


def test_a_local_koth_match_seats_the_king_alone_against_a_coalition() -> None:
    service = GameService()
    view = service.create_game(
        [{"bot": "aggressive"}, {"bot": "defensive"}, {"bot": "greedy"}],
        seed=73,
        match_mode="koth",
    )

    game_id = view["game_id"]
    session = service._sessions[game_id]  # noqa: SLF001
    king_seat = session.king_id

    assert king_seat == session.human_seat
    for seat, bot in enumerate(session.bots):
        if bot is None:
            continue
        assert isinstance(bot, CoalitionBot)
        assert bot.king_seat == king_seat
        assert seat != king_seat


def test_a_casual_local_game_leaves_every_bot_to_itself() -> None:
    service = GameService()
    view = service.create_game([{"bot": "aggressive"}, {"bot": "greedy"}], 5)

    session = service._sessions[view["game_id"]]  # noqa: SLF001

    assert not any(
        isinstance(bot, CoalitionBot) for bot in session.bots if bot is not None
    )


def test_an_online_koth_room_forms_a_coalition_around_the_king() -> None:
    service = RoomService(seed_source=lambda: 11)
    view = service.create_room("Clay")
    code, token = view["code"], view["player_token"]
    revision = service.get_view(code, token)["revision"]
    service.configure_room(
        code,
        token,
        revision,
        seats=[
            {"kind": "human", "seat": 0},
            {"kind": "bot", "bot": "aggressive", "name": None},
            {"kind": "bot", "bot": "defensive", "name": None},
        ],
        match_mode="koth",
    )
    started = service.start_round(code, token)

    room = service._rooms[code]  # noqa: SLF001
    king_seat = started["match"]["king_seat"]

    assert king_seat is not None
    for seat, bot in enumerate(room.bots):
        if bot is None:
            continue
        if seat == king_seat:
            assert not isinstance(bot, CoalitionBot)
        else:
            assert isinstance(bot, CoalitionBot)
            assert bot.king_seat == king_seat

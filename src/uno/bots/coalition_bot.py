"""King of the Hill team play: the seats off the throne against the crown.

In a King of the Hill match only the king's win defends the crown, so every
other seat shares one goal — end the round with anybody but the king.  A
challenger therefore wins outright if it can, and otherwise spends its cards
on the king rather than on the teammate best placed to take the crown.

This is a wrapper, not a new personality: it narrows the legal actions to
the ones that serve the coalition and lets the wrapped bot pick among them,
so an aggressive challenger still swings and a defensive one still hoards.
It reads nothing the seat cannot already see at the table — hand sizes, the
turn order, and who wears the crown are public — so the coalition never
plays off a teammate's hidden hand.
"""

from __future__ import annotations

import random
from collections.abc import Sequence
from dataclasses import dataclass

from uno.engine.actions import Action, DrawCard, PlayCard
from uno.engine.cards import DRAW_TYPES, CardType
from uno.engine.state import Observation

from .base import Bot, choose_play, draw_or_pass, play_actions, require_actions

# A hand this small is one turn away from ending the round.
CLOSE_TO_WINNING = 2

# A challenger's own win denies the crown just as well as a teammate's, so
# shedding the last card outranks every tactical consideration below.
WIN_NOW = 1000
# Cards are the real currency: only draw cards set a target back.
HIT_KING = 40
HIT_TEAMMATE = -30
# Burying the teammate nearest the crown throws away the coalition's best
# shot at the round, which is exactly what the king wants.
HIT_CLOSE_TEAMMATE = -60
# Turns are worth less than cards, but a stolen turn still stalls a king.
DENY_KING = 30
DENY_CLOSE_TEAMMATE = -60
# Both denial and damage matter more as the crown closes on the win.
KING_URGENCY = 40
GIVE_KING_TURN = -20
# Hand the turn to a teammate who can go out on it.
LET_TEAMMATE_WIN = 25
# Drawing is progress lost, scaled by the pile a stack would leave behind.
DRAW_COST = -4


@dataclass(frozen=True, slots=True)
class _Effects:
    """Where an action lands, read from the public turn order alone."""

    # The seat left holding the pending pile.
    drawn_on: int | None
    # The seat whose turn the action takes away.
    denied: int | None
    # The seat that gets the next unencumbered turn.
    free_turn: int | None


class CoalitionBot:
    """Play a seat for the coalition while the crown sits elsewhere."""

    def __init__(self, base: Bot, king_seat: int) -> None:
        self.base = base
        self.king_seat = king_seat

    def act(
        self,
        obs: Observation,
        legal_actions: Sequence[Action],
        rng: random.Random,
    ) -> Action:
        require_actions(legal_actions)
        if obs.player == self.king_seat:
            # Wearing the crown means playing for yourself again.
            return self.base.act(obs, legal_actions, rng)
        if obs.pending_draw:
            return self._answer_pile(obs, legal_actions, rng)

        best = _best_for_coalition(obs, legal_actions, self.king_seat)
        return self.base.act(obs, best, rng)

    def _answer_pile(
        self,
        obs: Observation,
        legal_actions: Sequence[Action],
        rng: random.Random,
    ) -> Action:
        """Pass a pending pile to the king, or take it to spare a teammate."""

        stacks = play_actions(legal_actions)
        target = _next_seat(obs)
        if not stacks or not self._may_stack_on(obs, target):
            return draw_or_pass(legal_actions)

        hostile = target == self.king_seat
        return choose_play(
            obs,
            stacks,
            rng,
            lambda action: (
                _draw_amount(action) if hostile else -_draw_amount(action),
            ),
        )

    def _may_stack_on(self, obs: Observation, target: int) -> bool:
        if target == self.king_seat:
            return True
        # Burying a teammate only serves the king, so eat the pile instead —
        # unless they are further from the crown than we are, which makes us
        # the better shot and them the cheaper place to put the damage.
        counts = obs.hand_counts
        return (
            counts[target] > CLOSE_TO_WINNING
            and counts[target] > counts[obs.player]
        )


def _best_for_coalition(
    obs: Observation,
    legal_actions: Sequence[Action],
    king_seat: int,
) -> tuple[Action, ...]:
    """Return the actions that serve the coalition equally well."""

    scores = [_score(obs, action, king_seat) for action in legal_actions]
    best = max(scores)
    return tuple(
        action
        for action, score in zip(legal_actions, scores, strict=True)
        if score == best
    )


def _score(obs: Observation, action: Action, king_seat: int) -> int:
    """Rate one action by who it lands on, from the coalition's side."""

    if isinstance(action, PlayCard) and len(obs.hand) == 1:
        return WIN_NOW

    counts = obs.hand_counts
    urgency = KING_URGENCY if counts[king_seat] <= CLOSE_TO_WINNING else 0
    effects = _effects(obs, action)
    score = 0

    if effects.drawn_on == king_seat:
        score += HIT_KING + urgency
    elif effects.drawn_on is not None:
        score += HIT_TEAMMATE
        if counts[effects.drawn_on] <= CLOSE_TO_WINNING:
            score += HIT_CLOSE_TEAMMATE

    if effects.denied == king_seat:
        score += DENY_KING + urgency
    elif (
        effects.denied is not None
        and counts[effects.denied] <= CLOSE_TO_WINNING
    ):
        score += DENY_CLOSE_TEAMMATE

    if effects.free_turn == king_seat:
        score += GIVE_KING_TURN * (2 if counts[king_seat] == 1 else 1)
    elif effects.free_turn is not None and counts[effects.free_turn] == 1:
        score += LET_TEAMMATE_WIN

    if isinstance(action, DrawCard):
        score += DRAW_COST * max(1, obs.pending_draw)
    return score


def _effects(obs: Observation, action: Action) -> _Effects:
    """Resolve an action against the engine's turn order."""

    after = _next_seat(obs)
    if not isinstance(action, PlayCard):
        # Drawing or passing simply hands the turn along.
        return _Effects(None, None, after)

    card = action.card.type
    if card in DRAW_TYPES:
        # The next seat answers under duress: stack the pile on, or eat it.
        return _Effects(after, None, None)
    if card is CardType.SKIP:
        return _Effects(None, after, _next_seat(obs, steps=2))
    if card is CardType.REVERSE:
        if len(obs.hand_counts) == 2:
            return _Effects(None, after, obs.player)
        # Sending play back the way it came bypasses the seat next in line.
        return _Effects(None, after, _next_seat(obs, steps=-1))
    return _Effects(None, None, after)


def _next_seat(obs: Observation, steps: int = 1) -> int:
    return (obs.player + obs.direction * steps) % len(obs.hand_counts)


def _draw_amount(action: PlayCard) -> int:
    return 4 if action.card.type is CardType.WILD_DRAW_FOUR else 2

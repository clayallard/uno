"""Thread-safe in-memory lifecycle for local browser game sessions."""

from __future__ import annotations

import hashlib
import random
import secrets
import threading
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from uno.bots import BOT_NAMES, Bot, create_bot
from uno.engine import (
    DEFAULT_RULES,
    Action,
    Event,
    GameState,
    Rules,
    is_terminal,
    legal_actions,
    new_game,
    observe,
    step,
)

from .serialization import serialize_game_view

_MAX_BOT_NAME_LENGTH = 24


class SessionError(Exception):
    """Base class for errors raised at the web session boundary."""


class GameNotFoundError(SessionError):
    """Raised when an opaque game id does not identify a live session."""


class InvalidGameOptionsError(SessionError):
    """Raised when a session cannot be created from the supplied options."""


class RevisionConflictError(SessionError):
    """Raised when a human action targets an outdated game view."""

    def __init__(self, supplied_revision: int, current_revision: int) -> None:
        self.supplied_revision = supplied_revision
        self.current_revision = current_revision
        super().__init__(
            f"revision {supplied_revision} is stale; "
            f"current revision is {current_revision}"
        )


class InvalidActionError(SessionError):
    """Raised when an action id is malformed or unavailable in this revision."""


class AutoplayLimitError(SessionError):
    """Raised when bot autoplay exceeds its defensive action limit."""


class BotDecisionError(SessionError):
    """Raised when a registered bot violates the policy contract."""


@dataclass(slots=True)
class _GameSession:
    """One live game; per-seat tuples hold ``None`` at the human's seat."""

    game_id: str
    revision: int
    seed: int
    human_seat: int
    seat_bots: tuple[str | None, ...]
    seat_names: tuple[str | None, ...]
    bots: tuple[Bot | None, ...]
    bot_rngs: tuple[random.Random | None, ...]
    state: GameState
    events: tuple[Event, ...]


class GameService:
    """Own full game state while exposing only the human seat's view."""

    def __init__(
        self,
        *,
        max_bot_actions: int = 10_000,
        event_limit: int = 50,
    ) -> None:
        if (
            not isinstance(max_bot_actions, int)
            or isinstance(max_bot_actions, bool)
            or max_bot_actions < 1
        ):
            raise ValueError("max_bot_actions must be a positive integer")
        if (
            not isinstance(event_limit, int)
            or isinstance(event_limit, bool)
            or event_limit < 1
        ):
            raise ValueError("event_limit must be a positive integer")

        self._max_bot_actions = max_bot_actions
        self._event_limit = event_limit
        self._sessions: dict[str, _GameSession] = {}
        self._lock = threading.RLock()

    def create_game(
        self,
        bot_specs: Sequence[object],
        seed: int | None = None,
        rules: Rules = DEFAULT_RULES,
        shuffle_seats: bool = False,
    ) -> dict[str, object]:
        """Create a game and run opening bot turns before returning its view.

        ``bot_specs`` lists the opponents clockwise from the human.  Engine
        seats are assigned by rotating that table cycle so a seed-derived
        random player holds engine seat zero, which always acts first and
        absorbs the first flipped card.  Rotation preserves every neighbor
        relationship, so the browser's relative layout is unchanged while
        the starting player varies per seed.
        """

        specs = _validate_bot_specs(bot_specs)
        actual_seed = _validate_seed(seed)
        if not isinstance(rules, Rules):
            raise InvalidGameOptionsError("rules must be a Rules instance")
        if not isinstance(shuffle_seats, bool):
            raise InvalidGameOptionsError("shuffle_seats must be a boolean")

        num_players = len(specs) + 1
        seating_rng = random.Random(_seating_seed(actual_seed))
        ordered_specs = list(specs)
        if shuffle_seats:
            seating_rng.shuffle(ordered_specs)
        starter_index = seating_rng.randrange(num_players)

        human_seat = -starter_index % num_players
        seat_bots: list[str | None] = [None] * num_players
        seat_names: list[str | None] = [None] * num_players
        bots: list[Bot | None] = [None] * num_players
        rngs: list[random.Random | None] = [None] * num_players
        for position, (name, strategy) in enumerate(ordered_specs, start=1):
            seat = (position - starter_index) % num_players
            seat_bots[seat] = strategy
            seat_names[seat] = name
            bots[seat] = create_bot(strategy)
            rngs[seat] = random.Random(_bot_seed(actual_seed, seat))

        try:
            state = new_game(rules, num_players, actual_seed)
        except (TypeError, ValueError) as error:
            raise InvalidGameOptionsError(str(error)) from error

        state, opening_events = self._autoplay(
            state,
            tuple(bots),
            tuple(rngs),
            human_seat,
        )
        with self._lock:
            game_id = self._new_game_id()
            session = _GameSession(
                game_id=game_id,
                revision=0,
                seed=actual_seed,
                human_seat=human_seat,
                seat_bots=tuple(seat_bots),
                seat_names=tuple(seat_names),
                bots=tuple(bots),
                bot_rngs=tuple(rngs),
                state=state,
                events=self._latest(opening_events),
            )
            self._sessions[game_id] = session
            return self._view(session, opening_events)

    def get_game(self, game_id: str) -> dict[str, object]:
        """Return a fresh human-safe view of a live game.

        A read never repeats transition events: ``recent_events`` is empty so
        that a refresh or poll cannot replay animations for old moves.
        """

        with self._lock:
            return self._view(self._get(game_id))

    def submit_action(
        self,
        game_id: str,
        revision: int,
        action_id: str,
    ) -> dict[str, object]:
        """Apply one human action and following bot turns atomically."""

        with self._lock:
            session = self._get(game_id)
            if (
                not isinstance(revision, int)
                or isinstance(revision, bool)
                or revision < 0
            ):
                raise InvalidActionError(
                    "revision must be a non-negative integer"
                )
            if revision != session.revision:
                raise RevisionConflictError(revision, session.revision)
            if not isinstance(action_id, str):
                raise InvalidActionError("action_id must be a string")

            actions = self._human_actions(session)
            action = _action_for_id(actions, action_id)
            if action is None:
                raise InvalidActionError(
                    f"action id {action_id!r} is not available"
                )

            rngs = tuple(
                _clone_rng(rng) if rng is not None else None
                for rng in session.bot_rngs
            )
            state, human_events = step(session.state, action)
            state, bot_events = self._autoplay(
                state,
                session.bots,
                rngs,
                session.human_seat,
            )

            transition_events = (*human_events, *bot_events)
            session.state = state
            session.bot_rngs = rngs
            session.events = self._latest((*session.events, *transition_events))
            session.revision += 1
            return self._view(session, transition_events)

    def delete_game(self, game_id: str) -> None:
        """Permanently remove an in-memory game session."""

        with self._lock:
            self._get(game_id)
            del self._sessions[game_id]

    def _autoplay(
        self,
        state: GameState,
        bots: tuple[Bot | None, ...],
        rngs: tuple[random.Random | None, ...],
        human_seat: int,
    ) -> tuple[GameState, tuple[Event, ...]]:
        events: list[Event] = []
        actions_taken = 0
        while not is_terminal(state) and state.current_player != human_seat:
            if actions_taken >= self._max_bot_actions:
                raise AutoplayLimitError(
                    "bot autoplay exceeded the configured action limit"
                )

            seat = state.current_player
            available = legal_actions(state)
            if not available:
                raise BotDecisionError(
                    f"bot at seat {seat} has no action before game end"
                )
            bot = bots[seat]
            rng = rngs[seat]
            if bot is None or rng is None:
                raise BotDecisionError(f"no bot occupies seat {seat}")
            chosen = bot.act(observe(state, seat), available, rng)
            if chosen not in available:
                raise BotDecisionError(
                    f"bot at seat {seat} returned an illegal action"
                )
            state, action_events = step(state, chosen)
            events.extend(action_events)
            actions_taken += 1
        return state, tuple(events)

    def _view(
        self,
        session: _GameSession,
        recent_events: tuple[Event, ...] = (),
    ) -> dict[str, object]:
        observation = observe(session.state, session.human_seat)
        return serialize_game_view(
            game_id=session.game_id,
            revision=session.revision,
            human_seat=session.human_seat,
            seat_bots=session.seat_bots,
            seat_names=session.seat_names,
            observation=observation,
            actions=self._human_actions(session),
            events=session.events,
            recent_events=recent_events,
            winner=session.state.winner,
            turn_count=session.state.turn_count,
        )

    def _human_actions(self, session: _GameSession) -> tuple[Action, ...]:
        state = session.state
        if is_terminal(state) or state.current_player != session.human_seat:
            return ()
        return legal_actions(state)

    def _get(self, game_id: str) -> _GameSession:
        try:
            return self._sessions[game_id]
        except (KeyError, TypeError):
            raise GameNotFoundError(f"game {game_id!r} was not found") from None

    def _new_game_id(self) -> str:
        while True:
            game_id = secrets.token_urlsafe(24)
            if game_id not in self._sessions:
                return game_id

    def _latest(self, events: Sequence[Event]) -> tuple[Event, ...]:
        return tuple(events[-self._event_limit :])


def _validate_bot_specs(
    bot_specs: Sequence[object],
) -> tuple[tuple[str, str], ...]:
    """Return ``(display_name, strategy)`` pairs in submitted table order."""

    if isinstance(bot_specs, (str, bytes)):
        raise InvalidGameOptionsError("bots must be a sequence of bot specs")
    try:
        items = tuple(bot_specs)
    except TypeError:
        raise InvalidGameOptionsError(
            "bots must be a sequence of bot specs"
        ) from None
    if not 1 <= len(items) <= 9:
        raise InvalidGameOptionsError("choose between one and nine bots")

    specs: list[tuple[str, str]] = []
    for index, item in enumerate(items):
        if not isinstance(item, Mapping):
            raise InvalidGameOptionsError(
                "each bot must be an object with 'bot' and optional 'name'"
            )
        unknown_keys = set(item) - {"bot", "name"}
        if unknown_keys:
            raise InvalidGameOptionsError(
                f"unknown bot option {sorted(unknown_keys)[0]!r}"
            )
        strategy = item.get("bot")
        if not isinstance(strategy, str) or strategy not in BOT_NAMES:
            choices = ", ".join(BOT_NAMES)
            raise InvalidGameOptionsError(
                f"unknown bot {strategy!r}; choose from: {choices}"
            )
        name = item.get("name")
        if name is not None and not isinstance(name, str):
            raise InvalidGameOptionsError("bot names must be strings or null")
        cleaned = name.strip() if isinstance(name, str) else ""
        if len(cleaned) > _MAX_BOT_NAME_LENGTH:
            raise InvalidGameOptionsError(
                f"bot names must be {_MAX_BOT_NAME_LENGTH} characters or fewer"
            )
        specs.append((cleaned or f"Bot {index + 1}", strategy))
    return tuple(specs)


def _validate_seed(seed: int | None) -> int:
    if seed is None:
        return secrets.randbits(63)
    if not isinstance(seed, int) or isinstance(seed, bool):
        raise InvalidGameOptionsError("seed must be an integer or null")
    return seed


def _bot_seed(game_seed: int, seat: int) -> int:
    material = f"uno-web-bot-v1:{game_seed}:{seat}".encode()
    return int.from_bytes(hashlib.sha256(material).digest())


def _seating_seed(game_seed: int) -> int:
    material = f"uno-web-seating-v1:{game_seed}".encode()
    return int.from_bytes(hashlib.sha256(material).digest())


def _clone_rng(rng: random.Random) -> random.Random:
    clone = random.Random()
    clone.setstate(rng.getstate())
    return clone


def _action_for_id(actions: Sequence[Action], action_id: str) -> Action | None:
    for index, action in enumerate(actions):
        if action_id == f"a{index}":
            return action
    return None

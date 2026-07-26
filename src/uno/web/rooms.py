"""Thread-safe in-memory rooms for online friend multiplayer.

A room is a lobby of named friends (plus optional bot seats) that plays
rounds of the same engine game the local table uses.  Python remains
authoritative: every view is serialized from ``observe(state, seat)`` for
the requesting seat only, or for an explicitly selected spectator
perspective.  The deal seed is always generated server-side with
:mod:`secrets` and never leaves the process — a known seed would let a
remote player reconstruct every hidden hand.
"""

from __future__ import annotations

import random
import secrets
import string
import threading
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field

from uno.bots import BOT_NAMES, Bot
from uno.engine import (
    DEFAULT_RULES,
    Action,
    Event,
    GameState,
    Rules,
    card_points,
    is_terminal,
    legal_actions,
    new_game,
    observe,
    step,
)

from .serialization import serialize_card, serialize_room_game, serialize_rules
from .session import (
    AutoplayLimitError,
    BotDecisionError,
    InvalidActionError,
    RevisionConflictError,
    _action_for_id,
    _bot_seed,
    _clone_rng,
    _resolve_pending_winner,
    _seat_policy,
    _seating_seed,
)

ROOM_CODE_LENGTH = 6
# The full alphabet is deliberate: codes that happen to spell words are a
# feature, and the join rate limiting (not code length) defeats guessing.
ROOM_CODE_ALPHABET = string.ascii_uppercase
MATCH_MODES = ("casual", "koth", "points")
CROWN_RULES = ("rotation", "winner")
MAX_ROOMS = 20
MAX_SEATS = 10
MIN_SEATS_TO_START = 2
MAX_NAME_LENGTH = 24
ROOM_IDLE_SECONDS = 2 * 60 * 60
HOST_GRACE_SECONDS = 60 * 60
KICKED_SEAT_STRATEGY = "greedy"

# Each member gets a stable emoji avatar at join so duplicate display names
# (people "getting funny" with the same name) can always be told apart. The
# avatar is the identity; the name is free-form and need not be unique. Only
# common, widely-rendered emoji are used so phones show them all. New members
# prefer an unused emoji, so a room stays visually distinct until this pool is
# exhausted.
AVATAR_POOL = (
    "🦊",
    "🐼",
    "🦉",
    "🐸",
    "🐵",
    "🐶",
    "🐱",
    "🦁",
    "🐯",
    "🐨",
    "🐮",
    "🐷",
    "🐰",
    "🐻",
    "🐭",
    "🐹",
    "🦄",
    "🐢",
    "🐬",
    "🐳",
    "🦋",
    "🐝",
    "🐙",
    "🦀",
    "🐧",
    "🦜",
    "🦔",
    "🦩",
    "🦒",
    "🦓",
    "🐊",
    "🦈",
    "🐥",
    "🦆",
    "🦇",
    "🐺",
    "🦝",
    "🐗",
    "🐴",
    "🦌",
)

# Messages for every human seat of one room after a mutation, keyed by the
# seat's player token (stable across seat-index shifts, and each connection
# only ever receives its own token's view), or ``None`` when the room no
# longer exists.
RoomNotifier = Callable[
    [str, dict[str, dict[str, object]] | None, str | None], None
]


class RoomError(Exception):
    """Base class for errors raised at the room service boundary."""


class RoomNotFoundError(RoomError):
    """Raised when a join code does not identify a live room."""


class RoomAuthError(RoomError):
    """Raised for missing/unknown tokens and non-host privileged calls."""


class RoomStateError(RoomError):
    """Raised when a request conflicts with the room's current phase."""


class InvalidRoomOptionsError(RoomError):
    """Raised when a room cannot be created or configured as requested."""


@dataclass(slots=True)
class _RoomSeat:
    """One table position; humans carry a token, bots carry a strategy."""

    player_id: int
    name: str
    avatar: str
    token: str | None = None
    bot: str | None = None
    connected: bool = False
    # A departed seat stays visible (and seat indices stay aligned with the
    # dealt round) until the next deal removes it.
    departed: bool = False

    @property
    def is_human(self) -> bool:
        return self.bot is None


@dataclass(slots=True)
class _RoomSpectator:
    """A named room member who receives public views but has no seat."""

    player_id: int
    name: str
    avatar: str
    token: str
    connected: bool = False
    perspective_player_id: int | None = None


@dataclass(slots=True)
class _Room:
    code: str
    rules: Rules
    created_at: float
    last_activity: float
    lock: threading.RLock = field(default_factory=threading.RLock)
    phase: str = "lobby"
    seats: list[_RoomSeat] = field(default_factory=list)
    spectators: list[_RoomSpectator] = field(default_factory=list)
    match_mode: str = "casual"
    crown_rule: str = "rotation"
    # Preserve the current online behavior by default: each deal rotates the
    # lobby order so a different seat starts, while keeping the relative
    # order chosen by the host.
    shuffle_seats: bool = True
    revision: int = 0
    next_player_id: int = 0
    # The host is tracked by a stable player id, not by which seat they hold,
    # so the host may switch to spectating and keep every host power (the
    # crown of authority never migrates to anyone else).
    host_id: int = 0
    host_absent_since: float | None = None
    closed: bool = False
    round_index: int = 0
    # Engine state, present from the first deal onward.  Seat list indices
    # equal engine seats between a deal and the next deal.
    round_seat_count: int = 0
    state: GameState | None = None
    bots: list[Bot | None] = field(default_factory=list)
    bot_rngs: list[random.Random | None] = field(default_factory=list)
    events: list[Event] = field(default_factory=list)
    # King of the Hill match state, keyed by stable player ids so it
    # survives the seat rotation applied at every deal.
    rotation: list[int] = field(default_factory=list)
    king_id: int | None = None
    scores: dict[int, int] = field(default_factory=dict)
    last_round: dict[str, object] | None = None
    point_limit: int = 500
    match_winner_id: int | None = None


class RoomService:
    """Own online rooms while exposing only per-seat observations."""

    def __init__(
        self,
        *,
        max_bot_actions: int = 10_000,
        max_rooms: int = MAX_ROOMS,
        clock: Callable[[], float] = time.monotonic,
        seed_source: Callable[[], int] | None = None,
        notify: RoomNotifier | None = None,
    ) -> None:
        self._max_bot_actions = max_bot_actions
        self._max_rooms = max_rooms
        self._clock = clock
        self._seed_source = seed_source or (lambda: secrets.randbits(63))
        self.notify = notify
        self._rooms: dict[str, _Room] = {}
        self._registry_lock = threading.Lock()

    # -- room lifecycle ------------------------------------------------

    def create_room(self, host_name: object) -> dict[str, object]:
        """Create a room with the caller seated as host; returns the view
        with the host's secret ``player_token`` merged in."""

        name = _validate_display_name(host_name)
        now = self._clock()
        token = secrets.token_urlsafe(24)
        with self._registry_lock:
            self._sweep_registry_locked(now)
            if len(self._rooms) >= self._max_rooms:
                raise RoomStateError(
                    "the server is hosting its maximum number of rooms"
                )
            code = self._new_code_locked()
            room = _Room(
                code=code,
                rules=DEFAULT_RULES,
                created_at=now,
                last_activity=now,
                host_absent_since=now,
            )
            room.host_id = room.next_player_id
            room.seats.append(
                _RoomSeat(
                    player_id=room.next_player_id,
                    name=name,
                    avatar=_pick_avatar(_used_avatars(room)),
                    token=token,
                )
            )
            room.next_player_id += 1
            self._rooms[code] = room
        with room.lock:
            view = self._view(room, room.seats[0])
            view["player_token"] = token
            return view

    def join_room(
        self, code: object, name: object, spectator: bool = False
    ) -> dict[str, object]:
        """Add a new human as a player or read-only spectator.

        A join request made while a round is already playing becomes a
        spectator automatically.  The seat can be claimed when the round
        reaches its between-round state.
        """

        cleaned = _validate_display_name(name)
        room = self._resolve(code)
        with room.lock:
            self._check_open(room)
            if room.phase == "playing":
                spectator = True
            if not spectator and _active_seat_count(room) >= MAX_SEATS:
                raise RoomStateError("the room is full")
            token = secrets.token_urlsafe(24)
            avatar = _pick_avatar(_used_avatars(room))
            player_id = room.next_player_id
            room.next_player_id += 1
            if spectator:
                member: _RoomSeat | _RoomSpectator = _RoomSpectator(
                    player_id=player_id,
                    name=cleaned,
                    avatar=avatar,
                    token=token,
                )
                room.spectators.append(member)
            else:
                member = _RoomSeat(
                    player_id=player_id,
                    name=cleaned,
                    avatar=avatar,
                    token=token,
                )
                room.seats.append(member)
                if room.match_mode == "koth" and room.rotation:
                    # Joining an in-progress match appends to the crown order.
                    room.rotation.append(member.player_id)
                    room.scores[member.player_id] = 0
                elif room.match_mode == "points" and room.scores:
                    room.scores[member.player_id] = 0
            self._commit(room)
            view = self._view(room, member)
            view["player_token"] = token
            return view

    def get_view(self, code: object, token: object) -> dict[str, object]:
        """Return the caller's fresh view; ``recent_events`` is always
        empty on reads so refresh/resume can never replay animations."""

        room = self._resolve(code)
        with room.lock:
            self._check_open(room)
            member = self._member_for_token(room, token)
            self._touch(room)
            return self._view(room, member)

    def close_room(self, code: object, token: object) -> None:
        """Host power: end the room for everyone."""

        room = self._resolve(code)
        with room.lock:
            self._check_open(room)
            self._require_host(room, token, "only the host may close the room")
        self._delete_room(room, "closed")

    def leave_room(self, code: object, token: object) -> None:
        """Give up the caller's own place.  The host leaving closes the room
        (whether they were playing or spectating): host powers are never
        migrated."""

        room = self._resolve(code)
        with room.lock:
            self._check_open(room)
            member = self._member_for_token(room, token)
            if member.player_id != room.host_id:
                if isinstance(member, _RoomSpectator):
                    room.spectators.remove(member)
                else:
                    self._remove_seat(room, member)
                self._commit(room)
                return
        self._delete_room(room, "closed")

    def kick_player(
        self,
        code: object,
        token: object,
        target_seat: int,
        revision: int | None = None,
    ) -> dict[str, object]:
        """Host power: free a seat (lobby/finished) or hand it to a bot
        (playing) so the round can continue."""

        room = self._resolve(code)
        with room.lock:
            self._check_open(room)
            member = self._require_host(
                room, token, "only the host may kick a player"
            )
            if revision is not None and revision != room.revision:
                raise RevisionConflictError(revision, room.revision)
            if (
                not isinstance(target_seat, int)
                or isinstance(target_seat, bool)
                or not 0 <= target_seat < len(room.seats)
            ):
                raise InvalidRoomOptionsError("unknown seat")
            target = room.seats[target_seat]
            if target.player_id == room.host_id:
                raise RoomStateError(
                    "the host cannot kick themselves; close the room instead"
                )
            if target.departed:
                raise RoomStateError("that player already left")
            if room.phase == "playing" and not target.is_human:
                raise RoomStateError("bots cannot be kicked during a round")
            self._remove_seat(room, target)
            self._commit(room)
            return self._view(room, member)

    def mark_connected(
        self, code: object, token: object, connected: bool
    ) -> dict[str, object]:
        """Record WS presence for any room member and broadcast it."""

        room = self._resolve(code)
        with room.lock:
            self._check_open(room)
            member = self._member_for_token(room, token)
            member.connected = bool(connected)
            if member.player_id == room.host_id:
                room.host_absent_since = (
                    None if member.connected else self._clock()
                )
            self._commit(room, bump_revision=False)
            return self._view(room, member)

    def set_role(
        self, code: object, token: object, role: object
    ) -> dict[str, object]:
        """Switch a human between a playable seat and spectator membership.

        The host may spectate too — they keep every host power without a
        seat.  Role changes are deliberately unavailable during a round: a
        player leaving a live round would otherwise need a bot substitution
        and a spectator could not safely acquire that seat's hidden hand.
        """

        if not isinstance(role, str) or role not in {"player", "spectator"}:
            raise InvalidRoomOptionsError(
                "role must be 'player' or 'spectator'"
            )
        room = self._resolve(code)
        with room.lock:
            self._check_open(room)
            member = self._member_for_token(room, token)
            if room.phase == "playing":
                raise RoomStateError(
                    "switch roles from the lobby or between rounds"
                )
            if role == "spectator":
                if isinstance(member, _RoomSpectator):
                    return self._view(room, member)
                was_connected = member.connected
                self._remove_from_match(room, member.player_id)
                if room.phase == "lobby":
                    room.seats.remove(member)
                else:
                    # Keep a finished round's seat index stable until the
                    # next deal, but revoke the seat's membership token.
                    member.token = None
                    member.connected = False
                    member.departed = True
                spectator = _RoomSpectator(
                    player_id=member.player_id,
                    name=member.name,
                    avatar=member.avatar,
                    token=token,
                    connected=was_connected,
                )
                room.spectators.append(spectator)
                self._commit(room)
                return self._view(room, spectator)

            if isinstance(member, _RoomSeat):
                return self._view(room, member)
            if _active_seat_count(room) >= MAX_SEATS:
                raise RoomStateError("the room is full")
            room.spectators.remove(member)
            seat = _RoomSeat(
                player_id=member.player_id,
                name=member.name,
                avatar=member.avatar,
                token=member.token,
            )
            room.seats.append(seat)
            if room.match_mode == "koth" and room.rotation:
                room.rotation.append(seat.player_id)
                room.scores[seat.player_id] = 0
            elif room.match_mode == "points" and room.scores:
                room.scores[seat.player_id] = 0
            self._commit(room)
            return self._view(room, seat)

    def rename_member(
        self, code: object, token: object, name: object
    ) -> dict[str, object]:
        """Let any member change their own display name at any time.

        A name is purely cosmetic: the engine keys on the seat index and the
        match on the stable ``player_id``/avatar, so a rename touches neither
        and is safe in any phase — lobby, mid-round, or finished. Duplicate
        names are allowed (the avatar is the identifier), so nothing is
        rejected for a collision. Like presence, this broadcasts WITHOUT
        bumping the revision, so it can never invalidate an in-flight action.
        """

        cleaned = _validate_display_name(name)
        room = self._resolve(code)
        with room.lock:
            self._check_open(room)
            member = self._member_for_token(room, token)
            member.name = cleaned
            self._commit(room, bump_revision=False)
            return self._view(room, member)

    def set_spectator_perspective(
        self, code: object, token: object, seat: int | None
    ) -> dict[str, object]:
        """Choose which table seat a spectator may inspect privately."""

        room = self._resolve(code)
        with room.lock:
            self._check_open(room)
            member = self._member_for_token(room, token)
            if not isinstance(member, _RoomSpectator):
                raise RoomAuthError(
                    "only spectators may choose a viewing perspective"
                )
            if seat is None:
                member.perspective_player_id = None
            else:
                if (
                    not isinstance(seat, int)
                    or isinstance(seat, bool)
                    or not 0 <= seat < len(room.seats)
                ):
                    raise InvalidRoomOptionsError("unknown perspective seat")
                target = room.seats[seat]
                if target.departed:
                    raise RoomStateError(
                        "that player is no longer at the table"
                    )
                member.perspective_player_id = target.player_id
            self._touch(room)
            return self._view(room, member)

    # -- lobby configuration and match flow ------------------------------

    def configure_room(
        self,
        code: object,
        token: object,
        revision: int,
        *,
        seats: Sequence[object] | None = None,
        rules: Rules | None = None,
        match_mode: str | None = None,
        crown_rule: str | None = None,
        shuffle_seats: bool | None = None,
        point_limit: int | None = None,
    ) -> dict[str, object]:
        """Host power, lobby only: arrange seats/bots, set rules and the
        match mode.  ``seats`` is the full desired layout: mappings of
        either ``{"kind": "human", "seat": index}`` (each current human
        exactly once) or ``{"kind": "bot", "bot": strategy, "name": ...,
        "avatar": ...}``.  A bot's avatar is its stable room identity, so
        clients should echo it when editing or reordering an existing bot.
        """

        room = self._resolve(code)
        with room.lock:
            self._check_open(room)
            member = self._require_host(
                room, token, "only the host may change the setup"
            )
            if room.phase != "lobby":
                raise RoomStateError("the setup can only change in the lobby")
            if not isinstance(revision, int) or isinstance(revision, bool):
                raise InvalidRoomOptionsError("revision must be an integer")
            if revision != room.revision:
                raise RevisionConflictError(revision, room.revision)
            if rules is not None and not isinstance(rules, Rules):
                raise InvalidRoomOptionsError("rules must be a Rules instance")
            if match_mode is not None and match_mode not in MATCH_MODES:
                choices = ", ".join(MATCH_MODES)
                raise InvalidRoomOptionsError(
                    f"unknown match mode; choose from: {choices}"
                )
            if crown_rule is not None and crown_rule not in CROWN_RULES:
                choices = ", ".join(CROWN_RULES)
                raise InvalidRoomOptionsError(
                    f"unknown crown rule; choose from: {choices}"
                )
            if shuffle_seats is not None and not isinstance(
                shuffle_seats, bool
            ):
                raise InvalidRoomOptionsError("shuffle_seats must be a boolean")
            if point_limit is not None:
                point_limit = _validate_point_limit(point_limit)
            new_seats = (
                _layout_seats(room, seats) if seats is not None else None
            )

            match_state_changed = (
                match_mode is not None and match_mode != room.match_mode
            ) or (crown_rule is not None and crown_rule != room.crown_rule)

            if new_seats is not None:
                room.seats = new_seats
            if rules is not None:
                room.rules = rules
            if match_mode is not None:
                room.match_mode = match_mode
            if crown_rule is not None:
                room.crown_rule = crown_rule
            if shuffle_seats is not None:
                room.shuffle_seats = shuffle_seats
            if point_limit is not None:
                room.point_limit = point_limit
            if match_state_changed:
                room.rotation = []
                room.king_id = None
                room.scores = {}
                room.last_round = None
                room.match_winner_id = None
            self._commit(room)
            return self._view(room, member)

    def start_round(self, code: object, token: object) -> dict[str, object]:
        """Host power: deal the first round from the lobby."""

        room = self._resolve(code)
        with room.lock:
            self._check_open(room)
            member = self._require_host(
                room, token, "only the host may start the round"
            )
            if room.phase != "lobby":
                raise RoomStateError("the round has already started")
            recent = self._deal(room)
            self._commit(room, recent_events=recent)
            return self._view(room, member, recent_events=recent)

    def rematch(self, code: object, token: object) -> dict[str, object]:
        """Host power: deal the next round of the same room."""

        room = self._resolve(code)
        with room.lock:
            self._check_open(room)
            member = self._require_host(
                room, token, "only the host may start a rematch"
            )
            if room.phase != "finished":
                raise RoomStateError(
                    "a rematch is only possible after a finished round"
                )
            if room.match_mode == "points" and room.match_winner_id is not None:
                room.scores = {}
                room.match_winner_id = None
            recent = self._deal(room)
            self._commit(room, recent_events=recent)
            return self._view(room, member, recent_events=recent)

    def submit_action(
        self,
        code: object,
        token: object,
        revision: int,
        action_id: str,
    ) -> dict[str, object]:
        """Apply the caller's action plus following bot turns atomically."""

        room = self._resolve(code)
        with room.lock:
            self._check_open(room)
            seat = self._seat_for_token(room, token)
            if room.phase != "playing" or room.state is None:
                raise RoomStateError("no round is in progress")
            if (
                not isinstance(revision, int)
                or isinstance(revision, bool)
                or revision < 0
            ):
                raise InvalidActionError(
                    "revision must be a non-negative integer"
                )
            if revision != room.revision:
                raise RevisionConflictError(revision, room.revision)
            if not isinstance(action_id, str):
                raise InvalidActionError("action_id must be a string")
            engine_seat = room.seats.index(seat)
            if room.state.current_player != engine_seat:
                raise RoomAuthError("it is not your turn")

            action = _action_for_id(legal_actions(room.state), action_id)
            if action is None:
                raise InvalidActionError(
                    f"action id {action_id!r} is not available"
                )

            rngs = [
                _clone_rng(rng) if rng is not None else None
                for rng in room.bot_rngs
            ]
            state, human_events = step(room.state, action)
            state, bot_events = _autoplay_until_human(
                state,
                room.bots,
                rngs,
                self._human_engine_seats(room),
                self._max_bot_actions,
            )

            transition = (*human_events, *bot_events)
            room.state = state
            room.bot_rngs = rngs
            room.events.extend(transition)
            self._finish_if_terminal(room)
            self._commit(room, recent_events=transition)
            return self._view(room, seat, recent_events=transition)

    # -- internals -------------------------------------------------------

    def _deal(self, room: _Room) -> tuple[Event, ...]:
        original_seats = room.seats
        original_rotation = room.rotation
        original_king_id = room.king_id
        original_scores = room.scores
        room.seats = [entry for entry in room.seats if not entry.departed]
        if len(room.seats) < MIN_SEATS_TO_START:
            raise RoomStateError(
                f"at least {MIN_SEATS_TO_START} players are needed to play"
            )
        if room.match_mode == "koth" and not room.rotation:
            # Randomized once at match start, independent of the deal seed.
            order = [entry.player_id for entry in room.seats]
            random.Random(self._seed_source()).shuffle(order)
            room.rotation = order
            room.king_id = order[0] if room.crown_rule == "rotation" else None
            room.scores = dict.fromkeys(order, 0)
        elif room.match_mode == "points" and not room.scores:
            room.scores = dict.fromkeys(
                (entry.player_id for entry in room.seats), 0
            )

        # Server-generated only; a user-supplied seed would let a remote
        # player reconstruct every hidden hand.  Never stored, never sent.
        seed = self._seed_source()
        count = len(room.seats)
        starter_index = (
            random.Random(_seating_seed(seed)).randrange(count)
            if room.shuffle_seats
            else 0
        )
        room.seats = [
            room.seats[(engine_seat + starter_index) % count]
            for engine_seat in range(count)
        ]
        king_seat = _king_engine_seat(room)
        bots: list[Bot | None] = []
        rngs: list[random.Random | None] = []
        for engine_seat, entry in enumerate(room.seats):
            if entry.bot is None:
                bots.append(None)
                rngs.append(None)
            else:
                bots.append(_seat_policy(entry.bot, engine_seat, king_seat))
                rngs.append(random.Random(_bot_seed(seed, engine_seat)))

        try:
            state = new_game(room.rules, count, seed)
        except ValueError as error:
            room.seats = original_seats
            room.rotation = original_rotation
            room.king_id = original_king_id
            room.scores = original_scores
            raise InvalidRoomOptionsError(str(error)) from error
        state, opening = _autoplay_until_human(
            state,
            bots,
            rngs,
            {
                engine_seat
                for engine_seat, entry in enumerate(room.seats)
                if entry.is_human
            },
            self._max_bot_actions,
        )
        room.state = state
        room.bots = bots
        room.bot_rngs = rngs
        room.events = list(opening)
        room.round_seat_count = count
        room.round_index += 1
        room.phase = "playing"
        room.last_round = None
        self._finish_if_terminal(room)
        return opening

    def _finish_if_terminal(self, room: _Room) -> None:
        if (
            room.state is None
            or room.state.winner is None
            or room.phase == "finished"
        ):
            return
        room.phase = "finished"
        winner_seat = room.state.winner
        if room.match_mode == "points":
            winner_id = room.seats[winner_seat].player_id
            gained = sum(
                card_points(card)
                for seat, hand in enumerate(room.state.hands)
                if seat != winner_seat
                for card in hand
            )
            score_after = room.scores.get(winner_id, 0) + gained
            room.scores[winner_id] = score_after
            match_over = (
                room.point_limit > 0 and score_after >= room.point_limit
            )
            if match_over:
                room.match_winner_id = winner_id
            room.last_round = {
                "winner_seat": winner_seat,
                "points": gained,
                "match_over": match_over,
                "hands": [
                    {
                        "seat": seat,
                        "cards": [serialize_card(card) for card in hand],
                        "points": sum(card_points(card) for card in hand),
                    }
                    for seat, hand in enumerate(room.state.hands)
                ],
            }
            return
        if room.match_mode != "koth" or not room.rotation:
            return
        king_id = room.king_id
        id_to_seat = {
            entry.player_id: index for index, entry in enumerate(room.seats)
        }
        winner_id = room.seats[winner_seat].player_id
        # A point is only ever scored by winning the round as the king;
        # taking the crown from someone else is its own reward.
        defended = king_id is not None and winner_id == king_id
        if defended:
            room.scores[king_id] = room.scores.get(king_id, 0) + 1

        if room.crown_rule == "winner":
            room.king_id = winner_id
        elif not defended and king_id in room.rotation:
            index = room.rotation.index(king_id)
            room.king_id = room.rotation[(index + 1) % len(room.rotation)]
        room.last_round = {
            "king_seat": id_to_seat.get(king_id),
            "winner_seat": winner_seat,
            "defended": defended,
        }

    def _remove_seat(self, room: _Room, target: _RoomSeat) -> None:
        """Free a seat.  During a round the seat converts to a bot in
        place (seat indices must stay aligned with engine seats); the
        substitute is a stand-in, not a match participant, and disappears
        at the next deal."""

        self._remove_from_match(room, target.player_id)
        if room.phase != "playing":
            if room.phase == "lobby":
                room.seats.remove(target)
            else:
                target.token = None
                target.connected = False
                target.departed = True
            return

        engine_seat = room.seats.index(target)
        target.token = None
        target.connected = False
        target.departed = True
        target.bot = KICKED_SEAT_STRATEGY
        target.player_id = room.next_player_id
        room.next_player_id += 1
        room.bot_rngs[engine_seat] = random.Random(
            _bot_seed(self._seed_source(), engine_seat)
        )
        # Seat the stand-in, and re-aim the table's team play: if the seat
        # that just left wore the crown, it has already moved on.
        _retarget_bots(room)
        if room.state is None or is_terminal(room.state):
            return
        if room.state.current_player == engine_seat:
            # The departed player was mid-turn; their new bot (and any
            # following bots) must act now or the round would stall.
            state, events = _autoplay_until_human(
                room.state,
                room.bots,
                room.bot_rngs,
                self._human_engine_seats(room),
                self._max_bot_actions,
            )
            room.state = state
            room.events.extend(events)
            self._finish_if_terminal(room)

    def _remove_from_match(self, room: _Room, player_id: int) -> None:
        for spectator in room.spectators:
            if spectator.perspective_player_id == player_id:
                spectator.perspective_player_id = None
        if room.match_mode == "points":
            room.scores.pop(player_id, None)
            return
        if room.match_mode != "koth" or player_id not in room.rotation:
            return
        index = room.rotation.index(player_id)
        room.rotation.remove(player_id)
        room.scores.pop(player_id, None)
        if room.king_id == player_id:
            room.king_id = (
                None
                if room.crown_rule == "winner"
                else (
                    room.rotation[index % len(room.rotation)]
                    if room.rotation
                    else None
                )
            )

    def _human_engine_seats(self, room: _Room) -> set[int]:
        return {
            engine_seat
            for engine_seat, entry in enumerate(
                room.seats[: room.round_seat_count]
            )
            if entry.is_human
        }

    def _commit(
        self,
        room: _Room,
        *,
        bump_revision: bool = True,
        recent_events: tuple[Event, ...] = (),
    ) -> None:
        """Advance bookkeeping after an accepted mutation and broadcast
        every human seat's fresh view (with the transition's events)."""

        if bump_revision:
            room.revision += 1
        self._touch(room)
        if self.notify is None:
            return
        messages = {
            entry.token: self._view(
                room,
                entry,
                recent_events=recent_events,
                include_events=False,
            )
            for entry in room.seats
            if entry.is_human and entry.token is not None
        }
        messages.update(
            {
                entry.token: self._view(
                    room,
                    entry,
                    recent_events=recent_events,
                    include_events=False,
                )
                for entry in room.spectators
            }
        )
        self.notify(room.code, messages, None)

    def _view(
        self,
        room: _Room,
        member: _RoomSeat | _RoomSpectator,
        recent_events: tuple[Event, ...] = (),
        include_events: bool = True,
    ) -> dict[str, object]:
        caller_index = (
            room.seats.index(member) if isinstance(member, _RoomSeat) else None
        )
        state = room.state
        perspective_index = None
        if isinstance(member, _RoomSpectator):
            perspective_index = next(
                (
                    index
                    for index, entry in enumerate(room.seats)
                    if entry.player_id == member.perspective_player_id
                    and not entry.departed
                    and (state is None or index < room.round_seat_count)
                ),
                None,
            )
        observation = None
        include_private = False
        actions: tuple[Action, ...] = ()
        if state is not None:
            participant = (
                caller_index is not None
                and caller_index < room.round_seat_count
            )
            # Non-participants (joined between rounds) see the finished
            # table through the public projection of seat zero's
            # observation; their own hand fields stay empty.
            observation_seat = (
                caller_index
                if participant
                else perspective_index
                if perspective_index is not None
                else 0
            )
            observation = observe(state, observation_seat)
            include_private = participant or perspective_index is not None
            if (
                participant
                and room.phase == "playing"
                and state.current_player == caller_index
            ):
                actions = legal_actions(state)

        counts = observation.hand_counts if observation is not None else ()
        players = []
        for index, entry in enumerate(room.seats):
            in_round = state is not None and index < room.round_seat_count
            players.append(
                {
                    "seat": index,
                    "name": entry.name,
                    "avatar": entry.avatar,
                    "kind": "human" if entry.is_human else "bot",
                    "bot_name": entry.bot,
                    "connected": entry.connected if entry.is_human else True,
                    "is_host": entry.player_id == room.host_id,
                    "departed": entry.departed,
                    "card_count": counts[index] if in_round else None,
                    "is_current": bool(
                        in_round
                        and room.phase == "playing"
                        and state.winner is None
                        and observation is not None
                        and observation.current_player == index
                    ),
                    "is_winner": bool(
                        state is not None and state.winner == index
                    ),
                    "is_king": (
                        room.match_mode == "koth"
                        and room.king_id == entry.player_id
                    ),
                    "score": (
                        room.scores.get(entry.player_id)
                        if room.match_mode == "koth" and room.rotation
                        else room.scores.get(entry.player_id)
                        if room.match_mode == "points"
                        else None
                    ),
                }
            )

        match: dict[str, object] = {"mode": room.match_mode}
        if room.match_mode == "koth":
            match["crown_rule"] = room.crown_rule
            id_to_seat = {
                entry.player_id: index for index, entry in enumerate(room.seats)
            }
            match["king_seat"] = id_to_seat.get(room.king_id)
            match["rotation"] = [
                id_to_seat[player_id]
                for player_id in room.rotation
                if player_id in id_to_seat
            ]
            match["last_round"] = room.last_round
        elif room.match_mode == "points":
            id_to_seat = {
                entry.player_id: index for index, entry in enumerate(room.seats)
            }
            match["point_limit"] = room.point_limit or None
            match["match_winner_seat"] = id_to_seat.get(room.match_winner_id)
            match["last_round"] = room.last_round

        host_seat = next(
            (
                index
                for index, entry in enumerate(room.seats)
                if entry.player_id == room.host_id
            ),
            None,
        )
        host = self._host_member(room)
        view: dict[str, object] = {
            "code": room.code,
            "phase": room.phase,
            "revision": room.revision,
            "round": room.round_index,
            "your_seat": caller_index,
            "your_role": "player"
            if isinstance(member, _RoomSeat)
            else "spectator",
            "your_name": member.name,
            "your_avatar": member.avatar,
            "you_are_host": member.player_id == room.host_id,
            "perspective_seat": (
                perspective_index
                if isinstance(member, _RoomSpectator)
                else None
            ),
            # None while the host is spectating; `you_are_host` is the robust
            # "am I the host" signal for the client in every case.
            "host_seat": host_seat,
            "host_status": {
                "connected": host is not None and host.connected,
                "seconds_until_close": (
                    None
                    if room.host_absent_since is None
                    else max(
                        0,
                        int(
                            HOST_GRACE_SECONDS
                            - (self._clock() - room.host_absent_since)
                        ),
                    )
                ),
            },
            "shuffle_seats": room.shuffle_seats,
            "match": match,
            "players": players,
            "spectators": [
                {
                    "name": entry.name,
                    "avatar": entry.avatar,
                    "connected": entry.connected,
                    "is_host": entry.player_id == room.host_id,
                    # Names can collide, so the caller finds their own row by
                    # this flag, never by matching the display name.
                    "is_you": entry is member,
                }
                for entry in room.spectators
            ],
            "rules": serialize_rules(room.rules),
        }
        view.update(
            serialize_room_game(
                observation=observation,
                include_private=include_private,
                actions=actions,
                events=room.events if include_events else None,
                recent_events=recent_events,
                winner=state.winner if state is not None else None,
                turn_count=state.turn_count if state is not None else 0,
            )
        )
        return view

    def _member_for_token(
        self, room: _Room, token: object
    ) -> _RoomSeat | _RoomSpectator:
        if not isinstance(token, str) or not token:
            raise RoomAuthError("a player token is required")
        found = None
        for entry in (*room.seats, *room.spectators):
            if entry.token is not None and secrets.compare_digest(
                entry.token, token
            ):
                found = entry
        if found is None:
            raise RoomAuthError("unknown player token")
        if found.player_id == room.host_id:
            self._refresh_host_presence(room, found)
        return found

    def _seat_for_token(self, room: _Room, token: object) -> _RoomSeat:
        member = self._member_for_token(room, token)
        if isinstance(member, _RoomSpectator):
            raise RoomAuthError("spectators do not have a playable seat")
        return member

    def _require_host(
        self, room: _Room, token: object, message: str
    ) -> _RoomSeat | _RoomSpectator:
        """Authenticate a host-only call. The host keeps every power even
        while spectating, so this accepts a seat OR a spectator so long as
        the token belongs to the room's host."""

        member = self._member_for_token(room, token)
        if member.player_id != room.host_id:
            raise RoomAuthError(message)
        return member

    def _host_member(self, room: _Room) -> _RoomSeat | _RoomSpectator | None:
        """The room's host, whether they currently hold a seat or spectate."""

        for entry in (*room.seats, *room.spectators):
            if entry.player_id == room.host_id:
                return entry
        return None

    def _resolve(self, code: object) -> _Room:
        if not isinstance(code, str):
            raise RoomNotFoundError("unknown room code")
        normalized = code.strip().upper()
        now = self._clock()
        with self._registry_lock:
            self._sweep_registry_locked(now)
            room = self._rooms.get(normalized)
        if room is None:
            raise RoomNotFoundError("unknown room code")
        return room

    def _check_open(self, room: _Room) -> None:
        if room.closed:
            raise RoomNotFoundError("unknown room code")

    def _touch(self, room: _Room) -> None:
        room.last_activity = self._clock()

    def _refresh_host_presence(
        self, room: _Room, host: _RoomSeat | _RoomSpectator
    ) -> None:
        room.host_absent_since = None if host.connected else self._clock()

    def sweep_expired(self) -> int:
        """Expire idle or host-absent rooms; returns how many were removed."""

        now = self._clock()
        with self._registry_lock:
            expired = self._collect_expired_locked(now)
        for room, reason in expired:
            self._finalize_close(room, reason)
        return len(expired)

    def _sweep_registry_locked(self, now: float) -> None:
        for room, reason in self._collect_expired_locked(now):
            self._finalize_close(room, reason)

    def _collect_expired_locked(self, now: float) -> list[tuple[_Room, str]]:
        expired: list[tuple[_Room, str]] = []
        for code, room in list(self._rooms.items()):
            idle = now - room.last_activity > ROOM_IDLE_SECONDS
            host_timeout = (
                room.host_absent_since is not None
                and now - room.host_absent_since > HOST_GRACE_SECONDS
            )
            if idle or host_timeout:
                expired.append((room, "expired" if idle else "host_timeout"))
                del self._rooms[code]
        return expired

    def _delete_room(self, room: _Room, reason: str) -> None:
        with self._registry_lock:
            self._rooms.pop(room.code, None)
        self._finalize_close(room, reason)

    def _finalize_close(self, room: _Room, reason: str) -> None:
        with room.lock:
            if room.closed:
                return
            room.closed = True
        if self.notify is not None:
            self.notify(room.code, None, reason)

    def _new_code_locked(self) -> str:
        while True:
            code = "".join(
                secrets.choice(ROOM_CODE_ALPHABET)
                for _ in range(ROOM_CODE_LENGTH)
            )
            if code not in self._rooms:
                return code


def _autoplay_until_human(
    state: GameState,
    bots: Sequence[Bot | None],
    rngs: Sequence[random.Random | None],
    human_seats: set[int],
    max_bot_actions: int,
) -> tuple[GameState, tuple[Event, ...]]:
    """Play bot seats until any human can act or the round ends."""

    events: list[Event] = []
    actions_taken = 0
    while not is_terminal(state):
        if state.pending_winner is not None:
            state, draw_events = _resolve_pending_winner(state)
            events.extend(draw_events)
            continue
        if state.current_player in human_seats:
            break
        if actions_taken >= max_bot_actions:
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


def _validate_display_name(name: object) -> str:
    if not isinstance(name, str):
        raise InvalidRoomOptionsError("a display name is required")
    cleaned = name.strip()
    if not cleaned:
        raise InvalidRoomOptionsError("a display name is required")
    if len(cleaned) > MAX_NAME_LENGTH:
        raise InvalidRoomOptionsError(
            f"names must be {MAX_NAME_LENGTH} characters or fewer"
        )
    return cleaned


def _validate_point_limit(point_limit: object) -> int:
    if (
        not isinstance(point_limit, int)
        or isinstance(point_limit, bool)
        or (point_limit != 0 and not 1 <= point_limit <= 1_000_000)
    ):
        raise InvalidRoomOptionsError(
            "point_limit must be 0 (endless) or an integer from 1 through 1000000"
        )
    return point_limit


def _active_seat_count(room: _Room) -> int:
    return sum(not entry.departed for entry in room.seats)


def _king_engine_seat(room: _Room) -> int | None:
    """Locate the crown in this round's seating, if it holds a seat."""

    if room.match_mode != "koth" or room.king_id is None:
        return None
    for engine_seat, entry in enumerate(room.seats):
        if entry.player_id == room.king_id:
            return engine_seat
    return None


def _retarget_bots(room: _Room) -> None:
    """Point every bot seat at the crown the round is now being played for.

    Policies hold no memory between turns, so rebuilding them mid-round is
    safe; the per-seat RNGs that keep a round reproducible are left alone.
    """

    king_seat = _king_engine_seat(room)
    for engine_seat, entry in enumerate(room.seats[: room.round_seat_count]):
        if entry.bot is not None:
            room.bots[engine_seat] = _seat_policy(
                entry.bot, engine_seat, king_seat
            )


def _used_avatars(room: _Room) -> set[str]:
    """Every avatar currently held by a seat or spectator in the room."""

    return {
        entry.avatar
        for entry in (*room.seats, *room.spectators)
        if entry.avatar
    }


def _pick_avatar(used: set[str]) -> str:
    """Choose an avatar, preferring one not already in use in the room."""

    available = [emoji for emoji in AVATAR_POOL if emoji not in used]
    return secrets.choice(available or AVATAR_POOL)


def _layout_seats(room: _Room, layout: Sequence[object]) -> list[_RoomSeat]:
    """Build the lobby's new seat list from the host's declarative layout."""

    if isinstance(layout, (str, bytes)):
        raise InvalidRoomOptionsError("seats must be a sequence of seats")
    try:
        items = tuple(layout)
    except TypeError:
        raise InvalidRoomOptionsError(
            "seats must be a sequence of seats"
        ) from None
    if not 1 <= len(items) <= MAX_SEATS:
        raise InvalidRoomOptionsError(f"choose between 1 and {MAX_SEATS} seats")

    humans = [entry for entry in room.seats if entry.is_human]
    current_bots = [
        entry
        for entry in room.seats
        if not entry.is_human and not entry.departed
    ]
    bots_by_avatar = {
        entry.avatar: entry for entry in current_bots if entry.avatar
    }
    used: set[int] = set()
    # Humans and spectators always reserve their avatars. Existing bot
    # avatars are reserved below when the submitted layout identifies those
    # bots; an omitted avatar falls back to the old bot order for compatibility
    # with direct API callers that do not round-trip the identity field.
    used_avatars = {
        entry.avatar
        for entry in (*room.seats, *room.spectators)
        if entry.avatar
        and not (isinstance(entry, _RoomSeat) and not entry.is_human)
    }
    new_seats: list[_RoomSeat] = []
    bot_number = 0
    next_player_id = room.next_player_id

    # Reserve explicitly identified existing bots before allocating any new
    # avatar. This prevents a newly added bot at the front of a layout from
    # accidentally taking the emoji of an existing bot that appears later.
    for item in items:
        if not isinstance(item, Mapping) or item.get("kind") != "bot":
            continue
        avatar = item.get("avatar")
        if isinstance(avatar, str) and avatar in bots_by_avatar:
            used_avatars.add(avatar)

    unclaimed_bots = list(current_bots)
    claimed_bot_ids: set[int] = set()
    for item in items:
        if not isinstance(item, Mapping):
            raise InvalidRoomOptionsError(
                "each seat must be an object with a 'kind'"
            )
        kind = item.get("kind")
        if kind == "human":
            unknown = set(item) - {"kind", "seat"}
            if unknown:
                raise InvalidRoomOptionsError(
                    f"unknown seat option {sorted(unknown)[0]!r}"
                )
            index = item.get("seat")
            if (
                not isinstance(index, int)
                or isinstance(index, bool)
                or not 0 <= index < len(room.seats)
                or not room.seats[index].is_human
            ):
                raise InvalidRoomOptionsError(
                    "human seats must reference a current human seat"
                )
            if index in used:
                raise InvalidRoomOptionsError(
                    "each human seat may appear only once"
                )
            used.add(index)
            new_seats.append(room.seats[index])
        elif kind == "bot":
            unknown = set(item) - {"kind", "bot", "name", "avatar"}
            if unknown:
                raise InvalidRoomOptionsError(
                    f"unknown seat option {sorted(unknown)[0]!r}"
                )
            strategy = item.get("bot")
            if not isinstance(strategy, str) or strategy not in BOT_NAMES:
                choices = ", ".join(BOT_NAMES)
                raise InvalidRoomOptionsError(
                    f"unknown bot {strategy!r}; choose from: {choices}"
                )
            bot_number += 1
            name = item.get("name")
            if name is not None and not isinstance(name, str):
                raise InvalidRoomOptionsError(
                    "bot names must be strings or null"
                )
            cleaned = name.strip() if isinstance(name, str) else ""
            if len(cleaned) > MAX_NAME_LENGTH:
                raise InvalidRoomOptionsError(
                    f"names must be {MAX_NAME_LENGTH} characters or fewer"
                )

            requested_avatar = item.get("avatar")
            if requested_avatar is not None and (
                not isinstance(requested_avatar, str)
                or not requested_avatar
                or requested_avatar not in AVATAR_POOL
            ):
                raise InvalidRoomOptionsError(
                    "bot avatars must be a known room avatar or null"
                )

            existing = None
            if requested_avatar is not None:
                existing = bots_by_avatar.get(requested_avatar)
                if existing is None:
                    raise InvalidRoomOptionsError(
                        "bot avatar must belong to an existing bot"
                    )
            else:
                # Older/direct callers may omit the identity. Preserve bots
                # in their prior order in that case; browser submissions send
                # avatars and therefore also preserve identities through
                # reordering.
                while unclaimed_bots and (
                    unclaimed_bots[0].player_id in claimed_bot_ids
                ):
                    unclaimed_bots.pop(0)
                if unclaimed_bots:
                    existing = unclaimed_bots.pop(0)

            if existing is not None:
                if existing.player_id in claimed_bot_ids:
                    raise InvalidRoomOptionsError(
                        "each bot avatar may appear only once"
                    )
                claimed_bot_ids.add(existing.player_id)
                bot_avatar = existing.avatar
                bot_player_id = existing.player_id
            else:
                bot_avatar = _pick_avatar(used_avatars)
                bot_player_id = next_player_id
                next_player_id += 1
            used_avatars.add(bot_avatar)
            new_seats.append(
                _RoomSeat(
                    player_id=bot_player_id,
                    name=cleaned or f"Bot {bot_number}",
                    avatar=bot_avatar,
                    bot=strategy,
                )
            )
        else:
            raise InvalidRoomOptionsError(
                "each seat's kind must be 'human' or 'bot'"
            )

    if len(used) != len(humans):
        raise InvalidRoomOptionsError(
            "the layout must keep every seated player exactly once"
        )
    room.next_player_id = next_player_id
    return new_seats

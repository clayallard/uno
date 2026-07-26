"""FastAPI application and local server command for browser Uno."""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import os
import re
import threading
import time
from collections.abc import Awaitable, Callable
from dataclasses import replace
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

import uvicorn
from fastapi import (
    FastAPI,
    Header,
    Query,
    Request,
    Response,
    WebSocket,
    status,
)
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field
from starlette.concurrency import run_in_threadpool

from uno.bots import BOT_NAMES
from uno.engine import (
    DEFAULT_RULES,
    OFFICIAL_RULES,
    DeckRule,
    DrawRule,
    Rules,
    StackingRule,
    Wd4Rule,
)
from uno.engine.cards import DISTINCT_CARDS, card_weight_key

from .rooms import (
    CROWN_RULES,
    MATCH_MODES,
    InvalidRoomOptionsError,
    RoomAuthError,
    RoomNotFoundError,
    RoomService,
    RoomStateError,
)
from .session import (
    AutoplayLimitError,
    BotDecisionError,
    GameNotFoundError,
    GameService,
    GameStateError,
    InvalidActionError,
    InvalidGameOptionsError,
    RevisionConflictError,
)
from .ws import RoomSocketHub, room_websocket_endpoint

STATIC_DIR = Path(__file__).with_name("static")
MAX_HTTP_REQUEST_BYTES = 32 * 1024
ROOM_JOIN_PATH = re.compile(r"^/api/rooms/[^/]+/join$")
PUBLIC_URL_ENV = "UNO_PUBLIC_URL"


def normalize_public_url(value: object) -> str | None:
    """Return ``scheme://host[:port]`` for a public base URL, else ``None``.

    The browser client shows this address as the invite link, so only the
    origin is kept: any path, query, or credentials in the value are dropped.
    """

    if not isinstance(value, str) or not value.strip():
        return None
    parsed = urlsplit(value.strip())
    if parsed.scheme not in {"http", "https"}:
        return None
    try:
        port = parsed.port
    except ValueError:
        return None
    host = parsed.hostname
    if not host:
        return None
    if ":" in host:
        host = f"[{host}]"
    if port is None:
        return f"{parsed.scheme}://{host}"
    return f"{parsed.scheme}://{host}:{port}"


class _RateLimiter:
    """Small process-local token-bucket limiter for tunnel-facing writes."""

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._lock = threading.Lock()
        self._buckets: dict[tuple[str, str], tuple[float, float]] = {}

    def allow(
        self,
        category: str,
        client: str,
        *,
        capacity: float,
        refill_per_second: float,
    ) -> bool:
        now = self._clock()
        key = (category, client)
        with self._lock:
            tokens, updated = self._buckets.get(key, (capacity, now))
            tokens = min(
                capacity, tokens + max(0.0, now - updated) * refill_per_second
            )
            if tokens < 1.0:
                self._buckets[key] = (tokens, now)
                return False
            self._buckets[key] = (tokens - 1.0, now)
            return True


def _client_ip(request: Request) -> str:
    forwarded = request.headers.get("cf-connecting-ip")
    if forwarded:
        return forwarded.strip()[:128] or "unknown"
    return request.client.host if request.client is not None else "unknown"


def _rate_limited_response(detail: str) -> JSONResponse:
    return JSONResponse(
        status_code=status.HTTP_429_TOO_MANY_REQUESTS,
        content={"detail": detail},
        headers={"Retry-After": "5"},
    )


def _add_security_headers(request: Request, response: Response) -> Response:
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Permissions-Policy"] = (
        "camera=(), microphone=(), geolocation=()"
    )
    response.headers["Cross-Origin-Opener-Policy"] = "same-origin"
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; img-src 'self' data:; "
        "style-src 'self'; script-src 'self'; connect-src 'self'; "
        "frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
    )
    if request.url.path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-store"
    return response


_DECK_RULES = {
    "infinite": DeckRule.INFINITE,
    "finite": DeckRule.FINITE,
}
_STACKING_RULES = {
    "off": StackingRule.OFF,
    "same": StackingRule.SAME_TYPE,
    "any": StackingRule.ANY_DRAW,
}
_WD4_RULES = {
    "always": Wd4Rule.ALWAYS_PLAYABLE,
    "strict": Wd4Rule.NO_COLOR_MATCH,
}
_DRAW_RULES = {
    "force-play": DrawRule.DRAW_ONE_FORCE_PLAY,
    "may-play": DrawRule.DRAW_ONE_MAY_PLAY,
    "end-turn": DrawRule.DRAW_ONE_PASS,
    "until-playable": DrawRule.DRAW_TO_MATCH,
}


class BotSpec(BaseModel):
    """One opponent: an optional display name plus a strategy."""

    model_config = ConfigDict(extra="forbid", strict=True)

    name: str | None = Field(default=None, max_length=24)
    bot: str = Field(max_length=32)


class CreateGameRequest(BaseModel):
    """Validated setup submitted by the browser."""

    model_config = ConfigDict(extra="forbid", strict=True)

    bots: list[BotSpec] = Field(
        default_factory=lambda: [BotSpec(bot="greedy")],
        min_length=1,
        max_length=9,
    )
    human_name: str | None = Field(default=None, max_length=24)
    shuffle_seats: bool = False
    seed: int | None = Field(default=None, ge=-(2**63), le=2**63 - 1)
    match_mode: Literal["casual", "koth", "points"] = "casual"
    crown_rule: Literal["rotation", "winner"] = "rotation"
    point_limit: int | None = Field(default=None, ge=0, le=1_000_000)
    preset: Literal["default", "official"] = "default"
    deck: Literal["infinite", "finite"] | None = None
    decks: int | None = Field(default=None, ge=1, le=100)
    stacking: Literal["off", "same", "any"] | None = None
    wd4: Literal["always", "strict"] | None = None
    draw_rule: (
        Literal["force-play", "may-play", "end-turn", "until-playable"] | None
    ) = None
    hand_size: int | None = Field(default=None, ge=1, le=50)
    card_weights: dict[str, float] | None = None


class SubmitActionRequest(BaseModel):
    """One optimistic-concurrency-protected human decision."""

    model_config = ConfigDict(extra="forbid", strict=True)

    revision: int = Field(ge=0)
    action_id: str = Field(pattern=r"^a\d+$", max_length=16)


class CreateRoomRequest(BaseModel):
    """A new online room; deliberately has NO seed field — room seeds are
    always generated server-side so no player can reconstruct hands."""

    model_config = ConfigDict(extra="forbid", strict=True)

    name: str = Field(min_length=1, max_length=24)


class JoinRoomRequest(BaseModel):
    """A friend joining an online room by its code."""

    model_config = ConfigDict(extra="forbid", strict=True)

    name: str = Field(min_length=1, max_length=24)
    spectator: bool = False


class RoomRoleRequest(BaseModel):
    """Switch an authenticated room member between player and spectator."""

    model_config = ConfigDict(extra="forbid", strict=True)

    role: Literal["player", "spectator"]


class RoomRenameRequest(BaseModel):
    """Change the authenticated member's own display name."""

    model_config = ConfigDict(extra="forbid", strict=True)

    name: str = Field(min_length=1, max_length=24)


class SpectatorPerspectiveRequest(BaseModel):
    """Choose a table seat for an authenticated spectator to inspect."""

    model_config = ConfigDict(extra="forbid", strict=True)

    seat: int | None = Field(default=None, ge=0, le=9)


class RoomSeatSpec(BaseModel):
    """One seat of the host's declarative lobby layout."""

    model_config = ConfigDict(extra="forbid", strict=True)

    kind: Literal["human", "bot"]
    seat: int | None = Field(default=None, ge=0, le=9)
    bot: str | None = Field(default=None, max_length=32)
    name: str | None = Field(default=None, max_length=24)
    # Echoed for existing bot seats so a setup edit/reorder keeps that bot's
    # stable room avatar. New bots leave it unset and receive a fresh avatar.
    avatar: str | None = None


class RoomSetupRequest(BaseModel):
    """Host-only lobby configuration; also has no seed field."""

    model_config = ConfigDict(extra="forbid", strict=True)

    revision: int = Field(ge=0)
    seats: list[RoomSeatSpec] | None = Field(
        default=None, min_length=1, max_length=10
    )
    match_mode: Literal["casual", "koth", "points"] | None = None
    crown_rule: Literal["rotation", "winner"] | None = None
    point_limit: int | None = Field(default=None, ge=0, le=1_000_000)
    shuffle_seats: bool | None = None
    preset: Literal["default", "official"] | None = None
    deck: Literal["infinite", "finite"] | None = None
    decks: int | None = Field(default=None, ge=1, le=100)
    stacking: Literal["off", "same", "any"] | None = None
    wd4: Literal["always", "strict"] | None = None
    draw_rule: (
        Literal["force-play", "may-play", "end-turn", "until-playable"] | None
    ) = None
    hand_size: int | None = Field(default=None, ge=1, le=50)
    card_weights: dict[str, float] | None = None


def create_app(
    service: GameService | None = None,
    room_service: RoomService | None = None,
    public_url: str | None = None,
) -> FastAPI:
    """Create an application, optionally with isolated test services.

    ``public_url`` is the address guests reach this server on, such as a
    Cloudflare tunnel hostname. It falls back to the ``UNO_PUBLIC_URL``
    environment variable, and is served to the browser client as the invite
    link. An unusable value is ignored: the client then falls back to the
    address it was itself loaded from.
    """

    games = service or GameService()
    rooms = room_service or RoomService()
    hub = RoomSocketHub()
    rooms.notify = hub.deliver
    limiter = _RateLimiter()
    invite_origin = normalize_public_url(
        public_url if public_url is not None else os.environ.get(PUBLIC_URL_ENV)
    )

    async def sweep_rooms() -> None:
        while True:
            await asyncio.sleep(30)
            await run_in_threadpool(rooms.sweep_expired)

    @contextlib.asynccontextmanager
    async def lifespan(_application: FastAPI):
        sweep_task = asyncio.create_task(sweep_rooms())
        try:
            yield
        finally:
            sweep_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await sweep_task

    application = FastAPI(
        title="Uno local web game",
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
        lifespan=lifespan,
    )
    application.state.games = games
    application.state.rooms = rooms
    application.state.room_hub = hub
    application.state.public_url = invite_origin

    @application.middleware("http")
    async def response_headers(
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        content_length = request.headers.get("content-length")
        if content_length is not None:
            try:
                oversized = int(content_length) > MAX_HTTP_REQUEST_BYTES
            except ValueError:
                oversized = True
            if oversized:
                return _add_security_headers(
                    request,
                    JSONResponse(
                        status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                        content={"detail": "request body is too large"},
                    ),
                )

        client = _client_ip(request)
        if request.method == "POST" and request.url.path == "/api/rooms":
            if not limiter.allow(
                "room-create",
                client,
                capacity=5,
                refill_per_second=1 / 60,
            ):
                return _add_security_headers(
                    request,
                    _rate_limited_response(
                        "too many room creation attempts; try again shortly"
                    ),
                )
        elif (
            request.method == "POST"
            and ROOM_JOIN_PATH.fullmatch(request.url.path)
            and not limiter.allow(
                "room-join",
                client,
                capacity=30,
                refill_per_second=1 / 3,
            )
        ):
            return _add_security_headers(
                request,
                _rate_limited_response(
                    "too many room join attempts; try again shortly"
                ),
            )

        response = await call_next(request)
        if (
            request.method == "POST"
            and ROOM_JOIN_PATH.fullmatch(request.url.path)
            and response.status_code == status.HTTP_404_NOT_FOUND
            and (
                not limiter.allow(
                    "unknown-room-global",
                    "*",
                    capacity=100,
                    refill_per_second=1 / 5,
                )
                or not limiter.allow(
                    "unknown-room",
                    client,
                    capacity=8,
                    refill_per_second=1 / 10,
                )
            )
        ):
            return _add_security_headers(
                request,
                _rate_limited_response(
                    "too many unknown room codes; try again shortly"
                ),
            )
        return _add_security_headers(request, response)

    @application.exception_handler(GameNotFoundError)
    async def game_not_found(
        _request: Request, error: GameNotFoundError
    ) -> JSONResponse:
        return JSONResponse(
            status_code=status.HTTP_404_NOT_FOUND,
            content={"detail": str(error)},
        )

    @application.exception_handler(InvalidGameOptionsError)
    async def invalid_options(
        _request: Request, error: InvalidGameOptionsError
    ) -> JSONResponse:
        return JSONResponse(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            content={"detail": str(error)},
        )

    @application.exception_handler(RevisionConflictError)
    async def revision_conflict(
        _request: Request, error: RevisionConflictError
    ) -> JSONResponse:
        return JSONResponse(
            status_code=status.HTTP_409_CONFLICT,
            content={
                "detail": str(error),
                "current_revision": error.current_revision,
            },
        )

    @application.exception_handler(InvalidActionError)
    async def invalid_action(
        _request: Request, error: InvalidActionError
    ) -> JSONResponse:
        return JSONResponse(
            status_code=status.HTTP_400_BAD_REQUEST,
            content={"detail": str(error)},
        )

    @application.exception_handler(GameStateError)
    async def game_state_conflict(
        _request: Request, error: GameStateError
    ) -> JSONResponse:
        return JSONResponse(
            status_code=status.HTTP_409_CONFLICT,
            content={"detail": str(error)},
        )

    @application.exception_handler(AutoplayLimitError)
    async def autoplay_limit(
        _request: Request, _error: AutoplayLimitError
    ) -> JSONResponse:
        return JSONResponse(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            content={"detail": "bot turns exceeded the server safety limit"},
        )

    @application.exception_handler(BotDecisionError)
    async def bot_failure(
        _request: Request, _error: BotDecisionError
    ) -> JSONResponse:
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content={"detail": "a bot could not complete its turn"},
        )

    @application.exception_handler(RoomNotFoundError)
    async def room_not_found(
        _request: Request, error: RoomNotFoundError
    ) -> JSONResponse:
        return JSONResponse(
            status_code=status.HTTP_404_NOT_FOUND,
            content={"detail": str(error)},
        )

    @application.exception_handler(RoomAuthError)
    async def room_forbidden(
        _request: Request, error: RoomAuthError
    ) -> JSONResponse:
        return JSONResponse(
            status_code=status.HTTP_403_FORBIDDEN,
            content={"detail": str(error)},
        )

    @application.exception_handler(RoomStateError)
    async def room_conflict(
        _request: Request, error: RoomStateError
    ) -> JSONResponse:
        return JSONResponse(
            status_code=status.HTTP_409_CONFLICT,
            content={"detail": str(error)},
        )

    @application.exception_handler(InvalidRoomOptionsError)
    async def invalid_room_options(
        _request: Request, error: InvalidRoomOptionsError
    ) -> JSONResponse:
        return JSONResponse(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            content={"detail": str(error)},
        )

    @application.get("/api/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @application.get("/api/meta")
    def metadata() -> dict[str, object]:
        return {
            "public_url": invite_origin,
            "bots": list(BOT_NAMES),
            "presets": ["default", "official"],
            "decks": list(_DECK_RULES),
            "stacking": list(_STACKING_RULES),
            "wd4": list(_WD4_RULES),
            "draw_rules": list(_DRAW_RULES),
            "match_modes": list(MATCH_MODES),
            "crown_rules": list(CROWN_RULES),
        }

    @application.post("/api/games", status_code=status.HTTP_201_CREATED)
    def create_game(request: CreateGameRequest) -> dict[str, object]:
        return games.create_game(
            tuple(spec.model_dump() for spec in request.bots),
            request.seed,
            _rules_from_request(request),
            shuffle_seats=request.shuffle_seats,
            match_mode=request.match_mode,
            crown_rule=request.crown_rule,
            human_name=request.human_name,
            point_limit=request.point_limit,
        )

    @application.get("/api/games/{game_id}")
    def get_game(game_id: str) -> dict[str, object]:
        return games.get_game(game_id)

    @application.post("/api/games/{game_id}/actions")
    def submit_action(
        game_id: str, request: SubmitActionRequest
    ) -> dict[str, object]:
        return games.submit_action(
            game_id,
            request.revision,
            request.action_id,
        )

    @application.post("/api/games/{game_id}/rematch")
    def rematch_game(game_id: str) -> dict[str, object]:
        return games.rematch(game_id)

    @application.delete(
        "/api/games/{game_id}",
        status_code=status.HTTP_204_NO_CONTENT,
    )
    def delete_game(game_id: str) -> Response:
        games.delete_game(game_id)
        return Response(status_code=status.HTTP_204_NO_CONTENT)

    @application.post("/api/rooms", status_code=status.HTTP_201_CREATED)
    def create_room(request: CreateRoomRequest) -> dict[str, object]:
        return rooms.create_room(request.name)

    @application.post("/api/rooms/{code}/join")
    def join_room(code: str, request: JoinRoomRequest) -> dict[str, object]:
        return rooms.join_room(code, request.name, request.spectator)

    @application.get("/api/rooms/{code}")
    def get_room(
        code: str,
        authorization: str | None = Header(default=None),
    ) -> dict[str, object]:
        return rooms.get_view(code, _bearer_token(authorization))

    @application.patch("/api/rooms/{code}/role")
    def set_room_role(
        code: str,
        request: RoomRoleRequest,
        authorization: str | None = Header(default=None),
    ) -> dict[str, object]:
        return rooms.set_role(code, _bearer_token(authorization), request.role)

    @application.patch("/api/rooms/{code}/name")
    def rename_room_member(
        code: str,
        request: RoomRenameRequest,
        authorization: str | None = Header(default=None),
    ) -> dict[str, object]:
        return rooms.rename_member(
            code, _bearer_token(authorization), request.name
        )

    @application.patch("/api/rooms/{code}/spectator-perspective")
    def set_spectator_perspective(
        code: str,
        request: SpectatorPerspectiveRequest,
        authorization: str | None = Header(default=None),
    ) -> dict[str, object]:
        return rooms.set_spectator_perspective(
            code,
            _bearer_token(authorization),
            request.seat,
        )

    @application.patch("/api/rooms/{code}/setup")
    def configure_room(
        code: str,
        request: RoomSetupRequest,
        authorization: str | None = Header(default=None),
    ) -> dict[str, object]:
        return rooms.configure_room(
            code,
            _bearer_token(authorization),
            request.revision,
            seats=_room_seat_layout(request.seats),
            rules=_rules_from_room_setup(request),
            match_mode=request.match_mode,
            crown_rule=request.crown_rule,
            shuffle_seats=request.shuffle_seats,
            point_limit=request.point_limit,
        )

    @application.post("/api/rooms/{code}/start")
    def start_room_round(
        code: str,
        authorization: str | None = Header(default=None),
    ) -> dict[str, object]:
        return rooms.start_round(code, _bearer_token(authorization))

    @application.post("/api/rooms/{code}/actions")
    def submit_room_action(
        code: str,
        request: SubmitActionRequest,
        authorization: str | None = Header(default=None),
    ) -> dict[str, object]:
        return rooms.submit_action(
            code,
            _bearer_token(authorization),
            request.revision,
            request.action_id,
        )

    @application.post("/api/rooms/{code}/rematch")
    def rematch_room(
        code: str,
        authorization: str | None = Header(default=None),
    ) -> dict[str, object]:
        return rooms.rematch(code, _bearer_token(authorization))

    @application.post(
        "/api/rooms/{code}/leave",
        status_code=status.HTTP_204_NO_CONTENT,
    )
    def leave_room(
        code: str,
        authorization: str | None = Header(default=None),
    ) -> Response:
        rooms.leave_room(code, _bearer_token(authorization))
        return Response(status_code=status.HTTP_204_NO_CONTENT)

    @application.delete("/api/rooms/{code}/players/{seat}")
    def kick_room_player(
        code: str,
        seat: int,
        authorization: str | None = Header(default=None),
        revision: int | None = Query(default=None, ge=0),
    ) -> dict[str, object]:
        return rooms.kick_player(
            code, _bearer_token(authorization), seat, revision
        )

    @application.delete(
        "/api/rooms/{code}",
        status_code=status.HTTP_204_NO_CONTENT,
    )
    def close_room(
        code: str,
        authorization: str | None = Header(default=None),
    ) -> Response:
        rooms.close_room(code, _bearer_token(authorization))
        return Response(status_code=status.HTTP_204_NO_CONTENT)

    @application.websocket("/api/rooms/{code}/ws")
    async def room_ws(websocket: WebSocket, code: str) -> None:
        await room_websocket_endpoint(websocket, code, rooms, hub)

    application.mount(
        "/assets",
        StaticFiles(directory=STATIC_DIR),
        name="assets",
    )

    @application.get("/", include_in_schema=False)
    def index() -> FileResponse:
        return FileResponse(STATIC_DIR / "index.html")

    return application


def _rules_from_request(request: CreateGameRequest) -> Rules:
    rules = OFFICIAL_RULES if request.preset == "official" else DEFAULT_RULES
    overrides: dict[str, object] = {}
    if request.deck is not None:
        overrides["deck_rule"] = _DECK_RULES[request.deck]
    if request.decks is not None:
        overrides["num_decks"] = request.decks
    if request.stacking is not None:
        overrides["stacking_rule"] = _STACKING_RULES[request.stacking]
    if request.wd4 is not None:
        overrides["wd4_rule"] = _WD4_RULES[request.wd4]
    if request.draw_rule is not None:
        overrides["draw_rule"] = _DRAW_RULES[request.draw_rule]
    if request.hand_size is not None:
        overrides["hand_size"] = request.hand_size
    if request.card_weights is not None:
        overrides["card_weights"] = _ordered_card_weights(request.card_weights)
    try:
        return replace(rules, **overrides)
    except ValueError as error:
        raise InvalidGameOptionsError(str(error)) from error


def _bearer_token(authorization: str | None) -> str:
    if isinstance(authorization, str) and authorization.startswith("Bearer "):
        return authorization[len("Bearer ") :].strip()
    return ""


def _room_seat_layout(
    seats: list[RoomSeatSpec] | None,
) -> list[dict[str, object]] | None:
    if seats is None:
        return None
    layout: list[dict[str, object]] = []
    for spec in seats:
        if spec.kind == "human":
            layout.append({"kind": "human", "seat": spec.seat})
        else:
            layout.append(
                {
                    "kind": "bot",
                    "bot": spec.bot,
                    "name": spec.name,
                    "avatar": spec.avatar,
                }
            )
    return layout


def _rules_from_room_setup(request: RoomSetupRequest) -> Rules | None:
    overrides_present = any(
        value is not None
        for value in (
            request.deck,
            request.decks,
            request.stacking,
            request.wd4,
            request.draw_rule,
            request.hand_size,
            request.card_weights,
        )
    )
    if request.preset is None:
        if not overrides_present:
            return None
        rules = DEFAULT_RULES
    else:
        rules = (
            OFFICIAL_RULES if request.preset == "official" else DEFAULT_RULES
        )
    overrides: dict[str, object] = {}
    if request.deck is not None:
        overrides["deck_rule"] = _DECK_RULES[request.deck]
    if request.decks is not None:
        overrides["num_decks"] = request.decks
    if request.stacking is not None:
        overrides["stacking_rule"] = _STACKING_RULES[request.stacking]
    if request.wd4 is not None:
        overrides["wd4_rule"] = _WD4_RULES[request.wd4]
    if request.draw_rule is not None:
        overrides["draw_rule"] = _DRAW_RULES[request.draw_rule]
    if request.hand_size is not None:
        overrides["hand_size"] = request.hand_size
    if request.card_weights is not None:
        try:
            overrides["card_weights"] = _ordered_card_weights(
                request.card_weights
            )
        except InvalidGameOptionsError as error:
            raise InvalidRoomOptionsError(str(error)) from error
    try:
        return replace(rules, **overrides)
    except ValueError as error:
        raise InvalidRoomOptionsError(str(error)) from error


def _ordered_card_weights(weights: dict[str, float]) -> tuple[float, ...]:
    expected_keys = tuple(card_weight_key(card) for card in DISTINCT_CARDS)
    expected_key_set = frozenset(expected_keys)
    for key in weights:
        if key not in expected_key_set:
            raise InvalidGameOptionsError(f"unknown card weight key: {key}")
    for key in expected_keys:
        if key not in weights:
            raise InvalidGameOptionsError(f"missing card weight key: {key}")
    return tuple(weights[key] for key in expected_keys)


def build_parser() -> argparse.ArgumentParser:
    """Build the local web server parser."""

    parser = argparse.ArgumentParser(
        prog="uno-web",
        description="Serve the local Uno browser game.",
    )
    parser.add_argument(
        "--host",
        default="127.0.0.1",
        help="bind address (default: %(default)s)",
    )
    parser.add_argument(
        "--port",
        type=_port,
        default=8000,
        help="bind port (default: %(default)s)",
    )
    parser.add_argument(
        "--public-url",
        type=_public_url,
        default=None,
        help=(
            "address guests reach this server on, such as a tunnel hostname; "
            f"shown in the browser as the invite link (env: {PUBLIC_URL_ENV})"
        ),
    )
    parser.add_argument(
        "--reload",
        action="store_true",
        help="reload when Python source changes",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    """Run the local ASGI server."""

    args = build_parser().parse_args(argv)
    if args.public_url:
        # create_app() runs inside uvicorn, so the value travels by env var.
        os.environ[PUBLIC_URL_ENV] = args.public_url
    display_host = (
        "localhost" if args.host in {"0.0.0.0", "127.0.0.1"} else args.host
    )
    if args.port:
        print(f"Uno web game: http://{display_host}:{args.port}", flush=True)
    else:
        print("Uno web game: choosing an available local port", flush=True)
    invite_origin = os.environ.get(PUBLIC_URL_ENV)
    if invite_origin:
        print(f"Guests join at: {invite_origin}", flush=True)
    uvicorn.run(
        "uno.web.app:create_app",
        factory=True,
        host=args.host,
        port=args.port,
        reload=args.reload,
    )
    return 0


def _public_url(value: str) -> str:
    origin = normalize_public_url(value)
    if origin is None:
        raise argparse.ArgumentTypeError(
            "public URL must be an http(s) address, "
            "such as https://uno.example.com"
        )
    return origin


def _port(value: str) -> int:
    normalized = value.strip().lower()
    if normalized in {"0", "auto", "random"}:
        return 0
    try:
        port = int(normalized)
    except ValueError as error:
        raise argparse.ArgumentTypeError(
            "port must be a number or 'random'"
        ) from error
    if not 1 <= port <= 65_535:
        raise argparse.ArgumentTypeError(
            "port must be between 1 and 65535, or 'random'"
        )
    return port


app = create_app()


if __name__ == "__main__":
    raise SystemExit(main())

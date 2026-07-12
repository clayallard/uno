"""FastAPI application and local server command for browser Uno."""

from __future__ import annotations

import argparse
from collections.abc import Awaitable, Callable
from dataclasses import replace
from pathlib import Path
from typing import Literal

import uvicorn
from fastapi import FastAPI, Request, Response, status
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field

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

from .session import (
    AutoplayLimitError,
    BotDecisionError,
    GameNotFoundError,
    GameService,
    InvalidActionError,
    InvalidGameOptionsError,
    RevisionConflictError,
)

STATIC_DIR = Path(__file__).with_name("static")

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
    shuffle_seats: bool = False
    seed: int | None = Field(default=None, ge=-(2**63), le=2**63 - 1)
    preset: Literal["default", "official"] = "default"
    deck: Literal["infinite", "finite"] | None = None
    decks: int | None = Field(default=None, ge=1, le=100)
    stacking: Literal["off", "same", "any"] | None = None
    wd4: Literal["always", "strict"] | None = None
    draw_rule: (
        Literal["force-play", "may-play", "end-turn", "until-playable"] | None
    ) = None


class SubmitActionRequest(BaseModel):
    """One optimistic-concurrency-protected human decision."""

    model_config = ConfigDict(extra="forbid", strict=True)

    revision: int = Field(ge=0)
    action_id: str = Field(pattern=r"^a\d+$", max_length=16)


def create_app(service: GameService | None = None) -> FastAPI:
    """Create an application, optionally with an isolated test service."""

    games = service or GameService()
    application = FastAPI(
        title="Uno local web game",
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )
    application.state.games = games

    @application.middleware("http")
    async def response_headers(
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        response = await call_next(request)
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

    @application.get("/api/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @application.get("/api/meta")
    def metadata() -> dict[str, object]:
        return {
            "bots": list(BOT_NAMES),
            "presets": ["default", "official"],
            "decks": list(_DECK_RULES),
            "stacking": list(_STACKING_RULES),
            "wd4": list(_WD4_RULES),
            "draw_rules": list(_DRAW_RULES),
        }

    @application.post("/api/games", status_code=status.HTTP_201_CREATED)
    def create_game(request: CreateGameRequest) -> dict[str, object]:
        return games.create_game(
            tuple(spec.model_dump() for spec in request.bots),
            request.seed,
            _rules_from_request(request),
            shuffle_seats=request.shuffle_seats,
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

    @application.delete(
        "/api/games/{game_id}",
        status_code=status.HTTP_204_NO_CONTENT,
    )
    def delete_game(game_id: str) -> Response:
        games.delete_game(game_id)
        return Response(status_code=status.HTTP_204_NO_CONTENT)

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
    return replace(rules, **overrides)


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
        "--reload",
        action="store_true",
        help="reload when Python source changes",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    """Run the local ASGI server."""

    args = build_parser().parse_args(argv)
    display_host = (
        "localhost" if args.host in {"0.0.0.0", "127.0.0.1"} else args.host
    )
    if args.port:
        print(f"Uno web game: http://{display_host}:{args.port}", flush=True)
    else:
        print("Uno web game: choosing an available local port", flush=True)
    uvicorn.run(
        "uno.web.app:app",
        host=args.host,
        port=args.port,
        reload=args.reload,
    )
    return 0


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

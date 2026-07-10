"""Interactive terminal game for one human and up to three Uno bots."""

from __future__ import annotations

import argparse
import random
from collections.abc import Callable, Sequence
from dataclasses import dataclass

from rich import box
from rich.console import Console
from rich.table import Table
from rich.text import Text

from uno.bots import BOT_NAMES, create_bot
from uno.engine import (
    Action,
    Card,
    CardPlayed,
    CardsDrawn,
    CardType,
    Color,
    DeckReshuffled,
    DirectionReversed,
    DrawCard,
    Event,
    GameEnded,
    GameState,
    Observation,
    Pass,
    PlayCard,
    Rules,
    TurnSkipped,
    is_terminal,
    legal_actions,
    new_game,
    observe,
    step,
)

from .options import add_rule_arguments, rules_from_args

type InputReader = Callable[[str], str]
type HumanActionSelector = Callable[[Sequence[Action], Console], Action]

_COLOR_NAMES = {
    Color.RED: "Red",
    Color.YELLOW: "Yellow",
    Color.GREEN: "Green",
    Color.BLUE: "Blue",
}
_COLOR_STYLES = {
    Color.RED: "bold bright_red",
    Color.YELLOW: "bold bright_yellow",
    Color.GREEN: "bold bright_green",
    Color.BLUE: "bold bright_blue",
}
_TYPE_NAMES = {
    CardType.SKIP: "Skip",
    CardType.REVERSE: "Reverse",
    CardType.DRAW_TWO: "Draw Two",
    CardType.WILD: "Wild",
    CardType.WILD_DRAW_FOUR: "Wild Draw Four",
}


@dataclass(frozen=True, slots=True)
class _MenuOption:
    label: str
    actions: tuple[Action, ...]


def build_parser() -> argparse.ArgumentParser:
    """Build the ``uno-play`` argument parser."""

    parser = argparse.ArgumentParser(
        prog="uno-play",
        description="Play Uno against one to three reproducible bots.",
    )
    parser.add_argument(
        "--bots",
        nargs="+",
        choices=BOT_NAMES,
        default=("greedy",),
        metavar="BOT",
        help="one to three opponents (default: greedy)",
    )
    parser.add_argument(
        "--seed",
        type=int,
        default=0,
        help="engine and bot seed (default: %(default)s)",
    )
    add_rule_arguments(parser)
    return parser


def run_game(
    bot_names: Sequence[str],
    rules: Rules,
    seed: int,
    console: Console,
    action_selector: HumanActionSelector | None = None,
) -> GameState:
    """Play one complete round and return its terminal engine state."""

    names = tuple(bot_names)
    _validate_bots(names)
    selector = action_selector or choose_human_action
    bots = tuple(create_bot(name) for name in names)
    bot_rngs = tuple(
        random.Random(_bot_seed(seed, seat))
        for seat in range(1, len(names) + 1)
    )
    state = new_game(rules, len(names) + 1, seed)

    _render_opening(state, names, seed, console)
    while not is_terminal(state):
        player = state.current_player
        actions = legal_actions(state)
        if player == 0:
            render_observation(observe(state, player), names, console)
            action = selector(actions, console)
        else:
            action = bots[player - 1].act(
                observe(state, player),
                actions,
                bot_rngs[player - 1],
            )
        state, events = step(state, action)
        render_events(events, names, console)

    return state


def choose_human_action(
    actions: Sequence[Action],
    console: Console,
    reader: InputReader | None = None,
) -> Action:
    """Prompt for one of the supplied legal actions, grouping wild colors."""

    if not actions:
        raise ValueError("cannot choose from an empty legal action list")

    options = _group_legal_actions(actions)
    menu = Table(
        title="Legal actions",
        box=box.SIMPLE,
        show_header=False,
        padding=(0, 1),
    )
    menu.add_column("Number", justify="right", style="bold")
    menu.add_column("Action")
    for number, option in enumerate(options, start=1):
        menu.add_row(str(number), option.label)
    console.print(menu)

    input_reader = reader or console.input
    selected = options[
        _read_number("Choose an action", len(options), console, input_reader)
        - 1
    ]
    if len(selected.actions) == 1:
        return selected.actions[0]

    return _choose_wild_variant(selected.actions, console, input_reader)


def render_observation(
    obs: Observation,
    bot_names: Sequence[str],
    console: Console,
) -> None:
    """Render the human player's private view of the current position."""

    console.rule("[bold]Your turn[/]")
    status = Table.grid(padding=(0, 2))
    status.add_column(style="bold")
    status.add_column()
    status.add_row("Top card", _card_text(obs.top_card))
    status.add_row("Active color", _active_color_text(obs.active_color))
    status.add_row(
        "Direction",
        "Clockwise" if obs.direction == 1 else "Counterclockwise",
    )
    if obs.pending_draw:
        status.add_row("Pending draw", str(obs.pending_draw))
    console.print(status)

    players = Table(title="Players", box=box.SIMPLE)
    players.add_column("Seat")
    players.add_column("Player")
    players.add_column("Cards", justify="right")
    players.add_row("1", "You", str(obs.hand_counts[0]))
    for player, name in enumerate(bot_names, start=1):
        players.add_row(
            str(player + 1),
            f"{name} bot",
            str(obs.hand_counts[player]),
        )
    console.print(players)

    hand = Table(title=f"Your hand ({len(obs.hand)})", box=box.SIMPLE)
    hand.add_column("Card", style="dim", justify="right")
    hand.add_column("Name")
    for number, card in enumerate(obs.hand, start=1):
        hand.add_row(str(number), _card_text(card))
    console.print(hand)


def render_events(
    events: Sequence[Event],
    bot_names: Sequence[str],
    console: Console,
) -> None:
    """Narrate only the public facts emitted by the engine."""

    names = tuple(bot_names)
    for event in events:
        if isinstance(event, CardPlayed):
            line = Text()
            line.append(_player_label(event.player, names), style="bold")
            line.append(" played ")
            line.append_text(_card_text(event.card))
            if event.declared_color is not None:
                line.append(" and chose ")
                line.append_text(_color_text(event.declared_color))
            line.append(".")
            console.print(line)
        elif isinstance(event, CardsDrawn):
            player = _player_label(event.player, names)
            if event.count == 0:
                console.print(f"{player} could not draw any cards.")
            else:
                noun = "card" if event.count == 1 else "cards"
                console.print(f"{player} drew {event.count} {noun}.")
        elif isinstance(event, TurnSkipped):
            player = _player_label(event.player, names)
            console.print(f"{player}'s turn was skipped.")
        elif isinstance(event, DirectionReversed):
            direction = (
                "clockwise" if event.direction == 1 else "counterclockwise"
            )
            console.print(f"Direction reversed to {direction}.")
        elif isinstance(event, DeckReshuffled):
            console.print("The discard pile was reshuffled.")
        elif isinstance(event, GameEnded):
            player = _player_label(event.winner, names)
            console.print(f"{player} won the round.", style="bold green")


def main(
    argv: list[str] | None = None,
    *,
    console: Console | None = None,
) -> int:
    """Run the interactive ``uno-play`` console command."""

    parser = build_parser()
    args = parser.parse_args(argv)
    bot_names = tuple(args.bots)
    if not 1 <= len(bot_names) <= 3:
        parser.error("--bots requires between 1 and 3 opponents")

    output = console or Console()
    try:
        run_game(
            bot_names=bot_names,
            rules=rules_from_args(args),
            seed=args.seed,
            console=output,
        )
    except EOFError:
        output.print()
        output.print("Input closed; game stopped.", style="yellow")
        return 0
    except KeyboardInterrupt:
        output.print()
        output.print("Game interrupted.", style="yellow")
        return 130
    return 0


def _group_legal_actions(actions: Sequence[Action]) -> tuple[_MenuOption, ...]:
    options: list[_MenuOption] = []
    card_positions: dict[Card, int] = {}
    for action in actions:
        if not isinstance(action, PlayCard):
            options.append(_MenuOption(_action_label(action), (action,)))
            continue

        position = card_positions.get(action.card)
        if position is None:
            card_positions[action.card] = len(options)
            options.append(_MenuOption(_action_label(action), (action,)))
            continue

        previous = options[position]
        grouped = (*previous.actions, action)
        options[position] = _MenuOption(
            f"Play {card_label(action.card)} (choose color)",
            grouped,
        )
    return tuple(options)


def _choose_wild_variant(
    actions: Sequence[Action],
    console: Console,
    reader: InputReader,
) -> Action:
    variants = tuple(
        action
        for action in actions
        if isinstance(action, PlayCard) and action.declared_color is not None
    )
    if len(variants) != len(actions):
        raise ValueError("grouped play variants must declare wild colors")

    menu = Table(
        title="Choose a color",
        box=box.SIMPLE,
        show_header=False,
        padding=(0, 1),
    )
    menu.add_column("Number", justify="right", style="bold")
    menu.add_column("Color")
    for number, action in enumerate(variants, start=1):
        assert action.declared_color is not None
        menu.add_row(str(number), _color_text(action.declared_color))
    console.print(menu)

    selected = _read_number("Choose a color", len(variants), console, reader)
    return variants[selected - 1]


def _read_number(
    prompt: str,
    upper: int,
    console: Console,
    reader: InputReader,
) -> int:
    while True:
        raw_value = reader(f"{prompt} [1-{upper}]: ").strip()
        try:
            value = int(raw_value)
        except ValueError:
            value = 0
        if 1 <= value <= upper:
            return value
        console.print(
            f"Enter a number from 1 to {upper}.",
            style="bold red",
        )


def card_label(card: Card) -> str:
    """Return a concise, unstyled name for a card."""

    if card.type is CardType.NUMBER:
        assert card.color is not None
        assert card.number is not None
        return f"{_COLOR_NAMES[card.color]} {card.number}"
    if card.type in (CardType.WILD, CardType.WILD_DRAW_FOUR):
        return _TYPE_NAMES[card.type]
    assert card.color is not None
    return f"{_COLOR_NAMES[card.color]} {_TYPE_NAMES[card.type]}"


def _action_label(action: Action) -> str:
    if isinstance(action, PlayCard):
        suffix = " (choose color)" if action.declared_color is not None else ""
        return f"Play {card_label(action.card)}{suffix}"
    if isinstance(action, DrawCard):
        return "Draw"
    if isinstance(action, Pass):
        return "Keep the drawn card and pass"
    raise TypeError(f"unsupported action type: {type(action)!r}")


def _card_text(card: Card) -> Text:
    style = "bold bright_white"
    if card.color is not None:
        style = _COLOR_STYLES[card.color]
    return Text(card_label(card), style=style)


def _color_text(color: Color) -> Text:
    return Text(_COLOR_NAMES[color], style=_COLOR_STYLES[color])


def _active_color_text(color: Color | None) -> Text:
    if color is None:
        return Text("Any", style="bold bright_white")
    return _color_text(color)


def _render_opening(
    state: GameState,
    bot_names: Sequence[str],
    seed: int,
    console: Console,
) -> None:
    console.rule("[bold bright_red]UNO[/]")
    console.print(f"Seed: {seed}", style="dim")
    console.print(
        "Opponents: " + ", ".join(f"{name} bot" for name in bot_names)
    )
    line = Text("Opening card: ")
    line.append_text(_card_text(state.top_card))
    if state.active_color is not state.top_card.color:
        line.append("  Active color: ")
        line.append_text(_active_color_text(state.active_color))
    console.print(line)


def _player_label(player: int, bot_names: tuple[str, ...]) -> str:
    if player == 0:
        return "You"
    return f"{bot_names[player - 1]} bot"


def _bot_seed(seed: int, seat: int) -> int:
    return seed * 1_000_003 + seat * 101 + 17


def _validate_bots(bot_names: tuple[str, ...]) -> None:
    if not 1 <= len(bot_names) <= 3:
        raise ValueError("bot_names must contain between 1 and 3 entries")
    unknown = tuple(name for name in bot_names if name not in BOT_NAMES)
    if unknown:
        raise ValueError(f"unknown bot names: {unknown!r}")


if __name__ == "__main__":
    raise SystemExit(main())

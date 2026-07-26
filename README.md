# Uno

A pure, configurable, seed-deterministic Uno engine with five rule-based bots,
a headless evaluation arena, and both browser and terminal games. The package
is the standalone game layer for future projects; it contains no reinforcement
learning framework or environment.

## Motivation and project status

This project began as an attempt to make Uno a rigorous, inspectable systems
problem rather than only a UI exercise. A useful foundation for future agents
needs explicit rules, hidden-information boundaries, reproducible randomness,
and an evaluation harness that can compare policies fairly. The engine is
therefore immutable and seed-deterministic, while the bots receive observations
instead of privileged access to the full game state.

The current repository focuses on that foundation: a configurable round engine,
rule-based baseline policies, a reproducible arena, a terminal client, and a
local browser client. The reinforcement-learning pipeline is intentionally
future work. A Gymnasium-compatible environment, observation/action adapters,
training code, checkpoints, and experiment tracking can be built on top of the
existing `new_game` / `legal_actions` / `step` / `observe` boundary without
putting a learning framework into the core package.

No personal profile, account, API key, database, or external service is needed
to run the engine, bots, tests, or local games. Hosting a friend room through
the optional tunnel helper is separate from the public source and requires the
user to provide their own local Cloudflare configuration.

## Quickstart

The project uses Python 3.13 and [uv](https://docs.astral.sh/uv/).

From a clean checkout:

```bash
git clone <your-uno-repository-url>
cd uno
uv sync --dev
uv run pytest
```

The locked development environment is all that is required for the engine,
CLI, browser client, and tests. `cloudflared` is optional and is only needed
for the online friend-room workflow described below.

```bash
uv sync --dev
uv run pytest
uv run uno-web
uv run uno-play --bots greedy aggressive --seed 42
uv run uno-arena --bots random greedy aggressive defensive color --games 5000 --seed 42
```

`uno-web` serves the browser game at <http://127.0.0.1:8000>. It needs no
JavaScript build step or external CDN.

All local sessions and friend rooms are in memory. The repository does not
depend on personal configuration files or checked-in runtime state. Generated
benchmark output, logs, notes, environment files, and other local-only material
should remain ignored; review `git status --ignored` before the first public
commit.

Use a local checkout from another uv project with:

```bash
uv add --path ../uno
```

## Engine API

```python
from uno.engine import DEFAULT_RULES, legal_actions, new_game, observe, step

state = new_game(DEFAULT_RULES, num_players=4, seed=42)
while state.winner is None:
    player = state.current_player
    observation = observe(state, player)
    actions = legal_actions(state)
    action = choose_action(observation, actions)
    state, events = step(state, action)
```

`GameState` is frozen. The random generator state is part of it, so applying
the same actions to the same state produces equal successor states and events.
Bots receive only `Observation`, which contains their own hand and public
facts, never opponents' cards or draw-pile contents.

## Rule Modes

Every rule axis is configured independently through `Rules` or shared CLI
flags.

| Axis | Default house rules | Official preset | CLI override |
| --- | --- | --- | --- |
| Deck | Infinite i.i.d. samples | One finite deck | `--deck infinite\|finite --decks N` |
| Draw stacking | Same type | Off | `--stacking off\|same\|any` |
| Wild Draw Four | Always legal | No active-color match in hand | `--wd4 always\|strict` |
| Voluntary draw | Draw one, force playable draw | Draw one, may play or pass | `--draw-rule force-play\|may-play\|end-turn\|until-playable` |

Choose the starting configuration with `--preset default` or
`--preset official`, then override any individual axis. Drawing is a legal
strategic choice even when the hand already contains a playable card.

## Bots

| Name | Policy |
| --- | --- |
| `random` | Uniform over every legal atomic action |
| `greedy` | Dumps the highest-point colored card and conserves wilds |
| `aggressive` | Prioritizes attacks and escalates against short hands |
| `defensive` | Spends cheap numbers and banks power cards until threatened |
| `color` | Uses wilds early and drives play toward its deepest color |

All strategy randomness is injected by the caller. Registry names are exposed
through `uno.bots.BOT_NAMES` and `uno.bots.create_bot`.

### Team play in King of the Hill

Only the king's win defends the crown, so in a King of the Hill match every bot
that is not wearing it plays the round as a coalition: it aims its draw cards
and skips at the king, and it will not bury the teammate best placed to take the
crown — it plays a quiet card, or even draws one, to let a teammate on their
last card have their turn. It still takes its own win the moment it can, and on
the throne it goes back to playing for itself.

`CoalitionBot` wraps a chosen strategy rather than replacing it: team play
narrows the legal actions to the ones that serve the coalition, and the wrapped
strategy still picks among them, so an aggressive challenger swings and a
defensive one hoards. It reads nothing a seat cannot already see at the table —
hand sizes, the turn order, and who wears the crown are all public — so a
coalition never plays off a teammate's hidden hand. Against the same five
strategies it holds the king below an even share of the wins: 26.7% in a
three-player match (33.3% expected), 20.0% at four (25.0%), and 15.6% at five
(20.0%), over 3,000 rounds each.

### Baseline

Default rules, seed 42, 5,000 games, rotating all five contenders through the
seats:

| Bot | Wins | Win rate |
| --- | ---: | ---: |
| Random | 71 | 1.42% |
| Greedy | 1,450 | 29.00% |
| Aggressive | 980 | 19.60% |
| Defensive | 1,307 | 26.14% |
| Color Control | 1,192 | 23.84% |

The batch averaged 76.6 atomic steps and ran at 23,735 games/minute on the
development machine. The slower 2,000-game Random-vs-Random acceptance batch
averaged 843.3 steps and ran at 2,466 games/minute. Throughput is
hardware-dependent; seeds, seating, and win totals are reproducible.

## Console Commands

`uno-web` opens a one-human table against one to nine bots (two to ten players
total). Setup is paged like a game menu — Players, then Match, then Advanced
options — with back/next controls and Deal cards always in reach. You sit in
the player list like everyone else, so you can name yourself alongside each
opponent; a blank name falls back to "You". The house rules are simply the
defaults; Advanced options override any axis and also set the starting hand
size (1–50) and a custom card distribution: every one of the 54 card
identities has a weight, whole-number copy counts for finite decks or any
non-negative reals for the infinite supply, where each draw lands with
probability weight ÷ total weight. It offers Casual, Official, and King of
the Hill matches. Official is the scored official game: each round's winner
collects the card points left in every other hand (numbers face value,
Skip/Reverse/Draw Two 20, wilds 50) — a "Card values" guide is one click away
during the game, and every round ends on a summary page showing what each
player was still holding and what it was worth before continuing to the
totals. The first player to reach the point limit — any typed target, default
500, or Endless — wins the match, and rematches carry the running scores
until then.
King of the Hill supports Rotation and Winner takes the crown, with bot scores
and the crown carried across local rematches. A point is only ever scored by
winning a round while wearing the crown — taking the crown from someone else
pays nothing — and every bot off the throne plays that round as a coalition
against the king, so being king means playing one hand against the whole table.
The server owns the authoritative game state; the browser receives only the
human hand and public information.
Refreshing the page resumes the current in-memory game — including your dragged
hand arrangement — while the server remains running.

The table makes the round state hard to miss: the active color reads as a
glowing pill beside the discard pile (wilds keep their declared-color ring and
badge), an arrow ring looping around the table center is the direction
display, and a persistent whose-turn pill sits in the status strip above the
piles — gold with a brief pulse each time your turn arrives (respecting
reduced-motion preferences), naming the current player the rest of the time.
Settings is paged (Appearance, then Animations) and offers four themes —
Midnight (default), Daylight, High contrast, and Cherry — all
contrast-checked, applied instantly, and remembered per device. The top bar
is contextual, so menu screens show only what they can use.

```bash
uv run uno-web
uv run uno-web --port 8080
```

The installed `uno` launcher follows the same local-first pattern as
`workout`: it selects a free local port and opens the emitted URL in Chrome or
your system browser.

```bash
uno
```

For online game nights, `./scripts/uno-online` starts the server and a
Cloudflare quick tunnel. On Ubuntu/WSL with a graphical desktop, install a
clickable launcher with:

```bash
./scripts/install-uno-desktop
```

The **Uno Online** desktop shortcut opens a terminal, runs that same helper,
and opens the local Uno page on an automatically selected local port in your
browser. The terminal displays both the local address and the public HTTPS
tunnel URL so you can copy and share the latter with friends.

### Friend rooms

The Online with friends menu hosts an in-memory room or joins one by its
six-letter code. The host controls the rules, seat order, bots, and match mode
— Casual, the scored Official match with its typed point limit (or Endless),
or King of the Hill — plus the same advanced starting-hand-size and
card-distribution options as local play; friends can join as players or
spectators. A spectator gets a live read-only
table, can switch between a neutral view and any player's hand, and can claim a
playable seat between rounds when one of the ten seats is free. A join request
that arrives during a round automatically starts in spectator mode.
Each person and bot keeps its emoji identity while it remains in the room, even
when the host edits or reorders the lobby. Humans may also sit out and watch a
table made entirely of bots; the host still starts every rematch.
King of the Hill carries the crown and simple win score across rematches; its
lobby offers either a fixed rotation or a winner-takes-the-crown format. Points
come only from winning as king, and bot seats that are not the king play the
round as a coalition against whoever is.
The lobby also offers a randomized starting seat or a fixed lobby order for
each round.

For a game night, keep the server bound to localhost and use a Cloudflare quick
tunnel in a second terminal:

```bash
uv run uno-web --port 8000
cloudflared tunnel --url http://127.0.0.1:8000
```

The Online with friends screen shows the invite link before any room exists, so
it can go out ahead of the game. The link opens this same main menu on a guest's
device; they choose Online and type the six-letter code of the lobby they were
invited to. Several rooms can be open at once, each with its own code.

The quick-tunnel URL changes each run and is best-effort. For one address that
never changes, put a domain on a Cloudflare account and run a named tunnel; the
helper still picks any free local port. See `HOSTING.md` for the one-time setup:

```bash
UNO_TUNNEL_NAME=uno UNO_PUBLIC_URL=https://uno.example.com ./scripts/uno-online
```

A room's life is tied to its host. Closing or leaving the room as the host
ends it for everyone immediately, but a dropped connection does not: the room
stays open for up to one hour so the host can reconnect and recover the game,
and everyone at the table sees a banner with the remaining time. If the host
does not return within the hour the server closes the room and tells every
player why. Rooms also expire after two idle hours.

Rooms and reconnect tokens live only in this server process; restarting it ends
the rooms. Run one Uvicorn worker because room state and WebSocket connections
are process-local. The default bind is intentionally `127.0.0.1`; do not change
it to `0.0.0.0` for this workflow.

For a complete start-to-finish hosting runbook, see
[HOSTING.md](HOSTING.md).

## Terminal Commands

`uno-play` supports one human and one to three bots. It shows only public bot
activity, renders the human hand, and prompts from prevalidated legal actions.

```bash
uv run uno-play --bots greedy aggressive --seed 42
uv run uno-play --bots defensive --preset official
uv run uno-play --bots color random --deck finite --stacking any --wd4 strict
```

`uno-arena` supports two to ten bot entries, including duplicates. Duplicate
entries receive stable labels such as `random#1`; seat assignments rotate each
game.

```bash
uv run uno-arena --bots random random --games 2000
uv run uno-arena --bots greedy aggressive defensive color --games 10000 --preset official
```

## Project Boundaries

The engine under `src/uno/engine` imports only the standard library. Rich and
terminal I/O remain under `src/uno/cli`; FastAPI session ownership and the
packaged browser client remain under `src/uno/web`. The round engine itself
ends when one player empties their hand and tracks no scores; the web layer's
Official match mode reads the engine's card point values to score rounds and
run points matches on top of it.

The engine boundary is deliberately suitable for a future RL integration, but
this repository does not yet ship an RL environment, model training, model
artifacts, or experiment tracking. Explicitly deferred game/platform work also
includes Wild Draw Four challenges, 7-0/jump-in, Uno-call penalties, accounts,
durable persistence, public matchmaking, and multi-worker hosting.

## License

No license has been selected for this project yet. Add one before inviting
others to reuse the code if that matches your publishing intent.

See [DECISIONS.md](DECISIONS.md) for plain-language design reasoning and
[TECHNICAL_REPORT.md](TECHNICAL_REPORT.md) for the implementation and
verification report.

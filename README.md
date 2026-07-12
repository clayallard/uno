# Uno

A pure, configurable, seed-deterministic Uno engine with five rule-based bots,
a headless evaluation arena, and both browser and terminal games. The package
is the standalone game layer for future projects; it contains no reinforcement
learning framework or environment.

## Quickstart

The project uses Python 3.13 and [uv](https://docs.astral.sh/uv/).

```bash
uv sync --dev
uv run pytest
uv run uno-web
uv run uno-play --bots greedy aggressive --seed 42
uv run uno-arena --bots random greedy aggressive defensive color --games 5000 --seed 42
```

`uno-web` serves the browser game at <http://127.0.0.1:8000>. It needs no
JavaScript build step or external CDN.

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
total). Setup exposes all rule presets and overrides, an optional replay seed,
and every bot strategy. The server owns the authoritative game state; the
browser receives only the human hand and public information. Refreshing the
page resumes the current in-memory game while the server remains running.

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

### Friend rooms

The Online with friends menu hosts an in-memory room or joins one by its
six-letter code. The host controls the rules, seat order, bots, and match mode;
friends can join as players or spectators. A spectator gets a live read-only
table and can claim a playable seat later when one of the ten seats is free.
King of the Hill carries the crown and simple win score across rematches.

For a game night, keep the server bound to localhost and use a Cloudflare quick
tunnel in a second terminal:

```bash
uv run uno-web --port 8000
cloudflared tunnel --url http://127.0.0.1:8000
```

Share the printed `https://…trycloudflare.com` URL and the room code. The quick
tunnel URL changes each run, is best-effort, and the room ends if the laptop or
tunnel stops. `tailscale funnel` is an alternative when a stable private URL
is more useful. Rooms and reconnect tokens live only in this server process;
restarting it ends the rooms. Run one Uvicorn worker because room state and
WebSocket connections are process-local. The default bind is intentionally
`127.0.0.1`; do not change it to `0.0.0.0` for this workflow.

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
packaged browser client remain under `src/uno/web`. Card points are data only;
this round engine ends when one player empties their hand and does not track
scores.

Explicitly deferred work includes an RL environment, model training,
points-to-500 matches, Wild Draw Four challenges, 7-0/jump-in, Uno-call
penalties, accounts, durable persistence, public matchmaking, and multi-worker
hosting.

See [DECISIONS.md](DECISIONS.md) for plain-language design reasoning and
[TECHNICAL_REPORT.md](TECHNICAL_REPORT.md) for the implementation and
verification report.

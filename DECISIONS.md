# Design Decisions

This file records the important choices behind the project in plain language.
It is a living document: later milestones should add entries when a choice
would otherwise be surprising to someone learning from the code.

## Python 3.13 and uv

The game uses Python 3.13 throughout and uv manages its interpreter and
dependencies. Uno turns are small, so a native extension would add build and
debugging complexity without solving a real performance problem. Keeping the
engine, bots, CLI, tests, and future downstream projects in Python makes the
whole system easier to inspect and change.

## Installable package with a src layout

The importable package lives under `src/uno` instead of at the repository root.
Tests therefore exercise the installed package rather than accidentally
importing files from the working directory. A downstream reinforcement-learning
project can install this repository as a local dependency and import
`uno.engine` through the same public boundary.

## A pure engine with I/O at the edges

The rules engine will use only the Python standard library and will not print,
prompt, or render anything. Rich is a dependency for the terminal interface,
but it belongs in `uno.cli`, not `uno.engine`. This keeps headless simulations
fast and lets bots, tests, a future web server, and a future learning environment
all use exactly the same rules.

## Immutable game state

Each action will return a new frozen game state instead of mutating the old one.
Old states then remain valid for debugging, replay, and search, and one caller
cannot accidentally change state held by another caller. Uno states are small,
so the clarity is worth the modest copying cost.

## Randomness belongs to the state

The random-number generator state will be stored inside `GameState`. Drawing or
shuffling a card advances that stored value and returns a new game state. Given
the same starting seed and actions, the engine can therefore reproduce the same
game exactly without relying on hidden global randomness.

## Actions are complete decisions

Playing a wild card and choosing its color will be one atomic action. This
avoids an extra half-finished phase in the engine and gives every caller a flat,
enumerable set of legal choices. Drawing and passing are explicit actions for
the same reason.

## Observations enforce hidden information

Bots and future agents will receive a player-specific observation rather than
the full game state. The observation includes the player's own cards and public
facts, but only hand counts for opponents. Hidden information is protected by
the API instead of depending on each bot to ignore data it should not see.

## Rules are data, not separate engines

Deck behavior, draw stacking, Wild Draw Four legality, and post-draw behavior
will be fields on an immutable `Rules` value. The variants share one state
machine, so adding a game mode changes focused legality or transition logic
instead of creating a second engine that can drift out of sync.

## The opening flip is always a number card

`new_game` returns a state that is ready for its first decision. On 2026-07-12
the project owner asked for the first discard to never be a wild or action card, so the
opening flip now rejects every non-number card: the infinite deck resamples,
and the finite deck deterministically reshuffles the rejected cards back into
the pile. Player 0 always starts, the direction is always clockwise, and the
active color is always the flipped card's color. (Before this change, opening
action cards were resolved during setup against player 0, which is why older
notes describe an opening Skip or Draw Two applying immediately.)

## A drawn playable card is a small state-machine phase

When a draw rule allows or forces the drawn card to be played, that card is
first added to the hand and recorded in `drawn_card`. The next legal action set
then contains only plays of that card, plus Pass in the may-play variant. This
keeps drawing and playing as separate, replayable decisions while preventing a
caller from substituting some older card from the hand.

## Penalty draws and final draw cards

A pending draw penalty belongs to the next player's turn. That player may
stack a legal response under the configured rule or absorb the full total with
one Draw action. When a player's last card creates the penalty, the engine
stores `pending_winner` and forces the victim to draw before setting `winner`.
This preserves the outgoing card's effect and makes later points scoring
possible without a special-case wrapper.

## Physical discard and public history are separate

Finite games need a physical discard pile because all but its top card move
back into the draw pile during a reshuffle. Players can still remember every
card that was publicly played. `GameState.discard_pile` is therefore the
physical conservation zone, while `GameState.discard_history` is append-only;
observations expose the latter as their public discard history. Keeping both
avoids either duplicating physical cards during conservation checks or erasing
public information.

## Local web sessions retain complete public event history

The browser log is a round history, not just a notification buffer. Each
in-memory web session therefore appends every public engine event for the
life of the round and exposes it through `events`; it is intentionally not
truncated at an arbitrary count. The separate `recent_events` field still
contains only the latest transition so the browser can animate a response
without replaying old moves after a refresh.

## Finite exhaustion draws what exists

The classic rules do not define every multi-deck exhaustion corner case. A
finite draw first reshuffles discard-minus-top. If there are still fewer cards
than required, the player receives every available card; if none exist, the
draw is a no-op and the turn advances. This policy is deterministic, preserves
cards, and guarantees a legal transition even for deliberately tiny custom
setups.

## Turn count means atomic actions

`turn_count` increments once per call to `step`, not once per player handoff.
A forced draw followed by its required play therefore counts as two. This makes
the counter line up with replay action lists, bot decisions, arena work, and a
future environment's step count.

## Bots receive observations and injected randomness

Rule-based bots never receive `GameState`; they get only an `Observation` and
the engine's already-validated legal actions. This makes accidental access to
opponents' cards impossible. Any strategy tie-breaking uses a `random.Random`
owned by the caller, so arena results remain reproducible without putting bot
randomness into the game state. The five policies intentionally optimize
different signals rather than sharing one configurable scoring formula: they
are behavioral baselines, not nominal difficulty labels.

## Arena seating rotates and long games are explicit

Each arena game rotates contenders through seats before mapping the winning
seat back to its contender. This averages first-player and opening-card effects
without changing strategy code. Engine seeds and injected bot seeds are
separate deterministic streams. Because infinite rules allow a player to keep
choosing Draw, no engine can guarantee termination against an adversarial
policy; the arena uses a high action cap and reports unresolved games instead
of inventing a winner.

## Headless play reuses validated legal actions

An arena bot must inspect the legal action tuple before choosing. Calling the
public `step` immediately afterward would enumerate the same tuple again just
to validate it. The arena checks the returned action against that exact tuple
and uses a package-internal known-legal transition path. External callers keep
the simpler, fully validating `step(state, action)` API. This measured change,
plus restoring the saved RNG without a discarded seed operation, raised the
worst-case Random-vs-Random throughput above the acceptance floor.

## The web server is authoritative

The browser renders cards and submits one of the legal action identifiers
enumerated by the server. It does not implement Uno legality, apply effects, or
run bots. A `GameService` owns the immutable `GameState` and advances bots
until the human can act again. This keeps the browser and terminal clients on
the same rules engine and prevents a future multiplayer client from declaring
its own outcome.

## Web responses start from an observation

The JSON serializer is given the human player's `Observation`, not the full
state. Opponents are represented by names and card counts, and draw events
contain counts only. The game seed is also omitted: deterministic replay makes
the seed sufficient to reconstruct hidden hands, even when the server chose it
randomly. The opaque game id acts as the local session capability and is the
only value persisted in browser storage.

## Human actions use revisions and server action ids

Every returned legal action receives a short id scoped to that game revision.
The browser submits both values. The service checks the revision, resolves the
id against a newly enumerated legal action tuple, then applies the human action
and following bot turns atomically. A double click or stale tab therefore gets
a conflict instead of applying an action to a different state.

## Friend rooms stay single-process and private-by-link

FastAPI serves a same-origin HTML/CSS/JavaScript client and defaults to
`127.0.0.1`. Friend rooms are in-memory, identified by six uppercase letters,
and use secret per-member reconnect tokens. The host alone chooses rules,
seating, bots, and match mode. A member may join as a spectator without using a
playable seat; a spectator sees public observations only and can claim an open
seat between rounds. A room has at most ten playable seats, and a server
restart ends every room.

The browser authenticates the WebSocket with its token as the first message,
then receives per-seat views. HTTP mutations use per-room locks and optimistic
revisions; the engine remains the only authority for legality and hidden cards.
The process includes small IP-based write limits and request/socket bounds for
the tunnel use case. Since room state and sockets are process-local, the
runbook requires one Uvicorn worker. Public matchmaking, accounts, durable
storage, and multi-worker coordination remain intentionally out of scope.

## Browser assets are packaged and work offline

The browser interface has no Node build and loads no CDN resources. Static
HTML, CSS card artwork, and plain JavaScript ship inside `uno.web`, while a
strict same-origin Content Security Policy blocks inline/evaluated scripts and
framing. This keeps local startup to one Python command and avoids a separate
frontend toolchain until the product needs one.

## Browser convenience stays outside the rules engine

The `scripts/uno` launcher starts the browser service on port `0` (requested as
`--port random`), then opens the actual localhost URL Uvicorn reports. It is
installed as `~/.local/bin/uno` in this development environment and follows
the same browser fallback order as `workout`. Choosing the port and opening a
browser are convenience behavior at the shell boundary; the server still binds
only to localhost and the engine remains free of I/O.

The browser smooths presentation without changing engine semantics in two
ways. A playable drawn card is shown in an acknowledgement overlay so the
human explicitly confirms the engine's second atomic action; the session
service never silently plays it. Separately, the browser replays the public
`recent_events` from a successful response as cosmetic card flights through a
fixed overlay. The authoritative final observation remains the source of truth;
bot draws use backs, and the discard visual advances through the played cards
before settling on that final observation. A refresh never replays old events
because GET responses carry an empty `recent_events` list.

# Uno Technical Report

## 1. Delivered System

The repository implements one complete Uno round as an installable Python 3.13
package. It provides:

- a pure immutable rules engine with four independently configurable rule axes;
- infinite and finite deck mechanics with deterministic random behavior;
- player-specific observations that enforce hidden information;
- five reproducible rule-based baseline bots;
- a seat-rotating headless arena with a step cap and throughput metrics;
- a Rich interactive terminal game;
- a responsive local browser game backed by an authoritative FastAPI service;
- console entry points, locked dependencies, lint/format hooks, and tests.

The reinforcement-learning environment and training system are deliberately
outside this project. A downstream project can install this repository and use
the engine API without importing terminal code or a learning framework.

## 2. Package Boundaries

```text
src/uno/engine/   cards, rules, actions, state values, pure transitions
src/uno/bots/     observation-only policies and registry
src/uno/cli/      shared rule flags, arena, interactive terminal client
src/uno/web/      in-memory sessions, safe JSON views, API, packaged browser UI
tests/            engine invariants, bots, CLI, sessions, and HTTP behavior
```

`uno.engine` uses only Python's standard library. The engine performs no I/O
and owns no global mutable state. Rich is imported only by `uno.cli`; FastAPI
and Uvicorn are imported only by `uno.web`.

## 3. Card and Rule Model

`Card` is a frozen value containing `CardType`, an optional printed `Color`, and
an optional number. Wild declarations never mutate cards; the selected color
is stored separately in `GameState.active_color`.

The standard deck constant contains all 108 physical entries:

- one zero per color;
- two copies of 1-9 per color;
- two Skip, Reverse, and Draw Two cards per color;
- four Wild and four Wild Draw Four cards.

There are 54 distinct card values. Sampling the 108-entry tuple makes an
infinite draw follow physical-deck frequencies rather than choosing the 54
values uniformly.

`Rules` is a frozen configuration containing deck source, finite deck count,
stacking rule, WD4 restriction, draw rule, and starting hand size. Presets are
ordinary `Rules` values; CLI overrides use `dataclasses.replace`, so there are
no parallel engines for house and official behavior.

## 4. Immutable State and Determinism

`GameState` contains all information needed for the next transition: hands,
physical piles, public history, active color, turn and direction, draw penalty,
post-draw marker, winner markers, action count, rules, and RNG state. Nested
collections are tuples and the dataclass is frozen.

Random operations follow this sequence:

1. Restore a local `random.Random` from `state.rng_state`.
2. Perform every required sample or shuffle with that local object.
3. Store `rng.getstate()` in the returned state.

No transition reads the module-level random generator. Calling `step` twice on
the same state and action therefore returns equal states and events. Replaying
`(rules, players, seed, actions)` reproduces the complete game.

The arena has separate injected RNG objects for bot tie-breaking. Engine
randomness and policy randomness cannot perturb each other's sequences.

## 5. Setup and Deck Mechanics

`new_game` validates two to ten players and deals round-robin.

For an infinite deck, every deal and draw indexes the deterministic 108-card
composition independently. The draw pile remains empty and observations report
its size as `None`.

For a finite deck, all configured physical decks are shuffled and cards are
popped from the tuple-backed pile. When it empties, discard-minus-top is
shuffled into a replacement pile. If a required draw still cannot be filled,
the engine draws every available card, including zero, then advances.

The physical `discard_pile` is used for finite conservation. Because reshuffling
must shrink that zone, `discard_history` separately retains every public play.
Observations expose the append-only history. This represents both physical
card location and player memory without double-counting cards in invariants.

Opening action cards are resolved before `new_game` returns:

- Skip starts at player 1;
- Reverse changes direction and starts at the last seat;
- Draw Two deals two to player 0 and starts at player 1, with no stack window;
- Wild leaves `active_color=None`, allowing any colored play;
- WD4 is rejected and returned to the finite pile or resampled infinitely.

## 6. Legal Actions and Transition Phases

The public engine surface is:

```python
new_game(rules, num_players, seed) -> GameState
legal_actions(state) -> tuple[Action, ...]
step(state, action) -> tuple[GameState, tuple[Event, ...]]
observe(state, player) -> Observation
is_terminal(state) -> bool
```

Actions are immutable `PlayCard`, `DrawCard`, and `Pass` values. A wild play
includes its declared color, keeping it atomic and the legal action space flat.
Equivalent duplicate cards produce one action because playing either copy has
the same result.

Normal legality checks active color first, then matching number or symbol, with
Wild always matching. Strict WD4 checks the entire hand for an active-color
card. During a penalty, only permitted Draw Two/WD4 stacks and Draw are legal.

Voluntary drawing dispatches by `DrawRule`:

- force-play: draw one; a playable result must be played;
- may-play: draw one; a playable result may be played or passed;
- end-turn: draw one and immediately advance;
- until-playable: draw until the first legal result, then force that card.

For the first two and last modes, a playable draw is added to the hand and
stored as `drawn_card`. This creates a small post-draw phase whose legal plays
refer only to that card. `turn_count` counts each atomic `step`, so Draw then
Play counts twice.

Skip advances two seats. Reverse flips direction and then advances under the
new direction; with two players it also skips the opponent and returns to the
actor. Draw cards accumulate `pending_draw` and record the last pending type
for same-type stacking.

When the outgoing card is a final Draw Two or WD4, `pending_winner` records the
prospective winner. The immediate victim then has exactly one action, Draw, and
the engine sets `winner` only after applying the full available penalty.

## 7. Events and Information Hiding

Transitions return public values for card plays, draw counts, skips, direction
changes, reshuffles, and game end. Draw events contain counts, never card
identities.

`observe(state, player)` includes the player's exact hand, every hand count,
top card, active color, public discard history, direction, pending penalty,
current player, rules, and the finite pile size. It does not include opponent
hands, draw-pile contents, or RNG state. `drawn_card` is exposed only to its
owner. Bots cannot accidentally cheat because their protocol accepts an
`Observation`, not `GameState`.

## 8. Bot and Arena Design

The registry maps stable CLI names to fresh stateless policies. The strategies
use different decision signals: point dumping, attack priority, resource
conservation, suit depth, and uniform random choice. Shared helpers only handle
mechanical tasks such as extracting play actions and selecting a majority
color.

For game index `g`, the arena rotates contender indices by `g mod player_count`
across seats. A win at a seat is mapped back to the original contender, and
duplicate names receive numbered labels. Each game uses `seed + g`; each
contender also receives a separate deterministic policy seed.

An arena round has a 100,000-action safety cap. This matters because drawing is
always a legal strategic choice: an adversarial policy can choose Draw forever,
so mathematical termination cannot be guaranteed in an infinite game.
Unresolved rounds are reported rather than credited to a player.

The arena passes its already-enumerated legal action set to each bot and checks
the returned action. It then uses an internal known-legal transition path to
avoid enumerating the same set a second time. Public callers still use the
fully validating `step` API.

## 9. Browser Architecture

`uno-web` starts Uvicorn on `127.0.0.1:8000` by default and serves a packaged,
same-origin HTML/CSS/JavaScript client. A home menu leads to setup, which can
choose one to nine bots, a rules preset, individual rule overrides, and an
optional seed. There is no Node build or external CDN. `uno-web --port random`
binds an ephemeral localhost port; the installed `uno` launcher opens the
actual URL using the same local browser fallback flow as `workout`.

The server owns an in-memory `_GameSession` containing the immutable engine
state, bot policies, independently seeded bot RNGs, the complete public event
history, and a revision number. A human action is processed as one transaction:

1. Check the opaque game id and client revision.
2. Enumerate the human's current legal actions and resolve the submitted id.
3. Apply the human action through the public engine API.
4. Autoplay bots until seat zero can act again or the round ends.
5. Commit state, RNGs, events, and the next revision together.

Bot RNGs are cloned before the transaction, so a failed bot sequence does not
partially advance the session. A defensive action cap bounds autoplay. The
process-local reentrant lock makes revision checking and commit atomic for the
local single-process server.

The public view is serialized from `observe(state, 0)`. It includes the human
hand, public card counts and the complete event history, top card, active color,
rule configuration, server-enumerated actions, and round status. It excludes
opponent hands,
draw-pile contents, RNG state, and the seed. With deterministic setup, exposing
the seed would reveal hidden cards, so even a generated seed stays server-side.

The HTTP boundary provides create/read/action/delete game routes plus health
and option metadata. Strict request models reject unknown fields and invalid
rule values. Revisions return `409` for stale actions; missing sessions return
`404`; illegal action ids do not advance state. API responses disable caching,
and all responses set content-type, frame, referrer, permissions, opener, and
Content Security Policy headers. The browser persists only the opaque game id
so a refresh can resume while the same server process is alive.

The responsive interface uses stable CSS card dimensions, a full table view,
clickable legal cards, separate Draw and Pass controls, a four-color wild
chooser, opponent card counts, pending-penalty status, a contained toggleable
public event log, rule inspection, restart flows, and explicit
loading/disconnected states. It has illustrated action-card symbols, short
deal/discard animations that advance the visible top card through each played
event, and client-local drag ordering for the human hand.
An unambiguous non-wild card drawn under a forced-play rule is immediately
resolved by the session service; drawn wilds still ask the human for a color.

## 10. Verification

The engine suite covers:

- exact card multiplicities, values, and frozen validation;
- every opening action in both deck modes;
- matching, strict WD4, all stacking modes, and all draw micro-phases;
- Skip/Reverse/draw arithmetic for two, three, and four players;
- finite reshuffle, partial exhaustion, zero-card draws, and conservation;
- ordinary and deferred-penalty wins;
- observation hiding and append-only public history;
- RNG purity, repeated transitions, and full replay equality;
- all 48 rule combinations across three seeded fuzz games.

Bot tests pin each strategy's characteristic choice and run a seeded full game.
CLI tests cover rule override precedence, duplicate labels, seat rotation, and
arena reproducibility. Web tests cover session validation and rollback, hidden
information, HTTP errors and security headers, deterministic public views,
rule overrides, stale revisions, deletion, static assets, and a complete game
through the API. The suite contains 430 passing tests after the UX, animation,
hand-interactivity, event-history, and discard-animation fixes. Ruff lint and
Ruff formatting pass across all Python sources, every configured pre-commit
hook passes, and locked dependency sync succeeds. The wheel and source
distribution build successfully; the wheel was inspected to confirm it
contains the server modules and all packaged HTML, CSS, and JavaScript assets.

The reproducible 5,000-game default-rules benchmark at seed 42 produced:

```text
Random       71 wins   1.42%
Greedy    1,450 wins  29.00%
Aggressive  980 wins  19.60%
Defensive 1,307 wins  26.14%
Color     1,192 wins  23.84%
Average steps: 76.6
Games/minute: 23,735
```

A separate Random-vs-Random run is the lower-bound throughput case because it
voluntarily draws often. After profiling removed duplicate legality enumeration
and discarded RNG seeding, the final 2,000-game run produced 993 and 1,007
wins, averaged 843.3 steps, and ran at 2,466 games/minute with no unresolved
games.

Two actual `uno-play` command runs were driven to completion through the
numbered prompt. The default seed-42 game ended in a human win. The custom
finite/any-stack/strict-WD4 game ended with Color playing its final WD4,
Defensive drawing four, and Color then being declared the winner.

The browser client was exercised in Chromium at 1440 by 1000 and 375 by 812.
The run created a game, validated legal controls, played a card through the
wild-color dialog, waited for bot autoplay, confirmed public events, refreshed
and resumed the session, and captured both layouts. There were no console or
page errors and no document-level horizontal overflow. The mobile hand uses an
intentional horizontal scroll region for fixed-size cards.

## 11. Deliberate Limits

This engine represents a single round, not a scored match. It does not
implement points-to-500, challenge/bluff, 7-0, jump-in, Uno-call penalties,
network multiplayer, or RL adapters. Official card point values are stored as
card data for bot heuristics and a future match wrapper.

Infinite games and finite exhausted stalemates can be prolonged indefinitely
by a policy that refuses playable cards. Batch callers should retain a step cap.
Python's random algorithm is stable for a fixed supported runtime but is not a
cross-language replay format; long-term external replays should store actions
along with seed and package version.

The web service is local infrastructure, not a production room server. Sessions
have no expiry or persistence, the human is always seat zero, and one global
lock coordinates process-local mutations. There is no account identity,
player authorization, rate limiting, cross-worker state, or WebSocket event
stream. Friend hosting should introduce authenticated room membership, a
durable shared session store, per-room synchronization, reconnect ownership,
and real-time fan-out before exposing the bind address publicly. A public
service would additionally need deployment hardening, metrics, moderation, and
abuse controls.

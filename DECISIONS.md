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

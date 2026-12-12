# Open World Simulator

A small offline service for running separate, turn-based worlds. An agent can
propose a move; the engine decides whether it is legal and what actually happened.
There are no model downloads, accounts, external APIs or third-party packages.

## Try it

From the repository root with Python 3.11+ and its standard `sqlite3` module:

```sh
python3 -m simulator demo
python3 -m simulator demo --world breakwater --agent pip
python3 -m unittest -v
```

`demo` always starts in memory. In **Millbrook**, Santa's elf Juniper learns
from Tasha that her brother can't see which end of a toy is the front. This
creates a promise and reveals where to fulfill it. Juniper goes to the workshop,
carves a bird with tactile clues, and later includes the result in a letter to
Santa citing turns #2 and #4. Three people, 14 turns, six cited observations.

**Breakwater Island** uses the same rules with different JSON: Pip learns
that ferry passengers can't read the tide chart, marks the pier, then reports
to the Harbor Council in four turns. Reports are local events, never sent.

## Save, stop and continue

```sh
python3 -m simulator run --steps 2
python3 -m simulator show
python3 -m simulator run
python3 -m simulator run --world breakwater --agent pip
```

On a fresh save, `show` after two turns displays Tasha's lesson, the open
promise and its `heard` event number. The next process resumes there. `run`
takes up to `--steps` moves (default 64) and stops early when the policy has
no next legal move. Finished scenarios don't automatically reset.

`run`, `show` and `serve` share `worlds.sqlite3` in the current directory.
For a separate save use `python3 -m simulator --db another.sqlite3 run`.
Each world has its own clock and turn number. Agents in one world share that
clock, but keep separate locations, needs, memories and event histories.
The last five events are shown alongside durable, per-person memory: `heard`
opens a promise, `helped` records its outcome and `reported` links to the letter.

## Local JSON service

Start with a fresh file: `python3 -m simulator --db api.sqlite3 serve --port 8080`.
In a second terminal:

```sh
base=http://127.0.0.1:8080/worlds
agent=$base/north-pole-millbrook/agents/juniper
curl -s "$base"
curl -s "$agent" | python3 -m json.tool
curl -s "$agent/actions" -H 'Content-Type: application/json' \
  -d '{"id":"first-trip","version":0,"action":{"type":"travel","target":"library"}}'
curl -s "$agent/events/1"
```

`GET /worlds` lists loaded packs. `GET /worlds/{world}/agents/{agent}` returns
the current snapshot, legal `available` moves and the offline policy's
`suggested` move (or `null`). POST exactly one move to that path plus `/actions`
with the snapshot's `version` (world turn, not pack version) and a new `id`
(1–64 letters, digits, `_` or `-`). Read `/events/{turn}` under the same agent
to verify a citation. The service only advances on accepted actions.

The engine rechecks the exact move, permissions, energy, location and prior
evidence inside a SQLite write transaction. One commit saves the world turn,
agent checkpoint and event together. Repeating an accepted command with the
same ID, world and agent returns its original receipt, even after restart.
Different content for that ID, stale versions or unavailable actions return
`409` without advancing the world. Malformed commands return `400`; unknown
worlds, agents and events return `404`. No action can set a mission, grant
permissions, inject a memory or supply a letter's contents.

## Add a world without changing code

1. Copy [the small island pack](worlds/breakwater.json) to `worlds/canal.json`.
   Change its `id` to `canal`, then edit the cast, places and story. IDs use
   lowercase letters, digits and hyphens, start with a letter and are at most
   64 characters. Keep `pip` as the agent ID for the example below.
2. Set a positive integer pack `version`, `minutesPerTurn` (1–1440), a
   `recipient` and a `post` place. Define 1–64 entries each for `places`,
   `agents` and `people`. An agent has a name, mission, starting place and
   action allowlist. Each person has a name, `meetAt`, `lesson`, `request`,
   `helpAt` and `outcome`. All place references must exist.
3. Run `python3 -m simulator demo --world canal --agent pip`. Restart `serve`
   to load new packs. To load only your own directory, put `--worlds PATH`
   **before** the command. Startup rejects duplicate IDs, unknown fields,
   invalid references and unknown actions.
4. Once saved, a world's full definition is pinned. For edits use a new ID or
   a fresh `--db` file; bumping `version` alone does not migrate saved state.

### Where configuration ends

- JSON controls the above data and which of five verbs each agent can use.
  `travel` goes to any other place; `listen` learns once from a local person;
  `help` fulfills that promise at `helpAt`; `report` cites all unreported
  completed work at `post`; `rest` restores energy. Removing required verbs
  can leave an agent unable to finish.
- [The engine](simulator/engine.py) fixes the rules, effects, report format and
  policy: keep promises, prefer nearby conversations, then report. Each
  non-rest move costs one of five energy units. `reportPressure` rises by 10
  per turn up to 100 and resets on reporting. New verbs, costs, routes,
  scheduling, needs or strategies need code. Update [validation](simulator/definitions.py)
  for new configuration fields or verbs.
- This is scripted learning from stored observations, not model training or
  free-form reasoning. Mission text doesn't program the policy. New memory
  models, shared resources or cross-world communication require changes to
  the engine and [storage service](simulator/service.py). There is no
  real-time scheduler, UI, authentication or hosted component. Loopback is
  for trusted local use; world scoping is not an access-control system.
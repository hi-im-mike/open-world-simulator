# Open World Simulator

A small offline service for running separate, turn-based worlds. An agent can
propose a move; the engine decides whether it is legal and what actually happened.
No accounts, model downloads, external APIs or third-party packages are required.

## Windows: download, extract, double-click

1. [Download the Windows-ready source ZIP](https://github.com/hi-im-mike/open-world-simulator/archive/refs/heads/cursor/offline-worlds-c817.zip).
   In File Explorer, right-click it and choose **Extract All**. Open the extracted
   folder containing `README.md`. Don't run files from inside the ZIP.
2. Double-click **`Start Simulator.cmd`** (shown as **Start Simulator** if
   extensions are hidden). You need **either** Docker Desktop with Linux
   containers and current Compose **or** Python 3.11+ with SQLite. No Git,
   administrator shell, Python packages or directory commands are needed.
   If Docker Desktop opens, finish any first-run prompts. The first Docker
   build may need internet; the Python fallback works offline.
3. **Watch Millbrook** opens in **Live** and advances automatically. Use
   **Pause world** / **Resume world** to control Juniper, **Guide** for the
   API catalog, or **Story replay** for the independent 21-turn story.

**Upgrading from the previous ZIP?** Extract into a new folder. Run the new
launcher, not the old shortcut. A running Live instance reopens as-is. For
an older Compose instance the launcher checks its project, service, viewer,
catalog and port mappings before rebuilding with the same volume. It leaves an
older native server alone and uses another port pair (and the same native
launcher save). Use only the new tab. If a container can't be verified,
stop **only** the simulator project in Docker Desktop and retry.

The launcher checks the guide, replay, viewer and API before opening the
browser. Double-click again to reopen a healthy instance (including a native
8081/8080 run). It tries viewer/API pairs **8081/8084**, **18081/18084**,
**28081/28084**, then **38081/38084**, on loopback only. Leave other apps and
forwards running. If the defaults are busy, use the URLs it prints.

**Where is my save?** The launcher prefers local Docker Desktop. Docker keeps
running after the launcher closes; stop the `open-world-simulator` project
in Docker Desktop. Its `open-world-simulator_saves` volume survives a stop or
`docker compose down` (never add `-v` to keep the save). If Docker isn't
available, the launcher tries `py -3`, `python`, then `python3`. In Python
mode **leave the window open** and press **Ctrl+C** there to stop. Its save
is `%LOCALAPPDATA%\OpenWorldSimulator\worlds.sqlite3`, shared across extractions.
Manual Python runs default to `worlds.sqlite3` in the working folder. These
are **separate saves**; switching modes does not import or erase them.

**Didn't open?** Keep the window open and read the error. If needed, install
one prerequisite above, wait for Docker Desktop to show the engine is running,
or free one listed port pair and retry. A failed Compose build or unhealthy
container is reported instead of silently switching saves. For a manual Python
alternative, open PowerShell in the extracted folder and run
`py -3 -m simulator start --port 8084` (add `--viewer-port 18081` and use
`--port 18084` instead if the defaults are busy). The `.cmd` invokes the
included Windows PowerShell script with a process-only execution policy;
it doesn't change system settings. Follow your device policy if scripts are
blocked. Only run code from a trusted download.

## Live and optional local AI

`start` now **writes to the API save automatically**, including an existing
Millbrook save. One server clock advances Juniper, even with no tabs open.
Expect a turn about every five seconds, slower during inference. Pause affects
all tabs, not manual API moves. It discards pending choices; a full server
restart resumes automatically. Stop the server when done: the SQLite event
log grows over time. The Live journal shows 30 recent events and keeps links
to the original promises and latest report. After the first letter Juniper
checks in with everyone again, updates the site and writes further reports.
These are repeat visits about existing requests, not newly invented stories.
Breakwater is not auto-run.

**No setup needed for built-in rules.** For optional local AI:

1. Install and open [Ollama for Windows](https://ollama.com/download/windows)
   version 0.30 or newer. Keep its default local-only settings.
2. Double-click **`Optional - Download Qwen.cmd`**. Type **YES** if you
   want to download about **3.3 GB** once. The manual equivalent is
   `ollama pull qwen3.5:4b`. Neither is needed for ordinary startup.
3. Run **Start Simulator** or return to Live if it's already open.

At the next decision with multiple useful
options, the simulator looks for an installed `qwen3.5:4b`, then `qwen3:1.7b`.
Normal startup never pulls a model. The current turn and journal name the
actual source. A required step like resting uses rules, even with a model.
You can pin either supported tag or disable lookups with `OWS_MODEL`; for
example, after stopping the simulator, run `$env:OWS_MODEL='qwen3:1.7b'` or
`$env:OWS_MODEL='off'` in PowerShell followed by `& '.\Start Simulator.cmd'`
in the extracted folder. Default is `auto`.

The [adapter](simulator/ollama.py) uses `/api/tags` and `/api/chat` at
`127.0.0.1:11434` natively or `host.docker.internal:11434` in Compose. If
Docker Desktop can't reach host Ollama, use native Python or keep the
automatic fallback. Don't bind Ollama to the LAN. Only the current
agent's mission, location, energy, visit counts and short menu are sent
locally (`think: false`, 2,048-token context). An integer index is validated, then the engine rechecks
the selected proposal against the saved version. Missing, busy, invalid or
slow responses use rules. Inference runs off the server thread with a
20-second cold deadline and 12 seconds after success; pause stays available.

Native options: `start --interval 10` sets minimum spacing (1–60 seconds);
`start --replay-only` disables automation and Live controls. Integrated viewer
routes: `GET /live` (current frame), `GET /live/status` (launcher readiness),
and same-origin `POST /live/pause` or `/live/resume` with `X-Simulator: live`.
Standalone `watch` has no Live routes, model or scheduler.

## Manual Docker Desktop on Windows

Use Docker Desktop with Linux containers and a current Compose v2 or newer.
No Windows Python installation is needed. The first build may need internet
to pull `python:3-slim`; the running simulator needs no external services.

1. These manual commands use the default ports. If a native `start` or `watch` is running, press **Ctrl+C** in its terminal
   to free 8081. Stop a separate native `serve` too if switching over. In the
   Cursor Ports panel, release any forwards on **8081** and **8084**. Leave
   unrelated forwards alone. Docker does not use host ports 8080, 8180 or 8090.
2. Start Docker Desktop. In **PowerShell** in this checkout (the directory
   containing `compose.yaml`), run:

   ```powershell
   docker compose up --build -d --wait
   docker compose ps
   Start-Process 'http://127.0.0.1:8081/guide/'
   Start-Process 'http://127.0.0.1:8081/'
   Invoke-RestMethod 'http://127.0.0.1:8084/worlds'
   ```

   The [API catalog](http://127.0.0.1:8084/worlds) lists both worlds. The
   [viewer](http://127.0.0.1:8081/) and [guide](http://127.0.0.1:8081/guide/)
   share port 8081. Only `127.0.0.1` is published on the host. The image
   listens on all interfaces **inside** its container for Docker forwarding;
   do not use `--bind 0.0.0.0` for native runs.
3. The writable API uses `/data/worlds.sqlite3` in the named Compose volume
   `saves`. It starts independently of your native `worlds.sqlite3`: neither
   save is copied or overwritten. Live uses the volume; Story replay is separate.
   Inspect the API save or diagnose startup from the same folder:

   ```powershell
   docker compose exec simulator python -m simulator --db /data/worlds.sqlite3 show
   docker compose logs simulator
   ```

4. `docker compose down` stops both servers **without removing the save**.
   Do not add `-v` unless you intend to delete it. Resume with
   `docker compose up -d --wait`, or rebuild after code or pack changes.
   To switch back to native Python on Windows, run `docker compose down`,
   then `py -3 -m simulator start` (add `--port 8084` if 8080 is taken).

## Try it with native Python

From the repository root with Python 3.11+ and its standard `sqlite3` module:

```sh
python3 -m simulator start
```

Open **[Watch Millbrook](http://127.0.0.1:8081/)** or follow the
[illustrated field guide](http://127.0.0.1:8081/guide/) linked under the
viewer title. Select **Story replay** to press play, step through
turns, change speed or scrub. Select villagers to revisit a conversation. In
Promises and Lessons, follow a turn link to the moment behind an entry. Open
[Juniper's first site](http://127.0.0.1:8081/?turn=3&site=1), compare revisions
at turns 7 and 19, and read [the letter to Santa](http://127.0.0.1:8081/?turn=21&letter=1).

Native `start` runs the [writable JSON API](http://127.0.0.1:8080/worlds) on the
**same** SQLite save as Live. Only `/?replay=1` and `/?turn=…` play a separate
in-memory engine run. Use `--port` and `--viewer-port` after `start` to change
ports. Stop both with Ctrl-C. If you have a pinned v1 save from before site
support, use `python3 -m simulator --db v2.sqlite3 start` to preserve it.

For a terminal-only run:

```sh
python3 -m simulator demo
python3 -m simulator demo --no-sites
python3 -m simulator demo --world breakwater --agent pip
python3 -m unittest -v
```

`demo` always starts in memory. In **Millbrook**, Santa's elf Juniper learns
from Tasha that her brother can't see which end of a toy is the front. This
creates a promise and reveals where to fulfill it. Juniper goes to the workshop,
carves a bird with tactile clues, and later includes the result in a letter to
Santa citing turns #2 and #5. Three people, 21 turns, six cited observations.
`--no-sites` retains the original 14-turn outing.

**Breakwater Island** uses the same rules with different JSON: Pip learns
that ferry passengers can't read the tide chart, marks the pier, then reports
to the Harbor Council in four turns. Reports are local events, never sent.

## Run or reuse just one feature

**Replay only.** `python3 -m simulator watch` serves the read-only player,
without the API. `watch --no-sites` omits publishing and its controls.
`python3 -m simulator watch --world breakwater --agent pip` uses a plain
location directory for Pip instead of the illustrated Millbrook map.
`python3 -m simulator --db worlds.sqlite3 watch` opens a saved run read-only,
loads its pinned pack and receipts, then closes SQLite. Restart to refresh;
recordings can contain 0–512 world turns. Saved runs keep their own permissions.

- [Replay adapter](simulator/replay.py): `recording(world, agent, database=...)`
  returns `total` and `frame(turn)`. The request `GET /replay/3` reconstructs
  only that agent's first three world turns. No future observations or latest
  checkpoint are sent. Total duration and the public cast/places are known;
  seeking ahead is intentionally allowed.
- [Player](simulator/web/player.js): an independent browser module with no
  simulator, DOM, art or site dependencies. `player(read, draw, onError)` takes
  an async `read(turn, signal)` returning `{turn, total, ...yourData}` and
  `draw(frame, playing, speed)`. Call `seek(0)`, `toggle()`, `pause()`,
  `step(1)` or `faster()`. Example for a different story:

  ```js
  import {player} from "./simulator/web/player.js";
  const scenes = ["Dock", "Ferry", "Lighthouse"];
  const story = player(async turn => ({turn, total: 2, place: scenes[turn]}),
                       frame => console.log(frame.place), console.error);
  await story.seek(0);
  story.toggle();
  ```

  The [journal UI](simulator/web/watch.js) uses the richer simulator frames
  (see `/replay/0` and `/replay/3`) and [Millbrook art](simulator/web/millbrook.js).
  Replace the scene's `draw(frame, speed)`, `portrait(id, name)` and `subtitle`
  for custom art. No artwork or frontend code participates in the rules.

**Site builder only.** Add `publish` to an agent's actions in a fresh pack.
No server or player is required. [The builder](simulator/sites.py) offers
`choices(memory, previous_site_or_None)` from per-person `heard` and `helped`
turns. The engine authorizes the exact proposal, including all source turns,
then calls `build(author, people, memory, action)` to freeze a declarative
page. Example: choose `Field notes` from `available` to show `lesson` text,
or select `Promises board` for open `request` and completed `outcome` entries.
The offline policy chooses the latter. One site per world/agent; an update
costs a turn and energy and requires new work. Turn 5 changes the promise,
but the board still shows its old version until Juniper revises it at turn 7.

**Sandbox only.** No simulator, API, viewer or build step is required:

```sh
python3 -m simulator.preview < examples/harbor-page.json > harbor.html
```

Open the generated local file. [The renderer](simulator/preview.py) also
provides `standalone(page)` for a self-contained document and `render(page)`
for use **only** as `srcdoc` of an iframe with `sandbox=""`. Input:
[`{title, author, theme, sections: [{heading, items: [{name, text, source}]}]}`](examples/harbor-page.json).
Text fields are 1–500 characters, `theme` is `pine` or `berry`, `source` is a
positive turn, with 1–4 sections and 1–64 items per section. Other fields
are rejected. Standalone input is not proof of provenance: the engine checks
evidence for agent actions. Text is escaped, never evaluated. Previews have
no script permissions, same-origin access, forms, remote assets or network
access. There is no hosting, arbitrary HTML/CSS or outbound publishing.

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

For a separate native exercise with a fresh file:
`python3 -m simulator --db api.sqlite3 serve --port 8092`.
In a second terminal:

```sh
base=http://127.0.0.1:8092/worlds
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

- JSON controls the above data and which of six verbs each agent can use.
  `travel` goes to any other place; `listen` learns once from a local person
  and allows one follow-up per round after all first promises are reported;
  `help` fulfills that promise at `helpAt`; `report` cites all unreported
  completed work at `post`; `rest` restores energy; optional `publish`
  creates or revises the agent's local page. Removing required verbs
  can leave an agent unable to finish.
- [The engine](simulator/engine.py) fixes the rules, effects, report format and
  policy: keep promises, prefer nearby conversations, then report. Each
  non-rest move costs one of five energy units. `reportPressure` rises by 10
  per turn up to 100 and resets on reporting. New verbs, costs, routes,
  scheduling, needs or strategies need code. Update [validation](simulator/definitions.py)
  for new configuration fields or verbs.
- Live policy and scheduling are in [live.py](simulator/live.py). A model can
  choose a useful destination or site format but cannot rewrite rules, author
  arbitrary content or train itself. New memory
  models, shared resources or cross-world communication require changes to
  the engine and [storage service](simulator/service.py). There is no
  authentication or hosted component. Loopback is
  for trusted local use; world scoping is not an access-control system.
# Open World Simulator

A small offline service for running separate, turn-based worlds. An agent can
propose a move; the engine decides whether it is legal and what actually happened.
No accounts, model downloads, external APIs or third-party packages are required.

**Run Atlas away from home:** [Initialize or import a private Azure Blob save](AZURE.md),
then [deploy the public spectator view and Cloudflare-protected controls](cloudflare/README.md).
This optional profile runs without a persistent disk. It does not change or
upload your offline saves unless you explicitly import one.

## Windows: download, extract, double-click

1. [Download the Windows-ready source ZIP](https://github.com/hi-im-mike/open-world-simulator/archive/refs/heads/cursor/millbrook-atlas-9b4b.zip).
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

## Millbrook Atlas: expeditions and God Mode

`millbrook-atlas` is a separate save in the same database. It starts four explorers
in an original Three.js voxel landscape. No game installation or external assets
are needed. **Live changes the save even if you close the browser.** To run it:

```sh
python3 -m simulator start --world millbrook-atlas --interval 2
```

Or, from PowerShell in the extracted folder, use a separate Compose project and ports
so an existing Millbrook can keep running:

```powershell
$env:OWS_WORLD = 'millbrook-atlas'
$env:OWS_VIEWER_PORT = '38081'
$env:OWS_API_PORT = '38084'
docker compose -p millbrook-atlas up --build -d --wait
Start-Process 'http://127.0.0.1:38081/'
```

Use `docker compose -p millbrook-atlas down` to stop this instance while keeping its
volume. With no instance running you can also set `OWS_WORLD` and use the Windows
launcher. It reopens an existing Live instance even if you change `OWS_WORLD`.

**Try it.** Open **Globe**, orbit the planet and select a marker, or use the region
directory. Select an agent to follow them across regions and inspect their journal,
inventory, bonds and surveys. **Region** shows hidden reserves, prices and exchange
listings. **Gods** shows petitions, active offers and the chronicle. Enable **Pause
on offer** to stop the clock at a reply, choose **Override offer**, set a quantity,
unit price, color and message, then resume to let the agent respond. Turn off the
checkbox to return to automatic play. **Architect** also lets you seed materials, change
weather or terrain, found a settlement, and build or remove blocks. Under **Sculpt
blocks**, select a cell on the 3D pad or enter coordinates, then confirm the edit.
Each region has a 9 × 7 editable pad, five blocks high. Choose **2D** for a lighter map.

**Inspect the world.** Hover over an explorer or a roster entry for their last
public thought, or their latest action if no thought is recorded. Tap an agent
for the journal. Hover over a building, boat, beacon or stack, then click or tap
for its visitor book, materials and stored goods. **Region → Landmarks** offers
the same details by keyboard. Remote deliveries do not count as visits.

**Library and wishing well.** Select either object from the dashboard, Millbrook's
landmarks, or `?landmark=library` and `?landmark=well`. After mapping the world,
explorers travel home over real routes, publish one guide based on their own
survey, and leave one gold if they can afford it. Recorded stock is historical.
Other explorers at home can study up to three guides. Reading adds a report
and informs model choices and offline inspection preferences; it doesn't reveal
an entire region or bypass fieldwork. The first eligible reader still exploring
receives that guide's deposited coin, at most once per reader. Each object holds
up to 24 entries, including the history of fulfilled wishes.

**Live dashboard.** Open **Dashboard** (`?dashboard=1`) on either site for
each explorer's location, energy, gold, mood, surveys and active project.
The five most frequent actions in the last 500 **world turns** show counts
and their latest example. Ties favor more recent events. Rest, waiting,
new arrivals, council decisions, expiry and owner actions don't count.

**Town life.** `?dashboard=life` shows personal plans, progress, drives,
recent memories, partnerships, loans and venues. After the expedition, the
live clock opens a chapter when everyone is settled. The first twelve
infrastructure proposals belong to the tour; chapters reopen vacant sites.
Each resident can pursue up to three sequential goals per chapter, then rest.
Nano proposes original titles, purposes, partners and ordered combinations of
up to four supported capabilities. Rules validate the proposal and provide an
offline alternative. Invitations can be refused or wages renegotiated. Loans
are due next chapter; missed payments damage trust. Workshops and gatherings
can become two-chapter venues, optionally splitting fees between their founders.
The engine measures completion by recorded steps, not by evaluating prose.

Owner **Rules → Autonomy** sets the cadence (manual, hourly, every six hours
by default or daily), goals per chapter, permissions and an immediate start.
Pausing the clock stops automatic starts. A restart never replays missed
chapters in bulk. Wage proposals require explicit owner approval. Settings and
start signals are recorded events; replay never checks the current time.

**Millbrook field missions.** The fresh Atlas save opts in with an initial
`start_missions` architect event. Existing recordings and other worlds do
not opt in. Follow [Goals](https://atlas.mikegulik.com/?dashboard=life) for
Juniper's charter and each resident's field notes. Their first tour records
travel costs and observed resources. After 24/24, each chapter they can
revisit a location, run a trial and volunteer for someone else's test or
decline. Effects count only when used: route energy saved, energy restored,
gold from actual guild sales, new stock information or changes to joyful mood.
The next chapter distinguishes unused trials from unsuccessful tests,
requires a change after either, and tests successful ideas elsewhere. The
latest four results stay on each card. Juniper tracks benefits with different
partners across chapters; repeated observations are evidence, not certainty.

**Millbrook sandbox.** A fresh Millbrook Atlas with missions may opt in via
the recorded `start_sandbox` event. [Town life](https://atlas.mikegulik.com/?dashboard=town)
tracks eight households, evolving food, warmth, repair, travel and company
scores, their average wellbeing, overdue work and the fraction served by the
deadline. Requests can be claimed, passed over or reassigned; delivery
requires reaching the household with the right supplies. Storms can damage a roof or close
a ferry until repaired. Severe weather increases travel hours and energy.
Journeys accrue simulated time; traffic justifies shortcuts, and actual trips
credit time saved only once. Proposals show up to three relevant options with
stock costs and estimates. Shelter → waystation → inn upgrades replace the
prior tier. Festival halls and lighthouses require multiple suppliers and
several simulated days; household use, gains and ratings are recorded.

After the survey, `organize_supply` records the transition to standing routes;
older journal entries retain their original rules. Two food or warmth deliveries
in one region within 16 watches qualify a depot. Each costs two pine and
ships at most two meals or pine per watch along connected, surveyed routes,
holding up to three units. Each local use spends one unit for +32 points.
Depots leave open requests to explorers, who can collect stock locally and
chain another job in the same or an adjacent region before returning.
The steward projects these services before posting advance requests.

New deliveries get a rating after four watches. One star is added to the
base star for each watch where the score would have been below 45 without
the delivery's gain, holding other services fixed. A recurring request ends
credit and each late watch costs one star (minimum one). Earlier ratings
aren't mixed into this average. New route proposals use only the last eight
watches of traffic; ferry manifests still show lifetime use.

Each explorer renews goals independently. Their last six plans (fewer if
choices are limited) require a different primary effect or partner, even if
steps are reordered. Idle periods show a countdown, not simulated walks.
A watch advances after three simulated days or 20 active minutes at 1×,
whichever comes first. Pauses never queue missed watches. The owner can
adjust town rules or revert to chapters after construction and damage clear.
At **Computer**, preview Mei's Request Board and Mr. Okafor's Route Planner.
These are built-in, rules-only apps (one site slot per author), usable by
explorers without public release or extra model calls. Publish or withdraw
each version independently to control its read-only view and `/sites/` link.
Static paid commissions still require separate approval. No form submitted
by a spectator can claim work, move an explorer or change a route.

**Newsstand.** [Computer](https://atlas.mikegulik.com/?dashboard=computer)
searches the shared edition by topic, publisher or headline and filters by
resident favorites. At home, each resident can choose one free reading or
skip it per tour/chapter. The latest two readings can unlock a trial method
or expand the candidate locations. See the cited original in the journal
and on inspired trials. The live clock checks fixed HTTPS feeds from
Reasons to be Cheerful and Good News Network after six hours. It keeps
up to eight classified headlines per publisher, retaining the last good
items on errors. No article bodies, arbitrary URLs or redirects. Nano sees
only publisher, trusted topic and possible effect in the usual metered
choice, never feed prose. Fetching, searching and replay use no inference.
Reading does not grant website publication rights.

**Daily analytics.** `?dashboard=analytics` starts with all-time totals and
compares subsequent snapshots taken at 6 PM New York time, including during
pauses. A missed cutoff is captured on the next start. The Azure profile keeps
two aggregate snapshots at `v1/analytics.json`; local-only sessions start with
a fresh baseline. No extra inference calls, raw command text or mail.

**Town computer.** At home, a resident can choose a completed goal as a
website brief or keep their gold. Each commission costs 20 gold paid to
the treasury, at most one per chapter and two per resident for life. Declining
or withdrawing a site doesn't refund the gold or the slot. The site editor
uses the same metered Nano deployment with just the brief. It writes text and
chooses a theme; a static template renders the page. Residents have no shell,
GitHub account or direct internet access. Rules can prepare a proof offline.

Review proofs at the [owner's desk](https://world.mikegulik.com/?dashboard=computer).
Only **Approve & publish** adds an edition to the
[reading room](https://atlas.mikegulik.com/sites/) and `/sites/catalog.json`.
Spectators can see that a commission happened, but not the proof. Disable
new commissions under **Rules → Autonomy**. The local viewer assumes a trusted
owner on localhost; keep it private.

For a separate public GitHub Pages mirror, download the
[starter ZIP](https://world.mikegulik.com/computer/kit.zip), extract it at the
root of a new repository and follow its [instructions](simulator/press/README.md).
The workflow rebuilds from the approved catalog, not from a private save.
Withdrawing an edition removes it from Atlas immediately, but doesn't erase
copies, and a mirror only updates on its next successful build.

**Transactions.** Open `?dashboard=transactions` on either site for peer
purchases (buyer pays the listed total including freight), gifts, well grants
and owner transfers over the last 500 world turns. The owner can move 1–9,999
whole gold or material units between explorers, subject to the sender's
available balance. A transfer takes one turn even while paused. It preserves
material colors and doesn't create money or manufacture friendship.

After finishing a tour and returning home, explorers with at least 240 gold
can make one gift decision. They can keep their savings (the offline default)
or offer up to 25 gold or one spare material to a non-rival with less than half
their balance. Voluntary gifts build trust and warmth. Spectators cannot send
anything, and visitors have no wallet of their own.

**Rules & configuration (owner).** Open `?dashboard=config` to see the current
rules, recipes and divine roles, or edit a public name, role, goal or ambition.
The permanent ID keeps history, inventory and relationships intact. Becoming
a settler or inventor grants the required skills; learned building skills stay
with the explorer. Edits don't restart completed surveys. Select **+ Add explorer**
to start another expedition from Millbrook with 120 gold (up to 12 explorers
via the live editor). Adding or editing costs one world turn even if paused.
New explorers can trigger further paid decisions. Profiles are public game
data, not a place to store credentials or personal information.

**Relationships and feelings.** An explorer's profile shows their current mood,
its cause and intensity. Intensity falls four points per world turn until calm;
strong feelings can outlast routine events. **Bonds** shows trust, warmth (both
start at 50/100) and three recent memories per peer, from this explorer's
perspective. Sharing tips, trading and finishing projects build ties. Competing
for the last of a deposit or failing a project can strain them. Moods and bonds
guide whom to tell or buy from, and cautious explorers prefer lower-energy
routes. They influence existing model choices without extra inference calls.

Owners can select **Manage relationship** or **Architect → Relationships** to
host a feast, mediate or start a rivalry. Both explorers remember the event.
A feast, mediation or completing a project together ends a rivalry. Unlike a
whisper, a gathering is public and spends one world turn even when paused.

**Private whispers (owner).** Open **Gods → Private whispers**, or select an
explorer and choose **Whisper**. Speak directly as the Architect, through Gaia,
Aurum, Vulcan, Chronos or Fortuna, or as a Ghost (an idea with no sender).
One suggestion can wait per explorer. Send or withdraw it without advancing the
world clock. The next model-backed choice can take that advice or ignore it;
forced actions and council replies skip it. A settled explorer can decide to
stay or revisit a region. Check the private status for the outcome or a rules
fallback. Unlike a public offer override, a whisper never goes to the spectator
feed. Messages are saved privately and shared with the configured model, so
don't put credentials or sensitive information in them.

**Projects.** After turn 48, explorers can propose work in discovered regions
when the group has the supplies and a builder. The designer picks fittings and
colors; a publisher opens a shareable in-world supply page (`?project=<proposal turn>`).
Other agents ship actual inventory to the Community Pantry. The builder must
collect the order and travel to the site. Unfinished orders expire and refund
the original color lots. Ferries add one-energy routes, mills double local pine
regrowth, and exchanges raise local guild payouts by two gold from the treasury.
Explorers can use ferries during exploration or project travel. Select a ferry
or its project page for the crossing count and last five trips in either direction.
The board runs one project at a time, up to 12 proposals on the initial tour. Pages are
read-only for humans and never execute generated code or solicit real resources.

**What drives it.** The seeded globe has 24 connected regions in six biomes, with
detailed terrain generated only for the current region. Travel takes a turn and costs
energy based on the route and weather. Juniper charts, Mei trades, Okafor builds
beacons and Tasha establishes settlements. Their own surveys, rumors, inventories
and ambitions guide their choices. They finish fieldwork once per region, then rest
until new information arrives. Seeding a new deposit reopens completed fieldwork.

Gaia and Aurum offer bounded conservation and commercial terms. With optional Ollama,
the petitioned god and the explorers select from legal menus; offline, rules choose.
Vulcan's recipes, Chronos's seasons and pine renewal, and Fortuna's new mineral
discoveries are deterministic. The council is event-driven, not five always-running
models. A quote reserves nothing: the engine checks the current stock, price, color,
offer ID, funds and world version at acceptance. Trading uses a funded guild and
peer consignments with freight. Crafting consumes inventory; the chosen color goes
into the saved lamp design and optional Sculta mesh.

**Extend it.** Start with `--persona examples/atlas-courier.json` before `start` to
add Rowan. Atlas personas specify `ambition` (`discover`, `prosper`, `invent` or
`settle`), `travel` and `rest`, and no village task skills. `place` permits blocks
and pioneer settlements; inventors need `create` and `place`. Copy the
[pack](worlds/millbrook-atlas.json) under a **new ID** and change `atlasSeed` for
another planet. `GET /worlds/millbrook-atlas/agents/juniper` provides the scoped
`expedition` observation and exact `available` actions. The local viewer is an
omniscient controller, not a privacy boundary: keep it and the API on loopback.

**Replay** in Live is a separate 512-turn sample. For your actual native history,
run `python3 -m simulator --db worlds.sqlite3 watch --world millbrook-atlas --port 8091`.
Saved Atlas replay includes all agents, joins and Architect interventions, including
those made while paused. It verifies the log and uses checkpoints every 100 turns.

## Living Millbrook: a village of agents

`living-millbrook` is an opt-in world where every villager is an agent with its own goal,
skills, location, energy and journal. They share one clock, open requests and the things they
build. Juniper, Tasha, Mr. Okafor and Mei are the starting roster, not a limit.

```sh
python3 -m simulator start --world living-millbrook
python3 -m simulator --persona examples/courier.json start --world living-millbrook
```

On Windows, set `$env:OWS_WORLD='living-millbrook'` (and optionally
`$env:OWS_PERSONAS='examples/courier.json'`) in PowerShell, then run `& '.\Start Simulator.cmd'`.
In Docker, pass the same variables to `docker compose up --build -d --wait`. All worlds share
one save; the original Millbrook and its replay are unchanged.

**What happens.** Mei asks for an evening pickup shelf. Mr. Okafor claims the build, designs a
shelf at his workshop, carries it to the library, places it and tells Mei. Mei stocks it, Tasha
collects a parcel and Juniper writes home once. That opens Okafor's repair table and Tasha's
tactile bird. When every request is done, everyone waits for news and the clock stops: no repeat
visits, letters or board updates until something new happens.

### Add a persona without code

Copy [examples/courier.json](examples/courier.json), change the `id`, and start with
`--persona path/to/file.json` (repeatable) or `OWS_PERSONAS` (comma-separated):

```json
{
  "world": "living-millbrook",
  "id": "rowan",
  "name": "Rowan Birch",
  "role": "Evening courier",
  "goal": "Get parcels and letters where they need to go after dark.",
  "start": "postbox",
  "skills": ["collect", "stock", "light"],
  "actions": ["travel", "rest", "request", "claim"],
  "modify_world": ["use"],
  "requests": ["lantern-post"],
  "color": "#3f7f7a"
}
```

| Field | Meaning |
| --- | --- |
| `skills` | Steps the persona can claim: `build`, `report`, `arrange`, `remove`, or an object verb (`stock`, `collect`, `repair`, `light`, `play`, `sit`, `read`) |
| `actions` | Base verbs: `travel`, `rest`, `request`, `claim`, `report`, `publish` |
| `modify_world` | Object operations: `create`, `place`, `move`, `rotate`, `use`, `remove` |
| `requests` | Needs from the world pack this persona asks for, optionally `{"need": ..., "after": ...}` |
| `avatar`, `color` | Optional. `avatar` reuses a bundled portrait (`juniper`, `tasha`, `okafor`, `mei`); otherwise the viewer draws an initial in `color` |

Startup checks that each skill has the verbs it needs (a builder needs `claim`, `create` and
`place`) and names the missing one. A new persona joins as a world event at the current turn,
so replay never shows it early and a restart never adds it twice. Reusing an `id` with a
different profile is refused rather than overwriting saved state. The viewer, scheduler and
task routing read the roster, so a persona that uses existing abilities needs no Python,
JavaScript or artwork. New needs (requests) go in a new world pack; new verbs need code.

### The `modify_world` tool

Agents change the shared world only through `modify_world`, and the engine rechecks every call
against current state inside the save's write transaction:

| Operation | Checks |
| --- | --- |
| `create` | Claimed build step, at a crafting place, a valid design for the request's function |
| `place` | Carrying it, inside the plot, no overlap, current object `revision` |
| `move`, `rotate` | At its place, permission, fits, current `revision` (rotation in 15° steps) |
| `use` | At its place, the verb is one the object's function supports and the agent knows; a shelf can't be collected from when empty |
| `remove` | At its place, permission, current `revision` |

A **design** is data, not code: a name and 1–24 parts (box, cylinder, cone or sphere) with
sizes in metres, centres, an optional turn about one axis, `#rrggbb` colours and up to 6 cuts
that carve the solids they overlap. Each function has a size limit, every solid must touch
another, and cuts count triple toward a complexity budget. Designs are normalized to stand on
the ground and identified by a content hash. The object's function comes from the request, so a
mesh can't give itself abilities.

With [Ollama](#live-and-optional-local-ai), the maker invents the design from the request
using a JSON schema. A rejected design, or a Sculta error, goes back to the model as feedback
(three attempts), then a rules designer takes over. Design runs off the server thread on a
bounded number of benches (`start --benches`, default 1), so other agents keep moving.

[Sculta](https://github.com/wrong-nebula/sculta) turns each design into a GLB, cached by hash
next to the save (`--meshes` to move it). It runs as a separate program with a time limit,
output limit and, for the native binary on Linux, a memory limit. The Docker image downloads
the pinned, checksum-verified v0.4.6 release. Natively, put `sculta` or `forma` on `PATH` or set
`OWS_SCULTA`. Without it, objects keep their designs and the viewer draws the parts directly.
Sculta is GPL-3.0-or-later and is not part of this repository.

### Watching and scheduling

The viewer shows the village in 3D (drag to orbit, scroll to zoom) or as a map (**Map view**,
`?view=2d`, or automatically without WebGL). Select a villager, in the scene or the roster
below it, to follow their journal, tasks and messages (`?agent=okafor`). Each card shows role,
place and current activity or what they're waiting for. Three.js is bundled locally in
[simulator/web/vendor/three.js](simulator/web/vendor/three.js) (MIT); rebuild it with
`npm install && npm run build` in [tools/three](tools/three).

Each turn, the scheduler gives the next ready agent after the last actor one action, so every
ready agent acts once per round however large the roster. Agents with nothing to do, or a design
still in progress, are skipped. One local model decision runs at a time and a decision made for
an older turn is discarded. `run --world living-millbrook` advances with rules only;
`show --world living-millbrook --agent mei` prints a frame.

The API adds `GET /worlds/living-millbrook/village` (shared state, no journals). An agent's
snapshot lists purposeful `available` moves and why it is `waiting`; any legal action can be
posted, for example
`{"type": "modify_world", "op": "rotate", "object": "o1", "revision": 2, "rotation": 90}`.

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

   The [API catalog](http://127.0.0.1:8084/worlds) lists every world. The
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
non-Atlas recordings can contain 0–512 world turns. Saved runs keep their own permissions.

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
  arbitrary content or train itself. Village packs (`"format": "village"`) add
  shared requests, objects and a configurable roster; their rules are in
  [village.py](simulator/village.py). New memory models, verbs or cross-world
  communication require changes to the engine and
  [storage service](simulator/service.py). There is no
  authentication or hosted component. Loopback is
  for trusted local use; world scoping is not an access-control system.
"""SQLite-backed simulator shared by the CLI and loopback HTTP service."""

from contextlib import closing, contextmanager
import json
from pathlib import Path
import re
import sqlite3

from . import engine
from .blob import Journal, StorageError
from .definitions import DEFAULT_WORLDS, load_worlds, validate_persona


SCHEMA = """
PRAGMA foreign_keys = ON;
CREATE TABLE IF NOT EXISTS worlds (
    world TEXT PRIMARY KEY, definition TEXT NOT NULL, turn INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS agents (
    world TEXT REFERENCES worlds, agent TEXT, state TEXT NOT NULL,
    PRIMARY KEY (world, agent)
);
CREATE TABLE IF NOT EXISTS events (
    world TEXT, agent TEXT, turn INTEGER, action_id TEXT NOT NULL,
    request TEXT NOT NULL, receipt TEXT NOT NULL,
    PRIMARY KEY (world, turn),
    UNIQUE (world, agent, action_id),
    FOREIGN KEY (world, agent) REFERENCES agents
);
CREATE TABLE IF NOT EXISTS shared (
    world TEXT PRIMARY KEY REFERENCES worlds, state TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS roster (
    world TEXT REFERENCES worlds, agent TEXT, profile TEXT NOT NULL, joined INTEGER NOT NULL,
    PRIMARY KEY (world, agent)
);
"""


class NotFound(LookupError):
    pass


class Service:
    meshes = None  # optional Meshes; new designs are queued for a GLB after their commit

    def __init__(self, database, directory=DEFAULT_WORLDS, *, allow_sites=True, blobs=None, import_db=None):
        if (blobs or import_db) and database != ":memory:":
            raise ValueError("Cloud saves use in-memory SQLite only")
        self.journal = None
        self._worlds = load_worlds(directory)
        if not allow_sites:
            for pack in self._worlds.values():
                for profile in pack["agents"].values():
                    if "publish" in profile["actions"]:
                        profile["actions"].remove("publish")
                        if not profile["actions"]:
                            raise ValueError("cannot disable an agent's only action")
        self.db = sqlite3.connect(database)
        try:
            if import_db:
                uri = Path(import_db).resolve().as_uri() + "?mode=ro"
                with closing(sqlite3.connect(uri, uri=True)) as source:
                    if not source.execute("SELECT 1 FROM worlds LIMIT 1").fetchone():
                        raise ValueError("Not a simulator save")
                    source.backup(self.db)
            if blobs:
                journal = Journal(blobs)
                rows = journal.restore(self.db)
            self.db.executescript(SCHEMA)
            with self.db:
                self.db.execute("BEGIN IMMEDIATE")
                for key, world in self._worlds.items():
                    self._seed(key, world)
            if blobs:
                for row in rows:
                    self._restore_event(row)
                self.journal = journal
        except Exception:
            self.close()
            raise

    def close(self):
        self.db.close()

    def _restore_event(self, row):
        try:
            command, expected = json.loads(row)
            world, agent = expected["world"], expected["agent"]
            if "whisperRevision" in expected:
                if self.whisper(world, command) != expected:
                    raise ValueError
                return
            if expected["version"] != self.turn(world) + 1:
                raise ValueError
            if command["action"].get("type") == "join":
                actual = self.join(world, agent, command["action"]["profile"])
            else:
                architect = command.pop("architect", False)
                if architect:
                    command["id"] = command["id"].removeprefix("architect:")
                actual = self.act(world, agent, command, decision=expected.get("decision"), architect=architect)
            if actual != expected:
                raise ValueError
        except (ValueError, LookupError, TypeError, AttributeError, engine.Refused) as exc:
            raise StorageError("Azure event journal does not match this simulator") from exc

    @contextmanager
    def _write(self):
        if self.journal:
            self.journal.prepare(self.db)
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            yield
        if self.journal:
            self.journal.failed = False  # both the append and the SQLite commit succeeded

    def _record(self, command, receipt):
        self.db.execute("INSERT INTO events VALUES (?, ?, ?, ?, ?, ?)",
                        (receipt["world"], receipt["agent"], receipt["version"], command["id"],
                         json.dumps(command, sort_keys=True), json.dumps(receipt)))
        if self.journal:
            self.journal.append(self.db, command, receipt)

    def _seed(self, key, world):
        definition = json.dumps(world, sort_keys=True)
        row = self.db.execute("SELECT definition FROM worlds WHERE world=?", (key,)).fetchone()
        if row:
            if row[0] != definition:
                raise ValueError(f"{key} changed; use a new world id or a fresh database")
            if "atlasSeed" in world:
                _, _, _, shared, _ = self._village(key)
                a = shared["atlas"]
                if "landmarks" not in a or any("bonds" not in p for p in a["people"].values()):
                    # Rebuild derived memories and ferry manifests from accepted
                    # moves, not present-day positions or private owner mail.
                    from .replay import VillageReplay
                    history = VillageReplay(self.db, key)
                    past = history.frame(history.total)["atlas"]
                    a["landmarks"] = past.get("landmarks", {})
                    for agent, p in a["people"].items():
                        for field in ("bonds", "mood"):
                            p[field] = past["people"][agent][field]
                    self.db.execute("UPDATE shared SET state=? WHERE world=?", (json.dumps(shared), key))
            return
        self.db.execute("INSERT INTO worlds(world, definition) VALUES (?, ?)", (key, definition))
        if self.is_village(key):
            from . import village
            self.db.execute("INSERT INTO shared VALUES (?, ?)", (key, json.dumps(village.initial_shared(world))))
            for agent, profile in world["agents"].items():
                self.db.execute("INSERT INTO agents VALUES (?, ?, ?)",
                                (key, agent, json.dumps(village.initial_state(profile))))
                self.db.execute("INSERT INTO roster VALUES (?, ?, ?, 0)", (key, agent, json.dumps(profile)))
            return
        for agent, profile in world["agents"].items():
            state = json.dumps(engine.initial_state(profile))
            self.db.execute("INSERT INTO agents VALUES (?, ?, ?)", (key, agent, state))

    def is_village(self, world):
        return self._worlds.get(world, {}).get("format") == "village"

    def pack(self, world):
        return self._worlds[world]

    def catalog(self):
        out = []
        for key, world in self._worlds.items():
            entry = {"id": key, "name": world["name"], "version": world["version"],
                     "agents": list(world["agents"])}
            if self.is_village(key):
                entry["format"] = "village"
                entry["agents"] = list(self.roster(key)[0])
            out.append(entry)
        return out

    def turn(self, world):
        return self.db.execute("SELECT turn FROM worlds WHERE world=?", (world,)).fetchone()[0]

    def _checkpoint(self, world, agent):
        if world not in self._worlds:
            raise NotFound("unknown world or agent")
        if not self.is_village(world) and agent not in self._worlds[world]["agents"]:
            raise NotFound("unknown world or agent")
        row = self.db.execute(
            "SELECT turn, state FROM worlds JOIN agents USING(world) WHERE world=? AND agent=?",
            (world, agent),
        ).fetchone()
        if not row:
            raise NotFound("unknown world or agent")
        turn, state = row
        return turn, json.loads(state)

    # ---- village storage -----------------------------------------------------------------

    def roster(self, world):
        """Agents in join order, with the world turn each joined."""
        rows = self.db.execute(
            "SELECT agent, profile, joined FROM roster WHERE world=? ORDER BY joined, rowid", (world,)
        ).fetchall()
        return {a: json.loads(p) for a, p, _ in rows}, {a: j for a, _, j in rows}

    def _village(self, world):
        turn = self.turn(world)
        roster, joined = self.roster(world)
        shared = json.loads(self.db.execute("SELECT state FROM shared WHERE world=?", (world,)).fetchone()[0])
        states = {a: json.loads(s) for a, s in self.db.execute(
            "SELECT agent, state FROM agents WHERE world=?", (world,))}
        return turn, roster, joined, shared, states

    def _moments(self, world, turns):
        if not turns:
            return {}
        marks = ",".join("?" * len(turns))
        rows = self.db.execute(f"SELECT turn, receipt FROM events WHERE world=? AND turn IN ({marks})",
                               (world, *sorted(turns))).fetchall()
        return {turn: json.loads(receipt) for turn, receipt in rows}

    def village_data(self, world, *, history=30):
        """One consistent read of a village: state, recent journals and the moments they cite."""
        with self.db:
            self.db.execute("BEGIN")
            turn, roster, joined, shared, states = self._village(world)
            journals = {agent: [json.loads(r[0]) for r in self.db.execute(
                "SELECT receipt FROM events WHERE world=? AND agent=? AND action_id NOT LIKE 'architect:%' "
                "ORDER BY turn DESC LIMIT ?",
                (world, agent, history))][::-1] for agent in roster}
            wanted = {n for journal in journals.values() for e in journal for n in e["sources"]}
            letters = {s["lastReport"] for s in states.values() if s.get("lastReport")}
            moments = self._moments(world, wanted | letters)
            cited = {n for t in letters if t in moments for n in moments[t]["sources"]}
            moments.update(self._moments(world, cited - moments.keys()))
            latest = self._moments(world, {turn}).get(turn)
        return {"turn": turn, "roster": roster, "joined": joined, "shared": shared, "states": states,
                "journals": journals, "moments": moments, "latest": latest}

    def public(self, world):
        """What every viewer may see: no journals, inboxes or sites."""
        from . import village
        with self.db:
            self.db.execute("BEGIN")
            turn, roster, joined, shared, states = self._village(world)
        pack = self._worlds[world]
        return {"world": world, "worldName": pack["name"], "turn": turn, "minutes": turn * pack["minutesPerTurn"],
                "places": pack["places"], **village.public(pack, roster, joined, shared, states, turn)}

    def frame(self, world, focus=None, *, history=30):
        """Public village state plus one agent's private journal, inbox, site and latest letter."""
        from . import village
        return village.view(self._worlds[world], self.village_data(world, history=history), focus)

    def join(self, world, agent, profile, *, version=None):
        """Add a persona to a running village as a world event. Rejoining with the same profile is a no-op."""
        if not self.is_village(world):
            raise NotFound("personas join village worlds only")
        from . import village
        validate_persona(self._worlds[world], agent, profile)
        pack = self._worlds[world]
        with self._write():
            if version is not None and version != self.turn(world):
                raise engine.Refused("stale version; read a new snapshot")
            row = self.db.execute("SELECT profile FROM roster WHERE world=? AND agent=?", (world, agent)).fetchone()
            if row:
                if json.loads(row[0]) != profile:
                    raise engine.Refused(f"{agent} is already in {world} with a different profile; use a new id")
                return None
            turn = self.turn(world) + 1
            command = {"id": f"join-{agent}", "version": turn - 1, "action": {"type": "join", "profile": profile}}
            receipt = {
                "world": world, "agent": agent, "id": command["id"], "version": turn,
                "minutes": turn * pack["minutesPerTurn"], "location": profile["start"],
                "action": {"type": "join"}, "sources": [],
                "text": village.arrival(pack, profile),
            }
            self.db.execute("INSERT INTO agents VALUES (?, ?, ?)",
                            (world, agent, json.dumps(village.initial_state(profile))))
            self.db.execute("INSERT INTO roster VALUES (?, ?, ?, ?)", (world, agent, json.dumps(profile), turn))
            if "atlasSeed" in pack:
                _, _, _, shared, _ = self._village(world)
                village.joined(shared, agent, profile, turn)
                self.db.execute("UPDATE shared SET state=? WHERE world=?", (json.dumps(shared), world))
            self.db.execute("UPDATE worlds SET turn=? WHERE world=?", (turn, world))
            self._record(command, receipt)
            return receipt

    def menu(self, world, agent):
        from . import village
        with self.db:
            self.db.execute("BEGIN")
            self._checkpoint(world, agent)
            _, roster, _, shared, states = self._village(world)
        return village.menu(self._worlds[world], roster, shared, agent, states[agent])

    # ---- shared --------------------------------------------------------------------------

    def snapshot(self, world, agent, *, history=5):
        with self.db:
            self.db.execute("BEGIN")
            turn, state = self._checkpoint(world, agent)
            recent = self.db.execute(
                "SELECT receipt FROM events WHERE world=? AND agent=? AND action_id NOT LIKE 'architect:%' "
                "ORDER BY turn DESC LIMIT ?",
                (world, agent, history),
            ).fetchall()
            if self.is_village(world):
                village_state = self._village(world)
        pack = self._worlds[world]
        if self.is_village(world):
            from . import expeditions, village
            _, roster, joined, shared, states = village_state
            profile = roster[agent]
            choices, reason = village.menu(pack, roster, shared, agent, state)
            public = village.public(pack, roster, joined, shared, states, turn)
            if "atlas" in shared:
                state["expedition"] = expeditions.insight(shared["atlas"], agent)
                # The observer's omniscient activity, objects and messages aren't agent knowledge.
                public = {"format": "village", "order": list(roster)}
            return {
                "world": world, "agent": agent, "format": "village", "version": turn,
                "minutes": turn * pack["minutesPerTurn"], "worldName": pack["name"], "maxEnergy": village.MAX_ENERGY,
                "name": profile["name"], "role": profile["role"], "goal": profile["goal"],
                "start": profile["start"], "canPublish": "publish" in profile["actions"], **state,
                "places": pack["places"], "post": pack["post"], "recipient": pack["recipient"],
                "inbox": [m for m in shared["messages"] if m["to"] == agent][-history:],
                "village": public,
                "available": choices, "waiting": reason or None,
                "recent": [json.loads(row[0]) for row in recent],
            }
        profile = pack["agents"][agent]
        return {
            "world": world, "agent": agent, "version": turn, "minutes": turn * pack["minutesPerTurn"],
            "worldName": pack["name"], "start": profile["start"], "maxEnergy": engine.MAX_ENERGY,
            "canPublish": "publish" in profile["actions"],
            "name": profile["name"], "mission": profile["mission"], **state,
            "places": pack["places"].copy(), "post": pack["post"], "recipient": pack["recipient"],
            "people": {k: {"name": p["name"], "meetAt": p["meetAt"]}
                       for k, p in pack["people"].items()},
            "available": engine.available(pack, profile, state),
            "recent": [json.loads(row[0]) for row in recent],
        }

    def event(self, world, agent, turn):
        self._checkpoint(world, agent)
        row = self.db.execute(
            "SELECT receipt FROM events WHERE world=? AND agent=? AND turn=?", (world, agent, turn)
        ).fetchone()
        if not row:
            raise NotFound("unknown event")
        return json.loads(row[0])

    def whisper(self, world, command):
        """Persist private owner mail without spending a world turn or writing a public event."""
        from . import whispers
        if "atlasSeed" not in self.pack(world):
            raise engine.Refused("Not an atlas")
        with self._write():
            turn, _, _, shared, _ = self._village(world)
            if command["version"] != turn:
                raise engine.Refused("stale version; read a new snapshot")
            action = command["action"]
            agent = action.get("agent")
            revision = whispers.send(shared, agent, action, turn)
            self.db.execute("UPDATE shared SET state=? WHERE world=?", (json.dumps(shared), world))
            receipt = {"world": world, "agent": agent, "version": turn, "whisperRevision": revision}
            if self.journal:
                self.journal.append(self.db, command, receipt)
        return receipt

    def act(self, world, agent, command, *, decision=None, architect=False):
        if (not isinstance(command, dict) or command.keys() != {"id", "version", "action"}
                or not isinstance(command["id"], str)
                or not re.fullmatch(r"[a-zA-Z0-9_-]{1,64}", command["id"])
                or type(command["version"]) is not int or command["version"] < 0
                or not isinstance(command["action"], dict)):
            raise ValueError("expected id, non-negative integer version and action object")

        if architect:
            if "atlasSeed" not in self.pack(world):
                raise engine.Refused("Not an atlas")
            command = {**command, "architect": True, "id": "architect:" + command["id"]}
        request = json.dumps(command, sort_keys=True)
        created = None
        with self._write():
            turn, state = self._checkpoint(world, agent)
            prior = self.db.execute(
                "SELECT request, receipt FROM events WHERE world=? AND agent=? AND action_id=?",
                (world, agent, command["id"]),
            ).fetchone()
            if prior:
                if prior[0] != request:
                    raise engine.Refused("id already used for a different command")
                return json.loads(prior[1])
            if command["version"] != turn:
                raise engine.Refused("stale version; read a new snapshot")

            pack = self._worlds[world]
            turn += 1
            if self.is_village(world):
                from . import village
                _, roster, _, shared, states = self._village(world)
                before = {a: json.dumps(s, sort_keys=True) for a, s in states.items()}
                outcome = village.resolve(pack, roster, shared, states, agent, command["action"], turn,
                                          architect=architect, decision=decision)
                if architect and command["action"]["type"] == "edit_explorer":
                    self.db.execute("UPDATE roster SET profile=? WHERE world=? AND agent=?",
                                    (json.dumps(roster[agent]), world, agent))
                state = states[agent]
                self.db.execute("UPDATE shared SET state=? WHERE world=?", (json.dumps(shared), world))
                for other, other_state in states.items():
                    if other != agent and json.dumps(other_state, sort_keys=True) != before[other]:
                        self.db.execute("UPDATE agents SET state=? WHERE world=? AND agent=?",
                                        (json.dumps(other_state), world, other))
                if command["action"].get("op") == "create":
                    created = shared["objects"][shared["tasks"][command["action"]["task"]]["object"]]["design"]
                elif command["action"].get("type") in ("craft", "build_project"):
                    created = shared["objects"][f"o{shared['next']['object'] - 1}"]["design"]
            else:
                outcome = engine.resolve(pack, pack["agents"][agent], state, command["action"], turn)
            receipt = {
                "world": world, "agent": agent, "id": command["id"], "version": turn,
                "minutes": turn * pack["minutesPerTurn"], "location": state["location"], **outcome,
            }
            if decision is not None:
                receipt["decision"] = decision
            self.db.execute("UPDATE worlds SET turn=? WHERE world=?", (turn, world))
            self.db.execute("UPDATE agents SET state=? WHERE world=? AND agent=?",
                            (json.dumps(state), world, agent))
            self._record(command, receipt)
        if created and self.meshes:
            self.meshes.request(created)
        return receipt

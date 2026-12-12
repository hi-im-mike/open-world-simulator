"""SQLite-backed simulator shared by the CLI and loopback HTTP service."""

import json
import re
import sqlite3

from . import engine
from .definitions import DEFAULT_WORLDS, load_worlds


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
"""


class NotFound(LookupError):
    pass


class Service:
    def __init__(self, database, directory=DEFAULT_WORLDS, *, allow_sites=True):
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
            self.db.executescript(SCHEMA)
            with self.db:
                self.db.execute("BEGIN IMMEDIATE")
                for key, world in self._worlds.items():
                    self._seed(key, world)
        except Exception:
            self.close()
            raise

    def close(self):
        self.db.close()

    def _seed(self, key, world):
        definition = json.dumps(world, sort_keys=True)
        row = self.db.execute("SELECT definition FROM worlds WHERE world=?", (key,)).fetchone()
        if row:
            if row[0] != definition:
                raise ValueError(f"{key} changed; use a new world id or a fresh database")
            return
        self.db.execute("INSERT INTO worlds(world, definition) VALUES (?, ?)", (key, definition))
        for agent, profile in world["agents"].items():
            state = json.dumps(engine.initial_state(profile))
            self.db.execute("INSERT INTO agents VALUES (?, ?, ?)", (key, agent, state))

    def catalog(self):
        return [{"id": key, "name": world["name"], "version": world["version"],
                 "agents": list(world["agents"])} for key, world in self._worlds.items()]

    def turn(self, world):
        return self.db.execute("SELECT turn FROM worlds WHERE world=?", (world,)).fetchone()[0]

    def _checkpoint(self, world, agent):
        if world not in self._worlds or agent not in self._worlds[world]["agents"]:
            raise NotFound("unknown world or agent")
        turn, state = self.db.execute(
            "SELECT turn, state FROM worlds JOIN agents USING(world) WHERE world=? AND agent=?",
            (world, agent),
        ).fetchone()
        return turn, json.loads(state)

    def snapshot(self, world, agent, *, history=5):
        with self.db:
            self.db.execute("BEGIN")
            turn, state = self._checkpoint(world, agent)
            recent = self.db.execute(
                "SELECT receipt FROM events WHERE world=? AND agent=? ORDER BY turn DESC LIMIT ?",
                (world, agent, history),
            ).fetchall()
        pack = self._worlds[world]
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

    def act(self, world, agent, command, *, decision=None):
        if (not isinstance(command, dict) or command.keys() != {"id", "version", "action"}
                or not isinstance(command["id"], str)
                or not re.fullmatch(r"[a-zA-Z0-9_-]{1,64}", command["id"])
                or type(command["version"]) is not int or command["version"] < 0
                or not isinstance(command["action"], dict)):
            raise ValueError("expected id, non-negative integer version and action object")

        request = json.dumps(command, sort_keys=True)
        with self.db:
            # Take the write lock before reading the version or checking retries.
            self.db.execute("BEGIN IMMEDIATE")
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
            self.db.execute("INSERT INTO events VALUES (?, ?, ?, ?, ?, ?)",
                            (world, agent, turn, command["id"], request, json.dumps(receipt)))
            return receipt

"""Adapter from a scoped simulator event log to the read-only player contract."""

from contextlib import closing
import json
from pathlib import Path
import sqlite3

from . import engine
from .definitions import DEFAULT_WORLDS, validate
from .service import Service


class Replay:
    """Reapply only the selected prefix. Never project backwards from a final snapshot."""

    def __init__(self, db, world, agent):
        row = db.execute("SELECT definition, turn FROM worlds WHERE world=?", (world,)).fetchone()
        if not row:
            raise ValueError("world not recorded")
        self.pack = json.loads(row[0])
        validate(self.pack)
        if self.pack["id"] != world or agent not in self.pack["agents"]:
            raise ValueError("unknown recording scope")
        self.agent = agent
        self.total = row[1]
        if self.total > 512:
            raise ValueError("watch supports recordings up to 512 turns")
        rows = db.execute(
            "SELECT turn, receipt FROM events WHERE world=? AND agent=? ORDER BY turn", (world, agent)
        )
        self.events = [(turn, json.loads(receipt)) for turn, receipt in rows]
        self.frame(self.total)  # check the recording before listening

    def frame(self, turn):
        if not 0 <= turn <= self.total:
            raise ValueError("turn outside recording")
        profile = self.pack["agents"][self.agent]
        state = engine.initial_state(profile)
        journal = []
        for number, event in self.events:
            if number > turn:
                break
            outcome = engine.resolve(self.pack, profile, state, event["action"], number)
            if (event["version"] != number or event["location"] != state["location"]
                    or event["world"] != self.pack["id"] or event["agent"] != self.agent
                    or event["text"] != outcome["text"] or event["sources"] != outcome["sources"]):
                raise ValueError(f"recording inconsistent at turn {number}")
            journal.append({**outcome, "turn": number, "location": state["location"]})
        return {
            **state, "journal": journal, "turn": turn, "total": self.total,
            "world": self.pack["id"], "worldName": self.pack["name"], "agent": self.agent,
            "name": profile["name"], "mission": profile["mission"], "start": profile["start"],
            "recipient": self.pack["recipient"],
            "canPublish": "publish" in profile["actions"], "maxEnergy": engine.MAX_ENERGY,
            "minutes": turn * self.pack["minutesPerTurn"], "places": self.pack["places"],
            "people": {k: {"name": p["name"], "meetAt": p["meetAt"]}
                       for k, p in self.pack["people"].items()},
        }


def recording(world, agent, *, database=None, directory=DEFAULT_WORLDS, allow_sites=True):
    if database:
        if not allow_sites:
            raise ValueError("a saved recording uses its original permissions")
        uri = Path(database).resolve().as_uri() + "?mode=ro"
        with closing(sqlite3.connect(uri, uri=True)) as db, db:
            db.execute("BEGIN")
            return Replay(db, world, agent)
    with closing(Service(":memory:", directory, allow_sites=allow_sites)) as service:
        for turn in range(512):
            view = service.snapshot(world, agent)
            action = engine.choose(view)
            if not action:
                break
            service.act(world, agent, {"id": str(turn), "version": turn, "action": action})
        return Replay(service.db, world, agent)

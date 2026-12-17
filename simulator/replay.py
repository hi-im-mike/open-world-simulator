"""Adapter from a scoped simulator event log to the read-only player contract."""

from contextlib import closing
from copy import deepcopy
import json
from pathlib import Path
import sqlite3

from . import engine, village
from .definitions import DEFAULT_WORLDS, validate, validate_persona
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


class VillageReplay:
    """Rebuild a village by reapplying every agent's events in world-turn order.

    A frame shows shared objects and tasks as of that turn and only the focused agent's
    journal. Personas appear from their join event onward; designs come from the events,
    so no model or mesh engine is needed.
    """

    village = True

    def __init__(self, db, world, agent=None):
        row = db.execute("SELECT definition, turn FROM worlds WHERE world=?", (world,)).fetchone()
        if not row:
            raise ValueError("world not recorded")
        self.pack = json.loads(row[0])
        validate(self.pack)
        if self.pack["id"] != world or self.pack.get("format") != "village":
            raise ValueError("unknown recording scope")
        self.total = row[1]
        self.atlas = "atlasSeed" in self.pack
        if self.total > 512 and not self.atlas:
            raise ValueError("watch supports recordings up to 512 turns")
        self.checkpoints = {}
        self.agent = agent if agent in self.pack["agents"] else next(iter(self.pack["agents"]))
        rows = db.execute("SELECT turn, agent, request, receipt FROM events WHERE world=? ORDER BY turn", (world,))
        self.events = [(turn, agent, json.loads(req), json.loads(rec)) for turn, agent, req, rec in rows]
        self.frame(self.total)  # check the recording before listening

    def frame(self, turn, focus=None):
        if not 0 <= turn <= self.total:
            raise ValueError("turn outside recording")
        pack = self.pack
        roster = dict(pack["agents"])
        joined = {a: 0 for a in roster}
        shared = village.initial_shared(pack)
        states = {a: village.initial_state(p) for a, p in roster.items()}
        # Atlas expeditions span thousands of turns. During initial verification,
        # freeze sparse checkpoints; every HTTP reader gets an isolated copy.
        start = max((n for n in self.checkpoints if n <= turn), default=0)
        if start:
            roster, joined, shared, states = deepcopy(self.checkpoints[start])
        for number, agent, request, event in self.events[start:]:
            if number > turn:
                break
            action = request["action"]
            if action.get("type") == "join":
                validate_persona(pack, agent, action["profile"])
                if agent in roster:
                    raise ValueError(f"recording inconsistent at turn {number}")
                roster[agent], joined[agent] = action["profile"], number
                states[agent] = village.initial_state(action["profile"])
                village.joined(shared, agent, action["profile"], number)
                outcome = {"text": village.arrival(pack, action["profile"]), "sources": []}
            else:
                try:
                    outcome = village.resolve(pack, roster, shared, states, agent, action, number,
                                              architect=request.get("architect", False), replay=True)
                except (engine.Refused, KeyError) as exc:
                    raise ValueError(f"recording inconsistent at turn {number}") from exc
            if (event["version"] != number or event["agent"] != agent or event["world"] != pack["id"]
                    or event["location"] != states[agent]["location"]
                    or event["text"] != outcome["text"] or event["sources"] != outcome["sources"]):
                raise ValueError(f"recording inconsistent at turn {number}")
            if self.atlas and number % 100 == 0 and number not in self.checkpoints:
                self.checkpoints[number] = deepcopy((roster, joined, shared, states))
        journals, moments = {a: [] for a in roster}, {}
        for number, agent, _, event in self.events[:turn]:
            if not event.get("architect"):
                journals[agent].append(event)
            moments[number] = event
        data = {"turn": turn, "roster": roster, "joined": joined, "shared": shared, "states": states,
                "journals": journals, "moments": moments, "latest": moments.get(turn)}
        frame = village.view(pack, data, focus or self.agent)
        return {**frame, "total": self.total, "start": roster[frame["agent"]]["start"]}


def recording(world, agent, *, database=None, directory=DEFAULT_WORLDS, allow_sites=True):
    if database:
        if not allow_sites:
            raise ValueError("a saved recording uses its original permissions")
        uri = Path(database).resolve().as_uri() + "?mode=ro"
        with closing(sqlite3.connect(uri, uri=True)) as db, db:
            db.execute("BEGIN")
            row = db.execute("SELECT definition FROM worlds WHERE world=?", (world,)).fetchone()
            if row and json.loads(row[0]).get("format") == "village":
                return VillageReplay(db, world, agent)
            return Replay(db, world, agent)
    with closing(Service(":memory:", directory, allow_sites=allow_sites)) as service:
        if service.is_village(world):
            from .live import settle
            settle(service, world)
            return VillageReplay(service.db, world, agent)
        for turn in range(512):
            view = service.snapshot(world, agent)
            action = engine.choose(view)
            if not action:
                break
            service.act(world, agent, {"id": str(turn), "version": turn, "action": action})
        return Replay(service.db, world, agent)

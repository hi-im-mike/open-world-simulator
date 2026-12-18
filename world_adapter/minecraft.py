"""Private Paper environment of the running Atlas writer, not a second simulator."""

import argparse
from contextlib import closing
from copy import deepcopy
import json
import logging
import re
from threading import Lock
from time import time
from uuid import UUID

from simulator import blob, budget, missions, whispers
from simulator.definitions import unique_fields
from simulator.engine import Refused
from simulator.service import Service

from . import Policy, allowance, experience
from .experience import ACTORS, TASKS


LOG = logging.getLogger("minecraft")
MAX_SAVE = 256 * 1024
# At the approved Hot LRS rate this allows $0.70 of writes including both
# inference meters. Remaining operations headroom must be verified before rollout.
MAX_WRITES = 140_000
# 31 days × 5 explorers × 288 choices × 3 checkpoint writes, plus
# 600 council attempts and 1,000 three-write refills, leaves 2,480 controls.
MAX_REFILLS = 1_000
MIN_PERIOD = 300
LEGACY_PERIOD = 900
BASE = {"world", "actor", "version", "x", "z", "stock"}


def key(world):
    if str(UUID(world)) != world:
        raise ValueError("Expected the existing Paper UUID")
    return f"v1/minecraft/{world}.json"


def prepare(store, world, roster, pilot_cents):
    """Explicit, create-only provisioning. Never called at startup or on restore."""
    if not set(ACTORS) <= roster.keys() or not 0 <= pilot_cents <= 700:
        raise ValueError("Verify all five live explorers and reconciled pilot spend")
    name = key(world)
    if store.read(name, MAX_SAVE):
        raise ValueError("Already prepared; do not reset the environment")
    if not store.read(budget.KEY, 256):
        raise ValueError("Verify the existing Atlas budget first")
    shared = experience.initial({k: roster[k] for k in ACTORS})
    shared.update(world=world, paused=True, modelOff=True, pending={}, completed={}, nextCall={})
    store.put(allowance.METER, budget.encode(budget.month(), pilot_cents * budget.USD // 100))
    store.put(name, json.dumps(shared).encode())


def validate(data, world, outcome):
    fields = {"decisionId", "choice", "source", "result"} if outcome else {"choices"}
    # Optional during the rolling upgrade. Paper owns the ordered list and
    # physical progress; never let the selector specify sites or quantities.
    if not outcome and isinstance(data, dict) and "project" in data:
        fields.add("project")
        p = data["project"]
        if (not isinstance(p, dict) or p.keys() != {"name", "material", "total", "remaining", "perBlock", "available"}
                or not isinstance(p["name"], str) or not re.fullmatch("[a-z][a-z-]{0,39}", p["name"])
                or p["material"] not in ("oak_planks", "wheat", "dirt")
                or any(type(p[k]) is not int for k in ("total", "remaining", "perBlock", "available"))
                or not 1 <= p["remaining"] <= p["total"] <= 64 or not 0 <= p["available"] <= 64
                or p["perBlock"] != (9 if p["material"] == "wheat" else 1)):
            raise ValueError("Invalid project")
    if not outcome and isinstance(data, dict) and "periodSeconds" in data:
        fields.add("periodSeconds")
        if type(data["periodSeconds"]) is not int or not MIN_PERIOD <= data["periodSeconds"] <= 86400:
            raise ValueError("Invalid decision period")
    if (not isinstance(data, dict) or data.keys() != BASE | fields or data["world"] != world
            or data["actor"] not in ACTORS or type(data["version"]) is not int
            or not 0 < data["version"] < 2**53 or type(data["stock"]) is not int
            or not 0 <= data["stock"] <= 64
            or any(type(data[k]) is not int or not -128 <= data[k] < 128 for k in ("x", "z"))):
        raise ValueError("Invalid Paper observation")
    if outcome:
        if (data["decisionId"] != f"{data['actor']}:{data['version']}"
                or not isinstance(data["choice"], str) or data["choice"] not in TASKS
                or data["source"] not in ("foundry", "rules")
                or data["result"] not in ("success", "blocked", "stale")):
            raise ValueError("Invalid outcome")
    else:
        options = data["choices"]
        if (not isinstance(options, list) or not 1 <= len(options) <= len(TASKS)
                or not all(isinstance(k, str) and k in TASKS for k in options)
                or len(set(options)) != len(options)):
            raise ValueError("Invalid options")
        if (data.get("project", {}).get("material") == "dirt"
                and not set(options) <= {"explore", "stock", "deliver", "build", "rest", "survey"}):
            raise ValueError("Invalid earthwork options")


class Minecraft:
    def __init__(self, live, store, world, *, clock=time):
        if live.world != missions.WORLD or store is None:
            raise ValueError("Minecraft requires live Millbrook with Azure storage")
        self.live, self.store, self.world, self.clock = live, store, world, clock
        self.name = key(world)
        self.lock = Lock()
        self.actors = {k: Lock() for k in ACTORS}
        select = allowance.selector(live, self._before_refill)
        self.policies = {k: Policy(select, timeout=6) for k in ACTORS}
        self.rules = Policy()
        self.data = None

    def _load(self):
        if self.data is None:
            row = self.store.read(self.name, MAX_SAVE)
            if not row:
                raise OSError("Not prepared")
            raw, self.tag = row
            data = json.loads(raw, object_pairs_hook=unique_fields)
            if (data["world"] != self.world or set(data["atlas"]["people"]) != set(ACTORS)
                    or any(type(data[k]) is not bool for k in ("paused", "modelOff"))):
                raise OSError("Invalid Minecraft checkpoint")
            self.data = data
        data = deepcopy(self.data)
        if data.get("month") != budget.month():
            data.update(month=budget.month(), writes=0, councilCalls=0, refills=0)
        return data

    def _before_refill(self):
        # Reserve both conditional ledger writes before attempting either one.
        with self.lock:
            data = self._load()
            if (data["paused"] or data["modelOff"] or data.get("refills", 0) >= MAX_REFILLS
                    or data["writes"] >= MAX_WRITES - 10):
                return False
            data["refills"] = data.get("refills", 0) + 1
            data["writes"] += 2
            self._commit(data)
            return True

    def _commit(self, data):
        # A lost acknowledgement must reload before the next retry. No second
        # Atlas writer and no SQLite access from a request thread.
        data["writes"] += 1
        if data["writes"] > MAX_WRITES:
            raise OSError("Monthly write allowance exhausted")
        encoded = json.dumps(data, separators=(",", ":")).encode()
        if len(encoded) > MAX_SAVE:
            raise OSError("Environment too large")
        self.data = None
        self.tag = self.store.put(self.name, encoded, etag=self.tag)
        self.data = data

    def controls(self, command=None):
        self.live.explorer_context(ACTORS)
        with self.lock:
            data = self._load()
            if command is not None:
                if not isinstance(command, dict):
                    raise ValueError
                action = command.get("action")
                if action in ("whisper", "cancel_whisper"):
                    request = dict(command)
                    actor = request.pop("actor", None)
                    if "type" in request or "agent" in request:
                        raise ValueError
                    request.update(type=request.pop("action"), agent=actor)
                    whispers.send(data, actor, request, data["atlas"]["turn"])
                elif set(command) == {"action"} and action in ("pause", "resume", "model-off", "model-on"):
                    if action in ("pause", "resume"):
                        data["paused"] = action == "pause"
                    else:
                        data["modelOff"] = action == "model-off"
                else:
                    raise ValueError
                self._commit(data)
            people = data["atlas"]["people"]
            # Owner-only receipts allow a direct comparison with Paper's log
            # and each public marker, without counting requests or decrees.
            cutoff = int(self.clock()) - 35 * 60
            evidence = {k: [item for item in data.get("evidence", {}).get(k, ())
                            if item["selectedAt"] >= cutoff] for k in ACTORS}
            return {"paused": data["paused"], "modelOff": data["modelOff"],
                    "whispers": data.get("whispers", {}), "turn": data["atlas"]["turn"],
                    "evidence": evidence,
                    "verified": {k: sum(e["source"] == "foundry" and e["result"] == "success"
                                        for e in entries) for k, entries in evidence.items()},
                    "offers": {k: p["offer"] for k, p in people.items()},
                    "lessons": {k: p["mission"].get("lesson") for k, p in people.items()},
                    "activity": data["atlas"]["log"][-20:]}

    def paper(self, request, *, outcome=False):
        validate(request, self.world, outcome)
        actor = request["actor"]
        # Independent clocks: an in-flight inference cannot reserve another actor.
        with self.actors[actor]:
            context = self.live.explorer_context(ACTORS)
            with self.lock:
                data = self._load()
                previous = data["completed"].get(actor)
                if previous and previous["version"] >= request["version"]:
                    if outcome and previous == request:
                        return {"accepted": True}
                    raise Refused("Stale version")
                pending = data["pending"].get(actor)
                if not outcome:
                    if data["paused"]:
                        raise Refused("Paused")
                    if pending:
                        if pending["request"] == request:
                            return pending["reply"]
                        raise Refused("Unconfirmed intent")
            if outcome:
                return self._outcome(request, data, context, pending)
            return self._decide(request, data, context[actor])

    def _decide(self, request, data, context):
        actor = request["actor"]
        obs = experience.observation(data, context, request)
        now = int(self.clock())
        paced = now < data["nextCall"].get(actor, 0)
        use_model = (not data["modelOff"] and not paced and len(obs.choices) > 1
                     and data["writes"] < MAX_WRITES - 10)
        if use_model:
            # Persist pacing before a paid attempt, even if the process dies mid-request.
            with self.lock:
                current = self._load()
                if current["paused"] or current["modelOff"]:
                    raise Refused("Control changed")
                current["nextCall"][actor] = now + request.get("periodSeconds", LEGACY_PERIOD)
                self._commit(current)
        intent, reason = (self.policies[actor] if use_model else self.rules).decision(obs)
        source = "foundry" if reason == "selected" else "rules"
        if paced and not data["modelOff"]:
            reason = "paced"
        reply = {"world": self.world, "actor": actor, "version": intent.version, "choice": intent.key,
                 "source": source, "reason": reason, "decisionId": f"{actor}:{intent.version}"}
        with self.lock:
            current = self._load()
            if current["paused"] or (use_model and current["modelOff"]):
                raise Refused("Control changed")
            note = whispers.pending(data, actor) if obs.inspiration else None
            if note and note != whispers.pending(current, actor):
                raise Refused("Withdrawn whisper")
            if intent.key == "gather":
                refreshed = experience.observation(current, context, request)
                if "gather" not in {choice.key for choice in refreshed.choices}:
                    raise Refused("Permit changed")
            goal = experience.goal(data["atlas"]["people"][actor], intent.key)
            current["pending"][actor] = {"request": request, "reply": reply,
                                         "selectedAt": now, "options": [c.key for c in obs.choices],
                                         "goal": goal, "note": note and note["id"]}
            if intent.key == "gather":
                # Terms were accepted now. Chronos can expire the public offer
                # while Paper is walking or retrying its verified receipt.
                current["pending"][actor]["permit"] = current["atlas"]["people"][actor]["offer"]
            self._commit(current)
        return reply

    def _outcome(self, event, data, context, pending):
        actor, choice = event["actor"], event["choice"]
        # A transport timeout can leave an unreceived selection. Paper's
        # checked local action wins in this case; never credit it to Foundry.
        local = event["source"] == "rules"
        if pending:
            if pending["reply"]["version"] != event["version"]:
                raise Refused("Wrong intent")
            if local and choice not in pending["request"]["choices"]:
                raise Refused("Not offered")
        if not local and (not pending or any(pending["reply"][k] != event[k]
                                             for k in ("choice", "source", "decisionId"))):
            raise Refused("Not selected")
        roster = {k: v["profile"] for k, v in context.items()}
        decree = None
        if event["result"] == "success" and choice == "petition":
            obs = experience.council_observation(data, roster, event)
            policy = self.rules
            with self.lock:
                current = self._load()
                if (not current["modelOff"] and not current["paused"] and current["councilCalls"] < 600
                        and current["writes"] < MAX_WRITES - 10):
                    current["councilCalls"] += 1
                    self._commit(current)
                    policy = self.policies[actor]
            decree, reason = policy.decision(obs)
            LOG.info("Council actor=%s decision=%s terms=%s reason=%s", actor, event["decisionId"],
                     decree.key, reason)
        with self.lock:
            current = self._load()
            p = current["atlas"]["people"][actor]
            if choice == "gather" and event["result"] == "success":
                if not pending or pending["reply"]["choice"] != "gather" or not pending.get("permit"):
                    raise Refused("No timber permit")
                p["offer"] = pending["permit"]
            experience.record(current, roster, event, decree)
            note = whispers.pending(current, actor)
            if note and pending and pending["note"] == note["id"] and event["result"] != "stale":
                note.update(resolved=current["atlas"]["turn"], decision=event["source"],
                            outcome=f"{choice}: {event['result']}")
            if pending:
                history = current.setdefault("evidence", {}).setdefault(actor, [])
                reason = pending["reply"]["reason"]
                if local and pending["reply"]["source"] != "rules":
                    reason = "transport"
                history.append({**event, "selectedAt": pending["selectedAt"], "options": pending["options"],
                                "reason": reason, "confirmedAt": int(self.clock())})
                if "project" in pending["request"]:
                    history[-1]["projectAtSelection"] = pending["request"]["project"]
                del history[:-8]
            current["pending"].pop(actor, None)
            current["completed"][actor] = event
            self._commit(current)
        return {"accepted": True}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Prepare an existing Paper world without writing to Atlas")
    parser.add_argument("--prepare", required=True, metavar="PAPER_UUID")
    parser.add_argument("--pilot-reserved-cents", required=True, type=int)
    args = parser.parse_args()
    storage = blob.configured()
    if not storage:
        parser.error("Require private Azure storage")
    with closing(Service(":memory:", blobs=storage)) as service:
        prepare(storage, args.prepare, service.roster(missions.WORLD)[0], args.pilot_reserved_cents)

"""Private Paper environment of the running Atlas writer, not a second simulator."""

import argparse
from contextlib import closing
from copy import deepcopy
import json
from threading import Lock
from time import time
from uuid import UUID

from simulator import blob, budget, missions, whispers
from simulator.definitions import unique_fields
from simulator.engine import Refused
from simulator.service import Service

from . import Policy, allowance, experience
from .experience import ACTORS, TASKS


MAX_SAVE = 256 * 1024
# At the approved Hot LRS rate this allows $0.70 of writes including both
# inference meters. Remaining operations headroom must be verified before rollout.
MAX_WRITES = 140_000
# 31 days × 5 explorers × 288 choices × 3 checkpoint writes, plus
# 1,000 three-write refills, leaves 3,080 writes for controls and retries.
MAX_REFILLS = 1_000
MIN_PERIOD = 300
BASE = {"world", "actor", "version", "x", "z", "stock"}


def check_uuid(world):
    if not isinstance(world, str) or str(UUID(world)) != world:
        raise ValueError("Expected a canonical Paper UUID")


def key(world):
    check_uuid(world)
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
    shared = dict(atlas=experience.initial(), world=world, paperWorld=world,
                  paused=True, modelOff=True, pending={}, completed={}, nextCall={})
    store.put(allowance.METER, budget.encode(budget.month(), pilot_cents * budget.USD // 100))
    store.put(name, json.dumps(shared).encode())


def validate(data, outcome):
    fields = {"decisionId", "choice", "source", "result"} if outcome else {"choices", "periodSeconds", "survival"}
    if (not isinstance(data, dict) or data.keys() != BASE | fields
            or data["actor"] not in ACTORS or type(data["version"]) is not int
            or not 0 < data["version"] < 2**53 or type(data["stock"]) is not int
            or not 0 <= data["stock"] < 2**31
            or any(type(data[k]) is not int or abs(data[k]) > 30_000_000 for k in ("x", "z"))):
        raise ValueError("Invalid Paper observation")
    check_uuid(data["world"])
    if outcome:
        if (data["decisionId"] != f"{data['actor']}:{data['version']}"
                or not isinstance(data["choice"], str) or data["choice"] not in TASKS
                or data["source"] not in ("foundry", "rules")
                or data["result"] not in ("success", "blocked", "stale")):
            raise ValueError("Invalid outcome")
    else:
        if type(data["periodSeconds"]) is not int or not MIN_PERIOD <= data["periodSeconds"] <= 86400:
            raise ValueError("Invalid decision period")
        state = data["survival"]
        if (not isinstance(state, dict) or state.keys() != {"y", "food", "wood", "stone", "night"}
                or any(type(state[k]) is not int for k in ("y", "food", "wood", "stone"))
                or not -64 <= state["y"] <= 320 or not 0 <= state["food"] <= 20
                or state["wood"] != data["stock"] or not 0 <= state["stone"] < 2**31
                or type(state["night"]) is not bool):
            raise ValueError("Invalid survival state")
        options = data["choices"]
        if (not isinstance(options, list) or not 1 <= len(options) <= len(TASKS)
                or not all(isinstance(k, str) and k in TASKS for k in options)
                or len(set(options)) != len(options)):
            raise ValueError("Invalid options")


def migrate(data):
    """Arm a drained legacy checkpoint once, without rotating its key or meters."""
    if not data["paused"] or data["pending"] or "states" not in data or "paperWorld" in data:
        raise Refused("Pause and drain the old Paper world first")
    atlas = experience.initial()
    atlas["turn"] = data["atlas"]["turn"]
    del data["states"]
    data.update(atlas=atlas, completed={}, evidence={}, paperWorld=None)


class Minecraft:
    def __init__(self, live, store, world, *, clock=time):
        if live.world != missions.WORLD or store is None:
            raise ValueError("Minecraft requires the live Atlas roster and Azure storage")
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
            if data.get("paperWorld") is not None:
                check_uuid(data["paperWorld"])
            self.data = data
        data = deepcopy(self.data)
        if data.get("month") != budget.month():
            data.update(month=budget.month(), writes=0, refills=0)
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
                        # Paper cannot send its first observation until the
                        # owner's Resume reaches it through the control feed.
                        if action == "resume" and "paperWorld" not in data:
                            migrate(data)
                        data["paused"] = action == "pause"
                    else:
                        data["modelOff"] = action == "model-off"
                else:
                    raise ValueError
                self._commit(data)
            people = data["atlas"]["people"]
            # Never count a receipt from the retired world as survival evidence.
            cutoff = int(self.clock()) - 35 * 60
            receipts = data.get("evidence", {}) if data.get("paperWorld") else {}
            evidence = {k: [item for item in receipts.get(k, ())
                            if item["selectedAt"] >= cutoff] for k in ACTORS}
            return {"paused": data["paused"], "modelOff": data["modelOff"],
                    "paperWorld": data.get("paperWorld"), "pending": sorted(data["pending"]),
                    "whispers": data.get("whispers", {}), "turn": data["atlas"]["turn"],
                    "evidence": evidence,
                    "verified": {k: sum(e["source"] == "foundry" and e["result"] == "success"
                                        for e in entries) for k, entries in evidence.items()},
                    "lessons": {k: p.get("lesson") for k, p in people.items()},
                    "activity": data["atlas"]["log"][-20:] if data.get("paperWorld") else []}

    def paper(self, request, *, outcome=False):
        validate(request, outcome)
        actor = request["actor"]
        # Independent clocks: an in-flight inference cannot reserve another actor.
        with self.actors[actor]:
            context = self.live.explorer_context(ACTORS)
            with self.lock:
                data = self._load()
                # Only a validated observation from the authenticated decision
                # route can bind. Save the UUID before paying or replying, even
                # if this is a probe while paused or the write ack is lost.
                if data.get("paperWorld") is None:
                    if outcome or request["world"] == self.world:
                        raise Refused("Need a new survival world")
                    if "paperWorld" not in data:
                        migrate(data)
                    if data["pending"] or data["completed"]:
                        raise Refused("Ambiguous world binding")
                    data["paperWorld"] = request["world"]
                    self._commit(data)
                elif request["world"] != data["paperWorld"]:
                    raise Refused("Wrong Paper world")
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
                    return self._outcome(request, data, context[actor]["profile"]["name"], pending)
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
                current["nextCall"][actor] = now + request["periodSeconds"]
                self._commit(current)
        intent, reason = (self.policies[actor] if use_model else self.rules).decision(obs)
        source = "foundry" if reason == "selected" else "rules"
        if paced and not data["modelOff"]:
            reason = "paced"
        reply = {"world": intent.world, "actor": actor, "version": intent.version, "choice": intent.key,
                 "source": source, "reason": reason, "decisionId": f"{actor}:{intent.version}"}
        with self.lock:
            current = self._load()
            if current["paused"] or (use_model and current["modelOff"]):
                raise Refused("Control changed")
            note = whispers.pending(data, actor) if obs.inspiration else None
            if note and note != whispers.pending(current, actor):
                raise Refused("Withdrawn whisper")
            current["pending"][actor] = {"request": request, "reply": reply,
                                         "selectedAt": now, "options": [c.key for c in obs.choices],
                                         "note": note and note["id"]}
            self._commit(current)
        return reply

    def _outcome(self, event, data, name, pending):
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
        experience.record(data, name, event)
        note = whispers.pending(data, actor)
        if note and pending and pending["note"] == note["id"] and event["result"] != "stale":
            note.update(resolved=data["atlas"]["turn"], decision=event["source"],
                        outcome=f"{choice}: {event['result']}")
        if pending:
            history = data.setdefault("evidence", {}).setdefault(actor, [])
            reason = pending["reply"]["reason"]
            if local and (pending["reply"]["source"] != "rules" or pending["reply"]["choice"] != choice):
                reason = "transport"
            history.append({**event, "selectedAt": pending["selectedAt"], "options": pending["options"],
                            "survivalAtSelection": pending["request"]["survival"],
                            "reason": reason, "confirmedAt": int(self.clock())})
            del history[:-8]
        data["pending"].pop(actor, None)
        data["completed"][actor] = event
        self._commit(data)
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

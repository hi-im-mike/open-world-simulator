"""Village rules: a roster of agents shares one clock, open requests and the objects they make.

Each agent keeps a private location, energy, claim and journal. Requests become tasks with
ordered steps; one eligible agent claims each step, does it and hands off to the next. Work only
starts from a request or a finished step, so when every task is done the village settles.
"""

import math

from . import (atlas, autonomy, commons, computer, dashboard, designs, expeditions, inventions,
               landmarks, missions, newsstand, sandbox, social, transfers, whispers, works)
from .engine import Refused


MAX_ENERGY = 5
BASE_ACTIONS = ("travel", "rest", "request", "claim", "report", "publish")
MODIFY_OPS = ("create", "place", "move", "rotate", "use", "remove")
VERBS = sorted({v for f in designs.FUNCTIONS.values() for v in f["verbs"]})
STEPS = ("build", "report", "arrange", "remove", *VERBS)
MESSAGE_LIMIT = 200
GAP = 0.15
PHRASES = {
    "build": ("build", "built"), "report": ("write home about", "wrote home about"),
    "arrange": ("arrange", "arranged"), "remove": ("take down", "took down"),
    "stock": ("stock", "stocked"), "collect": ("collect a parcel from", "collected a parcel from"),
    "repair": ("hold a repair at", "held a repair at"), "light": ("light", "lit"),
    "play": ("play with", "played with"), "sit": ("sit on", "sat on"), "read": ("read", "read"),
}
BOARDS = (("Village board", "pine"), ("Field notes", "berry"))


def a(text):
    return f"{'an' if text[:1].lower() in 'aeiou' else 'a'} {text}"


def requirements(kind):
    """Base actions and modify_world operations an agent needs to do a step kind."""
    if kind == "build":
        return {"claim"}, {"create", "place"}
    if kind == "report":
        return {"claim", "report"}, set()
    if kind == "arrange":
        return {"claim"}, {"move", "rotate"}
    if kind == "remove":
        return {"claim"}, {"remove"}
    return {"claim"}, {"use"}


def eligible(profile, kind):
    actions, ops = requirements(kind)
    return (kind in profile["skills"] and actions <= set(profile["actions"])
            and ops <= set(profile["modify_world"]))


def initial_state(profile):
    return {"location": profile["start"], "energy": MAX_ENERGY, "claim": None, "carrying": None}


def initial_shared(world=None):
    shared = {"tasks": {}, "objects": {}, "messages": [], "next": {"task": 1, "object": 1}}
    if world and "atlasSeed" in world:
        shared["atlas"] = atlas.initial(world)
        for agent, profile in world["agents"].items():
            landmarks.arrive(shared["atlas"], agent, profile["start"], 0)
    return shared


def joined(shared, agent, profile, turn):
    if "atlas" in shared:
        atlas.join(shared["atlas"], agent, profile)
        missions.enroll(shared["atlas"], agent, profile)
        sandbox.enroll(shared["atlas"], agent)
        landmarks.arrive(shared["atlas"], agent, profile["start"], turn)
        atlas.tick(shared["atlas"], turn, agent)


def requests(profile):
    return [{"need": r} if isinstance(r, str) else r for r in profile.get("requests", [])]


# ---- reading state -------------------------------------------------------------------------

def current(task):
    return task["steps"][task["current"]] if task["done"] is None else None


def need_of(world, task):
    return world["needs"][task["need"]]


def place_name(world, key):
    return world["places"][key]["name"]


def _task_object(shared, task):
    obj = shared["objects"].get(task["object"]) if task["object"] else None
    return obj if obj and not obj.get("removed") else None


def _extent(obj, rotation):
    w, d = obj["footprint"]
    a = math.radians(rotation)
    c, s = abs(math.cos(a)), abs(math.sin(a))
    return (c * w + s * d) / 2, (s * w + c * d) / 2


def fits(world, shared, obj, place, x, z, rotation):
    """Reason the object can't stand there, or None."""
    w, d = world["places"][place]["size"]
    ex, ez = _extent(obj, rotation)
    if abs(x) + ex > w / 2 + 1e-9 or abs(z) + ez > d / 2 + 1e-9:
        return f"{obj['name']} doesn't fit inside the {place_name(world, place)} plot there"
    for other in shared["objects"].values():
        if other["id"] == obj["id"] or other.get("removed") or other["place"] != place:
            continue
        ox, oz = _extent(other, other["rotation"])
        if abs(x - other["x"]) < ex + ox + GAP and abs(z - other["z"]) < ez + oz + GAP:
            return f"that spot overlaps {other['name']}"
    return None


def slots(world, shared, obj, place, limit=3):
    """Free spots in a plot, nearest its middle first."""
    w, d = world["places"][place]["size"]
    found = []
    for rotation in (0, 90):
        ex, ez = _extent(obj, rotation)
        xs = [round(i * 0.5, 2) for i in range(-int(w), int(w) + 1) if abs(i * 0.5) + ex <= w / 2]
        zs = [round(i * 0.5, 2) for i in range(-int(d), int(d) + 1) if abs(i * 0.5) + ez <= d / 2]
        for x in xs:
            for z in zs:
                if fits(world, shared, obj, place, x, z, rotation) is None:
                    found.append((abs(x) + abs(z), rotation, x, z))
    found.sort()
    return [{"x": x, "z": z, "rotation": r} for _, r, x, z in found[:limit]]


def evidence(shared):
    """Turns that changed the village for good: finished requests and objects put in place."""
    finished = [t["done"] for t in shared["tasks"].values() if t["done"] is not None]
    placed = [o["placed"] for o in shared["objects"].values() if o["placed"] and not o.get("removed")]
    return sorted(set(finished + placed))


def _ready_requests(roster, shared, agent):
    opened = {t["need"] for t in shared["tasks"].values()}
    done = {t["need"] for t in shared["tasks"].values() if t["done"] is not None}
    return [r["need"] for r in requests(roster[agent])
            if r["need"] not in opened and ("after" not in r or r["after"] in done)]


def _claimable(roster, shared, agent):
    out = []
    for tid in sorted(shared["tasks"], key=lambda t: int(t[1:])):
        step = current(shared["tasks"][tid])
        if step and step["owner"] is None and eligible(roster[agent], step["kind"]):
            out.append(tid)
    return out


# ---- what is legal ---------------------------------------------------------------------------

def _require(condition, message):
    if not condition:
        raise Refused(message)


def _keys(action, *names):
    _require(set(action) == {"type", *names}, f"expected exactly: {', '.join(('type', *names))}")


def _number(value, label):
    _require(type(value) in (int, float) and math.isfinite(value), f"{label} must be a number")
    return value


def _claimed(shared, state, kind):
    claim = state["claim"]
    if not claim:
        return None, None
    task = shared["tasks"][claim["task"]]
    step = current(task)
    return (task, step) if step and step["kind"] == kind else (None, None)


def check(world, roster, shared, agent, state, action):
    """Raise Refused unless this exact action is legal for the agent right now."""
    _require(isinstance(action, dict) and isinstance(action.get("type"), str), "expected an action object")
    profile = roster[agent]
    kind = action["type"]
    allowed = set(profile["actions"]) | ({"modify_world"} if profile["modify_world"] else set())
    _require(kind in allowed, f"{profile['name']} can't {kind}")
    if kind == "rest":
        _keys(action)
        _require(state["energy"] < MAX_ENERGY, "already rested")
        return
    _require(state["energy"] > 0, "too tired; rest first")
    if kind == "travel":
        _keys(action, "target")
        _require(action["target"] in world["places"], "unknown place")
        _require(action["target"] != state["location"], "already there")
    elif kind == "request":
        _keys(action, "need")
        _require(action["need"] in _ready_requests(roster, shared, agent), "not a request you can make now")
    elif kind == "claim":
        _keys(action, "task")
        _require(state["claim"] is None, "finish your current step first")
        _require(action["task"] in _claimable(roster, shared, agent), "nothing you can claim on that task")
    elif kind == "report":
        _keys(action, "task")
        task, step = _claimed(shared, state, "report")
        _require(task and task["id"] == action["task"], "claim the report step first")
        _require(state["location"] == world["post"], f"letters go from {place_name(world, world['post'])}")
    elif kind == "publish":
        _keys(action, "title", "theme", "sources")
        _require((action["title"], action["theme"]) in BOARDS, "unknown board")
        sources = evidence(shared)
        _require(sources and action["sources"] == sources, "publish only new, finished work")
        _require(sources != state.get("site", {}).get("sources"), "nothing new to publish")
    elif kind == "modify_world":
        _check_modify(world, roster, shared, agent, state, action)
    else:
        raise Refused("unknown action")


def _check_modify(world, roster, shared, agent, state, action):
    profile = roster[agent]
    op = action.get("op")
    _require(op in MODIFY_OPS, "unknown modify_world operation")
    _require(op in profile["modify_world"], f"{profile['name']} can't {op} objects")
    here = state["location"]
    if op == "create":
        _keys(action, "op", "task", "design")
        task, step = _claimed(shared, state, "build")
        _require(task and task["id"] == action["task"], "claim a build step first")
        _require(task["object"] is None, "this request already has an object")
        _require(world["places"][here].get("crafting"), "go somewhere with tools to make things")
        try:
            designs.canonical(action["design"], need_of(world, task)["function"])
        except designs.DesignError as exc:
            raise Refused(f"design rejected: {exc}") from None
        return
    _require(action.get("object") in shared["objects"], "unknown object")
    obj = shared["objects"][action["object"]]
    _require(not obj.get("removed"), f"{obj['name']} is gone")
    _require(action.get("revision") == obj["revision"],
             f"{obj['name']} changed (revision {obj['revision']}); look again")
    if op == "place":
        _keys(action, "op", "object", "revision", "x", "z", "rotation")
        _require(obj["carriedBy"] == agent, f"you aren't carrying {obj['name']}")
    else:
        _require(obj["carriedBy"] is None and obj["place"] == here, f"{obj['name']} isn't here")
    if op in ("place", "move", "rotate"):
        if op == "move":
            _keys(action, "op", "object", "revision", "x", "z")
        elif op == "rotate":
            _keys(action, "op", "object", "revision", "rotation")
        x = _number(action.get("x", obj["x"]), "x")
        z = _number(action.get("z", obj["z"]), "z")
        rotation = action.get("rotation", obj["rotation"])
        _require(type(rotation) is int and 0 <= rotation < 360 and rotation % 15 == 0,
                 "rotation must be whole degrees in steps of 15, from 0 to 345")
        reason = fits(world, shared, obj, here, x, z, rotation)
        _require(reason is None, reason)
    elif op == "use":
        _keys(action, "op", "object", "revision", "verb")
        verb = action["verb"]
        _require(verb in designs.FUNCTIONS[obj["function"]]["verbs"], f"you can't {verb} a {obj['function']}")
        _require(verb in profile["skills"], f"{profile['name']} doesn't know how to {verb}")
        if verb == "collect":
            _require(obj["state"].get("items", 0) > 0, f"{obj['name']} is empty")
        if verb == "stock":
            _require(obj["state"].get("items", 0) < 12, f"{obj['name']} is full")
    else:
        _keys(action, "op", "object", "revision")


# ---- applying a legal action -----------------------------------------------------------------

def _say(shared, turn, sender, to, task, text):
    shared["messages"].append({"turn": turn, "from": sender, "to": to, "task": task, "text": text})
    del shared["messages"][:-MESSAGE_LIMIT]


def _announce(world, roster, shared, turn, agent, task):
    """Tell everyone who could take the task's next step."""
    step = current(task)
    if not step:
        return
    need = need_of(world, task)
    for other, profile in roster.items():
        if other != agent and eligible(profile, step["kind"]):
            _say(shared, turn, agent, other, task["id"],
                 f"Ready for you: {PHRASES[step['kind']][0]} the {need['title'].lower()} at "
                 f"{place_name(world, need['place'])}.")


def _finish(world, roster, shared, states, turn, agent, task, did):
    step = current(task)
    step["done"], step["by"] = turn, agent
    states[agent]["claim"] = None
    need = need_of(world, task)
    name = roster[agent]["name"]
    if task["requester"] != agent:
        _say(shared, turn, agent, task["requester"], task["id"], f"{name} {did}.")
    task["current"] += 1
    if task["current"] == len(task["steps"]):
        task["done"] = turn
        if task["requester"] != agent:
            _say(shared, turn, agent, task["requester"], task["id"], f"{need['title']} is complete.")
    else:
        _announce(world, roster, shared, turn, agent, task)


def resolve(world, roster, shared, states, agent, action, turn, *, architect=False, decision=None, replay=False):
    """Apply one legal move to isolated copies of the shared and agent states."""
    if "atlas" in shared:
        expedition = shared["atlas"]
        origin = expedition["people"][agent]["region"]
        kind = action.get("type")
        if architect and world["id"] == missions.WORLD and isinstance(kind, str) and kind in sandbox.CONTROL:
            return sandbox.control(expedition, action, turn,
                                   chronos=(replay and kind == "town_watch") or decision == "Chronos")
        if architect and kind == "start_missions" and world["id"] == missions.WORLD:
            return missions.start(roster, expedition, action, turn)
        if (architect and kind == "deliver_news" and world["id"] == missions.WORLD
                and (replay or decision == "Newsstand")):
            return newsstand.deliver(expedition, action, turn)
        if architect and kind == "review_site":
            return computer.review(expedition, action, turn)
        if architect and isinstance(kind, str) and kind in autonomy.CONTROL:
            return autonomy.control(expedition, action, turn)
        if architect and kind == "edit_explorer":
            result = dashboard.edit(world, roster, expedition, agent, action, turn)
            missions.enroll(expedition, agent, roster[agent])
            return result
        note = None if architect else whispers.pending(shared, agent)
        reconsider = kind in ("stay", "revisit_region")
        if note or reconsider:
            # Old recordings can contain an idle choice before the library opened.
            choices, _ = menu(world, roster, shared, agent, states[agent], include_commons=not reconsider)
            # Private mail isn't in the public event stream. An idle choice
            # still has to be legal against the explorer's recorded geography.
            if not choices and (note or replay):
                choices = whispers.idle_choices(expedition["people"][agent])
            if not whispers.eligible(choices):
                note = None
        move = dict(action)
        if "thought" in move and not architect and kind != "decree":
            inventions.validate_text(move.pop("thought"), 140)
        if reconsider:
            _require(not architect and action in choices, "No expedition to reconsider")
            result = whispers.resume(shared, agent, roster[agent]["name"], action, turn)
        elif not architect and isinstance(kind, str) and kind in inventions.STEPS:
            result = inventions.resolve(roster, shared, states, agent, move, turn)
        elif not architect and isinstance(kind, str) and kind in commons.STEPS:
            result = commons.resolve(roster, expedition, states[agent], agent, move, turn)
        elif not architect and isinstance(kind, str) and kind in missions.STEPS:
            result = missions.resolve(roster, expedition, states[agent], agent, move, turn)
        elif not architect and isinstance(kind, str) and kind in newsstand.STEPS:
            result = newsstand.resolve(roster, expedition, agent, move, turn)
        elif not architect and isinstance(kind, str) and kind in sandbox.STEPS:
            result = sandbox.resolve(roster, expedition, states[agent], agent, move, turn)
        elif not architect and isinstance(kind, str) and kind in autonomy.STEPS:
            result = autonomy.resolve(roster, expedition, states[agent], agent, move, turn)
        elif not architect and isinstance(kind, str) and kind in computer.STEPS:
            _require("thought" not in action or kind != "compose_site", "Proofs cannot include public thoughts")
            result = computer.resolve(roster, expedition, states[agent], agent, move, turn)
        elif kind in ("transfer", "gift", "keep_savings"):
            result = transfers.resolve(roster, expedition, states[agent], agent, move, turn, architect=architect)
        else:
            result = expeditions.resolve(roster, shared, states, agent, move, turn, architect=architect)
        if "thought" in action:
            expedition["people"][agent]["thought"] = {"turn": turn, "text": action["thought"]}
            result["action"] = action
        if note and move in choices:
            note.update(resolved=turn, outcome=result["text"], decision=decision)
        if not architect:
            if "town" in expedition:
                expedition["town"]["clock"] += 1
                works.travel(expedition, agent, origin, expedition["people"][agent]["region"], result)
            missions.observe(expedition, agent, move, turn)
            if kind == "complete_survey":
                sandbox.renew(expedition, agent, turn)
            social.record(expedition, agent, move, turn)
        landmarks.record(expedition, agent, result, turn, origin)
        return result
    _require(not architect, "Architect controls require an atlas")
    state = states[agent]
    check(world, roster, shared, agent, state, action)
    kind = action["type"]
    profile = roster[agent]
    state["energy"] = MAX_ENERGY if kind == "rest" else state["energy"] - 1
    sources = []
    if kind == "rest":
        text = "Rested and recovered."
    elif kind == "travel":
        state["location"] = action["target"]
        text = f"Walked to {place_name(world, action['target'])}."
    elif kind == "request":
        need = world["needs"][action["need"]]
        tid = f"t{shared['next']['task']}"
        shared["next"]["task"] += 1
        task = shared["tasks"][tid] = {
            "id": tid, "need": action["need"], "requester": agent, "opened": turn, "current": 0,
            "steps": [{"kind": k, "owner": None, "claimed": None, "done": None, "by": None} for k in need["steps"]],
            "object": None, "done": None,
        }
        _announce(world, roster, shared, turn, agent, task)
        text = f"Asked the village for {a(need['title'].lower())} at {place_name(world, need['place'])}: {need['brief']}"
    elif kind == "claim":
        task = shared["tasks"][action["task"]]
        step = current(task)
        step["owner"], step["claimed"] = agent, turn
        state["claim"] = {"task": task["id"], "step": task["current"]}
        need = need_of(world, task)
        sources = [task["opened"]]
        if task["requester"] != agent:
            _say(shared, turn, agent, task["requester"], task["id"],
                 f"{profile['name']} will {PHRASES[step['kind']][0]} the {need['title'].lower()}.")
        text = f"Took on the {need['title'].lower()}: I'll {PHRASES[step['kind']][0]} it."
    elif kind == "report":
        task = shared["tasks"][action["task"]]
        need = need_of(world, task)
        sources = [task["opened"]] + [s["done"] for s in task["steps"] if s["done"]]
        cited = ", ".join(f"#{n}" for n in sources)
        names = {roster[task["requester"]]["name"]} | {roster[s["by"]]["name"] for s in task["steps"] if s["by"]}
        helpers = sorted(names - {profile["name"]})
        lines = [f"Dear {world['recipient']},", f"  {need['title']} [{cited}]: {need['outcome']}"]
        if helpers:
            lines.append(f"  Thanks to {', '.join(helpers)}.")
        text = "\n".join(lines + [f"  — {profile['name']}"])
        state["lastReport"] = turn
        _finish(world, roster, shared, states, turn, agent, task, f"wrote home about the {need['title'].lower()}")
    elif kind == "publish":
        sources = action["sources"]
        revision = state.get("site", {}).get("revision", 0) + 1
        state["site"] = {"page": board(world, roster, shared, profile["name"], action), "revision": revision,
                         "turn": turn, "sources": sources}
        text = f"{'Created' if revision == 1 else 'Updated'} my {action['title'].lower()} with {len(sources)} cited changes."
    else:
        text, sources = _modify(world, roster, shared, states, agent, action, turn)
    return {"action": action, "text": text, "sources": sources}


def _modify(world, roster, shared, states, agent, action, turn):
    state = states[agent]
    op = action["op"]
    here = state["location"]
    if op == "create":
        task = shared["tasks"][action["task"]]
        design = designs.canonical(action["design"], need_of(world, task)["function"])
        oid = f"o{shared['next']['object']}"
        shared["next"]["object"] += 1
        shared["objects"][oid] = {
            "id": oid, "name": design["name"], "function": design["function"], "design": design,
            "mesh": designs.digest(design), "footprint": design["footprint"], "size": design["size"],
            "task": task["id"], "creator": agent, "created": turn, "carriedBy": agent,
            "place": None, "x": 0, "z": 0, "rotation": 0, "revision": 1, "placed": None,
            "state": {"items": 0} if design["function"] == "shelf" else {},
        }
        task["object"] = oid
        state["carrying"] = oid
        w, h, d = design["size"]
        solid = sum(1 for p in design["parts"] if not p["cut"])
        return (f"Designed {design['name']}: {solid} parts, {w:g} × {h:g} × {d:g} m.", [task["opened"]])
    obj = shared["objects"][action["object"]]
    obj["revision"] += 1
    task = shared["tasks"].get(obj["task"])
    claim_task, claim_step = (None, None)
    if state["claim"]:
        claim_task = shared["tasks"][state["claim"]["task"]]
        claim_step = current(claim_task)
    owns = claim_task is not None and claim_task is task and claim_step is not None
    where = place_name(world, here)
    if op == "place":
        obj.update(carriedBy=None, place=here, x=action["x"], z=action["z"], rotation=action["rotation"], placed=turn)
        state["carrying"] = None
        text = f"Placed {obj['name']} at {where}."
        if owns and claim_step["kind"] == "build" and here == need_of(world, task)["place"]:
            _finish(world, roster, shared, states, turn, agent, task, f"built {obj['name']} at {where}")
        return text, [obj["created"]]
    if op in ("move", "rotate"):
        obj.update(x=action.get("x", obj["x"]), z=action.get("z", obj["z"]), rotation=action.get("rotation", obj["rotation"]))
        text = f"{'Moved' if op == 'move' else 'Turned'} {obj['name']} at {where}."
        if owns and claim_step["kind"] == "arrange":
            _finish(world, roster, shared, states, turn, agent, task, f"arranged {obj['name']}")
        return text, [obj["placed"] or obj["created"]]
    if op == "remove":
        obj.update(removed=turn, place=None)
        text = f"Took down {obj['name']} at {where}."
        if owns and claim_step["kind"] == "remove":
            _finish(world, roster, shared, states, turn, agent, task, f"took down {obj['name']}")
        return text, [obj["placed"] or obj["created"]]
    verb = action["verb"]
    items = obj["state"].get("items", 0)
    if verb == "stock":
        obj["state"]["items"] = min(items + 3, 12)
        text = f"Stocked {obj['name']}: {obj['state']['items']} parcels waiting."
    elif verb == "collect":
        obj["state"]["items"] = items - 1
        text = f"Collected a parcel from {obj['name']}; {items - 1} left."
    else:
        obj["state"][verb] = obj["state"].get(verb, 0) + 1
        text = f"{PHRASES[verb][1][0].upper()}{PHRASES[verb][1][1:]} {obj['name']} at {where}."
    if owns and claim_step["kind"] == verb:
        _finish(world, roster, shared, states, turn, agent, task, f"{PHRASES[verb][1]} {obj['name']}")
    return text, [obj["placed"] or obj["created"]]


def board(world, roster, shared, author, action):
    """Freeze a declarative page from finished work, in the preview renderer's format."""
    done, underway, made = [], [], []
    for task in sorted(shared["tasks"].values(), key=lambda t: t["opened"]):
        need = need_of(world, task)
        if task["done"] is not None:
            done.append({"name": need["title"], "text": need["outcome"], "source": task["done"]})
        elif any(s["done"] for s in task["steps"]):
            step = current(task)
            underway.append({"name": need["title"], "text": f"Next: {PHRASES[step['kind']][0]} it.",
                             "source": max(s["done"] for s in task["steps"] if s["done"])})
    for obj in shared["objects"].values():
        if obj["placed"] and not obj.get("removed"):
            made.append({"name": obj["name"], "text": f"A {obj['function']} by {roster[obj['creator']]['name']} at "
                         f"{place_name(world, obj['place'])}.", "source": obj["placed"]})
    sections = [{"heading": h, "items": items[:64]} for h, items in
                (("Finished", done), ("Underway", underway), ("Made in the village", made)) if items]
    return {"title": action["title"], "theme": action["theme"], "author": author, "sections": sections}


# ---- policy: purposeful next moves ---------------------------------------------------------

def menu(world, roster, shared, agent, state, *, include_commons=True):
    """(choices, reason). Choices are concrete legal proposals; a create choice has no design yet."""
    if "atlas" in shared:
        # Scheduling priority changes, but historical expedition commands remain legal on replay.
        expedition = shared["atlas"]
        on_delivery = expedition.get("town", {}).get("agendas", {}).get(agent, {}).get("claim")
        options = (sandbox.choices(expedition, agent, state["energy"]) if on_delivery else
                   inventions.agenda(expedition, roster, agent, state["energy"]))
        if not options and include_commons:
            options = (newsstand.choices(expedition, agent)
                       or sandbox.choices(expedition, agent, state["energy"])
                       or commons.choices(expedition, agent, state["energy"])
                       or transfers.choices(expedition, agent, state["energy"])
                       or missions.choices(expedition, agent, state["energy"])
                       or autonomy.choices(expedition, agent, state["energy"]))
        if not options:
            p = expedition["people"][agent]
            options = expeditions.choices(expedition, agent, roster[agent], state["energy"])
            options = commons.apply_lessons(expedition, p, social.prefer(p, missions.prioritize(expedition, p, options)))
        if not options and include_commons:
            options = sandbox.review(expedition, agent, state["energy"])
        waiting = "Between plans" if expedition.get("life") else "Atlas complete · watching for new discoveries"
        return options, "" if options else waiting
    if state["energy"] == 0:
        return [{"type": "rest"}], ""
    here = state["location"]

    def go(place, why):
        return ([{"type": "travel", "target": place}], "") if place != here else ([], why)

    claim = state["claim"]
    if claim:
        task = shared["tasks"][claim["task"]]
        step, need = current(task), need_of(world, task)
        kind = step["kind"]
        obj = _task_object(shared, task)
        if kind == "build":
            if task["object"] is None:
                crafting = [k for k, p in world["places"].items() if p.get("crafting")]
                if here in crafting:
                    return [{"type": "modify_world", "op": "create", "task": task["id"]}], ""
                return go(crafting[0], "")
            if obj and obj["carriedBy"] == agent:
                if here != need["place"]:
                    return go(need["place"], "")
                spots = slots(world, shared, obj, here)
                if not spots:
                    return [], f"No room at {place_name(world, here)} for {obj['name']}"
                return [{"type": "modify_world", "op": "place", "object": obj["id"], "revision": obj["revision"], **s}
                        for s in spots], ""
            return [], f"{need['title']} has no object to place"
        if kind == "report":
            if here != world["post"]:
                return go(world["post"], "")
            return [{"type": "report", "task": task["id"]}], ""
        if not obj or obj["place"] is None:
            return [], f"Waiting for the {need['title'].lower()} to be in place"
        if here != obj["place"]:
            return go(obj["place"], "")
        if kind == "remove":
            return [{"type": "modify_world", "op": "remove", "object": obj["id"], "revision": obj["revision"]}], ""
        if kind == "arrange":
            options = [{"type": "modify_world", "op": "rotate", "object": obj["id"], "revision": obj["revision"],
                        "rotation": (obj["rotation"] + r) % 360} for r in (90, 180, 270)]
            options = [o for o in options if fits(world, shared, obj, here, obj["x"], obj["z"], o["rotation"]) is None]
            return options, "" if options else f"No way to turn {obj['name']} here"
        if kind == "collect" and not obj["state"].get("items"):
            return [], f"{obj['name']} is empty"
        return [{"type": "modify_world", "op": "use", "object": obj["id"], "revision": obj["revision"], "verb": kind}], ""
    profile = roster[agent]
    if "claim" in profile["actions"]:
        open_tasks = _claimable(roster, shared, agent)
        if open_tasks:
            return [{"type": "claim", "task": t} for t in open_tasks], ""
    if "request" in profile["actions"]:
        ready = _ready_requests(roster, shared, agent)
        if ready:
            return [{"type": "request", "need": n} for n in ready], ""
    if "publish" in profile["actions"]:
        sources = evidence(shared)
        if sources and sources != state.get("site", {}).get("sources"):
            return [{"type": "publish", "title": t, "theme": th, "sources": sources} for t, th in BOARDS], ""
    return [], "Waiting for news"


def describe(world, roster, shared, action, agent=None):
    """Short label for a proposal, for status panels and local model menus."""
    if "atlas" in shared:
        expedition = shared["atlas"]
        if (agent and sandbox.active(expedition) and "energy" in action and action.get("target") in expedition["regions"]):
            hours, saved = works.duration(expedition, expedition["people"][agent]["region"], action["target"])
            return (f"{action['type'].replace('_', ' ')} to {expedition['regions'][action['target']]['name']} · "
                    f"{hours}h ({sum(saved.values())}h saved) · {action['energy']} energy")
        if action["type"] == "stay":
            return "stay here and wait for discoveries"
        if action["type"] == "revisit_region":
            return "resume fieldwork at " + shared["atlas"]["regions"][action["target"]]["name"]
        if action["type"] in inventions.STEPS:
            return inventions.describe(shared["atlas"], action)
        if action["type"] in commons.STEPS:
            return commons.describe(shared["atlas"], action)
        if action["type"] in missions.STEPS:
            return missions.describe(shared["atlas"], agent, action)
        if action["type"] in newsstand.STEPS:
            return newsstand.describe(shared["atlas"], action)
        if action["type"] in sandbox.STEPS:
            return sandbox.describe(shared["atlas"], action)
        if action["type"] in autonomy.STEPS:
            return autonomy.describe(shared["atlas"], action)
        if action["type"] in computer.STEPS:
            return computer.describe(shared["atlas"], action)
        if action["type"] in ("gift", "keep_savings"):
            return transfers.describe(shared["atlas"], action)
        return expeditions.describe(shared["atlas"], action)
    kind = action["type"]
    if kind == "travel":
        return f"walk to {place_name(world, action['target'])}"
    if kind == "claim":
        task = shared["tasks"][action["task"]]
        return f"{PHRASES[current(task)['kind']][0]} the {need_of(world, task)['title'].lower()}"
    if kind == "request":
        return f"ask for {a(world['needs'][action['need']]['title'].lower())}"
    if kind == "report":
        return f"write home about the {need_of(world, shared['tasks'][action['task']])['title'].lower()}"
    if kind == "publish":
        return f"update the {action['title'].lower()}"
    if kind == "modify_world":
        op = action["op"]
        if op == "create":
            return f"design the {need_of(world, shared['tasks'][action['task']])['title'].lower()}"
        name = shared["objects"][action["object"]]["name"]
        if op == "place":
            return f"place {name} at x {action['x']:g}, z {action['z']:g}, facing {action['rotation']}°"
        if op == "use":
            return f"{PHRASES[action['verb']][0]} {name}"
        return f"{op} {name}"
    return kind


def public(world, roster, joined, shared, states, turn):
    """Everything any viewer may see: positions, claims, tasks, objects and messages."""
    agents = {}
    settled = True
    for agent, profile in roster.items():
        state = states[agent]
        choices, reason = menu(world, roster, shared, agent, state)
        settled &= not choices
        claim = None
        if state["claim"]:
            task = shared["tasks"][state["claim"]["task"]]
            claim = {"task": task["id"], "kind": current(task)["kind"], "title": need_of(world, task)["title"]}
        agents[agent] = {
            "name": profile["name"], "role": profile["role"], "goal": profile["goal"],
            "avatar": profile.get("avatar"), "color": profile.get("color"), "skills": profile["skills"],
            "location": state["location"], "energy": state["energy"], "claim": claim,
            "carrying": state["carrying"], "joined": joined[agent],
            "next": describe(world, roster, shared, choices[0], agent) if choices else None,
            "waiting": None if choices else reason,
        }
    tasks = {}
    for tid, task in shared["tasks"].items():
        need = need_of(world, task)
        step = current(task)
        waiting = None
        if step and step["owner"] is None:
            able = [p["name"] for p in roster.values() if eligible(p, step["kind"])]
            waiting = (f"No one here can {PHRASES[step['kind']][0]} it yet" if not able else
                       f"Open for {', '.join(able)}")
        tasks[tid] = {**task, "title": need["title"], "brief": need["brief"], "place": need["place"],
                      "function": need["function"], "waiting": waiting}
    return {
        "format": "village", "agents": agents, "order": list(roster), "tasks": tasks,
        "objects": shared["objects"], "messages": shared["messages"][-40:], "settled": settled,
    }


def view(world, data, focus=None, pub=None):
    """A viewer frame: the public village plus one agent's private journal, inbox, site and letter.

    data holds turn, roster, joined, shared, states, journals (per agent) and moments (by turn).
    """
    roster, states, shared = data["roster"], data["states"], data["shared"]
    focus = focus if focus in roster else next(iter(roster))
    state, profile = states[focus], roster[focus]
    pub = pub or public(world, roster, data["joined"], shared, states, data["turn"])
    journal = data["journals"].get(focus, [])
    last = state.get("lastReport")
    letter = data["moments"].get(last) if last else None
    wanted = {n for e in journal for n in e["sources"]} | set(letter["sources"] if letter else ())
    return {
        "world": world["id"], "worldName": world["name"], "turn": data["turn"],
        "minutes": shared.get("atlas", {}).get("town", {}).get("clock", data["turn"]) * world["minutesPerTurn"],
        "recipient": world["recipient"], "post": world["post"],
        "places": world["places"], "maxEnergy": MAX_ENERGY,
        "needs": {k: {"title": n["title"], "place": n["place"], "function": n["function"]}
                  for k, n in world["needs"].items()},
        **pub,
        **({"atlas": shared["atlas"], "speed": shared["atlas"]["speed"]} if "atlas" in shared else {}),
        "agent": focus, "name": profile["name"], "role": profile["role"], "goal": profile["goal"],
        "canPublish": "publish" in profile["actions"], "energy": state["energy"], "location": state["location"],
        "site": state.get("site"), "journal": journal,
        "inbox": [m for m in shared["messages"] if m["to"] == focus][-30:],
        "letter": letter, "moments": {n: data["moments"][n] for n in sorted(wanted) if n in data["moments"]},
        "latest": _public_event(data.get("latest")),
    }


def _public_event(event):
    """The newest world event for status bars: who acted and how it was decided, not what they wrote."""
    if not event:
        return None
    return {k: event[k] for k in ("version", "agent", "location", "decision") if k in event} | \
        {"action": {k: v for k, v in event["action"].items() if k != "design"}}


def arrival(world, profile):
    return f"{profile['name']} arrived at {place_name(world, profile['start'])}."

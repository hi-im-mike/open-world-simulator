"""World rules. Proposals contain no free text, state patches or effects."""

import json

MAX_ENERGY = 5


class Refused(ValueError):
    """The proposal cannot be applied to the current state."""


def initial_state(agent):
    return {"location": agent["start"], "energy": MAX_ENERGY, "reportPressure": 0, "memory": {}}


def followups(people, memory):
    """After the first letter, visit each person once before filing another."""
    if memory.keys() != people.keys() or not all("reported" in m for m in memory.values()):
        return []
    return [key for key, m in memory.items() if m.get("checked") == m.get("checkReported")]


def available(world, agent, state):
    here = state["location"]
    memory = state["memory"]
    choices = []
    if state["energy"] < MAX_ENERGY:
        choices.append({"type": "rest"})
    if state["energy"] > 0:
        for place in world["places"]:
            if place != here:
                choices.append({"type": "travel", "target": place})
        for key, person in world["people"].items():
            if key not in memory and person["meetAt"] == here:
                choices.append({"type": "listen", "target": key})
            if key in memory and "helped" not in memory[key] and person["helpAt"] == here:
                choices.append({"type": "help", "target": key})
        due = followups(world["people"], memory)
        for key in due:
            if world["people"][key]["meetAt"] == here:
                choices.append({"type": "listen", "target": key, "followUp": True})
        if not due and here == world["post"] and any(pending(m) for m in memory.values()):
            choices.append({"type": "report"})
        if "publish" in agent["actions"]:
            from . import sites
            choices.extend(sites.choices(memory, state.get("site")))
    return [choice for choice in choices if choice["type"] in agent["actions"]]


def pending(entry):
    return ("helped" in entry and "reported" not in entry or
            entry.get("checked") != entry.get("checkReported"))


def resolve(world, agent, state, action, turn):
    """Apply one legal move to an isolated checkpoint; cite turns within this world."""
    # JSON comparison also distinguishes true, 1 and 1.0 in evidence lists.
    proposal = json.dumps(action, sort_keys=True)
    if not any(proposal == json.dumps(a, sort_keys=True) for a in available(world, agent, state)):
        raise Refused("action not available")

    kind = action["type"]
    target = action.get("target")
    memory = state["memory"]
    sources = []
    state["energy"] = MAX_ENERGY if kind == "rest" else state["energy"] - 1
    state["reportPressure"] = 0 if kind == "report" else min(100, state["reportPressure"] + 10)

    if kind == "rest":
        text = "Rested and recovered."
    elif kind == "travel":
        state["location"] = target
        text = f"Arrived at {world['places'][target]}."
    elif kind == "listen" and action.get("followUp"):
        entry = memory[target]
        entry["checks"] = entry.get("checks", 0) + 1
        entry["checked"] = turn
        sources = [entry["heard"], entry["helped"]]
        name = world["people"][target]["name"]
        text = f"Check-in {entry['checks']} with {name}. We revisited the promise: {entry['request']}"
    elif kind == "listen":
        person = world["people"][target]
        memory[target] = {
            "heard": turn, "lesson": person["lesson"],
            "request": person["request"], "helpAt": person["helpAt"],
        }
        text = f"{person['name']}: “{person['lesson']}” Promised: {person['request']}"
    elif kind == "help":
        person = world["people"][target]
        entry = memory[target]
        entry.update(helped=turn, outcome=person["outcome"])
        sources.append(entry["heard"])
        text = f"Kept my promise to {person['name']}: {entry['outcome']}"
    elif kind == "publish":
        from . import sites
        sources = action["sources"]
        revision = state.get("site", {}).get("revision", 0) + 1
        page = sites.build(agent["name"], world["people"], memory, action)
        state["site"] = {"page": page, "revision": revision, "turn": turn, "sources": sources}
        verb = "Created" if revision == 1 else "Updated"
        text = f"{verb} my {action['title'].lower()} with {len(memory)} " + (
            "entry." if len(memory) == 1 else "entries."
        )
    elif kind == "report":
        lines = [f"Dear {world['recipient']},"]
        for key, entry in memory.items():
            if pending(entry):
                name = world["people"][key]["name"]
                if "checked" in entry:
                    sources.extend([entry["helped"], entry["checked"]])
                    lines.append(f"  {name} [#{entry['helped']}, #{entry['checked']}]: "
                                 f"Check-in {entry['checks']} about our work: {entry['request']}")
                    entry["checkReported"] = entry["checked"]
                else:
                    sources.extend([entry["heard"], entry["helped"]])
                    lines.append(f"  {name} [#{entry['heard']}, #{entry['helped']}]: {entry['outcome']}")
                    entry["reported"] = turn
        state["lastReport"] = turn
        text = "\n".join(lines + [f"  — {agent['name']}"])
    else:
        raise Refused("unknown action")
    return {"action": action, "text": text, "sources": sources}


def propose(view):
    """Maintain a board of promises, keep them, meet people nearby, then write home."""
    here = view["location"]
    memory = view["memory"]
    for option in view["available"]:
        if option["type"] == "publish" and "kept" in option["sections"]:
            return option

    def at(place, kind, target=None):
        if place != here:
            return {"type": "travel", "target": place}
        return {"type": kind, "target": target} if target else {"type": kind}

    for key, entry in memory.items():
        if "helped" not in entry:
            return at(entry["helpAt"], "help", key)
    unknown = {k: p["meetAt"] for k, p in view["people"].items() if k not in memory}
    if unknown:
        key = min(unknown, key=lambda k: (unknown[k] != here, unknown[k], k))
        return at(unknown[key], "listen", key)
    if any(pending(m) for m in memory.values()):
        return at(view["post"], "report")
    return None


def choose(view):
    action = propose(view)
    if action and not view["energy"]:
        action = {"type": "rest"}
    return action if action in view["available"] else None

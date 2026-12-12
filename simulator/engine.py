"""World rules. Proposals contain no free text, state patches or effects."""

MAX_ENERGY = 5


class Refused(ValueError):
    """The proposal cannot be applied to the current state."""


def initial_state(agent):
    return {"location": agent["start"], "energy": MAX_ENERGY, "reportPressure": 0, "memory": {}}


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
        if here == world["post"] and any(pending(m) for m in memory.values()):
            choices.append({"type": "report"})
    return [choice for choice in choices if choice["type"] in agent["actions"]]


def pending(entry):
    return "helped" in entry and "reported" not in entry


def resolve(world, agent, state, action, turn):
    """Apply one legal move to an isolated checkpoint; cite turns within this world."""
    if action not in available(world, agent, state):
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
    elif kind == "report":
        lines = [f"Dear {world['recipient']},"]
        for key, entry in memory.items():
            if pending(entry):
                name = world["people"][key]["name"]
                sources.extend([entry["heard"], entry["helped"]])
                lines.append(f"  {name} [#{entry['heard']}, #{entry['helped']}]: {entry['outcome']}")
                entry["reported"] = turn
        text = "\n".join(lines + [f"  — {agent['name']}"])
    else:
        raise Refused("unknown action")
    return {"action": action, "text": text, "sources": sources}


def propose(view):
    """Offline policy: keep promises first, meet people nearby, then write home."""
    here = view["location"]
    memory = view["memory"]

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

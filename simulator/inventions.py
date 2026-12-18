"""Cooperative Atlas projects. Only recorded actions change a plan or move supplies."""

from collections import Counter, deque
import json

from . import atlas, designs, expeditions, works
from .engine import Refused


MODULES = ("banner", "lantern", "canopy", "cargo", "finial")
RECIPES = {
    "ferry": {"pine": 2, "copper": 1},
    "mill": {"pine": 2},
    "exchange": {"copper": 2},
}
STEPS = {"propose_project", "design_project", "publish_project", "supply_project",
         "travel_project", "rest_project", "collect_project", "build_project", "expire_project"}
CREATIVE = {"design_project", "publish_project"}
TOUR_PROJECTS = 12
PROJECT_GAP = 80


def active(a):
    plans = a.get("inventions")
    if plans and plans[-1]["stage"] not in ("complete", "expired"):
        return plans[-1]
    return None


def needed(plan):
    return Counter(plan["requires"]) - Counter(c["material"] for c in plan["contributions"])


def proposals(a, roster):
    """Choose an unmet need in surveyed territory, not a preassigned story or cast."""
    plans = a.get("inventions", [])
    # Preserve the original expedition pacing and replay. Once town life begins,
    # each unserved site can make a proposal; no lifetime count closes the board.
    if (not a.get("policy", {}).get("invention", True)
            or (a.get("life") and not a.get("policy", {}).get("enabled", True))
            or (not a.get("life") and len(plans) >= TOUR_PROJECTS)
            or a["turn"] < (plans[-1]["id"] + PROJECT_GAP if plans else 48)):
        return []
    makers = [key for key, profile in roster.items() if {"create", "place"} <= set(profile["modify_world"])]
    if not makers or len(roster) < 2:
        return []
    designer = makers[len(plans) % len(makers)]
    publishers = [key for key, p in roster.items() if p["ambition"] == "prosper"] or list(roster)
    publisher = publishers[len(plans) % len(publishers)]
    stock = Counter()
    for p in a["people"].values():
        stock.update(p["inventory"])
    built = {plan["region"] for plan in plans}
    known = {k: r for k, r in a["regions"].items() if r["discovered"] is not None}
    options = []
    for kind, recipe in RECIPES.items():
        if not Counter(recipe) <= stock:
            continue
        for key, region in known.items():
            if key in built or key == "home":
                continue
            action = {"type": "propose_project", "kind": kind, "region": key,
                      "designer": designer, "publisher": publisher}
            if kind == "ferry":
                if region["biome"] != "islands":
                    continue
                ports = [dest for dest, r in known.items() if r["settlement"] and dest != key
                         and dest not in expeditions.neighbors(a, key)]
                if not ports:
                    continue
                action["target"] = ports[0]
            elif kind == "mill":
                if "pine" not in region["deposits"]:
                    continue
            elif not region["settlement"]:
                continue
            options.append(action)
            break
    # Try a new capability before repeating a past build.
    fresh = [o for o in options if not any(p["kind"] == o["kind"] and p["stage"] == "complete" for p in plans)]
    if fresh and fresh[0]["kind"] == "ferry":
        return fresh[:1]  # Prioritize connecting the first island to the trade network.
    return fresh or options


def effect(a, action):
    region = a["regions"][action["region"]]["name"]
    if "wood" in action:
        return f"{region}: {works.benefit(action)}."
    if action["kind"] == "ferry":
        target = a["regions"][action["target"]]["name"]
        return f"Open a one-energy ferry route between {region} and {target}."
    if action["kind"] == "mill":
        return f"Restore two extra pine per season in {region}, up to capacity."
    return f"Earn two extra gold on each guild sale in {region}."


def next_hop(a, here, goal):
    """Shared survey routes let the builder reach the work site without teleporting."""
    queue = deque([(here, None)])
    seen = {here}
    while queue:
        key, first = queue.popleft()
        for dest in expeditions.neighbors(a, key):
            if dest in seen or a["regions"][dest]["discovered"] is None:
                continue
            if dest == goal:
                return first or dest
            seen.add(dest)
            queue.append((dest, first or dest))
    return None


def agenda(a, roster, agent, energy):
    p = a["people"][agent]
    if p["offer"] or p["petition"] or not energy:
        return []
    plan = active(a)
    if not plan:
        if works.enabled(a):
            return works.proposals(a, roster, agent)
        return proposals(a, roster)
    step = {"project": plan["id"]}
    if a["turn"] >= plan["deadline"]:
        return [{"type": "expire_project", **step}]
    stage = plan["stage"]
    if stage == "design" and agent == plan["designer"]:
        return [{"type": "design_project", **step}]
    if stage == "publish" and agent == plan["publisher"]:
        return [{"type": "publish_project", **step}]
    if stage == "collect":
        # The published page is the actual order book. Ship only its open lines.
        missing = needed(plan)
        if "wood" in plan:
            donors = {c["agent"] for c in plan["contributions"]}
            if plan["kind"] in works.LANDMARKS and agent in donors and len(donors) == 1:
                return []
            if not p["inventory"].get("pine"):
                # Dispatch a local load from the common lumberyard, not a free grant.
                if a["regions"]["home"]["deposits"]["pine"]["stock"] <= 2:
                    return []
                return [{"type": "supply_project", **step, "material": "pine", "yard": True}]
        available = [{"type": "supply_project", **step, "material": key}
                     for key in missing if p["inventory"].get(key)]
        if available:
            return available
        if not any(other["inventory"].get(key) for other in a["people"].values() for key in missing):
            # No stock anywhere and no remaining expeditions to replenish it.
            if all(len(other["completed"]) == len(a["regions"]) for other in a["people"].values()):
                return [{"type": "expire_project", **step}]
    if stage == "build" and agent == plan["designer"]:
        if "opens" in plan and a["town"]["clock"] < plan["opens"]:
            return []
        goal = plan["region"] if "collected" in plan else "home"
        if p["region"] == goal:
            return [{"type": "build_project" if "collected" in plan else "collect_project", **step}]
        dest = next_hop(a, p["region"], goal)
        if not dest:
            return [{"type": "expire_project", **step}]
        cost = expeditions.travel_cost(a, p["region"], dest)
        if cost > energy:
            return [{"type": "rest_project", **step}]
        return [{"type": "travel_project", "target": dest, "energy": cost, **step}]
    return []


def describe(a, action):
    kind = action["type"]
    if kind == "propose_project":
        return f"Propose a {action['kind']}: {effect(a, action)}"
    plan = active(a)
    label = kind.replace("_project", "").capitalize()
    if kind == "supply_project":
        label = f"Ship one {a['materials'][action['material']]['name']} for"
    if kind == "travel_project":
        label = f"Travel to {a['regions'][action['target']]['name']} for"
    return f"{label} {plan['title'] if plan else 'project'}"


def validate_text(value, limit):
    if (not isinstance(value, str) or not value.strip() or len(value) > limit
            or not value.isprintable() or any(c in value for c in "<>")):
        raise Refused("Invalid public text")
    return value


def validate_draft(kind, draft):
    """Only bounded prose and modular design data, never executable pages or effects."""
    limits = {"title": 48, "purpose": 160} if kind == "design_project" else {"headline": 64, "body": 200}
    fields = set(limits) | ({"color", "modules"} if kind == "design_project" else set())
    if not isinstance(draft, dict) or set(draft) != fields:
        raise Refused("Unexpected project fields")
    for key, limit in limits.items():
        validate_text(draft[key], limit)
    if kind == "design_project":
        mods = draft["modules"]
        if (not isinstance(mods, list) or not 1 <= len(mods) <= 3 or any(m not in MODULES for m in mods)
                or len(set(mods)) != len(mods) or not isinstance(draft["color"], str)
                or not designs.COLOR.fullmatch(draft["color"])):
            raise Refused("Invalid design modules or color")
    return draft


def build(shared, plan, turn):
    from . import blueprints

    a = shared["atlas"]
    key, kind = plan["region"], plan["kind"]
    region = a["regions"][key]
    design = blueprints.design(plan)
    oid = f"o{shared['next']['object']}"
    shared["next"]["object"] += 1
    shared["objects"][oid] = {
        "id": oid, "region": key, "name": plan["title"], "function": kind,
        "design": design, "mesh": designs.digest(design), "size": design["size"], "footprint": design["footprint"],
        "x": 5.8, "z": 11.4 if kind == "ferry" else 1, "rotation": 0, "place": None, "task": None, "carriedBy": None,
        "creator": plan["designer"], "revision": 1, "created": turn, "placed": turn, "state": {},
    }
    if kind == "ferry":
        if "wood" in plan:
            a["routes"] = [pair for pair in a["routes"] if set(pair) != {key, plan["target"]}]
        a["routes"].append([key, plan["target"]])
    elif kind == "mill":
        region["mill"] = oid
    elif kind == "exchange":
        region["exchange"] = oid
    if "wood" in plan:
        plan["finishedAt"] = a["town"]["clock"]
        occupied = [p for p in works.built(a) if p["region"] == key]
        obj = shared["objects"][oid]
        obj.update(x=5.8 - 3 * (len(occupied) % 4), z=7.5 + 3 * (len(occupied) // 4))
        if kind in works.TIERS:
            region["tier"] = works.TIERS.index(kind) + 1
            for old in occupied:
                if old["kind"] in works.TIERS:
                    old["retired"] = turn
                    prior = shared["objects"].pop(old["object"])
                    obj.update(x=prior["x"], z=prior["z"])
    for material, amount in plan["requires"].items():
        a["materials"][material]["demand"] += amount
        atlas.price(a, material)
    plan.update(stage="complete", completed=turn, object=oid)


def resolve(roster, shared, states, agent, action, turn):
    a = shared["atlas"]
    p, state = a["people"][agent], states[agent]
    kind = action["type"]
    candidate = dict(action)
    draft = validate_draft(kind, candidate.pop("draft")) if kind in CREATIVE and "draft" in candidate else None
    if not any(json.dumps(candidate, sort_keys=True) == json.dumps(option, sort_keys=True)
               for option in agenda(a, roster, agent, state["energy"])):
        raise Refused("The project or its requirements have changed")
    plan = active(a)
    state["energy"] -= action.get("energy", 1)
    if kind == "propose_project":
        site, design = action["region"], action["kind"]
        title = f"{a['regions'][site]['name']} {design}"
        supplies = {"pine": action["wood"]} if "wood" in action else RECIPES[design].copy()
        plan = {**action, "id": turn, "title": title, "proposer": agent, "stage": "design",
                "effect": effect(a, action), "purpose": effect(a, action), "color": "#e3aa47",
                "requires": supplies, "contributions": [], "deadline": turn + max(64, 24 * len(roster))}
        if "wood" in action:
            plan.update(startedAt=a["town"]["clock"], uses=0, saved=0, benefit=0, ratings=[])
            if design in works.LANDMARKS:
                plan.update(opens=plan["startedAt"] + 3 * 48, deadline=turn + 480)
        del plan["type"]
        a.setdefault("inventions", []).append(plan)
        text = f"Proposed {title}. {plan['effect']} Asked {roster[plan['designer']]['name']} to design it."
    elif kind == "design_project":
        plan.update(draft or {"modules": ["lantern", "banner"]}, stage="publish")
        text = f"Designed {plan['title']} with {', '.join(plan['modules'])}. {plan['purpose']}"
    elif kind == "publish_project":
        site = draft or {"headline": "Help build " + plan["title"], "body": plan["purpose"]}
        plan.update(site={**site, "turn": turn}, stage="collect")
        order = ", ".join(f"{qty} {a['materials'][key]['name']}" for key, qty in plan["requires"].items())
        text = f"Published a supply page for {plan['title']}: requesting {order}."
    elif kind == "supply_project":
        key = action["material"]
        if action.get("yard"):
            a["regions"]["home"]["deposits"]["pine"]["stock"] -= 1
            color = a["materials"]["pine"]["colors"][0]
            atlas.price(a, "pine")
        else:
            color = expeditions.take(p, key)
        contribution = {"turn": turn, "agent": agent, "material": key, "color": color}
        if action.get("yard"):
            contribution["yard"] = True
        plan["contributions"].append(contribution)
        if not needed(plan):
            plan["stage"] = "build"
        text = f"Sent one {a['materials'][key]['name']} to {plan['title']} through the supply page."
    elif kind == "rest_project":
        state["energy"] = expeditions.MAX_ENERGY
        text = f"Rested before the trip to build {plan['title']}."
    elif kind == "collect_project":
        plan["collected"] = turn
        text = f"Collected the supplies for {plan['title']} from the Community Pantry."
    elif kind == "travel_project":
        p["region"] = action["target"]
        if p["region"] not in p["visited"]:
            p["visited"].append(p["region"])
        text = f"Travelled to {a['regions'][p['region']]['name']} to build {plan['title']}."
    elif kind == "build_project":
        build(shared, plan, turn)
        text = f"Completed {plan['title']}. {plan['effect']}"
    else:
        for c in plan["contributions"]:
            if c.get("yard"):
                pine = a["regions"]["home"]["deposits"]["pine"]
                pine["stock"] = min(pine["capacity"], pine["stock"] + 1)
                atlas.price(a, "pine")
            else:
                expeditions.give(a["people"][c["agent"]], c["material"], c["color"])
        plan.update(stage="expired", expired=turn)
        text = f"Closed {plan['title']} and returned all unused supplies."
    region = p["region"] if kind in ("travel_project", "rest_project", "collect_project") else plan["region"]
    atlas.record(a, turn, agent, roster[agent]["name"], text, region)
    atlas.tick(a, turn, agent)
    return {"action": action, "text": text, "sources": [], "region": region,
            "project": plan["id"]}

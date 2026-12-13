"""Millbrook's shared objects. Contents change only on accepted, on-site actions."""

import json

from . import atlas, expeditions, inventions, social
from .engine import Refused


LIBRARY = "place:library"
WELL = "feature:well"
CAPACITY = 24
STUDY_LIMIT = 3
STEPS = {"return_home", "rest_home", "write_guide", "read_guide", "make_wish"}


def contents(a, key):
    return a.get("containers", {}).get(key, [])


def choices(a, agent, energy):
    p = a["people"][agent]
    if not energy or p["petition"] or p["offer"]:
        return []
    library, well = contents(a, LIBRARY), contents(a, WELL)
    finished = len(p["completed"]) == len(a["regions"])
    own = next((b for b in library if b["author"] == agent), None)
    actions = []
    if finished and not own and len(library) < CAPACITY:
        # Only a personally inspected material in a completed survey can be cited.
        covered = {(b["region"], b["material"]) for b in library}
        for region in p["completed"]:
            note = p["known"].get(region, {})
            if "selected" in note:
                actions.append({"type": "write_guide", "region": region, "material": note["selected"]})
        fresh = [o for o in actions if (o["region"], o["material"]) not in covered]
        actions = fresh or actions
    elif (finished and own and p["gold"] > 0 and len(well) < CAPACITY
          and not any(w["author"] == agent for w in well)):
        actions = [{"type": "make_wish", "book": own["turn"]}]
    if p["region"] != "home":
        if not actions:
            return []
        # Completed explorers walk the actual route home, including ferries.
        dest = inventions.next_hop(a, p["region"], "home")
        if not dest:
            return []
        cost = expeditions.travel_cost(a, p["region"], dest)
        if cost > energy:
            return [{"type": "rest_home"}]
        return [{"type": "return_home", "target": dest, "energy": cost}]
    if actions:
        return actions
    studies = p.get("studies", [])
    if len(studies) >= STUDY_LIMIT:
        return []
    unread = [book for book in library if book["author"] != agent and book["turn"] not in studies]
    unread.sort(key=lambda b: (b["region"] in p["completed"], b["region"] in p["reports"]))
    return [{"type": "read_guide", "book": b["turn"]} for b in unread[:6]]


def book_for(a, action):
    return next(book for book in contents(a, LIBRARY) if book["turn"] == action["book"])


def topic(a, entry):
    return f"{a['materials'][entry['material']]['name']} in {a['regions'][entry['region']]['name']}"


def studied(a, p):
    return [b for b in contents(a, LIBRARY) if b["turn"] in p.get("studies", [])]


def apply_lessons(a, p, options):
    """Prefer a studied resource when on site, without granting survey or harvest rights."""
    if len(options) > 1 and options[0]["type"] == "inspect_material":
        familiar = {b["material"] for b in studied(a, p) if b["region"] == p["region"]}
        return sorted(options, key=lambda o: o["material"] not in familiar)
    return options


def describe(a, action):
    kind = action["type"]
    if kind == "rest_home":
        return "rest for the journey back to Millbrook"
    if kind == "return_home":
        return f"return via {a['regions'][action['target']]['name']} · {action['energy']} energy"
    if kind == "write_guide":
        return "write a field guide to " + topic(a, action)
    if kind == "make_wish":
        return "leave one gold in the wishing well for a future student"
    book = book_for(a, action)
    return f"study {book['author']}'s guide to {topic(a, book)}"


def resolve(roster, a, state, agent, action, turn):
    encoded = json.dumps(action, sort_keys=True)
    if not any(json.dumps(option, sort_keys=True) == encoded for option in choices(a, agent, state["energy"])):
        raise Refused("This visit or contribution is not available")
    p, kind = a["people"][agent], action["type"]
    if kind == "rest_home":
        state["energy"] = expeditions.MAX_ENERGY
        text = "Rested on the way back to Millbrook."
    else:
        state["energy"] -= action.get("energy", 1)
        if kind == "return_home":
            p["region"] = action["target"]
            text = f"Travelled to {a['regions'][p['region']]['name']} on the way to Millbrook Library."
        elif kind == "write_guide":
            region = action["region"]
            note = p["known"][region]
            book = {"turn": turn, "author": agent, "region": region, "material": action["material"],
                    "survey": note["survey"], "biome": note["biome"], "stock": note["seams"][action["material"]],
                    "readers": []}
            a.setdefault("containers", {}).setdefault(LIBRARY, []).append(book)
            text = f"Published a field guide to {topic(a, book)} at Millbrook Library."
            social.feel(p, turn, "Proud", "Published a field guide", 88)
        elif kind == "make_wish":
            p["gold"] -= 1
            a["containers"].setdefault(WELL, []).append(
                {"turn": turn, "author": agent, "book": action["book"], "gold": 1})
            text = f"Left one gold in the wishing well: may a new explorer learn about {topic(a, book_for(a, action))}."
            social.feel(p, turn, "Hopeful", "Left a gift for a future reader", 92)
        else:
            book = book_for(a, action)
            author = book["author"]
            p.setdefault("studies", []).append(book["turn"])
            book["readers"].append({"agent": agent, "turn": turn})
            p["reports"][book["region"]] = {"material": book["material"], "turn": turn, "book": book["turn"]}
            text = f"Studied {roster[author]['name']}’s field guide to {topic(a, book)}."
            social.remember(p, author, turn, "Learned from their field guide", 4, 2)
            social.remember(a["people"][author], agent, turn, "Read my field guide", 0, 2)
            social.feel(p, turn, "Curious", "Studied a field guide", 80)
            well = contents(a, WELL)
            if len(p["completed"]) < len(a["regions"]) and not any(w.get("recipient") == agent for w in well):
                wish = next((w for w in well if w["book"] == book["turn"] and w["gold"]), None)
                if wish:
                    p["gold"] += wish["gold"]
                    wish.update(gold=0, recipient=agent, granted=turn)
                    text += " Received one gold from the wishing well."
    atlas.record(a, turn, agent, roster[agent]["name"], text)
    atlas.tick(a, turn, agent)
    return {"action": action, "text": text, "sources": [], "region": p["region"]}

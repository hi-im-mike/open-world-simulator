"""Seeded geography, finite markets and the council's bounded decisions.

This is the Architect's map. Only observations, not this state, go to explorers.
All randomness is addressed by seed and event, so replay requires no model or RNG state.
"""

from hashlib import sha256
import re

from . import social
from .engine import Refused


BIOMES = ("meadow", "alpine", "forest", "desert", "islands", "tundra")
WEATHER = ("Clear", "Snow", "Rain", "Aurora")
SEASONS = ("Spring", "Summer", "Autumn", "Winter")
AMBITIONS = ("discover", "prosper", "invent", "settle")
GODS = {
    "Gaia": "Keep the living reserves healthy; favor small extractions from rare seams.",
    "Aurum": "Keep trade flowing while protecting the treasury and rewarding discovery.",
    "Vulcan": "Turn local resources into lasting landmarks.",
    "Chronos": "Govern seasons, weather and renewal.",
    "Fortuna": "Reveal unexpected finds to those who venture far.",
}


def number(*parts):
    key = ":".join(map(str, parts)).encode()
    return int.from_bytes(sha256(key).digest()[:4], "big")


def material(name, rarity, price, property_name, *colors):
    return {"name": name, "rarity": rarity, "base": price, "price": price, "property": property_name,
            "colors": list(colors), "demand": 0, "supply": 0}


def initial(world):
    seed = world["atlasSeed"]
    materials = {
        "pine": material("Pine", "Common", 6, "Renewable", "#b27848", "#eca764"),
        "copper": material("Copper", "Uncommon", 14, "Conductive", "#da7742", "#58bca6"),
        "silver": material("Silver", "Rare", 45, "Reflective", "#e2f1ff", "#aec3ec"),
        "sunstone": material("Sunstone", "Epic", 95, "Solar storage", "#ffc54e", "#ff715b"),
        "frostlight": material("Frostlight", "Legendary", 160, "Cold light", "#55e5ff", "#ad89ff", "#edfaff"),
        "glass": material("Celestial Glass", "Mythical", 420, "Prismatic", "#fc95fc", "#71ffe0"),
    }
    regions, routes = {}, []
    prefixes = ("Amber", "Star", "Echo", "Fern", "Opal", "Pearl", "Cloud", "Ember")
    suffixes = ("Heights", "Reach", "Hollow", "Sound")
    for row, lat in enumerate((67, 22, -22, -67)):
        for col in range(6):
            i = row * 6 + col
            key = "home" if i == 6 else f"r{i}"
            s = number(seed, key)
            climate = ("tundra", "alpine", "forest") if abs(lat) > 60 else ("meadow", "forest", "desert", "islands")
            biome = "meadow" if key == "home" else climate[s % len(climate)]
            name = f"{prefixes[(col + seed) % len(prefixes)]} {suffixes[row]}"
            ore = {"tundra": "frostlight", "islands": "silver", "meadow": "copper",
                   "forest": "pine", "desert": "sunstone", "alpine": "silver"}[biome]
            veins = {ore: 6 + s % 11, "pine" if ore != "pine" else "copper": 16 + s % 12}
            if i == seed % 6 + 18:
                veins["glass"] = 5
            regions[key] = {
                "name": "Millbrook" if key == "home" else name, "seed": s, "biome": biome,
                "lat": lat, "lon": (col * 60 + 180) % 360 - 180, "discovered": 0 if key == "home" else None,
                "deposits": {k: {"capacity": v, "stock": v} for k, v in veins.items()},
                "settlement": {"name": "Millbrook", "founder": "Architect", "color": "#ca593c"}
                if key == "home" else None, "blocks": {},
            }
    keys = list(regions)
    for i, key in enumerate(keys):
        routes.append([key, keys[i - 5 if i % 6 == 5 else i + 1]])
        if i >= 6:
            routes.append([key, keys[i - 6]])
    a = {"seed": seed, "regions": regions, "routes": routes, "materials": materials,
         "people": {}, "log": [], "treasury": 30000, "weather": "Clear", "season": "Spring", "turn": 0,
         "market": [], "speed": 1}
    for agent, profile in world["agents"].items():
        join(a, agent, profile)
    return a


def join(a, agent, profile):
    # Surveyors and pioneers leave with a local map; merchants and makers first
    # provision themselves at home. A new expedition needn't move in lockstep.
    local = profile["ambition"] in ("discover", "settle")
    a["people"][agent] = {
        "region": "home", "gold": 120, "inventory": {}, "colors": {}, "ambition": profile["ambition"],
        "known": {}, "friends": {}, "offer": None, "petition": None, "reports": {},
        **social.initial(),
        "completed": ["home"] if local else [], "visited": ["home"], "bought": [], "projects": [], "listed": [],
    }
    if local:
        a["people"][agent]["known"]["home"] = {"survey": a["turn"], "biome": a["regions"]["home"]["biome"],
                                                "routes": [k for pair in a["routes"] if "home" in pair
                                                           for k in pair if k != "home"]}


def record(a, turn, agent, speaker, text, region=None):
    a["log"].append({"turn": turn, "agent": agent, "from": speaker, "text": text,
                     "region": region or a["people"][agent]["region"]})
    del a["log"][:-120]


def price(a, key):
    """Aurum prices a unit using demand, listed stock and geological scarcity."""
    item = a["materials"][key]
    veins = [r["deposits"][key] for r in a["regions"].values() if key in r["deposits"]]
    depleted = sum(v["capacity"] - v["stock"] for v in veins)
    scarcity = 100 * depleted // max(1, sum(v["capacity"] for v in veins))
    index = 100 + scarcity + min(60, 5 * item["demand"]) - min(60, 5 * item["supply"])
    item["price"] = max(1, item["base"] * index // 100)


def tick(a, turn, agent):
    a["turn"] = turn
    social.fade(a, turn)
    if turn % 48 == 0 and not a.get("town", {}).get("settings", {}).get("sandbox"):
        a["season"] = SEASONS[(turn // 48) % 4]
        a["weather"] = WEATHER[number(a["seed"], turn) % 4]
        for r in a["regions"].values():
            pine = r["deposits"].get("pine")
            if pine:
                growth = 4 if r.get("mill") else 2
                pine["stock"] = min(pine["capacity"], pine["stock"] + growth)
        price(a, "pine")
        record(a, turn, agent, "Chronos", f"{a['season']} · {a['weather']}. Pine groves regenerate.")
    for p in a["people"].values():
        if p["offer"] and p["offer"]["expires"] <= turn:
            p["offer"] = None
            p["known"][p["region"]]["finished"] = True


def discover(a, region, agent, turn, *, evidence=None):
    r = a["regions"][region]
    if r["discovered"] is not None:
        return
    r["discovered"] = turn
    if evidence is not None:
        # A physical environment supplies the discovery, not a generated vein.
        record(a, turn, agent, "Fortuna", evidence, region)
        return
    # Fortuna creates a new mineral when the first survey party reaches a lucky region.
    if r["seed"] % 5 == 0:
        s = r["seed"]
        name = r["name"] + ("ite", " bloom", " opal")[s % 3]
        key = f"ore-{region}"
        color = f"#{s % 0x1000000 | 0x505050:06x}"
        a["materials"][key] = material(name, "Unique", 50 + s % 150,
                                       ("Iridescent", "Luminous", "Heat retaining")[s % 3], color)
        r["deposits"][key] = {"stock": 7, "capacity": 7}
        record(a, turn, agent, "Fortuna", f"A new mineral lies beneath {r['name']}.")


def proposal(a, p, policy):
    """Gaia caps extraction; Aurum charges less per unit for a conservation permit."""
    key = p["petition"]
    item = a["materials"][key]
    vein = a["regions"][p["region"]]["deposits"][key]
    quota = min(vein["stock"], 2 if policy == "Gaia" else 4)
    cost = max(1, item["price"] // (10 if policy == "Gaia" else 6))
    return {"material": key, "quantity": quota, "cost": cost, "colors": item["colors"],
            "expires": a["turn"] + 1 + max(24, 4 * len(a["people"])), "id": a["turn"] + 1}


def build_block(region, x, z, color):
    pos = f"{x},{z}"
    stack = region["blocks"].get(pos, [])
    if color is None:
        if not stack:
            raise Refused("No block here")
        stack.pop()
        if not stack:
            del region["blocks"][pos]
    elif len(stack) >= 5:
        raise Refused("Height limit reached")
    else:
        region["blocks"].setdefault(pos, []).append(color)


def intervene(a, action, turn):
    """Only the live controller and saved replay can issue these commands."""
    kind = action.get("type")
    fields = {
        "answer": "agent quantity cost color message", "seed_material": "region name color quantity price",
        "weather": "value", "terraform": "region biome", "found": "region name color",
        "block": "region x z color", "speed": "value",
        "gathering": "agent other occasion",
    }
    if not isinstance(kind, str) or kind not in fields or set(action) != {"type", *fields[kind].split()}:
        raise Refused("Unknown intervention or fields")
    if kind == "gathering":
        return social.gathering(a, action, turn)
    for field, low, high in (("quantity", 1, 8 if kind == "answer" else 100), ("price", 1, 999),
                             ("cost", 0, 999), ("x", -4, 4), ("z", -3, 3)):
        if field in action and (type(action[field]) is not int or not low <= action[field] <= high):
            raise Refused(f"{field} must be an integer from {low} to {high}")
    for field, limit in (("message", 180), ("name", 30)):
        if field in action and (not isinstance(action[field], str) or not action[field].strip()
                                or len(action[field]) > limit):
            raise Refused(f"Expected 1–{limit} characters for {field}")
    color = action.get("color")
    if "color" in action and not (kind == "block" and color is None):
        if not isinstance(color, str) or not re.fullmatch("#[a-fA-F0-9]{6}", color):
            raise Refused("Choose an RGB color")
    region = action.get("region", "home")
    if not isinstance(region, str) or region not in a["regions"]:
        raise Refused("Unknown region")
    r = a["regions"][region]
    if kind == "speed":
        value = action["value"]
        if type(value) is not int or value not in (1, 4, 12):
            raise Refused("Select 1×, 4× or 12×")
        a["speed"] = value
        return f"Set the clock to {value}×."
    if kind == "answer":
        agent = action["agent"]
        if not isinstance(agent, str) or agent not in a["people"]:
            raise Refused("Unknown agent")
        p = a["people"][agent]
        offer = p["offer"]
        if not offer:
            raise Refused("No outstanding offer")
        vein = a["regions"][p["region"]]["deposits"][offer["material"]]
        if action["quantity"] > vein["stock"]:
            raise Refused("Not enough in the deposit")
        offer.update(quantity=action["quantity"], cost=action["cost"], colors=[color], id=turn,
                     expires=turn + max(24, 4 * len(a["people"])), message=action["message"])
        return f"{action['message']} · {offer['quantity']} units at {offer['cost']} gold each."
    if kind == "weather":
        if action["value"] not in WEATHER:
            raise Refused("Unknown weather")
        a["weather"] = action["value"]
        return f"Called for {a['weather']}."
    if kind == "terraform":
        if action["biome"] not in BIOMES:
            raise Refused("Unknown biome")
        r["biome"] = action["biome"]
        return f"Reshaped {r['name']} into {r['biome']} terrain."
    if kind == "found":
        if r["settlement"]:
            raise Refused("Already settled")
        r["settlement"] = {"name": action["name"], "founder": "Architect", "color": color}
        return f"Founded {action['name']}."
    if kind == "block":
        build_block(r, action["x"], action["z"], color)
        return f"Changed the skyline at {r['name']} ({action['x']}, {action['z']})."
    if len(a["materials"]) >= 64:
        raise Refused("Material registry full")
    key = f"gift-{turn}"
    a["materials"][key] = material(action["name"], "Divine", action["price"], "Divine gift", color)
    r["deposits"][key] = {"capacity": action["quantity"], "stock": action["quantity"]}
    for p in a["people"].values():
        # A fresh rumor can wake a settled explorer, but never invalidate a current negotiation.
        p["reports"][region] = {"turn": turn, "material": key}
        if region in p["completed"]:
            p["completed"].remove(region)
            p["known"].pop(region, None)
        elif region in p["known"]:
            p["known"][region].get("seams", {})[key] = action["quantity"]
    return f"Seeded {action['quantity']} units of {action['name']} in {r['name']}."

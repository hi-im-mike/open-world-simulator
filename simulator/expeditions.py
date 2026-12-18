"""Finite, goal-driven exploration on the shared village clock.

Only travel through surveyed regions; every stop ends in a new observation, a
transaction or a project. A model can choose between productive moves but can't
keep requesting a quotation or circling an already mapped island.
"""

from collections import deque
import json

from . import atlas, designs, works
from .engine import MAX_ENERGY, Refused


def neighbors(a, here):
    for left, right in a["routes"]:
        if here == left:
            yield right
        if here == right:
            yield left


def frontier(a, p, agent):
    """First hops on shortest paths to the nearest unexplored frontier."""
    here = p["region"]
    seen, queue = {here}, deque([(here, None, 0)])
    options = {}
    while queue:
        key, first, depth = queue.popleft()
        if options and depth >= min(options.values()):
            break
        for dest in neighbors(a, key):
            if dest in seen:
                continue
            seen.add(dest)
            step = first or dest
            if dest not in p["completed"]:
                options[step] = depth + 1
            else:
                queue.append((dest, step, depth + 1))

    def interest(dest):
        rumor = p["reports"].get(dest)
        value = a["materials"][rumor["material"]]["price"] if rumor else 0
        novelty = not rumor if p["ambition"] == "discover" else value
        return novelty, atlas.number(agent, dest, a["seed"])

    return sorted(options, key=interest, reverse=True)


def travel_cost(a, here, dest):
    storm = int(works.enabled(a) and a["town"]["storm"])
    if any(plan["kind"] == "ferry" and plan["stage"] == "complete"
           and {plan["region"], plan["target"]} == {here, dest} for plan in a.get("inventions", ())):
        return 1 + storm
    polar = abs(a["regions"][dest]["lat"]) > 60
    return 1 + storm + int(polar) + int(a["weather"] in ("Snow", "Rain")) + int(
        a["regions"][here]["lat"] != a["regions"][dest]["lat"])


def stock(a, p, key):
    return a["regions"][p["region"]]["deposits"][key]["stock"]


def council(a, p):
    return [{"type": "decree", "god": god, **atlas.proposal(a, p, god)}
            for god in (("Gaia", "Aurum") if p["ambition"] == "discover" else ("Aurum", "Gaia"))]


def responses(a, p):
    offer = p["offer"]
    key, cost = offer["material"], offer["cost"]
    amount = min(offer["quantity"], stock(a, p, key), p["gold"] // cost if cost else 8)
    options = [{"type": "harvest_resource", "offer": offer["id"], "material": key,
                "quantity": quantity, "color": color, "cost": cost}
               for quantity in dict.fromkeys((amount, 1)) if 0 < quantity <= amount for color in offer["colors"]]
    if not offer.get("countered") and cost and not offer.get("message") and stock(a, p, key):
        options.append({"type": "counter", "offer": offer["id"]})
    options.append({"type": "decline", "offer": offer["id"]})
    return options


def projects(a, p, agent, profile):
    here, motive = p["region"], p["ambition"]
    if "place" not in profile["modify_world"] or here in p.get("monuments", []):
        return []
    r = a["regions"][here]
    options = []
    for key in sorted(p["inventory"], key=lambda k: a["materials"][k]["price"], reverse=True):
        count = p["inventory"][key]
        if not count:
            continue
        use = {"material": key, "color": p["colors"][key]}
        pair = p["lots"][key].count(use["color"]) >= 2
        if works.enabled(a):
            # Reserve construction for actual demand. Never spend the expedition
            # on decorative block stacks or duplicate lamps in a sandbox.
            if (motive == "settle" and not r["settlement"] and pair
                    and sum(bool(s["settlement"]) for s in a["regions"].values()) < len(a["town"]["folk"])
                    and any(f["home"] == "home" for f in a["town"]["folk"].values())):
                options.append({"type": "establish_settlement", **use})
            continue
        if here not in p["projects"] and motive == "settle" and not r["settlement"] and pair:
            options.append({"type": "establish_settlement", **use})
        if here not in p["projects"] and "create" in profile["modify_world"] and pair and r.get("lamps", 0) < 12:
            options.append({"type": "craft", **use})
        # A small, growing monument on the region's build pad.
        for i in range(63):
            pos = (atlas.number(agent, here) + i) % 63
            x, z = pos % 9 - 4, pos // 9 - 3
            if len(r["blocks"].get(f"{x},{z}", [])) < 5:
                options.append({"type": "place_block", "x": x, "z": z, **use})
                break
    return sorted(options, key=lambda o: o["type"] == "place_block")[:3 if works.enabled(a) else 8]


def trading(a, p, agent):
    """Consign one unit with the exchange, or buy from another willing seller."""
    here = p["region"]
    if here not in p["bought"] and p["ambition"] in ("invent", "settle"):
        orders = [{"type": "trade", "order": sale["id"], "seller": sale["seller"],
                   "material": sale["material"], "cost": sale["cost"] + int(here != sale["region"])}
                  for sale in a["market"] if sale["seller"] != agent]
        deals = [order for order in orders if order["cost"] <= p["gold"] // 3]
        if deals:
            return deals[:3]
    if here in p["listed"]:
        return []
    options = []
    for key in sorted(p["inventory"], key=lambda k: a["materials"][k]["price"], reverse=True):
        count = p["inventory"][key]
        if count <= 0:
            continue
        value = a["materials"][key]["price"]
        if (len(a["market"]) < 48 and p["ambition"] == "prosper" and here not in p["bought"]
                and not any(order["seller"] == agent for order in a["market"])):
            options.append({"type": "list_goods", "material": key, "price": value})
        guild_price = value + (2 if a["regions"][here].get("exchange") else 0)
        if a["treasury"] >= guild_price:
            options.append({"type": "trade", "material": key, "price": guild_price})
    return options


def choices(a, agent, profile, energy):
    p = a["people"][agent]
    here, motive = p["region"], p["ambition"]
    if p["petition"]:
        return council(a, p)
    if not energy:
        return [{"type": "rest"}]
    if p["offer"]:
        return responses(a, p)
    if here not in p["completed"]:
        note = p["known"].get(here)
        if note is None:
            return [{"type": "survey_land"}]
        if "seams" not in note:
            return [{"type": "prospect"}]
        if "selected" not in note:
            seams = [key for key in note["seams"] if stock(a, p, key)]
            if seams:
                seams.sort(key=lambda k: a["materials"][k]["price"], reverse=True)
                return [{"type": "inspect_material", "material": key} for key in seams]
        key = note.get("selected")
        if key and not note.get("shared") and len(a["people"]) > 1:
            recipients = sorted(k for k in a["people"] if k != agent)
            start = atlas.number(agent, here) % len(recipients)
            return [{"type": "share_discovery", "target": other, "material": key}
                    for other in (recipients[start:] + recipients[:start])[:6]]
        if key and stock(a, p, key) and not note.get("finished"):
            return [{"type": "consult_god", "material": key, "god": god}
                    for god in (("Aurum", "Gaia") if motive == "prosper" else ("Gaia", "Aurum"))]
        trades = trading(a, p, agent)
        builds = projects(a, p, agent, profile)
        if trades or builds:
            # Reserve working capital before spending the last unit on decoration.
            # A builder can otherwise run out of both currency and things to sell.
            decorating = builds and builds[0]["type"] == "place_block"
            if trades and ("order" in trades[0] or decorating or p["gold"] < 20):
                return trades + builds
            return builds + trades
        return [{"type": "complete_survey"}]
    destinations = frontier(a, p, agent)
    moves = [{"type": "explore_region", "target": dest, "energy": travel_cost(a, here, dest)}
             for dest in destinations]
    affordable = [move for move in moves if move["energy"] <= energy]
    return affordable or ([{"type": "rest"}] if moves else [])


def describe(a, action):
    kind = action["type"]
    mat = a["materials"].get(action.get("material"), {}).get("name", "")
    if kind == "explore_region":
        target = a["regions"][action["target"]]
        return f"travel to {target['name']} · {action['energy']} energy"
    if works.enabled(a) and kind == "establish_settlement":
        return f"Spend 2 {mat} to house a Millbrook household at a new settlement"
    if kind == "share_discovery":
        return f"tell {action['target']} about {mat}"
    if kind == "consult_god":
        return f"ask {action['god']} for {mat}"
    if kind in ("harvest_resource", "decree"):
        color = action.get("color", "")
        return (f"{action.get('god', 'take')} · {action['quantity']} {mat} {color} "
                f"at {action['cost']} gold each")
    if kind == "trade":
        if "order" in action:
            return f"buy {mat} from {action['seller']} for {action['cost']} gold"
        return f"sell {mat} to the guild for {action['price']} gold"
    return f"{kind.replace('_', ' ')} {mat}".strip()


def insight(a, agent):
    """Private observation for the agent API, never the complete world map."""
    p = a["people"][agent]
    keys = set(p["inventory"]) | {report["material"] for report in p["reports"].values()}
    for note in p["known"].values():
        keys.update(note.get("seams", {}))
    return {**p, "season": a["season"], "weather": a["weather"],
            "materials": {key: a["materials"][key] for key in sorted(keys)}}


def give(p, key, color, amount=1):
    p.setdefault("lots", {}).setdefault(key, []).extend([color] * amount)
    p["inventory"][key] = p["inventory"].get(key, 0) + amount
    p["colors"][key] = color


def take(p, key, amount=1):
    lots = p["lots"][key]
    color = p["colors"][key]
    for _ in range(amount):
        lots.remove(color)
    p["inventory"][key] -= amount
    if lots:
        p["colors"][key] = lots[-1]
    return color


def connect(p, agent):
    p["friends"][agent] = p["friends"].get(agent, 0) + 1


def commerce(a, p, agent, action, turn):
    key = action["material"]
    item = a["materials"][key]
    if "order" in action:
        sale = next(s for s in a["market"] if s["id"] == action["order"])
        seller = a["people"][sale["seller"]]
        p["gold"] -= action["cost"]
        a["treasury"] += action["cost"] - sale["cost"]
        seller["gold"] += sale["cost"]
        give(p, key, sale["color"])
        connect(seller, agent)
        connect(p, sale["seller"])
        a["market"].remove(sale)
        item["supply"] -= 1
        item["demand"] += 1
        p["bought"].append(p["region"])
        text = f"Bought {item['name']} from {sale['seller']} for {action['cost']} gold including freight."
    else:
        color = take(p, key)
        p["listed"].append(p["region"])
        item["supply"] += 1
        value = action["price"]
        if action["type"] == "list_goods":
            a["market"].append({"id": turn, "seller": agent, "region": p["region"], "cost": value,
                                "material": key, "color": color})
            text = f"Consigned {item['name']} to the exchange for {value} gold."
        else:
            p["gold"] += value
            a["treasury"] -= value
            text = f"Sold {item['name']} to the guild for {value} gold."
    atlas.price(a, key)
    return text


def construct(shared, p, agent, action, turn):
    a, key, color = shared["atlas"], action["material"], action["color"]
    item = a["materials"][key]
    here = p["region"]
    region = a["regions"][here]
    if action["type"] == "place_block":
        p.setdefault("monuments", []).append(here)
    else:
        p["projects"].append(here)
    used = 1 if action["type"] == "place_block" else 2
    take(p, key, used)
    item["demand"] += used
    atlas.price(a, key)
    if action["type"] == "establish_settlement":
        name = region["name"] + " Haven"
        region["settlement"] = {"name": name, "founder": agent, "color": color}
        return f"Founded {name} with {item['name']}."
    if action["type"] == "place_block":
        atlas.build_block(region, action["x"], action["z"], color)
        return f"Added a {item['name']} block to the monument."
    design = designs.propose("lamp", f"{region['seed']}:{agent}", item["name"] + " beacon")
    for part in design["parts"]:
        if part["id"] == "lantern":
            part["color"] = color
    oid = f"o{shared['next']['object']}"
    shared["next"]["object"] += 1
    index = region.get("lamps", 0)
    region["lamps"] = index + 1
    shared["objects"][oid] = {
        "id": oid, "region": here, "name": design["name"], "function": "lamp", "material": key,
        "design": design, "mesh": designs.digest(design), "size": design["size"], "footprint": design["footprint"],
        "x": -5 + 2 * (index % 6), "z": 4 if index < 6 else -4, "rotation": 0, "place": None,
        "task": None, "creator": agent, "revision": 1, "created": turn, "placed": turn, "carriedBy": None,
        "state": {"light": 1},
    }
    return f"Crafted and lit a {design['name']} at {region['name']}."


def resolve(roster, shared, states, agent, action, turn, *, architect=False):
    a, state = shared["atlas"], states[agent]
    p = a["people"][agent]
    here = p["region"]
    region = a["regions"][here]
    speaker = roster[agent]["name"]
    if architect:
        text = atlas.intervene(a, action, turn)
        atlas.record(a, turn, agent, "Architect", text, action.get("region"))
        atlas.tick(a, turn, agent)
        return {"action": action, "text": text, "sources": [], "architect": True}
    legal = choices(a, agent, roster[agent], state["energy"])
    if not any(json.dumps(action, sort_keys=True) == json.dumps(c, sort_keys=True) for c in legal):
        raise Refused("Expedition action not available; check the latest observation")
    kind = action["type"]
    note = p["known"].get(here)
    key = action.get("material")
    item = a["materials"].get(key)
    if kind == "rest":
        state["energy"] = MAX_ENERGY
        text = "Rested before the next leg."
    elif kind == "decree":
        speaker = p["god"]
        p["petition"] = None
        p["offer"] = {k: v for k, v in action.items() if k not in ("type", "god")}
        text = (f"{action['god']} terms: up to {action['quantity']} {item['name']} at {action['cost']} gold each. "
                f"Colors: {', '.join(action['colors'])}. Valid through turn {action['expires']}.")
    else:
        state["energy"] -= action.get("energy", 1)
        if kind == "explore_region":
            dest = action["target"]
            p["region"] = dest
            if dest not in p["visited"]:
                p["visited"].append(dest)
            atlas.discover(a, dest, agent, turn)
            text = f"Crossed from {region['name']} to {a['regions'][dest]['name']}."
        elif kind == "survey_land":
            p["known"][here] = {"survey": turn, "routes": list(neighbors(a, here)), "biome": region["biome"]}
            text = f"Mapped {region['name']} · {region['biome']}."
        elif kind == "prospect":
            note["seams"] = {k: d["stock"] for k, d in region["deposits"].items()}
            text = "Prospected: " + ", ".join(f"{v} {a['materials'][k]['name']}" for k, v in note["seams"].items())
        elif kind == "inspect_material":
            note["selected"] = key
            text = f"{item['name']} · {item['rarity']} · {item['property']} · worth {item['price']} gold."
        elif kind == "share_discovery":
            other = action["target"]
            recipient = a["people"][other]
            recipient["reports"][here] = {"turn": turn, "material": key}
            connect(recipient, agent)
            connect(p, other)
            note["shared"] = turn
            text = f"Told {roster[other]['name']} about {item['name']} in {region['name']}."
            shared["messages"].append({"from": agent, "to": other, "text": text, "turn": turn, "task": None})
            del shared["messages"][:-200]
        elif kind == "consult_god":
            p.update(petition=key, god=action["god"])
            text = f"{action['god']}, how much {item['name']} may I gather and at what price?"
        elif kind == "counter":
            speaker = "Aurum"
            offer = p["offer"]
            offer.update(id=turn, countered=True, cost=offer["cost"] // 2, quantity=1)
            text = f"I can offer one unit at {offer['cost']} gold instead."
        elif kind == "decline":
            note["finished"], p["offer"] = True, None
            text = "Passed on the offer."
        elif kind == "harvest_resource":
            note["finished"], p["offer"] = True, None
            units = action["quantity"]
            paid = units * action["cost"]
            region["deposits"][key]["stock"] -= units
            p["gold"] -= paid
            a["treasury"] += paid
            give(p, key, action["color"], units)
            atlas.price(a, key)
            text = f"Gathered {units} {item['name']} ({action['color']}) for {paid} gold."
            atlas.record(a, turn, agent, "Vulcan", item.get(
                "recipe", "Two units can raise a beacon or found a settlement. One makes a block."))
        elif kind in ("list_goods", "trade"):
            text = commerce(a, p, agent, action, turn)
        elif kind in ("craft", "place_block", "establish_settlement"):
            text = construct(shared, p, agent, action, turn)
        else:
            p["completed"].append(here)
            text = f"Finished fieldwork in {region['name']}."
    atlas.record(a, turn, agent, speaker, text)
    atlas.tick(a, turn, agent)
    return {"action": action, "text": text, "sources": [], "region": p["region"]}

"""Millbrook field trials: one investigation and one optional peer trip per chapter."""

import json

from . import atlas, expeditions, inventions, social
from .engine import Refused


WORLD = "millbrook-atlas"
CHARTER = "Discover how elves and humans can make Millbrook a better place to live, then prove what works."
STEPS = {"choose_inquiry", "field_trip", "rest_on_trip", "open_trial", "volunteer", "pass_trials", "test_trial"}
METHODS = {
    "trail": ("Route markers", "energy saved", "save one energy on difficult legs"),
    "market": ("Mobile guild", "gold earned", "sell one spare item to the guild at the posted price"),
    "stock": ("Stock bulletin", "new findings", "share a corrected local stock count"),
    "shelter": ("Rest stop", "energy restored", "recover energy after travel"),
    "festival": ("Village show", "new joyful moods", "bring a visitor into a joyful mood"),
}


def interests(profile):
    words = (profile["role"] + " " + profile["goal"]).lower()
    if any(x in words for x in ("entertain", "cheer", "happy", "music")):
        return ("festival", "shelter")
    return {"discover": ("trail", "stock"), "prosper": ("market", "stock"),
            "invent": ("stock", "trail"), "settle": ("shelter", "festival")}[profile["ambition"]]


def start(roster, a, action, turn):
    if (action != {"type": "start_missions"} or "missions" in a or a.get("life")
            or any(p["region"] != "home" for p in a["people"].values())):
        raise Refused("Field missions must begin in town before the first chapter")
    a["missions"] = True
    for agent, profile in roster.items():
        enroll(a, agent, profile)
    text = "Juniper’s mission: " + CHARTER
    atlas.record(a, turn, "juniper", "Architect", text, "home")
    atlas.tick(a, turn, "juniper")
    return {"action": action, "text": text, "sources": [], "architect": True}


def enroll(a, agent, profile):
    if not a.get("missions"):
        return
    p = a["people"][agent]
    m = p.setdefault("mission", {"observations": {}, "history": [], "tested": 0, "helped": 0})
    m.update(aim=CHARTER if agent == "juniper" else profile["goal"], interests=list(interests(profile)))


def prioritize(a, p, options):
    """Reorder only legal first hops, using personal reports and visible geography."""
    if not p.get("mission") or not options or options[0]["type"] != "explore_region":
        return options
    focus = p["mission"]["interests"][0]

    def score(move):
        key = move["target"]
        report = p["reports"].get(key)
        region = a["regions"][key]
        if focus == "trail":
            return not report, move["energy"]
        if focus == "market":
            return a["materials"][report["material"]]["price"] if report else 0
        if focus == "shelter":
            return move["energy"], abs(region["lat"])
        if focus == "festival":
            return bool(region["discovered"] and region["settlement"]), bool(report)
        return (a["turn"] - report["turn"]) if report else 0

    return sorted(options, key=score, reverse=True)


def observe(a, agent, move, turn):
    """Only arrivals and first-hand surveys supply the map of possible field trips."""
    p = a["people"][agent]
    if "mission" not in p or move["type"] not in ("explore_region", "field_trip", "prospect"):
        return
    key = p["region"]
    if key == "home":
        return
    obs = p["mission"]["observations"].setdefault(key, {"legs": 0, "effort": 0})
    if move["type"] == "prospect":
        obs.update(stock=dict(p["known"][key]["seams"]), turn=turn)
    else:
        obs["legs"] += 1
        obs["effort"] += move["energy"]


def impact_unit(method, amount):
    unit = METHODS[method][1]
    return unit.removesuffix("s") if amount == 1 else unit


def begin(a, only=None):
    """Freeze outcomes only after everyone had an opportunity to test a pilot."""
    findings = a["people"]["juniper"]["mission"].setdefault("findings", {})
    for agent, p in a["people"].items():
        if only and agent != only:
            continue
        m = p["mission"]
        trial = m.pop("trial", None)
        if trial:
            trial["verdict"] = ("benefit observed" if trial["impact"] else
                                "no measurable gain" if trial["uses"] else "no volunteers")
            if trial["impact"]:
                m["helped"] += 1
            # Keep Juniper's cross-community evidence even after a trial ages
            # out of the short history. Do not treat an untried idea as proof.
            for visitor, gain in trial["results"].items():
                if "juniper" not in (agent, visitor):
                    continue
                row = findings.setdefault(trial["method"], {"title": trial["title"], "unit": trial["unit"],
                                                             "uses": 0, "impact": 0, "partners": []})
                row["uses"] += 1
                row["impact"] += gain
                row["unit"] = impact_unit(trial["method"], row["impact"])
                if gain:
                    row["partners"] = sorted((set(row["partners"]) | {visitor, agent}) - {"juniper"})
            m["tested"] += 1
            m["history"].append(trial)
            del m["history"][:-4]
            m["lesson"] = (f"{trial['title']} at {a['regions'][trial['region']]['name']}: "
                           f"{trial['verdict']} ({trial['impact']} {trial['unit']}). "
                           + ("Try another location." if trial["impact"] else "Change the method."))
        m["responded"] = False


def need(a, method, region, obs):
    r = a["regions"][region]
    if method == "market":
        return int(bool(r["settlement"])), "No exchange"
    if method == "stock":
        return min(10, (a["turn"] - obs["turn"]) // 100), f"Stock last checked on turn {obs['turn']}"
    if method == "festival":
        return int(bool(r["settlement"])) * 5 + int(obs["legs"] == 1), (
            "Settlement without a show" if r["settlement"] else "No settlement")
    legs = obs["legs"]
    return obs["effort"] / max(1, legs), f"{obs['effort']} energy over {legs} incoming {'trip' if legs == 1 else 'trips'}"


def proposals(a, agent):
    p = a["people"][agent]
    m = p["mission"]
    last = m["history"][-1] if m["history"] else None
    methods = list(m["interests"])
    # Juniper can investigate any neighbor's result, not just her own map.
    if agent == "juniper":
        methods.extend(k for k in METHODS if k not in methods)
        # Seek replication of promising trials before declaring an idea proven.
        methods.sort(key=lambda k: 0 if len(m.get("findings", {}).get(k, {}).get("partners", [])) == 1 else 1)
    # A chosen article unlocks a cross-trade idea, or expands the search within
    # the resident's trade. A failed pilot is still excluded from the next round.
    inspirations = [r["method"] for r in reversed(m.get("readings", [])[-2:])]
    for method in inspirations:
        if method not in methods:
            methods.append(method)
    options = []
    for method in methods:
        if last and not last["impact"] and method == last["method"]:
            continue
        if method == "market" and not a.get("policy", {}).get("business", True):
            continue
        ranked = []
        for key, obs in m["observations"].items():
            if not obs.get("stock") or key not in p["completed"]:
                continue
            if last and key == last["region"] and method == last["method"]:
                continue
            score, _ = need(a, method, key, obs)
            if method == "market" and a["regions"][key].get("exchange"):
                continue
            recent = sum(t["region"] == key for t in m["history"])
            ranked.append((score - recent * 5, atlas.number(agent, key, method), key))
        for _, _, region in sorted(ranked, reverse=True)[:3 if method in inspirations else 2]:
            options.append({"type": "choose_inquiry", "method": method, "region": region})
    return options


def choices(a, agent, energy):
    p = a["people"][agent]
    m, policy = p.get("mission"), a.get("policy", {})
    if (not m or not a.get("life") or "responded" not in m or not energy
            or not policy.get("enabled", True) or p["petition"] or p["offer"]
            or len(p["completed"]) < len(a["regions"])):
        return []
    trip = m.get("trip")
    if trip:
        dest = trip["region"]
        if p["region"] == dest:
            return [{"type": "test_trial" if "host" in trip else "open_trial", "id": trip["id"]}]
        step = inventions.next_hop(a, p["region"], dest)
        cost = expeditions.travel_cost(a, p["region"], step)
        saving = int("host" in trip and trip["method"] == "trail" and cost > 1)
        if energy < cost - saving:
            return [{"type": "rest_on_trip"}]
        return [{"type": "field_trip", "target": step, "energy": cost - saving, "saved": saving}]
    if p["region"] != "home" or not policy.get("invention", True):
        return []
    if "trial" not in m and (options := proposals(a, agent)):
        return options
    if m["responded"] or not policy.get("collaboration", True):
        return []
    # Wait until the other investigators have had a chance to open their trials.
    if not a.get("town", {}).get("settings", {}).get("sandbox") and any(
           "trial" not in other["mission"] and proposals(a, key)
           for key, other in a["people"].items() if "responded" in other["mission"]):
        return []
    options = []
    for key, other in a["people"].items():
        trial = other["mission"].get("trial")
        if not trial or key == agent:
            continue
        if trial["method"] == "market" and (not policy.get("business", True) or not any(p["inventory"].values())):
            continue
        options.append({"type": "volunteer", "host": key, "id": trial["id"]})
    options.sort(key=lambda o: (a["people"][o["host"]]["mission"]["trial"]["method"] not in m["interests"],
                                -p["bonds"].get(o["host"], {}).get("trust", 50)))
    return options + [{"type": "pass_trials"}] if options else []


def inspiration(m, method):
    return next((r for r in reversed(m.get("readings", [])[-2:]) if r["method"] == method), None)


def describe(a, agent, action):
    kind = action["type"]
    if kind == "choose_inquiry":
        key, method = action["region"], action["method"]
        m = a["people"][agent]["mission"]
        obs = m["observations"][key]
        source = " · from my reading" if inspiration(m, method) else ""
        return f"{a['regions'][key]['name']} · {need(a, method, key, obs)[1]} · test {METHODS[method][0]}{source}"
    if kind == "volunteer":
        t = a["people"][action["host"]]["mission"]["trial"]
        return f"Visit {action['host']}’s {t['title']} at {a['regions'][t['region']]['name']}: {METHODS[t['method']][2]}"
    if kind == "pass_trials":
        return "Decline all field tests this chapter"
    return kind.replace("_", " ")


def context(a, agent):
    m = a["people"][agent]["mission"]
    text = f" Long-term mission: {m['aim']} Interests: {', '.join(m['interests'])}. {m.get('lesson', '')}"
    if agent == "juniper":
        text += " Town evidence: " + "; ".join(f"{key}: {p['mission']['lesson']}"
            for key, p in a["people"].items() if key != agent and "lesson" in p["mission"])
        text += " Replicate results with other partners. " + "; ".join(
            f"{r['title']}: {len(r['partners'])} partners, {r['impact']} {r['unit']}"
            for r in m.get("findings", {}).values())
    if m.get("trial"):
        text += f" This chapter: {m['trial']['title']}, {m['trial']['evidence']}."
    if m.get("readings"):
        item = m["readings"][-1]
        text += f" Last read: {item['source']} on {item['topic']}. Idea: {METHODS[item['method']][0]}."
    return text


def apply_test(a, agent, state, trip, turn):
    p = a["people"][agent]
    trial = a["people"][trip["host"]]["mission"]["trial"]
    method, region = trial["method"], trial["region"]
    amount = 0
    if method == "trail":
        amount = trip["saved"]
    elif method == "market":
        goods = [k for k, n in p["inventory"].items() if n and a["materials"][k]["price"] <= a["treasury"]]
        if goods:
            key = max(goods, key=lambda k: a["materials"][k]["price"])
            amount = a["materials"][key]["price"]
            expeditions.commerce(a, p, agent, {"type": "trade", "material": key, "price": amount}, turn)
    elif method == "stock":
        old = p["reports"].get(region, {}).get("stock", p["known"].get(region, {}).get("seams", {}))
        stock = trial["stock"]
        verified = {k: n for k, n in stock.items() if a["regions"][region]["deposits"][k]["stock"] == n}
        amount = sum(old.get(k) != n for k, n in verified.items())
        if amount:
            p["reports"][region] = {"turn": turn, "material": next(iter(verified)), "stock": verified}
    elif method == "shelter":
        amount = expeditions.MAX_ENERGY - state["energy"]
        state["energy"] += amount
    elif method == "festival":
        amount = int(p["mood"]["label"] != "Joyful")
        social.feel(p, turn, "Joyful", "Visited a field show", 95)
    trial["uses"] += 1
    trial["impact"] += amount
    trial["unit"] = impact_unit(method, trial["impact"])
    trial["visitors"].append(agent)
    trial["results"][agent] = amount
    return f"Tested {trip['host']}’s {trial['title']}: {amount} {impact_unit(method, amount)}."


def resolve(roster, a, state, agent, action, turn):
    if not any(json.dumps(action, sort_keys=True) == json.dumps(c, sort_keys=True)
               for c in choices(a, agent, state["energy"])):
        raise Refused("This field trip is no longer available")
    p, kind = a["people"][agent], action["type"]
    m = p["mission"]
    trip = m.get("trip")
    if kind != "test_trial":
        state["energy"] -= action.get("energy", 1)
    if kind == "choose_inquiry":
        key, method = action["region"], action["method"]
        text = describe(a, agent, action)
        m["trip"] = {"id": turn, "region": key, "method": method, "title": METHODS[method][0],
                     "evidence": need(a, method, key, m["observations"][key])[1]}
        if source := inspiration(m, method):
            m["trip"]["inspiration"] = source
    elif kind == "field_trip":
        p["region"] = action["target"]
        if "host" in trip:
            trip["saved"] += action["saved"]
        text = f"Field trip via {a['regions'][p['region']]['name']} · {action['energy']} energy."
    elif kind == "rest_on_trip":
        state["energy"] = expeditions.MAX_ENERGY
        text = "Rested on a field trip."
    elif kind == "open_trial":
        key = trip["region"]
        r = a["regions"][key]
        stock = {k: v["stock"] for k, v in r["deposits"].items()}
        obs = m["observations"][key]
        obs.update(stock=stock, turn=turn)
        m["trial"] = m.pop("trip")
        trip.update(chapter=a["life"]["number"], uses=0, visitors=[], results={}, impact=0, unit=METHODS[trip["method"]][1],
                    stock=stock, opened=turn)
        text = f"Opened {trip['title']} at {r['name']} for voluntary tests: {METHODS[trip['method']][2]}."
    elif kind == "volunteer":
        host = action["host"]
        trial = a["people"][host]["mission"]["trial"]
        m.update(responded=True, trip={"host": host, "id": trial["id"], "region": trial["region"],
                                     "method": trial["method"], "title": trial["title"], "saved": 0})
        text = describe(a, agent, action)
    elif kind == "pass_trials":
        m["responded"] = True
        text = "Declined the field trials this chapter."
    else:
        text = apply_test(a, agent, state, m.pop("trip"), turn)
    atlas.record(a, turn, agent, roster[agent]["name"], text, p["region"])
    atlas.tick(a, turn, agent)
    return {"action": action, "text": text, "sources": [], "region": p["region"]}

"""Need-ranked public works, travel accounting and measured household use."""

from . import atlas


TIERS = ("shelter", "waystation", "inn")
LANDMARKS = ("lighthouse", "festival-hall")
WOOD = {"shelter": 2, "waystation": 2, "inn": 3, "road": 2, "bridge": 3,
        "lighthouse": 5, "festival-hall": 5, "ferry": 4, "mill": 3, "exchange": 3}
NEED = {"shelter": "warmth", "waystation": "travel", "inn": "warmth", "road": "travel",
        "bridge": "travel", "lighthouse": "travel", "festival-hall": "company", "ferry": "travel",
        "mill": "repairs", "exchange": "food"}
HOURS = {"road": 1, "bridge": 2, "waystation": 1, "inn": 1, "ferry": 3}
GAIN = {"shelter": 8, "waystation": 10, "inn": 16, "lighthouse": 18, "festival-hall": 20,
        "mill": 10, "exchange": 10}


def enabled(a):
    return a.get("town", {}).get("settings", {}).get("sandbox", False)


def built(a):
    return [p for p in a.get("inventions", ()) if p["stage"] == "complete" and not p.get("retired")]


def duration(a, origin, dest):
    """Marginal savings, in application order. Never count the same hour twice."""
    severe = a["town"].get("storm")
    weather = 2 if severe else int(a["weather"] in ("Rain", "Snow"))
    crossing = a["regions"][origin]["lat"] != a["regions"][dest]["lat"]
    base = 3 + int(crossing) + weather
    left, savings = base, {}
    for p in built(a):
        kind = p["kind"]
        if kind not in HOURS:
            continue
        if kind in TIERS:
            applies = dest == p["region"]
        else:
            applies = {origin, dest} == {p["region"], p["target"]}
        if applies and left > 1:
            savings[p["id"]] = min(left - 1, HOURS[kind])
            left -= savings[p["id"]]
    return left, savings


def trim_traffic(town):
    """Keep the current watch and seven prior watches for new construction."""
    for edge, counts in list(town["recentTraffic"].items()):
        counts[:] = [row for row in counts if town["watch"] - row[0] < 8]
        if not counts:
            del town["recentTraffic"][edge]


def travel(a, agent, origin, dest, receipt):
    """Charge the clock at arrival. Elapsed time drives deadlines and construction."""
    if not enabled(a):
        return
    town = a["town"]
    agenda = town["agendas"][agent]
    if origin == dest:
        place = {"read_news": "computer", "review_needs": "computer", "compose_site": "computer", "commission_site": "computer",
                 "gather_supply": "pantry", "collect_project": "pantry", "deliver_supply": "household",
                 "serve_neighbor": "household", "write_guide": "library", "read_guide": "library",
                 "make_wish": "well"}.get(receipt["action"]["type"])
        if not place or agenda.get("place") == place:
            return
        agenda["place"] = place
        hours = 1 + int(town["storm"])
        savings = {}
    else:
        agenda["place"] = "arrival"
        if dest == "home" and agenda.pop("chain", None) == town["watch"]:
            agenda.update(wake=town["watch"] + 1, wait="Service complete; watching for new needs")
        hours, savings = duration(a, origin, dest)
        edge = ":".join(sorted((origin, dest)))
        town["traffic"][edge] = town["traffic"].get(edge, 0) + 1
        if "recentTraffic" in town:
            counts = town["recentTraffic"].setdefault(edge, [])
            if not counts or counts[-1][0] != town["watch"]:
                counts.append([town["watch"], 0])
            counts[-1][1] += 1
    town["clock"] += hours * 2 - 1  # the normal action already counted half an hour
    saved = sum(savings.values())
    for plan in built(a):
        if plan["id"] in savings:
            plan["uses"] = plan.get("uses", 0) + 1
            plan["saved"] = plan.get("saved", 0) + savings[plan["id"]]
    for account in (town["stats"], town["agendas"][agent]):
        account["hours"] = account.get("hours", 0) + hours
        account["saved"] = account.get("saved", 0) + saved
    receipt.update(hours=hours, savedHours=saved)
    receipt["text"] += f" Travel: {hours}h · saved {saved}h."


def proposals(a, roster, agent):
    t = a["town"]
    plans = a.get("inventions", [])
    if (not a.get("policy", {}).get("enabled", True) or not a.get("policy", {}).get("invention", True)
            or not t["settings"]["needs"] or a["turn"] < (plans[-1]["id"] + 80 if plans else 24)):
        return []
    makers = [k for k, p in roster.items() if {"create", "place"} <= set(p["modify_world"])]
    if not makers or len(roster) < 2:
        return []
    designer = makers[len(plans) % len(makers)]
    built_here = {(p["region"], p["kind"]) for p in built(a)}
    used_edges = {frozenset((p["region"], p["target"])) for p in built(a) if p.get("target")}
    stock = a["regions"]["home"]["deposits"]["pine"]["stock"]
    stock += sum(p["inventory"].get("pine", 0) for p in a["people"].values())
    preferred = {"discover": "travel", "prosper": "food", "settle": "warmth", "invent": "repairs"}
    focus = preferred[a["people"][agent]["ambition"]]
    if a["people"][agent]["mission"]["interests"][0] == "festival":
        focus = "company"
    options = []
    traffic = t["traffic"]
    if "recentTraffic" in t:
        traffic = {edge: sum(count for _, count in rows) for edge, rows in t["recentTraffic"].items()}

    def offer(kind, place, reason, weight, target=None):
        if (place, kind) in built_here or WOOD[kind] > stock - 2:
            return
        if kind in LANDMARKS and (not a.get("policy", {}).get("collaboration", True)
                                  or sum(k == kind for _, k in built_here) >= 2):
            return
        if kind == "exchange" and not a.get("policy", {}).get("business", True):
            return
        if target and frozenset((place, target)) in used_edges:
            return
        terms = {"type": "propose_project", "kind": kind, "region": place, "designer": designer,
                 "publisher": "mei", "reason": reason, "need": NEED[kind], "wood": WOOD[kind],
                 "estimate": HOURS.get(kind, 0), "gain": GAIN.get(kind, 0)}
        if target:
            terms["target"] = target
        options.append((weight + 3 * (focus == NEED[kind]), terms))

    for key, r in a["regions"].items():
        if r["discovered"] is None:
            continue
        local = [f for f in t["folk"].values() if f["home"] == key]
        if not local:
            continue
        for kind in (*TIERS, "festival-hall", "lighthouse", "exchange", "mill"):
            if kind in TIERS:
                if TIERS.index(kind) != r.get("tier", 0):
                    continue
                if kind != "shelter" and not any(p["region"] == key and p["kind"] in TIERS
                                                  and p["uses"] >= 2 for p in built(a)):
                    continue
            if kind == "lighthouse" and not any(key in e.split(":") for e in traffic):
                continue
            if kind == "mill" and "pine" not in r["deposits"]:
                continue
            need = NEED[kind]
            count = sum(f["scores"][need] < 60 for f in local)
            if count:
                offer(kind, key, f"{count} local {need} needs below 60", count * 2 + 2)
    for edge, trips in sorted(traffic.items()):
        if trips < 3:
            continue
        x, y = edge.split(":")
        if a["regions"][x]["lat"] != a["regions"][y]["lat"]:
            kind = "bridge"
        elif "islands" in (a["regions"][x]["biome"], a["regions"][y]["biome"]):
            kind = "ferry"
        else:
            kind = "road"
        reason = f"{trips} crossings in the last 8 watches" if "recentTraffic" in t else f"{trips} recorded crossings"
        offer(kind, x, reason, min(trips, 7), y)
    return [o for _, o in sorted(options, key=lambda item: -item[0])[:3]]


def benefit(plan):
    effects = []
    if plan["estimate"]:
        effects.append(f"up to {plan['estimate']}h saved per trip")
    if plan["gain"]:
        effects.append(f"+{plan['gain']} {plan['need']} per household use")
    days = " · 3 days, 2+ suppliers" if plan["kind"] in LANDMARKS else ""
    return f"{plan['reason']} · {plan['wood']} pine{days} · " + ", ".join(effects)


def household_use(a):
    for plan in built(a):
        if not plan.get("gain"):
            continue
        # Serve the worst-off household first. A venue has finite capacity.
        need = plan["need"]
        folk = sorted(a["town"]["folk"].items(), key=lambda item: item[1]["scores"][need])
        for name, f in folk:
            if f["home"] != plan["region"] or f["scores"][need] >= 60:
                continue
            if any(r["person"] == name and r["need"] == need for r in a["town"]["requests"]):
                continue  # never close an outstanding delivery by passive use
            amount = min(100 - f["scores"][need], plan["gain"])
            f["scores"][need] += amount
            plan["uses"] += 1
            plan["benefit"] += amount
            stars = min(5, 2 + amount // 6)
            plan["ratings"].append({"person": name, "stars": stars, "watch": a["town"]["watch"]})
            del plan["ratings"][:-8]
            break

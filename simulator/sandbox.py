"""Opt-in Millbrook scheduling and the authoritative side of civic app actions."""

import json

from . import atlas, autonomy, civic_apps, expeditions, inventions, missions, townsfolk, works
from .engine import Refused


CONTROL = {"start_sandbox", "town_watch", "set_town", "publish_app"}
STEPS = {"organize_supply", "review_needs", "claim_request", "pass_board", "choose_route", "travel_delivery", "rest_delivery",
         "gather_supply", "recover_load", "deliver_supply", "serve_neighbor", "release_claim", "help_repair"}
FIT = {"trail": "travel", "market": "food", "festival": "company", "shelter": "warmth", "stock": "repairs"}


def active(a):
    return bool(a.get("town", {}).get("settings", {}).get("sandbox"))


def enroll(a, agent):
    if "town" in a:
        a["town"]["agendas"].setdefault(agent, {"wake": 0, "served": 0, "recent": [], "wait": "Looking for work"})


def renew(a, agent, turn):
    """An explorer can start another pursuit without waiting for every other explorer."""
    if not active(a) or not autonomy.policy(a)["enabled"]:
        return
    p, town = a["people"][agent], a["town"]
    agenda = town["agendas"][agent]
    mind = p.get("mind", {})
    if len(p["completed"]) != len(a["regions"]) or p["mission"].get("trip"):
        return
    if autonomy.current(p) or mind.get("remaining") or agenda.get("claim"):
        return
    if not autonomy.policy(a)["hours"] or town["watch"] < agenda.get("renew", 0):
        return
    trial = p["mission"].get("trial")
    if trial and any(o["mission"].get("trip", {}).get("host") == agent for o in a["people"].values()):
        return
    a.setdefault("life", {"number": 1, "turn": turn, "started": 0})
    a.setdefault("ventures", [])
    missions.begin(a, agent)
    mind = p.setdefault("mind", {"goals": [], "memories": []})
    mind.update(remaining=autonomy.policy(a)["goals"], drives=autonomy.drives(a, agent), visited=False)
    agenda["renew"] = town["watch"] + autonomy.policy(a)["hours"] * 3600 // townsfolk.INTERVAL


def release(a, row, reason):
    town = a["town"]
    ag = town["agendas"][row["lead"]]
    if row["cargo"]:
        row.setdefault("depot", a["people"][row["lead"]]["region"])
    ag.pop("claim")
    ag.update(failed=row["id"], wait=reason, wake=town["watch"] + 1)
    row.update(lead=None, attempts=row["attempts"] + 1)
    town["stats"]["reopened"] += 1
    town["stats"]["failed"] += int(row.get("mode") == "efficient")


def watch(a, turn):
    town = a["town"]
    damage = townsfolk.advance(a)
    now = town["watch"]
    for row in town["requests"]:
        if row["lead"] and now >= row["lease"]:
            release(a, row, "Claim expired; try a different approach")
    period = autonomy.policy(a)["hours"] * 3600 // townsfolk.INTERVAL
    if a.get("life") and period and now % period == 0:
        a["life"].update(number=a["life"]["number"] + 1, turn=turn)
        a["ventures"] = [v for v in a["ventures"] if a["life"]["number"] - v["chapter"] < 2]
    for agent, p in a["people"].items():
        goal = autonomy.current(p)
        if goal and now >= goal.get("until", now + 1):
            autonomy.finish(a, agent, goal, turn, "Agreement expired; reconsider the partner or supplies.")
        renew(a, agent, turn)
    text = f"{a['season']} · watch {now}. {len(town['requests'])} requests · wellbeing {town['trend'][-1]}/100."
    if damage:
        text += f" Severe storm: {damage['asset']} damaged at {a['regions'][damage['region']]['name']}."
    return text


def control(a, action, turn, *, chronos=False):
    kind = action["type"]
    t = a.get("town")
    if kind == "start_sandbox":
        if t or not a.get("missions") or a.get("life") or set(action) != {"type"}:
            raise Refused("Start a fresh Millbrook mission first")
        a["town"] = townsfolk.initial()
        for agent in a["people"]:
            enroll(a, agent)
        text = "Eight townsfolk opened Mei’s request board. Frostlight can compare delivery routes."
    elif not t:
        raise Refused("No town")
    elif kind == "town_watch":
        if (not chronos or not active(a) or not autonomy.policy(a)["enabled"] or type(action.get("watch")) is not int
                or action != {"type": kind, "watch": t["watch"] + 1}):
            raise Refused("Invalid town watch")
        text = watch(a, turn)
    elif kind == "set_town":
        key = action.get("feature")
        if (set(action) != {"type", "feature", "enabled"} or type(action["enabled"]) is not bool
                or not isinstance(key, str) or key not in t["settings"]):
            raise Refused("Unknown town setting")
        if key == "sandbox" and not action["enabled"] and (inventions.active(a) or t["damage"]):
            raise Refused("Finish active construction and storm repairs before returning to chapters")
        t["settings"][key] = action["enabled"]
        if key == "storms" and not action["enabled"]:
            t["storm"] = False
        if not action["enabled"] and key in t["apps"]:
            t["apps"][key]["published"] = False
        text = f"{key.title()} {'enabled' if action['enabled'] else 'disabled'}."
    else:
        key = action.get("app")
        app = t["apps"].get(key) if isinstance(key, str) else None
        if (not app or set(action) != {"type", "app", "version", "publish"} or type(action["publish"]) is not bool
                or action["version"] != app["version"] or action["publish"] == app["published"]
                or (action["publish"] and not t["settings"][key])):
            raise Refused("Review the current app version")
        app["published"] = action["publish"]
        text = f"{app['title']} · {'published' if app['published'] else 'withdrawn'}."
    atlas.record(a, turn, "juniper", "Chronos" if chronos else "Architect", text, "home")
    atlas.tick(a, turn, "juniper")
    return {"action": action, "text": text, "sources": [], "architect": True}


def graph(a):
    known = {k for k, r in a["regions"].items() if r["discovered"] is not None}
    return tuple((k, target, expeditions.travel_cost(a, k, target))
                 for k in sorted(known) for target in expeditions.neighbors(a, k) if target in known)


def request(town, key):
    return next((r for r in town["requests"] if r["id"] == key), None)


def local_store(a, row):
    if a["town"]["settings"]["routes"]:
        return next((d for d in a["town"].get("depots", []) if d["region"] == row["region"]
                     and d["need"] == row["need"] and d["stock"] >= row["quantity"] - row["delivered"]), None)


def stops(a, row, here):
    pickup = row["supply"] and row["delivered"] < row["quantity"] and not row["cargo"]
    result = ["home"] if pickup and here != "home" and not local_store(a, row) else []
    if "depot" in row:
        result.append(row["depot"])
    target = row["region"]
    if row["need"] == "travel":
        if not row.get("escorting"):
            result.append(target)
        result.append(row["destination"])
    else:
        result.append(target)
    return result


def dispatch(a, row, here, energy):
    t = a["town"]
    key = {"id": row["id"]}
    if not energy:
        return [{"type": "rest_delivery", **key}]
    depot = local_store(a, row)
    if (row["supply"] and not row["cargo"] and row["delivered"] < row["quantity"]
            and here == (row["region"] if depot else "home")):
        if not depot and stock(a, row["supply"]) < row["quantity"] - row["delivered"]:
            return [{"type": "release_claim", **key}]
        return [{"type": "gather_supply", **key}]
    via = stops(a, row, here)
    if here == via[0]:
        if "depot" in row:
            return [{"type": "recover_load", **key}]
        if row["cargo"]:
            return [{"type": "deliver_supply", **key}]
        options = [{"type": "serve_neighbor", **key}]
        if row["need"] == "repairs" and not row.get("asset") and autonomy.policy(a)["invention"]:
            insulation = t["folk"][row["person"]]["insulation"]
            options.append({"type": "serve_neighbor", **key, "change": "retire" if insulation else "upgrade"})
        return options
    if not t["settings"]["routes"] or not active(a):
        direct = civic_apps.paths(graph(a), here, False).get(via[0])
        routes = {"direct": {"steps": direct[0], "energy": direct[1]}} if direct else {}
    else:
        routes = civic_apps.compare(graph(a), here, via)
    if not routes:
        return [{"type": "release_claim", **key}]
    if not row["mode"] and "efficient" in routes:
        return [{"type": "choose_route", **key, "mode": mode, "estimate": routes[mode]["energy"],
                 "hours": journey_hours(a, here, routes[mode]["steps"])}
                for mode in ("efficient", "direct")]
    route = routes.get(row["mode"], routes["direct"])
    target = route["steps"][0]
    cost = expeditions.travel_cost(a, here, target)
    if cost > energy:
        return [{"type": "rest_delivery", **key}]
    return [{"type": "travel_delivery", **key, "target": target, "energy": cost}]


def journey_hours(a, origin, steps):
    return sum(works.duration(a, left, right)[0] for left, right in zip([origin, *steps], steps))


def dashboard(a, *, owner):
    """Read-only projections. No draft app data, executable content or raw actions."""
    t = a["town"]
    apps = {k: {field: app[field] for field in ("title", "author", "version", "published", "access")}
            for k, app in t["apps"].items() if owner or app["published"]}
    view = {"watch": t["watch"], "clock": t["clock"], "storm": t["storm"], "apps": apps,
            "active": active(a), "health": townsfolk.wellbeing(t), "service": townsfolk.service(t),
            "open": len(t["requests"]), "people": len(t["folk"]),
            "stats": {k: t["stats"][k] for k in townsfolk.METRICS},
            "due": t["due"], "onTime": t["onTime"], "trend": t["trend"], "seasons": t["seasons"],
            "damage": [{k: d[k] for k in ("asset", "region", "watch")} for d in t["damage"]],
            "agendas": {k: {field: ag[field] for field in ("wait", "wake", "renew", "served", "hours", "saved")
                            if field in ag} for k, ag in t["agendas"].items()}}
    if "depots" in t:
        view["depots"] = [{k: d[k] for k in ("region", "need", "opened", "demand", "stock", "shipped", "uses", "gain")}
                          for d in t["depots"]]
        view["chained"] = t["chained"]
    if owner:
        view["settings"] = t["settings"]
    if "board" in apps:
        for key in ("requests", "history"):
            view[key] = [{k: r[k] for k in ("id", "need", "supply", "quantity", "urgent", "region", "person",
                          "lead", "helper", "delivered", "posted", "due", "rating", "finished", "gain", "asset",
                          "attempts", "destination", "prevented", "observed") if k in r} for r in t[key][-40:]]
    if "routes" in apps:
        view["network"] = [[x, y, cost, works.duration(a, x, y)[0]] for x, y, cost in graph(a)]
    return view


def stock(a, supply):
    if supply == "pine":
        return a["regions"]["home"]["deposits"]["pine"]["stock"]
    return a["town"]["meals"]


def review(a, agent, energy):
    """One rotating steward checks for preventable shortages between commitments."""
    if not active(a) or not energy or not autonomy.policy(a)["enabled"]:
        return []
    t = a["town"]
    if (not t["settings"]["board"] or not t["settings"]["needs"] or t["requests"]
            or t.get("reviewed") == t["watch"] or inventions.active(a)):
        return []
    people = a["people"]
    if (any(len(p["completed"]) != len(a["regions"]) for p in people.values())
            or agent != sorted(people)[t["watch"] % len(people)]):
        return []
    p = people[agent]
    if (p["region"] != "home" or p["offer"] or p["petition"] or p["mission"].get("trip")
            or autonomy.current(p) or p.get("mind", {}).get("remaining")):
        return []
    return [{"type": "review_needs", "watch": t["watch"]}]


def choices(a, agent, energy):
    t = a.get("town")
    if not t or not autonomy.policy(a)["enabled"]:
        return []
    ag, p = t["agendas"][agent], a["people"][agent]
    if p["petition"] or p["offer"]:
        return []
    if ag.get("claim"):
        return dispatch(a, request(t, ag["claim"]), p["region"], energy)
    if (not active(a) or not t["settings"]["needs"] or not t["settings"]["board"]
            or p["mission"].get("trip") or ag["wake"] > t["watch"] or not energy):
        return []
    if p["region"] != "home" and p["region"] not in p["completed"]:
        return []
    # This recorded action is the rules boundary. Old journals still resolve
    # their original reviews, traffic, plans and one-watch ratings unchanged.
    if (a.get("life") and "depots" not in t and not t["requests"] and p["region"] == "home"
            and not inventions.active(a)):
        return [{"type": "organize_supply"}]
    chaining = ag.get("chain") == t["watch"] and p["region"] != "home"
    nearby = {p["region"], *expeditions.neighbors(a, p["region"])} if chaining else set()
    rows = []
    helpers = []
    for row in t["requests"]:
        if row["lead"]:
            if (row["need"] == "repairs" and row["delivered"] == 1 and row["cargo"] == 1
                    and p["region"] == row["region"] and autonomy.policy(a)["collaboration"]):
                helpers.append({"type": "help_repair", "id": row["id"]})
            continue
        if row["need"] == "travel" and not any(
                k != "home" and r["discovered"] is not None for k, r in a["regions"].items()):
            continue
        depot = local_store(a, row)
        if chaining and (row["region"] not in nearby or row.get("depot", row["region"]) not in nearby
                         or (row["supply"] and not row.get("cargo") and not depot)):
            continue
        if (row["supply"] and not row.get("cargo") and not depot
                and stock(a, row["supply"]) < row["quantity"] - row["delivered"]):
            continue
        rows.append({k: row[k] for k in ("id", "need", "urgent", "affected", "due")})
    preferences = [FIT[k] for k in p["mission"]["interests"]]
    matches = civic_apps.matches(rows, preferences, ag.get("last"), ag.get("failed"))
    options = helpers + [{"type": "claim_request", "id": key} for key in matches]
    return options + [{"type": "pass_board"}] if options else []


def describe(a, action):
    kind = action["type"]
    if kind == "organize_supply":
        return "Review recurring shortages and set up standing supply routes"
    if kind == "review_needs":
        return "Check the town computer for shortages expected over the next season"
    if kind == "pass_board":
        return "Leave these requests to others and reconsider next watch"
    if kind == "choose_route":
        return f"Frostlight · {action['mode']} itinerary · estimated {action['hours']}h, {action['estimate']} energy"
    r = request(a["town"], action["id"])
    if not r:
        return "Request closed"
    return (f"{action.get('change', kind.replace('_', ' '))} · {r['person']} needs {r['need']} in {a['regions'][r['region']]['name']}"
            f" · {'urgent' if r['urgent'] else 'routine'} · due watch {r['due']}")


def finish(a, row, action, turn):
    t, need = a["town"], row["need"]
    f = t["folk"][row["person"]]
    if need == "repairs":
        townsfolk.restore(t, a, row)
        if change := action.get("change"):
            f["insulation"] = 2 if change == "upgrade" else 0
            row["change"] = change
    scores = f["scores"]
    before = scores[need]
    scores[need] = min(100, before + 65)
    row.update(finished=t["watch"], turn=turn, gain=scores[need] - before)
    if "depots" in t:
        row.update(observed=0, prevented=0)
        for prior in t["history"]:
            if ("prevented" in prior and "rating" not in prior and prior["person"] == row["person"]
                    and prior["need"] == need):
                prior["recurred"] = True
    t["stats"]["served"] += 1
    if row["mode"]:
        t["stats"]["routed"] += 1
        for k in ("energy", "baseline", "rests"):
            t["stats"][k] += row[k]
    ag = t["agendas"][row["lead"]]
    ag.pop("claim")
    ag.update(last=need, wake=t["watch"] + 1, wait="Service complete; watching for new needs")
    if "depots" in t and a["people"][row["lead"]]["region"] != "home":
        ag.update(chain=t["watch"], wake=t["watch"], wait="Checking nearby jobs before returning")
    ag["served"] += 1
    ag["recent"].append({k: row[k] for k in ("person", "need", "gain", "finished", "id")})
    del ag["recent"][:-4]
    t["requests"].remove(row)
    t["history"].append(row)
    del t["history"][:-96]
    return f"Completed #{row['id']} for {row['person']} · {need} {before} → {scores[need]}."


def resolve(roster, a, state, agent, action, turn):
    menu = review if action["type"] == "review_needs" else choices
    if not any(json.dumps(action, sort_keys=True) == json.dumps(option, sort_keys=True)
               for option in menu(a, agent, state["energy"])):
        raise Refused("Service no longer available")
    t, p, kind = a["town"], a["people"][agent], action["type"]
    ag, row = t["agendas"][agent], request(t, action.get("id"))
    text = describe(a, action)
    if kind == "rest_delivery":
        state["energy"] = expeditions.MAX_ENERGY
        row["rests"] += 1
    else:
        state["energy"] -= action.get("energy", 1)
    if kind == "organize_supply":
        t.update(depots=[], recentTraffic={}, chained=0)
        townsfolk.provision(a)
        townsfolk.distribute(t)
        text = (f"Opened {len(t['depots'])} standing supply routes for recurring shortages. "
                f"Local services: {sum(d['uses'] for d in t['depots'])}.")
    elif kind == "review_needs":
        t["reviewed"] = t["watch"]
        count = townsfolk.anticipate(a)
        text = f"Checked seasonal demand against local services. Advance requests on Mei’s board: {count}."
    elif kind == "claim_request":
        if ag.pop("chain", None) == t["watch"] and p["region"] != "home":
            t["chained"] += 1
        ag.update(claim=row["id"], wait=f"Delivering #{row['id']} · {row['need']}")
        row.update(lead=agent, lease=t["watch"] + 3, cargo=row.get("cargo", 0), mode=None,
                   energy=0, rests=0, baseline=0, escorting=False)
        if row["need"] == "travel":
            row["destination"] = ("home" if row["region"] != "home" else
                                  next(k for k, r in a["regions"].items() if k != "home" and r["discovered"] is not None))
        t["stats"]["claims"] += 1
        text = f"Claimed #{row['id']} on Mei’s board. " + text
    elif kind == "pass_board":
        ag.update(wake=t["watch"] + 1, wait="Declined this watch; checking again next watch")
    elif kind == "release_claim":
        release(a, row, "Supplies or route unavailable")
    elif kind == "recover_load":
        del row["depot"]
    elif kind == "gather_supply":
        count = row["quantity"] - row["delivered"]
        depot = local_store(a, row)
        if depot:
            depot["stock"] -= count
        elif row["supply"] == "meal":
            t["meals"] -= count
        else:
            a["regions"]["home"]["deposits"]["pine"]["stock"] -= count
            atlas.price(a, "pine")
        row["cargo"] = count
        text = f"Collected {count} {row['supply']} for #{row['id']}."
    elif kind == "choose_route":
        row["mode"] = action["mode"]
        routes = civic_apps.compare(graph(a), p["region"], stops(a, row, p["region"]))
        row["baseline"] = routes["direct"]["energy"]
        t["stats"]["searches"] += 1
        t["stats"]["adopted"] += int(row["mode"] == "efficient")
    elif kind == "travel_delivery":
        p["region"] = action["target"]
        row["energy"] += action["energy"]
        text = f"#{row['id']} via {a['regions'][p['region']]['name']} · {action['energy']} energy."
    elif kind in ("deliver_supply", "help_repair"):
        row["cargo"] -= 1
        row["delivered"] += 1
        if kind == "help_repair":
            row["helper"] = agent
            ag.update(wake=t["watch"] + 1, wait="Helped with repairs")
            t["stats"]["assists"] += 1
        text = f"Delivered {row['delivered']}/{row['quantity']} {row['supply']} for #{row['id']}."
    elif kind == "serve_neighbor":
        if row["need"] == "travel" and not row["escorting"]:
            row["escorting"] = True
            text = f"Met {row['person']} for the journey."
        else:
            text = finish(a, row, action, turn)
    atlas.record(a, turn, agent, roster[agent]["name"], text, p["region"])
    atlas.tick(a, turn, agent)
    return {"action": action, "text": text, "sources": [], "region": p["region"]}

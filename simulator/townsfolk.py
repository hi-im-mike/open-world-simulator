"""Millbrook households, seasons and service outages. Only recorded events advance time."""

from copy import deepcopy
from statistics import median

from . import atlas, civic_apps, works


INTERVAL = 1200  # active seconds per town watch; no wall-clock reads in replay
SEASON = 4
NEEDS = ("food", "warmth", "repairs", "travel", "company")
PEOPLE = ("Alder", "Bea", "Clover", "Dev", "Elin", "Finn", "Hazel", "Iris")
SUPPLY = {"food": "meal", "warmth": "pine", "repairs": "pine"}
METRICS = ("hours", "saved", "claims", "assists", "served", "reopened", "storms", "repairs",
           "outageWatches", "searches", "adopted", "routed", "energy", "baseline", "rests", "failed")


def initial():
    folk = {}
    for i, name in enumerate(PEOPLE):
        scores = dict.fromkeys(NEEDS, 82)
        scores[NEEDS[i % len(NEEDS)]] = 20 + i * 3
        folk[name] = {"community": "Elf" if i % 2 == 0 else "Human", "home": "home", "scores": scores,
                      "preference": NEEDS[(i + 2) % len(NEEDS)], "insulation": 0}
    town = {"watch": 0, "clock": 0, "watchStart": 0, "traffic": {}, "storm": False,
            "folk": folk, "meals": 8, "requests": [], "history": [], "next": 1,
            "settings": dict.fromkeys(("sandbox", "needs", "storms", "board", "routes"), True),
            "apps": {key: {**app, "published": False} for key, app in civic_apps.APPS.items()},
            "trend": [], "damage": [], "agendas": {}, "due": 0, "onTime": 0, "seasons": [],
            "stats": dict.fromkeys(METRICS, 0)}
    post(town)
    town["trend"].append(wellbeing(town)["score"])
    return town


def wellbeing(town):
    folk = list(town["folk"].values())

    def mean(group):
        return round(sum(sum(f["scores"].values()) for f in group) / (len(group) * len(NEEDS)), 1)

    places = {key: mean([f for f in folk if f["home"] == key]) for key in sorted({f["home"] for f in folk})}
    return {"score": mean(folk), "lowest": min(places, key=places.get), "places": places,
            "critical": sum(min(f["scores"].values()) < 25 for f in folk),
            "communities": {k: mean([f for f in folk if f["community"] == k]) for k in ("Elf", "Human")},
            "categories": {k: round(sum(f["scores"][k] for f in folk) / len(folk), 1) for k in NEEDS}}


def post(town, *, forecast=None):
    for name, person in town["folk"].items():
        for need, score in person["scores"].items():
            if forecast is not None:
                if (name, need) not in forecast:
                    continue
            elif score >= 45:
                continue
            row = next((r for r in town["requests"] if r["person"] == name and r["need"] == need), None)
            damage = next((d for d in town["damage"] if d["person"] == name and need == "repairs"), None)
            urgent = score < 25 or bool(damage)
            if not row:
                row = {"id": town["next"], "person": name, "need": need, "posted": town["watch"],
                       "due": town["watch"] + (2 if urgent else 4), "region": person["home"],
                       "supply": SUPPLY.get(need), "quantity": 2 if need == "repairs" else 1,
                       "delivered": 0, "lead": None, "attempts": 0}
                town["requests"].append(row)
                town["next"] += 1
                if forecast:
                    row["due"] = forecast[name, need]
            row.update(urgent=urgent, affected=damage["affected"] if damage else 1)
            if damage:
                row.update(region=damage["region"], asset=damage["asset"])


def anticipate(a):
    """Review one season of consumption, allowing for existing buildings and their capacity.

    No foreknowledge of storms, speculative rewards or updates to real ratings/stock.
    Post at most three near-term shortages; only a real delivery can fulfill them.
    """
    town = a["town"]
    projection = {"town": deepcopy(town), "inventions": deepcopy(works.built(a))}
    future = projection["town"]
    forecast = {}
    for _ in range(SEASON):
        future["watch"] += 1
        consume(projection)
        post(future)
        for row in future["requests"]:
            key = row["person"], row["need"]
            if town["folk"][key[0]]["scores"][key[1]] <= 60 and len(forecast) < 3:
                forecast.setdefault(key, future["watch"])
    post(town, forecast=forecast)
    return len(forecast)


def storm(a):
    town = a["town"]
    available = [name for name in PEOPLE if not any(d["person"] == name for d in town["damage"])
                 and not any(r["person"] == name and r["need"] == "repairs" for r in town["requests"])]
    if not available:
        return
    name = available[atlas.number(a["seed"], town["watch"]) % len(available)]
    f = town["folk"][name]
    damage = {"person": name, "watch": town["watch"], "asset": "Roof", "region": f["home"], "affected": 1}
    # Only suspend a shortcut after the base land network is fully surveyed.
    ferries = [p for p in a.get("inventions", []) if p["kind"] == "ferry" and p["stage"] == "complete"
               and [p["region"], p["target"]] in a["routes"]]
    if ferries and not any("edge" in d for d in town["damage"]) and all(
            r["discovered"] is not None for r in a["regions"].values()):
        ferry = ferries[town["stats"]["storms"] % len(ferries)]
        edge = [ferry["region"], ferry["target"]]
        a["routes"].remove(edge)
        damage.update(asset="Ferry", region=edge[0], edge=edge, affected=len(PEOPLE))
    else:
        f["scores"]["warmth"] = max(0, f["scores"]["warmth"] - (10 if f["insulation"] else 35))
    f["scores"]["repairs"] = 10
    town["damage"].append(damage)
    town["stats"]["storms"] += 1
    return damage


def restore(town, a, row):
    damage = next((d for d in town["damage"] if d["person"] == row["person"]), None)
    if damage:
        if "edge" in damage:
            a["routes"].append(damage["edge"])
        town["stats"]["outageWatches"] += town["watch"] - damage["watch"]
        town["damage"].remove(damage)
    town["stats"]["repairs"] += 1


def consume(a):
    town = a["town"]
    now = town["watch"]
    season = atlas.SEASONS[(now // SEASON) % 4]
    for f in town["folk"].values():
        decay = {"food": 5, "warmth": (9 if season == "Winter" else 3) - f["insulation"],
                 "repairs": 2, "travel": 8 if now % SEASON == 1 else 2, "company": 4}
        for need, loss in decay.items():
            f["scores"][need] = max(0, f["scores"][need] - loss - int(f["preference"] == need))
    works.household_use(a)


def advance(a):
    town = a["town"]
    town["watch"] += 1
    town["clock"] = max(town["clock"], town["watchStart"] + 144)
    town["watchStart"] = town["clock"]
    town["storm"] = False
    now = town["watch"]
    season = atlas.SEASONS[(now // SEASON) % 4]
    a["season"] = season
    a["weather"] = atlas.WEATHER[atlas.number(a["seed"], now) % 4]
    town["meals"] = min(16, town["meals"] + (4 if season in ("Summer", "Autumn") else 2))
    for r in a["regions"].values():
        if pine := r["deposits"].get("pine"):
            pine["stock"] = min(pine["capacity"], pine["stock"] + (4 if r.get("mill") else 2))
    atlas.price(a, "pine")
    for row in town["requests"] + town["history"]:
        if row["due"] == now - 1:
            town["due"] += 1
            town["onTime"] += int(row.get("finished", now) <= row["due"])
    if now % SEASON == 0:
        town["seasons"].append({"watch": now, "due": town["due"], "onTime": town["onTime"]})
        del town["seasons"][:-8]
        town["due"] = town["onTime"] = 0
    if not town["settings"]["needs"]:
        return None
    settlements = sorted(k for k, r in a["regions"].items() if r["settlement"] and r["discovered"] is not None)
    for i, (name, f) in enumerate(town["folk"].items()):
        if i and f["home"] == "home" and not any(r["person"] == name for r in town["requests"]):
            if len(settlements) > 1:
                f["home"] = settlements[1 + (i - 1) % (len(settlements) - 1)]
    consume(a)
    damage = None
    if town["settings"]["storms"] and now % (SEASON * 2) == SEASON:
        a["weather"] = "Snow" if season == "Winter" else "Rain"
        town["storm"] = True
        damage = storm(a)
    post(town)
    # Judge the outcome after the next period's consumption and weather.
    for row in town["history"]:
        if "rating" not in row:
            sustained = town["folk"][row["person"]]["scores"][row["need"]] >= 65
            row["rating"] = max(1, 5 - min(3, max(0, row["finished"] - row["due"])) - int(not sustained))
    town["trend"].append(wellbeing(town)["score"])
    del town["trend"][:-16]
    return damage


def service(town):
    rows = town["history"]
    ratings = [r["rating"] for r in rows if "rating" in r]
    return {"wait": median([r["finished"] - r["posted"] for r in rows]) if rows else None,
            "stars": round(sum(ratings) / len(ratings), 1) if ratings else None,
            "late": sum(r["due"] < town["watch"] for r in town["requests"])}

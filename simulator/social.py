"""Public social memory derived from Atlas events, never from model or whisper text."""

from .engine import Refused


def initial():
    return {"bonds": {}, "mood": {"label": "Calm", "strength": 0, "turn": 0, "reason": "At ease"}}


def fade(a, turn):
    # Emotional intensity fades on world time. Reading a frame or pausing is inert.
    for p in a["people"].values():
        mood = p["mood"]
        if mood["strength"] and mood["turn"] < turn:
            mood["strength"] = max(0, mood["strength"] - 4)
            if not mood["strength"]:
                mood.update(label="Calm", reason="Time to reflect", turn=turn)


def feel(p, turn, label, reason, strength=72):
    # A routine rest shouldn't immediately erase a big success or a setback.
    if strength >= p["mood"]["strength"]:
        p["mood"] = {"label": label, "strength": strength, "turn": turn, "reason": reason}


def remember(p, other, turn, reason, trust, warmth, *, rivals=None):
    bond = p["bonds"].setdefault(other, {"trust": 50, "warmth": 50, "recent": []})
    for key, delta in (("trust", trust), ("warmth", warmth)):
        # Established friendships take more than repeated small trades to max out.
        if delta > 0 and bond[key] >= 80:
            delta = 1
        bond[key] = min(100, max(0, bond[key] + delta))
    t, w = bond["trust"], bond["warmth"]
    if rivals is None:
        rivals = bond.get("status") == "Rivals"
    bond["status"] = ("Rivals" if rivals else "Strained" if min(t, w) < 45
                      else "Close friends" if min(t, w) >= 85 else "Trusted partners" if t >= 75 and t > w
                      else "Friends" if w >= 65 else "Acquaintances")
    bond["recent"].insert(0, {"turn": turn, "reason": reason})
    del bond["recent"][3:]


GATHERINGS = {
    "celebrate": ("Shared a feast", "Joyful", 2, 10),
    "mediate": ("Talked things through", "Relieved", 12, 4),
    "compete": ("Entered a rivalry", "Competitive", -4, -12),
}


def gathering(a, action, turn):
    left, right, occasion = action["agent"], action["other"], action["occasion"]
    if (not all(isinstance(k, str) and k in a["people"] for k in (left, right))
            or left == right or not isinstance(occasion, str) or occasion not in GATHERINGS):
        raise Refused("Choose two different explorers and a gathering")
    reason, mood, trust, warmth = GATHERINGS[occasion]
    for who, other in ((left, right), (right, left)):
        p = a["people"][who]
        remember(p, other, turn, reason, trust, warmth, rivals=occasion == "compete")
        feel(p, turn, mood, f"{reason} with {other}", 100)
    return f"{reason}: {left} and {right}."


def record(a, agent, action, turn):
    people = a["people"]
    p, kind = people[agent], action["type"]
    if kind == "share_discovery":
        other = action["target"]
        item = a["materials"][action["material"]]["name"]
        remember(p, other, turn, f"Shared a tip about {item}", 0, 2)
        remember(people[other], agent, turn, f"Received a tip about {item}", 3, 2)
        feel(people[other], turn, "Grateful", f"{agent} shared a discovery", 84)
        feel(p, turn, "Hopeful", "Passed along a discovery", 56)
    elif kind == "trade" and "seller" in action:
        seller = action["seller"]
        remember(p, seller, turn, "Bought supplies", 5, 1)
        remember(people[seller], agent, turn, "Sold supplies", 3, 2)
        feel(p, turn, "Relieved", "Secured supplies")
        feel(people[seller], turn, "Pleased", "Found a buyer")
    elif kind == "harvest_resource":
        key, here = action["material"], p["region"]
        if not a["regions"][here]["deposits"][key]["stock"]:
            for other, peer in people.items():
                if other != agent and peer["region"] == here and (
                        peer["petition"] == key or (peer["offer"] or {}).get("material") == key):
                    remember(peer, agent, turn, "Took the last of a contested resource", -5, -9)
                    feel(peer, turn, "Frustrated", f"{agent} took the last available stock", 96)
    elif kind in ("build_project", "expire_project"):
        plan = a["inventions"][-1]
        team = {plan["designer"], plan["publisher"], plan["proposer"], *(c["agent"] for c in plan["contributions"])}
        success = kind == "build_project"
        reason = ("Finished " if success else "Couldn’t finish ") + plan["title"]
        for who in sorted(team):
            feel(people[who], turn, "Proud" if success else "Disappointed", reason, 100)
            for other in sorted(team - {who}):
                remember(people[who], other, turn, reason, 6 if success else -6, 4 if success else -2,
                         rivals=False if success else None)
    elif kind in ("rest", "rest_project"):
        feel(p, turn, "Rested", "Caught a breath", 44)
    elif kind in ("explore_region", "revisit_region", "prospect"):
        feel(p, turn, "Curious", "Looking for new discoveries", 60)
    elif kind in ("craft", "establish_settlement", "design_project"):
        feel(p, turn, "Inspired", "Created something new", 88)
    elif kind == "decline":
        feel(p, turn, "Wary", "Passed on an offer")
    elif kind == "complete_survey":
        feel(p, turn, "Content", "Finished fieldwork", 52)


def prefer(p, options):
    """Rank, never filter, legal choices. Stable ties keep the seeded exploration order."""
    if len(options) < 2:
        return options
    mood = p["mood"]["label"]
    if options[0]["type"] == "explore_region" and mood in ("Wary", "Frustrated", "Disappointed"):
        return sorted(options, key=lambda o: o["energy"])
    if options[0]["type"] == "share_discovery":
        def affinity(option):
            bond = p["bonds"].get(option["target"], {})
            if bond.get("status") == "Rivals":
                return -102
            trust, warmth = bond.get("trust", 50), bond.get("warmth", 50)
            # Outgoing explorers reach beyond their usual circle; wary ones seek trusted peers.
            if mood in ("Joyful", "Curious"):
                return -warmth if min(trust, warmth) >= 45 else -101
            return trust + warmth
        return sorted(options, key=affinity, reverse=True)
    if options[0].get("seller"):
        def reliability(option):
            if "seller" not in option:
                return -1
            return p["bonds"].get(option["seller"], {}).get("trust", 50)
        return sorted(options, key=reliability, reverse=True)
    return options


def context(p, choices):
    """A short, first-person perspective, not the other explorers' private state."""
    mood = p["mood"]
    text = f" Feeling {mood['label']} ({mood['reason']}, intensity {mood['strength']}/100)."
    if choices[0]["type"] in ("share_discovery", "keep_savings") or choices[0].get("seller"):
        peers = dict.fromkeys(o.get("seller") or o.get("target") or o.get("other") for o in choices)
        ties = [f"{k}: {b['status']}, trust {b['trust']}, warmth {b['warmth']}"
                for k in peers if (b := p["bonds"].get(k))]
        if ties:
            text += " Consider your relationships: " + "; ".join(ties) + "."
    return text

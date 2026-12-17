"""Bounded, replayable chapters of life after the survey. No clock or inference here."""

import json

from . import atlas, commons, computer, expeditions, inventions, missions, social
from .engine import Refused


DEFAULTS = {"enabled": True, "hours": 6, "goals": 3, "collaboration": True,
            "invention": True, "business": True, "proposals": True, "computer": True}
CONTROL = {"set_autonomy", "open_chapter", "review_rule"}
STEPS = {"reflect", "return_to_town", "rest_for_town", "accept_plan", "counter_plan",
         "decline_plan", "fulfil_plan", "abandon_plan", "repay_loan", "visit_venture", "stay_home"}
DRIVES = ("curiosity", "wealth", "belonging", "creativity", "recognition", "comfort", "purpose", "independence")
MOTIVES = {"discover": "curiosity", "prosper": "wealth", "settle": "belonging", "invent": "creativity"}
CAPABILITIES = {
    "gather": "hold a gathering to improve both people's mood and warmth",
    "teach": "share a field guide with a partner and future visitors",
    "hire": "hire a partner to work on this goal for the posted wage",
    "lend": "lend a partner 8 gold without interest, due next chapter",
    "supply": "give a partner one material from my pack",
    "admission": "co-own a venue with my partner; split each visitor's fee",
    "petition": "propose changing the standard wage, subject to owner approval",
    "study": "research an existing guide or personal survey",
    "rest": "take time to recover energy and reflect",
}
PAIRED = {"gather", "teach", "hire", "lend", "supply", "admission"}


def policy(a):
    return a.get("policy", DEFAULTS)


def current(p):
    goals = p.get("mind", {}).get("goals", [])
    return goals[-1] if goals and goals[-1]["status"] in ("invited", "countered", "working") else None


def ready(a):
    return (policy(a)["enabled"] and not inventions.active(a)
            and not any(ag.get("claim") for ag in a.get("town", {}).get("agendas", {}).values())
            and all(len(p["completed"]) == len(a["regions"]) and not p["offer"] and not p["petition"]
                    and not current(p) and not p.get("mind", {}).get("remaining") and not p.get("mission", {}).get("trip")
                    for p in a["people"].values()))


def due(a, now):
    if a.get("town", {}).get("settings", {}).get("sandbox"):
        return False
    life = a.get("life", {})
    hours = policy(a)["hours"]
    return bool(hours and now >= life.get("started", 0) + hours * 3600 and ready(a))


def drives(a, agent):
    p = a["people"][agent]
    mind = p.get("mind", {})
    scores = {k: mind.get("drives", {}).get(k, 30 + atlas.number(agent, k) % 35) for k in DRIVES}
    for k in DRIVES:
        scores[k] += atlas.number(agent, k, a["turn"]) % 16
    scores[MOTIVES[p["ambition"]]] += 15
    if p["gold"] < 300:
        scores["wealth"] += 20
    if not any(b["warmth"] >= 65 for b in p["bonds"].values()):
        scores["belonging"] += 10
    if any(b["author"] == agent and not b["readers"] for b in commons.contents(a, commons.LIBRARY)):
        scores["recognition"] += 25
    return {k: min(100, n) for k, n in scores.items()}


def control(a, action, turn):
    kind = action["type"]
    if kind == "set_autonomy":
        config = action.get("settings")
        if (set(action) != {"type", "settings"} or not isinstance(config, dict)
                or config.keys() != DEFAULTS.keys()
                or any(type(config[k]) is not type(v) for k, v in DEFAULTS.items())
                or config["hours"] not in (0, 1, 6, 24) or not 1 <= config["goals"] <= 3):
            raise Refused("Invalid autonomy settings")
        a["policy"] = dict(config)
        text = "Updated autonomy. New terms apply to future plans."
    elif kind == "review_rule":
        motion = a.get("motion")
        if (not motion or motion["status"] != "pending" or set(action) != {"type", "id", "approve"}
                or type(action["id"]) is not int or action["id"] != motion["id"]
                or type(action["approve"]) is not bool):
            raise Refused("This proposal is no longer pending")
        if action["approve"]:
            a["wage"] = motion["wage"]
        motion.update(status="approved" if action["approve"] else "declined", reviewed=turn)
        text = f"Proposal {motion['status']}: set the base wage to {motion['wage']} gold."
    else:
        if (set(action) != {"type", "started"} or type(action["started"]) is not int
                or action["started"] <= a.get("life", {}).get("started", 0) or not ready(a)):
            raise Refused("Finish the active expeditions and plans before opening another chapter")
        number = a.get("life", {}).get("number", 0) + 1
        a["life"] = {"number": number, "started": action["started"], "turn": turn}
        if a.get("missions"):
            missions.begin(a)
        a["ventures"] = [v for v in a.get("ventures", []) if number - v["chapter"] < 2]
        for key, p in a["people"].items():
            mind = p.setdefault("mind", {"goals": [], "memories": []})
            mind.update(remaining=policy(a)["goals"], drives=drives(a, key), visited=False)
        text = f"Chapter {number} · Millbrook's residents are considering new goals."
    agent = next(iter(a["people"]))
    atlas.record(a, turn, agent, "Chronos" if kind == "open_chapter" else "Architect", text, "home")
    atlas.tick(a, turn, agent)
    return {"action": action, "text": text, "sources": [], "architect": True}


def guide(a, agent):
    return next((b for b in commons.contents(a, commons.LIBRARY) if b["author"] == agent), None)


def peers(a, agent):
    if not policy(a)["collaboration"]:
        return []
    return [key for key, p in a["people"].items() if key != agent and p.get("mind")]


def capabilities(a, agent):
    p, config = a["people"][agent], policy(a)
    available = ["study", "rest"]
    if config["proposals"] and a.get("motion", {}).get("status") != "pending":
        available.append("petition")
    if peers(a, agent):
        available.append("gather")
        if guide(a, agent):
            available.append("teach")
        if any(p["inventory"].values()):
            available.append("supply")
        if config["business"]:
            if p["gold"] >= a.get("wage", 4):
                available.append("hire")
            if p["gold"] >= 8:
                available.append("lend")
            if config["invention"]:
                available.append("admission")
    if a.get("town", {}).get("settings", {}).get("sandbox") and "depots" not in a["town"]:
        # A new title alone isn't a new plan. Rotate one recently used capability.
        goals = p["mind"]["goals"]
        if goals:
            used = [s for s in goals[-1]["steps"] if s in available]
            if used and len(available) > 2:
                available.remove(used[goals[-1]["id"] % len(used)])
            if "admission" in available and not {"gather", "teach"}.intersection(available):
                available.remove("admission")
    return available


def outcome(plan):
    """The concrete commitment, not its title, step order or incidental preparation."""
    steps = plan["steps"]
    primary = next(k for k in ("lend", "hire", "admission", "supply", "petition", "teach", "gather",
                               "study", "rest") if k in steps)
    return primary, plan.get("partner") if primary in PAIRED else None


def recent_outcomes(a, agent):
    if "depots" not in a.get("town", {}) or not a["town"]["settings"]["sandbox"]:
        return []
    # Keep at least one viable option even when only study and rest remain.
    partners = peers(a, agent)
    possible = sum(len(partners) if k in PAIRED else 1 for k in capabilities(a, agent))
    count = min(6, possible - 1)
    return [outcome(g) for g in a["people"][agent]["mind"]["goals"][-count:]]


def brief(a, agent):
    p = a["people"][agent]
    mind, book = p["mind"], guide(a, agent)
    partners = [{"id": k, "trust": p["bonds"].get(k, {}).get("trust", 50),
                 "gold": a["people"][k]["gold"]} for k in peers(a, agent)]
    topic = f"{commons.topic(a, book)}, {len(book['readers'])} readers" if book else "none yet"
    return (f" Chapter {a['life']['number']}, {a['season']}, {a['weather']}. Drives (0–100): {mind['drives']}. "
            f"My guide: {topic}. Memories: {mind['memories'][-4:]}. Possible partners: {partners}. "
            f"Base wage: {a.get('wage', 4)} gold. Avoid repeating recent goals.")


def default_plan(a, agent):
    p = a["people"][agent]
    options = capabilities(a, agent)
    mind = p["mind"]
    preferred = {"curiosity": "study", "wealth": "admission", "belonging": "gather",
                 "creativity": "hire", "recognition": "teach", "comfort": "rest",
                 "purpose": "supply", "independence": "petition"}
    ranked = sorted(DRIVES, key=lambda k: -mind["drives"][k])
    steps = [preferred[k] for k in ranked if preferred[k] in options][:2]
    if "admission" in steps and "gather" not in steps and "teach" not in steps:
        steps.insert(0, "gather" if "gather" in options else "teach")
    partners = peers(a, agent)
    partner = min(partners, key=lambda k: (a["people"][k]["gold"], k)) if partners else agent
    recent = recent_outcomes(a, agent)
    if recent:
        # A rejected model draft must still have a valid, non-repeating rules option.
        alternatives = [steps] + [[k] for k in options if k != "admission"] + [["gather", "admission"]]
        steps, partner = next((candidate, other) for candidate in alternatives
                              if all(k in options for k in candidate)
                              for other in [partner, *partners]
                              if outcome({"steps": candidate, "partner": other}) not in recent)
    return {"title": " & ".join(s.title() for s in steps), "purpose": CAPABILITIES[steps[0]].capitalize() + ".",
            "steps": steps, "partner": partner}


def validate_plan(plan, options, partners, recent=()):
    if not isinstance(plan, dict) or set(plan) != {"title", "purpose", "steps", "partner"}:
        raise Refused("Invalid goal fields")
    inventions.validate_text(plan["title"], 60)
    inventions.validate_text(plan["purpose"], 160)
    steps = plan["steps"]
    if (not isinstance(steps, list) or not 1 <= len(steps) <= 4 or any(s not in options for s in steps)
            or len(set(steps)) != len(steps) or plan["partner"] not in partners
            or ("admission" in steps and not {"teach", "gather"}.intersection(steps))):
        raise Refused("Choose distinct available capabilities and a valid partner")
    if outcome(plan) in recent:
        raise Refused("Choose a different outcome or partner")
    return plan


def invitations(a, agent):
    for key, person in a["people"].items():
        goal = current(person)
        if not goal:
            continue
        if ((goal["status"] == "invited" and goal["partner"] == agent)
                or (goal["status"] == "countered" and key == agent)):
            step = {"owner": key, "id": goal["id"]}
            choices = [{"type": "accept_plan", **step}, {"type": "decline_plan", **step}]
            if goal["status"] == "invited" and "hire" in goal["steps"]:
                choices.append({"type": "counter_plan", **step})
            return choices
    return []


def visits(a, agent):
    person = a["people"][agent]
    if person["mind"]["visited"] or not policy(a)["collaboration"]:
        return []
    venues = sorted(a["ventures"], key=lambda v: (v["visits"], -v["chapter"]))
    choices = [{"type": "visit_venture", "id": v["id"]} for v in venues
               if agent not in v["owners"] and person["gold"] >= v["fee"]
               and (not v["fee"] or policy(a)["business"])]
    return choices[:8] + [{"type": "stay_home"}] if choices else []


def choices(a, agent, energy):
    p = a["people"][agent]
    mind = p.get("mind")
    if (not mind or not policy(a)["enabled"] or not energy or p["offer"] or p["petition"]
            or len(p["completed"]) != len(a["regions"])):
        return []
    if p["region"] != "home":
        target = inventions.next_hop(a, p["region"], "home")
        if not target:
            return []
        cost = expeditions.travel_cost(a, p["region"], target)
        return ([{"type": "return_to_town", "target": target, "energy": cost}]
                if cost <= energy else [{"type": "rest_for_town"}])
    debt = next((d for d in mind.get("loans", []) if d["due"] <= a["life"]["number"]), None)
    if debt:
        return [{"type": "repay_loan", "id": debt["id"]}]
    offers = invitations(a, agent)
    if offers:
        return offers
    goal = current(p)
    if goal:
        if goal["status"] != "working":
            return []
        step = goal["steps"][goal["progress"]]
        partner = a["people"].get(goal.get("partner"))
        if partner and partner["region"] != "home":
            return []
        required = {"hire": goal["wage"], "lend": 8}.get(step, 0)
        if (p["gold"] < required or (step == "supply" and not p["inventory"].get(goal["material"]))
                or (step == "lend" and any(d["lender"] == agent for d in partner["mind"].get("loans", [])))
                or (step == "petition" and a.get("motion", {}).get("status") == "pending")):
            return [{"type": "abandon_plan", "id": goal["id"]}]
        return [{"type": "fulfil_plan", "id": goal["id"], "step": step}]
    if mind["remaining"]:
        return [{"type": "reflect", "chapter": a["life"]["number"]}]
    return computer.choices(a, agent) or visits(a, agent)


def venue(a, action):
    return next(v for v in a["ventures"] if v["id"] == action["id"])


def describe(a, action):
    kind = action["type"]
    if kind in ("accept_plan", "decline_plan", "counter_plan"):
        goal = current(a["people"][action["owner"]])
        return (f"{kind.split('_')[0]} {action['owner']}'s {goal['title']} with {goal['partner']}: "
                f"{goal['purpose']} · {', '.join(goal['steps'])}, wage {goal['wage']} gold for hire, "
                "loan 8 due next chapter; counter asks 2 more gold")
    if kind == "reflect":
        return "Invent a personal goal from real needs and make a plan"
    if kind == "visit_venture":
        v = venue(a, action)
        return f"Visit {v['title']} ({', '.join(v['services'])}) · {v['fee']} gold"
    if kind == "fulfil_plan":
        return CAPABILITIES[action["step"]]
    return kind.replace("_", " ")


def remember(p, turn, text):
    memories = p["mind"]["memories"]
    memories.append({"turn": turn, "text": text})
    del memories[:-10]


def finish(a, owner, goal, turn, reason):
    p = a["people"][owner]
    status = "completed" if goal["progress"] == len(goal["steps"]) else "abandoned"
    goal.update(status=status, ended=turn, outcome=reason)
    text = f"{goal['title']} · {status}. {reason}"
    remember(p, turn, text)
    social.feel(p, turn, "Proud" if status == "completed" else "Disappointed", reason, 86)
    if "partner" in goal:
        peer = a["people"][goal["partner"]]
        remember(peer, turn, text)
        if status == "completed":
            social.remember(p, goal["partner"], turn, "Kept our agreement", 5, 3)
            social.remember(peer, owner, turn, "Completed a joint plan", 5, 3)
    if status == "completed" and policy(a)["invention"]:
        services = [s for s in goal["steps"] if s in ("teach", "gather")]
        if services:
            paid = "admission" in goal["steps"]
            a["ventures"].append({"id": goal["id"], "chapter": a["life"]["number"], "title": goal["title"],
                                  "owners": [owner, goal["partner"]], "services": services,
                                  "fee": 2 if paid else 0, "visits": 0, "income": 0})
    return text


def lesson(a, teacher, student, turn):
    book = guide(a, teacher)
    p = a["people"][student]
    if teacher != student and not any(r["agent"] == student for r in book["readers"]):
        book["readers"].append({"agent": student, "turn": turn})
    if teacher != student and book["turn"] not in p.get("studies", []):
        p.setdefault("studies", []).append(book["turn"])
    p["reports"][book["region"]] = {"turn": turn, "material": book["material"], "book": book["turn"]}
    social.feel(p, turn, "Curious", "Studied at a community workshop", 84)
    return commons.topic(a, book)


def pay(a, ledger, sender, recipient, amount, kind):
    if a["people"][sender]["gold"] < amount or sender == recipient:
        raise Refused("Agreement cannot be funded")
    a["people"][sender]["gold"] -= amount
    a["people"][recipient]["gold"] += amount
    ledger.append({"sender": sender, "recipient": recipient, "amount": amount, "asset": "gold", "kind": kind})


def execute(a, agent, goal, turn, ledger):
    p, step = a["people"][agent], goal["steps"][goal["progress"]]
    other = goal.get("partner")
    peer = a["people"].get(other)
    if step == "gather":
        result = social.gathering(a, {"agent": agent, "other": other, "occasion": "celebrate"}, turn)
    elif step == "teach":
        result = f"Taught {other} about {lesson(a, agent, other, turn)}."
    elif step == "study":
        books = commons.contents(a, commons.LIBRARY)
        if books:
            book = min(books, key=lambda b: (b["author"] == agent, b["turn"] in p.get("studies", []),
                                             len(b["readers"]), b["turn"]))
            result = f"Researched {lesson(a, book['author'], agent, turn)}."
        else:
            result = f"Reviewed maps of {len(p['completed'])} surveyed regions."
        remember(p, turn, result)
    elif step == "lend":
        pay(a, ledger, agent, other, 8, "loan")
        peer["mind"].setdefault("loans", []).append({"id": goal["id"], "lender": agent,
                                                      "due": a["life"]["number"] + 1})
        result = f"Lent 8 gold to {other}, due next chapter."
    elif step == "hire":
        pay(a, ledger, agent, other, goal["wage"], "wage")
        result = f"Paid {other} {goal['wage']} gold to co-host."
    elif step == "supply":
        key = goal["material"]
        expeditions.give(peer, key, expeditions.take(p, key))
        ledger.append({"sender": agent, "recipient": other, "asset": key, "amount": 1, "kind": "supply"})
        result = f"Delivered one {a['materials'][key]['name']} to {other}."
    elif step == "petition":
        wage = a.get("wage", 4)
        change = -1 if wage == 8 or (wage > 2 and p["gold"] > 1200) else 1
        a["motion"] = {"id": turn, "agent": agent, "title": goal["title"], "wage": wage + change,
                       "status": "pending"}
        result = f"Asked the owner to set the base wage to {wage + change} gold."
    elif step == "admission":
        result = f"Agreed to split 2 gold admission equally with {other} on opening."
    else:
        social.feel(p, turn, "Rested", "Took time for myself", 84)
        result = "Recovered energy and reflected."
    drive = {"gather": "belonging", "teach": "recognition", "study": "curiosity", "rest": "comfort",
             "supply": "purpose", "hire": "creativity", "lend": "purpose", "admission": "wealth",
             "petition": "independence"}[step]
    p["mind"]["drives"][drive] = max(0, p["mind"]["drives"][drive] - 35)
    goal["progress"] += 1
    goal["results"].append(result)
    if goal["progress"] == len(goal["steps"]):
        return finish(a, agent, goal, turn, result)
    return f"{goal['title']} · {result}"


def resolve(roster, a, state, agent, action, turn):
    p, kind = a["people"][agent], action["type"]
    candidate = dict(action)
    draft = candidate.pop("draft", None) if kind == "reflect" else None
    if not any(json.dumps(candidate, sort_keys=True) == json.dumps(o, sort_keys=True)
               for o in choices(a, agent, state["energy"])):
        raise Refused("This goal or agreement is not available")
    mind, ledger = p["mind"], []
    state["energy"] -= action.get("energy", 1)
    if kind == "return_to_town":
        p["region"] = action["target"]
        text = f"Travelled via {a['regions'][p['region']]['name']} for a new chapter."
    elif kind == "rest_for_town":
        state["energy"] = expeditions.MAX_ENERGY
        text = "Rested on the way to town."
    elif kind == "reflect":
        plan = default_plan(a, agent) if draft is None else draft
        plan = validate_plan(plan, capabilities(a, agent), peers(a, agent) or [agent], recent_outcomes(a, agent))
        goal = {**plan, "id": turn, "chapter": a["life"]["number"], "progress": 0, "results": [],
                "wage": a.get("wage", 4), "status": "working"}
        if a.get("town", {}).get("settings", {}).get("sandbox"):
            goal["until"] = a["town"]["watch"] + 4
        if PAIRED.intersection(plan["steps"]):
            goal["status"] = "invited"
        else:
            del goal["partner"]
        if "supply" in goal["steps"]:
            goal["material"] = max(sorted(p["inventory"]), key=p["inventory"].get)
        mind["goals"].append(goal)
        del mind["goals"][:-6]
        mind["remaining"] -= 1
        text = f"Set a goal: {goal['title']}. {goal['purpose']}"
    elif kind in ("accept_plan", "decline_plan", "counter_plan"):
        owner = action["owner"]
        goal = current(a["people"][owner])
        if kind == "counter_plan":
            goal.update(wage=goal["wage"] + 2, status="countered")
            text = f"Asked for {goal['wage']} gold to co-host {goal['title']}."
        elif kind == "decline_plan":
            text = finish(a, owner, goal, turn, f"{roster[agent]['name']} declined the terms.")
        else:
            goal["status"] = "working"
            text = f"Accepted the terms of {goal['title']}."
    elif kind == "fulfil_plan":
        text = execute(a, agent, current(p), turn, ledger)
        if action["step"] == "rest":
            state["energy"] = expeditions.MAX_ENERGY
    elif kind == "abandon_plan":
        text = finish(a, agent, current(p), turn, "Conditions changed; the next step is no longer possible.")
    elif kind == "repay_loan":
        debt = next(d for d in mind["loans"] if d["id"] == action["id"])
        lender = debt["lender"]
        if p["gold"] >= 8:
            pay(a, ledger, agent, lender, 8, "repayment")
            mind["loans"].remove(debt)
            social.remember(a["people"][lender], agent, turn, "Repaid a loan", 6, 2)
            text = f"Repaid 8 gold to {lender}."
        else:
            debt["due"] += 1
            social.remember(a["people"][lender], agent, turn, "Missed a repayment", -8, -3)
            text = f"Could not repay {lender}. Rolled the loan forward one chapter."
        remember(p, turn, text)
    elif kind == "visit_venture":
        v = venue(a, action)
        for owner in v["owners"]:
            if v["fee"]:
                pay(a, ledger, agent, owner, v["fee"] // 2, "admission")
            social.remember(p, owner, turn, "Visited their venue", 2, 4)
            social.remember(a["people"][owner], agent, turn, "Supported my venture", 1, 3)
        if "teach" in v["services"]:
            lesson(a, v["owners"][0], agent, turn)
        if "gather" in v["services"]:
            social.feel(p, turn, "Joyful", "Joined a community gathering", 96)
        v.update(visits=v["visits"] + 1, income=v["income"] + v["fee"])
        mind["visited"] = True
        text = f"Visited {v['title']} for {v['fee']} gold."
        remember(p, turn, text)
    else:
        mind["visited"] = True
        text = "Decided to stay home this chapter."
    atlas.record(a, turn, agent, roster[agent]["name"], text)
    atlas.tick(a, turn, agent)
    return {"action": action, "text": text, "sources": [], "region": p["region"], "payments": ledger}

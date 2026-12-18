"""Translate Paper evidence into the same private minds, field missions and council as Atlas."""

from simulator import atlas, autonomy, expeditions, missions, social, village, whispers

from . import Choice, Observation, Outcome


ACTORS = ("juniper", "mei", "okafor", "tasha", "norm")
TASKS = {
    "explore": ("curiosity", "Scout a reachable route"),
    "survey": ("recognition", "Survey the river and record supplies"),
    "rest": ("comfort", "Take a break at camp"),
    "gather": ("wealth", "Accept the council terms and gather one log"),
    "stock": ("purpose", "Stock the shared chest"),
    "build": ("creativity", "Place a supported crossing block"),
    "light": ("creativity", "Install a light at an approach"),
    "deliver": ("belonging", "Deliver supplies to the other bank"),
    "petition": ("independence", "Seek terms for timber at the store"),
}
EARTHWORK = {
    "explore": "Scout the next cut and collect one dirt block",
    "stock": "Deposit my collected dirt in the west store",
    "deliver": "Carry one block of dirt from the west store to the east depot",
    "build": "Take one dirt block from the depot and shape the earthwork",
}
INTERESTS = {
    "trail": {"explore", "survey", "build"}, "stock": {"survey", "gather", "stock"},
    "market": {"petition", "stock", "deliver"}, "shelter": {"build", "light", "rest"},
    "festival": {"light", "deliver", "explore"},
}


def initial(roster):
    # These are renewable council permits, never a second simulation of the
    # blocks, inventory or terrain. Only Paper can say a log actually exists.
    regions = {
        key: {"name": name, "biome": "river", "discovered": None, "seed": atlas.number(731, key),
              "deposits": {"pine": {"capacity": 5, "stock": 5}} if key == "camp" else {}}
        for key, name in (("home", "Store"), ("camp", "Camp"), ("river", "Crossing"), ("grove", "Grove"))
    }
    a = {"turn": 0, "seed": 731, "season": "Spring", "weather": "Clear", "people": {},
         "missions": True, "regions": regions, "routes": [], "log": [], "treasury": 0,
         "landmarks": {}, "materials": {"pine": atlas.material("Timber permit", "Common", 12,
                                                            "Renewable", "#b27848")}}
    a["materials"]["pine"]["recipe"] = "One permit lets you gather one marked log for the shared store."
    for actor, profile in roster.items():
        atlas.join(a, actor, profile)
        p = a["people"][actor]
        p.update(region="camp", known={k: {} for k in regions},
                 mind={"goals": [], "memories": [], "drives": autonomy.drives(a, actor)})
        missions.enroll(a, actor, profile)
    return {"atlas": a, "states": {k: village.initial_state(v) for k, v in roster.items()}}


def observation(shared, context, request):
    actor = request["actor"]
    a = shared["atlas"]
    p = a["people"][actor]
    profile = context["profile"]
    # Profile edits and memories come from this turn's read-only live projection.
    p["ambition"] = profile["ambition"]
    missions.enroll(a, actor, profile)
    offer = p["offer"]
    drives = p["mind"]["drives"]
    interests = set().union(*(INTERESTS[i] for i in p["mission"]["interests"]))
    recent = tuple(Outcome(r["choice"], r["result"]) for r in p.get("recent", ()))
    energy = shared["states"][actor]["energy"]
    permits = a["regions"]["camp"]["deposits"]["pine"]["stock"]
    reserved = sum(t["reply"]["choice"] == "gather" for t in shared["pending"].values())
    project = request.get("project")

    def score(key):
        drive = TASKS[key][0]
        value = drives[drive] + context["drives"].get(drive, 0) + 40 * (key in interests)
        if project and key == work:
            value += 320  # Prefer useful work in rule mode; still reconsider a failed route.
        if key == "rest":
            value += 300 if not energy else -80
        if recent and recent[-1].key == key:
            value -= 60 if recent[-1].result == "success" else 500
        return value

    options = list(request["choices"])
    if "place" not in profile["modify_world"]:
        options = [key for key in options if key not in ("build", "light")]
    if "gather" in options and not (permits > reserved and offer and offer["quantity"]
                                    and offer["cost"] <= p["gold"] and energy):
        options.remove("gather")
    if "petition" in options and (offer or permits <= reserved):
        options.remove("petition")
    if not options:
        raise ValueError("Need a fresh observation")
    earth = project and project["material"] == "dirt"
    priority = ("stock", "build", "deliver", "explore") if earth else ("build", "deliver", "stock", "gather", "petition")
    work = next((key for key in priority if key in options), None)
    labels = {k: TASKS[k][1] for k in options}
    if project:
        name = project["name"].replace("-", " ")
        if earth:
            labels.update(EARTHWORK)
        else:
            block = "hay bale" if project["material"] == "wheat" else "oak plank"
            labels["build"] = f"Place a {block} for the {name}"
    choices = tuple(Choice(k, labels[k]) for k in sorted(options, key=score, reverse=True))
    task = (f"{p['ambition']}. Shared planks: {request['stock']}. {a['season']}. "
            f"Personal drives: {drives}. Millbrook goal: {context['goal'] or profile['goal']}. "
            f"Millbrook memories: {context['memories'] or context['recent']}. "
            f"Trust in Millbrook: {context['trust']}. "
            f"Local memories: {[m['text'] for m in p['mind']['memories'][-3:]]}. "
            f"Local partners: {[(k, b['trust']) for k, b in p['bonds'].items()]}. "
            + missions.context(a, actor) + social.context(p, [{"type": "intent"}]))
    if project:
        task = (f"Shared priority: finish the {name}. {project['remaining']} of {project['total']} blocks "
                f"left; each needs {project['perBlock']} {project['material'].replace('_', ' ')}, "
                f"{project['available']} ready. Favor construction or getting its supplies when possible. " + task)
    if offer and "gather" in options:
        task += f" A permit costs {offer['cost']} of your {p['gold']} gold. Other choices decline."
    note = whispers.pending(shared, actor)
    inspiration = whispers.context(note) if note and len(choices) > 1 else None
    return Observation(request["world"], request["version"], actor, profile["name"], profile["role"],
                       profile["goal"], f"Minecraft ({request['x']}, {request['z']})", energy,
                       task, choices, recent, inspiration=inspiration)


def council_menu(shared, roster, actor):
    p = shared["atlas"]["people"][actor]
    p.update(region="camp", petition="pine", god="Aurum" if p["ambition"] == "prosper" else "Gaia")
    return village.menu({}, roster, shared, actor, shared["states"][actor], include_commons=False)[0]


def council_observation(shared, roster, event):
    actor = event["actor"]
    menu = council_menu(shared, roster, actor)
    a = shared["atlas"]
    god = a["people"][actor]["god"]
    return Observation(event["world"], event["version"], actor, god, "Council", atlas.GODS[god],
                       "Camp", 0, f"Answer {roster[actor]['name']}'s timber petition.",
                       tuple(Choice(m["god"], expeditions.describe(a, m)) for m in menu), council=god)


def _resolve(shared, roster, actor, move):
    # No private note may be delivered to a council member or a forced action.
    a = shared["atlas"]
    return village.resolve({}, roster, {"atlas": a}, shared["states"], actor, move, a["turn"] + 1)


def goal(person, key):
    # Atlas's bare "gather" is a social gathering, not timber harvesting.
    return {"title": TASKS[key][1], "purpose": person["mission"]["aim"],
            "steps": ["minecraft:" + key], "progress": 0, "status": "working"}


def record(shared, roster, event, decree=None):
    """Commit only checked events. A failed route is a memory, never a success."""
    actor, key, result = event["actor"], event["choice"], event["result"]
    if result == "stale":
        return
    a = shared["atlas"]
    p, state = a["people"][actor], shared["states"][actor]
    p["ambition"] = roster[actor]["ambition"]
    missions.enroll(a, actor, roster[actor])
    text = f"{key} {result} at ({event['x']}, {event['z']})"
    project = shared["pending"].get(actor, {}).get("request", {}).get("project")
    earth = project and project["material"] == "dirt"
    if project and not earth and key in ("build", "deliver", "stock", "gather"):
        text += f" for the {project['name'].replace('-', ' ')}"
    text += f"; {event['stock']} shared planks"
    # Keep the established public journal prefix and its *plank* count.
    # Configured project names are private, never part of the public allowlist.
    if earth and key in EARTHWORK:
        text += f". {project['name'].replace('-', ' ')}: {EARTHWORK[key]}"
    p.setdefault("recent", []).append(event)
    del p["recent"][:-3]
    if result == "success":
        if p["offer"] and state["energy"]:
            p["region"] = "camp"
            options = expeditions.responses(a, p)
            if key == "gather":
                permit = next(m for m in options if m["type"] == "harvest_resource" and m["quantity"] == 1)
                _resolve(shared, roster, actor, permit)
                expeditions.take(p, "pine")  # spent at the tree, not a virtual second log
            else:
                _resolve(shared, roster, actor, options[-1])  # decline
        if key == "petition":
            menu = council_menu(shared, roster, actor)
            move = next(m for m in menu if m["god"] == decree.key)
            text += ". " + _resolve(shared, roster, actor, move)["text"]
        x = event["x"]
        region = "camp" if x < 0 else "river" if x < 10 else "grove"
        p["region"] = region
        turn = a["turn"] + 1
        if key in ("survey", "explore"):
            # Fortuna records first discoveries of real places, never invents ore in Paper.
            site = a["regions"][region]
            atlas.discover(a, region, actor, turn, evidence=f"First route to {site['name']}: {text}")
            p["known"][region]["seams"] = {"planks": event["stock"]}
            move = {"type": "prospect" if key == "survey" else "explore_region", "energy": 1}
            missions.observe(a, actor, move, turn)
            social.record(a, actor, move, turn)
        if key in ("build", "light", "stock"):
            atlas.record(a, turn, actor, "Vulcan", text)
            social.record(a, actor, {"type": "craft"}, turn)
        if key == "stock" and not earth:
            a["supplier"] = actor
        if (key == "build" and (not project or project["material"] == "oak_planks")
                and (peer := a.get("supplier")) and peer != actor):
            social.remember(p, peer, turn, "Used shared supplies", 4, 2)
            social.remember(a["people"][peer], actor, turn, "Built from our supplies", 4, 2)
        if key == "rest":
            social.record(a, actor, {"type": "rest"}, turn)
        if key != "gather":  # harvest_resource already debits one energy
            state["energy"] = village.MAX_ENERGY if key == "rest" else max(0, state["energy"] - 1)
        mission = p["mission"]
        if any(key in INTERESTS[i] for i in mission["interests"]):
            mission["lesson"] = text
            mission["history"].append({"turn": turn, "result": text})
            del mission["history"][:-4]
    turn = a["turn"] + 1
    plan = shared["pending"].get(actor, {}).get("goal")
    if not plan or plan["steps"] != ["minecraft:" + key]:
        plan = goal(p, key)  # a locally verified rules fallback
    if earth and key in EARTHWORK:
        plan["title"] = EARTHWORK[key]
    elif project and key == "build":
        plan["title"] = f"Build the {project['name'].replace('-', ' ')}"
    plan.update(progress=int(result == "success"), id=turn)
    p["mind"]["goals"].append(plan)
    del p["mind"]["goals"][:-10]
    autonomy.finish(a, actor, plan, turn, text)
    drives = p["mind"]["drives"]
    for drive in drives:
        drives[drive] = max(0, drives[drive] - 25) if drive == TASKS[key][0] else min(100, drives[drive] + 2)
    atlas.record(a, turn, actor, roster[actor]["name"], text)
    atlas.tick(a, turn, actor)

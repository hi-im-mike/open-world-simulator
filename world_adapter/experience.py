"""Private survival decisions and memories. Only Paper simulates the world."""

from simulator import atlas, autonomy, social, whispers

from . import Choice, Observation, Outcome


ACTORS = ("juniper", "mei", "okafor", "tasha", "norm")
TASKS = {
    "explore": ("curiosity", "Scout a new route"),
    "chop": ("purpose", "Chop wood"),
    "mine": ("wealth", "Mine stone"),
    "forage": ("independence", "Forage for food"),
    "eat": ("comfort", "Eat to restore food"),
    "shelter": ("creativity", "Make shelter"),
    "rest": ("comfort", "Rest here"),
}


def initial():
    people = {actor: {**social.initial(), "mind": {"goals": [], "memories": []}, "recent": []}
              for actor in ACTORS}
    return {"turn": 0, "people": people, "log": []}


def observation(shared, context, request):
    actor = request["actor"]
    person = shared["atlas"]["people"][actor]
    profile = context["profile"]
    recent = tuple(Outcome(r["choice"], r["result"]) for r in person["recent"])
    state = request["survival"]
    food, wood, stone = state["food"], state["wood"], state["stone"]
    time = "night" if state["night"] else "day"

    # Rank only actions Paper can actually perform. Survival needs come first,
    # then personal preferences; try a different approach after a blocked route.
    priority = {
        "eat": 6 if food <= 8 else 2 if food < 16 else 0,
        "forage": 5 if food <= 8 else 2 if food < 16 else 1,
        "shelter": 4 if state["night"] else 1,
        "chop": 3 if not wood else 1,
        "mine": 2 if not stone else 1,
        "explore": 1,
        "rest": 1 if state["night"] else 0,
    }

    def score(key):
        last = recent[-1] if recent and recent[-1].key == key else None
        return (not last or last.result != "blocked", priority[key], not last,
                context["drives"].get(TASKS[key][0], 0))

    choices = tuple(Choice(k, TASKS[k][1]) for k in sorted(request["choices"], key=score, reverse=True))
    memories = [m["text"] for m in person["mind"]["memories"][-3:]]
    task = (f"Survive in the Minecraft overworld. It is {time}. Food: {food}/20; wood: {wood}; stone: {stone}. "
            f"Stay fed, prepare for night and explore when safe. Memories here: {memories}.")
    location = f"Minecraft ({request['x']}, {state['y']}, {request['z']})"
    note = whispers.pending(shared, actor)
    inspiration = whispers.context(note) if note and len(choices) > 1 else None
    return Observation(request["world"], request["version"], actor, profile["name"], profile["role"],
                       profile["goal"], location, food, task, choices, recent, inspiration=inspiration)


def record(shared, name, event):
    """Record what Paper verified, including a local choice after a lost reply."""
    actor, key, result = event["actor"], event["choice"], event["result"]
    if result == "stale":
        return
    a = shared["atlas"]
    person = a["people"][actor]
    person["recent"].append(event)
    del person["recent"][:-3]
    text = f"{key} {result} at ({event['x']}, {event['z']}); wood: {event['stock']}"
    if result == "success":
        person["lesson"] = text
    a["turn"] += 1
    turn = a["turn"]
    plan = {"id": turn, "title": TASKS[key][1], "steps": ["minecraft:" + key],
            "progress": int(result == "success")}
    goals = person["mind"]["goals"]
    goals.append(plan)
    del goals[:-10]
    autonomy.finish(a, actor, plan, turn, text)
    social.fade(a, turn)
    atlas.record(a, turn, actor, name, text, region="overworld")

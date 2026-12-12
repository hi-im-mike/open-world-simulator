"""Load trusted, data-only world packs before opening the simulation."""

import json
from pathlib import Path
import re


DEFAULT_WORLDS = Path(__file__).resolve().parent.parent / "worlds"
IDENTIFIER = re.compile(r"[a-z][a-z0-9-]{0,63}")
ACTIONS = {"travel", "listen", "help", "report", "rest", "publish"}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def unique_fields(pairs):
    fields = {}
    for key, value in pairs:
        require(key not in fields, f"duplicate key: {key}")
        fields[key] = value
    return fields


def fields(obj, keys, text_keys):
    expected = set(keys.split()) | set(text_keys.split())
    require(isinstance(obj, dict) and obj.keys() == expected,
            f"expected exactly: {', '.join(sorted(expected))}")
    for key in text_keys.split():
        value = obj[key]
        require(isinstance(value, str) and value.strip() and len(value) <= 500,
                f"expected non-empty text up to 500 characters for {key}")


AVATARS = ("juniper", "tasha", "okafor", "mei")
COLOR = re.compile(r"#[0-9a-fA-F]{6}")


def distinct(value, allowed, label):
    require(isinstance(value, list) and all(isinstance(v, str) for v in value)
            and len(value) == len(set(value)), f"{label} must be a list of distinct names")
    unknown = [v for v in value if v not in allowed]
    require(not unknown, f"unknown {label}: {', '.join(unknown)} (choose from {', '.join(allowed)})")


def validate_persona(world, pid, persona):
    """A village agent profile. Anything it can do comes from these fields, not code."""
    from . import village

    require(isinstance(pid, str) and IDENTIFIER.fullmatch(pid), f"invalid persona id: {pid!r}")
    label = f"persona {pid}"
    require(isinstance(persona, dict), f"{label} must be an object")
    required = {"name", "role", "goal", "start", "skills", "actions", "modify_world"}
    optional = {"requests", "avatar", "color"}
    if "atlasSeed" in world:
        required.add("ambition")
    missing, extra = required - persona.keys(), persona.keys() - required - optional
    require(not missing, f"{label} is missing {', '.join(sorted(missing))}")
    require(not extra, f"{label} has unknown fields: {', '.join(sorted(extra))}")
    for key, limit in (("name", 60), ("role", 120), ("goal", 500)):
        value = persona[key]
        require(isinstance(value, str) and value.strip() and len(value) <= limit,
                f"{label} {key} must be 1-{limit} characters")
    require(persona["start"] in world["places"], f"{label} starts at unknown place {persona['start']!r}")
    distinct(persona["skills"], village.STEPS, f"{label} skills")
    distinct(persona["actions"], village.BASE_ACTIONS, f"{label} actions")
    distinct(persona["modify_world"], village.MODIFY_OPS, f"{label} modify_world operations")
    if "atlasSeed" in world:
        from .atlas import AMBITIONS
        require(persona["ambition"] in AMBITIONS, f"{label} ambition must be one of {', '.join(AMBITIONS)}")
        require(set(persona["actions"]) == {"travel", "rest"} and not persona["skills"],
                f"{label} expeditions require travel, rest and no village task skills")
        require(set(persona["modify_world"]) <= {"place", "create"}, f"{label} unknown expedition edit")
        if persona["ambition"] in ("settle", "invent"):
            require("place" in persona["modify_world"], f"{label} needs place")
        if persona["ambition"] == "invent":
            require("create" in persona["modify_world"], f"{label} needs create")
    for skill in persona["skills"]:
        actions, ops = village.requirements(skill)
        lacking = sorted(actions - set(persona["actions"])) + sorted(ops - set(persona["modify_world"]))
        require(not lacking, f"{label} skill {skill!r} also needs {', '.join(lacking)}")
    entries = persona.get("requests", [])
    require(isinstance(entries, list), f"{label} requests must be a list")
    if entries:
        require("request" in persona["actions"], f"{label} has requests but not the request action")
    for entry in entries:
        entry = {"need": entry} if isinstance(entry, str) else entry
        require(isinstance(entry, dict) and set(entry) in ({"need"}, {"need", "after"}),
                f"{label} requests are need ids or {{\"need\", \"after\"}}")
        for key in entry.values():
            require(key in world["needs"], f"{label} requests unknown need {key!r}")
    if "avatar" in persona:
        require(persona["avatar"] in AVATARS, f"{label} avatar must be one of {', '.join(AVATARS)} or omitted")
    if "color" in persona:
        require(isinstance(persona["color"], str) and COLOR.fullmatch(persona["color"]),
                f"{label} color must look like #a33930")


def validate_village(world):
    from . import designs, village

    keys = "format version minutesPerTurn places post agents needs"
    if "atlasSeed" in world:
        keys += " atlasSeed"
        require(type(world["atlasSeed"]) is int and 0 <= world["atlasSeed"] < 2**32, "invalid atlas seed")
        require(world.get("needs") == {}, "atlas expeditions use ambitions instead of local needs")
    fields(world, keys, "id name recipient")
    require(IDENTIFIER.fullmatch(world["id"]), "invalid world id")
    require(type(world["version"]) is int and world["version"] >= 1, "invalid version")
    minutes = world["minutesPerTurn"]
    require(type(minutes) is int and 1 <= minutes <= 1440, "invalid minutesPerTurn")
    for key in ("places", "agents", "needs"):
        items = world[key]
        if key == "needs" and "atlasSeed" in world:
            continue
        require(isinstance(items, dict) and 1 <= len(items) <= 64, f"expected 1–64 {key}")
        require(all(IDENTIFIER.fullmatch(k) for k in items), f"invalid id in {key}")

    def number_pair(value, low, high, label):
        require(isinstance(value, list) and len(value) == 2 and
                all(type(v) in (int, float) and low <= v <= high for v in value), label)

    for key, place in world["places"].items():
        require(isinstance(place, dict) and {"name", "at", "size"} <= place.keys() <= {"name", "at", "size", "crafting"},
                f"place {key} needs name, at and size (crafting optional)")
        require(isinstance(place["name"], str) and place["name"].strip(), f"place {key} needs a name")
        number_pair(place["at"], -50, 50, f"place {key} at must be [x, z] within ±50 m")
        number_pair(place["size"], 1, 20, f"place {key} size must be [width, depth] of 1–20 m")
        require(type(place.get("crafting", False)) is bool, f"place {key} crafting must be true or false")
    require(world["post"] in world["places"], f"unknown place: {world['post']}")
    for key, need in world["needs"].items():
        fields(need, "place function steps", "title brief outcome")
        require(need["place"] in world["places"], f"need {key} has unknown place {need['place']!r}")
        require(need["function"] in designs.FUNCTIONS,
                f"need {key} function must be one of {', '.join(designs.FUNCTIONS)}")
        steps = need["steps"]
        require(isinstance(steps, list) and 1 <= len(steps) <= 8 and steps[0] == "build"
                and steps.count("build") == 1, f"need {key} steps start with one build, 1–8 steps")
        verbs = designs.FUNCTIONS[need["function"]]["verbs"]
        for step in steps[1:]:
            require(step in ("report", "arrange", "remove") or step in verbs,
                    f"need {key} step {step!r} isn't something a {need['function']} supports")
    require(any(p.get("crafting") for p in world["places"].values()), "at least one place must allow crafting")
    for pid, persona in world["agents"].items():
        validate_persona(world, pid, persona)


def load_persona(path, worlds):
    """A persona file: {"world": ..., "id": ..., plus profile fields}."""
    persona = json.loads(Path(path).read_text(encoding="utf-8"), object_pairs_hook=unique_fields)
    require(isinstance(persona, dict), f"{path}: expected an object")
    world, pid = persona.pop("world", None), persona.pop("id", None)
    require(world in worlds and worlds[world].get("format") == "village",
            f"{path}: world must name a village world ({', '.join(k for k, w in worlds.items() if w.get('format') == 'village')})")
    try:
        validate_persona(worlds[world], pid, persona)
    except ValueError as exc:
        raise ValueError(f"{path}: {exc}") from exc
    return world, pid, persona


def validate(world):
    if isinstance(world, dict) and world.get("format") == "village":
        validate_village(world)
        return
    fields(world, "version minutesPerTurn places post agents people", "id name recipient")
    require(IDENTIFIER.fullmatch(world["id"]), "invalid world id")
    require(type(world["version"]) is int and world["version"] >= 1, "invalid version")
    minutes = world["minutesPerTurn"]
    require(type(minutes) is int and 1 <= minutes <= 1440, "invalid minutesPerTurn")
    for key in ("places", "agents", "people"):
        items = world[key]
        require(isinstance(items, dict) and 1 <= len(items) <= 64, f"expected 1–64 {key}")
        require(all(IDENTIFIER.fullmatch(k) for k in items), f"invalid id in {key}")

    places = world["places"]
    for name in places.values():
        require(isinstance(name, str) and name.strip(), "invalid place name")

    def check_place(place):
        require(isinstance(place, str) and place in places, f"unknown place: {place}")

    check_place(world["post"])
    for agent in world["agents"].values():
        fields(agent, "actions start", "name mission")
        check_place(agent["start"])
        actions = agent["actions"]
        require(isinstance(actions, list) and actions
                and all(isinstance(a, str) and a in ACTIONS for a in actions)
                and len(actions) == len(set(actions)), "expected distinct known actions")
    for person in world["people"].values():
        fields(person, "meetAt helpAt", "name lesson request outcome")
        check_place(person["meetAt"])
        check_place(person["helpAt"])


def load_worlds(directory=DEFAULT_WORLDS):
    worlds = {}
    for path in sorted(directory.glob("*.json")):
        try:
            world = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=unique_fields)
            validate(world)
            require(world["id"] not in worlds, "duplicate world id")
        except ValueError as exc:
            raise ValueError(f"{path}: {exc}") from exc
        worlds[world["id"]] = world
    require(worlds, f"no JSON worlds in {directory}")
    return worlds

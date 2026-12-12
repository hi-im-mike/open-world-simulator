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


def validate(world):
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

"""Live Atlas overview, plus the small set of owner-editable explorer fields."""

import json

from . import atlas, autonomy, inventions
from .definitions import IDENTIFIER, validate_persona
from .engine import Refused


WINDOW = 500
ROSTER_LIMIT = 12
SKIP = {"join", "rest", "rest_project", "rest_home", "decree", "expire_project", "stay", "keep_savings",
        "rest_for_town", "stay_home"}


def recent(db, world, turn):
    """Read the last 500 *world* turns once per refresh, not once per spectator."""
    rows = db.execute("SELECT agent, turn, receipt FROM events WHERE world=? AND turn>? AND turn<=? "
                      "ORDER BY turn DESC", (world, turn - WINDOW, turn))
    return [(agent, n, json.loads(raw)) for agent, n, raw in rows]


def activities(events):
    by_agent = {}
    for agent, n, event in events:
        kind = event["action"]["type"]
        if event.get("architect") or kind in SKIP:
            continue
        counts = by_agent.setdefault(agent, {})
        if kind not in counts:
            counts[kind] = {"type": kind, "count": 0, "turn": n, "example": event["text"]}
        counts[kind]["count"] += 1
    return {agent: sorted(rows.values(), key=lambda item: (-item["count"], -item["turn"]))[:5]
            for agent, rows in by_agent.items()}


def configuration(a):
    return {"gods": atlas.GODS, "ambitions": atlas.AMBITIONS, "limit": ROSTER_LIMIT,
            "recipes": inventions.RECIPES, "speed": a["speed"], "autonomy": autonomy.policy(a),
            "chapterReady": autonomy.ready(a),
            "projectGap": inventions.PROJECT_GAP, "offerLifetime": max(24, 4 * len(a["people"]))}


def profile(pack, roster, action):
    creating = action["type"] == "add_explorer"
    expected = {"type", "agent", "name", "role", "goal", "ambition"}
    if not creating:
        expected.add("revision")
    if set(action) != expected:
        raise Refused("Expected explorer ID, name, role, goal and ambition")
    key = action["agent"]
    if not isinstance(key, str) or not IDENTIFIER.fullmatch(key) or key == "constructor":
        raise Refused("Choose a lowercase ID starting with a letter, with digits or hyphens only")
    if creating:
        if key in roster:
            raise Refused("That explorer ID is already taken")
        if len(roster) >= ROSTER_LIMIT:
            raise Refused("Atlas is at the live explorer limit")
        base = {"start": pack["post"], "actions": ["travel", "rest"], "skills": [], "modify_world": []}
    else:
        base = roster[key]
    changes = {field: action[field] for field in ("name", "role", "goal", "ambition")}
    if any(not isinstance(v, str) or v != v.strip() or not v.isprintable() for v in changes.values()):
        raise Refused("Use single-line profile fields without leading or trailing spaces")
    if changes["name"].casefold() in {s.casefold() for s in (*atlas.GODS, "Architect")}:
        raise Refused("Choose a name distinct from the Architect and council")
    if any(changes["name"].casefold() == p["name"].casefold() for k, p in roster.items() if k != key):
        raise Refused("An explorer already has this name")
    # Learning a new trade never removes the ability to finish an accepted commission.
    abilities = list(base["modify_world"])
    if changes["ambition"] in ("settle", "invent") and "place" not in abilities:
        abilities.append("place")
    if changes["ambition"] == "invent" and "create" not in abilities:
        abilities.append("create")
    updated = {**base, **changes, "modify_world": abilities}
    try:
        validate_persona(pack, key, updated)
    except ValueError as exc:
        raise Refused(str(exc)) from None
    return updated


def edit(pack, roster, a, agent, action, turn):
    p = a["people"][agent]
    if action.get("agent") != agent or type(action.get("revision")) is not int or (
            p.get("edited", 0) != action["revision"]):
        raise Refused("This profile changed. Reload the explorer before saving.")
    updated = profile(pack, roster, action)
    if updated == roster[agent]:
        raise Refused("No changes to save")
    roster[agent] = updated
    p.update(ambition=updated["ambition"], edited=turn)
    text = f"Updated {updated['name']} · {updated['role']} · {updated['ambition']}."
    atlas.record(a, turn, agent, "Architect", text)
    atlas.tick(a, turn, agent)
    return {"action": action, "text": text, "sources": [], "architect": True}

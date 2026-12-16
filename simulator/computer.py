"""Millbrook's town computer: paid briefs, private proofs and owner-reviewed editions."""

from io import BytesIO
import json
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED

from . import atlas
from .engine import Refused
from .press import publish


PRICE = 20
LIMIT = 2
STEPS = {"commission_site", "skip_site", "compose_site"}


def choices(a, agent):
    p = a["people"][agent]
    mind = p.get("mind")
    if not mind or p["region"] != "home" or p["petition"] or p["offer"]:
        return []
    sites = [s for s in a.get("sites", []) if s["agent"] == agent]
    reserved = sum(app["author"] == agent for app in a.get("town", {}).get("apps", {}).values())
    job = next((s for s in sites if s["status"] == "queued"), None)
    if job:
        return [{"type": "compose_site", "id": job["id"]}]
    if (mind["remaining"] or any(g["status"] not in ("completed", "abandoned") for g in mind["goals"])
            or not a.get("policy", {}).get("computer", True) or p["gold"] < PRICE or len(sites) + reserved >= LIMIT
            or mind.get("computer") == a["life"]["number"]):
        return []
    options = [{"type": "commission_site", "goal": g["id"]} for g in reversed(mind["goals"])
               if g["status"] == "completed" and all(s["goal"] != g["id"] for s in sites)]
    return options + [{"type": "skip_site"}] if options else []


def find(a, key):
    return next((s for s in a.get("sites", []) if s["id"] == key), None)


def subject(a, action):
    return next(g for p in a["people"].values() for g in p.get("mind", {}).get("goals", [])
                if g["id"] == action["goal"])


def describe(a, action):
    if action["type"] == "skip_site":
        return "save my gold and skip publishing this chapter"
    if action["type"] == "compose_site":
        return "Build a private website proof from the resident's brief"
    return f"Spend {PRICE} gold to share a public website about {subject(a, action)['title']} after owner review"


def writer_view(a, action):
    job = find(a, action["id"])
    return {"name": "Town computer", "role": "Site editor", "goal": "Turn a resident's work into a small website.",
            "task": job["brief"], "location": "Millbrook", "energy": 0, "labels": [describe(a, action)]}


def instructions():
    text = ("Write a concise first-person publication in the resident's voice about the supplied work. "
            "Use only supplied facts. No markup, URLs, calls to action or contact information. One line per field. "
            "Maximum characters: " + ", ".join(f"{k} {v}" for k, v in publish.COPY.items()))
    return text, {**{k: {"type": "string"} for k in publish.COPY},
                  "theme": {"type": "string", "enum": list(publish.COLORS)}}


def review(a, action, turn):
    if (set(action) != {"type", "id", "decision"} or type(action["id"]) is not int
            or action["decision"] not in ("publish", "decline", "unpublish")):
        raise Refused("Choose an edition and an editorial decision")
    job = find(a, action["id"])
    expected = "published" if action["decision"] == "unpublish" else "pending"
    if not job or job["status"] != expected:
        raise Refused("This edition is no longer available for review")
    status = {"publish": "published", "decline": "declined", "unpublish": "withdrawn"}[action["decision"]]
    job.update(status=status, reviewed=turn)
    text = f"Edition {job['id']} · {status} by the editor."
    atlas.record(a, turn, job["agent"], "Architect", text, "home")
    atlas.tick(a, turn, job["agent"])
    return {"action": action, "text": text, "sources": [], "architect": True}


def resolve(roster, a, state, agent, action, turn):
    p, kind = a["people"][agent], action["type"]
    candidate = dict(action)
    draft = candidate.pop("draft", None) if kind == "compose_site" else None
    if (not state["energy"] or not a.get("policy", {}).get("enabled", True)
            or not any(json.dumps(candidate, sort_keys=True) == json.dumps(o, sort_keys=True)
                       for o in choices(a, agent))):
        raise Refused("Computer not available for that request")
    author = roster[agent]["name"]
    if kind == "compose_site":
        job = find(a, action["id"])
        brief = job["brief"]
        if draft is None:
            draft = {"theme": "forest", "title": brief["title"], "intro": brief["purpose"],
                     "heading": "What happened in Millbrook", "body": " ".join(brief["results"])[:700],
                     "signoff": "Until the next chapter."}
            # World names can contain characters outside our publication alphabet.
            for key in publish.COPY:
                draft[key] = draft[key].replace("://", " · ").replace("<", "‹").replace(">", "›")
        try:
            publish.validate(draft)
        except ValueError:
            raise Refused("Invalid website draft") from None
        job.update(page=draft, status="pending")
        text = f"Edition {job['id']} is ready for private review."
        author = "Town computer"
    else:
        p["mind"]["computer"] = a["life"]["number"]
        if kind == "skip_site":
            text = "Decided against a website this chapter."
        else:
            goal = subject(a, action)
            brief = {key: goal[key] for key in ("title", "purpose", "results")}
            brief["author"] = author
            a.setdefault("sites", []).append({"id": turn, "agent": agent, "author": author, "goal": goal["id"],
                                               "brief": brief, "status": "queued"})
            p["gold"] -= PRICE
            a["treasury"] += PRICE
            text = f"Paid {PRICE} gold to the treasury for a town computer commission."
    state["energy"] -= 1
    atlas.record(a, turn, agent, author, text, "home")
    atlas.tick(a, turn, agent)
    return {"action": action, "text": text, "sources": [], "region": "home"}


def catalog(a):
    return [{k: s[k] for k in ("id", "author", "page")} for s in reversed(a.get("sites", []))
            if s["status"] == "published"]


def starter():
    data = BytesIO()
    with ZipFile(data, "w", compression=ZIP_DEFLATED) as archive:
        for file in ("README.md", "publish.py", "test_publish.py", ".github/workflows/pages.yml"):
            archive.write(Path(publish.__file__).parent / file, file)
    return data.getvalue()

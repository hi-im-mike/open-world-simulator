"""Owner-only advice. Only the chosen game action can cross into public history."""

from . import atlas
from .engine import Refused


def pending(shared, agent):
    note = shared.get("whispers", {}).get(agent)
    return note if note and "resolved" not in note else None


def send(shared, agent, action, turn):
    if not isinstance(agent, str) or agent != action.get("agent") or agent not in shared["atlas"]["people"]:
        raise Refused("Choose one explorer")
    revision = shared.get("whisperRevision", 0) + 1
    if action["type"] == "cancel_whisper":
        note = pending(shared, agent)
        if not note or set(action) != {"type", "agent", "id"} or type(action["id"]) is not int or action["id"] != note["id"]:
            raise Refused("No pending whisper for this explorer")
        note.update(resolved=turn, cancelled=True)
    else:
        if action["type"] != "whisper" or set(action) != {"type", "agent", "voice", "message"}:
            raise Refused("Expected a recipient, voice and message")
        if action["voice"] not in ("direct", "ghost", *atlas.GODS):
            raise Refused("Unknown voice")
        message = action["message"]
        if (not isinstance(message, str) or len(message) > 280 or not message.strip()
                or not all(c.isprintable() or c == "\n" for c in message)):
            raise Refused("Write 1–280 characters")
        if pending(shared, agent):
            raise Refused("Withdraw the pending whisper first")
        shared.setdefault("whispers", {})[agent] = {
            "voice": action["voice"], "message": message.strip(), "turn": turn, "id": revision,
        }
    shared["whisperRevision"] = revision
    return revision


def context(note):
    voice = note["voice"]
    if voice == "ghost":
        return {"idea": note["message"]}
    if voice == "direct":
        return {"from": "Architect", "advice": note["message"]}
    return {"from": voice, "domain": atlas.GODS[voice], "advice": note["message"]}


def eligible(choices):
    # Never deliver to a god answering a petition, or to a free-text authoring call.
    return len(choices) > 1 and choices[0]["type"] != "decree"


def idle_choices(person):
    # Even a fully mapped expedition can reconsider an old destination.
    return [{"type": "stay"}] + [{"type": "revisit_region", "target": key} for key in person["completed"]]


def resume(shared, agent, name, action, turn):
    a = shared["atlas"]
    person = a["people"][agent]
    if action["type"] == "stay":
        text = "Stayed to watch for new discoveries."
    else:
        key = action["target"]
        person["completed"].remove(key)
        person["known"].pop(key, None)
        text = f"Decided to revisit {a['regions'][key]['name']} for fresh fieldwork."
    atlas.record(a, turn, agent, name, text)
    atlas.tick(a, turn, agent)
    return {"action": action, "text": text, "sources": [], "region": person["region"]}

"""Atlas gifts and owner transfers. Only the sender's spendable balance can move."""

import json

from . import atlas, commons, expeditions, social
from .engine import Refused


def choices(a, agent, energy):
    """One voluntary sponsorship decision for a prosperous returning explorer."""
    p = a["people"][agent]
    if (not energy or "giftDecision" in p or p["offer"] or p["petition"] or p["region"] != "home"
            or len(p["completed"]) != len(a["regions"]) or p["gold"] < 240):
        return []
    candidates = [other for other, peer in a["people"].items() if other != agent
                  and peer["gold"] * 2 < p["gold"] and p["bonds"].get(other, {}).get("status") != "Rivals"]
    if not candidates:
        return []
    candidates.sort(key=lambda k: (a["people"][k]["gold"], -p["bonds"].get(k, {}).get("trust", 50), k))
    options = [{"type": "keep_savings"}]
    spare = next((k for k in sorted(p["inventory"]) if p["inventory"][k] >= 3), None)
    for other in candidates[:3]:
        options.append({"type": "gift", "other": other, "asset": "gold", "amount": min(25, p["gold"] // 20)})
        if spare:
            options.append({"type": "gift", "other": other, "asset": spare, "amount": 1})
    return options


def describe(a, action):
    if action["type"] == "keep_savings":
        return "keep my savings instead of making a gift"
    other = action["other"]
    label = "gold" if action["asset"] == "gold" else a["materials"][action["asset"]]["name"]
    return f"give {action['amount']} {label} to {other} ({a['people'][other]['gold']} gold)"


def move(a, agent, action, turn):
    other, asset, amount = action["other"], action["asset"], action["amount"]
    if not isinstance(other, str) or other not in a["people"] or other == agent:
        raise Refused("Choose a different explorer to receive the transfer")
    if not isinstance(asset, str) or (asset != "gold" and asset not in a["materials"]):
        raise Refused("Choose gold or a material in the sender's pack")
    if type(amount) is not int or not 1 <= amount <= 9999:
        raise Refused("Transfer 1–9,999 whole units")
    sender, recipient = a["people"][agent], a["people"][other]
    if asset == "gold":
        if sender["gold"] < amount:
            raise Refused("Not enough gold")
        sender["gold"] -= amount
        recipient["gold"] += amount
        label = "gold"
    else:
        if sender["inventory"].get(asset, 0) < amount:
            raise Refused("Not enough material in the pack")
        for _ in range(amount):
            expeditions.give(recipient, asset, expeditions.take(sender, asset))
        label = a["materials"][asset]["name"]
    if action["type"] == "gift":
        social.remember(recipient, agent, turn, f"Gave me {amount} {label}", 4, 6)
        social.remember(sender, other, turn, f"Shared {amount} {label}", 0, 3)
        social.feel(recipient, turn, "Grateful", "Received a gift", 96)
    return f"{amount} {label}"


def resolve(roster, a, state, agent, action, turn, *, architect):
    if architect:
        if (action["type"] != "transfer" or action.get("agent") != agent
                or set(action) != {"type", "agent", "other", "asset", "amount"}):
            raise Refused("Expected a sender, recipient, asset and quantity")
    elif not any(json.dumps(action, sort_keys=True) == json.dumps(option, sort_keys=True)
                 for option in choices(a, agent, state["energy"])):
        raise Refused("That gift is not available")
    if action["type"] == "keep_savings":
        text = "Kept savings for future expeditions."
    else:
        amount = move(a, agent, action, turn)
        other = roster[action["other"]]["name"]
        text = (f"Transferred {amount} from {roster[agent]['name']} to {other}." if architect
                else f"Gave {amount} to {other}.")
    if not architect:
        a["people"][agent]["giftDecision"] = turn
        state["energy"] -= 1
    atlas.record(a, turn, agent, "Architect" if architect else roster[agent]["name"], text)
    atlas.tick(a, turn, agent)
    result = {"action": action, "text": text, "sources": [], "region": a["people"][agent]["region"]}
    if architect:
        result["architect"] = True
    return result


def ledger(events, a):
    """Public summary of peer activity. Keep command objects and private fields out."""
    entries = []
    wishes = commons.contents(a, commons.WELL)
    grants = {w["granted"]: w["author"] for w in wishes if "granted" in w}
    for agent, turn, event in events:
        for payment in event.get("payments", []):
            entries.append({**payment, "turn": turn})
        action = event["action"]
        kind = action["type"]
        row = {"turn": turn, "kind": kind, "sender": agent}
        if kind in ("gift", "transfer"):
            row.update(recipient=action["other"], asset=action["asset"], amount=action["amount"])
        elif kind == "trade" and "seller" in action:
            row.update(recipient=action["seller"], asset=action["material"], amount=1, paid=action["cost"])
        elif turn in grants:
            row.update(kind="grant", sender=grants[turn], recipient=agent, asset="gold", amount=1)
        else:
            continue
        entries.append(row)
    return entries

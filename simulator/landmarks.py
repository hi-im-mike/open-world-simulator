"""Compact public visitor book, derived only from accepted Atlas events."""


def arrive(a, agent, place, turn):
    a.setdefault("landmarks", {})["place:" + place] = {"agent": agent, "turn": turn, "activity": "Arrived"}


def record(a, agent, event, turn, origin):
    action = event["action"]
    kind = action["type"]
    region = event.get("region", action.get("region"))
    book = a["landmarks"]
    if not event.get("architect"):
        a["people"][agent].pop("visiting", None)

    def visit(key, activity):
        book.setdefault(key, {}).update(agent=agent, turn=turn, activity=activity)

    if kind in ("establish_settlement", "found"):
        key = "town:" + region
        book[key] = {"created": turn, "material": action.get("material")}
        if not event.get("architect"):
            visit(key, "Founded settlement")
    elif kind in ("claim_request", "choose_route") and a["people"][agent]["region"] == "home":
        a["people"][agent]["visiting"] = "feature:computer"
        visit("feature:computer", "Claimed a request" if kind == "claim_request" else "Planned a delivery")
    elif kind == "review_needs":
        a["people"][agent]["visiting"] = "feature:computer"
        visit("feature:computer", "Checked seasonal demand")
    elif kind == "gather_supply":
        visit("place:pantry", "Collected a delivery")
    elif kind == "read_news":
        a["people"][agent]["visiting"] = "feature:computer"
        visit("feature:computer", "Read the Newsstand")
    elif kind in ("commission_site", "compose_site"):
        a["people"][agent]["visiting"] = "feature:computer"
        visit("feature:computer", "Commissioned a website" if kind == "commission_site" else "Submitted a private proof")
    elif kind in ("write_guide", "read_guide"):
        a["people"][agent]["visiting"] = "place:library"
        visit("place:library", "Published a field guide" if kind == "write_guide" else "Studied a field guide")
    elif kind == "make_wish":
        a["people"][agent]["visiting"] = "feature:well"
        visit("feature:well", "Left one gold for a reader")
    elif kind in ("explore_region", "travel_project", "return_home", "return_to_town", "field_trip", "travel_delivery"):
        if "town:" + region in book:
            visit("town:" + region, "Arrived in town")
        for plan in a.get("inventions", ()):
            if (plan["kind"] == "ferry" and plan["stage"] == "complete"
                    and {plan["region"], plan["target"]} == {region, origin}):
                key = "object:" + plan["object"]
                visit(key, "Crossed by ferry")
                entry = book[key]
                entry["crossings"] = entry.get("crossings", 0) + 1
                trips = entry.setdefault("trips", [])
                trips.insert(0, {"turn": turn, "agent": agent, "origin": origin, "destination": region,
                                 "energy": action["energy"]})
                del trips[5:]
    elif kind in ("block", "place_block"):
        key = f"block:{region}:{action['x']},{action['z']}"
        layers = book.setdefault(key, {}).setdefault("layers", [])
        if action["color"] is None:
            layers.pop()
            if not layers:
                del book[key]
        else:
            layers.append({"creator": "Architect" if event.get("architect") else agent,
                           "turn": turn, "material": action.get("material")})
        if not event.get("architect"):
            visit(key, "Added a block")
    elif kind == "collect_project":
        visit("place:pantry", "Collected project supplies")
    elif kind in ("list_goods", "trade"):
        exchange = a["regions"][region].get("exchange")
        if exchange:
            visit("object:" + exchange, "Traded at the exchange")
    elif kind == "harvest_resource" and action["material"] == "pine":
        mill = a["regions"][region].get("mill")
        if mill:
            visit("object:" + mill, "Gathered local pine")

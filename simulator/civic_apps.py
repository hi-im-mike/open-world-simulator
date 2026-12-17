"""Reviewed Millbrook apps. Pure, bounded calculations on public data only.

No simulator handle, I/O, generated code or model calls. Neither app commits
actions. The engine checks the current offer again before applying any move.
"""

from functools import lru_cache
from heapq import heappop, heappush


APPS = {
    "board": {"version": "mei-board-v1", "title": "Mei’s request board", "author": "mei",
              "access": "Read needs and match volunteers. Show deliveries and ratings."},
    "routes": {"version": "okafor-routes-v1", "title": "Frostlight Route Beacons", "author": "okafor",
               "access": "Compare surveyed routes and suggest an itinerary. No dispatch rights."},
}


def matches(rows, preferences, last, failed):
    """Prioritize urgent unserved needs, then location impact, fit and waiting."""
    def priority(row):
        return (not row["urgent"], -row["affected"], row["id"] == failed,
                row["need"] not in preferences, row["need"] == last, row["due"], row["id"])
    return [row["id"] for row in sorted(rows, key=priority)[:6]]


@lru_cache(maxsize=256)
def paths(edges, origin, efficient):
    """One shortest path tree per origin and weather/route revision."""
    adj = {}
    for left, right, cost in edges:
        adj.setdefault(left, []).append((right, cost))
    pending = [(0, 0, 0, origin, ())]
    result = {}
    sequence = 0
    while pending:
        weight, _, energy, here, steps = heappop(pending)
        if here in result:
            continue
        result[here] = (steps, energy)
        for target, cost in adj.get(here, ()):
            if target not in result:
                sequence += 1
                heappush(pending, (weight + (cost if efficient else 1), sequence,
                                   energy + cost, target, steps + (target,)))
    return result


def compare(edges, origin, stops):
    result = {}
    for mode in ("direct", "efficient"):
        here, total, route = origin, 0, []
        for stop in stops:
            leg = paths(edges, here, mode == "efficient").get(stop)
            if leg is None:
                return {}
            steps, cost = leg
            route.extend(steps)
            total += cost
            here = stop
        result[mode] = {"steps": route, "energy": total}
    return result

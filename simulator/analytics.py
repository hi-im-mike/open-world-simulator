"""Daily Atlas reports. Only aggregate counters cross the spectator boundary."""

from datetime import datetime, timedelta, timezone
import json
from time import time
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from . import atlas, dashboard
from .definitions import unique_fields


KEY = "v1/analytics.json"
LIMIT = 64 * 1024
try:
    EASTERN = ZoneInfo("America/New_York")
except ZoneInfoNotFoundError:
    EASTERN = None


def period(timestamp):
    """Ordinal of the most recent 18:00 New York cutoff, not a rolling 24 hours."""
    now = datetime.fromtimestamp(timestamp, timezone.utc)
    if EASTERN is not None:
        local = now.astimezone(EASTERN)
        return local.toordinal() - (local.hour < 18)
    # Minimal images without zoneinfo data: since 2007 the 18:00 cutoff is
    # 22:00 UTC from the second Sunday in March until the first in November.
    day = now.date()
    sunday = day - timedelta(days=(day.weekday() + 1) % 7)
    summer = (3, 8) <= (sunday.month, sunday.day) < (11, 1)
    return day.toordinal() - (now.hour < (22 if summer else 23))


# Closed vocabularies, never receipt strings as output keys. Each counter
# increases at most once per turn. Ambition is a public enum, not profile text.
ACHIEVEMENTS = {
    "complete_survey": "surveys", "craft": "beacons", "place_block": "blocks",
    "establish_settlement": "settlements", "write_guide": "guides", "trade": "trades",
    "propose_project": "proposed", "design_project": "designed", "publish_project": "published",
    "supply_project": "supplied", "build_project": "built", "reflect": "goals",
    "commission_site": "commissions",
}
PERSON = (*ACHIEVEMENTS.values(), "actions", "completed", "unsuccessful")
EVENTS = {
    "expire_project": "expired", "accept_plan": "accepted", "counter_plan": "countered",
    "decline_plan": "declined", "fulfil_plan": "steps", "abandon_plan": "abandoned",
    "visit_venture": "visits", "consult_god": "petitions", "harvest_resource": "harvests",
    "decline": "passes", "counter": "bargains",
}
TOTALS = (*EVENTS.values(), "foundry", "rules", "fallbacks", "ollama", "other",
          "gaia", "aurum", "owner", "overrides", "settings", "chapters",
          "motions", "approved", "rejected", "loans", "repaid", "deferred", "hires")


def count(event, agent, totals, people):
    action = event["action"]
    kind = action["type"]
    if kind == "join":
        return
    if kind == "open_chapter":
        totals["chapters"] += 1
        if event.get("decision") != "Architect":
            return
    if event.get("architect"):
        totals["owner"] += 1
        if kind == "answer":
            totals["overrides"] += 1
        elif kind == "set_autonomy":
            totals["settings"] += 1
        elif kind == "review_rule":
            totals["approved" if action["approve"] else "rejected"] += 1
        return

    source = event.get("decision", "")
    provider = source.partition(" · ")[0] if isinstance(source, str) else ""
    bucket = {"Foundry": "foundry", "Rules": "rules", "Ollama": "ollama"}.get(provider, "other")
    totals[bucket] += 1
    if bucket == "rules" and source.startswith(("Rules · Foundry ", "Rules · Ollama ")):
        totals["fallbacks"] += 1
    if kind == "decree":
        if action["god"] in ("Gaia", "Aurum"):
            totals[action["god"].lower()] += 1
        return

    if kind not in dashboard.SKIP:
        people[agent]["actions"] += 1
    if kind in ACHIEVEMENTS:
        people[agent][ACHIEVEMENTS[kind]] += 1
    if kind in EVENTS:
        totals[EVENTS[kind]] += 1
    if kind in ("abandon_plan", "decline_plan"):
        # A declined invitation ends the proposer's goal, not the respondent's.
        people[action.get("owner", agent)]["unsuccessful"] += 1
    elif kind == "fulfil_plan":
        step = {"petition": "motions", "lend": "loans", "hire": "hires"}.get(action["step"])
        if step:
            totals[step] += 1
    elif kind == "repay_loan":
        paid = any(row["kind"] == "repayment" for row in event["payments"])
        totals["repaid" if paid else "deferred"] += 1


def snapshot(db, world, turn, now, previous):
    """Extend the last totals with newly committed turns, never a journal window."""
    start = previous["turn"] if previous else 0
    totals = previous["totals"].copy() if previous else dict.fromkeys(TOTALS, 0)
    people = {}
    # Read only the public role and whether a goal is still in progress. Goals
    # are evicted from memory and a single completion can take several steps.
    roles = db.execute("""
        SELECT p.key, json_extract(p.value, '$.ambition'),
               json_extract(p.value, '$.mind.goals[#-1].status')
        FROM shared, json_each(state, '$.atlas.people') p
        JOIN roster r ON r.world=shared.world AND r.agent=p.key
        WHERE shared.world=? AND r.joined<=?
    """, (world, turn)).fetchall()
    for agent, role, _ in roles:
        old = previous and previous["explorers"].get(agent)
        people[agent] = old.copy() if old else dict.fromkeys(PERSON, 0)
        people[agent]["ambition"] = role if role in atlas.AMBITIONS else None
    rows = db.execute("SELECT agent, receipt FROM events WHERE world=? AND turn>? AND turn<=?",
                      (world, start, turn))
    for agent, raw in rows:
        count(json.loads(raw), agent, totals, people)
    for agent, _, status in roles:
        p = people[agent]
        active = status in ("invited", "countered", "working")
        p["completed"] = p["goals"] - p["unsuccessful"] - active
    return {"at": now, "turn": turn, "totals": totals, "explorers": people}


def clean(record, roster):
    """Rebuild a public snapshot from a private blob; no arbitrary keys or text."""
    at, turn = record["at"], record["turn"]
    if type(at) is not int or type(turn) is not int or at < 0 or turn < 0:
        raise ValueError

    def counters(values, keys):
        out = {key: values[key] for key in keys}
        if any(type(n) is not int or not 0 <= n <= turn for n in out.values()):
            raise ValueError
        return out

    people = {}
    for agent, joined in roster:
        if joined <= turn:
            p = record["explorers"][agent]
            role = p["ambition"]
            people[agent] = {**counters(p, PERSON), "ambition": role if role in atlas.AMBITIONS else None}
    return {"at": at, "turn": turn, "totals": counters(record["totals"], TOTALS), "explorers": people}


class Daily:
    """One instance per live Atlas, called on the SQLite thread even while paused."""

    def __init__(self, store):
        self.store = store
        self.report = {}
        self.etag = None
        self.loaded = store is None

    def load(self, db, world, turn, now):
        saved = self.store.read(KEY, LIMIT)
        if saved is None:
            self.etag = None
            return {}
        raw, self.etag = saved
        try:
            data = json.loads(raw, object_pairs_hook=unique_fields)
            if data["world"] != world:
                raise ValueError
            roster = db.execute("SELECT agent, joined FROM roster WHERE world=?", (world,)).fetchall()
            current = clean(data["current"], roster)
            previous = clean(data["previous"], roster) if data["previous"] else None
            if previous and (previous["turn"] > current["turn"] or previous["at"] >= current["at"]):
                raise ValueError
        except (ValueError, TypeError, KeyError, RecursionError):
            # Corrupt derived data can be rebuilt from the real world journal.
            return {}
        if current["turn"] > turn or current["at"] > now:
            raise ValueError("Newer report already exists")
        return {"current": current, "previous": previous}

    def refresh(self, db, world, turn):
        try:
            now = int(time())
            if not self.loaded:
                self.report = self.load(db, world, turn, now)
                self.loaded = True
            previous = self.report.get("current")
            if previous and period(previous["at"]) >= period(now):
                return self.report
            current = snapshot(db, world, turn, now, previous)
            report = {"current": current, "previous": previous}
            if self.store is not None:
                raw = json.dumps({"world": world, **report}, separators=(",", ":")).encode()
                if len(raw) > LIMIT:
                    raise ValueError("Oversized analytics snapshot")
                self.etag = self.store.put(KEY, raw, etag=self.etag)
            self.report = report
        except Exception:
            # Analytics must never interrupt the clock or disclose a read/write
            # error. Re-read on the next poll after a conflict or lost response.
            self.loaded = self.store is None
        return self.report

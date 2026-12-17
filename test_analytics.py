from datetime import datetime
import json
import unittest
from unittest.mock import patch

from simulator import analytics
from simulator.service import Service
from test_blob import Store


WORLD = "millbrook-atlas"
SECRET = "not-for-spectators"


class AnalyticsTests(unittest.TestCase):
    def setUp(self):
        service = Service(":memory:")
        self.addCleanup(service.close)
        self.db = service.db
        self.store = Store()
        self.daily = analytics.Daily(self.store)
        self.turn = 0

    def report(self, utc, daily=None):
        now = datetime.fromisoformat(utc + "+00:00").timestamp()
        with patch.object(analytics, "time", return_value=now):
            return (daily or self.daily).refresh(self.db, WORLD, self.turn)

    def event(self, kind, agent="mei", decision="Rules · required step", payments=None, **fields):
        self.turn += 1
        event = {"action": {"type": kind, "thought": SECRET, **fields}, "text": SECRET,
                 "decision": decision, "architect": decision == "Architect", "payments": payments}
        self.db.execute("INSERT INTO events VALUES (?, ?, ?, ?, ?, ?)",
                        (WORLD, agent, self.turn, str(self.turn), SECRET, json.dumps(event)))

    def test_local_cutoffs_follow_new_york_even_without_tzdata(self):
        for eastern in (analytics.EASTERN, None):
            with self.subTest(zone=eastern), patch.object(analytics, "EASTERN", eastern):
                local = analytics.Daily(None)
                for day, hour in (("2026-03-07", 23), ("2026-03-08", 22),
                                  ("2026-10-31", 22), ("2026-11-01", 23)):
                    prior = self.report(f"{day}T{hour - 1}:59:59", local)
                    after = self.report(f"{day}T{hour}:00:00", local)
                    self.assertEqual(after["previous"], prior["current"])
                    self.assertIs(after, self.report(f"{day}T{hour}:59:00", local))
                self.assertIs(after, self.report("2026-11-02T05:01:00", local))

    def test_initial_history_cache_restart_and_missed_cutoffs(self):
        self.event("craft")
        for _ in range(500):
            self.event("rest")
        initial = self.report("2026-05-01T20:00")
        self.assertIsNone(initial["previous"])
        self.assertEqual(initial["current"]["explorers"]["mei"]["beacons"], 1)
        self.event("complete_survey")
        self.assertIs(initial, self.report("2026-05-01T21:59"))
        self.assertEqual(initial, self.report("2026-05-01T21:59", analytics.Daily(self.store)))
        self.assertEqual(self.store.version, 1)
        changed = self.db.total_changes
        restarted = analytics.Daily(self.store)
        updated = self.report("2026-05-04T10:00", restarted)
        self.assertEqual(updated["previous"], initial["current"])
        self.assertEqual(updated["current"]["explorers"]["mei"]["actions"], 2)
        self.assertEqual(updated["current"]["totals"]["rules"], 502)
        self.assertEqual(self.report("2026-05-04T12:00", analytics.Daily(self.store)), updated)
        paused = self.report("2026-05-04T22:00", restarted)
        self.assertEqual(paused["previous"], updated["current"])
        self.assertEqual(paused["current"]["turn"], paused["previous"]["turn"])
        self.assertEqual(self.db.total_changes, changed)
        self.assertEqual(list(self.store.objects), [analytics.KEY])
        self.assertEqual(self.store.version, 3)

    def test_roles_projects_providers_and_controls_use_only_public_counts(self):
        self.event("propose_project", decision="Foundry · " + SECRET)
        self.event("design_project", "okafor", decision="Rules · Foundry " + SECRET, draft={"title": SECRET})
        self.event("publish_project", decision="Ollama · " + SECRET)
        self.event("supply_project", "tasha", decision=SECRET)
        self.event("build_project", "okafor")
        self.event("propose_project")
        self.event("expire_project")
        self.event("consult_god")
        self.event("decree", god="Gaia", decision="Foundry · " + SECRET)
        self.event("answer", decision="Architect", message=SECRET)
        self.event("harvest_resource")
        self.event("open_chapter", decision="Chronos")
        self.event("set_autonomy", decision="Architect", settings={"hours": SECRET})
        self.event("review_rule", decision="Architect", approve=False)
        self.event("review_rule", decision="Architect", approve=True)
        report = self.report("2026-06-01T22:05")
        self.assertNotIn(SECRET, json.dumps(report))
        self.assertNotIn(SECRET.encode(), self.store.objects[analytics.KEY][0])
        totals = report["current"]["totals"]
        for key, value in {"foundry": 2, "ollama": 1, "rules": 6, "fallbacks": 1, "other": 1,
                           "gaia": 1, "aurum": 0, "owner": 4, "overrides": 1, "settings": 1,
                           "approved": 1, "rejected": 1, "chapters": 1, "expired": 1}.items():
            self.assertEqual(totals[key], value, key)
        people = report["current"]["explorers"]
        self.assertEqual(people["mei"]["ambition"], "prosper")
        self.assertEqual(people["mei"]["actions"], 5)
        self.assertEqual(people["mei"]["proposed"], 2)
        self.assertEqual(people["okafor"]["built"], 1)
        self.assertEqual(people["tasha"]["supplied"], 1)

    def test_outcomes_span_reports_and_declines_belong_to_proposer(self):
        self.event("reflect")
        self.event("counter_plan", "juniper", owner="mei")
        self.event("accept_plan", owner="mei")
        self.event("fulfil_plan", step="hire")
        self.db.execute("""UPDATE shared SET state=json_set(state, '$.atlas.people.mei.mind',
                           json('{"goals":[{"status":"working"}]}')) WHERE world=?""", (WORLD,))
        first = self.report("2026-01-02T21:00")
        self.assertEqual(first["current"]["explorers"]["mei"]["completed"], 0)
        self.event("fulfil_plan", step="petition")
        self.event("reflect")
        self.event("decline_plan", "juniper", owner="mei")
        self.event("reflect")
        self.event("abandon_plan")
        self.event("repay_loan", payments=[])
        self.event("repay_loan", payments=[{"kind": "repayment", "amount": SECRET}])
        self.event("visit_venture")
        self.db.execute("""UPDATE shared SET state=json_set(state,
                           '$.atlas.people.mei.mind.goals[0].status', 'abandoned') WHERE world=?""", (WORLD,))
        report = self.report("2026-01-02T23:00")
        self.assertEqual(report["previous"], first["current"])
        self.assertNotIn(SECRET, json.dumps(report))
        current = report["current"]
        self.assertEqual(current["explorers"]["mei"]["completed"], 1)
        self.assertEqual(current["explorers"]["mei"]["unsuccessful"], 2)
        self.assertEqual(current["explorers"]["juniper"]["unsuccessful"], 0)
        self.assertEqual(current["totals"]["steps"], 2)
        for key in ("accepted", "countered", "declined", "abandoned", "motions", "hires",
                    "deferred", "repaid", "visits"):
            self.assertEqual(current["totals"][key], 1, key)

    def test_blob_projection_rejects_injected_text_ids_and_bad_counters(self):
        self.event("trade")
        self.report("2026-01-01T18:00")
        self.report("2026-01-01T23:00")
        data = json.loads(self.store.objects[analytics.KEY][0])
        for item in (data["current"], data["previous"]):
            item["totals"]["config"] = SECRET
            item["explorers"][SECRET] = {"name": SECRET}
            item["explorers"]["mei"].update(ambition=SECRET, goal=SECRET)
        for bad in (None, SECRET, True, -1, 2):
            if bad is not None:
                data["current"]["totals"]["rules"] = bad
            self.store.put(analytics.KEY, json.dumps(data).encode(), etag=self.store.version)
            report = self.report("2026-01-02T01:00", analytics.Daily(self.store))
            self.assertNotIn(SECRET, json.dumps(report))
            self.assertEqual(report["current"]["totals"]["rules"], 1)
            if bad is None:
                self.assertIsNotNone(report["previous"])

    def test_conflict_outage_and_lost_ack_recover_without_duplicate_report(self):
        with patch.object(self.store, "read", side_effect=OSError(SECRET)):
            self.assertEqual(self.report("2026-01-01T18:00"), {})
        self.store.put(analytics.KEY, b"bad json")
        first = self.report("2026-01-01T18:01")
        other = analytics.Daily(self.store)
        self.assertEqual(first, self.report("2026-01-01T18:02", other))
        real_put = self.store.put

        def lost(*args, **kwargs):
            real_put(*args, **kwargs)
            raise OSError(SECRET)

        with patch.object(self.store, "put", side_effect=lost):
            self.assertEqual(first, self.report("2026-01-01T23:00"))
        self.assertEqual(first, self.report("2026-01-01T23:01", other))
        recovered = self.report("2026-01-01T23:02")
        self.assertEqual(recovered["previous"], first["current"])
        self.assertEqual(recovered, self.report("2026-01-01T23:02", other))
        self.assertEqual(self.store.version, 3)

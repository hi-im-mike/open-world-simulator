from concurrent.futures import Future
from contextlib import closing
import json
import unittest

from simulator import blob, dashboard
from simulator.engine import Refused
from simulator.live import VillageLive, settle
from simulator.replay import VillageReplay
from simulator.service import Service
from simulator.watch import spectator_frame
from test_blob import Store


WORLD = "millbrook-atlas"
NEW = {"type": "add_explorer", "agent": "rowan", "name": "Rowan", "ambition": "invent",
       "role": "Boatwright", "goal": "Connect the islands."}


class DashboardTests(unittest.TestCase):
    def setUp(self):
        self.store = Store()
        with closing(Service(":memory:")) as s:
            blob.Journal(self.store).checkpoint(s.db)
        self.service = Service(":memory:", blobs=self.store)
        self.addCleanup(self.service.close)
        self.live = VillageLive(self.service, WORLD)
        self.addCleanup(self.live.close)
        self.live.status(paused=True)

    def control(self, action, version=None):
        result = Future()
        turn = self.service.turn(WORLD) if version is None else version
        self.live.intervention = ({"version": turn, "action": action}, result)
        self.live.tick()
        return result.result(timeout=1)

    def test_add_and_edit_survive_restore_and_rewind(self):
        self.control(NEW)
        settle(self.service, WORLD, limit=36)
        before = self.service.frame(WORLD)
        self.control({**NEW, "name": "River", "type": "edit_explorer", "ambition": "discover", "revision": 0})
        frame = self.live.read()
        self.assertEqual(frame["agents"]["rowan"]["name"], "River")
        self.assertEqual(frame["turn"], before["turn"] + 1)
        for field in ("inventory", "gold", "known", "bonds"):
            self.assertEqual(frame["atlas"]["people"]["rowan"][field], before["atlas"]["people"]["rowan"][field])
        self.assertIn("create", self.live.data["roster"]["rowan"]["modify_world"])
        self.assertEqual(frame["atlas"]["people"]["rowan"]["ambition"], "discover")
        replay = VillageReplay(self.service.db, WORLD)
        self.assertNotIn("rowan", replay.frame(0)["agents"])
        self.assertEqual(replay.frame(frame["turn"])["atlas"], frame["atlas"])
        self.assertEqual(replay.frame(1)["agents"]["rowan"]["name"], "Rowan")
        with closing(Service(":memory:", blobs=self.store)) as restored:
            self.assertEqual(restored.frame(WORLD)["agents"], frame["agents"])
            self.assertEqual(restored.frame(WORLD)["atlas"], frame["atlas"])

    def test_original_profile_is_not_rewritten_or_editable_by_explorers(self):
        edit = {**NEW, "type": "edit_explorer", "agent": "mei", "revision": 0}
        with self.assertRaises(Refused):
            self.service.act(WORLD, "mei", {"version": 0, "id": "attempt", "action": edit})
        self.control(edit)
        with self.assertRaises(Refused):
            self.control({**edit, "goal": "Changed in an older tab."})
        self.assertEqual(self.service.pack(WORLD)["agents"]["mei"]["name"], "Mei")
        replay = VillageReplay(self.service.db, WORLD)
        self.assertEqual(replay.frame(1)["agents"]["mei"]["name"], "Rowan")
        self.assertEqual(replay.frame(0)["agents"]["mei"]["name"], "Mei")
        self.assertEqual(self.live._view("mei", self.service.menu(WORLD, "mei")[0])["goal"], NEW["goal"])

    def test_editor_is_bounded_and_rejects_duplicate_or_stale_additions(self):
        for change in ({"agent": "Bad ID"}, {"agent": "mei"}, {"name": "mei"}, {"name": ""},
                       {"ambition": "anything"}, {"modify_world": ["remove"]}, {"goal": "x" * 501}):
            with self.assertRaises(Refused):
                self.control({**NEW, **change})
        self.assertEqual(self.live.read()["turn"], 0)
        self.control(NEW)
        with self.assertRaises(Refused):
            self.control({**NEW, "agent": "another", "name": "Another"}, version=0)
        self.assertEqual(self.live.read()["turn"], 1)
        self.assertNotIn("configuration", spectator_frame(self.live.read()))
        self.assertIn("Vulcan", self.live.read()["configuration"]["gods"])

    def test_activity_window_is_global_bounded_and_preserves_public_examples_only(self):
        db = self.service.db
        with db:
            for n, kind in enumerate(["older", "survey_land", "trade", "craft", "trade", "rest", "decree",
                                      "explore_region", "list_goods", "share_discovery", "admin", "future"], 1):
                turn = n if n < 11 else n + 490
                ident = f"architect:{n}" if n == 11 else str(n)
                event = {"action": {"type": kind, "private": "hidden"}, "text": f"public {n}", "architect": n == 11}
                db.execute("INSERT INTO events VALUES (?, ?, ?, ?, ?, ?)",
                           (WORLD, "mei", turn, ident, "{}", json.dumps(event)))
        activities = dashboard.activities(dashboard.recent(db, WORLD, 501))
        self.assertEqual([item["type"] for item in activities["mei"]],
                         ["trade", "share_discovery", "list_goods", "explore_region", "craft"])
        self.assertEqual(activities["mei"][0], {"type": "trade", "count": 2, "turn": 5, "example": "public 5"})
        self.assertEqual(dashboard.activities(dashboard.recent(db, WORLD, 500))["mei"][0]["count"], 2)
        self.assertEqual(dashboard.activities(dashboard.recent(db, WORLD, 503))["mei"][0]["type"], "future")
        self.assertNotIn("hidden", json.dumps(activities))

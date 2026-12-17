from contextlib import closing
import json
import unittest
from unittest.mock import patch

from simulator import autonomy, blob, expeditions, missions, newsstand, village
from simulator.engine import Refused
from simulator.live import VillageLive, settle
from simulator.replay import VillageReplay
from simulator.service import Service
from simulator.watch import spectator_frame
from test_blob import Store


WORLD = "millbrook-atlas"
NORM = {"name": "Norm", "role": "Entertainer", "goal": "Spread cheer", "ambition": "settle",
        "actions": ["travel", "rest"], "start": "postbox", "modify_world": ["place"], "skills": []}


class FieldTests(unittest.TestCase):
    def setUp(self):
        self.s = Service(":memory:")
        self.addCleanup(self.s.close)
        self.s.join(WORLD, "norm", NORM)
        self.control({"type": "start_missions"})
        data = self.s.village_data(WORLD)
        self.roster = data["roster"]
        self.a = data["shared"]["atlas"]
        self.state = {"energy": 5}

    def control(self, action):
        version = self.s.turn(WORLD)
        self.s.act(WORLD, "juniper", {"id": f"setup-{version}", "action": action, "version": version},
                   architect=True, decision="Newsstand" if action["type"] == "deliver_news" else "Architect")

    def prepare(self):
        for p in self.a["people"].values():
            p["completed"] = list(self.a["regions"])
            p["mission"]["observations"] = {
                "r0": {"turn": 1, "legs": 1, "effort": 4, "stock": {"pine": 1}},
                "r1": {"turn": 2, "legs": 2, "effort": 2, "stock": {"pine": 2}}}
        for r in self.a["regions"].values():
            r["discovered"] = 1
        autonomy.control(self.a, {"type": "open_chapter", "started": 1}, 3)

    def step(self, who, action):
        return missions.resolve(self.roster, self.a, self.state, who, action, self.a["turn"] + 1)

    def test_choice_tracks_personal_evidence_and_rejects_teleport(self):
        self.prepare()
        options = missions.choices(self.a, "juniper", 5)
        self.assertEqual(options[0]["region"], "r0")
        self.a["people"]["juniper"]["mission"]["observations"]["r1"]["effort"] = 10
        self.assertEqual(missions.choices(self.a, "juniper", 5)[0]["region"], "r1")
        self.step("juniper", options[0])
        with self.assertRaises(Refused):
            self.step("juniper", {"type": "open_trial", "id": self.a["turn"]})
        move = missions.choices(self.a, "juniper", 4)[0]
        self.assertIn(move["target"], expeditions.neighbors(self.a, "home"))
        with self.assertRaises(Refused):
            self.step("juniper", {**move, "energy": 0})
        self.step("juniper", move)
        self.assertEqual(self.state["energy"], 4 - move["energy"])

    def test_decline_is_final_and_untried_ideas_change_method(self):
        self.prepare()
        for key in self.roster:
            self.state["energy"] = 5
            choice = missions.choices(self.a, key, 5)[0]
            self.step(key, choice)
            p = self.a["people"][key]
            p["region"] = choice["region"]
            self.step(key, missions.choices(self.a, key, 4)[0])
            p["region"] = "home"
        options = missions.choices(self.a, "mei", 3)
        self.assertNotIn("mei", [o.get("host") for o in options])
        self.step("mei", {"type": "pass_trials"})
        self.assertFalse(missions.choices(self.a, "mei", 2))
        with self.assertRaises(Refused):
            self.step("mei", options[0])
        missions.begin(self.a)
        for key, p in self.a["people"].items():
            prior = p["mission"]["history"][-1]
            self.assertEqual(prior["verdict"], "no volunteers")
            self.assertNotIn(prior["method"], [o["method"] for o in missions.proposals(self.a, key)])

    def test_monetary_trial_moves_real_assets_and_requires_permission(self):
        self.prepare()
        visitor = self.a["people"]["norm"]
        expeditions.give(visitor, "pine", "#bc8855")
        self.a["policy"] = {**autonomy.DEFAULTS, "business": False}
        self.assertNotIn("market", [o["method"] for o in missions.proposals(self.a, "mei")])
        self.a["policy"]["business"] = True
        self.step("mei", missions.choices(self.a, "mei", 5)[0])
        host = self.a["people"]["mei"]
        host["region"] = host["mission"]["trip"]["region"]
        self.step("mei", missions.choices(self.a, "mei", 4)[0])
        trial = host["mission"]["trial"]
        visitor["region"] = host["region"]
        trip = {"id": trial["id"], "host": "mei", "region": host["region"], "method": "market"}
        visitor["mission"]["trip"] = trip
        price = self.a["materials"]["pine"]["price"]
        self.step("norm", missions.choices(self.a, "norm", 3)[0])
        self.assertEqual(visitor["inventory"]["pine"], 0)
        self.assertEqual(visitor["gold"], 120 + price)
        self.assertEqual(self.a["treasury"], 30000 - price)
        self.assertEqual(trial["impact"], price)
        self.assertEqual(trial["visitors"], ["norm"])

    def test_five_residents_three_chapters_verified_replay_and_public_evidence(self):
        item = newsstand.article("reasonstobecheerful.world", "A new music festival",
                                 "https://reasonstobecheerful.world/music/", 1)
        self.control({"type": "deliver_news", "items": [item], "fetched": 1})
        settle(self.s, WORLD, limit=2200)
        first = self.s.frame(WORLD)["atlas"]
        self.assertEqual(len({p["mission"]["interests"][0] for p in first["people"].values()}), 5)
        for p in first["people"].values():
            self.assertEqual(len(p["completed"]), 24)
            self.assertEqual(len(p["mission"]["observations"]), 23)
        for chapter in range(1, 4):
            self.control({"type": "open_chapter", "started": chapter * 21600})
            events = settle(self.s, WORLD, limit=500)
            self.assertTrue(self.s.frame(WORLD)["settled"])
            for kind in ("open_trial", "choose_inquiry", "volunteer", "test_trial"):
                self.assertEqual(sum(e["action"]["type"] == kind for e in events), 5)
            self.assertTrue(any(e["action"]["type"] == "field_trip" for e in events))
        frame = self.s.frame(WORLD)
        public = spectator_frame(frame)
        m = public["atlas"]["people"]["juniper"]["mission"]
        self.assertEqual(m["aim"], missions.CHARTER)
        self.assertEqual(m["tested"], 2)
        self.assertTrue(any(r["impact"] for r in m["findings"].values()))
        self.assertNotIn("observations", m)
        self.assertNotIn("stock", m["trial"])
        self.assertEqual(m["observed"], 23)
        self.assertEqual(self.s.frame(WORLD)["atlas"], VillageReplay(self.s.db, WORLD).frame(frame["turn"])["atlas"])
        store = Store()
        blob.Journal(store).checkpoint(self.s.db)
        with patch("simulator.newsstand.fetch") as fetch, closing(Service(":memory:", blobs=store)) as restored:
            self.assertEqual(restored.frame(WORLD)["atlas"], frame["atlas"])
            fetch.assert_not_called()

    def test_opt_in_only_and_no_reenrollment(self):
        with self.assertRaises(Refused):
            self.control({"type": "start_missions"})
        with closing(Service(":memory:")) as fresh:
            self.assertNotIn("missions", fresh.frame(WORLD)["atlas"])
            self.assertNotIn("mission", fresh.frame(WORLD)["atlas"]["people"]["juniper"])
            with self.assertRaises(Refused):
                fresh.act(WORLD, "juniper", {"id": "bad", "version": 0, "action": {"type": "start_missions"}})
            data = fresh.village_data(WORLD)
            with self.assertRaises(Refused):
                village.resolve({**fresh.pack(WORLD), "id": "other"}, data["roster"], data["shared"], data["states"],
                                "juniper", {"type": "start_missions"}, 1, architect=True)
        with closing(VillageLive(self.s, WORLD)) as live:
            view = live._view("juniper", [{"type": "explore_region", "target": "r0", "energy": 3}])
            self.assertIn(missions.CHARTER, json.dumps(view))

from contextlib import closing
import json
import unittest

from simulator import atlas, blob, landmarks, social
from simulator.engine import Refused
from simulator.live import VillageLive, settle
from simulator.replay import VillageReplay
from simulator.service import Service
from simulator.watch import spectator_frame
from test_blob import Store


WORLD = "millbrook-atlas"


class SocialTests(unittest.TestCase):
    def setUp(self):
        self.s = Service(":memory:")
        self.addCleanup(self.s.close)

    def gather(self, occasion="celebrate", architect=True, **changes):
        n = self.s.turn(WORLD)
        action = {"type": "gathering", "agent": "mei", "other": "juniper", "occasion": occasion, **changes}
        return self.s.act(WORLD, "mei", {"id": str(n), "version": n, "action": action}, architect=architect)

    def test_gatherings_are_public_owner_only_events_and_moods_fade(self):
        for changes in ({"architect": False}, {"other": "mei"}, {"other": "nobody"},
                        {"other": []}, {"occasion": "set_trust"}, {"trust": 100}):
            with self.assertRaises(Refused):
                self.gather(**changes)
        self.assertEqual(self.s.turn(WORLD), 0)
        self.gather("compete")
        a = spectator_frame(self.s.frame(WORLD))["atlas"]
        self.assertIn("rivalry", a["log"][-1]["text"])
        self.assertEqual(a["people"]["juniper"]["bonds"]["mei"]["status"], "Rivals")
        self.gather("mediate")
        self.gather()
        a = self.s.frame(WORLD)["atlas"]
        self.assertEqual(VillageReplay(self.s.db, WORLD).frame(3)["atlas"], a)
        mei = a["people"]["mei"]
        self.assertEqual(mei["mood"]["label"], "Joyful")
        self.assertEqual(mei["bonds"]["juniper"]["trust"], 60)
        self.assertNotEqual(mei["bonds"]["juniper"]["status"], "Rivals")
        self.assertEqual(a["people"]["okafor"]["mood"]["label"], "Calm")
        for turn in range(4, 29):
            atlas.tick(a, turn, "mei")
        self.assertEqual(mei["mood"]["label"], "Calm")
        self.assertEqual(mei["bonds"]["juniper"]["trust"], 60)

    def test_asymmetric_history_affects_rules_and_model_not_legal_choices(self):
        live = VillageLive(self.s, WORLD)
        self.addCleanup(live.close)
        a = live.data["shared"]["atlas"]
        mei, juniper = (a["people"][key] for key in ("mei", "juniper"))
        options = [{"type": "share_discovery", "material": "pine", "target": k} for k in ("okafor", "mei")]
        social.record(a, "mei", {**options[0], "target": "juniper"}, 1)
        self.assertGreater(juniper["bonds"]["mei"]["trust"], mei["bonds"]["juniper"]["trust"])
        self.assertEqual(social.prefer(juniper, options), options[::-1])
        context = live._view("juniper", options)["task"]
        self.assertIn("Grateful", context)
        self.assertIn("mei: Acquaintances, trust 53", context)
        social.feel(juniper, 2, "Curious", "Surveying", 100)
        self.assertEqual(social.prefer(juniper, options), options)
        mixed = [{"type": "trade", "seller": "okafor"}, {"type": "trade", "seller": "mei"}, {"type": "craft"}]
        self.assertEqual(social.prefer(juniper, mixed), [mixed[1], mixed[0], mixed[2]])

    def test_competition_and_team_recovery_are_bounded(self):
        a = self.s.frame(WORLD)["atlas"]
        juniper = a["people"]["juniper"]
        juniper["petition"] = "pine"
        a["regions"]["home"]["deposits"]["pine"]["stock"] = 0
        for n in range(1, 20):
            social.record(a, "mei", {"type": "harvest_resource", "material": "pine"}, n)
        bond = juniper["bonds"]["mei"]
        self.assertEqual((bond["status"], bond["warmth"], len(bond["recent"])), ("Strained", 0, 3))
        self.assertEqual(juniper["mood"]["label"], "Frustrated")
        self.assertNotIn("juniper", a["people"]["mei"]["bonds"])
        a["inventions"] = [{"title": "River Mill", "designer": "mei", "proposer": "mei", "publisher": "juniper",
                             "contributions": [{"agent": "juniper"}, {"agent": "okafor"}]}]
        social.record(a, "mei", {"type": "build_project"}, 20)
        self.assertEqual(bond["warmth"], 4)
        self.assertEqual(a["people"]["okafor"]["mood"]["label"], "Proud")
        self.assertNotIn("juniper", juniper["bonds"])
        social.record(a, "mei", {"type": "expire_project"}, 21)
        self.assertEqual(juniper["mood"]["label"], "Disappointed")

    def test_existing_checkpoint_recovers_social_history_and_preserves_owner_mail(self):
        settle(self.s, WORLD, limit=90)
        command = {"version": self.s.turn(WORLD), "action": {"type": "whisper", "agent": "mei",
                   "voice": "ghost", "message": "Never publish this advice"}}
        self.s.whisper(WORLD, command)
        expected = self.s.frame(WORLD)["atlas"]
        shared = self.s.village_data(WORLD)["shared"]
        for p in shared["atlas"]["people"].values():
            del p["bonds"], p["mood"]
        self.s.db.execute("UPDATE shared SET state=? WHERE world=?", (json.dumps(shared), WORLD))
        self.s.db.commit()
        store = Store()
        blob.Journal(store).checkpoint(self.s.db)
        with closing(Service(":memory:", blobs=store)) as restored:
            self.assertEqual(restored.frame(WORLD)["atlas"], expected)
            self.assertEqual(restored.village_data(WORLD)["shared"]["whispers"], shared["whispers"])
            self.assertNotIn("Never publish", json.dumps(spectator_frame(restored.frame(WORLD))))

    def test_manifest_counts_only_completed_crossings_in_both_directions(self):
        a = self.s.frame(WORLD)["atlas"]
        plan = {"kind": "ferry", "stage": "build", "region": "r1", "target": "r8", "object": "o1"}
        a["inventions"] = [plan]
        event = {"action": {"type": "travel_project", "energy": 1}, "region": "r8"}
        landmarks.record(a, "mei", event, 1, "r1")
        plan["stage"] = "complete"
        landmarks.record(a, "mei", event, 2, "r7")
        self.assertNotIn("object:o1", a["landmarks"])
        for turn in range(3, 10):
            landmarks.record(a, "mei", event, turn, "r1")
        landmarks.record(a, "okafor", {"action": {"type": "explore_region", "energy": 1},
                                       "region": "r1"}, 10, "r8")
        book = a["landmarks"]["object:o1"]
        self.assertEqual((book["crossings"], len(book["trips"])), (8, 5))
        self.assertEqual(book["trips"][0], {"agent": "okafor", "turn": 10, "origin": "r8",
                                           "destination": "r1", "energy": 1})

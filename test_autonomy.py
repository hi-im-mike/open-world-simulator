from contextlib import closing
import json
import unittest
from unittest.mock import patch

from simulator import autonomy, blob, expeditions, transfers
from simulator.engine import Refused
from simulator.foundry import Foundry
from simulator.live import VillageLive, settle
from simulator.replay import VillageReplay
from simulator.service import Service
from simulator.watch import spectator_frame
from test_blob import Store


WORLD = "millbrook-atlas"


class ChapterTests(unittest.TestCase):
    def setUp(self):
        self.service = Service(":memory:")
        self.addCleanup(self.service.close)
        data = self.service.village_data(WORLD)
        self.roster, self.a = data["roster"], data["shared"]["atlas"]
        self.state = {"energy": expeditions.MAX_ENERGY}
        for p in self.a["people"].values():
            p["completed"] = list(self.a["regions"])
        autonomy.control(self.a, {"type": "open_chapter", "started": 1}, 1)

    def step(self, who, kind, **extra):
        offers = autonomy.choices(self.a, who, self.state["energy"])
        option = next(o for o in offers if o["type"] == kind)
        return autonomy.resolve(self.roster, self.a, self.state, who, {**option, **extra}, self.a["turn"] + 1)

    def propose(self, *steps):
        return self.step("mei", "reflect", draft={"title": "Market nights", "purpose": "Invite neighbors.",
                                                  "partner": "juniper", "steps": list(steps)})

    def test_partner_consent_counteroffer_loan_and_revenue_sharing(self):
        self.propose("hire", "lend", "gather", "admission")
        self.assertEqual(autonomy.choices(self.a, "mei", 3), [])
        self.step("juniper", "counter_plan")
        self.step("mei", "accept_plan")
        for _ in range(4):
            self.state["energy"] = 5
            self.step("mei", "fulfil_plan")
        people = self.a["people"]
        self.assertEqual(people["mei"]["gold"], 106)
        self.assertEqual(people["juniper"]["gold"], 134)
        people["tasha"]["mind"]["remaining"] = 0
        event = self.step("tasha", "visit_venture")
        self.assertEqual(len(transfers.ledger([("tasha", 9, event)], self.a)), 2)
        self.assertEqual(people["tasha"]["gold"], 118)
        self.assertEqual(self.a["ventures"][0]["income"], 2)
        self.assertEqual(autonomy.choices(self.a, "tasha", 3), [])
        self.a["life"]["number"] += 1
        self.step("juniper", "repay_loan")
        self.assertEqual(people["mei"]["gold"], 115)
        self.assertEqual(people["juniper"]["gold"], 127)
        self.assertEqual(sum(p["gold"] for p in people.values()), 480)
        self.assertEqual(people["juniper"]["mind"]["loans"], [])

    def test_loan_cannot_be_repeated_while_the_first_is_outstanding(self):
        for step in ("fulfil_plan", "abandon_plan"):
            self.state["energy"] = 5
            self.propose("lend")
            self.step("juniper", "accept_plan")
            self.step("mei", step)
        self.assertEqual(len(self.a["people"]["juniper"]["mind"]["loans"]), 1)
        self.assertEqual(self.a["people"]["mei"]["gold"], 112)

    def test_refusal_and_stale_or_forged_plans_cannot_take_assets(self):
        for fake in (("free_gold",), ("admission",), ("gather", "gather")):
            with self.assertRaises(Refused):
                self.propose(*fake)
        self.state["energy"] = 5
        self.propose("hire", "gather")
        other = self.a["people"]["mei"]
        accept = autonomy.choices(self.a, "juniper", 3)[0]
        with self.assertRaises(Refused):
            autonomy.resolve(self.roster, self.a, self.state, "okafor", accept, 3)
        self.step("juniper", "decline_plan")
        self.assertEqual(other["mind"]["goals"][0]["status"], "abandoned")
        self.assertEqual(other["gold"], 120)
        with self.assertRaises(Refused):
            autonomy.resolve(self.roster, self.a, self.state, "juniper", accept, 4)

    def test_permissions_and_explicit_owner_approval(self):
        settings = {**autonomy.DEFAULTS, "business": False}
        autonomy.control(self.a, {"type": "set_autonomy", "settings": settings}, 2)
        self.assertNotIn("hire", autonomy.capabilities(self.a, "mei"))
        self.propose("petition")
        self.step("mei", "fulfil_plan")
        self.assertNotIn("wage", self.a)
        review = {"type": "review_rule", "id": self.a["motion"]["id"], "approve": True}
        with self.assertRaises(Refused):
            self.service.act(WORLD, "mei", {"id": "attempt", "version": 0, "action": review})
        autonomy.control(self.a, review, 5)
        self.assertEqual(self.a["wage"], 5)
        with self.assertRaises(Refused):
            autonomy.control(self.a, review, 6)

    @patch("simulator.foundry.HTTPSConnection")
    def test_nano_authors_executable_steps_without_private_messages(self, connect):
        model = Foundry("https://example.openai.azure.com", "nano", "test")
        with closing(VillageLive(self.service, WORLD, select=model)) as live:
            live.data["shared"]["atlas"] = self.a
            live.data["shared"]["whispers"] = {"mei": {"voice": "ghost", "message": "DO NOT COPY"}}
            choices = autonomy.choices(self.a, "mei", 3)
            view = live._view("mei", choices)
            self.assertNotIn("DO NOT COPY", json.dumps(view))
            self.assertIn("Drives", view["task"])
            draft = {"title": "Night market", "purpose": "Celebrate together.", "steps": ["gather", "admission"],
                     "partner": "tasha", "thought": "I dream of a town full of music."}
            response = connect.return_value.getresponse.return_value
            response.status = 200
            response.read.return_value = json.dumps({"choices": [{"finish_reason": "stop", "message": {
                "content": json.dumps(draft)}}]}).encode()
            action, _ = model(view, choices)
            self.assertEqual(action["draft"]["steps"], draft["steps"])
            self.assertEqual(action["thought"], draft["thought"])

    def test_restored_town_can_begin_new_chapters_without_infinite_turns(self):
        store = Store()
        settle(self.service, WORLD, limit=2000)
        start = self.service.turn(WORLD)
        blob.Journal(store).checkpoint(self.service.db)
        with closing(Service(":memory:", blobs=store)) as s, closing(VillageLive(s, WORLD, interval=0)) as live:
            live.status(paused=True)
            live.tick()
            self.assertEqual(s.turn(WORLD), start)
            live.status(paused=False)
            live.tick()
            self.assertEqual(s.turn(WORLD), start + 1)
            settle(s, WORLD, limit=400)
            live.refresh()
            frame = live.read()
            self.assertTrue(frame["settled"])
            self.assertGreater(len(frame["atlas"]["inventions"]), 12)
            for p in frame["atlas"]["people"].values():
                self.assertEqual(len(p["mind"]["goals"]), 3)
                self.assertTrue(p["mind"]["memories"])
            public = spectator_frame(frame)
            self.assertNotIn("started", public["atlas"]["life"])
            self.assertNotIn("configuration", public)
            self.assertEqual(public["atlas"]["life"]["number"], 1)
            self.assertEqual(public["atlas"]["sites"], [])
            edition = frame["atlas"]["sites"][0]
            self.assertEqual(edition["status"], "pending")
            s.act(WORLD, "mei", {"id": "approve", "version": frame["turn"],
                                 "action": {"type": "review_site", "id": edition["id"], "decision": "publish"}},
                  decision="Architect", architect=True)
            live.refresh()
            frame = live.read()
            self.assertEqual(spectator_frame(frame)["atlas"]["sites"], [
                {"id": edition["id"], "author": edition["author"], "agent": edition["agent"],
                 "status": "published", "title": edition["page"]["title"]}])
            live.tick()
            self.assertEqual(s.turn(WORLD), frame["turn"])
            with patch("simulator.live.time", return_value=frame["atlas"]["life"]["started"] + 21600):
                live.tick()
            self.assertEqual(s.turn(WORLD), frame["turn"] + 1)
            a = s.frame(WORLD)["atlas"]
            self.assertEqual(a["life"]["number"], 2)
            self.assertEqual(a, VillageReplay(s.db, WORLD).frame(s.turn(WORLD))["atlas"])
        with closing(Service(":memory:", blobs=store)) as restored:
            self.assertEqual(a, restored.frame(WORLD)["atlas"])

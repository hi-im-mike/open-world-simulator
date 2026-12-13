import json
import unittest
from unittest.mock import patch

from simulator import atlas, expeditions, inventions
from simulator.engine import Refused
from simulator.foundry import Foundry
from simulator.live import settle, village_turn
from simulator.replay import VillageReplay
from simulator.service import Service
from simulator.watch import spectator_frame


WORLD = "millbrook-atlas"


class ProjectTests(unittest.TestCase):
    def setUp(self):
        self.s = Service(":memory:")
        self.addCleanup(self.s.close)

    def act(self, agent, action):
        version = self.s.turn(WORLD)
        return self.s.act(WORLD, agent, {"version": version, "id": str(version), "action": action})

    def advance(self, stage):
        last = None
        for _ in range(300):
            a = self.s.frame(WORLD)["atlas"]
            if a.get("inventions") and a["inventions"][-1]["stage"] == stage:
                return a["inventions"][-1]
            last = village_turn(self.s, WORLD, last)["agent"]
        self.fail(f"Did not reach {stage}")

    def test_handoffs_thoughts_and_public_page_replay(self):
        plan = self.advance("design")
        maker = plan["designer"]
        while self.s.menu(WORLD, maker)[0][0]["type"] != "design_project":
            self.act(maker, self.s.menu(WORLD, maker)[0][0])
        design = self.s.menu(WORLD, maker)[0][0]
        draft = {"title": "The Roaming Lark", "purpose": "Connect our neighbors.", "color": "#43baff",
                 "modules": ["cargo", "banner"]}
        with self.assertRaises(Refused):
            self.act("juniper", design)
        for extra in ({"draft": {**draft, "modules": ["jet"]}}, {"thought": "a" * 141},
                      {"draft": {**draft, "title": "<img>"}}, {"effect": "free gold"}):
            with self.assertRaises(Refused):
                self.act(maker, {**design, **extra})
        thought = "I hope the gulls like this blue."
        event = self.act(maker, {**design, "draft": draft, "thought": thought})
        plan = self.advance("collect")
        self.assertIn("The Roaming Lark", plan["site"]["headline"])
        plan = self.advance("build")
        a = self.s.frame(WORLD)["atlas"]
        self.assertFalse(inventions.needed(plan))
        for c in plan["contributions"]:
            self.assertGreater(c["turn"], plan["site"]["turn"])
            supply = self.s.event(WORLD, c["agent"], c["turn"])["action"]
            with self.assertRaises(Refused):
                self.act(c["agent"], supply)
        self.assertNotIn("collected", plan)
        plan = self.advance("complete")
        f = self.s.frame(WORLD)
        public = spectator_frame(f)
        obj = public["objects"][plan["object"]]
        self.assertEqual(obj["name"], draft["title"])
        self.assertEqual(obj["creator"], maker)
        self.assertEqual(public["atlas"]["inventions"][-1], plan)
        self.assertEqual(public["atlas"]["people"][maker]["thought"], {"turn": event["version"], "text": thought})
        self.assertEqual(public["atlas"]["landmarks"]["place:pantry"]["turn"], plan["collected"])
        self.assertNotEqual(public["atlas"]["landmarks"]["place:pantry"], a["landmarks"]["place:pantry"])
        self.assertNotIn("draft", json.dumps(public["journal"]))
        replay = VillageReplay(self.s.db, WORLD)
        self.assertEqual(replay.frame(f["turn"])["atlas"], f["atlas"])
        self.assertNotIn("thought", replay.frame(event["version"] - 1)["atlas"]["people"][maker])

    def test_functional_landmarks(self):
        settle(self.s, WORLD, limit=700)
        a = self.s.frame(WORLD)["atlas"]
        complete = {p["kind"]: p for p in a["inventions"] if p["stage"] == "complete"}
        ferry = complete["ferry"]
        a["weather"] = "Rain"
        self.assertIn(ferry["target"], expeditions.neighbors(a, ferry["region"]))
        self.assertEqual(expeditions.travel_cost(a, ferry["target"], ferry["region"]), 1)
        grove = a["regions"][complete["mill"]["region"]]["deposits"]["pine"]
        grove["stock"] = 0
        atlas.tick(a, 720, "mei")
        self.assertEqual(grove["stock"], 4)
        seller = a["people"]["mei"]
        seller.update(region=complete["exchange"]["region"], inventory={"pine": 1}, listed=[])
        options = expeditions.trading(a, seller, "mei")
        sale = next(o for o in options if o["type"] == "trade")
        self.assertEqual(sale["price"], a["materials"]["pine"]["price"] + 2)
        a["treasury"] = sale["price"] - 1
        self.assertFalse(any(o["type"] == "trade" for o in expeditions.trading(a, seller, "mei")))

    def test_expiry_refunds_exact_lots(self):
        self.advance("build")
        data = self.s.village_data(WORLD)
        a = data["shared"]["atlas"]
        plan = inventions.active(a)
        a["turn"] = plan["deadline"]
        before = {key: sum(p["inventory"].get(key, 0) for p in a["people"].values()) for key in plan["requires"]}
        actor = next(k for k, p in a["people"].items()
                     if not p["petition"] and not p["offer"] and data["states"][k]["energy"])
        move = inventions.agenda(a, data["roster"], actor, data["states"][actor]["energy"])[0]
        inventions.resolve(data["roster"], data["shared"], data["states"], actor, move, a["turn"] + 1)
        self.assertEqual(plan["stage"], "expired")
        for key, qty in plan["requires"].items():
            self.assertEqual(sum(len(p.get("lots", {}).get(key, [])) for p in a["people"].values()), before[key] + qty)

    @patch("simulator.foundry.HTTPSConnection")
    def test_foundry_authors_bounded_copy_and_public_voice(self, connect):
        model = Foundry("https://example.openai.azure.com", "atlas-decisions", "test")
        view = dict.fromkeys(("name", "role", "goal", "location", "energy", "task"), "atlas")
        view["labels"] = ["Publish a supply page"]
        action = {"type": "publish_project", "project": 51}
        response = connect.return_value.getresponse.return_value
        response.status = 200
        draft = {"headline": "Help our harbor", "body": "Send pine!"}
        for payload in (draft, {**draft, "body": "x" * 201}, {**draft, "price": 9}):
            response.read.return_value = json.dumps({"choices": [{"finish_reason": "stop", "message": {
                "content": json.dumps({**payload, "thought": "I miss the sea."})}}]}).encode()
            result, _ = model(view, [action])
            self.assertEqual(result, {**action, "draft": draft, "thought": "I miss the sea."} if payload == draft else None)

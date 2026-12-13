import json
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from http.client import HTTPConnection
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from time import monotonic
import unittest

from simulator import designs
from simulator.engine import Refused
from simulator.live import VillageLive, settle, village_turn
from simulator.replay import VillageReplay
from simulator.service import Service
from simulator.watch import WatchServer


WORLD = "millbrook-atlas"


class AtlasTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.db = Path(tmp.name) / "world.sqlite3"
        self.s = Service(self.db)
        self.addCleanup(self.s.close)

    def act(self, agent, action=None, architect=False):
        version = self.s.turn(WORLD)
        command = {"version": version, "id": f"move-{version}",
                   "action": action if action is not None else self.s.menu(WORLD, agent)[0][0]}
        return self.s.act(WORLD, agent, command, architect=architect)

    def until(self, agent, kind):
        for _ in range(30):
            choice = self.s.menu(WORLD, agent)[0][0]
            if choice["type"] == kind:
                return choice
            self.act(agent, choice)
        self.fail(f"No {kind} for {agent}")

    def test_fog_routes_and_late_arrival(self):
        first = self.s.snapshot(WORLD, "juniper")
        self.assertNotIn("Celestial Glass", json.dumps(first))
        self.assertEqual(first["expedition"]["materials"], {})
        self.assertEqual(len(first["available"]), 4)
        self.assertNotIn("r23", {c["target"] for c in first["available"]})
        with self.assertRaises(Refused):
            self.act("juniper", {"type": "explore_region", "target": "r23", "energy": 1})
        self.act("juniper")
        self.act("juniper")
        self.act("juniper")
        self.assertTrue(self.s.snapshot(WORLD, "juniper")["expedition"]["materials"])
        self.assertFalse(self.s.snapshot(WORLD, "mei")["expedition"]["materials"])
        profile = {**self.s.pack(WORLD)["agents"]["mei"], "name": "Quinn"}
        self.s.join(WORLD, "quinn", profile)
        replay = VillageReplay(self.s.db, WORLD)
        self.assertNotIn("quinn", replay.frame(3)["atlas"]["people"])
        self.assertEqual(replay.frame(4)["atlas"], self.s.frame(WORLD)["atlas"])
        self.assertEqual(self.s.snapshot(WORLD, "quinn")["expedition"]["gold"], 120)

    def test_competing_offers_never_overdraw_or_duplicate(self):
        self.act("mei", {"type": "seed_material", "region": "home", "name": "Star", "quantity": 1,
                         "price": 95, "color": "#abcd12"}, True)
        purchase = self.until("mei", "harvest_resource")
        second = self.until("okafor", "harvest_resource")
        self.assertEqual(purchase["material"], "gift-1")
        turn = self.s.turn(WORLD)
        for change in ({"quantity": True}, {"quantity": 2}, {"cost": -1}, {"color": "#000000"}):
            with self.assertRaises(Refused):
                self.act("mei", {**purchase, **change})
        self.assertEqual(turn, self.s.turn(WORLD))
        command = {"version": turn, "id": "once", "action": purchase}
        event = self.s.act(WORLD, "mei", command)
        self.assertEqual(self.s.act(WORLD, "mei", command), event)
        with self.assertRaises(Refused):
            self.act("okafor", second)
        a = self.s.frame(WORLD)["atlas"]
        self.assertEqual(a["regions"]["home"]["deposits"]["gift-1"]["stock"], 0)
        self.assertEqual(a["people"]["mei"]["gold"], 120 - purchase["cost"])
        self.assertGreater(a["materials"]["gift-1"]["price"], 95)

    def test_answer_replaces_offer_and_drives_actual_craft(self):
        old = self.until("okafor", "harvest_resource")
        answer = {"type": "answer", "agent": "okafor", "quantity": 2, "cost": 3,
                  "color": "#22eebb", "message": "Light the way."}
        with self.assertRaises(Refused):
            self.act("okafor", answer)
        self.act("okafor", answer, True)
        with self.assertRaises(Refused):
            self.act("okafor", old)
        self.act("okafor")
        self.assertEqual(self.act("okafor")["action"]["type"], "craft")
        frame = self.s.frame(WORLD, "okafor")
        obj = frame["objects"]["o1"]
        self.assertEqual(obj["mesh"], designs.digest(obj["design"]))
        self.assertIn("#22eebb", [p["color"] for p in obj["design"]["parts"]])
        self.assertEqual(frame["atlas"]["people"]["okafor"]["inventory"]["copper"], 0)
        self.assertEqual(frame["atlas"]["people"]["okafor"]["gold"], 114)
        self.assertFalse(any(e.get("architect") for e in frame["journal"]))
        with closing(Service(self.db)) as reopened:
            replay = VillageReplay(reopened.db, WORLD)
            self.assertEqual(replay.frame(frame["turn"])["atlas"], frame["atlas"])
            self.assertEqual(replay.frame(frame["turn"])["objects"], frame["objects"])
            self.assertFalse(replay.frame(frame["turn"] - 1)["objects"])

    def test_counter_is_bounded_and_offer_expires(self):
        self.until("mei", "harvest_resource")
        counter = next(c for c in self.s.menu(WORLD, "mei")[0] if c["type"] == "counter")
        self.act("mei", counter)
        self.assertNotIn("counter", [c["type"] for c in self.s.menu(WORLD, "mei")[0]])
        old = self.s.menu(WORLD, "mei")[0][0]
        for _ in range(24):
            self.act("juniper")
        self.assertIsNone(self.s.snapshot(WORLD, "mei")["expedition"]["offer"])
        with self.assertRaises(Refused):
            self.act("mei", old)

    def test_interventions_and_replay(self):
        block = {"type": "block", "region": "r1", "x": 0, "z": 1, "color": "#cd5511"}
        for action in ({**block, "x": -5}, {**block, "z": False}, {**block, "color": "no"},
                       {"type": "speed", "value": True}, {"type": "weather", "value": 1}):
            with self.assertRaises(Refused):
                self.act("juniper", action, True)
        self.assertEqual(self.s.turn(WORLD), 0)
        for action in (block, {**block, "color": None}, {"type": "weather", "value": "Snow"},
                       {"type": "terraform", "region": "r1", "biome": "desert"},
                       {"type": "found", "region": "r1", "color": "#993377", "name": "West Port"}):
            self.act("juniper", action, True)
        replay = VillageReplay(self.s.db, WORLD)
        self.assertEqual(replay.frame(1)["atlas"]["regions"]["r1"]["blocks"]["0,1"], ["#cd5511"])
        self.assertEqual(replay.frame(2)["atlas"]["regions"]["r1"]["blocks"], {})
        self.assertEqual(replay.frame(5)["atlas"]["regions"]["r1"]["settlement"]["name"], "West Port")
        self.assertEqual(replay.frame(5)["atlas"], self.s.frame(WORLD)["atlas"])

    def test_world_tour_is_finite_and_conserves_gold(self):
        events = settle(self.s, WORLD, limit=2000)
        self.assertIsNone(village_turn(self.s, WORLD))
        counts = Counter(e["action"]["type"] for e in events)
        for kind in ("craft", "place_block", "establish_settlement", "list_goods", "trade", "share_discovery"):
            self.assertGreater(counts[kind], 0)
        self.assertTrue(any("order" in e["action"] for e in events))
        # Makers must still be able to fund projects late in the expedition.
        self.assertTrue(any(e["action"]["type"] == "craft" for e in events[len(events) // 2:]))
        self.assertTrue(any(e["action"].get("material") == "glass" and e["action"]["type"] == "harvest_resource"
                            for e in events))
        frame = self.s.frame(WORLD)
        a = frame["atlas"]
        self.assertTrue(frame["settled"])
        gifts = sum(w["gold"] for w in a["containers"]["feature:well"])
        self.assertEqual(sum(p["gold"] for p in a["people"].values()) + a["treasury"] + gifts, 30480)
        for p in a["people"].values():
            self.assertEqual(set(p["completed"]), set(a["regions"]))
            self.assertGreaterEqual(p["gold"], 0)
            for key, amount in p["inventory"].items():
                self.assertEqual(amount, len(p["lots"][key]))
        for r in a["regions"].values():
            for vein in r["deposits"].values():
                self.assertTrue(0 <= vein["stock"] <= vein["capacity"])
        replay = VillageReplay(self.s.db, WORLD)
        self.assertEqual(replay.frame(len(events))["atlas"], a)
        self.assertFalse(replay.frame(100)["settled"])
        self.act("juniper", {"type": "seed_material", "region": "home", "name": "Star", "quantity": 1,
                             "price": 95, "color": "#abcd12"}, True)
        self.assertIsNotNone(village_turn(self.s, WORLD))

    def test_council_and_agent_have_distinct_local_decision_contexts(self):
        self.until("mei", "decree")
        live = VillageLive(self.s, WORLD)
        self.addCleanup(live.close)
        council = live._view("mei", self.s.menu(WORLD, "mei")[0])
        self.assertEqual(council["name"], "Aurum")
        self.assertEqual(council["role"], "Council")
        self.assertEqual(len(council["labels"]), 2)
        self.until("mei", "harvest_resource")
        live.refresh()
        explorer = live._view("mei", self.s.menu(WORLD, "mei")[0])
        self.assertEqual(explorer["name"], "Mei")
        self.assertIn("Offer:", explorer["task"])
        for context in (council, explorer):
            self.assertNotIn("Celestial Glass", json.dumps(context))

    def test_pause_on_offer_stops_before_acceptance_even_at_zero_interval(self):
        self.until("mei", "decree")
        live = VillageLive(self.s, WORLD, interval=0, select=lambda *args, **kwargs: (0, "test"))
        self.addCleanup(live.close)
        live.status(pause_on_offer=True)
        deadline = monotonic() + 3
        while not live.paused and monotonic() < deadline:
            live.tick()
        self.assertTrue(live.paused)
        self.assertIsNotNone(live.read()["atlas"]["people"]["mei"]["offer"])
        turn = live.read()["turn"]
        live.tick()
        self.assertEqual(live.read()["turn"], turn)
        live.status(paused=False, pause_on_offer=False)
        self.assertFalse(live.read()["pauseOnOffer"])

    def test_spectators_read_agent_journals_but_not_owner_frames(self):
        for agent in ("juniper", "mei"):
            self.act(agent)
        live = VillageLive(self.s, WORLD)
        self.addCleanup(live.close)
        owner = live.read("mei")
        with WatchServer(VillageReplay(self.s.db, WORLD), 0, live=live) as server:
            worker = Thread(target=server.serve_forever, daemon=True)
            worker.start()

            def get(path, method="GET"):
                with closing(HTTPConnection(*server.server_address, timeout=5)) as client:
                    client.request(method, path)
                    response = client.getresponse()
                    return response.status, response.read()

            try:
                self.assertIn(b"data-spectator", get("/spectator")[1])
                self.assertNotIn(b"data-spectator", get("/")[1])
                for agent in ("juniper", "mei"):
                    status, body = get("/spectator/live?agent=" + agent)
                    self.assertEqual(status, 200)
                    frame = json.loads(body)
                    self.assertEqual(frame["agent"], agent)
                    self.assertEqual(frame["journal"][0]["text"], live.read(agent)["journal"][0]["text"])
                    self.assertEqual(set(frame["journal"][0]["action"]), {"type"})
                    self.assertNotIn("id", frame["journal"][0])
                    self.assertFalse({"inbox", "messages", "moments", "site", "pauseOnOffer", "model"} & frame.keys())
                    person = frame["atlas"]["people"][agent]
                    self.assertTrue({"inventory", "gold", "friends", "known"} <= person.keys())
                    self.assertNotIn("offer", person)
                    self.assertEqual(frame["atlas"]["regions"]["r23"]["deposits"], {})
                self.assertEqual(get("/spectator/live", "POST")[0], 404)
                self.assertTrue(owner["atlas"]["regions"]["r23"]["deposits"])
                self.assertEqual(live.read("mei"), owner)
            finally:
                server.shutdown()
                worker.join()

    def test_public_controller_only_accepts_the_configured_https_origin(self):
        origin = "https://world.mikegulik.com"
        live = VillageLive(self.s, WORLD, interval=12)
        self.addCleanup(live.close)
        replay = VillageReplay(self.s.db, WORLD)
        with self.assertRaises(ValueError):
            WatchServer(replay, 0, live=live, origin="http://world.mikegulik.com")
        with WatchServer(replay, 0, live=live, origin=origin) as server:
            worker = Thread(target=server.serve_forever, daemon=True)
            worker.start()
            try:
                for source, expected in (("http://viewer", 403), ("https://other.example", 403), (origin, 200)):
                    with closing(HTTPConnection(*server.server_address, timeout=5)) as client:
                        client.request("POST", "/live/pause", headers={
                            "Origin": source, "Host": "viewer", "X-Simulator": "live", "X-Forwarded-Proto": "https",
                        })
                        self.assertEqual(client.getresponse().status, expected)
                self.assertTrue(live.paused)
            finally:
                server.shutdown()
                worker.join()

    def test_live_controller_uses_owner_thread_and_honors_pause_and_version(self):
        live = VillageLive(self.s, WORLD, interval=12)
        self.addCleanup(live.close)
        live.status(paused=True)
        with WatchServer(VillageReplay(self.s.db, WORLD), 0, live=live) as server:
            worker = Thread(target=server.serve_forever, daemon=True)
            worker.start()

            def request(path, body=None, origin=None):
                with closing(HTTPConnection(*server.server_address, timeout=5)) as client:
                    headers = {"Origin": origin or f"http://127.0.0.1:{server.server_port}",
                               "Content-Type": "application/json", "X-Simulator": "live"}
                    client.request("POST" if body else "GET", path, json.dumps(body) if body else None, headers)
                    response = client.getresponse()
                    return response.status, response.read()

            try:
                self.assertIn(b"atlas.js", request("/")[1])
                self.assertLess(len(request("/replay/0")[1]), 65536)
                command = {"version": 0, "action": {"type": "speed", "value": 12}}
                url = "/live/architect"
                self.assertEqual(request(url, command, "https://example.com")[0], 403)
                with ThreadPoolExecutor(1) as pool:
                    for expected in (200, 409):
                        pending = pool.submit(request, url, command)
                        deadline = monotonic() + 3
                        while not pending.done() and monotonic() < deadline:
                            live.tick()
                            try:
                                pending.result(.01)
                            except TimeoutError:
                                pass
                        self.assertEqual(pending.result()[0], expected)
                self.assertEqual(live.interval, 1)
                self.assertEqual(live.read()["turn"], 1)
                self.assertTrue(live.read()["paused"])
            finally:
                server.shutdown()
                worker.join()

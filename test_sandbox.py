from collections import Counter
from contextlib import closing
from copy import deepcopy
from unittest import TestCase
from unittest.mock import patch

from simulator import autonomy, blueprints, civic_apps, expeditions, sandbox, townsfolk, works
from simulator.engine import Refused
from simulator.live import VillageLive, village_turn
from simulator.replay import VillageReplay
from simulator.service import Service
from simulator.watch import spectator_frame
from test_missions import NORM, WORLD


def act(s, action, agent="juniper", source="Architect"):
    t = s.turn(WORLD)
    return s.act(WORLD, agent, {"version": t, "id": f"setup-{t}", "action": action},
                 decision=source, architect=source != "Rules")


def setup(s, norm=NORM):
    s.join(WORLD, "norm", norm)
    act(s, {"type": "start_missions"})
    act(s, {"type": "start_sandbox"})


def advance(s, steps):
    """Replay live watch boundaries or advance one passive interval if everyone is idle."""
    last = None
    for _ in range(steps):
        t = s.village_data(WORLD, history=0)["shared"]["atlas"]["town"]
        if t["clock"] - t["watchStart"] < 144 and (e := village_turn(s, WORLD, last)):
            last = e["agent"]
            yield e
        else:
            yield act(s, {"type": "town_watch", "watch": t["watch"] + 1}, source="Chronos")


class SandboxTests(TestCase):
    def setUp(self):
        self.s = Service(":memory:")
        self.addCleanup(self.s.close)
        setup(self.s)
        data = self.s.village_data(WORLD)
        self.a = data["shared"]["atlas"]
        self.t = self.a["town"]
        self.roster = data["roster"]

    def test_rules_clock_first_delivery_and_idempotent_credit(self):
        a = self.a
        choice = sandbox.choices(a, "mei", 5)[0]
        e = act(self.s, choice, "mei", "Rules")
        self.assertIn("Claimed", e["text"])
        with self.assertRaises(Refused):
            act(self.s, choice, "juniper", "Rules")
        self.assertEqual(self.s.frame(WORLD)["atlas"]["town"]["stats"]["served"], 0)
        for _ in range(6):
            a = self.s.frame(WORLD)["atlas"]
            if a["town"]["stats"]["served"]:
                break
            move = sandbox.choices(a, "mei", self.s.frame(WORLD, "mei")["energy"])[0]
            receipt = act(self.s, move, "mei", "Rules")
        self.assertEqual(a["town"]["stats"]["served"], 1)
        self.assertEqual(a["town"]["history"][0]["gain"], 65)
        self.assertGreater(townsfolk.wellbeing(a["town"])["score"], townsfolk.wellbeing(self.t)["score"])
        self.assertGreater(a["town"]["stats"]["hours"], 0)
        with self.assertRaises(Refused):
            act(self.s, receipt["action"], "mei", "Rules")
        act(self.s, {"type": "town_watch", "watch": 1}, source="Chronos")
        self.assertEqual(self.s.frame(WORLD)["atlas"]["town"]["history"][0]["rating"], 5)

    def test_permissions_projection_and_fallback(self):
        public = spectator_frame(self.s.frame(WORLD))["town"]
        self.assertNotIn("settings", public)
        self.assertNotIn("requests", public)
        self.assertNotIn("network", public)
        self.assertEqual(public["apps"], {})
        review = {"type": "publish_app", "app": "board", "version": "mei-board-v1", "publish": True}
        with self.assertRaises(Refused):
            act(self.s, review, source="Rules")
        with self.assertRaises(Refused):
            act(self.s, {**review, "version": "unreviewed"})
        act(self.s, review)
        self.assertIn("requests", spectator_frame(self.s.frame(WORLD))["town"])
        act(self.s, {**review, "publish": False})
        self.assertNotIn("requests", spectator_frame(self.s.frame(WORLD))["town"])
        act(self.s, {"type": "publish_app", "app": "routes", "version": "okafor-routes-v1", "publish": True})
        self.assertIn("network", spectator_frame(self.s.frame(WORLD))["town"])
        act(self.s, {"type": "set_town", "feature": "sandbox", "enabled": False})
        self.assertFalse(sandbox.choices(self.s.frame(WORLD)["atlas"], "juniper", 5))
        with self.assertRaises(Refused):
            act(self.s, {"type": "town_watch", "watch": 1}, source="Chronos")

    def test_no_catch_up_and_no_clock_during_pause(self):
        with patch("simulator.live.monotonic", return_value=100) as clock, closing(VillageLive(self.s, WORLD)) as live:
            live.status(paused=True)
            clock.return_value += 90000
            live.tick()
            live.status(paused=False)
            clock.return_value += townsfolk.INTERVAL * 10
            live.tick()
            self.assertEqual(live.read()["town"]["watch"], 1)
            live.tick()
            self.assertEqual(live.read()["town"]["watch"], 1)
        with self.assertRaises(Refused):
            act(self.s, {"type": "town_watch", "watch": 2})

    def test_idle_steward_can_prevent_shortages_without_fake_work_or_rewards(self):
        a, t = self.a, self.t
        t["requests"].clear()
        for person in t["folk"].values():
            person["scores"] = dict.fromkeys(townsfolk.NEEDS, 100)
        self.assertFalse(sandbox.review(a, "juniper", 5))
        for p in a["people"].values():
            p["completed"] = list(a["regions"])
        t["folk"]["Bea"]["scores"]["food"] = 51
        steward = sorted(a["people"])[0]
        action, = sandbox.review(a, steward, 5)
        self.assertFalse(sandbox.review(a, steward, 0))
        t["settings"]["board"] = False
        self.assertFalse(sandbox.review(a, steward, 5))
        t["settings"]["board"] = True
        # An exchange can cover this forecast; its simulated use must not count.
        a["inventions"] = [dict(id=1, stage="complete", region="home", kind="exchange", gain=10,
                                need="food", uses=0, benefit=0, ratings=[])]
        before = deepcopy(a)
        self.assertEqual(townsfolk.anticipate(a), 0)
        self.assertEqual(a, before)
        a["inventions"] = []
        sandbox.resolve(self.roster, a, {"energy": 5}, steward, action, 5)
        row, = t["requests"]
        self.assertEqual((row["person"], row["need"], row["due"]), ("Bea", "food", 2))
        self.assertEqual(t["folk"], before["town"]["folk"])
        self.assertEqual(t["stats"]["served"], 0)
        self.assertEqual(t["watch"], 0)
        t["requests"].clear()
        with self.assertRaises(Refused):
            sandbox.resolve(self.roster, a, {"energy": 5}, steward, action, 6)

    def test_idle_countdown_is_live_only_and_stops_on_pause(self):
        with closing(VillageLive(self.s, WORLD)) as live:
            live.pub["settled"] = True
            live.town_elapsed = 30
            self.assertEqual(spectator_frame(live.read())["watchIn"], townsfolk.INTERVAL - 30)
            live.status(paused=True)
            self.assertNotIn("watchIn", spectator_frame(live.read()))
            self.assertNotIn("watchIn", spectator_frame(self.s.frame(WORLD)))

    def organize(self):
        self.a["life"] = {"number": 1}
        self.t["requests"].clear()
        for f in self.t["folk"].values():
            f["scores"] = dict.fromkeys(townsfolk.NEEDS, 100)
        choice = {"type": "organize_supply"}
        sandbox.resolve(self.roster, self.a, {"energy": 5}, "mei", choice, 4)
        with self.assertRaises(Refused):
            sandbox.resolve(self.roster, self.a, {"energy": 5}, "mei", choice, 5)

    def test_two_deficits_unlock_finite_stock_and_forecasts_cannot_spend_it(self):
        a, t = self.a, self.t
        self.organize()
        pine = a["regions"]["home"]["deposits"]["pine"]
        pine["stock"] = 12
        t["watch"] = 16
        t["history"] = [dict(region="home", need=need, finished=w)
                        for need in ("food", "warmth") for w in (0, 15)]
        townsfolk.provision(a)
        self.assertFalse(t["depots"])  # watch zero is no longer evidence
        t["history"].extend(dict(region="home", need=need, finished=16) for need in ("food", "warmth"))
        townsfolk.provision(a)
        self.assertEqual((pine["stock"], t["meals"]), (6, 6))
        self.assertEqual([d["stock"] for d in t["depots"]], [2, 2])
        for name in ("Dev", "Iris"):
            t["folk"][name]["scores"]["food"] = 50
        before = deepcopy(a)
        self.assertEqual(townsfolk.anticipate(a), 0)
        self.assertEqual(a, before)
        t["requests"].append({"person": "Iris", "need": "food"})
        townsfolk.distribute(t)
        self.assertEqual(t["folk"]["Iris"]["scores"]["food"], 50)
        self.assertEqual(t["folk"]["Dev"]["scores"]["food"], 82)
        self.assertEqual(t["depots"][0]["stock"], 1)
        self.assertEqual(t["stats"]["served"], 0)
        t["settings"]["routes"] = False
        before = deepcopy(a)
        townsfolk.provision(a)
        townsfolk.distribute(t)
        self.assertEqual(a, before)

    def test_quiet_watch_skips_empty_steward_trip(self):
        self.organize()
        for p in self.a["people"].values():
            p["completed"] = list(self.a["regions"])
        townsfolk.advance(self.a)
        self.assertFalse(self.t["requests"])
        self.assertFalse(sandbox.review(self.a, sorted(self.a["people"])[1], 5))

    def test_chain_adjacent_job_with_local_stock_without_returning_home(self):
        a, t = self.a, self.t
        self.organize()
        for r in a["regions"].values():
            r["discovered"] = 1
        here, dest = next((x, y) for x, y in a["routes"] if "home" not in (x, y))
        a["people"]["mei"].update(region=here, completed=list(a["regions"]))
        t["folk"]["Bea"]["home"] = here
        t["folk"]["Dev"]["home"] = dest
        t["folk"]["Bea"]["scores"]["company"] = t["folk"]["Dev"]["scores"]["food"] = 30
        townsfolk.post(t)
        t["depots"].append({"region": dest, "need": "food", "stock": 1})
        state = {"energy": 5}
        for turn in range(5, 20):
            options = sandbox.choices(a, "mei", state["energy"])
            choice = options[0]
            if turn == 5:
                choice = next(o for o in options if o.get("id") == t["requests"][0]["id"])
            sandbox.resolve(self.roster, a, state, "mei", choice, turn)
            self.assertNotEqual(a["people"]["mei"]["region"], "home")
            if not t["requests"]:
                break
        self.assertEqual((t["stats"]["served"], t["chained"], t["depots"][0]["stock"]), (2, 1, 0))

    def test_season_rating_only_credits_watches_that_needed_the_delivery(self):
        self.organize()
        t = self.t
        t["history"] = [dict(person="Dev", need="food", gain=gain, observed=0,
                             prevented=0, posted=0, finished=0, due=0) for gain in (40, 65)]
        for i, score in enumerate((95, 90, 85, 80)):
            t["watch"] = i + 1
            t["folk"]["Dev"]["scores"]["food"] = score
            self.assertIsNone(townsfolk.service(t)["stars"])
            townsfolk.follow_up(t)
        self.assertEqual([r["rating"] for r in t["history"]], [2, 5])
        self.assertEqual(townsfolk.service(t)["stars"], 3.5)

    def test_different_title_and_order_do_not_change_venue_outcome(self):
        self.organize()
        plan = dict(title="First", purpose="Open a paid venue.", steps=["gather", "admission"], partner="mei")
        options, partners = ["study", "gather", "admission"], ["mei", "norm"]
        recent = [autonomy.outcome(plan)]
        copy = dict(plan, title="New", steps=["study", "admission", "gather"])
        with self.assertRaises(Refused):
            autonomy.validate_plan(copy, options, partners, recent)
        autonomy.validate_plan(dict(copy, partner="norm"), options, partners, recent)
        autonomy.validate_plan(dict(copy, steps=["study"]), options, partners, recent)

    def test_traffic_expires_without_rewriting_lifetime_usage(self):
        a, t = self.a, self.t
        self.organize()
        a["turn"] = 90
        t["traffic"]["home:r7"] = 99
        self.assertFalse(works.proposals(a, self.roster, "mei"))
        for _ in range(3):
            works.travel(a, "mei", "home", "r7", {"text": ""})
        self.assertIn("last 8 watches", works.proposals(a, self.roster, "mei")[0]["reason"])
        t["watch"] += 8
        works.trim_traffic(t)
        self.assertFalse(works.proposals(a, self.roster, "mei"))
        self.assertEqual(t["traffic"]["home:r7"], 102)

    def test_real_cost_route_revalidation_and_storm(self):
        a = self.a
        for r in a["regions"].values():
            r["discovered"] = 1
        a["weather"] = "Rain"
        origin = next(k for k, r in a["regions"].items() if r["name"] == "Pearl Heights")
        self.assertEqual(civic_apps.compare(sandbox.graph(a), origin, ["home"])["efficient"]["energy"], 7)
        # The saved Pearl Reach → Amber Reach crossing was a ferry, not seed terrain.
        a["routes"].append(["r8", "r11"])
        a["inventions"] = [dict(kind="ferry", region="r8", target="r11", stage="complete", id=2)]
        routes = civic_apps.compare(sandbox.graph(a), origin, ["home"])
        self.assertEqual([routes[k]["energy"] for k in ("direct", "efficient")], [9, 6])
        p = a["people"]["mei"]
        p.update(region=origin, completed=list(a["regions"]))
        state = {"energy": 5}
        sandbox.resolve(self.roster, a, state, "mei", sandbox.choices(a, "mei", 5)[0], 4)
        pick = sandbox.choices(a, "mei", 4)[0]
        self.assertEqual(pick["type"], "choose_route")
        sandbox.resolve(self.roster, a, state, "mei", pick, 5)
        move = sandbox.choices(a, "mei", 3)[0]
        self.assertEqual(move["type"], "travel_delivery")
        self.assertIn(move["target"], expeditions.neighbors(a, origin))
        cost = works.duration(a, origin, move["target"])[0]
        self.t["storm"] = True
        self.assertGreater(works.duration(a, origin, move["target"])[0], cost)
        with self.assertRaises(Refused):
            sandbox.resolve(self.roster, a, state, "mei", move, 6)
        for _ in range(3):
            sandbox.watch(a, 7)
        row = sandbox.request(self.t, pick["id"])
        self.assertIsNone(row["lead"])
        self.assertEqual(row["attempts"], 1)

    def test_at_most_three_justified_projects_and_real_savings(self):
        a = self.a
        a["turn"] = 30
        offers = works.proposals(a, self.roster, "juniper")
        self.assertTrue(1 <= len(offers) <= 3)
        for o in offers:
            self.assertTrue(o["reason"] and o["wood"] and (o["estimate"] or o["gain"]))
        for f in self.t["folk"].values():
            f["scores"] = dict.fromkeys(townsfolk.NEEDS, 100)
        self.assertEqual(works.proposals(a, self.roster, "mei"), [])
        for kind in works.WOOD:
            design = blueprints.design(dict(kind=kind, title=kind, modules=[], color="#127465", contributions=[]))
            self.assertTrue(design["size"])
        for kind in works.HOURS:
            a["inventions"] = [dict(id=7, stage="complete", region="r7", target="home", kind=kind,
                                     saved=0, uses=0)]
            receipt = {"text": ""}
            works.travel(a, "mei", "home", "r7", receipt)
            self.assertGreater(receipt["savedHours"], 0)
            self.assertEqual(receipt["hours"] + receipt["savedHours"], 3)
            self.assertEqual(a["inventions"][0]["saved"], receipt["savedHours"])

    def test_complete_seasons_independent_agendas_replay_and_bounded_state(self):
        events = list(advance(self.s, 3200))
        a = self.s.frame(WORLD)["atlas"]
        t = a["town"]
        types = Counter(e["action"]["type"] for e in events)
        self.assertTrue(all(len(p["completed"]) == 24 for p in a["people"].values()))
        self.assertGreater(t["watch"], 16)
        self.assertGreater(t["stats"]["served"], 20)
        self.assertGreater(t["stats"]["storms"], 0)
        self.assertGreater(t["stats"]["saved"], 0)
        self.assertGreater(types["choose_route"], 0)
        self.assertGreater(types["test_trial"], 0)
        self.assertGreater(types["reflect"], 15)
        self.assertEqual(types["organize_supply"], 1)
        self.assertEqual(types["open_chapter"], 0)
        self.assertFalse(autonomy.due(a, 99999999))
        self.assertLessEqual(len(t["history"]), 96)
        self.assertLessEqual(len(t["requests"]), len(t["folk"]) * 5)
        self.assertEqual(t["stats"]["served"], sum(g["served"] for g in t["agendas"].values()))
        self.assertTrue(any(r.get("asset") for r in t["history"]))
        landmarks = [p for p in works.built(a) if p["kind"] in works.LANDMARKS]
        self.assertTrue(any(p["ratings"] and p["benefit"] for p in landmarks))
        for plan in landmarks:
            self.assertGreaterEqual(plan["finishedAt"] - plan["startedAt"], 144)
            self.assertGreaterEqual(len({c["agent"] for c in plan["contributions"]}), 2)
        self.assertEqual(VillageReplay(self.s.db, WORLD).frame(self.s.turn(WORLD))["atlas"], a)

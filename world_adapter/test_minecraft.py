from http.client import HTTPConnection
import json
from concurrent.futures import ThreadPoolExecutor
from threading import Event, Thread
import unittest
from unittest.mock import patch

from simulator import budget, foundry, live, missions, watch
from simulator.engine import Refused
from simulator.service import Service
from test_blob import Store

from . import allowance, experience, minecraft


WORLD = "12345678-1234-1234-1234-123456789abc"


class PaperTests(unittest.TestCase):
    def setUp(self):
        self.store = Store()
        self.store.put(budget.KEY, budget.encode(budget.month(), 0))
        self.service = Service(":memory:")
        self.addCleanup(self.service.close)
        roster = self.service.roster(missions.WORLD)[0]
        with self.assertRaises(ValueError):
            minecraft.prepare(self.store, WORLD, roster, 0)  # no invented Norm
        self.service.join(missions.WORLD, "norm", dict(roster["mei"], name="Norm", role="Entertainer"))
        self.roster = self.service.roster(missions.WORLD)[0]
        minecraft.prepare(self.store, WORLD, self.roster, 0)
        model = foundry.Foundry("https://example.openai.azure.com", "gpt-5.4-nano", "fake",
                                meter=budget.MonthlyBudget(self.store, "100"))
        self.live = live.VillageLive(self.service, missions.WORLD, select=model)
        self.addCleanup(self.live.close)
        self.now = 1
        self.env = self.restart()
        self.assertTrue(self.env.controls()["paused"])
        self.env.controls({"action": "resume"})
        self.env.controls({"action": "model-on"})
        self.views = []
        self.want = "Scout"
        connect = patch("simulator.foundry.HTTPSConnection")
        self.addCleanup(connect.stop)
        self.http = connect.start().return_value
        self.http.request.side_effect = self.choose
        self.http.getresponse.return_value.status = 200

    def restart(self):
        return minecraft.Minecraft(self.live, self.store, WORLD, clock=lambda: self.now)

    def choose(self, method, path, body, headers):
        view = json.loads(json.loads(body)["messages"][1]["content"])
        self.views.append(view)
        index = next((i for i, label in enumerate(view["labels"]) if label.startswith(self.want)), 0)
        self.http.getresponse.return_value.read.return_value = json.dumps({
            "choices": [{"finish_reason": "stop", "message": {"content": json.dumps({"choice": index})}}],
            "usage": {"prompt_tokens": 1200, "completion_tokens": 128},
        }).encode()

    def request(self, actor="juniper", version=1, *extra):
        return dict(world=WORLD, actor=actor, version=version, x=-2, z=4, stock=4,
                    choices=["survey", "explore", *extra], periodSeconds=300)

    def report(self, reply, result="success"):
        return dict({k: v for k, v in reply.items() if k != "reason"}, result=result, x=-4, z=2, stock=4)

    def test_two_decisions_each_isolation_and_replay(self):
        before = self.service.village_data(missions.WORLD)
        self.env.controls(dict(action="whisper", actor="norm", message="private note", voice="ghost"))
        for n in (1, 2):
            replies = []
            for actor in experience.ACTORS:
                request = self.request(actor, n)
                response = self.env.paper(request)
                self.assertEqual(response["source"], "foundry")
                self.assertEqual(response["choice"], "explore")
                self.assertEqual(response, self.env.paper(request))
                self.assertNotIn("private note", repr(response))
                self.assertEqual("inspiration" in self.views[-1], actor == "norm" and n == 1)
                replies.append(response)
            meter = self.env.policies["mei"].selector.meter
            self.assertEqual(meter.credit, allowance.CENT - 5 * budget.cost(1200, 128))
            self.env = self.restart()
            for reply in replies:
                outcome = self.report(reply, "blocked" if n == 1 else "success")
                self.assertTrue(self.env.paper(outcome, outcome=True)["accepted"])
                self.env.paper(outcome, outcome=True)
            self.now += 300
        self.assertEqual(len(self.views), 10)
        self.assertTrue(all("explore: blocked" in v["task"] for v in self.views[5:]))
        self.assertEqual(set(v["name"] for v in self.views), {p["name"] for p in self.roster.values()})
        self.assertEqual(before, self.service.village_data(missions.WORLD))
        self.assertEqual(self.env.controls()["turn"], 10)
        for actor in experience.ACTORS:
            p = self.env.data["atlas"]["people"][actor]
            self.assertEqual(p["mission"]["observations"]["camp"]["legs"], 1)
            self.assertEqual([g["status"] for g in p["mind"]["goals"]], ["abandoned", "completed"])
        for key in (allowance.METER, budget.KEY):
            # Each restart discards the unused portion of the writer's credit.
            self.assertEqual(json.loads(self.store.read(key, 256)[0])["spent_nusd"], 2 * allowance.CENT)

    def test_period_is_checked_and_persisted_per_explorer_including_legacy_paper(self):
        for invalid in (None, 299, 86401, True, 300.5, "300"):
            with self.assertRaises(ValueError):
                self.env.paper(dict(self.request(), periodSeconds=invalid))
        self.assertFalse(self.views)
        for actor, period in (("juniper", 300), ("mei", 600), ("norm", 900)):
            request = dict(self.request(actor), periodSeconds=period)
            if actor == "norm":
                del request["periodSeconds"]  # 2.0.0 during deployment
            reply = self.env.paper(request)
            self.assertEqual(reply["source"], "foundry")
            self.env.paper(self.report(reply), outcome=True)
            self.env = self.restart()
            self.now += period - 1
            early = self.env.paper(self.request(actor, 2))
            self.assertEqual(early["reason"], "paced")
            self.env.paper(self.report(early), outcome=True)
            self.now += 1
            self.assertEqual(self.env.paper(self.request(actor, 3))["source"], "foundry")
        self.assertEqual(len(self.views), 6)

    def test_council_then_actual_harvest_and_chronos(self):
        self.want = "Seek"
        reply = self.env.paper(self.request("mei", 1, "petition", "gather"))
        self.assertEqual(reply["choice"], "petition")
        self.assertNotIn("Accept", str(self.views[0]["labels"]))
        self.want = "Gaia"
        self.env.paper(self.report(reply), outcome=True)
        self.assertEqual(self.views[-1]["role"], "Council")
        self.assertEqual(self.env.controls()["offers"]["mei"]["quantity"], 2)
        self.now += 900
        self.want = "Accept"
        reply = self.env.paper(self.request("mei", 2, "gather"))
        self.assertEqual(reply["choice"], "gather")
        self.env.paper(self.report(reply), outcome=True)
        self.assertIsNone(self.env.controls()["offers"]["mei"])
        self.assertEqual(self.env.data["atlas"]["regions"]["camp"]["deposits"]["pine"]["stock"], 4)
        self.env.controls({"action": "model-off"})
        for n in range(3, 47):
            self.env.paper(self.report(self.env.paper(self.request("mei", n))), outcome=True)
        self.assertEqual(self.env.data["atlas"]["season"], "Summer")
        self.assertEqual(self.env.data["atlas"]["regions"]["camp"]["deposits"]["pine"]["stock"], 5)

    def test_project_priority_reaches_model_rules_and_confirmed_evidence(self):
        self.want = "Place a hay bale"
        project = dict(name="depot-haystack", material="wheat", perBlock=9, total=4, remaining=4, available=64)
        request = dict(self.request("tasha", 1, "build"), project=project, stock=0)
        decision = self.env.paper(request)
        self.assertEqual((decision["choice"], decision["source"]), ("build", "foundry"))
        self.assertIn("finish the depot haystack", self.views[-1]["task"])
        self.assertIn("9 wheat, 64 ready", self.views[-1]["task"])
        self.env = self.restart()
        self.env.paper(dict(self.report(decision), stock=0), outcome=True)
        self.assertEqual(self.env.controls()["evidence"]["tasha"][0]["projectAtSelection"], project)
        goals = self.env.data["atlas"]["people"]["tasha"]["mind"]["goals"]
        self.assertEqual(goals[-1]["title"], "Build the depot haystack")
        self.env.controls({"action": "model-off"})
        bridge = dict(name="bridge", material="oak_planks", perBlock=1, total=20, remaining=1, available=1)
        rules = self.env.paper(dict(self.request("okafor", 1, "build"), project=bridge, stock=1))
        self.assertEqual((rules["choice"], rules["source"]), ("build", "rules"))
        self.assertEqual(len(self.views), 1)

    def test_invalid_or_completed_project_never_spends(self):
        project = dict(name="riverbank-bench", material="wheat", perBlock=9, total=3, remaining=3, available=28)
        for invalid in (None, {}, dict(project, name="arbitrary text"), dict(project, remaining=0),
                        dict(project, remaining=4), dict(project, available=True), dict(project, x=2),
                        dict(project, perBlock=1), dict(project, material="diamond")):
            with self.assertRaises(ValueError):
                self.env.paper(dict(self.request(), project=invalid))
        self.assertFalse(self.views)
        self.assertFalse(self.env.data["nextCall"])

    def test_earthworks_keep_planks_and_journal_compatible_without_timber_permits(self):
        project = dict(name="willow-maze", material="dirt", perBlock=1, total=26, remaining=26, available=0)
        for index, (action, label) in enumerate(experience.EARTHWORK.items(), 1):
            self.want = label
            request = dict(self.request("tasha", index), choices=[action, "survey", "rest"], stock=0,
                           project=dict(project, available=int(action == "build")))
            decision = self.env.paper(request)
            self.assertEqual((decision["choice"], decision["source"]), (action, "foundry"))
            self.assertIn("willow maze", self.views[-1]["task"])
            self.assertIn(label, self.views[-1]["labels"])
            self.env.paper(dict(self.report(decision), stock=0), outcome=True)
            self.now += 300
        self.assertNotIn("supplier", self.env.data["atlas"])
        self.assertEqual(self.env.data["councilCalls"], 0)
        notes = [r["text"] for r in self.env.controls()["activity"] if r.get("agent") == "tasha"]
        for action in experience.EARTHWORK:
            self.assertTrue(any(t.startswith(f"{action} success at (-4, 2); 0 shared planks. willow maze:")
                                for t in notes))
        for key in ("petition", "gather", "light"):
            with self.assertRaises(ValueError):
                self.env.paper(dict(self.request("mei", 1, key), project=project))
        self.env.controls({"action": "model-off"})
        for key in experience.EARTHWORK:
            req = dict(self.request("okafor"), project=project, choices=["survey", key])
            obs = experience.observation(self.env._load(), self.live.explorer_context(experience.ACTORS)["okafor"], req)
            self.assertEqual(self.env.rules.decide(obs).key, key)

    def test_acceptance_counts_only_matched_successful_choices_in_window(self):
        for version in (1, 2):
            for actor in experience.ACTORS:
                decision = self.env.paper(self.request(actor, version))
                self.env.paper(self.report(decision), outcome=True)
            self.now += 900
        status = self.restart().controls()
        self.assertEqual(status["verified"], dict.fromkeys(experience.ACTORS, 2))
        self.assertEqual(status["evidence"]["norm"][-1]["decisionId"], "norm:2")
        self.now += 301
        self.assertEqual(self.env.controls()["verified"], dict.fromkeys(experience.ACTORS, 1))

    def test_accepted_permit_survives_delayed_paper_receipt_without_double_debit(self):
        self.want = "Seek"
        petition = self.env.paper(self.request("mei", 1, "petition"))
        self.env.paper(self.report(petition), outcome=True)
        self.now += 900
        self.want = "Accept"
        gather = self.env.paper(self.request("mei", 2, "gather"))
        self.assertEqual(gather["choice"], "gather")
        self.env.controls(dict(action="model-off"))
        for n in range(1, 26):
            decision = self.env.paper(self.request("norm", n))
            self.env.paper(self.report(decision), outcome=True)
        self.assertIsNone(self.env.controls()["offers"]["mei"])
        self.env = self.restart()
        for _ in range(2):
            self.assertTrue(self.env.paper(self.report(gather), outcome=True)["accepted"])
        self.assertEqual(self.env.data["atlas"]["regions"]["camp"]["deposits"]["pine"]["stock"], 4)

    def test_a_delayed_actor_does_not_occupy_the_others_decision_slot(self):
        started, release = Event(), Event()
        select = self.env.policies["mei"].selector

        def delayed(*args, **kwargs):
            started.set()
            release.wait(3)
            return select(*args, **kwargs)

        self.env.policies["mei"].selector = delayed
        with ThreadPoolExecutor(1) as pool:
            mei = pool.submit(self.env.paper, self.request("mei"))
            try:
                self.assertTrue(started.wait(1))
                self.assertEqual(self.env.paper(self.request("norm"))["source"], "foundry")
                self.assertFalse(mei.done())
            finally:
                release.set()
            self.assertEqual(mei.result()["source"], "foundry")

    def test_unavailable_provider_keeps_both_reservations_and_excludes_rules_from_evidence(self):
        self.http.request.side_effect = TimeoutError()
        reply = self.env.paper(self.request("okafor"))
        self.assertEqual((reply["source"], reply["reason"]), ("rules", "unavailable"))
        self.env.paper(self.report(reply), outcome=True)
        self.assertEqual(self.restart().controls()["verified"]["okafor"], 0)
        meter = self.env.policies["okafor"].selector.meter
        for key in (allowance.METER, budget.KEY):
            debit = json.loads(self.store.read(key, 256)[0])["spent_nusd"]
            self.assertEqual(debit - meter.credit, budget.cost(16384, 400))

    def test_prepaid_credit_reservations_are_exclusive_and_never_replayed(self):
        meter = self.env.policies["mei"].selector.meter
        worst = budget.cost(16384, 400)
        self.store.put(allowance.METER, budget.encode(budget.month(), meter.minecraft.limit - 2 * worst),
                       etag=meter.minecraft.balance()[2])
        with ThreadPoolExecutor(5) as pool:
            reserved = [r for r in pool.map(meter.reserve, [400] * 5) if r]
        self.assertEqual(len(reserved), 2)
        self.assertEqual(meter.credit, 0)
        self.assertEqual(meter.minecraft.balance()[1], meter.minecraft.limit)
        usage = dict(prompt_tokens=1200, completion_tokens=128)
        meter.reconcile(reserved[0], usage)
        meter.reconcile(reserved[0], usage)
        meter.reconcile(reserved[1], dict(prompt_tokens=True, completion_tokens=0))
        self.assertEqual(meter.credit, worst - budget.cost(1200, 128))
        self.assertEqual(self.env.paper(self.request())["source"], "rules")
        self.assertFalse(self.views)
        with patch.object(budget, "month", return_value="9999-01"):
            self.assertIsNotNone(meter.reserve(400))
            self.assertEqual(meter.credit, allowance.CENT - worst)
            self.assertEqual(self.env.data["refills"], 1)

    def test_unconfirmed_shared_charge_cannot_authorize_inference(self):
        put = self.store.put

        def lost(key, *args, **kwargs):
            tag = put(key, *args, **kwargs)
            if key == budget.KEY:
                raise OSError("lost response")
            return tag

        with patch.object(self.store, "put", side_effect=lost):
            self.assertEqual(self.env.paper(self.request())["reason"], "budget unavailable")
        self.assertEqual(self.env.policies["mei"].selector.meter.credit, 0)
        self.assertFalse(self.views)

    def test_full_month_keeps_rules_running_within_the_write_limit(self):
        initial = self.store.version
        for version in range(1, 31):
            for actor in experience.ACTORS:
                decision = self.env.paper(self.request(actor, version))
                self.env.paper(self.report(decision), outcome=True)
            self.now += 300
        self.assertEqual(len(self.views), 150)
        refills = self.env.data["refills"]
        self.assertEqual(self.store.version - initial, 3 * (150 + refills))
        self.assertEqual(self.env.data["writes"], self.store.version - initial + 2)  # resume + model-on
        # Exhaust the remaining monthly inference allowance with the same
        # request size, then prove a regular receipt can still be committed.
        meter = self.env.policies["mei"].selector.meter
        while reservation := meter.reserve(400):
            meter.reconcile(reservation, dict(prompt_tokens=1200, completion_tokens=128))
        self.assertEqual(meter.minecraft.balance()[1], 7 * budget.USD)
        self.assertEqual(self.env.data["refills"], 700)
        fallback = self.env.paper(self.request("mei", 31))
        self.assertEqual(fallback["reason"], "monthly budget reached")
        self.assertTrue(self.env.paper(self.report(fallback), outcome=True)["accepted"])
        self.assertLess(31 * 288 * 5 * 3 + 600 + 3 * minecraft.MAX_REFILLS, minecraft.MAX_WRITES)

    def test_no_replay_or_premature_credit(self):
        request = self.request()
        with self.assertRaises(ValueError):
            self.env.paper(dict(request, world="other"))
        decision = self.env.paper(request)
        with self.assertRaises(Refused):
            self.env.paper(dict(self.report(decision), choice="build"), outcome=True)
        self.assertFalse(self.env.controls()["turn"])
        self.env.paper(self.report(decision, "stale"), outcome=True)
        self.assertFalse(self.env.controls()["turn"])
        with self.assertRaises(Refused):
            self.env.paper(request)
        self.assertEqual(self.env.paper(self.request(version=2))["reason"], "paced")
        self.assertEqual(len(self.views), 1)

    def test_fallback_and_lost_write(self):
        self.env.controls(dict(action="pause"))
        with self.assertRaises(Refused):
            self.env.paper(self.request())
        self.env.controls(dict(action="resume"))
        self.env.controls(dict(action="model-off"))
        reply = self.env.paper(self.request())
        self.assertEqual(reply["source"], "rules")
        self.assertFalse(self.views)
        put = self.store.put

        def lost(*args, **kwargs):
            put(*args, **kwargs)
            raise OSError("lost response")

        with patch.object(self.store, "put", side_effect=lost), self.assertRaises(OSError):
            self.env.paper(self.report(reply), outcome=True)
        self.env.paper(self.report(reply), outcome=True)
        self.assertEqual(self.env.controls()["turn"], 1)

    def test_blocked_route_changes_the_next_rule_and_does_not_advance_mission(self):
        self.env.controls(dict(action="model-off"))
        blocked = self.env.paper(self.request())
        self.env.paper(self.report(blocked, "blocked"), outcome=True)
        self.assertIsNone(self.env.controls()["lessons"]["juniper"])
        next_choice = self.restart().paper(self.request(version=2))
        self.assertNotEqual(blocked["choice"], next_choice["choice"])

    def test_withdrawn_and_forced_whispers_never_enter_another_prompt(self):
        self.env.controls(dict(action="whisper", actor="mei", message="try the grove", voice="Gaia"))
        forced = self.env.paper(dict(self.request("mei"), choices=["survey"]))
        self.env.paper(self.report(forced), outcome=True)
        note = self.env.controls()["whispers"]["mei"]
        self.assertNotIn("resolved", note)
        self.env.controls(dict(action="cancel_whisper", actor="mei", id=note["id"]))
        self.env.paper(self.request("mei", 2))
        self.assertEqual(len(self.views), 1)
        self.assertNotIn("try the grove", repr(self.views))

    def test_live_persona_edits_but_not_atlas_mail_or_unsupported_actions_reach_paper(self):
        self.service.act(missions.WORLD, "norm", {
            "id": "new-role", "version": 1,
            "action": {"type": "edit_explorer", "agent": "norm", "name": "Norm",
                       "role": "Choirmaster", "goal": "Lead a woodland choir.",
                       "ambition": "discover", "revision": 0},
        }, architect=True)
        self.service.whisper(missions.WORLD, {"version": 2, "action": {
            "type": "whisper", "agent": "norm", "voice": "direct", "message": "Only for Atlas"}})
        self.live.refresh()
        self.env.paper(self.request("norm", 1, "build"))
        self.assertEqual(self.views[0]["role"], "Choirmaster")
        self.assertEqual(self.views[0]["goal"], "Lead a woodland choir.")
        self.assertNotIn("Only for Atlas", repr(self.views))
        self.assertNotIn("Place a supported crossing block", self.views[0]["labels"])
        self.assertFalse(self.env.controls()["whispers"])

    def test_write_allowance_stops_before_another_paid_attempt(self):
        row = self.env._load()
        row.update(writes=minecraft.MAX_WRITES - 1)
        self.env._commit(row)
        with self.assertRaises(OSError):
            self.env.paper(self.request())
        self.assertFalse(self.views)

    def test_invalid_or_missing_local_meter_and_shared_cap_fail_closed(self):
        self.store.objects.pop(allowance.METER)
        self.assertEqual(self.env.paper(self.request())["reason"], "budget unavailable")
        self.assertFalse(self.views)
        self.live.select.meter = budget.MonthlyBudget(self.store, "101")
        with self.assertRaises(ValueError):
            self.restart()

    def test_both_budget_limits_and_no_reset(self):
        for actor, key, cap in [("mei", budget.KEY, 100), ("norm", allowance.METER, 7)]:
            self.store.put(key, budget.encode(budget.month(), cap * budget.USD), etag=self.store.read(key, 256)[1])
            self.assertEqual(self.restart().paper(self.request(actor))["reason"], "monthly budget reached")
            self.assertFalse(self.views)
        with self.assertRaises(ValueError):
            minecraft.prepare(self.store, WORLD, self.roster, 0)

    def test_private_viewer_route(self):
        with watch.WatchServer(None, 0, live=self.live) as http:
            http.minecraft = self.env
            worker = Thread(target=http.handle_request)
            worker.start()
            conn = HTTPConnection(*http.server_address, timeout=3)
            self.addCleanup(conn.close)
            conn.request("POST", "/minecraft/decide", json.dumps(self.request()), {"Content-Type": "application/json"})
            response = conn.getresponse()
            self.assertEqual(response.status, 200)
            self.assertEqual(response.getheader("Cache-Control"), "no-store")
            self.assertEqual(json.loads(response.read())["decisionId"], "juniper:1")
            worker.join()


if __name__ == "__main__":
    # Maven's loopback contract check runs the actual Atlas viewer handler
    # with the same in-memory storage and fake Foundry transport as above.
    class LoopbackHandler(watch.LiveHandler):
        def end_headers(self):
            # Do not let the Java connection pool race the HTTP/1.0 test
            # server's teardown when all ten requests arrive back-to-back.
            self.send_header("Connection", "close")
            super().end_headers()

    case = PaperTests()
    try:
        case.setUp()
        with watch.WatchServer(None, 0, live=case.live) as server:
            server.RequestHandlerClass = LoopbackHandler
            server.minecraft = case.env
            server.daemon_threads = False  # close joins the last receipt handler
            server.timeout = 10
            print(server.server_port, flush=True)
            for _ in range(len(experience.ACTORS) * 2):
                server.handle_request()
        assert case.env.controls()["verified"] == dict.fromkeys(experience.ACTORS, 1)
    finally:
        case.doCleanups()

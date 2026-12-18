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
NEW_WORLD = "23456789-1234-1234-1234-123456789abc"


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
                    choices=["rest", "explore", *extra], periodSeconds=300,
                    survival=dict(y=72, food=20, wood=4, stone=0, night=False))

    def report(self, reply, result="success"):
        return dict({k: v for k, v in reply.items() if k != "reason"}, result=result, x=-4, z=2, stock=4)

    def legacy(self, *, paused=True, pending=None):
        data = self.env._load()
        del data["paperWorld"]
        data.update(paused=paused, pending=pending or {}, writes=120, refills=3, councilCalls=2,
                    states={k: {"energy": 3} for k in experience.ACTORS}, nextCall={"juniper": 301},
                    completed={"juniper": {"version": 87}},
                    evidence={"juniper": [{"selectedAt": self.now, "source": "foundry", "result": "success"}]})
        data["atlas"].update(turn=87, log=[{"text": "old project"}], regions={"camp": {}})
        self.env._commit(data)
        self.env = self.restart()
        return dict(self.request(), world=NEW_WORLD)

    def test_resume_migrates_once_under_same_key_and_preserves_counters(self):
        self.env.controls(dict(action="whisper", actor="mei", message="Go exploring", voice="ghost"))
        request = self.legacy()
        meters = {key: self.store.read(key, 256) for key in (budget.KEY, allowance.METER)}
        status = self.env.controls({"action": "resume"})
        self.assertIsNone(status["paperWorld"])
        self.assertFalse(status["activity"])
        self.assertFalse(status["verified"]["juniper"])
        self.env = self.restart()
        reply = self.env.paper(request)
        self.assertEqual((reply["world"], reply["reason"]), (NEW_WORLD, "paced"))
        self.assertFalse(self.views)
        self.assertEqual(meters, {key: self.store.read(key, 256) for key in meters})
        self.assertEqual(set(self.store.objects), {*meters, minecraft.key(WORLD)})
        data = self.env._load()
        self.assertEqual((data["writes"], data["refills"], data["councilCalls"]), (124, 3, 2))
        self.assertNotIn("regions", data["atlas"])
        self.assertNotIn("states", data)
        self.assertEqual(data["completed"], {})
        self.assertEqual(self.restart().paper(request), reply)
        self.env.paper(self.report(reply), outcome=True)
        self.assertEqual(self.env.controls()["turn"], 88)
        self.env.controls({"action": "pause"})
        self.env = self.restart()
        self.assertEqual(self.env.controls()["paperWorld"], NEW_WORLD)
        for other in (WORLD, "3456789a-1234-1234-1234-123456789abc"):
            with self.assertRaises(Refused):
                self.env.paper(dict(request, world=other))
            with self.assertRaises(Refused):
                self.env.paper(dict(self.report(reply), world=other, source="rules"), outcome=True)
        self.env.controls({"action": "resume"})
        with self.assertRaises(Refused):
            self.env.paper(self.request("mei"))
        self.assertEqual(self.env.paper(dict(self.request("mei"), world=NEW_WORLD))["source"], "foundry")
        self.assertEqual(self.views[-1]["inspiration"], {"idea": "Go exploring"})

    def test_unpaused_or_undrained_legacy_checkpoint_cannot_switch(self):
        for paused, pending in [(False, {}), (True, {"mei": {"request": {"version": 2}}})]:
            request = self.legacy(paused=paused, pending=pending)
            version = self.store.version
            with self.assertRaises(Refused):
                self.env.paper(request)
            with self.assertRaises(Refused):
                self.env.controls({"action": "resume"})
            self.assertEqual(self.env.controls()["pending"], sorted(pending))
            self.assertEqual(self.store.version, version)
            self.assertFalse(self.views)
            self.env.controls({"action": "pause"})
            if not pending:
                self.env.controls({"action": "resume"})

    def test_only_valid_new_observation_binds_and_paused_probe_never_spends(self):
        request = self.legacy()
        version = self.store.version
        with self.assertRaises(ValueError):
            self.env.paper(dict(request, project={}))
        with self.assertRaises(Refused):
            self.env.paper(self.request())
        with self.assertRaises(Refused):
            self.env.paper(dict(world=NEW_WORLD, x=1, z=2, stock=0, actor="juniper", version=1,
                                decisionId="juniper:1", choice="rest", source="rules", result="success"), outcome=True)
        self.assertEqual(self.store.version, version)
        with self.assertRaisesRegex(Refused, "Paused"):
            self.env.paper(request)
        self.assertEqual(self.restart().controls()["paperWorld"], NEW_WORLD)
        self.assertFalse(self.views)

    def test_binding_survives_lost_ack_and_cannot_be_overwritten_by_another_writer(self):
        request = self.legacy()
        self.env.controls({"action": "resume"})
        competitor = self.restart()
        competitor.controls()
        put = self.store.put

        def lost(*args, **kwargs):
            put(*args, **kwargs)
            raise OSError("lost binding ack")

        with patch.object(self.store, "put", side_effect=lost), self.assertRaises(OSError):
            self.env.paper(request)
        other = dict(request, world="3456789a-1234-1234-1234-123456789abc")
        with self.assertRaises(OSError):
            competitor.paper(other)
        with self.assertRaises(Refused):
            self.env.paper(other)
        self.assertEqual(self.env.controls()["paperWorld"], NEW_WORLD)
        self.assertFalse(self.views)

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
            self.assertEqual(p["lesson"], "explore success at (-4, 2); wood: 4")
            self.assertEqual([g["status"] for g in p["mind"]["goals"]], ["abandoned", "completed"])
        for key in (allowance.METER, budget.KEY):
            # Each restart discards the unused portion of the writer's credit.
            self.assertEqual(json.loads(self.store.read(key, 256)[0])["spent_nusd"], 2 * allowance.CENT)

    def test_period_is_checked_and_persisted_per_explorer(self):
        for invalid in (None, 299, 86401, True, 300.5, "300"):
            with self.assertRaises(ValueError):
                self.env.paper(dict(self.request(), periodSeconds=invalid))
        self.assertFalse(self.views)
        for actor, period in (("juniper", 300), ("mei", 600), ("norm", 900)):
            request = dict(self.request(actor), periodSeconds=period)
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

    def test_survival_menu_reaches_model_and_checked_receipts_anywhere(self):
        self.assertEqual(set(experience.TASKS), {"chop", "mine", "forage", "eat", "shelter", "rest", "explore"})
        state = dict(y=-58, food=3, wood=2**31 - 1, stone=2**31 - 1, night=True)
        for version, (key, (_, label)) in enumerate(experience.TASKS.items(), 1):
            self.want = label
            request = dict(self.request(version=version), x=-29999983, z=29999983, stock=state["wood"],
                           survival=state, choices=list(experience.TASKS))
            reply = self.env.paper(request)
            self.assertEqual((reply["choice"], reply["source"]), (key, "foundry"))
            view = self.views[-1]
            self.assertEqual(view["location"], "Minecraft (-29999983, -58, 29999983)")
            self.assertIn("night", view["task"])
            self.assertIn("Food: 3/20; wood: 2147483647; stone: 2147483647", view["task"])
            self.assertNotIn("Millbrook", repr(view))
            self.env = self.restart()
            self.env.paper(dict(self.report(reply), x=-29999984, z=29999982, stock=state["wood"]), outcome=True)
            status = self.env.controls()
            self.assertEqual(status["evidence"]["juniper"][-1]["survivalAtSelection"], state)
            self.assertEqual(status["activity"][-1]["text"], f"{key} success at (-29999984, 29999982); wood: 2147483647")
            self.now += 300
        self.assertEqual(len(self.views), len(experience.TASKS))

    def test_survival_rules_prioritize_food_shelter_and_materials(self):
        self.env.controls({"action": "model-off"})
        for actor, food, night, wood, expected in [
                ("mei", 1, False, 0, "eat"), ("juniper", 0, False, 0, "forage"),
                ("okafor", 20, True, 0, "shelter"), ("tasha", 20, False, 0, "chop"),
                ("norm", 20, False, 1, "mine")]:
            options = [k for k in experience.TASKS if actor != "juniper" or k != "eat"]
            req = dict(self.request(actor), choices=options, stock=wood,
                       survival=dict(y=65, food=food, wood=wood, stone=0, night=night))
            reply = self.env.paper(req)
            self.assertEqual((reply["source"], reply["choice"]), ("rules", expected))
        self.assertFalse(self.views)

    def test_invalid_survival_or_retired_action_never_spends(self):
        request = self.request()
        state = request["survival"]
        invalid = [dict(request, survival=bad) for bad in (
            None, {}, dict(state, extra=0), dict(state, y=True), dict(state, y=-65), dict(state, y=321),
            dict(state, food=-1), dict(state, food=21), dict(state, food=0.0), dict(state, night=0),
            dict(state, wood=3), dict(state, wood=4.0), dict(state, stone=-1), dict(state, stone=2**31))]
        invalid.extend(dict(request, choices=[key]) for key in
                       ("survey", "build", "gather", "petition", "deliver", "stock", "light"))
        invalid.extend({k: v for k, v in request.items() if k != missing} for missing in ("periodSeconds", "survival"))
        invalid.extend([dict(request, project={}), dict(request, choices=[]), dict(request, choices=["eat", "eat"]),
                        dict(request, world=None), dict(request, world=WORLD.upper()), dict(request, stock=-1),
                        dict(request, x=30_000_001), dict(request, z=True),
                        dict(request, stock=2**31, survival=dict(state, wood=2**31))])
        for bad in invalid:
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                self.env.paper(bad)
        self.assertFalse(self.views)
        self.assertFalse(self.env.data["nextCall"])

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

    def test_transport_fallback_can_confirm_any_offered_action_once(self):
        for choice in experience.TASKS:
            request = dict(self.request(version=len(self.views) + 1), choices=list(experience.TASKS))
            reply = self.env.paper(request)
            self.assertEqual(reply["source"], "foundry")
            local = dict(self.report(reply), source="rules", choice=choice)
            self.env = self.restart()
            self.assertTrue(self.env.paper(local, outcome=True)["accepted"])
            self.assertTrue(self.env.paper(local, outcome=True)["accepted"])
            with self.assertRaises(Refused):
                self.env.paper(self.report(reply), outcome=True)
            with self.assertRaises(Refused):
                self.env.paper(request)
            status = self.env.controls()
            self.assertEqual(status["turn"], request["version"])
            self.assertEqual(status["verified"]["juniper"], 0)
            receipt = status["evidence"]["juniper"][-1]
            self.assertEqual((receipt["choice"], receipt["reason"]), (choice, "transport"))
            self.assertEqual(self.env.data["atlas"]["people"]["juniper"]["mind"]["goals"][-1]["steps"],
                             ["minecraft:" + choice])
            self.now += 300

    def test_rules_receipts_with_and_without_a_pending_decision(self):
        reply = self.env.paper(self.request())
        local = dict(self.report(reply), choice="mine", source="rules")
        with self.assertRaises(Refused):
            self.env.paper(local, outcome=True)  # mine was not offered
        self.env.paper(dict(local, choice="rest"), outcome=True)
        # The next observation never reached Atlas, so Paper's receipt is
        # authoritative for the action but cannot earn Foundry credit.
        offline = dict(local, version=2, decisionId="juniper:2")
        with self.assertRaises(Refused):
            self.env.paper(dict(offline, source="foundry"), outcome=True)
        self.assertTrue(self.env.paper(offline, outcome=True)["accepted"])
        self.assertTrue(self.restart().paper(offline, outcome=True)["accepted"])
        self.assertEqual(self.env.controls()["turn"], 2)
        with self.assertRaises(Refused):
            self.env.paper(self.request(version=2))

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
        self.assertLess(31 * 288 * 5 * 3 + 3 * minecraft.MAX_REFILLS, minecraft.MAX_WRITES)

    def test_no_replay_or_premature_credit(self):
        request = self.request()
        with self.assertRaises(ValueError):
            self.env.paper(dict(request, world="other"))
        decision = self.env.paper(request)
        with self.assertRaises(Refused):
            self.env.paper(dict(self.report(decision), choice="rest"), outcome=True)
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

    def test_blocked_route_changes_the_next_rule_and_is_not_a_success(self):
        self.env.controls(dict(action="model-off"))
        blocked = self.env.paper(self.request())
        self.env.paper(self.report(blocked, "blocked"), outcome=True)
        self.assertIsNone(self.env.controls()["lessons"]["juniper"])
        next_choice = self.restart().paper(self.request(version=2))
        self.assertNotEqual(blocked["choice"], next_choice["choice"])

    def test_withdrawn_and_forced_whispers_never_enter_another_prompt(self):
        self.env.controls(dict(action="whisper", actor="mei", message="try the grove", voice="Gaia"))
        forced = self.env.paper(dict(self.request("mei"), choices=["rest"]))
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
        self.env.paper(self.request("norm", 1, "chop"))
        self.assertEqual(self.views[0]["role"], "Choirmaster")
        self.assertEqual(self.views[0]["goal"], "Lead a woodland choir.")
        self.assertNotIn("Only for Atlas", repr(self.views))
        self.assertNotIn(experience.TASKS["mine"][1], self.views[0]["labels"])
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

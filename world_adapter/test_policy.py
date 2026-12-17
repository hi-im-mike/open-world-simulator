from dataclasses import asdict, replace
from http.client import HTTPConnection
from importlib.util import find_spec
import json
import os
from threading import Event, Thread
import unittest
from unittest.mock import patch

from . import Outcome, Policy
from .beacon import Beacon
from .server import server


WORLD = "minecraft:12345678-1234-1234-1234-123456789abc"


def serve_trial(world, token):
    """Maven fixture: drive Beacon and two real plugin requests through one policy."""
    seen = []

    def choose(view, labels):
        if view["location"] == "Ridge":
            assert "inspiration" not in view
        else:
            assert view["inspiration"]["advice"] == "owner only"
        if "SURVEY blocked" in view["task"]:
            assert "explore: arrived" in view["task"]
            prefix = "Let the next explorer"
        else:
            prefix = "Scout"
        index = next(i for i, label in enumerate(labels) if label.startswith(prefix))
        seen.append(prefix)
        return index

    guidance = {(world, "juniper"): "owner only"}
    if find_spec("simulator"):
        from simulator import ollama

        def query(host, timeout, data=None):
            if data is None:
                return {"models": [{"name": ollama.MODELS[0]}]}
            view = json.loads(data["messages"][1]["content"])
            index = choose(view, view["choices"])
            return {"done": True, "message": {"content": json.dumps({"choice": index})}}

        os.environ["OWS_MODEL"] = "auto"
        ollama.query = query  # Only this short-lived fixture process; no real model connection.
        policy = Policy.atlas_local(guidance=guidance)
    else:
        def select(view, menu, **kw):
            return {**menu[choose(view, view["labels"])], "thought": "owner only"}, "fake"
        policy = Policy(select, guidance=guidance)

    beacon = Beacon()
    assert beacon.apply(policy.decide(beacon.observe())).result == "mapped"
    with server(world, token, policy, 0) as http:
        http.timeout = 5
        print(http.server_port, flush=True)
        http.handle_request()
        http.handle_request()
    # Check the selector actually saw the feedback; the fallback can also hand off.
    assert seen == ["Scout", "Scout", "Let the next explorer"]


class PolicyTest(unittest.TestCase):
    def test_rules_and_verified_results(self):
        world = Beacon()
        policy = Policy()
        first = policy.decide(world.observe())
        for invalid in (replace(first, world=WORLD), replace(first, actor="mei"), replace(first, key="pause")):
            with self.assertRaises(ValueError):
                world.apply(invalid)
        self.assertEqual(world.apply(first), Outcome("work", "blocked"))
        with self.assertRaises(ValueError):
            world.apply(first)
        while not world.decree:
            world.apply(policy.decide(world.observe()))
        self.assertEqual([o.result for o in world.history], ["blocked", "mapped", "built", "recorded"])

    def test_scope_and_council(self):
        views = []

        def select(view, menu, **kwargs):
            views.append(view)
            return {**menu[1], "thought": "private"}, "model"

        world = Beacon()
        policy = Policy(select, guidance={(world.world, "juniper"): "private"})
        other = Beacon("custom:other")
        other.apply(policy.decide(other.observe()))
        policy.decide(replace(world.observe(), actor="mei"))
        while not world.decree:
            world.apply(policy.decide(world.observe()))
        self.assertNotIn("inspiration", views[0])
        self.assertNotIn("inspiration", views[1])
        self.assertNotIn("Recent outcomes", views[2]["task"])
        self.assertEqual(views[2]["inspiration"]["advice"], "private")
        self.assertEqual((views[3]["name"], views[3]["role"]), ("Vulcan", "Council"))
        self.assertNotIn("inspiration", views[3])
        self.assertEqual(world.decree, "decline")
        self.assertNotIn("private", repr(world.history))

    def test_invalid_or_unavailable_falls_back_and_hung_requests_do_not_queue(self):
        obs = Beacon().observe()
        for reply in (True, -1, 2, None, {"type": "intent", "target": "pause"},
                      {"type": "intent", "target": "explore", "command": "pause"}):
            policy = Policy(lambda *args, **kw: (reply, "provider"))
            self.assertEqual(policy.decide(obs).key, "work")
        self.assertEqual(Policy(lambda *a, **k: 1 / 0).decide(obs).key, "work")
        calls, release = [], Event()

        def slow(*args, **kwargs):
            calls.append(1)
            release.wait(2)
            return 1, "late"

        policy = Policy(slow, timeout=.05)
        try:
            self.assertEqual(policy.decide(obs).key, "work")
            self.assertEqual(policy.decide(obs).key, "work")
            self.assertEqual(calls, [1])
        finally:
            release.set()

    def test_sidecar_binds_world_and_does_not_echo_private_text(self):
        obs = asdict(replace(Beacon().observe(), world=WORLD))
        del obs["council"]
        token = "x" * 32
        policy = Policy(lambda v, m, **k: ({**m[1], "thought": v["inspiration"]["advice"]}, "private"),
                        guidance={(WORLD, "juniper"): "private"})
        with server(WORLD, token, policy, 0) as http:
            for data, auth, expected in ((obs, "", 403), ({**obs, "world": "custom:ridge"}, token, 400),
                                         ({**obs, "guidance": "inject"}, token, 400),
                                         ({**obs, "choices": []}, token, 400), (obs, token, 200)):
                worker = Thread(target=http.handle_request)
                worker.start()
                conn = HTTPConnection(*http.server_address, timeout=3)
                conn.request("POST", "/decide", json.dumps(data),
                             {"Authorization": f"Bearer {auth}", "Content-Type": "application/json"})
                reply = conn.getresponse()
                self.assertEqual(reply.status, expected)
                if expected == 200:
                    self.assertEqual(reply.read().decode(), f"{WORLD} 0 juniper explore")
                conn.close()
                worker.join()


@unittest.skipUnless(find_spec("simulator"), "optional Atlas checkout not on PYTHONPATH")
class AtlasTest(unittest.TestCase):
    def test_actual_ollama_selector_with_fake_transport(self):
        from simulator import ollama
        model = ollama.MODELS[0]
        replies = [{"models": [{"name": model}]}, {"done": True, "message": {"content": '{"choice":1}'}}]
        with patch.dict("os.environ", OWS_MODEL="auto"), patch.object(ollama, "query", side_effect=replies) as query:
            self.assertEqual(Policy.atlas_local().decide(Beacon().observe()).key, "explore")
            self.assertIn("Scout a safe ridge route", query.call_args.args[2]["messages"][1]["content"])

    def test_actual_foundry_selector_with_fake_transport(self):
        from simulator import foundry
        with patch.object(foundry, "HTTPSConnection") as connection:
            response = connection.return_value.getresponse.return_value
            response.status = 200
            response.read.return_value = json.dumps({"choices": [
                {"finish_reason": "stop", "message": {"content": '{"choice":1}'}}
            ]})
            policy = Policy(foundry.Foundry("https://fake.openai.azure.com", "fake", "fake"),
                            guidance={("custom:ridge", "juniper"): "private"})
            self.assertEqual(policy.decide(Beacon().observe()).key, "explore")
            payload = json.loads(connection.return_value.request.call_args.args[2])
            self.assertIn("private", payload["messages"][1]["content"])
            self.assertEqual(payload["response_format"]["json_schema"]["schema"]["required"], ["choice"])

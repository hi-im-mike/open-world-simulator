from concurrent.futures import Future
from contextlib import closing
import json
from time import monotonic
import unittest
from unittest.mock import patch

from simulator import atlas, blob
from simulator.engine import Refused
from simulator.foundry import Foundry
from simulator.live import VillageLive
from simulator.replay import VillageReplay
from simulator.service import Service
from simulator.watch import spectator_frame
from test_blob import Store


WORLD = "millbrook-atlas"
MESSAGE = "Private suggestion: follow the river."


class WhisperTests(unittest.TestCase):
    def setUp(self):
        self.store = Store()
        with closing(Service(":memory:")) as initial:
            blob.Journal(self.store).checkpoint(initial.db)
        self.s = Service(":memory:", blobs=self.store)
        self.addCleanup(self.s.close)
        self.live = VillageLive(self.s, WORLD, interval=0, select=Foundry(
            "https://example.openai.azure.com", "atlas-decisions", "test"))
        self.addCleanup(self.live.close)
        self.live.status(paused=True)

    def control(self, action):
        result = Future()
        self.live.intervention = ({"version": self.s.turn(WORLD), "action": action}, result)
        self.live.tick()
        return result.result(timeout=1)

    def send(self, voice="direct", agent="juniper"):
        self.control({"type": "whisper", "agent": agent, "voice": voice, "message": MESSAGE})
        return self.live.read()["whispers"][agent]

    def test_private_controls_do_not_tick_and_restore_in_order(self):
        before = spectator_frame(self.live.read())
        first = self.send()
        with self.assertRaises(Refused):
            self.send()
        cancel = {"type": "cancel_whisper", "agent": "juniper", "id": first["id"]}
        self.control(cancel)
        self.assertTrue(self.live.read()["whispers"]["juniper"]["cancelled"])
        last = self.send("ghost")
        with self.assertRaises(Refused):
            self.control(cancel)
        self.assertEqual(self.s.turn(WORLD), 0)
        self.assertEqual(before, spectator_frame(self.live.read()))
        self.assertNotIn(MESSAGE, json.dumps(self.s.snapshot(WORLD, "juniper")))
        with closing(Service(":memory:", blobs=self.store)) as restored:
            self.assertEqual(restored.village_data(WORLD)["shared"]["whispers"]["juniper"], last)
            self.assertEqual(VillageReplay(restored.db, WORLD).total, 0)

    def test_voices_and_validation(self):
        for voice in ("ghost", "direct", *atlas.GODS):
            note = self.send(voice)
            view = self.live._view("juniper", self.s.menu(WORLD, "juniper")[0])
            if voice == "ghost":
                self.assertEqual(view["inspiration"], {"idea": MESSAGE})
            else:
                self.assertEqual(view["inspiration"]["from"], "Architect" if voice == "direct" else voice)
                if voice in atlas.GODS:
                    self.assertEqual(view["inspiration"]["domain"], atlas.GODS[voice])
            self.assertNotIn("inspiration", self.live._view("tasha", self.s.menu(WORLD, "tasha")[0]))
            self.control({"type": "cancel_whisper", "agent": "juniper", "id": note["id"]})
        base = {"type": "whisper", "agent": "mei", "voice": "direct", "message": MESSAGE}
        for change in ({"agent": "unknown"}, {"voice": "all"}, {"message": " "}, {"message": "x" * 281},
                       {"voice": []}, {"message": None}, {"cost": 0}):
            with self.assertRaises(Refused):
                self.control({**base, **change})
        with self.assertRaises(Refused):
            self.s.act(WORLD, "mei", {"action": base, "id": "test", "version": 0})

    @patch("simulator.foundry.HTTPSConnection")
    def test_inspired_decision_can_only_return_an_index(self, connect):
        self.send("Vulcan")
        response = connect.return_value.getresponse.return_value
        response.status = 200
        def reply(content):
            response.read.return_value = json.dumps({"choices": [
                {"finish_reason": "stop", "message": {"content": json.dumps(content)}}]}).encode()
        choices = self.s.menu(WORLD, "juniper")[0]
        view = self.live._view("juniper", choices)
        reply({"choice": 1, "thought": MESSAGE})
        self.assertEqual(self.live.select(view, choices), (None, "invalid reply"))
        reply({"choice": 1})
        self.live.status(paused=False)
        deadline = monotonic() + 3
        while self.s.turn(WORLD) == 0 and monotonic() < deadline:
            self.live.tick()
        owner = self.live.read("juniper")
        request = json.loads(connect.return_value.request.call_args.args[2])
        self.assertIn(MESSAGE, request["messages"][1]["content"])
        self.assertEqual(request["response_format"]["json_schema"]["schema"]["required"], ["choice"])
        self.assertEqual(owner["whispers"]["juniper"]["decision"], "Foundry · atlas-decisions")
        self.assertEqual(owner["journal"][-1]["action"], choices[1])
        self.assertNotIn("whisper", json.dumps(spectator_frame(owner)).lower())
        self.assertNotIn(MESSAGE, json.dumps(spectator_frame(owner)))
        self.assertNotIn("inspiration", self.live._view("juniper", choices))
        with closing(Service(":memory:", blobs=self.store)) as restored:
            self.assertEqual(restored.village_data(WORLD)["shared"]["whispers"], owner["whispers"])
            self.assertEqual(VillageReplay(restored.db, WORLD).frame(1)["atlas"], owner["atlas"])

    def test_forced_steps_and_council_do_not_consume_advice(self):
        while self.s.menu(WORLD, "mei")[0][0]["type"] != "decree":
            self.s.act(WORLD, "mei", {"action": self.s.menu(WORLD, "mei")[0][0],
                                      "id": str(self.s.turn(WORLD)), "version": self.s.turn(WORLD)})
        self.send("ghost", "mei")
        choices = self.s.menu(WORLD, "mei")[0]
        self.assertNotIn("inspiration", self.live._view("mei", choices))
        self.s.act(WORLD, "mei", {"action": choices[0], "id": "policy", "version": self.s.turn(WORLD)})
        self.live.refresh()
        self.assertNotIn("resolved", self.live.read()["whispers"]["mei"])
        self.assertNotIn("inspiration", self.live._view("mei", [{"type": "rest"}]))

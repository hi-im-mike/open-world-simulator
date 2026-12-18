from contextlib import closing
from http.client import HTTPConnection
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
import unittest
from unittest.mock import patch

from simulator import engine, ollama
from simulator.live import Live, menu
from simulator.replay import recording
from simulator.service import Service
from simulator.watch import WatchServer


ELF = ("north-pole-millbrook", "juniper")
PIP = ("breakwater", "pip")


def commit(service, version, action):
    return service.act(*ELF, {"version": version, "action": action, "id": str(version)})


class LiveTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.db = Path(directory.name) / "worlds.sqlite3"
        self.service = Service(self.db)
        self.addCleanup(self.service.close)

    def test_old_save_continues_without_reset_or_replay_limit(self):
        for n in range(21):
            commit(self.service, n, engine.choose(self.service.snapshot(*ELF)))
        original = self.service.event(*ELF, 21)
        # Simulate the old checkpoint, which didn't have a lastReport pointer.
        scope = "world='north-pole-millbrook' AND agent='juniper'"
        state = json.loads(self.service.db.execute(f"SELECT state FROM agents WHERE {scope}").fetchone()[0])
        del state["lastReport"]
        with self.service.db:
            self.service.db.execute(f"UPDATE agents SET state=? WHERE {scope}", (json.dumps(state),))
        with closing(Service(self.db)) as reopened:
            self.assertEqual(Live(reopened, ELF).read()["letter"], original)
            for turn in range(21, 540):
                options = menu(reopened.snapshot(*ELF))
                commit(reopened, turn, options[-1])
            live = Live(reopened, ELF).read()
            self.assertEqual(live["turn"], 540)
            self.assertEqual(len(live["journal"]), 30)
            self.assertGreater(live["site"]["revision"], 6)
            self.assertGreater(live["memory"]["mei"]["checks"], 20)
            self.assertGreater(live["letter"]["version"], 500)
            self.assertTrue(set(live["letter"]["sources"]) <= live["moments"].keys())
            self.assertEqual(live["moments"][21], original)
            self.assertEqual(reopened.snapshot(*PIP)["version"], 0)
            self.assertEqual(recording(*ELF).total, 21)

    def test_no_early_follow_up_or_self_assigned_decision(self):
        commit(self.service, 0, {"type": "travel", "target": "library"})
        with self.assertRaises(engine.Refused):
            commit(self.service, 1, {"type": "listen", "target": "tasha", "followUp": True})
        with self.assertRaises(ValueError):
            self.service.act(*ELF, {"id": "x", "version": 1, "action": {"type": "rest"}, "decision": "Ollama"})

    def test_model_pacing_and_manual_action_invalidation(self):
        live = Live(self.service, ELF, select=lambda *a, **kw: (1, "qwen3:1.7b"))
        choices = menu(live.read())
        live.tick()
        live.worker.join(1)
        self.assertEqual(live.read()["turn"], 0)
        live.next_at = 0
        live.tick()
        event = self.service.event(*ELF, 1)
        self.assertEqual(event["action"], choices[1])
        self.assertEqual(event["decision"], "Ollama · qwen3:1.7b")
        self.assertEqual(live.timeout, 12)
        live.status(paused=True)
        commit(self.service, 1, {"type": "rest"})
        live.tick()
        self.assertEqual(live.read()["turn"], 2)
        self.assertNotIn("decision", live.read()["journal"][-1])

    def test_slow_prediction_does_not_block_pause_or_commit_late(self):
        gate = Event()
        self.addCleanup(gate.set)

        def slow(*args, **kwargs):
            gate.wait(3)
            return 1, "qwen3:1.7b"

        live = Live(self.service, ELF, select=slow)
        live.tick()
        self.assertTrue(live.read()["thinking"])
        live.status(paused=True)
        gate.set()
        live.worker.join(1)
        live.next_at = 0
        live.tick()
        self.assertEqual(live.read()["turn"], 0)
        gate.clear()
        live.status(paused=False)
        live.tick()
        live.deadline = live.next_at = 0
        live.tick()
        gate.set()
        live.worker.join(1)
        self.assertEqual(live.read()["turn"], 1)
        self.assertEqual(live.read()["journal"][-1]["decision"], "Rules · Ollama timed out")

    def test_live_controls_and_read_only_replay(self):
        live = Live(self.service, ELF)
        with WatchServer(recording(*ELF), 0, live=live) as viewer:
            def request(method, path, status, headers=None):
                with closing(HTTPConnection(*viewer.server_address, timeout=3)) as conn:
                    conn.request(method, path, headers=headers or {})
                    viewer.handle_request()
                    reply = conn.getresponse()
                    self.assertEqual(reply.status, status)
                    return reply.read()

            headers = {"Origin": f"http://127.0.0.1:{viewer.server_port}", "X-Simulator": "live"}
            request("POST", "/live/pause", 403)
            request("POST", "/replay/1", 404, headers)
            self.assertIn(b"data-live", request("GET", "/", 200))
            self.assertTrue(json.loads(request("POST", "/live/pause", 200, headers))["paused"])
            self.assertEqual(json.loads(request("GET", "/replay/21", 200))["turn"], 21)
            self.assertEqual(json.loads(request("GET", "/live", 200))["turn"], 0)
            self.assertFalse(json.loads(request("POST", "/live/resume", 200, headers))["paused"])

    @patch.dict(os.environ, OWS_MODEL="auto")
    @patch("simulator.ollama.HTTPConnection")
    def test_local_host_and_strict_model_response(self, connection):
        view = self.service.snapshot(*ELF)
        choices = menu(view)
        conn = connection.return_value
        response = conn.getresponse.return_value
        response.status = 200
        for value in ('true', '-1', '3', '"1"', '1.0', '1,"extra":42', '1,"choice":0', '1'):
            response.read.side_effect = [b'{"models":[{"name":"qwen3:1.7b"},{"name":"qwen3.5:4b"}]}', json.dumps({
                "done": True, "message": {"content": '{"choice":' + value + '}'},
            }).encode()]
            index, reason = ollama.select(view, choices, desktop=True)
            self.assertEqual(index, 1 if value == "1" else None)
        self.assertEqual(reason, "qwen3.5:4b")
        connection.assert_called_with("host.docker.internal", 11434, timeout=1)
        payload = json.loads(conn.request.call_args.args[2])
        self.assertEqual(payload["model"], "qwen3.5:4b")
        self.assertFalse(payload["think"])
        self.assertNotIn("raised beak", str(payload))
        response.status = 404
        self.assertEqual(ollama.select(view, choices), (None, "model missing"))
        connection.assert_called_with("127.0.0.1", 11434, timeout=1)
        conn.connect.side_effect = ConnectionRefusedError()
        self.assertEqual(ollama.select(view, choices), (None, "unavailable"))

    @patch("simulator.ollama.query")
    def test_local_preference_override_and_no_download(self, query):
        view = self.service.snapshot(*ELF)
        for override, names, expected in [
            ("auto", ["qwen3:1.7b"], "qwen3:1.7b"),
            ("qwen3:1.7b", list(ollama.MODELS), "qwen3:1.7b"),
            ("auto", ["another:cloud"], "model missing"),
            ("off", list(ollama.MODELS), "disabled"),
        ]:
            with self.subTest(override=override), patch.dict(os.environ, OWS_MODEL=override):
                query.reset_mock()
                query.side_effect = [{"models": [{"name": name} for name in names]},
                                     {"message": {"content": '{"choice":0}'}, "done": True}]
                self.assertEqual(ollama.select(view, menu(view))[1], expected)
                self.assertEqual(query.call_count, 0 if override == "off" else 2 if expected in ollama.MODELS else 1)

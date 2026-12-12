from contextlib import closing
from http.client import HTTPConnection
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from simulator.api import LocalServer
from simulator.definitions import load_worlds
from simulator.engine import MAX_ENERGY, Refused, choose
from simulator.service import NotFound, Service


ELF = ("north-pole-millbrook", "juniper")
ISLAND = ("breakwater", "pip")


def command(version, kind, target=None):
    action = {"type": kind}
    if target:
        action["target"] = target
    return {"id": f"move-{version}", "version": version, "action": action}


class SimulatorTest(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.directory = Path(tmp.name)
        self.db = self.directory / "test.sqlite3"
        self.service = Service(self.db)
        self.addCleanup(lambda: self.service.close())

    def restart(self):
        self.service.close()
        self.service = Service(self.db)

    def advance(self, scope, limit=32):
        events = []
        for _ in range(limit):
            view = self.service.snapshot(*scope)
            action = choose(view)
            if not action:
                break
            self.assertIn(action, view["available"])
            version = view["version"]
            events.append(self.service.act(*scope, {
                "id": f"move-{version}", "version": version, "action": action,
            }))
        return events

    def test_promise_survives_restart_and_falling_out_of_recent_history(self):
        self.assertNotIn("raised beak", json.dumps(self.service.snapshot(*ELF)))
        self.advance(ELF, 2)
        for turn, place in enumerate(["inn", "library", "inn", None, "library", "inn"], 2):
            self.service.act(*ELF, command(turn, "travel" if place else "rest", place))
        saved = self.service.snapshot(*ELF)
        self.assertNotIn(2, [e["version"] for e in saved["recent"]])
        self.assertIn("raised beak", saved["memory"]["tasha"]["request"])
        self.assertNotIn("helped", saved["memory"]["tasha"])
        self.restart()
        self.assertEqual(saved, self.service.snapshot(*ELF))
        self.assertEqual(choose(saved)["type"], "publish")
        self.advance(ELF, 1)
        self.assertEqual(choose(self.service.snapshot(*ELF)), {"type": "travel", "target": "workshop"})
        helped = self.advance(ELF, 2)[-1]
        self.assertEqual(helped["action"], {"type": "help", "target": "tasha"})
        self.assertEqual(helped["sources"], [2])

    def test_two_config_only_scenarios_share_neither_clock_nor_evidence(self):
        first = self.advance(ELF, 2)
        saved = self.service.snapshot(*ELF)
        island = self.advance(ISLAND)
        self.assertEqual(first[0]["id"], island[0]["id"])
        self.assertEqual(island[-1]["minutes"], 60)
        self.assertIn("Dear Harbor Council", island[-1]["text"])
        self.assertEqual(island[-1]["sources"], [1, 2])
        self.assertIn("tide", self.service.event(*ISLAND, 1)["text"])
        self.assertEqual(saved, self.service.snapshot(*ELF))
        self.restart()
        letter = self.advance(ELF)[-1]
        self.assertIn("Dear Santa", letter["text"])
        self.assertNotIn("Harbor", letter["text"])
        self.assertEqual(letter["minutes"], 630)
        self.assertEqual(len(set(letter["sources"])), 6)
        for heard, helped in zip(letter["sources"][::2], letter["sources"][1::2]):
            original = self.service.event(*ELF, heard)
            result = self.service.event(*ELF, helped)
            self.assertEqual(original["action"]["type"], "listen")
            self.assertEqual(result["action"]["type"], "help")
            self.assertEqual(original["action"]["target"], result["action"]["target"])
            self.assertEqual(result["sources"], [heard])
        self.assertEqual(self.service.snapshot(*ELF)["reportPressure"], 0)
        self.restart()
        self.assertEqual(self.advance(ELF), [])
        self.assertEqual(self.advance(ISLAND), [])
        self.assertEqual(self.service.event(*ISLAND, 4), island[-1])
        self.assertEqual(self.service.event(*ELF, 21), letter)
        with self.assertRaises(NotFound):
            self.service.event(*ISLAND, 14)
        with self.assertRaises(NotFound):
            self.service.snapshot(ELF[0], ISLAND[1])

    def test_overlapping_ids_separate_agent_memories_and_capabilities(self):
        pack = load_worlds()["breakwater"]
        pack["id"] = "mirror"
        pack["people"]["ada"]["lesson"] = "An entirely different observation."
        pack["agents"]["guest"] = {**pack["agents"]["pip"], "actions": ["listen"]}
        (self.directory / "mirror.json").write_text(json.dumps(pack))
        known = self.advance(ISLAND, 1)[0]
        with closing(Service(self.db, self.directory)) as other:
            heard = other.act("mirror", "pip", command(0, "listen", "ada"))
            self.assertNotEqual(known["text"], heard["text"])
            guest = other.snapshot("mirror", "guest")
            self.assertEqual(guest["version"], 1)
            self.assertEqual(guest["memory"], {})
            self.assertEqual(guest["recent"], [])
            with self.assertRaises(NotFound):
                other.event("mirror", "guest", 1)
            retry_id = {**command(1, "listen", "ada"), "id": heard["id"]}
            other.act("mirror", "guest", retry_id)
            with self.assertRaises(Refused):
                other.act("mirror", "guest", command(2, "help", "ada"))
            self.assertEqual(other.snapshot("mirror", "pip")["recent"], [heard])
            with self.assertRaises(NotFound):
                other.event(*ISLAND, 1)
        self.assertEqual(self.service.event(*ISLAND, 1), known)

    def test_refuses_unoffered_actions_extra_fields_and_invented_effects(self):
        before = self.service.snapshot(*ELF)
        for action in [
            {"type": "listen", "target": "tasha"}, {"type": "report"},
            {"type": "travel", "target": "dock"}, {"type": "edit", "mission": "new"},
            {"type": "travel", "target": "library", "energy": 100}, {"type": "rest"},
        ]:
            with self.subTest(action=action), self.assertRaises(Refused):
                self.service.act(*ELF, {"id": "test", "version": 0, "action": action})
        self.assertEqual(self.service.snapshot(*ELF), before)
        self.service.act(*ELF, command(0, "travel", "workshop"))
        with self.assertRaises(Refused):
            self.service.act(*ELF, command(1, "help", "tasha"))
        self.advance(ISLAND, 3)
        forged = {"type": "report", "sources": [99], "text": "invented"}
        with self.assertRaises(Refused):
            self.service.act(*ISLAND, {"id": "fake", "version": 3, "action": forged})
        self.service.act(*ISLAND, command(3, "report"))
        with self.assertRaises(Refused):
            self.service.act(*ISLAND, command(4, "report"))

    def test_exhaustion_blocks_travel_until_rest(self):
        self.advance(ELF, MAX_ENERGY)
        view = self.service.snapshot(*ELF)
        self.assertEqual(view["energy"], 0)
        self.assertEqual(view["available"], [{"type": "rest"}])
        with self.assertRaises(Refused):
            self.service.act(*ELF, command(MAX_ENERGY, "travel", "pantry"))
        self.advance(ELF, 1)
        self.assertEqual(self.service.snapshot(*ELF)["energy"], MAX_ENERGY)

    def test_stale_and_duplicate_decisions_across_connections_and_restarts(self):
        original = command(0, "listen", "ada")
        with closing(Service(self.db)) as second:
            receipt = self.service.act(*ISLAND, original)
            with self.assertRaisesRegex(Refused, "stale"):
                second.act(*ISLAND, {**command(0, "travel", "hall"), "id": "other"})
            with self.assertRaisesRegex(Refused, "already used"):
                second.act(*ISLAND, {**command(1, "help", "ada"), "id": original["id"]})
        self.restart()
        self.assertEqual(self.service.act(*ISLAND, original), receipt)
        self.assertEqual(self.service.snapshot(*ISLAND)["version"], 1)

    def test_failed_event_insert_rolls_back_clock_and_memory(self):
        before = self.service.snapshot(*ISLAND)
        self.service.db.execute("""
            CREATE TRIGGER failure BEFORE INSERT ON events
            BEGIN SELECT RAISE(ABORT, 'failed insert'); END
        """)
        with self.assertRaises(sqlite3.IntegrityError):
            self.service.act(*ISLAND, command(0, "listen", "ada"))
        self.restart()
        self.assertEqual(before, self.service.snapshot(*ISLAND))

    def test_invalid_or_redefined_world_fails_at_startup(self):
        path = self.directory / "new.json"
        for bad, expected in [({"post": "unknown"}, "unknown place"),
                              ({"minutesPerTurn": True}, "minutesPerTurn"),
                              ({"version": 2}, "changed")]:
            path.write_text(json.dumps({**load_worlds()["breakwater"], **bad}))
            with self.assertRaisesRegex(ValueError, expected):
                Service(self.db, self.directory)

    def test_loopback_json_contract(self):
        with LocalServer(self.service, 0) as server:
            def request(path, status, body=None):
                with closing(HTTPConnection(*server.server_address, timeout=3)) as client:
                    client.request("GET" if body is None else "POST", path, body,
                                   {"Content-Type": "application/json"})
                    server.handle_request()
                    response = client.getresponse()
                    self.assertEqual(response.status, status)
                    return json.load(response)

            base = "/worlds/breakwater/agents/pip"
            self.assertEqual({w["id"] for w in request("/worlds", 200)},
                             {"breakwater", "north-pole-millbrook", "living-millbrook", "millbrook-atlas"})
            view = request(base, 200)
            self.assertIn(view["suggested"], view["available"])
            request(base + "/actions", 400, "{bad")
            request(base + "/actions", 400, json.dumps({**command(0, "listen", "ada"), "mission": "x"}))
            request(base + "/actions", 409, json.dumps(command(0, "help", "ada")))
            event = request(base + "/actions", 200, json.dumps(command(0, "listen", "ada")))
            self.assertEqual(request(base + "/events/1", 200), event)
            request("/worlds/breakwater/agents/juniper", 404)

    def test_cli_resumes_in_new_process_and_demo_does_not_touch_save(self):
        def cli(*args):
            return subprocess.check_output(
                [sys.executable, "-m", "simulator", "--db", self.db, *args], text=True
            )

        cli("run", "--steps", "2")
        self.assertIn("Dear Santa", cli("demo"))
        self.assertEqual(json.loads(cli("show"))["version"], 2)
        self.assertIn("Dear Santa", cli("run"))
        self.assertEqual(json.loads(cli("show"))["memory"]["tasha"]["reported"], 21)

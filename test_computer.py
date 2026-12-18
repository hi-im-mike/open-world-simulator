from contextlib import closing
from http.client import HTTPConnection
from io import BytesIO
import json
from threading import Thread
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from simulator import computer
from simulator.engine import Refused
from simulator.foundry import Foundry
from simulator.live import VillageLive
from simulator.replay import VillageReplay
from simulator.service import Service
from simulator.watch import WatchServer, spectator_frame


WORLD = "millbrook-atlas"
PAGE = {"title": "On the shore", "intro": "New friends", "theme": "harbor",
        "heading": "The dock", "body": "Private before approval.", "signoff": "Fair winds!"}


class ComputerTests(unittest.TestCase):
    def setUp(self):
        self.service = Service(":memory:")
        self.addCleanup(self.service.close)
        self.live = VillageLive(self.service, WORLD)
        self.addCleanup(self.live.close)
        self.a = self.live.data["shared"]["atlas"]
        self.a.update(life={"number": 1, "turn": 1}, ventures=[])
        self.p = self.a["people"]["mei"]
        self.p["mind"] = {"goals": [{"title": f"Meet {i}", "id": i, "purpose": "Meet neighbors.",
                                     "status": "completed", "results": ["Hosted a poetry reading."]}
                                    for i in range(1, 4)],
                          "drives": {}, "memories": [], "remaining": 0}
        self.p["region"] = "home"
        self.roster = self.live.data["roster"]
        self.state = {"energy": 8}

    def step(self, **extra):
        action = {**computer.choices(self.a, "mei")[0], **extra}
        return computer.resolve(self.roster, self.a, self.state, "mei", action, self.a["turn"] + 1)

    def test_two_commissions_paid_once_each_and_drafts_stay_private(self):
        self.p["gold"] = 19
        self.assertFalse(computer.choices(self.a, "mei"))
        self.p["gold"] = 120
        for chapter in (1, 2):
            self.a["life"]["number"] = chapter
            request = self.step()
            self.assertEqual(self.p["gold"], 120 - chapter * 20)
            self.assertEqual(self.a["treasury"], 30000 + chapter * 20)
            with self.assertRaises(Refused):
                computer.resolve(self.roster, self.a, self.state, "mei", request["action"], 99)
            with self.assertRaises(Refused):
                self.step(draft={**PAGE, "body": "<script>invalid</script>"})
            proof = self.step(draft=PAGE)
            self.assertFalse(computer.choices(self.a, "mei"))
            self.assertEqual(computer.catalog(self.a), [])
            self.assertNotIn(PAGE["body"], json.dumps(spectator_frame({**self.live.read(), "journal": [proof]})))
            computer.review(self.a, {"type": "review_site", "id": self.a["sites"][-1]["id"],
                                     "decision": "decline"}, self.a["turn"] + 1)
        self.a["life"]["number"] = 3
        self.assertFalse(computer.choices(self.a, "mei"))

    def test_editor_can_publish_and_withdraw_a_limited_edition(self):
        self.step()
        self.step(draft=PAGE)
        key = self.a["sites"][0]["id"]
        review = {"type": "review_site", "id": key, "decision": "publish"}
        with self.assertRaises(Refused):
            self.service.act(WORLD, "mei", {"id": "fake", "version": 0, "action": review})
        with WatchServer(VillageReplay(self.service.db, WORLD), 0, live=self.live) as server:
            thread = Thread(target=server.serve_forever, daemon=True)
            thread.start()

            def get(path, status=200):
                with closing(HTTPConnection(*server.server_address, timeout=4)) as client:
                    client.request("GET", path)
                    response = client.getresponse()
                    self.assertEqual(response.status, status)
                    return response.read().decode()

            try:
                get(f"/sites/{key}.html", 404)
                index = get("/sites/")
                self.assertNotIn(PAGE["title"], index)
                self.assertIn('href="/">Visit the world', index)
                self.assertIn("Private proof", get(f"/computer/{key}.html"))
                computer.review(self.a, review, 4)
                with self.assertRaises(Refused):
                    computer.review(self.a, review, 5)
                self.assertIn(PAGE["title"], get("/sites/"))
                self.assertIn(PAGE["body"], get(f"/sites/{key}.html"))
                self.assertEqual(json.loads(get("/sites/catalog.json")), [{"author": "Mei", "page": PAGE, "id": key}])
                computer.review(self.a, {**review, "decision": "unpublish"}, 5)
                self.assertEqual(get("/sites/catalog.json"), "[]")
                get(f"/sites/{key}.html", 404)
            finally:
                server.shutdown()
                thread.join()

    @patch("simulator.foundry.HTTPSConnection")
    def test_computer_has_only_the_brief_and_returns_data_not_code(self, connect):
        self.step()
        self.live.data["shared"]["whispers"] = {"mei": {"message": "never print this"}}
        choices = computer.choices(self.a, "mei")
        view = self.live._view("mei", choices)
        self.assertNotIn("never print this", json.dumps(view))
        self.assertEqual(view["name"], "Town computer")
        response = connect.return_value.getresponse.return_value
        response.status = 200
        model = Foundry("https://example.openai.azure.com", "atlas", "test")
        for draft in (PAGE, {**PAGE, "script": "invalid"}):
            response.read.return_value = json.dumps({"choices": [{"finish_reason": "stop", "message": {
                "content": json.dumps(draft)}}]}).encode()
            reply, _ = model(view, choices)
            self.assertEqual(reply, {**choices[0], "draft": PAGE} if draft == PAGE else None)

    def test_repository_starter_includes_no_world_or_credential_files(self):
        with ZipFile(BytesIO(computer.starter())) as archive:
            self.assertEqual(set(archive.namelist()), {
                ".github/workflows/pages.yml", "test_publish.py", "publish.py", "README.md"})

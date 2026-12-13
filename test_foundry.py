import json
from time import monotonic, sleep
import unittest
from unittest.mock import patch

from simulator.foundry import Foundry
from simulator.live import VillageLive
from simulator.service import Service


WORLD = "millbrook-atlas"
URL = "https://example.openai.azure.com"


class FoundryTests(unittest.TestCase):
    def setUp(self):
        self.model = Foundry(URL, "atlas-decisions", "test-key")
        service = Service(":memory:")
        self.addCleanup(service.close)
        self.live = VillageLive(service, WORLD, interval=0, select=self.model)
        self.addCleanup(self.live.close)
        _, self.choices, _ = self.live.ready()
        self.view = self.live._view("juniper", self.choices)
        connect = patch("simulator.foundry.HTTPSConnection")
        self.connection = connect.start().return_value
        self.addCleanup(connect.stop)
        self.response = self.connection.getresponse.return_value
        self.response.status = 200

    def reply(self, content):
        self.response.read.return_value = json.dumps({
            "choices": [{"finish_reason": "stop", "message": {"content": content}}],
        }).encode()

    def test_live_choice_reaches_the_journal_with_no_private_state_in_prompt(self):
        self.reply('{"choice":1}')
        deadline = monotonic() + 2
        while self.live.status()["turn"] == 0 and monotonic() < deadline:
            self.live.tick()
            sleep(.002)
        status = self.live.status()
        self.assertEqual(status["provider"], "Foundry")
        self.assertEqual(status["model"], "atlas-decisions")
        event = self.live.data["latest"]
        self.assertEqual(event["decision"], "Foundry · atlas-decisions")
        self.assertEqual(event["action"]["target"], self.choices[1]["target"])
        method, path, body, headers = self.connection.request.call_args.args
        self.assertEqual((method, path), ("POST", "/openai/v1/chat/completions"))
        self.assertEqual(headers["api-key"], "test-key")
        request = json.loads(body)
        self.assertEqual(request["model"], "atlas-decisions")
        self.assertEqual(json.loads(request["messages"][1]["content"]),
                         {k: v for k, v in self.view.items() if k != "format"})
        self.assertNotIn("test-key", body + json.dumps(self.live.read()))

    def test_only_one_valid_index_can_be_selected(self):
        for content in ['{"choice":-1}', '{"choice":true}', '{"choice":9999}', '{"choice":0,"op":"edit"}',
                        '{"choice":1,"choice":0}', "not JSON"]:
            self.reply(content)
            self.assertEqual(self.model(self.view, self.choices), (None, "invalid reply"))

    def test_throttled_or_failed_calls_back_off(self):
        self.response.status = 429
        self.assertEqual(self.model(self.view, self.choices), (None, "HTTP 429"))
        self.assertEqual(self.model(self.view, self.choices), (None, "cooldown"))
        self.connection.request.assert_called_once()
        self.model.retry_at = 0
        self.connection.request.side_effect = TimeoutError("test-key")
        self.assertEqual(self.model(self.view, self.choices), (None, "unavailable"))

    def test_reject_invalid_configuration(self):
        for url in ["http://example.openai.azure.com", URL + ".example.org", URL + "?key=test", ""]:
            with self.assertRaises(ValueError):
                Foundry(url, "atlas", "test-key")
        with self.assertRaises(ValueError):
            Foundry(URL, "atlas", "")

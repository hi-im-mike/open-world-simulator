import json
import os
from time import monotonic, sleep
import unittest
from unittest.mock import patch

from simulator import budget, foundry
from simulator.foundry import Foundry
from simulator.live import VillageLive
from simulator.service import Service
from test_blob import Store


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

    def test_supply_notice_diagnostics_keep_copy_private_and_retain_limits(self):
        view = {**self.view, "labels": ["Publish notice"]}
        choices = [{"type": "publish_project", "project": 3}]
        draft = {"headline": "Pine for the hall", "body": "Please send two pine."}
        self.reply(json.dumps(draft))
        self.assertEqual(self.model(view, choices)[0]["draft"], draft)
        for field, limit in (("body", 200), ("headline", 64)):
            self.reply(json.dumps({**draft, field: "x" * (limit + 1)}))
            self.assertEqual(self.model(view, choices), (None, f"notice {field} too long"))

    def test_repeated_outcome_falls_back_before_commit(self):
        view = {**self.view, "labels": ["Plan"], "capabilities": ["teach", "admission"],
                "partners": ["mei"], "recent": [("admission", "mei")]}
        self.reply(json.dumps({"title": "Another title", "purpose": "Teach a workshop.",
                               "steps": ["teach", "admission"], "partner": "mei"}))
        self.assertEqual(self.model(view, [{"type": "reflect"}]), (None, "invalid reply"))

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

    def metered(self, spent=0):
        self.store = Store()
        self.store.put(budget.KEY, budget.encode(budget.month(), spent))
        self.model.meter = budget.MonthlyBudget(self.store, "100")

    def spent(self):
        return json.loads(self.store.read(budget.KEY, 256)[0])["spent_nusd"]

    def test_full_budget_keeps_world_advancing_without_paid_requests(self):
        self.metered(100 * budget.USD)
        deadline = monotonic() + 2
        while self.live.status()["turn"] == 0 and monotonic() < deadline:
            self.live.tick()
            sleep(.002)
        self.assertEqual(self.live.data["latest"]["decision"], "Rules · Foundry monthly budget reached")
        self.assertEqual(self.live.data["latest"]["action"], self.choices[0])
        self.connection.request.assert_not_called()
        self.assertEqual(self.spent(), 100 * budget.USD)

    def test_reserve_before_call_and_bill_usage_even_if_decision_is_invalid(self):
        self.metered(70_000_000)
        def send(*args):
            self.assertEqual(self.spent(), 70_000_000 + budget.cost(16384, 400))
        self.connection.request.side_effect = send
        self.response.read.return_value = json.dumps({
            "usage": {"prompt_tokens": 500, "completion_tokens": 40},
            "choices": [{"finish_reason": "length"}],
        }).encode()
        self.assertEqual(self.model(self.view, self.choices), (None, "invalid reply"))
        self.assertEqual(self.spent(), 70_150_000)

    def test_timeout_missing_usage_and_restart_cannot_reopen_the_limit(self):
        maximum = budget.cost(16384, 400)
        self.metered(100 * budget.USD - 2 * maximum)
        self.connection.request.side_effect = TimeoutError()
        self.assertEqual(self.model(self.view, self.choices), (None, "unavailable"))
        self.connection.request.side_effect = None
        self.model.retry_at = 0
        self.reply('{"choice":0}')
        self.assertEqual(self.model(self.view, self.choices)[1], "atlas-decisions")
        self.assertEqual(self.spent(), 100 * budget.USD)
        with patch.dict(os.environ, OWS_FOUNDRY_BUDGET_USD="100", OWS_FOUNDRY_ENDPOINT=URL,
                        OWS_FOUNDRY_DEPLOYMENT="atlas-decisions", OWS_FOUNDRY_KEY="test-key"):
            with self.assertRaises(ValueError):
                foundry.configured()
            restarted = foundry.configured(self.store)
            self.assertEqual(restarted(self.view, self.choices), (None, "monthly budget reached"))
        self.assertEqual(self.connection.request.call_count, 2)

    def test_budget_fails_closed_on_missing_invalid_or_unwritable_state(self):
        self.metered()
        for data in (None, b"{}", b"invalid", budget.encode(budget.month(), -1), budget.encode("9999-12", 0)):
            self.store.objects[budget.KEY] = (data, 1) if data is not None else None
            self.model.retry_at = 0
            self.assertEqual(self.model(self.view, self.choices), (None, "budget unavailable"))
        self.metered()
        with patch.object(self.store, "put", side_effect=OSError()):
            self.model.retry_at = 0
            self.assertEqual(self.model(self.view, self.choices), (None, "budget unavailable"))
        self.connection.request.assert_not_called()

    def test_reservations_roll_over_once_and_stale_refund_cannot_erase_newer_usage(self):
        with patch("simulator.budget.month", return_value="2026-12"):
            self.metered(100 * budget.USD - budget.cost(16384, 400))
            self.assertIsNone(self.model.meter.reserve(900))
            previous = self.model.meter.reserve(400)
        with patch("simulator.budget.month", return_value="2027-01"):
            new = self.model.meter.reserve(900)
            self.assertEqual(self.spent(), budget.cost(16384, 900))
            self.model.meter.reconcile(previous, {"prompt_tokens": 10, "completion_tokens": 1})
            self.assertEqual(self.spent(), budget.cost(16384, 900))
            self.model.meter.reconcile(new, {"prompt_tokens": 200, "completion_tokens": 2})
            self.assertEqual(self.spent(), budget.cost(200, 2))

from importlib.util import find_spec
import hmac
import json
import os
import secrets
from time import time
import unittest
from unittest.mock import Mock, patch
from uuid import uuid4

from . import hosted, pilot


@unittest.skipUnless(find_spec("simulator"), "use the pinned Atlas snapshot")
class PilotTest(unittest.TestCase):
    def test_worker_template_is_the_real_selector(self):
        self.assertEqual(hosted.template(), json.loads(hosted.OUTPUT.read_text()))

    def setUp(self):
        from simulator import budget
        self.budget = budget
        self.store = Mock()
        self.store.read.return_value = budget.encode(budget.month(), 100), "etag"
        self.config = json.loads(pilot.bootstrap(str(uuid4()))["CROSSING_HOSTED"])
        self.end = int(time() * 1000) + 600_000
        env = patch.dict(os.environ, OWS_FOUNDRY_BUDGET_USD="1",
                         CROSSING_FOUNDRY_KEY=secrets.token_urlsafe(32),
                         CROSSING_FOUNDRY_ENDPOINT="https://fixture.openai.azure.com",
                         CROSSING_FOUNDRY_DEPLOYMENT="gpt-5.4-nano")
        env.start()
        self.addCleanup(env.stop)

    def test_batch_reservation_is_conditional_and_conservative(self):
        result = pilot.prepay(self.store, self.config, 795, 5, self.end)
        sealed = json.loads(result["CROSSING_MODEL"])
        self.assertTrue(hmac.compare_digest(sealed["signature"], hmac.digest(
            self.config["signing"].encode(), sealed["payload"].encode(), "sha256").hex()))
        grant = json.loads(sealed["payload"])
        self.assertEqual(grant["calls"], 13)
        self.store.put.assert_called_once_with(self.budget.KEY, self.budget.encode(
            self.budget.month(), 100 + 13 * self.budget.cost(16384, 400)), etag="etag")

    def test_refuse_overall_or_shared_overrun_missing_stale_or_conflicting_ledger(self):
        with self.assertRaises(ValueError):
            pilot.prepay(self.store, self.config, 796, 5, self.end)
        self.store.read.assert_not_called()
        for raw in (self.budget.encode(self.budget.month(), self.budget.USD),
                    self.budget.encode("2025-01", 0), b"{}", b'{"month":"x","month":"y"}'):
            self.store.read.return_value = raw, "etag"
            with self.assertRaises(ValueError):
                pilot.prepay(self.store, self.config, 795, 5, self.end)
        self.store.put.assert_not_called()
        self.store.read.return_value = self.budget.encode(self.budget.month(), 0), "etag"
        self.store.put.side_effect = OSError("conflict")
        with self.assertRaises(OSError):
            pilot.prepay(self.store, self.config, 795, 5, self.end)
        self.store.put.assert_called_once()

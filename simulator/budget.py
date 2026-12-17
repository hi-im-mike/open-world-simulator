"""Prepay Atlas inference in a private, conditional Azure blob, outside world replay."""

from datetime import datetime, timezone
import json
import re

from .definitions import unique_fields


KEY = "v1/foundry-budget.json"
USD = 1_000_000_000  # integer nanodollars


def month():
    return datetime.now(timezone.utc).strftime("%Y-%m")


def cost(prompt, completion):
    # Global Standard GPT-5.4 nano: $0.20 / $1.25 per million. No cache discounts.
    return prompt * 200 + completion * 1250


def usage_cost(usage):
    if not isinstance(usage, dict):
        return None
    prompt, completion = usage.get("prompt_tokens"), usage.get("completion_tokens")
    if type(prompt) is int and prompt > 0 and type(completion) is int and completion >= 0:
        return cost(prompt, completion)
    return None


def encode(period, spent):
    return json.dumps({"month": period, "spent_nusd": spent}).encode()


class MonthlyBudget:
    def __init__(self, store, dollars, *, key=KEY):
        if store is None or not re.fullmatch("[1-9][0-9]{0,5}", dollars):
            raise ValueError("OWS_FOUNDRY_BUDGET_USD requires whole positive dollars and Azure storage")
        self.store = store
        self.key = key
        self.limit = int(dollars) * USD

    def reserve(self, max_completion):
        # The client bounds the ASCII prompt at 8 KiB. Allow another 8 KiB for
        # instructions, the constrained schema and message framing.
        return self.charge(self.balance(), cost(16384, max_completion))

    def balance(self):
        """Validated snapshot for a conditional reservation."""
        saved = self.store.read(self.key, 256)
        if not saved:
            raise ValueError("Missing Foundry budget")
        raw, tag = saved
        state = json.loads(raw, object_pairs_hook=unique_fields)
        period = month()
        if (not isinstance(state, dict) or state.keys() != {"month", "spent_nusd"}
                or not isinstance(state["month"], str)
                or not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", state["month"])
                or state["month"] > period or type(state["spent_nusd"]) is not int
                or state["spent_nusd"] < 0):
            raise ValueError("Invalid Foundry budget")
        spent = state["spent_nusd"] if state["month"] == period else 0
        return period, spent, tag

    def charge(self, balance, amount):
        period, spent, tag = balance
        if type(amount) is not int or amount <= 0 or spent + amount > self.limit:
            return None
        tag = self.store.put(self.key, encode(period, spent + amount), etag=tag)
        return period, spent, tag

    def reconcile(self, reservation, usage):
        # A crash, timeout, missing usage or conflicting write leaves the full
        # reservation charged. Never refund against another request's ETag.
        actual = usage_cost(usage)
        if actual is None:
            return
        period, spent, tag = reservation
        try:
            self.store.put(self.key, encode(period, spent + actual), etag=tag)
        except OSError:
            pass

"""Use the Atlas Foundry client with a nested, non-replayable Minecraft limit."""

from copy import copy
from threading import Lock

from simulator import budget, foundry


METER = "v1/minecraft-budget.json"
CENT = budget.USD // 100


class Allowance:
    """Prepay one cent at a time on both meters in this writer.

    Never persist reusable credit in the replayable world. Crashes, timeouts
    and month changes may strand credit, but cannot authorize another call.
    """

    def __init__(self, shared, before_refill):
        if not isinstance(shared, budget.MonthlyBudget) or shared.limit > 100 * budget.USD:
            raise ValueError("Require the shared Foundry meter at or below $100")
        self.shared = shared
        self.minecraft = budget.MonthlyBudget(shared.store, "7", key=METER)
        self.before_refill = before_refill
        self.lock = Lock()
        self.period = None
        self.credit = 0

    def reserve(self, maximum):
        worst = budget.cost(16384, maximum)
        with self.lock:
            # Recheck both ledgers even when no writes are needed.
            local, shared = self.minecraft.balance(), self.shared.balance()
            if local[0] != shared[0]:
                return None
            if self.period != local[0]:
                self.period, self.credit = local[0], 0
            if self.credit < worst:
                amount = min(CENT, self.minecraft.limit - local[1],
                             self.shared.limit - shared[1])
                if self.credit + amount < worst or not self.before_refill():
                    return None
                # A failed second conditional write strands the first debit.
                # Only two confirmed debits can create credit.
                if not self.minecraft.charge(local, amount) or not self.shared.charge(shared, amount):
                    return None
                self.credit += amount
            self.credit -= worst
            return self.period, {"reserved": worst}

    def reconcile(self, reservation, usage):
        period, receipt = reservation
        with self.lock:
            worst = receipt.pop("reserved", 0)
            actual = budget.usage_cost(usage)
            if period == self.period and worst and actual is not None:
                self.credit += max(0, worst - actual)


def selector(live, before_refill):
    if not isinstance(live.select, foundry.Foundry):
        return None
    client = copy(live.select)
    client.meter = Allowance(client.meter, before_refill)
    return client

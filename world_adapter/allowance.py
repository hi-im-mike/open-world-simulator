"""Use the Atlas Foundry client with a nested, non-replayable Minecraft limit."""

from copy import copy

from simulator import budget, foundry


METER = "v1/minecraft-budget.json"


class Allowance:
    def __init__(self, shared):
        if not isinstance(shared, budget.MonthlyBudget) or shared.limit > 100 * budget.USD:
            raise ValueError("Require the shared Foundry meter at or below $100")
        self.shared = shared
        self.minecraft = budget.MonthlyBudget(shared.store, "7", key=METER)

    def reserve(self, maximum):
        local = self.minecraft.reserve(maximum)
        if not local:
            return None
        # ETag failures or a crash between reservations can lose capacity,
        # but cannot issue a request without both reservations in the same month.
        shared = self.shared.reserve(maximum)
        if not shared or shared[0] != local[0]:
            return None
        return local[0], local, shared

    def reconcile(self, reservation, usage):
        _, local, shared = reservation
        self.shared.reconcile(shared, usage)
        self.minecraft.reconcile(local, usage)


def selector(live):
    if not isinstance(live.select, foundry.Foundry):
        return None
    client = copy(live.select)
    client.meter = Allowance(client.meter)
    return client

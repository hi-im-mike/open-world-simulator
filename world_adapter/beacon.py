"""Tiny custom environment: find a ridge route, build a beacon, petition Vulcan."""

from . import Choice, Observation, Outcome, Policy


class Beacon:
    def __init__(self, world="custom:ridge"):
        self.world = world
        self.history = []
        self.mapped = self.built = False
        self.decree = None

    def observe(self):
        if self.decree:
            raise ValueError("Finished")
        work = Choice("work", "Carry stone up the ridge and build a beacon")
        explore = Choice("explore", "Scout a safe ridge route")
        if self.built:
            return Observation(self.world, len(self.history), "juniper", "Juniper", "Cartographer",
                               "Turn local resources into lasting landmarks.", "Ridge", 10,
                               "Respond to Juniper's petition for maintaining the beacon.",
                               (Choice("fund", "Fund maintenance"), Choice("decline", "Save the funds")),
                               council="Vulcan")
        choices = (work,) if self.mapped else (explore,) if self.history else (work, explore)
        return Observation(self.world, len(self.history), "juniper", "Juniper", "Cartographer",
                           "Mark a safe route home", "Ridge", 10,
                           f"Build a beacon. Route mapped: {self.mapped}.", choices, tuple(self.history))

    def apply(self, intent):
        if self.observe().intent(intent.key) != intent:
            raise ValueError("Wrong world, actor or version")
        if intent.key == "work":
            self.built = self.mapped
            result = "built" if self.built else "blocked"
        elif intent.key == "explore":
            self.mapped = True
            result = "mapped"
        else:
            self.decree = intent.key
            result = "recorded"
        outcome = Outcome(intent.key, result)
        self.history.append(outcome)
        return outcome


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--atlas-local", action="store_true")
    args = parser.parse_args()
    policy = Policy.atlas_local() if args.atlas_local else Policy()
    beacon = Beacon()
    while not beacon.decree:
        print(beacon.apply(policy.decide(beacon.observe())))

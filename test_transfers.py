from contextlib import closing
import unittest

from simulator import blob, expeditions, transfers
from simulator.engine import Refused
from simulator.live import VillageLive
from simulator.replay import VillageReplay
from simulator.service import Service
from simulator.watch import spectator_frame
from test_blob import Store


WORLD = "millbrook-atlas"
TRANSFER = {"type": "transfer", "agent": "mei", "other": "tasha", "asset": "gold", "amount": 7}


class TransferTests(unittest.TestCase):
    def test_owner_transfer_is_atomic_public_and_replayable(self):
        store = Store()
        with closing(Service(":memory:")) as initial:
            blob.Journal(store).checkpoint(initial.db)
        with closing(Service(":memory:", blobs=store)) as s:
            command = {"version": 0, "id": "pay", "action": TRANSFER}
            with self.assertRaises(Refused):
                s.act(WORLD, "mei", command)
            for bad in ({"agent": "juniper"}, {"other": "mei"}, {"other": "missing"}, {"other": []},
                        {"private": "note"}, {"asset": "pine"}, {"asset": "invalid"}, {"type": "gift"},
                        *({"amount": n} for n in (0, -1, 121, 10000, 1.5, True, "2"))):
                with self.subTest(bad=bad), self.assertRaises(Refused):
                    s.act(WORLD, "mei", {**command, "action": {**TRANSFER, **bad}}, architect=True)
            self.assertEqual(s.turn(WORLD), 0)
            receipt = s.act(WORLD, "mei", command, architect=True)
            self.assertEqual(receipt, s.act(WORLD, "mei", command, architect=True))
            with self.assertRaises(Refused):
                s.act(WORLD, "mei", {**command, "id": "stale"}, architect=True)
            with closing(VillageLive(s, WORLD)) as live:
                frame = live.read()
                self.assertEqual(frame["turn"], 1)
                a = frame["atlas"]
                self.assertEqual([a["people"][k]["gold"] for k in ("mei", "tasha")], [113, 127])
                self.assertNotIn("mei", a["people"]["tasha"]["bonds"])
                self.assertNotIn("mei", frame["activities"])
                frame["transactions"][0]["private"] = "not public"
                self.assertEqual(spectator_frame(frame)["transactions"], [
                    {"turn": 1, "kind": "transfer", "sender": "mei", "recipient": "tasha",
                     "asset": "gold", "amount": 7}])
                self.assertEqual(VillageReplay(s.db, WORLD).frame(1)["atlas"], a)
        with closing(Service(":memory:", blobs=store)) as restored:
            self.assertEqual(restored.frame(WORLD)["atlas"], a)

    def test_transferring_mixed_lots_preserves_colors_and_quantity(self):
        with closing(Service(":memory:")) as s:
            a = s.frame(WORLD)["atlas"]
            sender, recipient = a["people"]["mei"], a["people"]["tasha"]
            for color in ("red", "blue"):
                expeditions.give(sender, "pine", color)
            action = {**TRANSFER, "asset": "pine", "amount": 2}
            transfers.resolve(s.pack(WORLD)["agents"], a, {}, "mei", action, 1, architect=True)
            self.assertEqual(sender["inventory"]["pine"], 0)
            self.assertEqual(sender["lots"]["pine"], [])
            self.assertEqual(recipient["inventory"]["pine"], 2)
            self.assertCountEqual(recipient["lots"]["pine"], ["red", "blue"])

    def test_optional_gift_is_limited_to_one_legal_choice_and_builds_trust(self):
        with closing(Service(":memory:")) as s:
            a = s.frame(WORLD)["atlas"]
            roster = s.pack(WORLD)["agents"]
            p = a["people"]["mei"]
            state = {"energy": 4}
            p["gold"] = 500
            self.assertEqual(transfers.choices(a, "mei", 4), [])
            p["completed"] = list(a["regions"])
            expeditions.give(p, "pine", "green", 3)
            options = transfers.choices(a, "mei", 4)
            self.assertEqual(options[0]["type"], "keep_savings")
            self.assertTrue(any(o.get("asset") == "pine" for o in options))
            gift = next(o for o in options if o.get("asset") == "gold" and o["other"] == "tasha")
            with self.assertRaises(Refused):
                transfers.resolve(roster, a, state, "mei", {**gift, "amount": 26}, 2, architect=False)
            receipt = transfers.resolve(roster, a, state, "mei", gift, 2, architect=False)
            recipient = a["people"]["tasha"]
            self.assertEqual((p["gold"], recipient["gold"], state["energy"]), (475, 145, 3))
            self.assertGreater(recipient["bonds"]["mei"]["trust"], 50)
            self.assertEqual(recipient["mood"]["label"], "Grateful")
            self.assertEqual(transfers.choices(a, "mei", 3), [])
            with self.assertRaises(Refused):
                transfers.resolve(roster, a, state, "mei", gift, 3, architect=False)
            purchase = {"type": "trade", "material": "pine", "seller": "mei", "cost": 19}
            events = [("mei", 2, receipt), ("juniper", 1, {"action": purchase})]
            self.assertEqual(transfers.ledger(events, a), [
                {"turn": 2, "kind": "gift", "sender": "mei", "recipient": "tasha", "amount": 25, "asset": "gold"},
                {"turn": 1, "kind": "trade", "sender": "juniper", "recipient": "mei", "amount": 1,
                 "asset": "pine", "paid": 19}])

from contextlib import closing
import json
import unittest

from simulator import blob, commons
from simulator.engine import Refused
from simulator.live import VillageLive, settle
from simulator.replay import VillageReplay
from simulator.service import Service
from simulator.watch import spectator_frame
from test_blob import Store


WORLD = "millbrook-atlas"


class CommonsTests(unittest.TestCase):
    def test_publication_reading_and_escrow_are_real_replayable_actions(self):
        with closing(Service(":memory:")) as initial:
            settle(initial, WORLD, limit=2000)
            self.assertTrue(initial.frame(WORLD)["settled"])
            store = Store()
            blob.Journal(store).checkpoint(initial.db)
        with closing(Service(":memory:", blobs=store)) as s:
            frame = s.frame(WORLD)
            a = frame["atlas"]
            books, wishes = commons.contents(a, commons.LIBRARY), commons.contents(a, commons.WELL)
            self.assertEqual(len(books), len(wishes))
            self.assertEqual(len(set(b["author"] for b in books)), len(a["people"]))
            self.assertTrue(all(w["gold"] == 1 for w in wishes))
            for book in books:
                author = a["people"][book["author"]]
                survey = author["known"][book["region"]]
                self.assertEqual(book["material"], survey["selected"])
                self.assertEqual(book["stock"], survey["seams"][book["material"]])
                self.assertNotIn(book["author"], [r["agent"] for r in book["readers"]])
            self.assertIn(commons.LIBRARY, a["landmarks"])
            self.assertIn(commons.WELL, a["landmarks"])
            self.assertEqual(a["landmarks"][commons.WELL]["turn"], wishes[-1]["turn"])
            s.join(WORLD, "quinn", {**s.pack(WORLD)["agents"]["mei"], "name": "Quinn"})
            start = s.turn(WORLD)
            first = s.menu(WORLD, "quinn")[0][0]
            self.assertEqual(first["type"], "read_guide")
            command = {"version": start, "id": "study", "action": first}
            receipt = s.act(WORLD, "quinn", command)
            self.assertEqual(s.act(WORLD, "quinn", command), receipt)
            with self.assertRaises(Refused):
                s.act(WORLD, "quinn", {**command, "version": start + 1, "id": "again"})
            for _ in range(2):
                n = s.turn(WORLD)
                s.act(WORLD, "quinn", {"version": n, "id": str(n), "action": s.menu(WORLD, "quinn")[0][0]})
            self.assertNotEqual(s.menu(WORLD, "quinn")[0][0]["type"], "read_guide")
            frame = s.frame(WORLD)
            a = frame["atlas"]
            quinn = a["people"]["quinn"]
            self.assertEqual(quinn["gold"], 121)
            self.assertEqual(len(quinn["studies"]), 3)
            self.assertEqual(sum(w["gold"] for w in commons.contents(a, commons.WELL)), len(wishes) - 1)
            book = commons.book_for(a, first)
            self.assertEqual(quinn["reports"][book["region"]]["book"], book["turn"])
            self.assertNotIn(book["region"], quinn["known"])
            self.assertEqual(book["readers"][-1], {"agent": "quinn", "turn": start + 1})
            self.assertEqual(spectator_frame(frame)["atlas"]["containers"], a["containers"])
            with closing(VillageLive(s, WORLD)) as live:
                self.assertEqual(spectator_frame(live.read())["transactions"][0], {
                    "kind": "grant", "sender": book["author"], "recipient": "quinn",
                    "turn": start + 1, "asset": "gold", "amount": 1})
            replay = VillageReplay(s.db, WORLD)
            self.assertEqual(replay.frame(frame["turn"])["atlas"], a)
            self.assertNotIn("containers", replay.frame(books[0]["turn"] - 1)["atlas"])
            with closing(Service(":memory:", blobs=store)) as restored:
                self.assertEqual(restored.frame(WORLD)["atlas"], a)

    def test_no_forged_or_remote_visits_and_knowledge_affects_choices(self):
        with closing(Service(":memory:")) as s:
            with self.assertRaises(Refused):
                s.act(WORLD, "mei", {"version": 0, "id": "fake", "action": {
                    "type": "write_guide", "region": "home", "material": "pine"}})
            live = VillageLive(s, WORLD)
            self.addCleanup(live.close)
            a = live.data["shared"]["atlas"]
            p = a["people"]["mei"]
            book = {"author": "juniper", "turn": 25, "region": "home", "material": "pine",
                    "stock": 8, "survey": 10, "biome": "meadow", "readers": [], "private": "not for readers"}
            a["containers"] = {commons.LIBRARY: [book]}
            read = {"type": "read_guide", "book": 25}
            p["region"] = "r7"
            with self.assertRaises(Refused):
                commons.resolve(live.data["roster"], a, {"energy": 5}, "mei", read, 27)
            p["region"] = "home"
            self.assertEqual(commons.choices(a, "mei", 0), [])
            commons.resolve(live.data["roster"], a, {"energy": 5}, "mei", read, 27)
            options = [{"type": "inspect_material", "material": k} for k in ("copper", "pine")]
            self.assertEqual(commons.apply_lessons(a, p, options), options[::-1])
            self.assertIn("Pine in Millbrook", live._view("mei", options)["task"])
            self.assertNotIn("not for readers", json.dumps(spectator_frame(live.read())))

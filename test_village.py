from contextlib import closing
import json
import os
from pathlib import Path
import shutil
import sqlite3
import stat
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Event, Lock
import time
import unittest
from unittest.mock import patch

from simulator import designs, ollama, village
from simulator.definitions import DEFAULT_WORLDS, load_persona, load_worlds
from simulator.engine import Refused
from simulator.live import VillageLive, rotation, settle, village_turn
from simulator.meshes import Meshes
from simulator.replay import VillageReplay, recording
from simulator.service import NotFound, Service


WORLD = "living-millbrook"
COURIER = Path("examples/courier.json")
SCULTA = shutil.which(os.getenv("OWS_SCULTA", "sculta")) or shutil.which("forma")


def receipts(service, world=WORLD):
    rows = service.db.execute("SELECT receipt FROM events WHERE world=? ORDER BY turn", (world,))
    return [json.loads(r[0]) for r in rows]


def kind(event):
    action = event["action"]
    return f"{action['type']}:{action['op']}" if action["type"] == "modify_world" else action["type"]


def act(service, agent, action, world=WORLD):
    turn = service.turn(world)
    return service.act(world, agent, {"id": f"manual-{turn}-{agent}", "version": turn, "action": action})


def about(event, task="t1", obj="o1"):
    action = event["action"]
    return (event["version"] == 1 and action["type"] == "request") or action.get("task") == task \
        or action.get("object") == obj


def until(service, predicate, limit=200):
    last = None
    for _ in range(limit):
        if predicate(service):
            return last
        receipt = village_turn(service, WORLD, last)
        if receipt is None:
            raise AssertionError("village settled before the condition held")
        last = receipt["agent"]
    raise AssertionError("condition never held")


def shared(service, world=WORLD):
    return json.loads(service.db.execute("SELECT state FROM shared WHERE world=?", (world,)).fetchone()[0])


def pack_dir(directory, **changes):
    """A copy of the default packs plus a variant village built from Living Millbrook."""
    for path in DEFAULT_WORLDS.glob("*.json"):
        shutil.copy(path, directory / path.name)
    pack = load_worlds()[WORLD]
    pack.update(changes)
    (directory / f"{pack['id']}.json").write_text(json.dumps(pack))
    return pack


class ShelfScenarioTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.db = Path(tmp.name) / "village.sqlite3"
        self.service = Service(self.db)
        self.addCleanup(lambda: self.service.close())

    def test_shelf_handoff_completes_once_then_the_village_settles(self):
        events = settle(self.service, WORLD)
        steps = [(e["agent"], kind(e)) for e in events if about(e)]
        self.assertEqual(steps, [
            ("mei", "request"), ("okafor", "claim"), ("okafor", "modify_world:create"),
            ("okafor", "modify_world:place"), ("mei", "claim"), ("mei", "modify_world:use"),
            ("tasha", "claim"), ("tasha", "modify_world:use"), ("juniper", "claim"), ("juniper", "report"),
        ])
        placed = next(e for e in events if kind(e) == "modify_world:place")
        self.assertEqual((placed["agent"], placed["location"]), ("okafor", "library"))
        messages = shared(self.service)["messages"]
        told = [m for m in messages if m["turn"] == placed["version"]]
        self.assertIn({"from": "okafor", "to": "mei"}, [{k: m[k] for k in ("from", "to")} for m in told])
        stocked = next(e for e in events if e["action"].get("verb") == "stock")
        collected = next(e for e in events if e["action"].get("verb") == "collect")
        self.assertEqual((stocked["agent"], collected["agent"]), ("mei", "tasha"))
        self.assertLess(stocked["version"], collected["version"])
        letters = [e for e in events if e["action"]["type"] == "report"]
        self.assertEqual([e["agent"] for e in letters], ["juniper"] * 3)
        self.assertEqual(len({e["action"]["task"] for e in letters}), 3)
        first = letters[0]
        self.assertIn("Evening pickup shelf", first["text"])
        self.assertEqual(first["sources"], [1, placed["version"], stocked["version"], collected["version"]])
        self.assertEqual({e["agent"] for e in events}, {"juniper", "mei", "okafor", "tasha"})
        frame = self.service.frame(WORLD)
        self.assertTrue(frame["settled"])
        self.assertTrue(all(t["done"] for t in frame["tasks"].values()))
        self.assertTrue(all(a["waiting"] == "Waiting for news" for a in frame["agents"].values()))

        # No new event, no new turn: no repeated visits, reports or publications, even after restart.
        self.assertIsNone(village_turn(self.service, WORLD))
        shelf_before = shared(self.service)["objects"]["o1"]
        self.service.close()
        self.service = Service(self.db)
        self.assertEqual(shared(self.service)["objects"]["o1"], shelf_before)
        self.assertEqual(shelf_before["place"], "library")
        self.assertEqual(settle(self.service, WORLD), [])

    def test_publishing_and_follow_ups_only_follow_material_changes(self):
        events = settle(self.service, WORLD)
        publications = [e for e in events if e["action"]["type"] == "publish"]
        evidence = village.evidence(shared(self.service))
        self.assertEqual(publications[-1]["sources"], evidence)
        self.assertEqual(len(publications), len({tuple(e["sources"]) for e in publications}))
        self.assertLessEqual(len(publications), len(evidence))
        claims = [e for e in events if e["action"]["type"] == "claim"]
        steps = sum(len(t["steps"]) for t in shared(self.service)["tasks"].values()) - len(shared(self.service)["tasks"])
        self.assertEqual(len(claims), steps + len(shared(self.service)["tasks"]))

    def test_every_step_has_one_owner_who_finished_it(self):
        settle(self.service, WORLD)
        for task in shared(self.service)["tasks"].values():
            for step in task["steps"]:
                self.assertEqual(step["owner"], step["by"])
                self.assertTrue(village.eligible(self.service.roster(WORLD)[0][step["by"]], step["kind"]))


class RosterTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.directory = Path(tmp.name)
        self.db = self.directory / "village.sqlite3"

    def test_fifth_persona_joins_an_in_progress_village_through_configuration(self):
        world, pid, profile = load_persona(COURIER, load_worlds())
        with closing(Service(self.db)) as service:
            until(service, lambda s: s.turn(WORLD) >= 6)
            before = service.turn(WORLD)
            joined = service.join(world, pid, profile)
            self.assertEqual((joined["version"], joined["action"]), (before + 1, {"type": "join"}))
            self.assertIsNone(service.join(world, pid, profile))
            with self.assertRaisesRegex(Refused, "different profile"):
                service.join(world, pid, {**profile, "skills": ["collect"]})
            with self.assertRaisesRegex(Refused, "can't create"):
                act(service, pid, {"type": "modify_world", "op": "create", "task": "t1",
                                   "design": designs.propose("shelf", "x")})
            frame = service.frame(WORLD, pid)
            self.assertEqual(frame["agent"], pid)
            self.assertEqual(frame["agents"][pid]["location"], "postbox")
            self.assertEqual(frame["agents"][pid]["joined"], joined["version"])
            self.assertIn(pid, [e["agents"] for e in service.catalog() if e["id"] == WORLD][0])
        with closing(Service(self.db)) as service:
            self.assertIsNone(service.join(world, pid, profile))
            events = settle(service, WORLD)
            mine = [e for e in events if e["agent"] == pid]
            self.assertTrue(any(kind(e) == "claim" for e in mine))
            lantern = next(t for t in shared(service)["tasks"].values() if t["need"] == "lantern-post")
            self.assertEqual(lantern["requester"], pid)
            self.assertEqual(lantern["steps"][1]["by"], pid)
            self.assertIsNotNone(lantern["done"])
            self.assertEqual(service.db.execute(
                "SELECT COUNT(*) FROM events WHERE world=? AND action_id=?", (WORLD, f"join-{pid}")).fetchone()[0], 1)
            replay = VillageReplay(service.db, WORLD, pid)
            self.assertNotIn(pid, replay.frame(joined["version"] - 1)["agents"])
            self.assertNotEqual(replay.frame(joined["version"] - 1)["agent"], pid)
            arrived = replay.frame(joined["version"], pid)
            self.assertEqual(arrived["agent"], pid)
            self.assertEqual([e["version"] for e in arrived["journal"]], [joined["version"]])
            self.assertEqual(replay.frame(replay.total, pid)["journal"][-1], service.frame(WORLD, pid)["journal"][-1])

    def test_invalid_personas_fail_with_specific_reasons(self):
        worlds = load_worlds()
        good = json.loads(COURIER.read_text())
        for change, expected in [
            ({"skills": ["build"]}, "also needs claim|also needs create"),
            ({"skills": ["fly"]}, "unknown .*skills"),
            ({"start": "moon"}, "unknown place"),
            ({"requests": ["pony"]}, "unknown need"),
            ({"avatar": "../../etc/passwd"}, "avatar"),
            ({"id": "Bad Id"}, "invalid persona id"),
            ({"world": "north-pole-millbrook"}, "village world"),
            ({"script": "x"}, "unknown fields"),
        ]:
            path = self.directory / "p.json"
            path.write_text(json.dumps({**good, **change}))
            with self.subTest(change=change), self.assertRaisesRegex(ValueError, expected):
                load_persona(path, worlds)

    def test_larger_roster_with_duplicate_roles_and_no_qualified_builder(self):
        agents = {}
        for i in range(8):
            agents[f"neighbour-{i}"] = {
                "name": f"Neighbour {i}", "role": "Neighbour", "goal": "Help.", "start": "inn",
                "skills": ["collect"], "actions": ["travel", "rest", "request", "claim"], "modify_world": ["use"],
                "requests": [["pickup-shelf", "repair-table", "tactile-bird", "lantern-post"][i % 4]],
            }
        pack_dir(self.directory, id="crowded", agents=agents)
        with closing(Service(self.db, self.directory)) as service:
            order = list(service.roster("crowded")[0])
            events, last = [], None
            while (receipt := village_turn(service, "crowded", last)) is not None:
                events.append(receipt)
                last = receipt["agent"]
            # Every ready agent acted once per round; duplicate requesters found their need taken.
            self.assertEqual([e["agent"] for e in events], order[:4])
            frame = service.public("crowded")
            self.assertTrue(frame["settled"])
            for task in frame["tasks"].values():
                self.assertEqual(task["waiting"], "No one here can build it yet")
            for agent in order[4:]:
                self.assertEqual(frame["agents"][agent]["waiting"], "Waiting for news")

    def test_rotation_starts_after_the_last_actor(self):
        self.assertEqual(rotation(["a", "b", "c", "d"], "b"), ["c", "d", "a", "b"])
        self.assertEqual(rotation(["a", "b"], None), ["a", "b"])
        self.assertEqual(rotation(["a", "b"], "gone"), ["a", "b"])


class EditTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.db = Path(tmp.name) / "village.sqlite3"
        self.service = Service(self.db)
        self.addCleanup(lambda: self.service.close())
        act(self.service, "mei", {"type": "request", "need": "pickup-shelf"})
        act(self.service, "okafor", {"type": "claim", "task": "t1"})

    def shelf(self, **parts):
        return designs.propose("shelf", "edit-test")

    def test_invalid_geometry_is_rejected_with_actionable_reasons(self):
        base = {"name": "Thing", "function": "shelf"}
        solid = {"id": "body", "shape": "box", "size": [1, 1, 0.4], "at": [0, 0.5, 0], "color": "#8b5a2b"}
        for parts, expected in [
            ([{**solid, "shape": "pyramid"}], "shape must be one of"),
            ([{**solid, "size": [9, 1, 1]}], "between"),
            ([{**solid, "size": [3.2, 1, 0.4]}], "at most 3.0 m wide"),
            ([{**solid, "size": [1, 2.8, 0.4]}], "at most 2.6 m tall"),
            ([solid, {**solid, "id": "lid", "at": [0, 1.8, 0]}], "floats"),
            ([solid, {**solid, "id": "hole", "at": [2.5, 0.5, 0], "cut": True}], "misses every solid"),
            ([{**solid, "id": f"p{i}"} for i in range(25)], "1-24 parts"),
            ([{**solid, "turn": [10, 20, 0]}], "one axis"),
            ([{**solid, "color": "red"}], "color"),
            ([{**solid, "script": "fetch('x')"}], "unknown fields"),
            ([{**solid, "id": "Body"}], "lowercase"),
            ([solid] + [{**solid, "id": f"c{i}", "cut": True, "size": [0.1, 0.1, 0.1]} for i in range(7)], "at most 6 cuts"),
        ]:
            with self.subTest(expected=expected), self.assertRaisesRegex(designs.DesignError, expected):
                designs.canonical({**base, "parts": parts})
        with self.assertRaisesRegex(designs.DesignError, "needs a shelf"):
            designs.canonical(designs.propose("table", "x"), "shelf")
        with self.assertRaisesRegex(Refused, "design rejected: .*floats"):
            act(self.service, "okafor", {"type": "modify_world", "op": "create", "task": "t1",
                                         "design": {**base, "parts": [solid, {**solid, "id": "lid", "at": [0, 1.8, 0]}]}})
        self.assertEqual(shared(self.service)["objects"], {})

    def test_designs_are_normalized_and_content_addressed(self):
        raw = {"name": "Crate", "function": "shelf", "parts": [
            {"id": "box", "shape": "box", "size": [1, 0.5, 0.5], "at": [2, 2, -1], "color": "#AABBCC"}]}
        design = designs.canonical(raw)
        self.assertEqual(design["parts"][0]["at"], [0, 0.25, 0])
        self.assertEqual(design["parts"][0]["color"], "#aabbcc")
        self.assertEqual(design["footprint"], [1.0, 0.5])
        self.assertEqual(designs.canonical(design), design)
        self.assertEqual(designs.digest(design), designs.digest(designs.canonical(raw)))
        for function in designs.FUNCTIONS:
            for seed in range(30):
                self.assertEqual(designs.propose(function, seed)["function"], function)

    def test_create_place_move_rotate_use_remove_with_checks(self):
        create = {"type": "modify_world", "op": "create", "task": "t1", "design": self.shelf()}
        with self.assertRaisesRegex(Refused, "Mei can't create"):
            act(self.service, "mei", create)
        with self.assertRaisesRegex(Refused, "claim a build step first"):
            act(self.service, "okafor", {**create, "task": "t9"})
        act(self.service, "okafor", {"type": "travel", "target": "inn"})
        with self.assertRaisesRegex(Refused, "somewhere with tools"):
            act(self.service, "okafor", create)
        act(self.service, "okafor", {"type": "travel", "target": "workshop"})
        act(self.service, "okafor", {"type": "rest"})
        made = act(self.service, "okafor", create)
        self.assertIn("Designed", made["text"])
        obj = shared(self.service)["objects"]["o1"]
        self.assertEqual((obj["carriedBy"], obj["revision"], obj["mesh"]), ("okafor", 1, designs.digest(obj["design"])))
        act(self.service, "okafor", {"type": "travel", "target": "library"})
        place = {"type": "modify_world", "op": "place", "object": "o1", "revision": 1, "x": 0, "z": 0, "rotation": 0}
        for bad, expected in [({"x": 9}, "doesn't fit"), ({"rotation": 7}, "steps of 15"), ({"revision": 0}, "changed"),
                              ({"extra": 1}, "expected exactly"), ({"x": "0"}, "must be a number")]:
            with self.subTest(bad=bad), self.assertRaisesRegex(Refused, expected):
                act(self.service, "okafor", {**place, **bad})
        with self.assertRaisesRegex(Refused, "Tasha can't place"):
            act(self.service, "tasha", place)
        placed = act(self.service, "okafor", place)
        self.assertEqual(placed["text"], "Placed Pickup shelf at Millbrook Library.")
        with self.assertRaisesRegex(Refused, "aren't carrying"):
            act(self.service, "okafor", {**place, "revision": 2})
        state = shared(self.service)
        self.assertEqual(state["tasks"]["t1"]["current"], 1)
        self.assertEqual(state["objects"]["o1"]["revision"], 2)
        # Tasha may use the shelf only for verbs a shelf supports and she knows; an empty shelf can't be collected from.
        for action, expected in [
            ({"op": "use", "verb": "collect"}, "empty"),
            ({"op": "use", "verb": "repair"}, "can't repair a shelf"),
            ({"op": "move", "x": 1, "z": 0}, "can't move"),
            ({"op": "use", "verb": "stock"}, "doesn't know how"),
        ]:
            with self.subTest(action=action), self.assertRaisesRegex(Refused, expected):
                act(self.service, "tasha", {"type": "modify_world", "object": "o1", "revision": 2, **action})
        act(self.service, "okafor", {"type": "rest"})
        moved = act(self.service, "okafor", {"type": "modify_world", "op": "move", "object": "o1", "revision": 2,
                                             "x": 1.5, "z": 0.5})
        self.assertIn("Moved", moved["text"])
        act(self.service, "okafor", {"type": "modify_world", "op": "rotate", "object": "o1", "revision": 3, "rotation": 90})
        obj = shared(self.service)["objects"]["o1"]
        self.assertEqual((obj["x"], obj["z"], obj["rotation"], obj["revision"]), (1.5, 0.5, 90, 4))
        with self.assertRaisesRegex(Refused, "doesn't fit"):
            act(self.service, "okafor", {"type": "modify_world", "op": "move", "object": "o1", "revision": 4,
                                         "x": 2.9, "z": 0})
        act(self.service, "okafor", {"type": "modify_world", "op": "remove", "object": "o1", "revision": 4})
        with self.assertRaisesRegex(Refused, "is gone"):
            act(self.service, "mei", {"type": "modify_world", "op": "use", "object": "o1", "revision": 5, "verb": "stock"})
        reason = self.service.frame(WORLD, "mei")["agents"]["mei"]
        self.assertIsNone(reason["claim"])

    def test_overlapping_placement_is_refused(self):
        settle(self.service, WORLD)
        pack, state = load_worlds()[WORLD], shared(self.service)
        table = state["objects"]["o2"]
        twin = {**table, "id": "twin"}
        self.assertIn("overlaps Free repair table", village.fits(pack, state, twin, "pantry", table["x"], table["z"], 0))
        spots = village.slots(pack, state, twin, "pantry")
        self.assertTrue(spots)
        for spot in spots:
            self.assertIsNone(village.fits(pack, state, twin, "pantry", spot["x"], spot["z"], spot["rotation"]))
        # Through the engine: Okafor may move the table only to a free spot inside the pantry plot.
        act(self.service, "okafor", {"type": "travel", "target": "pantry"})
        self.assertEqual(self.service.frame(WORLD, "okafor")["location"], "pantry")

    def test_concurrent_edits_duplicate_actions_and_rollback(self):
        until(self.service, lambda s: "o1" in shared(s)["objects"] and shared(s)["objects"]["o1"]["place"])
        act(self.service, "okafor", {"type": "rest"})
        turn = self.service.turn(WORLD)
        move = {"id": "tidy", "version": turn, "action": {"type": "modify_world", "op": "move", "object": "o1",
                                                         "revision": 2, "x": -1.5, "z": 0}}
        with closing(Service(self.db)) as second:
            receipt = self.service.act(WORLD, "okafor", move)
            with self.assertRaisesRegex(Refused, "stale"):
                second.act(WORLD, "okafor", {**move, "id": "rival"})
            self.assertEqual(second.act(WORLD, "okafor", move), receipt)
            with self.assertRaisesRegex(Refused, "changed .*revision 3"):
                second.act(WORLD, "okafor", {**move, "id": "late", "version": turn + 1})
        before = (shared(self.service), self.service.turn(WORLD))
        self.service.db.execute("CREATE TRIGGER failure BEFORE INSERT ON events BEGIN SELECT RAISE(ABORT, 'x'); END")
        with self.assertRaises(sqlite3.IntegrityError):
            act(self.service, "okafor", {"type": "modify_world", "op": "rotate", "object": "o1", "revision": 3,
                                         "rotation": 90})
        self.service.db.execute("DROP TRIGGER failure")
        self.assertEqual((shared(self.service), self.service.turn(WORLD)), before)

    def test_live_and_replayed_object_state_match_before_and_after_each_edit(self):
        snapshots = {}
        last = None
        while (receipt := village_turn(self.service, WORLD, last)) is not None:
            last = receipt["agent"]
            snapshots[receipt["version"]] = shared(self.service)["objects"]
        replay = VillageReplay(self.service.db, WORLD)
        for turn, objects in snapshots.items():
            self.assertEqual(replay.frame(turn)["objects"], objects, turn)
        edits = [e for e in receipts(self.service) if e["action"]["type"] == "modify_world"]
        for edit in edits:
            before, after = replay.frame(edit["version"] - 1), replay.frame(edit["version"])
            self.assertNotEqual(before["objects"], after["objects"])
            self.assertTrue(all(o["created"] < edit["version"] for o in before["objects"].values()))
        self.assertNotIn("o1", replay.frame(2)["objects"])
        self.assertEqual(replay.frame(replay.total)["objects"], self.service.frame(WORLD)["objects"])


class SchedulerTests(unittest.TestCase):
    def setUp(self):
        self.service = Service(":memory:")
        self.addCleanup(self.service.close)

    def live(self, **options):
        options.setdefault("select", lambda *a, **k: (None, "disabled"))
        options.setdefault("design", lambda *a, **k: (None, "disabled"))
        live = VillageLive(self.service, WORLD, interval=0, **options)
        self.addCleanup(live.close)
        return live

    def spin(self, live, until, seconds=5):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            live.tick()
            if until():
                return
            time.sleep(0.002)
        raise AssertionError("timed out")

    def test_a_stalled_designer_never_blocks_others_and_design_jobs_stay_bounded(self):
        gate, running, peak, lock = Event(), [0], [0], Lock()
        self.addCleanup(gate.set)

        def slow_design(brief, **kwargs):
            with lock:
                running[0] += 1
                peak[0] = max(peak[0], running[0])
            gate.wait(10)
            with lock:
                running[0] -= 1
            return None, "timed out"

        live = self.live(design=slow_design, benches=1)
        self.spin(live, lambda: live.read()["designing"] == ["okafor"])
        turn = live.read()["turn"]
        frame = live.read()
        self.assertEqual(frame["agents"]["okafor"]["note"], "Designing the evening pickup shelf")
        # Everyone else is waiting for the shelf; nothing else is ready, so the world holds but doesn't spin.
        for _ in range(50):
            live.tick()
        self.assertEqual(live.read()["turn"], turn)
        gate.set()
        self.spin(live, lambda: "o1" in live.read()["objects"])
        made = next(e for e in receipts(self.service) if kind(e) == "modify_world:create")
        self.assertEqual(made["decision"], "Rules designer after timed out")
        self.assertEqual(peak[0], 1)

    def test_other_agents_keep_moving_while_one_design_stalls(self):
        gate, running, peak, lock = Event(), [0], [0], Lock()
        self.addCleanup(gate.set)
        world, pid, profile = load_persona(COURIER, load_worlds())
        self.service.join(world, pid, profile)
        maker = {**self.service.roster(WORLD)[0]["okafor"], "name": "Hazel", "requests": [], "start": "workshop"}
        maker.pop("avatar")
        self.service.join(WORLD, "hazel", maker)

        def design(brief, **kwargs):
            with lock:
                running[0] += 1
                peak[0] = max(peak[0], running[0])
            if brief["function"] == "shelf":
                gate.wait(10)
            with lock:
                running[0] -= 1
            return None, "timed out"

        live = self.live(design=design, benches=1)
        self.spin(live, lambda: "okafor" in live.read()["designing"])
        self.spin(live, lambda: live.read()["agents"]["hazel"].get("note") == "Waiting for a free design bench")
        frame = live.read()
        self.assertEqual(frame["agents"]["hazel"]["claim"]["title"], "Lantern by the post box")
        moved = {e["agent"] for e in receipts(self.service) if kind(e) != "join"}
        self.assertTrue({"rowan", "hazel"} <= moved)
        self.assertEqual(peak[0], 1)
        gate.set()
        self.spin(live, lambda: {"o1", "o2"} <= set(live.read()["objects"]))
        self.assertEqual(peak[0], 1)
        owners = [s["owner"] for t in shared(self.service)["tasks"].values() for s in t["steps"] if s["owner"]]
        claims = [e for e in receipts(self.service) if kind(e) == "claim"]
        self.assertEqual(len(claims), len(owners))

    def test_model_designs_get_feedback_then_rules_take_over(self):
        floating = {"name": "Shelf", "parts": [
            {"id": "a", "shape": "box", "size": [1, 1, 0.4], "at": [0, 0.5, 0], "color": "#8b5a2b"},
            {"id": "b", "shape": "box", "size": [1, 0.1, 0.4], "at": [0, 2, 0], "color": "#8b5a2b"}]}
        good = {"name": "Leaning shelf", "parts": [
            {"id": "a", "shape": "box", "size": [1.2, 1.4, 0.4], "at": [0, 0.7, 0], "color": "#8b5a2b"},
            {"id": "b", "shape": "cylinder", "radius": 0.06, "height": 0.4, "at": [0, 1.6, 0], "color": "#a33930"}]}
        calls = []

        def model(brief, feedback=None, **kwargs):
            calls.append(feedback)
            return (floating if len(calls) == 1 else good), "qwen3.5:4b"

        live = self.live(design=model)
        self.spin(live, lambda: "o1" in live.read()["objects"])
        self.assertIsNone(calls[0])
        self.assertIn("floats", calls[1]["reason"])
        obj = live.read()["objects"]["o1"]
        self.assertEqual(obj["name"], "Leaning shelf")
        made = next(e for e in receipts(self.service) if kind(e) == "modify_world:create")
        self.assertEqual(made["decision"], "Ollama · qwen3.5:4b designer")

        always_bad = self.live(design=lambda *a, **k: (floating, "qwen3.5:4b"), attempts=2)
        draft, source, _ = always_bad.draft("okafor", {"id": "t9", "need": "repair-table"})
        self.assertEqual(draft["function"], "table")
        self.assertEqual(source, "Rules designer after rejected model designs")

    def test_mesh_failures_feed_back_into_the_design(self):
        class Bench:
            def __init__(self):
                self.seen = []

            def build(self, design):
                self.seen.append(design["name"])
                return ("failed", "cut 'x' leaves nothing") if len(self.seen) == 1 else ("ready", "")

            def request(self, design):
                return "ready"

        reasons = []

        def model(brief, feedback=None, **kwargs):
            reasons.append(feedback and feedback["reason"])
            return designs.propose("shelf", len(reasons)), "qwen3.5:4b"

        live = self.live(design=model, meshes=Bench())
        proposal, source, status = live.draft("okafor", {"id": "t1", "need": "pickup-shelf"})
        self.assertEqual(reasons, [None, "cut 'x' leaves nothing"])
        self.assertEqual((source, status), ("Ollama · qwen3.5:4b designer", "ready"))

    def test_pause_during_generation_holds_the_design_until_resume(self):
        gate = Event()
        self.addCleanup(gate.set)
        live = self.live(design=lambda *a, **k: (gate.wait(10), (None, "disabled"))[1])
        self.spin(live, lambda: "okafor" in live.read()["designing"])
        turn = live.read()["turn"]
        live.status(paused=True)
        gate.set()
        time.sleep(0.2)
        for _ in range(30):
            live.tick()
        self.assertEqual(live.read()["turn"], turn)
        self.assertNotIn("o1", live.read()["objects"])
        live.status(paused=False)
        self.spin(live, lambda: "o1" in live.read()["objects"])

    def test_a_decision_for_an_older_turn_is_discarded(self):
        gate = Event()
        self.addCleanup(gate.set)
        until(self.service, lambda s: s.turn(WORLD) >= 4)
        live = self.live(select=lambda *a, **k: (gate.wait(10), (1, "qwen3:1.7b"))[1])
        live.interval = 3600
        self.spin(live, lambda: live.pending is not None)
        pending_turn = live.pending[1]
        manual = act(self.service, "juniper", {"type": "travel", "target": "pantry"})
        live.tick()
        self.assertEqual(live.read()["turn"], pending_turn + 1)
        self.assertEqual(live.pending[1], pending_turn + 1)
        gate.set()
        live.interval = 0
        live.next_at = 0
        self.spin(live, lambda: live.read()["turn"] >= pending_turn + 2)
        self.assertEqual(self.service.event(WORLD, "juniper", pending_turn + 1), manual)

    def test_village_choices_send_labels_not_private_state(self):
        until(self.service, lambda s: s.turn(WORLD) >= 2)
        live = self.live()
        data = live.data
        choices, _ = village.menu(live.pack, data["roster"], data["shared"], "okafor", data["states"]["okafor"])
        view = live._view("okafor", choices)
        payload = ollama.payload(view, choices, "qwen3:1.7b")
        context = json.loads(payload["messages"][1]["content"])
        self.assertEqual(context["name"], "Mr. Okafor")
        self.assertEqual(context["choices"], view["labels"])
        self.assertNotIn("journal", payload["messages"][1]["content"])


class ModelDesignTests(unittest.TestCase):
    brief = {"title": "Shelf", "brief": "b", "function": "shelf", "maker": "Mr. Okafor", "max": [3, 2.6, 1.6]}

    @patch.dict(os.environ, OWS_MODEL="auto")
    @patch("simulator.ollama.query")
    def test_design_uses_the_schema_and_returns_untrusted_data(self, query):
        design = designs.propose("shelf", 1)
        query.side_effect = [{"models": [{"name": "qwen3.5:4b"}]},
                             {"done": True, "message": {"content": json.dumps(design)}}]
        raw, model = ollama.design(self.brief, feedback={"design": {"x": 1}, "reason": "floats"})
        self.assertEqual((raw, model), (design, "qwen3.5:4b"))
        request = query.call_args.args[2]
        self.assertEqual(request["format"], designs.schema())
        self.assertIn("rejected: floats", request["messages"][-1]["content"])
        query.side_effect = [{"models": [{"name": "qwen3.5:4b"}]}, {"done": True, "message": {"content": "[1,2]"}}]
        self.assertEqual(ollama.design(self.brief), (None, "invalid reply"))
        with patch.dict(os.environ, OWS_MODEL="off"):
            self.assertEqual(ollama.design(self.brief), (None, "disabled"))


class MeshTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.directory = Path(tmp.name)

    def fake(self, body):
        script = self.directory / "fake-sculta"
        script.write_text(f"#!{sys.executable}\nimport sys, time\n{body}\n")
        script.chmod(script.stat().st_mode | stat.S_IEXEC)
        return str(script)

    def test_worker_failures_are_reported_not_cached(self):
        design = designs.propose("shelf", "mesh")
        for body, expected in [
            ("print(\"ERR: line 3: invariant violation on 'p2': empty result\"); sys.exit(3)", "invariant violation on 'board-1'"),
            ("time.sleep(5)", "longer than 1 s"),
            ("open(sys.argv[sys.argv.index('--out') + 1], 'w').write('not a glb')", "not a valid GLB"),
            ("pass", "without writing a mesh"),
        ]:
            with self.subTest(expected=expected):
                meshes = Meshes(self.directory / "cache", self.fake(body), timeout=1)
                status, message = meshes.build(design)
                self.assertEqual(status, "failed")
                self.assertIn(expected, message)
                self.assertEqual(meshes.status(designs.digest(design)), "failed")
                self.assertFalse(meshes.path(designs.digest(design)).exists())
        with patch.dict(os.environ, OWS_SCULTA="off"):
            self.assertEqual(Meshes(self.directory / "off").build(design)[0], "unavailable")
        with self.assertRaises(ValueError):
            Meshes(self.directory / "cache", None).path("../escape")

    @unittest.skipUnless(SCULTA, "Sculta is not installed")
    def test_sculta_builds_glbs_in_y_up_metres(self):
        meshes = Meshes(self.directory / "cache", SCULTA)
        for function in designs.FUNCTIONS:
            design = designs.propose(function, "real")
            self.assertEqual(meshes.build(design), ("ready", ""))
            data = meshes.path(designs.digest(design)).read_bytes()
            self.assertEqual(data[:4], b"glTF")
            length = int.from_bytes(data[12:16], "little")
            gltf = json.loads(data[20:20 + length])
            names = {m["name"] for m in gltf["materials"]}
            self.assertTrue(names <= {p["id"] for p in design["parts"]})
            highs = [a["max"][1] for a in gltf["accessors"] if "max" in a and len(a["max"]) == 3]
            self.assertAlmostEqual(max(highs), design["size"][1], delta=0.02)


class CompatibilityTests(unittest.TestCase):
    def test_an_original_save_still_opens_and_gains_the_village(self):
        with TemporaryDirectory() as tmp:
            directory, db = Path(tmp) / "classic", Path(tmp) / "old.sqlite3"
            directory.mkdir()
            for name in ("north-pole-millbrook.json", "breakwater.json"):
                shutil.copy(DEFAULT_WORLDS / name, directory / name)
            scope = ("north-pole-millbrook", "juniper")
            with closing(Service(db, directory)) as old:
                from simulator.engine import choose
                for n in range(5):
                    old.act(*scope, {"id": str(n), "version": n, "action": choose(old.snapshot(*scope))})
                saved = old.snapshot(*scope)
                old.db.executescript("DROP TABLE shared; DROP TABLE roster;")
            with closing(Service(db)) as new:
                self.assertEqual(new.snapshot(*scope), saved)
                self.assertEqual(new.turn(WORLD), 0)
                self.assertEqual(len(settle(new, WORLD)), len(settle(Service(":memory:"), WORLD)))
                self.assertEqual(new.snapshot(*scope), saved)
            self.assertEqual(recording(*scope, database=db).total, 5)

    def test_cli_adds_a_persona_runs_and_shows_the_village(self):
        with TemporaryDirectory() as tmp:
            db = Path(tmp) / "cli.sqlite3"

            def cli(*args):
                return subprocess.check_output([sys.executable, "-m", "simulator", "--db", db, *args], text=True,
                                               env={**os.environ, "OWS_SCULTA": "off"})

            out = cli("--persona", str(COURIER), "run", "--world", WORLD, "--steps", "5")
            self.assertIn("Rowan Birch arrived at North Pole Post Box.", out)
            self.assertNotIn("arrived", cli("--persona", str(COURIER), "run", "--world", WORLD, "--steps", "1"))
            frame = json.loads(cli("show", "--world", WORLD, "--agent", "rowan"))
            self.assertEqual((frame["agent"], frame["turn"]), ("rowan", 7))
            self.assertIn("Everyone is waiting for news.", cli("run", "--world", WORLD, "--steps", "500"))
            self.assertIn("Dear Santa", cli("demo", "--world", WORLD, "--steps", "60"))


if __name__ == "__main__":
    unittest.main()

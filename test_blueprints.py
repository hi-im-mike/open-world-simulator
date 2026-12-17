import json
import unittest
from itertools import combinations
from tempfile import TemporaryDirectory

from simulator import blueprints, designs, meshes


KINDS = ("ferry", "mill", "exchange")
MODULES = ("banner", "lantern", "canopy", "cargo", "finial")
LIMITS = (3.2, 3.2, 2.2)
COLORS = ("#f52940", "#3230e1", "#45cb80", "#daf100", "#bb66ac")


def project(kind, modules):
    return {"kind": kind, "title": "North Quay", "color": "#1478AB", "modules": list(modules),
            "contributions": [{"color": color} for color in COLORS]}


def variants():
    for kind in KINDS:
        for count in (1, 2, 3):
            for modules in combinations(MODULES, count):
                yield kind, modules


class BlueprintTests(unittest.TestCase):
    def test_all_module_combinations(self):
        for kind, modules in variants():
            with self.subTest(kind=kind, modules=modules):
                obj = blueprints.design(project(kind, modules))
                self.assertEqual(obj["function"], kind)
                self.assertEqual(obj["name"], "North Quay")
                self.assertEqual(obj, designs.canonical(obj, limits=LIMITS))
                self.assertEqual(obj, blueprints.design(project(kind, reversed(modules))))
                self.assertTrue(all(0 < size <= limit for size, limit in zip(obj["size"], LIMITS)))
                parts = obj["parts"]
                self.assertLessEqual(len(parts), designs.MAX_PARTS)
                self.assertFalse(any(p["cut"] for p in parts))
                self.assertEqual({p["id"] for p in parts} & set(MODULES), set(modules))
                self.assertTrue({*COLORS, "#1478ab"} <= {p["color"] for p in parts})

    def test_only_first_three_choices_and_fallback_palette(self):
        for kind in KINDS:
            with self.subTest(kind=kind):
                raw = project(kind, MODULES)
                raw["contributions"] = []
                expected = blueprints.design({**raw, "modules": list(MODULES[:3])})
                self.assertEqual(blueprints.design(raw), expected)
                raw["contributions"].append({"color": "#abc123"})
                self.assertIn("#abc123", {p["color"] for p in blueprints.design(raw)["parts"]})

    @unittest.skipUnless(meshes.discover(), "Sculta is not installed")
    def test_sculta_preserves_parts_and_bounds(self):
        with TemporaryDirectory() as tmp:
            cache = meshes.Meshes(tmp)
            self.addCleanup(cache.close)
            for kind, modules in variants():
                with self.subTest(kind=kind, modules=modules):
                    obj = blueprints.design(project(kind, modules))
                    self.assertEqual(cache.build(obj), ("ready", ""))
                    data = cache.path(designs.digest(obj)).read_bytes()
                    scene = json.loads(data[20:20 + int.from_bytes(data[12:16], "little")])
                    self.assertCountEqual([m["name"] for m in scene["materials"]],
                                          [p["id"] for p in obj["parts"]])
                    positions = [scene["accessors"][p["attributes"]["POSITION"]]
                                 for mesh in scene["meshes"] for p in mesh["primitives"]]
                    for axis, size in enumerate(obj["size"]):
                        low = min(a["min"][axis] for a in positions)
                        high = max(a["max"][axis] for a in positions)
                        self.assertAlmostEqual(low, 0 if axis == 1 else -size / 2, delta=.002)
                        self.assertAlmostEqual(high - low, size, delta=.002)


if __name__ == "__main__":
    unittest.main()

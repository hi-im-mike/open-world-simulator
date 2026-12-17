// node --test test_terrain.mjs — use the browser's actual terrain generator, no WebGL required.
import assert from "node:assert/strict";
import test from "node:test";

globalThis.matchMedia = () => ({matches: false});
const {landscape, ferryBerth} = await import("./simulator/web/terrain.js");

test("the entire hull must clear both banks and the bridge", () => {
  const cells = new Map();
  for (let x = -7; x <= 7; x++) for (let z = 9; z <= 11; z++) {
    cells.set(`${x},${z}`, {water: true, y: -.44});
  }
  const berth = () => ferryBerth(cells, () => 10, [3.132, 3.105, 1.16]);
  assert.deepEqual(berth(), {x: -5, y: -.52, z: 10});
  cells.get("-7,9").water = false;
  assert.equal(berth().x, 5);
  cells.get("7,11").reserved = true;
  assert.equal(berth(), null);
});

test("the five Millbrook ferry regions have clear berths, not the z=7.5 construction lot", () => {
  const places = {pantry: {at: [0, 8], size: [6, 4]}};
  for (const [id, seed, biome] of [
    ["home", 2498649215, "meadow"], ["r10", 2838398198, "desert"], ["r12", 4290539840, "meadow"],
    ["r8", 4158055473, "forest"], ["r13", 3550379999, "islands"],
  ]) {
    const {berth} = landscape({seed, biome, settlement: {color: "#ffaa33"}, deposits: {}},
                              id === "home" ? places : {}, id);
    assert.ok(berth && berth.z >= (id === "home" ? 13 : 10));
    assert.ok(Math.abs(berth.x) > 3 && Math.abs(berth.y + .44) < .15);
  }
});

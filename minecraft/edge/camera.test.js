import { expect, test, vi } from "vitest";
import { aim, follow, framing } from "./public/minecraft/camera.js";

const crew = [
  [195003, -52, -70050], [195024, 68, -70004], [195043.5, 317, -70036],
  [195016, 128, -70016], [195022, 74, -70009],
].map(([x, y, z]) => ({ x, y, z }));

test("BlueMap tracks arbitrary elevations and permits a wide group frame", () => {
  const mapHeight = { getSuggestedHeight: () => 3 };
  const controlsManager = { position: { set: vi.fn() } };
  const mapViewer = { controlsManager, loadMapArea: vi.fn() };
  const bluemap = { mapViewer, mapControls: { mapHeight, maxDistance: 128 } };
  const group = framing(crew, 1.4);
  aim(bluemap, group);
  expect(controlsManager.position.set).toHaveBeenCalledWith(195023.25, 133.5, -70027);
  expect(mapHeight.getSuggestedHeight()).toBe(133.5);
  expect(mapViewer.loadMapArea).toHaveBeenCalledWith(195023.25, -70027);
  expect(bluemap.mapControls.maxDistance).toBeGreaterThanOrEqual(group.distance);
  aim(bluemap, framing([crew[0]], 1.4));
  expect(mapHeight.getSuggestedHeight()).toBe(-51);
  aim(bluemap, framing([crew[2]], 1.4));
  expect(controlsManager.position.set).toHaveBeenLastCalledWith(195043.5, 318, -70036);
  expect(mapHeight.getSuggestedHeight()).toBe(318);
  expect(controlsManager.distance).toBe(5);
  expect(controlsManager.angle).toBeGreaterThan(1);
});

test("follow retains zoom and orbit through elevation changes; panning parks until reframe", () => {
  const initial = framing([crew[0]], 1.5);
  const controls = { ...initial, position: { ...initial }, rotation: 1, angle: .8, distance: 16 };
  const moved = follow([{ ...crew[0], y: 141 }], 1.5, controls, initial);
  expect(moved).toEqual({ ...initial, y: 142, rotation: 1, angle: .8, distance: 16 });
  controls.position.x++;
  expect(follow([crew[3]], 1.5, controls, moved)).toBeNull();
  expect(follow([crew[3]], 1.5, controls, null)).toEqual(framing([crew[3]], 1.5));
  const group = follow(crew, 1.5, controls, null);
  const parked = { ...group, position: group, distance: 40 };
  expect(follow(crew, .5, parked, group)).toBeNull();
  expect(follow(crew, .5, { ...group, position: group }, group)).toEqual(framing(crew, .5));
});

test.each([0.4, 0.7, 1, 1.4, 2])("the full group opens inside the 75° perspective at aspect %s", aspect => {
  const view = framing(crew, aspect);
  const { angle, rotation, distance } = view;
  for (const a of crew) for (const offset of [0, 2.25]) {
    const dx = a.x - view.x, dz = a.z - view.z;
    const across = dx * Math.cos(rotation) + dz * Math.sin(rotation);
    const forward = dx * Math.sin(rotation) - dz * Math.cos(rotation);
    const height = a.y + offset - view.y;
    const depth = distance + forward * Math.sin(angle) - height * Math.cos(angle);
    const half = depth * Math.tan(75 * Math.PI / 360);
    expect(Math.abs(across)).toBeLessThan(half * aspect * 0.85);
    expect(Math.abs(forward * Math.cos(angle) + height * Math.sin(angle))).toBeLessThan(half * 0.85);
  }
});

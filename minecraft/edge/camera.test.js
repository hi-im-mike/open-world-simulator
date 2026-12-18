import { expect, test, vi } from "vitest";
import { aim, framing } from "./public/minecraft/camera.js";

const crew = [[-1, -1], [-8, 5], [12, -3], [-1, -4], [-11, 5]].map(([x, z]) => ({ x, y: -60, z }));

test("BlueMap's per-frame terrain control keeps the target above the negative-Y deck", () => {
  const mapHeight = { getSuggestedHeight: () => 3 };
  const controlsManager = { position: { set: vi.fn() } };
  const mapViewer = { controlsManager, loadMapArea: vi.fn() };
  const bluemap = { mapViewer, mapControls: { mapHeight } };
  aim(bluemap, framing(crew, 1.4));
  expect(controlsManager.position.set).toHaveBeenCalledWith(0.5, -59, 0.5);
  expect(mapHeight.getSuggestedHeight()).toBe(-59);
  expect(mapViewer.loadMapArea).toHaveBeenCalledWith(0.5, 0.5);
  aim(bluemap, framing([crew[2]], 1.4));
  expect(controlsManager.position.set).toHaveBeenLastCalledWith(12, -59, -3);
  expect(controlsManager.distance).toBe(5);
  expect(controlsManager.angle).toBeGreaterThan(1);
});

test.each([0.7, 1, 1.4, 2])("the full group opens inside the 75° perspective at aspect %s", aspect => {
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

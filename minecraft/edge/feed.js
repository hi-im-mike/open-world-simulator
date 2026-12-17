const ids = ["juniper", "mei", "okafor", "tasha", "norm"];

export class InvalidFeed extends Error {}

function check(ok) {
  if (!ok) throw new InvalidFeed();
}

function integer(value, min = 0, max = Number.MAX_SAFE_INTEGER) {
  check(Number.isSafeInteger(value) && value >= min && value <= max);
  return value;
}

function text(value, limit) {
  check(typeof value === "string" && value.trim() && value.length <= limit);
  check(!/[\x00-\x1f\x7f<>]/.test(value));
  return value;
}

function tuple(value, size) {
  check(Array.isArray(value) && value.length === size);
  return value;
}

function agent(value, index) {
  check(value?.id === ids[index]);
  const { id, name, role, goal, color } = value;
  check(typeof color === "string" && /^#[0-9a-f]{6}$/i.test(color));
  return { id, name: text(name, 64), role: text(role, 96), goal: text(goal, 512), color };
}

function frame(value) {
  check(ids.includes(value?.actor) && typeof value.delivered === "boolean");
  const positions = tuple(value.positions, ids.length).map(position => {
    const [x, z] = tuple(position, 2);
    return [integer(x, -8, 17), integer(z, -7, 7)];
  });
  return {
    tick: integer(value.tick),
    actor: value.actor,
    action: text(value.action, 128),
    // Walking waypoints record positions without a new journal entry.
    journal: value.journal === "" ? "" : text(value.journal, 512),
    positions,
    deck: integer(value.deck, 0, 20),
    lights: integer(value.lights, 0, 2),
    crossed: integer(value.crossed, 0, ids.length),
    delivered: value.delivered,
  };
}

// Only these fields may leave the plugin boundary, including inside nested arrays.
export function publicFeed(value) {
  check(typeof value?.paused === "boolean");
  check(Array.isArray(value.frames) && value.frames.length <= 100);
  const occupied = new Set();
  const terrain = tuple(value.terrain, 390).map(cell => {
    const [x, y, z, kind] = tuple(cell, 4);
    integer(x, -8, 17);
    integer(y, -2, 8);
    integer(z, -7, 7);
    check(typeof kind === "string" && /^[a-z][a-z0-9_]{0,63}$/.test(kind));
    occupied.add(`${x},${z}`);
    return [x, y, z, kind];
  });
  check(occupied.size === terrain.length);
  return {
    updated: integer(value.updated, 0, 8.64e15),
    terrainAt: integer(value.terrainAt, 0, 8.64e15),
    paused: value.paused,
    agents: tuple(value.agents, ids.length).map(agent),
    frames: value.frames.map(frame),
    terrain,
  };
}

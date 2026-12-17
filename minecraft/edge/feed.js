export const ids = ["juniper", "mei", "okafor", "tasha", "norm"];
const actions = ["explore", "survey", "rest", "gather", "stock", "build", "light", "deliver", "petition", "waiting"];
const sources = ["foundry", "rules", "waiting"];
const results = ["success", "blocked", "stale", "pending", "waiting"];

export class InvalidFeed extends Error {}

function check(ok) {
  if (!ok) throw new InvalidFeed();
}

function marker(value) {
  check(ids.includes(value?.id));
  const { id, x, y, z, action, source, decisionId, result } = value;
  check([x, y, z].every(n => Number.isFinite(n) && Math.abs(n) <= 30_000_000));
  check(actions.includes(action) && sources.includes(source) && results.includes(result));
  check(typeof decisionId === "string" && (decisionId === "" ||
    (decisionId.startsWith(id + ":") && /^[1-9]\d{0,18}$/.test(decisionId.slice(id.length + 1)))));
  return { id, x, y, z, action, source, decisionId, result };
}

// Rebuild the public representation. Never store player data, free text, or private fields.
export function publicFeed(value) {
  check(Number.isSafeInteger(value?.time) && value.time > 0 && value.time <= 8.64e15);
  check(typeof value.paused === "boolean" && typeof value.modelOff === "boolean");
  check(Array.isArray(value.actors) && value.actors.length === ids.length);
  const actors = value.actors.map(marker);
  check(new Set(actors.map(actor => actor.id)).size === ids.length);
  return { time: value.time, paused: value.paused, modelOff: value.modelOff, actors };
}

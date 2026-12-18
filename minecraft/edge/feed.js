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

// Match only the machine-written field notes in experience.record. Never
// publish the original text, council terms, goals, player names or receipts.
const note = /^([a-z]+) (success|blocked) at \((-?\d{1,3}), (-?\d{1,3})\)(?: for the (bridge|depot haystack|riverbank bench))?; \d{1,2} shared planks(?:\. |$)/;

export function publicJournal(activity) {
  if (!Array.isArray(activity)) return [];
  const journal = [];
  for (const row of activity.slice(-20).reverse()) {
    if (!ids.includes(row?.agent) || !Number.isSafeInteger(row.turn) || row.turn < 1 ||
        typeof row.text !== "string" || journal.some(entry => entry.turn === row.turn)) continue;
    // Crafting is journaled by both the explorer and Vulcan on the same turn.
    const match = note.exec(row.text);
    if (!match) continue;
    const [, action, result, east, south, project] = match;
    const x = Number(east), z = Number(south);
    if (!actions.includes(action) || action === "waiting" || x < -128 || x >= 128 || z < -128 || z >= 128) continue;
    journal.push({ id: row.agent, turn: row.turn, action, result, x, z, project: project ?? null });
  }
  return journal;
}

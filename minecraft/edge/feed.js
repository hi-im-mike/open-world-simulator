export const ids = ["juniper", "mei", "okafor", "tasha", "norm"];
const actions = ["explore", "chop", "mine", "forage", "eat", "shelter", "rest", "waiting"];
const sources = ["foundry", "rules", "waiting"];
const results = ["success", "blocked", "stale", "pending", "waiting"];

export class InvalidFeed extends Error {}

function check(ok) {
  if (!ok) throw new InvalidFeed();
}

function marker(value) {
  check(ids.includes(value?.id));
  const { id, x, y, z, action, source, decisionId, result, food, wood, stone } = value;
  check([x, y, z].every(n => Number.isFinite(n) && Math.abs(n) <= 30_000_000));
  check([food, wood, stone].every(n => Number.isSafeInteger(n) && n >= 0) && food <= 20);
  check(actions.includes(action) && sources.includes(source) && results.includes(result));
  check(typeof decisionId === "string" && (decisionId === "" ||
    (decisionId.startsWith(id + ":") && /^[1-9]\d{0,18}$/.test(decisionId.slice(id.length + 1)))));
  return { id, x, y, z, action, source, decisionId, result, food, wood, stone };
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

// Match the complete machine-written line from experience.record. The public
// journal contains only these facts, never the original log, speaker or advice.
const note = /^([a-z]+) (success|blocked) at \((-?\d{1,8}), (-?\d{1,8})\); wood: (\d{1,10})$/;

export function publicJournal(activity) {
  if (!Array.isArray(activity)) return [];
  const journal = [];
  for (const row of activity.slice(-20).reverse()) {
    if (!ids.includes(row?.agent) || !Number.isSafeInteger(row.turn) || row.turn < 1 ||
        typeof row.text !== "string" || journal.some(entry => entry.turn === row.turn)) continue;
    const match = note.exec(row.text);
    if (!match) continue;
    const [, action, result, east, south, stock] = match;
    const x = Number(east), z = Number(south), wood = Number(stock);
    if (!actions.includes(action) || action === "waiting" || wood >= 2 ** 31 ||
        Math.abs(x) > 30_000_000 || Math.abs(z) > 30_000_000) continue;
    journal.push({ id: row.agent, turn: row.turn, action, result, x, z, wood });
  }
  return journal;
}

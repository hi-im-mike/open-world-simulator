// Project evidence is part of the original event. Format it without rewriting
// the saved proposal, its replay validation or its measured outcomes.
export function projectText(text) {
  return text.replace(/\b(\d+) local (food|warmth|repairs|travel|company) needs below 60\b/g,
    (_, n, need) => `${n} local ${need === "repairs" ? "repair" : need} need${n === "1" ? "" : "s"} below 60`)
    .replace(/\b(\d+) recorded crossings\b/g,
      (_, n) => `${n} crossing${n === "1" ? "" : "s"} recorded before the proposal`);
}

export function ferryTotal(count) {
  return `${count} lifetime ferry crossing${count === 1 ? "" : "s"}`;
}

export function deliverySample(served) {
  // The simulator retains 96 results; the public board exposes at most 40,
  // and only after publication. Use the aggregate, never the board rows.
  if (!served) return "No completed deliveries yet.";
  if (served > 96) return `Based on the latest 96 of ${served} deliveries.`;
  return `Based on ${served} ${served === 1 ? "delivery" : "deliveries"}.`;
}

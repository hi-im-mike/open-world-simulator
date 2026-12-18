import { expect, test } from "vitest";
import { ids, publicJournal } from "./feed.js";
import { crew, decisionLabel, fieldNote, supplies } from "./public/minecraft/explorers.js";

test("all five explorers have distinct identities, goals and public journal entries", () => {
  expect([...crew.keys()]).toEqual(ids);
  for (const key of ["name", "role", "bio", "goal", "color"]) {
    expect(new Set([...crew.values()].map(person => person[key]).filter(Boolean)).size).toBe(5);
  }
  const activity = ids.map((agent, i) => ({
    agent, turn: i + 1, text: "shelter success at (-1289, 208); wood: 0",
  }));
  const notes = publicJournal(activity);
  expect(notes.map(row => row.id)).toEqual([...ids].reverse());
  expect(fieldNote(notes[0])).toBe("Made shelter at X -1289, Z 208. Wood: 0.");
  expect(fieldNote({ ...notes[0], result: "blocked" })).not.toContain("Made");
  for (const action of ["explore", "chop", "mine", "forage", "eat", "shelter", "rest"]) {
    expect(fieldNote({ ...notes[0], action })).not.toContain("undefined");
  }
});

test("distinguishes reflexes from decisions and shows zero supplies", () => {
  expect(decisionLabel({ action: "eat", decisionId: "" })).toBe("Local reflex");
  expect(decisionLabel({ action: "waiting", decisionId: "" })).toBe("No decision yet");
  expect(decisionLabel({ action: "eat", decisionId: "mei:12" })).toBe("mei:12");
  expect(supplies({ food: 0, wood: 12, stone: 0 })).toBe("Food 0/20 · Wood 12 · Stone 0");
});

test("ignore outdated, non-journal and free-text activity", () => {
  expect(publicJournal(undefined)).toEqual([]);
  const note = { agent: "norm", turn: 1, text: "eat success at (13, -2); wood: 0" };
  expect(publicJournal([note, ...Array(20).fill({ ...note, text: note.text + " private" })])).toEqual([]);
  for (const text of [
    "eat success at (13, -2); wood: -1", "eat success at (13, -2); wood: 2147483648",
    "waiting success at (13, -2); wood: 1", "mine stale at (13, -2); wood: 1",
    "explore success at (13, -2); 0 shared planks", "private " + note.text,
  ]) expect(publicJournal([{ ...note, text }])).toEqual([]);
});

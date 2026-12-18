import { expect, test } from "vitest";
import { ids, publicJournal } from "./feed.js";
import { crew, fieldNote } from "./public/minecraft/explorers.js";

test("all five explorers have distinct identities, goals and public journal entries", () => {
  expect([...crew.keys()]).toEqual(ids);
  for (const key of ["name", "role", "bio", "goal", "color"]) {
    expect(new Set([...crew.values()].map(person => person[key]).filter(Boolean)).size).toBe(5);
  }
  const activity = ids.map((agent, i) => ({
    agent, turn: i + 1, text: "build success at (12, 2) for the riverbank bench; 0 shared planks",
  }));
  const notes = publicJournal(activity);
  expect(notes.map(row => row.id)).toEqual([...ids].reverse());
  expect(fieldNote(notes[0])).toBe("Placed a hay bale for the riverbank bench at the east bank (12, 2).");
  expect(fieldNote({ ...notes[0], project: "bridge" })).toContain("a plank");
  expect(fieldNote({ ...notes[0], result: "blocked" })).not.toContain("Placed");
});

test("ignore outdated, non-journal and free-text activity", () => {
  expect(publicJournal(undefined)).toEqual([]);
  const note = { agent: "norm", turn: 1, text: "deliver success at (13, -2); 0 shared planks" };
  expect(publicJournal([note, ...Array(20).fill({ ...note, text: note.text + " private" })])).toEqual([]);
});

import assert from "node:assert/strict";
import test from "node:test";
import {deliverySample, ferryTotal, projectText} from "./simulator/web/town-text.js";

test("existing project records and new proposals use grammatical need counts", () => {
  assert.equal(projectText("Millbrook: 2 local repairs needs below 60 · 3 pine"),
    "Millbrook: 2 local repair needs below 60 · 3 pine");
  assert.equal(projectText("1 local warmth needs below 60"), "1 local warmth need below 60");
  assert.equal(projectText("1 local repairs needs below 60"), "1 local repair need below 60");
});

test("pre-proposal traffic is different from recorded ferry use", () => {
  assert.equal(projectText("Millbrook: 4 recorded crossings · 4 pine"),
    "Millbrook: 4 crossings recorded before the proposal · 4 pine");
  assert.equal(ferryTotal(78), "78 lifetime ferry crossings");
  assert.equal(ferryTotal(1), "1 lifetime ferry crossing");
});

test("wait and ratings label the actual history window, not public board rows", () => {
  assert.equal(deliverySample(0), "No completed deliveries yet.");
  assert.equal(deliverySample(1), "Based on 1 delivery.");
  assert.equal(deliverySample(67), "Based on 67 deliveries.");
  assert.equal(deliverySample(96), "Based on 96 deliveries.");
  assert.equal(deliverySample(120), "Based on the latest 96 of 120 deliveries.");
});

// Question logic: self-ratings, the stored answer record, and what order things are shown in.
const test = require("node:test");
const assert = require("node:assert/strict");
globalThis.window = globalThis;
globalThis.ExplainGrading = require("../grading.js");
const Q = require("../questions.js");
const sample = require("../../tests/fixtures/sample/lesson.json").questions;
const question = (id) => sample.find((q) => q.id === id);

// Math.random with a fixed seed, so a failure repeats.
function seedRandom(t) {
  let s = 1;
  t.mock.method(Math, "random", () => { s = (s * 16807) % 2147483647; return s / 2147483647; });
}

test("flashcard self-rating maps to correctness", () => {
  assert.equal(Q.selfCorrect(1), 0);
  assert.equal(Q.selfCorrect(2), 0.5);
  assert.equal(Q.selfCorrect(3), 1);
  assert.equal(Q.selfCorrect(4), 1);
});

test("move swaps within bounds", () => {
  assert.deepEqual(Q.move(["a", "b", "c"], 1, -1), ["b", "a", "c"]);
  assert.deepEqual(Q.move(["a", "b", "c"], 0, -1), ["a", "b", "c"]);
  assert.deepEqual(Q.move(["a", "b", "c"], 2, 1), ["a", "b", "c"]);
});

test("answer payload for a page-graded format", () => {
  const p = Q.answerPayload("lesson", { format: "short_answer" }, "x", 1, 4, 3000);
  assert.deepEqual(p, { phase: "lesson", format: "short_answer", response: "x", correct: 1, graded_by: "page",
    confidence: 4, latency_ms: 3000, fsrs_rating: 4 });
});

test("UI phase 'questions' is sent as wire phase 'lesson'", () => {
  assert.equal(Q.answerPayload("questions", { format: "short_answer" }, "x", 1, 3, 15000).phase, "lesson");
  assert.equal(Q.answerPayload("pre", { format: "short_answer" }, "x", 1, 3, 15000).phase, "pre");
});

test("an order question starts in any order except the answer and its exact reverse", (t) => {
  seedRandom(t);
  const starts = new Set();
  for (let i = 0; i < 1000; i++) starts.add(Q.startOrder(question("q-order")).join(" "));
  assert.equal(starts.has("parse collect imports bases"), false, "started solved");
  assert.equal(starts.has("bases imports collect parse"), false, "started one full flip from solved");
  assert.equal(starts.size, 22); // four items have 24 orders
});

test("the right option is as likely in one place as in another", (t) => {
  seedRandom(t);
  const places = [0, 0, 0];
  for (let i = 0; i < 3000; i++) places[Q.shuffle(question("q-mc").choices).findIndex((c) => c.id === "a")]++;
  places.forEach((n, place) => assert.ok(n > 900 && n < 1100, `place ${place + 1}: ${n} of 3000`));
});

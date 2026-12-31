const test = require("node:test");
const assert = require("node:assert/strict");
const G = require("../grading.js");

const mc = { format: "multiple_choice", answer_key: "a", choices: [{ id: "a" }, { id: "b" }, { id: "c" }] };

test("normalize", () => {
  assert.equal(G.normalize('  "Shop/Models.py" . '), "shop/models.py");
  assert.equal(G.normalize("a\n  b"), "a b");
});

test("choice", () => {
  assert.equal(G.gradeChoice(mc, "a"), 1);
  assert.equal(G.gradeChoice(mc, "b"), 0);
});

test("short answer uses accepted alternatives", () => {
  const q = { answer_key: "shop/models.py", accepted: ["models.py"] };
  assert.equal(G.gradeShort(q, " 'shop/models.py' "), 1);
  assert.equal(G.gradeShort(q, "MODELS.PY"), 1);
  assert.equal(G.gradeShort(q, "shop/api.py"), 0);
});

test("click lines", () => {
  const q = { answer_lines: [{ path: "a.py", start: 7, end: 8 }] };
  assert.equal(G.gradeLines(q, "a.py", 8), 1);
  assert.equal(G.gradeLines(q, "a.py", 9), 0);
  assert.equal(G.gradeLines(q, "b.py", 7), 0);
});

test("order partial credit", () => {
  const q = { answer_order: ["a", "b", "c", "d"] };
  assert.equal(G.gradeOrder(q, ["a", "b", "c", "d"]), 1);
  assert.equal(G.gradeOrder(q, ["a", "b", "d", "c"]), 0.5);
  assert.equal(G.gradeOrder(q, ["d", "c", "b", "a"]), 0);
});

test("fsrs rating mapping", () => {
  assert.equal(G.fsrsRating({ correct: 0, confidence: 4, latencyMs: 1000 }), 1);
  assert.equal(G.fsrsRating({ correct: 0.5, confidence: 4, latencyMs: 1000 }), 2);
  assert.equal(G.fsrsRating({ correct: 1, confidence: 2, latencyMs: 1000 }), 2);
  assert.equal(G.fsrsRating({ correct: 1, confidence: 4, latencyMs: 60000 }), 2);
  assert.equal(G.fsrsRating({ correct: 1, confidence: 3, latencyMs: 15000 }), 3);
  assert.equal(G.fsrsRating({ correct: 1, confidence: 4, latencyMs: 5000 }), 4);
  assert.equal(G.fsrsRating({ correct: 1, confidence: null, latencyMs: 5000 }), 3);
});

test("click lines only count in the current (new-side) view", () => {
  const q = { answer_lines: [{ path: "a.py", start: 7, end: 8 }] };
  assert.equal(G.gradeLines(q, "a.py", 7, "old"), 0);
  assert.equal(G.gradeLines(q, "a.py", 7, "new"), 1);
});

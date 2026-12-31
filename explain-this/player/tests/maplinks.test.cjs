// Intent: "Every file and line opens in the reader's editor", and the page's
// header: "52 files", "4,085 lines added", "all accounted for".
const test = require("node:test");
const assert = require("node:assert/strict");
const L = require("../maplinks.js");

const VSCODE = "vscode://file/{path}:{line}";

test("a place opens at its file and line in the editor the settings name", () => {
  const place = { path: "explain_this/verify/runners.py", line: 64 };
  assert.equal(
    L.editorUrl(VSCODE, "/Users/sam/code/explain-this", place),
    "vscode://file//Users/sam/code/explain-this/explain_this/verify/runners.py:64",
  );
  assert.equal(
    L.editorUrl("cursor://file/{path}:{line}", "/Users/sam/code/explain-this", place),
    "cursor://file//Users/sam/code/explain-this/explain_this/verify/runners.py:64",
  );
});

test("a file with no line opens at its first line", () => {
  assert.equal(L.editorUrl(VSCODE, "/srv/shop", { path: "uv.lock", line: null }), "vscode://file//srv/shop/uv.lock:1");
});

test("spaces and other characters a URL cannot hold are escaped, slashes are kept", () => {
  assert.equal(
    L.editorUrl(VSCODE, "/Users/sam/My Projects/shop", { path: "docs/release notes.md", line: 3 }),
    "vscode://file//Users/sam/My%20Projects/shop/docs/release%20notes.md:3",
  );
});

test("a Windows folder becomes a URL path with its drive letter", () => {
  assert.equal(
    L.editorUrl(VSCODE, "C:\\code\\shop\\", { path: "shop/pricing.py", line: 12 }),
    "vscode://file//C:/code/shop/shop/pricing.py:12",
  );
});

test("a link reads as the file and line it opens", () => {
  assert.equal(L.placeLabel({ path: "shop/coupons.py", line: 6 }), "shop/coupons.py:6");
  assert.equal(L.placeLabel({ path: "uv.lock", line: null }), "uv.lock");
});

test("the header counts files and lines and says every file is accounted for", () => {
  assert.deepEqual(L.totalsParts({ files: 52, added: 4085, removed: 0 }, 0), [
    "52 files",
    "4,085 lines added",
    "all accounted for",
  ]);
});

test("the header says how many files were not read, and counts removed lines when there are any", () => {
  assert.deepEqual(L.totalsParts({ files: 10, added: 77, removed: 6 }, 1), [
    "10 files",
    "77 lines added",
    "6 removed",
    "1 file not read",
  ]);
});

test("the footer says what the run that drew the page cost", () => {
  assert.equal(
    L.usageLine({ calls: 13, cached: 0, cost_usd: 1.4162 }),
    "This run made 13 model calls, for $1.42 at list prices.",
  );
  assert.equal(
    L.usageLine({ calls: 3, cached: 2, cost_usd: 0.0057 }),
    "This run made 3 model calls, 2 of them answered from the cache, for $0.01 at list prices.",
  );
});

// Intent: "It shows the number of calls and highest cost first", so while a
// lesson is made the page says how far it is and what it has cost.
test("a lesson being made says its calls so far, of how many, and their cost", () => {
  const job = { calls: 3, expected: 14, most: 29, cost_usd: 0.214 };
  assert.equal(L.progressLine(job), "Making the lesson: 3 of up to 14 model calls made, $0.21 so far at list prices.");
});

// Intent, a reported flaw: a lesson shown as up to 15 calls made 21, and its page no longer said out of how many.
test("once answers are asked for again, the calls may pass the number expected, and the most there can be is named", () => {
  const job = { calls: 21, expected: 15, most: 31, cost_usd: 1 };
  assert.equal(L.progressLine(job), "Making the lesson: 21 of up to 31 model calls made, $1.00 so far at list prices.");
});

// Intent: "line comments return to the session".
test("the page says where the review in Plannotator stands, and who has the comments", () => {
  const says = (state, more) => L.reviewLine(Object.assign({ state }, more));
  assert.equal(says("none"), "");
  assert.equal(says("opening"), "Opening Plannotator…");
  assert.equal(says("open"), "Plannotator shows the whole change, not only this area.");
  assert.equal(says("sent", { unread: true }), "Your comments wait to be read. In a terminal, run explain-this comments.");
  assert.equal(says("sent", { unread: false }), "Your comments were delivered.");
  assert.equal(says("closed"), "Plannotator was closed without comments.");
  assert.equal(
    says("failed", { message: "Base ref not found: deadbeef" }),
    "Plannotator stopped before any comments came. Base ref not found: deadbeef",
  );
});

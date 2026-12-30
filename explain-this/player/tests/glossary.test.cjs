const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
const G = require("../glossary.js");

const entries = [{ term: "concept map", aliases: ["concept maps"] }, { term: "map" }, { term: "cache", aliases: ["llm_cache"] }];

test("longest term wins, whole words only, any case", () => {
  assert.deepEqual(G.splitTerms("The Concept map is a map.", entries), [
    { text: "The " }, { text: "Concept map", entry: 0 }, { text: " is a " }, { text: "map", entry: 1 }, { text: "." },
  ]);
  // Two terms that start at the same word: only the sort picks the longer one.
  assert.deepEqual(G.splitTerms("map key", [{ term: "map" }, { term: "map key" }]), [{ text: "map key", entry: 1 }]);
  assert.deepEqual(G.splitTerms("cached remap", entries), [{ text: "cached remap" }]);
});

test("each entry is marked once per text", () => {
  assert.equal(G.splitTerms("map and map", [{ term: "map" }]).filter((p) => p.entry !== undefined).length, 1);
});

test("no entries leaves the text alone", () => {
  assert.deepEqual(G.splitTerms("x", []), [{ text: "x" }]);
});

// A reported flaw: "the glossary does not work in Safari older than 16.4", whose engine throws on any
// pattern with a lookbehind.
test("terms are marked in a browser whose patterns have no lookbehind", () => {
  class OldRegExp extends RegExp {
    constructor(source, flags) {
      if (/\(\?<[=!]/.test(source)) throw new SyntaxError("Invalid regular expression: invalid group specifier name");
      super(source, flags);
    }
  }
  const page = { RegExp: OldRegExp };
  page.window = page;
  vm.runInNewContext(fs.readFileSync(require.resolve("../glossary.js"), "utf8"), page);
  const parts = page.ExplainGlossary.splitTerms("A remap, then the map.", [{ term: "map" }]);
  assert.deepEqual(JSON.parse(JSON.stringify(parts)), [
    { text: "A remap, then the " }, { text: "map", entry: 0 }, { text: "." },
  ]);
});

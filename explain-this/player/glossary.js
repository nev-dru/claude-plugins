/* Glossary terms in lesson text: which words to mark. Pure functions; player.js draws them. */
(function (root) {
  "use strict";

  function escapeRe(s) { return s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"); }

  // Every entry's term and aliases, longest first, so "concept map" wins over "map".
  function names(entries) {
    const out = [];
    entries.forEach(function (e, i) {
      [e.term].concat(e.aliases || []).forEach(function (n) { if (n && n.trim()) out.push({ name: n, index: i }); });
    });
    return out.sort(function (a, b) { return b.name.length - a.name.length; });
  }

  // Plain parts and term parts: whole words, any case, each entry at most once per text.
  function splitTerms(text, entries) {
    const list = names(entries);
    if (!list.length) return [{ text: text }];
    const re = new RegExp("(" + list.map(function (n) { return escapeRe(n.name); }).join("|") + ")(?!\\w)", "gi");
    const used = {};
    const parts = [];
    let last = 0;
    let m;
    while ((m = re.exec(text)) !== null) {
      // Inside a word. A lookbehind in the pattern would say so, but Safari before 16.4 rejects the whole pattern.
      if (m.index > 0 && /\w/.test(text[m.index - 1])) { re.lastIndex = m.index + 1; continue; }
      const found = m[1].toLowerCase();
      const hit = list.find(function (n) { return n.name.toLowerCase() === found; });
      if (used[hit.index]) continue;
      used[hit.index] = true;
      if (m.index > last) parts.push({ text: text.slice(last, m.index) });
      parts.push({ text: m[1], entry: hit.index });
      last = m.index + m[1].length;
    }
    if (last < text.length) parts.push({ text: text.slice(last) });
    return parts.length ? parts : [{ text: text }];
  }

  const api = { splitTerms: splitTerms };
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  root.ExplainGlossary = api;
})(typeof window !== "undefined" ? window : globalThis);

/* Pure grading and FSRS rating. Classic script: browser global + CommonJS for node tests. */
(function (root) {
  "use strict";

  function normalize(s) {
    return String(s == null ? "" : s)
      .toLowerCase()
      .replace(/\s+/g, " ")
      .trim()
      .replace(/^[\s"'`.,;:!?()]+|[\s"'`.,;:!?()]+$/g, "");
  }

  function gradeChoice(q, choiceId) {
    return choiceId === q.answer_key ? 1 : 0;
  }

  function gradeShort(q, text) {
    const got = normalize(text);
    const ok = [q.answer_key].concat(q.accepted || []).map(normalize);
    return got !== "" && ok.indexOf(got) >= 0 ? 1 : 0;
  }

  // answer_lines refer to the current code: a click in a "before" (old-side) view never counts.
  function gradeLines(q, path, line, side) {
    if (side === "old") return 0;
    return (q.answer_lines || []).some((r) => r.path === path && line >= r.start && line <= r.end) ? 1 : 0;
  }

  function gradeOrder(q, order) {
    const want = q.answer_order || [];
    if (want.length === 0) return 0;
    let right = 0;
    for (let i = 0; i < want.length; i++) if (order[i] === want[i]) right++;
    return right / want.length;
  }

  function fsrsRating(a, opts) {
    const o = Object.assign({ slowMs: 30000, fastMs: 10000 }, opts || {});
    if (a.correct < 0.5) return 1;
    if (a.correct < 0.999) return 2;
    if (a.latencyMs > o.slowMs || (a.confidence != null && a.confidence <= 2)) return 2;
    if (a.latencyMs < o.fastMs && a.confidence === 4) return 4;
    return 3;
  }

  const api = { normalize, gradeChoice, gradeShort, gradeLines, gradeOrder, fsrsRating };
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  root.ExplainGrading = api;
})(typeof window !== "undefined" ? window : globalThis);

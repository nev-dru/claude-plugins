/* What the change map's links and lines say. No DOM here, so node can test it. */
(function (root) {
  "use strict";

  // The file's absolute path as a URL path: forward slashes, a leading slash (also before a drive letter),
  // each part escaped.
  function urlPath(repo, path) {
    const joined = (repo.replace(/\\/g, "/").replace(/\/+$/, "") + "/" + path).replace(/^([^/])/, "/$1");
    return joined.split("/").map(encodeURIComponent).join("/").replace(/^\/([A-Za-z])%3A/, "/$1:");
  }

  // The editor link for a place: `template` holds {path} and may hold {line}. A place without a line
  // opens at the top of the file.
  function editorUrl(template, repo, place) {
    return template.replace("{path}", urlPath(repo, place.path)).replace("{line}", String(place.line || 1));
  }

  function placeLabel(place) {
    return place.line ? place.path + ":" + place.line : place.path;
  }

  // The facts under the title, in order: "52 files", "4,085 lines added", "12 removed", "all accounted for".
  function totalsParts(totals, notRead) {
    const n = function (count, one, many) { return count.toLocaleString("en-US") + " " + (count === 1 ? one : many); };
    const parts = [n(totals.files, "file", "files"), n(totals.added, "line added", "lines added")];
    if (totals.removed) parts.push(totals.removed.toLocaleString("en-US") + " removed");
    parts.push(notRead ? n(notRead, "file not read", "files not read") : "all accounted for");
    return parts;
  }

  // "This run made 13 model calls, 2 of them answered from the cache, for $1.42 at list prices."
  function usageLine(usage) {
    const calls = usage.calls === 1 ? "1 model call" : usage.calls + " model calls";
    const cached = usage.cached ? ", " + usage.cached + " of them answered from the cache" : "";
    return "This run made " + calls + cached + ", for $" + usage.cost_usd.toFixed(2) + " at list prices.";
  }

  // A lesson's folder stands beside the map's.
  function lessonUrl(slug) { return "../" + slug + "/index.html"; }

  // What asks for the lesson in a terminal, for a page opened from disk.
  function lessonCommand(map, area) { return "explain-this run --map-slug " + map + " --area " + area; }

  // Beside an area in the list: whether it has a lesson, and whether its reader got to the end of it.
  function lessonBadge(mark) {
    if (!mark) return "";
    return mark.finished ? "lesson finished" : "lesson";
  }

  // "Making the lesson: 3 of up to 14 model calls made, $0.21 so far at list prices." Answers that fail
  // their checks are asked for again, so the calls can pass the number expected, which is then left out.
  function progressLine(job) {
    if (job.stopping) return "Stopping the lesson. The model calls already under way finish first.";
    const of = job.calls <= job.expected ? " of up to " + job.expected : "";
    const calls = job.calls === 1 && !of ? " model call" : " model calls";
    return "Making the lesson: " + job.calls + of + calls + " made, $" + job.cost_usd.toFixed(2) + " so far at list prices.";
  }

  // Under the area's title: where the review in Plannotator stands. Nothing before the first one.
  function reviewLine(review) {
    if (review.state === "opening") return "Opening Plannotator\u2026";
    if (review.state === "open") return "Plannotator shows the whole change, not only this area.";
    if (review.state === "closed") return "Plannotator was closed without comments.";
    if (review.state === "failed") return "Plannotator stopped before any comments came. " + review.message;
    if (review.state !== "sent") return "";
    return review.unread ? "Your comments wait to be read. In a terminal, run explain-this comments." : "Your comments were delivered.";
  }

  const api = { urlPath, editorUrl, placeLabel, totalsParts, usageLine, lessonUrl, lessonCommand, lessonBadge, progressLine, reviewLine };
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  root.ExplainMapLinks = api;
})(typeof window !== "undefined" ? window : globalThis);

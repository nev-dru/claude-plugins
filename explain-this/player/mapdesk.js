/* What the reader can do from the open area. Its lesson: opens the one already made and, when `explain-this
   serve` serves the page, asks for a new one. Its price comes first, without a model call; only "Make this
   lesson" lets the server ask the model, and "Stop the lesson" ends that. And line comments: the server
   opens Plannotator on the change. */
(function () {
  "use strict";
  const L = window.ExplainMapLinks;
  const KEPT = window.EXPLAIN_LESSONS || { map: "", marks: {} }; // as they were when last written to disk
  const STATE = "/api/lessons?map=" + encodeURIComponent(KEPT.map);
  const PRICE = "/api/lessons/price";
  const START = "/api/lessons/start";
  const STOP = "/api/lessons/stop";
  const COMMENT = "/api/comments/start";
  const POLL_MS = 2000;
  const NO_ANSWER = "The lesson server did not answer. Start it again with explain-this serve.";
  const ASKED = [
    { name: "minutes", label: "Length", options: [["6", "Big picture and up to 6 steps"], ["3", "Big picture and up to 3 steps"]] },
    { name: "goal", label: "What for", options: [["understand", "Understand it"], ["review", "Review it before merging"], ["plan", "Plan follow-up work"]] },
    { name: "familiarity", label: "This code is", options: [["new", "New to me"], ["somewhat", "Somewhat familiar"], ["expert", "Well known to me"]] },
  ];
  const page = { el: null, onMarks: null }; // given by map.js
  const state = { served: false, seen: "", marks: KEPT.marks, answers: {}, job: null, review: null, lost: false, polling: false, area: null, form: null };

  function making() { return Boolean(state.job) && state.job.state === "making"; }
  function reviewing() { return Boolean(state.review) && (state.review.state === "opening" || state.review.state === "open"); }
  function changing() { return making() || reviewing() || Boolean(state.review && state.review.unread); }
  function isOn(area) { return Boolean(state.job) && state.job.map === KEPT.map && state.job.area === area.id; }
  function button(text, onClick, main) {
    const node = page.el("button", { type: "button", class: main ? "primary" : false, text: text });
    node.addEventListener("click", onClick);
    return node;
  }
  function line(text, kind) { return page.el("p", { class: kind || false, text: text }); }

  // ---- talking to the server --------------------------------------------------------------------
  function api(path, body) {
    const post = body && { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) };
    return fetch(path, post || {}).then(function (res) {
      return res.json().then(function (data) { return res.ok ? data : Promise.reject({ refused: data.error }); });
    });
  }
  function whyNot(err) { return err.refused || NO_ANSWER; }
  function pollSoon() {
    if (state.polling) return;
    state.polling = true;
    setTimeout(function () { state.polling = false; refresh(); }, POLL_MS);
  }
  function take(now) {
    const seen = JSON.stringify(now);
    if (seen === state.seen && !state.lost) return;
    const marks = JSON.stringify(state.marks);
    Object.assign(state, now, { served: true, lost: false, seen: seen });
    if (JSON.stringify(now.marks) !== marks) page.onMarks();
    draw();
    drawReview();
  }
  function refresh() {
    return api(STATE).then(take, function () {
      if (changing() && !state.lost) { state.lost = true; draw(); drawReview(); }
    }).then(function () { if (changing()) pollSoon(); });
  }

  // ---- asking for a lesson ----------------------------------------------------------------------
  let turn = Promise.resolve(); // the server works out one price at a time
  function askPrice(form) {
    const choice = Object.assign({ map: KEPT.map, area: form.area }, form.choice, { minutes: Number(form.choice.minutes) });
    Object.assign(form, { asked: choice, offer: null, error: "" });
    drawFoot(form);
    turn = turn.then(function () {
      const latest = function () { return state.form === form && form.asked === choice; };
      if (!latest()) return null;
      return api(PRICE, choice).then(
        function (offer) { if (latest()) form.offer = offer; },
        function (err) { if (latest()) form.error = whyNot(err); },
      );
    }).then(function () { drawFoot(form); });
  }
  function say(form) {
    const ticket = form.offer.ticket;
    form.offer = null;
    drawFoot(form);
    api(START, { ticket: ticket }).then(function () { state.form = null; return refresh(); }, function (err) {
      form.error = whyNot(err);
      drawFoot(form);
    }).then(function () { draw(true); });
  }
  function close() { state.form = null; draw(true); }
  function field(form, asked) {
    const select = page.el("select", {}, asked.options.map(function ([value, text]) {
      return page.el("option", { value: value, text: text });
    }));
    select.value = form.choice[asked.name];
    select.addEventListener("change", function () {
      form.choice[asked.name] = select.value;
      state.answers = form.choice; // as the server remembers them from here on
      askPrice(form);
    });
    return page.el("label", {}, [page.el("span", { text: asked.label }), select]);
  }
  function open(area) {
    const form = { area: area.id, choice: Object.assign({}, state.answers), foot: page.el("div", { role: "status" }) };
    form.fields = page.el("div", { class: "fields" }, ASKED.map(function (a) { return field(form, a); }));
    form.node = page.el("div", {}, [form.fields, form.foot]);
    state.form = form;
    draw();
    askPrice(form);
    form.fields.querySelector("select").focus();
  }
  function buildsOn(titles) {
    return "It may build on your " + (titles.length === 1 ? "lesson" : "lessons") + " on " + titles.join("; ") + ".";
  }
  // Under the choices: the price of what they say now, then the yes and the way out.
  function drawFoot(form) {
    const offer = form.offer;
    const lines = [line(form.error || (offer ? offer.price : "Working out the price\u2026"), form.error ? "bad" : false)];
    if (offer && offer.earlier.length) lines.push(line(buildsOn(offer.earlier), "quiet"));
    if (offer && state.marks[form.area]) lines.push(line("It replaces the lesson you have on this area.", "quiet"));
    const yes = form.error ? button("Try again", function () { askPrice(form); }) : button("Make this lesson", function () { say(form); }, true);
    yes.disabled = !offer && !form.error;
    form.foot.textContent = "";
    lines.concat(page.el("div", { class: "nav" }, [yes, button("Not now", close)])).forEach(function (n) { form.foot.appendChild(n); });
  }

  // Refused, the lesson ended first: what the server says of it now is the answer either way.
  function stop() {
    const now = function () { state.seen = ""; return refresh(); };
    state.job.stopping = true;
    draw(true);
    api(STOP, { map: KEPT.map, area: state.job.area }).then(now, now);
  }

  // ---- what stands beside the area's title ------------------------------------------------------
  function madeSoFar(area) {
    if (!isOn(area)) return [line("A lesson on " + state.job.title + " is being made. This area's can start after it.", "quiet")];
    if (state.lost) return [line(NO_ANSWER)];
    const now = [line(L.progressLine(state.job))];
    if (state.job.stopping) return now;
    return now.concat(line("It goes on if you leave this page.", "quiet"), page.el("div", { class: "nav" }, [button("Stop the lesson", stop)]));
  }
  function choices(area) {
    const mark = state.marks[area.id];
    const parts = mark ? [page.el("a", { class: "button primary", href: L.lessonUrl(mark.slug), text: "Open the lesson" })] : [];
    if (state.served) parts.push(button(mark ? "Make it again" : "Make a lesson", function () { open(area); }));
    return parts;
  }
  function ended() {
    const how = state.job.state === "stopped" ? line("You stopped the lesson.") : line("No lesson was made. " + state.job.message, "bad");
    return [how, line("Answers already received are kept, so trying again goes on from there.", "quiet")];
  }
  // The nodes for this area, and whether they need the pane's whole width.
  function parts(area) {
    // No key at all: an older version drew the map, and the first price says whether there is a lesson in it.
    if (area.key === "") return [[], false];
    if (making()) return [madeSoFar(area), true];
    if (state.form && state.form.area === area.id) return [[state.form.node], true];
    if (isOn(area) && state.job.state !== "done") return [ended().concat(page.el("div", { class: "nav" }, choices(area))), true];
    if (state.served || state.marks[area.id]) return [choices(area), false];
    return [[page.el("p", { class: "quiet" }, ["For a lesson on this area, run ", page.el("code", { class: "inline", text: L.lessonCommand(KEPT.map, area.id) })])], true];
  }
  function draw(focus) {
    const slot = document.getElementById("lesson");
    if (!slot) return;
    const [nodes, wide] = parts(state.area);
    slot.textContent = "";
    slot.className = wide ? "lesson wide" : "lesson";
    nodes.forEach(function (n) { slot.appendChild(n); });
    if (focus) slot.focus();
  }

  // ---- line comments in Plannotator -------------------------------------------------------------
  function comment() {
    state.review = { state: "opening" };
    drawReview();
    api(COMMENT, { map: KEPT.map, area: state.area.id }).then(function () { state.seen = ""; return refresh(); }, function (err) {
      state.review = { state: "refused", message: whyNot(err) };
      drawReview();
    });
  }
  function reviewControl(review) {
    if (review.state === "opening") return null;
    if (review.state !== "open") return button("Comment in Plannotator", comment);
    return page.el("a", { class: "button", href: review.url, target: "_blank", rel: "noopener", text: "Go to Plannotator" });
  }
  // `review` is null while no server answered, and where Plannotator is not installed.
  function drawReview() {
    const review = state.review;
    const slot = document.getElementById("review");
    const says = document.getElementById("reviewsays");
    if (!slot || !review) return;
    const control = reviewControl(review);
    slot.textContent = "";
    if (control) slot.appendChild(control);
    const lost = state.lost && reviewing();
    says.textContent = lost ? NO_ANSWER : review.state === "refused" ? review.message : L.reviewLine(review);
    says.className = lost || review.state === "failed" || review.state === "refused" ? "says bad" : "says quiet";
  }

  // Call after `area` is on the page with elements of id "lesson", "review" and "reviewsays".
  function show(area) { state.area = area; draw(); drawReview(); }
  function badge(area) { return L.lessonBadge(state.marks[area.id]); }
  function start(el, onMarks) {
    Object.assign(page, { el: el, onMarks: onMarks });
    if (location.protocol === "file:") return;
    refresh();
    // Back from a lesson, which may be finished now.
    window.addEventListener("pageshow", function (e) { if (e.persisted) refresh(); });
    window.addEventListener("focus", refresh);
  }
  window.ExplainMapDesk = { start: start, show: show, badge: badge };
})();

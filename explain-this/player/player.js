/* explain-this lesson player. Classic script; renders into #app; no inline code (CSP). */
(function () {
  "use strict";
  const DATA = window.EXPLAIN;
  const G = window.ExplainGrading;
  const log = new window.ExplainEvents.EventLog(DATA.meta);
  const lesson = DATA.lesson;
  const GLOSSARY = lesson.glossary || [];
  const SOURCE_TEXT = {
    concept: "Taught in this lesson",
    code: "From this code",
    general: "General definition (not from this code)",
  };
  function sourceText(entry) { return entry.taught_in ? "Taught in your lesson on " + entry.taught_in : SOURCE_TEXT[entry.source]; }
  let termAnchor = null;
  const POS_KEY = "explain:pos:" + DATA.meta.project_id + ":" + DATA.meta.slug;
  const SET_KEY = "explain:settings";
  const reduceMotion = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  const state = { phase: "intro", step: 0, seg: 0, q: 0, lastAnswer: null, transcript: false, glossary: false };

  // ---- small helpers ----------------------------------------------------------------------------
  function $(id) { return document.getElementById(id); }
  function el(tag, props, children) {
    const node = document.createElement(tag);
    Object.entries(props || {}).forEach(function ([k, v]) {
      if (k === "text") node.textContent = v;
      else if (k === "class") node.className = v;
      else if (k === "on") Object.entries(v).forEach(function ([ev, fn]) { node.addEventListener(ev, fn); });
      else if (v !== false && v != null) node.setAttribute(k, v === true ? "" : v);
    });
    (children || []).forEach(function (c) { if (c) node.appendChild(typeof c === "string" ? document.createTextNode(c) : c); });
    return node;
  }
  function load(key, fallback) { try { const v = localStorage.getItem(key); return v ? JSON.parse(v) : fallback; } catch (e) { return fallback; } }
  function save(key, value) { try { localStorage.setItem(key, JSON.stringify(value)); } catch (e) { /* no storage */ } }
  // Messages appear in the lesson pane, right after the control that caused them (not in an off-screen footer).
  function status(text) {
    const pane = $("lessonpane");
    let msg = pane.querySelector(".msg");
    if (!msg) msg = el("p", { class: "msg", role: "status", "aria-live": "polite" });
    pane.appendChild(msg); // (re)attach at the end, next to the latest controls
    msg.textContent = text;
    msg.scrollIntoView({ block: "nearest" });
  }
  // Lesson text is plain text; `backticks` mark inline code. Built with text nodes only (no innerHTML).
  // ---- glossary terms: click a word for its meaning ------------------------------------------------
  function entryFor(name) {
    return GLOSSARY.findIndex(function (e) { return e.term === name || (e.aliases || []).indexOf(name) >= 0; });
  }
  function termButton(index, child) {
    return el("button", { type: "button", class: "term", "aria-haspopup": "dialog", on: { click: function (e) { showTerm(index, e.currentTarget); } } }, [child]);
  }
  // opts.terms === false: no definitions (a question before its answer — a definition could give it away).
  function rich(text, opts) {
    const glossary = opts && opts.terms === false ? [] : GLOSSARY;
    const frag = document.createDocumentFragment();
    String(text).split(/`([^`]+)`/).forEach(function (part, i) {
      if (i % 2) {
        const code = el("code", { class: "inline", text: part });
        const at = glossary.length ? entryFor(part) : -1;
        frag.appendChild(at >= 0 ? termButton(at, code) : code);
        return;
      }
      window.ExplainGlossary.splitTerms(part, glossary).forEach(function (p) {
        frag.appendChild(p.entry === undefined ? document.createTextNode(p.text) : termButton(p.entry, document.createTextNode(p.text)));
      });
    });
    return frag;
  }
  function closeTerm() {
    const box = document.querySelector(".termbox");
    if (!box) return false;
    box.remove();
    if (termAnchor) termAnchor.focus();
    termAnchor = null;
    return true;
  }
  function showTerm(index, anchor) {
    closeTerm();
    const e = GLOSSARY[index];
    const actions = [el("button", { type: "button", text: "Close", on: { click: closeTerm } })];
    if (e.citations && e.citations.length) {
      actions.unshift(el("button", { type: "button", text: "Show the code", on: { click: function () { highlight(e.citations); } } }));
    }
    const box = el("div", { class: "termbox", role: "dialog", "aria-label": "Meaning of " + e.term }, [
      el("p", {}, [el("strong", { text: e.term + ": " }), document.createTextNode(e.definition)]),
      el("p", { class: "subgoal", text: sourceText(e) }),
      el("div", { class: "nav" }, actions),
    ]);
    const block = anchor.closest("p, li") || anchor;
    if (block.tagName === "LI") block.appendChild(box); // a list may hold only its items
    else block.after(box);
    termAnchor = anchor;
    box.querySelector("button").focus();
    log.send("term", { step_id: state.phase === "step" ? step().id : undefined, payload: { term: e.term } });
  }
  function step() { return lesson.steps[state.step]; }

  // ---- code view (view registry) -----------------------------------------------------------------
  function renderCodeView(id, view) {
    const code = el("div", { class: "code", role: "list" });
    view.lines.forEach(function (html, i) {
      const n = view.first_line + i;
      const line = el("div", { class: "line", role: "listitem", "data-view": id, "data-line": String(n) }, [
        el("span", { class: "no", "aria-hidden": "true", text: String(n) }),
      ]);
      const src = el("span", { class: "src" });
      src.innerHTML = html; // build-rendered by Pygments and HTML-escaped (render.py)
      line.appendChild(src);
      code.appendChild(line);
    });
    const kind = view.role && view.role !== "code" ? " · " + view.role : "";
    const full = DATA.meta.repo_path ? DATA.meta.repo_path + "/" + view.path : view.path;
    return el("div", { class: "view", id: "view-" + id }, [el("h3", { text: view.path + (view.side === "old" ? " (before)" : "") + kind, title: full }), code]);
  }
  const VIEWS = { code: renderCodeView };

  function renderCode() {
    const pane = $("codepane");
    pane.textContent = "";
    Object.entries(DATA.views).forEach(function ([id, view]) { pane.appendChild(VIEWS.code(id, view)); });
  }

  function anchorOf(c) { return DATA.anchors[c.unit_id + "\u0000" + c.quote]; }

  function highlight(citations) {
    const pane = $("codepane");
    pane.querySelectorAll(".line.hl").forEach(function (n) { n.classList.remove("hl"); });
    let first = null;
    (citations || []).forEach(function (c) {
      const a = anchorOf(c);
      if (!a) return;
      for (let n = a.start; n <= a.end; n++) {
        const line = pane.querySelector('.line[data-view="' + a.view + '"][data-line="' + n + '"]');
        if (line) { line.classList.add("hl"); first = first || line; }
      }
    });
    pane.classList.toggle("focus", Boolean(first));
    if (first) {  // scroll only the code pane, never the page
      const top = first.offsetTop - pane.clientHeight / 2;
      pane.scrollTo({ top: Math.max(top, 0), behavior: reduceMotion ? "auto" : "smooth" });
    }
  }

  // ---- step map and navigation ----------------------------------------------------------------------
  function renderMap() {
    const list = el("ol");
    lesson.steps.forEach(function (s, i) {
      const done = state.phase !== "intro" && (i < state.step || state.phase === "questions" || state.phase === "summary");
      list.appendChild(el("li", { class: done ? "done" : "", "aria-current": state.phase === "step" && i === state.step ? "step" : false, text: s.title }));
    });
    const nav = $("stepmap");
    nav.textContent = "";
    nav.appendChild(list);
  }

  // A saved position from an older build of this lesson may point past its steps or questions: drop it.
  // Pre-questions are asked again after the lesson's own questions, with the same ids, so the
  // before/after gain can be measured.
  function questionList(phase) {
    return phase === "pre" ? lesson.pre_questions : lesson.questions.concat(lesson.pre_questions);
  }

  function validPos(p) {
    if (!p || typeof p !== "object") return null;
    const qs = { pre: questionList("pre"), questions: questionList("questions") }[p.phase];
    const ok = p.phase === "step" ? validStepPos(p)
      : qs ? p.q >= 0 && p.q < qs.length
      : p.phase === "intro" || p.phase === "summary";
    return ok ? { phase: p.phase, step: clampStep(p.step), seg: p.seg || 0, q: p.q || 0 } : null;
  }
  function validStepPos(p) {
    const s = lesson.steps[p.step];
    return Boolean(s) && p.seg >= 0 && p.seg < s.segments.length;
  }
  // A position saved in another phase may still carry a step index from a longer build: clamp it.
  function clampStep(n) { return n >= 0 && n < lesson.steps.length ? n : lesson.steps.length - 1; }

  function savePos() { save(POS_KEY, { phase: state.phase, step: state.step, seg: state.seg, q: state.q }); }

  // seg: which sentence to open a step at (Back across a step opens its last sentence; Resume its saved one).
  function go(phase, index, seg) {
    if (state.phase === "step") log.send("step_leave", { step_id: step().id });
    state.phase = phase;
    if (phase === "step") { state.step = index || 0; state.seg = seg || 0; log.send("step_enter", { step_id: step().id }); }
    if (phase === "questions" || phase === "pre") state.q = index || 0;
    savePos();
    render();
    $("main").focus();
  }

  function next() {
    if (state.phase !== "step") return;
    if (state.seg < step().segments.length - 1) { state.seg++; savePos(); renderStep(); return; }
    if (state.step < lesson.steps.length - 1) go("step", state.step + 1);
    else go(questionList("questions").length ? "questions" : "summary", 0);
  }

  function prev() {
    if (state.phase !== "step") return;
    if (state.seg > 0) { state.seg--; savePos(); renderStep(); return; }
    if (state.step > 0) go("step", state.step - 1, lesson.steps[state.step - 1].segments.length - 1);
  }

  // ---- a lesson on one area of a change map ---------------------------------------------------------
  function mapLink(area) {
    return el("a", { href: "../" + area.map + "/index.html#" + area.id, text: "Back to the change map" });
  }
  // The area, then the ideas this lesson takes as known and where each was taught.
  function aboutArea() {
    const area = lesson.meta.area;
    if (!area) return [];
    const earlier = (lesson.meta.builds_on || []).map(function (e) {
      return el("p", {}, [
        "It builds on " + e.ideas.join(", ") + " from your lesson on ",
        el("a", { href: "../" + e.slug + "/index.html", text: e.title }), ".",
      ]);
    });
    return [el("p", {}, ["This lesson is on one area of the change: " + area.title + ". ", mapLink(area)])].concat(earlier);
  }

  // ---- screens --------------------------------------------------------------------------------------
  function renderIntro() {
    const pane = $("lessonpane");
    pane.textContent = "";
    const saved = validPos(load(POS_KEY, null));
    if (DATA.meta.stale) {
      pane.appendChild(el("p", { class: "banner", role: "note", text: "Heads up: the files this lesson cites have changed since the code it explains, so they may not match what you have now." }));
    }
    if (saved && saved.phase !== "intro") {
      const recap = saved.phase === "step" && saved.step > 0 ? lesson.steps[saved.step - 1].summary
        : saved.phase === "step" ? lesson.overview.summary : lesson.steps[saved.step].summary;
      pane.appendChild(el("div", { class: "banner", role: "region", "aria-label": "Resume" }, [
        el("p", { text: "Resume at step " + (saved.step + 1) + ": " + lesson.steps[Math.min(saved.step, lesson.steps.length - 1)].title }),
        el("p", { class: "subgoal", text: "Last time: " + recap }),
        el("div", { class: "nav" }, [
          el("button", { type: "button", class: "primary", text: "Resume", on: { click: function () {
            go(saved.phase, saved.phase === "step" ? saved.step : saved.q, saved.seg);
          } } }),
          el("button", { type: "button", text: "Start over", on: { click: function () { save(POS_KEY, null); renderIntro(); } } }),
        ]),
      ]));
    }
    pane.appendChild(el("h2", { text: lesson.meta.title }));
    if (DATA.meta.repo) {
      pane.appendChild(el("p", { class: "where", text: "In " + DATA.meta.repo + " (" + DATA.meta.repo_path + ")" + (lesson.meta.change ? " · " + lesson.meta.change : "") }));
    }
    aboutArea().forEach(function (n) { pane.appendChild(n); });
    pane.appendChild(el("p", { text: "You'll learn: " + lesson.overview.summary }));
    pane.appendChild(el("p", { class: "subgoal", text: lesson.steps.length + " steps, about " + lesson.meta.minutes + " minutes, then " + questionList("questions").length + " questions." }));
    const start = lesson.pre_questions.length ? function () { go("pre", 0); } : function () { go("step", 0); };
    pane.appendChild(el("div", { class: "nav" }, [el("button", { type: "button", class: "primary", text: "Start", on: { click: start } })]));
    highlight([]);
  }

  function chip(label, kind, fields) {
    return el("button", { type: "button", "aria-pressed": "false", text: label, on: { click: function (e) {
      log.send(kind, fields); pressOnly(e.target); status("Thanks — noted.");
    } } });
  }
  // One choice per chip group: mark the clicked chip pressed and its siblings not.
  function pressOnly(button) {
    button.closest("[role=group], .banner").querySelectorAll("button[aria-pressed]").forEach(function (b) {
      b.setAttribute("aria-pressed", b === button ? "true" : "false");
    });
  }

  function renderStep() {
    const s = step();
    const seg = s.segments[state.seg];
    const pane = $("lessonpane");
    pane.textContent = "";
    pane.appendChild(el("h2", { text: "Step " + (state.step + 1) + ": " + s.title }));
    pane.appendChild(el("p", { class: "subgoal", text: s.subgoal_label }));
    pane.appendChild(el("p", { class: "segment" }, [rich(seg.text)]));
    pane.appendChild(el("p", { class: "subgoal", text: "Sentence " + (state.seg + 1) + " of " + s.segments.length }));
    if (s.key_terms.length) pane.appendChild(el("ul", { class: "terms", "aria-label": "Key terms" }, s.key_terms.map(function (t) { return el("li", { text: t }); })));
    if (state.transcript) {
      pane.appendChild(el("ol", { class: "transcript", "aria-label": "Transcript" }, s.segments.map(function (g, i) {
        return el("li", { class: i === state.seg ? "current" : "", text: g.text });
      })));
    }
    const last = state.seg === s.segments.length - 1;
    if (last && s.claims.length) {
      pane.appendChild(el("ul", { class: "claims", "aria-label": "Claims" }, s.claims.map(function (c) {
        return el("li", {}, [rich(c.text), el("span", { class: "badge", text: c.confidence.replace(/_/g, " ") })]);
      })));
    }
    const nav = el("div", { class: "nav" }, [
      el("button", { type: "button", text: "Back", on: { click: prev } }),
      el("button", { type: "button", class: "primary", text: last ? "Next step" : "Next", on: { click: next } }),
      el("button", { type: "button", "aria-pressed": state.transcript ? "true" : "false", text: "Transcript (t)", on: { click: toggleTranscript } }),
    ]);
    pane.appendChild(nav);
    addGlossary(pane, nav);
    if (last) {
      pane.appendChild(el("div", { class: "chips", role: "group", "aria-label": "How was this step?" },
        ["clear", "too fast", "too slow", "lost"].map(function (r) { return chip(r, "step_rating", { step_id: s.id, payload: { rating: r } }); })));
    }
    log.send("segment", { step_id: s.id, payload: { index: state.seg } });
    renderMap();
    highlight(seg.target);
  }

  // Only a step shows either, so elsewhere their keys do nothing: the change would come as a surprise later.
  function toggle(name) {
    if (state.phase !== "step") return;
    state[name] = !state[name];
    renderStep();
  }
  function toggleTranscript() { toggle("transcript"); }
  // The glossary button (when the lesson has one) and, when it is open, every term with its source.
  function addGlossary(pane, nav) {
    if (!GLOSSARY.length) return;
    nav.appendChild(el("button", { type: "button", "aria-pressed": state.glossary ? "true" : "false", text: "Glossary (g)", on: { click: toggleGlossary } }));
    if (!state.glossary) return;
    const sorted = GLOSSARY.slice().sort(function (a, b) { return a.term.localeCompare(b.term); });
    pane.appendChild(el("dl", { class: "glossary", "aria-label": "Glossary" }, sorted.flatMap(function (e) {
      return [el("dt", { text: e.term }), el("dd", { text: e.definition + " (" + sourceText(e) + ")" })];
    })));
  }
  function toggleGlossary() { toggle("glossary"); }

  // Keyboard: Escape closes a term's meaning; arrows move; t and g toggle the transcript and glossary.
  const KEYS = { ArrowRight: next, ArrowLeft: prev, t: toggleTranscript, g: toggleGlossary };
  const NAV_KEYS = { ArrowRight: true, ArrowLeft: true };
  function typing(e) {
    const t = e.target.tagName;
    return t === "INPUT" || t === "TEXTAREA" || t === "SELECT" || e.metaKey || e.ctrlKey || e.altKey;
  }
  function onKey(e) {
    if (e.key === "Escape" && closeTerm()) { e.preventDefault(); return; }
    if (typing(e) || !KEYS[e.key]) return;
    KEYS[e.key]();
    if (NAV_KEYS[e.key]) e.preventDefault();
  }

  function renderSummary() {
    const pane = $("lessonpane");
    pane.textContent = "";
    pane.appendChild(el("h2", { text: "Summary" }));
    pane.appendChild(el("ul", {}, lesson.summary.map(function (t) { return el("li", {}, [rich(t)]); })));
    pane.appendChild(el("div", { class: "chips", role: "group", "aria-label": "Rate this lesson" },
      ["useful", "okay", "didn't like it"].map(function (r) { return chip(r, "lesson_rating", { payload: { rating: r } }); })));
    if (lesson.meta.area) pane.appendChild(el("p", {}, [mapLink(lesson.meta.area)]));
    renderMap();
    highlight([]);
    log.send("session_end", {});
  }

  function render() {
    renderMap();
    if (state.phase === "intro") renderIntro();
    else if (state.phase === "step") renderStep();
    else if (state.phase === "summary") renderSummary();
    else if (window.ExplainQuestions) window.ExplainQuestions.render(state.phase, state.q);
  }

  // ---- feedback bar, settings, keyboard ------------------------------------------------------------------
  function currentStepId() { return state.phase === "step" ? step().id : null; }

  function noteBox(kind) {
    const pane = $("lessonpane");
    const box = el("textarea", { rows: "3", "aria-label": "What's wrong or confusing?" });
    const form = el("div", { class: "banner" }, [
      el("label", { text: kind === "wrong" ? "What looks wrong?" : "Where did you get lost? (optional)" }), box,
      el("div", { class: "nav" }, [el("button", { type: "button", class: "primary", text: "Send", on: { click: function () {
        log.send(kind, { step_id: currentStepId(), payload: { note: box.value } }); form.remove(); status("Recorded.");
      } } })]),
    ]);
    pane.prepend(form);
    box.focus();
  }

  function askPrompt() {
    const s = state.phase === "step" ? step() : null;
    const cites = s ? s.segments.flatMap(function (g) { return g.target; }).map(function (c) { return c.unit_id + ": " + c.quote; }) : [];
    const text = ["I'm working through the lesson \"" + lesson.meta.title + "\".",
      s ? "Step: " + s.title + " — " + s.summary : "Phase: " + state.phase,
      cites.length ? "Cited code:\n" + cites.join("\n") : "",
      state.lastAnswer ? "My last answer: " + JSON.stringify(state.lastAnswer) : "",
      "My question: "].filter(Boolean).join("\n\n");
    const done = function () { status("Prompt copied — paste it into Claude Code or Copilot."); };
    if (navigator.clipboard && navigator.clipboard.writeText) navigator.clipboard.writeText(text).then(done, function () { status(text); });
    else status(text);
  }

  function applySettings(s) {
    const r = document.documentElement;
    if (s.theme === "system") r.removeAttribute("data-theme"); else r.setAttribute("data-theme", s.theme);
    r.classList.toggle("wide", Boolean(s.wide));
    r.style.setProperty("--size", s.size + "px");
    $("theme").value = s.theme;
    $("spacing").setAttribute("aria-pressed", s.wide ? "true" : "false");
  }

  function wireChrome() {
    const settings = Object.assign({ theme: "system", wide: false, size: 17 }, load(SET_KEY, {}));
    applySettings(settings);
    const update = function (patch) { Object.assign(settings, patch); save(SET_KEY, settings); applySettings(settings); };
    $("theme").addEventListener("change", function (e) { update({ theme: e.target.value }); });
    $("spacing").addEventListener("click", function () { update({ wide: !settings.wide }); });
    $("smaller").addEventListener("click", function () { update({ size: Math.max(13, settings.size - 1) }); });
    $("larger").addEventListener("click", function () { update({ size: Math.min(26, settings.size + 1) }); });
    $("lost").addEventListener("click", function () { noteBox("lost"); });
    $("wrong").addEventListener("click", function () { noteBox("wrong"); });
    $("ask").addEventListener("click", askPrompt);
    if (!log.served) { $("export").hidden = false; $("export").addEventListener("click", function () { log.exportFile(); status("feedback.json downloaded — run: explain-this import feedback.json"); }); }
    document.addEventListener("keydown", onKey);
    window.addEventListener("pagehide", function () { log.flush({ keepalive: true }); });
  }

  // ---- boot -----------------------------------------------------------------------------------------
  document.title = lesson.meta.title + " — explain-this";
  $("title").textContent = lesson.meta.title;
  renderCode();
  wireChrome();
  log.send("session_start", {});
  render();
  window.ExplainPlayer = { state: state, highlight: highlight, go: go, log: log, el: el, status: status, G: G, renderMap: renderMap, rich: rich, pressOnly: pressOnly, questionList: questionList };
})();

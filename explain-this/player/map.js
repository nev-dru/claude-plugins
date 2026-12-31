/* explain-this change map. Classic script; renders into #app; no inline code (CSP). The address after #
   names the open area, so an area can be linked to and the back button works. */
(function () {
  "use strict";
  const DATA = window.EXPLAIN_MAP;
  const L = window.ExplainMapLinks;
  const Desk = window.ExplainMapDesk;
  const SET_KEY = "explain:settings";
  const NOT_READ = "not-read";
  const SHOWN = { part: "shown to the model in part", outline: "shown as an outline", summary: "named only" };

  function $(id) { return document.getElementById(id); }
  // A node with its attributes and children. `text` becomes a text node, as does a string child: nothing
  // on this page is parsed as HTML.
  function el(tag, attrs, children) {
    const node = document.createElement(tag);
    Object.entries(attrs || {}).forEach(function ([name, value]) {
      if (name === "text") node.textContent = value;
      else if (value !== false && value != null) node.setAttribute(name, value);
    });
    (children || []).forEach(function (c) { if (c) node.appendChild(typeof c === "string" ? document.createTextNode(c) : c); });
    return node;
  }
  function load(key, fallback) { try { const v = localStorage.getItem(key); return v ? JSON.parse(v) : fallback; } catch (e) { return fallback; } }
  function save(key, value) { try { localStorage.setItem(key, JSON.stringify(value)); } catch (e) { /* no storage */ } }

  // Sentences are plain text; `backticks` mark code. Built with text nodes only (no innerHTML).
  function rich(text) {
    const frag = document.createDocumentFragment();
    String(text).split(/`([^`]+)`/).forEach(function (part, i) {
      frag.appendChild(i % 2 ? el("code", { class: "inline", text: part }) : document.createTextNode(part));
    });
    return frag;
  }
  function placeLink(place) {
    return el("a", { class: "place", href: L.editorUrl(DATA.editor, DATA.repo, place), title: "Open in your editor", text: L.placeLabel(place) });
  }
  // Links in the flow of the sentence before them: the spaces are where a line may break.
  function placeList(places) {
    if (!places || !places.length) return null;
    return el("span", { class: "places" }, places.flatMap(function (p) { return [" ", placeLink(p)]; }));
  }
  function sentence(s) { return el("li", {}, [rich(s.text), placeList(s.places)]); }
  function sentences(list) { return el("ul", { class: "facts" }, list.map(sentence)); }
  function note(text) { return el("p", { class: "quiet", text: text }); }
  function row(label, children) {
    return el("section", { class: "row" }, [el("h3", { text: label }), el("div", { class: "body" }, children)]);
  }

  // ---- the rows of one area ---------------------------------------------------------------------
  function whatRow(area) {
    return area.what.length ? row("What it does", [sentences(area.what)]) : null;
  }
  // The words the reason rests on, then where they are. Code is shown as code; anything else as a quotation.
  function sourceLines(source) {
    const code = source.kind === "code";
    const quote = el("blockquote", { class: code ? "quote code" : "quote", text: code ? source.quote : "\u201c" + source.quote + "\u201d" });
    const where = source.place ? el("a", { class: "where", href: L.editorUrl(DATA.editor, DATA.repo, source.place), title: "Open in your editor", text: source.label }) : source.label;
    return [quote, el("p", { class: "source" }, ["Source: ", where])];
  }
  function whyRow(area) {
    if (!area.why) return null;
    const body = [el("p", {}, [rich(area.why.text)])];
    if (area.why.source) sourceLines(area.why.source).forEach(function (n) { body.push(n); });
    else body.push(el("p", { class: "source guess", text: "A guess: no commit message, comment or document gives the reason." }));
    return row("Why", body);
  }
  function afterRow(area) {
    const all = area.after.concat(area.surface);
    if (all.length) return row("After merging", [sentences(all)]);
    return area.finished ? row("After merging", [note("Nothing someone using or calling the software would notice.")]) : null;
  }
  function testsLine(area) {
    if (!area.tests.length) return note("No test file uses this area's code, as far as the index can see.");
    const more = area.more_tests ? " and " + area.more_tests + " more" : "";
    return el("p", { class: "run" }, ["Then run", placeList(area.tests), more]);
  }
  function editRow(area) {
    const points = area.edit.map(function (p) { return el("li", {}, [rich(p.label), placeList([p.place])]); });
    return row("To edit by hand", [points.length ? el("ul", { class: "facts" }, points) : null, testsLine(area)]);
  }
  function fileRow(f) {
    return el("li", {}, [
      placeLink({ path: f.path }),
      el("span", { text: f.role + ", " + f.status }),
      el("span", { class: "num", text: "+" + f.added + " −" + f.removed }),
      SHOWN[f.sent] ? el("span", { class: "quiet", text: SHOWN[f.sent] }) : null,
    ]);
  }
  function filesBlock(area) {
    const n = area.files.length;
    return el("details", { class: "files" }, [
      el("summary", { text: n + (n === 1 ? " changed file" : " changed files") }),
      el("ul", { class: "filelist" }, area.files.map(fileRow)),
    ]);
  }
  function renderArea(area) {
    const lesson = el("div", { id: "lesson", class: "lesson", tabindex: "-1" });
    const actions = el("div", { class: "actions" }, [lesson, el("div", { id: "review", class: "review" })]);
    const says = el("p", { id: "reviewsays", class: "says", role: "status" });
    const parts = [el("div", { class: "head" }, [el("h2", { text: area.title }), actions, says])];
    if (!area.finished) {
      parts.push(el("p", { class: "banner unfinished", role: "status" }, [
        el("strong", { text: "Unfinished: " }), area.note + ". Run the same command again to continue; finished areas are cached.",
      ]));
    }
    [whatRow(area), whyRow(area), row("Blast radius", [sentences(area.blast)]), afterRow(area), editRow(area), filesBlock(area)]
      .forEach(function (n) { if (n) parts.push(n); });
    return parts;
  }
  function renderNotRead() {
    const rows = DATA.not_read.map(function (f) {
      return el("li", {}, [placeLink({ path: f.path }), el("span", { text: f.reason })]);
    });
    return [
      el("h2", { text: "Files not read" }),
      note("These changed files are in no area: nothing in them was read or sent to the model."),
      el("ul", { class: "filelist reasons" }, rows),
    ];
  }

  // ---- the list of areas ------------------------------------------------------------------------
  function badges(area) {
    const lesson = Desk.badge(area);
    return [
      area.finished ? null : el("span", { class: "badge unfinished", text: "unfinished" }),
      lesson ? el("span", { class: "badge", text: lesson }) : null,
    ];
  }
  function navItem(id, title, count, current, marks) {
    const link = el("a", { href: "#" + id, "aria-current": current ? "true" : false }, [
      el("span", { class: "name" }, [title].concat(marks || [])),
      el("span", { class: "count", text: String(count) }),
    ]);
    return el("li", {}, [link]);
  }
  function renderNav(open) {
    const nav = $("areas");
    nav.textContent = "";
    nav.appendChild(el("h2", { text: "Areas, most important first" }));
    nav.appendChild(el("ol", {}, DATA.areas.map(function (a) { return navItem(a.id, a.title, a.files.length, a.id === open, badges(a)); })));
    nav.appendChild(el("p", { class: "caption", text: "Number of changed files" }));
    if (DATA.not_read.length) {
      nav.appendChild(el("ul", { class: "extra" }, [navItem(NOT_READ, "Files not read", DATA.not_read.length, open === NOT_READ)]));
    }
  }
  function openId() {
    const want = location.hash.slice(1);
    if (want === NOT_READ && DATA.not_read.length) return NOT_READ;
    const found = DATA.areas.find(function (a) { return a.id === want; });
    return (found || DATA.areas[0] || { id: NOT_READ }).id;
  }
  function render(focus) {
    const open = openId();
    renderNav(open);
    const pane = $("main");
    pane.textContent = "";
    const area = DATA.areas.find(function (a) { return a.id === open; });
    (area ? renderArea(area) : renderNotRead()).forEach(function (n) { pane.appendChild(n); });
    if (area) Desk.show(area);
    if (focus) { pane.focus(); window.scrollTo(0, 0); }
  }

  // The list again, after a lesson was made or finished; a link in it keeps the focus it had.
  function renderMarks() {
    const at = $("areas").contains(document.activeElement) && document.activeElement.getAttribute("href");
    renderNav(openId());
    const link = at && $("areas").querySelector('a[href="' + at + '"]');
    if (link) link.focus();
  }

  // ---- the frame --------------------------------------------------------------------------------
  function renderAbout() {
    const about = $("about");
    const built = new Date(DATA.built_at);
    const when = isNaN(built) ? "" : built.toLocaleString();
    const on = DATA.change.indexOf(DATA.head) < 0 ? " on " + DATA.head : "";
    about.appendChild(el("p", { class: "quiet", text: "Change map of " + DATA.change + on + ", drawn " + when + "." }));
    if (DATA.usage) about.appendChild(el("p", { class: "quiet", text: L.usageLine(DATA.usage) }));
    if (DATA.blind.length) {
      about.appendChild(el("details", {}, [
        el("summary", { text: "What the index cannot see (" + DATA.blind.length + ")" }),
        sentences(DATA.blind),
      ]));
    }
  }
  function applyTheme(theme) {
    const r = document.documentElement;
    if (theme === "system") r.removeAttribute("data-theme"); else r.setAttribute("data-theme", theme);
    $("theme").value = theme;
  }
  function boot() {
    const settings = Object.assign({ theme: "system" }, load(SET_KEY, {}));
    applyTheme(settings.theme);
    $("theme").addEventListener("change", function (e) { settings.theme = e.target.value; save(SET_KEY, settings); applyTheme(settings.theme); });
    document.title = DATA.title + " · change map";
    $("title").textContent = DATA.title;
    L.totalsParts(DATA.totals, DATA.not_read.length).forEach(function (part) { $("totals").appendChild(el("span", { text: part })); });
    renderAbout();
    Desk.start(el, renderMarks);
    render(false);
    window.addEventListener("hashchange", function () { render(true); });
  }
  boot();
})();

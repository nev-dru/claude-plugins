/* Question UI: five formats, confidence before reveal, flashcards, question ratings. */
(function (root) {
  "use strict";
  const G = root.ExplainGrading;
  const NO_TERMS = { terms: false };  // no definitions before the answer: one could give it away

  function selfCorrect(rating) { return rating === 1 ? 0 : rating === 2 ? 0.5 : 1; }
  function move(list, i, delta) {
    const j = i + delta;
    if (j < 0 || j >= list.length) return list.slice();
    const out = list.slice();
    const tmp = out[i]; out[i] = out[j]; out[j] = tmp;
    return out;
  }
  // Every arrangement is equally likely. Leaving any out, such as the order the lesson lists its options in,
  // would make some places more likely than others to hold the right one.
  function shuffle(list) {
    const out = list.slice();
    for (let i = out.length - 1; i > 0; i--) {
      const j = Math.floor(Math.random() * (i + 1));
      const tmp = out[i]; out[i] = out[j]; out[j] = tmp;
    }
    return out;
  }
  // Never the answer or its exact reverse: either could be solved without reading the code. The lesson
  // schema requires three or more items, so another order always exists.
  function startOrder(q) {
    const solved = q.answer_order.join("\n");
    const flipped = q.answer_order.slice().reverse().join("\n");
    let order;
    do { order = shuffle(q.answer_order); } while ([solved, flipped].includes(order.join("\n")));
    return order;
  }
  function answerPayload(phase, q, response, correct, confidence, latencyMs, selfRating) {
    const graded = q.format === "flashcard" ? "self" : "page";
    const rating = graded === "self" ? selfRating : G.fsrsRating({ correct: correct, confidence: confidence, latencyMs: latencyMs });
    return { phase: phase === "questions" ? "lesson" : phase, format: q.format, response: response, correct: correct, graded_by: graded,
      confidence: confidence, latency_ms: latencyMs, fsrs_rating: rating };
  }

  // Module scope for the question UI (one closure over the player); each inner function is checked on its own.
  // eslint-disable-next-line max-lines-per-function -- module-scope factory, not a single unit of logic
  function ui() {
    const P = root.ExplainPlayer;
    const el = P.el;
    const DATA = root.EXPLAIN;
    const lesson = DATA.lesson;
    let started = 0;
    let picked = null;

    function list(phase) { return P.questionList(phase); }
    function pane() { const p = document.getElementById("lessonpane"); p.textContent = ""; return p; }

    function confidenceGroup(q) {
      if (!q.confidence_prompt) return null;
      return el("fieldset", {}, [el("legend", { text: "How sure are you? (required before answering)" })].concat(
        [1, 2, 3, 4].map(function (n) {
          return el("label", {}, [el("input", { type: "radio", name: "conf", value: String(n) }), " " + ["guessing", "unsure", "fairly sure", "certain"][n - 1] + " "]);
        })));
    }
    function readConfidence(q) {
      if (!q.confidence_prompt) return null;
      const c = document.querySelector('input[name="conf"]:checked');
      return c ? Number(c.value) : undefined;
    }

    function choiceControl(q) {
      return el("fieldset", {}, [el("legend", { text: "Choose one" })].concat(shuffle(q.choices).map(function (c) {
        return el("label", { class: "choice" }, [el("input", { type: "radio", name: "choice", value: c.id }), " ", P.rich(c.text, NO_TERMS)]);
      }).map(function (l) { return el("div", {}, [l]); })));
    }

    function pickLines(on) {
      document.querySelectorAll("#codepane .line").forEach(function (line) {
        line.classList.toggle("pick", on);
        if (on) { line.setAttribute("tabindex", "0"); line.setAttribute("role", "button"); line.setAttribute("aria-pressed", "false"); }
        else { line.removeAttribute("tabindex"); line.setAttribute("role", "listitem"); line.removeAttribute("aria-pressed"); line.classList.remove("picked"); }
      });
    }
    function onPick(e) {
      const line = e.target.closest && e.target.closest(".line.pick");
      if (!line || (e.type === "keydown" && e.key !== "Enter" && e.key !== " ")) return;
      e.preventDefault();
      document.querySelectorAll("#codepane .line.picked").forEach(function (n) { n.classList.remove("picked"); n.setAttribute("aria-pressed", "false"); });
      line.classList.add("picked"); line.setAttribute("aria-pressed", "true");
      const view = DATA.views[line.getAttribute("data-view")];
      picked = { path: view.path, line: Number(line.getAttribute("data-line")), side: view.side };
    }

    function orderControl(q, order) {
      const ol = el("ol", { class: "order" });
      const draw = function (focusIndex, label) {
        ol.textContent = "";
        order.forEach(function (id, i) {
          const item = q.items.find(function (it) { return it.id === id; });
          ol.appendChild(el("li", {}, [
            el("button", { type: "button", "aria-label": "Move up", text: "↑", on: { click: function () { order = move(order, i, -1); draw(Math.max(i - 1, 0), "Move up"); } } }),
            el("button", { type: "button", "aria-label": "Move down", text: "↓", on: { click: function () { order = move(order, i, 1); draw(Math.min(i + 1, order.length - 1), "Move down"); } } }),
            el("span", {}, [P.rich(item.text, NO_TERMS)]),
          ]));
        });
        // Keep keyboard focus on the moved item's button instead of dropping it to <body>.
        if (label != null) ol.children[focusIndex].querySelector('button[aria-label="' + label + '"]').focus();
      };
      draw();
      return { node: ol, value: function () { return order; } };
    }

    function revealOrder(items) {
      if (!items.length) return;
      if (root.matchMedia && root.matchMedia("(prefers-reduced-motion: reduce)").matches) { P.highlight(items.map(function (it) { return it.citation; })); return; }
      items.forEach(function (it, i) { root.setTimeout(function () { P.highlight([it.citation]); }, i * 900); });
    }

    function ratingChips(q, correct) {
      const reasons = { "1": ["made me think", "tests something I'll need"], "-1": ["too easy", "trivia", "ambiguous", "not about the important part"] };
      const box = el("div", { class: "banner", role: "group", "aria-label": "Was this a good question?" });
      const send = function (rating, why, button) {
        P.log.send("question_rating", { question_id: q.id, payload: { rating: rating, reasons: why ? [why] : [], answered_correctly: correct } });
        box.querySelectorAll("button").forEach(function (b) { b.setAttribute("aria-pressed", b === button ? "true" : "false"); });
        P.status("Thanks — question rated.");
      };
      box.appendChild(el("p", { text: "Was this a good question?" }));
      [1, -1].forEach(function (r) {
        box.appendChild(el("div", { class: "chips" }, [el("button", { type: "button", "aria-pressed": "false", text: r === 1 ? "👍 Good" : "👎 Not great", on: { click: function (e) { send(r, null, e.currentTarget); } } })].concat(
          reasons[String(r)].map(function (why) { return el("button", { type: "button", "aria-pressed": "false", text: why, on: { click: function (e) { send(r, why, e.currentTarget); } } }); }))));
      });
      return box;
    }

    // After the first submit or reveal, the answer controls are frozen: no second, contradictory answer.
    function lock(p) {
      p.querySelectorAll("input, textarea, select, .order button").forEach(function (n) { n.disabled = true; });
      p.querySelectorAll(".nav button").forEach(function (n) { n.disabled = true; });
    }

    function verdict(q, payload) {
      if (q.format === "flashcard") return "Recorded.";
      if (payload.correct >= 0.999) return "Correct.";
      return payload.correct > 0 ? "Partly right." : "Not quite.";
    }

    function explain(q, payload, p) {
      p.appendChild(el("p", { class: payload.correct >= 0.999 ? "ok" : "bad", text: verdict(q, payload) }));
      p.appendChild(el("p", {}, [P.rich(q.explanation)]));
      const chosen = q.format === "multiple_choice" && payload.correct < 0.999
        && q.choices.find(function (c) { return c.id === payload.response; });
      if (chosen && chosen.why_wrong) p.appendChild(el("p", {}, [P.rich("Why not “" + chosen.text + "”: " + chosen.why_wrong)]));
    }

    function finish(phase, q, payload, p) {
      P.log.send("answer", { question_id: q.id, payload: payload });
      P.state.lastAnswer = { question: q.prompt, response: payload.response, correct: payload.correct };
      if (phase === "pre") { advance(phase); return; }
      explain(q, payload, p);
      const nextBtn = el("button", { type: "button", class: "primary", text: "Continue", on: { click: function () { advance(phase); } } });
      p.appendChild(el("div", { class: "nav" }, [el("button", { type: "button", text: "Show me in the code", on: { click: function () { P.highlight(q.citations); } } }), nextBtn]));
      if (q.format === "order_steps") revealOrder(q.answer_order.map(function (id) { return q.items.find(function (it) { return it.id === id; }); }));
      else P.highlight(q.citations);
      p.appendChild(ratingChips(q, payload.correct));
      nextBtn.focus();
    }

    function advance(phase) {
      pickLines(false); // a skipped click-the-lines question must not leave the code pickable
      const qs = list(phase);
      if (P.state.q < qs.length - 1) { P.go(phase, P.state.q + 1); return; }
      if (phase === "pre") P.go("step", 0); else P.go("summary", 0);
    }

    function flashcard(q, phase, p) {
      const typed = el("textarea", { rows: "3", "aria-label": "Your answer (optional)" });
      p.appendChild(typed);
      p.appendChild(el("div", { class: "nav" }, [el("button", { type: "button", class: "primary", text: "Show answer", on: { click: function () {
        const conf = readConfidence(q);
        if (conf === undefined) { P.status("Pick how sure you are first."); return; }
        lock(p);
        const back = el("div", { class: "banner" }, [el("p", { text: q.answer_key }), el("p", { text: q.explanation })]);
        back.appendChild(el("ul", {}, q.checklist.map(function (c) { return el("li", {}, [el("label", {}, [el("input", { type: "checkbox" }), " " + c])]); })));
        back.appendChild(el("div", { class: "chips", role: "group", "aria-label": "How well did you know it?" }, ["Again", "Hard", "Good", "Easy"].map(function (label, i) {
          return el("button", { type: "button", text: label, on: { click: function () {
            const rating = i + 1;
            back.querySelectorAll("button").forEach(function (b) {
              b.disabled = true;
              b.setAttribute("aria-pressed", b.textContent === label ? "true" : "false");
            });
            finish(phase, q, answerPayload(phase, q, typed.value, selfCorrect(rating), conf, Date.now() - started, rating), p);
          } } });
        })));
        p.appendChild(back);
        P.highlight(q.citations);
      } } })]));
    }

    // Builds the answer control for a page-graded format and returns a function that reads the response.
    function answerControl(q, p) {
      if (q.format === "multiple_choice") {
        p.appendChild(choiceControl(q));
        return function () { const c = document.querySelector('input[name="choice"]:checked'); return c ? c.value : null; };
      }
      if (q.format === "short_answer") {
        const input = el("input", { type: "text", "aria-label": "Your answer" });
        p.appendChild(input);
        return function () { return input.value.trim() || null; };
      }
      if (q.format === "click_lines") {
        pickLines(true);
        p.appendChild(el("p", { class: "subgoal", text: "Click (or focus and press Enter on) the line in the code." }));
        return function () { return picked; };
      }
      const ctl = orderControl(q, startOrder(q));
      p.appendChild(ctl.node);
      return ctl.value;
    }

    function grade(q, response) {
      if (q.format === "multiple_choice") return G.gradeChoice(q, response);
      if (q.format === "short_answer") return G.gradeShort(q, response);
      if (q.format === "click_lines") return G.gradeLines(q, response.path, response.line, response.side);
      return G.gradeOrder(q, response);
    }

    function submitButton(phase, q, p, read) {
      return el("button", { type: "button", class: "primary", text: phase === "pre" ? "Save answer" : "Submit", on: { click: function () {
        const response = read();
        const confidence = readConfidence(q);
        if (response == null) { P.status("Answer first."); return; }
        if (confidence === undefined) { P.status("Pick how sure you are first."); return; }
        pickLines(false);
        lock(p);
        finish(phase, q, answerPayload(phase, q, response, grade(q, response), confidence, Date.now() - started), p);
      } } });
    }

    function render(phase, index) {
      const q = list(phase)[index];
      const p = pane();
      started = Date.now();
      picked = null;
      pickLines(false);
      P.highlight([]);
      p.appendChild(el("h2", { text: (phase === "pre" ? "Before we start " : index >= lesson.questions.length ? "Again, now that you've seen it: question " : "Question ") + (index + 1) + " of " + list(phase).length }));
      p.appendChild(el("p", {}, [P.rich(q.prompt, NO_TERMS)]));
      const conf = confidenceGroup(q);
      if (conf) p.appendChild(conf);
      if (q.format === "flashcard") { flashcard(q, phase, p); return; }
      const buttons = [submitButton(phase, q, p, answerControl(q, p))];
      if (phase === "pre") buttons.push(el("button", { type: "button", text: "Skip", on: { click: function () { advance(phase); } } }));
      p.appendChild(el("div", { class: "nav" }, buttons));
    }

    document.getElementById("codepane").addEventListener("click", onPick);
    document.getElementById("codepane").addEventListener("keydown", onPick);
    return { render: render, revealOrder: revealOrder };
  }

  const api = { selfCorrect: selfCorrect, move: move, shuffle: shuffle, startOrder: startOrder, answerPayload: answerPayload };
  if (typeof module !== "undefined" && module.exports) { module.exports = api; return; }
  // No re-render here: the player boots on the intro screen, and calling go() would overwrite the saved
  // resume position before the intro could offer it.
  root.ExplainQuestions = Object.assign(api, ui());
})(typeof window !== "undefined" ? window : globalThis);

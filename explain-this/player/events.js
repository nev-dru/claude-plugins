/* Learning-event log: POST to /api/events when served, localStorage + export when opened from disk. */
(function (root) {
  "use strict";

  function uuid() {
    if (root.crypto && root.crypto.randomUUID) return root.crypto.randomUUID();
    return "id-" + Date.now().toString(36) + "-" + Math.random().toString(36).slice(2);
  }

  function readStore(key) {
    try { const v = root.localStorage.getItem(key); return v ? JSON.parse(v) : []; } catch (e) { return []; }
  }

  function writeStore(key, value) {
    try { root.localStorage.setItem(key, JSON.stringify(value)); } catch (e) { /* storage unavailable */ }
  }

  function EventLog(meta, opts) {
    this.meta = meta;
    this.served = /^https?:$/.test((root.location && root.location.protocol) || "");
    this.endpoint = (opts && opts.endpoint) || "/api/events";
    this.key = "explain:events:" + meta.project_id + ":" + meta.slug;
    this.session = uuid();
    this.done = new Set(); // client_ids delivered, exported or dropped: never re-queued
    this.queue = [];
    this.persist();
  }

  // Merge with what other tabs of this lesson stored under the same key, so no tab erases another's events.
  EventLog.prototype.persist = function () {
    const seen = new Set();
    const self = this;
    this.queue = readStore(this.key).concat(this.queue).filter(function (e) {
      if (!e || seen.has(e.client_id) || self.done.has(e.client_id)) return false;
      seen.add(e.client_id);
      return true;
    });
    writeStore(this.key, this.queue);
  };

  EventLog.prototype.finish = function (events) {
    const self = this;
    events.forEach(function (e) { self.done.add(e.client_id); });
    this.queue = this.queue.filter(function (e) { return !self.done.has(e.client_id); });
    writeStore(this.key, readStore(this.key).filter(function (e) { return e && !self.done.has(e.client_id); }));
  };

  EventLog.prototype.send = function (kind, fields) {
    const f = fields || {};
    const ev = {
      client_id: uuid(), ts: new Date().toISOString(), session_id: this.session,
      lesson_slug: this.meta.slug, kind: kind, payload: f.payload || {},
    };
    if (this.meta.build_id) ev.build = this.meta.build_id;
    if (f.step_id) ev.step_id = f.step_id;
    if (f.question_id) ev.question_id = f.question_id;
    this.queue.push(ev);
    this.persist();
    if (this.served) this.flush();
    return ev;
  };

  EventLog.prototype.pending = function () { return this.queue.slice(); };

  const CHUNK_BYTES = 24 * 1024; // keepalive bodies are capped at 64 KiB in total; stay well under

  function nextChunk(queue, single) {
    const chunk = [];
    let size = 0;
    for (const e of queue) {
      const n = JSON.stringify(e).length + 1;
      if (chunk.length && (single || size + n > CHUNK_BYTES)) break;
      chunk.push(e);
      size += n;
    }
    return chunk;
  }

  // One request in flight at a time, in bounded chunks, until the queue is empty or the server is unavailable.
  // A 4xx means the batch itself is unacceptable: retry it one event at a time and drop only an event the
  // server rejects on its own, so it can never block the rest. A 5xx or network error keeps everything queued.
  EventLog.prototype.flush = function (opts) {
    if (!this.served || typeof root.fetch !== "function") return Promise.resolve();
    if (this.inFlight) return this.inFlight;
    const self = this;
    const keepalive = Boolean(opts && opts.keepalive);
    const step = function (single) {
      const batch = nextChunk(self.queue, single);
      if (batch.length === 0) return Promise.resolve();
      return root.fetch(self.endpoint, {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ events: batch }), keepalive: keepalive,
      }).then(function (res) {
        if (res.ok) { self.finish(batch); return step(single); }
        if (res.status < 400 || res.status >= 500) return undefined;
        if (batch.length > 1) return step(true);
        if (root.console) root.console.warn("explain-this: dropping an event the server cannot accept", res.status);
        self.finish(batch);
        return step(single);
      });
    };
    this.inFlight = step(false).catch(function () { /* stays queued */ }).then(function () { self.inFlight = null; });
    return this.inFlight;
  };

  // Exported events live in feedback.json now (import dedupes by client_id), so they leave local storage.
  EventLog.prototype.exportFile = function () {
    const events = this.queue.slice();
    const blob = new Blob([JSON.stringify({ project_id: this.meta.project_id, events: events }, null, 2)],
      { type: "application/json" });
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = "feedback.json";
    document.body.appendChild(a);
    a.click();
    a.remove();
    this.finish(events);
  };

  const api = { EventLog: EventLog };
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  root.ExplainEvents = api;
})(typeof window !== "undefined" ? window : globalThis);

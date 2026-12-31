const test = require("node:test");
const assert = require("node:assert/strict");

function setup(protocol) {
  const store = {};
  globalThis.window = globalThis;
  globalThis.location = { protocol };
  globalThis.localStorage = {
    getItem: (k) => (k in store ? store[k] : null),
    setItem: (k, v) => { store[k] = String(v); },
  };
  globalThis.crypto = require("node:crypto").webcrypto;
  delete require.cache[require.resolve("../events.js")];
  return { E: require("../events.js"), store };
}

test("file mode keeps events in localStorage with ids and session", () => {
  const { E, store } = setup("file:");
  const log = new E.EventLog({ project_id: "p", slug: "s" });
  log.send("lost", { step_id: "s1", payload: { note: "x" } });
  const ev = log.pending()[0];
  assert.equal(ev.kind, "lost");
  assert.equal(ev.lesson_slug, "s");
  assert.ok(ev.client_id && ev.session_id && ev.ts);
  assert.equal(JSON.parse(store["explain:events:p:s"]).length, 1);
});

test("storage failures never throw", () => {
  const { E } = setup("file:");
  globalThis.localStorage = { getItem() { throw new Error("denied"); }, setItem() { throw new Error("denied"); } };
  const log = new E.EventLog({ project_id: "p", slug: "s" });
  assert.doesNotThrow(() => log.send("lost", {}));
  assert.equal(log.pending().length, 1);
});

test("events carry the build id", () => {
  const { E } = setup("file:");
  const log = new E.EventLog({ project_id: "p", slug: "s", build_id: "B1", built_at: "2026-10-12T00:00:00Z" });
  assert.equal(log.send("lost", {}).build, "B1");
});

test("served flush sends bounded chunks, one request at a time, and drains a large queue", async () => {
  const { E } = setup("http:");
  const bodies = [];
  let inFlight = 0, maxInFlight = 0;
  globalThis.fetch = async (_url, opts) => {
    inFlight++; maxInFlight = Math.max(maxInFlight, inFlight);
    bodies.push(opts);
    await new Promise((r) => setTimeout(r, 1));
    inFlight--;
    return { ok: true };
  };
  const log = new E.EventLog({ project_id: "p", slug: "s" });
  for (let i = 0; i < 300; i++) log.send("segment", { payload: { pad: "x".repeat(200) } });
  await log.flush();
  await new Promise((r) => setTimeout(r, 50));
  assert.equal(log.pending().length, 0);
  assert.equal(maxInFlight, 1);
  assert.ok(bodies.every((o) => o.body.length < 32 * 1024 && o.keepalive !== true));
});

test("an event the server can never accept is dropped, later events still flow", async () => {
  const { E } = setup("http:");
  const delivered = [];
  globalThis.fetch = async (_url, opts) => {
    const events = JSON.parse(opts.body).events;
    if (events.some((e) => e.payload.huge)) return { ok: false, status: 413 };
    delivered.push(...events.map((e) => e.kind));
    return { ok: true, status: 200 };
  };
  const log = new E.EventLog({ project_id: "p", slug: "s" });
  log.send("lost", { payload: { huge: true } });
  log.send("wrong", {});
  await log.flush();
  await new Promise((r) => setTimeout(r, 20));
  assert.deepEqual(delivered.filter((k) => k === "wrong"), ["wrong"]);
  assert.equal(log.pending().length, 0);
});

test("server errors keep the batch queued", async () => {
  const { E } = setup("http:");
  globalThis.fetch = async () => ({ ok: false, status: 503 });
  const log = new E.EventLog({ project_id: "p", slug: "s" });
  log.send("lost", {});
  await log.flush();
  assert.equal(log.pending().length, 1);
});

test("two tabs of the same lesson keep each other's events", () => {
  const { E, store } = setup("file:");
  const a = new E.EventLog({ project_id: "p", slug: "s" });
  const b = new E.EventLog({ project_id: "p", slug: "s" });
  a.send("lost", {});
  b.send("wrong", {});
  const kinds = JSON.parse(store["explain:events:p:s"]).map((e) => e.kind).sort();
  assert.deepEqual(kinds, ["lost", "wrong"]);
});

test("export clears the exported events from storage", () => {
  const { E, store } = setup("file:");
  globalThis.Blob = class { constructor(parts) { this.parts = parts; } };
  globalThis.URL = { createObjectURL: () => "blob:x" };
  globalThis.document = { createElement: () => ({ click() {}, remove() {} }), body: { appendChild() {} } };
  const log = new E.EventLog({ project_id: "p", slug: "s" });
  log.send("lost", {});
  log.exportFile();
  assert.equal(log.pending().length, 0);
  assert.equal(JSON.parse(store["explain:events:p:s"]).length, 0);
});

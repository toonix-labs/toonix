// client/toonix-api.js ServerConnection: the page waits for the server, notices a lost link, probes it back with
// growing pauses (one probe at a time) and never sends a failed request again by itself.
import test from "node:test";
import assert from "node:assert/strict";
import { ServerConnection, ToonixApi } from "../client/toonix-api.js";

function fakeServer() {
  const s = { up: false, calls: [], fetch: async (url, init) => {
    s.calls.push([url, init?.method || "GET"]);
    if (!s.up) throw new TypeError("Failed to fetch");
    return { ok: true, status: 200, json: async () => ({ status: "ok" }), headers: { get: () => null } };
  } };
  return s;
}

function connection(server, opts = {}) {
  const pauses = [];
  const c = new ServerConnection("", { fetchImpl: server.fetch, wait: async ms => { pauses.push(ms); opts.onWait?.(ms); }, ...opts });
  const states = [];
  c.addEventListener("change", e => states.push(`${e.detail.from}>${e.detail.state}`));
  return { c, pauses, states };
}

test("start-up: waits for a slow server with growing pauses, then goes online", async () => {
  const server = fakeServer();
  let waits = 0;
  const { c, pauses, states } = connection(server, { onWait: () => { if (++waits === 4) server.up = true; } });
  assert.equal(c.state, "connecting");
  assert.equal(await c.probe(), true);
  assert.deepEqual(pauses, [500, 1000, 2000, 4000]);
  assert.deepEqual(states, ["connecting>online"]);
  assert.ok(server.calls.every(([url]) => url === "/api/health"));
});

test("server unavailable at start-up: bounded attempts, then offline; retry brings it back", async () => {
  const server = fakeServer();
  const { c, pauses, states } = connection(server, { attempts: 6 });
  assert.equal(await c.probe(), false);
  assert.equal(c.state, "offline");
  assert.equal(server.calls.length, 6);
  assert.deepEqual(pauses, [500, 1000, 2000, 4000, 8000]);   // capped at 8 s
  server.up = true;
  assert.equal(await c.retry(), true);
  assert.deepEqual(states, ["connecting>offline", "offline>reconnecting", "reconnecting>online"]);
});

test("link lost during use: one probe for many failures, and the failed requests are not repeated", async () => {
  const server = fakeServer();
  server.up = true;
  const api = new ToonixApi("", { connection: connection(server).c });
  const states = [];
  api.connection.addEventListener("change", e => states.push(e.detail.state));
  await api.health();
  assert.equal(api.connection.state, "online");

  server.up = false;
  let releaseWait;
  api.connection.wait = () => new Promise(resolve => { releaseWait = resolve; });
  const failures = await Promise.allSettled([api.resumeCleaning(), api.status(), api.tasks()]);
  assert.ok(failures.every(r => r.status === "rejected" && r.reason.code === "network_error"));
  assert.match(failures[0].reason.message, /reconnects by itself/);
  assert.equal(api.connection.state, "reconnecting");
  await new Promise(resolve => setTimeout(resolve, 0));
  const probes = server.calls.filter(([url]) => url === "/api/health").length;
  assert.equal(probes, 2);                                    // the first health() + ONE shared probe

  server.up = true;
  releaseWait();
  await api.connection._probe;
  assert.equal(api.connection.state, "online");
  assert.deepEqual(states, ["online", "reconnecting", "online"]);
  const writes = server.calls.filter(([, method]) => method !== "GET");
  assert.equal(writes.length, 1);                             // the failed POST was sent once, never again
});

test("a cancelled request does not mark the server as lost", async () => {
  const api = new ToonixApi("", { connection: new ServerConnection("", {
    fetchImpl: async () => { throw Object.assign(new Error("aborted"), { name: "AbortError" }); } }) });
  await assert.rejects(api.health(), e => e.code === "network_error");
  assert.equal(api.connection.state, "connecting");
  assert.equal(api.connection._probe, null);
});

// node --test worker.test.mjs: the relay against a stand-in for Cloudflare's hibernating WebSockets.
import { test } from "node:test";
import assert from "node:assert/strict";
import worker, { Room } from "./worker.js";

class Socket {
  constructor() { this.readyState = 1; this.got = []; }
  send(data) { if (this.readyState !== 1) throw new Error("closed"); this.got.push(new Uint8Array(data)); }
  close(code) { this.readyState = 3; this.code = code; }
  serializeAttachment(v) { this.kept = JSON.stringify(v); }
  deserializeAttachment() { return this.kept ? JSON.parse(this.kept) : null; }
}
globalThis.WebSocketPair = class { constructor() { this[0] = new Socket(); this[1] = new Socket(); } };
const RealResponse = globalThis.Response;
globalThis.Response = class extends RealResponse {          // Node's refuses a 101
  constructor(body, init = {}) {
    super(body, init.status === 101 ? {} : init);
    if (init.status === 101) Object.defineProperty(this, "status", { value: 101 });
  }
};

function room() {
  const all = [];
  const r = new Room({
    acceptWebSocket(ws, tags) { ws.tags = tags; all.push(ws); },
    getWebSockets: (tag) => all.filter((ws) => ws.readyState === 1 && (!tag || ws.tags.includes(tag))),
    getTags: (ws) => ws.tags,
  });
  const id = (n) => String(n).padStart(16, "0");
  const join = async (n) => {
    const res = await r.fetch(new Request(`http://x/v1/duel/GDZ7K2MN?m=${id(n)}`));
    return [res.status, all[all.length - 1]];
  };
  return { r, all, join };
}
const packet = () => { const b = new Uint8Array(96); b.set(new TextEncoder().encode("PADDUEL")); b[92] = 5; return b.buffer; };

test("a packet goes to the others in the room and not back", async () => {
  const { r, join } = room();
  const [[s, a], [, b], [, c]] = [await join(1), await join(2), await join(3)];
  assert.equal(s, 101);
  r.webSocketMessage(a, packet());
  assert.equal(a.got.length, 0);
  assert.deepEqual([b.got.length, c.got.length, b.got[0][92]], [1, 1, 5]);
});

test("the same machine back takes its own place", async () => {
  const { join } = room();
  const [, old] = await join(1);
  const [s, now] = await join(1);
  assert.deepEqual([s, old.readyState, now.readyState], [101, 3, 1]);
});

test("a full room refuses, unless one in it was not heard for an hour", async () => {
  const { join, all } = room();
  for (let n = 1; n <= 8; n++) assert.equal((await join(n))[0], 101);
  assert.equal((await join(9))[0], 503);
  assert.equal((await join(3))[0], 101);                     // one of the eight, back
  all[4].serializeAttachment({ at: Date.now() - 3601e3 });
  assert.equal((await join(9))[0], 101);
  assert.equal(all[4].readyState, 3);
});

test("what is not a duel's, or comes too fast, ends the line", async () => {
  const { r, join } = room();
  for (const bad of ["text", new ArrayBuffer(95), new ArrayBuffer(96)]) {
    const [, a] = await join(1);
    r.webSocketMessage(a, bad);
    assert.equal(a.code, 1008);
  }
  const [, a] = await join(1);
  for (let n = 0; n < 20; n++) r.webSocketMessage(a, packet());
  assert.equal(a.readyState, 1);
  for (let n = 0; n < 5; n++) r.webSocketMessage(a, packet());
  assert.equal(a.code, 1008);
});

test("only a machine with a good code gets to a room", async () => {
  const asked = [];
  const env = { ROOMS: { idFromName: (n) => n, get: (n) => ({ fetch: async () => { asked.push(n); return new Response("ok"); } }) } };
  const get = (path, up = "websocket") => worker.fetch(new Request(`http://x${path}`, { headers: up ? { "X-Up": up } : {} }), env);
  const m = "?m=0123456789abcdef";
  assert.equal((await get("/")).status, 404);
  assert.equal((await get("/v1/duel/GDZ7K2M0" + m)).status, 404);
  assert.equal((await get("/v1/duel/GDZ7K2MN")).status, 404);
  assert.equal((await get("/v1/duel/GDZ7K2MN" + m)).status, 426);
  const req = { url: "http://x/v1/duel/GDZ7K2MN" + m, method: "GET", headers: new Map([["Upgrade", "websocket"]]) };
  assert.equal((await worker.fetch(req, env)).status, 200);
  assert.deepEqual(asked, ["GDZ7K2MN"]);
});

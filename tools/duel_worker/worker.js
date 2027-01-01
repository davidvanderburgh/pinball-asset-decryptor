// PAD-2717: the relay two machines duel through when they are on different networks.
//
// GET /v1/duel/<CODE>?m=<machine id> with a WebSocket upgrade. Machines with one code are in one Room, and each packet
// one sends goes to the others in it. Nothing is stored and no score is logged. The same rules as
// pinball_decryptor/duel_relay.py, which anyone can run instead.
//
// An idle machine only sends protocol pings, which Cloudflare answers without waking the Room (the hibernation API).

const PATH = /^\/v1\/duel\/([A-HJKMNP-Z2-9]{8})$/;
const ID = /^[0-9a-f]{16}$/;
const PACKET = 96;
const MAGIC = [80, 65, 68, 68, 85, 69, 76];    // PADDUEL
const ROOM_MAX = 8;
const RATE = 5, BURST = 20;                    // packets a second, and at once
const STALE_MS = 3600 * 1000;                  // when the room is full, a machine not heard for this long makes way

const say = (status, text) => new Response(text, { status, headers: { "content-type": "text/plain" } });

export default {
  async fetch(request, env) {
    const url = new URL(request.url);
    const at = PATH.exec(url.pathname);
    if (!at || request.method !== "GET" || !ID.test(url.searchParams.get("m") || "")) return say(404, "This is a relay for Duel (PAD).");
    if ((request.headers.get("Upgrade") || "").toLowerCase() !== "websocket") return say(426, "Only a machine talks here.");
    return env.ROOMS.get(env.ROOMS.idFromName(at[1])).fetch(request);
  },
};

export class Room {
  constructor(ctx) {
    this.ctx = ctx;
    this.buckets = new Map();                  // lost when the room sleeps: a full bucket then, which is fine
  }

  async fetch(request) {
    const me = new URL(request.url).searchParams.get("m");
    const now = Date.now();
    const all = this.ctx.getWebSockets();
    for (const ws of this.ctx.getWebSockets(me)) this.hangUp(ws, 4000, "the same machine is back");
    const others = all.filter((ws) => !this.ctx.getTags(ws).includes(me) && ws.readyState === 1);
    if (others.length >= ROOM_MAX) {
      const heard = (ws) => (ws.deserializeAttachment() || { at: 0 }).at;
      const oldest = others.reduce((a, b) => (heard(a) <= heard(b) ? a : b));
      if (now - heard(oldest) < STALE_MS) return say(503, "This room is full.");
      this.hangUp(oldest, 4001, "the room is full");
    }
    const pair = new WebSocketPair();
    this.ctx.acceptWebSocket(pair[1], [me]);
    pair[1].serializeAttachment({ at: now });
    return new Response(null, { status: 101, webSocket: pair[0] });
  }

  webSocketMessage(ws, data) {
    const now = Date.now();
    if (!this.take(ws, now)) return this.hangUp(ws, 1008, "too fast");
    if (typeof data === "string" || data.byteLength !== PACKET) return this.hangUp(ws, 1008, "not a duel's packet");
    const head = new Uint8Array(data, 0, MAGIC.length);
    if (!MAGIC.every((c, i) => head[i] === c)) return this.hangUp(ws, 1008, "not a duel's packet");
    ws.serializeAttachment({ at: now });
    for (const other of this.ctx.getWebSockets()) {
      if (other === ws) continue;
      try { other.send(data); } catch { /* on its way out */ }
    }
  }

  webSocketClose(ws, code) {
    this.buckets.delete(ws);
    try { ws.close(code === 1005 || code === 1006 ? 1000 : code); } catch { /* closed already */ }
  }

  webSocketError(ws) { this.buckets.delete(ws); }

  take(ws, now) {
    const b = this.buckets.get(ws) || { left: BURST, at: now };
    b.left = Math.min(BURST, b.left + ((now - b.at) / 1000) * RATE) - 1;
    b.at = now;
    this.buckets.set(ws, b);
    return b.left >= 0;
  }

  hangUp(ws, code, why) {
    this.buckets.delete(ws);
    try { ws.close(code, why); } catch { /* closed already */ }
  }
}

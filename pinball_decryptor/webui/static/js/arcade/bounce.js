// The loading screen (PAD-2541): a steel ball bouncing around the whole window, off the four edges and off a few pinball
// parts put down at random, all in pixel art. It opens on the ball alone and the parts fade in over three
// seconds, so an app that is ready at once never flashes a full picture past. No gravity, no flippers and nothing to
// play: the app is ready too soon for that. It runs in a worker of its own, started by bootfield.js, so the page is free to load the app. Everything is
// drawn on a small see-through canvas and blown up whole pixels at a time, so the app's own background shows through in
// a light theme too. Plain 2D canvas only.
//
// The window shown while an update installs (core/update_splash.py, PAD-2751) wears the same look: it carries its own
// copy of the sprite recipes below and of the ball's rules, in Python and PowerShell, because it runs with the app
// closed. A change to how a part is painted here is made there too.
//
// When that window is up as the app starts, this is its next screen (PAD-2753): `room` in the start message is the room
// it has on show. Only its bare floor is shown here while that window grows onto this one, so there is never a second
// room to see. The answer to "drawn" is the ball, and the room is then drawn exactly as it lies over this one: as large
// (covering the window, the overhang cut off) and as plain (no soft shine yet). Once the ball runs here "taken" makes
// the window over it go, the shine comes up, and the walls move in to the edges that can be seen.

import { THEMES } from "./themes.js";
import { WIPE, Wipe } from "./wipe.js";

export const R = 7;                         // the ball, in art pixels
const STEP = 1 / 240, AXIS = 0.24;          // AXIS: the least part of its speed the ball keeps along each axis
const BAYER = [0, 8, 2, 10, 12, 4, 14, 6, 3, 11, 1, 9, 15, 7, 13, 5];
// seconds until every part is in, seconds one part takes, and how far in it is when the ball starts to feel it
const COMING = 3, RISE = 1.2, FIRM = 0.6;
const FLOOR = "#0d0f12";                    // the update window's room (core/update_splash.py)
const INK = [8, 8, 14], WHITE = [255, 255, 255];
const parse = (h) => { const n = parseInt(h.slice(1), 16); return [n >> 16, (n >> 8) & 255, n & 255]; };
const mix = (a, b, f) => a.map((v, i) => v + (b[i] - v) * f);
const mul = (c, f) => c.map((v) => v * f);
const clamp = (v, a, b) => Math.max(a, Math.min(b, v));
const rng = (a) => () => { a = (a + 0x6d2b79f5) | 0; let t = Math.imul(a ^ (a >>> 15), 1 | a); t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t; return ((t ^ (t >>> 14)) >>> 0) / 4294967296; };

// ---- where things are and how the ball moves; no drawing in here
export class Room {
  constructor(w, h, seed, given) {
    const r = this.rand = rng(seed), pick = (a, b) => a + Math.floor(r() * (b - a + 1));
    this.w = w; this.h = h; this.box = [0, 0, w, h]; this.time = 0; this.owed = 0; this.sparks = []; this.trail = []; this.tone = 0; this.kick = 0;
    this.parts = []; this.lamps = [];
    if (given) {                                           // the update window's room, all there
      this.parts = given.parts.map((p) => ({ ...p, t: -9 })); this.lamps = given.lamps.map((l) => ({ ...l, t: -9 }));
      this.speed = given.speed; this.ball = { ...given.ball };
      return;
    }
    const small = Math.min(w, h), roomy = clamp(w * h / 110000, 0.35, 2.4), add = (p) => { p.t = -9; p.tone = this.parts.length % 5; this.parts.push(p); return p; };
    // slings across one to three of the corners
    const corners = [[0, 0], [1, 0], [0, 1], [1, 1]].map((c) => [r(), c]).sort((a, b) => a[0] - b[0]).map((c) => c[1]);
    for (const [cx, cy] of corners.slice(0, pick(1, 3))) add({ kind: "sling", x: cx * w, y: cy * h, sx: cx ? -1 : 1, sy: cy ? -1 : 1, leg: Math.min(small * 0.3, pick(46, 60)) });
    // one or two banks of drop targets along the edges
    const sides = [0, 1, 2, 3].map((s) => [r(), s]).sort((a, b) => a[0] - b[0]).map((s) => s[1]);
    for (const side of sides.slice(0, pick(1, 2))) {
      const up = side < 2, n = pick(3, 4), long = up ? h : w, at = long * (0.36 + 0.28 * r()) - n * 7;
      const bank = add({ kind: "bank", up, wall: side % 2 ? (up ? w : h) : 0, dir: side % 2 ? -1 : 1, back: 0, list: [] });
      for (let i = 0; i < n; i++) bank.list.push({ a: at + i * 14, b: at + i * 14 + 11, down: false, t: -9 });
    }
    // the rest stands free, spread out, always with room for the ball to get by
    const free = (kind, size) => {
      let best = null, far = -1;
      for (let i = 0; i < 60; i++) {
        const x = r() * w, y = r() * h, d = this.gap(x, y) - size;
        if (d > R * 3.2 && Math.min(d, 70 + 40 * r()) > far) { far = Math.min(d, 70 + 40 * r()); best = [x, y]; }
      }
      return best && add({ kind, x: best[0], y: best[1], r: size });
    };
    for (let i = 0, n = Math.round(pick(4, 5) * Math.max(0.6, roomy)); i < n; i++) free("bumper", pick(15, 18));
    if (r() < 0.65) free("disc", 21);
    for (let i = 0, n = pick(1, 2); i < n; i++) free("post", 5);
    // lamps in the floor: the ball rolls over them
    for (let i = 0, n = Math.round(9 * roomy); i < n; i++) for (let go = 0; go < 20; go++) {
      const x = 12 + r() * (w - 24), y = 12 + r() * (h - 24);
      if (this.gap(x, y) < 11 || this.lamps.some((l) => Math.hypot(l.x - x, l.y - y) < 34)) continue;
      this.lamps.push({ x, y, shape: pick(0, 2), turn: pick(0, 3), tone: pick(0, 4), t: -9 });
      break;
    }
    const a = 0.65 + 0.3 * r(), q = pick(0, 3);
    this.speed = Math.hypot(w / 1.4, h / 1.0);
    this.ball = { x: w / 2, y: h / 2, vx: Math.cos(a) * (q & 1 ? 1 : -1), vy: Math.sin(a) * (q & 2 ? 1 : -1) };
    for (let i = 0; i < 200 && this.gap(this.ball.x, this.ball.y) < R + 2; i++) { this.ball.x = w * (0.2 + 0.6 * r()); this.ball.y = h * (0.2 + 0.6 * r()); }
    // they come in one after another, in no order, the last of them all there at COMING
    const come = (list) => list.map((p) => [r(), p]).sort((p, q) => p[0] - q[0]).forEach(([, p], i, all) => { p.from = 0.3 + (COMING - RISE - 0.3) * i / Math.max(1, all.length - 1); });
    come(this.parts); come(this.lamps);
    this.level();
  }
  // the ball and everything it lit, as the update window had them `age` seconds ago
  take(d, age) {
    this.time = d.time; this.kick = d.kick; this.tone = d.tone;
    this.ball = { x: d.x, y: d.y, vx: d.vx, vy: d.vy };
    this.parts.forEach((p, i) => { p.t = d.parts[i]; p.solid = this.seen(p) >= FIRM; });
    this.lamps.forEach((l, i) => { l.t = d.lamps[i]; });
    this.sparks = d.sparks.map(([x, y, vx, vy, end, tone]) => ({ x, y, vx, vy, end, tone }));
    // its places are one a frame, these are one a step
    this.trail = d.trail.slice(1).flatMap(([x, y], i) => [1, 2, 3, 4].map((k) => d.trail[i].map((v, j) => v + ([x, y][j] - v) * k / 4)));
    for (let left = clamp(age, 0, 1); left > 0; left -= 0.05) this.run(Math.min(0.05, left));
  }
  // walls inside the room's own, each solid once the ball is on this side of it
  wall() {
    const b = this.ball, n = this.near;
    if (!n) return;
    if (b.x >= n[0] + R) this.box[0] = n[0]; if (b.y >= n[1] + R) this.box[1] = n[1];
    if (b.x <= n[2] - R) this.box[2] = n[2]; if (b.y <= n[3] - R) this.box[3] = n[3];
  }
  // how far in a part or a floor lamp is: 0 not there yet, 1 all there
  seen(p) { const f = clamp((this.time - p.from) / RISE, 0, 1); return f * f * (3 - 2 * f); }
  // how far a point is from the nearest edge or part
  gap(x, y) { return this.parts.reduce((d, p) => Math.min(d, this.off(p, x, y)), Math.min(x, y, this.w - x, this.h - y)); }
  off(p, x, y) {
    if (p.kind === "sling") return ((x - p.x) * p.sx + (y - p.y) * p.sy - p.leg) / Math.SQRT2;
    if (p.kind === "bank") {
      const along = p.up ? y : x, out = Math.abs((p.up ? x : y) - p.wall) - 7, a = p.list[0].a, b = p.list[p.list.length - 1].b;
      return Math.hypot(Math.max(0, out), Math.max(0, a - along, along - b));
    }
    return Math.hypot(x - p.x, y - p.y) - p.r;
  }
  // off a surface that faces (nx, ny); true when the ball was on its way in
  glance(nx, ny) {
    const b = this.ball, d = b.vx * nx + b.vy * ny;
    if (d >= 0) return false;
    b.vx -= 2 * d * nx; b.vy -= 2 * d * ny;
    this.level();
    return true;
  }
  // never nearly straight up and down or side to side: that would go on for ever
  level() {
    const b = this.ball, n = Math.hypot(b.vx, b.vy) || 1;
    b.vx /= n; b.vy /= n;
    if (Math.abs(b.vx) < AXIS) b.vx = AXIS * (b.vx < 0 ? -1 : 1);
    if (Math.abs(b.vy) < AXIS) b.vy = AXIS * (b.vy < 0 ? -1 : 1);
    const l = Math.hypot(b.vx, b.vy); b.vx /= l; b.vy /= l;
  }
  hit(p, x, y, kick, n) {
    p.t = this.time; this.tone = p.tone; this.kick = Math.max(this.kick, kick);
    for (let i = 0; i < n && this.sparks.length < 60; i++) {
      const a = this.rand() * 6.283, v = 40 + 120 * this.rand();
      this.sparks.push({ x, y, vx: Math.cos(a) * v, vy: Math.sin(a) * v, end: this.time + 0.15 + 0.3 * this.rand(), tone: p.tone });
    }
  }
  tick() {
    const b = this.ball, v = this.speed * (1 + this.kick) * STEP;
    this.time += STEP; this.kick *= 1 - STEP / 0.3;
    b.x += b.vx * v; b.y += b.vy * v;
    const [x0, y0, x1, y1] = this.box;
    if (b.x < x0 + R) { b.x = x0 + R; this.glance(1, 0); } else if (b.x > x1 - R) { b.x = x1 - R; this.glance(-1, 0); }
    if (b.y < y0 + R) { b.y = y0 + R; this.glance(0, 1); } else if (b.y > y1 - R) { b.y = y1 - R; this.glance(0, -1); }
    for (const p of this.parts) {
      // solid once it can be seen, and never around the ball
      if (!p.solid) { if (this.seen(p) < FIRM || this.off(p, b.x, b.y) < R + 3) continue; p.solid = true; }
      if (p.kind === "sling") {
        const d = ((b.x - p.x) * p.sx + (b.y - p.y) * p.sy - p.leg) / Math.SQRT2 - R - 2;
        if (d >= 0) continue;
        const nx = p.sx / Math.SQRT2, ny = p.sy / Math.SQRT2;
        b.x -= nx * d; b.y -= ny * d;
        if (this.glance(nx, ny)) this.hit(p, b.x - nx * R, b.y - ny * R, 0.45, 7);
      } else if (p.kind === "bank") {
        if (p.back && this.time > p.back) { p.back = 0; for (const q of p.list) q.down = false; }
        for (const q of p.list) {
          if (q.down) continue;
          const at = p.up ? b.y : b.x, near = clamp(at, q.a, q.b), out = ((p.up ? b.x : b.y) - p.wall) * p.dir - 6, off = at - near;
          const d = Math.hypot(Math.max(0, out), off);
          if (d >= R) continue;
          if (out > 0 && Math.abs(off) < 0.01) { if (p.up) this.glance(p.dir, 0); else this.glance(0, p.dir); }
          else if (d > 0.01) { const o = Math.max(0, out) * p.dir / d, f = off / d; if (p.up) this.glance(o, f); else this.glance(f, o); }
          q.down = true; q.t = this.time;
          this.hit(p, p.up ? p.wall + p.dir * 6 : near, p.up ? near : p.wall + p.dir * 6, 0.12, 5);
          if (p.list.every((k) => k.down)) p.back = this.time + 0.7;
        }
      } else {
        const dx = b.x - p.x, dy = b.y - p.y, d = Math.hypot(dx, dy) || 1;
        if (p.kind === "disc") {                           // flat and turning: it takes the ball round with it
          if (d > p.r + 2) continue;
          const c = Math.cos(4 * STEP), s = Math.sin(4 * STEP), vx = b.vx;
          b.vx = vx * c - b.vy * s; b.vy = vx * s + b.vy * c; p.t = this.time; this.tone = p.tone;
        } else if (d < p.r + R) {
          b.x = p.x + dx / d * (p.r + R); b.y = p.y + dy / d * (p.r + R);
          if (this.glance(dx / d, dy / d)) this.hit(p, p.x + dx / d * p.r, p.y + dy / d * p.r, p.kind === "bumper" ? 0.6 : 0, p.kind === "bumper" ? 10 : 3);
        }
      }
    }
    // pushed out of a part and into an edge, or the other way about: back inside
    b.x = clamp(b.x, x0 + R, x1 - R); b.y = clamp(b.y, y0 + R, y1 - R); this.wall();
    for (const l of this.lamps) if (this.seen(l) > FIRM && Math.hypot(b.x - l.x, b.y - l.y) < R + 5) l.t = this.time;
    for (const s of this.sparks) { s.x += s.vx * STEP; s.y += s.vy * STEP; }
  }
  run(dt) {
    this.owed = Math.min(0.1, this.owed + dt);
    while (this.owed >= STEP) { this.owed -= STEP; this.tick(); this.trail.push([this.ball.x, this.ball.y]); }
    if (this.trail.length > 40) this.trail.splice(0, this.trail.length - 40);
    this.sparks = this.sparks.filter((s) => s.end > this.time);
  }
}

// ---- the picture
const sheet = (w, h) => { const c = new OffscreenCanvas(Math.max(1, Math.ceil(w)), Math.max(1, Math.ceil(h))); return [c, c.getContext("2d")]; };
// a picture made pixel by pixel; fn(x, y, distance) gives [r, g, b, alpha] or nothing, the middle is 0, 0
function sprite(size, fn) {
  const q = Math.ceil(size) + 1, [c, g] = sheet(2 * q, 2 * q), d = g.createImageData(2 * q, 2 * q);
  for (let y = 0; y < 2 * q; y++) for (let x = 0; x < 2 * q; x++) {
    const a = x + 0.5 - q, b = y + 0.5 - q, col = fn(a, b, Math.hypot(a, b), BAYER[(y & 3) * 4 + (x & 3)] / 16);
    if (!col) continue;
    const i = (y * 2 * q + x) * 4;
    d.data[i] = col[0]; d.data[i + 1] = col[1]; d.data[i + 2] = col[2]; d.data[i + 3] = col.length > 3 ? col[3] * 255 : 255;
  }
  g.putImageData(d, 0, 0);
  return { c, q };
}

class Art {
  constructor(theme, pool = 56) {
    const lamps = this.lamps = THEMES[theme].lamps.map(parse), metal = parse(THEMES[theme].metal);
    this.metal = metal;
    this.text = lamps.map((c) => `rgb(${c.join()})`);
    // light on the floor in dithered steps, and the soft shine over it
    this.pool = lamps.map((c) => sprite(pool, (x, y, d, n) => { const f = (1 - d / pool) ** 1.6 * 5, k = Math.floor(f) + (f % 1 > n ? 1 : 0); return k > 0 ? [...c, k * 0.13] : null; }));
    this.soft = lamps.map((c) => { const [s, g] = sheet(64, 64), f = g.createRadialGradient(32, 32, 0, 32, 32, 32); f.addColorStop(0, `rgba(${c.join()},.85)`); f.addColorStop(0.35, `rgba(${c.join()},.3)`); f.addColorStop(1, `rgba(${c.join()},0)`); g.fillStyle = f; g.fillRect(0, 0, 64, 64); return s; });
    this.shade = (r) => sprite(r + 1, (x, y, d, n) => (d < r && (d < r - 3 || n < 0.5) ? [0, 0, 0, 0.42] : null));
    this.steel = sprite(R, (x, y, d) => {
      if (d > R) return null;
      const l = Math.hypot(x + 2.4, y + 2.6);
      return l < 1.7 ? WHITE : l < 3.9 ? [222, 228, 236] : l < 6.2 ? [156, 164, 178] : d > R - 1 ? [46, 50, 62] : [96, 102, 120];
    });
    this.ghosts = lamps.map((c) => Array.from({ length: 7 }, (_, i) => { const r = R - 0.6 - i * 0.75; return sprite(r, (x, y, d, n) => (d < r && n > 0.12 + i * 0.09 ? [...c, 0.6 - i * 0.06] : null)); }));
    this.made = new Map();
  }
  part(p, on) {
    const key = [p.kind, p.r || p.leg, p.sx, p.sy, p.tone, on].join();
    if (!this.made.has(key)) this.made.set(key, this[p.kind](p, on, this.lamps[p.tone]));
    return this.made.get(key);
  }
  bumper(p, on, c) {                                       // a skirt, a ring of light and the cap with its star
    const r = p.r, cap = r * 0.74, { metal } = this;
    return sprite(r, (x, y, d, n) => {
      if (d > r) return null;
      const lit = (x + y) / r + n * 0.5;                   // the light comes from the top left
      if (d > r - 1.1) return on ? mix(c, WHITE, 0.6) : INK;
      if (d > cap + 1) return on ? mix(c, WHITE, lit < 0 ? 0.55 : 0.2) : mul(metal, lit < -0.5 ? 1.05 : lit < 0.45 ? 0.72 : 0.45);
      if (d > cap) return on ? WHITE : INK;
      const star = cap * (0.5 + 0.24 * Math.cos(Math.atan2(x, -y) * 5)), face = d < star ? [250, 248, 240] : c;
      if (Math.hypot(x + cap * 0.45, y + cap * 0.5) < 1.6) return WHITE;
      return on ? mix(face, WHITE, 0.35) : mul(face, lit < -0.35 ? 0.96 : lit < 0.55 ? 0.76 : 0.54);
    });
  }
  post(p, on, c) {
    return sprite(p.r, (x, y, d) => (d > p.r ? null : d > p.r - 1 ? INK : d > p.r - 2.3 ? (on ? WHITE : [214, 210, 204]) : on ? mix(c, WHITE, 0.4) : mul(c, x + y < 0 ? 0.9 : 0.6)));
  }
  disc(p, on, c) {                                         // eight pictures of a third of a turn
    const b = this.lamps[(p.tone + 2) % 5];
    return Array.from({ length: 8 }, (_, i) => sprite(p.r, (x, y, d) => {
      if (d > p.r) return null;
      if (d > p.r - 1.2) return INK;
      if (d > p.r - 2.6) return mul(this.metal, x + y < 0 ? 1 : 0.6);
      if (d < 3.6) return d < 2.2 ? this.metal : INK;
      const arm = ((Math.atan2(y, x) / 6.2832 * 3 - i / 8 + d / p.r * 0.8) % 1 + 2) % 1;
      return mul(arm < 0.5 ? c : b, (arm % 0.5 < 0.08 ? 1 : 0.62) * (on ? 1.4 : 0.85)).map((v) => Math.min(255, v));
    }));
  }
  sling(p, on, c) {                                        // the plastic in its corner, a lamp under it, the rubber across
    const L = p.leg;
    return sprite(L, (x, y, d, n) => {
      const u = x * p.sx, v = y * p.sy, e = (L - u - v) / Math.SQRT2;
      if (u < 0 || v < 0 || e < -2.4) return null;
      if (e < 1.8) return e < -1.6 || e > 1 ? INK : on ? WHITE : [206, 202, 196];
      if (e < 3) return mul(this.metal, 0.5);
      const m = L * 0.24, k = Math.hypot(u - m, v - m);
      if (k < 5.4) return k > 4.4 ? INK : on ? WHITE : mix(c, WHITE, k < 2 ? 0.7 : 0.25);
      const band = Math.floor((e - 3) / 5) % 2, f = (band ? 0.62 : 0.3) + (on ? 0.38 : 0) + (n - 0.5) * 0.1 * (on ? 0 : 1);
      return e < 4.2 ? mix(c, WHITE, on ? 0.6 : 0.2) : mul(c, f);
    });
  }
}
// the three lamps in the floor, one row of pixels to a string
const SHAPES = [["..xxx..", ".xxxxx.", "xxxxxxx", "xxxxxxx", "xxxxxxx", ".xxxxx.", "..xxx.."], ["...x...", "..xxx..", ".xxxxx.", "xxxxxxx", "..xxx..", "..xxx..", "..xxx.."], ["...x...", "..xxx..", ".xxxxx.", "xxxxxxx", ".xxxxx.", "..xxx..", "...x..."]];

export function startBounce(canvas, o, post) {
  const out = canvas.getContext("2d");
  const raf = typeof requestAnimationFrame === "function" ? requestAnimationFrame.bind(globalThis) : (f) => setTimeout(() => f(performance.now()), 16);
  const seed = o.seed || 1 + Math.floor(Math.random() * 1e9), keys = Object.keys(THEMES), theme = THEMES[o.look] ? o.look : keys[seed % keys.length];
  const from = o.room && !o.calm ? o.room : null, art = new Art(from ? from.look : theme, from ? 28 : 56);
  // px: the canvas's pixels to one art pixel; ox, oy: where the room's corner is. still: only the floor; own: seconds it has run here
  let room, scene, g, px, ox = 0, oy = 0, last = 0, ground = "", wipe = null, since = 0, done = false, still = !!from, own = 0, took = 0;
  const edges = () => { room.box = [0, 0, room.w, room.h]; room.near = [-ox / px, -oy / px, room.w + ox / px, room.h + oy / px]; room.wall(); };
  const size = ({ w, h, dpr }) => {
    canvas.width = Math.max(80, Math.round(w * dpr)); canvas.height = Math.max(80, Math.round(h * dpr));
    if (from) {
      px = Math.max(canvas.width / from.w, canvas.height / from.h); ox = (canvas.width - from.w * px) / 2; oy = (canvas.height - from.h * px) / 2;
      if (!room) { [scene, g] = sheet(from.w, from.h); room = new Room(from.w, from.h, seed, from); }
      if (room.near) edges();
      return;
    }
    px = Math.max(1, Math.round(Math.min(canvas.height, canvas.width * 0.8) / 265));
    [scene, g] = sheet(canvas.width / px, canvas.height / px);
    const time = room ? room.time : 0;        // another window size: a new room, as far in as the old one was
    room = new Room(canvas.width / px, canvas.height / px, seed); room.time = time;
    // with less motion asked for: one still picture, all there and lit
    if (o.calm) { room.time = COMING; for (const p of room.parts) p.t = COMING - 0.22; }
  };
  const stamp = (s, x, y) => g.drawImage(s.c, Math.round(x) - s.q, Math.round(y) - s.q);
  const light = (tone, x, y, r, power) => { if (from) floor(tone, x, y, r, power); else if (power > 0.02) { g.globalAlpha = Math.min(1, power); const s = art.pool[tone], q = Math.round(r); g.drawImage(s.c, Math.round(x) - q, Math.round(y) - q, 2 * q, 2 * q); } };
  // the update window's lights: smaller, and each blown up on its own, so they are drawn straight on the canvas
  const floor = (tone, x, y, r, power) => { if (power > 0) { const s = art.pool[tone], q = Math.round(r); out.globalAlpha = Math.min(1, power); out.drawImage(s.c, ox + (Math.round(x) - q) * px, oy + (Math.round(y) - q) * px, 2 * q * px, 2 * q * px); } };
  const reach = from ? { part: 24, hit: 20, ball: 20, lamp: 12 } : { part: 40, hit: 34, ball: 34, lamp: 20 };
  const fade = (p, len) => clamp(1 - (room.time - p.t) / len, 0, 1);
  const middle = (p) => (p.kind === "sling" ? [p.x + p.sx * p.leg * 0.3, p.y + p.sy * p.leg * 0.3] : p.kind === "bank" ? (() => { const m = (p.list[0].a + p.list[p.list.length - 1].b) / 2, k = p.wall + p.dir * 4; return p.up ? [k, m] : [m, k]; })() : [p.x, p.y]);
  const draw = () => {
    const t = room.time, { ball: b, trail } = room;
    g.clearRect(0, 0, scene.width, scene.height);
    if (from) { out.globalCompositeOperation = "source-over"; out.globalAlpha = 1; out.fillStyle = FLOOR; out.fillRect(0, 0, canvas.width, canvas.height); out.imageSmoothingEnabled = false; }
    // the light on the floor first
    for (const p of room.parts) { const [x, y] = middle(p), f = fade(p, 0.45); light(p.tone, x, y, reach.part + reach.hit * f, room.seen(p) * ((p.kind === "post" ? 0 : 0.42) + 0.58 * f)); }
    light(room.tone, b.x, b.y, reach.ball, 0.55);
    for (const l of room.lamps) {
      const f = Math.max(fade(l, 1.1), Math.max(0, Math.sin(t * 3.2 - (l.x + l.y) / 55)) ** 6 * 0.8), c = art.lamps[l.tone], there = room.seen(l);
      if (!there) continue;
      if (f > 0.1) light(l.tone, l.x, l.y, reach.lamp, f * 0.9 * there);
      const X = Math.round(l.x) - 3, Y = Math.round(l.y) - 3, rows = SHAPES[l.shape];
      g.globalAlpha = there;
      for (let j = 0; j < 7; j++) for (let i = 0; i < 7; i++) {
        const [u, v] = [[i, j], [j, 6 - i], [6 - i, 6 - j], [6 - j, i]][l.turn];
        if (rows[v][u] !== "x") continue;
        const rim = !(rows[v][u - 1] === "x" && rows[v][u + 1] === "x" && (rows[v - 1] || "")[u] === "x" && (rows[v + 1] || "")[u] === "x");
        g.fillStyle = `rgb(${mix(mul(c, rim ? 0.3 : 0.45), rim ? c : mix(c, WHITE, 0.65), f).map(Math.round).join()})`;
        g.fillRect(X + i, Y + j, 1, 1);
      }
    }
    g.globalAlpha = 1;
    // what lies flat, then the ball, then what stands up
    const show = (p) => {
      const f = fade(p, 0.16) > 0.3, there = room.seen(p);
      if (!there) return;
      g.globalAlpha = there;
      if (p.kind === "bank") {
        for (const q of p.list) {
          const n = q.b - q.a, put = (d, s, from, len) => { const k = p.dir > 0 ? p.wall + d : p.wall - d - s; g.fillRect(Math.round(p.up ? k : q.a + from), Math.round(p.up ? q.a + from : k), Math.round(p.up ? s : len), Math.round(p.up ? len : s)); };
          g.fillStyle = "#08080e"; put(0, q.down ? 3 : 7, -1, n + 2);
          if (q.down) { g.fillStyle = t - q.t < 0.25 ? "#ffffff" : art.text[p.tone]; put(0, 2, 0, n); continue; }
          g.fillStyle = art.text[p.tone]; put(1, 5, 0, n);
          g.fillStyle = "#ffffff"; put(4, 1, 1, n - 2); put(2, 1, n / 2 - 1, 2);
        }
        return;
      }
      const s = art.part(p, f);
      if (p.kind === "disc") { stamp(s[Math.floor(t * 7) % 8], p.x, p.y); return; }
      if (p.kind === "bumper") { p.shade = p.shade || art.shade(p.r); stamp(p.shade, p.x + 3, p.y + 4); }
      stamp(s, p.x, p.y);
      const age = t - p.t;
      if (p.kind === "bumper" && age < 0.3 && !o.calm && p.t >= took) {  // a ring runs out from the one that was hit
        const r = p.r + 2 + age * 90, n = Math.round(r * 2.2); g.fillStyle = art.text[p.tone]; g.globalAlpha = 1 - age / 0.3;
        for (let i = 0; i < n; i++) g.fillRect(Math.round(p.x + Math.cos(i / n * 6.283) * r), Math.round(p.y + Math.sin(i / n * 6.283) * r), 1, 1);
        g.globalAlpha = 1;
      }
    };
    for (const p of room.parts) if (p.kind === "disc") show(p);
    g.globalAlpha = 1;
    for (let i = 6; i >= 0; i--) { const q = trail[trail.length - 5 - i * 5]; if (q) stamp(art.ghosts[room.tone][i], q[0], q[1]); }
    stamp(art.under = art.under || art.shade(R), b.x + 2, b.y + 3);
    stamp(art.steel, b.x, b.y);
    for (const p of room.parts) if (p.kind !== "disc") show(p);
    g.globalAlpha = 1;
    for (const s of room.sparks) { g.fillStyle = s.end - t > 0.2 ? "#ffffff" : art.text[s.tone]; g.fillRect(Math.round(s.x), Math.round(s.y), 1, 1); }
    // blown up, and the soft shine over the hard pixels
    out.globalCompositeOperation = "source-over"; out.globalAlpha = 1; if (!from) out.clearRect(0, 0, canvas.width, canvas.height);
    const up = o.calm ? 1 : clamp(t / 0.9, 0, 1) ** 1.7;       // softly: the app may be ready at once
    out.globalAlpha = up; out.imageSmoothingEnabled = false; out.drawImage(scene, ox, oy, scene.width * px, scene.height * px);
    out.imageSmoothingEnabled = true;
    const glow = from ? clamp(own / 0.8, 0, 1) : 1, soft = from ? 0.6 : 1;     // over a room that has just come over: slowly
    const shine = (tone, x, y, r, power) => { if (power > 0.02) { out.globalAlpha = power * up * glow; out.drawImage(art.soft[tone], ox + (x - r) * px, oy + (y - r) * px, 2 * r * px, 2 * r * px); } };
    for (const p of room.parts) { const f = fade(p, 0.35); if (p.kind !== "post") shine(p.tone, ...middle(p), (30 + 34 * f) * soft, room.seen(p) * (0.16 + 0.6 * f)); }
    shine(room.tone, b.x, b.y, 26 * soft, 0.3);
    if (still) { out.globalAlpha = 1; out.fillStyle = FLOOR; out.fillRect(0, 0, canvas.width, canvas.height); }   // its parts are painted by now, for later
    // leaving: the window's own colour goes behind the picture, so that the page can take its own away
    if (ground) { out.globalCompositeOperation = "destination-over"; out.globalAlpha = 1; out.fillStyle = ground; out.fillRect(0, 0, canvas.width, canvas.height); }
    if (wipe) wipe.draw(out, canvas.width, canvas.height, Math.min(1, since / WIPE));
  };
  const loop = (now) => {
    const dt = last ? (now - last) / 1000 : 0;
    room.run(dt); own += dt; last = now;
    if (wipe) since += Math.min(0.05, dt);
    draw();
    if (wipe && since >= WIPE) { done = true; post({ type: "gone" }); } else raf(loop);
  };
  // PAD-2753: the floor is on the screen: the update window may grow onto it, and says where its ball is
  const say = (body) => fetch("/api/splash", { method: "POST", body: JSON.stringify(body), headers: { "Content-Type": "application/json", "X-PAD-Token": o.token } }).then((r) => r.json());
  const shown = () => new Promise((then) => raf(() => raf(then)));
  const carry = async () => {
    let ball = null;
    try { await shown(); ball = (await say({ step: "drawn", carry: true })).ball; } catch (e) { /* a ball of its own */ }
    still = false;
    if (ball) { room.take(ball, (Date.now() - ball.utc) / 1000); took = room.time; }
    draw(); raf(loop);
    try { await shown(); if (ball) await say({ step: "taken" }); } catch (e) { /* it goes by itself */ }
    edges();
    post({ type: "taken" });
  };
  size(o);
  draw(); post({ type: "ready" });
  if (from) carry(); else if (!o.calm) raf(loop);
  return { message(m) { if (m.type === "size") { size(m); draw(); }
    else if (o.calm || done) return;
    // "leave": the ground goes in, and the page is told once that is on the screen; "go": the page's own is away
    else if (m.type === "leave") { ground = m.ground; draw(); raf(() => raf(() => post({ type: "covered" }))); }
    else if (m.type === "go" && !wipe) wipe = new Wipe(clamp(ox + room.ball.x * px, 0, canvas.width), clamp(oy + room.ball.y * px, 0, canvas.height), art.lamps[room.tone], 0.5 + 0.5 * Math.min(1, room.time / 3));   // no flash at a quick start
  } };
}

if (typeof WorkerGlobalScope !== "undefined" && self instanceof WorkerGlobalScope) {
  let run = null;
  self.onmessage = (e) => { if (e.data.type === "start") run = startBounce(e.data.canvas, e.data, (m) => self.postMessage(m)); else if (run) run.message(e.data); };
}

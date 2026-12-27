// Draws the made-up table as pixel art (PAD-2541). Everything is painted by hand, pixel by pixel, on a small canvas and
// blown up whole pixels at a time; the light is its own small picture, added soft on top, so hard pixels glow.
//
// The art is made twice from one drawing: nearly dark, and fully lit. Each frame the lit one shows through wherever the
// lamps, the bumpers and the white bulbs throw their light, in their color. Plain 2D canvas only.

import { layout } from "../core/dots.js?arcade";
import { THEMES, W, H, BALL, LEFT, archY, segPoint, rng } from "./table.js";
import { flipCap } from "./physics.js";
import { BALLS } from "./rules.js";

const BAYER = [0, 8, 2, 10, 12, 4, 14, 6, 3, 11, 1, 9, 15, 7, 13, 5];
const parse = (h) => { const n = parseInt(h.slice(1), 16); return [n >> 16, (n >> 8) & 255, n & 255]; };
const css = (c) => `rgb(${c[0]},${c[1]},${c[2]})`;
const hexOf = (n) => "#" + (n >>> 0).toString(16).padStart(6, "0");
const mul = (c, f) => [c[0] * f, c[1] * f, c[2] * f];
const mix = (a, b, f) => [a[0] + (b[0] - a[0]) * f, a[1] + (b[1] - a[1]) * f, a[2] + (b[2] - a[2]) * f];
const INK = [6, 6, 12];
const DMD = { glass: "#0c0603", off: "#2a1405", mid: "#8a4206", on: "#ffb433", rim: "#3a3d46", rimLit: "#6a6e7c" };

let makeCanvas = (w, h) => {
  if (typeof OffscreenCanvas !== "undefined") return new OffscreenCanvas(w, h);
  const c = document.createElement("canvas"); c.width = w; c.height = h; return c;
};
const canvasOf = (w, h) => { const c = makeCanvas(Math.max(1, Math.ceil(w)), Math.max(1, Math.ceil(h))); return [c, c.getContext("2d")]; };

// A look's picture at one point of a w x h view: a sky in dithered steps and the land in front of it. The table's
// playfield and the room behind the table are both views of it.
function landscape(key, seed, sunX, w, h, horizon) {
  const th = THEMES[key], sky = th.sky.map(parse), sun = parse(th.sun), r = rng(seed ^ 0x77), sr = Math.min(w, h) * 0.2;
  const sx = sunX * w, sy = horizon * h - sr * (key === "city" ? 0.35 : key === "sea" ? 0.9 : 0.75);
  const ridge = (rough, base, amp) => {                  // a jagged line across the view
    const pts = Array.from({ length: Math.max(3, Math.ceil(w / rough) + 2) }, () => r());
    return (x) => { const i = Math.max(0, x / rough), k = Math.floor(i), f = i - k; return base + amp * ((pts[k % pts.length]) * (1 - f) + pts[(k + 1) % pts.length] * f); };
  };
  const towers = [], tw = 9;
  for (let x = 0; x < w + 40;) { const bw = tw + Math.floor(r() * 3) * 5; towers.push([x, x + bw, 0.1 + 0.3 * r() * r() + 0.05, r()]); x += bw + (r() < 0.25 ? 3 : 0); }
  const far = ridge(w > 400 ? 60 : 34, 0.1, 0.24), near = ridge(w > 400 ? 90 : 52, 0.02, 0.14);
  const star = (x, y) => { const n = Math.sin(Math.floor(x) * 127.1 + Math.floor(y) * 311.7 + seed) * 43758.5453; return n - Math.floor(n); };
  const hy = horizon * h;
  return (x, y, px, py) => {
    const d = (BAYER[(py & 3) * 4 + (px & 3)] + 0.5) / 16;
    const step = (v) => { const g = Math.max(0, Math.min(sky.length - 1.001, v)), i = Math.floor(g); return sky[Math.min(sky.length - 1, i + (g - i > d ? 1 : 0))]; };
    if (y < hy) {
      const up = (hy - y) / h;
      if (key === "city") for (const t of towers) if (x >= t[0] && x < t[1]) {
        if (up < t[2]) { const win = (px + Math.floor(t[3] * 9)) % 4 === 1 && py % 4 === 2 && star(px * 3, py) > 0.55; return win ? (t[3] > 0.5 ? sun : parse(th.line)) : mix(sky[0], sky[1], t[3] * 0.7); }
        break;
      }
      if (key === "peaks" || key === "desert") {
        const a = far(x), n = near(x);
        if (up < n) return mix(sky[0], sky[1], d > 0.55 ? 0.7 : 0.2);
        if (up < a) {
          if (key === "peaks" && a - up < 0.045 + 0.02 * d && a > 0.16) return mix(sun, sky[4], 0.3);
          return key === "desert" ? (Math.floor(up * 46) % 3 ? sky[2] : sky[1]) : mix(sky[1], sky[2], d > 0.5 ? 1 : 0.35);
        }
      }
      const q = Math.hypot(x - sx, y - sy);
      if (key === "space") {                              // a planet with its ring
        const e = Math.hypot((x - sx) * 0.52 + (y - sy) * 0.2, (y - sy) * 1.7 - (x - sx) * 0.62);
        const front = (y - sy) * 1.7 - (x - sx) * 0.62 > 0;
        if (e > sr * 0.78 && e < sr * 0.98 && (front || q > sr)) return e < sr * 0.86 ? sun : parse(th.line);
        if (q < sr) return step(3.6 - 2.6 * Math.hypot(x - sx + sr * 0.35, y - sy + sr * 0.4) / sr + (Math.floor((y - sy + (x - sx) * 0.3) / (sr * 0.22)) % 2 ? 0.45 : 0));
      } else if (key === "circuit") {
        const gx = Math.floor(x / 11), gy = Math.floor(y / 11), a = star(gx, gy), fx = x - gx * 11, fy = y - gy * 11;
        if (a > 0.86 && Math.hypot(fx - 5, fy - 5) < 3.6) return Math.hypot(fx - 5, fy - 5) < 1.7 ? sky[0] : sun;
        if (a > 0.42 ? Math.abs(fx - 5) < 1.1 : a > 0.12 && Math.abs(fy - 5) < 1.1) return sky[3];
      } else if (q < sr && !(key === "city" && y > sy - sr * 0.1 && Math.floor((y - sy) / (sr * 0.13)) % 2)) return key === "city" ? mix(sun, parse(th.lamps[0]), Math.max(0, Math.min(1, (y - sy + sr) / (2 * sr) + (d - 0.5) * 0.3))) : sun;
      if (key !== "circuit" && star(px, py) > (key === "space" ? 0.985 : 0.994) && up > 0.25) return sky[4];
      return step(key === "space" ? 0.9 + 1.1 * Math.sin(x / w * 3 + y / h * 5) ** 2 : key === "circuit" ? 0.6 + 0.8 * (1 - up) : 3.3 * (1 - up / Math.max(0.2, horizon)) + 0.15);
    }
    const down = (y - hy) / Math.max(1, h - hy);
    if (key === "sea") {
      const wave = Math.sin(x / (5 + down * 22) + Math.sin(y * 0.55) * 2.2);
      if (Math.abs(x - sx) < sr * (0.35 + down * 0.8) && wave > 0.35 && Math.floor(y / 4) % 2) return mix(sun, sky[3], down);
      return step(2.3 - down * 1.9 + (wave > 0.72 ? 0.9 : 0));
    }
    if (key === "circuit" || key === "city" || key === "space") {   // a floor of lines running to the horizon
      const persp = 1 / (down + 0.07), row = persp * 2.4, across = (x - w / 2) * persp / (w * 0.075);
      const line = Math.abs(row - Math.round(row)) < 0.05 * persp * 0.55 || Math.abs(across - Math.round(across)) < 0.07 * persp * 0.34;
      return line ? mix(parse(th.line), sky[1], Math.min(0.78, down * 0.55 + 0.28)) : step(1.25 - down * 0.8);
    }
    return key === "desert" ? step(2.1 - down * 1.6 + 0.5 * Math.sin(y * 0.3 + Math.sin(x * 0.035) * 3)) : step(1.4 - down + (star(px, py) > 0.93 ? 1 : 0));
  };
}

export class Painter {
  constructor(canvas) { this.canvas = canvas; this.out = canvas.getContext("2d", { alpha: false }); this.glows = new Map(); this.trail = []; }

  size(w, h, dpr = 1) {
    this.asked = [w, h, dpr];
    const wide = this.fit = this.T ? this.T.W : W;         // a wide body takes more of the width
    const dw = Math.max(80, Math.round(w * dpr)), dh = Math.max(80, Math.round(h * dpr));
    if (this.canvas.width !== dw || this.canvas.height !== dh) { this.canvas.width = dw; this.canvas.height = dh; }
    const s = this.s = Math.max(1, Math.round(dh / 300));
    const sw = this.sw = Math.ceil(dw / s), sh = this.sh = Math.ceil(dh / s);
    let th = sh - 8, tw = Math.round(th * wide / H);
    this.side = Math.floor((sw - tw - 10) / 2);
    this.wide = this.side >= 122;                        // room for a display each side; else one goes above the table
    if (!this.wide) { th = Math.min(sh - 38, (sw - 14) * H / wide); tw = Math.round(th * wide / H); this.side = Math.floor((sw - tw - 10) / 2); }
    this.k = th / H; this.tw = Math.ceil(wide * this.k); this.th = Math.ceil(th);
    this.ox = Math.floor((sw - this.tw) / 2); this.oy = this.wide ? 4 : sh - this.th - 4;
    [this.scene, this.c] = canvasOf(sw, sh);
    [this.lit, this.lc] = canvasOf(sw, sh);
    [this.light, this.g] = canvasOf(sw / 2, sh / 2);
    this.panels = {}; this.cam = null;
    if (this.close) {
      this.z = Math.max(s + 1, Math.round(s * 1.6));
      this.p = Math.min(s, Math.floor(dw / 408)); this.three = this.p >= Math.max(1, s - 1);   // three displays, or only the middle one
      if (!this.three) this.p = Math.max(1, Math.min(s, Math.floor(dw / 148)));
      this.bar = 42 * this.p;
    }
    if (this.T) this.table(this.T);
  }
  // the loading screen: the camera close behind the ball, and the displays in a band over it. `words`: what they say
  boot(words, close) { this.words = words || { loading: "LOADING", ready: "READY", hint: ["ARROWS", "PLAY"], style: ["S KEY", "STYLE"], open: ["ENTER", "OPENS"] }; this.close = close; }
  panelY() { return Math.round(this.sh * 0.24); }

  // ---- making the art
  table(T) {
    this.T = T; this.trail = [];
    if (T.W !== this.fit) { this.size(...this.asked); return; }
    const { right: RIGHT, mid: MID, laneR: LANE_R, arch } = T, { sw, sh, k, ox, oy, tw, th } = this, theme = THEMES[T.theme];
    const img = new ImageData(sw, sh), buf = img.data;
    const set = (x, y, c) => { if (x < 0 || y < 0 || x >= sw || y >= sh) return; const i = (y * sw + x) * 4; buf[i] = c[0]; buf[i + 1] = c[1]; buf[i + 2] = c[2]; buf[i + 3] = 255; };
    // the room behind the table
    const room = landscape(T.theme, T.seed, 0.16, sw, sh, 0.62);
    for (let y = 0; y < sh; y++) for (let x = 0; x < sw; x++) if (x < ox - 5 || x > ox + tw + 4) set(x, y, mul(room(x, y, x, y), 0.75));
    // the cabinet's rails
    const metal = parse(theme.metal);
    for (let y = oy - 3; y < oy + th + 3; y++) for (let i = -5; i < 0; i++) {
      const c = i === -5 || i === -1 ? INK : mul(metal, i === -3 ? 1.1 : 0.62);
      set(ox + i, y, c); set(ox + tw - 1 - i, y, c);
    }
    // the playfield, inside the arch and the walls
    const view = landscape(T.theme, T.seed + 9, T.sunX / T.W, T.W, H, 0.6);
    const line = parse(theme.line), sky = theme.sky.map(parse), lamps = theme.lamps.map(parse);
    const inside = (u, v) => u > LEFT && u < LANE_R && (v > 130 || v > archY(u, arch));
    for (let y = 0; y < th; y++) for (let x = 0; x < tw; x++) {
      const u = (x + 0.5) / k, v = (y + 0.5) / k;
      let c = inside(u, v) ? view(u, v, x, y) : v < 134 ? mul(sky[1], (x + y) % 4 < 2 ? 0.8 : 0.55) : mul(metal, 0.3);
      if (inside(u, v)) {
        c = mul(c, 0.86);
        if (u > RIGHT && v > 152) c = mul(sky[1], (Math.floor(v / 9) + (u > RIGHT + 12 ? 1 : 0)) % 2 ? 1 : 0.75);
        // painted bands: round the bumpers, down the inlanes, over the flippers
        for (const b of T.bumpers) { const q = Math.hypot(u - b.x, v - b.y); if (q < 25) c = q < 21 ? mul(lamps[0], 0.32) : mul(line, 0.8); }
        const m = u < MID ? u : 2 * MID - u;
        if (v > 416 && m < MID - 54 && u < RIGHT) { const e = 35 + Math.max(0, v - 484) * (MID - 91) / 35; if (m > e && v < 520) c = mix(mul(sky[2], 0.7), c, 0.25); }
        const bow = Math.hypot(u - MID, (v - 540) * 1.15);
        if (Math.abs(bow - 150) < 2.2 || Math.abs(bow - 143) < 1) if (m > MID - 76 && v < 520 && v > 380) c = mul(line, 0.75);
      }
      set(ox + x, oy + y, c);
    }
    const shape = (x1, y1, x2, y2, col, on) => {         // every pixel of a box in table units
      const a = Math.floor(x1 * k), b = Math.ceil(x2 * k), d = Math.floor(y1 * k), e = Math.ceil(y2 * k);
      for (let y = d; y <= e; y++) for (let x = a; x <= b; x++) { const u = (x + 0.5) / k, v = (y + 0.5) / k; if (on(u, v)) set(ox + x, oy + y, typeof col === "function" ? col(u, v, x, y) : col); }
    };
    const px = 1 / k;                                    // one pixel, in table units
    const rod = (s, col, grow = 0) => { const q = s.r + grow; shape(Math.min(s.x1, s.x2) - q, Math.min(s.y1, s.y2) - q, Math.max(s.x1, s.x2) + q, Math.max(s.y1, s.y2) + q, col, (u, v) => { const [x, y] = segPoint(u, v, s); return Math.hypot(u - x, v - y) <= q; }); };
    const disc = (x, y, q, col) => shape(x - q, y - q, x + q, y + q, col, (u, v) => Math.hypot(u - x, v - y) <= q);
    const poly = (pts, col) => shape(Math.min(...pts.map((p) => p[0])), Math.min(...pts.map((p) => p[1])), Math.max(...pts.map((p) => p[0])), Math.max(...pts.map((p) => p[1])), col,
      (u, v) => { let odd = false; for (let i = 0, j = pts.length - 1; i < pts.length; j = i++) { const [xi, yi] = pts[i], [xj, yj] = pts[j]; if ((yi > v) !== (yj > v) && u < ((xj - xi) * (v - yi)) / (yj - yi) + xi) odd = !odd; } return odd; });

    // the inserts' windows, dark: what they look like unlit
    this.inserts = T.inserts.map((o) => {
      const c = parse(o.color), on = insertShape(o), body = [], core = [], R = 11;
      const run = (list, test) => {
        for (let y = Math.floor((o.y - R) * k); y <= Math.ceil((o.y + R) * k); y++) { let from = -1; for (let x = Math.floor((o.x - R) * k); x <= Math.ceil((o.x + R) * k) + 1; x++) { const inn = test((x + 0.5) / k - o.x, (y + 0.5) / k - o.y); if (inn && from < 0) from = x; if (!inn && from >= 0) { list.push([ox + from, oy + y, x - from]); from = -1; } } }
      };
      run(body, (a, b) => on(a, b) <= 0); run(core, (a, b) => on(a, b) <= -2.4);
      shape(o.x - R, o.y - R, o.x + R, o.y + R, (u, v) => (on(u - o.x, v - o.y) > 0 ? INK : mix([26, 30, 38], mul(c, 0.5), 0.55)), (u, v) => on(u - o.x, v - o.y) <= px * 1.05);
      return { o, body, core, x: ox + o.x * k, y: oy + o.y * k };
    });
    // solid things: a shadow, an outline, a lit edge
    const solids = [...T.walls.filter((s) => !s.edge || s.guide).filter((s) => !s.sling), ...T.rails.filter((s) => !s.back)];
    const shade = (s) => ({ ...s, x1: s.x1 + 2.5, x2: s.x2 + 2.5, y1: s.y1 + 4, y2: s.y2 + 4 });
    for (const s of T.rails) rod(shade(s), INK);
    for (const s of T.walls) if (s.edge && !s.guide) rod({ ...s, y2: H }, mul(metal, 0.75), 0.6);
    for (const s of solids) rod(s, INK, px);
    for (const s of solids) rod(s, s.guide || s.rail ? mix(metal, [255, 255, 255], 0.25) : metal);
    for (const b of [...(T.roofs || []), ...(T.ramp ? [T.ramp.roof] : []), ...(T.captive ? [T.captive.roof] : [])]) { poly(b, mul(lamps[1], 0.55)); for (let i = 0; i < 3; i++) rod({ x1: b[i][0], y1: b[i][1], x2: b[(i + 1) % 3][0], y2: b[(i + 1) % 3][1], r: 1.4 }, mix(lamps[1], [255, 255, 255], 0.2)); }
    for (const s of T.slings) {
      const m = (x) => (s.side < 0 ? x : 2 * MID - x), sl = MID - 78, tri = [[m(sl), 418], [m(sl), 465], [m(sl + 28), 484]];
      poly(tri.map(([x, y]) => [x + 2, y + 4]), INK); poly(tri, mul(lamps[4], 0.5));
      poly([[m(sl + 3), 431], [m(sl + 3), 462], [m(sl + 19), 473]], mul(lamps[4], 0.85));
      for (let i = 0; i < 3; i++) { const a = tri[i], b = tri[(i + 1) % 3]; rod({ x1: a[0], y1: a[1], x2: b[0], y2: b[1], r: 1.6 }, [236, 232, 222]); }
      for (const p of tri) disc(p[0], p[1], 3.2, metal);
    }
    for (const p of T.posts) { disc(p.x + 1.5, p.y + 3, p.r, INK); disc(p.x, p.y, p.r + 0.6, mul(line, 0.9)); disc(p.x, p.y, p.r * 0.45, [250, 250, 250]); }
    if (T.saucer) { const c = T.saucer; disc(c.x, c.y, c.r + 2.4, metal); disc(c.x, c.y, c.r + 0.2, INK); disc(c.x, c.y + 1.5, c.r - 3, [22, 24, 34]); }
    if (T.magnet) {                                        // a steel plate let into the wood, copper round its core
      const c = T.magnet;
      disc(c.x, c.y, c.r + 1.4, INK); disc(c.x, c.y, c.r, metal); disc(c.x, c.y, c.r - 2.4, mul(metal, 0.45)); disc(c.x, c.y, c.r - 4.6, [196, 116, 58]); disc(c.x, c.y, c.r - 7, mix(metal, [255, 255, 255], 0.5));
    }
    if (T.disc) { disc(T.disc.x, T.disc.y, T.disc.r + 2.6, INK); disc(T.disc.x, T.disc.y, T.disc.r + 1.4, metal); }
    for (const b of T.bumpers) disc(b.x + 3, b.y + 6, b.r + 1, INK);
    for (const s of T.spinners) { rod({ x1: s.x - 12, y1: s.y, x2: s.x - 12, y2: s.y, r: 2.2 }, metal); rod({ x1: s.x + 12, y1: s.y, x2: s.x + 12, y2: s.y, r: 2.2 }, metal); }

    [this.bright, this.bc] = canvasOf(sw, sh); this.bc.putImageData(img, 0, 0);
    const low = new ImageData(sw, sh);                   // the same with the lights out: darker and a little blue
    for (let i = 0; i < buf.length; i += 4) { low.data[i] = buf[i] * 0.3; low.data[i + 1] = buf[i + 1] * 0.31; low.data[i + 2] = buf[i + 2] * 0.4 + 3; low.data[i + 3] = 255; }
    [this.dim, this.dc] = canvasOf(sw, sh); this.dc.putImageData(low, 0, 0);

    // the pieces that move or light
    this.caps = T.bumpers.map((b, i) => [0, 1].map((on) => this.sprite(b.r + 3, (a, q, d) => {
      const c = lamps[i % lamps.length], R = b.r + (on ? 2 : 0);
      if (d > R) return null;
      if (d > R - px * 1.1) return on ? mix(c, [255, 255, 255], 0.55) : INK;
      if (d > R * 0.72) return on ? [255, 255, 255] : [214, 210, 204];
      const star = Math.cos(Math.atan2(q, a) * 5 + 1.57) * 0.2 + 0.42;
      const base = d < R * star ? [255, 255, 255] : c;
      return on ? mix(base, [255, 255, 255], 0.35) : mul(base, a + q < -R * 0.3 ? 0.95 : 0.66);
    })));
    // the turning disc, a turn's worth of pictures of it: three arms, so a third of a turn is all of it
    this.turns = T.disc ? Array.from({ length: 10 }, (_, i) => this.sprite(T.disc.r, (a, q, d) => {
      if (d > T.disc.r) return null;
      const arm = ((Math.atan2(q, a) / 6.2832 * 3 - i / 10 + d / T.disc.r * 0.9) % 1 + 2) % 1;
      return d < 3.4 ? metal : d > T.disc.r - 1.4 ? INK : mul(arm < 0.5 ? lamps[0] : lamps[2], arm < 0.08 || arm > 0.92 ? 0.95 : 0.66);
    })) : null;
    this.wire = T.ramp ? this.wires(T.ramp, metal, lamps[1]) : null;
    this.steel = this.sprite(BALL, (a, q, d) => {
      if (d > BALL) return null;
      const l = Math.hypot(a + 2.8, q + 3);
      return l < 2.4 ? [255, 255, 255] : l < 6 ? [214, 220, 230] : l < 9 ? [148, 156, 172] : d > BALL - px ? [52, 56, 70] : [92, 98, 116];
    });
    // the apron, over the ball: the bottom corners with a chevron
    [this.apron, this.ac] = canvasOf(tw, 66 * k);
    this.apronY = oy + Math.round(536 * k);
    for (let y = 0; y < this.apron.height; y++) for (let x = 0; x < tw; x++) {
      const u = (x + 0.5) / k, v = 536 + (y + 0.5) / k, m = u < MID ? u : 2 * MID - u;
      if (u < LEFT || u > RIGHT + 1.5 || m > 18 + (v - 536) * 1.35) continue;
      const e = 18 + (v - 536) * 1.35 - m;
      this.ac.fillStyle = css(e < 2.4 ? mul(metal, 0.9) : e < 4.6 ? INK : mul(sky[2], Math.floor((m + v * 0.74) / 8) % 2 ? 0.42 : 0.28));
      this.ac.fillRect(x, y, 1, 1);
    }
    this.panels = {};
  }
  // the ramp's slope and its wire lane, on a picture of their own: they stand over the balls below
  wires(q, metal, color) {
    const [cv, g] = canvasOf(this.sw, this.sh), keep = this.c;
    this.c = g;
    const side = (d, lift) => q.pts.map((p, i) => { const a = q.pts[Math.max(0, i - 1)], b = q.pts[Math.min(q.pts.length - 1, i + 1)], l = Math.hypot(b[0] - a[0], b[1] - a[1]) || 1; return [p[0] - (b[1] - a[1]) / l * d + lift * 0.5, p[1] + (b[0] - a[0]) / l * d + lift]; });
    const run = (pts, r, col, from = 1) => { for (let i = from; i < pts.length; i++) this.rod({ x1: pts[i - 1][0], y1: pts[i - 1][1], x2: pts[i][0], y2: pts[i][1], r }, col); };
    for (const d of [-6.5, 6.5]) run(side(d, 7), 1.2, "rgba(0,0,0,.4)", 2);
    const [a, b] = q.pts, px = 1 / this.k, light = css(mix(metal, [255, 255, 255], 0.5).map(Math.round)), dark = css(mul(metal, 0.55).map(Math.round));
    const n = Math.round(q.climb / 3);                     // see-through plastic, painted with chevrons
    for (let i = 0; i <= n; i++) {
      const f = i / n, x = a[0] + (b[0] - a[0]) * f, y = a[1] + (b[1] - a[1]) * f, w = 13 - 4.5 * f, c = Math.floor(i / 3) % 2 ? color : mul(color, 0.6);
      this.rod({ x1: x + q.uy * w, y1: y - q.ux * w, x2: x - q.uy * w, y2: y + q.ux * w, r: 1.6 }, `rgba(${c.map(Math.round).join()},.5)`);
    }
    for (const w of [-1, 1]) this.rod({ x1: a[0] + q.uy * 13 * w, y1: a[1] - q.ux * 13 * w, x2: b[0] + q.uy * 8 * w, y2: b[1] - q.ux * 8 * w, r: 1 }, light);
    const l = side(-6.5, 0), r = side(6.5, 0);
    for (let i = 3; i < l.length; i += 3) this.rod({ x1: l[i][0], y1: l[i][1], x2: r[i][0], y2: r[i][1], r: px * 0.6 }, dark);
    for (const e of [l, r]) { run(e, 1.5 + px, "#06060c", 2); run(e, 1.3, dark, 2); run(e.map(([x, y]) => [x - px * 0.5, y - px * 0.5]), px * 0.7, light, 2); }
    this.c = keep;
    return cv;
  }
  sprite(R, fn) {
    const q = Math.ceil(R * this.k) + 1, [c, g] = canvasOf(2 * q, 2 * q);
    for (let y = 0; y < 2 * q; y++) for (let x = 0; x < 2 * q; x++) {
      const a = (x + 0.5 - q) / this.k, b = (y + 0.5 - q) / this.k, col = fn(a, b, Math.hypot(a, b));
      if (col) { g.fillStyle = css(col.map((v) => Math.round(Math.max(0, Math.min(255, v))))); g.fillRect(x, y, 1, 1); }
    }
    return { c, q };
  }
  stamp(s, x, y) { this.c.drawImage(s.c, Math.round(this.ox + x * this.k) - s.q, Math.round(this.oy + y * this.k) - s.q); }

  // ---- light
  glow(color) {
    const key = color & 0xf0f0f0;
    let s = this.glows.get(key);
    if (s) return s;
    if (this.glows.size > 500) this.glows.clear();
    const [c, g] = canvasOf(48, 48), f = g.createRadialGradient(24, 24, 0, 24, 24, 24), n = `${(key >> 16) + 15},${((key >> 8) & 255) + 15},${(key & 255) + 15}`;
    f.addColorStop(0, `rgba(${n},1)`); f.addColorStop(0.25, `rgba(${n},.55)`); f.addColorStop(0.55, `rgba(${n},.17)`); f.addColorStop(1, `rgba(${n},0)`);
    g.fillStyle = f; g.fillRect(0, 0, 48, 48);
    this.glows.set(key, c);
    return c;
  }
  shine(x, y, radius, color, power) {                    // table units
    if (power <= 0.02 || !color) return;
    const R = radius * this.k / 2;
    this.g.globalAlpha = Math.min(1, power);
    this.g.drawImage(this.glow(color), (this.ox + x * this.k) / 2 - R, (this.oy + y * this.k) / 2 - R, 2 * R, 2 * R);
  }

  // ---- one picture of the game
  frame(G) {
    const { c, g, lc, k, ox, oy, sw, sh, s, T } = this, t = G.time, theme = THEMES[T.theme];
    const ago = (key) => t - (G.flash[key] === undefined ? -9 : G.flash[key]);
    const lampNum = theme.lamps.map((h) => parseInt(h.slice(1), 16));
    G.frame();
    const gi = G.gi();
    const colors = this.inserts.map((n, i) => G.lamp(n.o, i));

    g.globalCompositeOperation = "source-over"; g.globalAlpha = 1; g.fillStyle = "#000"; g.fillRect(0, 0, sw, sh);
    g.globalCompositeOperation = "lighter";
    for (const b of T.gi) this.shine(b.x, b.y, 74, 0xffd9a0, gi * 0.66);
    colors.forEach((col, i) => { const n = this.inserts[i].o, lum = Math.max(col >> 16, (col >> 8) & 255, col & 255) / 255; if (lum > 0.25) this.shine(n.x, n.y, n.shape === "big" ? 52 : 40, col, lum * 0.95); });
    T.bumpers.forEach((b, i) => {
      const hit = Math.max(0, 1 - ago("bumper" + i) / 0.22), show = G.now ? G.inShow(b.x, b.y, i) : lampNum[i % 5];
      this.shine(b.x, b.y, 58 + 60 * hit, hit ? lampNum[i % 5] : show, 0.42 + 0.58 * hit);
    });
    T.slings.forEach((q, i) => { const hit = Math.max(0, 1 - ago("sling" + i) / 0.2); if (hit) this.shine(q.x, q.y, 84, 0xffffff, hit); });
    T.targets.forEach((q, i) => { const hit = Math.max(0, 1 - ago("target" + i) / 0.3); if (hit) this.shine((q.x1 + q.x2) / 2, (q.y1 + q.y2) / 2, 60, lampNum[(1 + q.bank) % 5], hit); });
    if (T.saucer) { const hit = Math.max(0, 1 - ago("saucer") / 0.9); this.shine(T.saucer.x, T.saucer.y, 40 + 60 * hit, lampNum[3], Math.max(hit, G.jackpot ? 0.6 : 0.12)); }
    if (T.ramp) { const hit = Math.max(0, 1 - ago("ramp") / 0.6); this.shine(T.ramp.x + T.ramp.ux * 40, T.ramp.y + T.ramp.uy * 40, 46 + 50 * hit, lampNum[1], 0.35 + 0.65 * hit); }
    if (T.captive) { const hit = Math.max(0, 1 - ago("captive") / 0.4); if (hit) this.shine(T.captive.x + T.captive.ux * 44, T.captive.y + T.captive.uy * 44, 76, lampNum[2], hit); }
    if (T.magnet) { const on = ago("magnet") < 0.8 ? 0.7 + 0.3 * Math.sin(t * 40) : 0.14; this.shine(T.magnet.x, T.magnet.y, 34 + 46 * on, lampNum[1], on); }
    if (T.disc) this.shine(T.disc.x, T.disc.y, T.disc.r * 2.1, lampNum[0], Math.min(0.8, 0.2 + Math.abs(G.sim.disc.w) / 24));
    for (const q of G.sparks) this.shine(q.x, q.y, 14, parseInt(q.color.slice(1), 16), 0.5);

    // the lit art shows through where the light falls
    lc.globalCompositeOperation = "copy"; lc.drawImage(this.bright, 0, 0);
    lc.globalCompositeOperation = "multiply"; lc.imageSmoothingEnabled = true; lc.drawImage(this.light, 0, 0, this.light.width * 2, this.light.height * 2);
    c.globalAlpha = 1; c.globalCompositeOperation = "copy"; c.drawImage(this.dim, 0, 0);
    c.globalCompositeOperation = "lighter"; c.drawImage(this.lit, 0, 0);
    c.globalCompositeOperation = "source-over";

    const X = (u) => ox + u * k, Y = (v) => oy + v * k;
    for (const b of T.gi) { c.fillStyle = gi > 0.5 ? "#fff3d6" : "#5a5040"; c.fillRect(Math.round(X(b.x)), Math.round(Y(b.y)), 2, 2); }
    this.inserts.forEach((n, i) => {
      const col = colors[i], lum = Math.max(col >> 16, (col >> 8) & 255, col & 255);
      if (lum < 40) return;
      c.fillStyle = hexOf(col);
      for (const [x, y, w] of n.body) c.fillRect(x, y, w, 1);
      if (lum < 150) return;
      const m = mix([col >> 16, (col >> 8) & 255, col & 255], [255, 255, 255], 0.62).map(Math.round);
      c.fillStyle = css(m);
      for (const [x, y, w] of n.core) c.fillRect(x, y, w, 1);
    });
    // targets that stand, spinners, slings that kicked
    T.targets.forEach((q, i) => {
      if (G.sim.down[i]) return;
      this.rod({ ...q, r: q.r + 1.6 }, "#06060c"); this.rod(q, theme.lamps[(1 + q.bank) % 5]);
      this.rod({ ...q, x1: (q.x1 * 3 + q.x2) / 4, x2: (q.x1 + q.x2 * 3) / 4, y1: (q.y1 * 3 + q.y2) / 4, y2: (q.y1 + q.y2 * 3) / 4, r: 0.8 }, "#ffffff");
    });
    T.spinners.forEach((q, i) => { const e = Math.abs(Math.cos(G.sim.spin[i].a)) * 5 + 0.6; this.rod({ x1: q.x - 8, x2: q.x + 8, y1: q.y, y2: q.y, r: e }, "#06060c"); if (e > 1.4) this.rod({ x1: q.x - 7, x2: q.x + 7, y1: q.y, y2: q.y, r: e - 1.4 }, theme.lamps[4]); });
    T.slings.forEach((q, i) => {
      if (ago("sling" + i) > 0.09) return;
      const mx = (q.x1 + q.x2) / 2 + q.nx * 8, my = (q.y1 + q.y2) / 2 + q.ny * 8;
      this.rod({ x1: q.x1, y1: q.y1, x2: mx, y2: my, r: 1.6 }, "#ffffff"); this.rod({ x1: mx, y1: my, x2: q.x2, y2: q.y2, r: 1.6 }, "#ffffff");
    });
    if (T.disc) this.stamp(this.turns[Math.floor((((G.sim.disc.a / 6.2832 * 3) % 1) + 1) % 1 * 10)], T.disc.x, T.disc.y);
    if (T.magnet && ago("magnet") < 0.8 && !G.calm) {     // rings closing on the ball it holds
      for (let i = 0; i < 2; i++) { const r = 26 * (1 - (t * 3 + i / 2) % 1), n = 20; c.fillStyle = theme.lamps[1]; for (let a = 0; a < n; a++) c.fillRect(Math.round(X(T.magnet.x + Math.cos(a / n * 6.283) * r)), Math.round(Y(T.magnet.y + Math.sin(a / n * 6.283) * r)), 1, 1); }
    }
    if (T.captive) { const q = T.captive, p = G.sim.cap.p, hot = ago("captive") < 0.25; this.rod({ x1: q.x + q.ux * 42 - q.uy * 5, y1: q.y + q.uy * 42 + q.ux * 5, x2: q.x + q.ux * 42 + q.uy * 5, y2: q.y + q.uy * 42 - q.ux * 5, r: 2 }, hot ? "#ffffff" : theme.lamps[2]); this.stamp(this.steel, q.x + q.ux * p, q.y + q.uy * p); }
    // balls, then what stands higher than a ball: the ramp, with the balls that are on it, comes over the rest
    const under = G.sim.balls.filter((b) => !b.ride), over = G.sim.balls.filter((b) => b.ride);
    this.trail.push(...under.map((b) => [b.x, b.y, t]));
    while (this.trail.length && (this.trail[0][2] < t - 0.11 || this.trail.length > 40)) this.trail.shift();
    if (!G.calm) for (const [x, y, at] of this.trail) { const f = 1 - (t - at) / 0.11; if (f < 0.92 && f > 0) { c.globalAlpha = f * 0.3; this.rod({ x1: x, y1: y, x2: x, y2: y, r: BALL * (0.35 + 0.55 * f) }, "#cfe4ff"); } }
    c.globalAlpha = 1;
    for (const b of under) { this.rod({ x1: b.x + 2, y1: b.y + 3.5, x2: b.x + 2, y2: b.y + 3.5, r: BALL - 0.5 }, "rgba(0,0,0,.45)"); }
    for (const b of under) this.stamp(this.steel, b.x, b.y);
    T.bumpers.forEach((b, i) => this.stamp(this.caps[i][ago("bumper" + i) < 0.12 ? 1 : 0], b.x, b.y));
    for (const f of G.sim.flips) {
      const q = flipCap(f), fat = { ...q, r2: f.r - 1, r: f.r + 2.2 };
      this.rod({ ...fat, y1: q.y1 + 4, y2: q.y2 + 4, x1: q.x1 + 2, x2: q.x2 + 2 }, "rgba(0,0,0,.5)");
      this.rod({ ...fat, r: fat.r + 1 / k, r2: fat.r2 + 1 / k }, "#06060c"); this.rod(fat, theme.lamps[4]);
      this.rod({ ...fat, r: fat.r - 2.4, r2: Math.max(0.8, fat.r2 - 2.4) }, "#f6f2e8"); this.rod({ x1: f.x, y1: f.y, x2: f.x, y2: f.y, r: 2 }, theme.metal);
    }
    if (this.wire) c.drawImage(this.wire, 0, 0);
    for (const b of over) this.stamp(this.steel, b.x, b.y);
    c.drawImage(this.apron, ox, this.apronY);
    { const y = 578 + 12 * G.pull; c.fillStyle = "#06060c"; c.fillRect(X(T.right + 5), Y(y - 8), 15 * k, 40 * k); c.fillStyle = theme.metal; c.fillRect(X(T.right + 7), Y(y - 7), 11 * k, 5 * k); for (let v = y + 1; v < 604; v += 5 * (1 - G.pull * 0.4)) c.fillRect(X(T.right + 9), Y(v), 7 * k, 1); }
    for (const q of G.sparks) { c.fillStyle = q.end - t > 0.16 ? "#ffffff" : q.color; c.fillRect(Math.round(X(q.x)), Math.round(Y(q.y)), 1, 1); }
    if (this.close) { this.follow(G); return; }
    this.displays(G);

    const out = this.out;
    out.globalCompositeOperation = "source-over"; out.globalAlpha = 1; out.imageSmoothingEnabled = false;
    out.drawImage(this.scene, 0, 0, sw * s, sh * s);
    out.globalCompositeOperation = "lighter"; out.globalAlpha = 0.3; out.imageSmoothingEnabled = true;
    out.drawImage(this.light, 0, 0, this.light.width * 2 * s, this.light.height * 2 * s);
  }
  // the same picture blown up more, the camera easing after the ball, then the band with the displays
  follow(G) {
    const { out, z, k, ox, oy, sw, sh, bar } = this, dw = this.canvas.width, dh = this.canvas.height, vh = dh - bar, balls = G.sim.balls;
    const low = balls.reduce((a, b) => (a && a.y > b.y ? a : b), null), clamp = (v, a, b) => Math.max(a, Math.min(b, v));
    if (!balls.includes(this.eye) || low.y - this.eye.y > 60) this.eye = low;
    const e = this.eye, cam = this.cam, dt = cam ? clamp(G.time - cam.t, 0, 0.1) : 0;
    if (e) {
      const by = (oy + e.y * k) * z, bx = (ox + e.x * k) * z, mid = (ox + this.tw / 2) * z, fits = this.tw * z < dw;
      const top = (oy - 6) * z, end = Math.max(top, sh * z - vh);
      const ty = clamp(by + (clamp(e.vy * 0.12, -60, 60) + (G.played ? 45 : 0)) * k * z - vh / 2, top, end);
      const tx = clamp((fits ? mid + (bx - mid) * 0.3 : bx) - dw / 2, 0, Math.max(0, sw * z - dw));
      const f = cam ? 1 - Math.exp(-dt * 6) : 1, at = cam || { x: tx, y: ty };
      this.cam = { t: G.time, x: at.x + (tx - at.x) * f, y: clamp(clamp(at.y + (ty - at.y) * f, by - vh * 0.86, by - vh * 0.14), top, end) };
    }
    const cx = Math.round(this.cam ? this.cam.x : 0), cy = Math.round(this.cam ? this.cam.y : 0) - bar;
    out.globalCompositeOperation = "source-over"; out.globalAlpha = 1; out.imageSmoothingEnabled = false;
    out.fillStyle = "#06070c"; out.fillRect(0, 0, dw, dh);
    out.drawImage(this.scene, -cx, -cy, sw * z, sh * z);
    out.globalCompositeOperation = "lighter"; out.globalAlpha = 0.3; out.imageSmoothingEnabled = true;
    out.drawImage(this.light, -cx, -cy, this.light.width * 2 * z, this.light.height * 2 * z);
    this.band(G, dw);
  }
  band(G, dw) {
    const { out, p, bar, words } = this, t = G.time, ready = G.loaded, mid = Math.round((dw - 140 * p) / 2);
    if (this.t0 === undefined) this.t0 = t;
    out.globalCompositeOperation = "source-over"; out.globalAlpha = 1; out.imageSmoothingEnabled = false;
    out.fillStyle = "#101218"; out.fillRect(0, 0, dw, bar); out.fillStyle = DMD.rim; out.fillRect(0, bar - p, dw, p);
    const put = (cv, x) => out.drawImage(cv, x, 3 * p, cv.width * p, cv.height * p);
    const turn = (t - this.t0) % 8, tip = ready ? words.open : G.played ? null : turn < 2.5 ? words.hint : turn > 4 && turn < 6.5 ? words.style : null, word = ready ? words.ready : words.loading;
    if (this.three) {
      const [a, b] = tip || this.T.name, score = G.score.toLocaleString("en-US"), gap = Math.round((mid - 118 * p) / 2);
      put(this.art("name", 118, 34, a + b, [[a, 2], [b, 18]], -1), gap);
      put(this.art("score", 118, 34, score, [[score, 11]], -1), dw - gap - 118 * p);
    }
    put(this.art("load", 140, 34, word, [[word, 7]], -1), mid);
    // two rows of dots under the word: a comet running along them while the app loads, all of them blinking when it is in
    const cols = 67, head = (t * 46) % (cols + 14);
    for (let i = 0; i < cols; i++) {
      const back = head - i, on = ready ? Math.floor(t * 3) % 2 === 0 : back >= 0 && back < 14;
      if (!on) continue;
      out.fillStyle = ready || back < 6 ? DMD.on : DMD.mid;
      out.fillRect(mid + (3 + i * 2) * p, 28 * p, p, p); out.fillRect(mid + (3 + i * 2) * p, 30 * p, p, p);
    }
    out.globalCompositeOperation = "lighter"; out.globalAlpha = 0.16; out.imageSmoothingEnabled = true;
    out.drawImage(this.glow(0xffa030), mid - 20 * p, -12 * p, 180 * p, 64 * p);
  }
  // a capsule in whole pixels; r2 makes the far end thinner
  rod(q, color) {
    const { c, k, ox, oy } = this, r2 = q.r2 === undefined ? q.r : q.r2, R = Math.max(q.r, r2);
    c.fillStyle = color;
    const x0 = Math.floor((Math.min(q.x1, q.x2) - R) * k), x1 = Math.ceil((Math.max(q.x1, q.x2) + R) * k);
    for (let y = Math.floor((Math.min(q.y1, q.y2) - R) * k); y <= Math.ceil((Math.max(q.y1, q.y2) + R) * k); y++) {
      let a = null, b = 0;
      for (let x = x0; x <= x1; x++) { const u = (x + 0.5) / k, v = (y + 0.5) / k, [cx, cy, f] = segPoint(u, v, q); if (Math.hypot(u - cx, v - cy) <= q.r + (r2 - q.r) * f) { if (a === null) a = x; b = x; } }
      if (a !== null) c.fillRect(ox + a, oy + y, b - a + 1, 1);
    }
  }

  // ---- the dot-matrix displays: the table's name on the left, the score and the balls on the right
  displays(G) {
    const score = G.score.toLocaleString("en-US"), balls = G.mode === "game" ? BALLS - G.ball + (G.over ? 0 : 1) : -1;
    const load = this.words && this.words.loading;         // the loading screen standing still
    if (!this.wide) { const top = load || score; this.panel("top", Math.round((this.sw - 124) / 2), 3, 124, 24, top, [[top, 5]], -1); return; }
    const w = 118, h = balls >= 0 ? 34 : 28, y = this.panelY(), lx = Math.floor((this.ox - 5 - w) / 2), rx = this.sw - lx - w;
    const [a, b] = this.T.name;
    if (load) this.panel("load", Math.floor((this.ox - 129) / 2), y - 34, 124, 24, load, [[load, 5]], -1);
    this.panel("name", lx, y, w, 42, a + b, [[a, 5], [b, 23]], -1);
    this.panel("score", rx, y, w, h, score + "/" + balls, [[score, 7]], balls);
  }
  panel(id, x, y, w, h, key, lines, balls) { this.c.drawImage(this.art(id, w, h, key, lines, balls), x, y); }
  art(id, w, h, key, lines, balls) {
    let p = this.panels[id];
    if (!p) { const [cv, g] = canvasOf(w, h); p = this.panels[id] = { cv, g, key: null }; }
    if (p.key !== key) {
      p.key = key;
      const g = p.g;
      g.fillStyle = DMD.rim; g.fillRect(0, 0, w, h); g.fillStyle = DMD.rimLit; g.fillRect(0, 0, w, 1); g.fillStyle = DMD.glass; g.fillRect(2, 2, w - 4, h - 4);
      g.fillStyle = DMD.off;
      for (let v = 3; v < h - 3; v += 2) for (let u = 3; u < w - 3; u += 2) g.fillRect(u, v, 1, 1);
      g.fillStyle = DMD.on;
      for (const [text, top] of lines) { const l = layout(text), from = 3 + 2 * Math.floor(((w - 6) / 2 - l.cols) / 2); for (const [u, v] of l.dots) g.fillRect(from + u * 2, top + v * 2, 1, 1); g.fillStyle = "rgba(255,150,30,.42)"; for (const [u, v] of l.dots) { g.fillRect(from + u * 2 + 1, top + v * 2, 1, 1); g.fillRect(from + u * 2, top + v * 2 + 1, 1, 1); } g.fillStyle = DMD.on; }
      for (let i = 0; i < balls; i++) { g.fillStyle = i ? DMD.mid : DMD.on; g.fillRect(Math.round(w / 2) - 14 + i * 12, h - 9, 4, 4); }
    }
    return p.cv;
  }
}

// how far a point is outside an insert's window (table units, the insert at 0,0)
function insertShape(o) {
  const c = Math.cos(o.ang || 0), s = Math.sin(o.ang || 0);
  const turn = (x, y) => [x * c + y * s, y * c - x * s];
  if (o.shape === "arrow") return (x, y) => { const [a, b] = turn(x, y); return Math.max(-6.5 - a, a * 0.62 + Math.abs(b) * 0.85 - 4.4); };
  if (o.shape === "bar") return (x, y) => { const [a, b] = turn(x, y); return Math.max(Math.abs(a) - 4, Math.abs(b) - 5.6); };
  if (o.shape === "diamond") return (x, y) => (Math.abs(x) + Math.abs(y) - 7.6) * 0.75;
  return (x, y) => Math.hypot(x, y) - (o.shape === "big" ? 9 : 6);
}

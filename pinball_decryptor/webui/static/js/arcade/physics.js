// The ball on the made-up table (PAD-2541): a fixed step of 1/240 s, so a table number and the same key presses always
// play the same. Balls are circles; everything solid is a capsule (table.js). step() gives back what was hit.

import { H, BALL, segPoint, rng } from "./table.js";

export const STEP = 1 / 240;
const GRAVITY = 440, DRAG = 0.05, TOP = 1300, SPIN_UP = 19, SPIN_DOWN = 11;
const CLIMB = 540;                          // what a ramp's slope takes off a ball's speed
export const PLUNGER = 578 - 2 - BALL;      // how high the ball sits on it

// How hard a pull shoots the ball. A tap barely gets it out of its lane, a third to a half drops it into the lanes at the
// top, and more sends it round the arch. The curve is flat where the top lanes are, so that shot is easy to find.
export function plungeSpeed(power) {
  const x = Math.max(0, Math.min(1, power)) - 0.35;
  return 712 + (x < 0 ? 2600 : 1413) * x * x * x;
}
export const PULL = 1.4;                    // seconds to pull it all the way back

export class Sim {
  constructor(table) {
    this.table = table;
    this.t = 0;
    this.balls = [];
    this.rand = rng(table.seed ^ 0x5bd1e995);
    this.flips = table.flippers.map((f) => ({ ...f, a: f.rest, w: 0, on: false }));
    this.down = table.targets.map(() => false);          // a target that was hit stays down until its bank is reset
    this.quiet = {};                                     // when each part may answer again, so one touch counts once
    this.hold = 0;                                       // the saucer keeps its ball until this time
    this.spin = table.spinners.map(() => ({ a: 0, w: 0 }));
    this.cap = { p: 0, v: 0 };                           // the captive ball: how far up its lane, how fast
    this.disc = { a: 0, w: 0, goal: 3 };
    this.walls = [...table.walls, ...table.rails];
    // the walls by height, so a ball looks at the few beside it
    this.rows = Array.from({ length: Math.ceil((H + 60) / 30) }, () => []);
    for (const s of this.walls) {
      const lo = Math.max(0, Math.floor((Math.min(s.y1, s.y2) - s.r - BALL - 8) / 30));
      const hi = Math.min(this.rows.length - 1, Math.floor((Math.max(s.y1, s.y2) + s.r + BALL + 8) / 30));
      for (let i = lo; i <= hi; i++) this.rows[i].push(s);
    }
  }

  addBall(x, y, vx = 0, vy = 0) {
    const b = { x, y, vx, vy, still: 0, ax: x, ay: y, nudges: 0, held: false };
    this.balls.push(b);
    return b;
  }
  toPlunger() { return this.addBall((this.table.right + this.table.laneR) / 2, PLUNGER); }
  waiting() { return this.balls.find((b) => b.x > this.table.right && b.y > 500 && Math.abs(b.vy) < 40) || null; }
  plunge(power) {
    const b = this.waiting();
    if (!b) return false;
    b.vy = -plungeSpeed(power) * (this.table.wide ? 1.018 : 1);    // a wide table's lanes are further on
    return true;
  }
  flip(side, on) { for (const f of this.flips) if (f.side === side) f.on = !!on; }

  // the ball off a surface: n points at the ball, (sx, sy) is how fast the surface itself moves
  bounce(b, nx, ny, e, sx = 0, sy = 0) {
    const v = (b.vx - sx) * nx + (b.vy - sy) * ny;
    if (v >= 0) return 0;
    b.vx -= (1 + e) * v * nx;
    b.vy -= (1 + e) * v * ny;
    return -v;
  }
  touch(b, s, pad = 0) {                                 // [normal x, y] when the ball is on the capsule, moved clear of it
    const [cx, cy, u] = segPoint(b.x, b.y, s);
    let nx = b.x - cx, ny = b.y - cy;
    const d = Math.hypot(nx, ny), min = BALL + s.r + pad;
    if (d >= min) return null;
    if (d < 1e-6) { nx = 0; ny = -1; } else { nx /= d; ny /= d; }
    b.x = cx + nx * min; b.y = cy + ny * min;
    return [nx, ny, u, cx, cy];
  }
  once(key, wait) {
    if ((this.quiet[key] || 0) > this.t) return false;
    this.quiet[key] = this.t + wait;
    return true;
  }

  step() {
    const T = this.table, out = [];
    this.t += STEP;
    for (const f of this.flips) {
      const goal = f.on ? f.up : f.rest, was = f.a;
      const by = (f.on ? SPIN_UP : SPIN_DOWN) * STEP;
      f.a = f.a < goal ? Math.min(goal, f.a + by) : Math.max(goal, f.a - by);
      f.w = (f.a - was) / STEP;
    }
    this.spin.forEach((s) => { s.a += s.w * STEP; s.w *= 1 - 1.4 * STEP; if (Math.abs(s.w) < 0.6) s.w = 0; });

    if (T.captive) this.captive(out);
    if (T.disc) { this.disc.w += (this.disc.goal * T.disc.dir - this.disc.w) * 2 * STEP; this.disc.a += this.disc.w * STEP; }

    for (const b of this.balls) {
      if (b.held) { this.saucer(b, out); continue; }
      if (b.ride) { this.rides(b, out); continue; }
      if (b.grab) { this.magnet(b, out); continue; }
      b.vy += GRAVITY * STEP;
      b.vx *= 1 - DRAG * STEP; b.vy *= 1 - DRAG * STEP;
      const v = Math.hypot(b.vx, b.vy);
      if (v > TOP) { b.vx *= TOP / v; b.vy *= TOP / v; }
      b.x += b.vx * STEP; b.y += b.vy * STEP;

      for (const s of this.rows[Math.max(0, Math.min(this.rows.length - 1, Math.floor(b.y / 30)))]) {
        const n = this.touch(b, s);
        if (n) this.bounce(b, n[0], n[1], s.arch ? 0.12 : s.roll ? 0.04 : s.floor ? 0.18 : 0.38);
      }
      const g = T.gate;
      if ((b.x - g.x1) * g.nx + (b.y - g.y1) * g.ny > 0 && b.vx * g.nx + b.vy * g.ny < 0) {
        const n = this.touch(b, g);
        if (n) this.bounce(b, n[0], n[1], 0.3);
      }
      T.posts.forEach((p, i) => {
        const n = this.touch(b, { x1: p.x, y1: p.y, x2: p.x, y2: p.y, r: p.r });
        if (n && this.bounce(b, n[0], n[1], 0.72) > 60 && this.once("post" + i, 0.1)) out.push({ t: "post", i, x: b.x, y: b.y });
      });
      T.bumpers.forEach((p, i) => {
        const n = this.touch(b, { x1: p.x, y1: p.y, x2: p.x, y2: p.y, r: p.r });
        if (!n) return;
        this.bounce(b, n[0], n[1], 0.2);
        const push = 360 + 130 * this.rand() - (b.vx * n[0] + b.vy * n[1]);
        b.vx += n[0] * push; b.vy += n[1] * push;
        if (this.once("bumper" + i, 0.05)) out.push({ t: "bumper", i, x: p.x, y: p.y });
      });
      T.slings.forEach((s, i) => {
        const n = this.touch(b, s);
        if (!n) return;
        const hard = this.bounce(b, n[0], n[1], 0.35);
        if (hard > 70 && n[2] > 0.06 && n[2] < 0.94 && n[0] * s.nx + n[1] * s.ny > 0.8 && this.once("sling" + i, 0.12)) {
          const push = 250 + 90 * this.rand();
          b.vx += s.nx * push; b.vy += s.ny * push * 0.8;
          out.push({ t: "sling", i, x: s.x, y: s.y });
        }
      });
      T.targets.forEach((s, i) => {
        if (this.down[i]) return;
        const n = this.touch(b, s);
        if (!n) return;
        this.bounce(b, n[0], n[1], 0.42);
        if (n[0] * s.nx + n[1] * s.ny > 0.35) { this.down[i] = true; out.push({ t: "target", i, bank: s.bank, x: b.x, y: b.y }); }
      });
      for (const f of this.flips) {
        const s = flipCap(f), n = this.touch(b, s);
        if (!n) continue;
        const rx = n[3] - f.x, ry = n[4] - f.y, w = f.w * (f.side < 0 ? 1 : -1);
        // a ball that rolls onto a resting flipper stays on it; one that drops on it still bounces
        const drop = -(b.vx * n[0] + b.vy * n[1]);
        this.bounce(b, n[0], n[1], f.w ? 0.32 : f.on ? 0.12 : 0.26 * Math.max(0, Math.min(1, (drop - 60) / 90)), -w * ry, w * rx);
      }
      T.lanes.forEach((l, i) => {
        if (Math.abs(b.x - l.x) < l.w / 2 && Math.abs(b.y - l.y) < 6 && this.once("lane" + i, 0.6)) out.push({ t: "lane", i, x: l.x, y: l.y });
      });
      T.spinners.forEach((s, i) => {
        if (Math.abs(b.x - s.x) < s.w / 2 + 2 && Math.abs(b.y - s.y) < 5 && this.once("spin" + i, 0.35)) {
          this.spin[i].w = Math.max(-46, Math.min(46, -b.vy / 12));
          out.push({ t: "spinner", i, x: s.x, y: s.y, v: Math.abs(b.vy) });
        }
      });
      if (Math.abs(b.y - 452) < 6) {
        T.outs.forEach((x, i) => { if (Math.abs(b.x - x) < 11.5 && this.once("out" + i, 1)) out.push({ t: "out", i, x: b.x, y: b.y }); });
        T.ins.forEach((l, i) => { if (Math.abs(b.x - l.x) < l.w / 2 && this.once("in" + i, 1)) out.push({ t: "in", i, x: b.x, y: b.y }); });
      }
      if (T.captive) this.knock(b);
      const g2 = T.magnet, d = T.disc, q = T.ramp;
      if (g2 && Math.hypot(b.x - g2.x, b.y - g2.y) < 15 && v < 760 && this.once("magnet", 6)) {
        b.grab = this.t + 0.8; b.vx = b.vy = 0;
        out.push({ t: "magnet", x: g2.x, y: g2.y });
        continue;
      }
      if (d) {                                             // the turning disc drags the ball round with it
        const x = b.x - d.x, y = b.y - d.y;
        if (Math.hypot(x, y) < d.r) {
          b.vx += (-y * this.disc.w - b.vx) * 3 * STEP; b.vy += (x * this.disc.w - b.vy) * 3 * STEP;
          if (this.once("disc", 1.5)) out.push({ t: "disc", x: d.x, y: d.y });
        }
      }
      if (q) {                                             // into the ramp's mouth, going up it
        const x = b.x - q.x, y = b.y - q.y, up = b.vx * q.ux + b.vy * q.uy, deep = x * q.ux + y * q.uy;
        if (up > 90 && deep > 5 && deep < 16 && Math.abs(x * -q.uy + y * q.ux) < q.w) b.ride = { s: 0, v: up, made: false };
      }
      const c = T.saucer;
      if (c && this.hold <= this.t && Math.hypot(b.x - c.x, b.y - c.y) < 8 && Math.hypot(b.vx, b.vy) < 620 && this.once("saucer", 1.4)) {
        b.held = true; b.x = c.x; b.y = c.y; b.vx = b.vy = 0;
        this.hold = this.t + 0.9;
        out.push({ t: "saucer", x: c.x, y: c.y });
      }
      this.wake(b, out);
    }
    for (let i = this.balls.length; i-- > 0;) {
      const b = this.balls[i];
      if (b.y > H + BALL + 4) { this.balls.splice(i, 1); out.push({ t: "drain", x: b.x, y: H, left: this.balls.length }); }
      else if (!(b.x > -20 && b.x < T.W + 20 && b.y > -20)) { this.balls.splice(i, 1); out.push({ t: "lost", x: b.x, y: b.y, left: this.balls.length }); }
    }
    return out;
  }

  saucer(b, out) {
    if (this.hold > this.t) return;
    const c = this.table.saucer;
    b.held = false;
    b.vx = c.dir * (150 + 130 * this.rand()); b.vy = 120 + 120 * this.rand();
    this.quiet.saucer = this.t + 1.4;
    out.push({ t: "eject", x: c.x, y: c.y });
  }
  // up the ramp's slope, or back out of it when the shot was too soft; then along the wire to the inlane
  rides(b, out) {
    const q = this.table.ramp, m = b.ride;
    m.v += (m.made ? (270 - m.v) * 1.6 : -CLIMB) * STEP;
    m.s += m.v * STEP;
    if (!m.made && m.s >= q.climb) { m.made = true; out.push({ t: "ramp", x: q.pts[1][0], y: q.pts[1][1] }); }
    const done = m.s >= q.len, back = m.s <= 0;
    let i = 1;
    while (i < q.sum.length - 1 && q.sum[i] < m.s) i++;
    const f = Math.max(0, Math.min(1, (m.s - q.sum[i - 1]) / (q.sum[i] - q.sum[i - 1]))), [a, c] = [q.pts[i - 1], q.pts[i]];
    b.x = a[0] + (c[0] - a[0]) * f; b.y = a[1] + (c[1] - a[1]) * f;
    b.ax = b.x; b.ay = b.y; b.still = 0;
    const l = Math.hypot(c[0] - a[0], c[1] - a[1]);
    b.vx = (c[0] - a[0]) / l * m.v; b.vy = (c[1] - a[1]) / l * m.v;
    if (!done && !back) return;
    b.ride = null;
    if (done) { b.vx = 0; b.vy = 150; }
  }
  magnet(b, out) {                                         // held shaking over the magnet, then thrown up the table
    const c = this.table.magnet, f = 14 * STEP;
    b.x += (c.x - b.x) * f + (this.rand() - 0.5) * 0.5; b.y += (c.y - b.y) * f + (this.rand() - 0.5) * 0.5;
    if (this.t < b.grab) return;
    const a = (this.rand() - 0.5) * 2, v = 430 + 160 * this.rand();
    b.grab = 0; b.ax = b.x; b.ay = b.y; b.still = 0;
    b.vx = Math.sin(a) * v; b.vy = -Math.cos(a) * v;
    out.push({ t: "fling", x: c.x, y: c.y });
  }
  captive(out) {
    const c = this.table.captive, s = this.cap;
    if (!s.p && !s.v) return;
    s.v -= GRAVITY * 0.9 * STEP; s.p += s.v * STEP;
    if (s.p >= c.len) {
      if (s.v > 70 && this.once("captive", 0.3)) out.push({ t: "captive", x: c.x + c.ux * (c.len + 8), y: c.y + c.uy * (c.len + 8), v: s.v });
      s.p = c.len; s.v = -0.35 * Math.abs(s.v);
    } else if (s.p <= 0) { s.p = 0; s.v = s.v < -60 ? -0.25 * s.v : 0; }
  }
  knock(b) {                                               // a ball against the captive one
    const c = this.table.captive, s = this.cap, x = c.x + c.ux * s.p, y = c.y + c.uy * s.p;
    const n = this.touch(b, { x1: x, y1: y, x2: x, y2: y, r: BALL });
    if (!n) return;
    const hard = this.bounce(b, n[0], n[1], 0.1, c.ux * s.v, c.uy * s.v), along = -(n[0] * c.ux + n[1] * c.uy);
    if (hard && along > 0) s.v += hard * 0.95 * along;
  }
  // a ball that has not got anywhere for a while is given a push, harder each time; one resting on a raised flipper or
  // waiting at the plunger is where it should be
  wake(b, out) {
    if (Math.hypot(b.x - b.ax, b.y - b.ay) > 14) { b.ax = b.x; b.ay = b.y; b.still = 0; b.nudges = 0; return; }
    const cradled = b.x < this.table.right && this.flips.some((f) => f.on && (f.upper ? Math.hypot(b.x - f.x, b.y - f.y) < f.len + 16 : b.y > 470));
    if (cradled || (b.x > this.table.right && b.y > 500)) { b.still = 0; return; }
    b.still += STEP;
    if (b.still < 1.6) return;
    b.still = 0; b.nudges += 1;
    b.vx += (this.rand() - 0.5) * 260 * b.nudges; b.vy -= 120 * b.nudges;
    out.push({ t: "nudge", x: b.x, y: b.y });
  }
}

export function flipCap(f) {                             // where a flipper is, as a capsule
  const c = Math.cos(f.a) * f.len, s = Math.sin(f.a) * f.len;
  return { x1: f.x, y1: f.y, x2: f.x - f.side * c, y2: f.y + s, r: f.r };
}

// Plays by itself: flips when a ball comes down onto a flipper, a little early or late each time so the shots go all
// over the table, and lets go again
export class Player {
  constructor(sim, seed = 1) { this.sim = sim; this.r = rng(seed * 31 + 7); this.aim = sim.flips.map(() => 0.6); this.off = [0, 0]; this.wait = 0; }
  step() {
    const S = this.sim;
    S.flips.forEach((f, i) => {
      const k = f.side < 0 ? 0 : 1;                                       // one button for all the flippers of a side
      if (f.on) { if (S.t > this.off[k]) S.flip(f.side, false); return; }
      if (S.t < this.off[k] + 0.12) return;
      for (const b of S.balls) {
        if (b.ride) continue;
        const u = (b.x - f.x) * -f.side / (f.len * Math.cos(f.rest));    // 0 at the pivot, 1 at the tip
        if (u < 0.05 || u > 1.25 || b.vy < -60) continue;
        const top = f.y + Math.sin(f.rest) * f.len * u - f.r - BALL - 1;  // the ball's height when it lies on the flipper
        if (b.y < top - Math.max(7, b.vy * 0.022) || b.y > top + 12) continue;
        if (u < this.aim[i] && b.vy < 260) continue;                       // rolling down it: not far enough yet
        S.flip(f.side, true);
        this.off[k] = S.t + 0.13 + 0.1 * this.r();
        this.aim[i] = 0.35 + 0.6 * this.r();
        break;
      }
    });
    if (S.waiting()) { this.wait += STEP; if (this.wait > 0.5) { S.plunge(this.r()); this.wait = 0; } } else this.wait = 0;
  }
}

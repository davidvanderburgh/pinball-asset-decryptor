// What a hit is worth and what it lights on the made-up table (PAD-2541). The inserts are lit by the app's own light
// shows (core/lightfx.js, the arithmetic a custom mode's shows run on a machine), so a jackpot here looks like one there.

import { compileStep, fxBlend, showAt, fxMix } from "../core/lightfx.js?arcade";
import { THEMES, rng } from "./table.js";
import { Sim, Player, STEP, PULL } from "./physics.js";

const num = (hex) => parseInt(hex.slice(1), 16);
export const BALLS = 3;
const HANDS = 4;                            // seconds after the last key that the loading table plays itself again
const SAVE = 9;                             // seconds a ball that goes straight down is given back

export class Game {
  // mode: "loading" and "saver" play themselves without end, "game" is the user's. The loading table is anybody's: it
  // lets go of the flippers for as long as somebody plays
  constructor(table, mode, calm = false) {
    this.table = table; this.mode = mode; this.calm = calm;
    this.sim = new Sim(table);
    this.auto = mode === "game" ? null : new Player(this.sim, table.seed);
    this.rand = rng(table.seed ^ 0x2f6e2b1);
    this.score = 0; this.ball = 1; this.mult = 1; this.over = false; this.pull = 0; this.pulling = false;
    this.hands = 0; this.held = [false, false]; this.loaded = false;
    this.lanes = table.lanes.map(() => false);
    this.bonus = 0; this.pops = 0; this.banksDone = 0; this.jackpot = false; this.multi = false; this.lit = {};
    this.ramps = 0; this.discTo = 0;
    this.cues = [];                         // what there is to hear since the last picture, for sound.js
    this.flash = {};                        // when each part was last hit, for draw.js
    this.sparks = [];
    this.show = null; this.queue = []; this.launch = 0; this.saveTo = 0; this.lampSeed = 1;
    const MID = table.mid;
    this.at = { center: [MID, 330], bumpers: this.middle(table.bumpers), saucer: table.saucer ? [table.saucer.x, table.saucer.y] : [MID, 200], flippers: [MID, 500] };
    this.dress();
    if (mode === "game") this.serve();
    else this.opening();
  }
  // the light shows in the look's colors
  dress() {
    const L = THEMES[this.table.theme].lamps;
    const S = (fx, ms, a, b, more) => ({ fx, ms, a, b, at: "center", gi: "keep", ...more });
    this.shows = {
      hello: [S("spiral_out", 900, L[0], L[1], { gi: "dark" }), S("rainbow", 1100, L[2], L[3], { blend: 250 })],
      pops: [S("ripple", 900, L[0], "#000000", { at: "bumpers", rate: 260 })],
      bank: [S("chase", 700, L[1], "#101018", { rate: 60 }), S("sweep_up", 500, L[3], L[1], { blend: 80 })],
      lanes: [S("sweep_down", 700, L[2], L[0]), S("sparkle", 600, L[2], "#000000", { rate: 60 })],
      ramp: [S("sweep_up", 650, L[1], L[2]), S("sparkle", 400, L[1], "#000000", { rate: 60 })],
      jackpot: [S("strobe", 420, "#ffffff", L[2], { rate: 70, gi: "dark" }), S("burst", 750, "#ffffff", L[4], { at: "saucer", gi: "dark" }), S("fire", 900, L[4], L[2], { blend: 200 })],
      multi: [S("bolts", 600, L[1], "#000010", { gi: "dark" }), S("spin", 1100, L[0], L[1], { rate: 90 }), S("rainbow", 900, L[0], L[2], { blend: 200 })],
      drain: [S("implode", 800, L[4], "#000000", { at: "flippers", gi: "dark" }), S("fade", 500, L[4], "#000000", { gi: "dark" })],
      idle: [S("bounce", 1400, L[1], L[3]), S("spiral_in", 1200, L[0], L[2], { blend: 300 }), S("sweep_lr", 700, L[3], L[4])],
      over: [S("spiral_in", 1000, L[3], L[0], { gi: "dark" }), S("pulse", 1600, L[0], "#000000", { rate: 400 })],
    };
    for (const k of Object.keys(this.shows)) this.shows[k] = this.shows[k].map((s) => compileStep(s, this.at));
    if (this.show) this.show.steps = this.shows[this.show.name];
  }
  middle(list) {
    const n = Math.max(1, list.length);
    return [Math.round(list.reduce((s, b) => s + b.x, 0) / n), Math.round(list.reduce((s, b) => s + b.y, 0) / n)];
  }
  // the ones that play themselves are already under way in their first frame: balls among the bumpers, lamps on
  opening() {
    const b = this.table.bumpers[0];
    this.sim.addBall(b.x + 4, Math.max(48, b.y - 34), 60, 40);
    if (this.mode === "saver") this.sim.addBall(this.table.saucer.x, Math.max(60, this.table.saucer.y - 40), -40, 0);
    this.play("hello");
    this.table.targets.forEach((t, i) => { if (this.rand() < 0.3 && t.i) { this.sim.down[i] = true; } });
    for (let i = 0; i < 150; i++) this.tick();
  }
  serve() { this.sim.toPlunger(); this.saveTo = Infinity; this.saved = false; }
  get time() { return this.sim.t; }

  cue(name, v = 1) { if (this.mode === "game" && this.cues.length < 24) this.cues.push([name, v]); }
  play(name) {
    if (name !== "ramp" && name !== "idle") this.cue("show_" + name);
    if (this.calm) return;                               // reduced motion: no strobes, no sweeps
    this.show = { name, steps: this.shows[name], from: this.time, S: { seed: 1 + Math.floor(this.rand() * 1e9) } };
  }
  add(points) { if (!this.over) this.score = Math.min(9999999, this.score + points * this.mult); }
  spark(x, y, color, n) {
    if (this.calm) return;
    for (let i = 0; i < n && this.sparks.length < 90; i++) {
      const a = this.rand() * 6.283, v = 40 + 130 * this.rand();
      this.sparks.push({ x, y, vx: Math.cos(a) * v, vy: Math.sin(a) * v - 30, end: this.time + 0.18 + 0.3 * this.rand(), color });
    }
  }

  // whether the user has the table. On the loading screen the first key takes it
  mine() {
    if (!this.auto) return true;
    if (this.mode !== "loading" || this.calm) return false;
    this.hands = this.time + HANDS;
    return true;
  }
  get played() { return !this.auto || this.time < this.hands; }
  flip(side, on) {
    if (this.over || !this.mine()) return;
    this.held[side < 0 ? 0 : 1] = !!on;
    if (on) this.cue("flip", side);
    this.sim.flip(side, on);
    if (on && this.lanes.some(Boolean)) {                // the lit lanes move along with the flippers
      const l = this.lanes;
      if (side < 0) l.push(l.shift()); else l.unshift(l.pop());
    }
  }
  plunger(on) {
    if (this.over || !this.mine()) return;
    if (on) { if (!this.pulling) { this.pulling = true; this.pull = 0; } return; }
    if (this.pulling && this.sim.plunge(this.pull)) {
      this.cue("launch", this.pull);
      if (!this.saved) this.saveTo = this.time + SAVE;     // a ball is saved once
    }
    this.pulling = false; this.pull = 0;
  }

  tick() {
    if (this.over) { this.sim.t += STEP; this.sweepSparks(); return; }
    if (this.auto) {
      if (this.played && (this.pulling || this.held[0] || this.held[1])) this.hands = this.time + HANDS;
      if (!this.played) this.auto.step();
    }
    if (this.pulling) this.pull = Math.min(1, this.pull + STEP / PULL);
    for (const e of this.sim.step()) this.hit(e);
    if (this.table.disc) this.sim.disc.goal = this.time < this.discTo ? 15 : 3;
    if (this.launch && this.time > this.launch && this.sim.waiting()) {
      this.launch = 0;
      this.sim.plunge(this.rand());
      this.cue("launch", 0.7);
      if (this.saveTo === Infinity) this.saveTo = this.time + SAVE;
    }
    while (this.queue.length && this.queue[0].at <= this.time) this.queue.shift().fn();
    if (this.auto && !this.show && this.time > (this.nextIdle || 0)) { this.play("idle"); this.nextIdle = this.time + 7 + 5 * this.rand(); }
    this.sweepSparks();
  }
  sweepSparks() {
    if (!this.sparks.length) return;
    for (const s of this.sparks) { s.x += s.vx * STEP; s.y += s.vy * STEP; s.vy += 240 * STEP; }
    this.sparks = this.sparks.filter((s) => s.end > this.time);
  }
  later(s, fn) { this.queue.push({ at: this.time + s, fn }); this.queue.sort((a, b) => a.at - b.at); }

  hit(e) {
    const L = THEMES[this.table.theme].lamps, T = this.table;
    this.cue(e.t, e.t === "spinner" ? e.v / 90 : e.i);
    if (e.i !== undefined) this.flash[e.t + e.i] = this.time; else this.flash[e.t] = this.time;
    if (e.t === "bumper") {
      this.add(100); this.pops += 1; this.bonus += 1;
      this.spark(e.x, e.y, L[e.i % L.length], 7);
      if (this.pops % 5 === 0) this.discTo = this.time + 6;  // the bumpers wind the disc up
      if (this.pops % 10 === 0 && !this.busy()) this.play("pops");
    } else if (e.t === "sling") { this.add(10); this.spark(e.x, e.y, "#ffffff", 4); }
    else if (e.t === "spinner") this.add(50 * Math.max(1, Math.round(e.v / 90)));
    else if (e.t === "post") this.add(10);
    else if (e.t === "in") this.add(100);
    else if (e.t === "out") this.add(500);
    else if (e.t === "magnet") { this.add(1000); this.spark(e.x, e.y, L[1], 8); }
    else if (e.t === "fling") this.spark(e.x, e.y, "#ffffff", 10);
    else if (e.t === "disc") this.add(200);
    else if (e.t === "captive") {
      this.add(1500); this.bonus += 2;
      this.spark(e.x, e.y, L[2], 9);
    } else if (e.t === "ramp") {                           // every third one lights the saucer, like a bank does
      this.ramps += 1; this.bonus += 3;
      this.add(2000 * Math.min(3, this.ramps));
      this.spark(e.x, e.y, L[1], 9);
      if (this.ramps >= 3) { this.ramps = 0; this.jackpot = true; }
      if (!this.busy()) this.play("ramp");
    } else if (e.t === "target") {
      this.add(500); this.bonus += 2;
      this.spark(e.x, e.y, L[(1 + e.bank) % L.length], 6);
      if (T.targets.every((t, i) => t.bank !== e.bank || this.sim.down[i])) {
        this.add(5000); this.banksDone += 1; this.jackpot = true;
        this.play("bank");
        this.later(1.1, () => T.targets.forEach((t, i) => { if (t.bank === e.bank) this.sim.down[i] = false; }));
      }
    } else if (e.t === "lane") {
      this.add(250); this.lanes[e.i] = true;
      if (this.lanes.every(Boolean)) {
        this.add(2500); this.mult = Math.min(5, this.mult + 1);
        this.play("lanes");
        this.later(0.8, () => { this.lanes = this.lanes.map(() => false); });
      }
    } else if (e.t === "saucer") {
      this.spark(e.x, e.y, L[3], 14);
      if (!this.jackpot) { this.add(1000); return; }
      this.jackpot = false;
      if (this.banksDone >= 2 && this.sim.balls.length < 2) {      // every second bank: two balls at once
        this.banksDone = 0; this.multi = true;
        this.add(10000); this.play("multi");
        this.later(1.2, () => { if (!this.over) { this.sim.toPlunger(); this.launch = this.time + 0.4; this.saveTo = Math.max(this.saveTo, this.time + SAVE); } });
      } else { this.add(this.multi ? 50000 : 20000); this.play("jackpot"); }
    } else if (e.t === "drain" || e.t === "lost") this.gone(e);
  }
  busy() { return !!(this.show && /jackpot|multi|bank|lanes/.test(this.show.name)); }

  gone(e) {
    if (e.left > 0 && this.mode === "game") { if (e.left === 1) this.multi = false; return; }
    if (this.auto) {                                       // plays on for ever, with two balls going
      if (e.left && this.mode === "loading") return;       // one ball there, for the camera to follow
      this.sim.toPlunger(); this.launch = this.played ? 0 : this.time + 0.25;
      if (!e.left) this.play("drain");
      return;
    }
    if (e.t === "lost" || (this.time < this.saveTo && this.saveTo !== Infinity)) {
      this.sim.toPlunger(); this.launch = this.time + 0.5; this.saveTo = 0; this.saved = true;
      this.cue("saved");
      return;
    }
    this.add(this.bonus * 100);
    this.bonus = 0; this.multi = false; this.mult = 1; this.banksDone = 0; this.ramps = 0;
    this.lanes = this.lanes.map(() => false);
    if (this.ball >= BALLS) { this.over = true; this.play("over"); this.sim.flips.forEach((f) => { f.on = false; }); return; }
    this.play("drain");
    this.ball += 1;
    this.serve();
  }

  // ---- the lamps. Every color is a number, 0 is out
  frame() {                                                // once a picture: where the running show is
    this.now = null;
    const s = this.show;
    if (!s) return;
    const at = showAt(s.steps, 1, Math.floor((this.time - s.from) * 1000));
    if (at.over) { this.show = null; return; }
    this.now = { st: s.steps[at.step], prev: at.prev, t: at.t, S: s.S };
  }
  gi() {                                                   // how bright the white bulbs are, 0..1
    if (this.now && this.now.st.gi === "dark") return 0.12;
    return this.over ? 0.35 : 0.85;
  }
  inShow(x, y, i) {
    const n = this.now;
    return n ? fxBlend(n.st, n.prev, Math.round(x), Math.round(y), i, Math.floor(n.t), n.S) : 0;
  }
  lamp(o, i) {
    if (this.now) return this.inShow(o.x, o.y, i);
    const c = num(o.color), t = this.time, dim = fxMix(0, c, 46);
    const blink = (hz, on = c) => (this.calm || Math.floor(t * hz * 2) % 2 ? on : dim);
    const recent = (key, s = 0.5) => t - (this.flash[key] === undefined ? -9 : this.flash[key]) < s;
    switch (o.role) {
      case "lane": return this.lanes[o.i] ? c : dim;
      case "target": return this.sim.down[o.i] ? c : dim;
      case "saucer": return this.jackpot ? (this.calm || Math.floor(t * 9) % 3 === 2 - o.i ? c : dim) : dim;
      case "ramp": return this.calm || o.i < this.ramps + 1 && Math.floor(t * 6) % 4 !== o.i ? c : dim;
      case "captive": return recent("captive", 1) || Math.floor(t * 3) % 5 === o.i ? c : dim;
      case "orbit": return this.calm || Math.floor(t * 5) % 4 === o.i || recent("spinner0", 0.8) ? c : dim;
      case "bonus": return this.bonus >= (o.i + 1) * 4 || o.i < this.mult - 1 ? c : dim;
      case "save": return t < this.saveTo && this.mode === "game" ? blink(3) : this.auto ? c : dim;
      case "in": case "out": return recent(o.role + o.i, 0.7) ? c : dim;
      default: return this.calm ? c : Math.floor(t * 4 + o.i) % 7 < 2 ? c : dim;
    }
  }
}

// PAD-2480: easing from one color profile's look to another's (js/tabs/color.js): the numbers and lines on show partway
// through, and the clock.  Display only: what is saved is always the look being gone to.
import { EASE_OUT, dur } from "./motion.js";

const NUMS = ["lift", "saturation", "brightness", "contrast"];
const mix = (a, b, t) => a + (b - a) * t;
const near = (a, b) => Math.abs(a - b) < 0.0005;
const all = (a, b, same) => a.length === b.length && a.every((v, i) => same(v, b[i]));
const list = (a, b) => all(a, b, near);
const neutral = (r) => [r[0], r[1], r[2], 0, 1, 1, r[6]];

// The same numbers, whatever the names.
export function sameLook(a, b) {
  const ca = a.curves || {}, cb = b.curves || {}, keys = Object.keys(ca);
  return NUMS.every((k) => near(a[k], b[k])) && list(a.gamma, b.gamma) && list(a.gain, b.gain)
    && all(a.ranges || [], b.ranges || [], list)
    && keys.length === Object.keys(cb).length && keys.every((k) => cb[k] && all(ca[k], cb[k], list));
}

// Where each of b's color ranges comes from: the same one in a wherever it stood (one removed above it moves no slider),
// else the one in its place, else itself doing nothing yet.
function rangesFrom(a, b) {
  const used = new Set();
  const from = b.map((r) => {
    const i = a.findIndex((q, j) => !used.has(j) && list(q, r));
    if (i >= 0) used.add(i);
    return i;
  });
  return b.map((r, i) => (from[i] >= 0 ? a[from[i]] : i < a.length && !used.has(i) ? a[i] : neutral(r)));
}

// The numbers *t* of the way (0..1) from look a to look b.  Middle shades go evenly along their track, which is a log one.
// The curves are b's: mixLines eases how they are drawn.
export function betweenLooks(a, b, t) {
  if (t >= 1) return b;
  const v = { ...b };
  for (const k of NUMS) v[k] = mix(a[k], b[k], t);
  v.gain = b.gain.map((g, i) => mix(a.gain[i], g, t));
  v.gamma = b.gamma.map((g, i) => (t <= 0 ? a.gamma[i] : a.gamma[i] * Math.pow(g / a.gamma[i], t)));
  const from = rangesFrom(a.ranges || [], b.ranges || []);
  v.ranges = (b.ranges || []).map((r, i) => r.map((x, k) => mix(from[i][k], x, t)));
  return v;
}

// A look's drawn lines: out, what each color becomes (3 tables of 256), and ch, the curve of each channel that has one.
// Lines rather than points, so two curves with different numbers of points still ease without a jump.
export function mixLines(a, b, t) {
  const line = (x, y) => Array.from({ length: 256 }, (_, i) => mix(x ? x[i] : i, y ? y[i] : i, t));
  const ch = {};
  for (const k of new Set([...Object.keys(a.ch), ...Object.keys(b.ch)])) ch[k] = line(a.ch[k], b.ch[k]);
  return { out: b.out.map((y, c) => line(a.out[c], y)), ch };
}

// How long a look takes to ease in; 0 when nothing moves or nobody sees it.
export const lookMs = () => (typeof document === "undefined" || document.hidden ? 0 : dur("--dur-slow"));

// Calls step(0..1) each frame for *ms*, then done().  Returns what stops it early.
export function lookClock(ms, step, done) {
  let anim = null, frame = 0;
  const tick = () => {
    const t = anim.effect.getComputedTiming().progress;
    if (t == null) { done(); return; }
    step(t);
    frame = requestAnimationFrame(tick);
  };
  const start = () => {
    // the browser keeps the time and the easing; the animation itself shows nothing
    anim = document.documentElement.animate([{ outlineOffset: "0px" }, { outlineOffset: "0px" }], { duration: ms, easing: EASE_OUT });
    frame = requestAnimationFrame(tick);
  };
  // Two frames on: a big picture takes a tenth of a second to draw, and the first frame after that still carries the time
  // from before it. A clock started there would have most of the easing behind it by the first frame anyone sees.
  frame = requestAnimationFrame(() => { frame = requestAnimationFrame(start); });
  return () => { cancelAnimationFrame(frame); if (anim) anim.cancel(); };
}

// Which profile the store has on show, as [key, the same without the theme it is of]: two themes' looks of one file, or two
// themes' video looks, differ in the first only (PAD-2558).
export function profileKeys(s) {
  const of = (look, rel) => JSON.stringify([s.project, s.per_file, s.mode, look, s.file ? [s.file.kind, rel, s.file.count] : null]);
  return [of(s.theme_look, s.file && s.file.rel), of(!!s.theme_look, s.file && String(s.file.rel || "").replace(/^@\d+:/, ""))];
}

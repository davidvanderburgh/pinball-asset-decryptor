// The light show arithmetic: what color an insert is at a moment of a show. Moved out of tabs/modes_lightshows.js
// (PAD-2541) so the pinball table on the loading screen (js/arcade) lights its inserts with the same shows. No imports
// and no document: a web worker loads it.

// ------------------------------------------------------------------ the engine, as the C runs it (block_modes._SHOW_C)
// Every function here is the C's line for line, in C's integer arithmetic (|0 truncates toward zero as C's int
// division does; the unsigned divisions are of non-negative numbers, so floor is the same).
export const i32 = (v) => v | 0;
export function fxMix(a, b, f) {
  if (f < 0) f = 0;
  if (f > 256) f = 256;
  let out = 0;
  for (let k = 0; k < 3; k++) {
    const sh = 16 - 8 * k;
    const ca = (a >>> sh) & 255, cb = (b >>> sh) & 255;
    out |= ((ca + i32((cb - ca) * f / 256)) & 255) << sh;
  }
  return out >>> 0;
}
const fxScale = (c, f) => fxMix(0, c, f);
const rgb = (r, g, b) => (((r & 255) << 16) | ((g & 255) << 8) | (b & 255)) >>> 0;
function fxHue(h) {
  const s = ((h % 1536) + 1536) % 1536, i = i32(s / 256), f = s % 256;
  switch (i) {
    case 0: return rgb(255, f, 0);
    case 1: return rgb(255 - f, 255, 0);
    case 2: return rgb(0, 255, f);
    case 3: return rgb(0, 255 - f, 255);
    case 4: return rgb(f, 0, 255);
    default: return rgb(255, 0, 255 - f);
  }
}
function fxRand(S) {
  S.seed = (Math.imul(S.seed, 1103515245) + 12345) >>> 0;
  return (S.seed >>> 16) & 0x7fff;
}
function fxIsqrt(v) {
  let r = 0, b = 1 << 14;
  if (v <= 0) return 0;
  while (b > v) b >>= 2;
  while (b) {
    if (v >= r + b) { v -= r + b; r = (r >> 1) + b; } else r >>= 1;
    b >>= 2;
  }
  return r;
}
function fxAngle(dx, dy) {
  const ax = dx < 0 ? -dx : dx, ay = dy < 0 ? -dy : dy;
  if (!ax && !ay) return 0;
  let a = ax >= ay ? i32((ay * 192) / (ax ? ax : 1)) : 384 - i32((ax * 192) / (ay ? ay : 1));
  if (dx < 0) a = 768 - a;
  if (dy < 0) a = 1536 - a;
  return a % 1536;
}
// the color of the insert at (x, y) for step st at `t` ms into it; S holds the show's random seed
export function fxColour(st, x, y, idx, t, S) {
  const f = st.ms ? i32(t * 256 / st.ms) : 256;
  const dx = x - st.x, dy = y - st.y;
  const rate = st.rate ? st.rate : 100;
  const a = st.a, b = st.b;
  let d, r, w, v;
  switch (st.fx) {
    case "burst": case "implode":
      d = fxIsqrt(dx * dx + dy * dy);
      r = st.fx === "burst" ? i32(f * 700 / 256) : i32((256 - f) * 700 / 256);
      w = d - r;
      if (w > 0 && w < 60) return fxScale(a, 256 - w * 4);
      if (w <= 0 && w > -140) return fxMix(a, b, i32(-w * 256 / 140));
      return w <= 0 ? b : 0;
    case "sweep_up": case "sweep_down":
      r = st.fx === "sweep_up" ? 640 - i32(f * 720 / 256) : i32(f * 720 / 256) - 40;
      w = st.fx === "sweep_up" ? y - r : r - y;
      if (w >= 0 && w < 50) return a;
      if (w >= 50) return fxMix(a, b, (w - 50) * 3);
      return 0;
    case "sweep_lr": case "sweep_rl":
      r = st.fx === "sweep_lr" ? i32(f * 380 / 256) - 40 : 340 - i32(f * 380 / 256);
      w = st.fx === "sweep_lr" ? r - x : x - r;
      if (w >= 0 && w < 30) return a;
      if (w >= 30) return fxMix(a, b, (w - 30) * 4);
      return 0;
    case "spin":
      v = (fxAngle(dx, dy) - i32(t * 1536 / (rate * 8))) % 1536;
      if (v < 0) v += 1536;
      return v < 160 ? a : v < 400 ? fxMix(a, b, i32((v - 160) * 256 / 240)) : b;
    case "rainbow":
      return fxHue(fxAngle(dx, dy) + i32(t * 1536 / (rate * 10)) + fxIsqrt(dx * dx + dy * dy) * 2);
    case "strobe":
      return i32(t / rate) % 2 ? b : a;
    case "sparkle":
      return ((fxRand(S) + idx * 7) % 100) < 18 ? a : b;
    case "fire":
      v = fxRand(S) % 90;
      w = i32((600 - y) * 256 / 600);
      return fxScale(fxMix(b, a, w + v - 45), 150 + v);
    case "pulse":
      v = i32((t % (rate * 2)) * 512 / (rate * 2));
      v = v < 256 ? v : 512 - v;
      return fxMix(b, a, v);
    case "chase":
      v = (i32(fxAngle(dx, dy) * 12 / 1536) + 12 - (i32(t / rate) % 12)) % 12;
      return v === 0 ? a : v === 1 ? fxScale(a, 110) : b;
    case "fade":
      return fxScale(a, 256 - f);
    case "bolts":
      v = i32(t / rate) % 5;
      r = 40 + v * 55 + ((y * 13 + v * 71) % 40) - 20;
      w = x - r;
      if (w < 0) w = -w;
      return w < 18 && (t % rate) < i32(rate * 2 / 3) ? a : b;
    case "spiral_out": case "spiral_in":
      d = fxIsqrt(dx * dx + dy * dy) + i32(fxAngle(dx, dy) * 140 / 1536);
      r = st.fx === "spiral_out" ? i32(f * 840 / 256) : i32((256 - f) * 840 / 256);
      w = d - r;
      if (w > 0 && w < 60) return fxScale(a, 256 - w * 4);
      if (w <= 0 && w > -140) return fxMix(a, b, i32(-w * 256 / 140));
      return w <= 0 ? b : 0;
    case "ripple":
      d = fxIsqrt(dx * dx + dy * dy);
      v = ((i32(d * 256 / 140) - i32(t * 256 / rate)) % 256 + 256) % 256;
      return fxMix(a, b, v < 128 ? v * 2 : (256 - v) * 2);
    case "bounce":
      v = f < 128 ? f * 2 : (256 - f) * 2;
      r = i32(v * 380 / 256) - 40;
      w = x - r;
      if (w < 0) w = -w;
      if (w < 30) return a;
      return fxMix(a, b, (w - 30) * 4);
    case "fade_in":
      return fxScale(a, f);
    case "solid":
      return a;
    default:
      return 0;
  }
}
// the step's color blending in from the step before (fx_blend): from dark when there is none
export function fxBlend(st, prev, x, y, idx, t, S) {
  let c = fxColour(st, x, y, idx, t, S);
  if (st.blend && t < st.blend) c = fxMix(prev ? fxColour(prev, x, y, idx, prev.ms, S) : 0, c, i32(t * 256 / st.blend));
  return c;
}

// A step as the C's table row holds it: colors as numbers, its centre as a point (block_modes.step_c)
const hex = (s) => (/^#[0-9a-fA-F]{6}$/.test(s || "") ? parseInt(s.slice(1), 16) : 0);
export function compileStep(st, placeXY) {
  const [px, py] = st.at === "xy" ? [st.x, st.y] : (placeXY[st.at] || placeXY.center || [150, 330]);
  const ms = Math.max(50, Math.min(10000, Number(st.ms) || 500));
  return { fx: st.fx, ms, a: hex(st.a), b: hex(st.b), x: Number(px) || 0, y: Number(py) || 0,
    rate: Math.max(0, Math.min(2000, Number(st.rate) || 0)), gi: st.gi || "keep",
    blend: Math.max(0, Math.min(10000, Number(st.blend) || 0)) };
}
// where a show is at `t` ms in: its step, the ms into it, the step before (a blend's), and whether it is over
export function showAt(steps, repeat, t) {
  const pass = steps.reduce((s, x) => s + x.ms, 0);
  if (!steps.length || pass <= 0) return { over: true };
  const passes = repeat > 0 ? repeat : Infinity;
  if (t >= pass * passes) return { over: true, pass, passes };
  const n = Math.floor(t / pass);
  let u = t - n * pass, i = 0;
  while (i < steps.length - 1 && u >= steps[i].ms) { u -= steps[i].ms; i += 1; }
  const prev = i > 0 ? steps[i - 1] : n > 0 ? steps[steps.length - 1] : null;
  return { step: i, t: u, prev, pass, passes, n };
}
export const css = (c) => "#" + (c >>> 0).toString(16).padStart(6, "0");
// PAD-2740: the level of a one-color light, kept in a mode as a grey ("#808080" is 50 %): the brightest part of any color
// is its level (as monoColour, below), so one lit in a color before reads as what the machine does with it.
export function levelPct(color) {
  const lv = Math.max(...[1, 3, 5].map((i) => parseInt(String(color).slice(i, i + 2), 16) || 0));
  return lv ? Math.max(1, Math.round(lv / 2.55)) : 0;
}
export const pctColour = (pct) => "#" + Math.round(Math.max(0, Math.min(100, pct)) * 2.55).toString(16).padStart(2, "0").repeat(3);
// a game with no color light at all (its Blocks choices): its light shows are made of levels
export const allOneColour = (ch) => !!((ch || {}).inserts || []).length && ch.inserts.every((n) => (ch.one_colour || []).includes(n));
// PAD-668: what a single-colour insert shows for color c on the machine - one level, the color's brightest part
// (pad_mode_runtime.c lamp_write), in the insert's own color (`lens`, "#rrggbb"; white until the user sets it)
export function monoColour(c, lens) {
  const lv = Math.max((c >>> 16) & 255, (c >>> 8) & 255, c & 255);
  const own = /^#[0-9a-fA-F]{6}$/.test(lens || "") ? parseInt(lens.slice(1), 16) : 0xffffff;
  const at = (sh) => i32((((own >>> sh) & 255) * lv + 127) / 255) << sh;
  return (at(16) | at(8) | at(0)) >>> 0;
}

// PAD-2609: an RGB insert's color c as the project's own lamp colors show it - core/lamp_colours.py remap, byte for byte
// (`own`: {red: "#rrggbb"}, only the changed ones); tests/test_pad2609_lamp_colours.py holds the copies together
export const LAMP_COLOURS = { red: 0xff0000, orange: 0xff6000, yellow: 0xffd000, green: 0x00ff00, cyan: 0x00ffff,
  blue: 0x0000ff, purple: 0x8000ff, magenta: 0xff00ff, white: 0xffffff };
const OWN_HUES = [0, 225, 489, 1200, 1800, 2400, 2701, 3000, 3600];
export function ownRemap(c, own) {
  const td = (a, q) => Math.trunc(a / q);
  const game = Object.values(LAMP_COLOURS);
  const to = Object.keys(LAMP_COLOURS).map((k, i) => (own && own[k] ? parseInt(own[k].slice(1), 16) : game[i]));
  const r = (c >>> 16) & 255, g = (c >>> 8) & 255, b = c & 255;
  const mx = Math.max(r, g, b), mn = Math.min(r, g, b), d = mx - mn;
  let h = !d ? 0 : mx === r ? td(600 * (g - b), d) : mx === g ? td(600 * (b - r), d) + 1200 : td(600 * (r - g), d) + 2400;
  h = ((h % 3600) + 3600) % 3600;
  let i = 0, out = 0;
  while (i < 7 && h >= OWN_HUES[i + 1]) i += 1;
  const j = (i + 1) % 8;
  for (const sh of [16, 8, 0]) {
    const delta = (k) => ((to[k] >>> sh) & 255) - ((game[k] >>> sh) & 255);
    const dh = delta(i) + td((delta(j) - delta(i)) * (h - OWN_HUES[i]), OWN_HUES[i + 1] - OWN_HUES[i]);
    out |= Math.max(0, Math.min(255, ((c >>> sh) & 255) + td(d * dh + mn * delta(8), 255))) << sh;
  }
  return out >>> 0;
}

// PAD-1589: an RGB insert's color c as the color-blind preset shows it - accessibility.py remap, byte for byte (the
// hue moved along the preset's map, the brightest and dimmest parts kept); tests/test_pad1589_accessibility.py holds
// the copies together
const CVD_MAP = {
  red_green: [[0, -50], [250, 1050], [500, 1550], [1200, 1900], [1800, 2100], [2400, 2600], [2750, 3350], [3000, 3400], [3600, 3550]],
  blue_yellow: [[0, 0], [250, 250], [500, 400], [1200, 1350], [1800, 2000], [2400, 2300], [2750, 2900], [3000, 3050], [3600, 3600]],
};
export function cvdRemap(c, preset) {
  const pts = CVD_MAP[preset];
  if (!pts) return c >>> 0;
  let r = (c >>> 16) & 255, g = (c >>> 8) & 255, b = c & 255;
  const mx = Math.max(r, g, b), mn = Math.min(r, g, b), d = mx - mn;
  if (!d) return c >>> 0;
  const td = (a, q) => Math.trunc(a / q);
  let h = mx === r ? td(600 * (g - b), d) : mx === g ? td(600 * (b - r), d) + 1200 : td(600 * (r - g), d) + 2400;
  h = ((h % 3600) + 3600) % 3600;
  let o = h;
  for (let i = 0; i < 8; i++) {
    const [a, oa] = pts[i], [z, oz] = pts[i + 1];
    if (a <= h && h < z) {
      let dd = (((oz - oa) % 3600) + 3600) % 3600;
      if (dd > 1800) dd -= 3600;
      o = oa + td(dd * (h - a), z - a);
      break;
    }
  }
  o = ((o % 3600) + 3600) % 3600;
  const sec = td(o, 600), f = o % 600, rise = mn + td(d * f, 600), fall = mx - td(d * f, 600);
  [r, g, b] = [[mx, rise, mn], [fall, mx, mn], [mn, mx, rise], [mn, fall, mx], [rise, mn, mx], [mx, mn, fall]][sec];
  return ((r << 16) | (g << 8) | b) >>> 0;
}

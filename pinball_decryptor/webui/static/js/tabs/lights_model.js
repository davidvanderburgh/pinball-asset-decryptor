// The light by light editor's frames (PAD-2683) and every change that can be made to them, without the page:
// tests/test_pad2683_light_frames.py runs this file on its own. A model `m` is
//   { li, n, period, px } - `n` frames of `li` lights, three bytes (red, green, blue) each, in this cabinet's own order,
//   and its undo and redo steps. The editor drawn over it is lights_frames.js.

import { compileStep, showColours } from "./cabfx.js";

export const HEAD = 20;                                     // cab_rec.py's file head
export const BYTES_MAX = (16 << 20) - HEAD;                 // cab_rec.BYTES_MAX
const UNDO_BYTES = 96 << 20;                                // what the undo steps may hold together

export function model(li, period, px) {
  return { li, period, px, n: Math.floor(px.length / (li * 3)), undo: [], redo: [], next: 1, base: 0, savedAt: 0 };
}

// A pattern file's bytes as frames of this cabinet's lights: `map` says which of the file's lights each one plays (-1: none)
export function fromFile(bytes, rec, li) {
  const n = rec.frames, src = rec.lights, px = new Uint8Array(n * li * 3);
  if (rec.map.length === li && src === li && rec.map.every((v, k) => v === k)) {
    px.set(bytes.subarray(HEAD, HEAD + px.length));
    return px;
  }
  for (let f = 0; f < n; f++) {
    for (let k = 0; k < li; k++) {
      const s = rec.map[k];
      if (s == null || s < 0 || s >= src) continue;
      const from = HEAD + (f * src + s) * 3, to = (f * li + k) * 3;
      for (let c = 0; c < 3; c++) px[to + c] = bytes[from + c];
    }
  }
  return px;
}

export const colourAt = (m, f, k) => {
  const at = (f * m.li + k) * 3;
  return ((m.px[at] << 16) | (m.px[at + 1] << 8) | m.px[at + 2]) >>> 0;
};
export const mark = (m) => (m.undo.length ? m.undo[m.undo.length - 1].id : m.base);
export const dirty = (m) => mark(m) !== m.savedAt;
export const saved = (m, at = mark(m)) => { m.savedAt = at; };      // `at`: the state that was saved (a mark)

// ------------------------------------------------------------------ one change, and back
function swap(m, step, back) {
  if (step.kind === "paint") {
    const from = back ? step.old : step.now;
    let at = 0;
    for (let f = step.f0; f < step.f1; f++) {
      for (const k of step.idx) {
        const to = (f * m.li + k) * 3;
        m.px[to] = from[at++]; m.px[to + 1] = from[at++]; m.px[to + 2] = from[at++];
      }
    }
    return;
  }
  const out = back ? step.ins : step.del, put = back ? step.del : step.ins, at = step.at * m.li * 3;
  const px = new Uint8Array(m.px.length - out.length + put.length);
  px.set(m.px.subarray(0, at));
  px.set(put, at);
  px.set(m.px.subarray(at + out.length), at + put.length);
  m.px = px;
  m.n = px.length / (m.li * 3);
}

const sizeOf = (s) => (s.kind === "paint" ? s.old.length + s.now.length : s.ins.length + s.del.length);

function commit(m, step) {
  step.id = m.next++;
  swap(m, step, false);
  m.undo.push(step);
  m.redo = [];
  let held = m.undo.reduce((a, s) => a + sizeOf(s), 0);
  while (m.undo.length > 1 && held > UNDO_BYTES) { const s = m.undo.shift(); held -= sizeOf(s); m.base = s.id; }
  return true;
}

export function undo(m) {
  const s = m.undo.pop();
  if (!s) return false;
  swap(m, s, true);
  m.redo.push(s);
  return true;
}

export function redo(m) {
  const s = m.redo.pop();
  if (!s) return false;
  swap(m, s, false);
  m.undo.push(s);
  return true;
}

// ------------------------------------------------------------------ painting: lights `idx` in frames f0..f1
function grab(m, idx, f0, f1) {
  const out = new Uint8Array(Math.max(0, f1 - f0) * idx.length * 3);
  let at = 0;
  for (let f = f0; f < f1; f++) {
    for (const k of idx) {
      const from = (f * m.li + k) * 3;
      out[at++] = m.px[from]; out[at++] = m.px[from + 1]; out[at++] = m.px[from + 2];
    }
  }
  return out;
}

function patch(m, idx, f0, now) {
  const f1 = f0 + now.length / (idx.length * 3), old = grab(m, idx, f0, f1);
  if (old.every((v, i) => v === now[i])) return false;       // nothing would change
  return commit(m, { kind: "paint", f0, f1, idx: [...idx], old, now });
}

export function paint(m, idx, f0, f1, colour) {
  f0 = Math.max(0, f0); f1 = Math.min(m.n, f1);
  if (!idx.length || f1 <= f0) return false;
  const now = new Uint8Array((f1 - f0) * idx.length * 3);
  for (let at = 0; at < now.length; at += 3) { now[at] = colour >>> 16; now[at + 1] = colour >>> 8; now[at + 2] = colour; }
  return patch(m, idx, f0, now);
}

export function copy(m, idx, f0, f1) {
  f0 = Math.max(0, f0); f1 = Math.min(m.n, f1);
  return idx.length && f1 > f0 ? { li: m.li, idx: [...idx], n: f1 - f0, px: grab(m, idx, f0, f1) } : null;
}

// a copy put in from frame `f0`: on the lights it was copied from, or on `idx` when that is as many
export function paste(m, clip, f0, idx) {
  if (!clip || clip.li !== m.li || f0 >= m.n) return false;
  const on = idx && idx.length === clip.idx.length ? idx : clip.idx;
  const n = Math.min(clip.n, m.n - f0);
  return patch(m, on, f0, clip.px.slice(0, n * on.length * 3));
}

// ------------------------------------------------------------------ time
export const roomFor = (m) => Math.floor(BYTES_MAX / (m.li * 3)) - m.n;     // frames that still fit

// `count` frames put in after frame `f`, each the same as it
export function insertTime(m, f, count) {
  count = Math.min(count, roomFor(m));
  if (count < 1) return false;
  const size = m.li * 3, one = m.px.slice(f * size, (f + 1) * size), ins = new Uint8Array(count * size);
  for (let i = 0; i < count; i++) ins.set(one, i * size);
  return commit(m, { kind: "time", at: f + 1, ins, del: new Uint8Array(0) });
}

// frames f0..f1 taken out; one frame always stays
export function removeTime(m, f0, f1) {
  f0 = Math.max(0, f0); f1 = Math.min(m.n, f1);
  if (f1 <= f0 || f1 - f0 >= m.n) return false;
  const size = m.li * 3;
  return commit(m, { kind: "time", at: f0, ins: new Uint8Array(0), del: m.px.slice(f0 * size, f1 * size) });
}

// ------------------------------------------------------------------ the timeline's lines, one a light
// `rows` (cab_patterns.strips): a blade's light 1 is at the bottom of the cabinet, so its lines run the other way
export const linesOf = (rows) => rows.map((r) => ({ ...r, order: r.lane ? r.idx : [...r.idx].reverse() }));

// ------------------------------------------------------------------ any step of a show, as frames
// What step `i` of lane `lane` (LANES' index) paints, every `period` ms, on the lights that lane plays; the others dark.
// A long step takes a second or two, so it works in slices and the page stays alive.
export async function bakeStep(lights, lanes, lane, i, game, period = 25) {
  const own = lanes.map((l, k) => (k === lane ? l.map(compileStep) : l ? [] : null));
  const steps = own[lane], ms = steps[i].ms, li = lights.length;
  const start = steps.slice(0, i).reduce((a, s) => a + s.ms, 0);
  const n = Math.max(1, Math.ceil(ms / period)), px = new Uint8Array(n * li * 3);
  if (px.length > BYTES_MAX) return null;
  let rest = Date.now();
  for (let f = 0; f < n; f++) {
    const cols = showColours(lights, own, false, start + f * period, game);
    for (let k = 0, at = f * li * 3; k < li; k++, at += 3) {
      const c = cols[k] || 0;
      px[at] = c >>> 16; px[at + 1] = c >>> 8; px[at + 2] = c;
    }
    if (Date.now() - rest > 40) { await new Promise((ok) => setTimeout(ok, 0)); rest = Date.now(); }
  }
  return px;
}

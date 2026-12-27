// The Partition Explorer's map (PAD-2556): where its pieces go, and how it moves.  A card is a strip of partitions drawn to
// scale; a folder is a box of boxes (a squarified treemap).  Everything here is plain numbers but for split() and fly().
//
// The move is one camera.  Every level is a layer as large as the stage, and a folder's level lies exactly on that folder's
// block in the level above.  Going in, the camera closes on the block: both layers are carried by the same move, so the
// block becomes the new level.  Only transform and opacity change, so nothing is laid out while it runs.

import { dur, EASE_OUT } from "./motion.js";

// The widths of the pieces of a strip *w* wide, true to *sizes* but never under *min*: what the small ones get on top is
// taken from the others.
export function strip(sizes, w, gap = 0, min = 0) {
  const n = sizes.length;
  if (!n) return [];
  const room = Math.max(0, w - gap * (n - 1));
  const least = Math.min(min, room / n);
  const small = new Set();
  for (;;) {
    const left = room - least * small.size;
    const total = sizes.reduce((sum, s, i) => sum + (small.has(i) ? 0 : s), 0);
    const width = (s) => (total > 0 ? (left * s) / total : 0);
    const more = sizes.map((s, i) => i).filter((i) => !small.has(i) && width(sizes[i]) < least);
    if (!more.length || small.size + more.length >= n) {
      if (more.length) return sizes.map(() => room / n);
      return sizes.map((s, i) => (small.has(i) ? least : width(s)));
    }
    more.forEach((i) => small.add(i));
  }
}

// Boxes for *sizes* (largest first) that fill x, y, w, h: areas true to size, as near to squares as they go.
export function treemap(sizes, x, y, w, h) {
  const total = sizes.reduce((a, b) => a + b, 0);
  const out = [];
  if (!(total > 0) || w <= 0 || h <= 0) return sizes.map(() => ({ x, y, w: 0, h: 0 }));
  const scale = (w * h) / total;
  const worst = (sum, big, little, side) => Math.max((side * side * big) / (sum * sum), (sum * sum) / (side * side * little));
  let i = 0;
  while (i < sizes.length) {
    const side = Math.min(w, h);
    const row = [sizes[i] * scale];
    let sum = row[0];
    let j = i + 1;
    while (j < sizes.length) {
      const next = sizes[j] * scale;
      if (!(next > 0) || worst(sum + next, row[0], next, side) > worst(sum, row[0], row[row.length - 1], side)) break;
      row.push(next);
      sum += next;
      j += 1;
    }
    const deep = side > 0 ? sum / side : 0;
    let at = 0;
    for (const a of row) {
      const long = sum > 0 ? (side * a) / sum : 0;
      out.push(w >= h ? { x, y: y + at, w: deep, h: long } : { x: x + at, y, w: long, h: deep });
      at += long;
    }
    if (w >= h) { x += deep; w = Math.max(0, w - deep); } else { y += deep; h = Math.max(0, h - deep); }
    i = j;
  }
  return out;
}

// ---------------------------------------------------------------- the camera
// A place is { x, y, sx, sy }: scale from the top left corner, then move.
export const HOME = { x: 0, y: 0, sx: 1, sy: 1 };
export const css = (t) => `translate(${t.x}px, ${t.y}px) scale(${t.sx}, ${t.sy})`;
// a, applied to what b places
export const over = (a, b) => ({ x: a.x + a.sx * b.x, y: a.y + a.sy * b.y, sx: a.sx * b.sx, sy: a.sy * b.sy });
// the whole stage (w by h) put on *box*, and the other way: *box* made to fill the stage
export const onto = (box, w, h) => ({ x: box.x, y: box.y, sx: box.w / w, sy: box.h / h });
export const back = (t) => ({ x: -t.x / t.sx, y: -t.y / t.sy, sx: 1 / t.sx, sy: 1 / t.sy });

// Where an element is on its way right now.
export function placeOf(el) {
  const m = new DOMMatrixReadOnly(getComputedStyle(el).transform);
  return { x: m.e, y: m.f, sx: m.a, sy: m.d };
}

const time = () => dur("--dur-slow") * 2;

// Moves from the layer *from* to the layer *to*.  *box* is the block they share: in *from* when *into*, else in *to*; without
// one the new layer fades in.  *start* is where *from* is now (it may still be on its way).  Calls *done* when it has landed.
export function fly({ from, to, box, into, start = HOME, w, h, done }) {
  const ms = time();
  if (!ms || !from || !to) { done(); return () => {}; }
  const runs = [];
  const run = (el, frames, opts) => runs.push(el.animate(frames, { duration: ms, easing: EASE_OUT, fill: "both", ...opts }));
  if (box && box.w > 0 && box.h > 0) {
    const place = onto(box, w, h);
    const front = into ? to : from;
    front.style.zIndex = "2";
    if (into) {
      run(from, [{ transform: css(start) }, { transform: css(back(place)) }]);
      run(to, [{ transform: css(over(start, place)) }, { transform: css(HOME) }]);
      run(to, [{ opacity: 0 }, { opacity: 1 }], { duration: ms / 3, easing: "linear" });
    } else {
      run(to, [{ transform: css(over(start, back(place))) }, { transform: css(HOME) }]);
      run(from, [{ transform: css(start) }, { transform: css(place) }]);
      run(from, [{ opacity: 1 }, { opacity: 0 }], { duration: ms / 2, delay: ms / 4, easing: "linear" });
    }
  } else {
    to.style.zIndex = "2";
    run(to, [{ opacity: 0 }, { opacity: 1 }], { duration: ms / 2 });
  }
  return finish(runs, done, () => { from.style.zIndex = to.style.zIndex = ""; });
}

export const CLOSED = 0.72;                               // how wide the closed card is, of the stage

// A card that was just opened: one solid card in the middle, which comes apart into its partitions.  *pieces* are elements in
// a stage *w* wide, *cover* lies on all of them.  A box marked nested lies in the last one that isn't, and goes with it.
export function split(pieces, boxes, cover, w, done) {
  const ms = time();
  if (!ms || pieces.length < 2) { done(); return () => {}; }
  const runs = [];
  const wait = ms / 2;
  const small = CLOSED;
  const solid = boxes.reduce((a, b) => a + (b.nested ? 0 : b.w), 0);
  const shrink = (w * small) / solid;
  let at = (w * (1 - small)) / 2;
  let host = null;
  let left = 0;                                           // where the host starts from
  boxes.forEach((b, i) => {
    if (!b.nested) {
      host = b;
      left = at;
      at += b.w * shrink;
    }
    const from = { x: left + (b.x - host.x) * shrink - b.x, y: 0, sx: shrink, sy: 1 };
    runs.push(pieces[i].animate([{ transform: css(from) }, { transform: css(HOME) }],
      { duration: ms, delay: wait, easing: EASE_OUT, fill: "both" }));
  });
  runs.push(cover.animate([{ opacity: 1 }, { opacity: 0 }], { duration: ms / 2, delay: wait / 2, easing: "linear", fill: "both" }));
  return finish(runs, done, () => {});
}

// Ends *runs* together: once the last is over, or at once when the returned function is called (*done* isn't told then).
function finish(runs, done, tidy) {
  let live = true;
  const stop = () => {
    if (!live) return;
    live = false;
    runs.forEach((r) => r.cancel());
    tidy();
  };
  Promise.all(runs.map((r) => r.finished)).then(() => { if (live) { stop(); done(); } }, () => {});
  return stop;
}

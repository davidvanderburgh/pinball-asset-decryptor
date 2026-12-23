// The motion of a dragged block (PAD-2349): the gap it would land in opens, and once let go it slides into that gap while
// the blocks around it close up.  modes_blocks.js works out what is lit; this file holds that (makeAim), the arithmetic of
// lines that move as a gap opens (aimY) and of paths that change with an edit (movedPath), and plays the landing (lift).
//
// The landing: every block's place is read before the edit and again after the page has drawn it, and each is shown sliding
// from the one to the other.  Blocks are followed by their path in the program, never by their element: a stack draws the
// element at place 3 again for whatever block is at place 3 now.

import { still, dur, EASE_OUT } from "./motion.js";

// The heights in modes.css of a drop line at rest, in a stack with blocks and in an empty one, and how far one opens: as
// high as the block it makes room for, within these.
export const LINE = 5, LINE_EMPTY = 22;
export const ROOM_MIN = 34, ROOM_MAX = 72;
export const roomFor = (high) => Math.round(Math.min(ROOM_MAX, Math.max(ROOM_MIN, high || 0)));

// What is lit, kept out of the editor's own state: a change of line redraws the two lines, not every block.
export function makeAim() {
  let now = null;
  const told = new Set();
  return {
    get: () => now,
    set: (v) => {
      const next = typeof v === "function" ? v(now) : v;
      if (next === now) return;
      now = next;
      [...told].forEach((f) => f());
    },
    subscribe: (f) => { told.add(f); return () => { told.delete(f); }; },
  };
}

// The pointer's height as if no gap were open.  open: {mid, extra}, the middle of the open line at rest and how much higher
// it is now.  The nearest line is picked among the lines at rest, so a gap that opens can't move the pick to another line.
export function aimY(y, open) {
  if (!open || !(open.extra > 0) || y <= open.mid) return y;
  return y < open.mid + open.extra ? open.mid : y - open.extra;
}

// ------------------------------------------------------------------ paths through an edit
const heads = (path, head) => path.length >= head.length && head.every((x, k) => path[k] === x);
function shift(path, stack, by) {
  const n = stack.length;
  if (path.length <= n || typeof path[n] !== "number" || !heads(path, stack)) return path;
  return [...path.slice(0, n), by(path[n]), ...path.slice(n + 1)];
}
// Where a drop puts its block.  move: {from, i} the block taken (from null: a new one or a copy), {to, j} the line it is
// let go on, both as they were before the edit.
export function landPath({ from, i, to, j }) {
  if (!from) return [...to, j];
  const same = from.length === to.length && heads(to, from);
  return [...shift(to, from, (k) => (k > i ? k - 1 : k)), same && i < j ? j - 1 : j];
}
// Where any other block's (or stack's) path is after that drop.
export function movedPath(path, move) {
  const { from, i } = move;
  const land = landPath(move);
  if (from && heads(path, [...from, i])) return [...land, ...path.slice(from.length + 1)];
  const left = from ? shift(path, from, (k) => (k > i ? k - 1 : k)) : path;
  const at = land[land.length - 1];
  return shift(left, land.slice(0, -1), (k) => (k >= at ? k + 1 : k));
}

// ------------------------------------------------------------------ the landing
const TRACKED = "[data-bk-path], .bk-script, .bk-add, .bk-else, .bk-newscript";
const toPath = (text) => text.split("/").map((k) => (/^\d+$/.test(k) ? Number(k) : k));

// What an element is, as [path, a word]: the word tells a block from the button and the else line that go with a path
function nameOf(el) {
  if (el.classList.contains("bk-newscript")) return [[], "new"];
  if (el.dataset.bkPath !== undefined) return [toPath(el.dataset.bkPath), ""];
  const holds = (inside, what, cut) => {
    const x = el.classList.contains(inside) && (inside === "bk-add" ? el.parentElement.querySelector(":scope > .bk-gap")
      : inside === "bk-else" ? el.parentElement : el.querySelector("[data-bk-path]"));
    const text = x && (x.dataset.bkGap || x.dataset.bkPath);
    return text ? [cut ? toPath(text).slice(0, -1) : toPath(text), what] : null;
  };
  return holds("bk-add", "add") || holds("bk-else", "else") || holds("bk-script", "script", true);
}
const keyOf = (path, word) => path.join("/") + "|" + word;
const seen = (r) => r.bottom > 0 && r.top < window.innerHeight;

let running = null;                                                  // {anims, tidy}: one landing at a time
export function stopLanding() {
  const was = running;
  running = null;
  if (!was) return;
  was.anims.forEach((a) => a.cancel());
  was.tidy();
}

// Before the edit: reads where everything is.  Gives back what to call right after the edit, which plays the landing once
// the page has drawn it; null when nothing moves.
//   move: as movedPath's, or null.  land: [path, word] of what was let go.  x, y: the pointer.  carried: it was dragged as
//   itself, held 12 px in from its corner (a palette block looks like its button, so it only drops in from near its place).
export function lift(root, zoom = 1) {
  const ms = still() || !root || !root.animate ? 0 : dur("--dur-slow");
  if (!ms) return null;
  const was = new Map();
  for (const el of root.querySelectorAll(TRACKED)) {
    const name = nameOf(el);
    if (name) was.set(el, [name, el.getBoundingClientRect()]);
  }
  root.classList.add("bk-snap");                                     // the open gap is gone at once: the block stands there now
  return (how) => requestAnimationFrame(() => {
    stopLanding();
    if (root.isConnected) play(root, was, how, zoom, ms);
    void root.offsetHeight;
    root.classList.remove("bk-snap");
  });
}

function play(root, was, { move, land, x, y, carried }, zoom, ms) {
  const old = new Map();
  for (const [[path, word], r] of was.values()) old.set(keyOf(move ? movedPath(path, move) : path, word), r);
  const landKey = land && keyOf(land[0], land[1]);
  // every place is read before the first slide starts
  const now = [...root.querySelectorAll(TRACKED)].map((el) => [el, nameOf(el), el.getBoundingClientRect()]).filter((q) => q[1]);
  const gone = new Map();                                            // element: how far off its place it starts, on the screen
  const slides = [];
  let landed = null;
  for (const [el, name, r] of now) {
    const up = el.parentElement.closest(TRACKED);
    const by = (up && gone.get(up)) || { x: 0, y: 0 };
    const key = keyOf(...name);
    let from = old.get(key);
    if (key === landKey) {
      landed = el;
      from = carried ? { left: x - 12, top: y - 12 }
        : { left: r.left + Math.max(-24, Math.min(24, x - 40 - r.left)), top: r.top + Math.max(-40, Math.min(40, y - 16 - r.top)) };
    } else if (landed && landed.contains(el)) from = null;           // goes with the block that holds it
    if (!from || !(seen(r) || seen({ top: from.top, bottom: from.top + r.height }))) { gone.set(el, by); continue; }
    const d = { x: from.left - r.left, y: from.top - r.top };
    gone.set(el, d);
    const own = { x: (d.x - by.x) / zoom, y: (d.y - by.y) / zoom };
    if (el === landed || Math.abs(own.x) > .5 || Math.abs(own.y) > .5) slides.push([el, own]);
  }
  // sliding in from the side must not flash a scroll bar along the bottom
  const box = root.closest(".bk-ws, .rv-scroll");
  const tidy = [];
  const hold = (el, prop, value) => { const before = el.style[prop]; el.style[prop] = value; tidy.push(() => { el.style[prop] = before; }); };
  if (box && box.scrollWidth <= box.clientWidth) hold(box, "overflowX", "hidden");
  if (landed) { hold(landed, "position", "relative"); hold(landed, "zIndex", "3"); }
  const anims = slides.map(([el, d]) => el.animate(
    [{ transform: `translate(${d.x}px, ${d.y}px)`, ...(el === landed && !carried ? { opacity: .35 } : {}) },
      { transform: "none", ...(el === landed && !carried ? { opacity: 1 } : {}) }],
    { duration: ms, easing: EASE_OUT }));
  const mine = running = { anims, tidy: () => tidy.forEach((f) => f()) };
  Promise.all(anims.map((a) => a.finished)).then(() => { if (running === mine) { running = null; mine.tidy(); } }, () => {});
}

// A value let go in a slot: a short press into it.
export function popSlot(root, path) {
  const ms = root && root.animate ? dur("--dur") : 0;
  if (!ms) return;
  requestAnimationFrame(() => {
    const el = root.querySelector(`[data-bk-slot="${path.join("/")}"]`);
    if (el) el.animate([{ transform: "scale(1.12)" }, { transform: "none" }], { duration: ms, easing: EASE_OUT });
  });
}

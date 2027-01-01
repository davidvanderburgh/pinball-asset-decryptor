// Modes: the numbers Balance changed roll to their new values in the blocks behind its window (PAD-2757).
//
//   const go = rolling(before, after);   while the page still shows the old values
//   ...put `after` in...
//   go();
//
// Only what the box shows is moved, never the mode: the box holds the new value from the start and is left with it. One
// that is clicked, edited or undone on the way is let go at once. Blocks that aren't drawn (a folded script) are left out.
// While they roll the window is see-through, when it lies over one of them.

import { dur, still } from "../core/motion.js";
import { drawnAt } from "./modes_blocks.js";

const ROLL_MS = 1000;
const REST_MS = 500;         // and the new values are seen before the window is back
const WAIT_MS = 4000;        // how long the page may take to have the new value: outside Stern the form gets it from Python

/** The numbers that differ between two programs of the same shape: [{path, was, now}]. */
export function numbersChanged(a, b, path = []) {
  if (typeof a === "number" && typeof b === "number") return a === b ? [] : [{ path, was: a, now: b }];
  if (!a || !b || typeof a !== "object" || typeof b !== "object") return [];
  return Object.keys(b).flatMap((k) => numbersChanged(a[k], b[k], [...path, k]));
}

const drawn = (el) => el.getClientRects().length > 0;
const holds = (el, v) => el.value.replace(/,/g, "") === String(v);

// The boxes on the page that hold the number at *path*, which is *was* there
function boxes(path, was) {
  let all;
  if (path.length === 1 && path[0] === "seconds") {
    all = [...document.querySelectorAll('.bk-at-seconds input, .jjpm-row[data-key="seconds"] input')];
  } else {
    const el = drawnAt(path, document, true);
    // the first line of a folded script stands for the whole script: the number isn't in it
    if (!el || (el.dataset.bkPath || "").endsWith("/hat") && path[2] !== "hat") return [];
    all = [...el.querySelectorAll("input")].filter((x) => holds(x, was)).slice(0, 1);
  }
  return all.filter((x) => drawn(x) && holds(x, was) && x !== document.activeElement);
}

// The window over the blocks: see-through, and back when what it returns is called. Nothing when it covers none of them.
function seeThrough(els) {
  const win = document.querySelector(".bot-dlg");
  const w = win && win.getBoundingClientRect();
  const under = (r) => r.left < w.right && r.right > w.left && r.top < w.bottom && r.bottom > w.top;
  if (!win || !els.some((el) => under(el.getBoundingClientRect()))) return null;
  win.dataset.see = "";
  return () => { delete win.dataset.see; };
}

const ease = (x) => 1 - (1 - x) ** 3;

export function rolling(before, after) {
  if (still()) return () => {};
  const seen = new Set();
  let rolls = numbersChanged(before, after).flatMap(({ path, was, now }) => boxes(path, was).map((el) => ({ el, was, now, t0: 0, put: null })))
    .filter((r) => !seen.has(r.el) && seen.add(r.el));
  return () => {
    if (!rolls.length) return;
    const first = rolls[0].el;
    const box = first.getBoundingClientRect();
    if (box.top < 0 || box.bottom > innerHeight) first.scrollIntoView({ block: "center" });
    const back = seeThrough(rolls.map((r) => r.el));
    const lead = back ? dur("--dur-slow") : 0;
    const drop = (r) => { delete r.el.dataset.rolling; rolls = rolls.filter((x) => x !== r); };
    const land = (r) => { if (r.t0 && r.put !== null && r.el.value === r.put) r.el.value = String(r.now); drop(r); };
    const touched = (e) => rolls.filter((r) => r.el === e.target).forEach(land);
    const on = ["pointerdown", "focusin"];
    on.forEach((k) => document.addEventListener(k, touched, true));
    let since = 0;
    const step = (t) => {
      since = since || t;
      for (const r of [...rolls]) {
        const { el } = r;
        if (!el.isConnected) { drop(r); continue; }
        if (!r.t0) {
          if (holds(el, r.was)) { if (t - since > WAIT_MS) drop(r); continue; }
          if (!holds(el, r.now)) { drop(r); continue; }
          r.t0 = t + lead;
          el.dataset.rolling = "";
        } else if (r.put !== null && el.value !== r.put && !holds(el, r.now)) { drop(r); continue; }     // somebody else's value
        const x = Math.max(0, Math.min(1, (t - r.t0) / ROLL_MS));
        if (x === 1) { el.value = String(r.now); drop(r); continue; }
        r.put = String(Math.round(r.was + (r.now - r.was) * ease(x)));
        el.value = r.put;
      }
      if (rolls.length) requestAnimationFrame(step);
      else {
        on.forEach((k) => document.removeEventListener(k, touched, true));
        if (back) setTimeout(back, REST_MS);
      }
    };
    requestAnimationFrame(step);
  };
}

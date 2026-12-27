// Translate's lines turn over like the flaps of a departure board as they are done (PAD-2557).
//
// flaps() remembers which lines are turning and when each one starts. A batch runs down the list in the order its lines were
// done, and all of it has started by the time the next one comes. Flap draws one turn over the line's own box: the top half of
// the old words falls, the bottom half of the new ones lands. follower() keeps the line just done in view.

import { html, useMemo } from "../vendor/preact-htm.js";
import { lessMotion } from "./rowslide.js";

export const FLAP_MS = 480;      // app.css .tr-flap: twice --dur-slow
const STEP_MS = 60;              // from one line to the next ...
const BATCH_MS = 400;            // ... and the last of a batch starts no later than this (translate.py _SHOW_EVERY)

// *row* has just got its words from the translator (words typed by hand don't turn)
export const turns = (old, row) => !!(old && !old.source && row.source && row.source !== "you" && row.to && row.to !== row.en);

export function flaps(still = lessMotion) {
  const on = new Map();          // key -> when its turn starts
  return {
    // keys: the lines just done, in order
    add(keys, now) {
      if (!keys.length || still()) return;
      let at = now;
      for (const [k, t] of on) if (now >= t + FLAP_MS) on.delete(k); else at = Math.max(at, t + STEP_MS);
      at = Math.min(at, now + BATCH_MS);
      const step = Math.min(STEP_MS, (now + BATCH_MS - at) / keys.length);
      for (const k of keys) if (!on.has(k)) { on.set(k, at); at += step; }
    },
    at(key, now) {
      const t = on.get(key);
      return t !== undefined && now < t + FLAP_MS ? t : undefined;
    },
    // ms until the last one is over, 0 when none turns
    left(now) {
      let ms = 0;
      for (const t of on.values()) ms = Math.max(ms, t + FLAP_MS - now);
      return ms;
    },
  };
}

const oneLine = (s) => s.replace(/[\r\n]+/g, "");       // as a text box shows it

// from, to: the words; at: when it starts. A row that is drawn late, or again, goes on where the turn is by then.
export function Flap({ from, to, at }) {
  const delay = useMemo(() => Math.round(at - performance.now()), [at]);
  const a = oneLine(from), b = oneLine(to);
  return html`<span class="tr-flap" aria-hidden="true" style=${`--flap:${delay}ms`}>
    <i class="up">${b}</i><i class="low was">${a}</i><i class="up was falls">${a}</i><i class="low lands">${b}</i></span>`;
}

// The list scrolls along with the work, until the user takes it over (stop), and goes back to where it was when it ends.
export function follower(still = lessMotion) {
  let el = null, home = 0, y = 0, goal = 0, frame = 0, timer = 0, last = 0;
  const glide = (now) => {
    const near = 1 - Math.exp(-Math.min(64, Math.max(0, now - last)) / 130);
    last = now;
    y += (goal - y) * near;
    const there = Math.abs(goal - y) < 0.5;
    el.scrollTop = y = there ? goal : y;
    frame = there ? 0 : requestAnimationFrame(glide);
  };
  const go = (to) => {
    goal = Math.max(0, Math.min(to, el.scrollHeight - el.clientHeight));
    if (frame || Math.abs(goal - el.scrollTop) < 1) return;
    y = el.scrollTop;
    last = performance.now();
    frame = requestAnimationFrame(glide);
  };
  const stop = () => {
    cancelAnimationFrame(frame);
    clearTimeout(timer);
    el = null;
    frame = timer = 0;
  };
  return {
    stop,
    start(box) {
      const back = el && el === box ? home : null;          // nobody touched the list since the last run
      stop();
      if (!box || still()) return;
      el = box;
      home = back === null ? box.scrollTop : back;
    },
    // -> where the top of the view is going, or null when the list is left alone
    to(top) {
      if (!el) return null;
      go(top);
      return goal;
    },
    end(ms) {
      if (!el || timer) return;
      timer = setTimeout(() => {
        const far = el.clientHeight;
        if (Math.abs(el.scrollTop - home) > far) {          // only the last stretch of a long way is worth watching
          cancelAnimationFrame(frame);
          frame = 0;
          el.scrollTop = home + Math.sign(el.scrollTop - home) * far;
        }
        go(home);
        timer = 0;
      }, ms);
    },
  };
}

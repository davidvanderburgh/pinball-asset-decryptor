// PAD-2301: a finished run's message, formed from dots like a pinball
// machine's dot-matrix display.  Only for the few real milestones (an Extract,
// a Build, a card written, a build sent to the machine): the status bar and
// the finish dialog show it.  Next to those: the year on the machine
// (playstats_year.js) and the choice a Twitch vote picked (twitch.js).
//
// The canvas is decoration: the same news stands beside it as text, so it is
// hidden from screen readers.

import { html, useEffect, useRef } from "./ui.js";
import { t } from "./i18n.js";
import { GLYPHS, REVEAL, layout, litAt, missing, pitchFor } from "./dots.js";

export { GLYPHS, REVEAL, layout, litAt, missing, pitchFor };

export const HOLD = 2500;                 // how long the formed message stays
export const AGAIN = 3500;                // ...and how much longer before it forms again, with nobody there

const PITCHES = [5, 4, 3, 2];

// Calls fn once, when someone is at the app: a key, a click, the wheel, the
// window picked, or the pointer really moved (a browser also says "moved" when
// the page changes under a still one).  Returns the way to stop listening.
function whenSomeoneIsThere(fn) {
  const kinds = ["keydown", "pointerdown", "wheel", "focus", "pointermove"];
  let at = null;
  const on = (e) => {
    if (e.type === "pointermove") {
      const here = e.screenX + "," + e.screenY;
      if (at === null || at === here) { at = here; return; }
    }
    off();
    fn();
  };
  const off = () => kinds.forEach((k) => window.removeEventListener(k, on));
  kinds.forEach((k) => window.addEventListener(k, on, { passive: true }));
  return off;
}

// Fills the width it is given (the CSS sets the height).  A long run often ends
// with nobody watching, so the message forms again every few seconds until
// someone is there; it then forms once more for them.  After that onDone runs;
// without it the message stays lit.  A message that
// cannot be shown (no room, a letter with no dots) is over at once.  pitches: the
// dot sizes to pick from, the biggest first.
export function DmdReveal({ text, onDone = null, cls = "", pitches = PITCHES }) {
  const box = useRef(null), canvas = useRef(null), done = useRef(onDone);
  done.current = onDone;
  useEffect(() => {
    const el = box.current, cv = canvas.current;
    const words = t(text);
    const ctx = cv && cv.getContext("2d");
    const over = () => { if (done.current) done.current(); };
    const grid = layout(words);
    if (!ctx || missing(words).length) { el.style.display = "none"; over(); return undefined; }
    const still = !!(window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches);
    const lit = new Map(grid.dots.map(([x, y]) => [x + "," + y, still ? 0 : litAt(x, y, grid.cols)]));
    let raf = 0, timer = 0, start = 0, age = 0, seen = false, waiting = false;

    const draw = () => {
      const w = el.clientWidth, h = el.clientHeight;
      const pitch = pitchFor(grid, w, h, pitches);
      if (!pitch) return false;
      // whole screen pixels to a dot, at the screen's scale and the app's own zoom
      const scale = (window.devicePixelRatio || 1) * (Number(document.documentElement.style.zoom) || 1);
      const W = Math.round(w * scale), H = Math.round(h * scale);
      if (cv.width !== W || cv.height !== H) { cv.width = W; cv.height = H; }
      const p = Math.max(2, Math.floor(pitch * scale));
      const cols = Math.floor(W / p), rows = Math.floor(H / p);
      const ox = Math.floor((W - cols * p) / 2), oy = Math.floor((H - rows * p) / 2);
      const x0 = done.current ? 1 : Math.floor((cols - grid.cols) / 2);      // a dialog's is centered
      const y0 = Math.floor((rows - grid.rows) / 2);
      const css = getComputedStyle(el);
      const off = css.getPropertyValue("--dmd-off"), on = css.getPropertyValue("--dmd-on");
      const dot = (x, y) => {
        if (p < 5) { ctx.fillRect(ox + x * p, oy + y * p, p - 1, p - 1); return; }
        ctx.beginPath();
        ctx.arc(ox + (x + 0.5) * p, oy + (y + 0.5) * p, p * 0.42, 0, 7);
        ctx.fill();
      };
      ctx.clearRect(0, 0, W, H);
      ctx.fillStyle = off;
      for (let y = 0; y < rows; y++) for (let x = 0; x < cols; x++) dot(x, y);
      ctx.fillStyle = on;
      for (const [x, y] of grid.dots) if (lit.get(x + "," + y) <= age) dot(x0 + x, y0 + y);
      return true;
    };

    const frame = (now) => {
      start = start || now;                 // a hidden window starts it when it is next seen
      age = Math.max(age, now - start);
      if (!draw()) { el.style.display = "none"; over(); return; }
      if (age < REVEAL) raf = requestAnimationFrame(frame);
      else timer = setTimeout(held, HOLD);
    };
    const play = () => {
      clearTimeout(timer);
      waiting = false; start = 0; age = still ? REVEAL : 0;
      raf = requestAnimationFrame(frame);
    };
    const held = () => {
      if (seen) { over(); return; }
      waiting = true;
      if (!still) timer = setTimeout(play, AGAIN);
    };
    const unwatch = whenSomeoneIsThere(() => { seen = true; if (waiting) play(); });
    play();
    const ro = window.ResizeObserver ? new ResizeObserver(() => { if (start) draw(); }) : null;
    if (ro) ro.observe(el);
    return () => { unwatch(); cancelAnimationFrame(raf); clearTimeout(timer); if (ro) ro.disconnect(); };
  }, [text]);
  return html`<div class=${"dmd " + cls} ref=${box} aria-hidden="true"><canvas ref=${canvas}></canvas></div>`;
}

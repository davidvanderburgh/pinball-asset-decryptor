// PAD-2301: a finished run's message, formed from dots like a pinball
// machine's dot-matrix display.  Only for the few real milestones (an Extract,
// a Build, a card written, a build sent to the machine): the status bar and
// the finish dialog show it, nothing else should.
//
// The canvas is decoration: the same news stands beside it as text, so it is
// hidden from screen readers.

import { html, useEffect, useRef } from "./ui.js";
import { t } from "./i18n.js";

const CELL = 5, TALL = 7;                 // a letter's dots; one column between letters
const SWEEP = 550, SCATTER = 350;         // ms: left to right, and how far a dot strays from it
export const REVEAL = SWEEP + SCATTER;
export const HOLD = 2500;                 // how long the formed message stays
export const AGAIN = 3500;                // ...and how much longer before it forms again, with nobody there

// a letter's seven rows, two hex digits a row, the leftmost dot is 0x10
export const GLYPHS = {
  A: "0e11111f111111", B: "1e11111e11111e", C: "0e11101010110e", D: "1e11111111111e",
  E: "1f10101e10101f", F: "1f10101e101010", G: "0e11101711110f", H: "1111111f111111",
  I: "0e04040404040e", J: "0702020202120c", K: "11121418141211", L: "1010101010101f",
  M: "111b1515111111", N: "11191915131311", O: "0e11111111110e", P: "1e11111e101010",
  Q: "0e11111115120d", R: "1e11111e141211", S: "0f10100e01011e", T: "1f040404040404",
  U: "1111111111110e", V: "11111111110a04", W: "1111111515150a", X: "11110a040a1111",
  Y: "1111110a040404", Z: "1f01020408101f",
  0: "0e11131519110e", 1: "040c040404040e", 2: "0e11010204081f", 3: "1f02040201110e",
  4: "02060a121f0202", 5: "1f101e0101110e", 6: "0608101e11110e", 7: "1f010204080808",
  8: "0e11110e11110e", 9: "0e11110f01020c",
  " ": "00000000000000", ".": "00000000000c0c", ",": "000000000c0408", "!": "04040404040004",
  "-": "0000001f000000", ":": "000c0c000c0c00", "'": "0c040800000000", "?": "0e110102040004",
  "/": "00010204081000",
};
// the two rows over an accented capital, by its combining mark
const MARKS = { "\u0300": [8, 4], "\u0301": [2, 4], "\u0302": [4, 10], "\u0303": [13, 22], "\u0308": [10, 0] };
const ABOVE = 3;                          // an accent's two rows and the gap under it

function letters(text) {
  const out = [];
  for (const ch of String(text || "").toUpperCase().normalize("NFD").replace(/\u2019/g, "'")) {
    if (/\p{M}/u.test(ch) && out.length) out[out.length - 1].marks.push(ch);
    else out.push({ ch, marks: [] });
  }
  return out;
}

// what the display has no dots for; a message with any stays plain text
export function missing(text) {
  const out = new Set();
  for (const { ch, marks } of letters(text)) {
    if (!GLYPHS[ch]) out.add(ch);
    for (const m of marks) if (!MARKS[m]) out.add(ch + m);
  }
  return [...out];
}

// {cols, rows, dots: [[x, y]...]}: rows is 7, or 10 with an accent in it
export function layout(text) {
  const ls = letters(text);
  const top = ls.some((l) => l.marks.length) ? ABOVE : 0;
  const dots = [];
  const row = (bits, x0, y) => { for (let x = 0; x < CELL; x++) if (bits & (16 >> x)) dots.push([x0 + x, y]); };
  ls.forEach(({ ch, marks }, i) => {
    const x0 = i * (CELL + 1);
    const g = GLYPHS[ch] || GLYPHS["?"];
    for (let y = 0; y < TALL; y++) row(parseInt(g.substr(y * 2, 2), 16), x0, top + y);
    for (const m of marks) (MARKS[m] || []).forEach((bits, y) => row(bits, x0, y));
  });
  return { cols: Math.max(0, ls.length * (CELL + 1) - 1), rows: top + TALL, dots };
}

// when a dot lights, in ms: a sweep from the left with each dot a little off
// it, always the same way
export function litAt(x, y, cols) {
  const h = Math.sin(x * 127.1 + y * 311.7) * 43758.5453;
  return (x / Math.max(1, cols)) * SWEEP + (h - Math.floor(h)) * SCATTER;
}

// the biggest dots that let the message fit, 0 when none do
export function pitchFor(grid, width, height, pitches) {
  return pitches.find((p) => (grid.cols + 2) * p <= width && grid.rows * p <= height) || 0;
}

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
// cannot be shown (no room, a letter with no dots) is over at once.
export function DmdReveal({ text, onDone = null, cls = "" }) {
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
      const pitch = pitchFor(grid, w, h, PITCHES);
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

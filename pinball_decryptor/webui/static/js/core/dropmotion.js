// What a file dragged in from the desktop looks like on its way (PAD-2297), for every tab: the places that take it lift
// while it is over the window, the dropped file flies to its row, and the row gets one amber sweep once its replacement
// is set. Nothing here decides what a drop does (see armDrop in ui.js), and all of it stands still under
// prefers-reduced-motion.

import { useRef, useState } from "../vendor/preact-htm.js";

const STILL_MS = 700;      // dragover comes at least every 350 ms while a file is over the window, moving or not
const HELD_MS = 3000;      // a dropped file nobody claimed fades away
export const SWEEP_MS = 800;   // app.css row-sweep runs a little shorter

const still = () => typeof matchMedia === "function" && matchMedia("(prefers-reduced-motion: reduce)").matches;
const zoom = () => Number(document.documentElement.style.zoom) || 1;

// ---- the lift: <html data-files="page">, or "dialog" while a dialog covers the page (only its own places lift then)
let overTimer = 0;
export function filesOver(on, after = STILL_MS) {
  clearTimeout(overTimer);
  const root = document.documentElement;
  if (!on) { delete root.dataset.files; return; }
  const where = document.querySelector(".scrim") ? "dialog" : "page";
  if (root.dataset.files !== where) root.dataset.files = where;
  overTimer = setTimeout(() => filesOver(false), after);
}

// ---- the flight
let held = null;           // the dropped file, waiting where it was let go: {el, x, y, w, h, timer}

function drop(g, ms = 160) {
  const gone = g.el.animate([{ opacity: 1 }, { opacity: 0 }], { duration: ms, fill: "forwards" });
  gone.onfinish = gone.oncancel = () => g.el.remove();
}

export function holdFile(x, y, name) {
  letGo();
  if (still() || !name || !Element.prototype.animate) return;
  const el = document.createElement("div");
  el.className = "drop-ghost notr";
  el.setAttribute("aria-hidden", "true");
  el.textContent = name;
  document.body.appendChild(el);
  const z = zoom();
  const g = { el, w: el.offsetWidth, h: el.offsetHeight };
  g.x = x / z - Math.min(24, g.w / 2);
  g.y = y / z - g.h / 2;
  el.style.transform = `translate(${g.x}px,${g.y}px)`;
  g.timer = setTimeout(letGo, HELD_MS);
  held = g;
}

// A picture instead of a name (PAD-2727): *canvas*, where it was seen on the page (*rect*). Its flight starts at once, so
// it waits for nothing.
export function holdPicture(rect, canvas) {
  letGo();
  if (still() || !rect || !canvas || !Element.prototype.animate) return;
  const z = zoom(), g = { el: canvas, x: rect.left / z, y: rect.top / z, w: rect.width / z, h: rect.height / z, pic: true };
  canvas.className = "drop-ghost pic notr";
  canvas.setAttribute("aria-hidden", "true");
  canvas.style.width = `${g.w}px`;
  canvas.style.height = `${g.h}px`;
  canvas.style.transform = `translate(${g.x}px,${g.y}px)`;
  document.body.appendChild(canvas);
  g.timer = setTimeout(letGo, HELD_MS);
  held = g;
}

export function letGo() {
  const g = held;
  held = null;
  if (g) { clearTimeout(g.timer); drop(g); }
}

export const fileHeld = () => !!held;

// how long a flight of so many pixels takes, and the points it passes: up a little, then down onto its place
export function flightPath(x0, y0, x1, y1) {
  const far = Math.hypot(x1 - x0, y1 - y0);
  return { ms: Math.round(Math.min(520, 280 + far * 0.3)),
           mid: [x0 + (x1 - x0) * 0.5, y0 + (y1 - y0) * 0.5 - Math.min(36, 10 + far * 0.08)] };
}

// Fly the held file to a box on the page (getBoundingClientRect's); the promise ends when it has landed.
export function flyTo(rect) {
  const g = held;
  if (!g) return Promise.resolve();
  if (!rect) { letGo(); return Promise.resolve(); }
  held = null;
  clearTimeout(g.timer);
  const z = zoom();
  if (g.pic) return flyPicture(g, rect.left / z, rect.top / z, rect.height / z / g.h);
  const x1 = rect.left / z, y1 = (rect.top + rect.height / 2) / z - g.h / 2;
  const { ms, mid } = flightPath(g.x, g.y, x1, y1);
  const at = (x, y, s) => `translate(${x}px,${y}px) scale(${s})`;
  const fly = g.el.animate([
    { transform: at(g.x, g.y, 1), opacity: 1, easing: "ease-out" },
    { transform: at(mid[0], mid[1], 1.05), opacity: 1, offset: 0.45, easing: "ease-in" },
    { transform: at(x1, y1, 0.94), opacity: 1, offset: 0.9 },
    { transform: at(x1, y1, 0.9), opacity: 0 },
  ], { duration: ms, fill: "forwards" });
  return new Promise((done) => { fly.onfinish = fly.oncancel = () => { g.el.remove(); done(); }; });
}

// a picture shrinks to the height of its row on the way
function flyPicture(g, x1, y1, small) {
  const { ms, mid } = flightPath(g.x, g.y, x1, y1);
  const at = (x, y, s) => `translate(${x}px,${y}px) scale(${s})`;
  const fly = g.el.animate([
    { transform: at(g.x, g.y, 1), opacity: 1, easing: "ease-in-out" },
    { transform: at(mid[0], mid[1], (1 + small) / 2), opacity: 1, offset: 0.5, easing: "ease-in-out" },
    { transform: at(x1, y1, small), opacity: 1, offset: 0.9 },
    { transform: at(x1, y1, small), opacity: 0 },
  ], { duration: Math.round(ms * 1.5), fill: "forwards" });
  return new Promise((done) => { fly.onfinish = fly.oncancel = () => { g.el.remove(); done(); }; });
}

// ---- the row it lands on
// Where row *id* shows its replacement; a row scrolled out of view answers with the edge of the list nearest to it.
function rowBox(scroller, id, col) {
  const row = scroller && scroller.querySelector(`[data-rk="${CSS.escape(String(id))}"]`);
  if (!row) return null;
  const c = (row.children[col] || row).getBoundingClientRect(), s = scroller.getBoundingClientRect();
  const top = Math.max(s.top, Math.min(s.bottom - c.height, c.top));
  return { left: Math.max(s.left, Math.min(s.right - 60, c.left)), top, height: c.height };
}

// A list whose rows take a replacement: const landing = useLanding(), <Table landing=${landing}> and
// landing.land(row's key, call("audio.choose", ...)) wherever a replacement is picked. A file dropped for it flies to
// the row, and once the call has answered that the replacement is set, the row is swept.
export function useLanding() {
  const list = useRef(null);         // {scroller: its ref, col}: the Table fills it in
  const timer = useRef(0);
  const [row, setRow] = useState(null);
  const land = async (id, answer) => {
    const at = list.current;
    const [ok] = await Promise.all([answer, flyTo(at && rowBox(at.scroller.current, id, at.col))]);
    if (ok) {
      clearTimeout(timer.current);
      setRow(null);                  // the same row again starts its sweep over
      requestAnimationFrame(() => {
        setRow(id);
        timer.current = setTimeout(() => setRow(null), SWEEP_MS);
      });
    }
    return ok;
  };
  return { list, row, land };
}

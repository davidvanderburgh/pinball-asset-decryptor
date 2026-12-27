// The screensaver (PAD-2541): a made-up table playing itself over the whole app once nobody has touched it for ten
// minutes, for those who turned it on. Any key, click, wheel or real mouse move brings the app back, and that press does nothing else.
import { state } from "../core/store.js";
import { menuOpen } from "../core/ui.js";
import { OVERLAYS, wantsStill } from "../core/motion.js";
import { due, occupied } from "./idle.js";
import { openField } from "./field.js";
import { styles } from "./styles.js";

const LOOK = 30 * 1000, GRACE = 1200, NUDGE = 4;
const WAKE = ["keydown", "pointerdown", "mousedown", "wheel", "touchstart"];
const AFTER = ["click", "dblclick", "contextmenu", "mouseup", "pointerup", "keyup", "keypress"];

const page = () => ({
  menu: menuOpen(), overlay: !!document.querySelector(OVERLAYS), hidden: document.hidden,
  playing: [...document.querySelectorAll("video, audio")].some((m) => !m.paused && !m.ended),
  still: wantsStill(navigator, location.search) || matchMedia("(prefers-reduced-motion: reduce)").matches,
});
const allowed = () => (state.shellx || {}).screensaver === true;

let last = 0, timer = 0, shown = null;

export function startSaver() {
  if (timer) return;
  last = Date.now();
  const touch = () => { last = Date.now(); };
  for (const type of [...WAKE, "pointermove"]) window.addEventListener(type, touch, { capture: true, passive: true });
  timer = setInterval(() => {
    if (shown) return;
    if (occupied(state, page())) { touch(); return; }      // ten minutes from when the work ended
    if (due(Date.now(), last, allowed(), false)) showSaver();
  }, LOOK);
}

export async function showSaver() {
  if (shown) return;
  const el = document.createElement("div");
  shown = el;
  el.className = "arc-saver";
  el.setAttribute("role", "img");
  el.setAttribute("aria-label", "Screensaver");
  await styles();
  document.body.appendChild(el);
  const calm = matchMedia("(prefers-reduced-motion: reduce)").matches, from = Date.now();
  const field = openField(el, { mode: "saver", calm, on: (m) => { if (m.type === "ready") el.classList.add("lit"); else if (m.type === "gone") end(); else if (m.type === "failed") { leave(); end(); } } });
  let at = null, gone = false, over = false;
  const eat = (e) => { if (e.cancelable) e.preventDefault(); e.stopImmediatePropagation(); };
  const wake = (e) => { eat(e); leave(); };
  const move = (e) => {
    e.stopImmediatePropagation();
    if (!at || Date.now() - from < GRACE) { at = [e.clientX, e.clientY]; return; }
    if (Math.hypot(e.clientX - at[0], e.clientY - at[1]) > NUDGE) leave();
  };
  const hidden = () => { if (document.hidden) leave(); };
  const hold = { capture: true, passive: false };
  // work that starts, or a dialog that opens, comes first
  const watch = setInterval(() => { const p = page(); if (occupied(state, { ...p, still: false, playing: false })) leave(); }, 500);
  for (const type of WAKE) window.addEventListener(type, wake, hold);
  for (const type of AFTER) window.addEventListener(type, eat, hold);
  window.addEventListener("pointermove", move, true);
  document.addEventListener("visibilitychange", hidden);
  function leave() {
    if (gone) return;
    gone = true;
    last = Date.now();
    clearInterval(watch);
    for (const type of WAKE) window.removeEventListener(type, wake, hold);
    window.removeEventListener("pointermove", move, true);
    document.removeEventListener("visibilitychange", hidden);
    // the picture opens up from the ball onto the app, which can be used at once
    if (calm || document.hidden || !el.classList.contains("lit")) end();
    else { el.classList.add("out"); field.send({ type: "leave" }); setTimeout(end, 1500); }
    // the rest of the same press (its release, its click) belongs to it too
    setTimeout(() => { for (const type of AFTER) window.removeEventListener(type, eat, hold); }, 350);
  }
  function end() {
    if (over) return;
    over = true;
    field.close();
    el.remove();
    shown = null;
  }
}

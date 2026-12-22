// A thumbnail grows into the preview it opens, and a machine's card into its page (PAD-2295): the View Transitions
// API, in one place. An engine without it, a system asking for less motion, a test or a capture gets the plain cut.
//
// The page is FROZEN from startViewTransition until its callback returns, so a transition starts only once what it
// opens is ready to be drawn (the picture's answer is in, the state patch has arrived), never around a call to Python.
// The change itself runs exactly once whatever happens to the animation.

import { holdPatch } from "./store.js";

const NAME = "pad-morph";        // css/app.css styles the group of this name
const ORIGIN_MS = 1500;          // a picture slower than this just appears
const WAIT_MS = 150;             // the most the page is held for the destination and its picture

export function motionOff() {
  try {
    return typeof document.startViewTransition !== "function" || !!navigator.webdriver
      || new URLSearchParams(location.search).has("settle")
      || window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  } catch (e) { return true; }
}

const sleep = (ms) => new Promise((ok) => setTimeout(ok, ms));

function onScreen(el) {
  if (!el || !el.isConnected) return false;
  if (el.tagName === "IMG" && !(el.complete && el.naturalWidth)) return false;
  const r = el.getBoundingClientRect();
  return r.width > 0 && r.height > 0 && r.bottom > 0 && r.right > 0 && r.top < window.innerHeight && r.left < window.innerWidth;
}

let running = null;              // the one under way: {done, land}

// from: the element clicked. to(late): the element it becomes, null while it is not there yet (late: the last ask). change(): opens it.
// page: the rest of the window changes too, so it cross-fades (a picture leaves the rest of the page live).
export function morph({ from, to, change, page = false }) {
  if (running) running.land();
  let done = false;
  const once = () => { if (!done) { done = true; change(); } };
  if (motionOff() || !onScreen(from)) { once(); return; }
  const root = document.documentElement;
  const named = [];
  const name = (el) => { el.style.viewTransitionName = NAME; named.push(el); };
  const clear = () => { for (const el of named.splice(0)) el.style.viewTransitionName = ""; };
  let t = null, over = false;
  const me = {
    get done() { return done; },
    land() { end(); once(); if (t) t.skipTransition(); },
  };
  const end = () => {
    if (over) return;
    over = true;
    clear();
    root.classList.remove("morphing", "morph-page");
    if (running === me) running = null;
  };
  name(from);
  root.classList.add("morphing");      // motion.js: nothing else fades in or out meanwhile
  if (page) root.classList.add("morph-page");
  running = me;
  try {
    t = document.startViewTransition(async () => {
      clear();
      once();
      if (over) return;
      const until = performance.now() + WAIT_MS;
      let el = null;
      do {
        await sleep(0);          // no frames are drawn in here, so no requestAnimationFrame
        el = to();
      } while (!el && performance.now() < until);
      el = el || to(true);       // out of time: what is there will do
      if (el && el.decode) await Promise.race([el.decode().catch(() => {}), sleep(WAIT_MS)]);
      if (over) return;
      if (onScreen(el)) name(el);
      else t.skipTransition();
    });
  } catch (e) { end(); once(); return; }
  t.ready.catch(() => {});       // skipped: the change has landed all the same
  t.updateCallbackDone.catch((e) => console.error(e));
  t.finished.then(end, end);
}

// ---- a preview that is drawn later than the click ----------------------------------------------------------------
const origins = new Map();

// A click on a list's thumbnail. ev: only a plain pointer click counts; arrows and Shift / Ctrl picks walk a list, and
// those stay instant.
export function growFrom(key, el, ev) {
  origins.delete(key);
  if (!el || !ev || ev.type !== "click" || !ev.detail || ev.shiftKey || ev.ctrlKey || ev.metaKey || motionOff()) return;
  origins.set(key, { el, src: el.currentSrc, at: performance.now() });
}

// Its preview is ready: grown out of the thumbnail when one was just clicked, else simply shown.
export function arrive(key, to, change) {
  const o = origins.get(key);
  origins.delete(key);
  // a list that scrolled gives the row's picture to another row: its address says so
  if (o && performance.now() - o.at < ORIGIN_MS && o.el.currentSrc === o.src) { morph({ from: o.el, to, change }); return; }
  if (running && !running.done) running.land();       // an older change never lands after this one
  change();
}

// ---- a page Python opens -----------------------------------------------------------------------------------------
// Call it just before asking Python. test(event, state): the patch that opens the page.
// ready(event): for a page that comes in several patches, the one that fills it; the card stays lit until then.
export function growPage(from, test, ready = null) {
  if (!from || motionOff()) return;
  const to = (late) => {
    const el = document.querySelector("main.main");
    return el && (late || !el.querySelector("[data-tab-loading]")) ? el : null;
  };
  holdPatch((e, st) => {
    const hit = test(e, st);
    if (hit && ready) from.classList.add("morph-wait");
    return hit;
  }, (release) => {
    from.classList.remove("morph-wait");
    morph({ from, to, change: release, page: true });
  }, ready);
}

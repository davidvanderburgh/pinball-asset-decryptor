// The starting screen's playfield (PAD-2541). index.html loads this beside the app and never waits for it, and it asks
// for nothing more until the app's own code is in. Then a worker makes the table and plays it while the page waits for
// the app. Its first picture covers the plain ball that index.html shows until then. core/pageboot.js ends it with the
// starting screen. Anybody can take the flippers: then the table stays a moment after the app is ready, so it isn't
// pulled away in the middle of a shot. Left alone it never keeps the app waiting.
import { dismissPageBoot } from "../core/pageboot.js";

const STAY = 3000;                          // ms after the last key or click that a table somebody plays stays up
const el = document.getElementById("page-boot");
const q = new URLSearchParams(location.search);
// captures and tests take the starting screen away at once, so there is nothing to make one for (see core/motion.js)
const skip = ((navigator.webdriver || q.has("settle")) && q.get("motion") !== "1") || document.documentElement.classList.contains("pb-classic");
const gone = () => !el || !el.isConnected || !!el.dataset.out;
// the app's language isn't loaded yet, so the displays' few words are here (core/i18n.js keeps the language's code)
const WORDS = {
  en: { loading: "LOADING", ready: "READY", hint: ["ARROWS", "PLAY"], style: ["S KEY", "STYLE"], open: ["ENTER", "OPENS"] },
  de: { loading: "LADEN", ready: "BEREIT", hint: ["PFEILE", "SPIELEN"], style: ["TASTE S", "STIL"], open: ["ENTER", "WEITER"] },
  es: { loading: "CARGANDO", ready: "LISTO", hint: ["FLECHAS", "JUGAR"], style: ["TECLA S", "ESTILO"], open: ["ENTER", "ABRIR"] },
  fr: { loading: "CHARGEMENT", ready: "PRET", hint: ["FLECHES", "JOUER"], style: ["TOUCHE S", "STYLE"], open: ["ENTREE", "OUVRIR"] },
};
const words = () => { try { return WORDS[localStorage.getItem("pad.lang")] || WORDS.en; } catch (e) { return WORDS.en; } };

async function begin() {
  if (gone()) return;
  const { openField, KEYS, PLUNGE, nextLook } = await import("./field.js");
  if (gone()) return;
  const calm = matchMedia("(prefers-reduced-motion: reduce)").matches;
  let made;
  const field = openField(el, {
    mode: "loading", calm, seed: Number(q.get("table")) || 0, words: words(),
    on: (m) => {
      if (m.type === "ready") { made = m.made; el.classList.add("lit"); performance.mark("pad-playfield"); }
      else if (m.type === "failed") el.endField();       // the plain ball stays
    },
  });
  if (!field) return;
  let last = 0, presses = 0, timer = 0;
  const held = new Set();
  const send = (code, on) => {
    if (code in KEYS) field.send({ type: "flip", side: KEYS[code], on });
    else if (PLUNGE.includes(code)) field.send({ type: "plunger", on });
    else if (on) field.send({ type: "look", look: nextLook(made) });
  };
  const press = (code, on) => {
    last = performance.now();
    if (on === held.has(code)) return;                   // a held key repeats
    if (on) { held.add(code); presses += 1; } else held.delete(code);
    send(code, on);
  };
  const leave = () => { el.hold = null; dismissPageBoot(); };
  const eat = (e) => { e.preventDefault(); e.stopImmediatePropagation(); };
  const key = (e) => {
    if (gone() || e.ctrlKey || e.metaKey || e.altKey) return;
    const on = e.type === "keydown";
    if (timer && on && (e.key === "Enter" || e.key === "Escape")) { eat(e); leave(); return; }
    if (!(e.code in KEYS) && !PLUNGE.includes(e.code) && e.code !== "KeyS") return;
    eat(e); press(e.code, on);
  };
  // a mouse or a finger: the flipper on that side, and the plunger when a ball waits
  const point = (e) => { if (!gone()) { press(e.clientX < innerWidth / 2 ? "ArrowLeft" : "ArrowRight", true); press("Space", true); presses -= 1; } };
  const free = () => { for (const code of [...held]) { held.delete(code); send(code, false); } };
  const lift = () => { if (held.size) { last = performance.now(); free(); } };
  const on = calm ? [] : [[window, "keydown", key], [window, "keyup", key], [window, "blur", free], [el, "pointerdown", point], [window, "pointerup", lift], [window, "pointercancel", lift]];
  for (const [to, type, fn] of on) to.addEventListener(type, fn, true);
  // the app is ready: core/pageboot.js asks whether somebody is in the middle of playing (one stray key isn't)
  const busy = () => presses > 1 && (held.size > 0 || performance.now() - last < STAY);
  el.hold = () => {
    if (!timer && busy()) { field.send({ type: "loaded" }); timer = setInterval(() => { if (!busy()) leave(); }, 100); }
    return !!timer;
  };
  el.endField = () => {
    clearInterval(timer); el.hold = el.endField = null;
    for (const [to, type, fn] of on) to.removeEventListener(type, fn, true);
    field.close();
  };
}

if (!skip && !gone()) {
  const [nav] = performance.getEntriesByType("navigation");
  const late = document.readyState === "complete" || (nav && nav.domContentLoadedEventStart > 0);
  const go = () => begin().catch(() => { /* the plain ball stays */ });
  if (late) go(); else document.addEventListener("DOMContentLoaded", go, { once: true });
}

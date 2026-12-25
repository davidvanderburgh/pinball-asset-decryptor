// Light and dark (PAD-2471): one place puts the theme on the page, and a change of it cross-fades.
//
// The fade is the browser's own (startViewTransition): a picture of the page as it was fades over the page as it is, which
// takes pictures and canvases along and costs the same however much is on the page.

import { still, morphing } from "./motion.js";

let shown = null;                // "light" | "dark": what the page shows, or is on its way to
let asked = "dark";
let fades = 0;

const osLight = () => window.matchMedia("(prefers-color-scheme: light)");

export function lookOf(theme, light) {
  return theme === "system" ? (light ? "light" : "dark") : theme === "light" ? "light" : "dark";
}

function put() { document.documentElement.classList.toggle("light", shown === "light"); }

function fade() {
  const root = document.documentElement, mine = ++fades;
  const over = () => { if (mine === fades) root.classList.remove("theme-fade"); };
  root.classList.add("theme-fade");
  try {
    const t = document.startViewTransition(put);
    t.ready.catch(() => { /* skipped: the theme changes all the same */ });
    t.updateCallbackDone.catch(put);
    t.finished.then(over, over);
  } catch (e) { over(); put(); }
}

export function applyTheme(theme) {
  asked = theme || "dark";
  const look = lookOf(asked, osLight().matches), first = shown === null;
  if (look === shown) return;
  shown = look;
  if (first || !document.startViewTransition || still() || morphing() || document.hidden) put();
  else fade();
}

// "Like the computer": the app follows when the computer changes
if (typeof window !== "undefined" && window.matchMedia) {
  osLight().addEventListener("change", () => { if (shown !== null && asked === "system") applyTheme("system"); });
}

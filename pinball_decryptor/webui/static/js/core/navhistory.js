// Simon (2026-12-04): "is it possible in PAD generally to have forward and back mouse buttons work?" - the tabs (and
// Play options' pages) visited, as a browser's history: the mouse's back / forward buttons (and Alt+Left / Alt+Right)
// step through it. Only tabs and Play options pages: not scroll places, selections or dialogs - while a dialog is open
// the buttons do nothing. The buttons' own browser "back" is always stopped, so they can never take the page away.
import { useEffect } from "./ui.js";
import { call } from "./rpc.js";

const MAX = 50;                 // places kept
const SETTLE_MS = 200;          // a jump to a Play options page sets the tab, then the page: record where it settles

const hist = { list: [], at: -1, moving: null };
const same = (a, b) => !!(a && b && a.tab === b.tab && a.sub === b.sub);

/** The place now: the tab, and for Play options its page ("" its own page). */
export function place(tab, sub) {
  return { tab, sub: tab === "playopts" ? (sub || "") : "" };
}

/** Record a place the page has settled on (the shell calls it; tests drive it directly). */
export function record(here) {
  if (!here || !here.tab) return;
  if (hist.moving) {
    const was = hist.moving;
    hist.moving = null;
    if (same(was, here)) return;                    // the step back / forward itself
  }
  if (same(hist.list[hist.at], here)) return;
  hist.list = hist.list.slice(0, hist.at + 1);      // a new place drops the forward ones, as a browser does
  hist.list.push(here);
  if (hist.list.length > MAX) hist.list.shift();
  hist.at = hist.list.length - 1;
}

/** Step back (-1) or forward (+1); false when there is nowhere to go or a dialog is open. */
export function step(d) {
  if (document.querySelector(".scrim")) return false;
  const i = hist.at + d;
  if (i < 0 || i >= hist.list.length) return false;
  hist.at = i;
  const to = hist.list[i];
  hist.moving = to;
  if (to.tab === "playopts") call("playopts.open_sub", to.sub);
  else call("ui.select_tab", to.tab);
  return true;
}

export function historyNow() {
  return { list: hist.list.map((p) => ({ ...p })), at: hist.at };
}

/** The shell's hook: records each place it settles on and listens for the buttons and keys. */
export function useNavHistory(tab, sub) {
  useEffect(() => {
    if (!tab) return undefined;
    const t = setTimeout(() => record(place(tab, sub)), SETTLE_MS);
    return () => clearTimeout(t);
  }, [tab, sub]);
  useEffect(() => {
    // mouse button 3 = back, 4 = forward; the browser's own back is stopped on press and release alike
    const btn = (e) => (e.button === 3 ? -1 : e.button === 4 ? 1 : 0);
    const down = (e) => { if (btn(e)) e.preventDefault(); };
    const up = (e) => { const d = btn(e); if (!d) return; e.preventDefault(); step(d); };
    const key = (e) => {
      if (!e.altKey || e.ctrlKey || e.shiftKey || e.metaKey) return;
      const d = e.key === "ArrowLeft" ? -1 : e.key === "ArrowRight" ? 1 : 0;
      if (!d) return;
      e.preventDefault();
      step(d);
    };
    window.addEventListener("mousedown", down, true);
    window.addEventListener("mouseup", up, true);
    window.addEventListener("auxclick", down, true);
    window.addEventListener("keydown", key);
    return () => {
      window.removeEventListener("mousedown", down, true);
      window.removeEventListener("mouseup", up, true);
      window.removeEventListener("auxclick", down, true);
      window.removeEventListener("keydown", key);
    };
  }, []);
}

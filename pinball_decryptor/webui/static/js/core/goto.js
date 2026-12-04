// Simon (2026-12-04): "On each setting we need one of those small shortcut icons. On mouse over - 'Take me to this
// settings tab'. On mouse click - jump to the page and on arrival flash (ideally) a red border around the section or
// checkbox area for a few seconds." - goTo opens the tab (and its sub-page), waits for the section to be drawn, scrolls
// it into view and flashes it red. A section is found by its class: the tabs mark theirs "goto-<name>".
import { call } from "./ui.js";

const WAIT_MS = 6000;           // how long a tab may take to draw the section
const FLASH_MS = 3000;          // how long the red border shows

const shown = (el) => !!(el && (el.offsetParent || el.getClientRects().length));

// where: { tab, sub, sel, also } - tab the tab's ns, sub a Play options page ("" its own page), sel the section's
// selector, also a selector to flash instead when the section is not there (a switch that shows it)
export function goTo(where) {
  if (!where || !where.tab) return;
  if (where.tab === "playopts") call("playopts.open_sub", where.sub || "");
  else call("ui.select_tab", where.tab);
  const start = Date.now();
  const look = () => {
    const el = [...document.querySelectorAll(where.sel)].find(shown);
    if (el) return flash(el);
    if (Date.now() - start < WAIT_MS) return setTimeout(look, 120);
    const alt = where.also ? [...document.querySelectorAll(where.also)].find(shown) : null;
    if (alt) flash(alt);
  };
  setTimeout(look, 150);
}

function flash(el) {
  el.scrollIntoView({ behavior: "smooth", block: "center" });
  el.classList.remove("goto-flash");
  void el.offsetWidth;                                  // restart the animation if it is still showing
  el.classList.add("goto-flash");
  setTimeout(() => el.classList.remove("goto-flash"), FLASH_MS);
}

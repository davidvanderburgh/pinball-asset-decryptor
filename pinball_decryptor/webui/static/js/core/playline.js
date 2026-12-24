// PAD-2350: a preview that plays through by itself (the Attract tab's screens, the Start menu's picks): what both need.

import { useState, useEffect } from "./ui.js";
import { still } from "./motion.js";

export const STILL_WORDS = "Play is off because this computer is set to reduce motion. The arrows still go from screen to screen.";

// Whether nothing may move, followed as it changes: the computer's setting switched on stops what plays.
export function useStill() {
  const [v, setV] = useState(still());
  useEffect(() => {
    const look = () => setV(still());
    const mq = typeof matchMedia === "function" ? matchMedia("(prefers-reduced-motion: reduce)") : null;
    if (mq && mq.addEventListener) mq.addEventListener("change", look);
    const mo = typeof MutationObserver === "function" ? new MutationObserver(look) : null;
    if (mo) mo.observe(document.documentElement, { attributes: true, attributeFilter: ["class"] });
    look();
    return () => { if (mq && mq.removeEventListener) mq.removeEventListener("change", look); if (mo) mo.disconnect(); };
  }, []);
  return v;
}

// The step *d* on from {r, n} in rounds that start over after the last.
export function beside(rounds, at, d) {
  let r = at.r, n = at.n + d;
  if (n >= rounds[r].length) { r = (r + 1) % rounds.length; n = 0; }
  if (n < 0) { r = (r - 1 + rounds.length) % rounds.length; n = rounds[r].length - 1; }
  return { r, n };
}

// The step that is up at *now*, and when it ends: each step ends its own seconds after the one before it did, so a late
// frame never adds up. A computer that slept goes on from where it was.
export function advance(rounds, at, due, now) {
  if (now - due > 2000) return { at, due: now + rounds[at.r][at.n].seconds * 1000 };
  while (now >= due) {
    at = beside(rounds, at, 1);
    due += Math.max(50, rounds[at.r][at.n].seconds * 1000);
  }
  return { at, due };
}

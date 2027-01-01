// The dock in the status bar (PAD-2765): a job that carries on when its window is closed stands there as a chip.
// Python keeps the list (webui/job_dock.py, state.dock.jobs). This file knows which of the jobs' windows are on the screen,
// folds a closed one into its chip and grows it out of the chip again; core/dockbar.js draws the chips.
//
// A job's window joins with one prop: <Modal dock="split">.
import { useEffect, useLayoutEffect, useState } from "../vendor/preact-htm.js";
import { useNs, state } from "./store.js";
import { call } from "./rpc.js";
import { dur, setFold, EASE_OUT } from "./motion.js";

export const GROW_IN = 1500;                // ms a window has to open after the click on its chip and still grow out of it

const shown = new Map();                    // key -> how many windows of it are on the screen
const looked = new Set();                   // the runs whose end somebody has seen: Python is being told
const told = new Set();                     // who wants to know when `shown` changes
let from = null;                            // the chip that was clicked: { key, rect, at }

/** The jobs to draw: those whose window is not on the screen. */
export function docked(jobs, isShown = (k) => shown.has(k), isLooked = (r) => looked.has(r)) {
  return (jobs || []).filter((j) => !isShown(j.key) && !isLooked(j.run));
}
const jobOf = (key) => ((state.dock || {}).jobs || []).find((j) => j.key === key);

function count(key, by) {
  const n = (shown.get(key) || 0) + by;
  if (n > 0) shown.set(key, n); else shown.delete(key);
  told.forEach((fn) => fn());
}

/** For the dock itself: drawn again when a window opens or closes. */
export function useDocked() {
  const jobs = useNs("dock").jobs;
  const [, again] = useState(0);
  useLayoutEffect(() => {
    const fn = () => again((n) => n + 1);
    told.add(fn);
    return () => { told.delete(fn); };
  }, []);
  return docked(jobs);
}

/** For a window (ui.js Modal): while it is there its job has no chip, and a job that has ended is done with. */
export function useDockWindow(key, box) {
  const dock = useNs("dock");
  const job = key ? (dock.jobs || []).find((j) => j.key === key) : null;
  const ended = job && job.state !== "work" ? job.run : 0;
  useLayoutEffect(() => {
    if (!key) return undefined;
    count(key, 1);
    grow(key, box.current);
    return () => count(key, -1);
  }, [key]);
  useEffect(() => {
    if (!ended || looked.has(ended)) return;
    looked.add(ended);
    call("dock.seen", key, ended);
  }, [ended]);
}

/** The window of a chip that was clicked. */
export function openChip(key, chip) {
  from = { key, rect: chip.getBoundingClientRect(), at: performance.now() };
  call("dock.open", key);
}

/** The transform that puts a window standing at `box` onto `chip` (both in screen pixels; zoom is the page's own). */
export function onto(box, chip, zoom = 1) {
  const x = (chip.left + chip.width / 2 - box.left - box.width / 2) / zoom;
  const y = (chip.top + chip.height / 2 - box.top - box.height / 2) / zoom;
  const s = Math.max(0.02, chip.width / Math.max(1, box.width));
  return `translate(${x.toFixed(1)}px, ${y.toFixed(1)}px) scale(${s.toFixed(4)})`;
}
const pageZoom = () => Number(document.documentElement.style.zoom) || 1;

function grow(key, box) {
  const at = from;
  if (!at || at.key !== key) return;
  from = null;
  const ms = box && box.animate ? dur("--dur-slow") : 0;
  if (!ms || performance.now() - at.at > GROW_IN) return;
  box.animate([{ transform: onto(box.getBoundingClientRect(), at.rect, pageZoom()), opacity: 0.2 },
    { opacity: 1, offset: 0.4 }, { transform: "none", opacity: 1 }], { duration: ms, easing: EASE_OUT });
}

// The picture of a window that was just closed (motion.js leave): with its job at work it folds into the chip. The chip is
// drawn a moment after the window went, so the picture stands still until it is there. null: it leaves as any other.
function fold(ghost) {
  const box = ghost.querySelector(":scope > [data-dock]");
  const job = box && jobOf(box.dataset.dock);
  const ms = job && job.state === "work" && box.animate ? dur("--dur-slow") : 0;
  if (!ms) return null;
  const still = [box, ghost].map((el) => el.animate([{ opacity: 1, transform: "none" }, { opacity: 1, transform: "none" }],
    { duration: ms * 2, fill: "both" }));
  return new Promise((over) => {
    let looks = 0;
    const go = () => {
      const chip = document.querySelector(`.dock-chip[data-job="${CSS.escape(job.key)}"]`);
      if (!chip) { if (looks++ < 3) requestAnimationFrame(go); else over(); return; }
      const to = onto(box.getBoundingClientRect(), chip.getBoundingClientRect(), pageZoom());
      const how = { duration: ms, easing: EASE_OUT, fill: "forwards" };
      const run = box.animate([{ transform: "none", opacity: 1 }, { opacity: 1, offset: 0.5 }, { transform: to, opacity: 0 }], how);
      ghost.animate([{ backgroundColor: getComputedStyle(ghost).backgroundColor }, { backgroundColor: "transparent" }], how);
      still.forEach((a) => a.effect.updateTiming({ duration: ms * 4 }));
      run.finished.then(over, over);
    };
    requestAnimationFrame(go);
  });
}
setFold(fold);

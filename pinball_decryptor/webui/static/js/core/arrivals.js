// A file the running Extract has just written sweeps its row once (PAD-2346).
//
// One tracker per Table: see() is told the rows drawn and says which of them have just stopped waiting.  Only a row that
// was in view as its file came: one that landed further down, or that is scrolled away and back, is old news and just
// shows its details.

import { lessMotion } from "./rowslide.js";

export const SWEEP_MS = 750;     // app.css row-land
const STEP_MS = 25;              // several at once run down the list ...
const STEP_MAX = 300;            // ... and the last of them starts no later than this

export function arrivals(still = lessMotion) {
  let was = new Map();           // id -> its row, for the drawn rows that waited last time
  let landed = new Map();        // id -> {at, delay, filled}
  return {
    // drawn: [{id, row, waiting, inView}] from top to bottom.  -> Map id -> {delay, filled: the cells that changed}
    see(drawn, now) {
      const next = new Map(), on = new Map(), fresh = [];
      for (const d of drawn) {
        if (d.waiting) { next.set(d.id, d.row); continue; }
        const l = landed.get(d.id);
        if (l && now - l.at < l.delay + SWEEP_MS) on.set(d.id, l);
        else if (was.has(d.id) && d.inView) fresh.push(d);
      }
      if (fresh.length && !still()) {
        fresh.forEach((d, i) => {
          const old = was.get(d.id);
          on.set(d.id, { at: now, delay: Math.min(STEP_MAX, i * STEP_MS),
            filled: new Set(Object.keys(d.row).filter((k) => d.row[k] !== old[k])) });
        });
      }
      was = next;
      landed = on;
      return on;
    },
    // ms until the last sweep is over, 0 when none runs
    left(now) {
      let ms = 0;
      for (const l of landed.values()) ms = Math.max(ms, l.at + l.delay + SWEEP_MS - now);
      return ms;
    },
  };
}

// Rows came or went above the reader (a song nobody listed first): how far down the list the row at the top of the view
// is now, less where it was, in rows.  A row that is gone hands over to the next one down.  was and now are
// {rows, rowKey}; at is the row at the top.
// onlyAdded: 0 unless every row of the old list is still there, in the same order.
export function shiftOf(was, now, at, onlyAdded) {
  const key = (l, i) => l.rowKey(l.rows[i], i);
  if (at >= was.rows.length || (at < now.rows.length && key(was, at) === key(now, at))) return 0;
  const place = new Map(now.rows.map((r, i) => [now.rowKey(r, i), i]));
  if (onlyAdded) {
    let last = -1;
    for (let i = 0; i < was.rows.length; i++) {
      const p = place.get(key(was, i));
      if (p === undefined || p < last) return 0;
      last = p;
    }
  }
  for (let i = at; i < was.rows.length; i++) {
    const p = place.get(key(was, i));
    if (p !== undefined) return p - i;
  }
  return 0;
}

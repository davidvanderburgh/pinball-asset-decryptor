// PAD-2559: what a dial needs that isn't drawing: where the needle points, how far the dial reads, and which parts still
// ask for a look.  No imports, so node can test it.

export const SPAN = 120;            // the needle's reach either side of straight up, in degrees

/** The needle's angle for v on a dial from 0 to max; no value rests it at the bottom. */
export function angle(v, max) {
  if (v == null || !Number.isFinite(v) || !(max > 0)) return -SPAN;
  return Math.round((Math.max(0, Math.min(1, v / max)) * 2 - 1) * SPAN * 10) / 10;
}

/** The top of a dial for a number with no fixed top: the smallest step that holds all of pts ([[t, v]..]), so it changes seldom. */
export function scaleFor(pts, steps) {
  const most = Math.max(0, ...(pts || []).map((p) => p[1]));
  return steps.find((s) => s >= most) || Math.ceil(most);
}

/** Too hot from `limit`, and fine again only 3 degrees below it: a reading at the limit doesn't flicker. */
export function isHot(v, was, limit) {
  return v != null && v >= (was ? limit - 3 : limit);
}

/** What is wrong with a node board: "off" (no answer), "faults" (it answers, with faults) or "". */
export function boardBad(b) {
  return !b.answering ? "off" : b.failing || b.faults ? "faults" : "";
}

/**
 * Which parts ask for a look.  A part asks from when it goes bad until look(key).  A part that got well, or that goes "off"
 * after that, asks again; more faults of the kind already looked at don't.  A part that is not in the data changes nothing:
 * a page that opens has no boards for a moment.
 */
export function watcher() {
  const parts = new Map();          // key -> {bad, looked}
  return {
    see(list) {
      for (const { key, bad } of list) {
        const p = parts.get(key) || { bad: "", looked: false };
        if (bad !== p.bad && (!bad || bad === "off")) p.looked = false;
        p.bad = bad;
        parts.set(key, p);
      }
    },
    look(key) { const p = parts.get(key); if (p && p.bad) p.looked = true; },
    asks(key) { const p = parts.get(key); return !!(p && p.bad && !p.looked); },
    bad(key) { const p = parts.get(key); return p ? p.bad : ""; },
  };
}

// A machine's online light (PAD-1585): green when it answers right now, grey when nothing does, none while it is being checked.
// It lights up with a flash when the machine comes on (PAD-2475); one that is on already when the page opens is simply on.
import { html, useRef } from "../vendor/preact-htm.js";

// was: null before the first draw, then { known, lit }.  known is the last real answer: a check in between is not one, so a
// machine that is still on doesn't light again after it.
export function lampNext(was, on) {
  if (!was) return { known: on, lit: false };
  if (on !== true && on !== false) return was;
  return { known: on, lit: on && (was.lit || was.known !== true) };
}

// Where it can show another machine (the slide-out's header), give it that machine's address as key.
export function Light({ on }) {
  const lamp = useRef(null);
  lamp.current = lampNext(lamp.current, on);
  return html`<span class=${"mach-dot" + (on === true ? " on" : on === false ? " off" : "") + (lamp.current.lit ? " lit" : "")} aria-hidden="true"></span>`;
}

// Lamps that light one after another, like a game's lamp test (PAD-2560). The results can all come at once, so each lamp waits
// its turn. turns: { run, at: { id: when it lights } }, null before the first. A row still in "wait" has no turn yet.
export const LAMP_STEP = 110;
const LAMP_SHOWS = 1500;                     // the longest a lamp's own animation takes

export function lampTurns(turns, run, rows, now) {
  const next = turns && turns.run === run ? { run, at: { ...turns.at } } : { run, at: {} };
  let last = Math.max(-Infinity, ...Object.values(next.at));
  for (const r of rows) {
    if (r.state === "wait" || r.id in next.at) continue;
    last = next.at[r.id] = Math.max(now, last + LAMP_STEP);
  }
  return next;
}

// How long a lamp drawn now waits (below 0: it is part of the way through), or null when it has already played.
export function lampDelay(at, now) {
  return now - at >= LAMP_SHOWS ? null : Math.round(at - now);
}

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

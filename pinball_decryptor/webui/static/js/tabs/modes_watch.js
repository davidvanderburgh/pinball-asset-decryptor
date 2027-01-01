// Modes: watching a Blocks mode run (PAD-2338). While Try it's game plays, the strip over the scripts says what the open
// mode is doing and pauses or steps it, each block lights up as it runs, and the variables and timers show their values.
//
// Python (webui/modes_blockwatch.py) sets one key, modes.watch, up to a dozen times a second. Only what is in this file
// reads it, so the editor itself is not drawn again for it: the glow is painted on the rows from outside.
//
// PAD-2761: every view of the mode runs with it, painted the same way inside the view's own root (data-watch-root):
//   data-bk-path     a block's row, or a rule's top, as on the Blocks view
//   data-watch-rule  a rule drawn some other way (a line, a chip, a moment, a node): its number
//   data-watch-at    one block drawn some other way (the Timeline's clips): its path
//   data-watch-wire  "rule|thing": a light runs along it when the rule sets the thing; data-watch-thing is the thing
//   data-watch-left  with a rule: a moment the rule comes round again, by the seconds left then
//   data-watch-box   a box of the Story: lit while the mode is there

import { html, useEffect, useRef, useState, Button, tip, cx, call } from "../core/ui.js";
import { state, subscribe, useNs } from "../core/store.js";
import { still } from "../core/motion.js";
import { clockAt, lifeNext, wiresSet } from "./modes_views.js";

const GLOW_MS = 600, PULSE_MS = 700;
const live = (w) => !!w && !w.absent && !w.stale;
const toPath = (text) => text.split("/").map((x) => (/^\d+$/.test(x) ? Number(x) : x));

// One thing of the watch, drawn again only when that thing changes: pick gives a number, a text or a yes/no.
function useWatch(pick) {
  const [, redraw] = useState(0);
  const last = useRef({});
  const now = () => (state.modes || {}).watch || null;
  last.current = { pick, value: pick(now()) };
  useEffect(() => {
    const look = () => { if (last.current.pick(now()) !== last.current.value) redraw((n) => n + 1); };
    look();                                                          // it may have changed since this was drawn
    return subscribe("modes", look);
  }, []);
  return last.current.value;
}
export const useWatching = () => useWatch(live);

// A variable's value in the running game, for the player who is up
export function VarNow({ name }) {
  const v = useWatch((w) => (live(w) && w.heard && w.vars && w.vars[name] != null ? w.vars[name] : null));
  return html`<span class="bk-now mono">${v === null ? "–" : v.toLocaleString("en-US")}</span>`;
}
// A timer's seconds left, while it runs
export function TimerNow({ name }) {
  const v = useWatch((w) => (live(w) && w.timers && w.timers[name] != null ? w.timers[name] : null));
  return v === null ? null : html`<span class="bk-now mono" ...${tip("Seconds left on this timer in the running game")}>${v} s</span>`;
}

// found: what the page outlines for a paused mode: its block, only its rule, or nothing of it
// change: what became of a change saved while the game runs (PAD-2746)
export function watchWords(w, found = "block", change = null) {
  if (w.absent) return "This mode is not in the running game. Press Try it to put it in.";
  if (w.stale && change && !change.warn) return "Your change is not in the game yet. Blocks light up again when it is.";
  if (w.stale) return "You changed this mode since the game started. Press Try it to watch it as it is now.";
  if (w.paused) return !w.held || !found ? "Paused" : found === "rule" ? "Paused in the outlined rule" : "Paused before the outlined block";
  if (w.stepping) return "Waiting for the next block to run…";
  if (w.on) return w.secs == null ? "Running" : "Running, " + w.secs + " s left";
  return "Not running now. Blocks light up as they run.";
}

// The row a path is drawn as: its own, or, folded away, the nearest one around it that shows
function rowFor(root, path) {
  const at = (p) => root.querySelector(`[data-bk-path="${p}"]`);
  const parts = path.split("/");
  for (let n = parts.length; n > 2; n--) { const el = at(parts.slice(0, n).join("/")); if (el) return el; }
  return at("scripts/" + parts[1] + "/hat");
}
const glows = new WeakMap();
function play(el, frames, opts) {
  const was = glows.get(el);
  if (was) was.cancel();
  glows.set(el, el.animate(frames, opts));
}
function glow(el, delay = 0) {
  if (!el.animate) return;
  const ring = el.ownerSVGElement ? el.querySelector(".ng-glow") : null;      // a drawing has no box-shadow: its own ring, lit
  if (ring) {
    play(ring, still() ? [{ opacity: 1 }, { opacity: 1 }] : [{ opacity: 1 }, { opacity: 1, offset: 0.35 }, { opacity: 0 }],
      { duration: GLOW_MS, delay, easing: "ease-out" });
    return;
  }
  const on = "0 0 0 3px #46d160, 0 0 14px 3px rgba(70,209,96,.65)", off = "0 0 0 3px rgba(70,209,96,0), 0 0 14px 3px rgba(70,209,96,0)";
  play(el, still() ? [{ boxShadow: on }, { boxShadow: on }]
    : [{ boxShadow: on }, { boxShadow: on, offset: 0.35 }, { boxShadow: off }], { duration: GLOW_MS, easing: "ease-out" });
}
// The light along a wire, from the rule to what it set (its dash is a piece of a path counted as 100 long)
function pulse(el) {
  if (!el.animate) return;
  if (still()) { play(el, [{ opacity: 1, strokeDasharray: "none" }, { opacity: 1, strokeDasharray: "none" }], { duration: GLOW_MS }); return; }
  play(el, [{ opacity: 1, strokeDashoffset: 30 }, { opacity: 1, strokeDashoffset: -100 }], { duration: PULSE_MS, easing: "ease-in-out" });
}

// The paths that ran since the last look, out of two of the watch's reports. Nothing for the first look at a mode: what
// ran before it is no news.
export function newlyRan(was, w) {
  if (!was || was.slug !== w.slug) return [];
  return Object.entries(w.ran || {}).filter(([path, n]) => was.ran[path] !== n).map(([path]) => path);
}

// The views other than Blocks: each rule, clip and wire of what ran
function paintRan(root, w, paths, prog) {
  const all = (q) => root.querySelectorAll(q);
  new Set(paths.map((p) => p.split("/")[1])).forEach((si) => {
    all(`[data-watch-rule="${si}"]`).forEach((el) => {
      const left = el.getAttribute("data-watch-left");
      if (left === null || (w.secs != null && Math.abs(Number(left) - w.secs) <= 1)) glow(el);
    });
  });
  paths.forEach((path) => {
    all(`[data-watch-at="${path}"]`).forEach((el) => glow(el));
    wiresSet(prog, path).forEach((key) => {
      const attr = key.replace(/["\\]/g, "\\$&");
      all(`[data-watch-wire="${path.split("/")[1]}|${attr}"]`).forEach(pulse);
      all(`[data-watch-thing="${attr}"]`).forEach((el) => glow(el, still() ? 0 : PULSE_MS * 0.7));
    });
  });
}

// Where the mode is in its life. Kept here, so a switch of view goes on from it.
let life = null;
function useLife(w, root) {
  useEffect(() => {
    const top = root();
    if (!top) return undefined;
    let timer = 0;
    const look = () => {
      life = live(w) ? lifeNext(life, w, Date.now()) : null;
      top.querySelectorAll("[data-watch-box]").forEach((el) => el.toggleAttribute("data-watch-lit", !!life && el.getAttribute("data-watch-box") === life.box));
      if (life && life.box === "over" && !w.paused) timer = setTimeout(look, life.left + 20);
    };
    look();
    return () => clearTimeout(timer);
  }, [w]);
}

// The line over the Timeline: where the mode's seconds left put it, moving on through each second. S: the mode's length
export function ClockLine({ S }) {
  const secs = useWatch((w) => (live(w) && w.on && S > 0 && w.secs != null ? w.secs : null));
  const paused = useWatch((w) => live(w) && !!w.paused);
  const line = useRef(null);
  const into = useRef({ secs: null, ms: 0 });                          // how long this second has run, its pauses left out
  useEffect(() => {
    if (secs === null) { into.current = { secs: null, ms: 0 }; return undefined; }
    if (into.current.secs !== secs) into.current = { secs, ms: 0 };
    const from = performance.now(), had = into.current.ms;
    let frame = 0;
    const put = () => {
      if (!paused) into.current.ms = had + performance.now() - from;
      const moves = !still();
      if (line.current) line.current.style.left = (clockAt(S, secs, moves ? into.current.ms : 0) / S) * 100 + "%";
      if (moves && !paused && into.current.ms < 1000) frame = requestAnimationFrame(put);
    };
    put();
    return () => cancelAnimationFrame(frame);
  }, [secs, paused, S]);
  if (secs === null) return null;
  return html`<div class="tl-over" aria-hidden="true"><div class=${cx("tl-now", paused && "paused")} ref=${line} style=${{ left: (clockAt(S, secs, 0) / S) * 100 + "%" }}>
    <span class="tl-now-t mono">${secs} s left</span></div></div>`;
}

// What has run since the last look, lit; and the block a paused mode waits before, outlined, opened and scrolled to
// Gives what the page outlines for the paused mode: "block", "rule", or "" for nothing.
function usePaint(w, box, pg) {
  const seen = useRef(null);
  const [found, setFound] = useState("");
  const root = () => box.current && box.current.closest(".bk-editor, [data-watch-root]");
  useLife(w, root);
  useEffect(() => {
    if (!live(w) || !root()) { seen.current = null; return; }
    const was = seen.current;
    seen.current = { slug: w.slug, ran: w.ran || {} };
    const paths = newlyRan(was, w);
    new Set(paths.map((path) => rowFor(root(), path))).forEach((el) => el && glow(el));
    if (paths.length) paintRan(root(), w, paths, pg.prog);
  }, [w]);
  const held = live(w) && w.paused ? w.held || "" : "";
  useEffect(() => {
    if (!held || !root()) return undefined;
    const top = root();
    const clear = () => top.querySelectorAll("[data-bk-held]").forEach((el) => el.removeAttribute("data-bk-held"));
    const mark = () => {                                              // again after a fold or an edit drew it anew
      const row = rowFor(top, held);
      const rules = [...top.querySelectorAll(`[data-watch-rule="${held.split("/")[1]}"]:not([data-watch-left]), [data-watch-at="${held}"]`)];
      const els = row ? [row, ...rules] : rules;
      setFound(row ? "block" : rules.length ? "rule" : "");
      if (els.length && els.every((el) => el.hasAttribute("data-bk-held"))) return els[0];
      clear();
      els.forEach((el) => el.setAttribute("data-bk-held", ""));
      return els[0];
    };
    pg.reveal([toPath(held)]);
    const first = setTimeout(() => { const el = mark(); if (el) el.scrollIntoView({ block: "nearest", behavior: still() ? "auto" : "smooth" }); }, 50);
    const again = setInterval(mark, 250);
    return () => { clearTimeout(first); clearInterval(again); clear(); };
  }, [held, w && w.slug]);
  return found;
}

export function WatchStrip({ pg }) {
  const { watch: w, live_change: change } = useNs("modes");
  const box = useRef(null);
  const found = usePaint(w, box, pg);
  if (!w) return html`<div ref=${box} hidden></div>`;
  const busy = w.paused || w.stepping;
  return html`<div class=${cx("bk-watch", w.paused && "paused")} ref=${box} onClick=${(e) => e.stopPropagation()}>
    ${busy ? html`<${Button} size="sm" kind="primary" icon="play" title="The game goes on from where it stopped"
        onClick=${() => call("modes.watch_resume")}>Resume<//>`
      : html`<${Button} size="sm" icon="pause" title="Freezes the whole game where it is" onClick=${() => call("modes.watch_pause")}>Pause<//>`}
    <${Button} size="sm" icon="step" disabled=${!live(w)} title="Runs the game to this mode's next block and stops before it"
      onClick=${() => call("modes.watch_step")}>Step<//>
    <span class="small" role="status">${watchWords(w, found, change)}</span>
  </div>`;
}

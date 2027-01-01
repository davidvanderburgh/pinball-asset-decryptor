// Modes: watching a Blocks mode run (PAD-2338). While Try it's game plays, the strip over the scripts says what the open
// mode is doing and pauses or steps it, each block lights up as it runs, and the variables and timers show their values.
//
// Python (webui/modes_blockwatch.py) sets one key, modes.watch, up to a dozen times a second. Only what is in this file
// reads it, so the editor itself is not drawn again for it: the glow is painted on the rows from outside.

import { html, useEffect, useRef, useState, Button, tip, cx, call } from "../core/ui.js";
import { state, subscribe, useNs } from "../core/store.js";
import { still } from "../core/motion.js";

const GLOW_MS = 600;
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

// change: what became of a change saved while the game runs (PAD-2746)
export function watchWords(w, change) {
  if (w.absent) return "This mode is not in the running game. Press Try it to put it in.";
  if (w.stale && change && !change.warn) return "Your change is not in the game yet. Blocks light up again when it is.";
  if (w.stale) return "You changed this mode since the game started. Press Try it to watch it as it is now.";
  if (w.paused) return w.held ? "Paused before the outlined block" : "Paused";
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
function glow(el) {
  if (!el.animate) return;
  const was = glows.get(el);
  if (was) was.cancel();
  const on = "0 0 0 3px #46d160, 0 0 14px 3px rgba(70,209,96,.65)", off = "0 0 0 3px rgba(70,209,96,0), 0 0 14px 3px rgba(70,209,96,0)";
  glows.set(el, el.animate(still() ? [{ boxShadow: on }, { boxShadow: on }]
    : [{ boxShadow: on }, { boxShadow: on, offset: 0.35 }, { boxShadow: off }], { duration: GLOW_MS, easing: "ease-out" }));
}

// What has run since the last look, lit; and the block a paused mode waits before, outlined, opened and scrolled to
function usePaint(w, box, reveal) {
  const seen = useRef(null);
  const root = () => box.current && box.current.closest(".bk-editor");
  useEffect(() => {
    if (!live(w) || !root()) { seen.current = null; return; }
    const was = seen.current;
    seen.current = { slug: w.slug, ran: w.ran || {} };
    if (!was || was.slug !== w.slug) return;                          // just opened: what ran before is no news
    const rows = new Set();
    for (const [path, n] of Object.entries(w.ran || {})) if (was.ran[path] !== n) rows.add(rowFor(root(), path));
    rows.forEach((el) => el && glow(el));
  }, [w]);
  const held = live(w) && w.paused ? w.held || "" : "";
  useEffect(() => {
    if (!held || !root()) return undefined;
    const top = root();
    const clear = () => top.querySelectorAll("[data-bk-held]").forEach((el) => el.removeAttribute("data-bk-held"));
    const mark = () => {                                              // again after a fold or an edit drew it anew
      const el = rowFor(top, held);
      if (el && el.hasAttribute("data-bk-held")) return el;
      clear();
      if (el) el.setAttribute("data-bk-held", "");
      return el;
    };
    reveal([toPath(held)]);
    const first = setTimeout(() => { const el = mark(); if (el) el.scrollIntoView({ block: "nearest", behavior: still() ? "auto" : "smooth" }); }, 50);
    const again = setInterval(mark, 250);
    return () => { clearTimeout(first); clearInterval(again); clear(); };
  }, [held, w && w.slug]);
}

export function WatchStrip({ pg }) {
  const { watch: w, live_change: change } = useNs("modes");
  const box = useRef(null);
  usePaint(w, box, pg.reveal);
  if (!w) return html`<div ref=${box} hidden></div>`;
  const busy = w.paused || w.stepping;
  return html`<div class=${cx("bk-watch", w.paused && "paused")} ref=${box} onClick=${(e) => e.stopPropagation()}>
    ${busy ? html`<${Button} size="sm" kind="primary" icon="play" title="The game goes on from where it stopped"
        onClick=${() => call("modes.watch_resume")}>Resume<//>`
      : html`<${Button} size="sm" icon="pause" title="Freezes the whole game where it is" onClick=${() => call("modes.watch_pause")}>Pause<//>`}
    <${Button} size="sm" icon="step" disabled=${!live(w)} title="Runs the game to this mode's next block and stops before it"
      onClick=${() => call("modes.watch_step")}>Step<//>
    <span class="small" role="status">${watchWords(w, change)}</span>
  </div>`;
}

// Modes: Balance, drawn (PAD-2757). A dial says how often the mode was finished, with the wanted share marked on it, and
// each number the bot may change is a slider whose knob glides to what it tries. What was tried and missed stays as faint
// marks. The offer is made of the same pieces: each flies from where it stood to its place in the table.

import { html, useState, useEffect, useLayoutEffect, useRef, cx } from "../core/ui.js";
import { EASE_OUT, dur, still } from "../core/motion.js";

// ------------------------------------------------------------------ the numbers behind it
/** The share of plays that finished, 0 to 1. */
export const share = (rate) => (rate && rate[1] ? rate[0] / rate[1] : 0);

/** What the dial shows: the run being played, and until its first play is over the last one before it. */
export function rateOf(n) {
  if (n.kind === "offer" && n.rate) return { rate: n.rate, live: true };
  if (n.counted && n.stage !== "search") return { rate: [n.finished, n.counted], live: true };
  const tries = n.tries || [];
  return { rate: tries.length ? tries[tries.length - 1].rate : n.before, live: false };
}

/** One slider for each number the bot has changed so far: {key, label, unit, was, now, marks}. *marks*: what missed. */
export function slidersOf(n) {
  const out = new Map();
  const tries = n.tries || [];
  for (const r of [...tries.flatMap((t) => t.rows), ...(n.rows || [])]) {
    if (!out.has(r.key)) out.set(r.key, { key: r.key, label: r.label, unit: r.unit, was: r.was, now: r.was, marks: [] });
  }
  for (const s of out.values()) {
    const at = (rows) => { const r = rows.find((x) => x.key === s.key); return r ? r.now : s.was; };
    s.now = at(n.rows || []);
    s.marks = [...new Set(tries.map((t) => at(t.rows)))].filter((v) => v !== s.was && v !== s.now);
  }
  return [...out.values()];
}

/** Where a value stands on its slider, in percent: the old value is in the middle, a quarter of it at the left end and
 *  four times it at the right, or further when a try went further. */
export function place(v, was, all = []) {
  if (!(was > 0)) return 50;
  const far = Math.max(4, ...[v, ...all].filter((x) => x > 0).map((x) => Math.max(x / was, was / x)));
  return v > 0 ? 50 + 50 * (Math.log(v / was) / Math.log(far)) : 0;
}

export const valueText = (r, v) => (r.unit === "%" ? `${v}%` : r.unit ? `${v} ${r.unit}` : String(v));

// ------------------------------------------------------------------ gliding
// *value*, but *from* for the first paint: the transition needs somewhere to start
function useGlide(value, from) {
  const [off, setOff] = useState(!still() && from !== undefined && from !== value);
  useEffect(() => {
    if (!off) return undefined;
    const f = requestAnimationFrame(() => setOff(false));
    return () => cancelAnimationFrame(f);
  }, []);
  return off ? from : value;
}

// The search as it is on the page now, and what it looked like when the offer took its place: where the needle stood and
// each piece's rectangle
let shown = null, gone = { at: 0, turn: 0, where: new Map() };
const FRESH_MS = 1000;
const fresh = () => performance.now() - gone.at < FRESH_MS;
const pieces = (root) => [...root.querySelectorAll("[data-fly]")];

/** Put on what goes away when the search is over. */
export function useLeaves(ref, turn) {
  const me = useRef({ ref, turn }).current;
  me.turn = turn;
  useLayoutEffect(() => {
    shown = me;
    return () => { if (shown === me) shown = null; };
  }, []);
}

/** Put on what takes its place: its pieces come from there, and what had no piece fades in. */
export function useArrives(ref) {
  // measured while this is being made: once it is on the page it has pushed the old pieces down
  useState(() => {
    const root = shown && shown.ref.current;
    if (root) gone = { at: performance.now(), turn: shown.turn, where: new Map(pieces(root).map((x) => [x.dataset.fly, x.getBoundingClientRect()])) };
  });
  useLayoutEffect(() => {
    const ms = dur("--dur-slow") * 2.5;
    if (!ms || !fresh() || !ref.current) return;
    // every place is read before anything moves
    for (const [el, b] of pieces(ref.current).map((x) => [x, x.getBoundingClientRect()])) {
      const a = gone.where.get(el.dataset.fly);
      if (!a || !a.width || !b.width) { el.animate([{ opacity: 0 }, { opacity: 0, offset: 0.4 }, { opacity: 1 }], { duration: ms, easing: EASE_OUT }); continue; }
      const from = { transform: `translate(${a.left - b.left}px, ${a.top - b.top}px)` }, to = { transform: "none" };
      if (el.classList.contains("bal-track")) {      // as wide as it was; the margin shrinks it, so the knob stays round
        const right = parseFloat(getComputedStyle(el).marginRight) || 0;
        from.marginRight = `${right + b.width - a.width}px`;
        to.marginRight = `${right}px`;
      }
      el.animate([from, to], { duration: ms, easing: EASE_OUT });
    }
    for (const el of ref.current.querySelectorAll("[data-fade]")) {
      el.animate([{ opacity: 0 }, { opacity: 0, offset: 0.4 }, { opacity: 1 }], { duration: ms, easing: EASE_OUT });
    }
  }, []);
}

// ------------------------------------------------------------------ the dial
const CX = 80, CY = 76, R = 58;
const at = (turn, r) => { const a = (turn * Math.PI) / 180; return [CX + r * Math.sin(a), CY - r * Math.cos(a)].map((v) => v.toFixed(1)).join(" "); };
const arc = (from, to, r = R) => `M${at(from, r)} A${r} ${r} 0 0 1 ${at(to, r)}`;
const line = (turn, r1, r2) => `M${at(turn, r1)} L${at(turn, r2)}`;
const turnOf = (part) => 180 * Math.max(0, Math.min(1, part)) - 90;
const TICKS = Array.from({ length: 11 }, (_, i) => line(i * 18 - 90, R - 4, R - (i % 5 ? 8 : 11))).join(" ");
export const turnNow = (n) => turnOf(share(rateOf(n).rate));

export function Dial({ n }) {
  const { rate, live } = rateOf(n);
  const goal = n.target / 100, near = (n.near || 0) / 100;
  const turn = useGlide(turnOf(share(rate)), fresh() ? gone.turn : undefined);
  const said = rate ? `${rate[0]} of ${rate[1]}` : "–";
  const words = rate ? `Finished ${rate[0]} of ${rate[1]} plays. The target is ${n.target}%.` : `No play is over yet. The target is ${n.target}%.`;
  const old = [...(n.before ? [n.before] : []), ...(n.tries || []).map((t) => t.rate)];
  return html`<div class="bal-dial" data-fly="dial">
    <svg viewBox="0 0 160 112" role="img" aria-label=${words}>
      <path d=${arc(-90, 90)} class="bal-arc" />
      <path d=${arc(turnOf(goal - near), turnOf(goal + near))} class="bal-goal" />
      <path d=${TICKS} class="bal-ticks" />
      ${old.map((r, i) => html`<path key=${i} d=${line(turnOf(share(r)), 26, R - 6)} class="bal-old" />`)}
      <path d=${line(turnOf(goal), R - 6, R + 7)} class="bal-mark" />
      <text x=${at(turnOf(goal), R + 13).split(" ")[0]} y=${Number(at(turnOf(goal), R + 13).split(" ")[1]) + 3} class="bal-at notr">${`${n.target}%`}</text>
      <g class=${cx("bal-needle", !live && "rest")} style=${`transform:rotate(${turn}deg)`}><path d=${`M${CX - 2.6} ${CY} L${CX} ${CY - 46} L${CX + 2.6} ${CY} Z`} /></g>
      <circle cx=${CX} cy=${CY} r="5" class="bal-hub" />
      <text x=${CX} y="98" class="bal-val">${said}</text>
      <text x=${CX} y="110" class="bal-sub">plays finished</text>
    </svg></div>`;
}

// ------------------------------------------------------------------ a slider
export function Track({ s }) {
  const all = [s.now, ...s.marks];
  const x = useGlide(place(s.now, s.was, all), fresh() ? undefined : 50);   // one that flew in is where it should be
  return html`<div class="bal-track" data-fly=${"track " + s.key} aria-hidden="true">
    <i class="bal-gone" style=${`left:${Math.min(50, x)}%;width:${Math.abs(x - 50)}%`} />
    <i class="bal-was" />
    ${s.marks.map((v) => html`<i key=${v} class="bal-miss" style=${`left:${place(v, s.was, all)}%`} />`)}
    <i class="bal-knob" style=${`left:${x}%`} /></div>`;
}

// PAD-2303: a number that changes rolls to its new value, like a score reel.
//
//   html`<${Roll}>${count} changes for the next build<//>`
//
// At rest this is the plain text and nothing else, so it wraps, selects and
// translates like any other (core/i18n.js looks up a whole element's text: digits
// in spans of their own would leave it English).  Only while a number is on
// its way is there a copy over it, with the digits that changed as reels;
// the text underneath is see-through until they land.  The words on both
// sides are read off the page, after the translator has been at them.
//
// The first draw is plain (*fresh*: it rolls up from zeros), and so is every change under reduced motion.  Not
// for the rows of a Table: it reuses them while scrolling, and a reused
// row's number would roll from another row's.

import { html, useLayoutEffect, useRef, useState } from "../vendor/preact-htm.js";

const ROLL_MS = 700;         // app.css .roll-strip
const STEP_MS = 30;          // each reel starts this much after the one on its right
const UNITS = { b: 0, kb: 1, mb: 2, gb: 3, tb: 4 };
const NUMBER = /\d+(?:[.,]\d+)*/g;

// Captures and tests wait for a settled page (core/pageboot.js); ?motion
// gives them the movement when that is what they are for.
function still() {
  try {
    if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) return true;
    const q = new URLSearchParams(location.search);
    return !q.has("motion") && (!!navigator.webdriver || q.has("settle"));
  } catch (e) { return true; }
}

// The numbers in *text*: where each is, what it counts (the start of the
// next word, so "1 change" and "2 changes" are one thing) and its value.  A
// comma groups thousands, a dot is the decimal point; "1.17.0" is a version,
// not a number.
function numbers(text) {
  const out = [];
  for (const m of text.matchAll(NUMBER)) {
    if ((m[0].match(/\./g) || []).length > 1) continue;
    const word = (/^[^\p{L}\d]*(\p{L}*)/u.exec(text.slice(m.index + m[0].length))[1] || "").toLowerCase();
    const unit = UNITS[word];
    out.push({ at: m.index, raw: m[0], of: unit === undefined ? word.slice(0, 3) : "bytes",
      value: Number(m[0].replace(/,/g, "")) * 1024 ** (unit || 0) });
  }
  return out;
}

// The digits of a number by their place: 0 the ones, 1 the tens, -1 the tenths.
function places(raw) {
  const whole = raw.split(".")[0].replace(/,/g, "").length;
  const out = [];
  let i = 0;
  for (const ch of raw) out.push(/\d/.test(ch) ? { ch, place: whole - 1 - i++ } : { ch });
  return out;
}

// One reel: its cells from top to bottom, and the ones it starts and ends
// on.  Up rolls on through the digits, down rolls back; the cell past the
// end is what the landing swings onto.  No digit before (9 to 10): from blank.
function reel(from, to, up) {
  const a = from === undefined ? 0 : Number(from), b = Number(to);
  const cells = [];
  const n = ((up ? b - a : a - b) + 10) % 10 || 10;
  for (let i = 0; i <= n + 1; i++) cells.push(String((((up ? a + i : a - i) % 10) + 10) % 10));
  if (from === undefined) cells[0] = "";
  if (up) return { cells, from: 0, to: n };
  return { cells: cells.reverse(), from: n + 1, to: 1 };
}

// How *was* becomes *now*: pieces of text and reels ({ch, cells, from, to}),
// or null when no number in it changed.
export function rollPlan(was, now) {
  if (was == null || was === now) return null;
  const old = numbers(was);
  const out = [];
  let done = 0, next = 0, rolls = false;
  const say = (s) => {
    if (!s) return;
    if (typeof out[out.length - 1] === "string") out[out.length - 1] += s; else out.push(s);
  };
  for (const n of numbers(now)) {
    let k = next;
    while (k < old.length && old[k].of !== n.of) k++;
    if (k === old.length) continue;
    next = k + 1;
    if (old[k].raw === n.raw) continue;
    say(now.slice(done, n.at));
    done = n.at + n.raw.length;
    const before = {};
    for (const p of places(old[k].raw)) if (p.place !== undefined) before[p.place] = p.ch;
    for (const p of places(n.raw)) {
      if (p.place === undefined || before[p.place] === p.ch) { say(p.ch); continue; }
      out.push({ ch: p.ch, ...reel(before[p.place], p.ch, n.value >= old[k].value) });
      rolls = true;
    }
  }
  if (!rolls) return null;
  say(now.slice(done));
  return out;
}

// The plan's pieces as words, so a line never breaks inside a number.
function words(plan) {
  const out = [[]];
  for (const p of plan) {
    if (typeof p !== "string") { out[out.length - 1].push(p); continue; }
    for (const bit of p.split(/(\s+)/)) {
      if (!bit) continue;
      if (/^\s/.test(bit)) out.push(bit, []);
      else out[out.length - 1].push(bit);
    }
  }
  return out;
}

function Reels({ plan, line }) {
  let left = plan.filter((p) => typeof p !== "string").length;
  const piece = (p) => (typeof p === "string" ? p : html`<span class="roll-d"><span class="roll-h">${p.ch}</span><span class="roll-strip"
    style=${`top:${-100 * p.to}%;--from:${100 * (p.to - p.from)}%;animation-delay:${STEP_MS * --left}ms`}>${
    p.cells.map((c) => html`<span>${c}</span>`)}</span></span>`);
  return html`<span class=${line ? "roll-o line notr" : "roll-o notr"} aria-hidden="true">${words(plan).map((w) => (typeof w === "string" ? w
    : w.some((p) => typeof p !== "string") ? html`<span class="roll-w">${w.map(piece)}</span>` : w.join("")))}</span>`;
}

export function Roll({ children, fresh }) {
  const text = useRef(null);
  const me = useRef({ last: null, timer: 0, gone: false }).current;
  const [roll, setRoll] = useState(null);          // {plan, line, id}: a new id is a new set of reels
  // what the page shows as this draw begins.  A "Measuring…" between two
  // sizes has no number: the size before it is what the next one rolls from
  const shown = text.current ? text.current.textContent : null;
  if (!me.timer && shown != null && /\d/.test(shown)) me.last = shown;

  const start = (was) => {
    const now = text.current ? text.current.textContent : "";
    const plan = still() ? null : rollPlan(was, now);
    if (/\d/.test(now)) me.last = now;
    me.timer = 0;
    if (!plan) { setRoll(null); return; }
    const reels = plan.filter((p) => typeof p !== "string").length;
    // a number that changes again on the way waits for this one to land
    me.timer = setTimeout(() => start(now), ROLL_MS + STEP_MS * reels);
    // digits in boxes of their own come out a hair wider: a text on one line stays on one
    // (each piece of the text can have a rectangle of its own on that line)
    const line = new Set([...text.current.getClientRects()].map((r) => Math.round(r.top))).size < 2;
    setRoll((r) => ({ plan, line, id: r ? r.id + 1 : 1 }));
  };
  useLayoutEffect(() => {
    if (me.timer || shown == null || !text.current || text.current.textContent === shown) return;
    const was = me.last;
    // after the translator, which hears of the change first, and before the page is painted
    queueMicrotask(() => { if (!me.gone && !me.timer) start(was); });
  });
  useLayoutEffect(() => {
    if (fresh) queueMicrotask(() => { if (!me.gone && !me.timer) start(text.current.textContent.replace(/\d/g, "0")); });
  }, []);
  useLayoutEffect(() => () => { me.gone = true; clearTimeout(me.timer); }, []);

  return html`<span class=${roll ? "roll on" : "roll"}><span class="roll-t" ref=${text}>${children}</span>${
    roll ? html`<${Reels} key=${roll.id} plan=${roll.plan} line=${roll.line} />` : null}</span>`;
}

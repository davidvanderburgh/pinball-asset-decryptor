// PAD-2720 Voices on the Audio tab, as a picture: while Find voices listens, each voice found so far has a mark of its own
// above the list, and the callouts just placed travel from their rows to it; a line moved to another voice by hand travels the
// same way, on a small panel under the picker.  Python (webui/voices.py) says who is where ("voices.live", "voices.moved");
// nothing here decides anything, and a page that keeps still shows the same marks and counts without the travelling.

import { html, useEffect, useLayoutEffect, useMemo, useRef, useState, pageZoom } from "../core/ui.js";
import { dur, still, EASE_OUT } from "../core/motion.js";
import { flightPath } from "../core/dropmotion.js";
import { Roll } from "../core/roll.js";

const MARK_W = 70;               // audio.css .vox
const MOST = 12;                 // marks in the strip; the voices after them share one
const IN_FLIGHT = 30;
const REST_MS = 1500;            // how long the finished picture stays
const FRESH_MS = 500;            // rows this new may be the answer to the move being shown

// ---------------------------------------------------------------- the marks
// A face on a dot display, 13 by 14 dots in three strengths, put together from the voice's number: always the same one for
// the same number, and no two alike among the first 200.
const W = 13, H = 14;
const row = (y, x0, x1, v) => [y, x0, x1, v];
const JAWS = [
  [row(9, 2, 10, 2), row(10, 3, 9, 2), row(11, 4, 8, 2)],
  [row(9, 2, 10, 2), row(10, 2, 10, 2), row(11, 3, 9, 2)],
  [row(9, 3, 9, 2), row(10, 4, 8, 2), row(11, 5, 7, 2)],
];
const SHORT = [row(1, 4, 8, 3), row(2, 3, 9, 3), row(3, 2, 10, 3), row(4, 2, 2, 3), row(4, 10, 10, 3)];
const sides = (x0, x1, y0, y1, v) => { const out = []; for (let y = y0; y <= y1; y++) out.push(row(y, x0, x1, v), row(y, 12 - x1, 12 - x0, v)); return out; };
const HAIR = [
  SHORT,
  [row(0, 5, 7, 3), row(1, 3, 9, 3), row(2, 2, 10, 3), row(3, 1, 11, 3), row(4, 2, 10, 1)],                    // hard hat
  [...SHORT, ...sides(1, 2, 3, 11, 3)],                                                                          // long
  [row(2, 4, 4, 3), row(3, 4, 5, 3)],                                                                            // bald
  [row(0, 5, 7, 3), row(1, 5, 7, 3), row(2, 5, 7, 3), row(3, 5, 7, 3)],                                          // mohawk
  [row(1, 3, 8, 3), row(2, 2, 9, 3), row(3, 2, 12, 1)],                                                          // cap
  [row(0, 3, 9, 3), row(1, 2, 10, 3), row(2, 1, 11, 3), row(3, 1, 11, 3), ...sides(0, 1, 3, 6, 3)],              // big hair
  [...SHORT, ...sides(0, 1, 5, 7, 3), row(8, 1, 1, 3), row(9, 1, 2, 3), row(10, 2, 4, 3)],                       // headset
  [row(0, 2, 10, 3), row(1, 1, 11, 3), row(2, 3, 9, 1), row(2, 6, 6, 3), row(3, 2, 10, 1)],                      // officer
];
const EYES = [
  [row(6, 4, 4, 0), row(6, 8, 8, 0)],
  [row(5, 3, 9, 3), row(6, 3, 9, 3), row(7, 3, 5, 3), row(7, 7, 9, 3), row(6, 4, 4, 0), row(6, 8, 8, 0), row(5, 6, 6, 2)],   // glasses
  [row(5, 2, 10, 0), row(6, 3, 5, 0), row(6, 7, 9, 0)],                                                          // dark glasses
  [row(5, 3, 3, 0), row(6, 4, 4, 0), row(5, 9, 9, 0), row(6, 8, 8, 0), row(6, 3, 3, 3), row(6, 9, 9, 3)],        // a glare
  [row(5, 2, 10, 0), row(6, 3, 5, 0), row(7, 4, 4, 0), row(6, 8, 8, 0)],                                         // patch
];
const MOUTHS = [
  [row(9, 5, 7, 0)],
  [row(9, 5, 7, 0), row(10, 5, 7, 0)],
  [row(8, 4, 8, 1), row(9, 5, 7, 0)],
  [row(9, 6, 8, 0), row(8, 8, 8, 1)],
  [row(9, 3, 9, 1), row(10, 4, 8, 1), row(11, 5, 7, 1), row(9, 5, 7, 0)],
];
const NOBODY = [row(2, 4, 8, 2), row(3, 3, 4, 2), row(3, 8, 9, 2), row(4, 8, 9, 2), row(5, 7, 8, 2), row(6, 6, 7, 2), row(7, 6, 7, 2),
  row(10, 6, 7, 2), row(11, 6, 7, 2)];

export function faceDots(id) {
  const grid = Array.from({ length: H }, () => new Array(W).fill(0));
  const draw = (rows) => { for (const [y, x0, x1, v] of rows) for (let x = x0; x <= x1; x++) grid[y][x] = v; };
  if (!id) draw(NOBODY);
  else {
    const n = id - 1;
    draw([row(2, 4, 8, 2), row(3, 3, 9, 2), row(4, 2, 10, 2), row(5, 2, 10, 2), row(6, 2, 10, 2), row(7, 2, 10, 2), row(8, 2, 10, 2)]);
    draw(JAWS[(n + Math.floor(n / 9)) % JAWS.length]);
    draw([row(12, 2, 4, 1), row(12, 5, 7, 2), row(12, 8, 10, 1), row(13, 1, 11, 1)]);
    draw(HAIR[n % HAIR.length]);
    draw(EYES[(n + 2 * Math.floor(n / 9)) % EYES.length]);
    draw(MOUTHS[(n * 2 + Math.floor(n / 45)) % MOUTHS.length]);
  }
  return grid;
}

const path = (grid, v) => grid.map((r, y) => r.map((c, x) => (c === v ? `M${x + 0.5} ${y + 0.5}h0` : "")).join("")).join("");

export function VoiceMark({ id }) {
  const d = useMemo(() => { const g = faceDots(id); return [0, 1, 2, 3].map((v) => path(g, v)); }, [id]);
  return html`<svg class="vox-mark" viewBox=${`-1 -1 ${W + 2} ${H + 2}`} aria-hidden="true">${d.map((p, v) => html`<path class=${"v" + v} d=${p} />`)}</svg>`;
}

// *known*: its first number was there before, so only a change of it rolls
function Vox({ id, n, name, more, faint, known }) {
  return html`<span class=${"vox" + (faint ? " faint" : "")} data-vox=${more ? "more" : id}>${more
    ? html`<span class="vox-mark vox-more notr">+${more}</span>` : html`<${VoiceMark} id=${id} />`}
    <span class="vox-n notr"><${Roll} fresh=${!known}>${n.toLocaleString()}<//></span>
    <span class="vox-name ellip notr">${name || "\u00a0"}</span></span>`;
}

// The marks that fit, and the rest as one: [{id, n, name}] or {more: how many, n: their lines}
export function fitMarks(groups, room) {
  const most = Math.max(2, Math.min(MOST, room));
  if (groups.length <= most) return { shown: groups, rest: null };
  const shown = groups.slice(0, most - 1), rest = groups.slice(most - 1);
  return { shown, rest: { more: rest.length, n: rest.reduce((a, g) => a + g.n, 0) } };
}

// ---------------------------------------------------------------- the flight
// Where in a list's view the row i is, from the top of its rows: a row out of sight is at the edge it is past.
export function rowPlace(i, rowH, scrollTop, viewH) {
  const y = i * rowH - scrollTop;
  return { y: Math.max(0, Math.min(viewH - rowH, y)), seen: y > -rowH && y < viewH };
}

export const shortName = (rel) => rel.slice(rel.lastIndexOf("/") + 1).replace(/\.\w+$/, "").replace(/^(?:\d+m\d+s\d+ - )?(?:idx\d+|music_cat\d+_\d+) - /, "");

let layer = null, flying = 0;

// Send the callouts *rels* to the marks *targetOf* them.  Resolves when the last has landed (at once when nothing flies).
function fly(list, rels, targetOf, over) {
  if (still() || document.hidden || !list.scroller || !list.rows || !Element.prototype.animate) return Promise.resolve();
  const z = pageZoom(), box = list.scroller.getBoundingClientRect();
  const th = list.scroller.querySelector(".th"), name = list.scroller.querySelector(".aud-name");
  const head = th ? th.offsetHeight : 0, viewH = box.height / z - head;
  const left = (name ? name.getBoundingClientRect().left : box.left + 40) / z;
  const at = new Map(list.rows.map((r, i) => [r.k, i]));
  const go = rels.map((rel) => ({ rel, i: at.get(rel), to: targetOf(rel) })).filter((c) => c.i !== undefined && c.to)
    .slice(0, Math.max(0, IN_FLIGHT - flying));
  if (!go.length || viewH < list.rowH) return Promise.resolve();
  if (!layer) {
    layer = document.createElement("div");
    layer.className = "vox-flight";
    layer.setAttribute("aria-hidden", "true");
    document.body.appendChild(layer);
  }
  return Promise.all(go.map(({ rel, i, to }, n) => new Promise((done) => {
    const chip = document.createElement("div");
    chip.className = "vox-chip notr";
    chip.textContent = shortName(rel);
    layer.appendChild(chip);
    flying += 1;
    const { y, seen } = rowPlace(i, list.rowH, list.top, viewH);
    const t = to.getBoundingClientRect(), w = chip.offsetWidth, h = chip.offsetHeight;
    const x0 = left, y0 = box.top / z + head + y + (list.rowH - h) / 2;
    const x1 = (t.left + t.width / 2) / z - w / 2, y1 = (t.top + t.height / 2) / z - h / 2;
    const { ms, mid } = flightPath(x0, y0, x1, y1);
    const pos = (x, v, s) => `translate(${x}px,${v}px) scale(${s})`;
    const delay = n * Math.min(40, over / go.length);
    const run = chip.animate([
      { transform: pos(x0, y0, 1), opacity: seen ? 1 : 0, easing: "ease-out" },
      { transform: pos(mid[0], mid[1], 0.95), opacity: 1, offset: 0.45, easing: "ease-in" },
      { transform: pos(x1, y1, 0.3), opacity: 0.9, offset: 0.95 },
      { transform: pos(x1, y1, 0.2), opacity: 0 },
    ], { duration: ms, delay, fill: "both" });
    let over_ = false;
    const land = () => {
      if (over_) return;
      over_ = true;
      clearTimeout(timer);
      chip.remove();
      flying -= 1;
      if (!flying && layer) { layer.remove(); layer = null; }
      if (to.isConnected && dur("--dur")) {
        to.animate([{ transform: "scale(1)" }, { transform: "scale(1.12)" }, { transform: "scale(1)" }], { duration: dur("--dur"), easing: EASE_OUT });
      }
      done();
    };
    run.onfinish = run.oncancel = land;
    const timer = setTimeout(land, ms + delay + 600);          // a window that was hidden may never finish it
  })));
}

function fold(el, done) {
  const ms = el && el.animate ? dur("--dur") : 0;
  if (!ms) { done(); return; }
  el.animate([{ height: el.offsetHeight + "px", opacity: 1 }, { height: "0px", opacity: 0 }], { duration: ms, easing: EASE_OUT, fill: "forwards" });
  setTimeout(done, ms);
}

// ---------------------------------------------------------------- on the tab
export function VoiceGather({ v, rows, wrapRef, rowH }) {
  const live = (v && v.live) || null, moved = (v && v.moved) || null;
  // the list as it was before the last change of its rows: a moved line may have left it already
  const list = useRef({ rows: null, top: 0, was: null }).current;
  const scroller = () => wrapRef.current && wrapRef.current.querySelector(".scroller");
  if (list.rows !== rows) {
    const el = scroller();
    list.was = { rows: list.rows, top: el ? el.scrollTop : 0, when: performance.now() };
    list.rows = rows;
  }
  const now = () => { const el = scroller(); return { scroller: el, rows: list.rows, top: el ? el.scrollTop : 0, rowH }; };
  const before = () => (list.was && list.was.rows && performance.now() - list.was.when < FRESH_MS
    ? { ...now(), rows: list.was.rows, top: list.was.top } : now());

  // a picture that had ended before this page was here is not shown again
  const [pic, setPic] = useState(live && !live.end ? live : null);
  const seen = useRef({ live: live ? live.seq : 0, moved: moved ? moved.seq : 0 }).current;
  const strip = useRef(null);
  const [room, setRoom] = useState(MOST);
  useEffect(() => {
    if (!live) { if (pic) fold(strip.current, () => setPic(null)); return undefined; }
    if (live.seq === seen.live) return undefined;
    seen.live = live.seq;
    setPic(live);
    if (!live.end) return undefined;
    let timer = setTimeout(() => fold(strip.current, () => setPic((p) => (p && p.seq === live.seq ? null : p))), REST_MS);
    return () => { clearTimeout(timer); setPic((p) => (p && p.seq === live.seq ? null : p)); };
  }, [live && live.seq]);
  const there = !!pic;
  useLayoutEffect(() => {
    const el = strip.current;
    if (!el) return undefined;
    const fit = () => setRoom(Math.floor(el.clientWidth / MARK_W));
    fit();
    const ms = el.animate ? dur("--dur") : 0;
    if (ms) el.animate([{ height: "0px", opacity: 0 }, { height: el.offsetHeight + "px", opacity: 1 }], { duration: ms, easing: EASE_OUT });
    const watch = new ResizeObserver(fit);
    watch.observe(el);
    return () => watch.disconnect();
  }, [there]);
  useEffect(() => {
    if (!pic || !strip.current) return;
    const whose = new Map(pic.placed);
    const mark = (id) => strip.current.querySelector(`[data-vox="${id}"] .vox-mark`) || strip.current.querySelector('[data-vox="more"] .vox-mark');
    fly(now(), pic.placed.map((p) => p[0]), (rel) => mark(whose.get(rel)), 240);
  }, [pic && pic.seq]);

  const [move, setMove] = useState(null);          // {m, x, y, landed}
  const panel = useRef(null);
  useEffect(() => {
    if (!moved) { setMove(null); return undefined; }
    if (moved.seq === seen.moved) return undefined;
    seen.moved = moved.seq;
    const pick = document.querySelector(".aud-voices");
    if (still() || !pick) return undefined;
    const z = pageZoom(), r = pick.getBoundingClientRect();
    setMove({ m: moved, x: r.left / z, y: r.bottom / z + 6, landed: false });
    return undefined;
  }, [moved && moved.seq]);
  const moving = move && move.m.seq;
  useEffect(() => {
    if (!moving || !panel.current) return undefined;
    let timer = 0, gone = false;
    const to = panel.current.querySelector(".vox-to .vox-mark");
    fly(before(), move.m.rels, () => to, 240).then(() => {
      if (gone) return;
      setMove((x) => (x && x.m.seq === moving ? { ...x, landed: true } : x));
      timer = setTimeout(() => {
        const el = panel.current, ms = el && el.animate ? dur("--dur-fast") : 0;
        if (ms) el.animate([{ opacity: 1 }, { opacity: 0 }], { duration: ms, fill: "forwards" });
        timer = setTimeout(() => setMove((x) => (x && x.m.seq === moving ? null : x)), ms);
      }, REST_MS);
    });
    return () => { gone = true; clearTimeout(timer); };
  }, [moving]);

  const { shown, rest } = pic ? fitMarks(pic.groups, room) : { shown: [], rest: null };
  const side = (g) => html`<${Vox} key=${g.id} id=${g.id} n=${move.landed ? g.now : g.was} name=${g.name} faint=${move.landed && !g.now} known />`;
  return html`${pic ? html`<div class="vox-strip" ref=${strip}><div class="vox-row">${shown.map((g) => html`<${Vox} key=${g.id} ...${g} />`)}${
      rest ? html`<${Vox} key="more" ...${rest} />` : null}</div></div>` : null}${
    move ? html`<div class="vox-panel" key=${"move" + moving} ref=${panel} aria-hidden="true" style=${`left:${move.x}px;top:${move.y}px`}>
      ${move.m.from.map(side)}${move.m.from.length ? html`<span class="vox-arrow">→</span>` : null}<span class="vox-to">${side(move.m.to)}</span></div>` : null}`;
}

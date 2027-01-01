// PAD-2671: watch your agent work.  Each thing an agent reads or changes through PAD is shown where it lives: a dot goes
// from its line in the chat to the tab, the tab opens when the user is not busy elsewhere, the row comes into view, is
// marked as an undo marks it (undomark.js), and a changed value turns from the old one to the new.
//
// The Python half says what happened (webui/agent_watch.py, tabs/agent_panel.py): the event "agent_deed" when a call has
// read or changed something, and the panel's state `mark` when one of them is to be shown on its tab.
//
// The user goes first.  While they type, drag or have a window open, no tab changes and nothing scrolls: the tab's button
// is lit until they go there.  Many changes in a row are a count on that button and no more.
import { html, useEffect, useLayoutEffect, useRef, useState } from "./ui.js";
import { state, useNs, useEvent } from "./store.js";
import { call } from "./rpc.js";
import { markChanged } from "./undomark.js";
import { still, OVERLAYS } from "./motion.js";

export const FLY_MS = 340;         // the dot's way to the tab
export const FLIP_MS = 620;        // the old value turning into the new one
export const RUN = 3;              // more changes than this ...
export const RUN_MS = 1500;        // ... no further apart than this are a run, and a run has ended after as long
const OPEN_MS = 6000;              // how long a tab just opened may take to draw its row
const HANDS_MS = 4000;             // a key or a press keeps the user busy this long
const TYPING_MS = 60000;           // ... and a box being typed in this long, once the window is left
const TELL_MS = 5000;              // how often the app is told that the user is busy still

// ---------------------------------------------------------------- is the user busy?
let handsAt = -1e9, typedAt = -1e9, held = false;
const inPanel = (el) => !!(el && el.closest && el.closest(".ap"));
const isBox = (el) => !!el && (el.isContentEditable || el.tagName === "TEXTAREA" || el.tagName === "SELECT"
  || (el.tagName === "INPUT" && !/^(range|checkbox|radio|button)$/.test(el.type)));

/** The user is in the middle of something in a tab: nothing may take it from under them. */
export function isBusy(now = performance.now()) {
  if (held || now - handsAt < HANDS_MS) return true;
  const el = document.activeElement;
  if (isBox(el) && !inPanel(el) && (document.hasFocus() || now - typedAt < TYPING_MS)) return true;
  return [...document.querySelectorAll(OVERLAYS + ", .menu")].some((x) => !inPanel(x) && x.getClientRects().length);
}

// Tells the app when that changes (it holds the agent's own tab switches back). Always, not only once an agent is at work:
// its first call may be the one that changes the tab, and by then it is too late to ask.
function useBusy() {
  useEffect(() => {
    let told = false, at = 0;
    const tell = () => {
      const busy = isBusy(), now = performance.now();
      if (busy === told && !(busy && now - at > TELL_MS)) return;
      told = busy; at = now;
      call("agentpanel.busy", busy);
    };
    const hands = (e) => {
      if (inPanel(e.target)) return;
      handsAt = performance.now();
      if (e.type === "keydown") typedAt = handsAt;
      if (e.type === "pointerdown") held = true;
      tell();
    };
    const up = () => { held = false; };
    const downs = ["keydown", "pointerdown", "wheel"], ups = ["pointerup", "pointercancel", "dragend", "drop", "blur"];
    downs.forEach((t) => window.addEventListener(t, hands, { capture: true, passive: true }));
    ups.forEach((t) => window.addEventListener(t, up, true));
    const timer = setInterval(tell, 500);
    tell();
    return () => {
      downs.forEach((t) => window.removeEventListener(t, hands, { capture: true }));
      ups.forEach((t) => window.removeEventListener(t, up, true));
      clearInterval(timer);
      held = false;
      if (told) call("agentpanel.busy", false);
    };
  }, []);
}

// ---------------------------------------------------------------- what waits on a tab's button
let news = {};                     // tab -> {n, fill, run, seq}: changes not looked at yet
const heard = new Set();
const tell = () => heard.forEach((fn) => fn());
const put = (ns, x) => { news = { ...news }; if (x) news[ns] = x; else delete news[ns]; tell(); };
export function useNews() {
  const [, force] = useState(0);
  useEffect(() => { const fn = () => force((n) => n + 1); heard.add(fn); return () => heard.delete(fn); }, []);
  return news;
}

/** On a tab's button: how many changes wait there, over a bar that fills; for one or two, a dot. */
export function RailNews({ x }) {
  if (!x) return null;
  return x.run ? html`<span class="am-n">+${x.n}</span><span class="am-fill" aria-hidden="true"><i style=${`transform:scaleX(${x.fill})`}></i></span>`
    : html`<span class="am-new" aria-hidden="true"></span>`;
}

// ---------------------------------------------------------------- the dot and the button it goes to
const button = (ns) => [...document.querySelectorAll(`.rail button[data-ns="${CSS.escape(ns)}"]`)].find((el) => el.getClientRects().length);
const middle = (el) => { const r = el.getBoundingClientRect(); return [r.left + r.width / 2, r.top + r.height / 2]; };

function startOf(row) {
  const line = row && document.querySelector(`.ap [data-ap-row="${CSS.escape(String(row))}"] .ap-tool-i`);
  const list = line && line.closest(".ap-list, .ap");
  if (line && list) {
    const a = line.getBoundingClientRect(), b = list.getBoundingClientRect();
    if (a.height && a.top >= b.top && a.bottom <= b.bottom) return middle(line);
  }
  const btn = document.querySelector(".ap-btn");               // the panel is closed, or the agent works from its own window
  return btn && btn.getClientRects().length ? middle(btn) : null;
}

function light(ns, kind) {
  const el = button(ns);
  if (!el || still() || !el.animate) return;
  const color = getComputedStyle(document.documentElement).getPropertyValue(kind === "read" ? "--ink-3" : "--accent").trim() || "currentColor";
  el.animate([{ boxShadow: `inset 0 0 0 2px ${color}` }, { boxShadow: "inset 0 0 0 2px transparent" }], { duration: 700, easing: "ease-out" });
}

const flights = new Map();         // tab -> when the last dot left for it
function fly(d, then, early = () => {}) {
  const now = performance.now(), from = startOf(d.row), to = button(d.ns);
  const crowded = now - (flights.get(d.ns) || -1e9) < 120;
  if (still() || !from || !to || crowded || document.hidden) { light(d.ns, d.kind); early(); then(); return; }
  flights.set(d.ns, now);
  const dot = document.createElement("div");
  dot.className = "am-dot" + (d.kind === "read" ? " read" : "");
  dot.setAttribute("aria-hidden", "true");
  document.body.appendChild(dot);
  const [x0, y0] = from, r = to.getBoundingClientRect(), x1 = r.left + 19, y1 = r.top + r.height / 2;
  const lift = Math.min(90, Math.abs(x1 - x0) / 7);
  const steps = [];
  for (let i = 0; i <= 12; i++) {
    const t = i / 12, x = x0 + (x1 - x0) * t, y = y0 + (y1 - y0) * t - Math.sin(Math.PI * t) * lift;
    steps.push({ transform: `translate(${x.toFixed(1)}px,${y.toFixed(1)}px) scale(${(1 + .5 * Math.sin(Math.PI * t)).toFixed(2)})` });
  }
  dot.animate(steps, { duration: FLY_MS, easing: "cubic-bezier(.4,0,.3,1)", fill: "forwards" });
  setTimeout(early, FLY_MS * .4);            // a tab takes a moment to open: it starts while the dot is on its way
  // a timer and not the animation's end: a window that is not drawn finishes no animation
  setTimeout(() => { dot.remove(); light(d.ns, d.kind); then(); }, FLY_MS);
}

// ---------------------------------------------------------------- one change, or a run of them
const runs = new Map();            // tab -> {n, last, run, timer}
const here = () => (state.shell || {}).tab;

function count(ns, r) {            // the number climbs to what it is by now, and the bar with it
  const x = news[ns] || {};
  const shown = x.run ? x.n : 0;
  const n = still() ? r.n : Math.min(r.n, shown + Math.max(1, Math.ceil((r.n - shown) / 5)));
  const over = performance.now() - r.last >= RUN_MS && n === r.n;
  put(ns, { run: true, n, fill: over ? 1 : 1 - 1 / (1 + n / 6), seq: r.seq });
  clearTimeout(r.timer);
  if (n < r.n) r.timer = setTimeout(() => count(ns, r), 60);
  else if (!over) r.timer = setTimeout(() => count(ns, r), RUN_MS + 20 - (performance.now() - r.last));
  else {
    runs.delete(ns);
    if (here() === ns) setTimeout(() => { if (here() === ns && !runs.has(ns)) put(ns, null); }, 900);
  }
}

function heardOf(d) {
  if (d.kind === "read") return fly(d, () => {});
  const now = performance.now();
  let r = runs.get(d.ns);
  if (!r || (!r.run && now - r.last > RUN_MS)) runs.set(d.ns, r = { n: 0, run: false, timer: 0 });
  r.n += d.n || 1;
  r.last = now;
  r.seq = d.seq;
  if (r.n > RUN) r.run = true;
  let shown = false;
  return fly(d, () => {
    if (r.run) count(d.ns, r);
    else if (!shown) put(d.ns, { n: r.n, seq: d.seq });
  }, () => {
    if (r.run) return;
    const at = here() === d.ns, busy = isBusy();
    shown = at || !busy;
    if (shown) call("agentpanel.show_deed", d.seq, busy);
  });
}

// ---------------------------------------------------------------- finding the row
const tables = new Set(), books = new Set();
/** For a list that draws only the rows in view (ui.js Table): *reveal(keys)* scrolls to the first of them it has. */
export function revealsRows(ns, reveal) { const x = { ns, reveal }; tables.add(x); return () => tables.delete(x); }
/** For an editor of several pages: *turn(token)* turns to the page that has what the token names. */
export function useTurn(turn) {
  const now = useRef(null);
  now.current = turn;
  useEffect(() => { const x = (token) => now.current && now.current(token); books.add(x); return () => books.delete(x); }, []);
}
/** ... trying each of *pages* until one has it, else back to the one that was open. */
export async function turnTo(pages, page, setPage, has) {
  const drawn = () => new Promise((r) => setTimeout(r, 40));
  for (const p of pages.filter((x) => x !== page)) {
    setPage(p);
    await drawn();
    if (has()) return;
  }
  setPage(page);
}

const PO = { coop_on: "coop-play", hand_on: "handicap", diff_on: "difficulty", comp_on: "prolonged_comp", timed_on: "timed_game", timed_minutes: "timed_game", idle_on: "idle", wqr_on: "wifi_qr",
  cvd_on: "colour_blind", cvd_preset: "colour_blind", cap_on: "captions", cap_look: "captions", spk_on: "spoken_scores",
  insider: "insider", battle: "battle", encounters: "encounters", flipper: "flipper" };
const esc = (k) => CSS.escape(String(k));
const root = (k) => String(k).split(".")[0];
const AT = {
  defaults: (k) => `[data-setting="${esc(k)}"]`,
  svcmenu: (k) => ".sm-key-" + esc(k),
  titleopts: (k) => ".goto-opt-" + esc(k),
  pagemenu: (k) => ".goto-row-" + esc(k),
  color: (k) => `[data-cp="${esc(root(k))}"]`,
  playopts: (k) => (/^lampc/.test(k) ? ".goto-lamp_colours" : ".goto-" + (PO[root(k)] || "none")),
  network: (k) => (k === "feed_on" ? ".goto-score-feed" : `[data-ak="${esc(k)}"]`),
  attractmenu: (k) => (root(k) === "startmenu" ? ".goto-start-menu, .goto-start-menus" : `[data-ak="${esc(k)}"]`),
  modes: (k) => (/^k:/.test(k) ? `.jjpm-row[data-key="${esc(k.slice(2))}"]` : `[data-ak="${esc(k)}"]`),
};
// what holds them all, for one that has no place of its own
let openedAt = -1e9;               // when the tab in the window was opened
const REST = { modes: ".modes-editor, .jjpm-editor" };
const seen = (el) => el.getClientRects().length && !inPanel(el) && !el.closest(".rail");

/** The elements that show *keys* on tab *ns*, those drawn now. */
export function rowsOf(ns, keys) {
  const at = AT[ns] || ((k) => `[data-ak="${esc(k)}"]`);
  const out = new Set();
  keys.forEach((k) => document.querySelectorAll(at(k)).forEach((el) => { if (seen(el)) out.add(el); }));
  return [...out];
}

let drawBlocks = null;             // modes_blocks.js: the elements that show a program's paths, their scripts opened
/** *fn(paths, open)*: what shows them; with *open* their scripts are unfolded first. */
export function drawsBlocks(fn) { drawBlocks = fn; return () => { if (drawBlocks === fn) drawBlocks = null; }; }

function showMark(token) {
  let turned = false, opened = false;
  const begin = performance.now();
  const find = () => {
    if (here() !== token.ns) return [];
    const late = performance.now() - begin;
    let els = [];
    if (token.blocks) {
      if (drawBlocks) { els = drawBlocks(token.keys, !opened && !token.quiet); opened = true; }
    } else els = rowsOf(token.ns, token.keys);
    if (els.length || token.quiet) return els;
    if (late > 1200 && REST[token.ns]) return [...document.querySelectorAll(REST[token.ns])].filter(seen).slice(0, 1);
    tables.forEach((t) => { if (t.ns === token.ns) t.reveal(token.keys); });
    if (!turned && late > 250 && books.size) { turned = true; books.forEach((turn) => turn(token)); }
    return els;
  };
  markChanged(find, { scroll: !token.quiet, wait: OPEN_MS, jump: () => performance.now() - openedAt < 1500,
    then: (els) => { if (els.length === 1 && token.now !== token.was) flip(els[0], token.was, token.now); } });
}

// ---------------------------------------------------------------- the old value turning into the new
const SWITCH = new Set(["On", "Off", "Original"]);     // words of the app's own, which are translated
const said = (el) => (el.tagName === "INPUT" ? (/^(checkbox|radio)$/.test(el.type) ? "" : el.value)
  : el.tagName === "SELECT" ? (el.options[el.selectedIndex] || {}).text || "" : el.childElementCount ? "" : el.textContent).trim();

/** Where in *row* its value stands: what says it now, else its box or switch. */
export function valueBox(row, now) {
  const all = [...row.querySelectorAll("*")].filter((el) => el.getClientRects().length);
  const want = String(now).trim(), end = want.split(/[\\/]/).pop();
  return (want && (all.find((el) => said(el) === want) || all.find((el) => said(el) === end)))
    || all.find((el) => /^(INPUT|SELECT|TEXTAREA)$/.test(el.tagName)) || null;
}

function flip(row, was, now) {
  const at = valueBox(row, now);
  if (still() || !at || !document.body.animate) return;
  const box = (at.closest(".field, .chk") || at), r = box.getBoundingClientRect();
  if (!r.width || !r.height) return;
  const wide = Math.max(r.width + 16, 54), over = document.createElement("div");
  over.className = "am-flip";
  over.setAttribute("aria-hidden", "true");
  over.style.cssText = `left:${r.left - 8}px;top:${r.top}px;width:${wide}px;height:${r.height}px;font:${getComputedStyle(at).font}`;
  const face = (text, cls) => {
    const el = document.createElement("span");
    el.className = cls + (SWITCH.has(text) ? "" : " notr");
    el.textContent = text || "–";
    over.appendChild(el);
    return el;
  };
  const a = face(was, "was"), b = face(now, "now");
  document.body.appendChild(over);
  const half = FLIP_MS / 2, up = "perspective(300px) rotateX(";
  a.animate([{ transform: up + "0)" }, { transform: up + "0)", offset: .45 }, { transform: up + "90deg)" }], { duration: half, easing: "ease-in", fill: "forwards" });
  b.animate([{ transform: up + "-90deg)" }, { transform: up + "0)" }], { duration: half, delay: half, easing: "ease-out", fill: "both" });
  const end = performance.now() + FLIP_MS + 120, x = r.left, y = r.top;
  const look = () => {              // gone when it is done, or the row has moved from under it
    const q = box.getBoundingClientRect();
    if (performance.now() > end || !box.isConnected || Math.abs(q.left - x) > 1 || Math.abs(q.top - y) > 1) return over.remove();
    return setTimeout(look, 30);
  };
  look();
}

// ---------------------------------------------------------------- always in the window
export function AgentMotion() {
  const a = useNs("agentpanel"), shell = useNs("shell");
  const mark = a.mark || { seq: 0 };
  useBusy();
  useEvent("agent_deed", (m) => heardOf(m.deed), []);
  const last = useRef(null);
  useEffect(() => {
    if (last.current !== null && mark.seq !== last.current && (mark.keys || []).length) showMark(mark);
    last.current = mark.seq;
  }, [mark.seq]);
  // the user went to a tab that was lit: what waited there is shown; a run's count has been seen
  useLayoutEffect(() => {
    const ns = shell.tab, x = news[ns];
    openedAt = performance.now();
    if (!x || runs.has(ns) && runs.get(ns).run) return;
    put(ns, null);
    if (!x.run) call("agentpanel.show_deed", x.seq);
  }, [shell.tab]);
  return null;
}

// The page's copy of the UI state, kept in step with Python.
//
//   state[ns]   one object per tab / the shell ("shell", "extract", ...)
//   logLines    the current manufacturer's log
//
// Python publishes "state" patches (only the keys that changed), "item" and
// "items" updates (rows of a list), log lines and a few one-off events; this
// module applies them and re-renders whoever uses the keys that changed.
//
//   const s = useNs("extract")        // re-renders when a key it reads changes
//   const shell = useNs("shell")
//   onEvent("open_dialog", e => ...)  // one-off events

import { useEffect, useLayoutEffect, useRef, useState } from "../vendor/preact-htm.js";

const params = new URLSearchParams(location.search);
export const TOKEN = params.get("t") || "";
export const POLL = params.get("poll") === "1";

// ---- calls (PAD-2819) ------------------------------------------------------
// A call goes to a port of its own once that has answered here(): a paused player can keep one of the few connections the
// window has to the page's port, and with the last one taken no click arrived (server.py).  A call that was sent is never
// sent again on the other port: it would run twice.
let callsAt = "";
export let leaving = false;        // the page is on its way out (core/refresh.js): a call that ends now is no news
export function setLeaving(v) { leaving = v; }

export async function findCallsPort() {
  const port = window.__padCalls;
  if (!port) return;
  const at = location.protocol + "//" + location.hostname + ":" + port;
  const gone = new AbortController();
  const timer = setTimeout(() => gone.abort(), 3000);
  try {
    const r = await fetch(at + "/api/here?t=" + encodeURIComponent(TOKEN), { signal: gone.signal });
    if (r.ok && (await r.json()).ok) callsAt = at;
  } catch (err) { /* calls stay on the page's own port */ }
  clearTimeout(timer);
}

// The other port is another origin: with the token in the address and a plain text body the engine does not ask for leave
// first (a preflight).
export async function post(path, body, { own = false, signal } = {}) {
  const away = callsAt && !own;
  const r = await fetch(away ? callsAt + path + "?t=" + encodeURIComponent(TOKEN) : path, {
    method: "POST",
    headers: away ? {} : { "Content-Type": "application/json", "X-PAD-Token": TOKEN },
    body: JSON.stringify(body),
    signal,
  });
  return r.json();
}

export const state = {};
export let logLines = [];
let seq = 0;
const nsListeners = new Map();     // ns -> Set(fn)
const logListeners = new Set();
const eventListeners = new Map();  // type -> Set(fn)
let connected = false;
const connListeners = new Set();

// PAD-1546: when each namespace, and each key of it, last changed (a count of
// all changes), so a component that subscribes after its render can tell it
// missed one
let changes = 0;
const nsChanged = new Map();       // ns -> count at its last change
const keyChanged = new Map();      // ns -> Map(key -> count at its last change)
let logVersion = 0;

// The keys in *keys* of *ns* are new: tell whoever listens to the namespace.
function emitNs(ns, keys) {
  changes += 1;
  nsChanged.set(ns, changes);
  if (!keyChanged.has(ns)) keyChanged.set(ns, new Map());
  const at = keyChanged.get(ns);
  for (const k of keys) at.set(k, changes);
  const set = nsListeners.get(ns);
  if (set) for (const fn of [...set]) fn(keys);
}

export function subscribe(ns, fn) {
  if (!nsListeners.has(ns)) nsListeners.set(ns, new Set());
  nsListeners.get(ns).add(fn);
  return () => nsListeners.get(ns).delete(fn);
}

// What a component gets from useNs (PAD-2283): the namespace as it is NOW,
// noting each key it is asked for in *sub*.  A spread or Object.keys asks for
// all of them.  The notes only grow, so a part of the page that is shut for a
// moment, or a handler that read a key once, costs a redraw and never misses
// one.  A child given this object notes its keys for the component it is from:
// one that shows something busy calls useNs itself.
function watched(ns, sub) {
  const space = () => state[ns] || {};
  return new Proxy({}, {
    get(_, k) {
      if (typeof k === "string") sub.keys.add(k);
      return space()[k];
    },
    has(_, k) {
      if (typeof k === "string") sub.keys.add(k);
      return k in space();
    },
    ownKeys() { sub.all = true; return Reflect.ownKeys(space()); },
    getOwnPropertyDescriptor(_, k) {
      if (typeof k === "string") sub.keys.add(k);
      const d = Reflect.getOwnPropertyDescriptor(space(), k);
      return d && { ...d, configurable: true };
    },
    set(_, k, v) { (state[ns] || (state[ns] = {}))[k] = v; return true; },
  });
}

// PAD-1546: the subscription is made in the same task as the render (a layout
// effect: a plain effect waits for the next frame, and a hidden window's for a
// second), and a change that came in between still re-renders.  The shell
// once stayed on "Starting..." when the last project finished opening in that
// gap, until some later change happened to re-render it.
export function useNs(ns) {
  const [, force] = useState(0);
  const ref = useRef(null);
  let sub = ref.current;
  if (!sub || sub.ns !== ns) sub = ref.current = { ns, keys: new Set(), all: false, view: null, made: -1, drawn: 0 };
  sub.drawn = changes;
  // a new object only when the namespace changed, for whoever compares it
  const now = nsChanged.get(ns) || 0;
  if (!sub.view || sub.made !== now) { sub.view = watched(ns, sub); sub.made = now; }
  useLayoutEffect(() => {
    const off = subscribe(ns, (keys) => {
      if (sub.all || keys.some((k) => sub.keys.has(k))) force((n) => n + 1);
    });
    const at = keyChanged.get(ns) || new Map();
    const missed = (k) => (at.get(k) || 0) > sub.drawn;
    if (sub.all ? (nsChanged.get(ns) || 0) > sub.drawn : [...sub.keys].some(missed)) force((n) => n + 1);
    return off;
  }, [ns]);
  return sub.view;
}

export function useLog() {
  const [, force] = useState(0);
  const seen = useRef(0);
  seen.current = logVersion;
  useLayoutEffect(() => {
    const fn = () => force((n) => n + 1);
    logListeners.add(fn);
    if (logVersion !== seen.current) fn();
    return () => logListeners.delete(fn);
  }, []);
  return logLines;
}

export function onEvent(type, fn) {
  if (!eventListeners.has(type)) eventListeners.set(type, new Set());
  eventListeners.get(type).add(fn);
  return () => eventListeners.get(type).delete(fn);
}

export function useEvent(type, fn, deps = []) {
  useEffect(() => onEvent(type, fn), deps);
}

export function useConnected() {
  const [c, setC] = useState(connected);
  useEffect(() => {
    const fn = (v) => setC(v);
    connListeners.add(fn);
    setC(connected);
    return () => connListeners.delete(fn);
  }, []);
  return c;
}

function setConnected(v) {
  if (connected === v) return;
  connected = v;
  for (const fn of connListeners) fn(v);
}

function emitLog() {
  logVersion += 1;
  for (const fn of [...logListeners]) fn();
}

let logMaxId = 0;

// A BURST OF LOG LINES IS ONE REDRAW (PAD-505, DragonRR: "when I run emulate
// it is still hanging staging files with no way to know it is doing
// anything").  Each line used to copy the whole log and redraw the pane, and
// Emulate's Start converting Godzilla's 5,811 pictures sends 11,622 lines as
// fast as it converts them: on a busy PC the page fell minutes behind, with
// the State line and every click queued behind log redraws (a page throttled
// to a sixth of this PC's speed took 65 s to answer).  Lines now wait here and
// go into the log together, once a frame - or every 100 ms when the page is
// hidden and gets no frames.
let logPending = [];
let logFlushDue = false;

function queueLog(line) {
  logPending.push(line);
  if (logFlushDue) return;
  logFlushDue = true;
  if (typeof requestAnimationFrame === "function") requestAnimationFrame(flushLog);
  setTimeout(flushLog, 100);
}

function flushLog() {
  logFlushDue = false;
  if (!logPending.length) return;
  const add = logPending;
  logPending = [];
  const all = logLines.concat(add);
  logLines = all.length > 5000 ? all.slice(-4000) : all;
  emitLog();
}

// lines still waiting that a fresh copy of the log already holds
function dropPendingUpTo(maxId) {
  logPending = logPending.filter((l) => l.id > maxId);
}

// ROWS WAIT FOR THE FRAME TOO (PAD-2283).  Each row update copied its whole
// list and redrew the tab: a scan reading the lengths of 6,000 sounds did that
// 6,000 times.  They now go in together, once a frame, with one copy of the
// list.  Whatever else arrives keeps its place: a "state" for the same
// namespace, or a one-off event, puts the waiting rows in first.
let rowsPending = [];              // {ns, key, rows: [[index, row], ...]}
let rowsFlushDue = false;
// On a slow computer one redraw of a tab takes many frames, and rows landing
// every frame left no time for a click.  The next rows wait three times as long
// as the last ones took to draw (half a second at most).
let rowsReadyAt = 0;

let rowsFrame = 0, rowsTimer = 0;

function queueRows(ns, key, rows) {
  rowsPending.push({ ns, key, rows });
  if (!rowsFlushDue) rowsSoon();
}

function rowsSoon() {
  rowsFlushDue = true;
  const wait = rowsReadyAt - performance.now();
  if (wait <= 16 && typeof requestAnimationFrame === "function") rowsFrame = requestAnimationFrame(landRows);
  rowsTimer = setTimeout(landRows, wait > 16 ? wait : 100);
}

function landRows() {
  if (rowsFrame) cancelAnimationFrame(rowsFrame);
  clearTimeout(rowsTimer);
  rowsFrame = 0;
  const t0 = performance.now();
  flushRows();
  // the redraw is a microtask of this task: a new task starts after it
  setTimeout(() => {
    const now = performance.now();
    rowsReadyAt = now + Math.min(500, 3 * (now - t0));
    rowsFlushDue = false;
    if (rowsPending.length) rowsSoon();
  }, 0);
}

function flushRows(only) {
  if (!rowsPending.length) return;
  const mine = only === undefined ? rowsPending : rowsPending.filter((p) => p.ns === only);
  if (!mine.length) return;
  rowsPending = only === undefined ? [] : rowsPending.filter((p) => p.ns !== only);
  const byNs = new Map();
  for (const p of mine) {
    if (!byNs.has(p.ns)) byNs.set(p.ns, {});
    putRows(p.ns, byNs.get(p.ns), p.key, p.rows);
  }
  for (const [ns, lists] of byNs) {
    const keys = Object.keys(lists);
    if (!keys.length) continue;
    state[ns] = { ...state[ns], ...lists };
    emitNs(ns, keys);
  }
}

// *rows* into a copy of the list state[ns][key]; *lists* holds the copies made so far
function putRows(ns, lists, key, rows) {
  const old = (state[ns] || {})[key];
  if (!lists[key]) {
    if (!Array.isArray(old)) return;
    lists[key] = old.slice();
  }
  const list = lists[key];
  for (const [i, row] of rows) if (i >= 0 && i < list.length) list[i] = row;
}

function currentMfr() {
  return (state.shell && state.shell.mfr && state.shell.mfr.key) || "";
}

function apply(e) {
  switch (e.t) {
    case "state": {
      flushRows(e.ns);
      const old = state[e.ns] || {};
      const patch = { ...e.patch };
      // a long list with few rows changed comes as those rows
      const lists = {};
      for (const [key, rows] of Object.entries(e.items || {})) putRows(e.ns, lists, key, rows);
      Object.assign(patch, lists);
      state[e.ns] = e.replace ? patch : { ...old, ...patch };
      emitNs(e.ns, e.replace ? [...new Set([...Object.keys(old), ...Object.keys(patch)])] : Object.keys(patch));
      break;
    }
    case "item": {
      queueRows(e.ns, e.key, [[e.index, e.value]]);
      break;
    }
    case "items": {
      queueRows(e.ns, e.key, e.rows);
      break;
    }
    case "log": {
      if (e.mfr !== currentMfr()) break;
      if (e.line.id <= logMaxId) break;
      logMaxId = e.line.id;
      queueLog(e.line);
      break;
    }
    case "log_update": {
      if (e.mfr !== currentMfr()) break;
      const p = logPending.findIndex((l) => l.id === e.id);
      if (p >= 0) {
        logPending[p] = { ...logPending[p], text: e.text, level: e.level };
        break;
      }
      const i = logLines.findIndex((l) => l.id === e.id);
      if (i >= 0) {
        logLines = logLines.slice();
        logLines[i] = { ...logLines[i], text: e.text, level: e.level };
        emitLog();
      }
      break;
    }
    case "log_reset": {
      reloadLog();
      break;
    }
    default:
      flushRows();
      break;
  }
  const set = eventListeners.get(e.t);
  if (set) for (const fn of [...set]) {
    try { fn(e); } catch (err) { console.error(err); }
  }
}

// ---- a patch the page waits for (PAD-2295) ---------------------------------
// holdPatch(test, run): the next event test(event, state) picks waits, with
// everything after it and in order, until run's release() is called: a page
// that opens with a motion needs its old look one frame longer.  Used once.
// A release that never comes happens by itself after HOLD_MS, and a hold
// nothing matched (the switch was refused) is dropped after HOLD_WAIT_MS.
// ready(event): a page that comes in pieces.  run waits for the piece ready
// picks (and what follows right behind it), READY_MS at the longest.
const HOLD_MS = 300, HOLD_WAIT_MS = 5000, READY_MS = 1500, BEHIND_MS = 25;
let hold = null;

export function holdPatch(test, run, ready = null) {
  flushHold();
  hold = { test, run, ready, until: Date.now() + HOLD_WAIT_MS, queue: null, release: null };
}

function flushHold() {
  if (hold && hold.release) hold.release();
  hold = null;
}

function receive(e) {
  if (hold && hold.queue) { hold.queue.push(e); hold.look(e); return; }
  if (hold && Date.now() > hold.until) hold = null;
  if (!hold || !hold.test(e, state)) { apply(e); return; }
  const h = hold;
  h.queue = [e];
  let timer = null;
  h.release = () => {
    if (!h.queue) return;
    const events = h.queue;
    h.queue = null;
    clearTimeout(timer);
    if (hold === h) hold = null;
    for (const x of events) {
      try { apply(x); } catch (err) { console.error(err, x); }
    }
  };
  const go = () => {
    clearTimeout(timer);
    h.look = () => {};
    if (!h.queue) return;
    timer = setTimeout(h.release, HOLD_MS);
    h.run(h.release);
  };
  h.look = (x) => {
    if (!h.ready(x)) return;
    h.look = () => {};
    clearTimeout(timer);
    timer = setTimeout(go, BEHIND_MS);
  };
  if (!h.ready) { go(); return; }
  timer = setTimeout(go, READY_MS);
  h.look(e);
}

async function reloadLog() {
  try {
    const j = await post("/api", { m: "ui.log_history", a: [] });
    if (j.ok) {
      logLines = j.r || [];
      logMaxId = logLines.reduce((m, l) => Math.max(m, l.id || 0), 0);
      dropPendingUpTo(logMaxId);
      logMaxId = logPending.reduce((m, l) => Math.max(m, l.id || 0), logMaxId);
      emitLog();
    }
  } catch (err) { console.error(err); }
}

export async function loadAll() {
  const r = await fetch(callsAt + "/api/state?t=" + encodeURIComponent(TOKEN));
  if (!r.ok) throw new Error("state " + r.status);
  const j = await r.json();
  flushHold();            // older than what was just read
  rowsPending = [];
  const before = new Map(Object.keys(state).map((ns) => [ns, Object.keys(state[ns] || {})]));
  for (const k of Object.keys(state)) delete state[k];
  Object.assign(state, j.state || {});
  seq = j.seq || 0;
  logLines = j.log || [];
  logMaxId = logLines.reduce((m, l) => Math.max(m, l.id || 0), 0);
  dropPendingUpTo(logMaxId);
  logMaxId = logPending.reduce((m, l) => Math.max(m, l.id || 0), logMaxId);
  for (const ns of new Set([...before.keys(), ...Object.keys(state)])) {
    emitNs(ns, [...new Set([...(before.get(ns) || []), ...Object.keys(state[ns] || {})])]);
  }
  emitLog();
}

// ---- the event stream ------------------------------------------------------
let es = null;
let longPoll = false;
let line = 0;                      // which connect() the stream belongs to: one that was let go stays shut
let guard = 0;

// Let the event stream go; connect() opens it again where it was.
export function disconnect() {
  line += 1;
  clearTimeout(guard);
  if (es) es.close();
  es = null;
}

export function connect() {
  disconnect();
  const mine = line;
  if (POLL) return pollLoop();
  if (longPoll || typeof EventSource === "undefined") return longPollLoop();
  let opened = false;
  let failures = 0;
  es = new EventSource("/events?t=" + encodeURIComponent(TOKEN) + "&since=" + seq);
  // An engine whose EventSource never opens on this server (seen in a
  // WKWebView) falls back to long polling, which works everywhere.
  guard = setTimeout(() => {
    if (!opened) { es.close(); longPoll = true; longPollLoop(); }
  }, 4000);
  es.onopen = () => { opened = true; failures = 0; clearTimeout(guard); setConnected(true); };
  es.onmessage = (m) => {
    if (!opened) { opened = true; clearTimeout(guard); setConnected(true); }
    seq = Number(m.lastEventId) || seq;
    try { receive(JSON.parse(m.data)); } catch (err) { console.error(err, m.data); }
  };
  es.addEventListener("gap", async () => {
    es.close();
    await loadAll();
    if (mine === line) connect();
  });
  es.onerror = () => {
    setConnected(false);
    failures += 1;
    if (!opened && failures >= 2) {
      clearTimeout(guard); es.close(); longPoll = true; longPollLoop();
    }
    // otherwise EventSource reconnects by itself with Last-Event-ID
  };
}

// Long polling: each request waits up to 20 s for events after seq.
async function longPollLoop() {
  const mine = line;
  while (mine === line) {
    try {
      const r = await fetch("/events?poll=1&wait=20&t=" + encodeURIComponent(TOKEN) + "&since=" + seq);
      if (!r.ok) throw new Error("events " + r.status);
      const j = await r.json();
      if (mine !== line) return;
      setConnected(true);
      if (j.gap) { await loadAll(); continue; }
      for (const ev of j.events) { seq = ev.seq; receive(ev.e); }
    } catch (err) {
      setConnected(false);
      await new Promise((res) => setTimeout(res, 1000));
    }
  }
}

// Poll mode (captures, tests): short polls, then stop when asked.
let pollStop = false;
export function stopPolling() { pollStop = true; }
async function pollLoop() {
  const mine = line;
  setConnected(true);
  while (!pollStop && mine === line) {
    try {
      const r = await fetch("/events?poll=1&wait=0.3&t=" + encodeURIComponent(TOKEN) + "&since=" + seq);
      const j = await r.json();
      if (j.gap) { await loadAll(); continue; }
      for (const ev of j.events) { seq = ev.seq; receive(ev.e); }
    } catch (err) {
      setConnected(false);
      await new Promise((res) => setTimeout(res, 500));
    }
  }
}

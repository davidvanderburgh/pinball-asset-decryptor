// Calling Python.
//
//   await call("extract.browse_input")          // positional args
//   await call("ui.set", "extract", "input", v) // set a field
//   await callk("audio.pick", {rel, path})      // keyword args
//   setField("extract", "input", value)          // debounced ui.set
//
// A failing call shows a toast with Python's message and resolves to
// undefined (so a button handler never has to catch).

import { leaving, post } from "./store.js";

let toastHook = null;
export function onCallError(fn) { toastHook = fn; }

export async function raw(m, a = [], k = null) {
  return post("/api", k ? { m, a, k } : { m, a });
}

// PAD-2411: what is sent a moment after the last change (an editor's save, a typed field) waits here. Any call sends
// it first, so opening another mode, Try it or a build never runs ahead of a change just made, and none is lost.
const unsent = new Set();
export function holdUnsent(send) { unsent.add(send); }
export function dropUnsent(send) { unsent.delete(send); }

export async function sendUnsent() {
  while (unsent.size) {                   // again when sending one makes another: a script read is then a program to save
    const due = [...unsent];
    unsent.clear();                       // before they run: each one is a call itself
    await Promise.all(due.map((send) => send()));
  }
}

export const underway = new Set();        // the calls not answered yet: Refresh waits a moment for the last ones

export function call(m, ...a) {
  const c = callNow(m, a);
  underway.add(c);
  const done = () => underway.delete(c);
  c.then(done, done);
  return c;
}

async function callNow(m, a) {
  await sendUnsent();
  try {
    const j = await post("/api", { m, a });
    if (!j.ok) {
      console.error(m, j.error, j.trace || "");
      if (toastHook) toastHook(j.error || "That did not work.", m);
      return undefined;
    }
    return j.r;
  } catch (err) {
    if (leaving) return undefined;
    console.error(m, err);
    if (toastHook) toastHook("Lost contact with the app (" + err.message + ").", m);
    return undefined;
  }
}

export async function callk(m, k) {
  try {
    const j = await post("/api", { m, a: [], k });
    if (!j.ok) {
      console.error(m, j.error, j.trace || "");
      if (toastHook) toastHook(j.error || "That did not work.", m);
      return undefined;
    }
    return j.r;
  } catch (err) {
    if (leaving) return undefined;
    if (toastHook) toastHook("Lost contact with the app (" + err.message + ").", m);
    return undefined;
  }
}

export async function reply(id, v) {
  return post("/api/reply", { id, v });
}

const pending = new Map();
// Send a field edit after the user pauses (typing), or at once (flush=true).
export function setField(ns, key, value, { delay = 250, flush = false } = {}) {
  const k = ns + "." + key;
  const prev = pending.get(k);
  if (prev) { clearTimeout(prev.timer); dropUnsent(prev.send); }
  pending.delete(k);
  if (flush || delay <= 0) return call("ui.set", ns, key, value);
  const send = () => {
    clearTimeout(mine.timer);
    dropUnsent(send);
    if (pending.get(k) === mine) pending.delete(k);
    return call("ui.set", ns, key, value);
  };
  const mine = { send, timer: setTimeout(send, delay) };
  pending.set(k, mine);
  holdUnsent(send);                       // PAD-2411: typed for the mode that is open now, not the one opened next
  return Promise.resolve(true);
}

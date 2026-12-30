// PAD-2608: what the TV page and the stream overlay share. Both are served on their own (core/phone_page.py); everything
// they say is in LIVE_TEXT there, which also sends the words in the app's language.
import { counter } from "./countup.js";

export const $ = (id) => document.getElementById(id);
const WORDS = JSON.parse($("words").textContent);
export const LANG = document.documentElement.lang;
export const t = (text, ...values) => {
  let i = 0;
  return (WORDS[text] || text).replace(/\{\}/g, () => String(values[i++]));
};

export function say(el, text) {
  if (el.textContent !== (text || "")) el.textContent = text || "";
  el.hidden = !text;
}

export function node(tag, cls, text) {
  const el = document.createElement(tag);
  if (cls) el.className = cls;
  if (text !== undefined) el.textContent = text;
  return el;
}

export const digits = (text) => BigInt(text).toLocaleString(LANG);
// short: the next score may come a second later
export const countScore = counter({ ms: 350, format: (n) => n.toLocaleString(LANG) });
export const nameOf = (names, i) => names[i] || t("Player {}", i + 1);

// Asks for the state for ever. The server answers at once when a machine has sent something, else after a few seconds.
// draw(state) gets each answer, lost(seconds) how long there has been none.
// where: the address to ask, with its own question or not.
export async function follow(draw, lost, where = "/live/state") {
  let rev = 0, since = performance.now();
  for (;;) {
    const asked = performance.now(), stop = new AbortController(), timer = setTimeout(() => stop.abort(), 9000);
    let state = null;
    try {
      const res = await fetch(`${where}${where.includes("?") ? "&" : "?"}after=${rev}`, { cache: "no-store", signal: stop.signal });
      if (res.ok) state = await res.json();
    } catch { /* told to lost() */ }
    clearTimeout(timer);
    const now = performance.now();
    if (state) {
      const same = state.rev === rev;
      rev = state.rev;
      since = now;
      draw(state);
      // too many screens wait already, so the server did not let this one
      if (same && now - asked < 1000) await new Promise((done) => setTimeout(done, 1000));
    } else {
      lost((now - since) / 1000);
      await new Promise((done) => setTimeout(done, 1500));
    }
  }
}

// The Refresh button (PAD-2819): loads the window again when it has stopped responding.
//
// A plain reload needs a connection to the app, and the frozen window may have none left, so what holds them is let go
// first.  Then the app is asked whether it still answers (webui/refresh.py).  It does: the page loads again, and
// everything comes back from Python.  It does not: a reload would bring back a page just as dead, so a box says so, and
// offers to start PAD again.

import { html, render, useEffect, useState, Button, Icon, Spinner } from "./ui.js";
import { connect, disconnect, post, setLeaving } from "./store.js";
import { sendUnsent, underway } from "./rpc.js";
import { letGo, playersIn } from "./letgo.js";

const TYPED_MS = 800;       // for what was typed a moment ago to go out
const ASK_MS = 4500;        // the app answers this one within 3 s even when it is stuck
const AGAIN_MS = 1500;

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
let busy = false;
const listeners = new Set();

export function useRefreshing() {
  const [on, set] = useState(busy);
  useEffect(() => { listeners.add(set); return () => listeners.delete(set); }, []);
  return on;
}
function setBusy(v) { busy = v; for (const fn of listeners) fn(v); }

// On the page's own port, which has just been freed: the calls a stuck app never answered may hold the other one.
async function ask(path, body, ms = ASK_MS) {
  const gone = new AbortController();
  const timer = setTimeout(() => gone.abort(), ms);
  try { return await post(path, body, { own: true, signal: gone.signal }); }
  catch (err) { return null; }
  finally { clearTimeout(timer); }
}

// A field saves what was typed when it is left, which a click on the button does by itself and F5 does not.
async function sendTyped() {
  const before = new Set(underway);
  const at = document.activeElement;
  if (at && at !== document.body) at.blur();
  await sleep(0);
  await sendUnsent();
  await Promise.allSettled([...underway].filter((c) => !before.has(c)));
}

export async function refresh() {
  if (busy) { if (waiting) showBox(last); return; }      // Keep waiting was pressed: the box again
  setBusy(true);
  await Promise.race([sendTyped().catch(() => { /* it is why we are here */ }), sleep(TYPED_MS)]);
  setLeaving(true);
  disconnect();
  for (const el of playersIn([document.body])) letGo(el);
  window.stop();
  let now = await ask("/api/refresh", { first: true });
  if (now && now.loop) { location.reload(); return; }
  showBox(now);
  while (true) {                          // it may only have been busy: back by itself the moment it answers
    await sleep(AGAIN_MS);
    if (restarting) return;
    now = await ask("/api/refresh", {});
    if (restarting) return;
    if (now && now.loop) { setLeaving(true); location.reload(); return; }
    last = now;
    if (box) showBox(now);
  }
}

// ---- the box: drawn here, not by Python's dialogs, which need the app to answer
let box = null, restarting = false, waiting = false, last = null;

function showBox(now) {
  waiting = false;
  last = now;
  if (!box) { box = document.createElement("div"); document.body.append(box); }
  render(html`<${StuckBox} now=${now} />`, box);
}

function wait() {
  render(null, box);
  box.remove();
  box = null;
  waiting = true;
  setLeaving(false);
  connect();                              // the log and the progress go on showing meanwhile
}

async function restart() {
  restarting = true;
  showBox({});
  const r = await ask("/api/restart", {});
  if (!r || !r.ok) { restarting = false; showBox(null); }
}

function StuckBox({ now }) {
  const title = restarting ? "Restarting PAD…" : now ? "PAD is busy or stuck" : "PAD is not answering";
  return html`<div class="scrim rf-box"><div class="modal" role="alertdialog" aria-modal="true" aria-label=${title}>
    <div class="hd"><span class="icon-w"><${Icon} name="warn" cls="lg" /></span><span class="h2">${title}</span></div>
    <div class="bd">
      ${restarting ? html`<div class="msg">This window closes, and a new one opens in a moment.</div>`
    : now ? html`
        <div class="msg">It has not answered for a few seconds. If it is only busy, this window comes back by itself when it is done.</div>
        ${now.running ? html`<div class="msg rf-job">A job is running. Restarting PAD stops it.</div>` : null}`
    : html`<div class="msg">Close PAD and open it again. If its window does not close, force it to quit.</div>`}
      ${restarting || now ? html`<div class="rf-busy"><${Spinner} /> <span>${restarting ? "Closing…" : "Waiting for an answer…"}</span></div>` : null}
    </div>
    ${restarting || !now ? null : html`<div class="ft">
      <${Button} cls="rf-restart" onClick=${restart}>Restart PAD<//>
      <${Button} kind="primary" cls="rf-wait" onClick=${wait}>Keep waiting<//></div>`}
  </div></div>`;
}

// F5 and Ctrl+R (Cmd+R on a Mac), which would be the engine's own bare reload
export function refreshKey(e) {
  const mod = e.ctrlKey || e.metaKey, r = mod && !e.altKey && !e.shiftKey && e.key.toLowerCase() === "r";
  if (!r && (e.key !== "F5" || e.altKey)) return;
  if (e.key === "F5" && document.querySelector(".vme")) return;       // the video mode editor plays the phase with it
  e.preventDefault();
  if (!e.repeat) refresh();
}

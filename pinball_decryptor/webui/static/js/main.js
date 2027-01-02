// Boot: load the state, render the shell, follow the event stream.
import { html, render } from "./vendor/preact-htm.js";
import { loadAll, connect, findCallsPort, POLL, stopPolling } from "./core/store.js";
import { Shell, applyZoom } from "./shell.js";
import { dismissPageBoot } from "./core/pageboot.js";
import { startMotion } from "./core/motion.js";
import { startLetGo } from "./core/letgo.js";
import { startTicks } from "./core/ticks.js";
import { call } from "./core/rpc.js";

// PAD-2553: an overnight update waits until nobody has used the app for a while; said at most twice a minute
function tellUsed() {
  let last = 0;
  const used = () => {
    const now = Date.now();
    if (now - last < 30000) return;
    last = now;
    Promise.resolve(call("shellx.used")).catch(() => { /* the app is closing */ });
  };
  for (const kind of ["pointerdown", "keydown", "wheel"]) window.addEventListener(kind, used, { capture: true, passive: true });
}

async function boot() {
  const root = document.getElementById("app");
  try {
    await loadAll();
  } catch (err) {
    root.innerHTML = '<div style="padding:40px;font-family:sans-serif">The app did not answer (' +
      String(err.message || err) + '). Close this window and start the app again.</div>';
    dismissPageBoot();
    return;
  }
  try {
    const z = (window.__padState && window.__padState.zoom) || null;
    if (z) applyZoom(z);
  } catch (e) { /* ignore */ }
  // index.html's bouncing ball stays over the page until the first screen
  // is drawn; the shell and its tab host send it away (core/pageboot.js)
  startMotion();
  startLetGo();
  startTicks();
  render(html`<${Shell} />`, root);
  connect();
  findCallsPort();
  tellUsed();
  // PAD-2541: the screensaver's clock, fetched once the app has long been up
  setTimeout(() => import("./arcade/saver.js").then((m) => m.startSaver()).catch(() => { /* no screensaver */ }), 8000);
  // captures and tests: say when the first render has settled
  const settle = Number(new URLSearchParams(location.search).get("settle") || 0);
  if (POLL && settle > 0) {
    setTimeout(() => { stopPolling(); window.__padReady = true; }, settle);
  } else {
    setTimeout(() => { window.__padReady = true; }, 400);
  }
}

boot();

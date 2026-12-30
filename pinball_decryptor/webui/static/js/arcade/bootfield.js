// Starts the loading screen's bouncing ball and its pinball parts (PAD-2541, bounce.js) in a worker. index.html loads
// this beside the app and never waits for it, and it asks for nothing else on the page. Its first picture covers the
// plain ball that index.html shows until then, and stays the plain ball where a worker can't draw (macOS before 13.3).
// core/pageboot.js ends it with the starting screen.
// After a Restart to update the update window is still up, with a ball of its own in play (PAD-2753): the page then came
// with that window's room (webui/splash_handover.py), the worker draws it and takes the ball over. On every start the
// server is told when the first picture is on the screen, which is when an update window goes.
const el = document.getElementById("page-boot"), q = new URLSearchParams(location.search);
// captures and tests take the starting screen away at once, so there is nothing to draw for (see core/motion.js)
const skip = (navigator.webdriver || q.has("settle")) && q.get("motion") !== "1";
const gone = !el || !!el.dataset.out;
const calm = matchMedia("(prefers-reduced-motion: reduce)").matches, token = q.get("t") || "";
let told = false;
const plain = () => { document.documentElement.classList.remove("pad-carry"); };
const drawn = () => {
  if (told || skip) return;
  told = true;
  requestAnimationFrame(() => requestAnimationFrame(() => fetch("/api/splash", { method: "POST", body: '{"step":"drawn"}',
    headers: { "Content-Type": "application/json", "X-PAD-Token": token } }).catch(() => {})));
};

if (!skip && !gone && typeof Worker === "function" && typeof OffscreenCanvas === "function" && HTMLCanvasElement.prototype.transferControlToOffscreen) {
  const canvas = document.createElement("canvas"), box = () => ({ w: innerWidth, h: innerHeight, dpr: Math.min(3, devicePixelRatio || 1) });
  let look = "";
  try { look = localStorage.getItem("pad.arcade.look") || ""; } catch (e) { /* any look */ }
  canvas.className = "arc-canvas"; canvas.setAttribute("aria-hidden", "true");
  const worker = new Worker(new URL("./bounce.js", import.meta.url), { type: "module", name: "pad-loading" });
  const size = () => worker.postMessage({ type: "size", ...box() });
  // the light theme only gets here as the app does: the ground this began on stays until it has gone, with no flash
  const ground = getComputedStyle(el).backgroundColor;
  el.style.background = ground;
  let covered = null, gone = null, over = null;
  const room = !calm && window.padRoom || null;
  if (!room) plain();
  // the app's first screen waits for the ball to be here, and not for ever
  else { told = true; el.handover = new Promise((done) => { over = done; setTimeout(done, 2500); }); }
  worker.onmessage = ({ data: { type } }) => {
    if (type === "ready") { el.classList.add("lit"); performance.mark("pad-playfield"); drawn(); }
    else if (type === "taken") { performance.mark("pad-handover"); over(); }
    else if (type === "covered" && covered) covered();
    else if (type === "gone" && gone) gone();
  };
  // the plain ball stays
  worker.onerror = () => { if (el.endField) el.endField(); plain(); if (over) { over(); told = false; } drawn(); };
  el.appendChild(canvas);
  const off = canvas.transferControlToOffscreen();
  worker.postMessage({ type: "start", canvas: off, look, seed: Number(q.get("table")) || 0, calm, room, token, ...box() }, [off]);
  addEventListener("resize", size);
  // the app is ready: the picture opens up from the ball (wipe.js). `fade` instead when the worker has no answer in time
  el.leaveField = (end, fade) => {
    const late = setTimeout(() => { covered = null; fade(); }, 250);
    covered = () => {
      clearTimeout(late); covered = null; gone = end;
      el.style.background = "transparent"; worker.postMessage({ type: "go" });
      setTimeout(end, 1500);                                       // whatever happens to the worker
    };
    worker.postMessage({ type: "leave", ground });
  };
  el.endField = () => { el.endField = el.leaveField = null; removeEventListener("resize", size); worker.terminate(); el.classList.remove("lit"); canvas.remove(); };
} else { plain(); drawn(); }

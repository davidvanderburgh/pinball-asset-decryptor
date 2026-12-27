// Starts the loading screen's bouncing ball and its pinball parts (PAD-2541, bounce.js) in a worker. index.html loads
// this beside the app and never waits for it, and it asks for nothing else on the page. Its first picture covers the
// plain ball that index.html shows until then, and stays the plain ball where a worker can't draw (macOS before 13.3).
// core/pageboot.js ends it with the starting screen.
const el = document.getElementById("page-boot"), q = new URLSearchParams(location.search);
// captures and tests take the starting screen away at once, so there is nothing to draw for (see core/motion.js)
const skip = (navigator.webdriver || q.has("settle")) && q.get("motion") !== "1";
const gone = !el || !!el.dataset.out;

if (!skip && !gone && typeof Worker === "function" && typeof OffscreenCanvas === "function" && HTMLCanvasElement.prototype.transferControlToOffscreen) {
  const canvas = document.createElement("canvas"), box = () => ({ w: innerWidth, h: innerHeight, dpr: Math.min(3, devicePixelRatio || 1) });
  let look = "";
  try { look = localStorage.getItem("pad.arcade.look") || ""; } catch (e) { /* any look */ }
  canvas.className = "arc-canvas"; canvas.setAttribute("aria-hidden", "true");
  const worker = new Worker(new URL("./bounce.js", import.meta.url), { type: "module", name: "pad-loading" });
  const size = () => worker.postMessage({ type: "size", ...box() });
  worker.onmessage = () => { el.classList.add("lit"); performance.mark("pad-playfield"); };
  worker.onerror = () => { if (el.endField) el.endField(); };      // the plain ball stays
  el.appendChild(canvas);
  const off = canvas.transferControlToOffscreen();
  worker.postMessage({ type: "start", canvas: off, look, seed: Number(q.get("table")) || 0, calm: matchMedia("(prefers-reduced-motion: reduce)").matches, ...box() }, [off]);
  addEventListener("resize", size);
  el.leaveField = () => worker.postMessage({ type: "leave" });
  el.endField = () => { el.endField = el.leaveField = null; removeEventListener("resize", size); worker.terminate(); el.classList.remove("lit"); canvas.remove(); };
}

// Puts a made-up table on the page (PAD-2541): a canvas filling `host`, played by a worker. A web view that can't draw
// in a worker (macOS before 13.3) plays it on the page instead when `anyway` is set; the loading screen doesn't ask for
// that, because there the page has the app to load.

export const KEYS = { ArrowLeft: -1, KeyZ: -1, ArrowRight: 1, Slash: 1 }, PLUNGE = ["Space", "ArrowDown"];
// The look every table wears (table.js's THEMES); "" = the one it was made with. Kept for the next start too
export const LOOKS = ["", "city", "space", "sea", "desert", "peaks", "circuit"], LOOK = "pad.arcade.look";
export const look = () => { try { const k = localStorage.getItem(LOOK) || ""; return LOOKS.includes(k) ? k : ""; } catch (e) { return ""; } };
// `made`: the look this table was made with, which "" shows already
export const nextLook = (made) => {
  const all = LOOKS.filter((k) => k !== made), on = look(), k = all[(all.indexOf(on === made ? "" : on) + 1) % all.length];
  try { localStorage.setItem(LOOK, k); } catch (e) { /* this time only */ }
  return k;
};

export function openField(host, { mode, seed = 0, calm = false, anyway = false, words, on = () => {} }) {
  const canvas = document.createElement("canvas");
  canvas.className = "arc-canvas";
  canvas.setAttribute("aria-hidden", "true");
  const box = () => ({ w: host.clientWidth || innerWidth, h: host.clientHeight || innerHeight, dpr: Math.min(3, devicePixelRatio || 1) });
  let worker = null, local = null, closed = false, wait = 0;
  const send = (m) => { if (worker) worker.postMessage(m); else if (local) local.message(m); };
  const onSize = () => { clearTimeout(wait); wait = setTimeout(() => send({ type: "size", ...box() }), 120); };
  const start = { type: "start", mode, seed, calm, words, look: look(), ...box() };
  const onPage = async () => {
    const { startArcade } = await import("./engine.js");
    if (!closed) local = startArcade(canvas, start, on);
  };
  const able = typeof Worker === "function" && typeof OffscreenCanvas === "function" && !!canvas.transferControlToOffscreen;
  if (!able && !anyway) return null;
  host.appendChild(canvas);
  if (able) {
    const w = worker = new Worker(new URL("./worker.js", import.meta.url), { type: "module", name: "pad-arcade" });
    w.onmessage = (e) => { if (!closed) on(e.data); };
    w.onerror = () => { if (!closed) on({ type: "failed" }); };
    const off = canvas.transferControlToOffscreen();
    w.postMessage({ ...start, canvas: off }, [off]);
  } else onPage();
  window.addEventListener("resize", onSize);
  return {
    send, canvas,
    close() {
      if (closed) return;
      closed = true;
      clearTimeout(wait);
      window.removeEventListener("resize", onSize);
      send({ type: "stop" });
      if (worker) worker.terminate();
      worker = local = null;
      canvas.remove();
    },
  };
}

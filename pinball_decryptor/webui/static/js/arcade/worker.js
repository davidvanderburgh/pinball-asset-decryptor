// The made-up table in a worker of its own (PAD-2541), so the page is free to load. Ending the worker ends all of it.
// What it shares with the page (core/dots.js, core/lightfx.js) it asks for under an address of its own ("?arcade"): the
// browser makes a second reader of one address wait for the first, up to 20 seconds, and the page must never be second.
import { startArcade } from "./engine.js";
let run = null;
self.onmessage = (e) => {
  const m = e.data;
  if (m.type === "start") run = startArcade(m.canvas, m, (x) => self.postMessage(x));
  else if (run) run.message(m);
};

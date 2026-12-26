// The starting screen's playfield (PAD-2541). index.html loads this beside the app and never waits for it, and it asks
// for nothing more until the app's own code is in. Then a worker makes the table and plays it while the page waits for
// the app. Its first picture covers the plain ball that index.html shows until then. core/pageboot.js ends it with the
// starting screen.
const el = document.getElementById("page-boot");
const q = new URLSearchParams(location.search);
// captures and tests take the starting screen away at once, so there is nothing to make one for (see core/motion.js)
const skip = (navigator.webdriver || q.has("settle")) && q.get("motion") !== "1";
const gone = () => !el || !el.isConnected || !!el.dataset.out;

async function begin() {
  if (gone()) return;
  const { openField } = await import("./field.js");
  if (gone()) return;
  const calm = matchMedia("(prefers-reduced-motion: reduce)").matches;
  const field = openField(el, {
    mode: "loading", calm, seed: Number(q.get("table")) || 0,
    on: (m) => {
      if (m.type === "ready") { el.classList.add("lit"); performance.mark("pad-playfield"); }
      else if (m.type === "failed") field.close();       // the plain ball stays
    },
  });
  if (field) el.endField = field.close;
}

if (!skip && !gone()) {
  const [nav] = performance.getEntriesByType("navigation");
  const late = document.readyState === "complete" || (nav && nav.domContentLoadedEventStart > 0);
  const go = () => begin().catch(() => { /* the plain ball stays */ });
  if (late) go(); else document.addEventListener("DOMContentLoaded", go, { once: true });
}

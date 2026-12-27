// The starting screen (index.html's #page-boot, a ball bouncing among a few
// pinball parts, or the plain ball until that is drawn) and how it leaves: it fades
// away over the app's first screen, and its worker ends with it.  Called by whatever draws a first screen (the
// shell for the disclaimer and the picker, the tab host once the first tab
// is in); every call after the first does nothing.

const FADE_MS = 450;        // index.html's transition

export function dismissPageBoot() {
  const el = document.getElementById("page-boot");
  if (!el || el.dataset.out) return;
  el.dataset.out = "1"; performance.mark("pad-app-drawn");
  let instant = false;
  try {
    // captures and tests wait for a settled page, never for a fade
    const q = new URLSearchParams(location.search);
    instant = ((!!navigator.webdriver || q.has("settle")) && q.get("motion") !== "1")
      || window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  } catch (e) { /* ignore */ }
  const end = () => { if (el.endField) el.endField(); el.remove(); };
  if (instant) { end(); return; }
  if (el.leaveField) el.leaveField();        // every lamp on as it goes
  el.classList.add("out");
  setTimeout(end, FADE_MS + 40);
}

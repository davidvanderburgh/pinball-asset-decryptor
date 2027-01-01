// PAD-2558: a theme picked: each preview dissolves from what it showed into what the theme shows.
//
//   pickTheme(2)                              // every place that changes the theme calls this
//   <${ThemeFade} shown=${key} busy=${loading} what=${row} />   // last thing drawn inside a preview's box
//
// The new pictures come a moment after the pick (a thumbnail to make, a clip to open, a scene to draw), so the pick lays a
// copy of what the preview shows over it, and the copy fades once the new picture is really there.  Until then nothing
// blinks.  Choosing another row, clip or scene does not fade.  With motion off nothing is copied or held.
import { html, useEffect, useLayoutEffect, useRef } from "./ui.js";
import { call } from "./rpc.js";
import { EASE_OUT, dur } from "./motion.js";

const LIMIT = 2500;                    // the longest a copy stays up waiting for the new picture
const SETTLE = 300;                    // after the pick is answered: a preview still showing the same thing is not going to change

// a third of a second; 0: no motion
export const themeMs = () => (document.hidden ? 0 : Math.round((dur("--dur-slow") * 4) / 3));

const on = new Set();                  // the previews on the page
const left = new Map();                // id -> the copy of a preview taken away while its copy was up (a scene that was playing)
let picks = 0;

export async function pickTheme(n) {
  const mine = ++picks;
  if (themeMs()) for (const f of on) f.hold();
  const got = await call("imgsets.pick", Number(n));
  setTimeout(() => { if (mine === picks) for (const f of on) f.settle(); }, SETTLE);
  return got;
}

const seen = (cs) => cs.display !== "none" && cs.visibility !== "hidden" && Number(cs.opacity) > 0;
const paint = (cs) => (/^(transparent|rgba\(.*, 0\))$/.test(cs.backgroundColor) ? "" : cs.backgroundColor);

// What *box* shows under *cv*, as a canvas, and whether there was a picture in it.  *over*: how much of cv's own copy is
// still up (0..1), for a theme picked while the last one fades.
export function copyOf(box, cv, over = 0) {
  const at = cv.getBoundingClientRect();
  if (at.width < 2 || at.height < 2) return null;
  const k = window.devicePixelRatio || 1;
  const c = document.createElement("canvas");
  c.width = Math.round(at.width * k);
  c.height = Math.round(at.height * k);
  const g = c.getContext("2d");
  g.scale(c.width / at.width, c.height / at.height);
  g.fillStyle = paint(getComputedStyle(box)) || "#000";
  g.fillRect(0, 0, at.width, at.height);
  let some = false;
  for (const el of box.querySelectorAll("img, video, canvas")) {
    if (el === cv || !(cv.compareDocumentPosition(el) & 2)) continue;       // (2: comes before the copy, so is under it)
    const cs = getComputedStyle(el), r = el.getBoundingClientRect();
    if (!seen(cs) || !r.width || !r.height) continue;
    if (el.redraw) el.redraw();                                             // a WebGL canvas can only be read as it is drawn
    // a <video> on its still has no frame of its own to give
    const still = el.still && !el.currentTime && el.paused ? el.still : null;
    const pic = still || el;
    const w = pic.videoWidth || pic.naturalWidth || (pic.tagName === "CANVAS" && pic.width);
    const h = pic.videoHeight || pic.naturalHeight || (pic.tagName === "CANVAS" && pic.height);
    const x = r.left - at.left, y = r.top - at.top;
    g.save();
    const cut = el.classList.contains("wipe-before") ? el : el.closest(".sharp-was");      // (PAD-2766)
    if (cut) {
      g.beginPath();
      g.rect(x, y, (r.width * (parseFloat(cs.getPropertyValue("--split")) || 50)) / 100, r.height);
      g.clip();
    }
    const bg = paint(cs);
    if (bg) { g.fillStyle = bg; g.fillRect(x, y, r.width, r.height); }
    if (w && h) {
      const s = cs.objectFit === "contain" ? Math.min(r.width / w, r.height / h) : 0;
      const pw = s ? w * s : r.width, ph = s ? h * s : r.height;
      if (cs.filter && cs.filter !== "none") g.filter = cs.filter;
      try { g.drawImage(pic, x + (r.width - pw) / 2, y + (r.height - ph) / 2, pw, ph); some = true; } catch (e) { /* not loaded */ }
    }
    g.restore();
  }
  if (over > 0) {
    g.globalAlpha = over;
    g.drawImage(cv, 0, 0, at.width, at.height);
    some = true;
  }
  return { c, some };
}

// One preview's copy, *cv*: held, fading or away.
export function fader(cv) {
  const me = { shown: "", busy: false, what: "", at: null, state: "", id: "", since: 0, limit: LIMIT, anim: null, timer: 0 };
  const put = (c) => { cv.width = c.width; cv.height = c.height; cv.getContext("2d").drawImage(c, 0, 0); };
  const quiet = () => { clearTimeout(me.timer); if (me.anim) { me.anim.onfinish = null; me.anim.cancel(); me.anim = null; } };
  me.drop = () => { quiet(); me.state = ""; cv.style.visibility = "hidden"; };
  const wait = (some) => {
    me.state = "held";
    cv.style.visibility = some ? "visible" : "hidden";      // nothing but words up: they stay until the picture is here
    clearTimeout(me.timer);
    me.timer = setTimeout(me.go, Math.max(0, me.since + me.limit - performance.now()));
  };
  me.hold = () => {
    me.since = performance.now();
    if (me.state === "held") { wait(cv.style.visibility === "visible"); return; }    // the last pick's picture has not come yet
    const got = copyOf(cv.parentElement, cv, me.state === "fading" ? Number(getComputedStyle(cv).opacity) : 0);
    quiet();
    if (!got) { me.drop(); return; }
    put(got.c);
    me.at = me.shown;
    wait(got.some);
  };
  me.go = () => {
    if (me.state !== "held") return;
    const ms = themeMs();
    quiet();
    if (!ms || !cv.animate) { me.drop(); return; }
    me.state = "fading";
    cv.style.visibility = "visible";
    me.anim = cv.animate([{ opacity: 1 }, { opacity: 0 }], { duration: ms, easing: EASE_OUT, fill: "forwards" });
    me.anim.onfinish = me.drop;
  };
  me.settle = () => { if (me.state === "held" && !me.busy && me.shown === me.at) me.drop(); };
  me.now = (shown, busy, what, limit) => {
    const moved = me.what !== what;
    Object.assign(me, { shown, busy, what, limit });
    if (me.state && moved) me.drop();
    else if (me.state === "held" && !busy && shown !== me.at) me.go();
  };
  me.leave = () => {
    if (me.id && me.state === "held" && cv.style.visibility === "visible") left.set(me.id, { c: cv, at: me.at, what: me.what, since: me.since });
    quiet();
  };
  me.adopt = () => {
    const was = left.get(me.id);
    left.delete(me.id);
    if (!was || was.what !== me.what || performance.now() - was.since > me.limit) return;
    put(was.c);
    me.at = was.at;
    me.since = was.since;
    wait(true);
  };
  return me;
}

// shown: names the picture really on screen now; busy: another is on its way; what: the row, clip or scene (another one: no
// fade); id: for a preview whose player and still are two components, so that one's copy goes on in the other; limit: how
// long its new picture may take.
export function ThemeFade({ shown = "", busy = false, what = "", id = "", limit = LIMIT }) {
  const ref = useRef(null), me = useRef(null);
  useLayoutEffect(() => {
    const cv = ref.current, box = cv.parentElement;
    const f = me.current = fader(cv);
    Object.assign(f, { id, what, limit });
    if (id) f.adopt();
    on.add(f);
    const drop = () => f.drop(), go = () => f.go();      // a hand on the preview works on what is there; Play shows its film
    box.addEventListener("pointerdown", drop, true);
    box.addEventListener("keydown", drop, true);
    box.addEventListener("play", go, true);
    return () => {
      on.delete(f);
      f.leave();
      box.removeEventListener("pointerdown", drop, true);
      box.removeEventListener("keydown", drop, true);
      box.removeEventListener("play", go, true);
    };
  }, []);
  useEffect(() => { me.current.now(shown, busy, what, limit); });
  return html`<canvas class="theme-fade" ref=${ref} aria-hidden="true"></canvas>`;
}

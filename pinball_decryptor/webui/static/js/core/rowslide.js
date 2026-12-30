// Rows of a virtual list slide to their new place when it is sorted, filtered or a group opens or folds (PAD-2299).
//
// Table (ui.js) calls before() while it renders and after() once the new rows are in the page. Only rows in view move:
// where each one was comes from its index in the old list, so a row that was thousands of lines away comes in from the
// edge. A row new to the list starts under the kept row above it, which is what unrolls a group from its header. Rows
// that left the page go out as copies, in a layer Preact knows nothing about. transform and opacity only: the browser
// moves those without laying the page out again.

import { wantsStill } from "./motion.js";

export const SLIDE_MS = 200;
const EASE = "cubic-bezier(.2,.7,.2,1)";
const RECENT_MS = 1500;          // a list that changes with no click or key this recent (a scan filling in) just changes

let touched = -Infinity;
if (typeof window !== "undefined" && window.addEventListener) {
  for (const t of ["pointerdown", "click", "keydown", "input"]) {
    window.addEventListener(t, () => { touched = performance.now(); }, { capture: true, passive: true });
  }
}

// a click or a key is behind the change being drawn
export const byHand = () => performance.now() - touched <= RECENT_MS;

// a system asking for less motion, a test or a capture
export function lessMotion() {
  try {
    return wantsStill(navigator, location.search) || window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  } catch (e) { return true; }
}

const clear = (c) => !c || c === "transparent" || /[,/]\s*0\)$/.test(c);

function backdrop(el) {
  for (let e = el; e; e = e.parentElement) {
    const c = getComputedStyle(e).backgroundColor;
    if (!clear(c)) return c;
  }
  return "transparent";
}

// One per Table. A list here is {rows, rowKey, rowHeight, first, last}: last is one past the last row drawn.
// ticker (PAD-2722): rows come in at the top by themselves, from above it, and push the others down.
export function rowSlider() {
  let shown = null;              // the list on the page
  let from = null;               // where its rows were when a new one came
  let moving = new Map();        // row element -> {dy, anim}
  let undo = null;               // puts back what the running slide set by hand

  const stop = () => {
    for (const { anim } of moving.values()) anim.cancel();
    moving = new Map();
    if (undo) undo();
    undo = null;
  };
  const offset = (el) => {
    const m = moving.get(el);
    const p = m && m.anim.effect.getComputedTiming().progress;
    return m && p != null ? m.dy * (1 - p) : 0;
  };

  function capture(next, wrap, scroller) {
    const o = shown;
    if (!o || !wrap || !scroller || !next.rows || !o.rows || next.rows === o.rows || !o.rows.length
      || o.rowHeight !== next.rowHeight || !(byHand() || next.ticker) || lessMotion()) return null;
    const at = (l, i) => (i < l.rows.length ? l.rowKey(l.rows[i], i) : undefined);
    let same = true;
    for (let i = o.first; same && i < Math.max(o.last, next.last); i++) same = at(o, i) === at(next, i);
    if (same || !scroller.clientHeight || wrap.children.length !== o.last - o.first) return null;
    const top = scroller.scrollTop;
    const drawn = new Map();
    for (let i = o.first; i < o.last; i++) {
      const el = wrap.children[i - o.first];
      const copy = el.cloneNode(true);       // now: Preact empties the cells of a row it takes away
      copy.removeAttribute("id");
      copy.removeAttribute("data-rk");         // a dropped file flies to the row itself (dropmotion.js), not to its copy
      copy.classList.remove("row-set", "row-landed");        // nor does the copy sweep again
      copy.style.background = copy.style.zIndex = "";          // a slide still running had set them
      drawn.set(at(o, i), { copy, i, y: i * o.rowHeight - top + offset(el) });
    }
    return { ...o, top, drawn, head: wrap.offsetTop, when: performance.now() };
  }

  function slide(old, now, wrap, scroller) {
    const h = now.rowHeight, top = scroller.scrollTop, viewH = scroller.clientHeight - old.head;
    const index = (l) => { const m = new Map(); l.rows.forEach((r, i) => m.set(l.rowKey(r, i), i)); return m; };
    const was = index(old), is = index(now);
    // nothing in common: another list altogether, not this one rearranged
    if (now.rows.length && ![...is.keys()].some((k) => was.has(k))) return;
    const oldY = (k) => (old.drawn.has(k) ? old.drawn.get(k).y : was.get(k) * h - old.top);
    const newY = (k) => is.get(k) * h - top;
    const inView = (y) => y > -h && y < viewH;
    // the nearest row above row i of list l that the other list has too
    const above = (l, i, other) => {
      for (let j = i - 1; j >= 0; j--) { const k = l.rowKey(l.rows[j], j); if (other.has(k)) return k; }
      return undefined;
    };
    // a row may start out of sight below only where the list goes on that far, or it would get a scrollbar for a moment
    const room = now.rows.length * h - top >= viewH + h;
    const moves = [], lift = new Set(), here = new Set();
    let fresh = 0;               // rows new at the top of a ticker
    if (now.ticker) while (fresh < now.rows.length && !was.has(now.rowKey(now.rows[fresh], fresh))) fresh += 1;
    let up;                      // the kept row above the one looked at
    for (let i = now.first; i < now.last; i++) {
      const el = wrap && wrap.children[i - now.first];
      const k = now.rowKey(now.rows[i], i), y1 = i * h - top;
      if (!el) break;
      here.add(k);
      const kept = was.has(k);
      if (!kept && i === now.first) up = above(now, i, was);
      let y0 = kept ? oldY(k) : up === undefined ? y1 : oldY(up);
      if (!kept && up !== undefined && is.get(up) >= now.first) lift.add(wrap.children[is.get(up) - now.first]);
      if (kept) up = k;
      if (i < fresh) {
        y0 = y1 - Math.min(fresh * h, viewH);
        if (inView(y1)) moves.push({ el, dy: y0 - y1, fade: true });
        continue;
      }
      if (!inView(y0) && !inView(y1)) continue;
      const fade = !kept || (y0 >= viewH && !room);
      y0 = Math.max(-h, Math.min(room ? viewH : viewH - h, y0));
      if (Math.abs(y0 - y1) > 0.5 || fade) moves.push({ el, dy: y0 - y1, fade });
    }
    const gone = [];
    for (const [k, d] of old.drawn) {
      if (here.has(k) || !inView(d.y) || (now.flown && now.flown.has(String(k)))) continue;
      const kept = is.has(k), to = kept ? k : above(old, d.i, is);
      const y1 = to === undefined ? d.y : Math.max(-h, Math.min(viewH, newY(to)));
      if (!kept && to !== undefined && here.has(to)) lift.add(wrap.children[is.get(to) - now.first]);
      gone.push({ el: d.copy, y0: d.y, dy: y1 - d.y, fade: !kept });
    }
    stop();
    if (!moves.length && !gone.length) return;

    let layer = null;
    if (gone.length) {
      layer = document.createElement("div");
      layer.className = "row-ghosts";
      layer.setAttribute("aria-hidden", "true");
      layer.style.cssText = `top:${top + old.head}px;height:${viewH}px`;
      for (const g of gone) { g.el.style.top = g.y0 + "px"; layer.appendChild(g.el); }
      scroller.insertBefore(layer, scroller.firstChild);       // first, so the rows of the list are drawn over it
    }
    // rows are see-through (the picked one tinted): one that crosses others needs the card's own colour behind it
    const base = backdrop(scroller);
    const solid = [...new Set([...moves.map((m) => m.el), ...gone.map((g) => g.el), ...lift])];
    const tint = solid.map((el) => getComputedStyle(el).backgroundColor);
    solid.forEach((el, i) => { el.style.background = clear(tint[i]) ? base : `linear-gradient(${tint[i]},${tint[i]}) ${base}`; });
    for (const el of lift) el.style.zIndex = 1;
    undo = () => {
      if (layer) layer.remove();
      for (const el of solid) { el.style.background = ""; el.style.zIndex = ""; }
    };
    const run = new Map();
    for (const { el, dy, fade } of moves) {
      const a = { transform: `translateY(${dy}px)` }, b = { transform: "translateY(0)" };
      if (fade) a.opacity = 0;
      run.set(el, { dy, anim: el.animate([a, b], { duration: SLIDE_MS, easing: EASE }) });
    }
    for (const { el, dy, fade } of gone) {
      const b = { transform: `translateY(${dy}px)` };
      if (fade) b.opacity = 0;
      run.set(el, { dy, anim: el.animate([{ transform: "translateY(0)" }, b], { duration: SLIDE_MS, easing: EASE, fill: "forwards" }) });
    }
    moving = run;
    const over = () => { if (moving === run) stop(); };
    Promise.all([...run.values()].map((m) => m.anim.finished)).then(over, over);
  }

  return {
    stop,
    before(next, wrap, scroller) {
      const c = capture(next, wrap, scroller);
      if (c) from = c;
    },
    // viewTop: the scroll place the rows were drawn for. False: the shorter list moved it, so they must be drawn again
    // first (the slide then goes ahead).
    after(now, wrap, scroller, viewTop) {
      shown = now;
      if (!from) return true;
      if (scroller && Math.abs(scroller.scrollTop - viewTop) > 1) return false;
      const old = from;
      from = null;
      if (scroller && performance.now() - old.when < RECENT_MS) slide(old, now, wrap, scroller);
      return true;
    },
  };
}

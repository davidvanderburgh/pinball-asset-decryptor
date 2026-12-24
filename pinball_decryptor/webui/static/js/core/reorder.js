// PAD-2352: the one way to reorder a list by dragging. The row lifts off, the others slide apart where it would land,
// and it settles there when it is dropped. The list's own keys and arrow buttons slide the rows with the same motion.
//
// The page draws its rows as always and hands over the order they are in; nothing here moves a row in the page. While a
// row is dragged its neighbours are only shifted with a transform. On a drop the page asks Python to save, the rows wait
// where they are, and once the new order is drawn each one slides from where it was to where it belongs.
//
//   const ro = useReorder({ order: ids, canDrag, onDrop });
//   <div ...${ro.list}>${rows.map((r) => <div key=${r.id} ...${ro.row(r.id)}>)}</div>
//
// order    what is in the list, top to bottom: the rows' ids, and a name for anything that divides them (a folder)
// canDrag  (id) => may this row be dragged
// how      (id, zone) => "place" for an exact spot in that zone, "into" for just the zone, "" for neither
// onDrop   (id, {zone, by, after, steps}) => save it. `by` is the row it landed beside; steps counts rows from where it was.
//          The answer false (or {ok: false}) sends the row back.
// handle   a selector: drag from that part of a row only
//
// Something in the list that slides along but is not a row (a folder's heading) takes ...ro.part(name). A list in parts
// (folders) marks each with ...ro.zone(name).
//
// With reduced motion nothing slides: the row dims where it is, a line shows where it would land, and it is there at once.
import { useLayoutEffect, useRef, useState } from "../vendor/preact-htm.js";
import { EASE_OUT, dur, still } from "./motion.js";

const START = 5;               // px the pointer moves before a press is a drag
const EDGE = 40, FASTEST = 14; // px from the edge where the list scrolls by itself, and its top speed per frame
const LATE = 400;              // ms after the answer the new order may still take to be drawn
const INPUTS = "button, a, input, textarea, select, label, video, [contenteditable]";

// ---------------------------------------------------------------- the sums (tests/test_pad2352_reorder.py)
// els: what is in the list, top to bottom, where it was at rest: {id, zone, stop, top, bottom}. A stop is a row others can
// land beside. p: the dragged one; top: where its top is now. how(zone) as above.
// -> {q, zone, by, after, into}: it would go in front of els[q]; q === p is its own place.
export function landing(els, zones, p, top, how) {
  const me = els[p], h = me.bottom - me.top, mid = top + h / 2;
  let zone = null, far = Infinity;
  for (const z of zones) {
    if (z.name !== me.zone && !how(z.name)) continue;
    const d = mid < z.top ? z.top - mid : mid >= z.bottom ? mid - z.bottom + 0.01 : 0;
    if (d < far) { far = d; zone = z.name; }
  }
  const own = { q: p, zone: me.zone, by: null, after: false, into: false };
  if (zone === null || zone === me.zone) {
    // the spot in its own part of the list that it is nearest to
    let best = own, off = Math.abs(top - me.top);
    els.forEach((e, i) => {
      if (i === p || !e.stop || e.zone !== me.zone) return;
      const d = Math.abs(top - (i < p ? e.top : e.bottom - h));
      if (d < off) { off = d; best = { q: i < p ? i : i + 1, zone: me.zone, by: e.id, after: i > p, into: false }; }
    });
    return best;
  }
  const there = els.map((e, i) => ({ e, i })).filter(({ e }) => e.stop && e.zone === zone);
  if (how(zone) !== "place" || !there.length) return { q: p, zone, by: null, after: false, into: true };
  const next = there.find(({ e }) => mid < (e.top + e.bottom) / 2);
  const by = next || there[there.length - 1];
  return { q: next ? by.i : by.i + 1, zone, by: by.e.id, after: !next, into: false };
}

// How far each one moves to make room: the ones it passed close up behind it, by its height and the gap.
export function shifts(els, p, q, room) {
  return els.map((e, i) => (i === p ? 0 : i > p && i < q ? -room : i < p && i >= q ? room : 0));
}
export function roomOf(els, p) {
  const next = els[p + 1], prev = els[p - 1], me = els[p];
  const gap = next ? next.top - me.bottom : prev ? me.top - prev.bottom : 0;
  return me.bottom - me.top + Math.max(0, gap);
}
export function landTop(els, p, q) {
  return q <= p ? els[q].top : els[q - 1].bottom - (els[p].bottom - els[p].top);
}
export function besideOf(order, id, by, after) {
  const out = order.filter((x) => x !== id);
  out.splice(out.indexOf(by) + (after ? 1 : 0), 0, id);
  return out;
}
const sameSet = (a, b) => a.length === b.length && [...a].sort().join("\n") === [...b].sort().join("\n");

// An id for each item of a list Python sends without one, kept from draw to draw: an item is the one it was if it says the
// same, wherever it went; the ones left over were edited where they stand.
export function matchIds(was, sigs, fresh) {
  const left = was.map((w, i) => ({ ...w, i }));
  const out = sigs.map(() => null);
  // one was edited: the others stand where they stood, so of two just alike the right one keeps its id
  if (was.length === sigs.length && !sameSet(was.map((w) => w.sig), sigs)) {
    sigs.forEach((sig, i) => { if (was[i].sig === sig) { out[i] = was[i].id; left.splice(left.findIndex((w) => w.i === i), 1); } });
  }
  sigs.forEach((sig, i) => {
    if (out[i] !== null) return;
    const k = left.findIndex((w) => w.sig === sig);
    if (k >= 0) out[i] = left.splice(k, 1)[0].id;
  });
  return sigs.map((sig, i) => {
    if (out[i] !== null) return { id: out[i], sig };
    const k = was.length === sigs.length ? left.findIndex((w) => w.i === i) : -1;
    return { id: k < 0 ? fresh() : left.splice(k, 1)[0].id, sig };
  });
}
let made = 0;
export function useItemIds(items) {
  const kept = useRef([]);
  kept.current = matchIds(kept.current, items.map(({ i, ...rest }) => JSON.stringify(rest)), () => "it" + (made += 1));
  return kept.current.map((k) => k.id);
}

// ---------------------------------------------------------------- the page
const ALL = "[data-ro], [data-ro-part]";
const keyOf = (el) => (el.dataset.ro !== undefined ? el.dataset.ro : "part:" + el.dataset.roPart);
const pageZoom = () => Number(document.documentElement.style.zoom) || 1;

// where everything is now, from the list's own top, so scrolling makes no difference
function look(box) {
  const from = box.getBoundingClientRect().top, at = new Map();
  for (const el of box.querySelectorAll(ALL)) {
    const r = el.getBoundingClientRect();
    at.set(keyOf(el), { el, top: r.top - from, bottom: r.bottom - from });
  }
  return at;
}

function scrollerOf(el) {
  for (let up = el; up && up !== document.body; up = up.parentElement) {
    if (up.scrollHeight > up.clientHeight + 1 && /auto|scroll/.test(getComputedStyle(up).overflowY)) return up;
  }
  return document.scrollingElement;
}

function clear(box) {
  for (const el of box.querySelectorAll("[data-ro-state]")) { el.removeAttribute("data-ro-state"); el.style.transform = ""; }
  for (const el of box.querySelectorAll("[data-ro-zone]")) { el.style.removeProperty("--ro-up"); el.style.removeProperty("--ro-down"); }
}

// Everything slides from where it was (before) to where the page now has it. lifted: the row that was being dragged.
function slide(box, before, lifted) {
  const root = lifted && before.get(lifted);
  const shadow = root && root.el.isConnected ? getComputedStyle(root.el).boxShadow : "";
  clear(box);
  const ms = dur("--dur"), zoom = pageZoom();
  if (!ms) return;
  for (const [id, now] of look(box)) {
    const was = before.get(id);
    const by = was ? was.top - now.top : 0;
    const mine = id === lifted;
    if (!mine && Math.abs(by) < 0.5) continue;
    const from = { transform: `translateY(${by / zoom}px)` };
    if (mine && shadow) from.boxShadow = shadow;
    if (mine) now.el.setAttribute("data-ro-state", "land");
    const run = now.el.animate([from, { transform: "none" }], { duration: ms, easing: EASE_OUT });
    run.id = "ro";
    if (mine) run.onfinish = run.oncancel = () => { if (now.el.dataset.roState === "land") now.el.removeAttribute("data-ro-state"); };
  }
}
function settleNow(box) {
  for (const el of box.querySelectorAll(ALL)) for (const a of el.getAnimations()) if (a.id === "ro") a.cancel();
}

export function useReorder(opts) {
  const mine = useRef(null);
  const box = opts.box || mine;
  const [drag, setDrag] = useState("");           // the row being dragged
  const [over, setOver] = useState(null);         // the other zone it would go to
  const held = useRef(null);
  if (!held.current) held.current = { key: null, order: [], before: null, focus: null, d: null };
  const m = held.current;
  m.opts = opts;
  const key = opts.order.join("\n");
  if (m.key !== null && key !== m.key && box.current) {    // about to be drawn in another order: where is everything
    m.before = look(box.current);
    m.focus = box.current.contains(document.activeElement) ? document.activeElement : null;
  }

  const end = () => {
    const d = m.d;
    if (!d) return;
    m.d = null;
    clearTimeout(d.late);
    cancelAnimationFrame(d.raf);
    if (d.line) d.line.remove();
    d.off();
    document.documentElement.removeAttribute("data-ro-drag");
    setDrag("");
    setOver(null);
  };
  const back = () => {                            // given up: everything slides home
    const d = m.d;
    if (!d) return;
    if (d.phase !== "press" && box.current) slide(box.current, look(box.current), d.id);
    end();
  };

  const measure = (d) => {
    const at = [...look(box.current).entries()];
    const zoneEls = [...box.current.querySelectorAll("[data-ro-zone]")];
    const from = box.current.getBoundingClientRect().top;
    d.els = at.map(([id, r]) => {
      const z = r.el.closest("[data-ro-zone]");
      return { id, el: r.el, top: r.top, bottom: r.bottom, stop: r.el.dataset.ro !== undefined,
        zone: z && box.current.contains(z) ? z.dataset.roZone : "" };
    });
    d.zones = zoneEls.length
      ? zoneEls.map((z) => { const r = z.getBoundingClientRect(); return { name: z.dataset.roZone, el: z, top: r.top - from, bottom: r.bottom - from }; })
      : [{ name: "", top: d.els[0].top, bottom: d.els[d.els.length - 1].bottom }];
    d.p = d.els.findIndex((e) => e.stop && e.id === d.id);
    if (d.p < 0) return false;
    const me = d.els[d.p], h = me.bottom - me.top, slack = zoneEls.length ? h / 2 : 8;
    d.room = roomOf(d.els, d.p);
    d.min = d.zones[0].top - slack;
    d.max = d.zones[d.zones.length - 1].bottom - h + slack;
    d.grab = d.y0 - d.boxTop - me.top;
    d.scroller = scrollerOf(box.current);
    return true;
  };

  // the row under the pointer, the others out of its way
  const place = (d) => {
    const me = d.els[d.p], calm = still(), zoom = pageZoom();
    const from = box.current.getBoundingClientRect().top;
    const top = Math.max(d.min, Math.min(d.max, d.y - from - d.grab));
    const to = landing(d.els, d.zones, d.p, top, (z) => (m.opts.how ? m.opts.how(d.id, z) : "place"));
    d.to = to;
    const other = to.zone !== me.zone ? to.zone : null;
    if (d.over !== other) { d.over = other; setOver(other); }
    if (calm) {
      if (me.el.dataset.roState !== "still") { clear(box.current); me.el.setAttribute("data-ro-state", "still"); }
      line(d, to, from, zoom);
      return;
    }
    const by = shifts(d.els, d.p, to.q, d.room);
    d.els.forEach((e, i) => {
      if (i === d.p) return;
      if (e.el.dataset.roState !== "room") e.el.setAttribute("data-ro-state", "room");
      const t = by[i] ? `translateY(${by[i] / zoom}px)` : "";
      if (e.el.style.transform !== t) e.el.style.transform = t;
    });
    // a frame round the other part of the list (css: --ro-up, --ro-down) takes in the room made there
    for (const z of d.zones) {
      if (!z.el || z.name === me.zone) continue;
      const grows = to.zone === z.name && !to.into ? d.room / zoom + "px" : "0px";
      z.el.style.setProperty(z.top > me.top ? "--ro-up" : "--ro-down", grows);
    }
    me.el.setAttribute("data-ro-state", "lift");
    me.el.style.transform = `translateY(${(top - me.top) / zoom}px)`;
  };
  // reduced motion: a line where the row would land
  const line = (d, to, from, zoom) => {
    if (!d.line) { d.line = document.createElement("div"); d.line.className = "ro-line"; document.body.appendChild(d.line); }
    const seen = d.scroller.getBoundingClientRect(), r = d.els[d.p].el.getBoundingClientRect();
    const gap = d.room - (d.els[d.p].bottom - d.els[d.p].top);
    const y = from + (to.q <= d.p ? d.els[to.q].top - gap / 2 : d.els[to.q - 1].bottom + gap / 2);
    const show = !to.into && to.q !== d.p && (d.scroller === document.scrollingElement || (y >= seen.top - 2 && y <= seen.bottom + 2));
    d.line.style.cssText = show ? `left:${r.left / zoom}px;width:${r.width / zoom}px;top:${y / zoom - 1}px` : "display:none";
  };
  const roll = (d) => {
    const s = d.scroller;
    if (s) {
      const r = s === document.scrollingElement ? { top: 0, bottom: innerHeight } : s.getBoundingClientRect();
      const top = Math.max(0, r.top), bottom = Math.min(innerHeight, r.bottom), edge = Math.min(EDGE, (bottom - top) / 4);
      const part = d.y < top + edge ? (d.y - top - edge) / edge : d.y > bottom - edge ? (d.y - bottom + edge) / edge : 0;
      if (part) s.scrollTop += Math.round(Math.max(-1, Math.min(1, part)) * FASTEST);
    }
    place(d);
    d.raf = requestAnimationFrame(() => { if (m.d === d && d.phase === "drag") roll(d); });
  };

  const drop = async (d) => {
    place(d);
    const to = d.to;
    if (to.q === d.p && !to.into) { back(); return; }
    d.phase = "held";
    cancelAnimationFrame(d.raf);
    d.off();
    if (d.line) d.line.remove();
    document.documentElement.removeAttribute("data-ro-drag");
    d.want = to.by === null ? null : besideOf(m.order, d.id, to.by, to.after).join("\n");
    if (still()) clear(box.current);
    else if (!to.into) {
      const me = d.els[d.p];
      me.el.setAttribute("data-ro-state", "room");
      me.el.style.transform = `translateY(${(landTop(d.els, d.p, to.q) - me.top) / pageZoom()}px)`;
    }
    setDrag("");
    setOver(null);
    const rows = d.els.filter((e) => e.stop), stops = rows.filter((e) => e !== d.els[d.p]);
    const at = stops.findIndex((e) => e.id === to.by) + (to.after ? 1 : 0);
    let got;
    try { got = await m.opts.onDrop(d.id, { zone: to.zone, by: to.by, after: to.after, steps: to.into ? 0 : at - rows.indexOf(d.els[d.p]) }); }
    catch (e) { got = false; }
    if (m.d !== d) return;
    if (got === false || (got && got.ok === false)) back();
    else d.late = setTimeout(() => { if (m.d === d) back(); }, d.drawn ? 60 : LATE);
  };

  const press = (e) => {
    if (e.button !== 0 || !e.isPrimary || (m.d && m.d.phase !== "held")) return;
    const el = e.target.closest && e.target.closest("[data-ro]");
    if (!el || !box.current || !box.current.contains(el)) return;
    const id = el.dataset.ro, o = m.opts;
    if (o.canDrag && !o.canDrag(id)) return;
    if (o.handle && !e.target.closest(o.handle)) return;
    const inner = e.target.closest(INPUTS);
    if (inner && inner !== el && el.contains(inner)) return;
    if (m.d) back();
    const d = { id, phase: "press", y0: e.clientY, x0: e.clientX, y: e.clientY, over: null, boxTop: 0 };
    const mine_ = (ev) => ev.pointerId === e.pointerId;
    const move = (ev) => {
      if (!mine_(ev) || m.d !== d) return;
      d.y = ev.clientY;
      if (d.phase !== "press" || Math.hypot(ev.clientX - d.x0, ev.clientY - d.y0) < START) return;
      settleNow(box.current);
      d.phase = "lift";                           // drawn once more first: a list may show more while a row is dragged
      d.boxTop = box.current.getBoundingClientRect().top;
      try { box.current.setPointerCapture(e.pointerId); } catch (x) { /* the pointer has gone */ }
      document.documentElement.setAttribute("data-ro-drag", "");
      const sel = getSelection();
      if (sel) sel.removeAllRanges();
      setDrag(id);
    };
    const up = (ev) => {
      if (!mine_(ev) || m.d !== d) return;
      d.y = ev.clientY;
      if (d.phase === "press") { end(); return; }
      // the click that ends a drag opens nothing
      const eat = (c) => { c.stopPropagation(); c.preventDefault(); };
      window.addEventListener("click", eat, { capture: true, once: true });
      setTimeout(() => window.removeEventListener("click", eat, true), 60);
      if (d.phase === "lift") back(); else drop(d);
    };
    const quit = (ev) => { if (m.d === d && (ev.type === "blur" ? ev.target === window : mine_(ev))) back(); };
    const esc = (ev) => {
      if (ev.key !== "Escape" || d.phase === "press") return;
      ev.preventDefault();
      ev.stopImmediatePropagation();
      back();
    };
    const on = [["pointermove", move], ["pointerup", up], ["pointercancel", quit], ["blur", quit], ["keydown", esc]];
    on.forEach(([n, f]) => window.addEventListener(n, f, true));
    d.off = () => on.forEach(([n, f]) => window.removeEventListener(n, f, true));
    m.d = d;
  };

  useLayoutEffect(() => {                         // the row is picked up, and the page has drawn it so
    const d = m.d;
    if (!drag || !d || d.phase !== "lift" || !box.current) return;
    if (!measure(d)) { end(); return; }
    d.phase = "drag";
    roll(d);
  }, [drag]);

  useLayoutEffect(() => {
    const was = m.key === null ? null : m.order, before = m.before, focus = m.focus, d = m.d;
    m.key = key;
    m.order = opts.order;
    m.before = m.focus = null;
    if (!was || !before || !box.current) return;
    const same = sameSet(was, opts.order);
    if (d && d.phase === "held") {
      d.drawn = true;
      if (same && d.want !== null && key !== d.want && !still()) freeze(box.current, before);   // the first of two saves
      else { slide(box.current, before, d.id); end(); }
    } else if (d && d.phase !== "press") {        // the list changed under the drag: nothing is dropped
      slide(box.current, before, d.id);
      end();
    } else {
      if (d) end();
      if (same) slide(box.current, before, "");
    }
    if (same && focus && focus.isConnected && document.activeElement !== focus) focus.focus({ preventScroll: true });
  }, [key]);

  useLayoutEffect(() => {
    const d = m.d;
    if (d && d.phase === "drag" && opts.canDrag && !opts.canDrag(d.id)) back();
  });
  useLayoutEffect(() => () => {
    const d = m.d;
    if (!d) return;
    m.d = null;
    clearTimeout(d.late);
    cancelAnimationFrame(d.raf);
    if (d.line) d.line.remove();
    d.off();
    document.documentElement.removeAttribute("data-ro-drag");
  }, []);

  return {
    drag, over,
    list: { ref: box, onPointerDown: press },
    row: (id) => ({ "data-ro": id, "data-ro-grab": !opts.handle && (!opts.canDrag || opts.canDrag(id)) ? "" : undefined }),
    part: (name) => ({ "data-ro-part": name }),
    zone: (name) => ({ "data-ro-zone": name }),
  };
}

// Drawn again, but not yet as it will be: everything stays where it is on the screen.
function freeze(box, before) {
  clear(box);
  const zoom = pageZoom();
  for (const [id, now] of look(box)) {
    const was = before.get(id);
    if (!was) continue;
    now.el.setAttribute("data-ro-state", "wait");
    now.el.style.transform = `translateY(${(was.top - now.top) / zoom}px)`;
  }
}

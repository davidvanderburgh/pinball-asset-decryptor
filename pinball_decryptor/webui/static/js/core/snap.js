// Snapping in the Scenes tab: what a dragged part or corner snaps onto, the Snap menu, and the short slide onto a line.
// Used by every maker's scene page (tabs/text_scenes.js, tabs/godot_scenes.js, tabs/ap_screens.js); the settings are shared.

import { html, useState, useEffect, useRef, Button, openMenu, cx } from "./ui.js";
import { still } from "./motion.js";

// PAD-1014 (DragonRR): snapping, as drawing programs do it.  Snap to grid puts what is dragged
// on a grid of *size* glass px; Snap to other parts pulls its edges and middle onto the edges and
// middles of the other pictures and lines of text in the scene (and the screen's), when they
// come within SNAP_PX screen px, a guide line showing where.  *handle* is the point of what is
// dragged that snaps: "auto" (any of its edges or its middle; the grid takes the top-left
// corner) or one of the nine of SNAP_HANDLES.  Alt held down while dragging places it freely.
// A corner dragged to resize snaps the same way.  Kept for the next session (per viewer).
export const SNAP_PX = 8;
export const SNAP_SIZES = [2, 4, 5, 8, 10, 16, 20, 25, 32, 50, 64, 100];
export const SNAP_HANDLES = [["tl", "Top left"], ["tc", "Top middle"], ["tr", "Top right"],
  ["ml", "Middle left"], ["mc", "Middle"], ["mr", "Middle right"],
  ["bl", "Bottom left"], ["bc", "Bottom middle"], ["br", "Bottom right"]];
const SNAP_KEY = "pad.scenes.snap";
const SNAP_DEFAULT = { grid: false, size: 10, objects: false, handle: "auto" };
let snapNow = (() => {
  try { return { ...SNAP_DEFAULT, ...(JSON.parse(localStorage.getItem(SNAP_KEY) || "{}") || {}) }; }
  catch (e) { return { ...SNAP_DEFAULT }; }
})();
const snapSubs = new Set();
function setSnap(ch) {
  snapNow = { ...snapNow, ...ch };
  try { localStorage.setItem(SNAP_KEY, JSON.stringify(snapNow)); } catch (e) { /* not kept */ }
  snapSubs.forEach((f) => f(snapNow));
}
export function useSnap() {
  const [v, setV] = useState(snapNow);
  useEffect(() => { snapSubs.add(setV); return () => { snapSubs.delete(setV); }; }, []);
  return v;
}
// a handle as fractions of the box across and down
export const handleAt = (h) => [{ l: 0, c: 0.5, r: 1 }[h[1]], { t: 0, m: 0.5, b: 1 }[h[0]]];
// PAD-1211: a part's box on the glass as it is (props.box), else the rounded one shown
export const exactBox = (p) => (p.box ? { x: p.box[0], y: p.box[1], w: p.box[2], h: p.box[3] }
  : { x: p.x, y: p.y, w: p.w, h: p.h });
// a move kept to a thousandth of a pixel (what the edits keep)
export const r3 = (v) => Math.round(v * 1000) / 1000;
// the box round a set of outline points
export function boxOfPts(pts) {
  let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
  for (const [x, y] of pts) { x0 = Math.min(x0, x); y0 = Math.min(y0, y); x1 = Math.max(x1, x); y1 = Math.max(y1, y); }
  return { x: x0, y: y0, w: x1 - x0, h: y1 - y0 };
}
// the lines a part snaps onto, across (xs) and down (ys): the screen's edges and middle, and
// each other part's (o.others: boxes)
function snapLines(o) {
  const xs = [0, o.W / 2, o.W], ys = [0, o.H / 2, o.H];
  for (const b of o.others || []) { xs.push(b.x, b.x + b.w / 2, b.x + b.w); ys.push(b.y, b.y + b.h / 2, b.y + b.h); }
  return [xs, ys];
}
// one way (across or down): pts are where the snapping points are now -> {d, line, hit}: how
// far to move them, the guide (null: on the grid, or not snapped) and whether it snapped at all.
// The nearest line within tol wins over the grid; the grid takes pts[0].
function snapAxis(pts, lines, o) {
  let best = null;
  if (o.objects) {
    for (const p of pts) {
      for (const l of lines) {
        const d = l - p;
        if (Math.abs(d) <= o.tol && (!best || Math.abs(d) < Math.abs(best.d))) best = { d, line: l, hit: true };
      }
    }
  }
  if (best) return best;
  if (o.grid && o.size > 0) return { d: Math.round(pts[0] / o.size) * o.size - pts[0], line: null, hit: true };
  return { d: 0, line: null, hit: false };
}
const guidesOf = (sx, sy) => [...(sx.line != null ? [{ x: sx.line }] : []), ...(sy.line != null ? [{ y: sy.line }] : [])];
// a part (box *b*) moved by (dx, dy) -> the move snapped, its guides, and which ways it
// snapped ([across, down]: the drop keeps those exact, PAD-1211)
export function snapMove(b, dx, dy, o) {
  const [fx, fy] = o.handle && o.handle !== "auto" ? handleAt(o.handle).map((f) => [f]) : [[0, 0.5, 1], [0, 0.5, 1]];
  const [xs, ys] = snapLines(o);
  const sx = snapAxis(fx.map((f) => b.x + b.w * f + dx), xs, o);
  const sy = snapAxis(fy.map((f) => b.y + b.h * f + dy), ys, o);
  return { dx: dx + sx.d, dy: dy + sy.d, guides: guidesOf(sx, sy), snapped: [sx.hit, sy.hit] };
}
// a corner dragged to (x, y) -> where it snaps
export function snapPoint(x, y, o) {
  const [xs, ys] = snapLines(o);
  const sx = snapAxis([x], xs, o), sy = snapAxis([y], ys, o);
  return { x: x + sx.d, y: y + sy.d, guides: guidesOf(sx, sy), snapped: [sx.hit, sy.hit] };
}
// a picture scaled by *f* about (cx, cy) from its corner (kx, ky): the size that puts that
// corner on the nearest line (across or down, whichever is nearer), else on the grid
export function snapScale(c, k, f, o) {
  const [xs, ys] = snapLines(o);
  const tries = [];
  for (const [i, lines] of [[0, xs], [1, ys]]) {
    const span = k[i] - c[i];
    if (Math.abs(span) < 1) continue;
    const s = snapAxis([c[i] + span * f], lines, o);
    if (s.d) tries.push({ ...s, i, f: f + s.d / span });
  }
  // a part's line before the grid, then the nearer
  tries.sort((a, b) => (a.line == null) - (b.line == null) || Math.abs(a.d) - Math.abs(b.d));
  const t = tries.find((q) => q.f >= 0.05);
  if (!t) return { f, guides: [] };
  return { f: t.f, guides: t.line == null ? [] : [t.i ? { y: t.line } : { x: t.line }] };
}
// a drag (dragTo's) with the snapping *o* put on it; o null: none
export function snapDrag(d, o) {
  if (!d.go) return d;
  if (!o || (!o.grid && !o.objects)) return d.guides || d.snapped ? { ...d, guides: null, snapped: null } : d;
  if (d.mode === "move" && d.b) {
    const s = snapMove(d.b, d.dx, d.dy, o);
    return { ...d, dx: s.dx, dy: s.dy, guides: s.guides, snapped: s.snapped };
  }
  if (d.mode === "box") { const s = snapPoint(d.x, d.y, o); return { ...d, x: s.x, y: s.y, guides: s.guides, snapped: s.snapped }; }
  if (d.mode === "scale" && d.kx != null) {
    const s = snapScale([d.cx, d.cy], [d.kx, d.ky], d.f, o);
    return { ...d, f: s.f, guides: s.guides };
  }
  return d;
}

// A box on a stage dragged by itself or by a corner (tabs/godot_scenes.js): *d* is {mode, sx, sy, box: [x, y, w, h]}, mode
// "move" or the corner held ("tl" "tr" "bl" "br"), the pointer now at (x, y), *o* what it snaps onto (null: nothing).
// -> {raw, at: [x, y] of what is dragged (the box's corner), snapped, guides}
export function stageDrag(d, x, y, o) {
  const [x0, y0, w0, h0] = d.box, m = d.mode, dx = x - d.sx, dy = y - d.sy;
  const on = o && (o.grid || o.objects);
  if (m === "move") {
    const s = on ? snapMove({ x: x0, y: y0, w: w0, h: h0 }, dx, dy, o) : { dx, dy, snapped: [false, false], guides: [] };
    return { raw: [x0 + dx, y0 + dy], at: [x0 + s.dx, y0 + s.dy], snapped: s.snapped, guides: s.guides };
  }
  // a corner can't cross the one opposite
  const kx = (v) => (m.includes("l") ? Math.min(v, x0 + w0 - 1) : Math.max(v, x0 + 1));
  const ky = (v) => (m.includes("t") ? Math.min(v, y0 + h0 - 1) : Math.max(v, y0 + 1));
  const raw = [kx(x0 + dx + (m.includes("l") ? 0 : w0)), ky(y0 + dy + (m.includes("t") ? 0 : h0))];
  const s = on ? snapPoint(raw[0], raw[1], o) : { x: raw[0], y: raw[1], snapped: [false, false], guides: [] };
  const ok = [kx(s.x) === s.x, ky(s.y) === s.y];
  return { raw, at: [ok[0] ? s.x : raw[0], ok[1] ? s.y : raw[1]], snapped: [s.snapped[0] && ok[0], s.snapped[1] && ok[1]],
    guides: s.guides.filter((g) => (g.x != null ? ok[0] : ok[1])) };
}
// the box when what is dragged is at (px, py)
export function stageBox(d, px, py) {
  const [x0, y0, w0, h0] = d.box, m = d.mode;
  if (m === "move") return [px, py, w0, h0];
  const [x, w] = m.includes("l") ? [px, x0 + w0 - px] : [x0, px - x0];
  const [y, h] = m.includes("t") ? [py, y0 + h0 - py] : [y0, py - y0];
  return [x, y, w, h];
}
// what a drop sends ({dx, dy}, or {box}, null when it is as it was): a way that snapped is kept exact, one dragged
// freely goes by whole pixels
export function stageDrop(d) {
  const b = stageBox(d, d.at[0], d.at[1]), [sx, sy] = d.snapped;
  const [x0, y0] = d.box;
  if (d.mode === "move") return { dx: sx ? r3(b[0] - x0) : Math.round(b[0] - x0), dy: sy ? r3(b[1] - y0) : Math.round(b[1] - y0) };
  const hit = [sx, sy, sx, sy], box = b.map((v, i) => (hit[i] ? r3(v) : Math.round(v)));
  return { box: box.some((v, i) => (hit[i] ? Math.abs(v - d.box[i]) > 5e-4 : v !== Math.round(d.box[i]))) ? box : null };
}

// The Snap menu under the preview
export function SnapButton() {
  const sn = useSnap();
  const on = sn.grid || sn.objects;
  const hName = (SNAP_HANDLES.find(([k]) => k === sn.handle) || [0, "Auto"])[1];
  return html`<${Button} size="sm" kind="ghost" iconRight="down" cls=${cx("tree-snap", on && "on")}
    title=${{ head: on ? "Snapping is on" : "Snapping is off",
      lines: ["Snap to a grid, or to the edges and middles of the other parts, as you drag a part or a corner.",
        ["Alt", "held while dragging places it freely"]] }}
    onClick=${(e) => openMenu(e.currentTarget, [
      { label: "Snap to grid", checked: !!sn.grid, onClick: () => setSnap({ grid: !sn.grid }),
        title: "Drop what you drag on a grid (drawn on the preview while this is on): its top-left corner, or the point picked under Snap with" },
      { label: `Grid size: ${sn.size} px`, submenu: SNAP_SIZES.map((v) => ({ label: `${v} px`, checked: v === sn.size,
        onClick: () => setSnap({ size: v, grid: true }) })) },
      { sep: true },
      { label: "Snap to other parts", checked: !!sn.objects, onClick: () => setSnap({ objects: !sn.objects }),
        title: "Pull what you drag onto the edges and middles of the other pictures and lines of text, and of the screen, when it comes near; a line shows where" },
      { label: `Snap with: ${hName}`, submenu: [
        { label: "Auto (any edge or the middle)", checked: sn.handle === "auto", onClick: () => setSnap({ handle: "auto" }),
          title: "Whichever of its edges or its middle is nearest a line snaps onto it. On the grid, its top-left corner." },
        { sep: true },
        ...SNAP_HANDLES.map(([k, label]) => ({ label, checked: sn.handle === k, onClick: () => setSnap({ handle: k }),
          title: `Only its ${label.toLowerCase()} point snaps, onto any edge or middle of the others (or the grid). It shows as a dot on the selection.` }))] },
    ])}>Snap${on ? html`<span class="tree-snap-dot"></span>` : null}<//>`;
}

// PAD-2354: a part slides the last few pixels onto a line instead of jumping there.  Only what is SHOWN is eased; the drag
// itself keeps the exact place, which is what a drop sends.
export const SNAP_MS = 120;               // app.css --dur-fast
const EASE = [0.2, 0.75, 0.25, 1];        // app.css --ease-out
// how far along the slide is (0 to 1) at *t* (0 to 1) of its time: the y of the curve at x = t
export function easeOut(t) {
  if (!(t > 0)) return 0;
  if (t >= 1) return 1;
  const [x1, y1, x2, y2] = EASE;
  const at = (a, b, u) => 3 * a * u * (1 - u) * (1 - u) + 3 * b * u * u * (1 - u) + u * u * u;
  let lo = 0, hi = 1;
  for (let i = 0; i < 24; i++) { const m = (lo + hi) / 2; if (at(x1, x2, m) < t) lo = m; else hi = m; }
  return at(y1, y2, (lo + hi) / 2);
}
// where a value is shown at *t* of a slide from *from* to *to*; the end is exactly *to*
export const easeOnto = (from, to, t) => (t >= 1 ? to : from + (to - from) * easeOut(t));

// One value of a drag: *pull* is how far the snap moves it off the pointer (0: not snapped).  When the pull starts, stops
// or jumps to another line, the difference is run out over SNAP_MS; between those the value follows at once.
// *q* is the state kept between calls ({pull, from, t0}); returns the pull to show now.
export function slidePull(q, pull, hit, now, jump) {
  const cur = q.t0 == null ? q.pull || 0 : q.pull + q.from * (1 - easeOut((now - q.t0) / SNAP_MS));
  if (hit !== q.hit || (hit && jump !== q.jump)) {
    q.from = cur - pull;
    q.t0 = Math.abs(q.from) > 1e-6 ? now : null;
  }
  q.pull = pull;
  q.hit = hit;
  q.jump = jump;
  if (q.t0 == null) return pull;
  const t = (now - q.t0) / SNAP_MS;
  if (t >= 1) { q.t0 = null; return pull; }
  return pull + q.from * (1 - easeOut(t));
}

// The values of a drag as shown: *vals* is null (no drag) or {name: {at, pull, hit, line}}, *at* the exact snapped value,
// *pull* how much of it is the snap's.  Returns {name: value}, sliding, and draws again until every slide is done.
export function useSnapEase(vals) {
  const [, tick] = useState(0);
  const mem = useRef({});
  const raf = useRef(0);
  useEffect(() => () => cancelAnimationFrame(raf.current), []);
  let busy = false;
  const out = {};
  if (!vals) mem.current = {};
  else if (still()) { mem.current = {}; for (const k of Object.keys(vals)) out[k] = vals[k].at; }
  else {
    const now = performance.now();
    for (const k of Object.keys(vals)) {
      const v = vals[k];
      const q = mem.current[k] || (mem.current[k] = { pull: 0, hit: false, jump: null, from: 0, t0: null });
      out[k] = v.at - v.pull + slidePull(q, v.pull, !!v.hit, now, v.line);
      if (q.t0 != null) busy = true;
    }
  }
  useEffect(() => {
    if (!busy) return;
    cancelAnimationFrame(raf.current);
    raf.current = requestAnimationFrame(() => tick((n) => n + 1));
  });
  return out;
}

// a drag of the Spike 2 canvas (snapDrag's, with *raw*, the same before the snap) as useSnapEase takes it
export function dragVals(d) {
  if (!d || !d.go || !d.raw) return null;
  const v = (at, raw, hit) => ({ at, pull: at - raw, hit: !!hit, line: Math.round(at * 1e4) / 1e4 });
  const sn = d.snapped || [];
  if (d.mode === "move") return { dx: v(d.dx, d.raw.dx, sn[0]), dy: v(d.dy, d.raw.dy, sn[1]) };
  if (d.mode === "box") return { x: v(d.x, d.raw.x, sn[0]), y: v(d.y, d.raw.y, sn[1]) };
  if (d.mode === "scale") return { f: v(d.f, d.raw.f, Math.abs(d.f - d.raw.f) > 1e-9) };
  return null;
}

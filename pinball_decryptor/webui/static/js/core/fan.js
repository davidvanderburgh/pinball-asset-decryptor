// Fan out (PAD-2354): a scene's layers spread apart in depth, so one hidden under another can be seen and picked.
// Used by every maker's scene page.  Python draws the layers (webui/scene_fan.py): {rev, size: [w, h], layers: [{id, name,
// src, box: [x, y, w, h]}]}, bottom to top, the first one (id null) the scene's background.  Styles: .fan in css/app.css.

import { html, useState, useEffect, useRef, Button, mediaUrl, cx } from "./ui.js";
import { still, dur, OVERLAYS } from "./motion.js";

// ---- the view: everything in scene pixels, counted from the middle of the scene ----
const TURN = -32 * Math.PI / 180, TIP = 18 * Math.PI / 180;     // rotateY, rotateX
const FAR = 2.4;                                                // how far the eye is, in scene widths
const FILL = 0.92, MOST = 1.15;                                 // how much of the view it fills, and its largest scale

// how far each of *n* layers comes forward: the middle one stays put
export function fanDepths(n, w) {
  const gap = n > 1 ? Math.min(0.22 * w, (0.9 * w) / (n - 1)) : 0;
  return Array.from({ length: n }, (_, i) => (i - (n - 1) / 2) * gap);
}

// where the point (x, y) of a layer *z* forward shows, before the fan is scaled to fit
export function fanProject(x, y, z, w) {
  const d = FAR * w, ca = Math.cos(TIP), sa = Math.sin(TIP), cb = Math.cos(TURN), sb = Math.sin(TURN);
  const z1 = -x * sb + z * cb;
  const k = d / (d - (y * sa + z1 * ca));
  return [(x * cb + z * sb) * k, (y * ca - z1 * sa) * k];
}

// the point of a layer *z* forward that shows at (u, v); null when it is behind the eye
export function fanUnproject(u, v, z, w) {
  const d = FAR * w, ca = Math.cos(TIP), sa = Math.sin(TIP), cb = Math.cos(TURN), sb = Math.sin(TURN);
  const a = d * cb - u * sb * ca, b = u * sa, e = u * d - d * z * sb - u * z * cb * ca;
  const f = d * sb * sa - v * sb * ca, g = d * ca + v * sa, h = v * d + d * z * cb * sa - v * z * cb * ca;
  const det = a * g - b * f;
  if (Math.abs(det) < 1e-9) return null;
  const x = (e * g - b * h) / det, y = (a * h - e * f) / det;
  return d - (y * sa + (-x * sb + z * cb) * ca) > 0 ? [x, y] : null;
}

// the scale and place that put the whole fan in *view* ({x, y, w, h}, scene pixels from the scene's corner)
export function fanFit(layers, size, view) {
  const [w, h] = size, zs = fanDepths(layers.length, w);
  let u0 = Infinity, v0 = Infinity, u1 = -Infinity, v1 = -Infinity;
  layers.forEach((l, i) => {
    const [x, y, bw, bh] = l.box;
    for (const [px, py] of [[x, y], [x + bw, y], [x, y + bh], [x + bw, y + bh]]) {
      const [u, v] = fanProject(px - w / 2, py - h / 2, zs[i], w);
      u0 = Math.min(u0, u); u1 = Math.max(u1, u); v0 = Math.min(v0, v); v1 = Math.max(v1, v);
    }
  });
  const k = Math.min(MOST, (FILL * view.w) / Math.max(1, u1 - u0), (FILL * view.h) / Math.max(1, v1 - v0));
  return { k, x: view.x + view.w / 2 - w / 2 - (k * (u0 + u1)) / 2, y: view.y + view.h / 2 - h / 2 - (k * (v0 + v1)) / 2 };
}

// the layer under (x, y) (scene pixels from the scene's corner) in the fan scaled by *fit*: the front one that shows
// something there.  *clearAt(i, fx, fy, near)* says a layer is see-through at that fraction of its box; what is only just
// missed (thin letters) counts when nothing else is there.  -> its place in *layers*, or -1
export function fanPick(layers, size, fit, x, y, clearAt) {
  const [w, h] = size, zs = fanDepths(layers.length, w);
  const u = (x - w / 2 - fit.x) / fit.k, v = (y - h / 2 - fit.y) / fit.k;
  for (const near of [false, true]) {
    for (let i = layers.length - 1; i >= 0; i--) {
      if (layers[i].id == null) continue;
      const q = fanUnproject(u, v, zs[i], w);
      if (!q) continue;
      const [bx, by, bw, bh] = layers[i].box;
      const fx = (q[0] + w / 2 - bx) / bw, fy = (q[1] + h / 2 - by) / bh;
      if (fx >= 0 && fy >= 0 && fx <= 1 && fy <= 1 && !clearAt(i, fx, fy, near)) return i;
    }
  }
  return -1;
}

// ---- the pictures ----
const MAP = 64;           // the most pixels a side a layer's see-through map has
const CLEAR = 4;          // of 255: fainter than this shows nothing

async function readLayer(l) {
  const img = new Image();
  img.src = mediaUrl(l.src);
  try { await img.decode(); } catch (e) { return null; }
  if (l.id == null) return null;
  try {
    const f = Math.min(1, MAP / Math.max(img.naturalWidth, img.naturalHeight, 1));
    const w = Math.max(1, Math.round(img.naturalWidth * f)), h = Math.max(1, Math.round(img.naturalHeight * f));
    const c = document.createElement("canvas");
    c.width = w; c.height = h;
    const g = c.getContext("2d", { willReadFrequently: true });
    g.drawImage(img, 0, 0, w, h);
    const px = g.getImageData(0, 0, w, h).data, a = new Uint8Array(w * h);
    for (let i = 0; i < a.length; i++) a[i] = px[i * 4 + 3];
    return { w, h, a };
  } catch (e) { return null; }                    // counts as solid
}

function mapClear(m, fx, fy, near) {
  if (!m) return false;
  const x = Math.min(m.w - 1, Math.floor(fx * m.w)), y = Math.min(m.h - 1, Math.floor(fy * m.h)), r = near ? 1 : 0;
  for (let j = Math.max(0, y - r); j <= Math.min(m.h - 1, y + r); j++) {
    for (let i = Math.max(0, x - r); i <= Math.min(m.w - 1, x + r); i++) if (m.a[j * m.w + i] > CLEAR) return false;
  }
  return true;
}

const twoFrames = (fn) => {
  let id = requestAnimationFrame(() => { id = requestAnimationFrame(fn); });
  return () => cancelAnimationFrame(id);
};

// The fan, over the scene's picture: put it in the box the picture fills (position: relative), always.  *fan* is what
// Python sent (null: folded), *scene* names the scene shown, *sel* the ids picked, *off* is on while the view can't fan.
// *onPick(id)* and *onFold()* tell the page; the page then sends *fan* null.
export function FanStage({ fan, scene, sel, off, onPick, onFold }) {
  // {fan, scene, maps, phase}: "wait" (its pictures are up, unseen), "open", "fold"
  const [show, setShow] = useState(null);
  const [view, setView] = useState(null);         // the part of the page it fits in, scene pixels
  const [hover, setHover] = useState(-1);
  const root = useRef(null), pad = useRef(null);
  const gone = useRef(-1);                        // the last fan folded here: the page may still hold it
  const live = useRef(null);
  live.current = show;
  const calls = useRef({});
  calls.current = { onPick, onFold };

  const fold = () => {
    const s = live.current;
    if (!s || s.phase === "fold") return;
    gone.current = s.fan.rev;
    setHover(-1);
    setShow({ ...s, phase: "fold" });
    calls.current.onFold();
  };
  const pickAt = (i) => {
    const l = live.current && live.current.fan.layers[i];
    if (l && l.id != null) calls.current.onPick(l.id);
    fold();
  };

  // another scene, or a view that can't fan: gone at once, there is nothing to fold onto
  useEffect(() => {
    if (off && fan) { gone.current = fan.rev; calls.current.onFold(); }
    if (!live.current || (!off && live.current.scene === scene)) return;
    gone.current = live.current.fan.rev;
    setShow(null);
  }, [scene, !!off]);
  useEffect(() => () => { if (live.current && live.current.phase !== "fold") calls.current.onFold(); }, []);

  const rev = fan ? fan.rev : -1;
  useEffect(() => {
    if (!fan) { if (live.current) { if (live.current.phase === "wait") setShow(null); else fold(); } return undefined; }
    if (off || rev === gone.current) return undefined;
    let on = true;
    Promise.all(fan.layers.map(readLayer)).then((maps) => { if (on) { setHover(-1); setShow({ fan, scene, maps, phase: "wait" }); } });
    return () => { on = false; };
  }, [rev]);

  // what it fits in: the visible part of the box the scene sits in
  const phase = show ? show.phase : "";
  useEffect(() => {
    if (!show) { setView(null); return undefined; }
    const el = root.current, host = el.closest(".scenes-stage, .gsc-stage") || el.parentNode;
    const W = show.fan.size[0];
    const measure = () => {
      const r = el.getBoundingClientRect(), b = host.getBoundingClientRect();
      const f = W / Math.max(1, r.width), z = host.offsetWidth ? b.width / host.offsetWidth : 1;    // the app can be zoomed
      const v = { x: (b.left + host.clientLeft * z - r.left) * f, y: (b.top + host.clientTop * z - r.top) * f,
        w: host.clientWidth * z * f, h: host.clientHeight * z * f, px: el.offsetWidth / W };
      setView((q) => (q && Object.keys(v).every((n) => Math.abs(q[n] - v[n]) < 0.01) ? q : v));
    };
    measure();
    const ro = new ResizeObserver(measure);
    ro.observe(host);
    ro.observe(el);
    host.addEventListener("scroll", measure);
    return () => { ro.disconnect(); host.removeEventListener("scroll", measure); };
  }, [show && show.fan.rev]);

  // wait -> open: once its pictures have been painted.  fold -> gone: once it is flat.
  const ready = !!view;
  useEffect(() => {
    if (phase === "wait" && ready) return twoFrames(() => setShow((s) => s && { ...s, phase: "open" }));
    if (phase !== "fold") return undefined;
    const box = pad.current && pad.current.contains(document.activeElement) && root.current.parentNode.closest("[tabindex]");
    if (box) box.focus({ preventScroll: true });
    const t = setTimeout(() => setShow((s) => (s && s.phase === "fold" ? null : s)), still() ? 0 : dur("--dur-slow") * 2 + 30);
    return () => clearTimeout(t);
  }, [phase, ready]);

  useEffect(() => {
    if (phase !== "open") return undefined;
    if (pad.current) pad.current.focus({ preventScroll: true });
    const key = (e) => {
      if (e.key !== "Escape" || document.querySelector(OVERLAYS + ", .menu")) return;
      e.preventDefault();
      e.stopImmediatePropagation();
      fold();
    };
    window.addEventListener("keydown", key, true);
    return () => window.removeEventListener("keydown", key, true);
  }, [phase]);

  if (!show) return html`<div class="fan" ref=${root} hidden></div>`;
  const { layers, size } = show.fan, [W, H] = size, n = layers.length;
  const fit = view ? fanFit(layers, size, view) : { k: 1, x: 0, y: 0 };
  const open = phase === "open", zs = fanDepths(n, W), px = view ? view.px : 1;
  const picked = new Set((sel || []).map(String));
  const under = (e) => {
    const r = root.current.getBoundingClientRect();
    return fanPick(layers, size, fit, ((e.clientX - r.left) * W) / r.width, ((e.clientY - r.top) * H) / r.height,
      (i, fx, fy, near) => mapClear(show.maps[i], fx, fy, near));
  };
  const stop = (fn) => (e) => { e.stopPropagation(); if (fn) fn(e); };
  const key = (e) => {
    if (e.ctrlKey || e.metaKey) return;
    e.stopPropagation();                          // Delete and the arrows are the picture's own, under this
    const by = { ArrowUp: 1, ArrowRight: 1, ArrowDown: -1, ArrowLeft: -1 }[e.key];
    if (by) {
      e.preventDefault();
      setHover((i) => { for (let j = i < 0 ? (by > 0 ? 0 : n) + by : i + by; j >= 0 && j < n; j += by) if (layers[j].id != null) return j; return i; });
    } else if (e.key === "Enter" || e.key === " ") {
      e.preventDefault();
      if (hover >= 0) pickAt(hover);
    }
  };
  const lay = (l, i) => html`<div key=${i} class=${cx("fan-layer", l.id == null && "back", i === hover && "hover", l.id != null && picked.has(String(l.id)) && "sel")}
      style=${`left:${(l.box[0] / W) * 100}%;top:${(l.box[1] / H) * 100}%;width:${(l.box[2] / W) * 100}%;height:${(l.box[3] / H) * 100}%;`
        + `transform:translateZ(${open ? zs[i] * px : 0}px)`}>
      <img src=${mediaUrl(l.src)} alt="" draggable="false" decoding="sync" /></div>`;
  // the name of the layer under the pointer, by its top left corner
  let tag = null;
  if (open && hover >= 0 && view) {
    const [bx, by] = layers[hover].box, [u, v] = fanProject(bx - W / 2, by - H / 2, zs[hover], W);
    const tx = Math.max(view.x, Math.min(view.x + view.w * 0.8, W / 2 + fit.x + u * fit.k));
    const ty = Math.max(view.y + 26 / px, H / 2 + fit.y + v * fit.k);
    tag = html`<div class="fan-tag" role="status" style=${`left:${(tx / W) * 100}%;top:${(ty / H) * 100}%`}>${layers[hover].name}</div>`;
  }
  return html`<div class=${cx("fan", phase !== "wait" && "on", phase === "wait" || still() ? "" : "go")} ref=${root}>
    <div class="fan-place" style=${open ? `--k:${fit.k};transform:translate(${(fit.x / W) * 100}%, ${(fit.y / H) * 100}%) scale(${fit.k})`
      : "transform:translate(0%, 0%) scale(1)"}>
      <div class="fan-eye" style=${`perspective:${FAR * W * px}px`}>
        <div class="fan-tilt" style=${open ? "transform:rotateX(18deg) rotateY(-32deg)" : "transform:rotateX(0deg) rotateY(0deg)"}>
          ${layers.map(lay)}
        </div>
      </div>
    </div>
    ${tag}
    ${view && phase !== "wait" ? html`<div class=${cx("fan-pad", hover >= 0 && "hit")} ref=${pad} tabindex="0" role="group"
        aria-label="The scene's layers, spread apart. The arrow keys step through them, Enter picks one, Escape folds them flat."
        style=${`left:${(view.x / W) * 100}%;top:${(view.y / H) * 100}%;width:${(view.w / W) * 100}%;height:${(view.h / H) * 100}%`}
        onPointerDown=${stop()} onMouseDown=${stop()} onPointerUp=${stop()}
        onPointerMove=${stop((e) => { if (open) setHover(under(e)); })} onPointerLeave=${() => setHover(-1)}
        onClick=${stop((e) => { if (open && e.button === 0) pickAt(under(e)); })} onKeyDown=${key}>
      ${open ? html`<div class="fan-hint">Click a layer to pick it</div>` : null}
    </div>` : null}
  </div>`;
}

// The button that opens and folds it.  *few*: the scene has nothing to spread.
export function FanButton({ fan, busy, few, onToggle }) {
  return html`<${Button} size="sm" kind="ghost" icon="scenes" cls=${cx("fan-btn", fan && "on")} busy=${!!busy} disabled=${!fan && !busy && few}
    title=${few && !fan ? "This scene has only one layer." : fan ? "Puts the layers back into one flat picture."
      : "Spreads the scene's layers apart so you can see what is under what. Click one to pick it."}
    onClick=${() => { onToggle(!fan && !busy); }}>${fan ? "Fold flat" : "Fan out"}<//>`;
}

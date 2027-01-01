// The virtual playfield page (and the villain vision page, ?page=lcd).
//
// playfield.py owns every decision; this draws what it is told and sends back
// what was pressed. Plain JavaScript on purpose: the page also runs in the
// macOS container's WebKit and a Linux desktop's browser, with nothing to
// build and nothing to fetch but this server.
//
// Node can require() this file for its tests (pfHit is exported at the end):
// the top-level code that touches the DOM, `location` or the window only runs
// where there is a document.
"use strict";

const Q = new URLSearchParams(typeof location === "undefined" ? "" : location.search);
const TOKEN = Q.get("t") || "";
const PAGE = Q.get("page") || "main";
// PAD-668: rings inserts on the field view's picture (set by fieldView)
let markInserts = null;

// ---------------------------------------------------------------- transport
function api(m, ...a) {
  return fetch("/api?t=" + encodeURIComponent(TOKEN), {
    method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ m, a }),
  }).then((r) => r.json()).then((j) => (j.ok ? j.r : Promise.reject(new Error(j.error))))
    .catch((e) => { console.warn("api", m, e); return null; });
}
async function getState() {
  const r = await fetch("/state?t=" + encodeURIComponent(TOKEN) + "&page=" + PAGE);
  return r.json();
}
let seq = 0;
const handlers = {};
function on(type, fn) { handlers[type] = fn; }
function dispatch(ev) { const h = handlers[ev.type]; if (h) h(ev.data); }
function listen() {
  let opened = false;
  let es = null;
  try {
    es = new EventSource("/events?t=" + encodeURIComponent(TOKEN) + "&since=" + seq);
    es.onopen = () => { opened = true; };
    es.onmessage = (m) => { seq = Number(m.lastEventId) || seq; dispatch(JSON.parse(m.data)); };
  } catch (e) { es = null; }
  // an engine whose EventSource never opens gets long polling instead
  setTimeout(() => { if (!opened) { if (es) es.close(); poll(); } }, 4000);
}
async function poll() {
  for (;;) {
    try {
      const r = await fetch("/events?poll=1&wait=20&t=" + encodeURIComponent(TOKEN) + "&since=" + seq);
      const j = await r.json();
      for (const ev of j.events) { seq = ev.seq; dispatch(ev.e); }
    } catch (e) { await new Promise((ok) => setTimeout(ok, 1000)); }
  }
}
on("close", () => { try { window.close(); } catch (e) { /* the host closes it */ } });

// ---------------------------------------------------------------- helpers
function el(tag, cls, text) {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text != null) e.textContent = text;
  return e;
}
function btn(label, onClick, cls) {
  const b = el("button", "btn" + (cls ? " " + cls : ""), label);
  b.type = "button";
  b.addEventListener("click", onClick);
  return b;
}
const tipEl = typeof document === "undefined" ? null : document.getElementById("tip");
function showTip(text, x, y) {
  if (!text) { hideTip(); return; }
  tipEl.textContent = text;
  tipEl.hidden = false;
  const w = tipEl.offsetWidth, h = tipEl.offsetHeight;
  let tx = x + 16, ty = y + 14;
  if (tx + w > innerWidth - 6) tx = Math.max(6, x - w - 12);
  if (ty + h > innerHeight - 6) ty = Math.max(6, y - h - 10);
  tipEl.style.left = tx + "px";
  tipEl.style.top = ty + "px";
}
function hideTip() { tipEl.hidden = true; }
// PAD-1237: words in the bottom bar give way to its controls, cut with an
// ellipsis; hovering `host` then shows them whole. Uncut words carry no
// tooltip (they are all there already).
function tipWhenCut(host, words) {
  host.addEventListener("pointerenter", () => {
    if (words.scrollWidth > words.clientWidth + 1) host.title = words.textContent;
    else host.removeAttribute("title");
  });
}
// hold something for as long as the mouse button is down, wherever the
// pointer goes meanwhile (the release opens what was HELD)
function holdWith(target, ev, down, up) {
  ev.preventDefault();
  try { target.setPointerCapture(ev.pointerId); } catch (e) { /* ignore */ }
  down();
  const done = () => {
    target.removeEventListener("pointerup", done);
    target.removeEventListener("pointercancel", done);
    target.removeEventListener("lostpointercapture", done);
    up();
  };
  target.addEventListener("pointerup", done);
  target.addEventListener("pointercancel", done);
  target.addEventListener("lostpointercapture", done);
}

// ---------------------------------------------------------------- hit test
// The artwork's marker size, which the hit test and the drawing share.
const PF_LED_R = 5.5;
// PAD-1468: a numbered spot (a switch placed by a manual's switch photo, on a
// plain field): a disc this big at the view's scale, within reason
const pfSpotR = (scale) => Math.max(9, Math.min(15, 10.5 * scale));

// ---------------------------------------------------------------- motion (PAD-2474)
// The servers send what IS (a lamp's level, a coil on, a flipper up); these say how it is SHOWN getting there. PURE, so
// Node can test them; the page skips them all, landing at once, when the computer asks for less motion.
const PF_WARM = 45, PF_COOL = 110;     // a bulb's filament, ms: it lights quicker than it goes out
const PF_BAT_UP = 50, PF_BAT_DOWN = 90, PF_COIL_RING = 220;
const PF_LONG = 250;                   // a gap this long (a hidden window) is not played back: land on the target

// 0..1 walking to 1 (on) or 0 (off), `up` or `down` ms for the whole way
function ramp(pos, on, dt, up, down) {
  const ms = on ? up : down;
  if (!(ms > 0) || dt >= PF_LONG) return on ? 1 : 0;
  return on ? Math.min(1, pos + dt / ms) : Math.max(0, pos - dt / ms);
}

// A bulb on its way from `v` to another light: [r,g,b,a,rad] or null for dark. `c` is the colour times the level, so a
// change of colour crosses straight over; `dark` is how much of the unlit insert shows through; `top` is the level the
// cooling started from.
function bulbFrom(v, to) {
  const s = v || to;
  if (!s) return null;
  const a = v ? v[3] : 0;
  return { c: [s[0] * a, s[1] * a, s[2] * a], a, rad: s[4], dark: v ? 0 : 1, top: a };
}

// One step of dt ms towards `to`. Null when it has arrived: `to` itself is then what to draw.
function bulbStep(b, to, dt) {
  if (!b || dt >= PF_LONG) return null;
  const at = to ? to[3] : 0;
  const k = 1 - Math.exp(-dt / (at >= b.a ? PF_WARM : PF_COOL));
  const go = (x, y) => x + (y - x) * k;
  const want = to ? [to[0] * at, to[1] * at, to[2] * at] : [0, 0, 0];
  const n = { c: b.c.map((x, i) => go(x, want[i])), a: go(b.a, at), rad: to ? go(b.rad, to[4]) : b.rad,
    dark: go(b.dark, to ? 0 : 1), top: at >= b.a ? at : b.top };
  if (Math.abs(n.a - at) < 0.012 && Math.abs(n.dark - (to ? 0 : 1)) < 0.02
    && n.c.every((x, i) => Math.abs(x - want[i]) < 3)) return null;
  return n;
}

// What a bulb on its way looks like, as a server's own [r,g,b,a,rad]. A cooling filament goes orange before it goes out.
function bulbLook(b, to) {
  const at = to ? to[3] : 0, a = Math.max(b.a, 1e-4);
  const cold = b.top > at ? Math.max(0, Math.min(1, (b.top - b.a) / b.top)) * Math.max(0, (b.a - at) / a) : 0;
  const hue = (i, k) => Math.max(0, Math.min(255, Math.round(b.c[i] / a * (1 - k * cold))));
  return [hue(0, 0), hue(1, 0.45), hue(2, 0.8), Math.min(1, b.a), b.rad];
}

// Where a bat's tip is, `pos` of the way up: it turns round its pivot the short way, it does not slide across
function batTip(pivot, tip, up, pos) {
  if (pos <= 0) return tip;
  if (pos >= 1) return up;
  const a0 = Math.atan2(tip[1] - pivot[1], tip[0] - pivot[0]), a1 = Math.atan2(up[1] - pivot[1], up[0] - pivot[0]);
  const d0 = Math.hypot(tip[0] - pivot[0], tip[1] - pivot[1]), d1 = Math.hypot(up[0] - pivot[0], up[1] - pivot[1]);
  let turn = a1 - a0;
  if (turn > Math.PI) turn -= 2 * Math.PI; else if (turn < -Math.PI) turn += 2 * Math.PI;
  const a = a0 + turn * pos, d = d0 + (d1 - d0) * pos;
  return [pivot[0] + Math.cos(a) * d, pivot[1] + Math.sin(a) * d];
}

// The ring a coil throws as it fires: how far out (0..1) and how strong, or null once it is spent
function coilPulse(age) {
  if (!(age >= 0) || age >= PF_COIL_RING) return null;
  const t = age / PF_COIL_RING;
  return { out: 1 - (1 - t) * (1 - t), a: 1 - t };
}

// The lamps on their way, by key. `was` is what each showed when its new value came.
function bulbSet() {
  const on = {};
  return {
    set(k, was, to) { if (!on[k]) { const b = bulbFrom(was, to); if (b) on[k] = b; } },
    step(all, dt) {
      let n = 0;
      for (const k in on) { const b = bulbStep(on[k], all[k], dt); if (b) { on[k] = b; n++; } else delete on[k]; }
      return n > 0;
    },
    // [what to draw, how much of the unlit insert is under it]
    look(k, v) { const b = on[k]; return b ? [bulbLook(b, v), b.dark] : [v, v ? 0 : 1]; },
    clear() { for (const k in on) delete on[k]; },
  };
}

// Tk's hit test, kept: the topmost marker whose SHAPE overlaps a 6 px box
// round the pointer - an unfilled ring or square is hit on its outline
// only, a lit or dark insert on its disc - with switches over coils over
// inserts, so "which device does a click reach" is what it was (item 24).
// PURE, so Node can test it: `view` is the field spec (switches, coils,
// fixtures), `fx` the fixtures' drawn state, `scale` the artwork's, and the
// made-state dots are not an input at all - they are never a hit target.
function pfHit(view, fx, scale, px, py) {
  const LED_R = PF_LED_R;
  const x0 = px - 3, y0 = py - 3, x1 = px + 3, y1 = py + 3;
  const near = (cx, cy) => Math.hypot(Math.max(x0 - cx, 0, cx - x1), Math.max(y0 - cy, 0, cy - y1));
  const far = (cx, cy) => Math.hypot(Math.max(Math.abs(x0 - cx), Math.abs(x1 - cx)),
    Math.max(Math.abs(y0 - cy), Math.abs(y1 - cy)));
  const ring = (cx, cy, r, w) => near(cx, cy) <= r + w / 2 && far(cx, cy) >= r - w / 2;
  const sq = (cx, cy, h, w) => {
    const o = h + w / 2, i = h - w / 2;
    const overlaps = x1 >= cx - o && x0 <= cx + o && y1 >= cy - o && y0 <= cy + o;
    const inside = x0 > cx - i && x1 < cx + i && y0 > cy - i && y1 < cy + i;
    return overlaps && !inside;
  };
  for (let n = view.switches.length - 1; n >= 0; n--) {
    const [k, x, y, , spot] = view.switches[n];
    if (spot != null ? near(x * scale, y * scale) <= pfSpotR(scale)
      : ring(x * scale, y * scale, 6, 2)) return ["switch", k];
  }
  for (let n = view.coils.length - 1; n >= 0; n--) {
    const [k, x, y] = view.coils[n];
    if (sq(x * scale, y * scale, 7, 2)) return ["coil", k];
  }
  for (let n = view.fixtures.length - 1; n >= 0; n--) {
    const [fid, x, y] = view.fixtures[n];
    const v = fx[fid];
    const r = v ? v[4] : LED_R;
    if (near(x * scale, y * scale) <= r + (v ? 0 : 0.5)) return ["led", fid];
  }
  return null;
}

// ------------------------------------------------------- the cabinet column
// PAD-500: where every one of the cabinet's own lights goes in a W x H column
// beside the artwork. The sections come from playfield.py in column order
// (topper, speakers, back panel, blades): a topper or back panel on its own
// drawing keeps that drawing's shape in at most a third of the column (lamps
// with no place on it in a row beneath), the speakers are a ring (they ring
// the backbox speakers; pixel 1 at the top, clockwise in chain order), any
// other strip wraps in chain order, and the blades stand in whatever height is
// left, one bar a side with pixel 1 at the BOTTOM - where King Kong's picture
// puts it. PURE, so Node can test it: marks are {cid, x, y, r} (a dot) or
// {cid, x, y, w, h} (a bar segment), centred; labels {text, sub, x, y};
// switches {k, id, name, x, y, r, h} - a ring at x, y and its name after it,
// h the row's height (PAD-1179: the back panel's, Iron Maiden's bullseye).
const CAB_PAD = 6, CAB_LABEL = 26;
function cabLayout(sections, W, H) {
  const inner = Math.max(10, W - 2 * CAB_PAD);
  const marks = [], labels = [], switches = [];
  let y = CAB_PAD;
  for (const s of sections) {
    labels.push({ text: s.label, sub: (s.where || "node " + s.node) + (s.board ? " · " + s.board : ""), x: CAB_PAD, y });
    y += CAB_LABEL;
    if (s.bars) {
      const n = Math.max(1, ...s.bars.map((b) => b.length));
      const avail = Math.max(20, H - CAB_PAD - y);
      const pitch = avail / n;
      const nb = s.bars.length;
      const bw = Math.max(3, Math.min(14, inner / (2 * nb + 1)));
      const gap = (inner - nb * bw) / (nb + 1);
      s.bars.forEach((bar, j) => {
        const x = CAB_PAD + gap + j * (bw + gap) + bw / 2;
        bar.forEach((cid, i) => marks.push({ cid, x, y: y + avail - (i + 0.5) * pitch, w: bw, h: Math.max(1, pitch - 1) }));
      });
      y += avail + 8;
    } else if (s.pos) {
      const xs = s.pos.map((p) => p[1]), ys = s.pos.map((p) => p[2]);
      const x0 = Math.min(...xs), y0 = Math.min(...ys);
      const bw = Math.max(1, Math.max(...xs) - x0), bh = Math.max(1, Math.max(...ys) - y0);
      const r = Math.max(1.5, Math.min(4, inner / 40));
      const k = Math.min((inner - 2 * r) / bw, Math.max(10, H / 3 - 2 * r) / bh);
      const ox = CAB_PAD + (inner - bw * k) / 2;
      for (const [cid, px, py] of s.pos) marks.push({ cid, x: ox + (px - x0) * k, y: y + r + (py - y0) * k, r });
      y += bh * k + 2 * r + 10;
    } else if (s.ring) {
      const n = Math.max(1, s.ring.length);
      const R = Math.max(8, Math.min(inner / 2 - 6, H / 8));
      const r = Math.max(1.5, Math.min(5, 0.8 * Math.PI * R / n));
      const cx = CAB_PAD + inner / 2, cy = y + R + r;
      s.ring.forEach((cid, i) => {
        const a = -Math.PI / 2 + 2 * Math.PI * i / n;
        marks.push({ cid, x: cx + R * Math.cos(a), y: cy + R * Math.sin(a), r });
      });
      y += 2 * (R + r) + 10;
    }
    // any other strip is a row in chain order; a positioned section's lamps
    // with no place on its picture (PAD-705: the BACKPANEL GI) go under it
    if (s.row && !s.bars && !s.ring) {
      const p = Math.max(6, Math.min(11, inner / 10));
      const per = Math.max(1, Math.floor(inner / p));
      s.row.forEach((cid, i) => marks.push({ cid, x: CAB_PAD + p / 2 + (i % per) * p, y: y + p / 2 + Math.floor(i / per) * p, r: p * 0.38 }));
      y += Math.ceil(s.row.length / per) * p + 10;
    }
    // the back panel's switches, a labelled row each: on its picture they
    // sit too close to tell apart at the column's size
    if (s.sw && s.sw.length) {
      const h = Math.max(13, Math.min(18, inner / 7));
      const r = Math.max(3.5, h * 0.3);
      s.sw.forEach(([k, name, id], i) => switches.push({ k, id, name, x: CAB_PAD + r + 2, y: y + h / 2 + i * h, r, h }));
      y += s.sw.length * h + 10;
    }
  }
  return { marks, labels, switches };
}

// the switch row under a point: anywhere along its row, ring or name
function cabSwHit(switches, W, px, py) {
  for (const s of switches) {
    if (Math.abs(py - s.y) <= s.h / 2 && px >= s.x - s.r - 2 && px <= W) return s;
  }
  return null;
}

// The switch list's swatch grid gives the same two boards the same shapes: the
// speakers' block a ring of round cells, pixel 1 at the top and clockwise, and
// the blades' block a column a side, pixel 1 at the bottom. Slots are grid
// cell keys in order, null where the wire has not shown that pixel yet (it
// gets no cell, and the others keep their places). PURE: {w, h, at: [{k, x,
// y, w, h}]}, top-left corners inside a w x h box. CELL is .pf-grid .c's size.
const CELL = 12, GRID_W = 152;
function gridRing(slots) {
  const n = Math.max(1, slots.length);
  const R = Math.min((GRID_W - CELL) / 2, Math.max(24, n * (CELL + 4) / (2 * Math.PI)));
  const c = Math.max(5, Math.min(CELL, 2 * Math.PI * R / n - 3));
  const at = [];
  slots.forEach((k, i) => {
    if (k == null) return;
    const a = -Math.PI / 2 + 2 * Math.PI * i / n;
    at.push({ k, x: R + R * Math.cos(a) + (CELL - c) / 2, y: R + R * Math.sin(a) + (CELL - c) / 2, w: c, h: c });
  });
  return { w: 2 * R + CELL, h: 2 * R + CELL, at };
}
function gridBars(bars) {
  const n = Math.max(1, ...bars.map((b) => b.length));
  const pitch = n <= 60 ? 8 : Math.max(4, Math.floor(480 / n));
  const GAP = 14, at = [];
  bars.forEach((bar, j) => bar.forEach((k, i) => {
    if (k != null) at.push({ k, x: j * (CELL + GAP), y: (n - 1 - i) * pitch, w: CELL, h: pitch - 2 });
  }));
  return { w: bars.length * CELL + (bars.length - 1) * GAP, h: n * pitch - 2, at };
}

// the mark under a point, for the tooltip: a dot is hit a little past its
// edge, a bar segment anywhere across its bar's width
function cabHit(marks, px, py) {
  for (const m of marks) {
    if (m.w ? Math.abs(px - m.x) <= m.w / 2 + 2 && Math.abs(py - m.y) <= m.h / 2 + 0.5
      : Math.hypot(px - m.x, py - m.y) <= m.r + 2) return m.cid;
  }
  return null;
}

// report where this window is, for the next open (the native host knows it
// itself; a browser window only knows it from here)
let lastGeom = "";
if (typeof document !== "undefined") {
  setInterval(() => {
    const g = [screenX, screenY].join(",");
    if (g !== lastGeom) { lastGeom = g; api("geom", PAGE, screenX, screenY); }
  }, 2000);

  if (PAGE === "lcd") startLcd(); else startMain();
}

// ============================================================ the main page
function startMain() {
  let S = null;              // the snapshot
  // PAD-2474: read as it is asked, so a change of the computer's setting takes at once
  const stillness = matchMedia("(prefers-reduced-motion: reduce)");
  const still = () => stillness.matches;
  // The lights as LEDs (at once) or as bulbs (warming up, fading); pfweb.py keeps the pick for each game
  let bulbs = false;
  let onLamps = [];          // what a change of it repaints
  function lampPicker() {
    const box = el("div", "pf-look pf-lamplook"), pick = {};
    const shown = () => { for (const k in pick) pick[k].classList.toggle("on", (k === "bulb") === bulbs); };
    for (const [k, label, words] of [
      ["led", "LEDs", "Lights go on and off at once, like LEDs. Kept for this game."],
      ["bulb", "Bulbs", "Lights warm up and fade out, like the bulbs in an older game. Kept for this game."],
    ]) {
      pick[k] = btn(label, () => {
        pick[k].blur();                 // never keep the keyboard: the space bar is the Action Button
        if ((k === "bulb") === bulbs) return;
        bulbs = k === "bulb";
        shown();
        for (const f of onLamps) f();
        api("lamp_look", k);
      });
      pick[k].title = words;
      box.append(pick[k]);
    }
    shown();
    return box;
  }
  let view = null;           // the drawn view's live parts
  const picUrl = (key) => "/blob/" + key + "?t=" + encodeURIComponent(TOKEN);
  // PAD-2723: everything that moves over the page is a picture nobody can press
  const fx = el("div", "pf-fx");
  document.body.append(fx);
  // where a picture of the game's screen sits over the playfield view
  function overView(ratio) {
    const at = document.querySelector(".pf-stagewrap") || document.querySelector(".pf-main") || app;
    const b = at.getBoundingClientRect();
    const w = Math.min(b.width * .86, b.height * .7 * ratio, 640), h = w / ratio;
    return { left: b.left + (b.width - w) / 2, top: b.top + (b.height - h) / 2, width: w, height: h };
  }
  const place = (e, r) => {
    for (const k of ["left", "top", "width", "height"]) e.style[k] = r[k] + "px";
  };
  const from = (a, b) => "translate(" + (a.left - b.left) + "px," + (a.top - b.top) + "px) scale("
    + (a.width / b.width) + "," + (a.height / b.height) + ")";
  // a loaded picture, or null when it is gone
  const loadPic = (key) => new Promise((ok) => {
    const i = new Image();
    i.onload = () => ok(i);
    i.onerror = () => ok(null);
    i.src = picUrl(key);
  });
  const EASE = "cubic-bezier(.3,.7,.2,1)";

  // ---- the shelf's moves: a save drops its picture in, a load lifts it off ---
  const shelf = (() => {
    let mine = {};             // {slot: key} pictures this page put there before the list says so
    let saving = null, lifted = null, held = null;
    const redraw = () => { if (view && view.shelf) view.shelf.paint(); };
    async function drop(slot, key) {
      const img = await loadPic(key);
      if (!img || saving !== slot) return;
      const land = () => { if (saving === slot) { mine[slot] = key; redraw(); } };
      const to = !still() && view && view.shelf && view.shelf.spot(slot);
      if (!to) { land(); return; }
      const r = overView(img.naturalWidth / img.naturalHeight);
      img.className = "pic";
      place(img, r);
      fx.append(img);
      const a = img.animate([
        { transform: "scale(.96)", opacity: 0, offset: 0 },
        { transform: "none", opacity: 1, offset: .2, easing: EASE },
        { transform: from(to, r), opacity: 1, offset: 1 },
      ], { duration: 480 });
      a.onfinish = a.oncancel = () => { img.remove(); land(); };
    }
    async function lift(slot, key) {
      const img = await loadPic(key);
      if (!img || lifted !== slot) return;
      const at = view && view.shelf && view.shelf.spot(slot);
      if (still() || !at) return;
      const r = overView(img.naturalWidth / img.naturalHeight);
      const dim = el("div", "dim");
      const host = document.querySelector(".pf-stagewrap") || app;
      place(dim, host.getBoundingClientRect());
      img.className = "pic";
      place(img, r);
      fx.append(dim, img);
      dim.animate([{ opacity: 0 }, { opacity: 1 }], { duration: 350 });
      img.animate([{ transform: from(at, r) }, { transform: "none" }], { duration: 350, easing: EASE });
      held = { img, dim, r, slot };
    }
    function letGo(ok) {
      const h = held;
      held = null;
      if (!h) return;
      const at = !ok && view && view.shelf && view.shelf.spot(h.slot);
      h.dim.animate([{ opacity: 1 }, { opacity: 0 }], { duration: 200, fill: "forwards" });
      const a = at
        ? h.img.animate([{ transform: "none" }, { transform: from(at, h.r) }], { duration: 300, easing: EASE, fill: "forwards" })
        : h.img.animate([{ opacity: 1 }, { opacity: 0 }], { duration: 200, fill: "forwards" });
      a.onfinish = a.oncancel = () => { h.img.remove(); h.dim.remove(); };
    }
    return {
      pic: (slot) => mine[slot] || ((S && S.slot_pics) || {})[slot],
      saving: () => saving, lifted: () => lifted,
      settle() { if (saving == null) { mine = {}; } },
      moved(m) {
        if (m.do === "save") {
          if (m.at === "start") saving = m.slot;
          if (m.at === "shot") { drop(m.slot, m.pic); return; }
          if (m.at === "end") { saving = null; if (!m.ok) delete mine[m.slot]; }
        } else if (m.at === "start") {
          letGo(true);
          lifted = m.slot;
          if (m.pic) lift(m.slot, m.pic);
        } else {
          lifted = null;
          letGo(m.ok);
        }
        redraw();
      },
    };
  })();

  // ---- Rewind: the kept pictures, newest first, while the game goes back -----
  const tape = (() => {
    const RUN = 900, HOLD = 1500, FADE = 200;
    let now = null;            // the one playing
    let early = null;          // a landing that came before its pictures did
    const near = (ages, ms) => ages.reduce((b, a, i) => (Math.abs(a - ms) < Math.abs(ages[b] - ms) ? i : b), 0);
    // two arrows pointing back, in dots
    function arrows() {
      const c = el("canvas", "mark");
      c.width = 60; c.height = 44;
      const g = c.getContext("2d");
      g.fillStyle = "#ff9a2e";
      for (let t = 0; t < 2; t++) {
        for (let y = 0; y < 7; y++) {
          for (let x = 3 - Math.min(y, 6 - y); x < 4; x++) {
            g.beginPath(); g.arc(5 + (t * 5 + x) * 6, 4 + y * 6, 2.4, 0, 7); g.fill();
          }
        }
      }
      return c;
    }
    function end(p) {
      if (p.over) return;
      p.over = true;
      if (now === p) now = null;
      const a = p.box.animate([{ opacity: 1 }, { opacity: 0 }], { duration: FADE, fill: "forwards" });
      a.onfinish = a.oncancel = () => p.box.remove();
    }
    return {
      async play(d) {
        if (still()) return;
        const strip = await loadPic(d.key);
        if (!strip) return;
        if (now) { now.over = true; now.box.remove(); now = null; }
        const first = early && performance.now() - early.t < 1500 ? early : null;
        early = null;
        if (first && first.ms === null) return;   // the game had nothing to go back to
        const box = el("div", "tape"), c = el("canvas", "scr"), far = el("span", "far");
        c.width = d.w; c.height = d.h;
        const g = c.getContext("2d");
        box.append(c, arrows(), far);
        place(box, overView(d.w / d.h));
        fx.append(box);
        const p = now = { box, over: false, stop: near(d.ages, d.back_ms), home: !!d.landed };
        if (first) { p.stop = near(d.ages, first.ms); p.home = true; }
        p.land = (ms) => { if (ms === null) { end(p); return; } p.stop = near(d.ages, ms); p.home = true; };
        const t0 = performance.now();
        let shown = -1, there = 0;
        const step = (t) => {
          if (p.over) return;
          const i = Math.min(p.stop, Math.floor(Math.max(0, t - t0) / RUN * (p.stop + 1)));
          if (i !== shown) {
            shown = i;
            g.drawImage(strip, 0, i * d.h, d.w, d.h, 0, 0, d.w, d.h);
            far.textContent = "-" + Math.round(d.ages[i] / 1000) + " s";
          }
          if (t - t0 >= RUN) {
            there = there || t;
            if ((p.home && t - there > 120) || t - there > HOLD) { end(p); return; }
          }
          requestAnimationFrame(step);
        };
        requestAnimationFrame(step);
      },
      landed(ms) {
        if (now) now.land(ms);
        else early = { ms, t: performance.now() };
      },
    };
  })();
  // PAD-424: the artwork jiggles while the shaker runs, unless that is unticked
  let shakeArt = true;
  try { shakeArt = localStorage.getItem("pf-shake-art") !== "0"; } catch (e) { /* no storage */ }
  const app = document.getElementById("app");

  async function load() {
    S = await getState();
    seq = Math.max(seq, S._seq || 0);
    document.title = S.title || "virtual playfield";
    render();
  }
  on("layout", () => load());
  on("frame", (f) => view && view.frame(f));
  on("slots", (s) => {
    if (S) { S.slots = s.values; S.state_busy = s.busy; S.slot_pics = s.pics || {}; }
    if (!s.busy) shelf.settle();
    if (view) view.slots(s);
  });
  on("state", (m) => shelf.moved(m));
  on("rewind", (r) => tape.play(r));
  on("landed", (r) => tape.landed(r.back_ms));
  on("run", (r) => { if (S) S.run = r; if (view) view.run(r); });
  on("clips", (c) => { if (S) S.clips = c; if (view) view.clips(c); });
  on("play", (p) => { if (S) S.play = p; if (view && view.play) view.play(p); });

  function render() {
    app.textContent = "";
    hideTip();
    const body = el("div", "pf-body");
    const main = el("div", "pf-main");
    body.append(main);
    const status = el("div", "pf-status");
    // Which rig this window belongs to, and whose run it is: the coloured band
    // across the top and a chip at the front of the status bar. Absent for an
    // unlabelled run in the ordinary rig - David's own, from main.
    const rig = S.rig || {};
    if (rig.slot || rig.label) {
      app.dataset.rig = String(Math.min(rig.slot || 0, 5));   // the rigs with a colour (pf.css --rig-N; 5 since PAD-649)
      const chip = el("span", "pf-rig",
        rig.slot ? ("rig " + rig.slot + (rig.label ? " \u00b7 " + rig.label : "")) : rig.label);
      chip.title = rig.slot
        ? "This window belongs to rig " + rig.slot + (rig.label ? ", started for " + rig.label : "")
        : "Started for " + rig.label;
      status.append(chip);
    } else {
      delete app.dataset.rig;
    }
    // PAD-1237: the bar is the run's controls alone, on one row. What the
    // last press said (a ball, a helper) is the BALLS section's, and the save
    // states are a side-panel section of their own, below.
    const msg = el("div", "pf-msg", S.status || "");
    status.append(el("span", "sp"));
    const run = runCluster(S.run);
    // PAD-1198: Stop emulator on its own at the far left, away from Pause
    if (run.stop) status.prepend(run.stop);
    status.append(run.el);
    let v;
    bulbs = S.lamp_look === "bulb";
    onLamps = [];
    if (S.kind === "field") v = fieldView(main);
    else if (S.kind === "schematic") v = schematicView(main);
    else v = waitingView(main);
    let panel = null;
    if (S.panel) { panel = keyPanel(S.panel); body.append(panel.el); }
    // before padbinds brings the key panel, the side panel is the window's own:
    // the ball controls (PAD-668: never over the playfield) under the info
    let side = panel ? panel.el : null;
    if (!side && ((S.view && S.view.info) || v.side || S.savestates)) { side = el("aside", "pf-panel"); body.append(side); }
    // the extra information (PAD-238) sits at the head of the side panel,
    // folded away, never over the playfield
    let info = null;
    if (S.view && S.view.info) {
      info = infoPanel(S.view.info, S.live || []);
      side.prepend(info.el);
    }
    // the ball controls right under it, where the key panel's BALLS section sits
    if (v.side) { if (info) info.el.after(v.side); else side.prepend(v.side); }
    const top = v.side && info ? { el: v.side } : info;
    // the cabinet's shaker motor (PAD-424): open under the info, because it
    // is the one coil the artwork has no place for
    let shaker = null;
    if (info && S.view.shaker) {
      shaker = shakerPanel(S.view.shaker, (S.dyn || {}).shaker);
      top.el.after(shaker.el);
    }
    // the cabinet's own lighting (PAD-500): what the column holds, and the
    // "Expression lights" tick box on a title that has blades or speakers
    let cabp = null;
    if (info && S.view.cab_panel) { cabp = cabPanel(S.view.cab_panel); (shaker || top).el.after(cabp.el); }
    // the single-colour inserts' colours (PAD-668), last in the column
    if (info && S.view.lens && S.view.lens.length) (cabp || shaker || top).el.after(lensPanel(S.view.lens).el);
    // PAD-827: the clips the game plays, right under the info, where a shot's
    // clip is read off as it starts
    let clips = null;
    if (side && S.clips) {
      clips = clipsPanel(S.clips);
      if (top) top.el.after(clips.el); else side.prepend(clips.el);
    }
    // PAD-1237: SAVE STATES, under the clips (off the bottom bar)
    let states = null;
    if (side && S.savestates) {
      states = statesPanel();
      const after = clips || top;
      if (after) after.el.after(states.el); else side.prepend(states.el);
    }
    // PAD-1978: PLAY & FILM, right under the BALLS section
    let play = null;
    if (v.film && S.play) {
      if (!side) { side = el("aside", "pf-panel"); body.append(side); }
      play = playPanel(S.play, v.film);
      const under = (panel && panel.ballSec) || v.side;
      if (under && under.parentNode) under.after(play.el); else side.prepend(play.el);
    }
    // the last press's answer, in the BALLS section (or atop the side panel;
    // in the bar only for a window with no side panel at all)
    const ballSec = (panel && panel.ballSec) || v.side;
    if (ballSec) {
      const nt = ballSec.querySelector(".kp-note");
      if (nt) nt.before(msg); else ballSec.append(msg);
    } else if (side) side.prepend(msg);
    else { msg.className = "txt"; tipWhenCut(msg, msg); status.querySelector(".sp").replaceWith(msg); }
    // PAD-1090: the boot progress bar rides the top rig strip (David)
    const loadBar = el("i", "pf-load");
    loadBar.hidden = true;
    app.append(loadBar, body, status);
    view = {
      frame(f) {
        if (f.status != null) msg.textContent = f.status;
        if (f.live && info) info.live(f.live);
        if (f.shaker && shaker) shaker.update(f.shaker);
        if (v.frame) v.frame(f);
        if (panel && f.panel) panel.update(f.panel);
      },
      slots(s) { if (states) states.update(s); },
      shelf: states,
      run(r) { run.update(r); },
      clips(c) { if (clips) clips.update(c); },
      play(p) { if (play) play.update(p); },
    };
  }

  // ================================================== PLAY & FILM (PAD-1978)
  // Auto-play: the auto-player plays the game (the server runs it). Record
  // film: this window films its own playfield - film.paint() composites it on
  // a canvas, MediaRecorder records that, and each second of film goes to the
  // server, which saves it in the Videos folder under PAD films.
  function playPanel(P, film) {
    const sec = el("div", "kp-sec pf-play");
    const h = el("div", "kp-head");
    h.append(el("span", "kp-group", "PLAY & FILM"));
    sec.append(h);
    const bs = el("div", "kp-btns");
    const autoB = btn("Auto-play", () => { autoB.blur(); api("auto", !P.on); });
    autoB.title = P.starts
      ? "Plays a whole game by itself, starting one if none is on. It shoots the ball up the ramps and loops, "
        + "and now and then lets it drain, until the game is over."
      : "Plays the game by itself until it is over. Start a game first (coin and Start). It shoots the ball "
        + "up the ramps and loops, and now and then lets it drain.";
    const filmB = btn("Record film", () => { filmB.blur(); if (rec) stopRec(); else startRec(); });
    filmB.title = "Films the playfield with its lights and balls until you press it again. "
      + "The film is saved in your Videos folder, in PAD films.";
    const showB = btn("Show film", () => { showB.blur(); api("film", "show"); });
    showB.title = "Opens your films folder with the newest film picked.";
    bs.append(autoB, filmB, showB);
    sec.append(bs);
    const line = el("div", "kp-note pf-play-line");
    sec.append(line);
    let rec = null, said = "";

    function update(p) {
      if (p) P = p;
      autoB.hidden = !P.auto;
      autoB.textContent = P.on ? "Stop auto-play" : "Auto-play";
      autoB.classList.toggle("on", !!P.on);
      filmB.textContent = rec ? "Stop and save film" : "Record film";
      filmB.classList.toggle("on", !!rec);
      showB.hidden = !!rec || !P.film;
      let t = P.text || "";
      if (rec) t = "Recording film " + clock((Date.now() - rec.t0) / 1000) + (P.on && P.text ? " \u00b7 " + P.text : "");
      else if (said) t = said + (P.on && P.text ? " \u00b7 " + P.text : "");
      line.textContent = t;
    }
    function clock(s) { s = Math.floor(s); return Math.floor(s / 60) + ":" + String(s % 60).padStart(2, "0"); }
    function say(t) { said = t; update(); }

    const TYPES = ["video/mp4;codecs=avc1.640028", "video/mp4;codecs=avc1", "video/mp4",
      "video/webm;codecs=vp9", "video/webm;codecs=vp8", "video/webm"];
    function b64(blob) {
      return new Promise((ok, no) => {
        const fr = new FileReader();
        fr.onload = () => ok(String(fr.result).split(",", 2)[1] || "");
        fr.onerror = () => no(fr.error);
        fr.readAsDataURL(blob);
      });
    }
    async function startRec() {
      const mime = window.MediaRecorder ? TYPES.find((t) => MediaRecorder.isTypeSupported(t)) : null;
      if (!mime) { say("This window cannot record video"); return; }
      // the film at the window's own sharpness, at most 1600 pixels tall, even sizes for the encoder
      const [w, h] = film.size();
      const k = Math.min(window.devicePixelRatio || 1, 1600 / Math.max(1, h));
      const cvs = el("canvas");
      cvs.width = Math.max(2, Math.round(w * k / 2) * 2);
      cvs.height = Math.max(2, Math.round(h * k / 2) * 2);
      const g = cvs.getContext("2d");
      film.paint(g, cvs.width, cvs.height);
      const name = await api("film", "begin", mime);
      if (!name) { say("The film could not be started"); return; }
      const mr = new MediaRecorder(cvs.captureStream(30), { mimeType: mime, videoBitsPerSecond: 8000000 });
      const r = { mr, t0: Date.now(), seq: 0, chain: Promise.resolve(true), bad: false };
      r.paint = setInterval(() => film.paint(g, cvs.width, cvs.height), 1000 / 30);
      r.tick = setInterval(update, 500);
      mr.ondataavailable = (e) => {
        if (!e.data || !e.data.size) return;
        const n = r.seq++;
        r.chain = r.chain.then(() => b64(e.data)).then((d) => api("film", "chunk", n, d))
          .then((ok) => { if (!ok) r.bad = true; });
      };
      mr.onstop = () => {
        r.chain.then(() => api("film", "end")).then((path) => {
          said = path ? "Film saved: " + path.split(/[\\/]/).pop()
            : "The film was not saved" + (r.bad ? " (a part of it was lost)" : "");
          update();
        });
      };
      rec = r;
      said = "";
      mr.start(1000);
      update();
    }
    function stopRec() {
      const r = rec;
      if (!r) return;
      rec = null;
      clearInterval(r.paint); clearInterval(r.tick);
      say("Saving the film...");
      r.mr.stop();
    }
    update();
    return { el: sec, update };
  }

  // ================================================== the clips (PAD-827)
  // Each clip the game plays, newest first: its name (the Video tab row's),
  // the switch made just before it started, and whether the game loops it.
  // Rows are {name, sw, loop, n, now}. Open unless it was folded.
  function clipsPanel(rows) {
    const acc = el("details", "kp-acc pf-clips");
    let open = true;
    try { open = localStorage.getItem("pf-acc-clips") !== "0"; } catch (e) { /* no storage */ }
    acc.open = open;
    const sum = el("summary", null, "CLIPS");
    // never keep the keyboard: a focused summary would eat the space bar
    sum.tabIndex = -1;
    sum.addEventListener("mousedown", (ev) => ev.preventDefault());
    const list = el("div", "cl-list");
    const foot = el("div", "cl-foot", "Newest first, with the switch made just before each. The Video tab shows them too.");
    acc.append(sum, list, foot);
    acc.title = "The clips the game plays, as it plays them. \"after\" is the switch made just before the clip "
      + "started; \"loops\" means the game starts it again each time it ends. The words the game draws over a clip "
      + "are on the game's screen while it plays.";
    acc.addEventListener("toggle", () => {
      try { localStorage.setItem("pf-acc-clips", acc.open ? "1" : "0"); } catch (e) { /* no storage */ }
    });
    function update(data) {
      list.textContent = "";
      if (!data.length) { list.append(el("div", "cl-none", "No clip yet")); return; }
      for (const r of data) {
        const row = el("div", "cl-row" + (r.now ? " now" : ""));
        const head = el("div", "cl-name", r.name);
        if (r.n > 1) head.append(el("span", "cl-n", " ×" + r.n));
        row.append(head);
        const bits = [];
        if (r.sw) bits.push("after " + r.sw);
        if (r.loop) bits.push("loops");
        if (bits.length) row.append(el("div", "cl-why", bits.join(" · ")));
        list.append(row);
      }
    }
    update(rows);
    return { el: acc, update };
  }

  // ---- the run's own controls (PAD-204): Pause, and the PC-side volume -------
  // Pause freezes the whole game exactly as Pause / F9 does. The volume and
  // Mute are the Emulate tab's own (one control file, polled by the audio
  // player), shown only when the run was handed that file. Every control here
  // lets go of the keyboard the moment it is used: a focused slider would eat
  // the arrow keys and a focused box the space bar, which are the flippers
  // and the Action button.
  function runCluster(R) {
    const box = el("div", "pf-run");
    const pause = btn("Pause", () => { pause.blur(); api("pause"); }, "sm");
    pause.title = "Freeze the game where it is, and carry on from there (Pause or F9)";
    box.append(pause);
    // PAD-2547: Rewind, only on a run that keeps its last minute (padrewind.c)
    const rewind = btn("Rewind", () => { rewind.blur(); api("rewind"); }, "sm");
    rewind.title = "Take the game back about 10 seconds and play on from there (F8). Press it again to go back further.";
    rewind.hidden = true;
    box.append(rewind);
    // PAD-1198: Stop emulator - asked of the app that launched the run (its
    // Stop, Spike 2 or Spike 3), so only a run with an app. The window closes
    // itself when the run has gone; closing it (X) asks the same. Red-outlined
    // like the app's own Stop emulator (danger), and handed back on its own:
    // the status bar puts it at the far left, apart from Pause and the rest.
    // Greyed as "Stopping…" once asked.
    let stop = null;
    const showStopping = (on) => {
      stop.textContent = on ? "Stopping…" : "Stop emulator";
      stop.disabled = !!on;
    };
    if (R && R.stop) {
      stop = btn("Stop emulator", () => {
        stop.blur();
        api("stop").then((ok) => { if (ok) showStopping(true); });
      }, "sm danger");
      stop.title = "End the emulator run, as Stop emulator in the app does (closing this window does too)";
    }
    // PAD-735: the app that launched the run has the game boot again; only a
    // run with an app. This window stays open (PAD-738), so the button follows
    // the run's `restarting` (PAD-744): back the moment the request is taken.
    // PAD-744: how far the game has booted (bootprog.py), while it boots
    // the bar itself is the top rig strip (.pf-load, set in update); the
    // bottom cluster keeps only the % and the step words (PAD-1090)
    const boot = el("span", "boot");
    const bootN = el("span", "n mono"), bootW = el("span", "w");
    boot.append(bootN, bootW);
    boot.hidden = true;
    tipWhenCut(boot, bootW);
    box.append(boot);
    let restart = null;
    const showRestarting = (on) => {
      restart.textContent = on ? "Restarting…" : "Restart game";
      restart.disabled = !!on;
    };
    if (R && R.restart) {
      restart = btn("Restart game", () => {
        restart.blur();
        api("restart").then((ok) => showRestarting(ok));
      }, "sm");
      restart.title = "Stop the game and start it again, as switching the machine off and on does";
      box.append(restart);
    }
    let vol = null, pct = null, mute = null, sliding = false, sent = 0, timer = null;
    if (R && R.audio) {
      const lab = el("span", "lab", "VOL");
      vol = el("input", "vol");
      vol.type = "range"; vol.min = "0"; vol.max = "100"; vol.step = "1";
      pct = el("span", "pct mono", "");
      const send = () => { timer = null; sent = Date.now(); api("volume", Number(vol.value)); };
      vol.addEventListener("pointerdown", () => { sliding = true; });
      vol.addEventListener("input", () => {
        pct.textContent = vol.value + "%";
        if (!timer) timer = setTimeout(send, Math.max(0, 80 - (Date.now() - sent)));
      });
      vol.addEventListener("change", () => { sliding = false; vol.blur(); });
      const mbox = el("label", "mute");
      mute = el("input");
      mute.type = "checkbox";
      mute.addEventListener("change", () => { api("mute", mute.checked); mute.blur(); });
      mbox.append(mute, el("span", null, "Mute"));
      // one unit, so a wrapping bar (PAD-1237) never parts Mute from its slider
      const grp = el("span", "volgrp");
      grp.append(lab, vol, pct, mbox);
      box.append(grp);
    }
    const update = (r) => {
      if (!r) return;
      pause.textContent = r.paused ? "Resume" : "Pause";
      pause.classList.toggle("primary", !!r.paused);
      box.classList.toggle("paused", !!r.paused);
      rewind.hidden = !r.rewind;
      const f8 = document.getElementById("kp-f8");
      if (f8) f8.hidden = !r.rewind;
      rewind.disabled = !(r.rewind && r.rewind.ready);
      if (restart) showRestarting(r.restarting);
      if (stop) showStopping(r.stopping);
      // the top rig strip is the progress bar (PAD-1090)
      const loadBar = app.querySelector(".pf-load");
      app.classList.toggle("booting", !!r.boot);
      if (loadBar) {
        loadBar.hidden = !r.boot;
        if (r.boot) loadBar.style.width = r.boot.pct + "%";
      }
      boot.hidden = !r.boot;
      if (r.boot) {
        bootN.textContent = r.boot.pct + "%";
        bootW.textContent = r.boot.words;
      }
      if (vol && r.audio) {
        if (!sliding) {
          vol.value = String(Math.round(r.audio.gain * 100));
          pct.textContent = vol.value + "%";
        }
        mute.checked = !!r.audio.muted;
      }
    };
    update(R || {});
    return { el: box, stop, update };
  }

  // ---- the save states (item 13): a side-panel section since PAD-1237 -------
  // The slot list, Save state and Load state, and their own line: "saving
  // state...", the helper's answer, an empty slot. Folded until opened.
  function statesPanel() {
    const acc = el("details", "kp-acc pf-sts");
    // folded until opened (David), then as it was left
    let open = false;
    try { open = localStorage.getItem("pf-acc-states") === "1"; } catch (e) { /* no storage */ }
    acc.open = open;
    const sum = el("summary", null, "SAVE STATES");
    // never keep the keyboard: a focused summary would eat the space bar
    sum.tabIndex = -1;
    sum.addEventListener("mousedown", (ev) => ev.preventDefault());
    acc.addEventListener("toggle", () => {
      try { localStorage.setItem("pf-acc-states", acc.open ? "1" : "0"); } catch (e) { /* no storage */ }
    });
    acc.title = "Snapshot the running game, mid-ball, into a slot and come back to it later";
    const body = el("div", "body");
    // PAD-2723: ten places on a shelf, each with the game's screen as it was
    let pick = 0;
    const grid = el("div", "pf-shelf");
    const tiles = [];
    for (let i = 0; i < (S.slots || []).length; i++) {
      const t = el("button", "pf-slot"), scr = el("span", "scr"), cap = el("span", "cap");
      t.type = "button";
      t.append(scr, cap);
      // never keep the keyboard: the arrow keys are the flippers
      t.addEventListener("mousedown", (ev) => ev.preventDefault());
      t.addEventListener("click", () => { t.blur(); pick = i; paint(); });
      tipWhenCut(t, cap);
      grid.append(t);
      tiles.push({ t, scr, cap, key: null, img: null });
    }
    const paint = () => {
      tiles.forEach((o, i) => {
        const slot = "slot" + (i + 1), words = (S.slots[i] || "").replace(/^\d+ · /, "");
        const key = shelf.pic(slot) || null, empty = words === "(empty)" && !key;
        if (key !== o.key) {
          o.key = key;
          if (o.img) o.img.remove();
          o.img = key ? el("img") : null;
          if (key) { o.img.alt = ""; o.img.draggable = false; o.img.src = picUrl(key); o.scr.append(o.img); }
        }
        o.scr.dataset.n = String(i + 1);
        o.cap.textContent = (i + 1) + " · " + (words === "(empty)" ? "empty" : words);
        o.t.classList.toggle("on", i === pick);
        o.t.classList.toggle("empty", empty);
        o.t.classList.toggle("saving", shelf.saving() === slot);
        o.t.classList.toggle("lifted", shelf.lifted() === slot);
        o.t.setAttribute("aria-pressed", String(i === pick));
      });
    };
    // where a slot's picture is on the page: its place, or the section's header while that is folded
    const spot = (slot) => {
      const o = tiles[Number(slot.slice(4)) - 1];
      const r = (acc.open && o ? o.scr : sum).getBoundingClientRect();
      const h = Math.min(r.height, 60), w = Math.min(r.width, h * 16 / 9);
      return r.width ? { left: r.left + (r.width - w) / 2, top: r.top + (r.height - h) / 2, width: w, height: h } : null;
    };
    const save = btn("Save state", () => { save.blur(); saveDialog(pick); }, "sm");
    const loadB = btn("Load state", () => { loadB.blur(); api("load", pick); }, "sm");
    const bs = el("div", "kp-btns");
    bs.append(save, loadB);
    const line = el("div", "pf-msg");
    let timer = null;
    const say = (m) => {
      if (!m) return;
      clearTimeout(timer);
      line.textContent = m[0] || "";
      if (m[0] && m[1] != null) timer = setTimeout(() => { line.textContent = ""; }, m[1] * 1000);
    };
    const setBusy = (b) => { save.disabled = loadB.disabled = !!b; };
    setBusy(S.state_busy);
    say(S.slot_msg);
    paint();
    grid.append(bs);           // beside the tenth
    body.append(grid, line);
    acc.append(sum, body);
    return { el: acc, paint, spot, update(s) { paint(); setBusy(s.busy); say(s.msg); } };
  }
  function saveDialog(idx) {
    const scrim = el("div", "pf-scrim");
    const m = el("div", "pf-modal");
    m.append(el("h2", null, "Save state"));
    m.append(el("div", null, "Save to slot " + (idx + 1) + " - name (optional):"));
    const inp = el("input");
    const cur = (S.slots[idx] || "").replace(/^\d+ · /, "");
    inp.value = cur === "(empty)" || cur === "unnamed" ? "" : cur;
    inp.maxLength = 40;
    m.append(inp);
    const ft = el("div", "ft");
    // it leaves with a fade (PAD-2294): what fades is only a picture of it, nothing in it can be pressed
    const close = () => {
      if (scrim.classList.contains("leaving")) return;
      scrim.classList.add("leaving");
      scrim.inert = true;
      setTimeout(() => scrim.remove(), matchMedia("(prefers-reduced-motion: reduce)").matches ? 0 : 120);
    };
    const go = () => { const label = inp.value; close(); api("save", idx, label); };
    ft.append(btn("Cancel", close), btn("Save", go, "primary"));
    m.append(ft);
    inp.addEventListener("keydown", (e) => {
      if (e.key === "Enter") { e.preventDefault(); go(); }
      if (e.key === "Escape") { e.preventDefault(); close(); }
    });
    scrim.addEventListener("pointerdown", (e) => { if (e.target === scrim) close(); });
    scrim.append(m);
    document.body.append(scrim);
    inp.focus();
    inp.select();
  }

  // ---- the action row (only without a key panel: PAD-134) ---------------------
  // ---- the ball controls before the key panel comes (PAD-668) ---------------
  // Until the game's key bindings arrive (the first seconds of a run, or never
  // on a replay) the window still offers the trough and the actions - in the
  // side panel, where the key panel's BALLS section puts them once it comes,
  // never over the playfield picture. null when there is nothing to offer.
  function ballsBox(V, D) {
    const acts = S.acts && S.acts.length ? S.acts : [];
    if (!V.trough && !acts.length) return null;
    const sec = el("div", "kp-sec pf-balls");
    const h = el("div", "kp-head");
    h.append(el("span", "kp-group", "BALLS"));
    sec.append(h);
    let trough = null;
    if (V.trough) { trough = troughStrip(V.trough, D.trough); sec.append(trough.el); }
    if (acts.length) {
      const bs = el("div", "kp-btns");
      for (const [i, label] of acts) bs.append(btn(label, () => api("action", i)));
      sec.append(bs);
    }
    return { el: sec, trough };
  }

  // ---- a trough strip that IS the control (the fallback) ----------------------
  function troughStrip(spec, dyn) {
    const box = el("div", "pf-trough" + (spec.clickable ? " click" : ""));
    const balls = el("div", "balls");
    const cells = spec.pos.map((p, i) => {
      const c = el("div", "cell");
      const b = el("div", "ball");
      c.append(b, el("div", "n", String(p)));
      if (spec.clickable) c.addEventListener("click", () => api("trough", i));
      balls.append(c);
      return b;
    });
    const cap = el("div", "cap");
    box.append(balls, cap);
    const update = (d) => {
      if (!d) return;
      (d.flags || []).forEach((on, i) => { if (cells[i]) cells[i].classList.toggle("on", !!on); });
      cap.textContent = d.text || "";
    };
    update(dyn);
    return { el: box, update };
  }

  // ================================================== the artwork view
  function fieldView(main) {
    const V = S.view, D = S.dyn || {};
    const wrap = el("div", "pf-stagewrap");
    const stage = el("div", "pf-stage" + (V.art ? "" : " noart"));
    // PAD-628: the picture X-ray (the Modes tab's look) or as the drawing ships
    // PAD-1956: a photograph (the JJP rig's) is shown as it is: inverting a
    // photo is no X-ray, so it gets neither look picker
    let look = V.look === "drawing" || V.photo ? "drawing" : "xray";
    let lookBox = null;
    if (V.art) {
      const img = el("img", "art");
      img.src = "/file/art?t=" + encodeURIComponent(TOKEN);
      img.draggable = false;
      stage.append(img);
      lookBox = el("div", "pf-look");
      const pick = {};
      for (const [k, label, words] of [
        ["xray", "X-ray", "The playfield picture as light lines on dark, the lights glowing on it"],
        ["drawing", "Drawing", "The playfield picture as the game ships it: its test menu's black-on-white drawing"],
      ]) {
        pick[k] = btn(label, () => {
          pick[k].blur();               // never keep the keyboard: the space bar is the Action Button
          if (look === k) return;
          look = k;
          shown();
          dirty = true;
          api("art_look", k);
        });
        pick[k].title = words;
        lookBox.append(pick[k]);
      }
      const shown = () => {
        stage.classList.toggle("xray", look === "xray");
        for (const k in pick) pick[k].classList.toggle("on", k === look);
      };
      shown();
    }
    // PAD-668: how inserts take a mode's colours - as the machine has its LEDs,
    // or as if every insert were RGB (what the Modes tab's preview shows)
    let insLook = V.insert_look === "rgb" ? "rgb" : "real";
    const insBox = el("div", "pf-look pf-inslook");
    const insPick = {};
    for (const [k, label, words] of [
      ["real", "Real LEDs", "As the machine: an RGB insert in the colour the game gives it; a single-colour "
        + "insert only gets brighter or dimmer and glows in its own colour (INSERT COLOURS in the side panel; "
        + "white = not set)"],
      ["rgb", "All RGB", "As if every insert were RGB: a single-colour insert is drawn in the colour it was "
        + "asked for, where the view knows it - the machine cannot show that"],
    ]) {
      insPick[k] = btn(label, () => {
        insPick[k].blur();              // never keep the keyboard: the space bar is the Action Button
        if (insLook === k) return;
        insLook = k;
        for (const q in insPick) insPick[q].classList.toggle("on", q === insLook);
        api("insert_look", k);
      });
      insPick[k].title = words;
      insPick[k].classList.toggle("on", k === insLook);
      insBox.append(insPick[k]);
    }
    // PAD-1468: a picture under the manual's numbered spots - the user's own,
    // else the game's own drawing - and its tools (Picture..., Line up, Reset,
    // Remove). Lining up: drag moves it, the wheel sizes it (Shift: height
    // only, Alt: width only); the spots stay where they are, as the guide.
    const picOn = "picture" in V;
    let hoverSw = null;
    let pic = V.picture || null, picSrc = "", picNat = null, lining = false;
    const picImg = picOn ? el("img", "pf-pic") : null;
    let picTools = null, picHint = null;
    if (picOn) {
      picImg.draggable = false;
      picImg.style.display = "none";
      stage.classList.add("haspic");
      stage.append(picImg);
      picImg.addEventListener("load", () => {
        picNat = [picImg.naturalWidth, picImg.naturalHeight];
        if (pic && !pic.rect) {
          pic.rect = fitRect();
          if (pic.own) api("pic_rect", pic.rect);
        }
        placePic();
      });
      picTools = el("div", "pf-look pf-pictools");
      const file = el("input");
      file.type = "file";
      file.accept = "image/png,image/jpeg,image/webp,image/gif,image/bmp";
      file.style.display = "none";
      const say = (t) => { picHint.textContent = t; picHint.style.display = t ? "" : "none"; };
      const b = {};
      const tool = (k, label, words, fn) => {
        b[k] = btn(label, () => { b[k].blur(); fn(); });   // never keep the keyboard
        b[k].title = words;
        picTools.append(b[k]);
      };
      tool("pick", "Picture\u2026", "Put a picture of the playfield under the switches - "
        + "the manual's switch photo or one of your own machine. Kept for this game.", () => file.click());
      tool("line", "Line up", "Move and size your picture under the numbered spots: "
        + "drag to move, the mouse wheel to size (Shift: height only, Alt: width only)", () => {
        lining = !lining;
        shownTools();
      });
      tool("reset", "Reset", "Fit your picture to the playfield again", () => {
        if (!pic || !pic.own || !picNat) return;
        pic.rect = fitRect();
        placePic();
        api("pic_rect", pic.rect);
      });
      tool("hide", "Hide spots", "Hide the numbered spots so the picture's own buttons show: "
        + "the switches still work there (hover for a ring and the name, click to make one; "
        + "a made switch shows as a green ring). Kept for this game.", () => {
        if (!pic) return;
        pic.hide = !pic.hide;
        dirty = true;
        shownTools();
        api("pic_spots", pic.hide);
      });
      tool("drop", "Remove", "Take your picture away (the game's own drawing comes back, where it has one)", () => {
        api("pic_clear").then((r) => { pic = r; lining = false; showPic(); });
      });
      picTools.append(file);
      picHint = el("div", "pf-pichint");
      picHint.style.display = "none";
      file.addEventListener("change", () => {
        const f = file.files && file.files[0];
        file.value = "";
        if (!f) return;
        say("loading " + f.name + "\u2026");
        const rd = new FileReader();
        rd.onload = () => {
          fetch("/api?t=" + encodeURIComponent(TOKEN), {
            method: "POST", headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ m: "pic_set", a: [rd.result] }),
          }).then((r) => r.json()).then((j) => {
            if (!j.ok) { say(j.error || "that picture could not be used"); return; }
            pic = j.r; lining = true; say(""); showPic();
          }).catch(() => say("that picture could not be used"));
        };
        rd.onerror = () => say("that picture could not be read");
        rd.readAsDataURL(f);
      });
      var shownTools = () => {
        const own = !!(pic && pic.own);
        if (!own) lining = false;
        b.line.style.display = b.reset.style.display = b.drop.style.display = own ? "" : "none";
        b.hide.style.display = pic ? "" : "none";
        b.hide.textContent = spotsHidden() ? "Show spots" : "Hide spots";
        b.hide.classList.toggle("on", spotsHidden());
        dirty = true;
        b.pick.textContent = own ? "Picture\u2026" : "Add picture\u2026";
        b.line.classList.toggle("on", lining);
        stage.classList.toggle("lining", lining);
        if (lining) say("Drag to move your picture, the wheel to size it (Shift: height, Alt: width). "
          + "Line it up with the numbered spots, then press Line up again.");
        else if (picHint.textContent.startsWith("Drag")) say("");
      };
    }
    // the spots hidden under a picture (PAD-1468): its own buttons show
    function spotsHidden() { return !!(pic && pic.hide); }
    function fitRect() {
      const [nw, nh] = picNat || [BW, BH];
      const k = Math.min(BW / nw, BH / nh);
      return [(BW - nw * k) / 2, (BH - nh * k) / 2, nw * k, nh * k];
    }
    function placePic() {
      if (!picImg) return;
      if (!pic || !picNat) { picImg.style.display = "none"; return; }
      const r = pic.rect || fitRect();
      Object.assign(picImg.style, { display: "", left: r[0] * scale + "px", top: r[1] * scale + "px",
        width: r[2] * scale + "px", height: r[3] * scale + "px" });
    }
    function showPic() {
      if (!picImg) return;
      const src = pic ? "/file/picture?t=" + encodeURIComponent(TOKEN) + "&v=" + pic.v : "";
      if (src !== picSrc) {
        picSrc = src; picNat = null;
        if (src) picImg.src = src; else picImg.removeAttribute("src");
      }
      placePic();
      shownTools();
    }
    const cv = el("canvas");
    stage.append(cv);
    if (lookBox && !V.photo) stage.append(lookBox);
    const hasIns = !V.photo && (V.art || V.fixtures.length);
    if (hasIns) stage.append(insBox);
    if (V.fixtures.length || V.cab) {
      const box = lampPicker();
      if (hasIns) box.classList.add("low");      // under the inserts' own switch
      stage.append(box);
    }
    if (picTools) { stage.append(picTools); stage.append(picHint); }
    // the ball controls before the key panel comes: in the side panel, never
    // over the picture (PAD-668)
    const balls = ballsBox(V, D);
    const trough = balls ? balls.trough : null;
    // the cabinet column (PAD-500), left of the artwork at its scale
    const made = Object.assign({}, D.sw || {});
    const cab = V.cab ? cabColumn(V.cab, D.cab, made) : null;
    if (cab) wrap.append(cab.el);
    // PAD-1468: switches placed by a manual's photo, no picture: the LED grid
    // the schematic view has stays, left of the playfield
    const leds = V.grid ? ledGrid(V.grid.blocks, D.grid) : null;
    if (leds) { leds.el.classList.add("pf-grid-side"); wrap.append(leds.el); }
    wrap.append(stage);
    main.append(wrap);

    const [BW, BH] = V.base;
    const CW = cab ? V.cab.w : 0, GAP = cab ? 10 : 0;
    const fx = {}; for (const k in (D.fx || {})) fx[k] = D.fx[k];
    const coilHot = Object.assign({}, D.coil || {});
    let held = null;      // ["switch"|"coil", k]
    let ripping = null;
    let shakeLvl = D.shaker ? D.shaker[0] : 0, jiggled = false;
    let scale = 1, dirty = true;
    // PAD-2474: what is still on its way. fx, coilHot, made and steel.f stay what the game says - the hit test and the
    // tips read those - and these are only how it is drawn.
    const warm = bulbSet(), fired = {}, coilLit = {}, swLit = {}, bats = {};
    let moving = false, clock = performance.now();
    for (const k in coilHot) coilLit[k] = coilHot[k] ? 1 : 0;
    for (const k in made) swLit[k] = made[k] ? 1 : 0;
    onLamps.push(() => { warm.clear(); dirty = true; });
    // one frame's worth of motion; true while there is more to come
    function move(now) {
      const dt = still() ? Infinity : now - clock;
      clock = now;
      if (!dirty && !moving) return;
      moving = warm.step(fx, dt);
      const walk = (all, on, up, down) => {
        for (const k in on) {
          const p = all[k] || 0, q = ramp(p, on[k], dt, up, down);
          all[k] = q;
          if (q !== (on[k] ? 1 : 0)) moving = true;
        }
      };
      walk(coilLit, coilHot, 0, 140);
      walk(swLit, made, 60, 140);
      for (const [name] of steel.spec ? steel.spec.flippers || [] : []) {
        const up = steel.f.includes(name);
        bats[name] = name in bats ? ramp(bats[name], up, dt, PF_BAT_UP, PF_BAT_DOWN) : up ? 1 : 0;
        if (bats[name] !== (up ? 1 : 0)) moving = true;
      }
      for (const k in fired) {
        if (dt >= PF_LONG || now - fired[k] >= PF_COIL_RING) delete fired[k];
        else moving = true;
      }
      dirty = true;                    // the last frame is the settled one
    }
    // PAD-1975: the balls on the playfield and the flippers that shoot them
    const steel = { spec: V.balls || null, b: [], f: [], trail: {} };
    function steelFrame(d) {
      if (!d) return;
      if (d.spec !== undefined) steel.spec = d.spec;
      steel.b = d.b || []; steel.f = d.f || [];
      const seen = {};
      for (const [id, x, y] of steel.b) {
        const t = steel.trail[id] || (steel.trail[id] = []);
        t.push([x, y]); if (t.length > 9) t.shift();
        seen[id] = 1;
      }
      for (const id in steel.trail) if (!seen[id]) delete steel.trail[id];
      dirty = true;
    }
    steelFrame(D.balls);
    // PAD-668: the inserts the INSERT COLOURS row under the mouse names
    let marked = null;
    markInserts = (fids) => { marked = fids && fids.length ? fids : null; dirty = true; };

    function fit() {
      const r = wrap.getBoundingClientRect();
      const LW = leds ? leds.el.getBoundingClientRect().width + 10 : 0;
      const s = Math.max(0.2, Math.min((r.width - 16 - GAP - LW) / (BW + CW), (r.height - 16) / BH));
      scale = s;
      stage.style.width = Math.round(BW * s) + "px";
      stage.style.height = Math.round(BH * s) + "px";
      const dpr = window.devicePixelRatio || 1;
      cv.width = Math.round(BW * s * dpr);
      cv.height = Math.round(BH * s * dpr);
      if (cab) cab.fit(Math.round(CW * s), Math.round(BH * s));
      placePic();
      dirty = true;
    }
    new ResizeObserver(fit).observe(wrap);

    const LED_R = PF_LED_R, GLOW_R = 11;
    function draw(now) {
      move(now);
      if (!dirty) return;
      dirty = false;
      const dpr = window.devicePixelRatio || 1;
      const g = cv.getContext("2d");
      g.setTransform(dpr, 0, 0, dpr, 0, 0);
      g.clearRect(0, 0, cv.width, cv.height);
      // every glow before any core marker: fixtures overlap on this picture.
      // PAD-658: THE MODES TAB'S LOOK - a lit insert glows in its own colour, as
      // the light-show preview draws it (modes.css .ls-ins.lit: drop-shadow 5px
      // and 10px of the colour itself), so a mode's show reads on this picture
      // as it does in the editor. The glow was half the colour at half opacity,
      // which left a show's dim steps as dark smudges on the X-ray.
      for (const [fid, x, y] of V.fixtures) {
        const [v] = warm.look(fid, fx[fid]);
        if (!v) continue;
        const [r, gg, b, a, rad] = v;
        const cx = x * scale, cy = y * scale, gr = GLOW_R * (rad / LED_R);
        const grad = g.createRadialGradient(cx, cy, 0, cx, cy, gr * 1.4);
        grad.addColorStop(0, `rgba(${r},${gg},${b},${a * 0.9})`);
        grad.addColorStop(0.45, `rgba(${r},${gg},${b},${a * 0.45})`);
        grad.addColorStop(1, `rgba(${r},${gg},${b},0)`);
        g.fillStyle = grad;
        g.beginPath(); g.arc(cx, cy, gr * 1.4, 0, Math.PI * 2); g.fill();
      }
      for (const [fid, x, y] of V.fixtures) {
        const [v, unlit] = warm.look(fid, fx[fid]);
        const cx = x * scale, cy = y * scale;
        if (unlit > 0) {
          // a dark insert: the drawing's own dark grey, ringed light on the X-ray's dark ground
          g.beginPath();
          g.globalAlpha = unlit;
          g.arc(cx, cy, LED_R, 0, Math.PI * 2);
          g.fillStyle = "#1a1a1a"; g.fill();
          g.lineWidth = 1; g.strokeStyle = look === "xray" ? "#6d7680" : "#3a3a3a"; g.stroke();
          g.globalAlpha = 1;
        }
        if (v) {
          const [r, gg, b, a, rad] = v;
          g.beginPath();
          g.arc(cx, cy, rad, 0, Math.PI * 2);
          g.save();                     // the preview's drop-shadows, 5 px and 10 px of the colour
          g.fillStyle = `rgba(${r},${gg},${b},${a})`;
          g.shadowColor = `rgba(${r},${gg},${b},${a})`;
          g.shadowBlur = 10 * dpr; g.fill();
          g.shadowBlur = 5 * dpr; g.fill();
          g.restore();
          g.lineWidth = 1; g.strokeStyle = `rgba(0,0,0,${0.4 * (1 - unlit)})`; g.stroke();
        }
      }
      if (marked) {
        g.save();
        g.lineWidth = 2; g.strokeStyle = "#ffd400"; g.setLineDash([3, 2]);
        for (const [fid, x, y] of V.fixtures) {
          if (!marked.includes(fid)) continue;
          g.beginPath(); g.arc(x * scale, y * scale, LED_R + 6, 0, Math.PI * 2); g.stroke();
        }
        g.restore();
      }
      for (const [k, x, y, key] of V.coils) {
        const cx = x * scale, cy = y * scale, h = 7;
        const hot = !!coilHot[key];
        const isHeld = held && held[0] === "coil" && held[1] === k;
        const lit = coilLit[key] || 0;
        if (lit) { g.globalAlpha = lit; g.fillStyle = "#ff00c0"; g.fillRect(cx - h, cy - h, 2 * h, 2 * h); g.globalAlpha = 1; }
        const ring = key in fired ? coilPulse(now - fired[key]) : null;
        if (ring) {
          const o = h + 13 * ring.out;
          g.lineWidth = 2.5; g.strokeStyle = `rgba(255,128,255,${ring.a})`;
          g.strokeRect(cx - o, cy - o, 2 * o, 2 * o);
        }
        g.lineWidth = isHeld || hot ? 3 : 2;
        g.strokeStyle = isHeld ? "#ffd400" : hot ? "#ff80ff" : "#ff4040";
        g.strokeRect(cx - h, cy - h, 2 * h, 2 * h);
      }
      // the flipper sketch stands in for a picture: not over one
      for (const [x0, y0, x1, y1, w] of (pic ? [] : V.sketch || [])) {
        g.beginPath(); g.moveTo(x0 * scale, y0 * scale); g.lineTo(x1 * scale, y1 * scale);
        g.lineWidth = w * scale; g.lineCap = "round"; g.strokeStyle = "#3a3f47"; g.stroke();
      }
      const spotR = pfSpotR(scale);
      for (const [k, x, y, id, spot] of V.switches) {
        const cx = x * scale, cy = y * scale;
        const isHeld = held && held[0] === "switch" && held[1] === k;
        const isRip = ripping === k;
        if (spot != null && spotsHidden()) {
          // hidden: nothing over the picture's own button, unless it is made
          // (a green ring), held, or under the mouse (a faint ring)
          const on = !!made[String(id)], p = swLit[String(id)] || 0;
          if (!(on || p || isHeld || isRip || hoverSw === k)) continue;
          g.beginPath(); g.arc(cx, cy, spotR, 0, Math.PI * 2);
          if (p) { g.fillStyle = `rgba(0,200,83,${0.28 * p})`; g.fill(); }
          if (!(on || isHeld || isRip || hoverSw === k)) continue;
          g.lineWidth = on || isHeld || isRip ? 3 : 1.5;
          g.strokeStyle = isHeld ? "#ffd400" : isRip ? "#ff9500" : on ? "#00e676" : "rgba(255,255,255,.85)";
          g.stroke();
          continue;
        }
        if (spot != null) {
          // the manual's numbered spot: orange as on its photo, green when made
          const on = !!made[String(id)], p = swLit[String(id)] || 0;
          g.beginPath(); g.arc(cx, cy, spotR, 0, Math.PI * 2);
          if (p < 1) { g.fillStyle = "#e8761c"; g.fill(); }
          if (p) { g.globalAlpha = p; g.fillStyle = "#00c853"; g.fill(); g.globalAlpha = 1; }
          g.lineWidth = isHeld || isRip ? 3 : 1.5;
          g.strokeStyle = isHeld ? "#ffd400" : isRip ? "#ff9500" : on ? "#b9f6ca" : "#fff3e0";
          g.stroke();
          const fs = Math.round(spotR * (spot.length > 2 ? 0.8 : 1.05));
          g.font = `bold ${fs}px system-ui, sans-serif`;
          g.textAlign = "center"; g.textBaseline = "middle";
          g.fillStyle = on ? "#002b12" : "#ffffff";
          g.fillText(spot, cx, cy + 0.5);
          continue;
        }
        g.beginPath(); g.arc(cx, cy, 6, 0, Math.PI * 2);
        g.lineWidth = isHeld || isRip ? 3 : 2;
        g.strokeStyle = isHeld ? "#ffd400" : isRip ? "#ff9500" : "#2a8cff";
        g.stroke();
        const p = swLit[String(id)] || 0;
        if (p) {
          g.beginPath(); g.arc(cx, cy, 3 * p, 0, Math.PI * 2);
          g.fillStyle = "#00c853"; g.fill();
        }
      }
      drawSteel(g);
    }
    // PAD-1975: flipper bats (raised while flipped), then each ball with a short fading trail
    function drawSteel(g) {
      const sp = steel.spec;
      if (!sp) return;
      g.save();
      g.lineCap = "round";
      // PAD-1983: a bat's shape, wide and round at the pivot, narrowing to a round tip, in a
      // rubber ring (a film recorded before then has only the width: radii from that)
      for (const [name, pv, tip, up, w, rb0, rt0] of sp.flippers || []) {
        const lit = steel.f.includes(name), end = batTip(pv, tip, up, bats[name] || 0);
        const px = pv[0] * scale, py = pv[1] * scale, tx = end[0] * scale, ty = end[1] * scale;
        const rb = Math.max(3, (rb0 || w * 1.2) * scale), rt = Math.max(2, (rt0 || w * 0.7) * scale);
        const d = Math.hypot(tx - px, ty - py) || 1, a = Math.atan2(ty - py, tx - px);
        const f = Math.acos(Math.max(-1, Math.min(1, (rb - rt) / d)));
        const bat = () => {
          g.beginPath();
          g.arc(px, py, rb, a + f, a - f + Math.PI * 2);
          g.arc(tx, ty, rt, a - f, a + f);
          g.closePath();
        };
        g.save(); g.translate(rb * 0.18, rb * 0.25); bat(); g.fillStyle = "rgba(0,0,0,.45)"; g.fill(); g.restore();
        bat();
        const body = g.createLinearGradient(px - Math.sin(a) * rb, py + Math.cos(a) * rb, px + Math.sin(a) * rb, py - Math.cos(a) * rb);
        body.addColorStop(0, lit ? "#e8e2c4" : "#cfd2d6"); body.addColorStop(0.55, lit ? "#fffbe6" : "#f4f5f6");
        body.addColorStop(1, lit ? "#f2ecd0" : "#dfe1e4");
        g.fillStyle = body; g.fill();
        g.lineWidth = Math.max(1.5, rt * 0.42); g.strokeStyle = "#9c1a22"; g.stroke();
        g.beginPath(); g.arc(px, py, Math.max(1.5, rb * 0.32), 0, Math.PI * 2);
        g.fillStyle = "#8a9099"; g.fill(); g.lineWidth = 1; g.strokeStyle = "rgba(0,0,0,.55)"; g.stroke();
      }
      const R = Math.max(3, (sp.r || 8) * scale);
      for (const [id, x, y] of steel.b) {
        const tr = steel.trail[id] || [];
        for (let i = 0; i < tr.length - 1; i++) {
          const a = (i + 1) / tr.length;
          g.beginPath(); g.arc(tr[i][0] * scale, tr[i][1] * scale, R * (0.45 + 0.5 * a), 0, Math.PI * 2);
          g.fillStyle = `rgba(210,220,235,${0.35 * a})`; g.fill();
        }
        const cx = x * scale, cy = y * scale;
        g.beginPath(); g.arc(cx + R * 0.25, cy + R * 0.35, R, 0, Math.PI * 2);
        g.fillStyle = "rgba(0,0,0,.45)"; g.fill();
        const grad = g.createRadialGradient(cx - R * 0.35, cy - R * 0.4, R * 0.1, cx, cy, R);
        grad.addColorStop(0, "#ffffff"); grad.addColorStop(0.35, "#d4d9e0");
        grad.addColorStop(0.8, "#7c838d"); grad.addColorStop(1, "#3c4148");
        g.beginPath(); g.arc(cx, cy, R, 0, Math.PI * 2); g.fillStyle = grad; g.fill();
        g.lineWidth = 1; g.strokeStyle = "rgba(0,0,0,.6)"; g.stroke();
      }
      g.restore();
    }
    // the shaker running moves the picture, a few px at its power: the look of
    // a cabinet shaking, not a measurement (the panel's trace is that)
    function jiggle() {
      const a = shakeArt && shakeLvl > 0 ? 1 + 4 * shakeLvl / 255 : 0;
      if (a) {
        const d = () => ((Math.random() * 2 - 1) * a).toFixed(1);
        stage.style.transform = `translate(${d()}px, ${d()}px)`;
        jiggled = true;
      } else if (jiggled) {
        stage.style.transform = "";
        jiggled = false;
      }
    }
    (function loop() {
      const now = performance.now();
      draw(now); jiggle(); if (cab) cab.draw(now);
      requestAnimationFrame(loop);
    })();

    if (picOn) {
      // which spot is under the mouse, for the hidden spots' hover ring
      cv.addEventListener("pointermove", (e) => {
        const h = lining ? null : hit(...at(e));
        const k = h && h[0] === "switch" ? h[1] : null;
        if (k !== hoverSw) { hoverSw = k; if (spotsHidden()) dirty = true; }
      });
      cv.addEventListener("pointerleave", () => { if (hoverSw != null) { hoverSw = null; dirty = true; } });
      let drag = null, saveT = 0;
      const save = () => { clearTimeout(saveT); saveT = setTimeout(() => api("pic_rect", pic.rect), 250); };
      const base = (e) => { const r = cv.getBoundingClientRect(); return [(e.clientX - r.left) / scale, (e.clientY - r.top) / scale]; };
      cv.addEventListener("pointerdown", (e) => {
        if (!lining || !pic || !pic.rect) return;
        e.stopImmediatePropagation(); e.preventDefault();
        cv.setPointerCapture(e.pointerId);
        drag = { at: base(e), r: pic.rect.slice() };
      }, { capture: true });
      cv.addEventListener("pointermove", (e) => {
        if (!lining) return;
        e.stopImmediatePropagation();
        cv.style.cursor = "move";
        hideTip();
        if (!drag) return;
        const [x, y] = base(e);
        pic.rect = [drag.r[0] + x - drag.at[0], drag.r[1] + y - drag.at[1], drag.r[2], drag.r[3]];
        placePic();
      }, { capture: true });
      const done = (e) => { if (!drag) return; e.stopImmediatePropagation(); drag = null; save(); };
      cv.addEventListener("pointerup", done, { capture: true });
      cv.addEventListener("pointercancel", done, { capture: true });
      cv.addEventListener("wheel", (e) => {
        if (!lining || !pic || !pic.rect) return;
        e.preventDefault();
        const f = Math.exp(-e.deltaY * 0.0012);
        const [x, y] = base(e);
        const r = pic.rect.slice();
        if (!e.shiftKey) { r[0] = x - (x - r[0]) * f; r[2] = Math.max(20, r[2] * f); }
        if (!e.altKey) { r[1] = y - (y - r[1]) * f; r[3] = Math.max(20, r[3] * f); }
        pic.rect = r;
        placePic();
        save();
      }, { passive: false });
    }
    showPic();

    // Tk's hit test, kept - pfHit() above says how.
    function hit(px, py) { return pfHit(V, fx, scale, px, py); }
    const at = (e) => { const r = cv.getBoundingClientRect(); return [e.clientX - r.left, e.clientY - r.top]; };
    let tipFor = null, tipText = "", tipAt = 0;
    cv.addEventListener("pointermove", (e) => {
      const h = hit(...at(e));
      cv.style.cursor = h && h[0] !== "led" ? "pointer" : "default";
      if (!h) { tipFor = null; hideTip(); return; }
      const key = h.join(":");
      const now = performance.now();
      if (key !== tipFor || now - tipAt > 400) {
        const ask = key;
        tipFor = key; tipAt = now;
        api("tip", h[0], h[1]).then((t) => { if (tipFor === ask) { tipText = t || ""; showTip(tipText, e.clientX, e.clientY); } });
      }
      showTip(tipText, e.clientX, e.clientY);
    });
    cv.addEventListener("pointerleave", () => { tipFor = null; hideTip(); });
    cv.addEventListener("contextmenu", (e) => e.preventDefault());
    cv.addEventListener("pointerdown", (e) => {
      const h = hit(...at(e));
      if (!h) return;
      if (e.button === 0) {
        if (h[0] === "switch") {
          const id = V.switches.find((s) => s[0] === h[1])[3];
          holdWith(cv, e, () => { held = h; dirty = true; api("hold", id); },
            () => { held = null; dirty = true; api("unhold"); });
        } else if (h[0] === "coil") {
          holdWith(cv, e, () => {
            api("coil", h[1]).then((sw) => { if (sw != null) { held = h; dirty = true; } });
          }, () => { if (held) { held = null; dirty = true; } api("unhold"); });
        }
      } else if (e.button === 2 && h[0] === "switch") {
        const id = V.switches.find((s) => s[0] === h[1])[3];
        holdWith(cv, e, () => { ripping = h[1]; dirty = true; api("rip", id, true); },
          () => { ripping = null; dirty = true; api("rip", id, false); });
      }
    });

    return {
      frame(f) {
        if (f.fx) {
          for (const k in f.fx) { if (bulbs) warm.set(k, fx[k], f.fx[k]); fx[k] = f.fx[k]; }
          dirty = true;
        }
        if (f.cab && cab) cab.update(f.cab);
        if (f.coil) {
          for (const k in f.coil) if (f.coil[k] && !coilHot[k]) fired[k] = performance.now();
          Object.assign(coilHot, f.coil);
          dirty = true;
        }
        if (f.shaker) shakeLvl = f.shaker[0];
        if (f.sw) { Object.assign(made, f.sw); dirty = true; if (cab) cab.touch(); }
        if (f.balls) steelFrame(f.balls);
        if (f.grid && leds) leds.paint(f.grid);
        if (f.trough && trough) trough.update(f.trough);
      },
      side: balls ? balls.el : null,
      // PAD-1978: Record film - the stage as it looks, fitted into W x H: its
      // ground, the picture in its look (the CSS filter and opacity), the
      // photo, then the canvas of lights, switches and balls
      film: {
        size() { const r = stage.getBoundingClientRect(); return [r.width, r.height]; },
        paint(g, W, H) {
          const r = stage.getBoundingClientRect();
          if (!r.width || !r.height) return;
          const k = Math.min(W / r.width, H / r.height);
          const ox = (W - r.width * k) / 2, oy = (H - r.height * k) / 2;
          g.save();
          g.globalAlpha = 1; g.filter = "none";
          g.fillStyle = "#000"; g.fillRect(0, 0, W, H);
          g.fillStyle = getComputedStyle(stage).backgroundColor || "#000";
          g.fillRect(ox, oy, r.width * k, r.height * k);
          for (const im of stage.querySelectorAll("img.art, img.pf-pic")) {
            const st = getComputedStyle(im);
            if (!im.complete || !im.naturalWidth || st.display === "none" || st.visibility === "hidden") continue;
            const b = im.getBoundingClientRect();
            const a = parseFloat(st.opacity);
            g.globalAlpha = isNaN(a) ? 1 : a;
            g.filter = st.filter && st.filter !== "none" ? st.filter : "none";
            g.drawImage(im, ox + (b.left - r.left) * k, oy + (b.top - r.top) * k, b.width * k, b.height * k);
          }
          g.globalAlpha = 1; g.filter = "none";
          g.drawImage(cv, ox, oy, r.width * k, r.height * k);
          g.restore();
        },
      },
    };
  }

  // ================================================== the cabinet column (PAD-500)
  // The topper, the speaker lights and the expression-lighting blades, left of
  // the artwork and at its scale - cabLayout() above says where each goes.
  // A lit pixel is its colour at its level's alpha with a soft glow, a dark one
  // the artwork's own dark-insert grey. Redrawn only when something changed.
  function cabColumn(spec, dyn, made) {
    const box = el("div", "pf-cab");
    const cv = el("canvas");
    box.append(cv);
    const px = Object.assign({}, dyn || {});
    made = made || {};
    let W = 0, H = 0, L = { marks: [], labels: [], switches: [] }, dirty = true;
    let held = null, ripping = null;     // the back-panel switch row down (PAD-1179)
    const warm = bulbSet();              // PAD-2474: the lights on their way, as the playfield's
    let moving = false, clock = performance.now();
    onLamps.push(() => { warm.clear(); dirty = true; });
    function fit(w, h) {
      W = w; H = h;
      box.style.width = w + "px";
      box.style.height = h + "px";
      const dpr = window.devicePixelRatio || 1;
      cv.width = Math.round(w * dpr);
      cv.height = Math.round(h * dpr);
      L = cabLayout(spec.sections, w, h);
      dirty = true;
    }
    // a label as big as the column has room for, down to 8 px, then cut
    function fitText(g, text, font, size, max) {
      let s = size;
      g.font = font.replace("@", s);
      while (s > 8 && g.measureText(text).width > max) { s -= 0.5; g.font = font.replace("@", s); }
      let t = text;
      while (t.length > 1 && g.measureText(t).width > max) t = t.slice(0, -2) + "…";
      return t;
    }
    function draw(now) {
      const dt = still() ? Infinity : now - clock;
      clock = now;
      if ((!dirty && !moving) || !W) return;
      dirty = false;
      moving = warm.step(px, dt);
      const dpr = window.devicePixelRatio || 1;
      const g = cv.getContext("2d");
      g.setTransform(dpr, 0, 0, dpr, 0, 0);
      g.clearRect(0, 0, W, H);
      const cs = getComputedStyle(cv);
      g.textBaseline = "top";
      g.textAlign = "left";
      for (const lb of L.labels) {
        const max = W - 2 * lb.x;
        g.fillStyle = "#7ecbff";
        g.fillText(fitText(g, lb.text.toUpperCase(), "600 @px " + cs.getPropertyValue("--cond"), 11, max), lb.x, lb.y + 2);
        g.fillStyle = "#8b9196";
        g.fillText(fitText(g, lb.sub, "@px " + cs.getPropertyValue("--mono"), 10, max), lb.x, lb.y + 14);
      }
      for (const m of L.marks) {
        const [v, unlit] = warm.look(m.cid, px[m.cid]);
        g.shadowBlur = 0;
        const spot = () => {
          g.beginPath();
          if (m.w) g.rect(m.x - m.w / 2, m.y - m.h / 2, m.w, m.h);
          else g.arc(m.x, m.y, m.r, 0, Math.PI * 2);
          g.fill();
        };
        if (unlit > 0) {
          g.globalAlpha = unlit;
          g.fillStyle = "#1a1a1a"; spot();
          g.lineWidth = 1; g.strokeStyle = "#333"; g.stroke();
          g.globalAlpha = 1;
        }
        if (v) {
          const [r, gg, b, a] = v;
          g.fillStyle = `rgba(${r},${gg},${b},${a})`;
          g.shadowColor = `rgba(${r},${gg},${b},${a * 0.7})`;
          g.shadowBlur = m.w ? 5 : 4;
          spot();
        }
      }
      g.shadowBlur = 0;
      // the back panel's switches: the playfield's ring, its green dot when
      // made, and the name after it
      g.textBaseline = "middle";
      for (const s of L.switches) {
        const isHeld = held === s.k, isRip = ripping === s.k;
        g.beginPath(); g.arc(s.x, s.y, s.r, 0, Math.PI * 2);
        g.lineWidth = isHeld || isRip ? 2.5 : 1.5;
        g.strokeStyle = isHeld ? "#ffd400" : isRip ? "#ff9500" : "#2a8cff";
        g.stroke();
        if (made[String(s.id)]) {
          g.beginPath(); g.arc(s.x, s.y, s.r * 0.5, 0, Math.PI * 2);
          g.fillStyle = "#00c853"; g.fill();
        }
        const tx = s.x + s.r + 5;
        g.fillStyle = "#c9d1d9";
        g.fillText(fitText(g, s.name, "@px " + cs.getPropertyValue("--mono"), 10, W - tx - CAB_PAD), tx, s.y);
      }
    }
    // the pixel under the pointer says what it is, as an insert does
    let tipFor = null, tipText = "";
    const swAt = (e) => { const r = cv.getBoundingClientRect(); return cabSwHit(L.switches, W, e.clientX - r.left, e.clientY - r.top); };
    cv.addEventListener("pointermove", (e) => {
      const r = cv.getBoundingClientRect();
      const s = swAt(e);
      cv.style.cursor = s ? "pointer" : "default";
      const ask = s ? ["panelsw", s.k] : ["cab", cabHit(L.marks, e.clientX - r.left, e.clientY - r.top)];
      if (ask[1] == null) { tipFor = null; hideTip(); return; }
      const key = ask.join(":");
      if (key !== tipFor) {
        tipFor = key;
        api("tip", ask[0], ask[1]).then((t) => { if (tipFor === key) { tipText = t || ""; showTip(tipText, e.clientX, e.clientY); } });
      }
      showTip(tipText, e.clientX, e.clientY);
    });
    cv.addEventListener("pointerleave", () => { tipFor = null; hideTip(); });
    cv.addEventListener("contextmenu", (e) => e.preventDefault());
    // a back-panel switch is pressed as a playfield one is: hold, right-hold rips
    cv.addEventListener("pointerdown", (e) => {
      const s = swAt(e);
      if (!s) return;
      if (e.button === 0) {
        holdWith(cv, e, () => { held = s.k; dirty = true; api("hold", s.id); },
          () => { held = null; dirty = true; api("unhold"); });
      } else if (e.button === 2) {
        holdWith(cv, e, () => { ripping = s.k; dirty = true; api("rip", s.id, true); },
          () => { ripping = null; dirty = true; api("rip", s.id, false); });
      }
    });
    return { el: box, fit, draw, update(c) {
      for (const k in c) { if (bulbs) warm.set(k, px[k], c[k]); px[k] = c[k]; }
      dirty = true;
    },
      touch() { dirty = true; } };
  }

  // The side panel's CABINET LIGHTS box (PAD-500): which boards the column
  // holds, and the "Expression lights" tick box - the blades and the speaker
  // lights in or out of this window, kept for the next run by playfield.py.
  // It folds like GAME HARDWARE (PAD-532), and playfield.py keeps whether it
  // was left open too: the page's own storage does not outlive the run.
  function cabPanel(spec) {
    const acc = el("details", "kp-acc pf-cabp");
    acc.open = spec.open !== false;
    const sum = el("summary", null, "CABINET LIGHTS");
    // never keep the keyboard: a focused summary would eat the space bar
    sum.tabIndex = -1;
    sum.addEventListener("mousedown", (ev) => ev.preventDefault());
    // setting `open` above queues a toggle of its own: only a change is kept
    let was = acc.open;
    acc.addEventListener("toggle", () => {
      if (acc.open !== was) { was = acc.open; api("cab_open", was); }
    });
    const box = el("div", "body");
    acc.append(sum, box);
    const rows = el("div", "kp-kv");
    for (const [k, v, n] of spec.lines) {
      const row = el("div", "r");
      row.append(el("span", "k", k), el("span", "v", v));
      if (n) row.append(el("span", "n", n));
      rows.append(row);
    }
    if (spec.lines.length) box.append(rows);
    if (spec.has_expression) {
      const opt = el("label", "opt");
      const cb = el("input");
      cb.type = "checkbox";
      cb.checked = !!spec.expression;
      // never keep the keyboard: a focused box would eat the space bar
      cb.addEventListener("change", () => { api("expression", cb.checked); cb.blur(); });
      opt.append(cb, el("span", null, "Expression lights (blades and speakers)"));
      opt.title = "Untick to leave the cabinet's expression lighting - the light blades and the "
        + "speaker lights - out of this window. Only what this window shows: the game is not changed.";
      box.append(opt);
    }
    return { el: acc };
  }

  // The side panel's INSERT COLOURS table (PAD-668). A single-colour insert
  // has one brightness and no colour on the wire: on the machine it glows in
  // its own LED's and lens's colour, which no table in the game names. So it
  // is drawn white until the user gives it its colour here; playfield.py
  // keeps the table per title, for the next run. Hovering a row rings that
  // insert on the picture.
  function lensPanel(rows) {
    const acc = el("details", "kp-acc pf-lens");
    try { acc.open = localStorage.getItem("pf-acc-lens") === "1"; } catch (e) { /* no storage */ }
    const sum = el("summary", null, "INSERT COLOURS");
    const cnt = el("span", "cnt", "");
    sum.append(cnt);
    // never keep the keyboard: a focused summary would eat the space bar
    sum.tabIndex = -1;
    sum.addEventListener("mousedown", (ev) => ev.preventDefault());
    acc.addEventListener("toggle", () => {
      try { localStorage.setItem("pf-acc-lens", acc.open ? "1" : "0"); } catch (e) { /* no storage */ }
    });
    const box = el("div", "body");
    box.append(el("div", "note", "One-colour inserts: the game sets only how bright they are, and each glows "
      + "in its own colour, which the card does not say (only a lamp named for its colour, like GI-BLU, has "
      + "one). White = not set. Give each its colour here; kept for this title."));
    const list = el("div", "list");
    box.append(list);
    acc.append(sum, box);
    const count = () => {
      const n = rows.filter((r) => r[1] || r[3]).length;
      cnt.textContent = `${n} of ${rows.length} set`;
    };
    for (const r of rows) {
      // PAD-1144: r[3], the colour the lamp's NAME says ("TOP GI-BLU (x10)"),
      // is its colour until the user sets another
      const [name, hex, fids, own] = r;
      const row = el("div", "r");
      const pick = el("input");
      pick.type = "color";
      pick.value = hex || own || "#ffffff";
      pick.title = own ? "The colour this insert glows on the machine (from its name until you set one)"
        : "The colour this insert glows on the machine";
      const lab = el("span", "k", name);
      const clr = btn("\u00d7", () => {
        api("lens", name, null).then((v) => { r[1] = v || ""; pick.value = own || "#ffffff"; show(); });
      }, "x");
      clr.title = own ? "Back to the colour its name says" : "Back to white (not set)";
      clr.tabIndex = -1;
      function show() { clr.style.visibility = r[1] ? "" : "hidden"; row.classList.toggle("set", !!(r[1] || own)); count(); }
      pick.addEventListener("change", () => {
        api("lens", name, pick.value).then((v) => { r[1] = v || ""; show(); });
        // never keep the keyboard: a focused picker would eat the flipper keys
        pick.blur();
      });
      row.addEventListener("pointerenter", () => { if (markInserts) markInserts(fids); });
      row.addEventListener("pointerleave", () => { if (markInserts) markInserts(null); });
      row.append(pick, lab, clr);
      list.append(row);
      show();
    }
    return { el: acc };
  }

  // ================================================== the schematic view
  // the LED swatch grid: every lamp the wire has shown, by node
  function ledGrid(blocks, data) {
    const grid = el("div", "pf-grid");
    const cells = {};
    const gridData = Object.assign({}, data || {});
    if (!blocks.length) {
      grid.append(el("div", "note", "LEDs\n\nwaiting for the first\nLED write from the game"));
    } else {
      grid.append(lampPicker());
    }
    const asBulbs = () => grid.classList.toggle("bulbs", bulbs);   // pf.css fades the cells
    asBulbs();
    onLamps.push(asBulbs);
    for (const blk of blocks) {
      const b = el("div", "blk");
      b.append(el("div", "hdr", "node " + blk.node + "  (" + blk.cells.length + ")"));
      const made = {};
      for (const c of blk.cells) {
        const d = el("div", "c");
        d.addEventListener("pointermove", (e) => showTip(c.tip, e.clientX, e.clientY));
        d.addEventListener("pointerleave", hideTip);
        cells[c.k] = made[c.k] = d;
      }
      // the speakers' ring and the blades' columns (PAD-500), as gridRing()
      // and gridBars() place them; what they leave goes in the grid below
      const shape = blk.ring ? gridRing(blk.ring) : blk.bars ? gridBars(blk.bars) : null;
      if (shape) {
        const sh = el("div", "shape" + (blk.ring ? " ring" : ""));
        sh.style.width = shape.w + "px";
        sh.style.height = shape.h + "px";
        for (const a of shape.at) {
          const d = made[a.k];
          if (!d) continue;
          Object.assign(d.style, { left: a.x + "px", top: a.y + "px", width: a.w + "px", height: a.h + "px" });
          sh.append(d);
          delete made[a.k];
        }
        b.append(sh);
      }
      const cs = el("div", "cells");
      for (const c of blk.cells) if (made[c.k]) cs.append(made[c.k]);
      if (cs.childNodes.length) b.append(cs);
      grid.append(b);
    }
    const paintCell = (k) => {
      const d = cells[k], v = gridData[k];
      if (!d) return;
      d.classList.toggle("lit", !!v);
      if (!v) { d.style.background = ""; d.style.borderColor = ""; return; }
      const [r, g, b, a] = v;
      d.style.background = `rgba(${r},${g},${b},${a})`;
      d.style.borderColor = `rgba(${r},${g},${b},${Math.min(1, a * 1.3)})`;
    };
    for (const k in cells) paintCell(k);
    return {
      el: grid,
      paint(upd) { for (const k in upd) { gridData[k] = upd[k]; paintCell(k); } },
    };
  }

  function schematicView(main) {
    const V = S.view, D = S.dyn || {};
    const bar = el("div", "pf-bar");
    bar.append(el("div", "txt", V.bar));
    main.append(bar);
    const balls = ballsBox(V, D);
    const trough = balls ? balls.trough : null;
    const body = el("div", "pf-schem");
    const leds = ledGrid(V.grid.blocks, D.grid);
    const rows = el("div", "pf-rows");
    body.append(leds.el, rows);
    main.append(body);

    // the switch rows, flowing into the columns the window's height has
    const dots = {};
    for (const e of V.entries) {
      if (e.hdr != null) { rows.append(el("div", "hdr", "node " + e.hdr)); continue; }
      const r = el("div", "r" + (e.live ? "" : " dead"));
      const d = el("span", "d");
      r.append(d, document.createTextNode(String(e.id).padStart(3, " ") + "  " + e.name));
      r.addEventListener("pointermove", (ev) => showTip(e.tip, ev.clientX, ev.clientY));
      r.addEventListener("pointerleave", hideTip);
      if (e.live) {
        (dots[String(e.id)] = dots[String(e.id)] || []).push(d);
        r.addEventListener("contextmenu", (ev) => ev.preventDefault());
        r.addEventListener("pointerdown", (ev) => {
          if (ev.button === 0) {
            holdWith(r, ev, () => { r.classList.add("held"); api("hold", e.id); },
              () => { r.classList.remove("held"); api("unhold"); });
          } else if (ev.button === 2) {
            holdWith(r, ev, () => { r.classList.add("rip"); api("rip", e.id, true); },
              () => { r.classList.remove("rip"); api("rip", e.id, false); });
          }
        });
      }
      rows.append(r);
    }
    const paintDots = (sw) => { for (const k in sw) for (const d of (dots[k] || [])) d.classList.toggle("on", !!sw[k]); };
    paintDots(D.sw || {});

    return {
      frame(f) {
        if (f.sw) paintDots(f.sw);
        if (f.grid) leds.paint(f.grid);
        if (f.trough && trough) trough.update(f.trough);
      },
      side: balls ? balls.el : null,
    };
  }

  // ================================================== the info accordion
  // "Game hardware" is the switch / lamp / coil totals from the tables, there
  // from the first frame; "Live data" is what the status strip used to say (the
  // rates, the counts the game has written, the alarms). Rows are
  // [label, value, note(, alarm)]. Each section remembers whether it was
  // left open. A folded Live section is not redrawn at 60 fps.
  function infoPanel(title, live) {
    const root = el("div", "pf-info");
    function section(key, name) {
      const acc = el("details", "kp-acc");
      let open = false;
      try { open = localStorage.getItem("pf-acc-" + key) === "1"; } catch (e) { /* no storage */ }
      acc.open = open;
      const sum = el("summary", null, name);
      // never keep the keyboard: a focused summary would eat the space bar
      sum.tabIndex = -1;
      sum.addEventListener("mousedown", (ev) => ev.preventDefault());
      const rows = el("div", "kp-kv");
      acc.append(sum, rows);
      root.append(acc);
      return { acc, rows };
    }
    function fill(rows, data) {
      rows.textContent = "";
      for (const r of data) {
        const row = el("div", "r" + (r[3] ? " alarm" : ""));
        row.append(el("span", "k", r[0]), el("span", "v", r[1]));
        if (r[2]) row.append(el("span", "n", r[2]));
        rows.append(row);
      }
    }
    const t = section("title", "GAME HARDWARE");
    fill(t.rows, title);
    const l = section("live", "LIVE DATA");
    let latest = live;
    fill(l.rows, latest);
    for (const [k, sec] of [["title", t], ["live", l]]) {
      sec.acc.addEventListener("toggle", () => {
        try { localStorage.setItem("pf-acc-" + k, sec.acc.open ? "1" : "0"); } catch (e) { /* no storage */ }
        if (k === "live" && sec.acc.open) fill(l.rows, latest);
      });
    }
    return {
      el: root,
      live(data) { latest = data; if (l.acc.open) fill(l.rows, data); },
    };
  }

  // ================================================== the shaker motor (PAD-424)
  // What the game drives the cabinet's shaker at, live: a trace of the power
  // (the board's PWM duty, n/255) over the last SPAN ms, redrawn every frame
  // so it scrolls smoothly however seldom the state changes. The controller
  // sends [power, ms left, ms long, shakes this run, last shake] on a change.
  function shakerPanel(spec, dyn) {
    const SPAN = 6000;
    const box = el("div", "pf-shaker");
    const head = el("div", "hd");
    const pill = el("span", "pill", "IDLE");
    head.append(el("span", "h", "SHAKER MOTOR"), pill);
    const cv = el("canvas", "trace");
    const now = el("div", "now", "");
    const note = el("div", "note", "");
    const opt = el("label", "opt");
    const cb = el("input");
    cb.type = "checkbox";
    cb.checked = shakeArt;
    // never keep the keyboard: a focused box would eat the space bar
    cb.addEventListener("change", () => {
      shakeArt = cb.checked;
      try { localStorage.setItem("pf-shake-art", shakeArt ? "1" : "0"); } catch (e) { /* no storage */ }
      cb.blur();
    });
    opt.append(cb, el("span", null, "Shake the playfield picture with it"));
    box.title = "What the game drives the cabinet's shaker motor at (" + spec.addr + "), "
      + "over the last " + SPAN / 1000 + " s: the height is the power, n/255 of the board's PWM duty, "
      + "up to the scale in the corner";
    // the switch list has no picture to shake (PAD-551)
    box.append(head, cv, now, note);
    if (S.kind === "field") box.append(opt);
    const hist = [];        // [performance.now(), power] at each change
    let st = null, peak = 0;
    function update(d) {
      if (!d) return;
      const t = performance.now();
      if (!st || d[0] !== st[0]) hist.push([t, d[0]]);
      peak = Math.max(peak, d[0]);
      while (hist.length > 1 && hist[1][0] < t - SPAN) hist.shift();
      st = d;
      const on = d[0] > 0;
      pill.textContent = on ? "SHAKING" : "IDLE";
      box.classList.toggle("on", on);
      // a board that only switches it (JJP, PAD-1956) sends -1: no time left to tell
      now.textContent = on && d[1] < 0 ? `running  ${(d[2] / 1000).toFixed(1)} s`
        : on
        ? `${d[0]}/255 (${Math.round(d[0] * 100 / 255)}%)  ${(d[1] / 1000).toFixed(1)} s left of ${(d[2] / 1000).toFixed(1)} s`
        : "motor off";
      note.textContent = d[3]
        ? `${d[3]} shake${d[3] === 1 ? "" : "s"} this run \u00b7 last ${d[4]}`
        : "no shake yet this run";
    }
    update(dyn || [0, 0, 0, 0, ""]);
    function draw() {
      const w = cv.clientWidth, h = cv.clientHeight;
      if (!w || !h) return;
      const dpr = window.devicePixelRatio || 1;
      if (cv.width !== Math.round(w * dpr)) { cv.width = Math.round(w * dpr); cv.height = Math.round(h * dpr); }
      const g = cv.getContext("2d");
      g.setTransform(dpr, 0, 0, dpr, 0, 0);
      g.clearRect(0, 0, w, h);
      const t = performance.now(), x = (tt) => w * (1 - (t - tt) / SPAN);
      // the game's shakes are 3..51/255, so a full-duty scale draws them flat:
      // the top is 64/255, or the strongest drive seen, and it says which
      const top = Math.max(64, peak);
      const y = (p) => h - 1 - (p ? Math.max(2, (h - 12) * Math.min(p, top) / top) : 0);
      g.strokeStyle = "rgba(255,255,255,.07)";
      g.lineWidth = 1;
      for (const q of [0.25, 0.5, 0.75, 1]) { g.beginPath(); g.moveTo(0, Math.round(y(top * q)) + 0.5); g.lineTo(w, Math.round(y(top * q)) + 0.5); g.stroke(); }
      g.fillStyle = "#6b7178";
      g.font = "9px " + getComputedStyle(cv).fontFamily;
      g.textAlign = "right";
      g.textBaseline = "top";
      g.fillText(top + "/255", w - 3, 1);
      for (let s = Math.floor(t / 1000) * 1000; s > t - SPAN; s -= 1000) {
        g.beginPath(); g.moveTo(Math.round(x(s)) + 0.5, h - 4); g.lineTo(Math.round(x(s)) + 0.5, h); g.stroke();
      }
      g.beginPath();
      g.moveTo(0, h - 1);
      let level = 0;
      for (const [tt, p] of hist) {
        const xx = Math.max(0, x(tt));
        g.lineTo(xx, y(level));
        g.lineTo(xx, y(p));
        level = p;
      }
      g.lineTo(w, y(level));
      g.lineTo(w, h - 1);
      g.closePath();
      g.fillStyle = "rgba(232,163,61,.35)";
      g.fill();
      g.strokeStyle = "#e8a33d";
      g.lineWidth = 1.5;
      g.stroke();
    }
    (function loop() { draw(); requestAnimationFrame(loop); })();
    return { el: box, update };
  }

  // ================================================== waiting for tables
  function waitingView(main) {
    const w = el("div", "pf-wait");
    w.append(el("h1", null, "Waiting for this title's tables"));
    w.append(el("pre", null, S.waiting || ""));
    main.append(w);
    return {};
  }

  // ================================================== the key panel (item 39)
  function keyPanel(P) {
    const spec = P.spec;
    const root = el("aside", "pf-panel");
    const kb = el("div", "kp-sec");
    const head = el("div", "kp-head");
    // spec.where: a host whose game window has keys of its own says so
    // (Beetlejuice, tools/spooky_emu/spkpf.py)
    head.append(el("span", "h", "KEYBOARD"),
                el("span", "s", spec.where != null ? spec.where : "works here and in the game window"));
    kb.append(head);
    let section = null;
    const rowEls = spec.rows.map((r) => {
      if (r.cabinet !== section) {
        section = r.cabinet;
        kb.append(el("div", "kp-group", r.cabinet ? "CABINET" : "PLAYFIELD"));
      }
      const row = el("div", "kp-row" + (r.na ? " na" : "") + (r.click != null ? " click" : ""));
      const d = el("span", "d"), k = el("span", "k", r.keys), l = el("span", "l", r.label);
      const x = el("span", "x", r.na ? "n/a" : "");
      row.append(d, k, l, x);
      if (r.click != null) {
        row.addEventListener("pointerdown", (ev) => {
          if (ev.button !== 0) return;
          holdWith(row, ev, () => api("row", r.click, true), () => api("row", r.click, false));
        });
      }
      kb.append(row);
      return { row, d, x };
    });
    kb.append(el("div", "kp-hint", "green dot = switch made"));
    kb.append(el("div", "kp-hint", "Pause or F9 = freeze / resume the game"));
    const f8 = el("div", "kp-hint", "F8 = go back 10 seconds");
    f8.id = "kp-f8"; f8.hidden = !(S && S.run && S.run.rewind);
    kb.append(f8);
    if (spec.rows.some((r) => r.click != null)) kb.append(el("div", "kp-hint", "click Start Button or Left Coin to press it"));

    // the BALLS section (PAD-134)
    let ball = null, plunge = null, drain = null, note = null, dots = null, ballSec = null;
    if (spec.balls) {
      const sec = el("div", "kp-sec");
      ballSec = sec;
      const h = el("div", "kp-head");
      h.append(el("span", "kp-group", "BALLS"));
      if (spec.trough_keys) { const t = el("span", "ks mono", spec.trough_keys); t.style.color = "var(--key)"; t.style.fontSize = "10.5px"; h.append(t); }
      sec.append(h);
      ball = el("div", "kp-ball", "");
      sec.append(ball);
      dots = troughStrip(Object.assign({}, spec.balls, { clickable: false }), null);
      sec.append(dots.el);
      const bs = el("div", "kp-btns");
      plunge = btn("Plunge", () => api("ball", "plunge"));
      bs.append(plunge);
      drain = btn("Drain", () => api("ball", "drain"));
      bs.append(drain, btn("Reset balls", () => api("ball", "reset")));
      // PAD-259: a spinning disc has no position on the artwork; holding
      // this rips its angle sensor, which turns the disc
      if (spec.disc != null) {
        const disc = btn("Spin disc (hold)", () => {});
        disc.addEventListener("pointerdown", (e) =>
          holdWith(disc, e, () => api("rip", spec.disc, true),
            () => api("rip", spec.disc, false)));
        bs.append(disc);
      }
      sec.append(bs);
      note = el("div", "kp-note");
      sec.append(note);
      root.append(sec);
    }

    // the service cluster, drawn as the real coin-door panel
    let svcEls = [];
    if (spec.svc.length || spec.clear) {
      const sec = el("div", "kp-sec");
      sec.append(el("div", "kp-group", spec.svc.length ? "SERVICE  -  click and hold" : "SERVICE"));
      if (spec.svc.length) {
        const g = el("div", "kp-svc");
        svcEls = spec.svc.map((s) => {
          const b = el("div", "b");
          const o = el("div", "o", s.glyph);
          o.style.background = s.fill; o.style.borderColor = s.ring;
          const cap = el("div", "cap", s.sub); cap.style.color = s.subfg;
          b.append(o, cap, el("div", "ks", s.keys));
          b.addEventListener("pointerdown", (ev) => {
            if (ev.button !== 0) return;
            holdWith(b, ev, () => { b.classList.add("down"); api("svc", s.id, true); },
              () => { b.classList.remove("down"); api("svc", s.id, false); });
          });
          g.append(b);
          return { o, ring: s.ring };
        });
        sec.append(g, el("div", "kp-hint", "press SELECT for the service menu"));
      }
      if (spec.clear) {
        sec.append(btn(spec.clear, () => api("clear_alerts"), "kp-wide"));
        sec.append(el("div", "kp-hint", "presses every safe switch once, about 12 s"));
      }
      root.append(sec);
    }

    // the coin door, a toggle because the real door STAYS
    let door = null, doorTxt = null;
    if (spec.door) {
      door = el("div", "kp-door");
      doorTxt = el("span", "t", "COIN DOOR  closed - 48V on");
      door.append(el("span", "k", spec.door), doorTxt);
      door.addEventListener("click", () => api("door"));
      root.append(door);
    }

    // the keyboard list goes LAST (PAD-672): it is a reference, read now and
    // then, and above the controls it pushed Plunge out of sight - the BALLS
    // buttons, used all the time, lead instead
    root.append(kb);

    function fitNote(msgs) {
      // WHOLE MESSAGES ARE DROPPED, OLDEST FIRST - never the head of one; a
      // message that alone needs more than three rows keeps its first rows
      note.textContent = "";
      if (!msgs.length) return;
      const lh = parseFloat(getComputedStyle(note).lineHeight) || 16;
      const max = lh * 3 + 1;
      let shown = msgs.slice();
      for (;;) {
        note.textContent = "";
        for (const m of shown) note.append(el("span", "m", m));
        if (note.scrollHeight <= max || shown.length === 1) break;
        shown = shown.slice(1);
      }
      if (note.scrollHeight > max && shown.length === 1) {
        note.textContent = "";
        note.append(el("span", "m cut", shown[0]));
      }
    }

    function update(d) {
      (d.rows || []).forEach((st, i) => {
        const r = rowEls[i];
        if (!r || !st) return;
        r.row.classList.toggle("hit", !!st[0]);
        r.x.textContent = st[1] || (spec.rows[i].na ? "n/a" : "");
        r.d.classList.toggle("on", !!st[2]);
      });
      (d.svc || []).forEach((m, i) => { if (svcEls[i]) svcEls[i].o.classList.toggle("made", !!m); });
      if (door && d.door != null) {
        door.classList.toggle("open", !d.door);
        // amber, not red: an open door is a state you chose, but no coil
        // will fire while it lasts
        doorTxt.textContent = d.door ? "COIN DOOR  closed - 48V on" : "COIN DOOR  OPEN - 48V off, coils dead";
      }
      if (ball) { ball.textContent = d.ball || ""; ball.classList.toggle("launch", !!d.launch); }
      // PAD-2206: a ball is waiting in the shooter lane and only this moves it
      if (plunge) plunge.classList.toggle("launch", !!d.launch);
      if (drain) drain.disabled = !d.drain;
      if (dots && d.dots) dots.update(d.dots);
      if (note) fitNote(d.note || []);
    }
    update(P.dyn || {});
    return { el: root, update, ballSec };
  }

  // ---- the keyboard, with THIS window focused (item 39) -----------------------
  const typing = (e) => { const t = e.target; return t && (t.tagName === "INPUT" || t.tagName === "SELECT" || t.tagName === "TEXTAREA"); };
  // Pause and F9 freeze and resume the game (PAD-204), as in the game window
  const PLAY_CODES = /^(Key[A-Z]|Digit\d|Space|Enter|NumpadEnter|Backspace|Escape|Equal|Minus|Quote|Arrow(Left|Right|Up|Down)|Pause|F9|F8)$/;
  // PAD-1693: the key the user's LAYOUT typed, not where it sits on a US
  // board. e.code names the physical position, so on AZERTY the key printed A
  // arrived as KeyQ and pressed the Q switch. A typed letter or digit wins;
  // anything else (AZERTY's unshifted digit row &é"'(, a dead key, a
  // Cyrillic letter) keeps the position, so digits still need no Shift and a
  // non-Latin layout still plays as before. Every host reads these code names.
  const layoutCode = (e) => {
    const k = e.key || "";
    if (/^[a-z]$/i.test(k)) return "Key" + k.toUpperCase();
    if (/^\d$/.test(k) && !/^Numpad/.test(e.code)) return "Digit" + k;
    return e.code;
  };
  // the code a key went DOWN as is the code it comes UP as: Shift let go
  // first must not turn a held "1" into an unheld "&"
  const downAs = {};
  addEventListener("keydown", (e) => {
    if (typing(e) || e.ctrlKey || e.metaKey || e.altKey) return;
    const code = downAs[e.code] || layoutCode(e);
    if (!PLAY_CODES.test(code)) return;
    e.preventDefault();
    if (e.repeat) return;           // auto-repeat: the key is still held
    downAs[e.code] = code;
    api("key", code, e.key, true);
  });
  addEventListener("keyup", (e) => {
    const code = downAs[e.code] || layoutCode(e);
    delete downAs[e.code];
    if (typing(e) || !PLAY_CODES.test(code)) return;
    e.preventDefault();
    api("key", code, e.key, false);
  });
  // a window that loses focus never hears the key come up: release it all
  addEventListener("blur", () => { for (const c in downAs) delete downAs[c]; api("blur"); });

  load().then(listen);
}

// ============================================================ villain vision
function startLcd() {
  const app = document.getElementById("app");
  let L = null, D = null, pic = null, ph = null, cap = null, nm = null, strip = null;

  async function load() {
    const st = await getState();
    seq = Math.max(seq, st._seq || 0);
    L = st.lcd; D = st.dyn;
    document.title = L.title;
    render();
    apply(D);
  }
  on("lcd", (d) => apply(d));

  function render() {
    app.textContent = "";
    const box = el("div", "lcd");
    const [w, h] = L.size;
    const set = el("div", "lcd-set");
    set.style.width = w + "px"; set.style.height = h + "px";
    const [sx, sy, sw, sh] = L.screen;
    if (!L.tv) set.append(cabinet());
    pic = el("img", "pic");
    pic.draggable = false;
    ph = el("div", "ph");
    if (L.tv) {
      // the composed image IS the set: it fills the canvas
      Object.assign(pic.style, { left: "0", top: "0", width: w + "px", height: h + "px" });
      Object.assign(ph.style, { left: sx + "px", top: sy + "px", width: sw + "px", height: sh + "px" });
    } else {
      // a bare 240x180 clip, centred in the drawn screen
      Object.assign(ph.style, { left: sx + "px", top: sy + "px", width: sw + "px", height: sh + "px" });
      pic.onload = () => {
        pic.style.left = (sx + (sw - pic.naturalWidth) / 2) + "px";
        pic.style.top = (sy + (sh - pic.naturalHeight) / 2) + "px";
      };
    }
    set.append(pic, ph);
    cap = el("div", "lcd-cap");
    nm = el("div", "lcd-nm");
    strip = el("div", "lcd-strip");
    strip.style.width = (L.cw + L.pad[0] + L.pad[2]) + "px";
    box.append(set, cap, nm, strip);
    app.append(box);
  }

  function cabinet() {
    // the real Villain Vision: a wood-cased 1960s portable with a chrome
    // bezel, two knobs on a right-hand panel and its name in script
    const [pl, pt, pr, pb] = L.pad;
    const cw = L.cw, ch = L.ch;
    const c = el("div", "lcd-case");
    const at = (e, x, y, w, h) => { Object.assign(e.style, { left: x + "px", top: y + "px", width: w + "px", height: h + "px" }); return e; };
    c.append(el("div", "in"));
    c.append(at(el("div", "bez"), pl - 8, pt - 8, cw + 16, ch + 16));
    c.append(at(el("div", "lip"), pl - 3, pt - 3, cw + 6, ch + 6));
    c.append(at(el("div", "scr"), pl, pt, cw, ch));
    const px0 = pl + cw + 12, w = cw + pl + pr;
    const knobs = at(el("div", "knobs"), px0, pt - 8, w - 8 - px0, ch + 16);
    c.append(knobs);
    for (const cy of [pt + 26, pt + 74]) {
      const k = el("div", "knob");
      k.style.left = (px0 + 8) + "px"; k.style.top = (cy - 15) + "px";
      c.append(k);
    }
    c.append(at(el("div", "spk"), px0 + 8, pt + ch - 34, w - 16 - (px0 + 8), 22));
    const s = el("div", "script", "Villain Vision");
    s.style.top = (pt + ch + 9) + "px"; s.style.width = (pl + cw + pl) + "px";
    c.append(s);
    void pb;
    return c;
  }

  function apply(d) {
    if (!d || !pic) return;
    if (d.pic) {
      const src = "/blob/" + d.pic + "?t=" + encodeURIComponent(TOKEN);
      if (pic.getAttribute("src") !== src) pic.setAttribute("src", src);
      pic.style.visibility = d.shown ? "visible" : "hidden";
      ph.textContent = "";
    } else {
      pic.removeAttribute("src");
      pic.style.visibility = "hidden";
      ph.textContent = d.placeholder || "";
    }
    cap.textContent = d.cap || "";
    nm.textContent = d.nm || "";
    // the filmstrip: oldest left, current right, right-aligned so the newest
    // is always in the same place
    strip.textContent = "";
    const items = d.strip || [];
    for (let k = 0; k < L.strip_n; k++) {
      const idx = items.length - L.strip_n + k;
      const t = el("div", "t");
      const f = el("img", "f");
      f.draggable = false;
      const lab = el("div", "i", "");
      if (idx >= 0 && idx < items.length) {
        const [id, key] = items[idx];
        f.src = "/blob/" + key + "?t=" + encodeURIComponent(TOKEN);
        lab.textContent = String(id);
        if (idx === items.length - 1) lab.classList.add("cur");
      } else {
        f.removeAttribute("src");
        f.style.visibility = "hidden";
      }
      // every slot keeps its frame, filled or not
      const cell = el("div", "fbox");
      cell.append(f);
      t.append(cell, lab);
      strip.append(t);
    }
  }

  load().then(listen);
}

// Node (the tests) takes the pure part; a browser has no `module`.
if (typeof module !== "undefined") module.exports = { pfHit, ramp, bulbFrom, bulbStep, bulbLook, bulbSet, batTip, coilPulse, cabLayout, cabHit, cabSwHit, gridRing, gridBars };

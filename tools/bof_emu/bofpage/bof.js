// The Barrels of Fun switch window (bofpf.py owns every decision; this draws
// what it is told and sends back what was pressed).  Plain JavaScript, served
// by tools/spike2_emu/pfweb.py like the Stern playfield page.
"use strict";

const Q = new URLSearchParams(location.search);
const TOKEN = Q.get("t") || "";

function api(m, ...a) {
  return fetch("/api?t=" + encodeURIComponent(TOKEN), {
    method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ m, a }),
  }).then((r) => r.json()).then((j) => (j.ok ? j.r : null)).catch(() => null);
}
let seq = 0;
const handlers = {};
function listen() {
  let opened = false;
  let es = null;
  try {
    es = new EventSource("/events?t=" + encodeURIComponent(TOKEN) + "&since=" + seq);
    es.onopen = () => { opened = true; };
    es.onmessage = (m) => { seq = Number(m.lastEventId) || seq; const ev = JSON.parse(m.data); (handlers[ev.type] || (() => {}))(ev.data); };
  } catch (e) { es = null; }
  setTimeout(() => { if (!opened) { if (es) es.close(); poll(); } }, 4000);
}
async function poll() {
  for (;;) {
    try {
      const r = await fetch("/events?poll=1&wait=20&t=" + encodeURIComponent(TOKEN) + "&since=" + seq);
      const j = await r.json();
      for (const ev of j.events) { seq = ev.seq; (handlers[ev.e.type] || (() => {}))(ev.e.data); }
    } catch (e) { await new Promise((ok) => setTimeout(ok, 1000)); }
  }
}

function el(tag, cls, text) {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text != null) e.textContent = text;
  return e;
}
const tip = document.getElementById("tip");
function showTip(text, x, y) {
  tip.textContent = text; tip.hidden = false;
  const w = tip.offsetWidth, h = tip.offsetHeight;
  let tx = x + 16, ty = y + 14;
  if (tx + w > innerWidth - 6) tx = Math.max(6, x - w - 12);
  if (ty + h > innerHeight - 6) ty = Math.max(6, y - h - 10);
  tip.style.left = tx + "px"; tip.style.top = ty + "px";
}
function hideTip() { tip.hidden = true; }

let M = null;                    // the model (bofpf.page_model)
let active = new Set();
const latched = new Set();
const views = {};                // n -> [marker, row]

function describe(s) {
  return s.label + "  (switch " + s.n + (s.opto ? ", opto" : "") + ")" +
    (s.key ? "  key " + s.key : "") + "\nHold to close it; right-click to latch.";
}

// Pressing: held while the button (or key) is down; a latch overrides.
function press(s, on) {
  if (latched.has(s.n)) return;
  api("hold", s.n, on);
}
function toggleLatch(s) {
  if (latched.has(s.n)) { latched.delete(s.n); api("hold", s.n, false); }
  else { latched.add(s.n); api("hold", s.n, true); }
  paint();
}
function bindPress(node, s) {
  let down = false;
  node.addEventListener("pointerdown", (e) => {
    if (e.button !== 0) return;
    e.preventDefault(); down = true; node.setPointerCapture(e.pointerId); press(s, true);
  });
  const up = () => { if (down) { down = false; press(s, false); } };
  node.addEventListener("pointerup", up);
  node.addEventListener("pointercancel", up);
  node.addEventListener("contextmenu", (e) => { e.preventDefault(); toggleLatch(s); });
  node.addEventListener("mousemove", (e) => showTip(describe(s), e.clientX, e.clientY));
  node.addEventListener("mouseleave", hideTip);
}

function paint() {
  for (const [n, [mk, row]] of Object.entries(views)) {
    const on = active.has(Number(n));
    if (mk) mk.classList.toggle("on", on);
    row.classList.toggle("on", on);
    row.classList.toggle("latched", latched.has(Number(n)));
  }
  const b = (M.live && M.live.balls) || {};
  const ballEl = document.getElementById("balls");
  if (ballEl) {
    ballEl.textContent = b.trough == null ? "" :
      b.trough + " in trough · " + (b.in_play || 0) + " in play" +
      (b.shooter ? " · 1 in the shooter lane" : "") +
      " · " + ((M.live && M.live.leds_lit) || 0) + " LEDs lit";
  }
}

function build() {
  const app = document.getElementById("app");
  app.textContent = "";
  const bar = el("div", "bar");
  bar.append(el("h1", "", M.title || "Switches"), el("span", "balls mono", ""));
  bar.lastChild.id = "balls";
  const said = el("span", "balls mono", ""); said.id = "said";
  bar.append(el("span", "sp"), said);
  const plunge = el("button", "btn", "Plunge"); plunge.append(el("span", "k", "P"));
  plunge.onclick = () => api("plunge");
  plunge.title = "The ball in the shooter lane goes into play (no launch coil needed)";
  const drain = el("button", "btn", "Drain"); drain.append(el("span", "k", "D"));
  drain.onclick = () => api("drain");
  drain.title = "One ball in play drains to the trough";
  // Rewind (PAD-2735), only on a run that keeps its last minute
  const rewind = el("button", "btn", "Rewind"); rewind.append(el("span", "k", "F8"));
  rewind.id = "rewind";
  rewind.onclick = () => { rewind.blur(); api("rewind"); };
  rewind.title = "Take the game back about 10 seconds and play on from there (F8). Press it again to go back further.";
  bar.append(plunge, drain, rewind);
  if (M.coin_door != null) {
    const door = el("button", "btn", "Coin door");
    door.title = "Open or close the coin door (the game cuts coil power while it is open)";
    door.onclick = () => api("hold", M.coin_door, !active.has(M.coin_door));
    bar.append(door);
  }
  const body = el("div", "body");
  const pf = el("div", "pf");
  const box = el("div", "pf-box");
  pf.append(box);
  const placed = M.switches.filter((s) => s.placed);
  const place = (w, h) => {
    box.style.setProperty("--ar", w + " / " + h);
    for (const s of placed) {
      const mk = views[s.n][0];
      mk.style.left = (100 * s.x / w) + "%";
      mk.style.top = (100 * s.y / h) + "%";
    }
  };
  const list = el("div", "list");
  let group = null;
  for (const s of M.switches) {
    let mk = null;
    if (s.placed) { mk = el("div", "m"); box.append(mk); bindPress(mk, s); }
    if (s.group !== group) { group = s.group; list.append(el("div", "grp", group)); }
    const row = el("div", "row");
    row.append(el("span", "n", String(s.n)), el("span", "dot"), el("span", "l", s.label), el("span", "k", s.key || ""));
    bindPress(row, s);
    list.append(row);
    views[s.n] = [mk, row];
  }
  if (M.art) {
    const img = new Image();
    img.draggable = false;
    img.onload = () => place(img.naturalWidth, img.naturalHeight);
    img.src = M.art + "?t=" + encodeURIComponent(TOKEN);
    box.prepend(img);
  } else {
    box.classList.add("noart");
    const w = Math.max(...placed.map((s) => s.x), 300) + 12;
    const h = Math.max(...placed.map((s) => s.y), 600) + 12;
    place(w, h);
  }
  body.append(pf, list);
  app.append(bar, body);
  paint();
  showRewind();
}

// Keyboard: this window focused.  Keys that hold (flippers) hold.
function keyTarget(e) {
  for (const s of M.switches) if (s.codes.includes(e.code)) return s;
  return null;
}
addEventListener("keydown", (e) => {
  if (!M || e.repeat) return;
  if (e.code === "F8" && M.rewind) { e.preventDefault(); api("rewind"); return; }
  if (e.code === "KeyP") { api("plunge"); return; }
  if (e.code === "KeyD") { api("drain"); return; }
  const s = keyTarget(e); if (!s) return;
  e.preventDefault();
  if (s.hold) press(s, true); else api("tap", s.n);
});
addEventListener("keyup", (e) => {
  if (!M) return;
  const s = keyTarget(e);
  if (s && s.hold) press(s, false);
});

handlers.live = (live) => {
  M.live = live;
  active = new Set(live.active || []);
  paint();
};
function showRewind() {
  const b = document.getElementById("rewind");
  if (b) { b.hidden = !M.rewind; b.disabled = !(M.rewind && M.rewind.ready); }
}
handlers.rewind = (r) => { M.rewind = r; showRewind(); };
let saidTimer = 0;
handlers.said = (text) => {
  const s = document.getElementById("said");
  if (!s) return;
  s.textContent = text;
  clearTimeout(saidTimer); saidTimer = setTimeout(() => { s.textContent = ""; }, 3000);
};
handlers.close = () => { try { window.close(); } catch (e) { /* the host closes it */ } };

(async () => {
  const r = await fetch("/state?t=" + encodeURIComponent(TOKEN) + "&page=main");
  M = await r.json();
  seq = M._seq || 0;
  active = new Set((M.live && M.live.active) || []);
  document.title = (M.title || "BoF") + " - switches";
  build();
  listen();
})();

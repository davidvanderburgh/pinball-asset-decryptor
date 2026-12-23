// A clip under the pointer (PAD-2345): move across a row of a list of clips and a small picture of the clip follows, its
// first frame at the row's left edge and its last at the right.  The service answers <ns>.hover (webui/clip_hover.py) with
// the row's files; /clip makes the pictures: the first frame, which is quick, then a sheet of N frames side by side.
//
// Nothing here runs while the list scrolls, and with less motion asked for (motion.js still()) it never asks for anything.

import { html, render, useEffect, useRef } from "../vendor/preact-htm.js";
import { mediaUrl, menuOpen, pageZoom } from "./ui.js";
import { still } from "./motion.js";
import { raw } from "./rpc.js";

const N = 24;                            // core/clip_strip.py N
const W = 240, H = 136;                  // the box a frame fits in, in CSS pixels
const DWELL = 12;                        // ms on a row before asking, so rows only passed over cost nothing
const SETTLE = 100;                      // ms after the last scroll
const KEEP = 60;                         // sheets kept in the page
const SIDES = [["orig", "Original"], ["rep", "Replacement"]];

const density = () => {
  const px = (window.devicePixelRatio || 1) * pageZoom();
  return px <= 1.01 ? 1 : px <= 1.51 ? 1.5 : 2;
};

function clipScrub(wrap, ns, Filter) {
  let box = null, cells = [];            // cells: [{img, sheet}] of the row on show
  let rel = null, x = 0, y = 0, inside = false, scrolling = false, frame = 0;
  let dwell = 0, settle = 0, turn = 0, era = 0, stop = null, shown = "";
  const known = new Map();               // rel -> what the service said of it
  const sheets = new Map();              // address -> object URL of a sheet, the longest unused first

  const size = () => { const k = density(); return [Math.ceil(W * k), Math.ceil(H * k)]; };
  const url = (p, sheet) => {
    const [w, h] = size();
    return mediaUrl(p.path).replace("/media?", "/clip?") + `&w=${w}&h=${h}&v=${encodeURIComponent(p.ver)}`
      + (sheet ? `&strip=1&d=${p.dur}` : "");
  };
  const rowAt = (el) => { const r = el && el.closest ? el.closest(".tr[data-rk]") : null; return r && wrap.contains(r) ? r : null; };
  const scroller = () => wrap.querySelector(".scroller");

  function hide() {
    turn += 1;
    clearTimeout(dwell);
    if (stop) { stop.abort(); stop = null; }
    rel = null; cells = []; shown = "";
    if (box) { render(null, box); box.remove(); box = null; }
  }

  function place() {
    frame = 0;
    const list = scroller();
    if (!box || !list) return;
    const z = pageZoom(), r = list.getBoundingClientRect();
    const f = Math.max(0, Math.min(N - 1, Math.floor((x - r.left) / (list.clientWidth * z) * N)));
    for (const c of cells) if (c.sheet) c.img.style.transform = `translateX(${-f * c.w}px)`;
    const vw = window.innerWidth / z, bw = box.offsetWidth, bh = box.offsetHeight;
    const left = Math.max(8, Math.min(vw - bw - 8, x / z - bw / 2));
    const top = y / z - bh - 14;
    box.style.transform = `translate(${Math.round(left)}px, ${Math.round(top < 8 ? y / z + 24 : top)}px)`;
  }
  const follow = () => { if (!frame) frame = requestAnimationFrame(place); };

  // the sheet's bytes, dropped when the pointer goes to another row before they are here
  async function sheetOf(p, signal) {
    const at = url(p, true);
    let have = sheets.get(at);
    if (!have) {
      const got = await fetch(at, { signal });
      if (!got.ok) return null;
      have = URL.createObjectURL(await got.blob());
    }
    sheets.delete(at);
    sheets.set(at, have);
    while (sheets.size > KEEP) {
      const [old, gone] = sheets.entries().next().value;
      sheets.delete(old);
      URL.revokeObjectURL(gone);
    }
    return have;
  }

  const picture = async (src) => { const im = new Image(); im.draggable = false; im.src = src; await im.decode(); return im; };

  async function show(mine, row) {
    const sides = SIDES.filter(([side]) => row[side]);
    if (!sides.length) return;
    stop = new AbortController();
    const signal = stop.signal;
    const two = sides.length > 1;
    const got = [];
    const put = (i, im, sheet) => {
      if (mine !== turn) return;
      const [w] = size(), k = w / W;
      got[i] = { img: im, sheet, w: Math.max(1, Math.round(im.naturalWidth / (sheet ? N : 1) / k)), h: Math.max(1, Math.round(im.naturalHeight / k)) };
      if (!box) {
        box = document.createElement("div");
        box.className = "clip-scrub";
        box.setAttribute("aria-hidden", "true");
        render(html`${sides.map(([side, word]) => html`<figure key=${side} data-side=${side}>
          <${Filter} id=${"clip-scrub-" + side} steps=${row[side].look} />
          <div class="clip-scrub-frame" style=${row[side].look.length ? `filter:url(#clip-scrub-${side})` : ""}></div>
          ${two ? html`<figcaption>${word}</figcaption>` : null}</figure>`)}`, box);
        document.body.appendChild(box);
      }
      const c = got[i], el = box.querySelectorAll(".clip-scrub-frame")[i];
      el.style.width = c.w + "px"; el.style.height = c.h + "px";
      im.style.width = c.w * (sheet ? N : 1) + "px"; im.style.height = c.h + "px";
      el.replaceChildren(im);
      el.parentNode.classList.add("on");
      cells = got.filter(Boolean);
      place();
    };
    await Promise.all(sides.map(async ([side], i) => {
      const p = row[side];
      try {
        if (!sheets.has(url(p, true))) {
          const im = await picture(url(p, false));
          put(i, im, false);
        }
        if (mine !== turn) return;
        const src = await sheetOf(p, signal);
        if (src && mine === turn) put(i, await picture(src), true);
      } catch (e) { /* no picture in this clip, or the pointer went on: nothing to show */ }
    }));
  }

  async function ask(rels, ahead, near = []) {
    const from = era;
    const [w, h] = size();
    try {
      const got = (await raw(ns + ".hover", [rels, w, h, ahead, near])).r || {};
      // the list changed meanwhile: good enough to show, not to keep (changed() asks again)
      if (from === era) for (const r in got) known.set(r, got[r]);
      return got;
    } catch (e) { return {}; }
  }

  function enter(id) {
    hide();
    rel = id;
    const mine = turn;
    dwell = setTimeout(async () => {
      const row = known.get(id) || (await ask([id], false))[id];
      if (mine !== turn || !row) return;
      shown = JSON.stringify(row);
      show(mine, row);
    }, DWELL);
  }

  // the rows in view: the service makes their pictures before the pointer gets there (*light*: only first frames)
  function ahead(light = false) {
    const list = scroller();
    if (!list) return Promise.resolve();
    const r = list.getBoundingClientRect();
    if (!r.height) return Promise.resolve();
    const rels = [], near = [];            // near: drawn just above and below the ones in view
    for (const e of wrap.querySelectorAll(".tr[data-rk]")) {
      const b = e.getBoundingClientRect();
      (b.bottom > r.top && b.top < r.bottom ? rels : near).push(e.dataset.rk);
    }
    if (!rels.length) return Promise.resolve();
    return light ? ask([], true, rels) : ask(rels, true, near);
  }

  function under() {
    const row = inside && !menuOpen() ? rowAt(document.elementFromPoint(x, y)) : null;
    return row ? row.dataset.rk : null;
  }

  function onMove(e) {
    if (e.pointerType === "touch") return;
    x = e.clientX; y = e.clientY;
    if (still()) { inside = false; if (rel !== null) hide(); return; }
    if (!inside) { inside = true; if (!scrolling) ahead(); }
    if (scrolling) return;
    const row = e.buttons || menuOpen() ? null : rowAt(e.target);
    if (!row) { if (rel !== null) hide(); return; }
    if (row.dataset.rk !== rel) enter(row.dataset.rk);
    else if (box) follow();
  }
  function onLeave() { inside = false; hide(); }
  function onScroll() {
    if (!inside) return;
    if (rel !== null) hide();
    scrolling = true;
    clearTimeout(settle);
    settle = setTimeout(() => {
      scrolling = false;
      if (!inside || still()) return;
      ahead();
      const id = under();
      if (id !== null) enter(id);
    }, SETTLE);
  }
  // the list or its colours changed: ask again, and keep the picture on show when it is still the right one
  let later = 0;
  function changed() {
    era += 1;
    known.clear();
    clearTimeout(later);
    if (still()) return;
    if (!inside) { later = setTimeout(() => { if (!inside && !still()) ahead(true); }, 600); return; }
    if (rel !== null && under() !== rel) hide();
    later = setTimeout(async () => {
      if (!inside || scrolling || still()) return;
      await ahead();
      const id = under();
      if (scrolling || id === null) return;
      if (id !== rel || JSON.stringify(known.get(id)) !== shown) enter(id);
    }, 150);
  }

  const opts = { passive: true };
  const quiet = () => { if (rel !== null) hide(); };
  wrap.addEventListener("pointermove", onMove, opts);
  wrap.addEventListener("pointerleave", onLeave, opts);
  wrap.addEventListener("scroll", onScroll, { passive: true, capture: true });
  const outside = [["pointerdown", quiet], ["keydown", quiet], ["dragenter", quiet], ["blur", onLeave], ["resize", quiet]];
  for (const [name, fn] of outside) window.addEventListener(name, fn, { passive: true, capture: true });
  return {
    changed,
    end() {
      inside = false;
      hide();
      clearTimeout(settle); clearTimeout(later); cancelAnimationFrame(frame);
      wrap.removeEventListener("pointermove", onMove);
      wrap.removeEventListener("pointerleave", onLeave);
      wrap.removeEventListener("scroll", onScroll, true);
      for (const [name, fn] of outside) window.removeEventListener(name, fn, true);
      for (const u of sheets.values()) URL.revokeObjectURL(u);
      sheets.clear();
    },
  };
}

// ref for the element around a Table whose rows are clips (rowKey: the service's name for the clip; the Table needs
// *landing*, which puts it on the row).  *Filter*: draws the SVG filter of a clip's colour steps.  *news*: what a row's
// picture depends on; a change asks again.
export function useClipScrub(ns, Filter, news) {
  const wrap = useRef(null), live = useRef(null);
  useEffect(() => {
    live.current = clipScrub(wrap.current, ns, Filter);
    return () => { live.current.end(); live.current = null; };
  }, []);
  useEffect(() => { if (live.current) live.current.changed(); }, news);
  return wrap;
}

// The map over the Partition Explorer's tree (PAD-2556): the card as a strip of partitions, and a partition as its folders
// by size.  tabs/partitions.py says which level is on show (state `map`); cardmap.js places the pieces and moves them.

import { html, useRef, useState, useEffect, useLayoutEffect, Card, Icon, tip, call, cx } from "./ui.js";
import { CLOSED, strip, treemap, split, fly, placeOf, HOME } from "./cardmap.js";
import { still } from "./motion.js";

const GAP = 4;          // between partitions
const LEAST = 10;       // px a partition is wide at least, so it can be clicked
const HEAD = 20;        // the line with a folder's name, over what is in it
let split_ = 0;         // the card that has come apart already (map.card)

const holds = (size, n) => (n === 1 ? `${size} in 1 file` : `${size} in ${n.toLocaleString("en-US")} files`);

// ---------------------------------------------------------------- what is where
// A level as flat boxes, the outer ones first: { key, box, kind, d }.
function piecesOf(parts, x, y, w, h, out, nested = false) {
  const wide = strip(parts.map((p) => p.size), w, GAP, LEAST);
  parts.forEach((p, i) => {
    const box = { x, y, w: wide[i], h, nested };
    out.push({ key: p.value || "gap" + i, box, kind: "part", d: p });
    if (p.kids.length && box.w > 60 && h > 60) {
      const used = p.kids.reduce((a, k) => a + k.size, 0);
      const room = box.w - 12;
      piecesOf(p.kids, x + 6, y + HEAD + 6, Math.max(LEAST, room * Math.min(1, used / (p.size || 1))), h - HEAD - 12, out, true);
    }
    x += wide[i] + GAP;
  });
  return out;
}

function inset(b, by) {
  return { x: b.x + by, y: b.y + by, w: Math.max(0, b.w - 2 * by), h: Math.max(0, b.h - 2 * by) };
}

function blocksOf(level, w, h) {
  const list = level.more ? [...level.blocks, level.more] : level.blocks;
  // "smaller ones" can add up to more than a block before them: the largest goes first
  const order = [...list].sort((a, b) => b.size - a.size);
  const out = [];
  treemap(order.map((b) => b.size), 0, 0, w, h).forEach((r, i) => {
    const d = order[i];
    const box = inset(r, 1.5);
    if (box.w < 1 || box.h < 1) return;
    if (d === level.more) { out.push({ key: "more", box, kind: "more", d }); return; }
    out.push({ key: d.path, box, kind: d.dir ? "dir" : "file", d });
    if (!d.kids.length || box.w < 40 || box.h < HEAD + 24) return;
    const rest = d.size - d.kids.reduce((a, k) => a + k.size, 0);
    treemap([...d.kids.map((k) => k.size), Math.max(0, rest)], box.x + 4, box.y + HEAD, box.w - 8, box.h - HEAD - 4).forEach((q, j) => {
      const kid = d.kids[j];
      const small = inset(q, 1);
      if (kid && small.w >= 3 && small.h >= 3) out.push({ key: kid.path, box: small, kind: kid.dir ? "dir" : "file", d: kid, inner: true });
    });
  });
  return out;
}

const boxesOf = (view, w, h) => (view.level ? blocksOf(view.level, w, h) : piecesOf(view.parts, 0, 0, w, h, []));

// The box in *view* that *level* lies on: its partition on the whole card, else the folder it is or is in.
function boxFor(view, level, w, h) {
  if (!level || (view.level && view.level.part !== level.part)) return null;
  const all = boxesOf(view, w, h);
  if (!view.level) return (all.find((b) => b.key === level.part) || {}).box || null;
  const at = all.filter((b) => b.kind === "dir" && (level.path === b.key || level.path.startsWith(b.key + "/")));
  return at.length ? at[at.length - 1].box : null;                    // the inner one comes after the outer one
}

// ---------------------------------------------------------------- the pieces
function Piece({ b, shown, busy, act }) {
  const { d, box, kind } = b;
  const at = `left:${box.x}px;top:${box.y}px;width:${box.w}px;height:${box.h}px`;
  if (kind === "more") {
    const what = d.n === 1 ? "1 smaller item" : `${d.n.toLocaleString("en-US")} smaller items`;
    return html`<div class="pm-box pm-more" style=${at} ...${tip({ head: what, lines: [d.size_text] })}>
      ${box.w > 90 && box.h > 26 ? html`<span class="pm-lab"><span class="pm-name">${what}</span></span>` : null}</div>`;
  }
  const part = kind === "part";
  const off = part && (!d.browsable || (busy && d.value !== shown));
  const lines = part
    ? [d.kind, d.why === "gap" ? `${d.size_text}, not in any partition` : `${d.size_text}, ${d.share} of the space`,
      d.why === "kind" ? "This partition can't be opened here." : d.why ? "" : off ? "It can be opened when the running job is done."
        : "Click to see its folders by size."]
    : [kind === "dir" ? holds(d.size_text, d.files) : d.size_text,
      kind === "dir" ? "Click to look inside." : "Click to pick it in the list below."];
  const name = box.w >= (b.inner ? 46 : 38) && box.h >= 16;
  const tall = part && box.h >= 58;
  return html`<button type="button" class=${cx("pm-box", "pm-" + kind, b.inner && "inner", off && "off", part && d.value === shown && "on",
      part && d.kids.length > 0 && "host")} style=${at} data-key=${b.key} tabIndex=${b.inner ? -1 : 0}
      aria-label=${`${d.name}, ${d.size_text}`} aria-disabled=${off ? "true" : undefined}
      aria-current=${part && d.value === shown ? "true" : undefined}
      ...${tip({ head: d.name, lines: lines.filter(Boolean) })} onClick=${() => (off ? null : act(b))}>
    ${name ? html`<span class="pm-lab"><span class="pm-name notr">${d.name}</span>
      ${box.w >= 84 && (!b.inner || box.w >= 110) ? html`<span class="pm-size notr">${d.size_text}</span>` : null}
      ${tall && box.w >= 130 && !d.kids.length ? html`<span class="pm-kind">${d.kind}</span>` : null}</span>` : null}</button>`;
}

export function CardMap({ map, shown, busy }) {
  const stage = useRef(null);
  const [size, setSize] = useState({ w: 0, h: 0 });
  const [, again] = useState(0);
  const ref = useRef({ now: null, old: null, n: 0, splitting: false, stop: null, focus: false });
  const v = ref.current;
  const level = map.level;
  const key = `${map.card}|${level ? level.part + "|" + level.path : ""}`;
  const { w, h } = size;

  if (!v.now || v.now.key !== key) {
    const same = v.now && v.now.card === map.card && w > 0 && !still();
    v.old = same ? v.now : null;
    v.n += 1;
    v.now = { key, id: v.n, card: map.card };
    v.splitting = false;
  }
  v.now.level = level;
  v.now.parts = map.parts;
  if (w > 0 && split_ !== map.card) {
    split_ = map.card;
    v.splitting = !level && !still();
  }

  useLayoutEffect(() => {
    const el = stage.current;
    const measure = () => setSize((was) => (was.w === el.clientWidth && was.h === el.clientHeight ? was
      : { w: el.clientWidth, h: el.clientHeight }));
    measure();
    if (typeof ResizeObserver === "undefined") return undefined;
    const ro = new ResizeObserver(measure);
    ro.observe(el);
    return () => ro.disconnect();
  }, []);

  // the tree under the map follows when the map is there, so that its rows aren't drawn while this moves
  const tell = () => { if (v.now.level && v.now.level.path !== "/") call("partitions.map_landed", v.now.level.path); };
  const landed = () => {
    v.stop = null;
    if (!v.old && !v.splitting) return;
    v.old = null;
    v.splitting = false;
    tell();
    again((n) => n + 1);
  };
  const halt = () => { if (v.stop) { v.stop(); v.stop = null; } };

  // a stage of another size: everything is placed anew, and what moved has landed
  useLayoutEffect(() => { if (w > 0 && v.stop) { halt(); landed(); } }, [w, h]);

  useLayoutEffect(() => {
    if (!w) return;
    const layer = (view) => stage.current.querySelector(`[data-layer="${view.id}"]`);
    const to = layer(v.now);
    if (v.old) {
      const from = layer(v.old);
      const start = v.stop && !v.wasSplit ? placeOf(from) : HOME;
      halt();
      const into = boxFor(v.old, v.now.level, w, h);
      v.stop = fly({ from, to, box: into || boxFor(v.now, v.old.level, w, h), into: !!into, start, w, h, done: landed });
    } else {
      halt();
      if (v.splitting) {
        const outer = boxesOf(v.now, w, h);
        v.stop = split([...to.children], outer.map((b) => b.box), stage.current.querySelector(".pm-cover"), w, landed);
      } else tell();
    }
    v.wasSplit = v.splitting;
    if (v.focus) {
      v.focus = false;
      const next = to.querySelector(".pm-box.on, button.pm-box:not(.off)");
      if (next) next.focus({ preventScroll: true });
    }
  }, [v.now.id, w > 0]);
  useEffect(() => halt, []);

  const go = (path) => { v.focus = true; call("partitions.map_zoom", path); };
  const act = (b) => {
    if (b.kind === "part") { v.focus = true; call("partitions.map_open", b.d.value); }
    else if (b.kind === "dir") go(b.key);
    else call("partitions.map_zoom", b.key);
  };
  const crumbs = level ? [{ name: "", path: "" }, ...level.crumbs] : [];
  const onKey = (e) => {
    if (!level || (e.key !== "Escape" && e.key !== "Backspace")) return;
    e.preventDefault();
    e.stopPropagation();
    go(crumbs[crumbs.length - 2].path);
  };

  const layer = (view) => html`<div class="pm-layer" key=${view.id} data-layer=${view.id} inert=${view === v.old}>
    ${w > 0 ? boxesOf(view, w, h).map((b) => html`<${Piece} key=${b.key} b=${b} shown=${shown} busy=${busy} act=${act} />`) : null}
  </div>`;

  return html`<${Card} cls="pex-map">
    <div class="pm" onKeyDown=${onKey}>
      <div class="pm-line">
        <nav class="pm-crumbs" aria-label="Where the map is">
          ${level ? crumbs.map((c, i) => html`${i ? html`<${Icon} name="right" cls="pm-sep" />` : null}
            ${i === crumbs.length - 1 ? html`<span class="pm-here notr ellip">${c.name}</span>`
              : html`<button type="button" class=${cx("pm-crumb", i && "notr")} onClick=${() => go(c.path)}>${i ? c.name : "All partitions"}</button>`}`)
            : html`<span class="pm-here">All partitions</span>`}
        </nav>
        ${map.note ? html`<span class="pm-note warn-ink ellip">${map.note}</span>`
          : map.sizing ? html`<span class="pm-note pm-wait muted">Adding up the folders of ${map.sizing}…</span>` : null}
        <span class="grow"></span>
        <span class="pm-total">${level ? holds(level.size_text, level.files) : `${map.whole} in all`}</span>
      </div>
      <div class=${cx("pm-stage", (v.old || v.splitting) && "moving")} ref=${stage}>
        ${v.old ? layer(v.old) : null}${layer(v.now)}
        ${v.splitting ? html`<div class="pm-cover" style=${`left:${50 - CLOSED * 50}%;right:${50 - CLOSED * 50}%`}></div>` : null}
        ${level && !level.blocks.length ? html`<div class="pm-none muted small">No files in here.</div>` : null}
      </div>
    </div>
  <//>`;
}

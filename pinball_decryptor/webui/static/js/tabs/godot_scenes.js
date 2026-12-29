// The Scenes tab for a game made with Godot (PAD-2160): Barrels of Fun, Looney Tunes, Stern Spike 3 Pokemon.
// Python: webui/godot_scenes.py (state under scenes.godot), core/godot_scenes.py (the scene files).

import { html, useState, useEffect, useRef, Button, Field, Select, Check, Note, Empty, call, mediaUrl, tip, cx }
  from "../core/ui.js";
import { useWipe, useWipeOn, WipeCover, WipeSwitch } from "../core/wipe.js";
import { SNAP_PX, SnapButton, handleAt, stageBox, stageDrag, stageDrop, useSnap, useSnapEase } from "../core/snap.js";
import { FanStage, FanButton } from "../core/fan.js";
import { byKeys, useUndoMark } from "../core/undomark.js";

const CSS_HREF = "/static/css/tabs/godot_scenes.css";
if (typeof document !== "undefined" && !document.querySelector(`link[href="${CSS_HREF}"]`)) {
  const l = document.createElement("link");
  l.rel = "stylesheet";
  l.href = CSS_HREF;
  document.head.appendChild(l);
}

export const GODOT_INTRO = "Each scene of the game, drawn as it is saved. Click an item to move, resize, recolor or hide it. Each change is saved to the scene at once, and Write puts it in the game.";

const TIPS = {
  filter: "Shows only the scenes whose path has these words.",
  undo: "Takes back the last change to this scene.",
  revert: "Puts this scene back as it came off the card. Undo brings your changes back.",
  pos: "Where the item's top-left corner sits, in screen pixels.",
  size: "The item's width and height, in screen pixels. A picture or text box is resized; a 2D picture is scaled.",
  colour: "The item's own color: the fill of a color box, or the color of a line of text.",
  tint: "Multiplies the colors of the item and everything inside it. White leaves them as they are.",
  opacity: "How solid the item and everything inside it look. 100 is fully solid.",
  shown: "Untick it to hide the item and everything inside it.",
  items: "Every item in the scene. Click one to pick it; it shows dimmed when it is hidden.",
};

// the path without "scenes/" and ".tscn"; the list clips it on the left, where the folders are
function sceneLabel(r) {
  return r.rel.replace(/\.tscn$/, "").replace(/^scenes\//, "");
}

function SceneList({ g }) {
  const [q, setQ] = useState("");
  const words = q.toLowerCase().split(/\s+/).filter(Boolean);
  const rows = (g.scenes || []).filter((r) => words.every((w) => r.rel.toLowerCase().includes(w)));
  return html`<div class="gsc-list">
    <${Field} sm value=${q} onChange=${setQ} placeholder="Find a scene" title=${TIPS.filter} />
    <div class="gsc-scenes" role="listbox">
      ${rows.map((r) => html`<div key=${r.rel} role="option" aria-selected=${r.rel === g.rel}
          class=${cx("gsc-scene", r.rel === g.rel && "on")} onClick=${() => call("scenes.g_scene", r.rel)}
          ...${tip(r.rel + (r.main ? ". The scene the game starts with." : "") + (r.changed ? " Changed since Extract." : ""))}>
        <span class="ellip gsc-path">${sceneLabel(r)}\u200E</span>
        ${r.changed ? html`<span class="gsc-dot"></span>` : null}
      </div>`)}
      ${rows.length ? null : html`<div class="muted small gsc-none">No scene matches.</div>`}
    </div>
  </div>`;
}

const GODOT_API = { select: "scenes.g_select", move: "scenes.g_move", box: "scenes.g_box", fan: "scenes.g_fan" };

// PAD-2298: which view the stage was left in.  Python draws the original only while the wipe is on
export function useStageWipe(rpc) {
  const [on, set] = useWipeOn("scenes");
  useEffect(() => { call(rpc, on); }, [on]);
  return [on, set];
}

// the line over the stage: the file shown, Snap, Fan out, and Edit | Wipe
export function StageHead({ g, api = GODOT_API, path, wipe, onWipe }) {
  const many = (g.nodes || []).filter((n) => n.shown && n.box).length > 1;
  return html`<div class="gsc-head"><div class="muted small gsc-path">${path}</div><span class="gsc-gap"></span>
    ${wipe || !g.img ? null : html`<${SnapButton} />
      <${FanButton} fan=${g.fan} busy=${g.fan_busy} few=${!many} onToggle=${(on) => call(api.fan, on)} />`}
    <${WipeSwitch} on=${wipe} onChange=${onWipe} plain="Edit"
      plainTip="Shows the scene as you have it. Click a part of it to change it."
      wipeTip="Lays your version over the original scene. Drag the line to compare them." /></div>`;
}

// an item's box as it is, not the rounded one the panel shows: what a drag starts from and snaps onto
const boxNow = (n) => n.exact || n.box;
// the items a drag of nodes[at] snaps onto: all shown but itself and what sits inside it, which moves with it
export function snapOthers(nodes, at) {
  let end = at + 1;
  while (end < nodes.length && nodes[end].depth > nodes[at].depth) end++;
  return nodes.filter((n, i) => (i < at || i >= end) && n.shown && n.box).map(boxNow).map(([x, y, w, h]) => ({ x, y, w, h }));
}
const GO = 3;            // a click that slips by less than this many screen pixels never snaps

// the picture, with a box over each item; the picked one can be dragged and resized.  The American Pinball page
// (ap_screens.js) uses it too, with its own calls in *api*
export function Stage({ g, api = GODOT_API, wiping = false }) {
  const wipe = useWipe("Compare the original scene with yours");
  const over = wiping && !!g.orig_img;
  const wrap = useRef(null);
  const [fit, setFit] = useState(1);
  const [drag, setDrag] = useState(null);        // {mode, sx, sy, box, others}, then stageDrag's
  const sn = useSnap();
  const [ox, oy] = g.origin || [0, 0];
  const [iw, ih] = g.size || [1, 1];
  useEffect(() => {
    const el = wrap.current;
    if (!el) return undefined;
    const fitNow = () => setFit(Math.min(1, Math.max(0.05, (el.clientWidth - 2) / iw)));
    fitNow();
    const ro = new ResizeObserver(fitNow);
    ro.observe(el);
    return () => ro.disconnect();
  }, [iw]);
  const nodes = g.nodes || [];
  const sel = nodes.find((n) => n.path === g.sel);
  const at = (e) => {
    const r = wrap.current.querySelector(".gsc-canvas").getBoundingClientRect();
    return [(e.clientX - r.left) / fit + ox, (e.clientY - r.top) / fit + oy];
  };
  const pick = (e) => {
    if (drag) return;
    const [x, y] = at(e);
    // the last item drawn is the one on top
    const hit = [...nodes].reverse().find((n) => n.shown && n.box && x >= n.box[0] && y >= n.box[1]
      && x <= n.box[0] + n.box[2] && y <= n.box[1] + n.box[3]);
    call(api.select, hit ? hit.path : "");
  };
  const start = (mode) => (e) => {
    if (!sel || !sel.box || !sel.movable) return;
    if (mode !== "move" && !sel.resizable) return;
    e.stopPropagation();
    e.preventDefault();
    const [sx, sy] = at(e);
    const b = boxNow(sel).slice();
    const at0 = [mode.includes("r") ? b[0] + b[2] : b[0], mode.includes("b") ? b[1] + b[3] : b[1]];
    setDrag({ mode, sx, sy, box: b, raw: at0, at: at0, snapped: [false, false], guides: [],
      others: snapOthers(nodes, nodes.indexOf(sel)) });
  };
  useEffect(() => {
    if (!drag) return undefined;
    const move = (e) => {
      const [x, y] = at(e);
      const go = drag.go || Math.hypot(x - drag.sx, y - drag.sy) * fit >= GO;
      const [W, H] = g.screen || [iw, ih];
      const snap = go && !e.altKey && (sn.grid || sn.objects)
        ? { ...sn, W, H, tol: SNAP_PX / fit, others: sn.objects ? drag.others : null } : null;
      setDrag({ ...drag, go, ...stageDrag(drag, x, y, snap) });
    };
    const up = () => {
      const to = stageDrop(drag);
      setDrag(null);
      if (!sel) return;
      if (to.box) call(api.box, sel.path, ...to.box);
      else if (to.dx || to.dy) call(api.move, sel.path, to.dx, to.dy);
    };
    window.addEventListener("mousemove", move);
    window.addEventListener("mouseup", up, { once: true });
    return () => { window.removeEventListener("mousemove", move); window.removeEventListener("mouseup", up); };
  }, [drag]);
  const key = (e) => {
    if (!sel || !sel.movable) return;
    const step = e.shiftKey ? 10 : 1;
    const d = { ArrowLeft: [-step, 0], ArrowRight: [step, 0], ArrowUp: [0, -step], ArrowDown: [0, step] }[e.key];
    if (!d) return;
    e.preventDefault();
    call(api.move, sel.path, d[0], d[1]);
  };
  // the box slides onto a line; the drag itself keeps the exact place, which is what a drop sends
  const ease = (i) => ({ at: drag.at[i], pull: drag.at[i] - drag.raw[i], hit: drag.snapped[i], line: Math.round(drag.at[i] * 1e4) });
  const eased = useSnapEase(drag ? { x: ease(0), y: ease(1) } : null);
  const box = drag ? stageBox(drag, eased.x, eased.y) : sel && sel.box;
  const canSnap = (sn.grid || sn.objects) && !over;
  const step = canSnap && sn.grid ? sn.size * Math.max(1, Math.ceil(6 / (sn.size * fit))) : 0;
  const spot = canSnap && sn.handle !== "auto" && sel && sel.movable && box ? handleAt(sn.handle) : null;
  const css = (b) => `left:${(b[0] - ox) * fit}px;top:${(b[1] - oy) * fit}px;width:${b[2] * fit}px;height:${b[3] * fit}px`;
  return html`<div class="gsc-stage" ref=${wrap} tabindex=${over ? "-1" : "0"} onKeyDown=${over ? null : key}>
    <div class="gsc-canvas" style=${`width:${iw * fit}px;height:${ih * fit}px;${wipe.style}`} onMouseDown=${over ? null : pick}>
      ${g.img ? html`<img src=${mediaUrl(g.img)} draggable="false" style=${`width:${iw * fit}px;height:${ih * fit}px`} />` : null}
      ${g.screen && (ox < 0 || oy < 0 || iw + ox > g.screen[0] || ih + oy > g.screen[1])
        ? html`<div class="gsc-screen" style=${css([0, 0, g.screen[0], g.screen[1]])} ...${tip("The edge of the screen.")}></div>` : null}
      ${over ? html`<img class="wipe-before" src=${mediaUrl(g.orig_img)} draggable="false" />
        <${WipeCover} wipe=${wipe} right="Yours" />` : null}
      ${step || (drag && drag.guides.length) || spot ? html`<svg class="gsc-snap" viewBox=${`${ox} ${oy} ${iw} ${ih}`} preserveAspectRatio="none">
        ${step ? html`<defs><pattern id="gsc-grid" width=${step} height=${step} patternUnits="userSpaceOnUse">
            <path d=${`M ${step} 0 L 0 0 0 ${step}`} class="tree-grid-line" /></pattern></defs>
          <rect x=${ox} y=${oy} width=${iw} height=${ih} fill="url(#gsc-grid)" class="tree-grid" />` : null}
        ${((drag && drag.guides) || []).map((q, i) => (q.x != null
          ? html`<line key=${i} x1=${q.x} y1=${oy} x2=${q.x} y2=${oy + ih} class="tree-guide" />`
          : html`<line key=${i} x1=${ox} y1=${q.y} x2=${ox + iw} y2=${q.y} class="tree-guide" />`))}
        ${spot ? html`<circle cx=${box[0] + box[2] * spot[0]} cy=${box[1] + box[3] * spot[1]} r=${5 / fit} class="tree-snap-at" />` : null}
      </svg>` : null}
      ${box && !over ? html`<div class=${cx("gsc-sel", sel && sel.movable && "can")} style=${css(box)}
          onMouseDown=${start("move")}>
        ${sel && sel.resizable ? ["tl", "tr", "bl", "br"].map((h) => html`<span key=${h} class=${"gsc-h " + h}
          onMouseDown=${start(h)}></span>`) : null}
      </div>` : null}
      <${FanStage} fan=${g.fan} scene=${`${g.project || 0}|${g.rel || g.page}`} sel=${g.sel ? [g.sel] : []} off=${over}
        onPick=${(id) => call(api.select, id)} onFold=${() => call(api.fan, false)} />
    </div>
  </div>`;
}

// scrolls *list* until its picked row shows.  Only the list: scrollIntoView would move the page too,
// and with it the picture the row was picked in.
export function showPicked(list) {
  const on = list && list.querySelector(".gsc-item.on");
  if (!on) return;
  const a = list.getBoundingClientRect(), b = on.getBoundingClientRect();
  if (b.top < a.top) list.scrollTop += b.top - a.top;
  else if (b.bottom > a.bottom) list.scrollTop += b.bottom - a.bottom;
}

function ItemTree({ g }) {
  const box = useRef(null);
  useUndoMark(g.undo_mark, (keys) => byKeys(box.current, "data-item", keys));
  useEffect(() => { showPicked(box.current); }, [g.sel, g.rel]);
  return html`<div class="gsc-items" role="listbox" ref=${box} ...${tip(TIPS.items)}>
    ${(g.nodes || []).map((n) => html`<div key=${n.path} data-item=${n.path} role="option" aria-selected=${n.path === g.sel}
        class=${cx("gsc-item", n.path === g.sel && "on", !n.shown && "off")}
        style=${`padding-left:${6 + n.depth * 12}px`} onClick=${() => call("scenes.g_select", n.path)}>
      <span class="ellip">${n.name}</span><span class="muted small">${n.type}</span>
    </div>`)}
  </div>`;
}

export function Num({ label, value, onCommit, disabled, title }) {
  return html`<label class="gsc-num" ...${tip(title)}><span class="muted small">${label}</span>
    <${Field} sm type="number" value=${value == null ? "" : String(Math.round(value))} disabled=${disabled}
      onCommit=${(v) => { const n = Number(v); if (v !== "" && Number.isFinite(n) && n !== Math.round(value)) onCommit(n); }} />
  </label>`;
}

function Props({ g }) {
  const n = (g.nodes || []).find((x) => x.path === g.sel);
  if (!n) return html`<div class="muted small gsc-hint">Click an item in the picture or in the list to change it.</div>`;
  const b = n.box;
  const setBox = (i) => (v) => { const nb = b.slice(); nb[i] = v; call("scenes.g_box", n.path, ...nb); };
  return html`<div class="gsc-props">
    <div class="gsc-title"><b class="ellip">${n.name}</b><span class="muted small">${n.type}</span></div>
    ${n.fixed ? html`<${Note} kind="warn">${n.fixed}<//>` : null}
    ${!n.fixed && n.rotated ? html`<div class="muted small">It is turned, so it can be moved but not resized here.</div>` : null}
    ${b ? html`<div class="gsc-grid">
      <${Num} label="X" value=${b[0]} disabled=${!n.movable} onCommit=${setBox(0)} title=${TIPS.pos} />
      <${Num} label="Y" value=${b[1]} disabled=${!n.movable} onCommit=${setBox(1)} title=${TIPS.pos} />
      <${Num} label="Width" value=${b[2]} disabled=${!n.resizable} onCommit=${setBox(2)} title=${TIPS.size} />
      <${Num} label="Height" value=${b[3]} disabled=${!n.resizable} onCommit=${setBox(3)} title=${TIPS.size} />
    </div>` : html`<div class="muted small">It draws nothing itself. Moving it moves everything inside it.</div>`}
    ${!b && n.movable && n.type !== "Control" ? html`<div class="gsc-nudge">
      ${[["←", -10, 0], ["→", 10, 0], ["↑", 0, -10], ["↓", 0, 10]].map(([t, dx, dy]) => html`<${Button} size="sm" key=${t}
        title="Moves it 10 pixels." onClick=${() => call("scenes.g_move", n.path, dx, dy)}>${t}<//>`)}
    </div>` : null}
    ${n.colour ? html`<label class="gsc-row" ...${tip(TIPS.colour)}><span>Color</span>
      <input type="color" value=${n.colour} onChange=${(e) => call("scenes.g_colour", n.path, e.target.value)} /></label>
      ${n.colour_shared > 1 ? html`<div class="muted small">This color is shared by ${n.colour_shared} lines of text in this scene; they all change.</div>` : null}` : null}
    <label class="gsc-row" ...${tip(TIPS.tint)}><span>Tint</span>
      <input type="color" value=${n.tint} onChange=${(e) => call("scenes.g_tint", n.path, e.target.value)} />
      ${n.tint !== "#ffffff" ? html`<${Button} size="sm" kind="ghost" title="Takes the tint off."
        onClick=${() => call("scenes.g_tint", n.path, "#ffffff", 1)}>Clear<//>` : null}</label>
    <${Check} checked=${n.visible} label="Shown" title=${TIPS.shown} onChange=${(v) => call("scenes.g_visible", n.path, v)} />
    ${n.picture ? html`<div class="muted small ellip" ...${tip(n.picture)}>Shows ${n.picture}</div>` : null}
    ${n.text ? html`<div class="muted small ellip" title=${n.text}>Text: ${n.text}</div>` : null}
  </div>`;
}

export function GodotActions({ g }) {
  if (!g || !g.on) return null;
  return html`<div class="row gsc-actions">
    <${Button} size="sm" icon="undo" disabled=${!g.undo} title=${TIPS.undo} onClick=${() => call("scenes.g_undo")}>Undo<//>
    <${Button} size="sm" kind="ghost" disabled=${!g.changed} title=${TIPS.revert} onClick=${() => call("scenes.g_revert")}>Revert scene<//>
  </div>`;
}

export function GodotScenesPage({ g, empty, mfr }) {
  const [wipe, setWipe] = useStageWipe("scenes.g_wipe");
  if (empty === "no_godot") {
    return html`<${Empty} title="No Godot project in this folder" icon="folder">
      This tab edits the scenes of games made with Godot. Tick Godot project on the Extract tab and extract again, and the
      game's scenes show here. ${mfr === "spooky" ? "On Spooky, that is Looney Tunes. Spooky's other games are made with Unity, and their scenes can't be changed here." : ""}<//>`;
  }
  if (!g || !g.on) return null;
  const projects = g.projects || [];
  return html`<div class="gsc">
    ${projects.length > 1 ? html`<div class="row gsc-proj"><span class="muted small">Program</span>
      <${Select} sm value=${String(g.project)} options=${projects.map((p, i) => ({ value: String(i), label: p || "Main program" }))}
        onChange=${(v) => call("scenes.g_project", Number(v))} /></div>` : null}
    ${g.error ? html`<${Note} kind="warn">${g.error}<//>` : null}
    <div class="gsc-body">
      <${SceneList} g=${g} />
      <div class="gsc-mid">
        <${StageHead} g=${g} path=${g.rel} wipe=${wipe} onWipe=${setWipe} />
        <${Stage} g=${g} wiping=${wipe} />
        <div class="muted small">Scripts move some items when the game runs, so a few may sit elsewhere on the machine.</div>
      </div>
      <div class="gsc-side"><${Props} g=${g} /><${ItemTree} g=${g} /></div>
    </div>
  </div>`;
}

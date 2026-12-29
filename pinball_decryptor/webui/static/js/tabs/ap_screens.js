// The Scenes tab for American Pinball (PAD-2160): the loading screen's bar and the text styles, and for
// Hot Wheels, Tank and BBQ the screens apiav draws from their screen files.
// Python: webui/ap_screens.py (state under scenes.ap), core/ap_screens.py (the asset list files),
// core/ap_defs.py (the screen files).

import { html, useEffect, useRef, Button, Field, Select, Note, Empty, call, mediaUrl, tip, cx } from "../core/ui.js";
import { Stage, StageHead, useStageWipe, Num, showPicked } from "./godot_scenes.js";
import { byKeys, useUndoMark } from "../core/undomark.js";

export const AP_INTRO = "The game's loading screen and the styles its text is drawn in. Drag the loading bar to move or resize it, or pick new colors. Each change is saved at once, and Write puts it in the game.";
export const AP_DEFS_INTRO = "The game's screens. Pick one, then drag what it shows to move or resize it, or pick new colors. Each change is saved at once, and Write puts it in the game.";

const API = { select: "scenes.a_select", move: "scenes.a_move", box: "scenes.a_box", fan: "scenes.a_fan" };

const TIPS = {
  undo: "Takes back the last change.",
  revert: "Puts the loading screen and text styles back as they came off the card. Undo brings your changes back.",
  pos: "Where the bar's top-left corner sits, in screen pixels.",
  size: "The bar's width and height, in screen pixels.",
  border: "The color of the line around the bar.",
  fill: "The color the bar fills with as the game loads.",
  sfill: "The color inside the letters.",
  sline: "The color of the outline around the letters.",
  swidth: "How thick the outline is, in pixels. 0 draws no outline.",
  drevert: "Puts the screens back as they came off the card. Undo brings your changes back.",
  dfile: "The screen file to show. Each file holds one or more of the game's screens.",
  dpos: "Where its top-left corner sits, in screen pixels.",
  dsize: "Its width and height, in screen pixels.",
  items: "Everything this screen draws, top to bottom in drawing order. Click one to change it.",
  dcol: { text: "The color of the letters.", fill: "The color it is filled with.", border: "The color of the line around it." },
};

const COLOUR_LABEL = { text: "Letters", fill: "Fill", border: "Outline" };

function DefsList({ a }) {
  return html`<div class="gsc-list">
    <${Select} sm value=${a.file} title=${TIPS.dfile}
      options=${(a.files || []).map((f) => ({ value: f, label: f.split("/").pop() }))}
      onChange=${(v) => call("scenes.a_file", v)} />
    <div class="gsc-scenes" role="listbox">
    ${(a.pages || []).map((p) => html`<div key=${p.id} role="option" aria-selected=${p.id === a.page}
        class=${cx("gsc-scene", p.id === a.page && "on")} onClick=${() => call("scenes.a_page", p.id)}>
      <span class="ellip">${p.label}</span></div>`)}
  </div></div>`;
}

function DefsItems({ a }) {
  const box = useRef(null);
  useUndoMark(a.undo_mark, (keys) => byKeys(box.current, "data-item", keys));
  useEffect(() => { showPicked(box.current); }, [a.sel, a.page]);
  return html`<div class="gsc-items" role="listbox" ref=${box} ...${tip(TIPS.items)}>
    ${(a.nodes || []).map((n) => html`<div key=${n.path} data-item=${n.path} role="option" aria-selected=${n.path === a.sel}
        class=${cx("gsc-item", n.path === a.sel && "on")}
        style=${`padding-left:${6 + n.depth * 12}px`} onClick=${() => call("scenes.a_select", n.path)}>
      <span class="ellip">${n.name}</span><span class="muted small">${n.type}</span>
    </div>`)}
  </div>`;
}

function DefsProps({ a }) {
  const n = (a.nodes || []).find((x) => x.path === a.sel);
  if (!n) return html`<div class="muted small gsc-hint">Click something in the picture or in the list to change it.</div>`;
  const b = n.box;
  const setBox = (i) => (v) => { const nb = b.slice(); nb[i] = v; call("scenes.a_box", n.path, ...nb); };
  return html`<div class="gsc-props">
    <div class="gsc-title"><b class="ellip">${n.name}</b><span class="muted small">${n.type}</span></div>
    ${n.fixed ? html`<${Note} kind="warn">${n.fixed}<//>` : null}
    <div class="gsc-grid">
      <${Num} label="X" value=${b[0]} disabled=${!n.movable} onCommit=${setBox(0)} title=${TIPS.dpos} />
      <${Num} label="Y" value=${b[1]} disabled=${!n.movable} onCommit=${setBox(1)} title=${TIPS.dpos} />
      <${Num} label="Width" value=${b[2]} disabled=${!n.resizable} onCommit=${setBox(2)} title=${TIPS.dsize} />
      <${Num} label="Height" value=${b[3]} disabled=${!n.resizable} onCommit=${setBox(3)} title=${TIPS.dsize} />
    </div>
    ${Object.entries(n.colours || {}).map(([k, v]) => html`<label key=${k} class="gsc-row" ...${tip(TIPS.dcol[k])}>
      <span>${COLOUR_LABEL[k]}</span>
      <input type="color" value=${v} onChange=${(e) => call("scenes.a_icolour", n.path, k, e.target.value)} /></label>`)}
    ${n.picture ? html`<div class="muted small ellip" ...${tip(n.picture)}>Shows ${n.picture}</div>` : null}
    ${n.text ? html`<div class="muted small ellip" title=${n.text}>Text: ${n.text}</div>` : null}
  </div>`;
}

function DefsPage({ a, wipe, setWipe }) {
  return html`<div class="gsc">
    ${a.error ? html`<${Note} kind="warn">${a.error}<//>` : null}
    ${(a.broken || []).length ? html`<${Note} kind="warn">These screen files can't be read, so their screens are not listed: ${a.broken.join("; ")}<//>` : null}
    <div class="gsc-body">
      <${DefsList} a=${a} />
      <div class="gsc-mid">
        <${StageHead} g=${a} api=${API} path=${a.file || ""} wipe=${wipe} onWipe=${setWipe} />
        ${a.img ? html`<${Stage} g=${a} api=${API} wiping=${wipe} />` : null}
        <div class="muted small">The game switches parts of a screen on and off as it plays, so on the machine some of these show at different times. Videos show their first picture.</div>
      </div>
      <div class="gsc-side"><${DefsProps} a=${a} /><${DefsItems} a=${a} /></div>
    </div>
  </div>`;
}

function Pages({ a }) {
  return html`<div class="gsc-list"><div class="gsc-scenes" role="listbox">
    ${(a.pages || []).map((p) => html`<div key=${p.id} role="option" aria-selected=${p.id === a.page}
        class=${cx("gsc-scene", p.id === a.page && "on")} onClick=${() => call("scenes.a_page", p.id)}>
      <span class="ellip">${p.label}</span></div>`)}
  </div></div>`;
}

function BarProps({ a }) {
  const n = (a.nodes || [])[0];
  if (!n) return null;
  if (a.sel !== n.path) {
    return html`<div class="muted small gsc-hint">Click the loading bar to move, resize or recolor it.</div>`;
  }
  const b = n.box;
  const setBox = (i) => (v) => { const nb = b.slice(); nb[i] = v; call("scenes.a_box", n.path, ...nb); };
  return html`<div class="gsc-props">
    <div class="gsc-title"><b class="ellip">${n.name}</b></div>
    ${a.pinned ? html`<${Note} kind="warn">This game always draws its loading bar at the same height and fills it to the same length. You can move it sideways and change its height and colors.<//>` : null}
    <div class="gsc-grid">
      <${Num} label="X" value=${b[0]} onCommit=${setBox(0)} title=${TIPS.pos} />
      <${Num} label="Y" value=${b[1]} disabled=${a.pinned} onCommit=${setBox(1)} title=${TIPS.pos} />
      <${Num} label="Width" value=${b[2]} disabled=${a.pinned} onCommit=${setBox(2)} title=${TIPS.size} />
      <${Num} label="Height" value=${b[3]} onCommit=${setBox(3)} title=${TIPS.size} />
    </div>
    <label class="gsc-row" ...${tip(TIPS.border)}><span>Outline</span>
      <input type="color" value=${n.border} onChange=${(e) => call("scenes.a_colour", "border", e.target.value)} /></label>
    <label class="gsc-row" ...${tip(TIPS.fill)}><span>Fill</span>
      <input type="color" value=${n.fill} onChange=${(e) => call("scenes.a_colour", "fill", e.target.value)} /></label>
  </div>`;
}

function Styles({ a }) {
  return html`<div class="aps-styles">
    ${(a.styles || []).map((s) => html`<div class="aps-style" key=${s.key}>
      <div class="aps-sample">${s.img ? html`<img src=${mediaUrl(s.img)} alt=${s.key} />` : null}</div>
      <div class="aps-ctl">
        <b class="ellip">${s.key}</b>
        <label class="gsc-row" ...${tip(TIPS.sfill)}><span>Fill</span>
          <input type="color" value=${s.fill} onChange=${(e) => call("scenes.a_style", s.key, "interior_color", e.target.value)} /></label>
        <label class="gsc-row" ...${tip(TIPS.sline)}><span>Outline</span>
          <input type="color" value=${s.line} onChange=${(e) => call("scenes.a_style", s.key, "line_color", e.target.value)} /></label>
        <label class="gsc-num" ...${tip(TIPS.swidth)}><span class="muted small">Outline width</span>
          <${Field} sm type="number" value=${String(s.width)}
            onCommit=${(v) => { const n = Number(v); if (v !== "" && Number.isFinite(n) && n !== s.width) call("scenes.a_style", s.key, "line_width", n); }} /></label>
      </div>
    </div>`)}
  </div>`;
}

export function ApActions({ a }) {
  if (!a || !a.on) return null;
  return html`<div class="row gsc-actions">
    <${Button} size="sm" icon="undo" disabled=${!a.undo} title=${TIPS.undo} onClick=${() => call("scenes.a_undo")}>Undo<//>
    <${Button} size="sm" kind="ghost" disabled=${!a.changed} title=${a.defs ? TIPS.drevert : TIPS.revert} onClick=${() => call("scenes.a_revert")}>Revert all<//>
  </div>`;
}

export function ApScreensPage({ a, empty }) {
  const [wipe, setWipe] = useStageWipe("scenes.a_wipe");
  if (empty === "apiav") {
    return html`<${Empty} title="This game's screen files can't be found" icon="folder">
      Hot Wheels, Galactic Tank Force and BBQ keep their screens in the game's assets/defs folder. Extract the game again
      on the Extract tab, and its screens show here.<//>`;
  }
  if (empty === "no_ap") {
    return html`<${Empty} title="No game files in this folder" icon="folder">
      Extract an American Pinball game on the Extract tab, and its loading screen and text styles show here.<//>`;
  }
  if (!a || !a.on) return null;
  if (a.defs) return html`<${DefsPage} a=${a} wipe=${wipe} setWipe=${setWipe} />`;
  return html`<div class="gsc">
    ${a.error ? html`<${Note} kind="warn">${a.error}<//>` : null}
    <div class="gsc-body">
      <${Pages} a=${a} />
      <div class="gsc-mid">
        ${a.page === "loading" ? html`<${StageHead} g=${a} api=${API} path=${a.file || ""} wipe=${wipe} onWipe=${setWipe} />`
          : html`<div class="muted small gsc-path">${a.file || ""}</div>`}
        ${a.page === "loading" ? html`<${Stage} g=${a} api=${API} wiping=${wipe} />
          <div class="muted small">Shown about a third of the way through loading.</div>`
          : html`<${Styles} a=${a} />`}
      </div>
      ${a.page === "loading" ? html`<div class="gsc-side"><${BarProps} a=${a} /></div>` : null}
    </div>
  </div>`;
}

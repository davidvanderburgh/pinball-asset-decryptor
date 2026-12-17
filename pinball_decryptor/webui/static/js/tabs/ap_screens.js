// The Scenes tab for American Pinball (PAD-2160): the loading screen's bar and the text styles.
// Python: webui/ap_screens.py (state under scenes.ap), core/ap_screens.py (the asset list files).

import { html, Button, Field, Note, Empty, call, mediaUrl, tip, cx } from "../core/ui.js";
import { Stage, Num } from "./godot_scenes.js";

export const AP_INTRO = "The game's loading screen and the styles its text is drawn in. Drag the loading bar to move or resize it, or pick new colors. Each change is saved at once, and Write puts it in the game.";

const API = { select: "scenes.a_select", move: "scenes.a_move", box: "scenes.a_box" };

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
};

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
    <${Button} size="sm" kind="ghost" disabled=${!a.changed} title=${TIPS.revert} onClick=${() => call("scenes.a_revert")}>Revert all<//>
  </div>`;
}

export function ApScreensPage({ a, empty }) {
  if (empty === "apiav") {
    return html`<${Empty} title="This game's screens can't be changed here yet" icon="folder">
      Hot Wheels, Galactic Tank Force and BBQ draw their screens with American Pinball's own video player, from its
      screen files. This tab can't edit those files yet.<//>`;
  }
  if (empty === "no_ap") {
    return html`<${Empty} title="No game files in this folder" icon="folder">
      Extract an American Pinball game on the Extract tab, and its loading screen and text styles show here.<//>`;
  }
  if (!a || !a.on) return null;
  return html`<div class="gsc">
    ${a.error ? html`<${Note} kind="warn">${a.error}<//>` : null}
    <div class="gsc-body">
      <${Pages} a=${a} />
      <div class="gsc-mid">
        <div class="muted small gsc-path">${a.file || ""}</div>
        ${a.page === "loading" ? html`<${Stage} g=${a} api=${API} />
          <div class="muted small">Shown about a third of the way through loading.</div>`
          : html`<${Styles} a=${a} />`}
      </div>
      ${a.page === "loading" ? html`<div class="gsc-side"><${BarProps} a=${a} /></div>` : null}
    </div>
  </div>`;
}

// Play options: Lamp colors (PAD-2609) - each color the game lights its inserts in, and the color this project shows it
// in, with the game's own playfield picture beside them. Stern's card is here, its state and actions the Modes service's
// (lampc_*); the other makers' options tab (titleopts.js, PAD-2635) puts LampColourRows in a card of its own.
import { html, useState, useEffect, Button, Check, Card, call, cx, tip } from "../core/ui.js";
import { css, LAMP_COLOURS, ownRemap } from "../core/lightfx.js";
import { FieldPicture, usePlayfield } from "./modes_lightshows.js";

// the picture's styles are the Modes tab's, and both options tabs show this card
for (const name of ["modes", "lamp_colours"]) {
  const href = `/static/css/tabs/${name}.css`;
  if (!document.querySelector(`link[href="${href}"]`)) {
    const l = document.createElement("link");
    l.rel = "stylesheet"; l.href = href;
    document.head.appendChild(l);
  }
}

const KEYS = Object.keys(LAMP_COLOURS);
const nameOf = (k) => k[0].toUpperCase() + k.slice(1);

/* the inserts that can change color take turns through the game's nine colors: which insert the game lights in which
   color is its rules' business, so this shows the colors, not a moment of play. `one`: all of them in that color */
function Picture({ slug, rpc, own, one }) {
  const pf = usePlayfield("lamp|" + slug, rpc);
  const [mine, setMine] = useState(true);
  if (!pf) return html`<div class="lampc-pf"><span class="small muted">Reading the playfield picture…</span></div>`;
  const rgb = (pf.inserts || []).filter((i) => i.full);
  if (!pf.art && !rgb.length) return html`<div class="lampc-pf lampc-none"><span class="hint">${pf.no_lights || pf.why}</span></div>`;
  const turn = new Map(rgb.map((i, n) => [i, KEYS[n % KEYS.length]]));
  const colourOf = (i) => {
    const k = turn.get(i);
    if (!k) return 0;
    const c = LAMP_COLOURS[one || k];
    return mine ? ownRemap(c, own) : c;
  };
  return html`<div class="lampc-pf">
    <div class="ls-look" role="group" aria-label="Which colors the picture shows">
      ${[[false, "Game's colors"], [true, "Your colors"]].map(([v, label]) => html`<button type="button" key=${label}
        class=${cx("ls-look-b", mine === v && "on")} aria-pressed=${mine === v} onClick=${() => setMine(v)}>${label}</button>`)}
    </div>
    <${FieldPicture} pf=${pf} cls="ls-gi-keep" label="The playfield with its inserts lit in these colors" colourOf=${colourOf} />
    <span class="hint">${one ? `Every insert that can change color, in the game's ${one}.`
      : "The inserts take turns through the nine colors here. In a game, the game picks which one each insert shows."}</span>
    ${pf.why ? html`<span class="hint">${pf.why}</span>` : null}
  </div>`;
}

// `map`: the colors changed ({red: "#rrggbb"}); `set(color, value or null)`, `reset()`: the tab's own calls
export function LampColourRows({ map, slug, rpc, set, reset }) {
  const kept = map || {};
  const [draft, setDraft] = useState({});              // a color being picked, before the picker is shut
  const [one, setOne] = useState("");
  const same = JSON.stringify(kept);
  useEffect(() => setDraft({}), [same]);
  const own = { ...kept, ...draft };
  return html`<div class="lampc">
      <div class="lampc-rows" onMouseLeave=${() => setOne("")}>
        ${KEYS.map((k) => html`<div class="lampc-row" key=${k} data-colour=${k} onMouseEnter=${() => setOne(k)}>
          <i class="lampc-dot" style=${{ background: css(LAMP_COLOURS[k]) }}></i>
          <span class="lampc-name">${nameOf(k)}</span>
          <span class="muted">shows as</span>
          <input type="color" value=${own[k] || css(LAMP_COLOURS[k])} aria-label=${nameOf(k) + " shows as"}
            ...${tip(`Picks the color shown wherever the game lights an insert ${k}.`)}
            onFocus=${() => setOne(k)} onBlur=${() => setOne("")}
            onInput=${(e) => { const v = e.target.value; setDraft((d) => ({ ...d, [k]: v })); }}
            onChange=${(e) => { setOne(""); set(k, e.target.value); }} />
          ${kept[k] ? html`<${Button} size="sm" kind="ghost" title=${`Goes back to the game's own ${k}.`} onClick=${() => set(k, null)}>Reset<//>` : html`<span></span>`}
        </div>`)}
        <div class="row"><${Button} size="sm" disabled=${!Object.keys(kept).length}
          title="Goes back to the game's own nine colors." onClick=${reset}>Reset all<//></div>
      </div>
      <${Picture} slug=${slug} rpc=${rpc} own=${own} one=${one} />
    </div>`;
}

export function LampColours({ s }) {
  return html`<${Card} cls=${cx("po-opt goto-lamp_colours", s.lampc_on && "lampc-wide")} title="Lamp colors">
    <p class="po-does">${s.lampc_tip}</p>
    <${Check} checked=${s.lampc_on} wrap label="Lamp colors" onChange=${(v) => call("modes.set_lamp_colours", v)} />
    ${s.lampc_note ? html`<span class=${cx("small", s.lampc_note_kind === "err" ? "err-ink" : "muted")}>${s.lampc_note}</span>` : null}
    ${s.lampc_on && s.lampc_note_kind !== "err" ? html`<${LampColourRows} map=${s.lampc_map} slug=${s.lampc_project}
      rpc="modes.lamp_playfield" set=${(k, v) => call("modes.set_lamp_colour", k, v)} reset=${() => call("modes.reset_lamp_colours")} />` : null}
  <//>`;
}

// Modes: the Playfield view of a blocks mode (PAD-612, from PAD-611's plan). The game's own playfield picture, read
// off the person's card (modes.blocks_playfield), with every insert the port places on it: lit in the color the
// mode lights it, its shot picked by a click. The picked shot's card holds its rules, the same blocks as the Blocks
// tab and edited in place; rules tied to no shot are listed beside it, so nothing of the mode is hidden here.
//
// It is a tab over the one program (modes_blocks.js useModeProgram): an edit here is a step of the mode's one
// history and is saved to the same blocks.json; the Blocks tab shows it when opened.
//
// PAD-614: it is also every view's shot picker: beside each shot's list in a block, a button opens the same picture
// and a click on an insert picks its shot (or, for a Light block, the light itself).

import { html, useEffect, useRef, useState, Button, Note, tip, cx, Twist, call, openMenu } from "../core/ui.js";
import { aimFor, pathTo } from "../core/shotpath.js";
import { still } from "../core/motion.js";
import { Script, useEd, pickers } from "./modes_blocks.js";
import { lights, names, usedShots, hatWords, countBlocks, isJjp } from "./modes_views.js";
import { WatchStrip } from "./modes_watch.js";   // PAD-2761

const WHENS = [["idle", "While it is not running"], ["running", "While it runs"], ["any", "Any time"]];
const PACE = { blink: "pf-blink", hurry: "pf-blink fast", pulse: "pf-pulse", chase: "pf-pulse" };
// how the mode lights it, on its card and in an insert's tip
const LIT_WORDS = { solid: "lit solid", blink: "lit blinking", pulse: "lit pulsing", chase: "lit chasing",
  hurry: "lit blinking faster", off: "held dark" };
const LIT_TIPS = { solid: "The mode lights it solid", blink: "The mode lights it blinking", pulse: "The mode lights it pulsing",
  chase: "The mode lights it chasing", picked: "Picked", hurry: "The mode lights it blinking faster", off: "The mode holds it dark" };
const PICK_SHOWN_MS = 1300;     // PAD-2564: the picker after a pick: the ball's roll and the light's first pulse (modes.css)
const TIP = {
  noArt: "The game's own playfield picture could not be read from the card, so the inserts are drawn on an outline.",
  shot: "Press to see what the mode does when this shot is made.",
  noLight: "This shot has no light of its own on the picture.",
  mark: "A shot, marked where its switch is",
  marked: "Marked where its switch is",
  add: "A new rule for this shot, at the end of the mode's rules: what it does when the shot is made.",
  lamp: "Not one of the game's shots: a Light block can light it by name, under The game's lights.",
  lampOff: "Not one of the game's shots, and not a light a block can light on this card.",
  lampJjp: "Not one of the game's shots. A Light block can light it by name.",
  picker: "Pick it on the playfield: the game's own picture, with the mode's lit shots on it.",
  pickerList: "Pick them on the playfield, with the picked ones lit.",
  pickerPlain: "Pick it on the playfield, with the mode's lit shots on it.",
  pickHint: "Press an insert to pick its shot.",
  pickList: "Press a shot to add it. Press it again to take it out.",
  pickLamp: "Press an insert to pick its shot, or a light that is no shot's to light it alone.",
};

const READING = (ch) => (isJjp(ch) ? "Reading the playfield…" : "Reading the playfield picture off the card…");

// The picture and its inserts, read once per mode while the page is open (the Playfield tab reads it again)
const fieldCache = new Map();
// PAD-2036: rpc, the call that reads it (a Pinball Brothers game's: its lamps' places, no picture)
export function loadPlayfield(slug, fresh = false, rpc = "modes.blocks_playfield") {
  const key = rpc + "|" + slug;
  // a maker's own is only places, quick to read, and two of its games can each have a mode of the same name
  if (fresh || rpc !== "modes.blocks_playfield" || !fieldCache.has(key)) {
    fieldCache.set(key, Promise.resolve(call(rpc)).then((r) => r || {}, () => ({})));
  }
  return fieldCache.get(key);
}
// PAD-2041: rpc, a Jersey Jack, Pinball Brothers or Spooky game's own (choices.playfield_rpc)
function usePlayfield(slug, fresh, rpc) {
  const [pf, setPf] = useState(null);
  useEffect(() => {
    let live = true;
    setPf(null);
    loadPlayfield(slug, fresh, rpc || undefined).then((r) => { if (live) setPf(r); });
    return () => { live = false; };
  }, [slug, rpc]);
  return pf;
}

function Swatch({ l }) {
  return html`<span class=${cx("pf-swatch", !l.color && "dark")} style=${l.color ? { background: l.color } : null}></span>`;
}

// A rule, shut to its one line (what sets it off, how many blocks) or open to its blocks
function RuleRow({ sc, si, n, ed, open, onToggle }) {
  const k = countBlocks(sc);
  return html`<div class=${cx("pf-rule", open && "open")}>
    <button type="button" class="pf-rule-h" data-watch-rule=${si} aria-expanded=${open ? "true" : "false"} onClick=${onToggle}>
      <span class="pf-rule-k"><${Twist} open=${open} /></span><span>${hatWords(sc.hat, ed.ch)}</span>
      <span class="small muted">${k === 1 ? "1 block" : `${k} blocks`}</span></button>
    ${open ? html`<${Script} s=${sc} si=${si} n=${n} ed=${ed} />` : null}
  </div>`;
}

// PAD-2564: the pick, shown on the picture: the ball rolls from the flipper to the shot's light, the light pulses, and
// the path stays. pick.n counts the picks made here, so the same shot picked again plays again; the one the view opened
// with (no n) is drawn at rest.
function PickedPath({ pf, pick, colorOf }) {
  const { lamps, to, from } = aimFor(pf, pick);
  if (!lamps.length) return null;
  const l = colorOf(to || lamps[0]);
  const d = from && to ? pathTo(from, to) : "";
  return html`<g key=${`${pick.kind}|${pick.name}|${pick.n || 0}`} class=${cx("pf-aim", d && "pf-shotpath", pick.n && "pf-play")}
      style=${l && l.color ? { color: l.color } : null} aria-hidden="true">
    ${d ? html`<path class="pf-path-edge" d=${d} pathLength="1" /><path class="pf-path" d=${d} pathLength="1" />
      <path class="pf-ball" d=${d} pathLength="1" />` : null}
    ${lamps.map((i) => html`<circle key=${`${i.name} ${i.x} ${i.y}`} class="pf-ring" cx=${i.x} cy=${i.y} r="8" />`)}
  </g>`;
}

// The picture and its inserts
function Field({ pf, lit, pick, onPick, used, cls }) {
  const ins = pf.inserts || [];
  const w = pf.w || Math.max(300, ...ins.map((i) => i.x + 24));
  const h = pf.h || Math.max(600, ...ins.map((i) => i.y + 40));
  const colorOf = (i) => lit.lamps[i.name] || i.shots.map((n) => lit.shots[n]).find(Boolean) || null;
  const sel = (i) => (pick.kind === "shot" ? i.shots.includes(pick.name) : i.name === pick.name);
  // a label under the first light of each shot the mode uses
  const labelled = new Set();
  const labels = [];
  ins.forEach((i) => i.shots.forEach((n) => {
    if (used.has(n) && !labelled.has(n)) { labelled.add(n); labels.push({ n, x: i.x, y: i.y + 17 }); }
  }));
  // PAD-2574: a long name by the edge is kept on the picture
  const side = (t) => (t.x < t.n.length * 3 ? { x: 4, "text-anchor": "start" }
    : t.x > w - t.n.length * 3 ? { x: w - 4, "text-anchor": "end" } : { x: t.x, "text-anchor": "middle" });
  return html`<svg class=${cx("pf-svg", !pf.art && "pf-none", cls)} viewBox=${`0 0 ${w} ${h}`} style=${{ aspectRatio: `${w} / ${h}` }}
      role="img" aria-label="The playfield">
    ${pf.art ? html`<image class="pf-art" href=${pf.art} x="0" y="0" width=${w} height=${h} />`
      : html`<rect class="pf-outline" x="3" y="3" width=${w - 6} height=${h - 6} rx="48" />`}
    <${PickedPath} pf=${pf} pick=${pick} colorOf=${colorOf} />
    ${ins.map((i) => {
      const l = colorOf(i);
      const words = [i.name, i.sw ? TIP.mark : i.shots.length ? "Shot: " + i.shots.join(", ") : "Not a shot's light",
        l ? LIT_TIPS[l.color ? l.pattern || "solid" : "off"] : ""].filter(Boolean);
      return html`<circle key=${`${i.name} ${i.x} ${i.y}`} class=${cx("pf-ins", i.sw && "sw", l && l.color && "lit", l && l.color && PACE[l.pattern], sel(i) && "sel")}
        cx=${i.x} cy=${i.y} r=${sel(i) ? 8 : 6} style=${l && l.color ? { fill: l.color, color: l.color } : null}
        onClick=${(e) => onPick(i, e)} ...${tip({ head: words[0], lines: words.slice(1) })} />`;
    })}
    ${labels.map((t) => html`<text key=${"t" + t.n} class=${cx("pf-label", pick.kind === "shot" && pick.name === t.n && "sel")} y=${t.y} ...${side(t)}>${t.n}</text>`)}
  </svg>`;
}

export function PlayfieldView({ c, pg }) {
  const ch = (c.blocks || {}).choices || {};
  const base = useEd(pg, ch);
  const { prog } = pg;
  const pf = usePlayfield(c.slug, true, ch.playfield_rpc || c.playfield_rpc);
  const [open, setOpen] = useState({});
  // PAD-2306: the open rules are kept by their place, so each follows its rule when one is copied, moved or taken out
  const follow = (to, more = {}) => setOpen((o) => ({ ...Object.fromEntries(Object.entries(o).map(([k, v]) => [to(Number(k)), v])), ...more }));
  const ed = {
    ...base,
    duplicateScript: (si) => { base.duplicateScript(si); follow((k) => (k > si ? k + 1 : k), { [si + 1]: true }); },
    moveScript: (si, dir) => { base.moveScript(si, dir); follow((k) => (k === si ? si + dir : k === si + dir ? si : k)); },
    removeScript: (si) => { base.removeScript(si); follow((k) => (k === si ? -1 : k > si ? k - 1 : k), { [-1]: false }); },
  };
  const shots = c.shots || ch.shots || [];          // PAD-2041: a maker's mode, its own shots (all switches in ch)
  const used = usedShots(prog);
  const [pick, setPicked] = useState(() => ({ kind: "shot", name: shots.find((n) => used.has(n)) || shots[0] || "" }));
  const setPick = (p) => setPicked((was) => ({ ...p, n: (was.n || 0) + 1 }));
  const lit = lights(prog);
  const scripts = prog.scripts || [];
  const toggle = (si) => setOpen((o) => ({ ...o, [si]: !o[si] }));
  const onInsert = (i) => {
    if (!i.shots.length) { setPick({ kind: "lamp", name: i.name }); return; }
    const k = pick.kind === "shot" ? i.shots.indexOf(pick.name) : -1;     // a light of several shots: each in turn
    setPick({ kind: "shot", name: i.shots[(k + 1) % i.shots.length] });
  };
  const placed = new Set((pf && pf.inserts || []).flatMap((i) => i.shots));
  const rows = (list) => list.map(([sc, si]) => html`<${RuleRow} key=${si} sc=${sc} si=${si} n=${scripts.length} ed=${ed}
    open=${!!open[si]} onToggle=${() => toggle(si)} />`);
  const all = scripts.map((sc, si) => [sc, si]);
  let card;
  if (pick.kind === "shot" && pick.name) {
    const own = all.filter(([sc]) => (sc.hat || {}).kind === "shot" && sc.hat.shot === pick.name);
    const others = all.filter(([sc]) => !((sc.hat || {}).kind === "shot" && sc.hat.shot === pick.name) && names(sc, pick.name));
    const l = lit.shots[pick.name];
    const its = (pf && pf.inserts || []).filter((i) => i.shots.includes(pick.name));
    const lamps = its.filter((i) => !i.sw).map((i) => i.name);
    card = html`<div class="pf-card">
      <div class="pf-card-hd row wrap">
        <span class="h3">${pick.name}</span>
        ${l ? html`<span class="row pf-litword"><${Swatch} l=${l} /><span class="small">${LIT_WORDS[l.color ? l.pattern || "solid" : "off"]}</span></span>`
          : html`<span class="small muted">not lit by this mode</span>`}
        <span class="sp"></span>
        <span class="small muted ellip">${lamps.length ? "Its lights: " + lamps.join(", ") : its.length ? TIP.marked : TIP.noLight}</span>
      </div>
      ${WHENS.map(([w, label]) => {
        const list = own.filter(([sc]) => (sc.hat.when || "any") === w);
        return html`<div class="pf-group" key=${w}>
          <div class="pf-group-h"><span>${label}</span><span class="sp"></span>
            <${Button} size="xs" kind="ghost" icon="plus" title=${TIP.add} onClick=${() => ed.addScript({ kind: "shot", shot: pick.name, when: w })}>Add a rule<//></div>
          ${list.length ? list.map(([sc, si]) => html`<${Script} key=${si} s=${sc} si=${si} n=${scripts.length} ed=${ed} />`)
            : html`<div class="small muted pf-empty">Nothing yet.</div>`}
        </div>`;
      })}
      ${others.length ? html`<div class="pf-group"><div class="pf-group-h">Other rules that name it</div>${rows(others)}</div>` : null}
    </div>`;
  } else if (pick.kind === "lamp") {
    const others = all.filter(([sc]) => names(sc, pick.name, true));
    const l = lit.lamps[pick.name];
    card = html`<div class="pf-card">
      <div class="pf-card-hd row wrap"><span class="h3">${pick.name}</span>
        ${l ? html`<span class="row pf-litword"><${Swatch} l=${l} /><span class="small">${LIT_WORDS[l.color ? l.pattern || "solid" : "off"]}</span></span>` : null}</div>
      <div class="small muted">${isJjp(ch) ? TIP.lampJjp : (ch.inserts || []).includes(pick.name) ? TIP.lamp : TIP.lampOff}</div>
      ${others.length ? html`<div class="pf-group"><div class="pf-group-h">Rules that light it</div>${rows(others)}</div>` : null}
    </div>`;
  }
  const free = all.filter(([sc]) => (sc.hat || {}).kind !== "shot");
  return html`<div class="pf-view" data-watch-root>
    <div class="pf-field">
      ${pf == null ? html`<div class="small muted pf-reading">${READING(ch)}</div>`
        : html`<${Field} pf=${pf} lit=${lit} pick=${pick} onPick=${onInsert} used=${used} />`}
      ${pf && pf.why ? html`<div class="small muted pf-why" ...${pf.plain ? {} : tip(TIP.noArt)}>${pf.why}</div>` : null}
    </div>
    <div class="pf-side">
      <${WatchStrip} pg=${pg} />
      <div class="pf-shots" role="list" aria-label="Shots">
        ${shots.map((n) => {
          const l = lit.shots[n];
          return html`<button type="button" role="listitem" key=${n} class=${cx("pf-shot", used.has(n) && "used", pick.kind === "shot" && pick.name === n && "on")}
            onClick=${() => setPick({ kind: "shot", name: n })} ...${tip(placed.has(n) || pf == null ? TIP.shot : TIP.noLight)}>
            ${l ? html`<${Swatch} l=${l} />` : null}${n}</button>`;
        })}
      </div>
      ${card}
      ${pf && !(pf.inserts || []).length ? html`<${Note}>The app has no places for this game's inserts, so the shots are picked from the list above.<//>` : null}
      <div class="pf-group">
        <div class="pf-group-h">Rules not tied to a shot</div>
        ${free.length ? rows(free) : html`<div class="small muted pf-empty">None.</div>`}
      </div>
    </div>
  </div>`;
}

// PAD-614: the Playfield as a shot picker, beside a shot's list in any view's blocks. `lamps`: the prefix a light
// that is no shot's is picked with (a Light block's), else only shots are picked.
export function PickOnField({ value, ed, lamps, onPick }) {
  const shut = useRef(0);               // PAD-2564: the wait while a pick's ball rolls
  const { at, setAt, box, btn, close, toggle } = usePop(() => clearTimeout(shut.current));
  useEffect(() => () => clearTimeout(shut.current), []);
  // the pick counts at once; the picture stays up just long enough to show it
  const choose = (v) => {
    onPick(v);
    if (still()) { close(); return; }
    clearTimeout(shut.current);
    shut.current = setTimeout(close, PICK_SHOWN_MS);
    setAt((a) => a && { ...a, n: (a.n || 0) + 1 });
  };
  if (isJjp(ed.ch) && !ed.ch.field_shots) return null;        // PAD-2574: another maker's game with no shot placed
  const picked = lamps && String(value || "").startsWith(lamps) ? { kind: "lamp", name: value.slice(lamps.length) }
    : { kind: "shot", name: value || "" };
  return html`<button type="button" ref=${btn} class=${cx("pf-pickbtn", at && "on")} aria-label="Pick it on the playfield"
      ...${tip(isJjp(ed.ch) ? TIP.pickerPlain : TIP.picker)} onClick=${toggle}>◎</button>
    ${at ? html`<${FieldPop} at=${at} box=${box} ed=${ed} lamps=${lamps} pick=${{ ...picked, n: at && at.n }} onClose=${close} onChoose=${choose} />` : null}`;
}

// PAD-2593: the same picture beside a form's list of shots: the picked ones lit, and a press adds a shot or takes it out.
// It stays up, for a list is several presses. `shots`: the names the list takes; `rpc`: the call that reads the field.
export function PickShots({ value, shots, rpc, onPick }) {
  const { at, box, btn, close, toggle } = usePop();
  const [last, setLast] = useState({ name: "", n: 0 });
  const choose = (v) => {
    setLast({ name: value.includes(v) ? "" : v, n: last.n + 1 });
    onPick(v);
  };
  const ed = { ch: { kit: "jjp", shots, playfield_rpc: rpc }, slug: "" };
  return html`<button type="button" ref=${btn} class=${cx("pf-pickbtn", at && "on")} aria-label="Pick them on the playfield"
      ...${tip(TIP.pickerList)} onClick=${toggle}>◎</button>
    ${at ? html`<${FieldPop} at=${at} box=${box} ed=${ed} list=${value} pick=${{ kind: "shot", ...last }} onClose=${close} onChoose=${choose} />` : null}`;
}

// The picker's button and the picture over the page: shut by the button, a press outside it, or Escape
function usePop(onShut) {
  const [at, setAt] = useState(null);
  const box = useRef(null);
  const btn = useRef(null);
  const close = () => { if (onShut) onShut(); setAt(null); };
  useEffect(() => {
    if (!at) return undefined;
    const onDown = (e) => {
      if (box.current && !box.current.contains(e.target) && !(btn.current && btn.current.contains(e.target))
          && !e.target.closest(".menu")) close();
    };
    const onKey = (e) => { if (e.key === "Escape") { e.stopPropagation(); close(); } };
    window.addEventListener("mousedown", onDown, true);
    window.addEventListener("keydown", onKey, true);
    return () => { window.removeEventListener("mousedown", onDown, true); window.removeEventListener("keydown", onKey, true); };
  }, [at]);
  const toggle = (e) => {
    e.stopPropagation();
    if (at) { close(); return; }
    const r = e.currentTarget.getBoundingClientRect();
    const h = Math.min(620, window.innerHeight - 24);
    setAt({ left: Math.max(8, Math.min(r.left, window.innerWidth - 360)), top: Math.max(12, Math.min(r.bottom + 4, window.innerHeight - h - 12)), h });
  };
  return { at, setAt, box, btn, close, toggle };
}

// `list`: the shots a form's list has already, each lit; without one, the mode's program says what is lit
function FieldPop({ at, box, ed, lamps, list, pick, onClose, onChoose }) {
  const pf = usePlayfield(ed.slug, false, ed.ch.playfield_rpc);
  const lit = list ? { lamps: {}, shots: Object.fromEntries(list.map((n) => [n, { color: "var(--accent)", pattern: "picked" }])) } : lights(ed.prog);
  const used = list ? new Set(list) : usedShots(ed.prog);
  const onInsert = (i, e) => {
    const shots = i.shots.filter((n) => (ed.ch.shots || []).includes(n));
    const lamp = lamps && (ed.ch.inserts || (isJjp(ed.ch) && ed.ch.lamps) || []).includes(i.name);
    if (!shots.length) { if (lamp) onChoose(lamps + i.name); return; }
    if (shots.length === 1 && !lamp) { onChoose(shots[0]); return; }
    openMenu(e.currentTarget, [{ header: i.name }, ...shots.map((n) => ({ label: list && list.includes(n) ? "✓ " + n : n, onClick: () => onChoose(n) })),
      ...(lamp ? [{ sep: true }, { label: `The light ${i.name} alone`, onClick: () => onChoose(lamps + i.name) }] : [])]);
  };
  return html`<div class="pf-pop" ref=${box} style=${{ left: at.left + "px", top: at.top + "px", height: at.h + "px" }}
      role="dialog" aria-label="Pick on the playfield" onClick=${(e) => e.stopPropagation()}>
    <div class="pf-pop-hd row"><span class="small muted grow">${list ? TIP.pickList : lamps ? TIP.pickLamp : TIP.pickHint}</span>
      <button type="button" class="bk-x pf-pop-x" aria-label="Close" onClick=${onClose}>×</button></div>
    ${pf == null ? html`<div class="small muted pf-reading">${READING(ed.ch)}</div>`
      : (pf.inserts || []).length ? html`<${Field} pf=${pf} lit=${lit} pick=${pick} onPick=${onInsert} used=${used} cls="pf-svg-pop" />`
      : html`<div class="small muted pf-reading">The app has no places for this game's inserts, so the shots are picked from the list.</div>`}
    ${pf && pf.why ? html`<div class="small muted pf-why">${pf.why}</div>` : null}
  </div>`;
}

pickers.shot = PickOnField;

// The game kinds in the video mode editor (PAD-1662): the phase picker, and each kind's page in the inspector.
//
// Both read the catalog Python serves (vmodes.kinds: core/video_mode/kinds.py), so a kind added there (PAD-1663's
// seven come in their own file) gets its card in the picker and its page here with no change to this file.
// Every change goes through the editor's own ed.edit(): checked, saved and one step of the undo history.

import { html, useLayoutEffect, useRef, useState, Button, Select, Icon, tip, cx } from "../core/ui.js";

const BTN_KEY = { left: "L", action: "A", right: "R" };
const BTN_WORD = { left: "Left flipper", right: "Right flipper", action: "Action" };
const NEEDS_VALUE = new Set(["survive_s", "score", "kills", "pickups", "misses", "hits", "accuracy"]);
const VALUE_UNIT = { survive_s: "s", accuracy: "%" };

// ---- small pictures for the picker's cards: plain strokes in the ink colour ----------------------------------
const ICON = {
  chase: "M3 15h18M5 15l2 3h10l2-3M9 15V11h5v4M2 20c2-1 4 1 6 0s4 1 6 0 4 1 6 0",
  thrust: "M5 14l9-4 6 2-6 2-9 4zM8 18l-2 3M12 16l-1 4M4 6h3M3 10h3",
  aim: "M12 3v5M12 16v5M3 12h5M16 12h5M12 7a5 5 0 1 0 0.01 0",
  boss: "M3 18h18l-2-5H5zM6 13V8h12v5M9 8V5h6v3M8.5 15.5h.01M12 15.5h.01M15.5 15.5h.01",
  defend: "M12 3l7 3v5c0 5-3 8-7 10-4-2-7-5-7-10V6zM2 12h3M19 12h3",
  catch: "M4 13h16l-2 7H6zM8 4l1 3M14 3l-1 4M18 6l-2 3",
  runner: "M3 20h18M7 20c1-6 4-9 7-9s5 3 6 9M9 9a2 2 0 1 0 .01 0",
  lander: "M12 4a4 4 0 0 1 4 4v3H8V8a4 4 0 0 1 4-4zM8 11l-3 6M16 11l3 6M3 20h6M15 20h6M11 14l1 3 1-3",
  route: "M12 21v-8M12 13L6 4M12 13l6-9M15 6l4-1-1 4",
  // PAD-1665: a "when" card leading to a "then" card
  custom: "M3 4h11v6H3zM10 14h11v6H10zM6 10v7h3M7.5 15.5L9 17l-1.5 1.5M6 7h5M13 17h5",
};
export function KindIcon({ kind, size = 22 }) {
  const d = ICON[kind] || "M5 5h14v14H5z";
  return html`<svg class="vme-kind-ic" width=${size} height=${size} viewBox="0 0 24 24" fill="none" stroke="currentColor"
    stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d=${d} /></svg>`;
}

// ---- the picker ----------------------------------------------------------------------------------------------
export function KindPicker({ cat, onPick, onClose }) {
  const [q, setQ] = useState("");
  const [at, setAt] = useState(null);       // null: whatever matches what was typed best
  const inRef = useRef(null);
  useLayoutEffect(() => { if (inRef.current) inRef.current.focus(); }, []);
  const played = new Set(cat.played || []);
  const words = q.toLowerCase().split(/\s+/).filter(Boolean);
  const all = Object.entries(cat.kinds || {}).filter(([k, v]) => words.every((w) => (k + " " + v.label + " " + v.blurb + " " + v.group).toLowerCase().includes(w)));
  const groups = (cat.groups || []).concat([...new Set(all.map(([, v]) => v.group))].filter((g) => !(cat.groups || []).includes(g)));
  const flat = [];
  for (const g of groups) for (const kv of all) if (kv[1].group === g) flat.push(kv);
  // what is picked before an arrow key says otherwise: the kind whose name starts with what was typed, then one
  // whose name holds it, then the first shown (a kind found only by its description never jumps the queue)
  const named = (test) => flat.findIndex(([k, v]) => words.length && words.every((w) => test((k + " " + v.label).toLowerCase(), w)));
  const best = Math.max(0, [named((n, w) => n.split(" ").some((x) => x.startsWith(w))), named((n, w) => n.includes(w))].find((i) => i >= 0) ?? 0);
  const cur = at == null ? best : Math.min(at, Math.max(0, flat.length - 1));
  const pick = (k) => { if (!played.has(k)) return; onClose(); onPick(k); };
  const cols = 3;
  return html`<div class="vme-scrim" onPointerDown=${(e) => { if (e.target === e.currentTarget) onClose(); }}>
    <div class="vme-palette vme-kinds" role="dialog" aria-label="Add a phase">
      <div class="vme-kinds-h">
        <div><b>Add a phase</b><div class="vme-hint">Pick a game kind. It opens ready to play, with placeholder art to replace.</div></div>
        <span class="sp"></span>
        <${Button} kind="ghost" size="sm" icon="x" title="Close (Escape)" onClick=${onClose} />
      </div>
      <input class="vme-pal-in" ref=${inRef} placeholder="Find a kind: chase, jump, land, boss…" value=${q} aria-label="Find a game kind"
        ...${tip({ head: "Find a game kind", lines: ["Type a few letters of what the player does", ["Arrows", "choose"], ["Enter", "add it"], ["Escape", "close"]] })}
        onInput=${(e) => { setQ(e.target.value); setAt(null); }}
        onKeyDown=${(e) => {
          const mv = { ArrowRight: 1, ArrowLeft: -1, ArrowDown: cols, ArrowUp: -cols }[e.key];
          if (mv) { e.preventDefault(); setAt(Math.max(0, Math.min(flat.length - 1, cur + mv))); }
          else if (e.key === "Enter") { e.preventDefault(); if (flat[cur]) pick(flat[cur][0]); }
          else if (e.key === "Escape") { e.preventDefault(); onClose(); }
          e.stopPropagation();
        }} />
      <div class="vme-kinds-b">
        ${groups.map((g) => {
          const list = flat.filter(([, v]) => v.group === g);
          if (!list.length) return null;
          return html`<div class="vme-kinds-g"><div class="vme-lab"><span>${g}</span></div>
            <div class="vme-kinds-grid">${list.map(([k, v]) => {
              const i = flat.findIndex((x) => x[0] === k), ok = played.has(k);
              return html`<button type="button" class=${cx("vme-kind-card", i === cur && "on")} data-kind=${k} disabled=${!ok}
                onClick=${() => pick(k)} onMouseEnter=${() => setAt(i)}
                ...${tip(ok ? { head: v.label, lines: [v.blurb] } : { head: v.label, lines: ["Not ready to play yet"] })}>
                <div class="vme-kind-top"><${KindIcon} kind=${k} /><span class="vme-kind-t">${v.label}</span></div>
                <div class="vme-kind-d">${v.blurb}</div>
                <div class="vme-kind-btns">${["left", "action", "right"].map((b) => (v.buttons || {})[b]
                  ? html`<span class="vme-kind-btn"><span class="kbd">${BTN_KEY[b]}</span>${v.buttons[b]}</span>` : null)}</div>
              </button>`;
            })}</div></div>`;
        })}
        ${flat.length ? null : html`<div class="vme-pal-none">No kind by that name</div>`}
      </div>
    </div>
  </div>`;
}

// ---- one setting --------------------------------------------------------------------------------------------
function choiceRow(label, help, value, options, onChange) {
  return html`<div class="vme-row" ...${tip({ head: label, lines: [help] })}><span class="vme-k">${label}</span>
    <${Select} sm value=${value == null ? "" : String(value)} options=${options} onChange=${onChange} /></div>`;
}

function numberOf(f, v, ui, onCommit) {
  const int = f.type === "int";
  return html`<${ui.Scrub} label=${f.label} unit=${f.unit || (f.type === "seconds" ? "s" : "")} value=${v == null ? 0 : v}
    step=${f.step || (int ? 1 : 0.1)} min=${f.min == null ? -1e9 : f.min} max=${f.max == null ? 1e9 : f.max} digits=${int ? 0 : 2}
    title=${f.help} onCommit=${(x) => onCommit(int ? Math.round(x) : x)} />`;
}

function fieldSpec(f) { return typeof f === "string" ? { name: f, type: f === "thing" ? "thing" : f === "aim" ? "choice" : "number" } : f; }

function ListOf({ f, value, ed, ui, set }) {
  const doc = ed.doc, list = Array.isArray(value) ? value : [];
  const fields = (f.fields || []).map(fieldSpec);
  const things = (doc.things || []).map((t) => ({ value: t.id, label: t.id }));
  const blank = () => {
    const last = list[list.length - 1];
    if (last) return Object.assign({}, last);
    const o = {};
    for (const x of fields) o[x.name] = x.type === "thing" ? (things[0] || {}).value : x.type === "button" ? "action"
      : x.name === "aim" ? "player" : x.name === "r" ? 30 : x.name === "w" ? 120 : x.name === "hits" ? 1 : x.name === "every_s" ? 3 : 0;
    return o;
  };
  const put = (i, k, v) => set(list.map((r, j) => (j === i ? Object.assign({}, r, { [k]: v }) : r)));
  return html`<div class="vme-list">
    ${list.map((r, i) => html`<div class="vme-list-item">
      <div class="vme-list-h"><span class="mono small">${i + 1}</span><span class="sp"></span>
        <button type="button" class="btn ghost icon xs" onClick=${() => set(list.filter((_, j) => j !== i))} ...${tip("Remove this one")}><${Icon} name="x" /></button></div>
      <div class="vme-two">${fields.map((x) => {
        if (x.type === "thing") return html`<${Select} title=${"Which thing this one is"} sm value=${r[x.name] || ""} options=${things} onChange=${(v) => put(i, x.name, v)} />`;
        if (x.type === "button") return html`<${Select} title=${"Which button it takes"} sm value=${r[x.name] || "action"} options=${Object.entries(BTN_WORD).map(([v, l]) => ({ value: v, label: l }))} onChange=${(v) => put(i, x.name, v)} />`;
        if (x.type === "choice" || x.name === "aim") {
          const ch = x.choices || [["player", "At the player"], ["straight", "Straight down"]];
          return html`<${Select} title=${"How this one behaves"} sm value=${r[x.name] || ch[0][0]} options=${ch.map(([v, l]) => ({ value: v, label: l }))} onChange=${(v) => put(i, x.name, v)} />`;
        }
        return html`<${ui.Scrub} title=${"Drag the label sideways to change it, or type a number"} label=${x.label || x.name.replace(/_s$/, "").replace(/_/g, " ")} unit=${/_s$/.test(x.name) ? "s" : ""}
          value=${r[x.name] == null ? 0 : r[x.name]} step=${/_s$/.test(x.name) ? 0.1 : 1} digits=${/_s$/.test(x.name) ? 2 : 0}
          onCommit=${(v) => put(i, x.name, v)} />`;
      })}</div>
    </div>`)}
    <${Button} size="sm" kind="ghost" icon="plus" onClick=${() => set(list.concat([blank()]))}>Add one<//>
  </div>`;
}

function Setting({ f, ph, ed, ui }) {
  const doc = ed.doc, s = ph.settings || {}, v = s[f.name] === undefined ? f.default : s[f.name];
  const label = f.label;
  const set = (x) => ed.edit("Change " + label.toLowerCase(), (d, p) => {
    p.settings = Object.assign({}, p.settings);
    if (x === null || x === undefined || x === "" || (Array.isArray(x) && !x.length && f.type !== "list")) delete p.settings[f.name];
    else p.settings[f.name] = x;
  });
  switch (f.type) {
  case "number": case "int": case "seconds":
    return numberOf(f, v, ui, set);
  case "choice": case "button":
    return choiceRow(label, f.help, v, (f.choices || []).map(([cv, cl]) => ({ value: cv, label: cl })), set);
  case "bool":
    return html`<label class="vme-row" ...${tip({ head: label, lines: [f.help] })}><span class="vme-k">${label}</span><input type="checkbox" checked=${!!v} onChange=${(e) => set(e.target.checked)} /></label>`;
  case "thing":
    return choiceRow(label, f.help, v, (doc.things || []).map((t) => ({ value: t.id, label: t.id + " · " + (t.team || "scenery").replace("_", " ") })), set);
  case "value":
    return choiceRow(label, f.help, v || "", [{ value: "", label: "None" }].concat((doc.values || []).filter((x) => (x.type || "meter") === "meter").map((x) => ({ value: x.id, label: x.id }))), set);
  case "music":
    return choiceRow(label, f.help, v || "", [{ value: "", label: "None" }].concat(((doc.assets || {}).sounds || []).filter((x) => x.role === "music").map((x) => ({ value: x.id, label: x.id }))), set);
  case "sides": case "buttons": {
    const list = Array.isArray(v) ? v : [];
    const opts = f.type === "sides" ? ["left", "right"] : ["left", "action", "right"];
    if (f.type === "buttons") {
      return html`<div class="vme-row"><span class="vme-k" ...${tip({ head: label, lines: [f.help] })}>${label}</span><div class="seg sm">
        ${opts.map((b) => html`<button type="button" class=${cx(list.includes(b) && "on")} aria-pressed=${list.includes(b)}
          onClick=${() => set(opts.filter((o) => (o === b ? !list.includes(b) : list.includes(o))))}>${BTN_KEY[b]}</button>`)}</div></div>`;
    }
    return html`<div class="vme-group sub"><div class="vme-lab"><span ...${tip({ head: label, lines: [f.help] })}>${label}</span>
        <span class="small muted">${list.length ? list.length + " forks" : "drawn at random"}</span></div>
      <div class="vme-sides">${list.map((x, i) => html`<button type="button" class="chip sm" title="Fork ${i + 1}: click to switch"
          onClick=${() => set(list.map((y, j) => (j === i ? (y === "left" ? "right" : "left") : y)))}>${i + 1} ${x === "left" ? "L" : "R"}</button>`)}
        <${Button} size="sm" kind="ghost" icon="plus" title="One more fork" onClick=${() => set(list.concat([list.length % 2 ? "right" : "left"]))} />
        ${list.length ? html`<${Button} size="sm" kind="ghost" icon="x" title="One fork fewer" onClick=${() => set(list.slice(0, -1))} />` : null}</div></div>`;
  }
  case "points": {
    const pts = Array.isArray(v) ? v : [];
    return html`<div class="vme-group sub"><div class="vme-lab"><span ...${tip({ head: label, lines: [f.help] })}>${label}</span>
        <span class="small muted">${pts.length} points</span></div>
      ${pts.map((pt, i) => html`<div class="vme-two">
        <${ui.Scrub} title=${"This point of the path, across the stage in pixels. Drag it on the stage instead, if you like"} label=${"X" + (i + 1)} unit="px" value=${pt[0]} min=${-200} max=${1560} digits=${0}
          onCommit=${(x) => set(pts.map((q, j) => (j === i ? [x, q[1]] : q)))} />
        <${ui.Scrub} title=${"This point of the path, down the stage in pixels"} label="Y" unit="px" value=${pt[1]} min=${-200} max=${968} digits=${0}
          onCommit=${(y) => set(pts.map((q, j) => (j === i ? [q[0], y] : q)))} /></div>`)}
      <div class="row" style="gap:6px">
        <${Button} size="sm" kind="ghost" icon="plus" onClick=${() => set(pts.concat([pts.length ? [pts[pts.length - 1][0] + 80, pts[pts.length - 1][1]] : [680, 384]]))}>Point<//>
        ${pts.length > 2 ? html`<${Button} size="sm" kind="ghost" icon="x" onClick=${() => set(pts.slice(0, -1))}>Last point<//>` : null}</div></div>`;
  }
  case "list":
    return html`<div class="vme-group sub"><div class="vme-lab"><span ...${tip({ head: label, lines: [f.help] })}>${label}</span>
        <span class="small muted">${Array.isArray(v) ? v.length : 0}</span></div>
      <${ListOf} f=${f} value=${v} ed=${ed} ui=${ui} set=${set} /></div>`;
  default:
    return null;
  }
}

// ---- the kind's page ------------------------------------------------------------------------------------------
export function KindPage({ ed, cat, ui }) {
  const ph = ed.phase(), k = cat && cat.kinds && cat.kinds[ph.kind];
  const [more, setMore] = useState(false);
  if (!k) return null;
  const nums = (f) => f.type === "number" || f.type === "int" || f.type === "seconds";
  const shown = (k.settings || []).filter((f) => !f.advanced || more);
  const extra = (k.settings || []).filter((f) => f.advanced).length;
  // numbers two to a row, everything else full width, in the catalog's order
  const rows = [];
  for (const f of shown) {
    const last = rows[rows.length - 1];
    if (nums(f) && last && last.nums && last.items.length < 2) last.items.push(f);
    else rows.push({ nums: nums(f), items: [f] });
  }
  return html`<${ui.Group} label=${k.label} extra=${html`<span class="vme-kind-pill"><${KindIcon} kind=${ph.kind} size=${14} /></span>`}>
    <div class="vme-hint">${k.blurb}</div>
    <div class="vme-kind-btns line">${["left", "action", "right"].map((b) => (k.buttons || {})[b]
      ? html`<span class="vme-kind-btn"><span class="kbd">${BTN_KEY[b]}</span>${k.buttons[b]}</span>` : null)}</div>
    ${rows.map((r) => (r.nums ? html`<div class="vme-two">${r.items.map((f) => html`<${Setting} f=${f} ph=${ph} ed=${ed} ui=${ui} />`)}</div>`
      : html`<${Setting} f=${r.items[0]} ph=${ph} ed=${ed} ui=${ui} />`))}
    ${extra ? html`<button type="button" class="btn ghost sm vme-more" onClick=${() => setMore(!more)} aria-expanded=${more}
        ...${tip(more ? "Show only the settings most often changed" : "The rest of this game kind's settings: the ones rarely changed")}>
      <${Icon} name=${more ? "up" : "down"} />${more ? "Fewer settings" : extra + " more settings"}</button>` : null}
  <//>`;
}

// ---- the difficulty curve -------------------------------------------------------------------------------------
// the engine's own easings (vm_ease), so the curve drawn is the speed the phase plays at
const EASE = { linear: (t) => t, in: (t) => t * t, out: (t) => 1 - (1 - t) * (1 - t),
               in_out: (t) => (t < 0.5 ? 2 * t * t : 1 - 2 * (1 - t) * (1 - t)) };

export function CurvePage({ ed, cat, ui }) {
  const ph = ed.phase(), r = ph.ramp || {};
  const from = r.speed_from == null ? 1 : r.speed_from, to = r.speed_to == null ? from : r.speed_to, curve = r.curve || "linear";
  const setRamp = (label, patch) => ed.edit(label, (d, p) => {
    const nr = Object.assign({ speed_from: from, speed_to: to }, p.ramp || {}, patch);
    if (nr.curve === "linear") delete nr.curve;
    if (nr.speed_from === 1 && nr.speed_to === 1 && !nr.curve) delete p.ramp; else p.ramp = nr;
  });
  const W = 220, H = 56, lo = Math.min(from, to, 1) * 0.9, hi = Math.max(from, to, 1) * 1.05;
  const y = (v) => H - 4 - ((v - lo) / (hi - lo || 1)) * (H - 8);
  const f = EASE[curve] || EASE.linear;
  let path = "";
  for (let i = 0; i <= 40; i++) { const t = i / 40; path += (i ? "L" : "M") + (4 + t * (W - 8)).toFixed(1) + " " + y(from + (to - from) * f(t)).toFixed(1); }
  const timed = (ph.length_s || 0) > 0;
  return html`<${ui.Group} label="Difficulty">
    <svg class="vme-curve" viewBox=${"0 0 " + W + " " + H} width="100%" height=${H} aria-label="How the speed changes over the phase">
      <line x1="4" x2=${W - 4} y1=${y(1)} y2=${y(1)} class="base" />
      <path d=${path} class="line" />
      <text x="4" y=${H - 2} class="lab">start</text><text x=${W - 4} y=${H - 2} class="lab end">end</text>
    </svg>
    <div class="vme-two">
      <${ui.Scrub} label="Start speed" unit="×" value=${from} step=${0.05} min=${0.15} max=${10} digits=${2}
        title="How fast the world goes when the phase starts (1 is as set)" onCommit=${(v) => setRamp("Change the start speed", { speed_from: v })} />
      <${ui.Scrub} label="End speed" unit="×" value=${to} step=${0.05} min=${0.15} max=${10} digits=${2}
        title="How fast it goes by the end of the phase" onCommit=${(v) => setRamp("Change the end speed", { speed_to: v })} />
    </div>
    ${choiceRow("Curve", "How the speed gets from the start's to the end's", curve, (cat.curves || []).map(([v, l]) => ({ value: v, label: l })), (v) => setRamp("Change the curve", { curve: v }))}
    ${timed ? null : html`<div class="vme-hint">The speed changes over the phase's length; give it a length to use the curve.</div>`}
    ${choiceRow("Layout", "Whether what arrives is drawn new each play or the same every time, so it can be learned",
      ph.layout || "per_play", [{ value: "per_play", label: "New every play" }, { value: "fixed", label: "The same every play" }],
      (v) => ed.edit("Change the layout", (d, p) => { if (v === "per_play") delete p.layout; else p.layout = v; }))}
  <//>`;
}

// ---- how it ends ----------------------------------------------------------------------------------------------
export function EndsPage({ ed, cat, ui }) {
  const ph = ed.phase(), ends = cat.ends || [];
  const opts = ends.map(([v, l]) => ({ value: v, label: l }));
  const side = (key, title, min) => {
    const list = ph[key] || [];
    const put = (label, next) => ed.edit(label, (d, p) => { p[key] = next; });
    return html`<div class="vme-group sub"><div class="vme-lab"><span>${title}</span></div>
      ${list.map((c, i) => html`<div class="vme-end">
        <${Select} title=${"What ends the phase this way. The first one that comes true ends it"} sm value=${c.when} options=${opts}
          onChange=${(v) => put("Change how it ends", list.map((x, j) => (j === i ? (NEEDS_VALUE.has(v) ? { when: v, value: x.value || (v === "survive_s" ? 20 : v === "accuracy" ? 50 : 10) } : { when: v }) : x)))} />
        ${NEEDS_VALUE.has(c.when) ? html`<${ui.Scrub} title=${"How many, how much or how long it takes"} label="" unit=${VALUE_UNIT[c.when] || ""} value=${c.value || 0} min=${0}
            max=${c.when === "accuracy" ? 100 : 1e8} step=${c.when === "survive_s" ? 1 : 1} digits=${0}
            onCommit=${(v) => put("Change how it ends", list.map((x, j) => (j === i ? Object.assign({}, x, { value: v }) : x)))} />` : html`<span></span>`}
        <button type="button" class="btn ghost icon xs" disabled=${list.length <= min} onClick=${() => put("Remove an ending", list.filter((_, j) => j !== i))}
          ...${tip(list.length <= min ? "A phase needs one way to win" : "Remove it")}><${Icon} name="x" /></button>
      </div>`)}
      ${list.length < 4 ? html`<${Button} size="sm" kind="ghost" icon="plus" title=${key === "win" ? "Another way to win this phase: the first to come true wins it" : "Another way to lose this phase: the first to come true loses it"} onClick=${() => put("Add an ending", list.concat([{ when: key === "win" ? "survive_s" : "health_gone", ...(key === "win" ? { value: 20 } : {}) }]))}>
        ${key === "win" ? "Win when…" : "Lose when…"}<//>` : null}
    </div>`;
  };
  return html`<${ui.Group} label="How it ends">
    <div class="vme-hint">Any one of these ends the phase. Wins are checked first.</div>
    ${side("win", "Won when", 1)}
    ${side("lose", "Lost when", 0)}
  <//>`;
}

// Rule cards in the video mode editor (PAD-1665): when this happens, then do that, for what a phase's game kind does
// not cover, and the mode's own numbers (meters, counters, timers) the cards read and change and the HUD can show.
//
// Both read the catalog Python serves (vmodes.kinds -> rules: core/video_mode/rules.py), so the wording is said once:
// each event and step is a sentence in the Blocks views' style ("When [basket] touches [apple]"), its pickers in
// place of its {fields}. Every change goes through the editor's own ed.edit(): checked, saved, one step of undo.

import { html, Button, Select, Icon, tip, cx } from "../core/ui.js";

for (const href of ["/static/css/tabs/vmodes_rules.css"]) {
  if (!document.querySelector(`link[href="${href}"]`)) {
    const l = document.createElement("link"); l.rel = "stylesheet"; l.href = href; document.head.appendChild(l);
  }
}

const BUTTONS = [{ value: "left", label: "the left flipper" }, { value: "right", label: "the right flipper" },
  { value: "action", label: "Action" }];
const DIRS = [{ value: "up", label: "over" }, { value: "down", label: "under" }];
const TYPES = [{ value: "counter", label: "Counter" }, { value: "meter", label: "Meter" }, { value: "timer", label: "Timer" }];
const TYPE_HELP = { counter: "A whole number, kept for the whole mode (caught, coins).",
  meter: "Fills and drains, from nothing to its most; starts again each phase.",
  timer: "Seconds that count down by themselves from the start; a card sets it to run it again." };
const MAX_CARDS = 64, MAX_THEN = 8;

const clone = (x) => JSON.parse(JSON.stringify(x));
const ids = (list) => (list || []).map((x) => ({ value: x.id, label: x.id.replace(/_/g, " ") }));
const word = (id) => (id ? String(id).replace(/_/g, " ") : "…");

// a new card of an event: what it needs, filled from the document where it can be
export function newCard(doc, event = "pressed") {
  const things = doc.things || [], values = doc.values || [];
  const w = { event };
  if (event === "touch") { w.a = (things.find((t) => t.team === "player") || things[0] || {}).id; w.b = (things.find((t) => t.id !== w.a) || {}).id; }
  if (event === "leaves_screen") w.a = (things.find((t) => t.team !== "player") || things[0] || {}).id;
  if (event === "value_crosses") { w.a = (values[0] || {}).id; w.dir = "up"; w.value = 10; }
  if (event === "timer_ends") w.a = (values.find((v) => v.type === "timer") || {}).id;
  if (["pressed", "held", "mashed", "released"].includes(event)) w.button = "action";
  if (event === "held") w.value = 0;
  if (event === "mashed") w.value = 5;
  for (const k of Object.keys(w)) if (w[k] === undefined) delete w[k];
  return { when: w, then: [{ do: "score", value: 100 }] };
}

export function newStep(doc, card, op) {
  const w = card.when || {}, things = doc.things || [], values = doc.values || [];
  const s = { do: op };
  const two = w.event === "touch";
  if (op === "spawn") { s.target = (things.find((t) => t.team !== "player") || things[0] || {}).id; s.at = two ? "b" : "xy"; if (!two) { s.x = 680; s.y = 384; } }
  if (op === "remove") s.on = two ? "b" : "all";
  if (op === "move") { s.on = two ? "a" : "all"; s.x = 10; s.y = 0; }
  if (op === "animate") s.on = two ? "a" : "all";
  if ((op === "remove" || op === "move" || op === "animate") && s.on === "all") s.target = (things[0] || {}).id;
  if (op === "animate") s.animation = (animsOf(doc, two ? w.a : s.target)[0] || {}).value;
  if (op === "change_value" || op === "set_value") { s.target = (values[0] || {}).id; s.value = op === "change_value" ? 1 : 0; }
  if (op === "sound") s.target = (((doc.assets || {}).sounds || [])[0] || {}).id;
  if (op === "go_to") s.target = ((doc.phases || [])[0] || {}).id;
  if (op === "score") s.value = 100;
  if (op === "add_health") s.value = -1;
  if (op === "shake") s.value = 8;
  if (op === "flash") s.colour = "#ffffff";
  for (const k of Object.keys(s)) if (s[k] === undefined) delete s[k];
  return s;
}

function animsOf(doc, thingId) {
  const t = (doc.things || []).find((x) => x.id === thingId);
  const p = t && ((doc.assets || {}).pictures || []).find((x) => x.id === t.picture);
  return ((p && p.animations) || []).map((a) => ({ value: a.id, label: a.id.replace(/_/g, " ") }));
}

// one sentence: the catalog's words, its {fields} as pickers
function Sentence({ words, pick }) {
  const parts = String(words).split(/(\{[a-z]+\})/);
  return html`<span class="vmr-say">${parts.map((p) => (/^\{[a-z]+\}$/.test(p) ? pick(p.slice(1, -1)) : p.trim() ? html`<span class="vmr-w">${p.trim()}</span>` : null))}</span>`;
}

function Num({ ui, value, unit = "", step = 1, min = -1e6, max = 1e6, digits = 0, onCommit, title }) {
  return html`<span class="vmr-num"><${ui.Scrub} label="" unit=${unit} value=${value == null ? 0 : value} step=${step} min=${min} max=${max}
    digits=${digits} title=${title} onCommit=${onCommit} /></span>`;
}

function WhenPickers({ ed, ui, c, set }) {
  const doc = ed.doc, w = c.when || {};
  const things = ids(doc.things), values = ids(doc.values), timers = ids((doc.values || []).filter((v) => v.type === "timer"));
  const put = (k) => (v) => set(Object.assign({}, w, { [k]: v }));
  return (f) => {
    if (f === "a" && (w.event === "touch" || w.event === "leaves_screen")) return html`<${Select} title=${"The thing this card watches"} sm value=${w.a || ""} options=${[{ value: "", label: "a thing…" }].concat(things)} onChange=${put("a")} />`;
    if (f === "b") return html`<${Select} title=${"The other thing: the card fires when the two touch"} sm value=${w.b || ""} options=${[{ value: "", label: "a thing…" }].concat(things)} onChange=${put("b")} />`;
    if (f === "a" && w.event === "timer_ends") return html`<${Select} title=${"The timer this card waits for. Timers are made under Numbers, below"} sm value=${w.a || ""} options=${[{ value: "", label: timers.length ? "a timer…" : "(add a timer first)" }].concat(timers)} onChange=${put("a")} />`;
    if (f === "a") return html`<${Select} title=${"The number this card watches. Numbers are made under Numbers, below"} sm value=${w.a || ""} options=${[{ value: "", label: values.length ? "a number…" : "(add a number first)" }].concat(values)} onChange=${put("a")} />`;
    if (f === "dir") return html`<${Select} title=${"Which way the number has to cross the mark: going over it, or coming under it"} sm value=${w.dir || "up"} options=${DIRS} onChange=${put("dir")} />`;
    if (f === "button") return html`<${Select} title=${"Which button the card waits for"} sm value=${w.button || "action"} options=${BUTTONS} onChange=${put("button")} />`;
    if (f === "value" && w.event === "held") return html`<span class="vmr-w">for</span><${Num} ui=${ui} value=${w.value || 0} unit="s" step=${0.1} min=${0} max=${600} digits=${2}
      title="0 s: every moment it is held (to move a thing). More: once a hold, when it has been held that long." onCommit=${put("value")} />`;
    if (f === "value" && w.event === "mashed") return html`<${Num} ui=${ui} value=${w.value || 5} min=${2} max=${99} onCommit=${(v) => put("value")(Math.round(v))} />`;
    if (f === "value") return html`<${Num} ui=${ui} value=${w.value || 0} step=${1} digits=${2} onCommit=${put("value")} />`;
    return null;
  };
}

function StepPickers({ ed, ui, c, s, set }) {
  const doc = ed.doc, w = c.when || {}, two = w.event === "touch";
  const things = ids(doc.things), values = ids(doc.values);
  const put = (k) => (v) => set(Object.assign({}, s, { [k]: v }));
  const onOpts = (two ? [{ value: "a", label: "the " + word(w.a) }, { value: "b", label: "the " + word(w.b) }] : [])
    .concat(w.event === "leaves_screen" && s.do !== "move" ? [{ value: "a", label: "the " + word(w.a) + " that left" }] : [])
    .concat([{ value: "all", label: "every…" }]);
  const atOpts = (two ? [{ value: "a", label: "on the " + word(w.a) }, { value: "b", label: "on the " + word(w.b) }] : [])
    .concat(w.event === "leaves_screen" ? [{ value: "a", label: "where it left" }] : []).concat([{ value: "xy", label: "at a place" }]);
  return (f) => {
    switch (f) {
      case "target":
        if (s.do === "sound") return html`<${Select} title=${"The sound to play. Sounds come in on the mode's page, under Sounds"} sm value=${s.target || ""} options=${[{ value: "", label: "a sound…" }].concat(ids((doc.assets || {}).sounds))} onChange=${put("target")} />`;
        if (s.do === "go_to") return html`<${Select} title=${"The phase to jump to"} sm value=${s.target || ""} options=${ids(doc.phases)} onChange=${put("target")} />`;
        if (s.do === "change_value" || s.do === "set_value") return html`<${Select} title=${"The number to change"} sm value=${s.target || ""} options=${[{ value: "", label: "a number…" }].concat(values)} onChange=${put("target")} />`;
        return html`<${Select} title=${"The thing this step is about"} sm value=${s.target || ""} options=${[{ value: "", label: "a thing…" }].concat(things)} onChange=${put("target")} />`;
      case "value":
        if (s.do === "shake") return html`<${Num} ui=${ui} value=${s.value == null ? 8 : s.value} unit="px" min=${0} max=${64} onCommit=${put("value")} />`;
        return html`<${Num} ui=${ui} value=${s.value || 0} step=${s.do === "change_value" || s.do === "set_value" ? 0.1 : 1}
          digits=${s.do === "change_value" || s.do === "set_value" ? 2 : 0} min=${-1e6} max=${1e6} onCommit=${put("value")} />`;
      case "on":
        return html`<${Select} title=${"Which thing the step is done to: the ones that set the card off, or every one of a kind"} sm value=${s.on || "a"} options=${onOpts} onChange=${(v) => set(Object.assign({}, s, { on: v }, v === "all" ? { target: s.target || (things[0] || {}).value } : {}))} />
          ${(s.on || "a") === "all" ? html`<${Select} title=${"Every thing of this kind"} sm value=${s.target || ""} options=${things} onChange=${put("target")} />` : null}`;
      case "at":
        return html`<${Select} title=${"Where it happens: at a point of the stage, or where the thing that set the card off is"} sm value=${s.at || "xy"} options=${atOpts} onChange=${put("at")} />
          ${(s.at || "xy") === "xy" ? html`<span class="vmr-grp"><span class="vmr-w">x</span><${Num} ui=${ui} value=${s.x == null ? 680 : s.x} min=${-2000} max=${4000} onCommit=${put("x")} />
            <span class="vmr-w">y</span><${Num} ui=${ui} value=${s.y == null ? 384 : s.y} min=${-2000} max=${4000} onCommit=${put("y")} /></span>` : null}`;
      case "count":
        return html`<${Num} ui=${ui} value=${s.count || 1} min=${1} max=${8} title="How many it spawns each time" onCommit=${(v) => put("count")(Math.round(v))} />`;
      case "spread":
        return html`<span class="vmr-grp"><span class="vmr-w">spread</span><${Num} ui=${ui} value=${s.spread || 0} unit="px" min=${0} max=${4096}
          title="A random spread across: each one lands up to this far left or right" onCommit=${put("spread")} /></span>`;
      case "x": return html`<${Num} ui=${ui} value=${s.x || 0} unit="px" min=${-500} max=${500} onCommit=${put("x")} />`;
      case "y": return html`<${Num} ui=${ui} value=${s.y || 0} unit="px" min=${-500} max=${500} onCommit=${put("y")} />`;
      case "animation": {
        const anims = animsOf(doc, (s.on || "a") === "all" ? s.target : (s.on === "b" ? w.b : w.a));
        return html`<${Select} title=${"Which of its picture's animations to play"} sm value=${s.animation || ""} options=${anims.length ? anims : [{ value: "", label: "(its picture has none)" }]} onChange=${put("animation")} />`;
      }
      case "colour":
        return html`<input type="color" ...${tip("The color to flash")} class="vme-colour" value=${(s.colour || "#ffffff").slice(0, 7)} onChange=${(e) => put("colour")(e.target.value)} />`;
      default: return null;
    }
  };
}

function Card({ ed, ui, cat, i, c, n, setCard, move, dup, remove }) {
  const evs = cat.events, acts = cat.actions;
  const ev = evs.find((e) => e.id === (c.when || {}).event) || evs[0];
  const then = c.then || [];
  const setWhen = (w) => setCard(Object.assign({}, c, { when: w }), "Change a card");
  const setThen = (list, l) => setCard(Object.assign({}, c, { then: list }), l || "Change a card");
  return html`<div class=${cx("vmr-card", c.off && "off")} data-card=${i}>
    <div class="vmr-head">
      <span class="vmr-n">${i + 1}</span>
      <span class="vmr-k">When</span>
      <span class="vmr-tools">
        <button type="button" class="btn ghost icon xs" disabled=${i === 0} onClick=${() => move(-1)} ...${tip("Move it up: cards run in order")}><${Icon} name="up" /></button>
        <button type="button" class="btn ghost icon xs" disabled=${i === n - 1} onClick=${() => move(1)} ...${tip("Move it down")}><${Icon} name="down" /></button>
        <button type="button" class="btn ghost icon xs" onClick=${dup} ...${tip("Make a copy of it")}><${Icon} name="copy" /></button>
        <button type="button" class=${cx("btn ghost icon xs", c.off && "on")} aria-pressed=${!!c.off}
          onClick=${() => setCard(Object.assign({}, c, { off: !c.off || undefined }), c.off ? "Turn a card on" : "Turn a card off")}
          ...${tip(c.off ? { head: "Turned off", lines: ["Kept, but it does nothing. Click to turn it on."] } : "Turn it off: keep it, but it does nothing")}><${Icon} name=${c.off ? "eye-off" : "eye"} /></button>
        <button type="button" class="btn ghost icon xs" onClick=${remove} ...${tip("Take the card out")}><${Icon} name="trash" /></button>
      </span>
    </div>
    <${Select} title=${"What sets this card off. A card reads: when this happens, do these steps, in order"} sm cls="vmr-ev" value=${ev.id} options=${evs.map((e) => ({ value: e.id, label: e.label }))}
      title=${{ head: "What the card waits for", lines: [ev.help] }}
      onChange=${(v) => setCard(Object.assign({}, newCard(ed.doc, v), { then: then }, c.off ? { off: true } : {}), "Change what a card waits for")} />
    ${/\{[a-z]+\}/.test(ev.words) ? html`<div class="vmr-when">
      <${Sentence} words=${ev.words.replace(/^When /, "")} pick=${WhenPickers({ ed, ui, c, set: setWhen })} />
    </div>` : null}
    <div class="vmr-then">
      ${then.map((s, j) => {
        const a = acts.find((x) => x.id === s.do) || acts[0];
        const setStep = (x) => setThen(then.map((y, k) => (k === j ? x : y)));
        return html`<div class="vmr-step" key=${j}>
          <span class="vmr-k">${j === 0 ? "Then" : "and"}</span>
          <${Select} title=${"What this step does"} sm cls="vmr-do" value=${a.id} options=${acts.map((x) => ({ value: x.id, label: x.label }))}
            onChange=${(v) => setThen(then.map((y, k) => (k === j ? newStep(ed.doc, c, v) : y)), "Change what a card does")} />
          <button type="button" class="btn ghost icon xs vmr-x" disabled=${then.length <= 1} onClick=${() => setThen(then.filter((_, k) => k !== j), "Take a step off a card")}
            ...${tip(then.length <= 1 ? "A card does one thing at least" : "Take this step off")}><${Icon} name="x" /></button>
          <div class="vmr-args" ...${tip(a.help ? { head: a.label, lines: [a.help] } : null)}>
            <${Sentence} words=${a.words} pick=${StepPickers({ ed, ui, c, s, set: setStep })} />
          </div>
        </div>`;
      })}
      ${then.length < MAX_THEN ? html`<${Button} size="sm" kind="ghost" icon="plus" onClick=${() => setThen(then.concat([newStep(ed.doc, c, "score")]), "Add a step to a card")}>And then…<//>` : null}
    </div>
  </div>`;
}

export function RulesPage({ ed, cat, ui }) {
  const rc = cat && cat.rules;
  if (!rc) return null;
  const ph = ed.phase(), list = ph.rules || [];
  const put = (label, next) => ed.edit(label, (d, p) => { if (next.length) p.rules = next; else delete p.rules; });
  // a change the check refused (the budget check's endless spawns among them) stays on show under the cards
  const why = (ed.status && ed.status.kind === "err" && ed.status.why) || [];
  const probs = why.filter((p) => /rules\[\d+\]|without end/.test(p));
  return html`<${ui.Group} label="Rule cards">
    <div class="vme-hint">${ph.kind === "custom" ? "This phase is only its things and these cards: when this happens, then do that." : "When this happens, then do that, beside what the game kind does."}</div>
    ${list.map((c, i) => html`<${Card} key=${i} ed=${ed} ui=${ui} cat=${rc} i=${i} c=${c} n=${list.length}
      setCard=${(x, label) => put(label, list.map((y, k) => (k === i ? x : y)))}
      move=${(d) => { const next = list.slice(); const [x] = next.splice(i, 1); next.splice(i + d, 0, x); put("Move a card", next); }}
      dup=${() => { const next = list.slice(); next.splice(i + 1, 0, clone(c)); put("Copy a card", next); }}
      remove=${() => put("Take a card out", list.filter((_, k) => k !== i))} />`)}
    ${probs.map((p) => html`<div class="vmr-prob"><${Icon} name="warn" /><span>${p.replace(/^.*?rules\[\d+\][^:]*: /, "")}</span></div>`)}
    ${list.length < MAX_CARDS ? html`<${Button} size="sm" kind="ghost" icon="plus" title="A rule of your own: when this happens, do these steps" onClick=${() => put("Add a card", list.concat([newCard(ed.doc)]))}>Add a card<//>` : null}
  <//>`;
}

// ---- the mode's own numbers --------------------------------------------------------------------------------
function hudOf(doc, id) { return (doc.hud || []).filter((h) => h.value === id && (h.part === "counter" || h.part === "meter")); }

export function newNumber(doc, type = "counter") {
  const taken = new Set([...(doc.things || []), ...(doc.values || []), ...(doc.phases || []), ...(doc.hud || [])].map((x) => x.id));
  let n = 1, id = type === "timer" ? "timer" : "number";
  while (taken.has(id)) id = (type === "timer" ? "timer_" : "number_") + ++n;
  return type === "timer" ? { id, type, start: 1, max: 60 } : type === "meter" ? { id, type, start: 0, max: 100 } : { id, type, start: 0, max: 9999 };
}

function rename(doc, from, to) {
  for (const ph of doc.phases || []) {
    for (const r of ph.rules || []) {
      if ((r.when || {}).a === from) r.when.a = to;
      for (const s of r.then || []) if (s.target === from && (s.do === "change_value" || s.do === "set_value")) s.target = to;
    }
    for (const k of ["win", "lose"]) for (const c of ph[k] || []) if (c.of === from) c.of = to;
    for (const [k, v] of Object.entries(ph.settings || {})) if (v === from) ph.settings[k] = to;
  }
  for (const h of doc.hud || []) if (h.value === from) h.value = to;
}

export function NumbersPage({ ed, ui }) {
  const doc = ed.doc, list = doc.values || [];
  const edit = (label, fn) => ed.edit(label, (d) => { d.values = d.values || []; fn(d); if (!d.values.length) delete d.values; });
  const showOnHud = (d, v, on) => {
    d.hud = (d.hud || []).filter((h) => !(h.value === v.id && (h.part === "counter" || h.part === "meter")));
    if (!on) return;
    const k = (d.hud || []).filter((h) => h.part === "counter" || h.part === "meter").length;
    d.hud.push(v.type === "meter" ? { id: v.id + "_hud", part: "meter", value: v.id, x: 28, y: 60 + 34 * k, w: 220, h: 16, colour: "#5ec8f2" }
      : { id: v.id + "_hud", part: "counter", value: v.id, x: 1332, y: 60 + 40 * k, font: (d.hud.find((h) => h.font) || {}).font, colour: "#f2c14e",
        text: v.id.replace(/_/g, " ").toUpperCase() + " {n}" });
    for (const h of d.hud) if (h.font === undefined) delete h.font;
  };
  return html`<${ui.Group} label="Numbers">
    <div class="vme-hint">The mode's own counters, meters and timers, for the cards to read and change.</div>
    ${list.map((v, i) => html`<div class="vmr-val" key=${v.id}>
      <span class="vmr-name"><${ui.TextIn} title=${"The number's name: rule cards and HUD parts know it by this"} value=${v.id} max=${40} onCommit=${(name) => {
        const id = String(name || "").toLowerCase().replace(/[^a-z0-9_]+/g, "_").replace(/^[^a-z]+/, "").slice(0, 40);
        if (!id || id === v.id || [...(doc.things || []), ...list, ...(doc.phases || [])].some((x) => x.id === id)) return;
        edit("Rename a number", (d) => { rename(d, v.id, id); d.values[i].id = id; for (const h of d.hud || []) if (h.id === v.id + "_hud") h.id = id + "_hud"; });
      }} /></span>
      <span ...${tip({ head: (TYPES.find((t) => t.value === (v.type || "meter")) || {}).label, lines: [TYPE_HELP[v.type || "meter"]] })}>
        <${Select} title=${"Counter: a whole number kept for the whole mode. Meter: fills and drains, and starts again each phase. Timer: seconds counting down by themselves"} sm value=${v.type || "meter"} options=${TYPES} onChange=${(t) => edit("Change a number's kind", (d) => {
          const nv = Object.assign(newNumber(d, t), { id: v.id });
          d.values[i] = nv;
          const shown = hudOf(d, v.id).length > 0;
          if (shown) showOnHud(d, nv, true);
        })} /></span>
      <${ui.Scrub} label="Start" unit=${v.type === "timer" ? "s" : ""} value=${v.start || 0} step=${v.type === "timer" ? 0.1 : 1} min=${0} max=${v.max == null ? 32767 : v.max}
        digits=${v.type === "timer" ? 2 : 0} title=${v.type === "timer" ? "Seconds it counts down from as the phase starts; 0: stopped until a card sets it" : "What it starts at"}
        onCommit=${(x) => edit("Change a number's start", (d) => { d.values[i].start = x; })} />
      <button type="button" class=${cx("btn ghost icon xs", hudOf(doc, v.id).length && "on")} aria-pressed=${hudOf(doc, v.id).length > 0}
        onClick=${() => edit(hudOf(doc, v.id).length ? "Take a number off the HUD" : "Show a number on the HUD", (d) => showOnHud(d, d.values[i], !hudOf(d, v.id).length))}
        ...${tip(hudOf(doc, v.id).length ? "On the HUD: click to take it off" : "Show it on the HUD")}><${Icon} name=${hudOf(doc, v.id).length ? "eye" : "eye-off"} /></button>
      <button type="button" class="btn ghost icon xs" onClick=${() => edit("Take a number out", (d) => { d.values.splice(i, 1); d.hud = (d.hud || []).filter((h) => h.value !== v.id); })}
        ...${tip("Take it out")}><${Icon} name="trash" /></button>
    </div>`)}
    ${list.length < 48 ? html`<div class="vmr-adds">
      ${TYPES.map((t) => html`<${Button} size="sm" kind="ghost" icon="plus" title=${{ head: "Add a " + t.label.toLowerCase(), lines: [TYPE_HELP[t.value]] }} onClick=${() => edit("Add a " + t.label.toLowerCase(), (d) => d.values.push(newNumber(d, t.value)))}>${t.label}<//>`)}
    </div>` : null}
  <//>`;
}

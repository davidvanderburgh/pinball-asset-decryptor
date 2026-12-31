// PAD-2711: blocks of the user's own ("My blocks") on the Blocks page: what a program and the project hold of them, making
// one out of a stack, and the window that asks for its name and inputs. core/my_blocks.py says what a definition and a
// call look like and what they do. modes_blocks.js draws them; it imports this file, so this one cannot import it back.
//
// A definition: {id, name, help, inputs: [{n, name, kind, value}], do, vars, timers, shows, menus}. The mode on the page
// carries those it uses in my_blocks; the project's list comes with the page's choices, mine = {page, blocks, uses}.

import { html, render, useState, Button, Field, Select, Check, Note, Modal } from "../core/ui.js";
import { stmtWords, condWords } from "./modes_views.js";

export const MAX_INPUTS = 4, MAX_N = 9, BLOCK_NAME_MAX = 40, HELP_MAX = 160, INPUT_MAX = 24;
export const KIND_WORDS = { num: "number", shot: "shot", sound: "sound" };
const clone = (x) => JSON.parse(JSON.stringify(x));
const REF = /^@in([1-9])$/;
export const refOf = (n) => "@in" + n;

// ------------------------------------------------------------------ what there is
// Every block of the user's own: the project's, each as the mode on the page has it where it carries it
export function defsOf(prog, mine) {
  const own = (prog && prog.my_blocks) || [];
  const lib = (mine && mine.blocks) || [];
  return [...lib.map((d) => own.find((x) => x.id === d.id) || d), ...own.filter((d) => !lib.some((x) => x.id === d.id))];
}
export const defOf = (prog, mine, id) => defsOf(prog, mine).find((d) => d.id === id) || null;

function eachCall(list, fn) {
  (list || []).forEach((b) => { if (b && b.op === "my") fn(b); if (b) { eachCall(b.then, fn); eachCall(b.else, fn); } });
}
const callsOf = (stacks) => { const ids = []; stacks.forEach((s) => eachCall(s, (b) => { if (!ids.includes(b.block)) ids.push(b.block); })); return ids; };
// The ids a program calls, those inside its own blocks too
export function usedIds(prog, mine) {
  const ids = callsOf((prog.scripts || []).map((s) => s.do));
  for (let i = 0; i < ids.length; i++) {
    const d = defOf(prog, mine, ids[i]);
    if (d) callsOf([d.do]).forEach((x) => { if (!ids.includes(x)) ids.push(x); });
  }
  return ids;
}

export function newBlockId(name, taken = []) {
  let stem = String(name || "").toLowerCase().replace(/[^a-z0-9]+/g, "_").replace(/^_+|_+$/g, "").slice(0, 32);
  if (!/^[a-z]/.test(stem)) stem = ("b_" + stem).replace(/_+$/, "");
  for (;;) {
    const id = stem + "_" + Math.floor(Math.random() * 65536).toString(16).padStart(4, "0");
    if (!taken.includes(id)) return id;
  }
}
export function freeBlockName(name, taken) {
  const have = taken.map((t) => String(t).toLowerCase());
  let out = name;
  for (let n = 2; have.includes(out.toLowerCase()); n++) out = `${name.slice(0, BLOCK_NAME_MAX - 4).trimEnd()} ${n}`;
  return out;
}
// An input's number is its own for good: the calls name it. A used one is taken again only when there is no other.
export function nextN(inputs) {
  const ns = (inputs || []).map((i) => i.n), top = Math.max(0, ...ns) + 1;
  return top <= MAX_N ? top : [1, 2, 3, 4, 5, 6, 7, 8, 9].find((n) => !ns.includes(n));
}

// ------------------------------------------------------------------ inputs in a stack
// x with the inputs that values ({number: value}) names put in; the others stay
export function fill(x, values) {
  if (Array.isArray(x)) return x.map((v) => fill(v, values));
  if (typeof x === "string") { const m = REF.exec(x); return m && m[1] in values ? values[m[1]] : x; }
  if (!x || typeof x !== "object") return x;
  if (x.k === "input" && x.n in values) return clone(values[x.n] || { k: "num", v: 0 });
  const out = Object.fromEntries(Object.entries(x).map(([k, v]) => [k, fill(v, values)]));
  if (x.op === "callout" && REF.test(x.role || "") && /^\d+$/.test(out.role)) { out.id = Number(out.role); delete out.role; }
  return out;
}
export const defaults = (def) => Object.fromEntries(((def && def.inputs) || []).map((i) => [i.n, i.value]));
export const callOf = (def) => ({ op: "my", block: def.id, ...Object.fromEntries((def.inputs || []).map((i) => ["in" + i.n, clone(i.value)])) });
// A block leaving the definition it was in: its inputs mean nothing outside, so each becomes its default
export const defAt = (prog, path) => (path && path[0] === "my_blocks" ? (prog.my_blocks || [])[path[1]] || null : null);
export const outOf = (prog, from, to, blk) => {
  const d = defAt(prog, from);
  return d && d !== defAt(prog, to) ? fill(blk, defaults(d)) : blk;
};
export function dropInput(d, id, n) {
  const def = (d.my_blocks || []).find((x) => x.id === id);
  if (!def) return;
  def.do = fill(def.do, { [n]: defaults(def)[n] });
  def.inputs = def.inputs.filter((i) => i.n !== n);
  [...(d.scripts || []), ...(d.my_blocks || [])].forEach((s) => eachCall(s.do, (b) => { if (b.block === id) delete b["in" + n]; }));
}

// What an input stands for in the stack: the blocks whose sound it is, to know which list of sounds to offer
export function soundOps(def, n, defs, seen = []) {
  const ops = new Set();
  const walk = (x) => {
    if (Array.isArray(x)) { x.forEach(walk); return; }
    if (!x || typeof x !== "object") return;
    if (x.op === "callout" && x.role === refOf(n)) ops.add("callout");
    if (x.op === "sound" && x.sound === refOf(n)) ops.add("sound");
    if (x.op === "jjp_sound" && x.sound === refOf(n)) ops.add("jjp_sound");
    if (x.op === "my" && !seen.includes(x.block)) {
      const d = defs.find((y) => y.id === x.block);
      for (let m = 1; d && m <= MAX_N; m++) if (x["in" + m] === refOf(n)) soundOps(d, m, defs, [...seen, x.block]).forEach((o) => ops.add(o));
    }
    Object.values(x).forEach(walk);
  };
  walk(def.do);
  return [...ops];
}

// ------------------------------------------------------------------ a mode that uses one
// The definitions a program calls and does not carry yet, put in it, with the variables, timers and menus they need
export function bring(d, mine) {
  if (!mine || !JSON.stringify(d.scripts || []).includes('"my"') && !(d.my_blocks || []).length) return;
  const lib = mine.blocks || [];
  usedIds(d, mine).forEach((id) => {
    if ((d.my_blocks || []).some((x) => x.id === id)) return;
    const def = lib.find((x) => x.id === id);
    if (def) carry(d, def);
  });
}
export function carry(d, def) {
  d.my_blocks = [...(d.my_blocks || []), clone(def)];
  ["vars", "timers", "menus"].forEach((key) => {
    const have = (d[key] || []).map((v) => String(v.name || "").trim().toLowerCase());
    const more = (def[key] || []).filter((v) => !have.includes(String(v.name || "").trim().toLowerCase()));
    if (more.length) d[key] = [...(d[key] || []), ...clone(more)];
  });
}

// ------------------------------------------------------------------ making one
const at = (obj, path) => path.reduce((o, k) => (o == null ? o : o[k]), obj);
const put = (obj, path, v) => { at(obj, path.slice(0, -1))[path[path.length - 1]] = v; };
const plain = (v) => typeof v === "string" && v && v !== "*" && v !== "lit" && v !== "-" && !REF.test(v);
const SOUND_OF = { callout: (b) => (b.role != null ? ["role", b.role] : b.id != null ? ["id", String(b.id)] : null), sound: (b) => ["sound", b.sound], jjp_sound: (b) => ["sound", b.sound] };

// What in some blocks can be an input: [{kind, value, words, name, places: [path]}]. A number is one place; a shot or a
// sound is every place that names it, so the block stays about one shot. `at` in the paths starts at the list.
export function candidates(blocks, ch = {}) {
  const out = [];
  const group = (kind, value, path, words, name) => {
    const had = out.find((c) => c.kind === kind && c.value === value);
    if (had) had.places.push(path); else out.push({ kind, value, words, name, places: [path] });
  };
  const inValue = (e, path, words) => {
    if (!e || typeof e !== "object") return;
    if (e.k === "num") { out.push({ kind: "num", value: e, words, name: "number", places: [path] }); return; }
    if (plain(e.shot)) group("shot", e.shot, [...path, "shot"], "", "shot");
    ["a", "b"].forEach((k) => inValue(e[k], [...path, k], words));
  };
  const labels = (ch.callouts || []);
  const walk = (list, path) => (list || []).forEach((b, i) => {
    const p = [...path, i];
    if (b.op === "if") {
      inValue(b.cond, [...p, "cond"], "If " + condWords(b.cond));
      walk(b.then, [...p, "then"]);
      walk(b.else, [...p, "else"]);
      return;
    }
    const words = stmtWords(b, ch);
    if (plain(b.shot)) group("shot", b.shot, [...p, "shot"], "", "shot");
    const s = SOUND_OF[b.op] && SOUND_OF[b.op](b);
    if (s && plain(s[1])) {
      const said = labels.find((c) => (c.role || String(c.id)) === s[1]);
      group("sound", s[1], [...p, s[0]], b.op === "callout" && said ? said.label : s[1], "sound");
    }
    Object.entries(b).forEach(([k, v]) => { if (v && typeof v === "object" && v.k) inValue(v, [...p, k], words); });
  });
  walk(blocks, []);
  return out;
}

// d with the n blocks of the stack at `path` from i on made into one block. picks: [{...candidate, input: its name}]
export function makeBlock(d, path, i, n, { id, name, help, picks }) {
  const stack = at(d, path), blocks = stack.slice(i, i + n);
  const def = { id, name, help, inputs: [], do: clone(blocks), vars: [], timers: [], shows: [], menus: [] };
  picks.forEach((c, k) => {
    const num = k + 1;
    def.inputs.push({ n: num, name: c.input.trim() || `${KIND_WORDS[c.kind]} ${num}`, kind: c.kind, value: clone(c.value) });
    c.places.forEach((p) => {
      if (p[p.length - 1] === "id") { const b = at(def.do, p.slice(0, -1)); delete b.id; b.role = refOf(num); return; }
      put(def.do, p, c.kind === "num" ? { k: "input", n: num } : refOf(num));
    });
  });
  stack.splice(i, n, callOf(def));
  d.my_blocks = [...(d.my_blocks || []), def];
  return def;
}

const said = (c) => (c.kind === "num" ? (Number.isInteger(c.value.v) ? c.value.v.toLocaleString("en-US") : String(c.value.v)) : c.words || c.value);

function MakeDialog({ blocks, ch, taken, onMake, onClose }) {
  const [name, setName] = useState("");
  const [help, setHelp] = useState("");
  const [n, setN] = useState(blocks.length);
  const [picked, setPicked] = useState({});                          // {a candidate's key: its input's name}
  const [error, setError] = useState("");
  const list = candidates(blocks.slice(0, n), ch).map((c) => ({ ...c, key: c.kind + "/" + c.places[0].join("/") }));
  const on = list.filter((c) => c.key in picked);
  const flip = (c, yes) => setPicked((p) => {
    const next = { ...p };
    if (yes) next[c.key] = freeBlockName(c.name, Object.values(p)); else delete next[c.key];
    return next;
  });
  const go = () => {
    const title = name.trim();
    if (!title) { setError("Give the block a name."); return; }
    if (taken.some((t) => t.toLowerCase() === title.toLowerCase())) { setError("You have a block with that name. Pick another name."); return; }
    onMake({ n, name: title, help: help.trim(), picks: on.map((c) => ({ ...c, input: picked[c.key] })) });
    onClose();
  };
  const enter = (e) => { if (e.key === "Enter" && e.target.type === "text") { e.preventDefault(); go(); } };
  const many = Array.from({ length: blocks.length }, (_, i) => ({ value: String(i + 1),
    label: i === 0 ? "This block only" : i + 1 === blocks.length ? (i === 1 ? "This block and the one under it" : `This block and the ${i} under it`) : `This block and the next ${i === 1 ? "one" : i}` }));
  return html`<${Modal} title="Make a block" icon="blocks" cls="mg-dialog bk-make" sticky onClose=${onClose}
    footer=${html`<span class="sp"></span><${Button} onClick=${onClose}>Cancel<//><${Button} kind="primary" onClick=${go}>Make the block<//>`}>
    <div class="stack" onKeyDown=${enter}>
      <div class="small muted">Turns these blocks into one block of your own. Use it in any mode of this project. Change it once, and every mode that uses it changes.</div>
      <label class="lbl" for="mk-name">Name</label>
      <${Field} id="mk-name" value=${name} maxLength=${BLOCK_NAME_MAX} autoFocus bad=${!!error} placeholder="Pay the jackpot" onChange=${(v) => { setName(v); setError(""); }} />
      ${error ? html`<${Note} kind="err">${error}<//>` : null}
      <label class="lbl" for="mk-help">What it does (its tooltip)</label>
      <${Field} id="mk-help" value=${help} maxLength=${HELP_MAX} onChange=${setHelp} />
      ${blocks.length > 1 ? html`<label class="lbl">Blocks</label>
        <${Select} value=${String(n)} options=${many} label="How many blocks" onChange=${(v) => setN(Number(v))} />` : null}
      <div class="lbl">Inputs</div>
      <div class="small muted">Tick what should differ from one use to the next, up to ${MAX_INPUTS}. The rest is the same everywhere.</div>
      <div class="bk-make-in">
        ${list.map((c) => html`<div class="bk-make-row" key=${c.key}>
          <${Check} checked=${c.key in picked} disabled=${!(c.key in picked) && on.length >= MAX_INPUTS} onChange=${(v) => flip(c, v)}
            label=${html`<b class=${c.kind === "num" ? "" : "notr"}>${said(c)}</b> <span class="muted small">${c.kind === "num" ? html`in <span class="notr">${c.words}</span>` : "the " + KIND_WORDS[c.kind]}</span>`} />
          ${c.key in picked ? html`<${Field} sm width=${150} value=${picked[c.key]} maxLength=${INPUT_MAX} title="The input's name on the block"
            onChange=${(v) => setPicked((p) => ({ ...p, [c.key]: v }))} />` : null}
        </div>`)}
        ${list.length ? null : html`<div class="small muted">These blocks have no number, shot or sound to leave open.</div>`}
      </div>
    </div>
  <//>`;
}

// The window, over the page: blocks (the pressed one and those under it), then onMake({n, name, help, picks})
export function askMake(props) {
  const host = document.createElement("div");
  document.body.appendChild(host);
  const close = () => { render(null, host); host.remove(); };
  render(html`<${MakeDialog} ...${props} onClose=${close} />`, host);
}

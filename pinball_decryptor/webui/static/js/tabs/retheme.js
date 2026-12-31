// The Retheme map tab (PAD-2288): how much of the game this project has replaced, by kind of asset and by mode, and
// what is left. Every number opens the list it counted (webui/list_pick.py). Python: webui/tabs/retheme.py.
import { html, useState, useRef, useLayoutEffect, PageHead, Empty, Button, Note, Card, Icon, call, cx, openMenu, tip } from "../core/ui.js";
import { useNs } from "../core/store.js";
import { Bone, SHAPES } from "../core/skeleton.js";
import { openDialog } from "../core/dialogs.js";

export const css = true;

const INTRO = SHAPES.retheme.sub;
const n = (v) => (v || 0).toLocaleString("en-US");
const TIPS = {
  replaced: "Changed in this project, or already changed on the card it came from.",
  left: "Not replaced yet, or marked Needs work. A row you mark Checked is not counted, replaced or not.",
  needs: "Rows you marked Needs work.",
  checked: "Rows you marked Checked.",
  total: "Everything the game uses.",
  unused: "On the card, but the game never plays or shows it. Not counted in the shares.",
};
// a share as text: nothing done is 0%, and the last few left never read as 100%
export function share(c) {
  if (!c || !c.total || !c.replaced) return "0%";
  if (c.replaced >= c.total) return "100%";
  const p = 100 * c.replaced / c.total;
  return p < 1 ? "<1%" : Math.min(99, Math.round(p)) + "%";
}

// ---- what the map lights (PAD-2563)
// A replacement is picked on another tab, so the map hears of it as it counts again.  What it showed last is kept here,
// past the page's own life, and a row that has more replaced than then lights up: {row id: how many it had}.
const FILL = 700, STEP = 35, STEPS = 9, LIGHT = 1800;    // ms; FILL and LIGHT are retheme.css's rt-grow and rt-light
let seen = null;                                          // {project, had: {row id: replaced}}
const rowsOf = (s) => [["all", s.all], ...s.kinds.map((k) => ["k:" + k.kind, k]), ...s.modes.map((m) => ["m:" + m.mode, m])];
export function risen(was, project, had) {
  if (!was || was.project !== project) return null;
  const up = Object.keys(had).filter((id) => id in was.had && had[id] > was.had[id]);
  return up.length ? Object.fromEntries(up.map((id) => [id, was.had[id]])) : null;
}
// the rows start to fill one after the other, from the top
const fillsAfter = (i) => Math.min(i, STEPS) * STEP;

function useLit(s) {
  const [lit, setLit] = useState(null);
  const opened = useRef(0);
  useLayoutEffect(() => {
    if (!s.all) { seen = null; opened.current = 0; return; }
    if (!opened.current) opened.current = performance.now();
    const had = Object.fromEntries(rowsOf(s).map(([id, c]) => [id, c.replaced]));
    const from = risen(seen, s.project, had);
    seen = { project: s.project, had };
    // the light waits for the bars to have filled
    if (from) setLit({ from, wait: Math.max(0, Math.round(opened.current + FILL + STEPS * STEP - performance.now())) });
  }, [s.project, s.all, s.kinds, s.modes]);
  useLayoutEffect(() => {
    if (!lit) return undefined;
    const t = setTimeout(() => setLit(null), lit.wait + LIGHT + 100);
    return () => clearTimeout(t);
  }, [lit]);
  return lit;
}
const litRow = (lit, id) => (lit && id in lit.from ? { from: lit.from[id], wait: lit.wait } : null);

function Meter({ c, big, i = 0, lit }) {
  const at = (v) => (c.total && v ? Math.max(100 * v / c.total, .8) : 0);
  const pct = at(c.replaced);
  return html`<span class=${cx("rt-meter", big && "big")} role="img" aria-label=${share(c)}
    ...${tip(`${n(c.replaced)} of ${n(c.total)} replaced`)}><i style=${`width:${pct}%;animation-delay:${fillsAfter(i)}ms`}></i>${
      lit ? html`<b class="rt-new" style=${`left:max(0px, min(${at(lit.from)}%, ${pct}% - 12px));right:min(${100 - pct}%, 100% - 12px)`}></b>` : null}</span>`;
}

// One number. *kinds*: [{kind, label, counts}] it adds up; with more than one the click asks which to list.
function Num({ what, kinds, mode, value, cls }) {
  const some = kinds.filter((k) => k[what]);
  if (!value) return html`<span class=${cx("rt-zero num", cls)}>0</span>`;
  const go = (k) => call("retheme.open", k, what, mode);
  return html`<button type="button" class=${cx("rt-n num", what === "needs" && "rt-needs", cls)}
    onClick=${(e) => (some.length === 1 ? go(some[0].kind)
      : openMenu(e.currentTarget, some.map((k) => ({ label: `${k.label}  (${n(k[what])})`, onClick: () => go(k.kind) }))))}>${
    what === "needs" ? html`<${Icon} name="warn" />` : null}${n(value)}</button>`;
}

const COLS = [["replaced", "Replaced"], ["left", "Left to do"], ["needs", "Needs work"], ["checked", "Checked"], ["total", "All"]];

function Grid({ first, rows, unused, lit, after = 0 }) {
  const cols = unused ? [...COLS, ["unused", "Never used"]] : COLS;
  return html`<div class="rt-scroll"><table class="rt-table">
    <thead><tr><th>${first}</th><th class="rt-m"></th><th class="r"></th>
      ${cols.map(([k, label]) => html`<th class="r" key=${k}><span ...${tip(TIPS[k])}>${label}</span></th>`)}</tr></thead>
    <tbody>${rows.map((r, i) => { const on = litRow(lit, r.key); return html`<tr key=${r.id} class=${on ? "rt-lit" : null} style=${on ? `--rt-wait:${on.wait}ms` : null}>
      <th scope="row">${r.label}</th><td class="rt-m"><${Meter} c=${r} i=${after + i} lit=${on} /></td><td class="r rt-pct num">${share(r)}</td>
      ${cols.map(([k]) => html`<td class="r" key=${k}><${Num} what=${k} kinds=${r.of} mode=${r.mode} value=${r[k]} /></td>`)}
    </tr>`; })}</tbody></table></div>`;
}

// The map while a project is counted for the first time (PAD-2582): the page itself, with bones only for the numbers and
// the modes' names.  Python says what it is counting (s.counting); a kind the game turns out to have none of goes then.
const Wait = ({ w = 22 }) => html`<span class="rt-wait"><${Bone} w=${w} /></span>`;
const MODE_ROWS = 8;

function WaitGrid({ first, rows }) {
  return html`<div class="rt-scroll skel-sweep"><table class="rt-table">
    <thead><tr><th>${first}</th><th class="rt-m"></th><th class="r"></th>
      ${COLS.map(([k, label]) => html`<th class="r" key=${k}><span ...${tip(TIPS[k])}>${label}</span></th>`)}</tr></thead>
    <tbody>${rows.map((r, i) => html`<tr key=${i}><th scope="row">${r || html`<${Wait} w=${90 + (i * 37) % 80} />`}</th>
      <td class="rt-m"><span class="rt-meter"></span></td><td class="r rt-pct"><${Wait} w=${26} /></td>
      ${COLS.map(([k]) => html`<td class="r" key=${k}><${Wait} /></td>`)}</tr>`)}</tbody></table></div>`;
}

function Counting({ s }) {
  const c = s.counting;
  return html`<div class="page rt-page" aria-busy="true">
    <${PageHead} title="Retheme map" sub=${INTRO}>
      <span class="muted small" role="status">Counting…</span>
      ${c.reel ? html`<${Button} icon="video" disabled=${true}>Share reel…<//>` : null}
      <${Button} icon="file" disabled=${true}>Apron cards…<//>
      <${Button} icon="image" disabled=${true}>Translite…<//>
      <${Button} icon="refresh" disabled=${true}>Count again<//>
    <//>
    <${Card}><div class="rt-hero skel-sweep"><span class="rt-big"><${Wait} w=${84} /></span>
      <div class="rt-hero-r"><span class="rt-meter big"></span>
        <div class="rt-facts">${COLS.map(([k, l]) => html`<span class="rt-fact" key=${k} ...${tip(TIPS[k])}><${Wait} /> <span class="muted">${l}</span></span>`)}</div></div></div>
    <//>
    <${Card} title="By kind" bodyCls="flush"><${WaitGrid} first="Kind" rows=${c.kinds} /><//>
    ${c.modes ? html`<${Card} title="By mode" sub="An asset two modes use counts in both." bodyCls="flush">
      <${WaitGrid} first="Mode" rows=${Array(MODE_ROWS).fill("")} /><//>` : null}
  </div>`;
}

export default function Retheme() {
  const s = useNs("retheme");
  const lit = useLit(s);
  const label = Object.fromEntries((s.kinds || []).map((k) => [k.kind, k.label]));
  if (!s.all) {
    if (s.busy && s.counting) return html`<${Counting} s=${s} />`;
    return html`<div class="page"><${PageHead} title="Retheme map" sub=${INTRO} />
      ${s.error ? html`<${Note} kind="err">${s.error}<//>` : html`<${Empty} icon="list" title="No project open">Extract a card, or open a project, and its map shows here.<//>`}</div>`;
  }
  const kinds = s.kinds.map((k) => ({ ...k, id: k.kind, key: "k:" + k.kind, of: [k] }));
  const clips = (s.kinds.find((k) => k.kind === "clips") || {}).replaced;
  const modes = s.modes.map((m) => ({ ...m, id: m.mode || "?", key: "m:" + m.mode,
    of: Object.entries(m.kinds).map(([kind, c]) => ({ ...c, kind, label: label[kind] })) }));
  const all = litRow(lit, "all");
  return html`<div class="page rt-page">
    <${PageHead} title="Retheme map" sub=${INTRO}>
      ${s.busy ? html`<span class="muted small">Counting again…</span>` : null}
      ${s.reel ? html`<${Button} icon="video" disabled=${s.busy || !clips} title=${clips ? "Makes a short video of your retheme to post." : "Replace a video clip first. The reel is made from your clips."}
        onClick=${() => openDialog("share_reel")}>Share reel…<//>` : null}
      <${Button} icon="file" title="Makes the two printed cards beside the flippers, with your rules and the scores to beat." onClick=${() => openDialog("apron_cards")}>Apron cards…<//>
      <${Button} icon="image" title="Makes the art for the backbox glass, at its real size for a print shop." onClick=${() => openDialog("translite")}>Translite…<//>
      <${Button} icon="refresh" disabled=${s.busy} onClick=${() => call("retheme.refresh")}>Count again<//>
    <//>
    ${s.error ? html`<${Note} kind="err">${s.error}<//>` : null}
    ${s.all.total ? null : html`<${Empty} icon="list" title="Nothing to count">This project has no sounds, videos, pictures or text yet.<//>`}
    ${s.all.total ? html`<${Card}>
      <div class=${cx("rt-hero", all && "rt-lit")} style=${all ? `--rt-wait:${all.wait}ms` : null}><span class="rt-big num">${share(s.all)}</span>
        <div class="rt-hero-r"><${Meter} c=${s.all} big lit=${all} />
          <div class="rt-facts">${COLS.map(([k, l]) => html`<span class="rt-fact" key=${k} ...${tip(TIPS[k])}>
            <${Num} what=${k} kinds=${kinds} value=${s.all[k]} /> <span class="muted">${l}</span></span>`)}</div></div></div>
    <//>
    <${Card} title="By kind" bodyCls="flush"><${Grid} first="Kind" rows=${kinds} unused=${s.all.unused > 0} lit=${lit} after=${1} /><//>` : null}
    ${s.all.total && s.blind.length ? html`<${Note}><span>Only changes made in this project count as replaced here, because the official card's files to compare with are not on this PC:</span> <span>${s.blind.join(", ")}</span><//>` : null}
    ${modes.length ? html`<${Card} title="By mode" sub="An asset two modes use counts in both." bodyCls="flush">
      <${Grid} first="Mode" rows=${modes} lit=${lit} after=${1 + kinds.length} /><//>` : null}
    ${s.all.total && s.mode_note ? html`<${Note}><span>Which mode a clip or sound belongs to can't be told:</span> <span>${s.mode_note}</span><//>` : null}
  </div>`;
}

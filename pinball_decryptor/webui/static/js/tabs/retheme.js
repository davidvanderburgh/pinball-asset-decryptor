// The Retheme map tab (PAD-2288): how much of the game this project has replaced, by kind of asset and by mode, and
// what is left. Every number opens the list it counted (webui/list_pick.py). Python: webui/tabs/retheme.py.
import { html, PageHead, Empty, Button, Note, Card, Icon, call, cx, openMenu, tip } from "../core/ui.js";
import { useNs } from "../core/store.js";
import { TabSkeleton } from "../core/skeleton.js";
import { openDialog } from "../core/dialogs.js";

export const css = true;

const INTRO = "How much of the game this project has replaced, and what is left. Click a number to see those rows.";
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

function Meter({ c, big }) {
  const pct = c.total ? 100 * c.replaced / c.total : 0;
  return html`<span class=${cx("rt-meter", big && "big")} role="img" aria-label=${share(c)}
    ...${tip(`${n(c.replaced)} of ${n(c.total)} replaced`)}><i style=${`width:${c.replaced ? Math.max(pct, .8) : 0}%`}></i></span>`;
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

function Grid({ first, rows, unused }) {
  const cols = unused ? [...COLS, ["unused", "Never used"]] : COLS;
  return html`<div class="rt-scroll"><table class="rt-table">
    <thead><tr><th>${first}</th><th class="rt-m"></th><th class="r"></th>
      ${cols.map(([k, label]) => html`<th class="r" key=${k}><span ...${tip(TIPS[k])}>${label}</span></th>`)}</tr></thead>
    <tbody>${rows.map((r) => html`<tr key=${r.id}>
      <th scope="row">${r.label}</th><td class="rt-m"><${Meter} c=${r} /></td><td class="r rt-pct num">${share(r)}</td>
      ${cols.map(([k]) => html`<td class="r" key=${k}><${Num} what=${k} kinds=${r.of} mode=${r.mode} value=${r[k]} /></td>`)}
    </tr>`)}</tbody></table></div>`;
}

export default function Retheme() {
  const s = useNs("retheme");
  const label = Object.fromEntries((s.kinds || []).map((k) => [k.kind, k.label]));
  if (!s.all) {
    if (s.busy) return html`<${TabSkeleton} ns="retheme" title="Retheme map" />`;
    return html`<div class="page"><${PageHead} title="Retheme map" sub=${INTRO} />
      ${s.error ? html`<${Note} kind="err">${s.error}<//>` : html`<${Empty} icon="list" title="No project open">Extract a card, or open a project, and its map shows here.<//>`}</div>`;
  }
  const kinds = s.kinds.map((k) => ({ ...k, id: k.kind, of: [k] }));
  const clips = (s.kinds.find((k) => k.kind === "clips") || {}).replaced;
  const modes = s.modes.map((m) => ({ ...m, id: m.mode || "?",
    of: Object.entries(m.kinds).map(([kind, c]) => ({ ...c, kind, label: label[kind] })) }));
  return html`<div class="page rt-page">
    <${PageHead} title="Retheme map" sub=${INTRO}>
      ${s.busy ? html`<span class="muted small">Counting again…</span>` : null}
      ${s.reel ? html`<${Button} icon="video" disabled=${s.busy || !clips} title=${clips ? "Makes a short video of your retheme to post." : "Replace a video clip first. The reel is made from your clips."}
        onClick=${() => openDialog("share_reel")}>Share reel…<//>` : null}
      <${Button} icon="refresh" disabled=${s.busy} onClick=${() => call("retheme.refresh")}>Count again<//>
    <//>
    ${s.error ? html`<${Note} kind="err">${s.error}<//>` : null}
    ${s.all.total ? null : html`<${Empty} icon="list" title="Nothing to count">This project has no sounds, videos, pictures or text yet.<//>`}
    ${s.all.total ? html`<${Card}>
      <div class="rt-hero"><span class="rt-big num">${share(s.all)}</span>
        <div class="rt-hero-r"><${Meter} c=${s.all} big />
          <div class="rt-facts">${COLS.map(([k, l]) => html`<span class="rt-fact" key=${k} ...${tip(TIPS[k])}>
            <${Num} what=${k} kinds=${kinds} value=${s.all[k]} /> <span class="muted">${l}</span></span>`)}</div></div></div>
    <//>
    <${Card} title="By kind" bodyCls="flush"><${Grid} first="Kind" rows=${kinds} unused=${s.all.unused > 0} /><//>` : null}
    ${s.all.total && s.blind.length ? html`<${Note}><span>Only changes made in this project count as replaced here, because the official card's files to compare with are not on this PC:</span> <span>${s.blind.join(", ")}</span><//>` : null}
    ${modes.length ? html`<${Card} title="By mode" sub="An asset two modes use counts in both." bodyCls="flush">
      <${Grid} first="Mode" rows=${modes} /><//>` : null}
    ${s.all.total && s.mode_note ? html`<${Note}><span>Which mode a clip or sound belongs to can't be told:</span> <span>${s.mode_note}</span><//>` : null}
  </div>`;
}

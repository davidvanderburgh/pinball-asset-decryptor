// My machines > Plays and coins report (PAD-2603; service ns "shellx", key "audits": webui/shellx_audits.py): what a
// machine has counted, now and over time.
import { html, useEffect, useState, Modal, Button, Field, Note, Select, Spinner, cx, tip } from "./core/ui.js";
import { useNs } from "./core/store.js";
import { call } from "./core/rpc.js";
import { registerDialog } from "./core/dialogs.js";
import { loadCss } from "./core/loadcss.js";
import { Roll } from "./core/roll.js";
import { Trend } from "./core/trend.js";

const PERCENT = 2, CLOCK = 3, HOURS = 4, CENTS = 32, RATE = 33, LAST = 34;  // core/machine_audits.py
const AVERAGES = [PERCENT, CLOCK, RATE];             // no "+3": a period has its own figure
const T = {
  read: "Reads the counts the machine has saved and keeps them here. A game being played goes on.",
  save: "Saves every count with its total, the period and each week, to open in a spreadsheet.",
  span: "The period the counts are compared over.",
  source: "The game whose counts are shown.",
  chart: "Shows this one week by week in the chart.",
  shared: "Some weeks passed between two readings. What was counted then is shared out evenly over those weeks.",
  last: "The machine only keeps the latest figure of this one, so there is no chart of it.",
  left: "These are on the machine's own menu but its settings backup doesn't have them:",
};

const clock = (s) => `${Math.floor(s / 60)}:${String(Math.round(s % 60)).padStart(2, "0")}`;
const hours = (s) => `${Math.floor(s / 3600)} h ${Math.floor((s % 3600) / 60)} min`;
const briefly = (s) => (s % 3600 ? `${Math.round(s / 60)} min` : `${s / 3600} h`);         // the chart's own steps
const cents = (v) => (v / 100).toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const SAY = { [CLOCK]: clock, [PERCENT]: (v) => `${v}%`, [HOURS]: hours, [CENTS]: cents, [RATE]: cents };
const saying = (kind) => SAY[kind] || ((v) => v.toLocaleString());
function short(v) {
  for (const [n, u] of [[1e9, "B"], [1e6, "M"], [1e4, "K"]]) if (v >= n) return `${+(v / (u === "K" ? 1e3 : n)).toFixed(1)}${u}`;
  return v.toLocaleString();
}

function Report({ p, chart, setChart }) {
  const [find, setFind] = useState("");
  const by = Object.fromEntries(p.rows.map((r) => [r.name, r]));
  const label = Object.fromEntries(p.headline);
  const at = by[chart] ? chart : p.headline[0][0], shown = by[at];
  const change = (r) => (r.period == null ? "" : (AVERAGES.includes(r.kind) ? "" : "+") + r.period_text);
  const rows = p.rows.filter((r) => r.name.toLowerCase().includes(find.trim().toLowerCase()));
  const weeks = p.weeks.map((w) => ({ when: w.week, v: w.v[at] }));
  return html`<div class="mrep-tiles">${p.headline.filter(([n]) => by[n]).map(([n, words]) => html`<button type="button" key=${n}
        class=${cx("mrep-tile", n === at && "on")} aria-pressed=${n === at} onClick=${() => setChart(n)} ...${tip(T.chart)}>
      <span>${words}</span><b><${Roll} fresh>${by[n].text}<//></b>
      ${p.since ? html`<em>${change(by[n]) || "none"} since ${p.since}</em>` : null}</button>`)}</div>
    ${shown.kind === LAST ? html`<p class="muted">${T.last}</p>` : weeks.length ? html`<${Trend} title=${(label[at] || at) + ", week by week"} rows=${weeks}
        series=${[{ cls: "ps-c1", name: label[at] || at, get: (w) => w.v }]} say=${saying(shown.kind)}
        axis=${shown.kind === HOURS ? briefly : SAY[shown.kind] || short} time=${shown.kind === CLOCK || shown.kind === HOURS} whole />
      ${p.weeks.some((w) => w.shared) ? html`<p class="small muted">${T.shared}</p>` : null}`
      : html`<p class="muted">This is the first reading. The chart and the changes show from the next one.</p>`}
    ${p.late ? html`<p class="small muted">${p.late}</p>` : null}
    <div class="row mrep-find"><h4 class="grow">Every count</h4>
      <${Field} sm value=${find} onChange=${setFind} delay=${0} placeholder="Find a count" width=${200} /></div>
    <div class="mrep-list"><table class="ps-shots"><thead><tr><th scope="col">Count</th><th class="num" scope="col">Total</th>
        ${p.since ? html`<th class="num" scope="col">Since ${p.since}</th>` : null}</tr></thead>
      <tbody>${rows.map((r) => html`<tr key=${r.name} class=${r.name === at ? "ps-on" : ""}>
        <th scope="row"><button type="button" class="ps-who notr" ...${tip(T.chart)} onClick=${() => setChart(r.name)}>${r.name}</button></th>
        <td class="num">${r.text}</td>${p.since ? html`<td class=${cx("num", !r.period && "muted")}>${change(r)}</td>` : null}</tr>`)}</tbody></table></div>
    ${p.unnamed ? html`<p class="small muted">${p.unnamed} more counts of this game are kept but have no name here, because its
      card image could not be read. Pick it with Change card on the machine's row and they show by name.</p>` : null}
    ${p.left_out.length ? html`<p class="small muted">${T.left} <span class="notr">${p.left_out.join(", ")}</span>.</p>` : null}`;
}

function MachineReport({ id, close }) {
  const a = useNs("shellx").audits;
  const [chart, setChart] = useState("");
  useEffect(() => {
    loadCss("/static/css/tabs/playstats.css");
    call("shellx.machines_report", id).then((ok) => { if (!ok) close(); });
    return () => { call("shellx.machines_report_close"); };
  }, [id]);
  if (!a || a.id !== id) return null;
  const p = a.page, busy = !!a.busy;
  return html`<${Modal} title=${"Plays and coins: " + a.name} icon="list" xwide cls="mrep" onClose=${close}
    footer=${html`<${Button} icon="save" disabled=${busy || !p} title=${T.save} onClick=${() => call("shellx.machines_report_save")}>Save as CSV…<//>
      <span class="grow"></span><${Button} kind="primary" onClick=${close}>Close<//>`}>
    <div class="row wrap mrep-hd">
      ${a.sources.length > 1 ? html`<${Select} sm title=${T.source} value=${a.source} options=${a.sources} disabled=${busy}
        onChange=${(v) => call("shellx.machines_report_pick", v, null)} />` : null}
      ${p ? html`<${Select} sm title=${T.span} value=${a.span} options=${a.spans} disabled=${busy}
        onChange=${(v) => call("shellx.machines_report_pick", null, v)} />
        <span class="small muted">Last read ${p.read}. ${p.count} different ${p.count === 1 ? "reading" : "readings"} since ${p.first}.</span>` : null}
      <span class="grow"></span>
      ${a.busy ? html`<${Spinner} />` : null}
      ${a.can_read ? html`<${Button} size="sm" icon="refresh" disabled=${busy} title=${T.read}
        onClick=${() => call("shellx.machines_report_read")}>${a.busy === "read" ? "Reading…" : "Read now"}<//>` : null}
    </div>
    ${a.note ? html`<${Note} kind=${a.kind || "info"}>${a.note}<//>` : null}
    ${p ? html`<${Report} p=${p} chart=${chart} setChart=${setChart} />`
      : a.busy === "open" ? null
      : a.can_read ? html`<p>No counts have been read from this machine yet. PAD reads them with each settings backup it takes, or now with Read now.</p>`
      : html`<p>PAD reads a machine's counts over remote access, and this one isn't set up for it yet. Set up remote access from More on the machine's row.</p>`}
  <//>`;
}
registerDialog("machine_report", MachineReport);

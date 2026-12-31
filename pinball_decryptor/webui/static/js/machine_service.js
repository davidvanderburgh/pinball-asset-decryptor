// My machines > Service log (PAD-2716; service ns "shellx", keys "service" and "service_due": webui/shellx_service.py):
// what was done to a machine, how long each job lasts, and what is due.
import { html, useEffect, useRef, useState, Modal, Button, Chip, Field, Note, Spinner, cx, tip } from "./core/ui.js";
import { useNs } from "./core/store.js";
import { call } from "./core/rpc.js";
import { openDialog, registerDialog } from "./core/dialogs.js";
import { MoveList } from "./core/movelist.js";

const T = {
  read: "Reads the plays the machine has saved. A game being played goes on.",
  plays: "Reminds you after this many plays. Leave it empty for no limit on plays.",
  months: "Reminds you after this many months. Leave it empty for no limit on months.",
  done: "Writes this in the log and starts counting again.",
  repair: "Writes a repair in the log, with a note of what was done.",
  gone: "Takes this line out of the log.",
  typed: "The number of plays the machine shows in its own menu now.",
};
const open = (key) => openDialog("machine_service", { id: key });

export const serviceMenu = (key) => [{ label: "Service log", icon: "wrench", onClick: () => open(key) }];

/** What is due, on the machine's row; *v*: shellx.service_due[key]. */
export function ServiceChip({ v, id }) {
  if (!v || !v.chip) return null;
  return html`<${Chip} sm kind="warn" title=${{ head: "Due for service", lines: [...v.jobs, "Click to open the service log."] }} onClick=${() => open(id)}>${v.chip}<//>`;
}

function DoneForm({ job, s, close }) {
  const [day, setDay] = useState(s.today), [note, setNote] = useState(""), [plays, setPlays] = useState("");
  const repair = job === "repair", ready = !!day && day <= s.today && (!repair || !!note.trim());
  const save = () => {
    if (!ready) return;
    call("shellx.machines_service_done", job, day, note, s.auto ? null : plays);
    close();
  };
  const enter = (e) => { if (e.key === "Enter" && e.target.tagName === "INPUT") { e.preventDefault(); save(); } };
  return html`<div class="msrv-form" onKeyDown=${enter}>
    <label><span class="lbl">Done on</span>
      <input type="date" class="msrv-day" value=${day} max=${s.today} onInput=${(e) => setDay(e.target.value)} /></label>
    ${s.auto ? null : html`<label><span class="lbl">Plays then</span>
      <${Field} sm type="number" min="0" width=${120} value=${plays} delay=${0} onChange=${setPlays} placeholder="if you know" /></label>`}
    <label class="grow"><span class="lbl">Note</span>
      <${Field} sm value=${note} delay=${0} maxLength=${500} onChange=${setNote} autoFocus=${repair}
        placeholder=${repair ? "What was repaired" : "If you like"} /></label>
    <${Button} size="sm" kind="primary" icon="check" disabled=${!ready} onClick=${save}>Save<//>
    <${Button} size="sm" onClick=${close}>Cancel<//>
  </div>`;
}

function Job({ j, s, form, setForm }) {
  const now = useRef({}), saved = useRef("");
  saved.current = `${j.plays || ""}/${j.months || ""}`;
  useEffect(() => { now.current = { plays: String(j.plays || ""), months: String(j.months || "") }; }, [j.plays, j.months]);
  const keep = () => {
    const { plays, months } = now.current;
    if (`${plays}/${months}` !== saved.current) call("shellx.machines_service_every", j.key, plays, months);
  };
  const every = (k, usual, most, width) => html`<${Field} sm type="number" min="0" max=${most} width=${width} title=${T[k]} value=${j[k] ? String(j[k]) : ""}
    delay=${0} placeholder=${"e.g. " + usual} onChange=${(v) => { now.current[k] = v.trim(); }} onCommit=${keep} />`;
  return html`<div class=${cx("msrv-job", j.due && "due")} data-job=${j.key}>
    <div class="msrv-line">
      <div class="msrv-name"><b>${j.name}</b>
        <span class="small muted">${j.last ? `Last done ${j.last}` : "Never logged"}</span></div>
      <div class="msrv-every"><span>Every</span>${every("plays", j.usual[0], 1000000, 108)}<span>plays or</span>${every("months", j.usual[1], 120, 84)}<span>months</span></div>
      <div class="msrv-say">${j.due ? html`<${Chip} sm kind="warn">Due<//>` : null}
        ${j.on ? j.says.map((t) => html`<span class="small" key=${t}>${t}</span>`) : html`<span class="small muted">No reminder</span>`}</div>
      <${Button} size="sm" kind=${j.due ? "primary" : ""} icon="check" title=${T.done} onClick=${() => setForm(form === j.key ? "" : j.key)}>Done…<//>
    </div>
    ${form === j.key ? html`<${DoneForm} job=${j.key} s=${s} close=${() => setForm("")} />` : null}
  </div>`;
}

function Count({ s, busy }) {
  const [typing, setTyping] = useState(false), [n, setN] = useState(""), [round, setRound] = useState(0);
  const save = () => {
    if (!n.trim()) return;
    call("shellx.machines_service_plays", n);
    setN(""); setTyping(false); setRound(round + 1);        // a field keeps what was typed while it has the focus: a new one
  };
  const box = html`<span onKeyDown=${(e) => { if (e.key === "Enter") { e.preventDefault(); save(); } }}><${Field} key=${round} sm type="number" min="0"
      width=${130} title=${T.typed} value=${n} delay=${0} onChange=${setN} placeholder="Plays now" /></span>
    <${Button} size="sm" disabled=${busy || !n.trim()} onClick=${save}>Save<//>`;
  return html`<div class="msrv-count">
    <div class="grow">${s.plays ? html`<b class="msrv-plays">${s.plays} plays</b>
        <span class="small muted">${s.auto ? `Read from the machine ${s.when}` : `Typed ${s.when}`}</span>
        ${s.reset ? html`<span class="small muted">${`The machine's own counter shows ${s.reset}, because it was reset.`}</span>` : null}`
      : html`<b>No plays known yet</b>`}
      ${s.why ? html`<span class="small muted">${s.why}</span>`
        : !s.auto ? html`<span class="small muted">${s.can_read ? "PAD can read the plays from this machine. Until then, type the number it shows."
          : "PAD can't read the plays from this machine. Type the number it shows now and then, and reminders by plays work."}</span>` : null}</div>
    ${s.busy ? html`<${Spinner} />` : null}
    ${s.can_read ? html`<${Button} size="sm" icon="refresh" disabled=${busy} title=${T.read}
      onClick=${() => call("shellx.machines_service_read")}>${s.busy === "read" ? "Reading…" : "Read now"}<//>` : null}
    ${s.auto && !typing ? html`<${Button} size="sm" kind="ghost" onClick=${() => setTyping(true)}>Type it instead<//>` : box}
  </div>`;
}

function MachineService({ id, close }) {
  const s = useNs("shellx").service;
  const [form, setForm] = useState("");
  useEffect(() => {
    call("shellx.machines_service", id).then((ok) => { if (!ok) close(); });
    return () => { call("shellx.machines_service_close"); };
  }, [id]);
  if (!s || s.id !== id) return null;
  const busy = !!s.busy;
  return html`<${Modal} title=${"Service log: " + s.name} icon="wrench" wide cls="msrv" onClose=${close}
    footer=${html`<span class="grow"></span><${Button} kind="primary" onClick=${close}>Close<//>`}>
    ${s.note ? html`<${Note} kind=${s.kind || "info"}>${s.note}<//>` : null}
    ${s.busy === "open" ? html`<${Spinner} />` : !s.jobs.length ? null : html`<${Count} s=${s} busy=${busy} />
      <p class="small muted msrv-how">Set how long each job lasts, in plays, months or both. PAD reminds you when the first of them is up.</p>
      <div class="msrv-jobs">${s.jobs.map((j) => html`<${Job} key=${j.key} j=${j} s=${s} form=${form} setForm=${setForm} />`)}</div>
      <div class="row msrv-hd"><h4 class="grow">Log</h4>
        <${Button} size="sm" icon="plus" title=${T.repair} onClick=${() => setForm(form === "repair" ? "" : "repair")}>Add a repair…<//></div>
      ${form === "repair" ? html`<${DoneForm} job="repair" s=${s} close=${() => setForm("")} />` : null}
      ${s.log.length ? html`<${MoveList} class="msrv-log">${s.log.map((e) => html`<div class="msrv-entry" key=${e.id}>
          <span class="mono small">${e.day}</span><b>${e.name}</b><span class="small muted">${e.plays ? `at ${e.plays}` : ""}</span>
          <span class="grow notr msrv-note">${e.note}</span>
          <${Button} size="sm" kind="ghost" icon="trash" title=${T.gone} onClick=${() => call("shellx.machines_service_undo", e.id)} /></div>`)}<//>`
        : html`<p class="muted">Nothing logged yet. Press Done on a job once you have done it.</p>`}`}
  <//>`;
}
registerDialog("machine_service", MachineService);

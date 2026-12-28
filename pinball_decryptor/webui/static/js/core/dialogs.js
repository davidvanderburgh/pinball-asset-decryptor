// Modals.  Two kinds:
//
// 1. Python's questions (messagebox / file pickers without a native panel):
//    they live in state.modals.open and are answered with reply(id, value).
// 2. Dialogs the page owns (the project menu's windows, a tab's editor):
//    registerDialog("project_new", Component); Python opens one with
//    bus.publish("open_dialog", name=...), a tab with openDialog(name, props).
//    The component gets {close, ...props}.

import { html, useEffect, useRef, useState, Modal, Button, Icon, Twist, Field, Check, Select, fmtBytes, cx, isTopScrim } from "./ui.js";
import { useNs, useEvent } from "./store.js";
import { askAgent, useAgentAsk } from "./ask_agent.js";
import { call, reply } from "./rpc.js";
import { DmdReveal } from "./dmd.js";

const registry = new Map();
let openHook = null;
export function registerDialog(name, component) { registry.set(name, component); }
export function openDialog(name, props = {}) { if (openHook) openHook(name, props); }

const ICON = { warning: ["warn", "icon-w"], error: ["error", "icon-e"], question: ["question", "icon-q"], info: ["info", "icon-i"] };

// PAD-780: an error box's words, as the Report a problem window's opening
// line, so the user need not retype them
function reportWords(spec) {
  const head = spec.title && spec.title !== "Pinball Asset Decryptor" ? spec.title + ": " : "";
  return (head + (spec.message || "") + (spec.detail ? "\n" + spec.detail : "")).trim()
    + "\n\nWhat I was doing: ";
}

// PAD-2632: the same words as a question for the user's own AI agent
function askWords(spec) {
  const head = spec.title && spec.title !== "Pinball Asset Decryptor" ? spec.title + ": " : "";
  return "PAD showed me this error. Why did it happen, and what can I do about it?\n\n"
    + (head + (spec.message || "") + (spec.detail ? "\n" + spec.detail : "")).trim();
}

function MessageModal({ spec }) {
  const canAsk = useAgentAsk();
  const [icon, iconCls] = ICON[spec.icon] || ICON.info;
  const [never, setNever] = useState(false);
  const answer = (id) => reply(spec.id, never ? id + "|remember" : id);
  const buttons = spec.buttons || [{ id: "ok", label: "OK", style: "primary" }];
  const deflt = spec.default || (buttons.find((b) => b.style === "primary") || buttons[0]).id;
  const cancelId = (buttons.find((b) => b.id === "cancel" || b.id === "no") || buttons[buttons.length - 1]).id;
  const scrim = useRef(null);
  useEffect(() => {
    const onKey = (e) => {
      if (!isTopScrim(scrim.current)) return;
      if (e.key === "Escape") { e.preventDefault(); answer(buttons.length === 1 ? buttons[0].id : cancelId); }
      else if (e.key === "Enter" && !(e.target && e.target.tagName === "BUTTON")) { e.preventDefault(); answer(deflt); }
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [spec.id, never]);
  return html`<div class="scrim" ref=${scrim}>
    <div class="modal" role="alertdialog" aria-modal="true" aria-label=${spec.title}>
      <div class="hd"><span class=${iconCls}><${Icon} name=${icon} cls="lg" /></span><span class="h2">${spec.title || "Pinball Asset Decryptor"}</span></div>
      <div class="bd">${spec.milestone ? html`<${DmdReveal} text=${spec.milestone} cls="dmd-dlg" />` : null}<div class="msg">${spec.message}</div>${spec.detail ? html`<div class="msg muted small">${spec.detail}</div>` : null}${
        spec.remember ? html`<${Check} cls="dlg-never" checked=${never} label=${spec.remember} onChange=${setNever} />` : null}</div>
      <div class="ft">${spec.icon === "error" && spec.report !== false ? html`<${Button} kind="ghost" size="sm" icon="flag" cls="dlg-report"
          title="Send the developer what happened, with the log and the card's details"
          onClick=${() => { answer(buttons.length === 1 ? buttons[0].id : cancelId); openDialog("report", { prefill: reportWords(spec) }); }}>Report a problem…<//>
          ${canAsk ? html`<${Button} kind="ghost" size="sm" icon="robot" cls="dlg-report" title="Opens the agent panel and asks your own AI agent why this happened"
            onClick=${() => { answer(buttons.length === 1 ? buttons[0].id : cancelId); askAgent(askWords(spec)); }}>Ask why<//>` : null}<span class="grow"></span>` : null}
        ${buttons.map((b) => html`<${Button} kind=${b.id === deflt ? (spec.icon === "warning" && b.id === "yes" ? "primary" : "primary") : ""}
        autoFocus=${b.id === deflt} onClick=${() => answer(b.id)}>${b.label}<//>`)}</div>
    </div></div>`;
}

// The page's own folder browser, for platforms with no native picker.
export function FileBrowser({ spec, onDone }) {
  const mode = spec.mode;                 // open | save | folder
  const [dir, setDir] = useState(spec.initialdir || "");
  const [listing, setListing] = useState(null);
  const [name, setName] = useState(spec.initialfile || "");
  const [picked, setPicked] = useState(new Set());
  const [ft, setFt] = useState(0);
  const types = spec.filetypes && spec.filetypes.length ? spec.filetypes : [["All files", "*.*"]];
  const patterns = String(types[ft][1] || "*.*").split(/\s+/).filter(Boolean);
  const load = async (d) => {
    const r = await call("fs.list", d, mode === "folder" ? ["__none__"] : patterns);
    if (r) { setListing(r); setDir(r.path); }
  };
  useEffect(() => { load(dir); }, [ft]);
  const entries = (listing && listing.entries) || [];
  const shown = mode === "folder" ? entries.filter((e) => e.dir) : entries;
  // a whole path typed into the name box is taken as it is
  const join = (d, n) => /^([A-Za-z]:[\\/]|[\\/])/.test(n) ? n : (d.endsWith("/") || d.endsWith("\\") ? d + n : d + (d.includes("\\") ? "\\" : "/") + n);
  const ok = () => {
    if (mode === "folder") return onDone(dir);
    if (mode === "save") return name ? onDone(join(dir, name)) : null;
    if (spec.multiple) return onDone([...picked]);
    return onDone(picked.size ? [...picked][0] : name ? join(dir, name) : "");
  };
  return html`<${Modal} title=${spec.title || (mode === "folder" ? "Choose a folder" : mode === "save" ? "Save as" : "Open")} wide onClose=${() => onDone(mode === "open" && spec.multiple ? [] : "")}
    footer=${html`${mode !== "folder" ? html`<${Field} value=${name} onChange=${setName} placeholder=${mode === "save" ? "File name" : "File name or pick one above"} cls="grow" />` : html`<span class="grow mono small ellip">${dir}</span>`}
      ${types.length > 1 ? html`<select class="field" onChange=${(e) => setFt(Number(e.target.value))}>${types.map((t, i) => html`<option value=${i}>${t[0]}</option>`)}</select>` : null}
      <${Button} onClick=${() => onDone(mode === "open" && spec.multiple ? [] : "")}>Cancel<//>
      <${Button} kind="primary" onClick=${ok}>${mode === "folder" ? "Choose this folder" : mode === "save" ? "Save" : "Open"}<//>`}>
    <div class="row">
      <${Button} size="sm" icon="up" disabled=${!listing || !listing.parent} onClick=${() => load(listing.parent)}>Up<//>
      <${Button} size="sm" kind="ghost" onClick=${() => load("")}>Drives<//>
      <${Field} value=${dir} mono sm cls="grow" onCommit=${(v) => load(v)} onChange=${() => {}} />
    </div>
    ${listing && listing.error ? html`<div class="note err"><${Icon} name="error" /><div class="body-text">${listing.error}</div></div>` : null}
    <div class="card" style="height:380px;overflow:auto">
      <div class="list" style="padding:4px">
        ${shown.map((e) => html`<button type="button" class=${cx("li", picked.has(e.path) && "sel")}
            onClick=${() => {
              if (e.dir) return;
              const next = new Set(spec.multiple ? picked : []);
              if (next.has(e.path)) next.delete(e.path); else next.add(e.path);
              setPicked(next); setName(e.name);
            }}
            onDblClick=${() => (e.dir ? load(e.path) : mode === "open" ? onDone(spec.multiple ? [e.path] : e.path) : setName(e.name))}>
            <${Icon} name=${e.dir ? "folder" : "file"} /><span class="ellip">${e.name}</span>
            ${e.size != null ? html`<span class="r muted small mono">${fmtBytes(e.size)}</span>` : null}
          </button>`)}
        ${listing && !shown.length ? html`<div class="empty small">Nothing here.</div>` : null}
      </div>
    </div>
  <//>`;
}

function PromptModal({ spec }) {
  const [text, setText] = useState(spec.initial || "");
  const ok = () => reply(spec.id, text);
  const cancel = () => reply(spec.id, "cancel");
  const scrim = useRef(null);
  useEffect(() => {
    const onKey = (e) => { if (e.key === "Escape" && isTopScrim(scrim.current)) { e.preventDefault(); cancel(); } };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [spec.id]);
  return html`<div class="scrim" ref=${scrim}><div class="modal" role="dialog" aria-modal="true" aria-label=${spec.title}>
    <div class="hd"><span class="h2">${spec.title || "Pinball Asset Decryptor"}</span></div>
    <div class="bd" onKeyDown=${(e) => {
        // Enter answers OK with what is in the box NOW (Tk's simpledialog).
        // Not the Field's onCommit: that also fires on blur, i.e. on the
        // mousedown of Cancel, which then answered with the text.
        if (e.key === "Enter" && !e.isComposing && e.target.tagName === "INPUT") {
          e.preventDefault(); reply(spec.id, e.target.value);
        }
      }}>${spec.message ? html`<div class="msg">${spec.message}</div>` : null}
      <${Field} value=${text} onChange=${setText} autoFocus selectAll
        type=${spec.input === "str" ? "text" : "number"} bad=${!!spec.error} />
      ${spec.error ? html`<div class="small err-ink">${spec.error}</div>` : null}</div>
    <div class="ft"><${Button} onClick=${cancel}>Cancel<//><${Button} kind="primary" onClick=${ok}>OK<//></div>
  </div></div>`;
}

function DetailsModal({ spec }) {
  const [open, setOpen] = useState(false);
  const cols = spec.columns && spec.columns.length ? spec.columns : ["File", "Why"];
  return html`<div class="scrim"><div class=${cx("modal", open && "wide")} role="alertdialog" aria-modal="true">
    <div class="hd"><span class="icon-q"><${Icon} name="question" cls="lg" /></span><span class="h2">${spec.title}</span></div>
    <div class="bd"><div class="msg">${spec.message}</div>
      <div><${Button} size="sm" kind="ghost" icon=${html`<${Twist} open=${open} />`} onClick=${() => setOpen(!open)}>${spec.details_label} (${(spec.rows || []).length})<//></div>
      ${open ? html`<div class="card" style="max-height:320px;overflow:auto"><table style="width:100%;border-collapse:collapse;font-size:13px">
        <thead><tr>${cols.map((c) => html`<th style="text-align:left;padding:6px 10px;border-bottom:1px solid var(--line)" class="eyebrow">${c}</th>`)}</tr></thead>
        <tbody>${(spec.rows || []).map((r) => html`<tr>${r.map((c) => html`<td style="padding:5px 10px;border-bottom:1px solid var(--line);vertical-align:top" class="mono small">${c}</td>`)}</tr>`)}</tbody></table></div>` : null}
    </div>
    <div class="ft"><${Button} onClick=${() => reply(spec.id, "no")}>No<//><${Button} kind="primary" onClick=${() => reply(spec.id, "yes")}>Yes<//></div>
  </div></div>`;
}

// PAD-402 (DragonRR): a load that would change the user's own edits. Each conflict is a row
// to tick (ticked = the file's replaces mine); the buttons answer for all of them at once or
// for the ticked ones, and the backup tick says whether mine are saved to a file first.
// Answers {choice, take: [ids ticked], backup} or "cancel".  PAD-1602: spec.keep (with
// spec.keep_choices) is how many backups the project keeps, picked beside the tick and sent
// back as answer.keep.
// PAD-2256: one choice from a list (the theme a scene edits file goes into)
function PickModal({ spec }) {
  const [v, setV] = useState(String(spec.value ?? spec.options[0].value));
  const cancel = () => reply(spec.id, "cancel");
  const scrim = useRef(null);
  useEffect(() => {
    const onKey = (e) => { if (e.key === "Escape" && isTopScrim(scrim.current)) { e.preventDefault(); cancel(); } };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [spec.id]);
  const now = spec.options.find((o) => String(o.value) === v) || {};
  return html`<div class="scrim" ref=${scrim}><div class="modal" role="dialog" aria-modal="true" aria-label=${spec.title}>
    <div class="hd"><span class="h2">${spec.title}</span></div>
    <div class="bd"><div class="msg">${spec.message}</div>
      <${Select} value=${v} onChange=${setV} options=${spec.options.map((o) => ({ value: String(o.value), label: o.label }))} />
      ${now.note ? html`<div class="small muted">${now.note}</div>` : null}</div>
    <div class="ft"><${Button} onClick=${cancel}>Cancel<//><${Button} kind="primary" onClick=${() => reply(spec.id, v)}>${spec.ok || "Load"}<//></div>
  </div></div>`;
}

function ConflictsModal({ spec }) {
  const items = spec.items || [];
  const [take, setTake] = useState(new Set());
  const [backup, setBackup] = useState(spec.backup !== false);
  const [keep, setKeep] = useState(spec.keep || null);
  const scrim = useRef(null);
  const answer = (choice) => reply(spec.id, choice === "cancel" ? "cancel"
    : { choice, take: choice === "replace" ? items.map((i) => i.id) : choice === "pick" ? [...take] : [], backup,
        ...(keep ? { keep } : {}) });
  useEffect(() => {
    const onKey = (e) => { if (e.key === "Escape" && isTopScrim(scrim.current)) { e.preventDefault(); answer("cancel"); } };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [spec.id, take, backup, keep]);
  const flip = (id, on) => { const next = new Set(take); if (on) next.add(id); else next.delete(id); setTake(next); };
  const cell = "padding:5px 10px;border-bottom:1px solid var(--line);vertical-align:top";
  const cols = spec.columns || ["Replace", "What", "Yours now", "In the file"];
  const buttons = spec.buttons || [{ id: "cancel", label: "Cancel" }, { id: "skip", label: "Skip conflicts" },
    { id: "replace", label: "Replace all" }, { id: "pick", label: "Replace ticked only", style: "primary" }];
  return html`<div class="scrim" ref=${scrim}><div class="modal wide" role="alertdialog" aria-modal="true" aria-label=${spec.title}>
    <div class="hd"><span class="icon-w"><${Icon} name="warn" cls="lg" /></span><span class="h2">${spec.title}</span></div>
    <div class="bd"><div class="msg">${spec.message}</div>
      <div class="row small">
        <${Button} size="sm" kind="ghost" onClick=${() => setTake(new Set(items.map((i) => i.id)))}>Tick all<//>
        <${Button} size="sm" kind="ghost" onClick=${() => setTake(new Set())}>Untick all<//>
        <span class="muted">${take.size} of ${items.length} ticked to replace</span></div>
      <div class="card" style="max-height:300px;overflow:auto"><table style="width:100%;border-collapse:collapse;font-size:13px">
        <thead><tr>${cols.map((c) => html`<th style=${"text-align:left;" + cell} class="eyebrow">${c}</th>`)}</tr></thead>
        <tbody>${items.map((it) => html`<tr key=${it.id}>
          <td style=${cell}><${Check} checked=${take.has(it.id)} onChange=${(v) => flip(it.id, v)} /></td>
          <td style=${cell}>${it.what}</td><td style=${cell} class="muted">${it.mine}</td><td style=${cell}>${it.theirs}</td></tr>`)}</tbody></table></div>
      ${spec.backup_label ? html`<div class="row" style="gap:10px;align-items:center">
        <${Check} checked=${backup} onChange=${setBackup} label=${spec.backup_label} />
        ${spec.keep ? html`<${Select} sm width=${92} value=${String(keep)} disabled=${!backup}
          title=${"How many of these backups the project's Backups folder keeps: the oldest go when there are more. "
            + "A backup the same as the newest one is not saved twice, and a file you renamed or put there yourself is never removed."}
          options=${(spec.keep_choices || [spec.keep]).map((n) => ({ value: String(n), label: "keep " + n }))}
          onChange=${(v) => setKeep(parseInt(v, 10))} />` : null}</div>` : null}
      ${spec.detail ? html`<div class="msg muted small">${spec.detail}</div>` : null}
    </div>
    <div class="ft">${buttons.map((b) => html`<${Button} kind=${b.style === "primary" ? "primary" : ""} onClick=${() => answer(b.id)}>${b.label}<//>`)}</div>
  </div></div>`;
}

export function DialogHost() {
  const modals = useNs("modals");
  const [local, setLocal] = useState([]);
  openHook = (name, props) => setLocal((l) => [...l, { name, props, id: Math.random() }]);
  useEvent("open_dialog", (e) => openHook(e.name, e.props || {}), []);
  const open = modals.open || [];
  const top = open.length ? open[open.length - 1] : null;
  return html`
    ${local.map((d) => {
      const C = registry.get(d.name);
      const close = () => setLocal((l) => l.filter((x) => x.id !== d.id));
      if (!C) return html`<${Modal} title="Not available" onClose=${close}>This window is not built yet (${d.name}).<//>`;
      return html`<${C} key=${d.id} close=${close} ...${d.props} />`;
    })}
    ${top ? (top.kind === "file"
      ? html`<${FileBrowser} key=${top.id} spec=${top} onDone=${(v) => reply(top.id, v)} />`
      : top.kind === "details" ? html`<${DetailsModal} key=${top.id} spec=${top} />`
      : top.kind === "conflicts" ? html`<${ConflictsModal} key=${top.id} spec=${top} />`
      : top.kind === "pick" ? html`<${PickModal} key=${top.id} spec=${top} />`
      : top.kind === "prompt" ? html`<${PromptModal} key=${top.id + (top.error || "")} spec=${top} />`
      : html`<${MessageModal} key=${top.id} spec=${top} />`) : null}`;
}

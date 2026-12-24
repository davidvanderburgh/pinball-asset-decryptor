// The app-wide windows (service ns "shellx"): Tips, Preview features, the
// disclaimer, Manage disk space, and the Project menu's windows (New
// project, Save as (fork), Properties, Change history, Projects, Relink
// moved files, Export replacement files).  Python opens them with bus.publish("open_dialog", name=...);
// the menus in shell.js open them too.  State-driven windows (a project
// copy's progress, the update download) are ShellxOverlays, which shell.js
// renders once.
//
// Wording is the Tk windows' (gui/projects_ui.py, help_dialog.py,
// preview_dialog.py, disk_dialog.py, disclaimer.py).

import { html, useEffect, useRef, useState, Modal, Button, Field, Select, Icon, Note, Table,
         Progress, Spinner, Check, Seg, cx, tip, copyText, openMenu, menuOpen } from "./core/ui.js";
import { useNs, useEvent } from "./core/store.js";
import { call } from "./core/rpc.js";
import { registerDialog, openDialog } from "./core/dialogs.js";
import { Dmd } from "./shellx_dmd.js";
import { still } from "./core/motion.js";
import "./report_board.js";   // window.PADReportBoard (PAD-914)

// ------------------------------------------------------------ helpers
// Escape closes only the window on TOP, as in Tk, where each window had its
// own Escape binding and a message box was its window's child.  Core Modal
// calls onClose() with no argument for Escape (and for a click on its own
// scrim, which only the top one can get) and with the click for its ✕, and
// every open Modal hears the key (core request 9).  useWin gives a window a
// class to find it by and an onClose that ignores an Escape meant for a
// window above it: a nested window, a message box, a file picker.
let winSeq = 0;
function isTop(uid) {
  const mine = document.querySelector("." + uid);
  const scrims = document.querySelectorAll(".scrim");
  return !mine || !scrims.length || mine.closest(".scrim") === scrims[scrims.length - 1];
}
function useWin(close) {
  const [uid] = useState(() => "sxw" + (++winSeq));
  const onClose = (e) => { if (!e && !isTop(uid)) return; close(); };
  return [uid, onClose];
}

// Enter inside a text field runs `fn(value)` (Tk bound <Return> on the
// entry); Field's own onCommit also fires on blur, which must not.
const onEnter = (fn) => (e) => {
  if (e.key !== "Enter" || e.isComposing || !e.target || e.target.tagName !== "INPUT") return;
  e.preventDefault();
  fn(e.target.value);
};

// A free-floating window: Tk's plain Toplevel with no grab (the Projects
// and Relink windows).  No scrim, so the app stays usable behind it; drag it
// by its title bar, resize it from its corner; Escape closes it while focus
// is in it and no modal window is up.
export function FloatWin({ title, icon, onClose, children, footer, cls = "" }) {
  const ref = useRef(null);
  const [pos, setPos] = useState(null);
  useEffect(() => {
    if (ref.current) ref.current.focus();
    const onKey = (e) => {
      if (e.key !== "Escape" || e.defaultPrevented || menuOpen()) return;
      if (document.querySelector(".scrim")) return;
      if (!ref.current || !ref.current.contains(document.activeElement)) return;
      e.preventDefault();
      onClose();
    };
    document.addEventListener("keydown", onKey, true);
    return () => document.removeEventListener("keydown", onKey, true);
  }, []);
  const drag = (e) => {
    if (e.button !== 0 || (e.target.closest && e.target.closest("button, input, select, textarea"))) return;
    const el = ref.current;
    if (!el) return;
    e.preventDefault();
    const r = el.getBoundingClientRect();
    const f = el.offsetWidth / (r.width || 1);            // CSS px per client px (zoom)
    const x0 = e.clientX, y0 = e.clientY;
    const move = (ev) => {
      const left = Math.max(80 - r.width, Math.min(window.innerWidth - 80, r.left + ev.clientX - x0));
      const top = Math.max(0, Math.min(window.innerHeight - 40, r.top + ev.clientY - y0));
      setPos({ left: left * f, top: top * f });
    };
    const up = () => { window.removeEventListener("mousemove", move); window.removeEventListener("mouseup", up); };
    window.addEventListener("mousemove", move); window.addEventListener("mouseup", up);
  };
  return html`<section class=${cx("sx-float", pos && "moved", cls)} ref=${ref} tabindex="-1" role="dialog" aria-modal="false" aria-label=${title}
      style=${pos ? `left:${pos.left}px;top:${pos.top}px` : undefined}>
    <div class="hd" onMouseDown=${drag}>${icon ? html`<${Icon} name=${icon} cls="lg" />` : null}<span class="h2">${title}</span>
      <${Button} kind="ghost" size="sm" icon="x" title="Close" onClick=${onClose} /></div>
    <div class="bd">${children}</div>
    ${footer ? html`<div class="ft">${footer}</div>` : null}
  </section>`;
}
const openNow = new Set();
// Tk's manager / relink / tips windows are single per app: a second open
// raises the first instead of stacking another.
export function useSingleton(name, close) {
  const [dup] = useState(() => openNow.has(name));
  useEffect(() => {
    if (dup) { close(); return undefined; }
    openNow.add(name);
    return () => openNow.delete(name);
  }, []);
  return dup;
}

function Row({ label, children, top }) {
  return html`<div class="sx-row${top ? " top" : ""}"><span class="lbl">${label}</span><div class="sx-val">${children}</div></div>`;
}

function PathLink({ path }) {
  return html`<a class="sx-link mono" role="button" tabindex="0" onClick=${() => call("shellx.open_folder_link", path)}
    onKeyDown=${(e) => { if (e.key === "Enter") call("shellx.open_folder_link", path); }}>${path}</a>`;
}

function ErrorNote({ text }) {
  return text ? html`<${Note} kind="err">${text}<//>` : null;
}

// -------------------------------------------------------------- Tips
// A section is [title, blocks, anchor]; webui/tips_render.py makes the blocks (PAD-386, the
// end of the wall of text): p / h (runs), ul / ol, table (cells may carry a yes / no /
// not-yet chip), note (a callout), cards (a row of coloured cards) and flow (steps joined
// by arrows).  A run is [kind, text] (t, b, i, c) or ["a", text, anchor], a jump inside
// the window.
function Runs({ r, go }) {
  return (r || []).map((x) => {
    const [k, s] = x;
    if (k === "b") return html`<b>${s}</b>`;
    if (k === "i") return html`<i>${s}</i>`;
    if (k === "c") return html`<code>${s}</code>`;
    if (k === "a") return html`<a class="sx-tips-a" role="button" tabindex="0" onClick=${() => go(x[2])}
      onKeyDown=${(e) => { if (e.key === "Enter") go(x[2]); }}>${s}</a>`;
    return s;
  });
}

const CHIP_ICON = { yes: "check", no: "x", part: "minus" };
function Cell({ c, go }) {
  if (!c.chip) return html`<${Runs} r=${c.r} go=${go} />`;
  const rest = c.r && c.r.length;
  return html`<span class=${cx("sx-chip", c.chip, !c.label && "solo")}><${Icon} name=${CHIP_ICON[c.chip]} />${c.label}</span>${rest ? " " : null}${rest ? html`<${Runs} r=${c.r} go=${go} />` : null}`;
}

function Blocks({ bs, go }) {
  return (bs || []).map((b) => html`<${Block} b=${b} go=${go} />`);
}

function Block({ b, go }) {
  switch (b.t) {
    case "p": return html`<p><${Runs} r=${b.r} go=${go} /></p>`;
    case "h": return html`<h4 id=${"tipa-" + b.id}><${Runs} r=${b.r} go=${go} /></h4>`;
    case "ul": return html`<ul class="sx-tips-list">${b.items.map((r) => html`<li><${Runs} r=${r} go=${go} /></li>`)}</ul>`;
    case "ol": return html`<ol class="sx-tips-list sx-tips-steps">${b.items.map((r) => html`<li><${Runs} r=${r} go=${go} /></li>`)}</ol>`;
    case "table": return html`<div class="sx-tips-tablewrap"><table class="sx-tips-table">
      <thead><tr>${b.head.map((h) => html`<th><${Runs} r=${h} go=${go} /></th>`)}</tr></thead>
      <tbody>${b.rows.map((row) => html`<tr>${row.map((c) => html`<td><${Cell} c=${c} go=${go} /></td>`)}</tr>`)}</tbody>
    </table></div>`;
    case "note": return html`<div class=${cx("sx-tips-note", b.kind === "warn" && "warn")}>
      <${Icon} name=${b.kind === "warn" ? "warn" : "info"} /><div class="grow"><${Blocks} bs=${b.b} go=${go} /></div></div>`;
    case "cards": return html`<div class="sx-tips-cards">${b.items.map((c) => html`<div class=${cx("sx-tips-card", c.tone)}>
      <span class="sx-tips-ic"><${Icon} name=${c.icon} /></span>
      <div class="grow"><span class="sx-tips-card-t">${c.title}</span><div><${Runs} r=${c.r} go=${go} /></div></div></div>`)}</div>`;
    case "flow": return html`<ol class="sx-tips-flow">${b.items.map((c, i) => html`<li>
      ${i ? html`<span class="sx-tips-arrow" aria-hidden="true"><${Icon} name="right" /></span>` : null}
      <div class="sx-tips-step"><span class="sx-tips-ic">${c.icon ? html`<${Icon} name=${c.icon} />` : i + 1}</span>
        <b>${c.title}</b><span><${Runs} r=${c.r} go=${go} /></span></div></li>`)}</ol>`;
    default: return null;
  }
}

// the open Tips window's "show this tab, at this anchor" (a second open hands it over)
let tipsGo = null;

// The green ? window (help_dialog.TabHelpWindow): the tab's own sections,
// then "General".  Not modal, like Tk's: it floats beside the page and
// follows the tab that is showing.  *tab* and *anchor* open it on a tab at a
// section or heading (the Modes tab's "What a mode can and can't do").
function TipsPanel({ close, tab, anchor }) {
  const dup = useSingleton("tips", close);
  const shell = useNs("shell");
  const railTab = (shell.tabs || []).find((t) => t.ns === shell.tab);
  const [picked, setPicked] = useState(tab || null);
  const [want, setWant] = useState(anchor || null);
  const key = picked || (railTab && railTab.key) || "Extract";
  const [data, setData] = useState(null);
  const body = useRef(null);
  const seenTab = useRef(shell.tab);
  useEffect(() => {
    if (shell.tab !== seenTab.current) { seenTab.current = shell.tab; setPicked(null); }
  }, [shell.tab]);
  useEffect(() => {
    if (dup) { if (tipsGo && (tab || anchor)) tipsGo(tab, anchor); return undefined; }
    const mine = (t, a) => { if (t) setPicked(t); if (a) setWant(a); };
    tipsGo = mine;
    return () => { if (tipsGo === mine) tipsGo = null; };
  }, []);
  useEffect(() => {
    let live = true;
    call("shellx.tips", key).then((d) => { if (live && d) { setData(d); if (body.current) body.current.scrollTop = 0; } });
    return () => { live = false; };
  }, [key, shell.lang]);
  useEffect(() => {
    // Escape is the Tips window's only while nothing is above it: an open
    // menu, a modal window or message box (a scrim), or a floating window
    // that took the key first
    const onKey = (e) => {
      if (e.key !== "Escape" || e.defaultPrevented || menuOpen()) return;
      if (document.querySelector(".scrim")) return;
      close();
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, []);
  const scrollTo = (el) => { if (el && body.current) body.current.scrollTop = el.offsetTop - 8; };
  const jump = (id) => scrollTo(body.current && body.current.querySelector("#" + id));
  const go = (a) => scrollTo(body.current && body.current.querySelector("#tipa-" + CSS.escape(a)));
  useEffect(() => {
    if (!want || !data || data.tab !== key) return;
    go(want);
    setWant(null);
  }, [data, want]);
  if (dup) return null;
  const sections = (data && data.sections) || [];
  const general = (data && data.general) || [];
  const tabs = (data && data.tabs) || [];
  return html`<aside class="sx-tips" role="dialog" aria-label=${data ? data.title : "Tips"}>
    <div class="hd">
      <span class="sx-tips-mark"><${Icon} name="help" /></span>
      <span class="h2 grow ellip">${data ? data.title : "Tips"}</span>
      ${tabs.length > 1 ? html`<${Select} sm value=${key} width=${170} title="Show the tips of another tab"
        options=${tabs.map((t) => ({ value: t.key, label: t.label }))} onChange=${setPicked} />` : null}
      <${Button} kind="ghost" size="sm" icon="x" title="Close" onClick=${close} />
    </div>
    <div class="sx-tips-body">
      <nav class="sx-toc" aria-label="Sections">
        ${sections.map(([t], i) => html`<button type="button" onClick=${() => jump("tip-" + i)}>${t}</button>`)}
        <div class="eyebrow">General</div>
        ${general.map(([t], i) => html`<button type="button" onClick=${() => jump("gen-" + i)}>${t}</button>`)}
      </nav>
      <div class="sx-tips-text" ref=${body}>
        ${!data ? html`<div class="row"><${Spinner} /><span class="muted">Loading…</span></div>` : null}
        ${data && !sections.length ? html`<p class="muted">No tips for this tab yet: the general ones are below.</p>` : null}
        ${sections.map(([t, b, a], i) => html`<section id=${"tip-" + i}><h3 id=${"tipa-" + a}>${t}</h3><${Blocks} bs=${b} go=${go} /></section>`)}
        ${data ? html`<div class="sx-rule eyebrow">General</div>` : null}
        ${general.map(([t, b, a], i) => html`<section id=${"gen-" + i}><h3 id=${"tipg-" + a}>${t}</h3><${Blocks} bs=${b} go=${go} /></section>`)}
      </div>
    </div>
  </aside>`;
}
registerDialog("tips", TipsPanel);

// -------------------------------------------------- Preview features
function PreviewFeaturesDialog({ close }) {
  const [uid, onClose] = useWin(close);
  const [st, setSt] = useState(null);
  const [text, setText] = useState("");
  const [msg, setMsg] = useState(null);
  const [sel, setSel] = useState(null);
  useEffect(() => { call("shellx.preview_state").then(setSt); }, []);
  const unlock = async () => {
    const r = await call("shellx.preview_unlock", text);
    if (!r) return;
    setMsg({ ok: r.ok, text: r.message });
    setSt((s) => ({ ...s, rows: r.rows }));
    if (r.ok) setText("");
  };
  const remove = async () => {
    const r = await call("shellx.preview_remove", sel);
    if (!r) return;
    setMsg({ ok: r.ok, text: r.message });
    setSt((s) => ({ ...s, rows: r.rows }));
    if (r.ok) setSel(null);
  };
  const rows = (st && st.rows) || [];
  return html`<${Modal} title=${(st && st.title) || "Preview features"} onClose=${onClose} cls=${uid}
    footer=${html`<${Button} onClick=${remove}>Remove<//><${Button} onClick=${close}>Close<//>`}>
    <p class="sx-p">${st ? st.intro : ""}</p>
    <label class="lbl" for="sx-code"><b>Paste a code:</b></label>
    <textarea id="sx-code" class="area mono" rows="4" spellcheck="false" value=${text}
      onInput=${(e) => setText(e.target.value)}></textarea>
    <div class="row wrap">
      <${Button} kind="primary" onClick=${unlock} disabled=${!text.trim()}>Unlock<//>
      ${msg ? html`<span class=${cx("small", msg.ok ? "ok-ink" : "err-ink")}>${msg.text}</span>` : null}
    </div>
    <label class="lbl"><b>In this copy of the app:</b></label>
    <div class="card sx-list" role="listbox" aria-label="Preview codes">
      ${rows.length ? rows.map((r) => html`<button type="button" role="option" aria-selected=${sel === r.i}
          class=${cx("li", sel === r.i && "sel")} onClick=${() => setSel(r.i)}>
          <${Icon} name=${r.active ? "check" : "warn"} />
          <span class="stack" style="gap:0">${r.lines.map((ln) => html`<span>${ln}</span>`)}</span>
        </button>`)
        : html`<div class="muted small" style="padding:10px 12px">${(st && st.empty) || "No preview features are switched on."}</div>`}
    </div>
  <//>`;
}
registerDialog("preview_features", PreviewFeaturesDialog);

// ------------------------------------------------------- Disclaimer
// Settings > View disclaimer…: review mode, one Close button, focused; Enter,
// Escape and the ✕ all close it (gui/disclaimer.py review=True).
function DisclaimerDialog({ close }) {
  const shell = useNs("shell");
  const [uid, onClose] = useWin(close);
  useEffect(() => {
    const btn = document.querySelector("." + uid + " .sx-close");
    if (btn) btn.focus();
    const onKey = (e) => {
      if (e.key !== "Enter" || e.defaultPrevented || menuOpen() || !isTop(uid)) return;
      e.preventDefault();
      close();
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, []);
  return html`<${Modal} title=${shell.disclaimer_title || "Important — Read Before Use"} icon="warn" wide onClose=${onClose} cls=${"sx-disc " + uid}
    footer=${html`<${Button} kind="primary" cls="sx-close" onClick=${close}>Close<//>`}>
    <div class="h2">${shell.disclaimer_header || ""}</div>
    <div class="msg sx-disclaimer">${shell.disclaimer_text || ""}</div>
  <//>`;
}
registerDialog("disclaimer", DisclaimerDialog);

// ------------------------------------------------ Manage disk space
function barKind(pct) { return pct == null ? "" : pct < 75 ? "ok" : pct < 90 ? "warn" : "err"; }

// disk_dialog's "Resize WSL disk" prompt: Return is Resize, Escape closes
// the prompt only (win.bind("<Return>") / ("<Escape>", win.destroy)).
function ResizePrompt({ spec, onDone }) {
  const [v, setV] = useState(String(spec.cur));
  const [err, setErr] = useState("");
  const [uid, onClose] = useWin(() => onDone(null));
  const ok = (text) => {
    const raw = (typeof text === "string" ? text : v).trim();
    const n = Number(raw);
    if (!raw || !isFinite(n)) { setErr("Enter a whole number of GB."); return; }
    const gib = Math.trunc(n);
    if (gib < spec.min) { setErr("Too small — WSL is using " + spec.used + ". Minimum " + spec.min + " GB."); return; }
    if (spec.max != null && gib > spec.max) { setErr("Larger than the host drive can back. Maximum " + spec.max + " GB."); return; }
    onDone(gib);
  };
  return html`<${Modal} title="Resize WSL disk" onClose=${onClose} cls=${uid}
    footer=${html`<${Button} onClick=${() => onDone(null)}>Cancel<//><${Button} kind="primary" onClick=${() => ok()}>Resize<//>`}>
    <div class="muted small wrap">${spec.info}</div>
    <div class="row" onKeyDown=${onEnter((t) => { setV(t); ok(t); })}><span>New size:</span>
      <${Field} value=${v} onChange=${setV} width=${110} autoFocus mono />
      <span>GB</span></div>
    <div class="muted small">${spec.bounds}</div>
    ${err ? html`<div class="err-ink small">${err}</div>` : null}
  <//>`;
}

// PAD-819 "Move to another drive": every fixed drive, the ones WSL's disks can't go to greyed
// with why; Return is Move, Escape closes the prompt only.
function MovePrompt({ spec, onDone }) {
  const [pick, setPick] = useState(spec.pick);
  const [uid, onClose] = useWin(() => onDone(null));
  return html`<${Modal} title="Move to another drive" onClose=${onClose} cls=${uid}
    footer=${html`<${Button} onClick=${() => onDone(null)}>Cancel<//><${Button} kind="primary" disabled=${!pick} onClick=${() => onDone(pick)}>Move…<//>`}>
    <div class="muted small">Now:</div>
    ${spec.rows ? html`<div class="stack small" style="gap:2px">${spec.rows.map((r) => html`<div class="row" style="gap:8px">
        <span class="mono">${r.drive}</span><span>${r.label}</span><span class="mono muted">(${r.size})</span></div>`)}</div>`
      : html`<div class="mono small sx-pre">${spec.where}</div>`}
    <div class="small">Move to:</div>
    <div class="stack" style="gap:2px" role="radiogroup" aria-label="Drive"
      onKeyDown=${(e) => { if (e.key === "Enter" && pick) { e.preventDefault(); onDone(pick); } }}>
      ${spec.drives.map((o) => html`<label class=${cx("row", !o.ok && "dim")} title=${o.why}>
        <input type="radio" name="sx-move-drive" checked=${pick === o.letter} disabled=${!o.ok}
          onChange=${() => setPick(o.letter)} />
        <span>${o.text}</span>${o.ok ? null : html`<span class="small muted">${o.why}</span>`}</label>`)}
    </div>
  <//>`;
}

// PAD-1753: the same sizes the rows show (shellx_common.fmt_binary), for the total of what is ticked
function fmtBinary(n) {
  if (n >= 1024 ** 3) return (n / 1024 ** 3).toFixed(2) + " GiB";
  if (n >= 1024 ** 2) return (n / 1024 ** 2).toFixed(1) + " MiB";
  if (n >= 1024) return (n / 1024).toFixed(0) + " KiB";
  return n + " B";
}
const leafIds = (r) => r.leaves.map((m) => "I:" + m[0] + ":" + m[1]);

// PAD-1753: the leftovers as a list that can be read: location, then manufacturer, then item, each group folding
// away under its total; a tick box per row (a group's ticks all of its items; an item whose game is running has
// none), and what each location IS on a line of its own instead of in a paragraph above the list.
// The WSL disks tab draws everything inside the app's Linux with it too: there a row can be `saved` (settings,
// high scores: ticked one by one, never by its group or by Everything) or `kept` (what the Linux needs: no box).
function DiskTree({ rows, sel, setSel, busy, head = "Location / manufacturer / item" }) {
  const [fold, setFold] = useState({});         // id -> the user's own open / shut
  const live = new Set(rows.filter((r) => r.live).map((r) => r.id));
  const pickable = (r) => leafIds(r).filter((id) => !live.has(id));
  // a long list opens to the manufacturers' totals; a short one, and a group of one or two, shows its items
  const few = rows.length <= 14;
  const isOpen = (r) => (r.id in fold ? fold[r.id] : !r.shut && (r.level === 0 || few || r.leaves.length <= 2));
  const byId = new Map(rows.map((r) => [r.id, r]));
  const shown = (r) => {
    for (let p = byId.get(r.parent); p; p = byId.get(p.parent)) if (!isOpen(p)) return false;
    return true;
  };
  const flip = (r) => setFold({ ...fold, [r.id]: !isOpen(r) });
  const tick = (r) => {
    const ids = pickable(r);
    if (!ids.length) return;
    const next = new Set(sel);
    if (ids.every((id) => next.has(id))) ids.forEach((id) => next.delete(id));
    else ids.forEach((id) => next.add(id));
    setSel(next);
  };
  const all = { id: "", level: -1,
    leaves: rows.filter((r) => r.level === 2 && !r.saved && r.leaves.length).map((r) => r.leaves[0]) };
  const box = (r, label) => {
    if (r.kept || (r.level >= 0 && r.level < 2 && !r.leaves.length)) return html`<span class="sx-nobox"></span>`;
    const ids = pickable(r);
    const n = ids.filter((id) => sel.has(id)).length;
    return html`<input type="checkbox" aria-label=${label} checked=${!!ids.length && n === ids.length}
      disabled=${busy || !ids.length} ref=${(el) => { if (el) el.indeterminate = n > 0 && n < ids.length; }}
      onClick=${(e) => e.stopPropagation()} onChange=${() => tick(r)} />`;
  };
  return html`<div class="card sx-tree" role="tree" aria-label=${head}>
    <div class="sx-tree-hd"><span class="sx-tw"></span>${box(all, "Everything")}
      <span>${head}</span><span>Size</span></div>
    ${rows.length ? rows.filter(shown).map((r) => {
      const group = r.level < 2;
      const on = pickable(r).some((id) => sel.has(id));
      return html`<div role="treeitem" aria-level=${r.level + 1} aria-selected=${on}
          aria-expanded=${group ? isOpen(r) : undefined} tabindex="0"
          class=${cx("sx-tree-row", "lv" + r.level, on && "sel", r.live && "live", r.kept && "kept")}
          onClick=${() => (group ? flip(r) : tick(r))}
          onKeyDown=${(e) => {
            if (e.target !== e.currentTarget) return;
            if (e.key === " ") { e.preventDefault(); tick(r); }
            else if (e.key === "Enter" && group) { e.preventDefault(); flip(r); }
          }}>
          <span class=${cx("sx-tw", group && "has", group && isOpen(r) && "open")} aria-hidden="true"></span>
          ${box(r, r.name)}
          <span class="sx-tn"><span class="sx-tn-1"><span class="ellip">${r.name}</span>
            ${group ? html`<span class="sx-tc">${r.count}</span>` : null}
            ${r.held ? html`<span class="chip sm" ...${tip("The only copy of this card. It is never removed to make space.")}>last copy</span>`
              : r.live ? html`<span class="chip sm warn" ...${tip("Stop its game on the Emulate tab first.")}>in use</span>` : null}
            ${r.saved ? html`<span class="chip sm warn" ...${tip("Settings, high scores or saves. Deleting this loses them for good.")}>not made again</span>` : null}
            ${r.kept && r.level === 2 ? html`<span class="chip sm" ...${tip(r.why || "Needed by the app.")}>needed</span>` : null}</span>
            ${r.hint ? html`<span class="sx-th">${r.hint}</span>` : null}</span>
          <span class="mono sx-ts">${r.size}</span></div>`;
    }) : html`<div class="muted small" style="padding:12px 14px">${busy ? "Scanning…" : "Nothing to clean up."}</div>`}
  </div>`;
}

// The window's three pages, drawn as folder tabs: the open one is joined to the panel that holds its page
// (PAD-1753, David: a row of pill buttons did not say "everything below changes").
// PAD-1753: the three usage tiles ARE the folder tabs, one per place, in the order the service sends its
// bars.  They were tiles above three tabs named for jobs (Clean up / WSL disks / Card images), and David could
// not tell which tile a tab acted on: "I want to free space back to Windows but I don't easily understand the
// relationships".  Under each tile is what is in that place and what can be done about it.
const DISK_TABS = [
  { value: "wsl", label: "The app's Linux (WSL)" },
  { value: "clean", label: "Windows drive" },
  { value: "cards", label: "Spike 2 card disk" }];

function DiskSpaceDialog({ close }) {
  const dup = useSingleton("disk_space", close);
  const sx = useNs("shellx");
  const d = sx.disk;
  const [sel, setSel] = useState(new Set());
  const [selIn, setSelIn] = useState(new Set());      // the WSL disks tab's own ticks
  const [tab, setTab] = useState("wsl");
  // Left / Right walk the folder tabs, as a tab list does
  const tabKey = (e) => {
    const step = e.key === "ArrowRight" ? 1 : e.key === "ArrowLeft" ? -1 : 0;
    if (!step) return;
    e.preventDefault();
    const i = DISK_TABS.findIndex((t) => t.value === tab);
    const next = DISK_TABS[(i + step + DISK_TABS.length) % DISK_TABS.length].value;
    setTab(next);
    const el = e.currentTarget.querySelector("#sx-disk-tab-" + next);
    if (el) el.focus();
  };
  const [how, setHow] = useState(false);
  // DragonRR (2026-12-05): the disk space warning's switch and its step, "a text input box 3 characters max in GB"
  const [stepText, setStepText] = useState(null);
  const stepShown = stepText ?? String((d && d.warn_step) || 50);
  const stepBad = !/^[0-9]{1,3}$/.test(stepShown.trim()) || Number(stepShown) < 1;
  const saveStep = async (v) => {
    if (/^[0-9]{1,3}$/.test(String(v).trim()) && Number(v) >= 1) await call("shellx.disk_warn_set", null, String(v).trim());
    setStepText(null);
  };
  const [resize, setResize] = useState(null);
  const [move, setMove] = useState(null);
  useEffect(() => { if (!dup) call("shellx.disk_open"); }, []);
  useEffect(() => { setSel(new Set()); }, [d && d.rows && d.rows.map((r) => r.id).join("|")]);
  useEffect(() => { setSelIn(new Set()); }, [d && d.inside && d.inside.map((r) => r.id).join("|")]);
  const tryClose = async () => { const ok = await call("shellx.disk_close"); if (ok) close(); };
  const [uid, onClose] = useWin(tryClose);
  if (dup) return null;
  const rows = (d && d.rows) || [];
  const busy = !d || d.busy;
  const cards = (d && d.cards) || {};
  const disks = (d && d.disks) || [];
  const bars = (d && d.bars) || [];
  // the leftovers, by the place they are in: a row belongs to the location row above it
  const place = { wsl: [], clean: [], cards: [] };
  let at = "clean";
  for (const r of rows) {
    if (r.level === 0) {
      const loc = r.id.slice(2);
      at = bars[2] && loc === bars[2].key ? "cards" : (bars[0] && loc === bars[0].key) || loc === "rig" ? "wsl" : "clean";
    }
    place[at].push(r);
  }
  const cleanList = (shown, cls) => {
    const picked = shown.filter((r) => r.level === 2 && sel.has(r.id));
    const pickedText = picked.length
      ? `${picked.length} ticked: ${fmtBinary(picked.reduce((n, r) => n + (r.bytes || 0), 0))}` : "";
    const all = shown.filter((r) => r.level === 0).flatMap((r) => r.leaves);
    return html`<div class=${cx("sx-list", cls)}>
      <${DiskTree} rows=${shown} sel=${sel} setSel=${setSel} busy=${busy} />
      <div class="row sx-list-ft">
        <${Button} onClick=${() => call("shellx.disk_refresh")} disabled=${busy}>Refresh<//>
        ${pickedText ? html`<span class="grow sx-picked">${pickedText}</span>`
          : html`<span class="grow small dim wrap">${d ? d.tree_note : ""}</span>`}
        <${Button} kind=${picked.length ? "primary" : ""} disabled=${busy || !picked.length}
          onClick=${() => call("shellx.disk_clean", picked.map((r) => r.leaves[0]), "selected")}>Clean selected<//>
        <${Button} kind="danger" onClick=${() => call("shellx.disk_clean", all, "all")}
          disabled=${busy || !all.length || !(d && d.can_clean_all)}>Clean all<//>
      </div>
    </div>`;
  };
  const inside = (d && d.inside) || [];
  const pickedIn = inside.filter((r) => r.level === 2 && selIn.has(r.id));
  const pickedInText = pickedIn.length
    ? `${pickedIn.length} ticked: ${fmtBinary(pickedIn.reduce((n, r) => n + (r.bytes || 0), 0))}` : "";
  const job = (note, button) => html`<span class="sx-job" ...${tip(note)}>${button}</span>`;
  const startResize = async () => {
    const spec = await call("shellx.disk_resize_prepare");
    if (spec) setResize(spec);
  };
  const startMove = async () => {
    const spec = await call("shellx.disk_move_prepare");
    if (spec) setMove(spec);
  };
  const act = (head, note, button, extra) => html`<div class="sx-act">
    <div class="stack grow" style="gap:3px;min-width:0"><span class="sx-act-h">${head}</span>
      <span class="small dim wrap">${note}</span>${extra}</div>
    ${button}</div>`;
  return html`<${Modal} title="Manage disk space" icon="disk" wide onClose=${onClose} cls=${cx(uid, "sx-disk")}
    footer=${html`<span class="grow small dim ellip" ...${tip(d ? d.status : "")}>${d ? d.status : ""}</span><${Button} onClick=${tryClose}>Close<//>`}>
    <div class="card sx-auto">
      <div class="row wrap" style="gap:12px">
        <${Check} checked=${!d || d.auto_on !== false} disabled=${!d} label="Clean up automatically"
          onChange=${(v) => call("shellx.disk_set_auto", v)} />
        <span class="small dim grow wrap">${d ? d.auto_summary : ""}</span>
        <${Button} kind="ghost" size="sm" onClick=${() => setHow(!how)}>${how ? "Hide the details" : "What it removes, and when"}<//>
        <${Button} onClick=${() => call("shellx.disk_tidy_now")} disabled=${!(d && d.can_tidy)}>Clean up now<//>
      </div>
      ${how ? html`<ul class="sx-more">${((d && d.auto_points) || []).map((t) => html`<li>${t}</li>`)}</ul>` : null}
      <div class="row wrap sx-warn" style="gap:8px" ...${tip(d ? d.warn_note : "")}>
        <${Check} checked=${!d || d.warn_on !== false} disabled=${!d} label="Warn when PAD uses a lot of disk space" onChange=${(v) => call("shellx.disk_warn_set", v, null)} />
        <span class="small">Warn every</span>
        <${Field} sm width=${52} value=${stepShown} maxLength=${3} bad=${stepBad} disabled=${!d || d.warn_on === false}
          onChange=${(v) => setStepText(v)} onCommit=${saveStep} />
        <span class="small">GiB</span>
      </div>
    </div>
    ${((d && d.low) || []).map((t) => html`<${Note} kind="warn">${t}<//>`)}
    ${d && d.old ? html`<div class="card sx-old stack" style="gap:6px">
      <span class="h2">${d.old.head}</span>
      ${d.old.note ? html`<span class="small dim wrap">${d.old.note}</span>` : null}
      ${(d.old.rows || []).map((r) => html`<div class="row sx-old-row" ...${tip({ head: r.text, lines: r.tip.split("\n") })}>
        <span class="grow ellip">${r.text}</span><span class="mono small">${r.size}</span></div>`)}
      <div class="row wrap">
        ${d.old.button ? html`<${Button} kind="primary" onClick=${() => call("shellx.old_distro_clean")}
          disabled=${busy || d.old.busy}>${d.old.button}<//>` : null}
        ${d.old.busy ? html`<${Spinner} />` : null}
        ${d.old.status ? html`<span class="small wrap grow">${d.old.status}</span>` : null}
      </div>
    </div>` : null}
    <div class="sx-book">
    <div class="sx-disk-tabs" role="tablist" onKeyDown=${tabKey}>
      ${DISK_TABS.map((t, i) => {
        const b = bars[i] || {};
        return html`<button type="button" role="tab" id=${"sx-disk-tab-" + t.value}
          aria-selected=${tab === t.value} tabindex=${tab === t.value ? 0 : -1}
          class=${cx("sx-tab", "sx-meter", barKind(b.pct), tab === t.value && "on")} onClick=${() => setTab(t.value)}>
          <span class="sx-meter-l ellip">${b.label || t.label}</span>
          <span class="sx-meter-v">${b.used ? html`<span class="notr">${b.used}</span> <span>of</span> <span class="notr">${b.total}</span>` : b.amount || ""}</span>
          <span class=${cx("sx-bar", barKind(b.pct))}><i style=${`width:${b.pct == null ? 0 : b.pct}%`}></i></span>
          <span class="sx-meter-f"><span class=${cx("sx-meter-x", b.good && "ok-ink")}>${b.extra || b.free || ""}</span>
            <span class="sx-meter-p">${b.full || ""}</span></span></button>`;
      })}
    </div>
    <div class="sx-folder" role="tabpanel" aria-labelledby=${"sx-disk-tab-" + tab}>
    ${tab === "clean" ? cleanList(place.clean) : null}
    ${tab === "wsl" ? html`
    ${disks.length ? html`<div class="card sx-disks" role="table" aria-label="The app's virtual disks">
      <div class="sx-disks-hd" role="row"><span>The app's virtual disks</span><span>Drive</span>
        <span>Size on Windows</span><span>In use</span><span>Could come back</span></div>
      ${disks.map((r) => html`<div class="sx-disks-row" role="row">
        <span class="sx-disks-name"><span class="ellip">${r.label}</span>
          ${r.path ? html`<span class="mono sx-disks-path ellip" ...${tip(r.path)}>${r.path}</span>` : null}</span>
        <span>${r.drive}</span><span class="mono">${r.size}</span><span class="mono">${r.used || "—"}</span>
        <span class=${cx("mono", r.back && "ok-ink")}>${r.back || "—"}</span></div>`)}
    </div>` : html`<span class="small dim wrap sx-pre">${d ? d.reclaim_note : ""}</span>`}
    ${inside.length ? html`
    <div class="row wrap sx-jobs">
      ${job(d.reclaim_short, html`<${Button} kind=${d.can_reclaim && bars[0] && bars[0].good ? "primary" : ""}
        onClick=${() => call("shellx.disk_reclaim")} disabled=${!d.can_reclaim}>Reclaim space to Windows…<//>`)}
      ${job(d.resize_note, html`<${Button} onClick=${startResize} disabled=${!d.can_resize}>Resize WSL disk…<//>`)}
      ${job(d.move_note, html`<${Button} onClick=${startMove} disabled=${!d.can_move}>Move to another drive…<//>`)}
      <span class="grow small muted" style="text-align:right">${d.no_admin}</span>
    </div>
    <div class="sx-list sx-inside">
      <${DiskTree} rows=${inside} sel=${selIn} setSel=${setSelIn} busy=${busy} head=${d.inside_head} />
      <div class="row sx-list-ft">
        <${Button} onClick=${() => call("shellx.disk_refresh")} disabled=${busy}>Refresh<//>
        ${pickedInText ? html`<span class="grow sx-picked">${pickedInText}</span>`
          : html`<span class="grow small dim wrap" ...${tip(d.inside_note)}>${d.inside_sum}</span>`}
        <${Button} kind=${pickedIn.length ? "primary" : ""} disabled=${busy || !pickedIn.length}
          onClick=${() => call("shellx.disk_clean", pickedIn.map((r) => r.leaves[0]), "selected")}>Remove ticked<//>
        ${job(d.shrink_tip, html`<${Button} kind="danger" onClick=${() => call("shellx.disk_shrink")}
          disabled=${!d.can_shrink}>Shrink to smallest…<//>`)}
      </div>
    </div>` : html`
    <div class="card sx-acts">
      ${act("Reclaim space to Windows", disks.length ? d.reclaim_short : "",
        html`<${Button} onClick=${() => call("shellx.disk_reclaim")} disabled=${!(d && d.can_reclaim)}>Reclaim space to Windows…<//>`)}
      ${act("Resize WSL disk", d ? d.resize_note : "",
        html`<${Button} onClick=${startResize} disabled=${!(d && d.can_resize)}>Resize WSL disk…<//>`)}
      ${act("Move to another drive", d ? d.move_note : "",
        html`<${Button} onClick=${startMove} disabled=${!(d && d.can_move)}>Move to another drive…<//>`,
        d && d.move_where && !disks.some((r) => r.path) ? html`<div class="mono small sx-pre">${d.move_where}</div>` : null)}
    </div>
    <span class="small muted">${d ? d.no_admin : ""}</span>
    ${place.wsl.length ? cleanList(place.wsl, "sx-short") : null}`}` : null}
    ${tab === "cards" ? html`
    ${place.cards.length ? cleanList(place.cards, "sx-short") : null}
    <div class="card sx-acts">
      <div class="sx-act"><div class="stack grow" style="gap:8px;min-width:0">
        <span class="sx-act-h">Card images</span>
        <span class="small dim wrap">${cards.note || ""}</span>
        <div class="row wrap">
          <${Button} onClick=${() => call("shellx.cards_compact_folder")} disabled=${busy}>Compact a folder…<//>
          <${Button} onClick=${() => call("shellx.cards_compact_files")} disabled=${busy}>Compact cards…<//>
          <${Button} onClick=${() => call("shellx.cards_add")} disabled=${busy}>Add a card compact…<//>
          <${Button} onClick=${() => call("shellx.cards_expand")} disabled=${busy}>Expand to full size…<//>
        </div>
        ${cards.pct != null ? html`<div class="sx-usage"><span class="small">${cards.status}</span>
          <div class="sx-bar"><i style=${`width:${cards.pct}%`}></i></div></div>`
          : cards.status ? html`<span class="small wrap">${cards.status}</span>` : null}
      </div></div>
    </div>` : null}
    </div></div>
    ${move ? html`<${MovePrompt} spec=${move} onDone=${(letter) => { setMove(null); if (letter) call("shellx.disk_move", letter); }} />` : null}
    ${resize ? html`<${ResizePrompt} spec=${resize} onDone=${(gib) => { setResize(null); if (gib) call("shellx.disk_resize", gib); }} />` : null}
  <//>`;
}
registerDialog("disk_space", DiskSpaceDialog);

// ------------------------------------------------------- Reset…
// PAD-569 (DragonRR): the project menu's Reset… (PAD-576) — the kinds of change in the open project,
// ticked, put back the way they were extracted (shellx_reset.py).  The Write tab's "Revert
// all changes…" opens it with every kind ticked (`all`).
function ResetDialog({ close, all = false }) {
  const dup = useSingleton("reset", close);
  const r = useNs("shellx").reset;
  const [ticked, setTicked] = useState(() => new Set());
  useEffect(() => { if (!dup) call("shellx.reset_open"); }, []);
  useEffect(() => {
    if (all && r && r.rows) setTicked(new Set(r.rows.map((x) => x.key)));
  }, [all, !!(r && r.rows)]);
  const shut = () => { call("shellx.reset_close"); close(); };
  const [uid, onClose] = useWin(shut);
  if (dup) return null;
  const rows = (r && r.rows) || [];
  const every = rows.length > 0 && rows.every((x) => ticked.has(x.key));
  const flip = (key, on) => {
    const next = new Set(ticked);
    if (on) next.add(key); else next.delete(key);
    setTicked(next);
  };
  const go = async () => {
    const ok = await call("shellx.reset_run", rows.filter((x) => ticked.has(x.key)).map((x) => x.key));
    if (ok) close();
  };
  const count = (x) => r && r.busy && !x.n ? "counting…" : x.n ? `${x.n} change${x.n === 1 ? "" : "s"}` : "nothing to reset";
  return html`<${Modal} title=${"Reset " + ((r && r.name) || "project") + "…"} icon="refresh" wide onClose=${onClose} cls=${cx(uid, "sx-reset")}
    footer=${html`<span class="grow small dim ellip" title=${r ? r.folder : ""}>${r ? r.folder : ""}</span>
      <${Button} onClick=${shut}>Cancel<//>
      <${Button} kind="danger" disabled=${!ticked.size || !(r && r.ok) || (r && r.running)} onClick=${go}>${every ? "Reset everything…" : "Reset…"}<//>`}>
    <p class="sx-p muted">${r ? r.intro : ""}</p>
    <${Note} kind="warn">${r ? r.warning : ""}<//>
    ${r && r.base_note ? html`<${Note} kind="info"><b>${r.base_note.head}.</b> ${r.base_note.lines.join(" ")}<//>` : null}
    ${r && !r.ok ? html`<${Note} kind="err">Open a project first: there is no project folder to reset.<//>` : null}
    <div class="stack sx-reset-list" style="gap:6px">
      <${Check} checked=${every} disabled=${!rows.length} onChange=${(v) => setTicked(new Set(v ? rows.map((x) => x.key) : []))}
        label=${html`<b>Everything</b><span class="small muted"> — the project as it was extracted</span>`} />
      <hr class="sx-hr" />
      ${rows.map((x) => html`<div class="sx-reset-row">
        <${Check} checked=${ticked.has(x.key)} onChange=${(v) => flip(x.key, v)} label=${x.label} />
        <span class=${cx("small", x.n ? "warn-ink" : "dim")}>${count(x)}</span>
        <div class="small muted sx-reset-detail">${x.detail}</div>
      </div>`)}
    </div>
  <//>`;
}
registerDialog("reset", ResetDialog);

// ------------------------------------------------------- New project
const BAD_NAME = /[<>:"/\\|?*]/;
function ell(path, keep = 52) {
  return path.length <= keep ? path : path.slice(0, 22) + "…" + path.slice(-(keep - 23));
}
// projects_ui.new_project_dialog's live folder-structure preview, line
// for line.
function newProjectPreview(parent, name, stock) {
  const example = !(parent && name);
  const p = parent || "D:\\pinball";
  const n = name || "TMNT 1.59 upscale";
  const s = stock || (p + "\\stock\\tmnt_1.59.raw");
  return {
    title: example ? "Example — the structure a project gets:" : "This will create:",
    text: [
      ell(p) + "\\",
      "└─ " + n + "\\               <- the project",
      "     ├─ audio\\ videos\\ …    extracted assets",
      "     ├─ build\\               the built card image",
      "     └─ .pinproj             project settings (hidden)",
      "",
      "stock image — stays OUTSIDE the project, shared:",
      "  " + ell(s),
    ].join("\n"),
  };
}

// PAD-1319: the whole project path under Folder name, so the name is never read alone.
function joinPath(parent, name, sep = "\\") {
  return /[\\/]$/.test(parent) ? parent + name : parent + sep + name;
}

// PAD-435: opened for the card just picked on Select card (extract.new_card_project), it
// comes filled in for that card and says why: the open project is another card's.
function NewProjectDialog({ close, stock: forCard = "", name: suggested = "", parent: near = "", mfr: cardMfr = "", why = null }) {
  const [form, setForm] = useState(null);
  const [parent, setParent] = useState("");
  const [name, setName] = useState(suggested);
  const [mfr, setMfr] = useState("");
  const [stock, setStock] = useState(forCard);
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  const [uid, onClose] = useWin(close);
  useEffect(() => {
    call("shellx.project_form").then((f) => {
      if (!f || f.running) { close(); return; }
      setForm(f); setParent(near || f.parent || ""); setMfr(cardMfr || f.mfr || "");
    });
  }, []);
  if (!form) return null;
  const prev = newProjectPreview(parent.trim(), name.trim(), stock.trim());
  const create = async () => {
    setBusy(true);
    const r = await call("shellx.project_new_create", parent, name, mfr, stock);
    setBusy(false);
    if (!r) return;
    if (r.error) { setErr(r.error); return; }
    close();
  };
  return html`<${Modal} title=${why ? "New project for this card" : "New project"} icon="plus" wide onClose=${onClose} cls=${uid}
    footer=${html`<${Button} onClick=${close}>${why && why.project ? "Stay in " + why.project : "Cancel"}<//><${Button} kind="primary" busy=${busy} disabled=${busy} onClick=${create}>Create<//>`}>
    ${why ? html`<${Note} kind="warn"><span>The card you picked - <b>${why.card}</b> - is not part of your previous project${why.project ? html`, <b>${why.project}</b>` : ""}. Choose the new project's location and folder structure below.</span>
      <span class="small muted" style="display:block;margin-top:4px">Closed this? <b>New project for this card…</b> on the Card tab brings it back.</span><//>` : null}
    <div class="sx-form">
      <${Row} label="Location:"><div class="row">
        <${Field} value=${parent} onChange=${(v) => { setParent(v); setErr(""); }} mono cls="grow" placeholder="The folder the project folder goes in" />
        <${Button} drop onClick=${async () => { const p = await call("shellx.browse_location", parent); if (p) setParent(p); }}>Browse...<//></div><//>
      <${Row} label="Folder name:"><div class="stack" style="gap:4px"><div class="row">
        <${Field} value=${name} onChange=${(v) => { setName(v); setErr(""); }} autoFocus cls="grow"
          bad=${!!name && BAD_NAME.test(name)} placeholder="TMNT 1.59 upscale" />
        <${Button} drop title="Pick the project folder itself (one you made already, or a new one)"
          onClick=${async () => { const r = await call("shellx.browse_project_folder", parent.trim(), name.trim()); if (r && r.parent) { setParent(r.parent); setName(r.name || ""); setErr(""); } }}>Browse...<//></div>
        ${parent.trim() && name.trim() ? html`<span class="small muted mono" title="The project folder Create makes">${joinPath(parent.trim(), name.trim(), form.sep)}</span>` : null}</div><//>
      <${Row} label="Manufacturer:"><${Select} value=${mfr} onChange=${setMfr}
        options=${form.mfrs.map((m) => ({ value: m.key, label: m.display }))} /><//>
      <${Row} label="Stock image:"><div class="row">
        <${Field} value=${stock} onChange=${(v) => { setStock(v); setErr(""); }} mono cls="grow" placeholder="Optional: the card image the project starts from" />
        <${Button} drop onClick=${async () => { const p = await call("shellx.browse_stock", mfr, stock); if (p) setStock(p); }}>Browse...<//></div><//>
    </div>
    <div class="stack" style="gap:4px">
      <span class="small muted">${prev.title}</span>
      <pre class="sx-tree-preview">${prev.text}</pre>
    </div>
    <${ErrorNote} text=${err} />
  <//>`;
}
registerDialog("project_new", NewProjectDialog);

// ------------------------------------------- Save project as (fork)
function SaveAsDialog({ close, folder }) {
  const [form, setForm] = useState(null);
  const [parent, setParent] = useState("");
  const [name, setName] = useState("");
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  const [uid, onClose] = useWin(close);
  useEffect(() => {
    call("shellx.fork_form", folder || null).then((f) => {
      if (!f) { close(); return; }
      setForm(f); setParent(f.parent || ""); setName(f.hint || "");
    });
  }, []);
  if (!form) return null;
  const p = parent.trim(), n = name.trim();
  const dest = p && n ? p + (p.endsWith(form.sep) ? "" : form.sep) + n : "";
  const ok = async () => {
    setBusy(true);
    const r = await call("shellx.fork_start", form.src, parent, name);
    setBusy(false);
    if (!r) return;
    if (r.error) { setErr(r.error); return; }
    close();
  };
  return html`<${Modal} title="Save project as (fork)" icon="copy" wide onClose=${onClose} cls=${uid}
    footer=${html`<${Button} onClick=${close}>Cancel<//><${Button} kind="primary" busy=${busy} disabled=${busy} onClick=${ok}>OK<//>`}>
    <div class="small muted">Copies <span class="mono">${form.src}</span> as it is now, edits included. The build output isn't copied — the fork rebuilds its own.</div>
    <div class="sx-form">
      <${Row} label="Location:"><div class="row">
        <${Field} value=${parent} onChange=${(v) => { setParent(v); setErr(""); }} mono cls="grow" />
        <${Button} drop onClick=${async () => { const x = await call("shellx.browse_location", parent); if (x) setParent(x); }}>Browse...<//></div><//>
      <${Row} label="Folder name:"><${Field} value=${name} onChange=${(v) => { setName(v); setErr(""); }} autoFocus bad=${!!name && BAD_NAME.test(name)} /><//>
    </div>
    <div class="small muted mono ellip" title=${dest}>${dest}</div>
    <${ErrorNote} text=${err} />
  <//>`;
}
registerDialog("project_save_as", SaveAsDialog);

// ------------------------------------------------ Project properties
function PropertiesDialog({ close, folder }) {
  const sx = useNs("shellx");
  const [p, setP] = useState(null);
  const [notes, setNotes] = useState("");
  const closer = useRef(close);
  const [uid, onClose] = useWin(() => closer.current());
  const load = () => call("shellx.properties_state", folder || null).then((r) => {
    if (!r) { close(); return; }
    setP(r); setNotes(r.notes || "");
  });
  useEffect(() => { load(); }, []);
  if (!p) return null;
  const sizes = sx.props && sx.props.folder === p.folder ? sx.props.sizes : "Measuring sizes…";
  const saveAndClose = async () => {
    if (p.anchored) await call("shellx.properties_save_notes", p.folder, notes);
    close();
  };
  closer.current = saveAndClose;
  const archive = async () => {
    if (p.anchored) await call("shellx.properties_save_notes", p.folder, notes);
    const started = await call("shellx.project_archive", p.folder);
    if (started) close();
  };
  const changeBuild = async () => {
    if (await call("shellx.properties_change_build", p.folder)) load();
  };
  return html`<${Modal} title="Project properties" icon="folder" wide onClose=${onClose} cls=${uid}
    footer=${html`<${Button} onClick=${() => call("shellx.properties_delete_build", p.folder)}>Delete build<//>
      ${p.anchored ? html`<${Button} onClick=${changeBuild}>Change build location...<//>` : null}
      ${p.anchored && !p.archived ? html`<${Button} kind="danger" onClick=${archive}>Archive...<//>` : null}
      <span class="grow"></span>
      <${Button} kind="primary" onClick=${saveAndClose}>Close<//>`}>
    <div class="sx-form kvs">
      <${Row} label="Location:"><${PathLink} path=${p.folder} /><//>
      <${Row} label="Manufacturer:">${p.game}<//>
      <${Row} label="Stock image:"><span class="mono small sx-wrap">${p.stock}</span><//>
      <${Row} label="Build location:"><${PathLink} path=${p.build_dir} /><//>
      <${Row} label="Saved with:">${p.saved_with}<//>
    </div>
    <div class="small muted">${sizes}</div>
    <label class="lbl" for="sx-notes">Notes:</label>
    <textarea id="sx-notes" class="area" rows="5" value=${notes} disabled=${!p.anchored}
      onInput=${(e) => setNotes(e.target.value)}></textarea>
    ${!p.anchored ? html`<div class="small muted">(notes are stored in the project anchor — extract or stage a change first)</div>` : null}
  <//>`;
}
registerDialog("project_properties", PropertiesDialog);

// --------------------------------------------------- Change history
// PAD-2343: the states kept of the project (shellx.tm, shellx_timemachine.py), newest first by day, each with what
// changed up to it and the way back to it; the history's older lines, from before the first of them, stay below.
function HistoryPoint({ p, busy }) {
  const [open, setOpen] = useState(false);
  const lines = p.lines || [];
  const shown = open ? lines : lines.slice(-6);
  const hidden = lines.length - shown.length + (p.more || 0);
  return html`<div class=${cx("sx-tm-row", p.now && "now", p.why_not && "off")}>
    <div class="sx-tm-at mono">${p.at}</div>
    <div class="sx-tm-what">
      ${p.now ? html`<b>How the project is now</b>` : null}
      ${(p.marks || []).map((m) => html`<span class="sx-tm-mark">${m}</span>`)}
      <span class="sx-tm-kinds">${(p.what || []).length ? p.what.join(", ") : "The project's own notes and settings"}</span>
      ${shown.map((l) => html`<div class="sx-tm-line">${l}</div>`)}
      ${hidden > 0 ? html`<button class="sx-link small" onClick=${() => setOpen(true)} disabled=${open}>${open ? `${hidden} more in the text file` : `${hidden} more`}</button>` : null}
      ${p.why_not ? html`<div class="small muted">${p.why_not}</div>` : null}
    </div>
    ${p.now ? null : html`<${Button} sm disabled=${busy || !!p.why_not} onClick=${() => call("shellx.tm_go", p.id)}>Go back to this point<//>`}
  </div>`;
}

function HistoryDialog({ close, path }) {
  const sx = useNs("shellx") || {};
  const shell = useNs("shell") || {};
  const tm = sx.tm;
  const [uid, onClose] = useWin(close);
  useEffect(() => { call("shellx.tm_open"); return () => { call("shellx.tm_close"); }; }, []);
  const pts = (tm && tm.points) || [];
  const old = (tm && tm.old_lines) || [];
  const busy = !tm || tm.busy || !!shell.running || !!sx.job;
  const days = [];
  pts.forEach((p) => {
    if (!days.length || days[days.length - 1].day !== p.day) days.push({ day: p.day, rows: [] });
    days[days.length - 1].rows.push(p);
  });
  const limits = [...((tm && tm.limits) || []).map((n) => ({ value: String(n), label: `${n} GB` })), { value: "0", label: "Off" }];
  return html`<${Modal} title="Change history" icon="list" xwide onClose=${onClose} cls=${uid}
    footer=${html`<${Button} icon="external" disabled=${!tm || !tm.log} onClick=${() => call("shellx.open_in_viewer", path)}>Open in text viewer<//>
      <${Button} kind="primary" onClick=${close}>Close<//>`}>
    <div class="sx-tm-top">
      <div class="small muted grow">PAD keeps how the project was as you work. Going back changes the whole project, and how it is now is kept too, so you can return.</div>
      ${tm && tm.limits ? html`<label class="sx-tm-limit small" ...${tip("The most the kept states may take on this disk. When it is full, the oldest go first.")}>
        <span>${tm.size} kept, at most</span>
        <${Select} sm value=${String(tm.limit)} options=${limits} disabled=${busy} width=${84}
          onChange=${(v) => call("shellx.tm_limit", Number(v))} /></label>` : null}
    </div>
    ${tm && tm.note ? html`<${Note} kind="err">${tm.note}<//>` : null}
    ${tm && tm.limits && !tm.limit ? html`<${Note}>No earlier states are kept for this project. Pick a size above to keep them from now on.<//>` : null}
    ${!tm || (tm.busy && !pts.length) ? html`<div class="row"><${Spinner} /><span class="muted">Loading…</span></div>`
      : html`<div class="sx-tm-list">
        ${days.map((d) => html`<div class="sx-tm-day" key=${d.day}><div class="sx-tm-dayname">${d.day}</div>
          ${d.rows.map((p) => html`<${HistoryPoint} key=${p.id} p=${p} busy=${busy} />`)}</div>`)}
        ${old.length ? html`<div class="sx-tm-day"><div class="sx-tm-dayname">Before the first state kept</div>
          <pre class="sx-logview mono">${old.slice().reverse().join("\n")}</pre></div>` : null}
      </div>`}
  <//>`;
}
registerDialog("project_history", HistoryDialog);

// ------------------------------------------------------- Projects…
// projects_ui.open_manager: a plain Toplevel (no grab), so it floats and the
// app stays usable behind it (Open a project and watch its tabs load with
// the list still up); the columns drag wider, like the Treeview's.
function ManagerDialog({ close }) {
  const dup = useSingleton("project_manager", close);
  const sx = useNs("shellx");
  const shell = useNs("shell");
  const [sel, setSel] = useState(null);
  const [widths, setWidths] = useState(null);
  useEffect(() => { if (!dup) call("shellx.manager_refresh"); }, []);
  useEvent("shellx_projects_changed", () => call("shellx.manager_refresh"), []);
  if (dup) return null;
  const rows = sx.pm_rows || [];
  const sizes = sx.pm_sizes || {};
  const ent = rows.find((r) => r.folder === sel) || null;
  const live = ent && !ent.missing;
  const running = !!shell.running;
  const cols = [
    { key: "folder", label: "Project", width: "minmax(0,3fr)", render: (r) => html`<span class="mono small ellip sx-cell" title=${r.folder}>${r.folder}</span>` },
    { key: "game", label: "Game", width: "minmax(0,1.3fr)", render: (r) => html`<span class="ellip sx-cell" title=${r.game}>${r.game}</span>` },
    { key: "size", label: "Size on disk", width: "110px", num: true, render: (r) => sizes[r.folder] || r.size },
    { key: "opened", label: "Last opened", width: "130px", render: (r) => html`<span class="mono small ellip sx-cell">${r.opened}</span>` },
    { key: "state", label: "State", width: "90px", render: (r) => r.state ? html`<span class=${r.state === "missing" ? "err-ink" : r.state === "archived" ? "info-ink" : "warn-ink"}>${r.state}</span>` : "" },
  ];
  return html`<${FloatWin} title="Projects" icon="list" onClose=${close} cls="sx-manager"
    footer=${html`<${Button} kind="primary" disabled=${!live || running} onClick=${() => call("shellx.manager_open", sel)}>Open<//>
      <${Button} disabled=${!live} onClick=${() => openDialog("project_properties", { folder: sel })}>Properties...<//>
      <${Button} disabled=${!live || running} onClick=${() => openDialog("project_save_as", { folder: sel })}>Save As (fork)...<//>
      <${Button} disabled=${!live || !ent.anchored || running} onClick=${() => call("shellx.project_archive", sel)}>Archive...<//>
      <${Button} disabled=${!live} onClick=${() => call("shellx.manager_reveal", sel)}>Reveal<//>
      <${Button} disabled=${!ent} onClick=${() => call("shellx.manager_remove", sel).then(() => setSel(null))}>Remove from list<//>
      <${Button} drop disabled=${!ent} onClick=${() => call("shellx.manager_locate", sel)}>Locate...<//>
      <span class="grow"></span><${Button} onClick=${close}>Close<//>`}>
    <${Table} columns=${cols} rows=${rows} rowKey=${(r) => r.folder} selected=${sel}
      onSelect=${(r) => setSel(r.folder)} onActivate=${(r) => { setSel(r.folder); if (!r.missing && !running) call("shellx.manager_open", r.folder); }}
      cls="card sx-fill" resizable widths=${widths} onResize=${setWidths}
      empty=${html`<div class="empty small">No projects yet: every folder the app opens or anchors lands here.</div>`} />
    <div class="small muted">${sx.pm_note || ""}</div>
  <//>`;
}
registerDialog("project_manager", ManagerDialog);

// ------------------------------------------------- File locations (PAD-2430)
// Where every file of the user's is stored, a row per use. A row menu opens it
// on one game file (slot); when it is open already, that call narrows it.
const FILE_KINDS = [{ value: "", label: "All" }, { value: "video", label: "Video" },
  { value: "audio", label: "Audio" }, { value: "image", label: "Images" }];

function FileLocationsDialog({ close, slot }) {
  const dup = useSingleton("project_files", close);
  const sx = useNs("shellx");
  const [find, setFind] = useState("");
  const [kind, setKind] = useState("");
  const [sel, setSel] = useState(null);
  const [widths, setWidths] = useState(null);
  const fl = sx.files;
  useEffect(() => {
    call("shellx.files_open", slot || null).then((r) => { if (!r) close(); });
    return dup ? undefined : () => { call("shellx.files_close"); };
  }, []);
  if (dup || !fl) return null;
  const all = fl.rows || [];
  const words = find.toLowerCase().split(/\s+/).filter(Boolean);
  const rows = all.filter((r) => (!fl.slot || r.slot === fl.slot) && (!kind || r.kind === kind)
    && words.every((w) => `${r.path} ${r.use} ${r.slot}`.toLowerCase().includes(w)));
  const gone = rows.filter((r) => r.missing).length;
  const show = (r) => call("shellx.files_reveal", r.path);
  const cur = rows.find((r) => r.id === sel);
  const menu = (r, i, e) => { setSel(r.id); openMenu({ x: e.clientX, y: e.clientY }, [
    { label: fl.reveal, onClick: () => show(r) },
    { label: "Copy path", onClick: () => copyText(r.path) },
  ]); };
  const cols = [
    { key: "file", label: "File", width: "minmax(0,1.3fr)", render: (r) => html`<span class="sx-file"><span class="ellip sx-cell" ...${tip(r.path)}>${r.file}</span>${r.missing
      ? html`<span class="chip err sm" ...${tip("This file is not where the project expects it.")}>missing</span>` : null}</span>` },
    { key: "use", label: "Used for", width: "minmax(0,1.1fr)", render: (r) => html`<span class="ellip sx-cell" ...${tip(r.use)}>${r.use}</span>` },
    { key: "slot", label: "Replaces", width: "minmax(0,1.2fr)", render: (r) => html`<span class="mono small ellip sx-cell sx-tail" ...${tip(r.slot)}><bdi dir="ltr">${r.slot}</bdi></span>` },
    { key: "folder", label: "Folder", width: "minmax(0,2fr)", render: (r) => html`<span class="mono small ellip sx-cell sx-tail" ...${tip(r.folder)}><bdi dir="ltr">${r.folder}</bdi></span>` },
  ];
  return html`<${FloatWin} title="File locations" icon="folder" onClose=${close} cls="sx-files"
    footer=${html`<${Button} kind="primary" disabled=${!cur} onClick=${() => show(cur)}>${fl.reveal}<//>
      <${Button} disabled=${!cur} onClick=${() => copyText(cur.path)}>Copy path<//>
      <span class="grow"></span><${Button} onClick=${close}>Close<//>`}>
    <div class="row">
      <${Field} value=${find} onChange=${setFind} placeholder="Search files and folders" cls="grow" />
      <${Seg} value=${kind} options=${FILE_KINDS} onChange=${setKind} />
    </div>
    ${fl.slot ? html`<div class="row"><span class="small ellip grow">Only the files for <span class="mono">${fl.slot}</span></span>
      <${Button} size="sm" onClick=${() => call("shellx.files_all")}>Show every file<//></div>` : null}
    <${Table} columns=${cols} rows=${rows} rowKey=${(r) => r.id} selected=${sel} cls="card sx-fill"
      onSelect=${(r) => setSel(r.id)} onActivate=${show} onContext=${menu}
      resizable widths=${widths} onResize=${setWidths}
      empty=${html`<div class="empty small">${fl.busy ? "Reading the project…" : all.length ? "No files match." : "You have not added any files to this project yet."}</div>`} />
    ${cur ? html`<div class="mono small sx-fullpath">${cur.path}</div>` : null}
    <div class="small muted">${fl.busy ? "" : `${rows.length} of ${all.length} files`}${gone ? `, ${gone} missing` : ""}</div>
  <//>`;
}
registerDialog("project_files", FileLocationsDialog);

// --------------------------------------------- Relink moved files
// projects_ui.open_relink: floating and non-modal like the manager; Return
// in "Where are those files now?" is Search (entry.bind("<Return>")).
function RelinkDialog({ close, folder }) {
  const dup = useSingleton("project_relink", close);
  const sx = useNs("shellx");
  const [ready, setReady] = useState(false);
  const [root, setRoot] = useState(null);
  const [widths, setWidths] = useState(null);
  const rl = sx.relink;
  useEffect(() => {
    if (dup) return;
    call("shellx.relink_open", folder || null).then((r) => { if (!r) close(); else setReady(true); });
    return () => { call("shellx.relink_close"); };
  }, []);
  if (dup || !ready || !rl) return null;
  const rootShown = root == null ? rl.root || "" : root;
  const search = (text) => call("shellx.relink_search", typeof text === "string" ? text : rootShown);
  const browse = async () => { const p = await call("shellx.relink_browse"); if (p) setRoot(p); };
  const cols = [
    { key: "file", label: "Replacement file", width: "minmax(0,1.3fr)", render: (r) => html`<span class="ellip sx-cell" title=${r.path}>${r.file}</span>` },
    { key: "slots", label: "Used by", width: "80px", num: true },
    { key: "found", label: "Found at", width: "minmax(0,2.4fr)", render: (r) => html`<span class=${cx("mono small ellip sx-cell", r.hit && "ok-ink")} title=${r.found}>${r.found}</span>` },
  ];
  return html`<${FloatWin} title="Relink moved files" icon="refresh" onClose=${close} cls="sx-relink"
    footer=${html`<${Button} onClick=${() => search()} disabled=${rl.done}>${rl.busy ? "Stop" : "Search"}<//>
      <${Button} kind="primary" disabled=${!rl.can_apply || rl.busy} onClick=${() => call("shellx.relink_apply")}>${rl.apply_label || "Relink"}<//>
      <span class="grow"></span><${Button} onClick=${close}>Close<//>`}>
    <div class="sx-p">${rl.head}</div>
    <div class="row" onKeyDown=${onEnter((t) => { if (rl.busy || rl.done) return; setRoot(t); search(t); })}>
      <span class="lbl nw">Where are those files now?</span>
      <${Field} value=${rootShown} onChange=${setRoot} mono cls="grow" disabled=${rl.busy} />
      <${Button} drop onClick=${browse} disabled=${rl.busy}>Browse...<//>
    </div>
    <${Table} columns=${cols} rows=${rl.rows || []} rowKey=${(r) => r.path} cls="card sx-fill"
      resizable widths=${widths} onResize=${setWidths}
      empty=${html`<div class="empty small">Nothing to re-point.</div>`} />
    <div class="small muted sx-wrap">${rl.status}</div>
  <//>`;
}
registerDialog("project_relink", RelinkDialog);

// --------------------------------------- Export replacement files (PAD-1015)
// Every file of the user's the project names, copied into one folder (Video,
// Audio, Images) with replacements.json beside them; floating like Relink.
function ExportFilesDialog({ close, folder }) {
  const dup = useSingleton("project_export_files", close);
  const sx = useNs("shellx");
  const [ready, setReady] = useState(false);
  const [dest, setDest] = useState(null);
  const [widths, setWidths] = useState(null);
  const ex = sx.export;
  useEffect(() => {
    if (dup) return;
    call("shellx.export_open", folder || null).then((r) => { if (!r) close(); else setReady(true); });
    return () => { call("shellx.export_close"); };
  }, []);
  if (dup || !ready || !ex) return null;
  const destShown = dest == null ? ex.dest || "" : dest;
  const commit = (t) => { setDest(null); call("shellx.export_set_dest", t); };
  // a folder typed and not yet committed is taken first (Export blurs the field)
  const run = async () => {
    if (dest != null) { await call("shellx.export_set_dest", dest); setDest(null); }
    call("shellx.export_run");
  };
  const browse = async () => { const p = await call("shellx.export_browse"); if (p) setDest(null); };
  const cols = [
    { key: "file", label: "File", width: "minmax(0,1.4fr)", render: (r) => html`<span class="ellip sx-cell" title=${r.path}>${r.file}</span>` },
    { key: "uses", label: "Used by", width: "80px", num: true },
    { key: "to", label: "Goes to", width: "minmax(0,1.6fr)", render: (r) => html`<span class="mono small ellip sx-cell" title=${r.to}>${r.to}</span>` },
    { key: "state", label: "", width: "110px", render: (r) => html`<span class=${cx("small", r.state === "already there" && "ok-ink")}>${r.state}</span>` },
  ];
  return html`<${FloatWin} title="Export replacements / backup modpack" icon="download" onClose=${close} cls="sx-export"
    footer=${html`<${Check} checked=${ex.repoint !== false} onChange=${(v) => call("shellx.export_set_repoint", v)}
        label="Use the copies in this project" title=${{ head: "Use the copies in this project", lines: [["On", "every slot is pointed at its copy, so the project builds from the export folder"], ["Off", "the project keeps using the files where they are now"]] }} />
      <span class="grow"></span>
      <${Button} kind="primary" disabled=${!ex.can_export && dest == null} onClick=${run}>Export<//>
      <${Button} onClick=${close}>Close<//>`}>
    <div class="sx-p">${ex.head}</div>
    <div class="row">
      <span class="lbl nw">Export into</span>
      <${Field} value=${destShown} onChange=${setDest} onCommit=${commit} mono cls="grow" />
      <${Button} drop onClick=${browse}>Browse...<//>
    </div>
    <${Table} columns=${cols} rows=${ex.rows || []} rowKey=${(r) => r.path} cls="card sx-fill"
      resizable widths=${widths} onResize=${setWidths}
      empty=${html`<div class="empty small">Nothing to export.</div>`} />
    <div class="small muted sx-wrap">${ex.status}</div>
  <//>`;
}
registerDialog("project_export_files", ExportFilesDialog);

// ------------------------------------------------------- Team (PAD-1236)
// Several PCs on one project: a team folder a sync service keeps the same on
// every PC, each part of the project owned by one member, who shares it; the
// others get it (webui/shellx_team.py, core/team_sync.py).  Floating like Export.
function TeamDialog({ close }) {
  const dup = useSingleton("project_team", close);
  const sx = useNs("shellx");
  const [ready, setReady] = useState(false);
  const [team, setTeam] = useState(null);
  const [name, setName] = useState(null);
  const [widths, setWidths] = useState(null);
  const tm = sx.team;
  useEffect(() => {
    if (dup) return;
    call("shellx.team_open").then((r) => { if (!r) close(); else setReady(true); });
    return () => { call("shellx.team_close"); };
  }, []);
  if (dup || !ready || !tm) return null;
  const teamShown = team == null ? tm.default_team || "" : team;
  const nameShown = name == null ? tm.default_name || "" : name;
  const browse = async () => { const p = await call("shellx.team_browse"); if (p) setTeam(p); };
  const join = async () => { if (await call("shellx.team_join", teamShown, nameShown)) { setTeam(null); setName(null); } };
  const busy = !!tm.busy || !!sx.job;
  if (!tm.joined) {
    return html`<${FloatWin} title="Team" icon="refresh" onClose=${close} cls="sx-team"
      footer=${html`<span class="grow"></span>
        <${Button} kind="primary" disabled=${!teamShown.trim() || !nameShown.trim()} onClick=${join}>Join<//>
        <${Button} onClick=${close}>Close<//>`}>
      <div class="sx-p">${tm.intro}</div>
      <div class="row">
        <span class="lbl nw">Team folder</span>
        <${Field} value=${teamShown} onChange=${setTeam} mono cls="grow" placeholder="A folder your sync service shares, e.g. OneDrive\\Godzilla team" />
        <${Button} drop onClick=${browse}>Browse...<//>
      </div>
      <div class="row">
        <span class="lbl nw">Your name</span>
        <${Field} value=${nameShown} onChange=${setName} cls="grow" />
      </div>
      <div class="small muted sx-wrap">The first person to join makes the team; the others pick the same folder on their PC, each with their own name. Then each takes the parts they work on.</div>
    <//>`;
  }
  const act = (r) => r.mine
    ? html`<${Button} size="sm" disabled=${busy} onClick=${() => call("shellx.team_let_go", r.key)}
        title=${{ head: "Let go", lines: [["Click", "nobody owns " + r.label + " until someone takes them; nobody gets yours from then on"]] }}>Let go<//>`
    : html`<${Button} size="sm" disabled=${busy} onClick=${() => call("shellx.team_take", r.key)}
        title=${{ head: "Take", lines: [["Click", r.owner ? "take " + r.label + " over from " + r.owner + ": from then on the others get yours" : "make " + r.label + " yours: you share them, the others get them"]] }}>Take<//>`;
  const cols = [
    { key: "label", label: "Part", width: "minmax(0,1fr)", render: (r) => html`<span class=${cx("sx-cell", r.mine && "ok-ink")}>${r.label}</span>` },
    { key: "owner", label: "Whose", width: "120px", render: (r) => html`<span class="ellip sx-cell notr">${r.mine ? "Yours" : r.owner || "Nobody"}</span>` },
    { key: "state", label: "", width: "minmax(0,2.2fr)", render: (r) => html`<span class=${cx("small ellip sx-cell", r.news && "acc-ink", r.changed_here && "warn-ink")} title=${r.state}>${r.state}</span>` },
    { key: "act", label: "", width: "90px", render: act },
  ];
  const who = (tm.members || []).map((m) => m.name + (m.me ? " (you)" : "")
    + (m.parts.length ? ": " + m.parts.join(", ") : ": no parts")
    + (m.shared ? ", shared " + m.shared : "") + (m.arriving ? ", still arriving here" : "")).join("  ·  ");
  return html`<${FloatWin} title="Team" icon="refresh" onClose=${close} cls="sx-team"
    footer=${html`<${Button} size="sm" disabled=${busy} onClick=${() => call("shellx.team_leave")}>Leave team<//>
      <span class="grow"></span>
      ${tm.busy ? html`<${Spinner} />` : null}
      <${Button} kind=${tm.news ? "primary" : ""} disabled=${busy || !tm.news} onClick=${() => call("shellx.team_get")}
        title=${{ head: "Get from the team", lines: [["Click", "put the parts other people shared since you last got them into this project; each part is replaced by its owner's"]] }}>Get from the team${tm.news ? " (" + tm.news + ")" : ""}<//>
      <${Button} kind=${tm.to_share && !tm.news ? "primary" : ""} disabled=${busy} onClick=${() => call("shellx.team_share")}
        title=${{ head: "Share my parts", lines: [["Click", "copy the parts you own to your folder in the team folder, for the others to get"]] }}>Share my parts<//>
      <${Button} onClick=${close}>Close<//>`}>
    <div class="row small">
      <span class="lbl nw">Team folder</span><span class="mono ellip grow notr" title=${tm.team}>${tm.team}</span>
      <span class="lbl nw">You</span><span class="notr">${tm.me}</span>
    </div>
    ${tm.git && tm.git_remote && !(tm.warnings || []).length ? html`<${Note} kind="info">Kept in step by Git: Share my parts pushes, the team is pulled every 30 seconds${tm.git_lfs ? ", videos, sounds and pictures go through Git LFS" : ""}.<//>` : null}
    ${(tm.warnings || []).map((w) => html`<${Note} kind="warn">${w}<//>`)}
    <${Table} columns=${cols} rows=${tm.parts || []} rowKey=${(r) => r.key} cls="card sx-fill"
      resizable widths=${widths} onResize=${setWidths}
      empty=${html`<div class="empty small">${tm.busy ? "Looking at the team folder…" : "Nothing here."}</div>`} />
    <div class="small muted sx-wrap notr">${who || "Nobody has joined yet."}</div>
  <//>`;
}
registerDialog("project_team", TeamDialog);

// ------------------------------------------- state-driven windows
// A project copy / archive in progress (projects_ui._ProgressDialog) and
// the update download (MainWindow.open_update_download_dialog).
export function ShellxOverlays() {
  const sx = useNs("shellx");
  const job = sx.job;
  const dl = sx.download;
  return html`
    ${job ? html`<div class="scrim"><div class="modal" role="dialog" aria-modal="true" aria-label=${job.title}>
      <div class="hd"><span class="h2">${job.title}</span></div>
      <div class="bd"><div class="msg">${job.text}</div>
        <${Progress} pct=${Math.round((job.frac || 0) * 100)} />
        <div class="small muted ellip" title=${job.detail}>${job.cancelling ? "Canceling…" : job.detail || " "}</div></div>
      <div class="ft"><${Button} disabled=${job.cancelling} onClick=${() => call("shellx.job_cancel", job.id)}>Cancel<//></div>
    </div></div>` : null}
    ${dl ? html`<div class="scrim"><div class="modal" role="dialog" aria-modal="true" aria-label="Downloading update">
      <div class="hd"><${Icon} name="download" cls="lg" /><span class="h2">Downloading update</span></div>
      <div class="bd"><div class="msg">${dl.text}</div>
        <${Progress} pct=${dl.pct || 0} busy=${dl.pct == null} />
        <div class="small muted">${dl.detail}</div></div>
      <div class="ft"><${Button} kind="danger" disabled=${dl.cancelling} onClick=${() => call("shellx.download_cancel")}>Cancel<//></div>
    </div></div>` : null}`;
}

// ------------------------------------------------------- Animal shelters
// PAD-754: the paw chip's window.  The app takes no money; people report
// what they gave to an animal shelter near them and the total everyone sees
// grows (webui/shellx_donations.py, core/donations.py).  `auto` is the
// once-only opening after a user's first card write.  Where the shelter is
// (country, state or province, both optional) feeds the Top places board.
//
// The page (PAD-2307): a dot-matrix display like a 90s pinball machine's
// leads it (shellx_dmd.js) and plays the total as a score, the next goal,
// the newest milestone, the top place and the latest gift; a milestone is
// celebrated on it once, and an entry landing is its jackpot.  Under it the
// total on slot reels with the milestone track, then the proof: recent
// gifts, the top places on a podium, the tile map.  The right column is
// the giving: the form with quick amounts, the "no money changes hands"
// note, and the Yours list.  An entry is confirmed before it goes ("Is
// that right?"), and the Yours list takes one back (the service keeps a
// token per entry for the app that added it) and refills the form with it.
// Colours are the app's tokens, so both themes carry it; the display is
// amber on black in both.  When the app holds still, so does all of it.

// a name's hue for its initials circle: the same name, the same colour
function nameHue(name) {
  let h = 0;
  for (const ch of String(name)) h = (h * 31 + ch.charCodeAt(0)) % 360;
  return h;
}
function initials(name) {
  const parts = String(name).trim().split(/\s+/).filter(Boolean);
  if (!parts.length) return "";
  return (parts[0][0] + (parts.length > 1 ? parts[parts.length - 1][0] : "")).toUpperCase();
}
const SYMBOL = { USD: "$", EUR: "€", GBP: "£", JPY: "¥", CAD: "CA$", AUD: "A$", NZD: "NZ$", BRL: "R$", MXN: "MX$" };
function money(amount, currency) {
  const n = Number(amount);
  const text = Number.isInteger(n) ? n.toLocaleString("en-US") : n.toFixed(2);
  return (SYMBOL[currency] || currency + " ") + text;
}

// one slot reel: a strip of digits that always spins forward at least a
// full turn to land on its digit
const REEL_LEN = 40;
const REEL_DIGITS = Array.from({ length: REEL_LEN }, (_, i) => i % 10);
function Reel({ digit, delay }) {
  const ref = useRef({ pos: 0 });
  const [pos, setPos] = useState(0);
  const [go, setGo] = useState(false);
  useEffect(() => {
    const cur = ref.current.pos;
    let step = ((digit - (cur % 10)) + 10) % 10;
    if (step === 0) step = 10;
    if (cur + step < REEL_LEN) {
      ref.current.pos = cur + step; setGo(true); setPos(cur + step);
    } else {                                 // wrap unseen, then spin
      ref.current.pos = cur % 10; setGo(false); setPos(cur % 10);
      requestAnimationFrame(() => requestAnimationFrame(() => {
        ref.current.pos = (cur % 10) + step; setGo(true); setPos((cur % 10) + step);
      }));
    }
  }, [digit]);
  return html`<span class="sx-don-reel"><span class=${"strip" + (go ? " go" : "")}
      style=${"transform:translateY(" + (-pos) + "em);transition-delay:" + delay + "ms"}>${REEL_DIGITS.map((n) => html`<span>${n}</span>`)}</span></span>`;
}
function Odometer({ text }) {
  let n = 0;
  return html`<span class="sx-don-total mono notr" aria-label=${text}>${[...String(text)].map((ch) =>
    /[0-9]/.test(ch) ? html`<${Reel} digit=${Number(ch)} delay=${90 * n++} />` : html`<span>${ch}</span>`)}</span>`;
}

// the tile maps: a square per country (the list core/donations.py knows)
// and per US state, placed roughly where it sits, lit by what was given
// there.  [column, row].
const WORLD_TILES = {
  CA: [2, 1], US: [2, 2], MX: [2, 3], BR: [4, 5], AR: [4, 6],
  IE: [6, 1], GB: [7, 1], NL: [8, 1], DK: [9, 1], NO: [9, 0], SE: [10, 0], FI: [11, 0],
  FR: [7, 2], BE: [8, 2], DE: [9, 2], PL: [10, 2], CZ: [10, 3],
  PT: [6, 3], ES: [7, 3], CH: [8, 3], AT: [9, 3], HU: [11, 3], IT: [9, 4], GR: [11, 4],
  IL: [12, 4], AE: [13, 4], IN: [14, 4], ZA: [10, 7], KR: [15, 2], JP: [16, 2],
  SG: [15, 5], AU: [16, 6], NZ: [17, 7],
};
const WORLD_COLS = 18, WORLD_ROWS = 8;
const US_TILES = {
  AK: [0, 0], ME: [11, 0], WI: [6, 1], VT: [10, 1], NH: [11, 1],
  WA: [1, 2], ID: [2, 2], MT: [3, 2], ND: [4, 2], MN: [5, 2], IL: [6, 2], MI: [7, 2], NY: [9, 2], MA: [10, 2], RI: [11, 2],
  OR: [1, 3], NV: [2, 3], WY: [3, 3], SD: [4, 3], IA: [5, 3], IN: [6, 3], OH: [7, 3], PA: [8, 3], NJ: [9, 3], CT: [10, 3],
  CA: [1, 4], UT: [2, 4], CO: [3, 4], NE: [4, 4], MO: [5, 4], KY: [6, 4], WV: [7, 4], VA: [8, 4], MD: [9, 4], DE: [10, 4],
  AZ: [2, 5], NM: [3, 5], KS: [4, 5], AR: [5, 5], TN: [6, 5], NC: [7, 5], SC: [8, 5], DC: [9, 5],
  OK: [4, 6], LA: [5, 6], MS: [6, 6], AL: [7, 6], GA: [8, 6],
  HI: [0, 7], TX: [4, 7], FL: [8, 7],
};
const US_COLS = 12, US_ROWS = 8;
function TileMap({ tiles, cols, rows, data }) {
  const by = new Map((data || []).map((d) => [d.code, d]));
  const top = data && data.length ? data[0].usd : 0;
  return html`<div class="sx-don-map" style=${"grid-template-columns:repeat(" + cols + ",1fr);grid-template-rows:repeat(" + rows + ",1fr)"}>
    ${Object.keys(tiles).map((code) => {
      const d = by.get(code);
      const k = d && top ? Math.max(0.18, Math.sqrt(d.usd / top)) : 0;
      return html`<div class=${"sx-don-tile" + (d ? " lit" : "") + (k > 0.7 ? " hot" : "")} key=${code}
          style=${"grid-column:" + (tiles[code][0] + 1) + ";grid-row:" + (tiles[code][1] + 1) + ";--k:" + k.toFixed(2)}
          ...${d ? tip(d.label + " · " + d.amount + " · " + d.count + (d.count === 1 ? " donation" : " donations")) : {}}>
        <i></i><span class="notr">${code}</span></div>`;
    })}
  </div>`;
}

// the quick amounts under the amount box: they only fill it in
const QUICK = [10, 25, 50, 100];
const QUICK_X = { JPY: 100, MXN: 20, BRL: 5 };

function Avatar({ name }) {
  if (!name || name === "Anonymous") {
    return html`<span class="sx-don-av anon"><${Icon} name="paw" /></span>`;
  }
  return html`<span class="sx-don-av notr" style=${"--h:" + nameHue(name)}>${initials(name)}</span>`;
}

function Podium({ places }) {
  const slots = [places[1], places[0], places[2]];
  const cls = ["p2", "p1", "p3"];
  const rank = [2, 1, 3];
  return html`<div class="sx-don-podium">
    ${slots.map((p, i) => html`<div class=${"sx-don-step " + cls[i] + (p ? "" : " empty")}>
      ${p ? html`<span class="who notr ellip" ...${tip(p.where)}>${p.where}</span>
        <span class="amt mono notr">${p.amount}</span>` : html`<span class="who dim">—</span>`}
      <div class="blk"><span class="mono">${rank[i]}</span></div>
    </div>`)}
  </div>`;
}

function DonationsDialog({ close, auto = false }) {
  const sx = useNs("shellx");
  const d = sx.donations || {};
  const [uid, onClose] = useWin(close);
  const [amount, setAmount] = useState("");
  const [currency, setCurrency] = useState(d.currency || "USD");
  const [shelter, setShelter] = useState("");
  const [country, setCountry] = useState(d.country || "");
  const [region, setRegion] = useState(d.region || "");
  const [name, setName] = useState(d.name || "");
  const [showName, setShowName] = useState(true);
  const [err, setErr] = useState(null);
  const [busy, setBusy] = useState(false);
  const [stage, setStage] = useState("form");    // form | confirm
  const [added, setAdded] = useState(0);
  const [hit, setHit] = useState(null);          // the jackpot: {text: "+$30", held}
  const [cheer, setCheer] = useState(null);      // the milestone the display is celebrating
  const [mapOf, setMapOf] = useState("world");   // world | us
  const [hist, setHist] = useState(null);        // null, or {rows, total, next, busy, err}
  const loadHistory = async (offset) => {
    setHist((h) => ({ ...(h || { rows: [], total: 0, next: null }), busy: true, err: null }));
    const r = await call("shellx.donations_history", offset || 0);
    if (!r) { setHist((h) => ({ ...h, busy: false, err: "Couldn't reach the list just now." })); return; }
    setHist((h) => ({ rows: offset ? [...(h ? h.rows : []), ...r.rows] : r.rows, total: r.total, next: r.next, busy: false, err: null }));
  };
  useEffect(() => { call("shellx.donations_open", auto); }, []);
  useEffect(() => {
    if (!hit) return undefined;
    const id = setTimeout(() => setHit(null), still() ? 2500 : 9000);   // the display ends it sooner
    return () => clearTimeout(id);
  }, [hit]);
  // a milestone this install has not seen fall: play it once, and say so
  // at once, so closing the window mid-show does not play it again
  useEffect(() => {
    if (!d.cheer || cheer) return;
    setCheer(d.cheer);
    call("shellx.donations_cheered", d.cheer.usd);
  }, [d.cheer ? d.cheer.usd : 0]);
  const review = () => {
    setErr(null);
    const n = Number(String(amount).replace(/[^0-9.]/g, ""));
    if (!String(amount).trim() || !isFinite(n) || n <= 0) { setErr("Enter the amount you gave."); return; }
    setStage("confirm");
  };
  const submit = async () => {
    setBusy(true);
    const r = await call("shellx.donations_submit", amount, currency, shelter, name, showName, country, region);
    setBusy(false);
    setStage("form");
    if (!r) return;                       // the toast said what was wrong
    const n = Number(String(amount).replace(/[^0-9.]/g, ""));
    setHit({ text: "+" + money(n, currency), held: n * ((d.rates || {})[currency] || 1) > (d.hold_over || 299) });
    setAdded((k) => k + 1); setAmount(""); setShelter("");
  };
  const takeBack = async (row) => {
    const e = await call("shellx.donations_remove", row.key);
    if (!e) return;
    setAmount(String(e.amount || "")); setCurrency(e.currency || "USD");
    setShelter(e.shelter || ""); setCountry(e.country || ""); setRegion(e.region || "");
    setName(e.name || ""); setShowName(e.show_name !== false);
    setStage("form"); setErr(null);
  };
  const recent = d.recent || [];
  const places = d.places || [];
  const mine = d.mine || [];
  const map = d.map || { world: [], us: [], elsewhere: null };
  const rest = places.slice(3, 10);
  const top = places.length ? places[0].usd : 0;
  const n = Number(String(amount).replace(/[^0-9.]/g, ""));
  const big = n * ((d.rates || {})[currency] || 1) > (d.hold_over || 299);   // checked by hand first
  const countryName = ((d.countries || []).find((c) => c.value === country) || {}).label || "";
  const where = country ? (region ? region + ", " + (country === "US" ? "US" : countryName) : countryName) : "";
  if (hist) {
    // every donation, newest first, a page at a time
    return html`<${Modal} title="All donations" icon="paw" wide onClose=${onClose} cls=${"sx-don " + uid}
      footer=${html`<span class="grow small dim notr">${hist.total ? hist.rows.length + " of " + hist.total : ""}</span>
        <${Button} onClick=${() => setHist(null)}>Back<//><${Button} kind="primary" onClick=${close}>Close<//>`}>
      <div class="sx-don-hist">
        <table class="sx-don-list sx-don-hist-table"><thead><tr><th>When</th><th>Who</th><th>Shelter</th><th></th></tr></thead><tbody>
          ${hist.rows.map((r, i) => html`<tr key=${i}>
            <td class="muted notr">${r.date}</td>
            <td><${Avatar} name=${r.name} /><span class="notr ellip">${r.name}</span></td>
            <td class="muted notr ellip" ...${tip(r.where ? r.shelter + " (" + r.where + ")" : r.shelter)}>${r.shelter}${r.where ? html` <span class="dim">· ${r.where}</span>` : null}</td>
            <td class="mono notr">${r.amount}</td></tr>`)}
          ${!hist.rows.length && !hist.busy ? html`<tr><td class="muted" colspan="4">${hist.err || "Nothing reported yet."}</td></tr>` : null}
        </tbody></table>
        ${hist.err && hist.rows.length ? html`<span class="small err-ink">${hist.err}</span>` : null}
        ${hist.busy ? html`<span class="small muted">Loading…</span>`
          : hist.next != null ? html`<div><${Button} onClick=${() => loadHistory(hist.next)}>Load more<//></div>` : null}
      </div>
    <//>`;
  }
  // what the dot display plays, and the figures it prints
  const show = stage === "confirm" ? "confirm" : hit ? "thanks" : cheer ? "celebrate" : "attract";
  const dmd = {
    known: !!d.known, totalText: d.total_text || "", toGo: d.to_go_text || "", nextText: d.next_text || "",
    milestone: d.newest || null, cheer, top: places[0] || null, places: places.slice(0, 4),
    latest: recent[0] ? { amount: recent[0].amount, where: recent[0].where || recent[0].shelter } : null,
    amount: money(n || 0, currency), hit: hit ? hit.text : "", held: !!(hit && hit.held),
  };
  const showDone = () => { if (hit) setHit(null); else if (cheer) setCheer(null); };
  const quick = QUICK.map((v) => v * (QUICK_X[currency] || 1));
  return html`<${Modal} title="Donate to an animal shelter" icon="paw" wide onClose=${onClose} cls=${"sx-don " + uid}
    footer=${html`<${Button} kind="ghost" onClick=${() => loadHistory(0)} disabled=${!d.known}>All donations<//>
      <${Button} kind="ghost" onClick=${() => call("shellx.open_github")}
          ...${tip("Opens PAD's page on GitHub. A star there helps other machine owners find the app, and costs nothing.")}><${Icon} name="star" />Star on GitHub<//>
      <span class="grow small dim wrap">${d.offline ? "The total can't be reached right now; this is the last it answered." : ""}</span>
      <${Button} onClick=${() => call("shellx.donations_refresh")}>Refresh<//><${Button} kind="primary" onClick=${close}>Close<//>`}>
    <div class="sx-don-layout">
      <div class="sx-don-show">
        <${Dmd} show=${show} data=${dmd} onDone=${showDone}
          label=${d.known ? "A dot display showing the tally: " + d.total_text + " given to animal shelters." : "A dot display for the tally."} />
        <div class="sx-don-goal">
          <div class="sx-don-hero">
            <${Odometer} text=${d.known ? d.total_text : "—"} />
            <span class="stack" style="gap:2px">
              <span class="small muted">${d.known ? "raised by PAD users" : "No total yet."}</span>
              ${d.known ? html`<span class="chip acc sm notr" style="align-self:flex-start">${d.count_text}</span>` : null}
            </span>
            <span class="grow"></span>
            ${d.to_go_amount ? html`<span class="sx-don-togo">
              <b class="mono notr">${d.to_go_amount}</b>
              <span class="small muted">to go to reach <span class="notr">${d.next_text}</span></span>
            </span>` : null}
          </div>
          <div class="sx-don-steps" role="list" aria-label="Milestones">
            ${(d.ladder || []).map((c, i) => html`<div class=${"sx-don-step-m " + c.state} role="listitem">
              ${i ? html`<i class="ln"></i>` : null}
              <span class="sx-don-dot">${c.state === "reached" ? html`<${Icon} name="check" />` : c.state === "next" ? html`<${Icon} name="paw" />` : html`<b></b>`}</span>
              <span class="lbl mono notr">${c.text}</span>
              <span class="sub">${c.state === "reached" ? (c.date ? html`reached <span class="notr">${c.date}</span>` : "reached") : c.state === "next" ? "next up" : "later"}</span>
            </div>`)}
          </div>
        </div>
        <div class="sx-don-proof">
          <div class="sx-don-main stack" style="gap:6px">
            <span class="small muted sx-don-h">Recent</span>
            <table class="sx-don-list"><tbody>
              ${recent.length ? recent.map((r) => html`<tr>
                  <td><${Avatar} name=${r.name} /><span class="notr ellip">${r.name}</span></td>
                  <td class="muted notr ellip" ...${tip(r.where ? r.shelter + " (" + r.where + ")" : r.shelter)}>${r.shelter}${r.where ? html` <span class="dim">· ${r.where}</span>` : null}</td>
                  <td class="mono notr">${r.amount}</td></tr>`)
                : html`<tr><td class="muted" colspan="3">${d.known ? "Nothing reported yet. Be the first." : "No entries yet."}</td></tr>`}
            </tbody></table>
          </div>
          ${places.length ? html`<div class="sx-don-side stack" style="gap:8px">
            <span class="small muted sx-don-h">Top places</span>
            <${Podium} places=${places} />
            ${rest.length ? html`<div class="sx-don-places">
              ${rest.map((p, i) => html`<div class="sx-don-place">
                <span class="mono dim">${i + 4}</span>
                <span class="notr ellip" ...${tip(p.where)}>${p.where}</span>
                <div class="sx-bar"><i style=${"width:" + (top ? Math.max(4, Math.round(100 * p.usd / top)) : 0) + "%"}></i></div>
                <span class="mono notr">${p.amount}</span>
              </div>`)}
            </div>` : null}
          </div>` : null}
          ${map.world.length ? html`<div class="sx-don-mapcol stack" style="gap:8px">
            <div class="row sx-don-map-head">
              <span class="small muted sx-don-h">Map</span>
              <span class="grow"></span>
              ${map.us.length ? html`<span class="sx-don-map-pick">
                <${Button} size="sm" kind=${mapOf === "world" ? "primary" : ""} onClick=${() => setMapOf("world")}>World<//>
                <${Button} size="sm" kind=${mapOf === "us" ? "primary" : ""} onClick=${() => setMapOf("us")}>United States<//>
              </span>` : null}
            </div>
            ${mapOf === "us" && map.us.length
              ? html`<${TileMap} tiles=${US_TILES} cols=${US_COLS} rows=${US_ROWS} data=${map.us} />`
              : html`<${TileMap} tiles=${WORLD_TILES} cols=${WORLD_COLS} rows=${WORLD_ROWS} data=${map.world} />`}
            <span class="small muted">${mapOf === "us" && map.us.length
              ? (map.us.length + (map.us.length === 1 ? " state" : " states") + " so far. Brighter is more.")
              : (map.world.length + (map.world.length === 1 ? " country" : " countries") + " so far. Brighter is more.")}${map.elsewhere ? html` <span class="notr">${map.elsewhere.amount}</span> from somewhere else.` : null}</span>
          </div>` : null}
        </div>
      </div>
      <div class="sx-don-give stack" style="gap:12px">
        <p class="sx-p sx-don-pitch">${auto ? "Your card is written. " : ""}If PAD saved you money or time, give some of it to an animal shelter near you, then tell me here so it counts toward the tally.</p>
        <div class="card sx-don-form stack" style="gap:8px">
          ${stage === "confirm" ? html`
            <span class="h2">Is that right?</span>
            <div class="sx-don-confirm stack" style="gap:4px">
              <span class="sx-don-confirm-amt mono notr">${money(n, currency)}</span>
              <span class="small">${shelter.trim() ? html`to <b class="notr">${shelter.trim()}</b>` : "to an animal shelter"}${where ? html` in <span class="notr">${where}</span>` : null}</span>
              <span class="small muted">${name.trim() && showName ? html`listed as <span class="notr">${name.trim()}</span>` : "listed as Anonymous"}</span>
            </div>
            ${big ? html`<span class="small warn-ink wrap">An entry over $${(d.hold_over || 299).toLocaleString("en-US")} is checked by hand before it counts, so the total moves later.</span>` : null}
            <span class="small muted wrap">Nothing is charged. This only adds what you already gave to the tally everyone sees. You can take it back from the Yours list below.</span>
            <${Button} kind="primary" cls="sx-don-cta" onClick=${submit} disabled=${busy}>Yes, add it<//>
            <${Button} kind="ghost" onClick=${() => setStage("form")} disabled=${busy}>Edit<//>`
          : html`
            <span class="h2">I gave, on my own</span>
            <div class="row" style="gap:6px">
              <${Select} value=${currency} options=${d.currencies || ["USD"]} onChange=${setCurrency} width=${84} />
              <${Field} value=${amount} onChange=${setAmount} placeholder="25" mono width=${96} autoFocus bad=${!!err} />
            </div>
            <div class="sx-don-quick" role="group" aria-label="Quick amounts">
              ${quick.map((q) => html`<${Button} size="sm" kind=${Number(amount) === q ? "primary" : ""} key=${q}
                  onClick=${() => { setAmount(String(q)); setErr(null); }}><span class="mono notr">${money(q, currency)}</span><//>`)}
            </div>
            <${Field} value=${shelter} onChange=${setShelter} placeholder="Shelter (optional)" maxLength=${80} />
            <${Select} value=${country} options=${d.countries || [{ value: "", label: "Country (optional)" }]} onChange=${setCountry} cls="sx-don-country" />
            <${Field} value=${region} onChange=${setRegion} placeholder="State or province (optional)" maxLength=${40} disabled=${!country} />
            <${Field} value=${name} onChange=${setName} placeholder="Your name (optional)" maxLength=${40} />
            <${Check} checked=${showName} onChange=${setShowName} label="Show my name in the list" />
            ${err ? html`<span class="small err-ink">${err}</span>` : null}
            <${Button} kind="primary" cls="sx-don-cta" onClick=${review} disabled=${busy}><${Icon} name="paw" />Add to the tally<//>
            ${added ? html`<span class="small ok-ink">Thank you.</span>` : null}
            <span class="small muted wrap">Honor system. No payment here, and nothing else about you is sent.</span>`}
        </div>
        <div class="sx-don-nomoney" role="note">
          <${Icon} name="info" />
          <div><b>No money changes hands here.</b> PAD doesn't take donations, and nothing is charged or processed. You give directly to any animal shelter you choose, on your own terms. This window only keeps a running tally of what people say they gave.</div>
        </div>
        ${mine.length ? html`<div class="stack" style="gap:4px"><span class="small muted sx-don-h">Yours</span>
          <div class="sx-don-mine">
            ${mine.map((m) => html`<div class="sx-don-mine-row" key=${m.key}>
              <span class="mono notr">${m.amount}</span>
              <span class="small muted ellip notr" ...${tip(m.shelter + (m.where ? " (" + m.where + ")" : ""))}>${m.shelter || "an animal shelter"}${m.where ? " · " + m.where : ""}</span>
              ${m.pending ? html`<span class="chip warn sm">waiting</span>` : m.held ? html`<span class="chip info sm" ...${tip("Checked by hand before it counts.")}>in review</span>` : html`<span></span>`}
              <${Button} kind="ghost" size="sm" icon="x" ...${tip("Takes this entry off the tally and puts it back in the form, so you can fix it.")} onClick=${() => takeBack(m)} />
            </div>`)}
          </div></div>` : null}
      </div>
    </div>
  <//>`;
}
registerDialog("donations", DonationsDialog);

// ------------------------------------------------------------ report a problem
// PAD-780: what happened in the user's words, the facts the developer
// always asks for next, an optional picture, the whole record to read
// before it goes, then Send (the app's service) or Save as a file
// (webui/shellx_report.py, core/problem_report.py).  `prefill` is the
// error box's words when its own link opened this.
// PAD-975: Ctrl+V with a picture on the clipboard (Win+Shift+S, Print
// Screen, a copied image or picture file) adds it, the same as one picked
// from disk.  The page reads the picture off the paste when the webview
// hands it over; when the paste carries neither a picture nor text, the
// app reads the clipboard itself.  A text paste goes through untouched.
// `rid` empty is the report's picture, otherwise a file of that answer.
function pastePicture(e, rid, onErr) {
  const cd = e.clipboardData;
  const items = cd && cd.items ? Array.from(cd.items) : [];
  const img = items.find((it) => it.kind === "file" && /^image\//.test(it.type || ""));
  const send = (b64) => call("shellx.report_paste", b64, rid || "")
    .catch((x) => onErr(x && x.message ? x.message : String(x)));
  if (img) {
    const file = img.getAsFile();
    if (!file) return;
    e.preventDefault();
    const rd = new FileReader();
    rd.onload = () => send(String(rd.result || ""));
    rd.onerror = () => send("");
    rd.readAsDataURL(file);
    return;
  }
  const words = cd ? cd.getData("text/plain") : "";
  if (words) return;
  // the paste itself is left alone: when the webview hid text too, the
  // box still gets it, and the app finds no picture and changes nothing
  send("");
}

function ReportDialog({ close, prefill = "" }) {
  const sx = useNs("shellx");
  const r = sx.report || {};
  const [uid, onClose] = useWin(close);
  const [info, setInfo] = useState(null);           // facts, log size, memory
  const [text, setText] = useState(prefill || "");
  const [name, setName] = useState("");
  const [hidePaths, setHidePaths] = useState(true);
  const [preview, setPreview] = useState(null);     // null, or the record's text
  const [showPreview, setShowPreview] = useState(false);
  const [err, setErr] = useState(null);
  const [busy, setBusy] = useState(false);
  const [hidden, setHidden] = useState(false);      // while the window is being shot
  const [sentId, setSentId] = useState(null);
  // PAD-1254: one of the user's own reports this is about ("" = something
  // new); the one waiting on their answer comes picked
  const [about, setAbout] = useState("");
  useEffect(() => {
    (async () => {
      const i = await call("shellx.report_open", prefill || "");
      if (!i) return;
      setInfo(i);
      setName(i.name || ""); setHidePaths(i.hide_paths !== false);
      if (i.prefill && !text) setText(i.prefill);
      if (i.about) setAbout(i.about);
    })();
  }, []);
  useEffect(() => {
    if (!showPreview) return undefined;
    const id = setTimeout(async () => {
      const p = await call("shellx.report_preview", text, name, hidePaths, about);
      if (p) setPreview(p.text);
    }, 300);
    return () => clearTimeout(id);
  }, [showPreview, text, name, hidePaths, about]);
  useEffect(() => {
    // the send finished off the loop: the service's answer, or why not
    if (!r.last || busy === false) return;
    setBusy(false);
    if (r.last.ok) setSentId(r.last.id || "sent");
    else setErr(r.last.error || "The report could not be sent.");
  }, [r.last, r.busy]);
  useEffect(() => {
    // anywhere in the window, the text box or not (PAD-975)
    if (sentId) return undefined;
    const onPaste = (e) => { setErr(null); pastePicture(e, "", setErr); };
    document.addEventListener("paste", onPaste);
    return () => document.removeEventListener("paste", onPaste);
  }, [sentId]);
  const picture = r.picture;
  // PAD-1795: the machine's logs, ticked when the machine answers
  const mach = r.machine && r.machine.machines && r.machine.machines.length ? r.machine : null;
  const act = async (fn) => {
    setErr(null);
    try { return await fn(); } catch (e) { setErr(e && e.message ? e.message : String(e)); return null; }
  };
  const pick = () => act(() => call("shellx.report_picture", "pick"));
  const clearPic = () => act(() => call("shellx.report_picture", "clear"));
  const shoot = async () => {
    setHidden(true);
    await act(() => call("shellx.report_capture"));
    setHidden(false);
  };
  const send = async () => {
    setErr(null); setBusy(true);
    const ok = await act(() => call("shellx.report_send", text, name, hidePaths, about));
    if (!ok) setBusy(false);
  };
  const save = () => act(() => call("shellx.report_save", text, name, hidePaths));
  const MachineRow = () => {
    if (!mach) return null;
    const m = mach.machines.find((x) => x.address === mach.address) || mach.machines[0];
    const label = m.label;
    const kept = mach.kept || {};
    const keptWords = [kept.games ? `${kept.games} game${kept.games === 1 ? "" : "s"}` : "",
      kept.reports ? `${kept.reports} crash report${kept.reports === 1 ? "" : "s"}` : ""].filter(Boolean).join(" and ");
    const off = mach.state === "off";
    const canTick = mach.state === "on" || (off && !!keptWords);
    const b = mach.bundle;
    let say = null;
    if (mach.state === "looking") say = `Checking whether ${label} is on…`;
    else if (mach.busy) say = mach.busy;
    else if (b && mach.include) say = html`<b class="notr">machine-logs.zip, ${b.kb} KB</b>: ${b.contents.join(", ")}.${b.cuts.length ? ` Cut down to fit: ${b.cuts.join(", ")}.` : ""} It goes onto the report a few minutes after it.`;
    else if (off && keptWords) say = `${label} didn't answer. Tick it to send what this computer already collected from it instead: ${keptWords}.`;
    else if (off) say = `${label} didn't answer, and this computer holds nothing of it yet. Switch the machine on and check again.`;
    else if (mach.state === "on") say = `Adds the machine's logs, its newest crash and its last few games to the report.`;
    return html`<div class="stack sx-rep-machine" style="gap:4px">
      <div class="row wrap" style="gap:10px">
        <${Check} checked=${mach.include} disabled=${!canTick || !!mach.busy}
          onChange=${(v) => act(() => call("shellx.report_machine_include", v))}
          label=${off ? "Include what this computer kept of my machine" : "Include my machine's logs"}
          title=${off ? "Sends the games and crash reports this computer already collected from the machine. Its logs need the machine on."
            : "Sends the machine's logs, crash records and recent games with the report, so you don't have to grab them by hand."} />
        ${mach.machines.length > 1 ? html`<${Select} value=${m.address} width=${280} disabled=${!!mach.busy}
          options=${mach.machines.map((x) => ({ value: x.address, label: x.label }))}
          onChange=${(v) => act(() => call("shellx.report_machine_look", v))} />` : null}
        ${off || mach.error ? html`<${Button} size="sm" kind="ghost" disabled=${!!mach.busy}
          onClick=${() => act(() => call("shellx.report_machine_look", m.address, true))}>Check again<//>` : null}
      </div>
      ${say ? html`<span class="small muted">${say}</span>` : null}
      ${mach.error ? html`<${ErrorNote} text=${mach.error} />` : null}
    </div>`;
  };
  // the reports this app sent are a board of their own (PAD-914)
  const mine = r.mine || [];
  // newest first, under where each one is
  const open = mine.filter((m) => m.followable).slice().reverse();
  const aboutOpts = [{ value: "", label: "Something new" }].concat(open.map((m) => ({
    value: m.id, group: m.waiting ? "Needs your answer" : m.state === "filed" ? "Open" : "Finished",
    label: (m.ticket ? m.ticket + ": " : "") + (m.title || "A problem report") })));
  const aboutM = about ? open.find((m) => m.id === about) : null;
  const fu = r.last && r.last.ok && r.last.follow_up ? r.last : null;
  const hasNews = !!mine.find((m) => m.seen === false);
  const asked = !!mine.find((m) => m.waiting);
  const board = () => { close(); openDialog("reports"); };
  const Mine = () => mine.length ? html`<div class="row" style="gap:8px">
    <${Button} size="sm" onClick=${board}>Your reports (${mine.length})<//>
    ${asked ? html`<span class="chip sm warn">Needs your answer</span>`
      : hasNews ? html`<span class="chip sm info">News</span>` : null}
  </div>` : null;
  if (hidden) return null;
  if (sentId) {
    return html`<${Modal} title="Report a problem" icon="flag" onClose=${onClose} cls=${"sx-report " + uid}
      footer=${html`<${Button} onClick=${board}>See your reports<//><${Button} kind="primary" onClick=${close}>Close<//>`}>
      ${fu ? html`<${Note} kind="ok">Added to your report "${fu.title || "your report"}"${fu.ticket ? ` (${fu.ticket})` : ""}, with the log and the card's details attached. It goes to the same ticket, not a new one. Your reports shows where it is.<//>`
        : html`<${Note} kind="ok">Sent. Thank you: it goes straight into the developer's queue, with the log and the card's details attached. Your reports shows where it is in the queue, and when a release addresses it this app tells you with a notice at the top.<//>`}
      ${r.last && r.last.machine ? html`<${Note} kind="info">Your machine's logs follow in a few minutes, once the report reaches the developer's queue. Leave the app open until then. If you close it, they go the next time it starts.<//>` : null}
    <//>`;
  }
  // ticked, the table shows the facts the way the record will carry them
  const facts = (info && (hidePaths && info.facts_hidden || info.facts)) || [];
  return html`<${Modal} title="Report a problem" icon="flag" wide onClose=${onClose} cls=${"sx-report " + uid}
    footer=${html`<${Button} kind="ghost" onClick=${save} disabled=${busy}>Save as a file…<//>
      <span class="grow"></span>
      <${Button} onClick=${close} disabled=${busy}>Cancel<//>
      <${Button} kind="primary" onClick=${send} busy=${busy} disabled=${busy || !r.available || !!(mach && mach.include && mach.busy)}>${busy ? "Sending…" : "Send"}<//>`}>
    <div class="stack" style="gap:10px">
      <p class="sx-p">Say what went wrong and what you expected. The app adds its version, your system, the card and project it has open, and the last ${(info && info.log_lines) || 0} lines of its log, so you don't have to.</p>
      ${open.length ? html`<div class="row wrap sx-rep-about" style="gap:10px">
        <label class="lbl" for="sx-rep-about">This is about</label>
        <${Select} id="sx-rep-about" value=${about} options=${aboutOpts} onChange=${setAbout} width=${460} />
        <span class="small muted">${aboutM ? "It goes onto that report, with the log and your picture, instead of starting a new one."
          : "Something you sent before? Pick it so it stays one report."}</span>
      </div>` : null}
      <label class="lbl" for="sx-rep-text">${aboutM ? "What's new about it" : "What happened"}</label>
      <textarea id="sx-rep-text" class="area" rows="5" value=${text} autoFocus
        placeholder=${aboutM ? "I tried it again on the new version and…" : "I pressed Write on the Godzilla card and it stopped at 40% with…"}
        onInput=${(e) => setText(e.target.value)}></textarea>
      <div class="row wrap" style="gap:14px">
        <span class="stack" style="gap:4px"><span class="lbl">Your name (optional)</span>
          <${Field} value=${name} onChange=${setName} width=${200} /></span>
        <span class="small muted" style="align-self:flex-end">No email needed: when a release addresses your report, this app tells you.</span>
      </div>
      <div class="row wrap" style="gap:10px">
        <span class="lbl">Picture</span>
        ${picture ? html`<span class="chip acc sm notr" title=${picture.name}>${picture.name} · ${picture.kb} KB</span>
            <${Button} size="sm" kind="ghost" onClick=${clearPic}>Remove<//>`
          : html`<${Button} drop size="sm" onClick=${pick}>Add a picture…<//>
            ${r.capture ? html`<${Button} size="sm" onClick=${shoot} title="Hides this window for a moment and takes a picture of the app">Take a picture of the app<//>` : null}
            <span class="small muted">or paste one with Ctrl+V</span>`}
      </div>
      <${MachineRow} />
      <${Check} checked=${hidePaths} onChange=${setHidePaths} label="Leave file paths and my account name out of the report" />
      <details class="sx-rep-facts" open=${showPreview} onToggle=${(e) => setShowPreview(e.target.open)}>
        <summary class="small">What will be sent</summary>
        ${preview === null ? html`<span class="small muted">Reading…</span>`
          : html`<pre class="sx-rep-pre mono small">${preview}</pre>`}
      </details>
      ${!showPreview && facts.length ? html`<table class="sx-rep-tab small"><tbody>
        ${facts.filter((f) => f[0] !== "History").map((f) => html`<tr><td class="muted">${f[0]}</td><td class="notr ellip" title=${f[1]}>${f[1]}</td></tr>`)}
      </tbody></table>` : null}
      ${!r.available ? html`<${Note} kind="warn">This copy of the app has no report service configured. Save the report as a file and attach it to a message instead.<//>` : null}
      <${ErrorNote} text=${err} />
      ${err && r.last && r.last.offline ? html`<${Note} kind="info">Save as a file writes the same report as a .zip you can attach to a Discord post or a mail.<//>` : null}
      <${Mine} />
    </div>
  <//>`;
}
registerDialog("report", ReportDialog);

// PAD-972: the developer's question about one report, in full, and the
// box the user answers it in: words and files (a log, a picture), sent
// off the UI loop.  The files live in the service until sent, so the box
// only keeps the words.
function AnswerBox({ m, reply, focus }) {
  const rp = reply || {};
  const files = rp.files || [];
  const [text, setText] = useState("");
  const [err, setErr] = useState(null);
  // PAD-1254: the log tails a report carries go with the answer too
  const [logs, setLogs] = useState(true);
  const most = logs ? 4 : 5;
  const ref = useRef(null);
  useEffect(() => {
    if (!focus || !ref.current) return;
    ref.current.scrollIntoView({ block: "nearest" });
    const t = ref.current.querySelector("textarea");
    if (t) t.focus();
  }, [focus]);
  const act = async (fn) => {
    setErr(null);
    try { return await fn(); } catch (e) { setErr(e && e.message ? e.message : String(e)); return null; }
  };
  const attach = () => act(() => call("shellx.report_reply_attach", m.id));
  const remove = (i) => act(() => call("shellx.report_reply_remove", m.id, i));
  const send = () => act(() => call("shellx.report_reply_send", m.id, text, logs));
  const b = m.board || {};
  const busy = !!rp.busy;
  const onPaste = (e) => {
    if (busy || files.length >= most) return;
    setErr(null); pastePicture(e, m.id, setErr);
  };
  return html`<section class="sx-ask" ref=${ref} data-id=${m.id} onPaste=${onPaste}>
    <div class="row wrap" style="gap:8px">
      <span class="chip sm warn">Needs your answer</span>
      <b class="sx-ask-title">${m.title || "A problem report"}</b>
      ${b.ticket ? html`<span class="chip sm mono notr">${b.ticket}</span>` : null}
    </div>
    <div class="small muted" style="margin-top:6px">The developer asks:</div>
    <div class="sx-ask-q">${b.question || "Something more about this report."}</div>
    <textarea class="area" rows="4" value=${text} disabled=${busy} aria-label="Your answer"
      placeholder="Your answer…" onInput=${(e) => setText(e.target.value)}></textarea>
    <div class="row wrap" style="gap:8px;margin-top:6px">
      <${Button} size="sm" onClick=${attach} disabled=${busy || files.length >= most}>Attach files…<//>
      ${files.map((f, i) => html`<span class="chip acc sm notr" title=${f.trimmed ? "Too big to send whole: its last part goes" : f.name}>${f.name} · ${f.kb} KB${f.trimmed ? " (trimmed)" : ""}
        <button class="sx-ask-x" aria-label=${"Remove " + f.name} disabled=${busy} onClick=${() => remove(i)}>×</button></span>`)}
      <span class="grow"></span>
      <${Button} kind="primary" size="sm" onClick=${send} busy=${busy}
        disabled=${busy || (!text.trim() && !files.length)}>${busy ? "Sending…" : "Send"}<//>
    </div>
    <${Check} checked=${logs} onChange=${setLogs} disabled=${busy} cls="sx-ask-logs"
      label="Include the app's logs" title="The app's log, and the Visual Pinball logs when you played a table, the same as a report carries" />
    <div class="small muted" style="margin-top:4px">Any file helps, such as a log; paste a picture into the box with Ctrl+V. Up to ${most} files${logs ? " besides the logs" : ""}, about 1 MB in all; a log too big to send whole keeps its last part.</div>
    <${ErrorNote} text=${err || rp.error} />
  </section>`;
}

// PAD-914: Your reports, a board of every report this app sent, in the
// column of where it is in the developer's queue.  report_board.js draws
// it, the same script the developer's tracker draws the ticket's copy
// with, so both see the same thing.  Opening it asks after the open
// reports when the last ask is a few minutes old, and marks news seen.
// A question waiting on the user (PAD-972) is answered above the board.
function ReportsDialog({ close, focus }) {
  const sx = useNs("shellx");
  const r = sx.report || {};
  const [uid, onClose] = useWin(close);
  const mine = r.mine || [];
  const hasNews = !!mine.find((m) => m.seen === false);
  useEffect(() => { call("shellx.report_board_open"); }, []);
  useEffect(() => { if (hasNews) call("shellx.report_mine_seen"); }, [hasNews]);
  // the news stays marked for as long as the window is open
  const [news] = useState(() => new Set(mine.filter((m) => m.seen === false).map((m) => m.id)));
  const entries = mine.map((m) => Object.assign({}, m.board, { new: news.has(m.id) }));
  const asks = mine.filter((m) => m.waiting);
  const board = window.PADReportBoard
    ? window.PADReportBoard.html(entries, { empty: "No reports sent from this app yet. Report a problem sends one.",
      askHint: "Answer it above the board." })
    : "";
  const ago = r.checked_at ? Math.max(0, Math.round((Date.now() / 1000 - r.checked_at) / 60)) : null;
  const checked = r.checking ? "Asking the developer's service…"
    : ago === null ? "Not asked yet"
    : ago < 1 ? "Up to date" : ago < 60 ? `Asked ${ago} min ago`
    : ago < 2880 ? `Asked ${Math.round(ago / 60)} h ago` : `Asked ${Math.round(ago / 1440)} days ago`;
  return html`<${Modal} title="Your reports" icon="flag" xwide onClose=${onClose} cls=${"sx-reports " + uid}
    footer=${html`<span class="small muted">${checked}</span>
      <span class="grow"></span>
      <${Button} kind="ghost" onClick=${() => call("shellx.report_refresh")} disabled=${!r.available || r.checking}>Check now<//>
      <${Button} onClick=${() => { close(); openDialog("report"); }}>Report a problem…<//>
      <${Button} kind="primary" onClick=${close}>Close<//>`}>
    <div class="stack" style="gap:10px">
      <p class="sx-p">Every report this app sent, and where it is in the developer's queue. The number on a card is its ticket: mention it if you write about the problem anywhere else.</p>
      ${asks.map((m) => html`<${AnswerBox} key=${m.id} m=${m} reply=${(r.replies || {})[m.id]} focus=${focus === m.id} />`)}
      <div class="sx-board" dangerouslySetInnerHTML=${{ __html: board }}></div>
    </div>
  <//>`;
}
registerDialog("reports", ReportsDialog);

export { TipsPanel };

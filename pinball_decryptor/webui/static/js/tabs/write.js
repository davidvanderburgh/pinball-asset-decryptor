// Write tab: build an image from the project, write the changes straight
// onto the card (direct_ssd plugins), or build and/or flash through the
// Build / flash dialog (flash_image plugins).  Python half:
// webui/tabs/write.py; the dialogs: ./write_dialogs.js.  Wording is the Tk
// tab's (gui/main_window.py _build_write_tab and its methods).

import { html, Roll, useState, useEffect, useMemo, PageHead, Card, Button, Field, Select, Seg, Check, Chip, Note, Table, Empty,
         Icon, InfoBadge, tip, call, cx } from "../core/ui.js";
import { skelRows } from "../core/skeleton.js";
import { useNs } from "../core/store.js";
import { openDialog } from "../core/dialogs.js";
import { FlashDialog, UsbDialog, DiagDialog, InfoDialog, flashDialogHosted } from "./write_dialogs.js";

export const css = true;

const T = {
  queueTip: "Builds several projects one after another, so you can leave them running.",
  legend: "Pending = staged this session, applied when you Build · Modified = file on disk already differs from the extract",
  origTip: "The master card image — it is set on the Extract tab.",
  projTip: "Shared by every tab — it is set on the Extract tab. Click to open it.",
  cancelTip: "Cancel the operation in progress — it stops as soon as it's safe to.",
  busyTip: "Another operation is running — cancel it or let it finish first.",
  infoTip: "Technical details about this image, under the card on the Select card tab",
};

const plural = (n, one, many) => (n === 1 ? one : many);
const unwarn = (text) => (text || "").replace(/^⚠\s*/, "");

// What Build makes comes from the plugin: the flash plugins build a whole
// image, the others an update package (their button reads "Build update").
function subtitle(s) {
  const tail = " The original is never touched.";
  const what = "Build " + (s.build_noun || "an image") + " from this project";
  if (s.direct) return what + ", or write your changes straight onto the " + (s.medium || "card") + "." + tail;
  return what + "." + tail;
}

// A Modified Files row's first cell: a mode line reads "NAME: what a build
// adds" (bold name), a text edit is plain words, a file is a path.
function FileCell({ r }) {
  if (r.type === "mode") {
    const at = r.file.indexOf(": ");
    const dash = r.file.indexOf(" — ");
    const cut = at > 0 && (dash < 0 || at < dash) ? at : dash;
    if (cut > 0) {
      return html`<span class="wr-file"><b>${r.file.slice(0, cut)}</b><span class="dim">${r.file.slice(cut)}</span></span>`;
    }
    return html`<span class="wr-file">${r.file}</span>`;
  }
  if (r.type === "text" || r.type === "setting" || r.type === "program") return html`<span class="wr-file">${r.file}</span>`;
  return html`<span class="wr-file mono">${r.file}</span>`;
}

function StatusChip({ r }) {
  const pending = r.tag === "pending";
  return html`<span class=${cx("chip sm wr-chip", pending ? "warn" : "info")}><span class="dot"></span>${r.status}</span>`;
}

// The columns the user drags keep their width (Tk saved them in
// settings.json, column_widths.write_preview).  A dragged File width is a
// ceiling it gives way from, so Status never drops below its minimum; Status
// (the last column) takes whatever is left.
function columns(w) {
  return [
    { key: "file", label: "File", sort: "file", width: w.file ? `minmax(120px,${w.file}px)` : "minmax(0,3fr)",
      render: (r) => html`<${FileCell} r=${r} />`, titleOf: (r) => r.file },
    { key: "type", label: "Type", sort: "type", width: w.type ? `${Math.max(40, w.type)}px` : "72px" },
    { key: "status", label: "Status", sort: "status", width: "minmax(170px,2fr)",
      render: (r) => html`<${StatusChip} r=${r} />`, titleOf: (r) => r.status, cls: "wr-status" },
  ];
}

function ModifiedFiles({ s }) {
  const rows = s.rows || [];
  const scanning = !!s.scanning;
  // the widths just dragged, until the saved ones come back from Python
  const saved = s.widths || {};
  const savedKey = JSON.stringify(saved);
  const [dragged, setDragged] = useState(null);
  useEffect(() => { setDragged(null); }, [savedKey]);
  const onResize = (w) => { setDragged(w); call("write.save_widths", w); };
  // a row keeps its key when the list is sorted; a file named twice gets a number
  const keys = useMemo(() => {
    const seen = new Map();
    return new Map(rows.map((r) => {
      const n = seen.get(r.file) || 0;
      seen.set(r.file, n + 1);
      return [r, n + ":" + r.file];
    }));
  }, [rows]);
  const extra = html`<${Button} kind="ghost" size="sm" icon=${scanning ? "x" : "refresh"}
      disabled=${!!s.refresh_disabled && !scanning} onClick=${() => call("write.refresh")}
      title=${s.running && !scanning ? T.busyTip : undefined}>${scanning ? "Cancel scan" : "Refresh"}<//>`;
  const head = html`<span class="h2">Modified Files</span><span class="muted small wr-legend">${T.legend}</span><span class="sp"></span>${extra}`;
  const count = s.count || 0;
  const modes = s.direct && rows.some((r) => r.type === "mode")
    ? " · modes go on an image build and are left out of a direct " + (s.medium === "SD card" || !s.medium ? "SD" : s.medium) + " write"
    : "";
  // the last list stays up while a new scan runs; the footer says so
  const footer = scanning && rows.length ? html`<span class="small muted" role="status">${s.scan_msg || "Scanning for modified files…"}</span>` : count
    ? html`<span class="small muted"><${Roll}>Total changes: ${count} · click a column header to sort${modes}<//></span>`
    : null;
  return html`<${Card} cls="wr-files" head=${head} bodyCls="flush wr-files-bd" footer=${footer}>
    <${Table} columns=${columns(dragged || saved)} rows=${rows} rowKey=${(r) => keys.get(r)}
      sort=${s.sort || null} onSort=${(k) => call("write.sort", k)} resizable onResize=${onResize}
      rowClass=${(r) => (r.tag === "pending" ? "wr-pending" : "wr-modified")}
      empty=${scanning ? skelRows(s.scan_msg || "Scanning for modified files…", 14)
        : html`<${Empty} icon=${s.empty && s.empty.startsWith("Scan paused") ? "pause" : "list"}>${s.empty || ""}<//>`} />
  <//>`;
}

function PrimaryButton({ s }) {
  if (!s.write_cap) return null;
  if (s.cancel) {
    return html`<${Button} kind="danger solid" size="big" icon="stop" guide="write-primary" title=${T.cancelTip}
      onClick=${() => call("write.primary")}>Cancel<//>`;
  }
  const flash = s.flash && !s.direct_mode;
  const label = s.primary_label || (flash ? s.flash_label : "Build update");
  return html`<${Button} kind="primary" size="big" guide="write-primary" icon=${flash ? "sd" : "write"}
    disabled=${!!s.primary_disabled}
    title=${s.running ? T.busyTip : flash ? s.flash_tip : undefined}
    onClick=${() => call("write.primary")}>${label}<//>`;
}

function primaryNote(s) {
  if (s.cancel) return T.cancelTip;
  if (s.direct_mode) return "Changes the game files on the " + (s.medium || "card") + " itself. No image file is made.";
  if (s.flash) return "One dialog: build an image, write it onto the " + (s.flash_noun || "card") + ", or both. It reads Cancel while it runs.";
  return "";
}

function DriveRow({ s }) {
  const drives = s.drives || [];
  const opts = drives.length
    ? drives.map((d) => ({ value: d, label: d }))
    : [{ value: s.drive_display || "", label: s.drive_text || s.drive_display || "" }];
  return html`<div class="row wr-drive">
    <${Select} ns="write" k="drive_display" value=${s.drive_display} options=${opts} cls="grow"
      disabled=${!drives.length || s.running} />
    <${Button} onClick=${() => call("write.refresh_drives")} disabled=${s.running}>Refresh<//>
  </div>`;
}

// The Original path with its ⓘ kept on the line of the path's last
// characters (the path itself may wrap anywhere before them).
function OriginalPath({ s }) {
  const p = s.upd || "";
  if (!p) return html`<span class="wr-orig"><span class="mono small muted">—</span></span>`;
  const cut = Math.max(0, p.length - 8);
  return html`<span class="wr-orig"><span class="mono small wr-path" ...${tip(T.origTip)}>${p.slice(0, cut)}</span><span class="wr-tail"><span class="mono small" ...${tip(T.origTip)}>${p.slice(cut)}</span><span class="wr-info"><${InfoBadge}
      text=${T.infoTip} onClick=${() => call("write.image_info")} /></span></span></span>`;
}

// Direct mode's notes sit right under the Game SSD row, as Tk packed them:
// the red safety line, the administrator note (Windows, not elevated), the
// Full Disk Access panel (macOS) and the network-drive hint (elevated).
function DirectNotes({ s }) {
  const out = [];
  if (s.safety) out.push(html`<div class="wr-wide"><${Note} kind="err" icon="warn">${unwarn(s.safety)}<//></div>`);
  // PAD-2232: Windows without Administrator - the write asks for it as it starts, nothing to restart
  if (s.show_admin && s.admin_note) out.push(html`<div class="wr-wide"><${Note} kind="info" icon="lock">${s.admin_note}<//></div>`);
  if (s.show_fda) {
    out.push(html`<div class="wr-wide"><div class="note err wr-panel">
      <${Icon} name="lock" />
      <div class="body-text">
        <div class="row"><b class="grow">${unwarn(s.fda_title)}</b>
          <${Button} kind="ghost" size="xs" onClick=${() => call("write.dismiss_fda")}>Hide this notice ✕<//></div>
        <div class="wr-panel-bd">${s.fda_text}</div>
      </div></div></div>`);
  }
  if (s.show_unc) out.push(html`<div class="wr-wide"><${Note} kind="warn">${s.unc_hint}<//></div>`);
  return out;
}

function Destination({ s }) {
  const direct = !!s.direct_mode;
  const head = html`<span class="h2">Destination</span><span class="sp"></span>
    ${s.direct ? html`<${Seg} value=${s.source} disabled=${s.running}
      options=${[{ value: "iso", label: s.iso_label, title: s.iso_tip }, { value: "ssd", label: s.ssd_label, title: s.ssd_tip }]}
      onChange=${(v) => call("write.set_source", v)} />` : null}`;
  const note = primaryNote(s);
  const q = s.write_cap && s.queue;
  const footer = html`<${PrimaryButton} s=${s} />
    ${q ? html`<${Button} icon="list" onClick=${() => call("write.queue_open")} title=${T.queueTip}>${
      q.active && q.of ? `Build queue: ${q.at} of ${q.of}` : q.waiting ? `Build queue (${q.waiting})…` : "Build queue…"}<//>` : null}
    ${note ? html`<span class="dim small grow wr-note">${note}</span>` : html`<span class="grow"></span>`}
    ${s.send_cap ? html`<${Button} icon="globe" onClick=${() => call("write.send_to_machine")} disabled=${s.running}
      title=${s.running ? T.busyTip : s.send_tip}>Send to machine<//>` : null}
    ${s.usb_cap ? html`<${Button} icon="usb" onClick=${() => call("write.usb_open")} disabled=${s.running || !s.usb_ready}
      title=${s.running ? T.busyTip : s.usb_tip}>Copy to USB stick…<//>` : null}
    ${s.diagnose ? html`<${Button} onClick=${() => call("write.diag_open")} disabled=${s.running}>Card diagnostics…<//>` : null}`;
  return html`<${Card} head=${head} bodyCls="wr-dest" footer=${footer}>
    <div class="kv wr-kv">
      ${!direct ? html`
        <span class="k">${s.original_label}</span>
        <${OriginalPath} s=${s} />
        ${s.badge_shown ? html`<span class="k"></span>
          ${s.badge_switch
            ? html`<button type="button" class="wr-badge wr-badge-link" onClick=${() => call("write.switch_suggested")}>${s.badge}</button>`
            : html`<span class="wr-badge">${s.badge}</span>`}` : null}` : null}
      <span class="k">Project Folder</span>
      ${s.project_set
        ? html`<button type="button" class="wr-link" onClick=${() => call("write.open_project")} ...${tip(T.projTip)}>${s.project}</button>`
        : html`<span class="muted small">${s.project}</span>`}
      ${s.assets_warning ? html`<span class="k"></span>
        <div class="wr-under"><${Note} kind="err" icon="warn">${unwarn(s.assets_warning)}<//></div>` : null}
      ${s.editable_hint ? html`<span class="k"></span><span class="small muted wr-hint">${s.editable_hint}</span>` : null}
      ${direct ? html`<span class="k">${!s.medium || s.medium === "SSD" ? "Game SSD" : s.medium[0].toUpperCase() + s.medium.slice(1)}</span><${DriveRow} s=${s} /><${DirectNotes} s=${s} />` : null}
      ${s.version_cap ? html`<span class="k">Update version</span>
        <div class="stack wr-version">
          <div class="row">
            <${Check} ns="write" k="version_auto" checked=${s.version_auto} label="Auto" disabled=${s.running} />
            <${Field} ns="write" k="version_date" value=${s.version_date} mono readOnly=${!!s.version_auto} width=${130} />
          </div>
          ${s.version_hint ? html`<span class="small muted">${s.version_hint}</span>` : null}
        </div>` : null}
    </div>
    ${!direct ? html`<div class="stack wr-build">
      <label class="lbl" for="wr-out">Build Image</label>
      <div class="row">
        <div id="wr-out" class=${cx("field mono ro grow wr-buildpath", !s.build_path && "muted")} role="textbox" aria-readonly="true"
          aria-label="Build Image">${s.build_path || "—"}</div>
        <${Button} onClick=${() => call("write.change_build_location")} disabled=${s.running}>Change...<//>
      </div>
      ${s.filename_hint ? html`<span class=${cx("small", s.filename_hint_kind === "err" ? "err-ink" : "muted")}>${s.filename_hint}</span>` : null}
    </div>` : null}
    ${s.text_grow_cap ? html`<${Check} ns="write" k="text_grow" checked=${s.text_grow} wrap
        label=${s.text_grow_label} title=${s.text_grow_tip} disabled=${s.running} />` : null}
    ${s.card_size_cap && !direct ? html`<${CardSize} s=${s} />` : null}
    ${s.card_fit_cap && !direct ? html`<${CardFit} s=${s} />` : null}
    ${s.editions_cap && !direct ? html`<${Editions} s=${s} />` : null}
    ${s.picture_cap && !direct ? html`<${Picture} s=${s} />` : null}
    ${s.project_card_cap && !direct ? html`<${ProjectCard} s=${s} />` : null}
  <//>`;
}

// PAD-495: the editions this card is one of (EDITION in the operator menu,
// the setting a Multi-boot card of the editions boots by).  The names, a
// button to change them, and a note: where the setting lands, or in red why
// this game cannot have it.
function Editions({ s }) {
  // goto-editions: the Service menu tab's go-to icon for Edition lands here (core/goto.js, Simon 2026-12-04)
  return html`<div class="stack wr-build goto-editions">
    <span class="lbl" ...${tip(s.editions_tip)}>${s.editions_label}</span>
    <div class="row">
      <span class="small grow wr-editions">${s.editions_text}</span>
      <${Button} onClick=${() => call("write.edit_editions")} disabled=${s.running}>Name the editions...<//>
    </div>
    ${s.editions_note ? html`<span class=${cx("small", s.editions_note_kind === "err" ? "err-ink" : "muted")}>${s.editions_note}</span>` : null}
  </div>`;
}

// PAD-537: BRIGHTNESS, CONTRAST and SATURATION in the game's operator menu,
// applied live.  The tick, and a note: where the rows land and how many fit
// beside Music Mode and Edition, or, in red, why this game cannot have them.
function Picture({ s }) {
  // goto-picture: the Service menu tab's go-to icon for Picture settings lands here (core/goto.js)
  return html`<div class="stack wr-build goto-picture">
    <${Check} checked=${s.picture_on} wrap label=${s.picture_label} title=${s.picture_tip}
      disabled=${s.running} onChange=${(v) => call("write.set_picture", v)} />
    ${s.picture_note ? html`<span class=${cx("small", s.picture_note_kind === "err" ? "err-ink" : "muted")}>${s.picture_note}</span>` : null}
  </div>`;
}

// Simon (2026-12-04): the card carries the project it was built from, so an Extract of it gives the project back
// (plugins/stern/project_on_card.py). Simon (2026-12-05): "we need three options" - Minimum / Standard / Full
function ProjectCard({ s }) {
  return html`<div class="stack wr-build goto-project-card">
    <div class="row" style="gap:8px;align-items:center">
      <span ...${tip(s.project_card_tip)}>${s.project_card_label}</span>
      <${Seg} value=${s.project_card_level} options=${s.project_card_levels || []} disabled=${s.running || s.project_card_off}
        onChange=${(v) => call("write.set_project_level", v)} />
    </div>
    ${s.project_card_media && s.project_card_level === "standard" ? html`<${Check} checked=${s.project_card_chars} wrap
      label=${s.project_card_chars_label} title=${s.project_card_chars_tip} disabled=${s.running}
      onChange=${(v) => call("write.set_project_chars", v)} />` : null}
    ${s.project_card_media && s.project_card_level === "standard" ? html`<${Check} checked=${s.project_card_battle} wrap
      label=${s.project_card_battle_label} title=${s.project_card_battle_tip}
      disabled=${s.running || !s.project_card_battle_ok}
      onChange=${(v) => call("write.set_project_battle", v)} />` : null}
    ${s.project_card_note ? html`<span class="small err-ink">${s.project_card_note}</span>` : null}
  </div>`;
}

// Stern Spike 2: the SD card class the build is for (the games partition
// grows to fill it).  An image build only: a direct write keeps the card's
// own partitions.  The note says what the original is, the room its games
// partition has at each size, and what the choice costs, or, in red, why
// this original can't be built at that size.
function CardSize({ s }) {
  return html`<div class="stack wr-build">
    <label class="lbl" for="wr-cardsize" ...${tip(s.card_size_tip)}>${s.card_size_label}</label>
    <${Select} id="wr-cardsize" ns="write" k="card_size" value=${s.card_size_shown}
      options=${s.card_size_options || []} width=${240} title=${s.card_size_tip} disabled=${s.running} />
    ${s.card_size_note ? html`<span class=${cx("small", s.card_size_note_kind === "err" ? "err-ink" : "muted")}><${Roll}>${s.card_size_note}<//></span>` : null}
  </div>`;
}

// PAD-467: the finished image cut down to what is on it (an image build
// only, like the SD card size).  PAD-1821: ticked, a choice of how much free
// room the cut-down image keeps.  The note says about how big this original
// comes out that way, or, in red, why its image keeps its size.
function CardFit({ s }) {
  return html`<div class="stack wr-build">
    <${Check} ns="write" k="card_fit" checked=${s.card_fit} wrap
      label=${s.card_fit_label} title=${s.card_fit_tip} disabled=${s.running} />
    ${s.card_fit ? html`<label class="lbl" for="wr-cardfitspare" ...${tip(s.card_fit_spare_tip)}>${s.card_fit_spare_label}</label>
    <${Select} id="wr-cardfitspare" ns="write" k="card_fit_spare" value=${s.card_fit_spare || ""}
      options=${s.card_fit_spare_options || []} width=${240} title=${s.card_fit_spare_tip} disabled=${s.running} />` : null}
    ${s.card_fit_note ? html`<span class=${cx("small", s.card_fit_note_kind === "err" ? "err-ink" : "muted")}><${Roll}>${s.card_fit_note}<//></span>` : null}
  </div>`;
}

// The design's "Before you build": what the run logic and the Replace tabs
// already find wrong before a build (a clip the machine can't play,
// assignments made for another folder, files this extract never produced).
function BeforeYouBuild({ s }) {
  const notes = s.prebuild || [];
  if (!notes.length) return null;
  return html`<${Card} title="Before you build" bodyCls="wr-notes">
    ${notes.map((n) => html`<${Note} kind=${n.kind || ""} icon=${n.kind === "err" ? "warn" : undefined}>${n.text}<//>`)}
  <//>`;
}

export default function WriteTab() {
  const s = useNs("write");
  const count = s.count || 0;
  return html`<div class="page wr-page">
    <${PageHead} title="Write" sub=${subtitle(s)}>
      ${count ? html`<${Chip} kind="acc"><${Roll}>${count} ${plural(count, "change", "changes")} for the next build<//><//>` : null}
      <${Button} kind="ghost" work onClick=${() => call("write.export_csv")} title=${s.export_tip}>Export CSV<//>
      ${s.revert_cap ? html`<${Button} kind="danger" disabled=${!s.revert_enabled}
        title="The whole project back as it was extracted: opens Reset… with everything ticked"
        onClick=${() => openDialog("reset", { all: true })}>Revert all changes…<//>` : null}
    <//>
    <div class="wr-body"><div class="wr-cols">
      <div class="wr-left">
        <${Destination} s=${s} />
        <${BeforeYouBuild} s=${s} />
        ${s.delta_cap ? html`<${Card} title="Optional: Apply Delta on Top">
          <span class="small dim">${s.delta_text}</span>
          <div><${Button} onClick=${() => call("write.apply_delta")} disabled=${s.running}>Apply Delta...<//></div>
        <//>` : null}
        ${s.install_help ? html`<${Card} title="How to Install"><div class="small dim wrap wr-install">${s.install_help}</div><//>` : null}
      </div>
      <${ModifiedFiles} s=${s} />
    </div></div>
    ${s.flash_dlg && !s.flash_hosted && !flashDialogHosted() ? html`<${FlashDialog} f=${s.flash_dlg} />` : null}
    ${s.usb_dlg ? html`<${UsbDialog} d=${s.usb_dlg} />` : null}
    ${s.diag ? html`<${DiagDialog} d=${s.diag} />` : null}
    ${s.info ? html`<${InfoDialog} info=${s.info} />` : null}
  </div>`;
}

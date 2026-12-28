// The Write tab's windows as page dialogs: Build / flash (gui/flash_dialog.py),
// Card diagnostics (gui/diagnose_dialog.py) and Image Info.  Their state and
// every check live in Python (webui/write_dialogs.py); these only draw it
// and send the edits back.

import { html, useRef, useEffect, useLayoutEffect, Modal, Button, Chip, Empty, Field, Note, Select, Check, Radio, Spinner, Progress, Icon, tip, call, cx }
  from "../core/ui.js";
import { SkelKv } from "../core/skeleton.js";
import { useReorder } from "../core/reorder.js";
import { useNs } from "../core/store.js";

// The Build / flash dialog over ANY tab.  Tk opened it over whatever tab was
// showing (the Multi-boot tab hands its card in from its own page), so the
// shell renders <WriteOverlays /> beside the Fonts / Scenes windows; it
// tells Python so nothing switches tabs.  Until the shell renders it, the
// Write page draws the dialog itself (flashDialogHosted() is false).
let hosted = false;
export function flashDialogHosted() { return hosted; }
const CSS_HREF = "/static/css/tabs/write.css";
export function WriteOverlays() {
  const s = useNs("write");
  hosted = true;
  useEffect(() => {
    if (typeof document !== "undefined" && !document.querySelector(`link[href="${CSS_HREF}"]`)) {
      const l = document.createElement("link");
      l.rel = "stylesheet";
      l.href = CSS_HREF;
      document.head.appendChild(l);
    }
    call("write.flash_host_ready");
  }, []);
  return html`${s.flash_dlg ? html`<${FlashDialog} f=${s.flash_dlg} />` : null}
    ${s.queue && s.queue.open ? html`<${QueueDialog} q=${s.queue} />` : null}`;
}

// Tk's Build / flash and Card diagnostics windows were grabbed modals: only
// their buttons, the window's close box or Escape closed them.  A click on
// the dimmed backdrop must not throw the dialog (and every edit in it) away,
// so the backdrop's mousedown stops here, before the Modal's scrim sees it.
function keepOnBackdrop(e) {
  const t = e.target;
  if (t && t.classList && t.classList.contains("scrim")) e.stopPropagation();
}

// While a question from Python is up (the dialog host's modal sits above
// this one), Escape and the scrim belong to the question, not to us.
function useCloser(fn) {
  const modals = useNs("modals");
  const busy = (modals.open || []).length > 0;
  return busy ? undefined : fn;
}

// Text boxes send after a pause, and at once on Enter / leaving the box.
function useDebounced(method, key) {
  const t = useRef(null);
  const send = (v, now) => {
    if (t.current) clearTimeout(t.current);
    if (now) call(method, key, v);
    else t.current = setTimeout(() => call(method, key, v), 300);
  };
  return { onChange: (v) => send(v, false), onCommit: (v) => send(v, true) };
}

function driveOptions(drives, text) {
  if (!drives || !drives.length) return [{ value: "", label: text || "" }];
  const opts = drives.map((d) => ({ value: String(d.i), label: d.display }));
  return opts;
}

// ------------------------------------------------------------ Build queue (webui/write_queue.py)
const QMark = ({ r }) => html`<${Chip} kind=${r.warned ? "warn" : r.kind} sm>${r.warned ? "Built, see note" : r.label}<//>`;

function QueueRow({ r, first, last, more }) {
  const iconBtn = (icon, title, method, args, off) => html`<${Button} kind="ghost" size="sm" icon=${icon} title=${title}
    disabled=${off} onClick=${() => call(method, ...args)} />`;
  const waiting = r.state === "waiting", building = r.state === "building";
  return html`<div class=${cx("wq-row", building && "on")} ...${more}>
    ${waiting ? html`<span class="wq-grip ro-grip" ...${tip("Drag to build it earlier or later, or use the arrows.")}><${Icon} name="grip" /></span>`
      : html`<span class="wq-grip"></span>`}
    <div class="wq-main">
      <div class="row wq-top"><b>${r.name}</b><span class="dim small">${r.maker}</span>
        ${building ? html`<${Spinner} />` : null}<${QMark} r=${r} />
        ${r.took ? html`<span class="dim small">${r.took}</span>` : null}</div>
      <div class="mono small muted wq-path">${r.output}</div>
      ${r.note ? html`<div class="small wq-note">${r.note}</div>` : null}
    </div>
    <div class="row wq-acts">
      ${waiting ? html`${iconBtn("up", "Build earlier", "write.queue_move", [r.id, -1], first)}
        ${iconBtn("down", "Build later", "write.queue_move", [r.id, 1], last)}` : null}
      ${r.can_agree ? html`<${Button} size="sm" onClick=${() => call("write.queue_again", r.id, true)}
        title="Answers yes to this question and puts the build back in the queue.">Yes, build it<//>` : null}
      ${r.state === "done" ? iconBtn("folder", "Open the folder the build is in", "write.queue_show", [r.id]) : null}
      ${!waiting && !building ? iconBtn("refresh", "Build it again", "write.queue_again", [r.id]) : null}
      ${!building ? iconBtn("x", "Take it off the list", "write.queue_remove", [r.id]) : null}
    </div></div>`;
}

export function QueueDialog({ q }) {
  const close = useCloser(() => call("write.queue_close"));
  const rows = q.rows || [];
  const wait = rows.filter((r) => r.state === "waiting");
  const ro = useReorder({ handle: ".wq-grip", canDrag: (id) => wait.length > 1 && wait.some((r) => r.id === id),
    order: rows.map((r) => (r.state === "waiting" ? r.id : r.id + " " + r.state)),
    onDrop: (id, to) => call("write.queue_place", id, to.by, to.after) });
  const status = q.held ? "Starts when the running job ends."
    : q.stopping ? "Stops after this build."
      : q.active ? `Build ${q.at} of ${q.of}. The computer stays awake until the last one ends.` : "";
  const footer = html`<span class="dim small grow">${status}</span>
    ${q.ended && !q.active ? html`<${Button} kind="ghost" onClick=${() => call("write.queue_clear")}>Clear finished<//>` : null}
    ${q.active
      ? html`<${Button} icon="stop" onClick=${() => call("write.queue_stop_after", !q.stopping)}>${
        q.held ? "Don't start" : q.stopping ? "Keep going" : "Stop after this build"}<//>`
      : html`<${Button} kind="primary" icon="play" disabled=${!q.waiting} onClick=${() => call("write.queue_start")}>Start building<//>`}`;
  return html`<div onMouseDownCapture=${keepOnBackdrop}><${Modal} title="Build queue" icon="list" wide onClose=${close}
    remember="build-queue" cls="wq" footer=${footer}>
    <p class="dim small wq-intro">Each project opens when its turn comes, with the changes it has then. Your own project opens again at
      the end. If a build asks something, the queue leaves it for you and goes on to the next one.</p>
    ${q.notices_off ? html`<${Note} kind="warn" icon="warn" action=${html`<${Button} size="sm"
      onClick=${() => call("write.queue_notice_settings")}>Open Windows settings<//>`}>Windows notifications are off, so you won't see a notice when a build ends. The taskbar button flashes instead.<//>` : null}
    <div class="wq-list" ...${ro.list}>${rows.length
      ? rows.map((r) => html`<${QueueRow} key=${r.id} r=${r} more=${r.state === "waiting" ? ro.row(r.id) : ro.part(r.id)} first=${r === wait[0]} last=${r === wait[wait.length - 1]} />`)
      : html`<${Empty} icon="list">Nothing in the queue yet. Add this project or some of your others.<//>`}</div>
    <div class="row wq-add">
      ${q.here ? html`<${Button} icon="plus" onClick=${() => call("write.queue_add")}
        title="Adds it with the file name, build location and options now on the Write tab.">Add ${q.here}<//>` : null}
      <${Button} onClick=${() => call("write.queue_pick", !q.picking)}>${q.picking ? "Hide my projects" : "Add another project…"}<//>
    </div>
    ${q.picking ? html`<div class="wq-pick">${(q.projects || []).length
      ? q.projects.map((p) => html`<div class="row wq-proj" key=${p.folder}>
          <div class="grow"><b>${p.name}</b> <span class="dim small">${p.maker}</span>
            <div class="mono small muted wq-path">${p.folder}</div></div>
          ${p.queued ? html`<span class="dim small">In the queue</span>`
            : html`<${Button} size="sm" onClick=${() => call("write.queue_add", p.folder)}>Add<//>`}</div>`)
      : html`<span class="dim small">No other projects yet.</span>`}</div>` : null}
  <//></div>`;
}

// ------------------------------------------------------------ Copy to USB stick (webui/write_usb.py)
export function UsbDialog({ d }) {
  const busy = d.phase === "copy" || d.phase === "check";
  const done = d.phase === "done";
  const close = useCloser(busy ? undefined : () => call("write.usb_close"));
  useEffect(() => {
    const t = setInterval(() => call("write.usb_refresh"), 2000);
    return () => clearInterval(t);
  }, []);
  const footer = busy
    ? html`<span class="grow"></span><${Button} icon="stop" onClick=${() => call("write.usb_cancel")}>Cancel<//>`
    : html`<span class="grow"></span>
      ${done || d.phase === "failed" ? html`<${Button} onClick=${() => call("write.usb_again")}>${done ? "Copy to another stick" : "Try again"}<//>` : null}
      <${Button} kind=${done ? "primary" : undefined} onClick=${() => call("write.usb_close")}>Close<//>
      ${d.phase === "pick" ? html`<${Button} kind="primary" disabled=${!d.can} onClick=${() => call("write.usb_copy")}>Copy to stick<//>` : null}`;
  return html`<div onMouseDownCapture=${keepOnBackdrop}><${Modal} title="Copy to USB stick" icon="usb" wide onClose=${close}
    cls="wu" footer=${footer}>
    <div class="kv wu-kv">
      <span class="k">Update</span>
      <div><div class="mono small wu-path">${d.file}</div><div class="small muted">${d.built}</div></div>
      <span class="k">Stick</span>
      <${Select} value=${d.stick} options=${d.sticks} disabled=${d.phase !== "pick"} onChange=${(v) => call("write.usb_pick", v)} />
      ${d.place ? html`<span class="k">On the stick</span>
        <div><div class="mono wu-path"><b>${d.place}</b></div>
          <div class="small muted">${d.unpacks ? "The machine reads this folder, so the update is unpacked into it."
            : d.in_folder ? "The machine looks for the update in this folder, with this name."
            : d.picked ? "You pick this file at the machine. It goes on the stick itself, not in a folder."
              : "The machine looks for this name. It goes on the stick itself, not in a folder."}</div></div>` : null}
    </div>
    ${d.phase === "pick" ? html`${d.message ? html`<${Note} kind="info">${d.message}<//>` : null}
      ${d.notes.map((n) => html`<${Note} key=${n.text} kind=${n.kind} icon="warn">${n.text}<//>`)}
      <p class="small muted wu-line">Your other files stay on the stick. It is never formatted.</p>` : null}
    ${busy ? html`<div class="wu-run"><div class="row small"><span class="grow">${d.phase === "copy" ? "Copying…" : "Checking the copy…"}</span>
      <span class="muted">${Math.floor(d.pct)}%</span></div><${Progress} pct=${d.pct} /></div>` : null}
    ${d.phase === "failed" ? html`<${Note} kind="err" icon="warn">${d.message}<//>` : null}
    ${done ? html`<${Note} kind="ok" icon="check">${d.message}<//>` : null}
    ${done && d.steps.length ? html`<div><b>At the machine</b>
      <ol class="wu-steps">${d.steps.map((t) => html`<li key=${t}>${t}</li>`)}</ol></div>` : null}
  <//></div>`;
}

// "Test this card" (PAD-2605): under the drive it tests
function CardTest({ t }) {
  if (t.running) return html`<div class="wu-run wr-test">
    <div class="row small"><span class="grow">${t.stopping ? "Stopping…" : t.step}</span>
      <span class="muted">${Math.floor(t.pct)}%</span>
      <${Button} size="sm" disabled=${t.stopping} onClick=${() => call("write.flash_test_stop")}>Stop test<//></div>
    <${Progress} pct=${t.pct} /></div>`;
  return html`<div class="wr-test stack" style="gap:8px">
    <div><${Button} disabled=${!t.enabled} title=${t.tip} onClick=${() => call("write.flash_test")}>${t.label}<//></div>
    ${t.text ? html`<${Note} kind=${t.kind}><div>${t.text}</div>${t.blank ? html`<div class="small">${t.blank}</div>` : null}<//>` : null}
  </div>`;
}

// ------------------------------------------------------------ Build / flash
export function FlashDialog({ f }) {
  const close = useCloser(() => call("write.flash_close"));
  const buildPath = useDebounced("write.flash_set", "build_path");
  const imagePath = useDebounced("write.flash_set", "image_path");
  const fromPath = useDebounced("write.flash_set", "from_path");
  const set = (k, v) => call("write.flash_set", k, v);
  const drives = f.drives || [];
  const opts = driveOptions(drives, f.drive_text);
  const noSel = drives.length && (f.drive === null || f.drive === undefined);
  const driveOpts = noSel ? [{ value: "", label: f.drive_text || "—" }, ...opts] : opts;
  const kindCls = f.readout_kind === "err" ? "err-ink" : f.readout_kind === "ok" ? "ok-ink" : "muted";
  const footer = html`
    <${Button} kind="danger" onClick=${() => call("write.flash_close")}>Cancel<//>
    <${Button} kind="primary" guide="flash-start" disabled=${!f.start_enabled} onClick=${() => call("write.flash_start")}>${f.start_label}<//>`;
  return html`<div class="wr-modal-host" onMouseDownCapture=${keepOnBackdrop}><${Modal} title=${f.title} icon="sd" wide onClose=${close} footer=${footer} cls="wr-flash">
    <div class="stack" style="gap:2px">
      <div class="h2">${f.header}</div>
      <div class="small muted">${f.intro}</div>
    </div>
    ${!f.handed_in ? html`<section class="wr-sec" data-guide="flash-build">
      <${Check} checked=${f.build} disabled=${!f.can_build} label="Build a fresh image from your modifications"
        onChange=${(v) => set("build", v)} />
      ${f.cannot_build_reason ? html`<div class="small muted wr-ind">${f.cannot_build_reason}</div>` : null}
      <div class="wr-frow wr-ind">
        <span class="lbl">Build to:</span>
        <${Field} value=${f.build_path} mono cls="grow" disabled=${!f.building} ...${buildPath} />
        <${Button} disabled=${!f.building} onClick=${() => call("write.flash_browse", "build")}>Browse…<//>
      </div>
    </section>` : null}
    <section class="wr-sec" data-guide="flash-write">
      ${!f.handed_in ? html`<${Check} checked=${f.write} label=${f.section} onChange=${(v) => set("write", v)} />` : null}
      <div class=${cx("stack", !f.handed_in && "wr-ind")} style="gap:8px">
        <div class="wr-frow" data-guide="flash-image">
          <span class="lbl">Image file:</span>
          <${Field} value=${f.image_path} mono cls="grow" disabled=${!f.image_enabled} ...${imagePath} />
          <${Button} drop disabled=${!f.image_enabled} onClick=${() => call("write.flash_browse", "image")}>Browse…<//>
        </div>
        ${f.targets && f.targets.length ? html`<div class="wr-frow top">
          <span class="lbl">Onto:</span>
          <div class="stack" style="gap:0">
            ${f.targets.map((t) => html`<${Radio} name="wr-onto" value=${t.key} label=${t.label}
              checked=${f.target === t.key} disabled=${!f.write} onChange=${(v) => set("target", v)} />`)}
          </div>
        </div>` : null}
        ${f.show_disk_mode ? html`<div class="wr-frow">
          <span class="lbl">Write:</span>
          <${Select} value=${f.disk_mode} options=${f.disk_modes} cls="grow" onChange=${(v) => set("disk_mode", v)} />
        </div>` : null}
        ${f.show_from ? html`<div class="wr-frow">
          <span class="lbl">From ISO:</span>
          <${Field} value=${f.from_path} mono cls="grow" ...${fromPath} />
          <${Button} drop onClick=${() => call("write.flash_browse", "from")}>Browse…<//>
        </div>` : null}
        ${f.menu_offered ? html`<div class="stack" style="gap:2px">
          <${Check} checked=${f.menu} disabled=${!f.menu_enabled}
            label="Only the boot menu — fast, and the machine keeps its settings and scores"
            onChange=${(v) => set("menu", v)} />
          ${f.menu_note ? html`<div class="small muted wr-ind">${f.menu_note}</div>` : null}
        </div>` : null}
        ${f.keep_offered ? html`<div class="stack" style="gap:2px">
          <${Check} checked=${f.keep_data} disabled=${!f.keep_enabled}
            label=${f.keep_label} onChange=${(v) => set("keep_data", v)} />
          ${f.keep_note ? html`<div class="small muted wr-ind">${f.keep_note}</div>` : null}
        </div>` : null}
        ${f.net_offered ? html`<div class="stack" style="gap:2px">
          <${Check} checked=${f.net_keep} disabled=${!f.net_enabled}
            label=${f.net_label} onChange=${(v) => set("keep_network", v)} />
          ${f.net_note ? html`<div class="small muted wr-ind">${f.net_note}</div>` : null}
        </div>` : null}
        ${f.full_offered ? html`<div class="stack" style="gap:2px">
          <${Check} checked=${f.full_check} disabled=${!f.full_enabled}
            label=${f.full_label} onChange=${(v) => set("full_check", v)} />
        </div>` : null}
        ${f.verify_offered ? html`<div class="stack" style="gap:2px">
          <${Check} checked=${f.skip_verify} disabled=${!f.skip_verify_enabled}
            label="Skip verify — about twice as fast, but the card is not checked after writing"
            onChange=${(v) => set("skip_verify", v)} />
          ${f.skip_verify_note ? html`<div class="small err-ink wr-ind">${f.skip_verify_note}</div>` : null}
        </div>` : null}
        <div class="wr-frow" data-guide="flash-drive">
          <span class="lbl">${f.target_label}</span>
          <${Select} value=${f.drive === null || f.drive === undefined ? "" : String(f.drive)} options=${driveOpts}
            cls="grow" disabled=${!f.drives_enabled || !drives.length} onChange=${(v) => set("drive", v === "" ? -1 : Number(v))} />
          <${Button} disabled=${!f.drives_enabled} onClick=${() => call("write.flash_refresh_drives")}>Refresh<//>
        </div>
        ${f.test ? html`<${CardTest} t=${f.test} />` : null}
      </div>
    </section>
    ${f.readout ? html`<div class=${cx("small wr-readout", kindCls)}>${f.readout}</div>` : null}
    ${f.safety ? html`<div class="small err-ink">${f.safety}</div>` : null}
    ${f.unc_note ? html`<div class="small muted">${f.unc_note}</div>` : null}
    ${f.admin_note ? html`<div class="small muted">${f.admin_note}</div>` : null}
  <//></div>`;
}

// ------------------------------------------------------- Card diagnostics
export function DiagDialog({ d }) {
  const close = useCloser(() => call("write.diag_close"));
  // the streamed report follows its tail while the view is at the end, and
  // keeps the user's place once they scroll back (Tk DiagnoseCardDialog
  // ._append: at_end, then see("end"))
  const pre = useRef(null);
  const atEnd = useRef(true);
  const onScroll = () => {
    const el = pre.current;
    if (el) atEnd.current = el.scrollTop + el.clientHeight >= el.scrollHeight - 2;
  };
  useLayoutEffect(() => {
    const el = pre.current;
    if (el && atEnd.current) el.scrollTop = el.scrollHeight;
  }, [d.text]);
  const drives = d.drives || [];
  const opts = driveOptions(drives, d.drive_text);
  const footer = html`
    <${Button} disabled=${!d.can_save} onClick=${() => call("write.diag_save")}>Save report…<//>
    <${Button} onClick=${() => call("write.diag_close")}>Close<//>`;
  return html`<div class="wr-modal-host" onMouseDownCapture=${keepOnBackdrop}><${Modal} title="Card diagnostics" icon="sd" xwide onClose=${close} footer=${footer} cls="wr-diag">
    <div class="stack" style="gap:2px">
      <div class="h2">${d.header}</div>
      <div class="small muted wrap">${d.help}</div>
    </div>
    <div class="wr-frow">
      <span class="lbl">Card:</span>
      <${Select} value=${d.drive === null || d.drive === undefined ? "" : String(d.drive)} options=${opts} cls="grow"
        disabled=${!drives.length || d.running} onChange=${(v) => call("write.diag_select", Number(v))} />
      <${Button} disabled=${d.running} onClick=${() => call("write.diag_refresh")}>Refresh<//>
      <${Button} disabled=${d.running} onClick=${() => call("write.diag_read")}>Read card<//>
      <${Button} disabled=${d.running} onClick=${() => call("write.diag_read_file")}>Image file…<//>
    </div>
    ${d.admin_warn ? html`<div class="small err-ink">${d.admin_warn}</div>` : null}
    <pre class="wr-report mono" ref=${pre} onScroll=${onScroll}>${d.running && !d.text ? "…" : d.text}</pre>
  <//></div>`;
}

// ------------------------------------------------------------- Image Info
export function InfoDialog({ info }) {
  const close = useCloser(() => call("write.image_info_close"));
  const copy = async () => {
    const text = await call("write.image_info_copy");
    if (text && navigator.clipboard) {
      try { await navigator.clipboard.writeText(text); } catch (_e) { /* the app copied it too */ }
    }
  };
  const footer = html`
    <${Button} onClick=${() => call("write.image_info_refresh")}>Refresh<//>
    <${Button} disabled=${info.busy || !(info.sections || []).length} onClick=${copy}>Copy Report<//>
    <span class="small muted grow">${info.busy ? "" : info.status}</span>
    <${Button} onClick=${() => call("write.image_info_close")}>Close<//>`;
  return html`<${Modal} title="Image Info" icon="info" wide onClose=${close} footer=${footer} cls="wr-infodlg">
    <div class="mono small dim wr-path">${info.path}</div>
    ${info.busy && !(info.sections || []).length
      ? html`<${SkelKv} text="Reading image…" />`
      : html`<div class="wr-info-list">
        ${info.busy ? html`<div class="wr-scan" role="status"><${Spinner} /><div class="msg">${info.status}</div></div>` : null}
        ${(info.sections || []).map((sec) => html`<div class="wr-info-sec">
          <div class="wr-info-hd">${sec.title}</div>
          ${(sec.rows || []).map((r) => html`<div class="wr-info-row"><span class="k">${r[0]}</span><span class="v">${r[1]}</span></div>`)}
        </div>`)}
      </div>`}
  <//>`;
}

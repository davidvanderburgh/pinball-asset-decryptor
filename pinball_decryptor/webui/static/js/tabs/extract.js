// Extract tab: a card image / ISO / update file (or the physical card in a
// reader) into a project folder.  The Python half is webui/tabs/extract.py;
// every label, tooltip and message here is the Tk tab's wording.

import { html, Roll, useEffect, useLayoutEffect, useRef, useState, Button, Field, Select, Seg, Check, Card, Chip,
         Icon, InfoBadge, Modal, Note, PageHead, Spinner, openMenu, menuOpen, tip, cx, fmtBytes, call } from "../core/ui.js";
import { SkelKv } from "../core/skeleton.js";
import { useNs } from "../core/store.js";
import { rgNews } from "../core/daytrack.js";
import { Spike3KeyGuide } from "../core/spike3_guide.js";

export const css = true;

const PROJECT_TIP = "The project folder — extraction lands here, and every other tab works out of it. "
  + "A folder that already holds a project loads that project when picked.";
const CANCEL_TIP = "Cancel the operation in progress — it stops as soon as it's safe to.";
const BUSY_TIP = "Another operation is running — cancel it or let it finish first.";
const TRANSCRIBE_TIP = "Transcribe each spoken WAV (faster-whisper) and rename it by what's said — "
  + "e.g. “Super jackpot!”. Also writes callouts.csv.";
const MUSIC_TIP = "Identify each full song online (AcoustID) and rename it by artist + title — "
  + "e.g. “Led Zeppelin - Kashmir”. Needs internet.";
// PAD-460: the quality used to hide in the ⚙ menu; it sits with the option it
// tunes now, and Auto-name now names a project that is already extracted.
const VOICE_TIP = "The voice-recognition model Auto-name call-outs listens with. Higher hears more words "
  + "right but runs slower, and downloads a bigger model the first time.";
const AUTONAME_TIP = "Run the ticked Auto-name options on the sounds already in this project folder, "
  + "without extracting again. Sounds that already have a name keep it.";
const DURATION_TIP = "Lead each extracted sound's filename with its play length — e.g. "
  + "“01m22s235 - idx0001.wav” — so sorting by name lines the same sounds up across firmware "
  + "versions (slot numbers shift between releases; play lengths rarely do).";
const VCS_TIP = "Gets the project folder ready for a team to keep in source control. "
  + "Every pick but None writes an ignore file that leaves out the build output, logs and caches. "
  + "Git: .gitignore only is the default and makes no repository. "
  + "Git: .gitignore + git init also makes the Git repository, with videos, sounds and pictures "
  + "in Git LFS when it is installed. Nothing is committed for you. "
  + "A new pick applies at once to a project already extracted.";
const readCardText = (ext, compare) => !compare
  ? `Copies the whole card into one ${ext || ".raw"} file: a backup you can flash back later or open in the Partition Explorer. Nothing on the card changes.`
  : `Copies the whole card into one ${ext || ".raw"} file: a backup you can flash back later, open in the Partition Explorer, or check against another card on the Compare tab. Nothing on the card changes.`;
const saveCardText = (s) => s.read_card_help || readCardText(s.image_ext, s.compare_cap);

function SaveCardButton({ s }) {
  return html`<${Button} onClick=${() => call("extract.open_read_card")} title=${saveCardText(s)}>Save card as image…<//>`;
}

const cardLogsText = (s) => s.card_logs_help
  || `Saves the logs a machine keeps on its ${s.logs_noun || "SD card"} into one small zip file. `
  + "Useful when a machine freezes, restarts or won't start: attach the zip to a problem report. "
  + "Nothing on it changes. Do it before you write a new image to it, because that erases the logs.";
function CardLogsButton({ s }) {
  return html`<${Button} onClick=${() => call("extract.open_read_card", true)} title=${cardLogsText(s)}>Save machine logs…<//>`;
}

export const article = (noun) => (/^\.?[aeiou]/i.test(noun || "") ? "an" : "a");
// "a card image", "an .iso file", "a ROM zip", "a file"
export function inputPhrase(label) {
  if (!label || label === "Input") return "a file";
  if (label.startsWith(".")) return article(label) + " " + label + " file";
  const noun = /^[A-Z][a-z]/.test(label) ? label.charAt(0).toLowerCase() + label.slice(1) : label;
  return article(noun) + " " + noun;
}

// The card's own ⓘ is gone (PAD-173): the Select card tab shows that report
// under the card, so a badge here was a second way to the same thing.  The
// project folder's stats have no such home, and keep theirs.
const PROJECT_INFO_TIP = "Stats about this project folder";

// A path box with the recent-paths list (the Tk combobox's dropdown) and
// Browse….  Leaving the box rewrites a mapped drive letter to its UNC path.
function PathCombo({ k, value, history, placeholder, onBrowse, badge, title, browseTitle, id }) {
  const caret = history && history.length ? html`<button type="button" ...${tip("Recent paths")} class="x-caret" aria-label="Recent paths"
      onClick=${(e) => openMenu(e.currentTarget.closest(".field") || e.currentTarget,
        history.map((p) => ({ label: p, onClick: () => call("extract.use_recent", k, p) })))}>▾</button>` : null;
  // a file (or folder) dropped on the path or Browse… answers Browse… (PAD-838)
  return html`<div class="row x-pathrow" data-guide=${"extract-" + k} data-drop>
    <${Field} id=${id} ns="extract" k=${k} value=${value} mono cls="grow" placeholder=${placeholder} title=${title}
      suffix=${caret} onCommit=${(v) => call("extract.unmap", k, v)} />
    ${badge}
    <${Button} drop onClick=${onBrowse} title=${browseTitle}>Browse…<//>
  </div>`;
}

// ------------------------------------------------------------ card panels
// PAD-2232: Windows without Administrator - the extract asks for it as it starts, nothing to restart
export function AdminPanel({ s }) {
  return s.admin_body ? html`<${Note} kind="info" icon="lock">${s.admin_body}<//>` : null;
}

export function FdaPanel({ s }) {
  return html`<div class="x-alert" role="alert">
    <div class="x-alert-hd static"><${Icon} name="warn" /><span class="grow">macOS FULL DISK ACCESS REQUIRED</span>
      <button type="button" class="x-link" onClick=${() => call("extract.dismiss_fda")}>Hide this notice ✕</button></div>
    <div class="x-alert-bd">${s.fda_body}</div>
  </div>`;
}

// The picked drive's whole name, under the list whenever the list is too
// narrow to show all of it: its size, drive letter and \\.\PHYSICALDRIVEn
// are what tell one card from another.
let measureCtx = null;
function textWidth(text, cs) {
  try {
    if (!measureCtx) measureCtx = document.createElement("canvas").getContext("2d");
    measureCtx.font = `${cs.fontStyle} ${cs.fontWeight} ${cs.fontSize} ${cs.fontFamily}`;
    return measureCtx.measureText(text).width;
  } catch (e) {
    return 0;
  }
}
function DriveFull({ text }) {
  const [clipped, setClipped] = useState(false);
  useLayoutEffect(() => {
    const sel = document.getElementById("x-drive");
    const check = () => {
      if (!sel || !text) { setClipped(false); return; }
      const cs = getComputedStyle(sel);
      const room = sel.clientWidth - (parseFloat(cs.paddingLeft) || 0) - (parseFloat(cs.paddingRight) || 0);
      setClipped(textWidth(text, cs) > room - 1);
    };
    check();
    let ro = null;
    if (sel && window.ResizeObserver) { ro = new ResizeObserver(check); ro.observe(sel); }
    else window.addEventListener("resize", check);
    return () => { if (ro) ro.disconnect(); else window.removeEventListener("resize", check); };
  }, [text]);
  return clipped ? html`<div class="small mono dim x-wrapany x-drvfull">${text}</div>` : null;
}

export function SourceBody({ s, hist }) {
  if (s.ssd) {
    const opts = (s.drives || []).length ? s.drives.map((d) => ({ value: d.display, label: d.display }))
      : [{ value: s.drive_display || "", label: s.drive_display || "" }];
    // The drive list keeps the whole width (its text is how the user tells
    // one card from another); the buttons drop to their own line whenever
    // there isn't room for both, as Tk's combobox took the row's slack.
    return html`<div class="stack x-sec">
        <label class="lbl" for="x-drive">${s.drive_label}</label>
        <div class="row x-drvrow">
          <div class="stack x-drvsel">
            <div class="row x-drvpick">
              <${Select} id="x-drive" cls="grow" value=${s.drive_display} options=${opts} title=${s.drive_display}
                disabled=${s.drives_state !== "ok"} onChange=${(v) => call("extract.select_drive", v)} />
            </div>
            ${s.drives_state === "ok" ? html`<${DriveFull} text=${s.drive_display} />` : null}
          </div>
          <div class="row x-drvbtns">
            <${Button} icon="refresh" onClick=${() => call("extract.refresh_drives")}>Refresh<//>
            ${s.read_card ? html`<${SaveCardButton} s=${s} />` : null}
            ${s.card_logs ? html`<${CardLogsButton} s=${s} />` : null}
          </div>
        </div>
        ${s.drives_state === "detecting" ? html`<div class="row small muted"><${Spinner} />Detecting drives…</div>` : null}
        ${s.identify && s.card_line ? html`<div class="x-cardline">${s.card_line}</div>` : null}
      </div>
      <div class="x-safety">${s.safety}</div>
      ${s.admin_panel ? html`<${AdminPanel} s=${s} />` : null}
      ${s.fda_panel ? html`<${FdaPanel} s=${s} />` : null}`;
  }
  const det = s.detected;
  const badge = s.badge;
  const box = html`<${PathCombo} id="x-input" k="input" value=${s.input} history=${hist.extract_input}
        onBrowse=${() => call("extract.browse_input")} />`;
  // A maker with a card row (s.direct) has the button there.
  return html`<div class="stack x-sec">
      <label class="lbl" for="x-input">${s.input_label}</label>
      ${(s.read_card || s.card_logs) && !s.direct ? html`<div class="row x-drvrow">
          <div class="stack x-drvsel">${box}</div>
          <div class="row x-drvbtns">
            ${s.read_card ? html`<${SaveCardButton} s=${s} />` : null}
            ${s.card_logs ? html`<${CardLogsButton} s=${s} />` : null}
          </div>
        </div>` : box}
      ${det ? html`<div class="row wrap x-chips">
          ${det.caption ? html`<${Chip} kind="ok" dot>${det.caption}<//>` : null}
          ${det.size != null ? html`<${Chip}><${Roll}>${fmtBytes(det.size)}<//><//>` : null}
          ${det.era ? html`<${Chip}>${det.era}<//>` : null}
          <span class="small muted">read as it is, never written to</span>
        </div>` : null}
      ${badge ? (badge.switch
        ? html`<button type="button" class=${cx("x-badge link", badge.kind)} onClick=${() => call("extract.switch_suggested")}><${Icon} name="warn" /><span>${badge.text}</span></button>`
        : html`<div class=${cx("x-badge", badge.kind)}><${Icon} name=${badge.kind === "info" ? "info" : "warn"} /><span>${badge.text}</span></div>`) : null}
    </div>`;
}

// A locked Spike 3 card: unlock extraction with the board's OTP key, pasted
// or from a key file (PAD-1086). PAD-1090 removed PAD-1091's unchecked
// secure-boot paragraph; PAD-1133 adds a verified "How to get the OTP key"
// guide (core/spike3_guide.js). The extractor-card button is NOT brought back:
// every shipped Spike 3 board enforces secure boot (David, PAD-1133), so the
// patched card never boots - the only proven route is the hardware DMA dump the
// guide documents.
// PAD-1090: the key pasted as text (David: "can't we just make it a text
// field?"); a hidden field, never echoed - the window's spike3_paste_key
// checks it against the selected card and keeps it for every Spike 3 tab.
function KeyPaste({ busy }) {
  const [key, setKey] = useState("");
  const send = () => { if (key.trim()) { call("ui.spike3_paste_key", key.trim()); setKey(""); } };
  return html`<div class="row wrap">
    <div class=${cx("field mono sx-s3key-in", busy && "disabled")}>
      <input type="password" autocomplete="off" spellcheck="false" aria-label="Your Spike 3 OTP key"
        placeholder="Paste your OTP key (64 hex characters)" value=${key} disabled=${busy}
        onInput=${(e) => setKey(e.target.value)} onKeyDown=${(e) => { if (e.key === "Enter") send(); }} />
    </div>
    <${Button} size="sm" kind="primary" icon="unlock" disabled=${busy || !key.trim()} onClick=${send}>Use this key<//>
  </div>`;
}

function Spike3UnlockPanel({ s }) {
  const u = s.spike3_unlock;
  if (!u) return null;
  if (u.verified) {
    return html`<div class="x-alert x-spike3 ok" role="status">
      <div class="x-alert-hd"><${Icon} name="check" /><span>Card unlocked</span></div>
      <div class="x-alert-bd"><div class="small x-spike3-status ok">${u.status}</div></div>
    </div>`;
  }
  return html`<div class="x-alert x-spike3" role="group">
    <div class="x-alert-hd" aria-expanded="true">This Spike 3 card is encrypted — it needs its board's OTP key</div>
    <div class="x-alert-bd">
      <p class="small x-spike3-why">The 256-bit key is fused into the machine's Raspberry Pi, not stored on the card, and it is the same across machines. If you already have it, paste it here (64 hex characters): PAD verifies it against this card, unlocks extraction, and keeps it for every Spike 3 tab.</p>
      <${KeyPaste} busy=${u.busy} />
      <div class="row wrap">
        <${Button} size="sm" kind="ghost" disabled=${u.busy} onClick=${() => call("extract.spike3_ingest_key")}>Or choose a key file…<//>
        <${Spike3KeyGuide} disabled=${u.busy} />
        ${u.busy ? html`<${Spinner} />` : null}
      </div>
      ${u.status ? html`<div class="small x-spike3-status">${u.status}</div>` : null}
      ${u.instructions ? html`<pre class="small mono x-pre x-spike3-steps">${u.instructions}</pre>` : null}
    </div>
  </div>`;
}

function projectHint(p) {
  if (!p) return "";
  if (!p.exists) return "A new folder: Extract creates it.";
  const d = p.details || {};
  // PAD-421: the folder was extracted from another card, and nothing on the page said so;
  // when the picked card has a project folder of its own, offer it
  const own = d.card_project ? d.card_project.split(/[\\/]/).filter(Boolean).slice(-2).join("\\") : "";
  if (d.card_kind === "other") return { warn: true, project: own,
    text: own ? `This folder was extracted from ${d.source_name}, not from the card above. The card above has its own project folder, ${own}.`
      : `This folder was extracted from ${d.source_name}, not from the card above. To work on the card above, extract it into a new project folder.` };
  if (d.archived) return "This project is archived: extracting into it is the hydrate — your edited files are set aside first and restored over the fresh extraction automatically.";
  if (d.baseline) return "Already holds an extract: extracting again overwrites your edits (after a confirmation). Use a fresh project folder per firmware version.";
  return "";
}

function Options({ s, shell }) {
  const sx = useNs("shellx");
  const cats = s.categories || [];
  const showNaming = s.opt_transcribe || s.opt_music || s.opt_duration;
  const off = !s.autoname_enabled;
  const running = !!(shell && shell.running);
  const capturePrimary = s.capture_primary;
  return html`
    ${s.deltas_show ? html`<div class="stack x-sec">
        <span class="lbl">Optional: updates to merge on top</span>
        <div class="small dim x-pre">${s.deltas_help}</div>
        <div class="row wrap">
          <${Button} drop size="sm" icon="plus" onClick=${() => call("extract.add_deltas")}>Add updates...<//>
          <${Button} size="sm" onClick=${() => call("extract.clear_deltas")} disabled=${!(s.deltas || []).length}>Clear<//>
          <span class="small dim" title=${(s.deltas || []).join("\n")}>${s.deltas_summary}</span>
        </div>
      </div>` : null}
    ${s.asset_filters ? html`<div class="stack x-sec">
        <span class="lbl">Extract</span>
        <div class="row wrap x-checks">
          <${Check} ns="extract" k="graphics" checked=${s.graphics} label="Graphics" />
          <${Check} ns="extract" k="sounds" checked=${s.sounds} label="Sounds" />
          <${Check} ns="extract" k="filesystem" checked=${s.filesystem} label="File System" />
        </div>
      </div>` : null}
    ${s.dongle_cap ? html`<${Check} wrap ns="extract" k="dongle" checked=${s.dongle}
        label="Decrypt using the game's HASP dongle (advanced — for titles not yet supported dongle-free)" />` : null}
    ${s.dongle_cap && s.dongle && s.dongle_where ? html`<span class="small muted">${s.dongle_where}</span>` : null}
    ${s.capture_cap ? html`<div class="stack x-sec">
        <span class="lbl">Extract</span>
        ${capturePrimary ? null : html`<${Check} wrap ns="extract" k="static" checked=${s.static}
          label=${s.basic_label || "Basic extract (raw ROM asset bitmaps + animation MP4s)"} />`}
        <div class="row wrap x-checks">
          <${Check} wrap ns="extract" k="capture" checked=${s.capture}
            label="Use PinMAME runtime capture (composed cinematics + audio)" />
          <span class="row x-dur"><label class="small dim" for="x-dur">Duration (s):</label>
            <${Field} id="x-dur" ns="extract" k="capture_duration" value=${s.capture_duration} sm width=${72} /></span>
          ${capturePrimary || s.gameplay_cap === false ? null : html`<${Check} ns="extract" k="capture_gameplay" checked=${s.capture_gameplay} label="Simulate gameplay" />`}
        </div>
        ${s.capture_help ? html`<div class=${cx("x-help", s.capture_help_kind)}>${s.capture_help}</div>` : null}
      </div>` : null}
    ${s.decode_show ? html`<${Check} wrap ns="extract" k="decode_dmd" checked=${s.decode_dmd} label=${s.decode_label} />` : null}
    ${cats.length ? html`<div class="stack x-sec">
        <span class="lbl">Extract</span>
        <div class="row wrap x-checks">
          ${cats.map((c) => html`<${Check} ns="extract" k=${"cat_" + c.key} checked=${s["cat_" + c.key]} label=${c.label} title=${c.tip} />`)}
        </div>
      </div>` : null}
    ${showNaming ? html`<div class="stack x-sec">
        <span class="lbl">Naming</span>
        <div class="row wrap x-checks">
          ${s.opt_transcribe ? html`<${Check} ns="extract" k="transcribe" checked=${s.transcribe} disabled=${off} label="Auto-name call-outs" title=${s.transcribe_tip || TRANSCRIBE_TIP} />` : null}
          ${s.opt_music ? html`<${Check} ns="extract" k="music_id" checked=${s.music_id} disabled=${off} label="Auto-name music" title=${s.music_tip || MUSIC_TIP} />` : null}
          ${s.opt_duration ? html`<${Check} ns="extract" k="duration_names" checked=${s.duration_names} disabled=${off} label="Length-prefix names" title=${DURATION_TIP} />` : null}
        </div>
        ${s.opt_transcribe ? html`<div class="row wrap x-voice">
            <label class="small dim" for="x-voice">Voice recognition quality</label>
            <${Select} id="x-voice" sm value=${sx.voice_quality} options=${sx.voice_choices || []} title=${VOICE_TIP}
              disabled=${off || !s.transcribe || running} onChange=${(v) => call("ui.settings_action", "voice_quality", v)} />
          </div>` : null}
        ${s.opt_transcribe || s.opt_music ? html`<div class="row wrap x-autoname">
            <${Button} size="sm" icon="edit" disabled=${running || !!s.autoname_reason} title=${AUTONAME_TIP}
              onClick=${() => call("extract.autoname_now")}>Auto-name now<//>
            <span class="small dim grow">${s.autoname_reason || "Names the sounds already in this project folder, no new extract."}</span>
          </div>` : null}
      </div>` : null}
    <div class="stack x-sec">
      <span class="lbl">Source control</span>
      <div class="row wrap">
        <${Select} id="x-vcs" sm ns="extract" k="vcs" value=${s.vcs} options=${s.vcs_choices || []}
          title=${VCS_TIP} width=${250} disabled=${running} />
      </div>
    </div>`;
}

function RunButton({ s, shell }) {
  const running = !!shell.running;
  const mine = running && shell.run_mode === "extract";
  if (mine) {
    const cancelling = !!shell.cancelling;
    return html`<${Button} kind="danger" size="big" guide="extract-start" disabled=${cancelling} title=${cancelling ? "" : CANCEL_TIP}
        onClick=${() => call("extract.cancel")}>${cancelling ? "Canceling…" : "Cancel"}<//>
      <span class="dim small grow">${cancelling ? "Stopping as soon as it's safe to." : CANCEL_TIP}</span>`;
  }
  const reason = running ? BUSY_TIP : (s.block_reason || "");
  return html`<${Button} kind="primary" size="big" icon="extract" guide="extract-start" disabled=${!!reason} title=${reason}
      onClick=${() => call("extract.start")}>Extract<//>
    ${reason ? html`<span class="dim small grow" role="note">${reason}</span>` : html`<span class="grow"></span>`}`;
}

// The card this extract reads, picked on the Select card tab (PAD-224):
// shown here read-only with a way back to change it.
const selectCard = () => call("ui.select_tab", "card");
function CardSummary({ s }) {
  const name = s.ssd ? (s.drive ? s.drive_display : "") : s.input;
  const det = s.detected;
  const badge = s.badge;
  return html`<div class="stack x-sec">
      <span class="lbl">${s.ssd ? s.drive_label : s.input_label}</span>
      ${name ? html`<div class="row x-pathrow">
          <span class="mono grow x-wrapany x-cardpath" title=${name}>${name}</span>
          <${Button} onClick=${selectCard} title="Pick a different card on the Select card tab">Change…<//>
        </div>
        ${!s.ssd && det ? html`<div class="row wrap x-chips">
            ${det.caption ? html`<${Chip} kind="ok" dot>${det.caption}<//>` : null}
            ${det.size != null ? html`<${Chip}><${Roll}>${fmtBytes(det.size)}<//><//>` : null}
            ${det.era ? html`<${Chip}>${det.era}<//>` : null}
          </div>` : null}
        ${s.ssd && s.identify && s.card_line ? html`<div class="x-cardline">${s.card_line}</div>` : null}`
      : html`<div class="row x-pathrow">
          <span class="muted grow">No card selected yet. Pick the one to extract on the Select card tab.</span>
          <${Button} kind="primary" icon="sd" onClick=${selectCard}>Select card…<//>
        </div>`}
      ${badge ? (badge.switch
        ? html`<button type="button" class=${cx("x-badge link", badge.kind)} onClick=${() => call("extract.switch_suggested")}><${Icon} name="warn" /><span>${badge.text}</span></button>`
        : html`<div class=${cx("x-badge", badge.kind)}><${Icon} name=${badge.kind === "info" ? "info" : "warn"} /><span>${badge.text}</span></div>`) : null}
      <${Spike3UnlockPanel} s=${s} />
    </div>
    ${s.ssd && s.admin_panel ? html`<${AdminPanel} s=${s} />` : null}
    ${s.ssd && s.fda_panel ? html`<${FdaPanel} s=${s} />` : null}`;
}

function SourceCard({ s, shell }) {
  const hist = shell.path_history || {};
  const p = s.project;
  const hint = projectHint(p);
  return html`<${Card} cls="x-source" title="Extract"
      footer=${html`<${RunButton} s=${s} shell=${shell} />`}>
    <${CardSummary} s=${s} />
    <div class="stack x-sec">
      <div class="row x-lblrow"><label class="lbl" for="x-proj" ...${tip(PROJECT_TIP)}>Project folder</label>
        <${InfoBadge} text=${PROJECT_INFO_TIP} onClick=${() => call("extract.open_project_info")} /></div>
      <${PathCombo} id="x-proj" k="output" value=${s.output} history=${hist.extract_output}
        onBrowse=${() => call("extract.browse_output")} browseTitle=${PROJECT_TIP} />
      ${hint && hint.warn ? html`<div class="x-badge warn"><${Icon} name="warn" /><span>${hint.text}</span>
          ${hint.project ? html`<${Button} size="sm" icon="folder" title=${p.details.card_project}
            onClick=${() => call("extract.use_card_project")}>Open its project<//>`
            : html`<${Button} size="sm" icon="plus" title="Make a project folder for the card above and switch to it"
            onClick=${() => call("extract.new_card_project")}>New project…<//>`}</div>`
        : hint ? html`<span class="small muted">${hint}</span>` : null}
    </div>
    <${Options} s=${s} shell=${shell} />
  <//>`;
}

// ----------------------------------------------------- live DMD + matrix
function CaptureCard({ s, shell }) {
  const m = s.matrix;
  const running = !!shell.running;
  return html`<${Card} cls="x-capture" title="Live DMD (PinMAME)">
    <div class="x-dmd">
      ${s.dmd ? html`<img src=${s.dmd.src} alt="Live DMD frame" style=${`aspect-ratio:${s.dmd.w}/${s.dmd.h}`} />`
        : html`<span class="x-dmd-empty">${running ? "Waiting for the first frame…" : "Frames appear here while a PinMAME capture runs."}</span>`}
    </div>
    ${m ? html`<div class="stack x-matrix">
        <span class="lbl">${m.title}</span>
        ${(m.named || []).length ? html`<div class="x-mgrid">${m.named.map((b) => html`<${Button} size="xs" title=${b.tip}
            onClick=${() => call("extract.press_switch", b.sw, b.label)}>${b.text}<//>`)}</div>` : null}
        ${(m.unknown || []).length ? html`<div class="small dim x-msep">── Standard WPC playfield positions (not declared in this game's sim — try them to see what's wired here)</div>
          <div class="x-mgrid">${m.unknown.map((b) => html`<${Button} size="xs" title=${b.tip}
            onClick=${() => call("extract.press_switch", b.sw, b.label)}>${b.text}<//>`)}</div>` : null}
      </div>` : null}
  <//>`;
}

// ------------------------------------------------------ right column
// The project's own game (detected from the image it was extracted from),
// never what the input box above happens to hold.
export function projectGame(s) {
  const d = (s.project && s.project.details) || {};
  return d.game || "";
}

// ------------------------------------------------- revision history graph
// PAD-427: every card built from the project, newest at the top, each joined to the card it
// was built over (git-log style: a build over an older revision branches into its own lane).
// Dots are coloured by the computer the revision was built on; the root is the official card
// (green ring) or the modified card the project was extracted from (amber).
const RG_ROW = 40, RG_LANE = 18, RG_R = 5;
const RG_HOST = ["var(--accent)", "var(--info)", "var(--cp-ink)", "var(--ok)", "var(--err)"];
const RG_MAX = 7;

function RevisionGraph({ g }) {
  const [all, setAll] = useState(false);
  const news = useRef(null), fold = useRef(null);          // fold: the height the graph had before it was folded or unfolded
  news.current = rgNews(news.current, g.rows);
  const { fresh } = news.current;
  const isNew = (r) => fresh.includes(r.key);
  const toggle = (to) => { fold.current = h; setAll(to); };
  const rows = all || g.rows.length <= RG_MAX ? g.rows
    // the newest revisions and the root; the lines of the rest are drawn to the "more" gap
    : g.rows.slice(0, RG_MAX - 2).concat([{ key: "__more", kind: "more", lane: 0 }], g.rows.slice(-1));
  const at = {}; rows.forEach((r, i) => { at[r.key] = i; });
  const lanes = Math.max(1, ...rows.map((r) => (r.lane || 0) + 1));
  const w = lanes * RG_LANE + 6, h = rows.length * RG_ROW;
  const x = (lane) => 9 + lane * RG_LANE, y = (i) => i * RG_ROW + RG_ROW / 2;
  const hostInk = (host) => RG_HOST[Math.max(0, g.hosts.indexOf(host)) % RG_HOST.length];
  const ink = (r) => r.kind === "rev" ? hostInk(r.host) : r.kind === "stock" ? "var(--ok)"
    : r.kind === "modified" ? "var(--warn)" : "var(--ink-3)";
  const edges = [];
  rows.forEach((r, i) => {
    if (r.kind === "more") return;
    let j = at[r.parent];
    if (j === undefined && r.parent) j = at.__more;       // its parent is folded away
    if (j === undefined) return;
    const cx = x(r.lane), cy = y(i), px = x(rows[j].lane), py = y(j);
    const end = cy + RG_R + 2;                              // the arrow tip stops at the dot
    const d = cx === px ? `M${px},${py - RG_R} L${cx},${end}`
      : `M${px},${py - RG_R} C${px},${py - RG_ROW * 0.55} ${cx},${py - RG_ROW * 0.45} ${cx},${py - RG_ROW * 0.85} L${cx},${end}`;
    edges.push(html`<path key=${r.key} class=${isNew(r) ? "new" : null} pathLength="1" d=${d} stroke=${ink(r)} marker-end="url(#rg-arrow)" />`);
  });
  return html`<div class="x-rg">
    <div class="x-rg-head"><span class="h3">Revision history</span>
      ${g.hosts.length > 1 ? html`<span class="x-rg-hosts">${g.hosts.map((hn) =>
        html`<span class="x-rg-host"><i style=${`background:${hostInk(hn)}`}></i>${hn}</span>`)}</span>` : null}</div>
    <div key=${fresh.join() + all} class=${`x-rg-body${fresh.length ? " grew" : ""}${fold.current ? " folds" : ""}`}
      style=${`min-height:${h}px;--room:${-RG_ROW * fresh.length}px;--was:${fold.current || h}px;--is:${h}px`}>
      <svg class="x-rg-svg" width=${w} height=${h} viewBox=${`0 0 ${w} ${h}`} aria-hidden="true">
        <defs><marker id="rg-arrow" viewBox="0 0 8 8" refX="8" refY="4" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
          <path d="M0,0 L8,4 L0,8 z" fill="context-stroke" /></marker></defs>
        <g fill="none" stroke-width="1.6">${edges}</g>
        ${rows.map((r, i) => r.kind === "more" ? html`<text x=${x(0) - 3} y=${y(i) + 4} class="x-rg-dots">⋮</text>`
          : r.kind === "rev" ? html`<circle class=${isNew(r) ? "new" : null} cx=${x(r.lane)} cy=${y(i)} r=${RG_R} fill=${ink(r)} />`
          : html`<circle cx=${x(r.lane)} cy=${y(i)} r=${RG_R} fill="var(--panel)" stroke=${ink(r)} stroke-width="2"
              stroke-dasharray=${r.kind === "other" ? "2 2" : null} />`)}
      </svg>
      <div class="x-rg-rows" style=${`margin-left:${w + 6}px`}>
        ${rows.map((r) => r.kind === "more"
          ? html`<div class="x-rg-row"><button type="button" class="x-rg-more" onClick=${() => toggle(true)}>
              Show all ${g.rows.length - 1} revisions</button></div>`
          : html`<div class=${`x-rg-row${isNew(r) ? " new" : ""}`} ...${tip(r.sub ? { head: r.title, lines: [r.sub] } : r.title)}>
              <div class="x-rg-title"><b>${r.title}</b>${r.tags.map((t) =>
                html` <${Chip} sm kind=${t === "latest" ? "acc" : "info"}>${t}<//>`)}</div>
              <div class="x-rg-sub">${r.sub}</div></div>`)}
      </div>
    </div>
    ${all && g.rows.length > RG_MAX ? html`<button type="button" class="x-rg-more" onClick=${() => toggle(false)}>Show fewer</button>` : null}
    ${(g.imported || []).length ? html`<div class="x-rg-imp">${g.imported.map((m) => html`<div class="small muted">
      Mod pack <span class="mono">${m.pack}</span>${m.rev ? ` (rev ${m.rev} of another project, ${m.from || "unknown card"})` : ""} brought in${m.at ? ` ${m.at}` : ""}</div>`)}</div>` : null}
  </div>`;
}

function ProjectCard({ s, shell }) {
  const p = s.project;
  const d = (p && p.details) || {};
  const tabs = (shell.tabs || []).filter((t) => t.visible);
  const has = (ns) => tabs.some((t) => t.ns === ns);
  const jumps = [["audio", "Replace audio"], ["video", "Replace video"], ["images", "Replace images"],
    ["text", "Replace text"], ["modes", "Modes"], ["write", "Write"]].filter(([ns]) => has(ns));
  const caption = projectGame(s);
  const head = html`<span class="h2">This project</span>
    ${p ? html`<${Chip} kind="acc" title=${p.folder}>${p.name}<//>` : null}
    ${d.archived ? html`<${Chip} kind="warn" sm>archived<//>` : null}
    <span class="sp"></span>
    ${p && p.exists ? html`<${Button} kind="ghost" size="sm" icon="refresh" title="Refresh" busy=${p.loading}
      onClick=${() => call("extract.refresh_project")} />` : null}`;
  let body;
  if (!p) {
    body = html`<div class="small muted">No project folder yet. Pick one on the left, or open a recent one from the project menu in the top bar. Extraction lands there, and every other tab works out of it.</div>`;
  } else if (!p.exists) {
    body = html`<div class="small muted">This folder doesn't exist yet; Extract creates it.</div>`;
  } else {
    const rows = p.rows || [];
    body = html`<div class="kv x-kv">
        ${caption ? html`<span class="k">Game</span><span>${caption}</span>` : null}
        ${d.extracted ? html`<span class="k">Extracted</span><span>${d.extracted}${d.source_name ? html` · from <span class="mono">${d.source_name}</span>` : null}</span>` : null}
        ${d.stock ? html`<span class="k">Stock</span><span class=${d.stock.status === "official" ? "ok-ink" : "warn-ink"}>${d.stock.text}</span>` : null}
        ${d.revisions ? html`<span class="k">Revisions</span><span>${d.revisions.text}</span>` : null}
        ${rows.map(([k, v]) => html`<span class="k">${k}</span><span class=${k === "Changed" && v !== "nothing changed yet" ? "acc-ink" : ""}>${v}</span>
          ${k === "Changed" && d.off_stock ? html`<span class="k">Off stock</span><span class="warn-ink">${d.off_stock}</span>` : null}`)}
      </div>
      ${p.loading && !rows.length ? html`<${SkelKv} groups=${[6]} text="Collecting…" />` : null}
      ${d.revisions && d.revisions.graph ? html`<${RevisionGraph} key=${p.folder} g=${d.revisions.graph} />` : null}
      <div class="note"><${Icon} name="info" /><div class="body-text">${PROJECT_TIP}</div></div>`;
  }
  return html`<${Card} cls="x-project" head=${head}
      footer=${html`${jumps.map(([ns, label]) => html`<${Button} size="sm" onClick=${() => call("ui.select_tab", ns)}>${label}<//>`)}
        <span class="grow"></span>
        <${Button} kind="ghost" size="sm" icon="folder" disabled=${!(p && p.exists)} onClick=${() => call("extract.open_project_folder")}>Open folder<//>`}>
    ${body}
  <//>`;
}

// ----------------------------------------------------------- windows
// Image Info and Project Info were Tk Toplevels with no grab: they sit
// beside the tab while you keep working (change the input, watch or cancel
// a run), and an i badge re-points the open one.  So they are floating
// windows here, not page modals: no scrim, dragged by the title bar,
// resized from the corner.  Where one was dragged to is remembered for this
// viewer (a convenience; the default spot works without it).
const floatSpot = {};
function loadSpot(id) {
  if (floatSpot[id]) return floatSpot[id];
  try {
    const v = JSON.parse(localStorage.getItem("pad.extract.float." + id) || "null");
    if (v && Number.isFinite(v.x) && Number.isFinite(v.y)) return v;
  } catch (e) { /* no storage: the default spot */ }
  return null;
}
function saveSpot(id, v) {
  floatSpot[id] = v;
  try { localStorage.setItem("pad.extract.float." + id, JSON.stringify(v)); } catch (e) { /* not kept */ }
}
// rendered px per CSS px (the app zooms <html>; event and rect coordinates
// are rendered, style.left / top are CSS)
function scaleOf(el) {
  const b = el && document.body;            // not el itself: a window that is popping open is drawn a little smaller
  const k = b && b.offsetWidth ? b.getBoundingClientRect().width / b.offsetWidth : 1;
  return Number.isFinite(k) && k > 0 ? k : 1;
}
// el's box as it stands once it is open: the pop grows it from its middle
function boxOf(el, k) {
  const r = el.getBoundingClientRect(), w = el.offsetWidth * k, h = el.offsetHeight * k;
  const left = (r.left + r.right - w) / 2, top = (r.top + r.bottom - h) / 2;
  return { left, top, width: w, right: left + w };
}

const FLOAT_MIN_H = 180;
function FloatWin({ id, title, icon, onClose, children, footer, cls = "", dflt = 0 }) {
  const ref = useRef(null);
  const [spot, setSpot] = useState(() => loadSpot(id));
  const [vh, setVh] = useState(0);          // the viewport's height in CSS px
  const spotRef = useRef(spot);
  spotRef.current = spot;
  // keep it on screen (window resized or zoomed, or a spot remembered from
  // a bigger window); its height then ends above the viewport's bottom, so
  // the footer's buttons stay reachable wherever it is dragged
  const fit = () => {
    const el = ref.current;
    if (!el) return;
    const k = scaleOf(el);
    setVh(innerHeight / k);
    const cur = spotRef.current;
    if (!cur) return;
    const r = boxOf(el, k);
    let dx = 0, dy = 0;
    if (r.width <= innerWidth - 16) {
      if (r.right > innerWidth - 8) dx = innerWidth - 8 - r.right;
      if (r.left + dx < 8) dx = 8 - r.left;
    } else dx = 8 - r.left;
    const maxTop = Math.max(8, innerHeight - FLOAT_MIN_H * k - 8);
    if (r.top > maxTop) dy = maxTop - r.top;
    if (r.top + dy < 8) dy = 8 - r.top;
    if (Math.abs(dx) > 0.5 || Math.abs(dy) > 0.5) setSpot({ x: cur.x + dx / k, y: cur.y + dy / k });
  };
  useLayoutEffect(fit, [spot]);
  useEffect(() => {
    window.addEventListener("resize", fit);
    if (ref.current) ref.current.focus({ preventScroll: true });
    return () => window.removeEventListener("resize", fit);
  }, []);
  const onDown = (e) => {
    if (e.button !== 0 || e.target.closest("button")) return;
    const el = ref.current;
    if (!el) return;
    const k = scaleOf(el);
    const r = boxOf(el, k);
    const start = { mx: e.clientX, my: e.clientY, x: r.left / k, y: r.top / k };
    let last = null;
    const move = (ev) => {
      last = { x: start.x + (ev.clientX - start.mx) / k, y: start.y + (ev.clientY - start.my) / k };
      setSpot(last);
    };
    const up = () => {
      window.removeEventListener("pointermove", move);
      window.removeEventListener("pointerup", up);
      if (last) saveSpot(id, last);
    };
    window.addEventListener("pointermove", move);
    window.addEventListener("pointerup", up);
    e.preventDefault();
  };
  const onKey = (e) => {
    if (e.key === "Escape" && !menuOpen()) { e.stopPropagation(); onClose(); }
  };
  // an object, not a string: a string would reset the size the user gave
  // it with the resize corner on every drag
  const top = spot ? spot.y : 96 + dflt;
  const style = {
    left: spot ? spot.x + "px" : "",
    right: spot ? "auto" : (24 + dflt) + "px",
    top: top + "px",
    maxHeight: vh ? Math.max(FLOAT_MIN_H, vh - top - 16) + "px" : "",
  };
  return html`<div class=${cx("x-float", cls)} ref=${ref} role="dialog" aria-modal="false" aria-label=${title}
      tabindex="-1" style=${style} onKeyDown=${onKey}>
    <div class="hd" onPointerDown=${onDown}>${icon ? html`<${Icon} name=${icon} cls="lg" />` : null}<span class="h2">${title}</span>
      <${Button} kind="ghost" size="sm" icon="x" title="Close" onClick=${onClose} /></div>
    <div class="bd">${children}</div>
    ${footer ? html`<div class="ft">${footer}</div>` : null}
  </div>`;
}

function ImageInfo({ info }) {
  const sections = info.sections || [];
  const close = () => call("extract.info_close");
  return html`<${FloatWin} id="info" title="Image Info" icon="info" cls="x-info" onClose=${close}
      footer=${html`<${Button} icon="refresh" onClick=${() => call("extract.info_refresh")}>Refresh<//>
        <${Button} icon="copy" disabled=${!sections.length || info.loading} work onClick=${() => call("extract.info_copy")}>Copy Report<//>
        <span class="small dim grow">${info.loading ? "" : info.status}</span>
        <${Button} kind="primary" onClick=${close}>Close<//>`}>
    <div class="mono small dim x-wrapany">${info.path}</div>
    ${!info.loading ? null : sections.length ? html`<div class="x-loading"><${Spinner} /><span>${info.status}</span></div>`
      : html`<${SkelKv} text="Reading image…" />`}
    ${sections.map((sec) => html`<section class="x-isec">
        <div class="h2 x-isec-t">${sec.title}</div>
        <div class="kv x-ikv">${sec.rows.map(([k, v]) => html`<span class="k">${k}</span><span class="x-wrapany">${v}</span>`)}</div>
      </section>`)}
  <//>`;
}

function ProjectInfo({ s }) {
  const p = s.project || {};
  const close = () => call("extract.close_project_info");
  return html`<${FloatWin} id="pinfo" title="Project Info" icon="folder" cls="x-pinfo" dflt=${32} onClose=${close}
      footer=${html`<span class="grow"></span><${Button} kind="primary" onClick=${close}>Close<//>`}>
    <div class="x-wrapany"><b>${p.folder}</b></div>
    ${p.loading && !(p.rows || []).length ? html`<${SkelKv} groups=${[6]} text="Collecting…" />` : null}
    <div class="kv x-kv">${(p.rows || []).map(([k, v]) => html`<span class="k">${k}:</span><span>${v}</span>`)}</div>
  <//>`;
}

function ReadCard({ s }) {
  const rc = s.rc;
  const noun = rc.noun || "SD card";
  const opts = (rc.drives || []).length ? rc.drives.map((d) => ({ value: d, label: d }))
    : [{ value: rc.drive || "", label: rc.drive || "" }];
  const cancel = () => call("extract.rc_cancel");
  return html`<${Modal} title=${rc.logs ? "Save machine logs" : "Save " + noun + " to an image file"} icon="sd" wide onClose=${cancel}
      footer=${html`<${Button} kind="danger" onClick=${cancel}>Cancel<//><${Button} kind="primary" onClick=${() => call("extract.rc_start")}>Start<//>`}>
    <div class="h2">${rc.logs ? `Save the machine's logs from its ${noun}` : `Save the ${noun} to one ${s.image_ext || ".raw"} file`}</div>
    <div class="small dim">${rc.logs ? cardLogsText(s) : saveCardText(s)}</div>
    ${rc.logs && !s.card_logs_help ? html`<div class="small dim">${`Switch the machine off, take its ${noun} out and plug it into this PC with a reader or a USB adapter.`}</div>` : null}
    <div class="x-rcgrid">
      <label class="lbl" for="x-rc-drive">Read from:</label>
      <div class="row"><${Select} id="x-rc-drive" cls="grow" value=${rc.drive} options=${opts} disabled=${rc.detecting || !(rc.drives || []).length}
          onChange=${(v) => call("extract.rc_select", v)} />
        <${Button} icon="refresh" onClick=${() => call("extract.rc_refresh")}>Refresh<//></div>
      <label class="lbl" for="x-rc-img">Save to:</label>
      <div class="row"><${Field} id="x-rc-img" ns="extract" k="rc_image" value=${s.rc_image} mono cls="grow" />
        <${Button} onClick=${() => call("extract.rc_browse")}>Browse…<//></div>
    </div>
    ${rc.detecting ? html`<div class="row small muted"><${Spinner} />Detecting drives…</div>` : null}
    ${rc.readout ? html`<div class=${cx("small x-readout", rc.readout_kind === "err" && "err-ink", rc.readout_kind === "ok" && "ok-ink", !rc.readout_kind && "dim")}>${rc.readout}</div>` : null}
    ${rc.logs ? null : html`<div class="small muted">An image is the size of the WHOLE card, empty space included — an 8 GB card makes an 8 GB file, however little is on it.</div>`}
    ${rc.admin_note ? html`<div class="small muted">${rc.admin_note}</div>` : null}
  <//>`;
}

// The Image Info window and the Save card as image dialog: the Select card
// tab opens them too.
export function ExtractOverlays({ s }) {
  const info = s.info && s.info.open ? s.info : null;
  return html`${info ? html`<${ImageInfo} info=${info} />` : null}
    ${s.rc && s.rc.open ? html`<${ReadCard} s=${s} />` : null}`;
}

// A file dropped anywhere but the drop zone must not navigate the window.
export function useNoStrayDrops() {
  useEffect(() => {
    const stop = (e) => { if (!e.defaultPrevented) e.preventDefault(); };
    window.addEventListener("dragover", stop);
    window.addEventListener("drop", stop);
    return () => { window.removeEventListener("dragover", stop); window.removeEventListener("drop", stop); };
  }, []);
}

// ------------------------------------------------------------- the tab
export default function ExtractTab() {
  const s = useNs("extract");
  const shell = useNs("shell");
  useNoStrayDrops();
  const tabs = (shell.tabs || []).filter((t) => t.visible);
  const editable = tabs.some((t) => t.group === "Replace");
  const sub = "Pull the selected card's assets into a project folder" + (editable ? " you can edit on the Replace tabs." : ".");
  return html`<div class="page x-page">
    <${PageHead} title="Extract" sub=${sub} />
    <div class="cols c75 x-cols">
      <div class="stack x-col">
        <${SourceCard} s=${s} shell=${shell} />
        ${s.capture_cap && (s.capture || s.dmd || s.matrix) ? html`<${CaptureCard} s=${s} shell=${shell} />` : null}
      </div>
      <div class="stack x-col">
        <${ProjectCard} s=${s} shell=${shell} />
      </div>
    </div>
    <${ExtractOverlays} s=${s} />
    ${s.pinfo ? html`<${ProjectInfo} s=${s} />` : null}
  </div>`;
}

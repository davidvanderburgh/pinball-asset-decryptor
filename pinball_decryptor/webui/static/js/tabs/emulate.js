// Emulate (Stern Spike 2): run a card image under the rig and watch the
// run's health.  Every decision lives in tabs/emulate.py (the port of
// gui/emulate_tab.py); this page renders the `emulate` namespace and sends
// the clicks back.

import { html, useEffect, useRef, useState, PageHead, Card, Button, Field, Select, Check,
  Chip, Note, Table, Modal, InfoBadge, Icon, tip, call, setField, cx } from "../core/ui.js";
import { useNs } from "../core/store.js";

export const css = true;

const INTRO3 = "Runs a real Stern Spike 3 game on this PC under emulation, in its own window, with sound and its virtual playfield. "
  + "Pick a card image: its first run decrypts it once with your OTP key, then it runs straight from that copy.";
const INTRO = "Runs a real Stern Spike 2 game binary on this PC under emulation, in its own window, with sound. "
  + "Pick a card image and it runs straight off it — nothing is extracted and the image is opened read only.";

// ------------------------------------------------------------ notices
// A notice whose first paragraph is its headline ("This PC cannot run the
// emulator yet.") shows that line in bold.
function Headed({ text }) {
  const i = (text || "").indexOf("\n\n");
  if (i <= 0 || i > 120) return text;
  return html`<b class="emu-nhead">${text.slice(0, i)}</b>${text.slice(i)}`;
}

function Notices({ s }) {
  const mac = s.platform === "darwin";
  const setupBtn = s.setup_btn ? html`<${Button} kind="primary" size="sm" disabled=${!s.setup_enabled}
      busy=${!s.setup_enabled} onClick=${() => call("emulate.setup_fix")}>${s.setup_label}<//>` : null;
  const dockerBtn = s.docker_btn ? html`<${Button} kind="primary" size="sm" disabled=${s.docker_enabled === false}
      onClick=${() => call("emulate.docker_fix")}>${s.docker_btn}<//>` : null;
  const out = [];
  if (s.rig_missing) out.push(html`<${Note} kind="warn"><${Headed} text=${s.rig_missing} /><//>`);
  if (s.docker_msg) out.push(html`<${Note} kind="warn" action=${mac ? (setupBtn || dockerBtn) : dockerBtn}>${s.docker_msg}<//>`);
  if (s.setup_msg) out.push(html`<${Note} kind="warn" action=${mac ? null : setupBtn}><${Headed} text=${s.setup_msg} /><//>`);
  if (s.rt_msg) out.push(html`<${Note} kind="warn" action=${s.rt_btn ? html`<${Button} kind="primary" size="sm"
      disabled=${!s.rt_enabled} busy=${!s.rt_enabled} onClick=${() => call("emulate.runtime_fix")}>${s.rt_label}<//>` : null}>${s.rt_msg}<//>`);
  if (!out.length) return null;
  return html`<div class="stack emu-notices">${out}</div>`;
}

// ------------------------------------------------------------ the rigs
// Several emulator rigs can be up on one PC, one per session or triage
// ticket (docs/plans/rig_slots.md).  Each has a colour - the band across the
// top of its playfield window - and a holder.  Shown only when there is
// something to say: this window drives a rig of its own, or another rig is
// held or running.  An ordinary install never sees it.
function ago(s) {
  if (s == null) return "";
  if (s < 60) return s + "s";
  if (s < 3600) return Math.floor(s / 60) + "m";
  return Math.floor(s / 3600) + "h" + String(Math.floor((s % 3600) / 60)).padStart(2, "0");
}

function RigStrip({ s }) {
  const rigs = s.rigs || [];
  const mine = rigs.find((r) => r.mine) || { slot: 0 };
  // A LAPSED hold is a free rig (riglock.sh: a lock is a lease, held only
  // while the rig is used), so it is neither shown as held nor counted busy.
  const held = (r) => (r.holder && r.state !== "lapsed") || r.run;
  const busy = rigs.filter(held);
  if (!mine.slot && !busy.some((r) => !r.mine)) return null;
  const chips = rigs.filter((r) => r.mine || held(r)).map((r) => {
    const run = r.run;
    // the game's clock against the wall's (PAD-649): a sweep's run says "4x"
    const speed = run && !run.stale && run.speed && Math.abs(run.speed - 1) > 1e-6
      ? (Math.round(run.speed * 100) / 100) + "x" : "";
    // the card copy this rig waits on (PAD-649): "copying Jaws LE 1.02 19%", or queued behind another copy
    const cp = !run && r.copy ? r.copy : null;
    const copyText = cp ? (cp.state === "queued" ? "card copy queued: " + cp.title
                                                 : "copying " + cp.title + " " + cp.pct + "%"
                                                   + (cp.total_mb ? " (" + (cp.done_mb / 1024).toFixed(1) + " of "
                                                                    + (cp.total_mb / 1024).toFixed(1) + " GB)" : ""))
                         : "";
    const what = run ? (run.stale ? run.game + " (no heartbeat " + ago(run.up_s) + ")"
                                  : run.game + " running " + ago(run.up_s) + (speed ? " at " + speed : ""))
                     : cp ? copyText
                     : (r.doing || "held") + (r.state === "active" && r.idle_s != null
                                              ? ", idle " + ago(r.idle_s) : "");
    const who = r.holder || (run && run.label) || "";
    const tipText = "Rig " + r.slot + (who ? ", held by " + who : "")
      + (r.held_s != null ? " for " + ago(r.held_s) : "")
      + (r.distro ? " (" + r.distro + ")" : "") + ". " + what + "."
      + (r.mine ? " This window drives this rig." : "");
    return html`<span class=${cx("emu-rig", r.mine && "mine", run && run.stale && "stale")}
        style=${"--rig-c:" + r.colour} title=${tipText}>
      <span class="emu-rig-n">${r.slot ? "Rig " + r.slot : "Main rig"}</span>
      ${who ? html`<span class="emu-rig-who">${who}</span>` : null}
      ${speed ? html`<span class="emu-rig-speed" title=${"The game runs its clock " + speed + " the wall's (PAD_SPEED)"}>${speed}</span>` : null}
      ${cp ? html`<span class=${cx("emu-rig-copy", cp.state === "queued" && "queued")} title=${copyText}>${cp.state === "queued" ? "copy queued" : cp.pct + "%"}</span>` : null}
      <span class="emu-rig-what">${r.mine && !r.holder && !run ? "this window" : what}</span>
    </span>`;
  });
  const free = rigs.filter((r) => r.slot && !held(r) && !r.mine).length;
  return html`<div class="row emu-rigs">
    <span class="eyebrow">Emulator rigs</span>
    ${chips}
    ${free ? html`<span class="small muted">${free} free</span>` : null}
  </div>`;
}

// ---------------------------------------------------------- run button
function RunButton({ s }) {
  const b = s.run_btn || { label: "Start emulator", enabled: false, mode: "start" };
  const kind = b.mode === "stop" ? "danger" : b.mode === "cancel" ? "" : "primary";
  const icon = b.mode === "stop" ? "stop" : b.mode === "cancel" ? "x" : b.mode === "start" ? "play" : null;
  const run = html`<${Button} kind=${kind} size="big" cls="emu-run" icon=${icon} busy=${b.mode === "busy"}
    disabled=${!b.enabled} onClick=${() => call("emulate.toggle")}>${b.label}<//>`;
  // PAD-735: Stop and Start in one press - the whole game booted again
  if (b.mode !== "stop") return run;
  return html`${run}<${Button} size="big" cls="emu-restart" icon="refresh"
    title="Stop the game and start it again, as switching the machine off and on does"
    onClick=${() => call("emulate.restart")}>Restart game<//>`;
}

function Volume({ s }) {
  const [v, setV] = useState(Math.round(s.volume ?? 100));
  const dragging = useRef(false);
  useEffect(() => { if (!dragging.current) setV(Math.round(s.volume ?? 100)); }, [s.volume]);
  const send = (x, flush) => setField("emulate", "volume", x, { delay: 80, flush });
  return html`<div class="row emu-vol">
    <label class="lbl" for="emu-vol">Volume</label>
    <input id="emu-vol" type="range" min="0" max="100" step="1" value=${v}
      onPointerDown=${() => { dragging.current = true; }}
      onPointerUp=${(e) => { dragging.current = false; send(Number(e.target.value), true); }}
      onInput=${(e) => { const x = Number(e.target.value); setV(x); send(x, false); }}
      onChange=${(e) => send(Number(e.target.value), true)} />
    <span class="mono small emu-volpct">${v}%</span>
    <${Check} ns="emulate" k="mute" checked=${s.mute} label="Mute" />
  </div>`;
}

// --------------------------------------------------------- card source
// A long card path shows its END (the file name) unless it is being edited.
function useEndScroll(ref, value) {
  useEffect(() => {
    const el = ref.current && ref.current.querySelector("input");
    if (el && document.activeElement !== el) el.scrollLeft = el.scrollWidth;
  }, [value]);
}

// Which card this is next to the project in the header (PAD-199).  The header
// and the Apply box follow the project; the run follows the field above, and
// a card from anywhere can be picked there.  So say which it is, and offer the
// project's own cards back.
function Which({ s }) {
  const w = s.which;
  if (!w || s.not_card) return null;
  const proj = html`<b>${w.project}</b>`;
  const ours = w.kind === "source" || w.kind === "build";
  let text;
  if (w.kind === "source") text = html`The card your project ${proj} was extracted from.`;
  else if (w.kind === "build") text = html`A card PAD built from your project ${proj}.`;
  else if (w.kind === "other_build") text = html`Not your project's card: PAD built this one from another project, <b>${w.other}</b>.`;
  else text = html`Not your project's card: ${proj} was extracted from ${w.source_name
    ? html`<span class="mono">${w.source_name}</span>` : "a different card"}.`;
  const era3 = (useNs("shell").mfr || {}).era === "spike3";
  const also = ours ? null : era3
    ? " It runs exactly as it is; to see your project's edits, build the card on the Write tab and use the last build."
    : s.overrides
    ? " With the box below ticked, your project's edits run on top of it."
    : " It runs exactly as it is; tick the box below to run your project's edits on top of it.";
  const btns = [];
  if (w.source) btns.push(html`<${Button} size="sm" kind=${ours ? "ghost" : ""} title=${w.source}
    onClick=${() => call("emulate.use_card", "source")}>Use the extracted card<//>`);
  if (w.build) btns.push(html`<${Button} size="sm" kind=${ours ? "ghost" : ""} title=${w.build}
    onClick=${() => call("emulate.use_card", "build")}>Use the last build<//>`);
  return html`<div class=${cx("note emu-which", !ours && "warn")} role="status">
    <span class=${cx("small grow emu-which-t", ours && "muted")}>
      <span class=${cx("emu-which-dot", ours ? "ok-ink" : "warn-ink")}>●</span> ${text}${also}</span>
    ${btns.length ? html`<div class="row emu-which-b">${btns}</div>` : null}
  </div>`;
}

function CardSource({ s }) {
  const era3 = (useNs("shell").mfr || {}).era === "spike3";
  const pathRef = useRef(null);
  useEndScroll(pathRef, s.card);
  const countries = (s.countries || []).map((c) => ({ value: c, label: c }));
  const powers = (s.powers || []).map((p) => ({ value: p, label: p }));
  const head = html`<span class="h2">Card image to run</span><span class="sp"></span>
    ${s.game ? html`<${Chip} kind="ok" dot title="The title read from the card's file name; the save states below are this title's.">${s.game}<//>` : null}`;
  // The hint (a refused Start's reason, a path, the WSL-boot paragraph) gets
  // a full-width row of its own under the button and the volume, as Tk's
  // own label under the controls did: it never shares a line with them.
  return html`<${Card} head=${head} cls="emu-card" footer=${html`
      <${RunButton} s=${s} />
      <${Volume} s=${s} />
      ${s.hint ? html`<span class="small dim emu-hint" role="status">${s.hint}</span>` : null}`}>
    <div class="row emu-src">
      <div class="grow emu-path" ref=${pathRef}>
        <${Field} ns="emulate" k="card" value=${s.card} mono placeholder=${era3 ? "Pick a Spike 3 card image" : "Pick a Spike 2 card image"} title=${s.card || ""} />
      </div>
      <${Button} drop onClick=${() => call("emulate.browse")}>Browse…<//>
      <${Button} kind="ghost" onClick=${() => call("emulate.open_cache")}
        title="Shows and manages the card cache: the copies of each card on the WSL disk that later boots start from. Deleting frees the space now; the card re-copies on its next boot.">Cache…<//>
    </div>
    ${s.not_card ? html`<div class="note emu-which warn" role="alert">
      <span class="small grow emu-which-t"><span class="emu-which-dot warn-ink">●</span> ${s.not_card}</span>
    </div>` : null}
    <${Which} s=${s} />
    <div class="grid2 emu-machine">
      <div class="stack emu-lblf"><label class="lbl" for="emu-country">Country (DIP switches)</label>
        <${Select} id="emu-country" ns="emulate" k="country" value=${s.country} options=${countries} title=${s.country_tip} /></div>
      <div class="stack emu-lblf"><label class="lbl" for="emu-power">Power</label>
        <${Select} id="emu-power" ns="emulate" k="power" value=${s.power} options=${powers} title=${s.power_tip} /></div>
      <div class="stack emu-lblf"><label class="lbl" for="emu-edition">Edition</label>
        <${Select} id="emu-edition" ns="emulate" k="edition" value=${s.edition || ""} options=${s.editions || []}
          disabled=${!s.editions_on} title=${s.edition_tip} /></div>
    </div>
    ${s.edition_note ? html`<div class="small muted emu-edition-note" role="status">${s.edition_note}</div>` : null}
    ${s.mains_note ? html`<div class="note warn emu-mains" role="status">
      <span class="small warn-ink">${s.mains_note}</span></div>` : null}
    <div class="row emu-flags">
      <${Check} checked=${s.select} label="Boot selector" title=${s.select_tip}
        onChange=${(v) => call("emulate.set_select", v)} />
      <${Check} ns="emulate" k="topper" checked=${s.topper} label="Topper" title=${s.topper_tip} />
      ${era3 ? null : html`<${Check} ns="emulate" k="launch_hold" checked=${!!s.launch_hold}
        label="Hold the ball in the shooter lane" title=${s.launch_hold_tip} />`}
      <${Check} ns="emulate" k="machine_screen" checked=${!!s.machine_screen}
        label="Show it through the machine's screen"
        title="Draws the game window through your project's Machine screen (Color profile tab), the way the Scenes preview does, so this PC shows the colors the machine's own screen will. Works on any card, a card you already wrote included, with or without your replaced assets. Off: you see the colors exactly as they go on the card, which on a PC look darker or brighter where your color profiles correct for the machine. Only the emulator's window: the card is never changed. Takes effect at the next Start." />
    </div>
    ${s.screen_live ? html`<div class="small muted">${s.screen_live}</div>` : null}
    ${era3 ? html`<div class="note emu-ovr" role="status"><span class="small muted">${S3_EDITS}</span></div>` : html`<div class=${cx("note emu-ovr", s.ovr_refused && "warn")}>
      <${Check} ns="emulate" k="overrides" checked=${s.overrides} wrap
        label="Apply my replaced assets on top, without rebuilding the card" />
      ${s.overrides && s.scene_edits_offer ? html`<div class="emu-ovr-sub">
        <${Check} ns="emulate" k="scene_edits" checked=${s.scene_edits !== false}
          label="Include my Scenes tab edits"
          title="On: the game runs with what you changed on the Scenes tab (and takes further edits there while it runs, for the screens it loads each time it shows them). Off: the scenes run as the card has them; everything else you replaced still applies." />
      </div>` : null}
      ${s.overrides && (s.leave_out_offer || []).length ? html`<div class="emu-ovr-sub emu-leave-out">
        <span class="small muted nw" ...${tip("For a quicker Start while you test one thing: what you tick here is not in this run, so it is not rebuilt or converted. Changing a tick builds your edits again once. Builds on the Write tab always carry everything. Back to all included each time the app starts.")}>Leave out of this run:</span>
        ${s.leave_out_offer.map((o) => html`<${Check} key=${o.key} checked=${o.on} label=${o.label} title=${o.tip}
          onChange=${(v) => call("emulate.set_leave_out", o.key, v)} />`)}
      </div>` : null}
      ${s.overrides ? html`<div class="emu-ovr-sub">
        ${s.colour_offer ? html`<${Check} ns="emulate" k="colour_stock" checked=${!!s.colour_stock}
          label="Stock colors: leave out my color profile"
          title="Your color profile corrects colors for the machine's screen, so on this PC it can look darker or warmer than you made it. Tick this to see your pictures and videos here exactly as you made them. Builds still apply the profile. Flip it while the game runs to switch live: a video or a screen the game loads each time it shows changes the next time it shows; a screen loaded at boot changes at the next Start." />` : null}
        ${s.colour_live ? html`<div class="small muted">${s.colour_live}</div>` : null}
      </div>` : null}
      <div class="row emu-ovr-row">
        <span class="lbl nw">Assets folder</span>
        <${Field} value=${s.assets} readOnly mono sm cls="grow" placeholder="(none)"
          title="The Write tab's Assets Folder: the edits that would run." />
      </div>
      <span class=${cx("small emu-ovr-hint", s.ovr_refused ? "warn-ink" : "muted")}>${s.ovr_hint}</span>
    </div>`}
  <//>`;
}

// PAD-1186: a Spike 3 run is a whole card (the Spike 3 rig has no override
// set), so a project's edits are seen by building them
const S3_EDITS = "To see your replaced assets here, build the card on the Write tab, then use the last build (or pick the built card above).";

// -------------------------------------------------------- save states
// A cell cut short shows the whole of it on hover, and every column but the
// last can be dragged wider (the Tk Treeviews' headers could).  The widths a
// drag leaves last for the session, like Tk's; they were never saved.
const SLOT_COLS = [
  { key: "slot", label: "Slot", width: "64px", cls: "mono", titleOf: (r) => r.iid },
  { key: "name", label: "Name", width: "minmax(96px,1fr)", titleOf: (r) => r.name || undefined },
  { key: "game", label: "Game", width: "minmax(70px,108px)", cls: "mono", titleOf: (r) => r.game || undefined },
  { key: "size", label: "Size", width: "64px", num: true },
  { key: "saved", label: "Saved", width: "96px", cls: "dim" },
];
const widthsKept = { slots: null, cache: null };
function useKeptWidths(key) {
  const [w, setW] = useState(widthsKept[key]);
  return [w, (next) => { widthsKept[key] = next; setW(next); }];
}

function SaveStates({ s }) {
  const rows = s.slots || [];
  const on = !!s.slots_enabled;
  const [widths, setWidths] = useKeptWidths("slots");
  const h = 32 + Math.max(3, Math.min(rows.length, 6)) * 34;
  const head = html`<span class="h2">Save states</span><${InfoBadge} text=${s.states_tip} />
    <span class="sp"></span><span class="small muted">saved and loaded from the virtual playfield window</span>`;
  // "No save states" only once the slots were read: before that (and while
  // WSL boots) the table is simply empty and the summary under it speaks.
  const empty = s.slots_read
    ? html`<div class="small muted emu-empty">${s.game ? "No save states for this title" : "No save states"}</div>`
    : null;
  return html`<${Card} head=${head} cls="emu-states" bodyCls="emu-states-bd">
    <div class="emu-states-row">
      <div class="stack emu-states-tbl">
        <${Table} columns=${SLOT_COLS} rows=${rows} rowKey=${(r) => r.iid} selected=${s.slot_sel}
          style=${`height:${h}px`} resizable widths=${widths} onResize=${setWidths}
          onSelect=${(r) => call("emulate.select_slot", r.iid)}
          empty=${empty} />
        <span class="small muted emu-sum">${s.slots_sum}</span>
      </div>
      <div class="stack emu-states-btns">
        <${Button} kind="primary" size="sm" disabled=${!on} title=${s.launch_tip}
          onClick=${() => call("emulate.slot_launch")}>Launch<//>
        <${Button} size="sm" disabled=${!on} onClick=${() => call("emulate.slots_refresh")}>Refresh<//>
        <${Button} size="sm" disabled=${!on} onClick=${() => call("emulate.slot_rename_begin")}>Rename…<//>
        <${Button} kind="ghost" size="sm" disabled=${!on} onClick=${() => call("emulate.slot_delete")}>Delete<//>
      </div>
    </div>
  <//>`;
}

// ------------------------------------------- replay a machine game (PAD-1786)
const MR_TIP = "Plays a game from your machine again in the emulator. Grab logs on the Network tab brings "
  + "back every switch of the machine's last games. Pick that zip and a game: a free rig boots the same card "
  + "with the machine's settings and gets each switch at the moment it happened.";

function clock(sec) {
  const s = Math.max(0, Math.round(sec || 0));
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
}

function LogSide({ head, rows, mark, follow }) {
  // live (PAD-1807): keep the newest line in view as the replay goes, unless the user scrolled up to read
  const box = useRef(null);
  const n = (rows || []).length;
  useEffect(() => {
    const el = box.current;
    if (follow && el && el.dataset.held !== "1") el.scrollTop = el.scrollHeight;
  }, [n, follow]);
  const onScroll = (e) => {
    const el = e.currentTarget;
    el.dataset.held = el.scrollHeight - el.scrollTop - el.clientHeight > 24 ? "1" : "";
  };
  return html`<div class="stack mr-log">
    <span class="small muted">${head}</span>
    <div class="mr-lines mono small" ref=${box} onScroll=${follow ? onScroll : null}>
      ${(rows || []).map(([t, text], i) => html`<div class=${cx("mr-line", i === mark && "mr-part")}>
        <span class="dim">${(t / 1000).toFixed(1)}</span> ${text}</div>`)}
      ${(rows || []).length ? null : html`<div class="muted">Nothing logged.</div>`}
    </div>
  </div>`;
}

function MachineReplay({ s }) {
  const r = s.mreplay || {};
  const run = r.run;
  const live = run && (run.state === "starting" || run.state === "running");
  const [jump, setJump] = useState("");
  const games = (r.games || []).map((g) => ({ value: String(g.i), label: g.label }));
  const cards = (r.cards || []).map((c) => ({ value: c, label: c.split(/[\\/]/).pop() }));
  const rep = r.report;
  const lv = rep ? null : r.live;          // the two logs so far, while the replay plays (PAD-1807)
  const head = html`<span class="h2">Replay a machine game</span><${InfoBadge} text=${MR_TIP} />`;
  return html`<${Card} head=${head} cls="emu-mreplay">
    <div class="stack">
      <div class="row">
        <${Button} size="sm" disabled=${live || r.busy} onClick=${() => call("emulate.mreplay_pick")}
          title="Pick the logs zip that Grab logs saved from the machine.">Pick logs zip…<//>
        <span class="small muted mono ell">${r.zip ? r.zip.split(/[\\/]/).pop() : "No logs picked"}</span>
      </div>
      ${games.length ? html`<div class="row">
        <span class="small">Game</span>
        <${Select} sm value=${r.sel == null ? "" : String(r.sel)} options=${games} disabled=${live}
          onChange=${(v) => call("emulate.mreplay_select", Number(v))} />
      </div>` : null}
      ${cards.length > 1 ? html`<div class="row">
        <span class="small">Card</span>
        <${Select} sm value=${r.card} options=${cards} disabled=${live}
          onChange=${(v) => call("emulate.mreplay_card", v)} />
      </div>` : null}
      ${r.why ? html`<span class="small muted">${r.why}</span>` : null}
      <div class="row">
        <${Button} kind="primary" size="sm" disabled=${live || !r.card || r.sel == null}
          title="Boots the card on a free rig and plays the machine's game back on it. Sound stays off."
          onClick=${() => call("emulate.mreplay_start")}>Start replay<//>
        <${Button} size="sm" disabled=${!live} onClick=${() => call("emulate.mreplay_stop")}
          title="Stops feeding the switches. The game is stopped and the rig is free again.">Stop<//>
      </div>
      ${run ? html`<div class="stack">
        <span class="small">${run.line}${run.slot ? ` (rig ${run.slot})` : ""}</span>
        <span class="small muted">${clock(run.at)} of ${clock(run.length)} · ${run.fed} of ${run.total} switch changes · ${run.speed}x${run.paused ? " · paused" : ""}</span>
        <div class="row">
          ${(r.speeds || []).map((k) => html`<${Button} size="sm" kind=${run.speed === k ? "primary" : "ghost"}
            disabled=${run.state !== "running"} onClick=${() => call("emulate.mreplay_speed", k)}>${k}x<//>`)}
          <${Button} size="sm" disabled=${run.state !== "running"} onClick=${() => call("emulate.mreplay_pause")}>
            ${run.paused ? "Resume" : "Pause"}<//>
        </div>
        ${r.jump === false ? html`<span class="small muted">A Spike 3 game replays at its own speed. You can pause or stop it, but not speed it up or jump ahead.</span>` : html`<div class="row">
          <${Field} sm width="70px" value=${jump} placeholder="m:ss" onChange=${setJump} />
          <${Button} size="sm" disabled=${run.state !== "running" || !jump}
            title="Runs fast to that time in the game, then goes on at the speed it had. A replay cannot go back."
            onClick=${() => {
              const p = String(jump).split(":").map(Number);
              const sec = p.length > 1 ? p[0] * 60 + p[1] : p[0];
              if (!Number.isNaN(sec)) call("emulate.mreplay_jump", sec);
            }}>Jump to<//>
        </div>`}
      </div>` : null}
      ${lv ? html`<div class="stack">
        <${Note} kind=${lv.parted ? "warn" : ""}>${lv.text}<//>
        <div class="row mr-sides">
          <${LogSide} head="On the machine, so far" rows=${lv.machine} follow=${true}
            mark=${lv.parted ? lv.parted.machine_index : -1} />
          <${LogSide} head="In the replay, so far" rows=${lv.replay} follow=${true}
            mark=${lv.parted ? lv.parted.replay_index : -1} />
        </div>
      </div>` : null}
      ${rep ? html`<div class="stack">
        <${Note} kind=${rep.parted || (rep.scores || []).some((x) => !x.same) ? "warn" : "ok"}>${rep.text}<//>
        <div class="row mr-sides">
          <${LogSide} head="On the machine" rows=${rep.machine} mark=${rep.parted ? rep.parted.machine_index : -1} />
          <${LogSide} head="In the replay" rows=${rep.replay} mark=${rep.parted ? rep.parted.replay_index : -1} />
        </div>
        <div class="row"><${Button} size="sm" kind="ghost" onClick=${() => call("emulate.mreplay_open_folder")}
          title="Opens the folder with the replay's logs and a picture of the screen at the end.">Open the replay's folder<//></div>
      </div>` : null}
    </div>
  <//>`;
}

// ------------------------------------------------------------- status
function Status({ s }) {
  const v = s.vals || {};
  const kind = s.state_kind || "";
  const dropping = /dropping/.test(v.audio || "");
  const known = v.state && v.state !== "—";
  return html`<${Card} head=${html`<span class="h2">Status</span><span class="sp"></span>
      ${known ? html`<${Chip} kind=${kind} dot>${v.state}<//>` : null}`} cls="emu-status">
    <div class="kv emu-kv">
      <span class="k">State</span>
      <span class="row emu-state">${v.state || "—"}${s.state_tip ? html`<${InfoBadge} text=${s.state_tip} />` : null}</span>
      <span class="k">Processes</span><span>${v.procs || "—"}</span>
      <span class="k">Game CPU / memory</span><span class="mono">${v.cpu || "—"}</span>
      <span class="k">Renderer</span>
      <span class=${cx("row mono", s.host_tip && "warn-ink")}>${v.host || "—"}${s.host_tip ? html`<${InfoBadge} text=${s.host_tip} />` : null}</span>
      <span class="k">Audio</span><span class=${cx("mono", dropping && "warn-ink")}>${v.audio || "—"}</span>
    </div>
  <//>`;
}

// The game window and the virtual playfield open on every platform: under
// WSL the playfield is a Windows process PAD or the run opens, on a Linux
// desktop (and inside the macOS container) watch.sh opens it as a local Tk
// window.  A window is named by its real title only when the card's file
// name gives the game; otherwise it is described, never a placeholder.
function WindowsCard({ s }) {
  const game = s.game;
  const era3 = (useNs("shell").mfr || {}).era === "spike3";
  const mac = s.platform === "darwin";
  const gameWin = html`<div class="note emu-win"><div class="stack">
      ${game ? html`<b class="emu-wt mono">${game} - Stern ${era3 ? "Spike 3" : "Spike 2"} emulator</b>` : html`<b class="emu-wt">The game window</b>`}
      <span class="small">${era3 ? "The game's own picture and sound; its keys work in that window."
        : "The game's own picture and sound, with a “Controls - Spike 2 emulator” window beside it that lists the keys."}</span>
    </div></div>`;
  const playfield = html`<div class="note emu-win"><div class="stack">
      ${game ? html`<b class="emu-wt mono">${game} - virtual playfield</b>` : html`<b class="emu-wt">The virtual playfield</b>`}
      <span class="small">Every switch by name, the key panel, Insert coin · Start · Plunge · Reset balls · Clear switch alerts, and Save state / Load state.</span>
    </div></div>`;
  // PAD-1071: the Sound and video log, a window of its own the user opens (a browser session
  // opens the page in a window of the browser's)
  const openLog = async () => {
    const r = await call("emulate.log_open");
    if (r && r.url) window.open(r.url, "pad-sound-video-log", "width=760,height=640");
  };
  const logWin = html`<div class="note emu-win"><div class="row emu-win-row"><div class="stack">
      <b class="emu-wt">Sound and video log</b>
      <span class="small">Every sound and clip the game plays, in order, from Start to Stop. Play a sound from it, or open a sound or clip on its tab. Put it beside the game wherever you like.</span>
    </div><${Button} size="sm" onClick=${openLog}
      title="Open the Sound and video log, or bring it back in front">Open<//></div></div>`;
  let body;
  if (mac) {
    body = html`
      <div class="note emu-win"><div class="stack">
        <b class="emu-wt">Screen Sharing</b>
        <span class="small">On macOS the game runs in a container and its picture is shown over VNC: Screen Sharing opens by itself once a run starts here (VNC password: pinball). The game window and the virtual playfield appear inside that picture.</span>
      </div></div>`;
  } else {
    body = html`${gameWin}${playfield}
      <span class="small muted">Both open by themselves at Start. Reset windows above puts them back on screen if one is lost.</span>
      ${logWin}`;
  }
  return html`<${Card} title="Windows the emulator opens" cls="emu-wins">${body}<//>`;
}

// PAD-811: where the game window goes, full screen or a window on a chosen
// monitor, borderless or framed (tools/spike2_emu/padisplay.py).  Each
// change is saved at once and a running game's window follows it.
const DISPLAY_MODES = [
  { value: "free", label: "Where I leave it" },
  { value: "fullscreen", label: "Full screen" },
  { value: "window", label: "Window" },
];

function GameDisplay({ s }) {
  const d = s.gdisp;
  if (!d || s.platform !== "win32") return null;
  const set = (k, v) => call("emulate.display_set", k, v);
  const free = d.mode === "free";
  // a label and its field wrap together, never a label left at a line's end
  const num = (k, label) => html`<span class="emu-gd-f"><label class="lbl small" for=${"emu-gd-" + k}>${label}</label>
    <${Field} id=${"emu-gd-" + k} sm type="number" width=${76} value=${String(d[k])} onCommit=${(v) => set(k, v)} /></span>`;
  return html`<${Card} title="Game display" cls="emu-gdisp">
    <div class="row wrap">
      <label class="lbl small" for="emu-gd-mon">Monitor</label>
      <${Select} id="emu-gd-mon" sm width=${190} value=${d.monitor} options=${d.mons} disabled=${free}
        onChange=${(v) => set("monitor", v)} title="The monitor the game window goes on. 1 is the main one." />
      <${Select} sm width=${150} value=${d.mode} options=${DISPLAY_MODES} onChange=${(v) => set("mode", v)}
        title="Where I leave it: where you last dragged it, with its frame. Full screen: fills the monitor. Window: the size and place below, on that monitor." />
      <${Check} label="Borderless" checked=${!d.border} disabled=${free} onChange=${(v) => set("border", !v)}
        title="No title bar or frame around the game's picture." />
    </div>
    ${d.mode === "window" ? html`<div class="row wrap">${num("rx", "X")}${num("ry", "Y")}${num("w", "Width")}${num("h", "Height")}</div>` : null}
    <span class="small muted">${(d.text || "").charAt(0).toUpperCase() + (d.text || "").slice(1)}. Changes apply at once, to a running game too.</span>
  <//>`;
}

// ------------------------------------------------------------- modals
const CACHE_COLS = [
  { key: "label", label: "Card", width: "minmax(160px,1.2fr)", cls: "mono", titleOf: (r) => r.label },
  { key: "size", label: "On disk", width: "80px", num: true },
  { key: "booted", label: "Last used", width: "150px",
    titleOf: (r) => (/^copied /.test(r.booted || "") ? "Never booted: this is when it was copied, not when it was last used" : r.booted || undefined) },
  { key: "source", label: "Image", width: "190px", titleOf: (r) => r.why ? r.source + " (" + r.why + ")" : r.source || undefined },
  { key: "use", label: "In use", width: "70px", titleOf: (r) => r.use ? "A running emulator reads this card, or it is being copied: it cannot be deleted now" : undefined },
  { key: "src", label: "Source image", width: "minmax(0,1.4fr)", cls: "mono dim", titleOf: (r) => r.src || undefined },
];

function CacheModal({ c }) {
  const rows = c.rows || [];
  const sel = new Set(c.sel || []);
  const [widths, setWidths] = useKeptWidths("cache");
  // anchor: where a Shift range starts; cursor: the row the keyboard is on.
  // Tk's extended-select Treeview: Up/Down move and select one row, Shift
  // extends from the anchor, Ctrl-click toggles, Shift-click ranges.
  const anchor = useRef(null);
  const cursor = useRef(null);
  const wrap = useRef(null);
  const keepInView = (i) => {
    const el = wrap.current && wrap.current.querySelector(".scroller");
    if (!el) return;
    const rh = 34, y = i * rh;
    if (y < el.scrollTop) el.scrollTop = y;
    else if (y + rh > el.scrollTop + el.clientHeight - rh) el.scrollTop = y - el.clientHeight + rh * 2;
  };
  const pick = (r, i, e) => {
    if (!rows.length) return;
    let next;
    if (e && e.type === "keydown") {
      // the Table's own arrow handling cannot see a Set's cursor: move from
      // the row the keyboard (or the last click) left off at
      if (e.key !== "ArrowDown" && e.key !== "ArrowUp") return;
      const from = cursor.current == null ? -1 : Math.min(cursor.current, rows.length - 1);
      i = e.key === "ArrowDown" ? Math.min(rows.length - 1, from + 1) : Math.max(0, from - 1);
      r = rows[i];
      cursor.current = i;
      if (e.shiftKey && anchor.current != null) {
        const [a, b] = [Math.min(anchor.current, i), Math.max(anchor.current, i)];
        next = new Set();
        for (let k = a; k <= b; k++) next.add(rows[k].label);
      } else {
        next = new Set([r.label]);
        anchor.current = i;
      }
      keepInView(i);
    } else if (e && e.shiftKey && anchor.current != null) {
      const [a, b] = [Math.min(anchor.current, i), Math.max(anchor.current, i)];
      next = new Set(e.ctrlKey || e.metaKey ? sel : []);
      for (let k = a; k <= b; k++) next.add(rows[k].label);
      cursor.current = i;
    } else if (e && (e.ctrlKey || e.metaKey)) {
      next = new Set(sel);
      if (next.has(r.label)) next.delete(r.label); else next.add(r.label);
      anchor.current = i;
      cursor.current = i;
    } else {
      next = new Set([r.label]);
      anchor.current = i;
      cursor.current = i;
    }
    call("emulate.cache_select", [...next]);
  };
  // a different set of rows (a refresh after a delete) starts the keyboard
  // over, as a fresh Treeview did
  const rowsKey = rows.map((x) => x.label).join("\n");
  useEffect(() => { anchor.current = null; cursor.current = null; }, [rowsKey]);
  const close = () => call("emulate.cache_close");
  const limits = (c.limits || []).map((o) => ({ value: String(o.gb), label: o.text }));
  return html`<${Modal} title="Card cache — Spike 2 emulator" icon="disk" xwide onClose=${close} cls="emu-cache"
    footer=${html`<span class="small muted grow emu-cache-hint">${c.sel_text || c.hint}</span>
      <${Button} disabled=${c.busy || !c.unused} onClick=${() => call("emulate.cache_select_unused")}
        title="Selects every card that will not be missed: a copy that never finished, one whose image was rebuilt, deleted or renamed since, or one not used for 30 days. Never one in use or the library's.">Select unused<//>
      <${Button} kind="danger" disabled=${c.busy || !sel.size} onClick=${() => call("emulate.cache_delete")}>Delete selected…<//>
      <${Button} disabled=${c.busy} onClick=${() => call("emulate.cache_refresh")}>Refresh<//>
      <${Button} onClick=${close}>Close<//>`}>
    <div class="row">${c.busy ? html`<span class="spin"></span>` : null}<span class="grow">${c.head}</span>
      ${limits.length ? html`<label class="lbl small" for="emu-cache-limit">Keep the cache under</label>
        <${Select} id="emu-cache-limit" sm width=${110} value=${String(c.limit)} options=${limits} disabled=${c.busy}
          onChange=${(v) => call("emulate.cache_set_limit", Number(v))}
          title="When a new card is copied and the cache would grow past this, the least recently booted cards are deleted first (cards whose image changed go before any). Cards in use and the library's are kept." />` : null}</div>
    <div class="emu-cache-tbl" ref=${wrap}>
      <${Table} columns=${CACHE_COLS} rows=${rows} rowKey=${(r) => r.label} selected=${sel}
        onSelect=${pick} style="height:300px" resizable widths=${widths} onResize=${setWidths}
        rowClass=${(r) => (r.locked ? "dim" : undefined)} />
    </div>
    ${c.note ? html`<div class="small muted emu-cache-note">${c.note}</div>` : null}
  <//>`;
}

// Tk's dialog renamed ONLY from its Rename button or Return; Cancel, Escape
// and the close box changed nothing.  So this is a plain input, not a Field
// (a Field commits on blur, and the click on Cancel or X blurs it first).
function RenameModal({ r }) {
  const [val, setVal] = useState(r.value || "");
  const ref = useRef(null);
  useEffect(() => { if (ref.current) ref.current.focus(); }, []);
  const go = () => call("emulate.slot_rename", ref.current ? ref.current.value : val);
  const cancel = () => call("emulate.slot_rename_cancel");
  return html`<${Modal} title="Rename slot" onClose=${cancel}
    footer=${html`<${Button} kind="primary" onClick=${go}>Rename<//><${Button} onClick=${cancel}>Cancel<//>`}>
    <label class="lbl" for="emu-rename">Name for '${r.slot}':</label>
    <div class="field"><input id="emu-rename" ref=${ref} type="text" value=${val} spellcheck="false"
      onInput=${(e) => setVal(e.target.value)}
      onKeyDown=${(e) => { if (e.key === "Enter") { e.preventDefault(); go(); } }} /></div>
  <//>`;
}

// --------------------------------------------------------------- page
export default function EmulateTab() {
  const s = useNs("emulate");
  const era3 = (useNs("shell").mfr || {}).era === "spike3";
  const win = s.platform === "win32";
  return html`<div class="page emu">
    <${PageHead} title="Emulate" sub=${era3 ? INTRO3 : INTRO}>
      <${Button} disabled=${!s.check_enabled} busy=${!s.check_enabled}
        title="Re-checks what this PC needs to run the emulator and writes the full report to the log, including a machine with nothing wrong. It changes nothing."
        onClick=${() => call("emulate.check_setup")}>${s.check_label || "Check setup…"}<//>
      ${win ? html`<${Button} kind="ghost" disabled=${!s.fixaud_enabled} onClick=${() => call("emulate.restart_wsl")}
        title="The cure for an emulator window that will not close, or crackly sound. It closes everything running in WSL.">Restart WSL…<//>` : null}
      <${Button} kind="ghost" disabled=${!s.winreset_enabled} onClick=${() => call("emulate.reset_windows")}
        title="Forget where the emulator windows were, so they open at their default position and size next time.">Reset windows<//>
    <//>
    <${Notices} s=${s} />
    <${RigStrip} s=${s} />
    <div class="cols c75 emu-cols">
      <div class="stack emu-col">
        <${CardSource} s=${s} />
        <${SaveStates} s=${s} />
        <${MachineReplay} s=${s} />
      </div>
      <div class="stack emu-col">
        <${Status} s=${s} />
        <${WindowsCard} s=${s} />
        <${GameDisplay} s=${s} />
      </div>
    </div>
    ${s.cache ? html`<${CacheModal} c=${s.cache} />` : null}
    ${s.rename ? html`<${RenameModal} key=${s.rename.slot} r=${s.rename} />` : null}
  </div>`;
}

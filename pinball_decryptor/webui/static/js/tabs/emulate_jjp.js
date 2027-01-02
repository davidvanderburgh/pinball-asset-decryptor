// Emulate (Jersey Jack): run a JJP game on this PC.  Python half:
// webui/tabs/emulate_jjp.py (the Tk panel was gui/jjp_emulate_tab.py).

import { html, PageHead, Card, Button, PathField, Field, Seg, Chip, Note, Select, InfoBadge, call, tip } from "../core/ui.js";
import { GamepadCard } from "../core/gamepad_card.js";
import { BootCard } from "../core/bootsteps.js";
import { useNs } from "../core/store.js";
import { VolumeControl, StateChip, PlayProject, SeeInGame, LogCard, introLines } from "./emulate_jjp_shared.js";
import { clock, ClipPart, LogSide, RunControls, speedText } from "./mreplay_shared.js";

export const css = true;

// ------------------------------------------- replay a machine game (PAD-1805)
const MR_TIP = "Plays a game from your machine again on this PC. Grab logs on the Network tab brings back "
  + "every switch of the machine's last games. Pick that zip and a game: the rig starts the same game version "
  + "with the machine's settings and gets each switch at the moment it happened.";

function MachineReplay({ s }) {
  const r = s.mreplay || {};
  const run = r.run;
  const clip = r.clip;                     // PAD-2469: Save a video
  const clipping = !!clip && (clip.state === "replay" || clip.state === "draw");
  const live = clipping || (run && (run.state === "starting" || run.state === "running"));
  const games = (r.games || []).map((g) => ({ value: String(g.i), label: g.label }));
  const isos = (r.isos || []).map((c) => ({ value: c, label: c.split(/[\\/]/).pop() }));
  const rep = r.report;
  const head = html`<span class="h2">Replay a machine game</span><${InfoBadge} text=${MR_TIP} />`;
  return html`<${Card} head=${head} cls="emu-mreplay">
    <div class="stack">
      <div class="row">
        <${Button} size="sm" disabled=${live || r.busy} onClick=${() => call("emulate_jjp.mreplay_pick")}
          title="Pick the logs zip that Grab logs saved from the machine.">Pick logs zip…<//>
        <span class="small muted mono ell">${r.zip ? r.zip.split(/[\\/]/).pop() : "No logs picked"}</span>
      </div>
      ${games.length ? html`<div class="row">
        <span class="small">Game</span>
        <${Select} sm value=${r.sel == null ? "" : String(r.sel)} options=${games} disabled=${live}
          onChange=${(v) => call("emulate_jjp.mreplay_select", Number(v))} />
      </div>` : null}
      ${isos.length > 1 ? html`<div class="row">
        <span class="small">ISO</span>
        <${Select} sm value=${r.iso} options=${isos} disabled=${live}
          onChange=${(v) => call("emulate_jjp.mreplay_iso", v)} />
      </div>` : null}
      ${r.why ? html`<span class="small muted">${r.why}</span>` : null}
      <div class="row">
        <${Button} kind="primary" size="sm" disabled=${live || !r.iso || r.sel == null}
          title="Starts the game on the rig with the machine's settings and plays the machine's game back on it. Sound stays off."
          onClick=${() => call("emulate_jjp.mreplay_start")}>Start replay<//>
        <${Button} size="sm" disabled=${!live || clipping} onClick=${() => call("emulate_jjp.mreplay_stop")}
          title="Stops the replay and the game. The rig gets its own settings back.">Stop<//>
      </div>
      ${run && !clipping ? html`<div class="stack">
        <span class="small">${run.line}</span>
        <span class="small muted">${clock(run.at)} of ${clock(run.length)} · ${run.fed} of ${run.total} switch changes${speedText(run)}${run.paused ? " · paused" : ""}</span>
        <${RunControls} r=${r} go=${(what, ...a) => call(`emulate_jjp.${what}`, ...a)} />
      </div>` : null}
      ${clip && r.sel != null ? html`<${ClipPart} c=${clip} ns="emulate_jjp" ready=${!!r.iso} busy=${live} />` : null}
      ${rep ? html`<div class="stack">
        <${Note} kind=${rep.parted || (rep.scores || []).some((x) => !x.same) ? "warn" : "ok"}>${rep.text}<//>
        <div class="row mr-sides">
          <${LogSide} head="On the machine" rows=${rep.machine} mark=${rep.parted ? rep.parted.machine_index : -1} />
          <${LogSide} head="In the replay" rows=${rep.replay} mark=${rep.parted ? rep.parted.replay_index : -1} />
        </div>
        <div class="row"><${Button} size="sm" kind="ghost" onClick=${() => call("emulate_jjp.mreplay_open_folder")}
          title="Opens the folder with the replay's logs.">Open the replay's folder<//></div>
      </div>` : null}
    </div>
  <//>`;
}

export default function EmulateJJP() {
  const s = useNs("emulate_jjp");
  const shell = useNs("shell");
  const up = !!s.up;
  const cells = s.cells || [];
  const hist = (shell.path_history && shell.path_history.jjp_emulate_iso) || [];
  // the spinner is Start's own (a start or stop in flight); a WSL restart
  // only greys Start and spins on Fix stuck state
  const goKind = s.go_busy ? "" : up ? "danger" : "primary";
  const footer = html`
    <${Button} kind=${goKind} guide="emu-start" size="big" icon=${up ? "stop" : "play"} busy=${s.go_busy}
      disabled=${!s.go_enabled} onClick=${() => call("emulate_jjp.toggle")}>${s.go_label || "Start"}<//>
    ${up && !s.busy ? html`<${Button} size="big" cls="emu-restart" icon="refresh" title=${s.restart_tip}
      onClick=${() => call("emulate_jjp.restart")}>Restart game<//>` : null}
    <${Button} kind="ghost" title=${s.fix_tip} disabled=${!s.fix_enabled} busy=${s.fix_busy}
      onClick=${() => call("emulate_jjp.fix_state")}>${s.fix_label || "Fix stuck state"}<//>
    <span class="emu-sp"></span>
    <${VolumeControl} ns="emulate_jjp" s=${s} title=${s.volume_tip} />`;
  return html`<div class="page emu-page">
    <${PageHead} title="Emulate" sub=${introLines(s.intro)} />
    <div class="cols c75 emu-cols">
      <div class="stack emu-col">
        <${Card} title="Game ISO" cls="emu-src"
          extra=${s.game ? html`<${Chip} kind="ok" dot>${s.game}<//>` : null} footer=${footer}>
          <${PathField} guide="emu-card" ns="emulate_jjp" k="iso" value=${s.iso} title=${s.iso_tip} history=${hist}
            placeholder="A JJP release ISO (Clonezilla image)" onBrowse=${() => call("emulate_jjp.browse")} />
          <span class="small muted">${s.iso_tip}</span>
          <${PlayProject} ns="emulate_jjp" s=${s} />
          <div class="row" style="gap:8px;align-items:center" title=${s.model_tip}>
            <span>Model</span>
            <${Seg} ns="emulate_jjp" k="model" value=${s.model || ""}
              options=${[{ value: "", label: "From the key" },
                         { value: "se", label: "Standard" },
                         { value: "le", label: "Limited" },
                         { value: "ce", label: "Collector's" }]} />
          </div>
        <//>
        <${Card} title="Security key" cls="emu-key">
          <div class="stack" style="gap:10px">
            <div class=${"emu-keybadge " + (s.key_tone || "")}>
              <span class="emu-keypic"><img src="/static/img/security_key.png" alt="" />
                ${s.key_tone ? html`<span class="emu-keymark">${
                  s.key_tone === "ok" ? "✓" : s.key_tone === "wait" ? "…" : "✕"}</span>` : null}</span>
              <span class="emu-keytext">${s.key_text || "Looking for the key…"}</span>
            </div>
            <div class="row" ...${tip(s.key_tip)}>
              <${Seg} ns="emulate_jjp" k="key_where" value=${s.key_where || "local"}
                options=${[{ value: "local", label: "In this PC" },
                           { value: "usbip", label: "On another PC (network)" }]} />
            </div>
            ${s.key_where === "usbip" ? html`<div class="row" style="gap:8px">
              <${Field} ns="emulate_jjp" k="key_server" value=${s.key_server} mono cls="grow"
                title=${s.server_tip} placeholder="Key server: name or IP address" />
              <${Field} ns="emulate_jjp" k="key_busid" value=${s.key_busid} mono width=${140}
                title=${s.busid_tip} placeholder="Bus ID (any)" />
              <${Button} onClick=${() => call("emulate_jjp.test_key")}>Test<//>
            </div>` : null}
            ${s.key_where === "usbip" ? html`<div class="row" style="gap:8px" ...${tip(s.stick_tip)}>
              <${Button} kind="ghost" onClick=${() => call("emulate_jjp.keyshare_stick", "install")}>Key sharing stick for a JJP machine…<//>
              <${Button} kind="ghost" onClick=${() => call("emulate_jjp.keyshare_stick", "remove")}>Stick that takes it out…<//>
            </div>` : null}
            <div class="row" style="gap:8px">
              <${Button} kind="ghost" title=${s.find_tip}
                disabled=${s.up || (s.busy && !s.find_busy)}
                onClick=${() => call("emulate_jjp.find_key_game")}>${s.find_label || "Find the key's game"}<//>
              ${s.key_where === "local" && s.key_server_ok
                ? html`<${Button} kind="ghost" title=${s.keyserver_tip} onClick=${() => call("emulate_jjp.key_server")}>Key server…<//>` : null}
            </div>
            ${s.key_msg
              ? html`<span class=${"small " + (s.key_bad ? "warn-ink" : "muted")}>${s.key_msg}</span>` : null}
          </div>
        <//>
        <${MachineReplay} s=${s} />
        ${s.note ? html`<${Note} kind="warn">${s.note}<//>` : null}
      </div>
      <div class="stack emu-col">
        <${SeeInGame} ns="emulate_jjp" s=${s} />
        <${LogCard} ns="emulate_jjp" s=${s} />
        <${BootCard} boot=${s.boot} />
        <${Card} title="Status" extra=${html`<${StateChip} tone=${s.tone} label=${s.state_label} />`}>
          ${s.state_hint ? html`<div class=${"emu-hint " + (s.tone === "warn" ? "warn" : "")}>${s.state_hint}</div>` : null}
          <div class="kv emu-kv">
            ${cells.map((c) => html`<span class="k">${c.label}</span><span class="mono v">${c.value}</span>`)}
          </div>
        <//>
        <${GamepadCard} ns="emulate_jjp" s=${s} />
      </div>
    </div>
  </div>`;
}

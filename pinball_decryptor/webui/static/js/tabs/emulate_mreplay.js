// Replay a machine game (PAD-1786; Spooky PAD-1806): the card on the Stern and
// Spooky Emulate tabs (Spike 3 too, PAD-1804).  Python half: webui/emulate_replay.py (MachineReplayMixin,
// SpookyMachineReplayMixin); the namespace's `mreplay` key drives it.  A Spooky
// game runs at its own speed, so its card has Pause and Stop only.

import { html, useState, Card, Button, Field, Select, Note, InfoBadge, call } from "../core/ui.js";
import { clock, ClipPart, LogSide } from "./mreplay_shared.js";

const MR_TIP = "Plays a game from your machine again in the emulator. Grab logs on the Network tab brings "
  + "back every switch of the machine's last games. Pick that zip and a game: a free rig boots the same card "
  + "with the machine's settings and gets each switch at the moment it happened.";
const MR_TIP_SPOOKY = "Plays a game from your machine again in the emulator. With PAD's modes on the machine, "
  + "each game's switches go onto the USB stick when the game ends. Pick that stick's logs and a game: a free rig "
  + "boots the same update with the machine's settings and gets each switch at the moment it happened.";

export function MachineReplay({ s, ns = "emulate" }) {
  const r = s.mreplay || {};
  const spooky = !!r.spooky;
  const run = r.run;
  const clip = r.clip;                     // PAD-2469: Save a video
  const clipping = !!clip && (clip.state === "replay" || clip.state === "draw");
  const live = clipping || (run && (run.state === "starting" || run.state === "running"));
  const [jump, setJump] = useState("");
  const games = (r.games || []).map((g) => ({ value: String(g.i), label: g.label }));
  const cards = (r.cards || []).map((c) => ({ value: c, label: c.split(/[\\/]/).pop() }));
  const rep = r.report;
  const lv = rep ? null : r.live;          // the two logs so far, while the replay plays (PAD-1807)
  const go = (what, ...a) => call(`${ns}.${what}`, ...a);
  const head = html`<span class="h2">Replay a machine game</span><${InfoBadge} text=${spooky ? MR_TIP_SPOOKY : MR_TIP} />`;
  return html`<${Card} head=${head} cls="emu-mreplay">
    <div class="stack">
      <div class="row">
        <${Button} size="sm" disabled=${live || r.busy} onClick=${() => go("mreplay_pick")}
          title=${spooky ? "Pick the pad_logs folder's info.txt from the machine's USB stick, or a zip of that folder."
            : "Pick the logs zip that Grab logs saved from the machine."}>${spooky ? "Pick USB stick logs…" : "Pick logs zip…"}<//>
        <span class="small muted mono ell">${r.zip ? r.zip.split(/[\\/]/).pop() : "No logs picked"}</span>
      </div>
      ${games.length ? html`<div class="row">
        <span class="small">Game</span>
        <${Select} sm value=${r.sel == null ? "" : String(r.sel)} options=${games} disabled=${live}
          onChange=${(v) => go("mreplay_select", Number(v))} />
      </div>` : null}
      ${cards.length > 1 ? html`<div class="row">
        <span class="small">${spooky ? "Update" : "Card"}</span>
        <${Select} sm value=${r.card} options=${cards} disabled=${live}
          onChange=${(v) => go("mreplay_card", v)} />
      </div>` : null}
      ${r.why ? html`<span class="small muted">${r.why}</span>` : null}
      <div class="row">
        <${Button} kind="primary" size="sm" disabled=${live || !r.card || r.sel == null}
          title=${spooky ? "Boots the update on a free rig and plays the machine's game back on it. Sound stays off."
            : "Boots the card on a free rig and plays the machine's game back on it. Sound stays off."}
          onClick=${() => go("mreplay_start")}>Start replay<//>
        <${Button} size="sm" disabled=${!live || clipping} onClick=${() => go("mreplay_stop")}
          title="Stops feeding the switches. The game is stopped and the rig is free again.">Stop<//>
        ${spooky ? null : html`<${Button} size="sm"
          onClick=${() => call("ui.select_tab", "network").then(() => call("network.timeline_open_emulator"))}
          title="Shows a game the emulator recorded on this computer as a timeline, and plays it back.">Open an emulator game<//>`}
      </div>
      ${run && !clipping ? html`<div class="stack">
        <span class="small">${run.line}${run.slot ? ` (rig ${run.slot})` : ""}</span>
        <span class="small muted">${clock(run.at)} of ${clock(run.length)} · ${run.fed} of ${run.total} switch changes${spooky ? "" : ` · ${run.speed}x`}${run.paused ? " · paused" : ""}</span>
        <div class="row">
          ${(r.speeds || []).map((k) => html`<${Button} size="sm" kind=${run.speed === k ? "primary" : "ghost"}
            disabled=${run.state !== "running"} onClick=${() => go("mreplay_speed", k)}>${k}x<//>`)}
          <${Button} size="sm" disabled=${run.state !== "running"} onClick=${() => go("mreplay_pause")}
            title=${spooky ? "Freezes the game and the replay together. A Spooky game runs at its own speed, so it cannot go faster or skip ahead." : ""}>
            ${run.paused ? "Resume" : "Pause"}<//>
        </div>
        ${spooky || r.jump === false ? null : html`<div class="row">
          <${Field} sm width="70px" value=${jump} placeholder="m:ss" onChange=${setJump} />
          <${Button} size="sm" disabled=${run.state !== "running" || !jump}
            title="Runs fast to that time in the game, then goes on at the speed it had. A replay cannot go back."
            onClick=${() => {
              const p = String(jump).split(":").map(Number);
              const sec = p.length > 1 ? p[0] * 60 + p[1] : p[0];
              if (!Number.isNaN(sec)) go("mreplay_jump", sec);
            }}>Jump to<//>
        </div>`}
      </div>` : null}
      ${clip && r.sel != null ? html`<${ClipPart} c=${clip} ns=${ns} ready=${!!r.card} busy=${live} />` : null}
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
        <div class="row"><${Button} size="sm" kind="ghost" onClick=${() => go("mreplay_open_folder")}
          title="Opens the folder with the replay's logs and a picture of the screen at the end.">Open the replay's folder<//></div>
      </div>` : null}
    </div>
  <//>`;
}

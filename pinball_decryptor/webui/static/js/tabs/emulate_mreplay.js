// Replay a machine game (PAD-1786; Spike 3 PAD-1804, Spooky PAD-1806, AP, BoF, DP and PB PAD-2376): the card on
// every maker's Emulate tab but Jersey Jack's (emulate_jjp.js has its own).  Python half: webui/emulate_replay.py
// and emulate_replay_makers.py; the namespace's `mreplay` key drives it, and its `kind` says what the games boot
// from: "card" (Stern), "usb" (Spooky: an update, logs from the USB stick), "update", or "either" (Dutch Pinball: The Big Lebowski's
// logs come from Grab logs, Alice's Adventures in Wonderland's on a USB stick; PAD-2543).

import { html, Card, Button, Select, Note, InfoBadge, call } from "../core/ui.js";
import { clock, ClipPart, LogSide, RunControls, speedText } from "./mreplay_shared.js";

const MR_TIP = "Plays a game from your machine again in the emulator. Grab logs on the Network tab brings "
  + "back every switch of the machine's last games. Pick that zip and a game: a free rig boots the same card "
  + "with the machine's settings and gets each switch at the moment it happened.";
const MR_TIP_UPDATE = "Plays a game from your machine again in the emulator. With PAD's modes on the machine, "
  + "it keeps the switches of its last games, and Grab logs on the Network tab brings them back. Pick that zip and "
  + "a game: a free rig boots the same game version with the machine's settings and gets each switch at the moment "
  + "it happened.";
const MR_TIP_SPOOKY = "Plays a game from your machine again in the emulator. With PAD's modes on the machine, "
  + "each game's switches go onto the USB stick when the game ends. Pick that stick's logs and a game: a free rig "
  + "boots the same update with the machine's settings and gets each switch at the moment it happened.";

const MR_TIP_EITHER = "Plays a game from your machine again in the emulator. PAD's modes on the machine keep the "
  + "switches of its last games. The Big Lebowski: Grab logs on the Network tab brings them back. Alice's "
  + "Adventures in Wonderland: they go onto the USB stick in the machine when a game ends. Pick those logs and a "
  + "game: a free rig boots the same version with the machine's settings and gets each switch at the moment it "
  + "happened.";
const PICK = { usb: ["Pick USB stick logs…", "Pick the pad_logs folder's info.txt from the machine's USB stick, or a zip of that folder."],
  either: ["Pick logs…", "The Big Lebowski: pick the logs zip that Grab logs saved. Alice's Adventures in Wonderland: pick info.txt "
    + "in the pad_logs folder on the machine's USB stick."],
  zip: ["Pick logs zip…", "Pick the logs zip that Grab logs saved from the machine."] };

export function MachineReplay({ s, ns = "emulate" }) {
  const r = s.mreplay || {};
  const usb = r.kind === "usb";            // the logs come on a USB stick (Spooky)
  const either = r.kind === "either";
  const update = usb || either || r.kind === "update";
  const pick = PICK[r.kind] || PICK.zip;
  const run = r.run;
  const clip = r.clip;                     // PAD-2469: Save a video
  const clipping = !!clip && (clip.state === "replay" || clip.state === "draw");
  const live = clipping || (run && (run.state === "starting" || run.state === "running"));
  const games = (r.games || []).map((g) => ({ value: String(g.i), label: g.label }));
  const cards = (r.cards || []).map((c) => ({ value: c, label: c.split(/[\\/]/).pop() }));
  const rep = r.report;
  const lv = rep ? null : r.live;          // the two logs so far, while the replay plays (PAD-1807)
  const go = (what, ...a) => call(`${ns}.${what}`, ...a);
  const head = html`<span class="h2">Replay a machine game</span><${InfoBadge} text=${usb ? MR_TIP_SPOOKY : either ? MR_TIP_EITHER : update ? MR_TIP_UPDATE : MR_TIP} />`;
  return html`<${Card} head=${head} cls="emu-mreplay">
    <div class="stack">
      <div class="row">
        <${Button} size="sm" disabled=${live || r.busy} onClick=${() => go("mreplay_pick")}
          title=${pick[1]}>${pick[0]}<//>
        <span class="small muted mono ell">${r.zip ? r.zip.split(/[\\/]/).pop() : "No logs picked"}</span>
      </div>
      ${games.length ? html`<div class="row">
        <span class="small">Game</span>
        <${Select} sm value=${r.sel == null ? "" : String(r.sel)} options=${games} disabled=${live}
          onChange=${(v) => go("mreplay_select", Number(v))} />
      </div>` : null}
      ${cards.length > 1 ? html`<div class="row">
        <span class="small">${either ? "File" : update ? "Update" : "Card"}</span>
        <${Select} sm value=${r.card} options=${cards} disabled=${live}
          onChange=${(v) => go("mreplay_card", v)} />
      </div>` : null}
      ${r.why ? html`<span class="small muted">${r.why}</span>` : null}
      <div class="row">
        <${Button} kind="primary" size="sm" disabled=${live || !r.card || r.sel == null}
          title=${either ? "Boots the same game version on a free rig and plays the machine's game back on it. Sound stays off."
            : update ? "Boots the update on a free rig and plays the machine's game back on it. Sound stays off."
            : "Boots the card on a free rig and plays the machine's game back on it. Sound stays off."}
          onClick=${() => go("mreplay_start")}>Start replay<//>
        <${Button} size="sm" disabled=${!live || clipping} onClick=${() => go("mreplay_stop")}
          title="Stops feeding the switches. The game is stopped and the rig is free again.">Stop<//>
        ${update ? null : html`<${Button} size="sm"
          onClick=${() => call("ui.select_tab", "network").then(() => call("network.timeline_open_emulator"))}
          title="Shows a game the emulator recorded on this computer as a timeline, and plays it back.">Open an emulator game<//>`}
      </div>
      ${run && !clipping ? html`<div class="stack">
        <span class="small">${run.line}${run.slot ? ` (rig ${run.slot})` : ""}</span>
        <span class="small muted">${clock(run.at)} of ${clock(run.length)} · ${run.fed} of ${run.total} switch changes${speedText(run)}${run.paused ? " · paused" : ""}</span>
        <${RunControls} r=${r} go=${go} />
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

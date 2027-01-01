// Emulate (Dutch Pinball): run a Dutch Pinball game on this PC.  Python half:
// webui/tabs/emulate_dp.py.  The machine's switches are a window of their
// own (tools/dp_emu/dppf.py), as the other rigs' are; it opens by itself
// when the game is up, and "Switches window" brings it back.

import { html, PageHead, Card, Button, PathField, Chip, Note, Check, call } from "../core/ui.js";
import { BootCard } from "../core/bootsteps.js";
import { useNs } from "../core/store.js";
import { GamepadCard } from "../core/gamepad_card.js";
import { SaveStates } from "../core/savestates.js";
import { StateChip, PlayProject, SeeInGame, LogCard, introLines, WindowNote } from "./emulate_jjp_shared.js";
import { MachineReplay } from "./emulate_mreplay.js";

export const css = true;

export default function EmulateDP() {
  const s = useNs("emulate_dp");
  const shell = useNs("shell");
  const up = !!s.up;
  const cells = s.cells || [];
  const hist = shell.path_history || {};
  // while a start is in flight the button is Cancel
  const stopish = up || !!s.starting;
  const goKind = s.go_busy ? "" : stopish ? "danger" : "primary";
  const footer = html`
    <${Button} kind=${goKind} guide="emu-start" size="big" icon=${stopish ? "stop" : "play"} busy=${s.go_busy}
      disabled=${!s.go_enabled} onClick=${() => call("emulate_dp.toggle")}>${s.go_label || "Start"}<//>
    ${up ? html`<${Button} kind="ghost" title=${s.switches_tip}
      onClick=${() => call("emulate_dp.switches")}>Switches window<//>` : null}
    <span class="emu-sp"></span>
    <${Check} ns="emulate_dp" k="mute" checked=${!!s.mute} label="Mute" title=${s.sound_tip} />`;
  return html`<div class="page emu-page">
    <${PageHead} title="Emulate" sub=${introLines(s.intro)} />
    <${WindowNote} ns="emulate_dp" s=${s} />
    <div class="cols c75 emu-cols">
      <div class="stack emu-col">
        <${Card} title="Game" cls="emu-src"
          extra=${s.game ? html`<${Chip} kind="ok" dot>${s.game}<//>` : null} footer=${footer}>
          <label class="small">Disk image</label>
          <${PathField} guide="emu-card" ns="emulate_dp" k="img" value=${s.img} title=${s.img_tip}
            history=${hist.dp_emulate_img || []}
            placeholder="the machine's disk image (.img)" onBrowse=${() => call("emulate_dp.browse")} />
          <span class="small muted">${s.img_tip}</span>
          <label class="small">Update (optional)</label>
          <${PathField} ns="emulate_dp" k="zip" value=${s.zip} title=${s.zip_tip}
            history=${hist.dp_emulate_zip || []}
            placeholder="TBL-v1.15.zip - or a build from Write" onBrowse=${() => call("emulate_dp.browse_zip")} />
          <span class="small muted">${s.zip_tip}</span>
          <${PlayProject} ns="emulate_dp" s=${s} />
        <//>
        ${s.note ? html`<${Note} kind="warn">${s.note}<//>` : null}
        ${s.save_states ? html`<${SaveStates} ns="emulate_dp" s=${s} />` : null}
        ${s.mreplay && s.rig_ok ? html`<${MachineReplay} s=${s} ns="emulate_dp" />` : null}
        <${GamepadCard} ns="emulate_dp" s=${s} />
      </div>
      <div class="stack emu-col">
        <${SeeInGame} ns="emulate_dp" s=${s} />
        <${LogCard} ns="emulate_dp" s=${s} />
        <${BootCard} boot=${s.boot} />
        <${Card} title="Status" extra=${html`<${StateChip} tone=${s.tone} label=${s.state_label} />`}>
          ${s.state_hint ? html`<div class=${"emu-hint " + (s.tone === "warn" ? "warn" : "")}>${s.state_hint}</div>` : null}
          <div class="kv emu-kv">
            ${cells.map((c) => html`<span class="k">${c.label}</span><span class="mono v">${c.value}</span>`)}
          </div>
        <//>
      </div>
    </div>
  </div>`;
}

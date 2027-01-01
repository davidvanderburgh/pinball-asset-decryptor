// Emulate (Chicago Gaming): run a Chicago Gaming game on this PC from its
// installer or card image (two rigs behind one page).  Python half:
// webui/tabs/emulate_cgc.py.  Laid out as the Pinball Brothers tab is.  The
// rig opens the picture window; the virtual playfield is AP's window
// (tools/cgc_emu/cgcpf.py -> tools/ap_emu/appf.py).

import { html, PageHead, Card, Button, PathField, Chip, Note, call } from "../core/ui.js";
import { BootCard } from "../core/bootsteps.js";
import { useNs } from "../core/store.js";
import { GamepadCard } from "../core/gamepad_card.js";
import { SaveStates } from "../core/savestates.js";
import { VolumeControl, StateChip, PlayProject, SeeInGame, LogCard, introLines, WindowNote } from "./emulate_jjp_shared.js";
import { CacheModal } from "./emulate_ap.js";

export const css = true;

// The keyboard of a game whose own window takes the keys (Pinball 2000).
function KeysCard({ groups }) {
  return html`<${Card} title="Keys in the game's window" cls="emu-keys">
    ${groups.map((g) => html`<div class="stack">
      <span class="small muted">${g.title}</span>
      <div class="kv emu-kv">
        ${g.rows.map((r) => html`<span class="mono v">${r.key}</span><span>${r.does}</span>`)}
      </div>
    </div>`)}
  <//>`;
}

// One page for every maker whose rig is built on this one: `ns` is the tab, the
// rest are its words (Pedretti's: emulate_pedretti.js).
export function RigPage({ ns, fileKey, fileLabel, placeholder, cacheTitle }) {
  const s = useNs(ns);
  const shell = useNs("shell");
  const up = !!s.up;
  const cells = s.cells || [];
  const supported = s.supported || [];
  const hist = (shell.path_history || {})[fileKey] || [];
  // while a start is in flight the button is Cancel
  const stopish = up || !!s.starting;
  const goKind = s.go_busy ? "" : stopish ? "danger" : "primary";
  const footer = html`
    <${Button} kind=${goKind} guide="emu-start" size="big" icon=${stopish ? "stop" : "play"} busy=${s.go_busy}
      disabled=${!s.go_enabled} onClick=${() => call(`${ns}.toggle`)}>${s.go_label || "Start"}<//>
    ${up && s.playfield !== false ? html`<${Button} icon="external" title=${s.switches_tip}
      onClick=${() => call(`${ns}.switches`)}>${s.switches_label || "Playfield window"}<//>` : null}
    <span class="emu-sp"></span>
    <${VolumeControl} ns=${ns} s=${s} title=${s.volume_tip} />`;
  return html`<div class="page emu-page">
    <${PageHead} title="Emulate" sub=${introLines(s.intro)} />
    <${WindowNote} ns=${ns} s=${s} />
    ${s.setup_msg ? html`<div class="stack emu-notices"><${Note} kind="warn"
      action=${s.setup_btn ? html`<${Button} guide="emu-setup" kind="primary" size="sm" disabled=${!s.setup_enabled}
        busy=${!s.setup_enabled} onClick=${() => call(`${ns}.setup`)}>${s.setup_label}<//>` : null}>${s.setup_msg}<//></div>` : null}
    <div class="cols c75 emu-cols">
      <div class="stack emu-col">
        <${Card} title="Game" cls="emu-src"
          extra=${s.game ? html`<${Chip} kind="ok" dot>${s.game}<//>` : null} footer=${footer}>
          <label class="small">${fileLabel}</label>
          <${PathField} guide="emu-card" ns=${ns} k="file" value=${s.file} title=${s.file_tip} history=${hist}
            placeholder=${placeholder} onBrowse=${() => call(`${ns}.browse`)}
            extra=${html`<${Button} kind="ghost" disabled=${!s.rig_ok} onClick=${() => call(`${ns}.open_cache`)}
              title="Shows the games the emulator keeps unpacked in the app's Linux. Deleting one frees the space now, and it is unpacked again on its next Start.">Cache…<//>`} />
          <span class="small muted">${s.file_tip}</span>
          <${PlayProject} ns=${ns} s=${s} />
        <//>
        ${s.title_note ? html`<${Note} kind="info">${s.title_note}<//>` : null}
        ${s.note ? html`<${Note} kind="warn">${s.note}<//>` : null}
        ${s.save_states ? html`<${SaveStates} ns=${ns} s=${s} />` : null}
        ${s.keys && s.keys.length ? html`<${KeysCard} groups=${s.keys} />` : null}
        <${GamepadCard} ns=${ns} s=${s} />
      </div>
      <div class="stack emu-col">
        <${SeeInGame} ns=${ns} s=${s} />
        <${LogCard} ns=${ns} s=${s} />
        <${BootCard} boot=${s.boot} />
        <${Card} title="Status" extra=${html`<${StateChip} tone=${s.tone} label=${s.state_label} />`}>
          ${s.state_hint ? html`<div class=${"emu-hint " + (s.tone === "warn" ? "warn" : "")}>${s.state_hint}</div>` : null}
          <div class="kv emu-kv">
            ${cells.map((c) => html`<span class="k">${c.label}</span><span class="mono v">${c.value}</span>`)}
          </div>
        <//>
        <${Card} title="Supported games" cls="cgc-supported">
          <div class="cgc-games">
            ${supported.map((g) => html`<${Chip} kind="ok" dot>${g}<//>`)}
          </div>
        <//>
      </div>
    </div>
    ${s.cache ? html`<${CacheModal} c=${s.cache} ns=${ns} title=${cacheTitle} />` : null}
  </div>`;
}

export default function EmulateCGC() {
  return html`<${RigPage} ns="emulate_cgc" fileKey="cgc_emulate_file" fileLabel="Installer or card image (.img)"
    placeholder="MedievalMadness300Installer.img" cacheTitle="Cache — Chicago Gaming emulator" />`;
}

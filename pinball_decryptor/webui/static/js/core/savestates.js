// The Save states card of an Emulate tab whose rig can freeze its game (Spike 1,
// Chicago Gaming, and the makers of webui/box_saves.py, whose card has a tick).
// Python half: webui/save_slots.py; css: emulate_jjp.css and stateshelf.css.

import { html, useEffect, useState, Card, Button, Check, InfoBadge, call } from "./ui.js";
import { StateShelf } from "./stateshelf.js";
import { useNs } from "./store.js";

// ------------------------------------------------------------ save states
// Column widths the user dragged, kept for the session (Tk's Treeview
// columns kept theirs while the app ran).
const colWidths = {};
export function useColWidths(key) {
  const [w, setW] = useState(colWidths[key] || null);
  return [w, (next) => { colWidths[key] = next; setW(next); }];
}

// The Rewind tick (PAD-2735): one setting for every maker, the Spike 2 tab's.
function RewindTick({ s }) {
  const e = useNs("emulate");
  if (!e.rewind_offer || !(s.tips || {}).rewind) return null;
  return html`<${Check} ns="emulate" k="rewind" checked=${e.rewind !== false}
    disabled=${!!s.rewind_needs_saves && !s.saves} label="Rewind" title=${s.tips.rewind} />`;
}

export function SaveStates({ ns, s }) {
  const c = (m, ...a) => call(ns + "." + m, ...a);
  const [sel, setSel] = useState(null);
  const [lift, setLift] = useState(null);
  const load = async () => {
    const id = sel;
    if (await c("slot_load", id) && id) setLift((l) => ({ id, n: (l ? l.n : 0) + 1 }));
  };
  const rows = s.slots || [];
  const ok = !!s.slots_enabled;
  useEffect(() => { if (sel && !rows.some((r) => r.ref === sel)) setSel(null); }, [rows]);
  return html`<${Card} cls="emu-states"
    head=${html`<span class="h2">Save states</span><${InfoBadge} text=${(s.tips || {}).states} />`}>
    <div class="emu-states-row">
      <${StateShelf} rows=${rows} idOf=${(r) => r.ref} selected=${sel} showGame=${true}
        onSelect=${(r) => setSel(r.ref)} read=${!!s.slots_read} lift=${lift} label="Save states" />
      <div class="stack emu-slotbtns">
        <${Button} size="sm" disabled=${!ok} onClick=${() => c("slot_save")}>Save now<//>
        <${Button} size="sm" kind="primary" disabled=${!ok} onClick=${load}>Load<//>
        <${Button} size="sm" disabled=${!ok} onClick=${() => c("slots_refresh")}>Refresh<//>
        <${Button} size="sm" disabled=${!ok} onClick=${() => c("slot_rename", sel)}>Rename…<//>
        <${Button} size="sm" kind="ghost" disabled=${!ok} onClick=${() => c("slot_delete", sel)}>Delete<//>
      </div>
    </div>
    <div class="row emu-flags">
      ${s.saves_tick ? html`<${Check} ns=${ns} k="saves" checked=${!!s.saves} disabled=${!ok}
        label="Allow save states" title=${(s.tips || {}).saves} />` : null}
      <${RewindTick} s=${s} />
    </div>
    <span class="small muted">${s.slots_sum}</span>
  <//>`;
}

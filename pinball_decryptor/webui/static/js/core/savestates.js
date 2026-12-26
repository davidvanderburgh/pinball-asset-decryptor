// The Save states card of an Emulate tab whose rig can freeze its game (Spike 1,
// Chicago Gaming, and the makers of webui/box_saves.py, whose card has a tick).
// Python half: webui/save_slots.py; css: emulate_jjp.css.

import { html, useEffect, useState, Card, Button, Check, Table, InfoBadge, call } from "./ui.js";

// ------------------------------------------------------------ save states
// Column widths the user dragged, kept for the session (Tk's Treeview
// columns kept theirs while the app ran).
const colWidths = {};
export function useColWidths(key) {
  const [w, setW] = useState(colWidths[key] || null);
  return [w, (next) => { colWidths[key] = next; setW(next); }];
}

export function SaveStates({ ns, s }) {
  const c = (m, ...a) => call(ns + "." + m, ...a);
  const [sel, setSel] = useState(null);
  const [widths, setWidths] = useColWidths("slots");
  const rows = s.slots || [];
  const ok = !!s.slots_enabled;
  useEffect(() => { if (sel && !rows.some((r) => r.ref === sel)) setSel(null); }, [rows]);
  const cols = [
    { key: "slot", label: "Slot", width: "64px", cls: "mono" },
    { key: "name", label: "Name", width: "minmax(0,1fr)" },
    { key: "game", label: "Game", width: s.slots_game_width || "96px", cls: s.slots_game_width ? "" : "mono" },
    { key: "size", label: "Size", width: "70px", num: true },
    { key: "saved", label: "Saved", width: "134px", cls: "dim" },
  ];
  return html`<${Card} cls="emu-states"
    head=${html`<span class="h2">Save states</span><${InfoBadge} text=${(s.tips || {}).states} />`}>
    <div class="emu-states-row">
      <${Table} columns=${cols} rows=${rows} rowKey=${(r) => r.ref} selected=${sel}
        onSelect=${(r) => setSel(r.ref)} cls="emu-slots" resizable widths=${widths} onResize=${setWidths} />
      <div class="stack emu-slotbtns">
        <${Button} size="sm" disabled=${!ok} onClick=${() => c("slot_save")}>Save now<//>
        <${Button} size="sm" kind="primary" disabled=${!ok} onClick=${() => c("slot_load", sel)}>Load<//>
        <${Button} size="sm" disabled=${!ok} onClick=${() => c("slots_refresh")}>Refresh<//>
        <${Button} size="sm" disabled=${!ok} onClick=${() => c("slot_rename", sel)}>Rename…<//>
        <${Button} size="sm" kind="ghost" disabled=${!ok} onClick=${() => c("slot_delete", sel)}>Delete<//>
      </div>
    </div>
    ${s.saves_tick ? html`<${Check} ns=${ns} k="saves" checked=${!!s.saves} disabled=${!ok}
      label="Allow save states" title=${(s.tips || {}).saves} />` : null}
    <span class="small muted">${s.slots_sum}</span>
  <//>`;
}

// The Game controller card on an Emulate tab (PAD-2464). Everything is decided in webui/gamepad_card.py; this draws
// the tab's `pad` state and sends the clicks back. `ns`: the tab's namespace.
import { html, useEffect, useRef, useState, Card, Button, Select, Check, Chip, Note, call, cx } from "./ui.js";
import { ControllerArt } from "./press_art.js";

export function GamepadCard({ ns, s }) {
  const p = s.pad;
  const [open, setOpen] = useState(false);
  const [picked, setPicked] = useState("");
  const rows = useRef(null);
  useEffect(() => {
    const row = open && picked && rows.current && rows.current.querySelector(".picked");
    if (row) row.scrollIntoView({ block: "nearest" });
  }, [open, picked]);
  if (!p) return null;
  if (p.off_text) return html`<${Card} title="Game controller" cls="gpad"><span class="small muted">${p.off_text}</span><//>`;
  const chip = !p.on ? null : p.name
    ? html`<${Chip} sm dot kind=${p.live ? "ok" : "info"}>${p.name}<//>`
    : html`<${Chip} sm>Not found<//>`;
  return html`<${Card} title="Game controller" cls="gpad" extra=${chip}>
    <div class="row wrap">
      <${Check} checked=${p.on} label="Play with a game controller" onChange=${(v) => call(ns + ".pad_enable", v)}
        title="Lets an Xbox, PlayStation or other controller work the flippers and buttons, whichever window is in front. On by default." />
      <${Check} checked=${p.rumble} disabled=${!p.on} label="Rumble" onChange=${(v) => call(ns + ".pad_rumble", v)}
        title="Shakes the controller when a flipper, slingshot, pop bumper or other coil fires, and while the shaker motor runs. On by default." />
    </div>
    ${p.on ? html`<span class="small muted gpad-msg">${p.text}</span>` : null}
    ${p.on && p.note ? html`<${Note} kind="info">${p.note}<//>` : null}
    ${p.on ? html`<${ControllerArt} rows=${p.rows} name=${p.name} options=${p.options} onPick=${(id) => { setPicked(id); setOpen(true); }} />` : null}
    ${p.on ? html`<div class="row wrap">
      <${Button} size="sm" onClick=${() => { setPicked(""); setOpen(!open); }}
        title="Lists every button, so you can change what it does.">${open ? "Hide buttons" : "Change buttons…"}<//>
      ${open ? html`<${Button} size="sm" kind="ghost" disabled=${!p.changed} onClick=${() => call(ns + ".pad_reset")}
        title="Puts every button back to what it did at first.">Reset buttons<//>` : null}
    </div>` : null}
    ${p.on && open ? html`<div class="gpad-rows" ref=${rows}>
      ${p.rows.map((r) => html`<div key=${r.id} class=${cx("gpad-row", r.held && "held", r.id === picked && "picked")}>
        <span class="gpad-name">${r.label}</span>
        <${Select} sm value=${r.action} options=${p.options} onChange=${(v) => call(ns + ".pad_bind", r.id, v)}
          title="What this button does in the game." />
      </div>`)}
    </div>` : null}
  <//>`;
}

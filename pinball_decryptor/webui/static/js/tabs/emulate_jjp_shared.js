// Pieces the JJP and Spike 1 Emulate tabs share: the live Volume / Mute
// knob (one control file for every rig), the state chip and the intro text.
// (The save-state name prompts are Tk's simpledialog.askstring, asked from
// Python through compat.simpledialog: the app's own prompt dialog.)

import { html, useEffect, useRef, useState, Button, Card, Check, Chip, Note, Spinner, tip, call, setField } from "../core/ui.js";

// The Tk intro was one label with a line break; keep the break.
export function introLines(text) {
  const parts = String(text || "").split("\n");
  return parts.map((p, i) => (i ? html`<br />${p}` : p));
}

// The game runs and Windows does not show its window (Python: _tell_window).
export function WindowNote({ ns, s }) {
  return s.window_note ? html`<div class="stack emu-notices"><${Note} kind="warn"
    action=${html`<${Button} size="sm" kind="primary" disabled=${!!s.busy || !!s.window_fixing} busy=${!!s.window_fixing}
      title="Closes everything running in WSL and starts it fresh. Your files and settings are untouched."
      onClick=${() => call(`${ns}.restart_wsl`)}>Restart WSL…<//>`}>${s.window_note}<//></div>` : null;
}

// Volume 0-100 + Mute.  Every move writes the shared control file at once
// (Python's var trace), so a running game's sound follows the slider.
export function VolumeControl({ ns, s, title }) {
  const [v, setV] = useState(Math.round(s.volume ?? 100));
  const dragging = useRef(false);
  useEffect(() => { if (!dragging.current) setV(Math.round(s.volume ?? 100)); }, [s.volume]);
  const id = ns + "-vol";
  return html`<div class="row emu-vol" ...${tip(title)}>
    <label class="lbl" for=${id}>Volume</label>
    <input type="range" id=${id} min="0" max="100" step="1" value=${v}
      onPointerDown=${() => { dragging.current = true; }}
      onInput=${(e) => { const n = Number(e.target.value); setV(n); setField(ns, "volume", n, { delay: 60 }); }}
      onChange=${(e) => { dragging.current = false; setField(ns, "volume", Number(e.target.value), { flush: true }); }} />
    <span class="mono muted emu-volv">${v}</span>
    <${Check} ns=${ns} k="mute" checked=${!!s.mute} label="Mute" />
  </div>`;
}

export function StateChip({ tone, label }) {
  if (!label) return null;
  return html`<${Chip} kind=${tone || ""} dot>${label}<//>`;
}

// PAD-2289: how far "See it in the game" (a sound's, clip's or picture's menu) has got
// (webui/see_in_game.py).
// PAD-2770: play the open project's changes without a Write (webui/emulate_project.py), under the tab's file field
export function PlayProject({ ns, s }) {
  if (!s.project_label) return null;
  return html`<div class="stack emu-project">
    <${Check} ns=${ns} k="project" checked=${!!s.project} disabled=${!!s.busy} label=${s.project_label} title=${s.project_tip} />
    ${s.project_note ? html`<div class="row"><span class=${"small grow " + (s.project_tone === "warn" ? "warn-ink" : "muted")}>${s.project_note}</span>
      ${s.project_use ? html`<${Button} size="sm" disabled=${!!s.busy} onClick=${() => call(ns + ".project_use")}
        title="Puts the project's original game in the field above.">${s.project_use_label}<//>` : null}</div>` : null}
  </div>`;
}

export function SeeInGame({ ns, s }) {
  const g = s.see;
  if (!g) return null;
  return html`<${Card} title="See it in the game" cls="emu-see">
    <div class="row wrap">
      ${g.busy ? html`<${Spinner} />` : null}
      <span class="small emu-see-msg" style="flex:1;min-width:160px">${g.text}</span>
      <${Button} size="sm" onClick=${() => call(ns + ".see_dismiss")}
        title=${g.busy ? "Stops waiting for it. The emulator keeps running." : "Hides this message."}>${g.busy ? "Cancel" : "Close"}<//>
    </div>
  <//>`;
}

// PAD-1071: the Sound and video log, a window of its own the user opens (a browser session opens the page in a window
// of the browser's).  PAD-2754: on every maker's tab, in the card of the same name.
export function LogRow({ ns, clips = true }) {
  const open = async () => {
    const r = await call(ns + ".log_open");
    if (r && r.url) window.open(r.url, "pad-sound-video-log-" + ns, "width=760,height=640");
  };
  return html`<div class="note emu-win"><div class="row emu-win-row"><div class="stack">
      <b class="emu-wt">Sound and video log</b>
      <span class="small">${clips
        ? "Every sound and clip the game plays, in order, from Start to Stop. Play a sound from it, or open a sound or clip on its tab. Put it beside the game wherever you like."
        : "Every sound the game plays, in order, from Start to Stop. Play a sound from it, or open it on the Audio tab. Put it beside the game wherever you like."}</span>
    </div><${Button} size="sm" onClick=${open}
      title="Open the Sound and video log, or bring it back in front">Open<//></div></div>`;
}

export function LogCard({ ns, s }) {
  return s.play_log ? html`<${LogRow} ns=${ns} clips=${s.play_log_clips !== false} />` : null;
}

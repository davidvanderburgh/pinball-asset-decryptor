// PAD-2485: on every maker's Modes page but Stern's (which has its own): a mode saved to and loaded from a file,
// copied to another game, and its video, sounds and picture cut from a film.
// Python (webui/modes_share.py) owns the state: modes.share is the dialog, modes.<maker>.film what the title takes.

import { html, useState, Button, Modal, Select, Spinner, openMenu, call } from "../core/ui.js";
import { FilmDialog } from "./modes_dialogs.js";

// "Save, load and copy" under the list of modes
export function ShareMenu({ j, ns, full }) {
  const R = (n) => `modes.${ns}_${n}`;
  const none = !(j.modes || []).length;
  return html`<${Button} size="sm" iconRight="down" title="Save modes to a file, load them from one, or copy the open mode to another game"
    onClick=${(e) => openMenu(e.currentTarget, [
      { label: "Save this mode to a file…", icon: "download", disabled: !j.open, onClick: () => call(R("save_file"), "this") },
      { label: "Save every mode to a file…", icon: "download", disabled: none, onClick: () => call(R("save_file"), "all") },
      { label: "Load modes from a file…", icon: "upload", disabled: full, title: full ? "This game has all the modes it takes. Delete one first." : "",
        onClick: () => call(R("load_file")) },
      { sep: true },
      { label: "Copy this mode to another game…", icon: "copy", disabled: !j.open, onClick: () => call(R("copy_open")) },
    ])}>Save, load and copy<//>`;
}

// "Cut from a video" on the form: one button for each thing the title's modes can take from a film
export function FilmButtons({ j, ns }) {
  const takes = (j.film || {}).takes;
  if (!takes || !j.open) return null;
  const b = (take, text, tipText) => html`<${Button} size="sm" icon="film" disabled=${!takes[take].ok}
    title=${takes[take].ok ? tipText : takes[take].why} onClick=${() => call(`modes.${ns}_film_open`, take)}>${text}<//>`;
  const why = ["clip", "sound", "still"].map((t) => takes[t]).filter((t) => !t.ok).map((t) => t.why);
  return html`<div class="jjpm-group" data-film>
    <div class="jjpm-gt">Cut from a video</div>
    <div class="row wrap" style="gap:6px">
      ${b("clip", "A clip…", "Cuts part of a video file and plays it as this mode's video")}
      ${b("sound", "A sound…", "Cuts the sound from part of a video file and plays it at a moment you pick")}
      ${b("still", "A picture…", "Takes one frame of a video file as this mode's picture")}
    </div>
    ${why.length ? html`<div class="small muted wrap" style="margin-top:6px">${[...new Set(why)].join(" ")}</div>` : null}
  </div>`;
}

function CopyDialog({ share, close }) {
  const c = share.copy;
  const [to, setTo] = useState("");
  return html`<${Modal} title="Copy to another game" icon="copy" onClose=${close}
    footer=${html`<span class="grow"></span><${Button} onClick=${close}>Cancel<//>
      <${Button} kind="primary" disabled=${!to} onClick=${() => call(`modes.${share.ns}_copy_to`, to)}>Copy<//>`}>
    <div class="modes-film">
      <label class="lbl">Mode</label><div>${c.name} <span class="muted">from ${c.from}</span></div>
      <label class="lbl">Copy to</label>
      <${Select} value=${to} options=${[{ value: "", label: "Pick a game…" }, ...c.games]} onChange=${setTo} />
    </div>
    <div class="small muted wrap" style="margin-top:12px">Your mode here stays as it is. A switch, light or sound the other game doesn't
      have is left out of the copy, and you get a list of what was.</div>
  <//>`;
}

const Lines = ({ head, lines }) => (lines.length ? html`<div class="small muted" style="margin-top:6px">${head}</div>
  <ul class="small" style="margin:2px 0 0;padding-left:18px">${lines.map((t, i) => html`<li key=${i} class="wrap">${t}</li>`)}</ul>` : null);

function ResultDialog({ share, close }) {
  const r = share.result;
  return html`<${Modal} title=${r.bad ? "That didn't work" : "Done"} icon=${r.bad ? "warn" : "check"} onClose=${close}
    footer=${html`<span class="grow"></span><${Button} kind="primary" onClick=${close}>Close<//>`}>
    <div class="wrap" data-share-result><b>${r.head}</b></div>
    ${r.note ? html`<div class="small muted wrap" style="margin-top:6px">${r.note}</div>` : null}
    ${(r.modes || []).filter((m) => m.left.length || m.fix.length).map((m) => html`<div key=${m.name} style="margin-top:12px">
      <div>${m.name}</div>
      <${Lines} head="Left out, because this game has nothing by that name or can't do it:" lines=${m.left} />
      <${Lines} head="For you to set before it can run:" lines=${m.fix} /></div>`)}
    ${(r.skipped || []).length ? html`<${Lines} head="Not added:" lines=${r.skipped.map((x) => `${x.name}: ${x.why}`)} />` : null}
    ${r.backup ? html`<div class="small muted wrap" style="margin-top:12px">Your modes as they were are saved in <span class="mono">${r.backup}</span></div>` : null}
  <//>`;
}

// what a maker's page shows over itself: the film dialog, and the save, load and copy dialogs
export function ShareDialogs({ s, ns }) {
  const share = s.share && s.share.ns === ns ? s.share : null;
  const close = () => call(`modes.${ns}_share_close`);
  return html`${s.film ? html`<${FilmDialog} film=${s.film} key=${s.film.seq} />` : null}
    ${!share ? null : share.busy ? html`<${Modal} title="One moment" icon="modes" onClose=${() => {}}>
        <div class="row" role="status"><${Spinner} /><span>${share.busy}</span></div><//>`
      : share.copy ? html`<${CopyDialog} share=${share} close=${close} />`
      : share.result ? html`<${ResultDialog} share=${share} close=${close} />` : null}`;
}

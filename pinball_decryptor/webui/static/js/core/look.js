// PAD-330: the preview's three colour switches, the same row on the Scenes
// preview and the Video tab's players.  Each switch turns one step of "as on
// the machine" on or off - the whole screen overlay, the individual files
// correction, the machine screen - so a user can flip them and see what each
// one does.  Only the preview changes: nothing staged for the card moves.
// Each name opens the Color profile tab in that mode.  Python: the tab's
// set_look_part RPC and core/colour_profile.py preview_parts.

import { html, IconCheck, call, cx } from "./ui.js";

// Simon (2026-11-29): "I do not like the tooltip. at all. It should be "When checked the files will preview any colour
// correction applied. Note that the file will still be written with any assigned colour profile regardless of whether
// the preview is on or not"" - the switches are eyes now (on / off), and the other two say the same way what they do
const TIPS = {
  overlay: "When on, the preview shows the whole screen overlay: one correction the game draws over everything on the screen, your files included. The card still gets the overlay, whether the preview is on or off.",
  files: "When on, the files preview any color correction applied to them. The files are still written with any assigned color profile, whether the preview is on or off.",
  screen: "When on, the preview shows how the machine's screen changes what it is given; off, it shows what is sent to the screen. Nothing written to the card changes either way.",
};

function plural(n, word) {
  return `${n} ${word}${n === 1 ? "" : "s"}`;
}

async function openColor(mode) {
  await call("color.set_mode", mode);
  call("ui.select_tab", "color");
}

// note=false leaves out the "Preview only" line: the Scenes tab says it in its page head
// (PAD-349) to make room for its advanced box beside the row.  onOpen(mode): a name opens its
// profile there instead (the Scenes tab's Color profiles bar, PAD-350)
export function LookRow({ look, ns, note = true, onOpen }) {
  if (!look || !look.parts) return null;
  const sw = look.sw || {};
  const p = look.parts;
  const items = [
    { k: "overlay", mode: "display", label: "Whole screen overlay",
      name: p.overlay.set ? p.overlay.name : "none set", set: p.overlay.set },
    { k: "files", mode: "assets", label: "Individual files",
      // Simon (2026-11-29): "I am not entirely sure it should be greyed out just because there aren't any files for it
      // to work with. It might be better to have a count" - never greyed (it can be left on before the files come);
      // the count says how many files it reaches now
      name: `${p.files.name || "No change"}, on ${plural(p.files.count || 0, "file")}`, set: p.files.set, always: true },
    { k: "screen", mode: "screen", label: "Machine screen",
      name: p.screen.name || "No change", set: p.screen.set },
  ];
  const anyOn = items.some((it) => it.set && sw[it.k]);
  return html`<div class=${cx("look-row", anyOn && "on")} role="group" aria-label="Preview colors">
    <span class="look-head">Preview colors</span>
    ${items.map((it) => html`<span key=${it.k} class=${cx("look-item", !it.set && !it.always && "unset")}>
      <${IconCheck} checked=${!!((it.set || it.always) && sw[it.k])} disabled=${!it.set && !it.always} label=${it.label}
        cls="small" on="eye" off="eye-off" title=${TIPS[it.k]} onChange=${(v) => call(ns + ".set_look_part", it.k, v)} />
      <button type="button" class="look-name" title=${`${it.name} · ${onOpen ? "Change it in the Color profiles bar, beside the scene" : "Open it on the Color profile tab"}`}
        onClick=${() => (onOpen ? onOpen(it.mode) : openColor(it.mode))}>${it.name}</button>
    </span>`)}
    ${note ? html`<span class="look-note">Preview only: the card is not changed.</span>` : null}
  </div>`;
}

// PAD-2348: an emulator's start, shown.  The game's screen, dark until its
// first picture and then switched on like a real one, over a row of insert
// lamps that light in turn as the start reaches each step.  The steps come
// from core/boot_steps.py through the tab's service: nothing here is on a
// timer, a lamp lights because the rig got there.  Shared by every maker;
// the styles are app.css's .bsteps / .bscreen.

import { html, Card, Chip, cx, useState } from "./ui.js";
import { Booting } from "./booting.js";

// the start whose screen has already switched on: a page that is left and
// come back to shows the picture, it does not play the switch-on again
let lit = 0;

function BootScreen({ boot, pic }) {
  const [on] = useState(() => ({ serial: lit }));
  if (pic) {
    // the class stays for as long as this page is open, so a newer picture
    // (the same element) does not cut the switch-on short
    const fresh = on.serial !== boot.serial;
    lit = boot.serial;
    return html`<img key=${boot.serial} class=${cx("bscreen-pic", fresh && "crt-on")} src=${pic} alt="The game's screen" />`;
  }
  if (boot.failed) return html`<div class="bscreen-txt">No picture</div>`;
  if (boot.done) return html`<div class="bscreen-txt">The game is running in its own window</div>`;
  return html`<${Booting} stage=${boot.steps[boot.index].label} />`;
}

export function BootSteps({ boot }) {
  return html`<ol class="bsteps">${boot.steps.map((s, i) => {
    const now = i === boot.index;
    const state = boot.done || i < boot.index ? "past" : now ? (boot.failed ? "bad" : "now") : "";
    return html`<li key=${s.key} class=${state} aria-current=${now ? "step" : null}><i aria-hidden="true"></i><span>${s.label}</span></li>`;
  })}</ol>`;
}

export function BootCard({ boot, pic }) {
  if (!boot) return null;
  const chip = boot.failed ? html`<${Chip} kind="err" sm>Did not start<//>`
    : boot.kind ? html`<${Chip} sm>${boot.kind}<//>` : null;
  return html`<${Card} cls="boot-card" title=${boot.done ? "Game screen" : "Starting the game"} extra=${chip}>
    <div class="bscreen"><${BootScreen} boot=${boot} pic=${pic} /></div>
    ${boot.done ? null : html`<${BootSteps} boot=${boot} />`}
    <div class=${cx("bsteps-words", boot.failed && "bad")} role="status" aria-live="polite">${boot.words}</div>
  <//>`;
}

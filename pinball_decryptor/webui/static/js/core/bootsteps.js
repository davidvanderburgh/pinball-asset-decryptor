// PAD-2348: an emulator's start, shown as a row of insert lamps that light in
// turn as it reaches each step.  The steps come from core/boot_steps.py
// through the tab's service: nothing here is on a timer, a lamp lights because
// the rig got there.  Gone once the game runs; a start that failed stays, with
// the step it stopped at in red.  Shared by every maker; the styles are
// app.css's .bsteps.

import { html, Card, Chip, cx } from "./ui.js";

export function BootSteps({ boot }) {
  return html`<ol class="bsteps">${boot.steps.map((s, i) => {
    const now = i === boot.index;
    const state = boot.done || i < boot.index ? "past" : now ? (boot.failed ? "bad" : "now") : "";
    return html`<li key=${s.key} class=${state} aria-current=${now ? "step" : null}><i aria-hidden="true"></i><span>${s.label}</span></li>`;
  })}</ol>`;
}

export function BootCard({ boot }) {
  if (!boot || boot.done) return null;
  const chip = boot.failed ? html`<${Chip} kind="err" sm>Did not start<//>`
    : boot.kind ? html`<${Chip} sm>${boot.kind}<//>` : null;
  return html`<${Card} cls="boot-card" title="Starting the game" extra=${chip}>
    <${BootSteps} boot=${boot} />
    <div class=${cx("bsteps-words", boot.failed && "bad")} role="status" aria-live="polite">${boot.words}</div>
  <//>`;
}

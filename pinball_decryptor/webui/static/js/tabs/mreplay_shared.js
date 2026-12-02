// Pieces the Replay a machine game cards share: the Stern Emulate tab's
// (PAD-1786, emulate.js) and the Jersey Jack one's (PAD-1805, emulate_jjp.js).

import { html, cx } from "../core/ui.js";

export function clock(sec) {
  const s = Math.max(0, Math.round(sec || 0));
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
}

// One side of the divergence check: a mode log, the line where it parts marked.
export function LogSide({ head, rows, mark }) {
  return html`<div class="stack mr-log">
    <span class="small muted">${head}</span>
    <div class="mr-lines mono small">
      ${(rows || []).map(([t, text], i) => html`<div class=${cx("mr-line", i === mark && "mr-part")}>
        <span class="dim">${(t / 1000).toFixed(1)}</span> ${text}</div>`)}
      ${(rows || []).length ? null : html`<div class="muted">Nothing logged.</div>`}
    </div>
  </div>`;
}

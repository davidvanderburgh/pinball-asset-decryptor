// The chips of the dock (core/dock.js): one for each job whose window is closed, in the status bar.
import { html, Icon, cx, tip } from "./ui.js";
import { openChip, useDocked } from "./dock.js";

const SAYS = { done: "Finished. Click to see it.", failed: "It stopped with a problem. Click to see why." };

/** What a chip's tip says under the job's name. */
export function chipLines(j) {
  if (j.state !== "work") return [j.name, SAYS[j.state]].filter(Boolean);
  return [j.name, j.text, j.pct == null ? "" : `${j.pct}%`, "Click to open its window again."].filter(Boolean);
}

function DockChip({ j }) {
  const lines = chipLines(j);
  const turn = j.state === "work" && j.pct == null;
  return html`<button type="button" class=${cx("dock-chip", j.state)} data-job=${j.key} aria-label=${[j.title, ...lines].join(". ")}
    onClick=${(e) => openChip(j.key, e.currentTarget)} ...${tip({ head: j.title, lines })}>
    <svg class=${cx("dock-ring", turn && "turn")} viewBox="0 0 28 28" aria-hidden="true"><circle cx="14" cy="14" r="12.5" />
      <circle class="arc" cx="14" cy="14" r="12.5" pathLength="100" stroke-dasharray="100 100"
        stroke-dashoffset=${j.state !== "work" ? 0 : turn ? 75 : 100 - j.pct} /></svg>
    <${Icon} name=${j.icon} />
    ${j.state === "work" ? null : html`<span class="dock-mark"><${Icon} name=${j.state === "done" ? "check" : "x"} /></span>`}
  </button>`;
}

export function DockBar() {
  const jobs = useDocked();
  if (!jobs.length) return null;
  return html`<div class="dock" role="group" aria-label="Jobs at work" aria-live="off">
    ${jobs.map((j) => html`<${DockChip} key=${j.key} j=${j} />`)}</div>`;
}

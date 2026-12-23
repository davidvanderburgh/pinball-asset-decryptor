// PAD-2288: a project's marks on its assets (To do, Checked, Needs work) in the Audio, Video, Images and Text lists,
// and the bar over a list the Retheme map opened. Python: webui/list_pick.py (every one of those tabs mixes it in).
import { html, Button, Chip, Icon, call, tip } from "./ui.js";

export const MARK_TIP = "Your own mark on this row. Right-click a row to mark it Checked or Needs work. "
  + "The Retheme map counts them.";
export const MARK_W = 96;
const LABELS = { todo: "To do", checked: "Checked", needs: "Needs work" };

/** The Mark column is there once the project has a mark, or while a list from the map is open. */
export const showMarks = (s) => !!(s.marks_on || s.pick);
export const markWord = (mk) => LABELS[mk || "todo"];

export function MarkCell({ mk }) {
  if (!mk) return html`<span class="muted">${LABELS.todo}</span>`;
  return html`<span class=${`mark-cell mark-${mk}`}><${Icon} name=${mk === "checked" ? "check" : "warn"} />${LABELS[mk]}</span>`;
}

/** The "Mark as" entry of a row's menu: *ids* the rows, *marks* what each of them has now. */
export function markMenu(ns, ids, marks) {
  const all = (m) => marks.length > 0 && marks.every((x) => (x || "todo") === m);
  return { label: "Mark as", icon: "check", submenu: ["todo", "checked", "needs"].map((m) => ({
    label: LABELS[m], checked: all(m), onClick: () => call(`${ns}.set_mark`, ids, m) })) };
}

export function PickBar({ ns, s }) {
  const p = s.pick;
  if (!p) return null;
  return html`<div class="pick-bar">
    <${Chip} kind="acc">Retheme map<//>
    <span class="pick-name">${p.label.split(" · ").map((w, i) => html`${i ? " · " : ""}<span key=${i}>${w}</span>`)}</span>
    <span class="muted num" ...${tip("How many rows this list has. It stays the same while you work through it.")}>${p.n.toLocaleString("en-US")}</span>
    <span class="grow"></span>
    <${Button} kind="ghost" icon="left" onClick=${() => call("ui.select_tab", "retheme")}>Back to the map<//>
    <${Button} kind="ghost" icon="x" onClick=${() => call(`${ns}.clear_pick`)}>Show every row<//>
  </div>`;
}

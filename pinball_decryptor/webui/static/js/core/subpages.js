// Tabs with pages of their own, listed under the tab in the left menu while it is open (Play options, Simon 2026-12-01;
// Network, PAD-2273). Such a tab's service publishes `subs` ({key, label, icon, on, what, note}) and `sub` (the page open, ""
// the tab's own) and opens one with its `open_sub`. A tab joins by its ns here: the menu, the back and forward buttons
// and goTo all ask this list.
import { html, Icon, cx } from "./ui.js";
import { call } from "./rpc.js";

export const PAGED = ["playopts", "network"];
export const isPaged = (tab) => PAGED.includes(tab);

/** Open a tab, on one of its pages when it has them ("" or none: the tab's own). */
export function openPlace(tab, sub) {
  return isPaged(tab) ? call(tab + ".open_sub", sub || "") : call("ui.select_tab", tab);
}

/** What the menu says of a page on hover: on or off, where it is something that can be. */
export function pageState(x) {
  if (x.on == null) return "";
  const note = x.note == null ? "Write puts it on the card" : x.note;
  return onOff(x) + (x.on && note ? " - " + note : "");
}

// "On" / "Off", with what is on when that is not the page itself ("Remote buttons off" on Machine screen)
const onOff = (x) => (x.what ? x.what + " " + (x.on ? "on" : "off") : x.on ? "On" : "Off");

/** The head of a page: the way back to its tab, its name and what it is for. */
export function SubHead({ tab, tabLabel, title, sub }) {
  return html`<div class="pagehead"><div class="grow">
    <div class="sub-crumbs"><button type="button" class="sub-crumb" onClick=${() => openPlace(tab, "")}>${tabLabel}</button>
      <span aria-hidden="true">›</span><span>${title}</span></div>
    <h1 class="h1">${title}</h1><p>${sub}</p></div></div>`;
}

/** The tab's own page: a tile for each of its pages. `does`: a sentence for each key. */
export function SubTiles({ tab, subs, does }) {
  return html`<div class="sub-tiles">
    ${subs.map((x) => html`<button type="button" key=${x.key} class="sub-tile" onClick=${() => openPlace(tab, x.key)}>
      <div class="sub-tile-top"><${Icon} name=${x.icon} />${x.label}${x.on == null ? null
        : html`<span class=${cx("chip sm", x.on && "ok")}>${onOff(x)}</span>`}</div>
      <p>${does[x.key]}</p></button>`)}
  </div>`;
}

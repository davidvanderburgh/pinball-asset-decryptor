// "Sharpen with AI" (PAD-2290): the row under a preview whose replacement is smaller than its slot. webui/sharpen_ui.py
// publishes it as the tab's `sharp` key: {rel, on, phase, pct, text, flip, plain}, or null when there is nothing to offer.
import { html, Check, Progress, Seg, call } from "./ui.js";

const TIP = {
  clip: "Redraws this clip with sharper edges when it is made bigger. Fine detail is guessed, so check the preview.",
  picture: "Redraws this picture with sharper edges when it is made bigger. Fine detail is guessed, so check the preview.",
};

export function SharpenRow({ ns, s, word = "clip", disabled }) {
  const busy = s.phase === "setup" || s.phase === "work";
  return html`<div class="sharp-row">
    <${Check} checked=${!!s.on} onChange=${(v) => call(`${ns}.set_sharpen`, [s.rel], v)} label="Sharpen with AI" title=${TIP[word]}
      disabled=${disabled} />
    <span class="small muted sharp-text">${s.text}</span>
    ${busy ? html`<div class="sharp-prog"><${Progress} pct=${s.pct} /></div>` : null}
    ${s.on && s.flip ? html`<${Seg} value=${s.plain ? "plain" : "sharp"} onChange=${(v) => call(`${ns}.sharpen_view`, v === "plain")}
      options=${[{ value: "plain", label: "As picked" }, { value: "sharp", label: "Sharpened" }]} />` : null}
  </div>`;
}

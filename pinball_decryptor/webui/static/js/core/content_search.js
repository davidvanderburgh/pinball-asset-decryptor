// "Search by content" (PAD-2285): the tick box on the Images and Video toolbars, and what the first look at a
// project's pictures and clips is up to. Python: webui/picture_index.py, state "content" of either tab. The tick is
// one setting for both tabs; the Audio tab (PAD-2653) has its own.
import { html, Check, Button, Spinner, call } from "./ui.js";

const PICTURES = {
  tip: "Finds pictures and clips by what they show: type explosion, or a character's name. "
    + "PAD looks at every picture and clip once, which takes a few minutes. Everything stays on this computer. Off by default.",
  stop: "Stops looking. What was looked at so far is kept and can be searched.",
  part: "Not every picture was looked at.",
  go: "Looks at the pictures and clips that are left.",
};
const SOUNDS = {
  tip: "Finds sounds by what they are: type explosion, bell or roar. "
    + "PAD listens to every sound once, which takes a few minutes. Everything stays on this computer. Off by default.",
  stop: "Stops listening. What was heard so far is kept and can be searched.",
  part: "PAD has not listened to every sound.",
  go: "Listens to the sounds that are left.",
};

export function ContentSearch({ ns, content }) {
  const c = content || {};
  if (!c.offered) return null;
  const w = ns === "audio" ? SOUNDS : PICTURES;
  const tip = c.why || (c.mb ? `${w.tip} The first time, it downloads ${c.mb} MB.` : w.tip);
  return html`<${Check} checked=${!!c.on} disabled=${!!c.why} label="Search by content" title=${tip}
      onChange=${(v) => call(`${ns}.set_content`, v)} />
    ${c.busy ? html`<span class="cs-line small muted nw"><${Spinner} /> <span>${c.text || "Getting ready to search…"}</span>
        <${Button} size="sm" kind="ghost" onClick=${() => call(`${ns}.content_stop`)}
          title=${w.stop}>Stop<//></span>`
      : c.waits ? html`<span class="cs-line small muted nw">Waiting for Extract or Write to finish.</span>`
      : c.stopped ? html`<span class="cs-line small muted nw"><span>${w.part}</span>
        <${Button} size="sm" kind="ghost" onClick=${() => call(`${ns}.content_go`)}
          title=${w.go}>Continue<//></span>`
      : c.error ? html`<span class="cs-line small err-ink">${c.error}</span>` : null}`;
}

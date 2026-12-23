// "Search by content" (PAD-2285): the tick box on the Images and Video toolbars, and what the first look at a
// project's pictures and clips is up to. Python: webui/picture_index.py, state "content" of either tab. The tick is
// one setting for both tabs.
import { html, Check, Button, Spinner, call } from "./ui.js";

const TIP = "Finds pictures and clips by what they show: type explosion, or a character's name. "
  + "PAD looks at every picture and clip once, which takes a few minutes. Everything stays on this computer. Off by default.";

export function ContentSearch({ ns, content }) {
  const c = content || {};
  if (!c.offered) return null;
  const tip = c.why || (c.mb ? `${TIP} The first time, it downloads ${c.mb} MB.` : TIP);
  return html`<${Check} checked=${!!c.on} disabled=${!!c.why} label="Search by content" title=${tip}
      onChange=${(v) => call(`${ns}.set_content`, v)} />
    ${c.busy ? html`<span class="cs-line small muted nw"><${Spinner} /> <span>${c.text || "Getting ready to search…"}</span>
        <${Button} size="sm" kind="ghost" onClick=${() => call(`${ns}.content_stop`)}
          title="Stops looking. What was looked at so far is kept and can be searched.">Stop<//></span>`
      : c.waits ? html`<span class="cs-line small muted nw">Waiting for Extract or Write to finish.</span>`
      : c.stopped ? html`<span class="cs-line small muted nw"><span>Not every picture was looked at.</span>
        <${Button} size="sm" kind="ghost" onClick=${() => call(`${ns}.content_go`)}
          title="Looks at the pictures and clips that are left.">Continue<//></span>`
      : c.error ? html`<span class="cs-line small err-ink">${c.error}</span>` : null}`;
}

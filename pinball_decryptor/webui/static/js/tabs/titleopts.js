// Play options (PAD-2370) for the makers whose modes live in the title's mode folder: Jersey Jack, Spooky, Pinball
// Brothers, Barrels of Fun, American Pinball, Dutch Pinball, Stern Spike 1, Chicago Gaming and Pedretti. One card an option: what it does, its tick, and what
// it starts at. Python half: webui/tabs/titleopts.py (core/title_options.py holds the options). Stern's is playopts.js.
import { html, useState, Button, PageHead, Card, Check, Note, Empty, call } from "../core/ui.js";
import { useNs } from "../core/store.js";
import { Starting, hasStarting, startWords } from "../core/title_options.js";
import { MoreButton } from "../core/title_dialogs.js";
import { CaptionWordsDialog } from "./caption_words.js";
import { LampColourRows } from "./lamp_colours.js";

export const css = true;

function Option({ o, title, words, onWords, page, error }) {
  const put = (v) => call("titleopts.set_option", o.key, v);
  return html`<${Card} cls=${"to-opt goto-opt-" + o.key + (o.key === "lamp_colours" && o.on ? " lampc-wide" : "")} title=${o.name}>
    <p class="to-does">${o.does}</p>
    <${Check} checked=${o.on} wrap label=${o.name} onChange=${(v) => put(v ? o.ticked : "")} />
    ${o.on && hasStarting(o.key, o.look) ? html`<div class="to-start"><span class="lbl">${startWords(o.key, o.rows)}</span>
      <${Starting} k=${o.key} value=${o.value} quiet=${o.quiet} look=${o.look} put=${put} /></div>` : null}
    ${o.said ? html`<span class="small muted">${o.said}</span>` : null}
    ${o.key === "lamp_colours" && o.on ? html`<${LampColourRows} map=${o.map} slug=${title} rpc="titleopts.lamp_playfield"
      set=${(k, v) => call("titleopts.set_lamp_colour", k, v)} reset=${() => call("titleopts.reset_lamp_colours")} />` : null}
    ${o.on ? html`<div class="to-start to-more"><${MoreButton} o=${o} put=${put} putAll=${(v) => call("titleopts.set_options", v)} error=${error} /></div>` : null}
    ${o.key === "captions" && o.on ? html`<div class="to-start"><span class=${"small " + (words.why ? "err-ink" : "muted")}>${words.why || words.said}</span>
      ${words.why ? null : html`<${Button} size="sm" icon="list" onClick=${onWords}
        title="Lists every callout with its words. Play one and correct what it says.">Check the words<//>`}</div>` : null}
    ${o.rows ? html`<span class="small muted">On the machine's settings page: ${o.rows}.${o.starts ? ` ${o.starts} by default.` : ""}</span>` : null}
    ${page && "needs" in o ? html`<span class="small muted">Set here only: the machine's settings page has no row for it.</span>` : null}
    ${o.part_problem ? html`<span class="small err-ink">${o.part_problem}. Pick a value here to fix it.</span>` : null}
    ${o.note ? html`<span class="small err-ink">${o.note}</span>` : null}
    ${o.problem ? html`<span class="small err-ink">title.cfg says "${o.value}": ${o.problem}. Pick a value here to fix it.</span>` : null}
  <//>`;
}

export default function TitleOptions() {
  const s = useNs("titleopts");
  const [checking, setChecking] = useState(false);
  if (!s.label) {
    return html`<div class="page to-page"><${PageHead} title="Play options" sub=${s.intro} />
      <${Empty} icon="gear" title=${s.none_title}>${s.none_why}<//>
      ${s.error ? html`<${Note} kind="error">${s.error}<//>` : null}</div>`;
  }
  return html`<div class="page to-page">
    <${PageHead} title="Play options" sub=${s.intro} />
    ${s.error ? html`<${Note} kind="error">${s.error}<//>` : null}
    <${Note}>${s.has_page
      ? s.until_card
        ? "The operator can change these at the machine. A value saved there stays until you write the card again."
        : "The operator can change these at the machine. A value saved there stays, even if you change where it starts here."
      : "This game has no settings page for them, so they stay as you set them here until you update the machine again."}<//>
    <div class="to-grid">${(s.options || []).map((o) => html`<${Option} key=${o.key} o=${o} title=${s.label} page=${s.has_page} error=${s.error} words=${s.words || {}} onWords=${() => setChecking(true)} />`)}</div>
    ${checking ? html`<${CaptionWordsDialog} ns="titleopts" looks=${s.cap_looks} look=${s.cap_look} onClose=${() => setChecking(false)} />` : null}
  </div>`;
}

// PAD-2347: one quiet line under the progress bar while a card is built or written, for someone who hasn't let PAD open card
// images yet.  webui/shellx_card_tip.py says when.  Its room is there from the start of the run, so nothing moves when it
// fades in.

import { html, tip } from "./ui.js";
import { call } from "./rpc.js";

const WORDS = {
  offer: "Right-click card images in File Explorer to compact, move or copy them with PAD.",
  busy: "Setting up card images in Windows…",
  asking: "Windows is asking what opens .raw files. Pick Pinball Asset Decryptor, then Always.",
  on: "All set. Right-click a .raw or .img in File Explorer and pick Compact with PAD to save disk space.",
};
const MORE = "Compact makes a card image take less disk space. Move and Copy keep it compact. Card images also get their own icon, "
  + "and a double-click on a .raw opens it ready to write. To change it later, open the gear menu and pick Card images.";

// A build or a card in the picture: the waits this is for.
export function showsTip(shell) {
  return !!(shell.running && WORDS[shell.card_tip] && (shell.run_mode === "write" || (shell.footer || {}).card));
}

export function CardTip({ state }) {
  return html`<div class="cardtip" role="note">
    <span class="cardtip-ic" aria-hidden="true"></span>
    <span class="cardtip-words" ...${tip(MORE)}>${WORDS[state]}</span>
    ${state === "offer" ? html`<button type="button" class="cardtip-on" onClick=${() => call("ui.settings_action", "card_tip_on")}>Turn on</button>
      <button type="button" class="cardtip-x" aria-label="Don't show this tip again" ...${tip("Don't show this tip again")}
        onClick=${() => call("ui.settings_action", "card_tip_off")}>×</button>` : null}
  </div>`;
}

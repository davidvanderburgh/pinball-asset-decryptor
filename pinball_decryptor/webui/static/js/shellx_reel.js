// Retheme map > Share reel (service ns "shellx", key "reel"; webui/shellx_reel.py): a short video of the retheme.
import { html, useEffect, useState, Button, Field, Note, Spinner, tip } from "./core/ui.js";
import { useNs } from "./core/store.js";
import { call } from "./core/rpc.js";
import { registerDialog } from "./core/dialogs.js";
import { FloatWin, useSingleton } from "./shellx_dialogs.js";

const CARD_TIP = "The game's official card image. Its own clips play beside yours, marked Original.";

function ReelDialog({ close }) {
  const dup = useSingleton("share_reel", close);
  const sx = useNs("shellx");
  const [title, setTitle] = useState(null);
  const [card, setCard] = useState(null);
  const st = sx.reel;
  useEffect(() => {
    if (dup) return undefined;
    call("shellx.reel_open").then((r) => { if (!r) close(); });
    return () => { call("shellx.reel_close"); };
  }, []);
  if (dup || !st) return null;
  const sendCard = (t) => { setCard(null); call("shellx.reel_card", t); };
  return html`<${FloatWin} title="Share reel" icon="video" onClose=${close} cls="sx-reel"
    footer=${html`<span class="grow"></span>
      <${Button} kind="primary" disabled=${!!sx.job || st.finding}
        onClick=${() => call("shellx.reel_make", title == null ? st.title : title)}>Make video…<//>
      <${Button} onClick=${close}>Close<//>`}>
    <p class="muted sxr-intro">Makes a video of about a minute from this project: your clips beside the originals, your callouts and your music.</p>
    <div class="sxr-form">
      <span class="lbl nw" ...${tip("Shown at the start and the end of the video.")}>Title</span>
      <${Field} value=${title == null ? st.title : title} onChange=${setTitle} />
      ${st.cards || st.finding ? html`<span class="lbl nw" ...${tip(CARD_TIP)}>Original clips from</span>
        ${st.finding ? html`<span class="row muted small sxr-find"><${Spinner} /> Looking for the game's card image…</span>`
          : html`<span class="row sxr-card"><${Field} value=${card == null ? st.card : card} onChange=${setCard} onCommit=${sendCard} mono placeholder="Card image (.raw)" />
            <${Button} onClick=${() => { setCard(null); call("shellx.reel_browse"); }}>Browse…<//></span>`}` : null}
    </div>
    ${st.cards && !st.finding && !st.card ? html`<${Note}>Without the official card image, a clip whose original is not on this PC plays alone.<//>` : null}
  <//>`;
}

registerDialog("share_reel", ReelDialog);

// PAD-2608: TV and stream (webui/live_host.py): the switch, the links and the see-through page's machine. The two pages
// themselves are static/live.
import { html, Card, Check, Note, Button, Select, call, cx } from "../core/ui.js";
import { Said, ScanCode, LetIn, ScoresHere } from "./home_page.js";

const go = (what, ...args) => call("network.live_do", what, ...args);

const Clear = () => html`<div class="row"><${Button} onClick=${() => go("clear")}
  title="Removes today's best and the champions from this page and the phone page. The machine's own high scores stay.">Clear the scores…<//></div>`;

function Tv({ v }) {
  return html`<${Card} cls="net-opt" title="Scoreboard for a TV">
    <p class="net-does">The games being played, today's best and the champions, on any screen with a web browser.</p>
    ${v.tv && v.code ? html`<div class="net-phone"><${ScanCode} code=${v.code} />
      <div class="net-phone-side"><b>Scan the code, or type the address on a TV</b>
        <span class="mono lg-link">${v.tv}</span>
        <div class="row"><${Button} onClick=${() => go("open", "tv")}>Open it here<//>
          <${Button} onClick=${() => go("copy", "tv")}>Copy the link<//></div></div></div>` : null}
    <span class="small muted">A champion is the best score a game has sent to this computer. The machine's own high scores are not read.</span>
    ${v.scores ? html`<${Clear} />` : null}
  <//>`;
}

function Overlay({ v }) {
  const list = v.machines || [];
  const pick = [{ value: "", label: "Whichever is being played" },
    ...list.map((m) => ({ value: m.id, label: m.game ? `${m.game} (${m.id})` : m.id }))];
  return html`<${Card} cls="net-opt" title="Overlay for a stream">
    <p class="net-does">The scores, the player up, the ball and the running modes, with a see-through background.
      It is empty while nobody plays.</p>
    ${v.overlay ? html`<span class="mono lg-link">${v.overlay}</span>
      <div class="row"><${Button} onClick=${() => go("open", "overlay")}>Open it here<//>
        <${Button} onClick=${() => go("copy", "overlay")}>Copy the link<//></div>
      <span class="small">In OBS, add a Browser source with this link, 1280 wide and 300 high.</span>` : null}
    ${list.length > 1 || v.machine ? html`<div class="row"><span class="lbl">Machine</span>
      <${Select} value=${v.machine} options=${pick} onChange=${(id) => go("pick", id)}
        title="Pick a machine, and the link shows that one only. Copy the link again afterwards." /></div>` : null}
  <//>`;
}

export function LivePage({ n, s }) {
  const v = n.live || {}, p = n.phone || {};
  return html`<div class="net-stack">
      <${Card} cls="net-opt goto-net-live" title="TV and stream">
        <${Check} checked=${!!v.on} wrap label="Turn on the TV and stream pages" onChange=${(on) => go("turn", on)}
          title="Shows your machines' scores on two pages on your home network. Off by default." />
        ${v.on ? html`<span class=${cx("small", !v.screens && "muted")} role="status">${!v.screens ? "No other screen has a page open"
          : v.screens === 1 ? "1 other screen has a page open" : `${v.screens} other screens have a page open`}</span>
          <span class="small muted">Anyone on your network can see the scores. Nobody can change anything from there.</span>
          <${Said} text=${v.why} kind="err" /><${LetIn} p=${p} />` : null}
      <//>
      <${Card} cls="net-opt" title="Scores from the machine">
        <p class="net-does">${n.spike1 ? "This machine sends its scores after each game, through the relay program."
          : "Each machine has to send its scores to this computer. This sets it for the open game."}</p>
        <${ScoresHere} n=${n} s=${s} p=${p} off="Turn on the TV and stream pages first."
          missing="This game can't send its scores." />
      <//>
    </div>
    <div class="net-stack">${v.on ? html`<${Tv} v=${v} /><${Overlay} v=${v} />`
      : html`<${Note}>Turn the pages on to get a link for each.<//>
        ${v.scores ? html`<${Clear} />` : null}`}</div>`;
}

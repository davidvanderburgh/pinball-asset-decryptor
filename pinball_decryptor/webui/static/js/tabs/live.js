// PAD-2608: TV, stream and topper (webui/live_host.py): the switch, the links, the machine each is for and the topper
// screen's clips (PAD-2669). The pages themselves are static/live.
import { html, Card, Check, Note, Button, Select, Progress, call, cx, thumbUrl, fmtClock } from "../core/ui.js";
import { Said, ScanCode, LetIn, ScoresHere } from "./home_page.js";

const go = (what, ...args) => call("network.live_do", what, ...args);

const Clear = () => html`<div class="row"><${Button} onClick=${() => go("clear")}
  title="Removes today's best and the champions from this page and the phone page. The machine's own high scores stay.">Clear the scores…<//></div>`;

// an address that is too long for its place breaks before a slash, not inside a word
const address = (link) => (link || "").split(/(?<=[^/])(?=\/[^/])/).map((part, i) => i ? html`<wbr />${part}` : part);

function Tv({ v }) {
  return html`<${Card} cls="net-opt" title="Scoreboard for a TV">
    <p class="net-does">The games being played, today's best and the champions, on any screen with a web browser.</p>
    ${v.tv && v.code ? html`<div class="net-phone"><${ScanCode} code=${v.code} />
      <div class="net-phone-side"><b>Scan the code, or type the address on a TV</b>
        <span class="mono lg-link">${address(v.tv)}</span>
        <div class="row"><${Button} onClick=${() => go("open", "tv")}>Open it here<//>
          <${Button} onClick=${() => go("copy", "tv")}>Copy the link<//></div></div></div>` : null}
    <span class="small muted">A champion is the best score a game has sent to this computer. The machine's own high scores are not read.</span>
    ${v.scores ? html`<${Clear} />` : null}
  <//>`;
}

const machines = (list) => [{ value: "", label: "Whichever is being played" },
  ...list.map((m) => ({ value: m.id, label: m.game ? `${m.game} (${m.id})` : m.id }))];

function Overlay({ v }) {
  const list = v.machines || [];
  return html`<${Card} cls="net-opt" title="Overlay for a stream">
    <p class="net-does">The scores, the player up, the ball and the running modes, with a see-through background.
      It is empty while nobody plays.</p>
    ${v.overlay ? html`<span class="mono lg-link">${address(v.overlay)}</span>
      <div class="row"><${Button} onClick=${() => go("open", "overlay")}>Open it here<//>
        <${Button} onClick=${() => go("copy", "overlay")}>Copy the link<//></div>
      <span class="small">In OBS, add a Browser source with this link, 1280 wide and 300 high.</span>` : null}
    ${list.length > 1 || v.machine ? html`<div class="row"><span class="lbl">Machine</span>
      <${Select} value=${v.machine} options=${machines(list)} onChange=${(id) => go("pick", id)}
        title="Pick a machine, and the link shows that one only. Copy the link again afterwards." /></div>` : null}
  <//>`;
}

const MOMENTS = { wait: ["Waiting for a game", "Plays over and over between games."],
  start: ["Game start", "Plays once, then the waiting clip is back."], over: ["Game over", "Plays once as the last ball is over."],
  high: ["New high score", "Plays once when a game made the machine's high scores."] };

function Clip({ r }) {
  const [name, does] = MOMENTS[r.what] || [r.mode, "Plays once when this mode starts."], c = r.clip;
  const at = [r.what, r.mode];
  return html`<div class="tp-row" role="group" aria-label=${name}>
    <div class=${cx("tp-pic", !c && "none")}>${c ? html`<img src=${thumbUrl(c.thumb, 96, 54)} alt="" />` : null}</div>
    <div class="tp-what"><b>${name}</b>
      ${r.busy ? html`<span class="small">${r.pct ? `Making the clip… ${r.pct}%` : "Making the clip…"}</span><${Progress} pct=${r.pct} busy=${!r.pct} />`
        : r.why ? html`<span class="small err-ink" role="alert">${r.why}</span>`
        : c ? html`<span class="small tp-name">${c.name}${c.kind === "video" ? ` · ${fmtClock(Math.max(1, Math.round(c.seconds)))}` : ""}</span>`
        : r.every ? html`<span class="small muted tp-name">Plays the clip for every game: ${r.every}</span>`
        : html`<span class="small muted">${does}</span>`}</div>
    <div class="row tp-do">
      ${c && !r.busy ? html`<${Button} size="sm" onClick=${() => go("topper_show", ...at)} title="Plays this clip on the topper screen now, without a game.">Try it<//>` : null}
      <${Button} size="sm" drop disabled=${r.busy} onClick=${() => go("topper_pick", ...at)}
        title="Pick a video, a GIF or a picture. You can also drop a file here.">${c ? "Change…" : "Choose…"}<//>
      ${c || r.busy ? html`<${Button} size="sm" onClick=${() => go("topper_clear", ...at)}>${r.busy ? "Stop" : "Remove"}<//>` : null}</div>
  </div>`;
}

function Topper({ v }) {
  const t = v.topper, list = v.machines || [];
  if (!t) return null;
  const of = (what) => t.rows.filter((r) => r.what === what).map((r) => html`<${Clip} key=${what + r.mode} r=${r} />`);
  const modes = of("mode");
  return html`<${Card} cls="net-opt" title="Topper screen">
    <p class="net-does">A screen on top of the machine plays your clips with the game. Use any screen with a web browser.</p>
    ${t.link && t.code ? html`<div class="net-phone"><${ScanCode} code=${t.code} />
      <div class="net-phone-side"><b>Scan the code, or type the address on the screen</b>
        <span class="mono lg-link">${address(t.link)}</span>
        <div class="row"><${Button} onClick=${() => go("open", "topper")}>Open it here<//>
          <${Button} onClick=${() => go("copy", "topper")}>Copy the link<//></div>
        <span class="small muted">Tap the page to fill the screen. Set the device to never turn its screen off.</span></div></div>` : null}
    ${t.games.length ? html`<div class="row"><span class="lbl">Clips for</span>
      <${Select} value=${t.game} options=${[{ value: "", label: "Every game" }, ...t.games.map((g) => ({ value: g.key, label: g.title }))]}
        onChange=${(key) => go("topper_game", key)} label="Clips for" title="A game's own clips play instead of the ones for every game." /></div>` : null}
    <div class="tp-list">${of("wait")}${of("start")}${modes}
      ${t.others.length ? html`<div class="row tp-more"><${Select} value="" options=${[{ value: "", label: "Add another mode…" },
        ...t.others.map((m) => ({ value: m, label: m }))]} onChange=${(m) => m && go("topper_pick", "mode", m)} label="Add another mode"
        title="Modes your machines have played. Pick one to choose its clip." /></div>` : null}
      ${!modes.length && !t.others.length ? html`<span class="small muted tp-more">Your modes show here once the open project has some, or a machine has played one.</span>` : null}
      ${of("over")}${of("high")}</div>
    <${Check} checked=${t.sound} wrap label="Play the clips' sound" onChange=${(on) => go("topper_sound", on)}
      title="Plays the sound of your clips on the topper screen. Off by default, so it does not talk over the game." />
    ${t.sound ? html`<span class="small muted">Most browsers stay silent until you tap the page once.</span>` : null}
    ${list.length > 1 || t.machine ? html`<div class="row"><span class="lbl">Machine</span>
      <${Select} value=${t.machine} options=${machines(list)} onChange=${(id) => go("topper_machine", id)} label="Machine"
        title="Pick a machine, and the link plays along with that one only. Open the new link on the screen afterwards." /></div>` : null}
  <//>`;
}

export function LivePage({ n, s }) {
  const v = n.live || {}, p = n.phone || {};
  return html`<div class="net-stack">
      <${Card} cls="net-opt goto-net-live" title="TV, stream and topper pages">
        <${Check} checked=${!!v.on} wrap label="Turn on the TV, stream and topper pages" onChange=${(on) => go("turn", on)}
          title="Shows your machines' scores and your own clips on other screens on your home network. Off by default." />
        ${v.on ? html`<span class=${cx("small", !v.screens && "muted")} role="status">${!v.screens ? "No other screen has a page open"
          : v.screens === 1 ? "1 other screen has a page open" : `${v.screens} other screens have a page open`}</span>
          <span class="small muted">Anyone on your network can see the pages. Nobody can change anything from there.</span>
          <${Said} text=${v.why} kind="err" /><${LetIn} p=${p} />` : null}
      <//>
      <${Card} cls="net-opt" title="Scores from the machine">
        <p class="net-does">${n.spike1 ? "This machine sends its scores after each game, through the relay program."
          : "Each machine has to send its scores to this computer. This sets it for the open game."}</p>
        <${ScoresHere} n=${n} s=${s} p=${p} off="Turn on the TV, stream and topper pages first."
          missing="This game can't send its scores." />
      <//>
      ${v.on ? html`<${Tv} v=${v} /><${Overlay} v=${v} />` : null}
    </div>
    <div class="net-stack">${v.on ? html`<${Topper} v=${v} />`
      : html`<${Note}>Turn the pages on to get a link for each.<//>
        ${v.scores ? html`<${Clear} />` : null}`}</div>`;
}

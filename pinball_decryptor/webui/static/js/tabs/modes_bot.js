// Modes: a bot plays the open Blocks mode in the emulator and says whether it can be finished (PAD-2554).
//
// Python (webui/modes_bot.py) sets one key, modes.bot. Only what is in this file reads it, so the editor is not drawn
// again for every shot the bot takes.

import { html, useState, useRef, Button, Check, Chip, Field, Modal, Note, Progress, Seg, call } from "../core/ui.js";
import { useNs } from "../core/store.js";
import { registerDialog, openDialog } from "../core/dialogs.js";
import { BotGames, useBotField } from "./modes_bot_field.js";
import { Balance, BalanceNow, balancing } from "./modes_balance.js";   // PAD-2665

const BOT_TIP = "A bot plays this mode in the emulator many times. It says how often the mode was finished, the scores it gave and any shot that never counted.";
export const WATCH_TIP = "Plays at normal speed and brings the game and the playfield to the front, where you see the ball the bot shoots. Off by default: the bot plays 4 times as fast.";
export const HIDE_TIP = "Closes this window. The bot plays on. Its icon in the status bar shows how far it is, and opens this window again.";
export const SKILLS = [
  { value: "beginner", label: "Beginner", title: "Makes 4 of 10 shots it aims at." },
  { value: "average", label: "Average", title: "Makes 6 of 10 shots it aims at." },
  { value: "good", label: "Good", title: "Makes 8 or 9 of 10 shots it aims at." },
];
const SHOT_CHIP = { made: ["ok", "Counted"], partly: ["warn", "Partly"], never: ["err", "Never counted"], missed: ["warn", "Never hit"],
  cannot: ["", "Not tested"], unwanted: ["warn", "Never needed"] };

export const openBot = () => openDialog("mode_bot");

const points = (n) => Math.round(n).toLocaleString("en-US");
export const clock = (s) => `${Math.floor(Math.round(s) / 60)}:${String(Math.round(s) % 60).padStart(2, "0")}`;

// The footer's button: there with a Blocks mode open that the bot can play
export function BotButton({ slug }) {
  const b = useNs("modes").bot;
  if (!b || !b.offer || b.open !== slug) return null;
  return html`<${Button} title=${BOT_TIP} onClick=${openBot}>${!b.busy ? "Let a bot play it" : balancing(b) ? "Bot is balancing…" : "Bot is playing…"}<//>`;
}

function shotWords(r) {
  if (r.status === "never") return `The ball made this shot, but the mode never counted it. Times made: ${r.flown}.`;
  if (r.status === "missed") return `The bot never hit it. Tries: ${r.aimed}. Try a better player or more plays.`;
  if (r.status === "cannot") return "The bot has no path to this shot on this game. Check it yourself.";
  if (r.status === "unwanted") return "The bot never had a reason to shoot it.";
  const plays = r.plays === 1 ? "It counted in 1 play." : `It counted in ${r.plays} plays.`;
  if (r.status !== "partly") return plays;
  return html`<span>${plays}</span> <span>${`${r.dead} of its ${r.blocks} blocks never ran.`}</span>`;
}

// The report's first line, and how good that is
function verdict(r) {
  if (!r.can_finish) return ["warn", "This mode cannot be finished", "No shot leads to an End the mode block. It runs until its time is up or the ball is lost."];
  if (!r.counted) return ["warn", "Nothing to tell yet", "The game's own modes cut every play short."];
  const pct = Math.round((100 * r.finished) / r.counted);
  const head = `Finished in ${r.finished} of ${r.counted} plays (${pct}%)`;
  const never = r.shots.filter((x) => x.status === "never").map((x) => x.name);
  if (!r.finished) return ["err", head, never.length ? `${never.join(", ")} never counted, however often the ball made it.` : "The bot never got to the end."];
  return ["ok", head, r.done_secs ? `The middle finish took ${clock(r.done_secs.mid)}.` : ""];
}

export function Num({ label, value, sub }) {
  return html`<div class="bot-num"><span class="small dim">${label}</span><b>${value}</b><span class="small dim">${sub}</span></div>`;
}

function Report({ r, b }) {
  const [kind, head, words] = verdict(r);
  const field = useBotField(b);
  const [want, setWant] = useState(null);           // the play picked: { n }, a new object for each press
  const box = useRef(null);
  const show = (n) => { setWant({ n }); if (box.current) box.current.scrollIntoView({ block: "nearest" }); };
  return html`<div class="stack bot-report">
    <${Note} kind=${kind}><b>${head}</b>${words ? html`<div>${words}</div>` : null}<//>
    <div class="bot-nums">
      ${r.score ? html`<${Num} label="Middle score" value=${points(r.score.mid)} sub=${`${points(r.score.low)} to ${points(r.score.high)}`} />` : null}
      ${r.secs ? html`<${Num} label="Middle time" value=${clock(r.secs.mid)} sub=${`${clock(r.secs.low)} to ${clock(r.secs.high)}`} />` : null}
      <div class="bot-num"><span class="small dim">How the plays ended</span>
        ${r.ends.map((e) => html`<div key=${e.how} class="bot-end"><b>${e.n}</b> <span>${e.words}</span></div>`)}</div>
    </div>
    ${field ? html`<div ref=${box}><${BotGames} field=${field} r=${r} busy=${b.busy} want=${want} /></div>` : null}
    ${r.shots.length ? html`<table class="bot-table"><thead><tr><th>Shot</th><th></th><th>What happened</th></tr></thead>
      <tbody>${r.shots.map((x) => html`<tr key=${x.name}><th>${x.name}</th>
        <td><${Chip} kind=${SHOT_CHIP[x.status][0]} dot>${SHOT_CHIP[x.status][1]}<//></td><td>${shotWords(x)}</td></tr>`)}</tbody></table>` : null}
    <details class="bot-plays"><summary>Every play</summary>
      <table class="bot-table"><thead><tr><th>#</th><th>Time</th><th>Score</th><th>How it ended</th></tr></thead>
        <tbody>${r.rows.map((p) => html`<tr key=${p.n}><td>${field
          ? html`<button type="button" class="bot-link" aria-label=${`Show game ${p.n} on the playfield`} onClick=${() => show(p.n)}>${p.n}</button>` : p.n}</td><td>${clock(p.secs)}</td><td>${points(p.score)}</td><td>${p.words}</td></tr>`)}</tbody></table></details>
  </div>`;
}

function BotDialog({ close }) {
  const b = useNs("modes").bot || {};
  const [plays, setPlays] = useState(b.plays || 20);
  const [skill, setSkill] = useState(b.skill || "average");
  const [watch, setWatch] = useState(!!b.watch);
  const other = b.busy && b.slug !== b.open;
  const r = b.report;
  const got = r ? r.plays : 0;
  const many = b.games > 1 && b.state === "playing";     // PAD-2664: what one of them is at says little then
  const title = b.name && balancing(b) ? `Balancing ${b.name}` : b.name && (b.busy || r) ? `A bot plays ${b.name}` : "Let a bot play it";
  const start = () => call("modes.bot_start", Number(plays) || 20, skill, watch);
  const look = (on) => { setWatch(on); if (b.busy) call("modes.bot_watch", on); };
  return html`<${Modal} dock=${`bot:${b.slug || b.open}`} title=${title} icon="play" wide onClose=${close} cls="bot-dlg"
    footer=${html`<${Button} title=${b.busy ? HIDE_TIP : undefined} onClick=${close}>${b.busy ? "Hide" : "Close"}<//>
      ${b.busy ? html`<${Button} kind="danger" icon="x" disabled=${b.state === "stopping"} onClick=${() => call("modes.bot_stop")}>Stop<//>`
        : html`<${Button} kind="primary" icon="play" disabled=${!b.offer || b.taken} onClick=${start}>${r ? "Play it again" : "Start"}<//>`}`}>
    <div class="stack bot-body">
      <div class="row wrap bot-setup">
        <span class="lbl nw">How many plays</span><${Field} type="number" min="1" max="200" sm width="76px" value=${plays} disabled=${b.busy} onChange=${setPlays} />
        <span class="lbl nw">Player</span><${Seg} value=${skill} options=${SKILLS} disabled=${b.busy} onChange=${setSkill} />
        <${Check} label="Watch it play" title=${WATCH_TIP} checked=${watch} disabled=${b.state === "stopping"} onChange=${look} />
      </div>
      ${balancing(b) ? html`<${BalanceNow} b=${b} other=${other} />`
        : b.busy ? html`<div class="stack bot-now" role="status">
          ${other ? html`<div class="small dim">The bot is busy with another mode, ${b.name}.</div>` : null}
          <div class="row"><b class="nw">${many ? `${got} of ${b.plays} played` : b.n ? `Play ${b.n} of ${b.plays}` : "Getting ready"}</b><span class="dim ellip">${many ? `${b.games} games at once` : b.text}</span></div>
          <${Progress} busy=${!b.n} pct=${(100 * got) / (b.plays || 1)} />
          ${b.watch && b.note ? html`<${Note} kind="info">${b.note}<//>` : null}</div>`
        : b.state === "failed" ? html`<${Note} kind="err">${b.text}<//>`
        : b.state === "stopped" ? html`<${Note} kind="info">${b.balance ? "Stopped." : got ? `Stopped after ${got} of ${b.plays} plays.` : "Stopped before the first play was over."}<//>`
        : !r ? html`<p class="dim bot-intro">${b.several
          ? "The mode is played in the emulator at 4 times the normal speed. A fast computer runs several games at once and shares the plays between them. Twenty plays take some minutes. The game starts by itself if it is not running. Tick Watch it play to follow the ball at normal speed."
          : "The mode is played in the emulator at 4 times the normal speed. Twenty plays take some minutes. The game starts by itself if it is not running. Tick Watch it play to follow the ball at normal speed."}</p>` : null}
      ${b.taken ? html`<${Note} kind="info">A bot is playing the Split Flipper Battle. Let it finish or stop it first.<//>` : null}
      ${r && !b.busy ? html`<${Balance} key=${`bal ${b.slug}`} b=${b} skill=${skill} watch=${watch} />` : null}
      ${r && b.changed && !(b.balance && (b.balance.kind === "accepted" || b.balance.kind === "offer")) ? html`<${Note} kind="warn">The mode has changed since these plays.<//>` : null}
      ${r && got ? html`<${Report} key=${b.slug} r=${r} b=${b} />` : null}
    </div>
  <//>`;
}
registerDialog("mode_bot", BotDialog);

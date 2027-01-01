// Play Options, Split Flipper Battle: a bot plays whole battles in the emulator and says how full the health bars were
// after each round (PAD-2738).
//
// Python (webui/battle_bot.py) sets one key, playopts.battle_bot. Only what is in this file reads it, so the settings
// page is not drawn again for every hit.

import { html, useState, Button, Check, Field, Modal, Note, Progress, Seg, call } from "../core/ui.js";
import { useNs } from "../core/store.js";
import { registerDialog, openDialog } from "../core/dialogs.js";
import { HIDE_TIP, SKILLS, WATCH_TIP, Num, clock } from "./modes_bot.js";

const BOT_TIP = "A bot plays whole battles in the emulator, both players, with your settings. It says how full the health bars were after each round and how often one was empty.";
const VERSIONS = [
  { value: "normal", label: "Normal", title: "One fighter each, and one health bar for the whole battle." },
  { value: "tour", label: "Tournament", title: "A new fighter and a full health bar in every round." },
];
const pct = (x) => (x === null || x === undefined ? "" : `${Math.round(x)}%`);
const one = (x) => (x === null || x === undefined ? "" : (Math.round(x * 10) / 10).toString());

export function BattleBotButton() {
  const b = useNs("playopts").battle_bot;
  if (!b || !b.offer) return null;
  return html`<${Button} size="sm" icon="play" title=${BOT_TIP} onClick=${() => openDialog("battle_bot")}>${b.busy ? "Bot is playing…" : "Let a bot play it…"}<//>`;
}

function Left({ who, share }) {
  return html`<div class="bbot-left"><span class=${`bbot-bar p${who + 1}`}><i style=${{ width: `${Math.max(0, Math.min(100, share))}%` }}></i></span><b>${pct(share)}</b></div>`;
}

const empty = (r) => (!r.zero ? "Never" : `${r.zero} of ${r.played}${r.zero_at !== null ? `, at ${clock(r.zero_at)}` : ""}`);

function Report({ r }) {
  const last = r.rounds[r.rounds.length - 1];
  const empties = r.rounds.reduce((n, x) => n + x.zero, 0);
  const head = r.tour ? `A health bar was empty in ${empties} of ${r.rounds.reduce((n, x) => n + x.played, 0)} rounds`
    : `A health bar was empty in ${empties} of ${r.matches} matches`;
  return html`<div class="stack bot-report">
    <${Note} kind="info"><b>${head}</b>${last && !r.tour ? html`<div>${`After the last round the bars were ${pct(last.left[0])} and ${pct(last.left[1])} full on average.`}</div>` : null}<//>
    <div class="bot-nums">
      <${Num} label="Player 1 won" value=${r.wins[0]} sub=${`of ${r.matches}`} />
      <${Num} label="Player 2 won" value=${r.wins[1]} sub=${`of ${r.matches}`} />
      ${r.draws ? html`<${Num} label="Draws" value=${r.draws} sub=${`of ${r.matches}`} />` : null}
      <${Num} label="Length of a match" value=${clock(r.secs)} sub="on average" />
    </div>
    <table class="bot-table bbot-rounds"><thead><tr><th>Round</th><th>Player 1's health after it</th><th>Player 2's health after it</th><th>A bar was empty</th><th>Abilities fired, 1 and 2</th></tr></thead>
      <tbody>${r.rounds.map((x) => html`<tr key=${x.n}><th>${x.n}</th><td><${Left} who=${0} share=${x.left[0]} /></td><td><${Left} who=${1} share=${x.left[1]} /></td>
        <td>${empty(x)}</td><td>${`${one(x.fires[0])} and ${one(x.fires[1])}`}</td></tr>`)}</tbody></table>
    <details class="bot-plays"><summary>What took the health</summary>
      <table class="bot-table"><thead><tr><th></th><th>Share</th><th>In a match</th></tr></thead>
        <tbody>${r.harm.map((h) => html`<tr key=${h.why}><th>${h.why}</th><td>${pct(h.share)}</td><td>${one(h.each)}</td></tr>`)}</tbody></table></details>
    <details class="bot-plays"><summary>Fighters</summary>
      <table class="bot-table"><thead><tr><th>Player</th><th>Fighter</th><th>${r.tour ? "Rounds" : "Matches"}</th><th>Won</th></tr></thead>
        <tbody>${r.fighters.map((f) => html`<tr key=${`${f.who}${f.name}`}><td>${f.who + 1}</td><th>${f.name}</th><td>${f.n}</td><td>${f.won}</td></tr>`)}</tbody></table></details>
    <details class="bot-plays"><summary>Every match</summary>
      <table class="bot-table"><thead><tr><th>#</th><th>Fighters</th><th>Health after each round</th><th>Winner</th><th>Time</th></tr></thead>
        <tbody>${r.rows.map((m) => html`<tr key=${m.n}><td>${m.n}</td><td>${m.names.map((n) => `${n[0]} against ${n[1]}`).join(", ")}</td>
          <td>${m.left.map((x) => `${x[0]}% / ${x[1]}%`).join(", ")}</td><td>${m.winner === null ? "Draw" : `Player ${m.winner + 1}`}</td><td>${clock(m.secs)}</td></tr>`)}</tbody></table></details>
  </div>`;
}

function BattleBotDialog({ close }) {
  const p = useNs("playopts");
  const b = p.battle_bot || {};
  const tours = !!((p.battle || {}).cfg || {}).tournament;
  const [matches, setMatches] = useState(b.matches || 20);
  const [version, setVersion] = useState(b.version || "normal");
  const [one1, setOne] = useState((b.skills || [])[0] || "average");
  const [two, setTwo] = useState((b.skills || [])[1] || "average");
  const [watch, setWatch] = useState(!!b.watch);
  const r = b.report;
  const got = r ? r.matches : 0;
  const many = b.games > 1 && b.state === "playing";
  const start = () => call("playopts.battle_bot_start", Number(matches) || 20, tours ? version : "normal", [one1, two], watch);
  const look = (on) => { setWatch(on); if (b.busy) call("playopts.battle_bot_watch", on); };
  return html`<${Modal} dock="battle" title="A bot plays the Split Flipper Battle" icon="play" wide onClose=${close} cls="bot-dlg"
    footer=${html`<${Button} title=${b.busy ? HIDE_TIP : undefined} onClick=${close}>${b.busy ? "Hide" : "Close"}<//>
      ${b.busy ? html`<${Button} kind="danger" icon="x" disabled=${b.state === "stopping"} onClick=${() => call("playopts.battle_bot_stop")}>Stop<//>`
        : html`<${Button} kind="primary" icon="play" disabled=${!b.offer} onClick=${start}>${r ? "Play it again" : "Start"}<//>`}`}>
    <div class="stack bot-body">
      <div class="row wrap bot-setup">
        <span class="lbl nw">How many matches</span><${Field} type="number" min="1" max="200" sm width="76px" value=${matches} disabled=${b.busy} onChange=${setMatches} />
        ${tours ? html`<span class="lbl nw">Version</span><${Seg} value=${version} options=${VERSIONS} disabled=${b.busy} onChange=${setVersion} />` : null}
        <${Check} label="Watch it play" title=${WATCH_TIP} checked=${watch} disabled=${b.state === "stopping"} onChange=${look} />
      </div>
      <div class="row wrap bot-setup">
        <span class="lbl nw">Player 1</span><${Seg} value=${one1} options=${SKILLS} disabled=${b.busy} onChange=${setOne} />
        <span class="lbl nw">Player 2</span><${Seg} value=${two} options=${SKILLS} disabled=${b.busy} onChange=${setTwo} />
      </div>
      ${b.busy ? html`<div class="stack bot-now" role="status">
          <div class="row"><b class="nw">${many ? `${got} of ${b.matches} played` : b.n ? `Match ${b.n} of ${b.matches}` : "Getting ready"}</b><span class="dim ellip">${many ? `${b.games} games at once` : b.text}</span></div>
          <${Progress} busy=${!b.n} pct=${(100 * got) / (b.matches || 1)} />
          ${b.watch && b.note ? html`<${Note} kind="info">${b.note}<//>` : null}</div>`
        : b.state === "failed" ? html`<${Note} kind="err">${b.text}<//>`
        : b.state === "stopped" ? html`<${Note} kind="info">${got ? `Stopped after ${got} of ${b.matches} matches.` : "Stopped before the first match was over."}<//>`
        : !r ? html`<p class="dim bot-intro">The battle on this page is played in the emulator at 4 times the normal speed, from the start menu to the winner. The fighters take turns. A match takes one to two minutes, and a fast computer plays several at once. Real players aim better or worse than the bot, so use the numbers to compare settings.</p>` : null}
      ${r && b.changed ? html`<${Note} kind="warn">The battle's settings have changed since these matches.<//>` : null}
      ${r && got ? html`<${Report} r=${r} />` : null}
    </div>
  <//>`;
}
registerDialog("battle_bot", BattleBotDialog);

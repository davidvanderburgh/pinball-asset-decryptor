// Modes: Balance, in the bot's window (PAD-2665). The bot tries other values for the mode's own numbers until a player
// finishes it as often as picked here, and lists them. Only what is accepted goes into the mode, as one edit.
//
// Python (webui/modes_balance.py) says how far it is in the same key as the bot, modes.bot, under "balance".

import { html, useState, Button, Check, Note, Progress, Seg, call } from "../core/ui.js";
import { openProgram } from "./modes_blocks.js";
import { applyProgram } from "./modes_script.js";

const TARGETS = [
  { value: 25, label: "Hard", title: "Finished in 1 of 4 plays." },
  { value: 50, label: "Medium", title: "Finished in half the plays." },
  { value: 75, label: "Easy", title: "Finished in 3 of 4 plays." },
];
const OFTEN = { 25: "1 play in 4", 50: "half the plays", 75: "3 plays in 4" };
const WHO = { beginner: "A beginner", average: "An average player", good: "A good player" };
const BALANCE_TIP = "The bot tries other values for the mode's own numbers, such as its seconds and the hits it needs, and plays them in the emulator. You see a list of what it would change. Nothing changes until you accept it.";
const SCORES_TIP = "A mode that runs longer also pays more. Ticked, every score in the mode is scaled so a play pays about what it does now. Off by default: scores stay as they are.";

export const balancing = (b) => !!(b && b.busy && b.balance);
const percent = (done, of) => `${Math.round((100 * done) / (of || 1))}%`;
const often = (rate) => `${rate[0]} of ${rate[1]} plays (${percent(...rate)})`;

// While it works: what it is at, and how the set it plays now is doing
export function BalanceNow({ b, other }) {
  const n = b.balance;
  const search = n.stage === "search";
  const got = n.got || 0;
  const head = n.stage === "first" ? "Playing the mode as it is" : search ? "Looking for better values"
    : `Playing new values, try ${n.round} of up to ${n.rounds}`;
  const words = b.state === "stopping" ? "Stopping..." : search ? "" : got || n.n ? `${got} of ${n.plays} played, ${n.finished} finished${n.games > 1 ? `. ${n.games} games at once` : ""}` : n.text;
  return html`<div class="stack bot-now" role="status">
    ${other ? html`<div class="small dim">The bot is busy with another mode, ${b.name}.</div>` : null}
    <div class="row"><b class="nw">${head}</b><span class="dim ellip">${words}</span></div>
    <${Progress} busy=${!search && !got} pct=${search ? 100 * n.part : (100 * got) / (n.plays || 1)} />
    ${n.stage === "play" && n.rows.length ? html`<div class="small dim">${n.rows.map((r) => `${r.label}: ${value(r, r.was)} → ${value(r, r.now)}`).join(" · ")}</div>` : null}
    ${b.watch && n.note ? html`<${Note} kind="info">${n.note}<//>` : null}
    <div class="small dim">The mode itself is not changed.</div>
  </div>`;
}

function value(r, v) {
  return r.unit === "%" ? `${v}%` : r.unit ? `${v} ${r.unit}` : String(v);
}

function Offer({ b }) {
  const n = b.balance;
  const [off, setOff] = useState([]);                       // the rows unticked
  const [gone, setGone] = useState(false);
  const keys = n.rows.map((r) => r.key).filter((k) => !off.includes(k));
  const flip = (k, on) => setOff((was) => (on ? was.filter((x) => x !== k) : [...was, k]));
  const accept = async () => {
    const pg = openProgram.pg;
    const program = pg && pg.slug === b.slug ? await call("modes.bot_accept", keys) : null;
    if (!program || openProgram.pg !== pg && (openProgram.pg || {}).slug !== b.slug) { setGone(true); return; }
    // outside Stern the clock is in the mode's form: the step before this one gets it too, so Undo puts it back
    const secs = n.rows.find((r) => r.key === "seconds");
    if (program.seconds !== undefined) openProgram.pg.prog.seconds = secs ? secs.was : program.seconds;
    applyProgram(openProgram.pg, program, openProgram.pg.prog, null);
  };
  return html`<div class="stack bot-offer">
    <${Note} kind=${n.close ? "ok" : "warn"}><b>${`With these values the bot finished ${often(n.rate)}`}</b>
      <div>${n.close ? `Now it is ${often(n.before)}.` : `Now it is ${often(n.before)}. This is the closest it came to ${n.target}%.`}</div><//>
    <table class="bot-table bot-values"><thead><tr><th>Number</th><th>Was</th><th>Would be</th></tr></thead>
      <tbody>${n.rows.map((r) => html`<tr key=${r.key}><th><${Check} label=${r.label} checked=${!off.includes(r.key)} onChange=${(on) => flip(r.key, on)} />${r.note ? html`<div class="small dim">${r.note}</div>` : null}</th><td>${value(r, r.was)}</td><td><b>${value(r, r.now)}</b></td></tr>`)}</tbody></table>
    ${off.length && keys.length ? html`<div class="small dim">The bot played all of these together. With only some of them the mode may be harder or easier than that.</div>` : null}
    ${gone || b.changed ? html`<${Note} kind="warn">The mode has changed since. Balance it again.<//>` : null}
    <div class="row"><${Button} kind="primary" icon="check" disabled=${!keys.length || b.changed} onClick=${accept}>${off.length && keys.length ? `Accept ${keys.length} of ${n.rows.length}` : "Accept"}<//>
      <${Button} onClick=${() => call("modes.bot_leave")}>Leave it as it is<//></div>
  </div>`;
}

// Under the setup, once there is a report: pick how hard, and what came of it
export function Balance({ b, skill, watch }) {
  const n = b.balance;
  const [target, setTarget] = useState((n && n.target) || 50);
  const [scores, setScores] = useState(!!(n && n.scores));
  if (b.slug !== b.open) return null;
  const offer = n && n.kind === "offer";
  return html`<div class="stack bot-balance">
    ${offer && !b.changed ? null : html`<div class="row wrap bot-setup">
      <span class="lbl nw">How hard it should be</span><${Seg} value=${target} options=${TARGETS} onChange=${setTarget} />
      <${Check} label="Scores too" title=${SCORES_TIP} checked=${scores} onChange=${setScores} />
      <${Button} icon="scales" title=${BALANCE_TIP} disabled=${!b.offer || b.taken} onClick=${() => call("modes.bot_balance", target, skill, scores, watch)}>Balance<//>
      <span class="small dim">${`${WHO[skill]} finishes ${OFTEN[target]}.`}</span></div>`}
    ${offer ? html`<${Offer} b=${b} />`
      : n && n.kind === "fine" ? html`<${Note} kind="ok"><b>Nothing to change</b><div>${`The bot finished ${often(n.before)}. That is close enough to ${n.target}%.`}</div><//>`
      : n && n.kind === "cannot" ? html`<${Note} kind="warn"><b>The bot has nothing to offer</b><div>${n.why}</div><//>`
      : n && n.kind === "accepted" ? html`<${Note} kind="ok"><b>${n.accepted === 1 ? "1 number changed" : `${n.accepted} numbers changed`}</b><div>Undo takes it back. The report below is of the mode as it was.</div><//>` : null}
  </div>`;
}

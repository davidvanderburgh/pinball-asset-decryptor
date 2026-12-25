// The play options of a title's title.cfg, as controls (PAD-2370): the Modes tab's title form (modes_jjp.js), the Play
// options tab (titleopts.js) and the Service menu tab (pagemenu.js) all edit the same values, so they share these.
// Each control takes the stored value and put(new value); "" is off.
import { html, Select } from "./ui.js";

const OFF = { value: "", label: "Off (default)" };
const HANDICAP_LEVELS = ["-3", "-2", "-1", "0", "1", "2", "3"];
const signed = (l) => (l[0] === "-" || l === "0" ? l : "+" + l);
const DIFFICULTIES = [["very_easy", "Very Easy"], ["easy", "Easy"], ["medium", "Medium"], ["hard", "Hard"],
                      ["extra_hard", "Extra Hard"]];
const said = (value) => (value || "").trim().toLowerCase();
const isOn = (v) => !!v && v !== "off" && v !== "no";

// ---------------------------------------------------------------- what an option starts at, once it is on
function HandicapLevels({ value, put }) {
  const v = said(value);
  const got = isOn(v) && v !== "on" && v !== "yes" ? v.split(/[\s,]+/) : [];
  const levels = [0, 1, 2, 3].map((i) => String(parseInt(got[i] || "0", 10) || 0));
  const pick = (i, y) => {
    let n = levels.map((x, j) => (j === i ? y : x));
    while (n.length && n[n.length - 1] === "0") n = n.slice(0, -1);
    put(n.length ? n.join(" ") : "on");
  };
  return levels.map((x, i) => html`<${Select} sm value=${x}
    title=${`Player ${i + 1}'s handicap until the operator changes it. Plus is easier, minus is harder.`}
    onChange=${(y) => pick(i, y)}
    options=${HANDICAP_LEVELS.map((l) => ({ value: l, label: `Player ${i + 1}: ${signed(l)}` }))} />`);
}
const difficultyOf = (value) => {
  const v = said(value).replace(/ /g, "_");
  return !isOn(v) ? "" : (v === "on" || v === "yes" ? "medium" : v);
};
const coopOf = (value) => {
  const v = said(value);
  return !isOn(v) ? "" : (v === "teams" || v === "team" ? "teams" : "on");
};
const blindOf = (value) => {
  const v = said(value).replace("-", "_");
  return v === "red_green" || v === "blue_yellow" ? v : "";
};
const BLIND = [{ value: "red_green", label: "Red-green" }, { value: "blue_yellow", label: "Blue-yellow" }];

// The starting value of an option that has one to pick; null for the rest.
export function Starting({ k, value, put }) {
  if (k === "handicap") return html`<${HandicapLevels} value=${value} put=${put} />`;
  if (k === "difficulty") return html`<${Select} sm value=${difficultyOf(value)}
    title="How hard custom modes are until the operator changes it."
    onChange=${(x) => put(x === "medium" ? "on" : x)} options=${DIFFICULTIES.map(([v, l]) => ({ value: v, label: l }))} />`;
  if (k === "coop") return html`<${Select} sm value=${coopOf(value)}
    title="Co-op: everyone on one team. Teams: players 1 and 3 against 2 and 4."
    onChange=${put} options=${[{ value: "on", label: "Co-op" }, { value: "teams", label: "Teams" }]} />`;
  if (k === "colour_blind") return html`<${Select} sm value=${blindOf(value)}
    title="Which colors are hard to tell apart." onChange=${put} options=${BLIND} />`;
  return null;
}
export const hasStarting = (k) => ["handicap", "difficulty", "coop", "colour_blind"].includes(k);

// ---------------------------------------------------------------- the Modes tab's form: off and the start in one
export function Handicap({ value, put }) {
  const on = isOn(said(value));
  return html`<div class="jjpm-levels" style="display:flex;gap:6px;flex-wrap:wrap">
    <${Select} sm value=${on ? "on" : ""} onChange=${(x) => put(x === "on" ? "on" : "")}
      options=${[OFF, { value: "on", label: "On: a row for each player" }]} />
    ${on && html`<${HandicapLevels} value=${value} put=${put} />`}
  </div>`;
}
export function Difficulty({ value, put }) {
  return html`<${Select} sm value=${difficultyOf(value)} onChange=${(x) => put(x === "medium" ? "on" : x)}
    options=${[OFF].concat(DIFFICULTIES.map(([v, l]) => ({ value: v, label: `On, ${l} by default` })))} />`;
}
export function Coop({ value, put }) {
  return html`<${Select} sm value=${coopOf(value)} onChange=${put}
    options=${[OFF, { value: "on", label: "On, Co-op by default" }, { value: "teams", label: "On, Teams by default" }]}
    title="Lets 2 to 4 players play one game as a team, or as two teams (players 1 and 3 against 2 and 4). They share custom mode progress, and the team's score shows at each ball." />`;
}
function OnOff({ value, put, title }) {
  const v = said(value);
  return html`<${Select} sm value=${v === "on" || v === "yes" ? "on" : ""} onChange=${put}
    options=${[OFF, { value: "on", label: "On" }]} title=${title} />`;
}
export const Competition = (p) => html`<${OnOff} ...${p}
  title="Adds a Prolonged Competition row to the operator menu, Off by default. On: every game is a fair competition game, with no handicap and no co-op, until the machine is switched off." />`;
export const Practice = (p) => html`<${OnOff} ...${p}
  title="Lets a player pick one mode on the attract menu (hold both flippers) and play just that mode, to practise it. The ball drains soon after the mode ends, and practice scores stay off the high score tables. Adds Practice Mode, Practice Ball Save and Practice Auto Quit rows to the operator menu." />`;
export const IdlePause = (p) => html`<${OnOff} ...${p}
  title="Adds an Inactivity Pauses Timers row to the operator menu, On by default. On: when nobody hits a switch for 6 seconds, the game's timers and hurry-ups wait until the ball is played again." />`;
export const SpokenScores = (p) => html`<${OnOff} ...${p}
  title="Says the player and their score at the end of each ball, in this computer's voice. Holding the left flipper for 2 seconds between games says the last scores again. Adds a Spoken Scores row to the operator menu, Off by default." />`;
export function ColourBlind({ value, put }) {
  return html`<${Select} sm value=${blindOf(value)} onChange=${put} options=${[OFF].concat(BLIND)}
    title="Recolors the lit inserts, the game's and the custom modes', so players with red-green or blue-yellow color blindness can tell the shots apart. Adds a Color Blind row to the operator menu, set to this choice." />`;
}

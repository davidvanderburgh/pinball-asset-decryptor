// The play options of a title's title.cfg, as controls (PAD-2370): the Modes tab's title form (modes_jjp.js), the Play
// options tab (titleopts.js) and the Service menu tab (pagemenu.js) all edit the same values, so they share these.
// Each control takes the stored value and put(new value); "" is off.
import { html, Select } from "./ui.js";
import { useSpan, DayDial } from "./schedule_art.js";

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

// PAD-2488: quiet hours, two times and a volume. *quiet* is what the title starts at ({start, end, volume, volume_max,
// percent}).
// The value kept is "22:00 08:00 5"; "on" and a value with no volume mean the title's own start.
const HOUR = /^\d{1,2}:\d{2}$/;
function QuietTimes({ value, quiet, put }) {
  const w = said(value).split(/\s+/);
  const timed = w.length > 1 && HOUR.test(w[0]) && HOUR.test(w[1]);
  const at = { start: timed ? w[0].padStart(5, "0") : quiet.start, end: timed ? w[1].padStart(5, "0") : quiet.end,
               volume: timed && /^\d+$/.test(w[2] || "") ? Math.min(+w[2], quiet.volume_max) : quiet.volume };
  const change = (part) => {
    const n = { ...at, ...now, ...part };
    const v = Math.max(0, Math.min(quiet.volume_max, parseInt(n.volume, 10)));
    return put(`${n.start || at.start} ${n.end || at.end} ${Number.isNaN(v) ? at.volume : v}`);
  };
  const sp = useSpan({ kind: "quiet", from: at.start, to: at.end, put: (start, end) => change({ start, end }) });     // PAD-2615
  const now = { start: sp.from, end: sp.to };
  const time = (n, label) => html`<input class="tq-in" type="time" value=${now[n]} aria-label=${label} title=${label}
    onChange=${(e) => sp.type({ [n === "start" ? "from" : "to"]: e.target.value })} />`;
  return html`<span class="tq">
    ${time("start", "When the quiet hours start")} to ${time("end", "When the quiet hours end")}
    <span class="tq-vol">volume <input class="tq-in" type="number" min="0" max=${quiet.volume_max} step="1"
      value=${String(at.volume)} aria-label="Loudest volume in the quiet hours"
      title=${quiet.percent
        ? "How loud the machine plays in the quiet hours, as a percent of the volume it is set to."
        : `The loudest the machine plays in the quiet hours, 0 to ${quiet.volume_max}, as its own volume setting counts. A lower volume set on the machine stays.`}
      onChange=${(e) => change({ volume: e.target.value })} /> ${quiet.percent ? "%" : `of ${quiet.volume_max}`}</span>
    <${DayDial} sp=${sp} />
  </span>`;
}

// PAD-2489: how the captions look. *look* is the parts this game can draw, each with its choices and the one a plain
// "on" means (core/title_options.py caption_look). The value kept is "on large top": only what is not the usual.
const LOOK_TIP = { size: "How big the words are.", place: "Where on the screen the words show.", color: "The color of the words.",
                   back: "What is behind the words, to keep them readable over the picture." };
function CaptionLook({ value, look, put }) {
  const words = said(value).replace(/-/g, "_").split(/\s+/);
  const at = look.map((p) => { const i = p.choices.findIndex((c) => words.includes(c.value)); return i < 0 ? p.stock : i; });
  const pick = (n, v) => put(["on"].concat(look.map((p, i) => (i === n ? v : p.choices[at[i]].value))
    .filter((w, i) => w !== look[i].choices[look[i].stock].value)).join(" "));
  return html`<span class="tq">${look.map((p, i) => html`<${Select} sm key=${p.part} value=${p.choices[at[i]].value} title=${LOOK_TIP[p.part]}
    onChange=${(v) => pick(i, v)} options=${p.choices.map((c) => ({ value: c.value, label: `${p.name.replace("Caption ", "")}: ${c.name}` }))} />`)}</span>`;
}

// The starting value of an option that has one to pick; null for the rest.
export function Starting({ k, value, put, quiet, look }) {
  if (k === "captions") return html`<${CaptionLook} value=${value} look=${look} put=${put} />`;
  if (k === "quiet_hours") return html`<${QuietTimes} value=${value} quiet=${quiet} put=${put} />`;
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
export const hasStarting = (k, look) => (k === "captions" ? !!(look && look.length)
  : ["handicap", "difficulty", "coop", "colour_blind", "quiet_hours"].includes(k));
// the words before that control: quiet hours are set here only, the machine just has the Off / On row
export const startWords = (k, rows = true) => (k === "quiet_hours" ? "Quiet from" : k === "captions" ? "They look like" : rows ? "Starts at" : "Set to");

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
// PAD-2635: a tick only; the colors are picked on the Play options tab and kept while this is off
export function LampColours({ value, put }) {
  const v = said(value);
  const picks = v.replace(/^(off|no|on|yes)\s*(,\s*|$)/, "");
  const on = !!v && !/^(off|no)\b/.test(v);
  return html`<${Select} sm value=${on ? "on" : ""} onChange=${(x) => put(x ? picks || "on" : picks ? "off, " + picks : "")}
    options=${[OFF, { value: "on", label: "On" }]}
    title="Shows each color the game lights its inserts in as a color you pick. Pick the colors on the Play options tab." />`;
}
const EXTRA = {
  awards: "Shows who did best at the end of a co-op or team game. Pick and name the awards on the Play options tab. Needs Co-op and teams.",
  characters: "Lets each player of a co-op or team game pick a character with its own ability. Change them on the Play options tab. Needs Co-op and teams.",
};
export const CoopExtra = ({ k, value, put }) => html`<${Select} sm value=${isOn(said(value)) ? "on" : ""} title=${EXTRA[k]}
  onChange=${put} options=${[OFF, { value: "on", label: "On" }]} />`;
export function QuietHours({ value, put, quiet }) {
  const on = isOn(said(value));
  return html`<div style="display:flex;gap:6px;flex-wrap:wrap;align-items:center">
    <${Select} sm value=${on ? "on" : ""}
      onChange=${(x) => put(x === "on" ? `${quiet.start} ${quiet.end} ${quiet.volume}` : "")}
      options=${[OFF, { value: "on", label: "On" }]}
      title="Turns the machine down between two times of day, by the machine's own clock. The knocker and shaker stay off too. Adds a Quiet Hours row to the operator menu, Off by default." />
    ${on && html`<${QuietTimes} value=${value} quiet=${quiet} put=${put} />`}
  </div>`;
}
export function Captions({ value, put, look }) {
  const on = isOn(said(value));
  return html`<div style="display:flex;gap:6px;flex-wrap:wrap;align-items:center">
    <${Select} sm value=${on ? "on" : ""} onChange=${put} options=${[OFF, { value: "on", label: "On" }]}
      title="Shows the words of each callout on the machine's screen while it plays. Correct the words on the Play options tab." />
    ${on && look && look.length ? html`<${CaptionLook} value=${value} look=${look} put=${put} />` : null}
  </div>`;
}
export function ColourBlind({ value, put }) {
  return html`<${Select} sm value=${blindOf(value)} onChange=${put} options=${[OFF].concat(BLIND)}
    title="Recolors the lit inserts, the game's and the custom modes', so players with red-green or blue-yellow color blindness can tell the shots apart. Adds a Color Blind row to the operator menu, set to this choice." />`;
}

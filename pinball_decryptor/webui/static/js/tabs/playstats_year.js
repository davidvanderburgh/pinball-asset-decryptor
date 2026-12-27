// Your year in pinball (PAD-2548): the year's games over every machine, on the Play statistics tab. Python:
// webui/tabs/play_stats.py recap_*; the numbers: core/year_recap.py; the video: core/year_video.py.
import { html, useRef, PageHead, Empty, Note, Card, Button, Select, call, cx } from "../core/ui.js";
import { Roll } from "../core/roll.js";
import { DmdReveal } from "../core/dmd.js";
import { useArrive, useBars } from "../core/chartmotion.js";

const num = (v) => v.toLocaleString();
const day = (iso, how = { month: "long", day: "numeric" }) => {
  const [y, m, d] = iso.split("-").map(Number);
  return new Date(y, m - 1, d).toLocaleDateString(undefined, how);
};
const month = (i, how) => new Date(2026, i, 1).toLocaleDateString(undefined, { month: how });
const games = (n) => (n === 1 ? "1 game" : `${num(n)} games`);
const hours = (s) => {
  const h = Math.round(s / 3600), m = Math.max(1, Math.round(s / 60));
  return s >= 3600 ? (h === 1 ? "1 hour" : `${num(h)} hours`) : (m === 1 ? "1 minute" : `${m} minutes`);
};

export function YearBanner({ year }) {
  return html`<div class="yr-banner">
    <${DmdReveal} text=${String(year)} cls="yr-year" />
    <div class="grow"><b>Your year in pinball</b><span class="muted small">Your games, best scores, favorite shots and best night, on every machine.</span></div>
    <${Button} kind="primary" onClick=${() => call("playstats.recap_open")}>Show my year<//>
  </div>`;
}

function Tile({ label, value, sub }) {
  return html`<div class="ps-tile"><span>${label}</span><b><${Roll} fresh>${value}<//></b>${sub ? html`<em>${sub}</em>` : null}</div>`;
}

function Months({ r }) {
  const most = Math.max(1, ...r.months);
  return html`<${Card} title="Month by month" cls="ps-card" sub=${r.busiest == null ? "" : `Busiest: ${month(r.busiest, "long")}`}>
    <div class="yr-months">${r.months.map((n, i) => html`<div key=${i} class=${cx("yr-month", i === r.busiest && "on")}>
      <span class="n">${n ? num(n) : ""}</span><i style=${`height:${(n / most) * 120}px;--i:${i}`}></i>
      <span>${month(i, "short")}</span></div>`)}</div>
  <//>`;
}

function Scores({ r }) {
  return html`<${Card} title="Best scores" cls="ps-card">
    ${r.scores.length ? html`<table class="ps-shots yr-scores"><tbody>${r.scores.map((s) => html`<tr key=${s.title}>
      <th scope="row">${s.title}</th><td class="muted">${[s.player, day(s.date)].filter(Boolean).join(", ")}</td>
      <td class="num"><b>${num(s.score)}</b></td></tr>`)}</tbody></table>`
      : html`<span class="muted">No finished game with a score.</span>`}
  <//>`;
}

function Shots({ r }) {
  const box = useRef(null), seen = useArrive(box), most = r.shots[0].made;
  useBars(box, seen, r.shots, "--dur-slow", 2);
  return html`<${Card} title="Favorite shots" cls="ps-card" sub="The shots made most">
    <div ref=${box} class=${cx("yr-shots", !seen && "ps-wait")}>${r.shots.map((s) => html`<div key=${s.title + s.name}>
      <div class="yr-shot"><span>${s.name}${r.titles > 1 ? html` <span class="muted small">${s.title}</span>` : null}</span>
        <span class="num"><b>${num(s.made)}</b>${s.of ? html` <span class="muted small">${`of ${num(s.of)} tries`}</span>` : null}</span></div>
      <div class="ps-bar ps-c1"><i data-bar=${s.title + s.name} style=${`width:${(s.made / most) * 100}%`}></i></div></div>`)}</div>
  <//>`;
}

function Machine({ m }) {
  return html`<${Card} title="Most-played machine" cls="ps-card">
    <div class="yr-big">${m.title}</div>
    ${m.label ? html`<div class="muted small">${m.label}</div>` : null}
    <div>${`${games(m.games)}, ${hours(m.seconds)}`}</div>
    ${m.machines > 1 ? html`<div class="muted small">${`${m.share}% of all your games`}</div>` : null}
  <//>`;
}

function Night({ n }) {
  return html`<${Card} title="Best night" cls="ps-card" sub="The night with the most games">
    <div class="yr-big">${day(n.date, { weekday: "long", month: "long", day: "numeric" })}</div>
    <div>${`${games(n.games)}, ${hours(n.seconds)}`}</div>
    ${n.top ? html`<div class="muted small">${n.top.player ? `Best score that night: ${num(n.top.score)} by ${n.top.player} on ${n.top.title}`
      : `Best score that night: ${num(n.top.score)} on ${n.top.title}`}</div>` : null}
  <//>`;
}

export function YearRecap({ s }) {
  const r = s.recap;
  const open = (year, player) => call("playstats.recap_open", year, player);
  const say = r && r.left ? `Counting ${r.left} older recordings…` : s.recap_busy ? "Counting the games…" : "";
  return html`<div class="page ps-page yr-page">
    <${PageHead} title="Your year in pinball" sub="The games recorded on all your machines.">
      <${Button} icon="left" onClick=${() => call("playstats.recap_close")}>Back<//>
      <${Button} kind="primary" disabled=${!r || !r.games || s.recap_busy} onClick=${() => call("playstats.recap_save")}
        title="Saves your year as a short video with sound, to share or keep.">Save as video<//>
    <//>
    <div class="row ps-pick">
      ${r && r.years.length > 1 ? html`<${Select} sm value=${String(r.year)} options=${r.years.map((y) => ({ value: String(y), label: String(y) }))}
        onChange=${(y) => open(Number(y), r.player)} title="The year to show." />` : null}
      ${r && r.people.length ? html`<${Select} sm value=${r.player} title="Whose games to show."
        options=${[{ value: "", label: "Everyone" }, ...r.people.map(([value, label]) => ({ value, label }))]}
        onChange=${(who) => open(r.year, who)} />` : null}
      <span class="small muted" role="status">${say}</span>
    </div>
    ${s.recap_why ? html`<${Note} kind="err">${s.recap_why}<//>` : null}
    ${r && !r.games && !s.recap_busy ? html`<${Empty} icon="wave" title="No games in this year">Pick another year or player.<//>` : null}
    ${r && r.games ? html`
      <${DmdReveal} key=${`${r.year} ${r.player}`} text=${`${games(r.games)} in ${r.year}`} cls="yr-dmd" />
      <div class="ps-tiles yr-tiles">
        <${Tile} label="Games" value=${num(r.games)} />
        <${Tile} label="Time played" value=${hours(r.seconds)} />
        <${Tile} label="Balls" value=${num(r.balls)} />
        <${Tile} label="Days with a game" value=${num(r.days)} />
        <${Tile} label="Longest game" value=${r.longest ? hours(r.longest.seconds) : "–"} sub=${r.longest ? r.longest.title : ""} />
      </div>
      <div class="ps-grid2">
        <${Months} r=${r} />
        <${Scores} r=${r} />
        ${r.shots.length ? html`<${Shots} r=${r} />` : null}
        <div class="yr-two">
          ${r.machine ? html`<${Machine} m=${r.machine} />` : null}
          ${r.night ? html`<${Night} n=${r.night} />` : null}
        </div>
      </div>` : null}
    ${r && r.undated ? html`<${Note}>${r.undated === 1 ? "1 game was recorded before the machine's clock was set, so it is in no year."
      : `${r.undated} games were recorded before the machine's clock was set, so they are in no year.`}<//>` : null}
  </div>`;
}

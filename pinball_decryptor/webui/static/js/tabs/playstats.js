// The Play statistics tab (PAD-2341): the shots made and missed, how long games and balls last, how scores move and
// where the ball goes, for everyone or for one player. Python: webui/tabs/play_stats.py; the counting:
// core/play_stats.py.
import { html, useState, useEffect, useRef, PageHead, Empty, Note, Field, Card, Button, Select, call, cx, tip } from "../core/ui.js";
import { useNs } from "../core/store.js";
import { MoveList } from "../core/movelist.js";
import { Roll } from "../core/roll.js";
import { useArrive, useBars, useFirst } from "../core/chartmotion.js";
import { Trend } from "../core/trend.js";
import { TabSkeleton } from "../core/skeleton.js";
import { GameTimeline } from "./game_timeline.js";
import { YearBanner, YearRecap } from "./playstats_year.js";

export const css = true;

const INTRO = "Which shots are made and missed, how long games last and how scores change, over the games recorded on a machine.";
const SPANS = [{ value: "all", label: "All games" }, { value: "month", label: "Last 30 days" },
  { value: "ten", label: "Last 10 games" }];
const NO_MISS = "This shot has no switch at its entrance, so the machine can't tell when it is missed.";
const FEW = 14;                                   // the shots shown before "Show all"

function long(s) {
  if (s == null) return "–";
  s = Math.round(s);
  return s < 60 ? `${s} s` : `${Math.floor(s / 60)} min ${s % 60} s`;
}
const num = (v) => (v == null ? "–" : v.toLocaleString());
function short(v) {
  for (const [n, u] of [[1e9, "B"], [1e6, "M"], [1e3, "K"]]) if (v >= n) return `${+(v / n).toFixed(v / n < 10 ? 1 : 0)}${u}`;
  return String(Math.round(v));
}

function Tile({ label, value, sub }) {
  return html`<div class="ps-tile"><span>${label}</span><b><${Roll} fresh>${value}<//></b>${sub ? html`<em>${sub}</em>` : null}</div>`;
}

function Shots({ p }) {
  const [all, setAll] = useState(false);
  const played = p.shots.filter((s) => s.made || s.missed);
  const never = p.shots.filter((s) => !s.made && !s.missed).map((s) => s.name);
  const rows = all ? played : played.slice(0, FEW);
  const most = Math.max(1, ...played.map((s) => s.made + (s.missed || 0)));
  const spins = played.some((s) => s.spins);
  const list = useRef(null), seen = useArrive(list);
  useBars(list, seen, rows.map((s) => [s.name, s.made / most, (s.missed || 0) / most]), "--dur-slow", 2);
  return html`<${Card} cls="ps-card" title=${p.named ? "Shots" : "Switches hit"}>
    ${p.named ? html`<div class="ps-legend"><span><i class="ps-c1"></i>Made</span><span><i class="ps-c2"></i>Missed</span></div>`
      : html`<p class="small muted">This app doesn't know this game's switch names yet, so it can't tell its shots apart.
          Run the game once in the Emulate tab and they show here by name.</p>`}
    <div ref=${list} class=${seen ? "" : "ps-wait"}>${played.length ? html`<table class="ps-shots">
      <thead><tr><th scope="col">${p.named ? "Shot" : "Switch"}</th><th></th><th class="num" scope="col">Made</th>
        ${p.named ? html`<th class="num" scope="col">Missed</th><th class="num" scope="col">Made of tries</th>` : null}
        ${spins ? html`<th class="num" scope="col">Spins</th>` : null}</tr></thead>
      <${MoveList} as="tbody">${rows.map((s) => html`<tr key=${s.name}>
        <th scope="row" title=${s.reached ? "This shot only has a switch at its entrance: this is how often a ball reached it." : null}>${s.name}</th>
        <td class="ps-barcell"><div class="ps-bar" ...${tip(s.missed == null ? `${s.name}: ${num(s.made)}`
          : `${s.name}: ${num(s.made)} made, ${num(s.missed)} missed`)}>
          ${s.made ? html`<i key="made" data-bar=${`${s.name}\tmade`} class="ps-c1" style=${`width:${100 * s.made / most}%`}></i>` : null}
          ${s.missed ? html`<i key="missed" data-bar=${`${s.name}\tmissed`} class="ps-c2" style=${`width:${100 * s.missed / most}%`}></i>` : null}</div></td>
        <td class="num">${num(s.made)}</td>
        ${p.named ? html`<td class=${cx("num", s.missed == null && "muted")} title=${s.missed == null ? NO_MISS : null}>${num(s.missed)}</td>
          <td class="num">${s.rate == null ? "" : `${s.rate}%`}</td>` : null}
        ${spins ? html`<td class="num">${s.spins ? num(s.spins) : ""}</td>` : null}</tr>`)}<//>
    </table>` : html`<p class="muted">No shot was hit in these games.</p>`}</div>
    ${played.filter((s) => s.dead).map((s) => html`<p key=${s.name} class="small warn-ink">${s.name}: a ball reached its
      entrance ${num(s.missed)} times and it was never made. The switch that counts it as made may not be working.</p>`)}
    ${played.length > FEW ? html`<div class="row"><${Button} size="sm" onClick=${() => setAll(!all)}>
      ${all ? "Show fewer" : `Show all ${played.length}`}<//></div>` : null}
    ${p.named && never.length ? html`<p class="small muted">Never hit in these games: ${never.join(", ")}.</p>` : null}
    ${p.named ? html`<p class="small muted">A miss is a ball that reached the shot's entrance and didn't come out where the shot is made.</p>` : null}
  <//>`;
}

const openGame = (g) => call("playstats.open_game", g.file);
const LENGTH = [{ cls: "ps-c1", name: "Game", get: (g) => g.seconds }];
const BALL = [{ cls: "ps-c1", name: "Ball", get: (g) => g.ball_s }];
const SEATS = [1, 2, 3, 4].map((n) => ({ cls: `ps-c${n}`, name: `Player ${n}`,
  get: (g) => (g.scores[n - 1] == null ? null : g.scores[n - 1]) }));
const ONE = [{ cls: "ps-c1", name: "Score", get: (g) => g.scores[0] }];

// a line for each of the four people who played most, else for player 1 to 4
function scoreLines(p) {
  if (p.player) return ONE;
  if (!p.players.length) return SEATS;
  return p.players.slice(0, 4).map(([id, name], i) => ({ cls: `ps-c${i + 1}`, name, get: (g) => {
    const v = g.all.filter((_, k) => g.who[k] && g.who[k][0] === id);
    return v.length ? Math.max(...v) : null;
  } }));
}

function Trends({ p }) {
  const rows = p.trend.filter((g) => g.finished);
  const mins = (v) => `${Math.floor(v / 60)}:${String(Math.round(v % 60)).padStart(2, "0")}`;
  return html`<${Card} cls="ps-card" title="Game by game">
    ${rows.length ? html`
      <p class="small muted">Oldest game on the left. Click a game to see it switch by switch.</p>
      <${Trend} title="Score" rows=${rows} series=${scoreLines(p)} say=${num} axis=${short} onOpen=${openGame} />
      ${!p.player && p.players.length > 4 ? html`<p class="small muted">Shows the four players with the most games.</p>` : null}
      <${Trend} title="Game length (minutes)" rows=${rows} series=${LENGTH} say=${long} axis=${mins} time onOpen=${openGame} />
      <${Trend} title="Average ball (minutes)" rows=${rows} series=${BALL} say=${long} axis=${mins} time onOpen=${openGame} />`
      : html`<p class="muted">No game was played to its end yet.</p>`}
  <//>`;
}

function HeatMap({ p, pic }) {
  const most = Math.max(1, ...p.hits.map((h) => h.n));
  // the most hit lie on top and land first.  They stay in one order on the page: a dot taken out and put back would jump
  const on = (pic ? p.hits.filter((h) => pic.at[h.at]) : []).map((h, i) => ({ ...h, i })).sort((a, b) => (a.at < b.at ? -1 : 1));
  const box = useRef(null), seen = useArrive(box), first = useFirst();
  return html`<${Card} cls="ps-card" title="Where the ball goes">
    <div class=${cx("ps-heat", !seen && "ps-wait")} ref=${box}>
      ${pic ? html`<div class="ps-pf"><img src=${pic.art} alt="" width=${pic.w} height=${pic.h} />
        ${on.map((h) => {
          const f = Math.sqrt(h.n / most), d = 14 + 34 * f;
          return html`<i class="ps-dot" key=${h.at} style=${`left:${100 * pic.at[h.at][0] / pic.w}%;top:${100 * pic.at[h.at][1] / pic.h}%;`
            + `width:${d}px;height:${d}px;--f:${Math.round(100 * f)}%;z-index:${on.length - h.i};--i:${first(h.at, Math.min(24, h.i))}`} ...${tip(`${h.name}: ${num(h.n)}`)}></i>`;
        })}</div>` : null}
      <div class="ps-hits">
        ${pic ? null : p.own ? html`<p class="small muted">There is no playfield picture for this maker's games.</p>`
          : html`<p class="small muted">There is no playfield picture for this game yet. Run the game once in
          the Emulate tab and the picture shows here.</p>`}
        <table class="ps-shots"><thead><tr><th scope="col">Switch</th><th class="num" scope="col">Balls</th></tr></thead>
          <${MoveList} as="tbody">${p.hits.map((h) => html`<tr key=${h.at}><th scope="row">${h.name}</th><td class="num">${num(h.n)}</td></tr>`)}<//></table>
      </div>
    </div>
  <//>`;
}

const pick = (p, to) => call("playstats.pick", to.title ?? p.title, to.span ?? p.span, to.player ?? p.player);

function Players({ p }) {
  return html`<${Card} cls="ps-card" title="Players">
    ${p.people.length ? html`<div class="ps-scroll"><table class="ps-shots">
      <thead><tr><th scope="col">Player</th><th class="num" scope="col">Games</th><th class="num" scope="col">Best score</th>
        <th class="num" scope="col">Average score</th><th class="num" scope="col">Average ball</th>
        <th class="num" scope="col">Shots made</th><th class="num" scope="col">Won</th></tr></thead>
      <${MoveList} as="tbody">${p.people.map((r) => html`<tr key=${r.id} class=${r.id === p.player ? "ps-on" : ""}>
        <th scope="row"><button type="button" class="ps-who" ...${tip(`Show only ${r.name}'s numbers.`)}
          onClick=${() => pick(p, { player: r.id })}>${r.name}</button></th>
        <td class="num">${num(r.games)}</td><td class="num">${num(r.best)}</td>
        <td class="num">${r.score == null ? "–" : num(Math.round(r.score))}</td><td class="num">${long(r.ball_s)}</td>
        <td class="num">${r.rate == null ? "–" : `${r.rate}%`}</td>
        <td class="num">${r.against ? `${r.won} of ${r.against}` : "–"}</td></tr>`)}<//></table></div>
      <p class="small muted">Shots made: out of the tries at shots that can be missed. Won: games against other players.</p>`
      : p.own ? html`<p class="muted">Nobody has a name yet. This machine doesn't record who played. Type names in under
          Who played, and those players show here.</p>`
      : html`<p class="muted">Nobody has a name yet. Sign in to Insider Connected before a game, or enter initials for a
          high score, and that player shows here. You can also type names in under Who played.</p>`}
  <//>`;
}

function WhoPlayed({ p }) {
  const [all, setAll] = useState(false);
  const games = p.trend.slice().reverse();
  const rows = all ? games : games.slice(0, 8);
  const wide = Math.max(1, ...rows.map((g) => g.all.length));
  const save = (g, k, was) => (v) => { if (v.trim() !== was) call("playstats.name_seat", g.id, k + 1, v); };
  return html`<${Card} cls="ps-card" title="Who played">
    <p class="small muted">Type a name to say who played a game. Empty it to go back to the name the machine recorded.</p>
    <datalist id="ps-names">${p.players.map(([id, name]) => html`<option key=${id} value=${name} />`)}</datalist>
    <div class="ps-scroll"><table class="ps-shots ps-seats"><thead><tr><th scope="col">Game</th>
      ${Array.from({ length: wide }, (_, k) => html`<th scope="col">Player ${k + 1}</th>`)}</tr></thead>
      <tbody>${rows.map((g) => html`<tr key=${g.id}>
        <th scope="row"><button type="button" class="ps-who" ...${tip("Show this game switch by switch.")}
          onClick=${() => call("playstats.open_game", g.file)}>${g.when}</button></th>
        ${g.all.map((v, k) => html`<td><${Field} sm value=${g.who[k][1]} placeholder="Name" list="ps-names" maxLength=${24}
          title=${`Who was player ${k + 1} in this game.`} onCommit=${save(g, k, g.who[k][1])} />
          <span class="small muted">${num(v)}</span></td>`)}</tr>`)}</tbody></table></div>
    ${games.length > 8 ? html`<div class="row"><${Button} size="sm" onClick=${() => setAll(!all)}>
      ${all ? "Show fewer" : `Show all ${games.length} games`}<//></div>` : null}
  <//>`;
}

export default function PlayStats() {
  const s = useNs("playstats");
  const net = useNs("network");
  const p = s.page;
  const machine = (s.machines || []).find((m) => m.id === s.machine);
  if (s.recap || s.recap_busy || s.recap_why) return html`<${YearRecap} s=${s} />`;
  if (!p && s.busy) return html`<${TabSkeleton} ns="playstats" title="Play statistics" />`;
  if (!machine) return html`<div class="page"><${PageHead} title="Play statistics" sub=${INTRO} />
    <${Empty} icon="wave" title="No machine yet">Connect to a machine on the Network tab. The games it recorded are then
      copied to this computer and counted here.<//></div>`;
  const say = p && p.left ? `Counting ${p.left} older recordings…` : s.busy ? "Counting the games…" : "";
  return html`<div class="page ps-page">
    <${PageHead} title="Play statistics" sub=${INTRO}>
      <${Button} disabled=${s.collecting || !machine.address} onClick=${() => call("playstats.collect")}
        title="Copies the machine's new games to this computer and counts them.">${s.collecting ? "Collecting…" : "Collect now"}<//>
    <//>
    ${s.year ? html`<${YearBanner} year=${s.year} />` : null}
    <div class="row ps-pick">
      ${s.machines.length > 1 ? html`<${Select} sm value=${s.machine} options=${s.machines.map((m) => ({ value: m.id, label: m.label }))}
          onChange=${(v) => call("playstats.pick_machine", v)} title="The machine whose games are counted." />`
        : html`<span class="muted">${machine.label}</span>`}
      ${p && p.titles.length > 1 ? html`<${Select} sm value=${p.title} options=${p.titles.map((t) => ({ value: t, label: p.title_names[t] }))}
        onChange=${(title) => pick(p, { title })} title="The game to count. A multi-boot card has more than one." />` : null}
      ${p && p.titles.length ? html`<${Select} sm value=${p.span} options=${SPANS} onChange=${(span) => pick(p, { span })} title="Which games to count." />` : null}
      ${p && p.players.length ? html`<${Select} sm value=${p.player} title="Whose shots, balls and scores to count."
        options=${[{ value: "", label: "Everyone" }, ...p.players.map(([id, name]) => ({ value: id, label: name }))]}
        onChange=${(player) => pick(p, { player })} />` : null}
      <span class="small muted" role="status">${say}</span>
    </div>
    ${s.why ? html`<${Note} kind=${s.bad ? "err" : "info"}>${s.why}<//>` : null}
    ${p && !p.games && !p.left ? html`<${Empty} icon="wave" title=${p.titles.length ? "No games in this time" : "No recorded games yet"}>
      ${p.titles.length ? "Pick All games to see the older ones." : "Play a game on the machine, then press Collect now."}<//>` : null}
    ${p && p.games ? html`
      ${p.player ? html`<div class="row ps-one"><span class="muted">Name</span>
        <${Field} key=${p.player} sm width=${190} value=${p.player_name} maxLength=${24}
          title="Changes this player's name in every game. Giving two players the same name joins them."
          onCommit=${(v) => { if (v.trim() && v.trim() !== p.player_name) call("playstats.rename", p.player, v); }} />
        <${Button} size="sm" onClick=${() => pick(p, { player: "" })}>Show everyone<//></div>` : null}
      <div class="ps-tiles">
        <${Tile} label="Games" value=${num(p.games)} sub=${p.unfinished ? `${p.unfinished} without an end, left out of the averages` : ""} />
        <${Tile} label="Average game" value=${long(p.game_s)} />
        <${Tile} label="Longest game" value=${long(p.longest_s)} />
        <${Tile} label="Average ball" value=${long(p.ball_s)} />
        <${Tile} label="Best score" value=${num(p.best)} />
      </div>
      ${p.player ? null : html`<${Players} p=${p} />`}
      <div class="ps-grid2">
        <${Shots} p=${p} />
        <${Trends} p=${p} />
      </div>
      <${WhoPlayed} p=${p} />
      ${p.hits.length ? html`<${HeatMap} p=${p} pic=${s.pic} />` : null}` : null}
  </div>
  ${net.tl && net.tl.open ? html`<${GameTimeline} n=${net} />` : null}`;
}

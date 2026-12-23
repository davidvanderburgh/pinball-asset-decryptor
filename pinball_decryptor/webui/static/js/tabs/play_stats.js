// PAD-2341: a machine's play statistics (core/play_stats.py, NetworkTab.stats_*): the shots made and missed, how long
// games and balls last, how scores move, and where the ball goes. Opened from the Network tab's Game history.
import { html, useState, useEffect, useRef, Card, Button, Select, call, cx, tip } from "../core/ui.js";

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
  return html`<div class="ps-tile"><span>${label}</span><b>${value}</b>${sub ? html`<em>${sub}</em>` : null}</div>`;
}

function Shots({ p }) {
  const [all, setAll] = useState(false);
  const played = p.shots.filter((s) => s.made || s.missed);
  const never = p.shots.filter((s) => !s.made && !s.missed).map((s) => s.name);
  const rows = all ? played : played.slice(0, FEW);
  const most = Math.max(1, ...played.map((s) => s.made + (s.missed || 0)));
  const spins = played.some((s) => s.spins);
  return html`<${Card} cls="ps-card" title=${p.named ? "Shots" : "Switches hit"}>
    ${p.named ? html`<div class="ps-legend"><span><i class="ps-c1"></i>Made</span><span><i class="ps-c2"></i>Missed</span></div>`
      : html`<p class="small muted">This app doesn't know this game's switch names yet, so it can't tell its shots apart.
          Run the game once in the Emulate tab and they show here by name.</p>`}
    ${played.length ? html`<table class="ps-shots">
      <thead><tr><th scope="col">${p.named ? "Shot" : "Switch"}</th><th></th><th class="num" scope="col">Made</th>
        ${p.named ? html`<th class="num" scope="col">Missed</th><th class="num" scope="col">Made of tries</th>` : null}
        ${spins ? html`<th class="num" scope="col">Spins</th>` : null}</tr></thead>
      <tbody>${rows.map((s) => html`<tr key=${s.name}>
        <th scope="row" title=${s.reached ? "This shot only has a switch at its entrance: this is how often a ball reached it." : null}>${s.name}</th>
        <td class="ps-barcell"><div class="ps-bar" ...${tip(s.missed == null ? `${s.name}: ${num(s.made)}`
          : `${s.name}: ${num(s.made)} made, ${num(s.missed)} missed`)}>
          ${s.made ? html`<i class="ps-c1" style=${`width:${100 * s.made / most}%`}></i>` : null}
          ${s.missed ? html`<i class="ps-c2" style=${`width:${100 * s.missed / most}%`}></i>` : null}</div></td>
        <td class="num">${num(s.made)}</td>
        ${p.named ? html`<td class=${cx("num", s.missed == null && "muted")} title=${s.missed == null ? NO_MISS : null}>${num(s.missed)}</td>
          <td class="num">${s.rate == null ? "" : `${s.rate}%`}</td>` : null}
        ${spins ? html`<td class="num">${s.spins ? num(s.spins) : ""}</td>` : null}</tr>`)}</tbody>
    </table>` : html`<p class="muted">No shot was hit in these games.</p>`}
    ${played.filter((s) => s.dead).map((s) => html`<p key=${s.name} class="small warn-ink">${s.name}: a ball reached its
      entrance ${num(s.missed)} times and it was never made. The switch that counts it as made may not be working.</p>`)}
    ${played.length > FEW ? html`<div class="row"><${Button} size="sm" onClick=${() => setAll(!all)}>
      ${all ? "Show fewer" : `Show all ${played.length}`}<//></div>` : null}
    ${p.named && never.length ? html`<p class="small muted">Never hit in these games: ${never.join(", ")}.</p>` : null}
    ${p.named ? html`<p class="small muted">A miss is a ball that reached the shot's entrance and didn't come out where the shot is made.</p>` : null}
  <//>`;
}

function useWidth(ref) {
  const [w, setW] = useState(600);
  useEffect(() => {
    if (!ref.current) return undefined;
    const o = new ResizeObserver((e) => setW(Math.max(240, Math.round(e[0].contentRect.width))));
    o.observe(ref.current);
    return () => o.disconnect();
  }, []);
  return w;
}

const TIME_STEPS = [5, 10, 15, 30, 60, 120, 300, 600, 900, 1800, 3600];     // seconds, as a clock is read

function ticks(most, time) {
  const raw = most / 4, p = 10 ** Math.floor(Math.log10(raw || 1));
  const step = (time && TIME_STEPS.find((s) => s >= raw)) || [1, 2, 2.5, 5, 10].map((m) => m * p).find((s) => s >= raw) || raw;
  const out = [];
  for (let v = 0; v <= most * 1.0001 + step * 0.999; v += step) out.push(v);
  return out;
}

// One line per series over the games, oldest on the left. `rows`: the games; a series' `get` gives its value or null.
function Trend({ title, rows, series, say, axis, time }) {
  const box = useRef(null);
  const w = useWidth(box);
  const [at, setAt] = useState(-1);
  const H = 190, L = 48, R = 12, T = 10, B = 26;
  const used = series.filter((s) => rows.some((r) => s.get(r) != null));
  const most = Math.max(1, ...used.flatMap((s) => rows.map((r) => s.get(r) || 0)));
  const ys = ticks(most, time), top = ys[ys.length - 1];
  const x = (i) => (rows.length < 2 ? L + (w - L - R) / 2 : L + (w - L - R) * i / (rows.length - 1));
  const y = (v) => T + (H - T - B) * (1 - v / top);
  const near = (e) => {
    const px = e.clientX - box.current.getBoundingClientRect().left;
    return Math.min(rows.length - 1, Math.max(0, Math.round((px - L) / Math.max(1, w - L - R) * (rows.length - 1))));
  };
  const open = (i) => rows[i] && call("network.timeline_open_history", rows[i].file);
  const key = (e) => {
    if (e.key === "Enter" && at >= 0) open(at);
    else if (e.key === "ArrowLeft") setAt(Math.max(0, (at < 0 ? rows.length : at) - 1));
    else if (e.key === "ArrowRight") setAt(Math.min(rows.length - 1, at + 1));
    else return;
    e.preventDefault();
  };
  const r = rows[at];
  return html`<div class="ps-trend">
    <div class="ps-trend-hd"><h4>${title}</h4>
      ${used.length > 1 ? html`<div class="ps-legend">${used.map((s) => html`<span><i class=${s.cls}></i>${s.name}</span>`)}</div>` : null}</div>
    <div class="ps-plot" ref=${box} tabindex="0" role="img" aria-label=${title}
      onPointerMove=${(e) => setAt(near(e))} onPointerLeave=${() => setAt(-1)} onBlur=${() => setAt(-1)}
      onKeyDown=${key} onClick=${(e) => open(near(e))}>
      <svg width=${w} height=${H} viewBox=${`0 0 ${w} ${H}`}>
        ${ys.map((v) => html`<line class=${v ? "ps-grid" : "ps-base"} x1=${L} x2=${w - R} y1=${y(v)} y2=${y(v)} />
          <text class="ps-tick" x=${L - 6} y=${y(v) + 4} text-anchor="end">${axis(v)}</text>`)}
        ${rows.length ? html`<text class="ps-tick" x=${L} y=${H - 6}>${rows[0].when.slice(0, 10)}</text>` : null}
        ${rows.length > 1 ? html`<text class="ps-tick" x=${w - R} y=${H - 6} text-anchor="end">${rows[rows.length - 1].when.slice(0, 10)}</text>` : null}
        ${r ? html`<line class="ps-cross" x1=${x(at)} x2=${x(at)} y1=${T} y2=${H - B} />` : null}
        ${used.map((s) => {
          const pts = rows.map((g, i) => [i, s.get(g)]).filter((q) => q[1] != null);
          return html`<g class=${s.cls}>
            <polyline class="ps-line" points=${pts.map(([i, v]) => `${x(i)},${y(v)}`).join(" ")} />
            ${pts.map(([i, v]) => (pts.length <= 40 || i === at
              ? html`<circle class="ps-pt" cx=${x(i)} cy=${y(v)} r=${i === at ? 5.5 : 4} />` : null))}</g>`;
        })}
      </svg>
      ${r ? html`<div class=${cx("ps-say", x(at) > w / 2 && "left")} style=${`left:${x(at)}px`}>
        <span>${r.when}</span>
        ${used.filter((s) => s.get(r) != null).map((s) => html`<div><i class=${s.cls}></i><b>${say(s.get(r))}</b> ${used.length > 1 ? s.name : ""}</div>`)}
      </div>` : null}
    </div></div>`;
}

const LENGTH = [{ cls: "ps-c1", name: "Game", get: (g) => g.seconds }];
const BALL = [{ cls: "ps-c1", name: "Ball", get: (g) => g.ball_s }];
const PLAYERS = [1, 2, 3, 4].map((n) => ({ cls: `ps-c${n}`, name: `Player ${n}`,
  get: (g) => (g.scores[n - 1] == null ? null : g.scores[n - 1]) }));

function Trends({ p }) {
  const rows = p.trend.filter((g) => g.finished);
  const mins = (v) => `${Math.floor(v / 60)}:${String(Math.round(v % 60)).padStart(2, "0")}`;
  return html`<${Card} cls="ps-card" title="Game by game">
    ${rows.length ? html`
      <p class="small muted">Oldest game on the left. Click a game to see it switch by switch.</p>
      <${Trend} title="Score" rows=${rows} series=${PLAYERS} say=${num} axis=${short} />
      <p class="small muted">The machine only knows player 1 to 4, not who was playing.</p>
      <${Trend} title="Game length (minutes)" rows=${rows} series=${LENGTH} say=${long} axis=${mins} time />
      <${Trend} title="Average ball (minutes)" rows=${rows} series=${BALL} say=${long} axis=${mins} time />`
      : html`<p class="muted">No game was played to its end yet.</p>`}
  <//>`;
}

function HeatMap({ p, pic }) {
  const most = Math.max(1, ...p.hits.map((h) => h.n));
  const on = pic ? p.hits.filter((h) => pic.at[h.at]) : [];
  return html`<${Card} cls="ps-card" title="Where the ball goes">
    <div class="ps-heat">
      ${pic ? html`<div class="ps-pf"><img src=${pic.art} alt="" width=${pic.w} height=${pic.h} />
        ${on.slice().reverse().map((h) => {
          const f = Math.sqrt(h.n / most), d = 14 + 34 * f;
          return html`<i class="ps-dot" key=${h.at} style=${`left:${100 * pic.at[h.at][0] / pic.w}%;top:${100 * pic.at[h.at][1] / pic.h}%;`
            + `width:${d}px;height:${d}px;--f:${Math.round(100 * f)}%`} ...${tip(`${h.name}: ${num(h.n)}`)}></i>`;
        })}</div>` : null}
      <div class="ps-hits">
        ${pic ? null : html`<p class="small muted">There is no playfield picture for this game yet. Run the game once in
          the Emulate tab and the picture shows here.</p>`}
        <table class="ps-shots"><thead><tr><th scope="col">Switch</th><th class="num" scope="col">Balls</th></tr></thead>
          <tbody>${p.hits.map((h) => html`<tr key=${h.at}><th scope="row">${h.name}</th><td class="num">${num(h.n)}</td></tr>`)}</tbody></table>
      </div>
    </div>
  <//>`;
}

export function PlayStats({ n }) {
  const ps = n.ps || {};
  const p = ps.page;
  const under = !!(n.tl && n.tl.open);                       // a game's timeline is open over this page
  useEffect(() => {
    if (under) return undefined;
    const onKey = (e) => {
      if (e.key !== "Escape" || e.defaultPrevented) return;
      if (document.querySelector(".scrim, body > div > .menu")) return;
      e.preventDefault();
      call("network.stats_close");
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [under]);
  const pick = (title, span) => call("network.stats_pick", title, span);
  return html`<div class="mh-wrap" role="dialog" aria-modal="true" aria-label="Play statistics">
    <div class="mh-sheet ps-sheet">
      <div class="row mh-hd">
        <h2>Play statistics</h2>
        ${p && p.titles.length > 1 ? html`<${Select} sm value=${p.title} options=${p.titles.map((t) => ({ value: t, label: p.title_names[t] }))} onChange=${(v) => pick(v, p.span)} />`
          : p && p.title ? html`<span class="muted">${p.title_names[p.title]}</span>` : null}
        ${p && p.titles.length ? html`<${Select} sm value=${p.span} options=${SPANS} onChange=${(v) => pick(p.title, v)} />` : null}
        <span class=${cx("mh-state", ps.why && "bad")} role="status">${ps.why ? ps.why : p && p.left ? `Counting ${p.left} older recordings…`
          : ps.busy ? "Counting the games…" : ""}</span>
        <span class="grow"></span>
        <${Button} onClick=${() => call("network.stats_close")}>Close<//>
      </div>
      ${p && !p.games ? html`<p class="muted">${p.titles.length ? "No games in this time."
        : "No recorded games on this computer yet. Press Collect now on the Machine care page after a game, and it shows here."}</p>` : null}
      ${p && p.games ? html`
        <div class="ps-tiles">
          <${Tile} label="Games" value=${num(p.games)} sub=${p.unfinished ? `${p.unfinished} without an end, left out of the averages` : ""} />
          <${Tile} label="Average game" value=${long(p.game_s)} />
          <${Tile} label="Longest game" value=${long(p.longest_s)} />
          <${Tile} label="Average ball" value=${long(p.ball_s)} />
          <${Tile} label="Best score" value=${num(p.best)} />
        </div>
        <div class="ps-grid2">
          <${Shots} p=${p} />
          <${Trends} p=${p} />
        </div>
        ${p.hits.length ? html`<${HeatMap} p=${p} pic=${ps.pic} />` : null}` : null}
    </div>
  </div>`;
}

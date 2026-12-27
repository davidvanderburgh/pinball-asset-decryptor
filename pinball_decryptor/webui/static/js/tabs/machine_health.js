// PAD-1791: the Machine health page (core/machine_health.py, NetworkTab.open_health). While it is open, the
// machine (or an emulator rig's game) streams what its flight recorder sees and a few numbers; closing it stops
// the stream. David: "Machine health page: live switches, coils, boards and numbers".
import { html, useState, useEffect, useMemo, useRef, Card, Button, Select, call, cx, tip } from "../core/ui.js";
import { SPAN, angle, scaleFor, isHot, boardBad, watcher } from "../core/gauge.js";

// the page's styles are the Network tab's, and My machines can open it before that tab has ever been opened
if (!document.querySelector('link[href="/static/css/tabs/network.css"]')) {
  const l = document.createElement("link");
  l.rel = "stylesheet"; l.href = "/static/css/tabs/network.css";
  document.head.appendChild(l);
}

// PAD-2573: the makers without a flight recorder (core/maker_health.py). Their snapshot says which one it is (`maker`)
// and what it can show (`has`); a Stern's has neither.
const has = (h, what) => !h.has || h.has[what] !== false;
const NO_MODES = "PAD's modes are not on this machine, so only its readings show.";
// a row that just changed: the makers' switches arrive every 2 seconds, so the feed says which
const hotRow = (r) => (r.fresh != null ? r.fresh : r.ago != null && r.ago < 1.5);
const KINDS = [
  ["switch", "Switches", "A switch closing or opening: a ball, a target, a button."],
  ["coil", "Coils", "A coil firing or switching off: flippers, kickers, the plunger."],
  ["lamp", "Lights and motors", "What the game told a board to drive: lights, flashers, motors."],
  ["mark", "Game marks", "A game starting or ending, a ball, a mode starting or ending."],
  ["board", "Board faults", "A node board that stopped answering or reported a fault."],
];

function clock(t) {
  if (t == null) return "";
  const d = new Date(t * 1000);
  const p = (n, w = 2) => String(n).padStart(w, "0");
  return `${p(d.getHours())}:${p(d.getMinutes())}:${p(d.getSeconds())}.${p(d.getMilliseconds(), 3)}`;
}
function ago(s) {
  if (s == null) return "never";
  if (s < 1) return "just now";
  if (s < 60) return Math.round(s) + " s ago";
  if (s < 3600) return Math.round(s / 60) + " min ago";
  return Math.round(s / 3600) + " h ago";
}

// the last one to change first, then the busiest; never-seen ones keep their order at the end
function recent(a, b) {
  if (a.ago == null || b.ago == null) return (a.ago == null) - (b.ago == null);
  return a.ago - b.ago;
}

const lastOf = (pts) => (pts && pts.length ? pts[pts.length - 1][1] : null);

// the line of the last 10 minutes
function Line({ label, pts, now, top }) {
  const W = 220, H = 46;
  const x = (t) => W - ((now - t) / 600) * W;
  const y = (v) => H - 2 - (v / top) * (H - 4);
  const line = (pts || []).map((p) => `${x(p[0]).toFixed(1)},${y(p[1]).toFixed(1)}`).join(" ");
  return html`<svg class="mh-hist" viewBox=${`0 0 ${W} ${H}`} preserveAspectRatio="none" role="img" aria-label=${label + ", the last 10 minutes"}>
    <line x1="0" x2=${W} y1=${H - 1} y2=${H - 1} class="mh-axis" />
    ${line ? html`<polyline points=${line} class="mh-line" />` : null}
  </svg>`;
}

// a small chart with its number, for the custom modes
function Spark({ label, pts, unit, now, help }) {
  const last = lastOf(pts);
  return html`<div class="mh-spark" ...${tip(help)}>
    <div class="mh-spark-hd"><span>${label}</span><b>${last == null ? "–" : last + (unit || "")}</b></div>
    <${Line} label=${label} pts=${pts} now=${now} top=${Math.max(1, ...(pts || []).map((p) => p[1])) * 1.1} />
  </div>`;
}

// PAD-2559: the readings are dials, and a part with a problem pulses until it is looked at: the pointer rests on it, it is
// clicked or tapped, or the keyboard reaches it.  What was looked at is kept per machine until the app closes, so opening the
// page again doesn't nag.
const HOT = 85;                     // °C, as Check this machine (core/machine_check.py HOT_MC)
const REST_MS = 400;
const watchers = new Map();
function watcherOf(n) {
  const key = (n.health_target || "") + "|" + (n.address || "");
  if (!watchers.has(key)) watchers.set(key, watcher());
  return watchers.get(key);
}
const PULSES = "It pulses until you point at it or click it.";

// The class and the handlers of a part that may pulse. A pointer that was already there when it started doesn't count: it
// has to move.
function useLook(w, key) {
  const [, again] = useState(0);
  const [over, setOver] = useState(false);
  const asks = w.asks(key);
  const look = () => { if (w.asks(key)) { w.look(key); again((x) => x + 1); } };
  useEffect(() => { if (asks) setOver(false); }, [asks]);
  useEffect(() => {
    if (!asks || !over) return undefined;
    const id = setTimeout(look, REST_MS);
    return () => clearTimeout(id);
  }, [asks, over]);
  return { cls: asks && "asks", on: w.bad(key) ? { tabIndex: 0, onPointerMove: () => { if (asks && !over) setOver(true); },
    onPointerLeave: () => setOver(false), onClick: look, onFocus: look } : {} };
}

const CX = 60, CY = 56, R = 46;
const at = (deg, r) => { const a = (deg * Math.PI) / 180; return [CX + r * Math.sin(a), CY - r * Math.cos(a)].map((v) => v.toFixed(1)).join(" "); };
const arc = (from, to) => `M${at(from, R)} A${R} ${R} 0 ${to - from > 180 ? 1 : 0} 1 ${at(to, R)}`;
const TICKS = Array.from({ length: 11 }, (_, i) => { const d = (i / 5 - 1) * SPAN; return `M${at(d, R - 3)} L${at(d, R - (i % 5 ? 7 : 11))}`; }).join(" ");

function Gauge({ w, id, label, pts, unit, now, help, max, red, order, digits = 0 }) {
  const last = lastOf(pts);
  const { cls, on } = useLook(w, id);
  // the needle is drawn at rest first, so it sweeps up also when the value is there from the start
  const [up, setUp] = useState(false);
  const has = last != null;
  useEffect(() => {
    if (!has || up) return undefined;
    const f = requestAnimationFrame(() => setUp(true));
    return () => cancelAnimationFrame(f);
  }, [has, up]);
  // one after the other the first time only
  const [swept, setSwept] = useState(false);
  useEffect(() => {
    if (!up) return undefined;
    const t = setTimeout(() => setSwept(true), 1500);
    return () => clearTimeout(t);
  }, [up]);
  const said = has ? last.toFixed(digits) + (unit || "") : "–";
  return html`<div class=${cx("mh-gauge", w.bad(id) && "bad", cls)} ...${on} ...${tip(help)}>
    <span class="mh-g-name">${label}</span>
    <svg class="mh-dial" viewBox="0 0 120 92" role="img" aria-label=${label + ": " + (has ? said : "no reading yet")}>
      <path d=${arc(-SPAN, SPAN)} class="mh-g-arc" />
      ${red ? html`<path d=${arc(angle(red, max), SPAN)} class="mh-g-red" />` : null}
      <path d=${TICKS} class="mh-g-ticks" />
      <text x="18" y="90" class="mh-g-end">0</text><text x="102" y="90" class="mh-g-end">${max}</text>
      <g class="mh-needle" style=${`transform:rotate(${up ? angle(last, max) : -SPAN}deg);transition-delay:${swept ? 0 : order * 60}ms`}>
        <path d=${`M${CX - 2.4} ${CY} L${CX} ${CY - 38} L${CX + 2.4} ${CY} Z`} /></g>
      <circle cx=${CX} cy=${CY} r="4.5" class="mh-g-hub" />
      <text x=${CX} y="82" class="mh-g-val">${said}</text>
    </svg>
    <${Line} label=${label} pts=${pts} now=${now} top=${max} />
  </div>`;
}

// PAD-2474: which rows slide in: the ones that came since the last look at the same list. Not the rows a page opens
// with, a filter brings back or Go on catches up on (`same` says which list this is), nor a burst: a wall of rows
// sliding at once is noise. A row keeps its class while it is shown, so the slide is not cut short by the next look.
const BURST = 8;
function useArrivals(newest, same) {
  const r = useRef({ same: null, newest: 0, slid: new Set() }).current;
  if (r.same !== same || newest < r.newest) { r.same = same; r.slid.clear(); }
  else if (newest > r.newest) {
    for (const n of r.slid) if (n < newest - 400) r.slid.delete(n);
    if (newest - r.newest <= BURST) for (let n = r.newest + 1; n <= newest; n++) r.slid.add(n);
  }
  r.newest = newest;
  return (n) => r.slid.has(n);
}
const lastN = (rows) => (rows.length ? rows[rows.length - 1].n : 0);

function Events({ h, paused }) {
  const [kinds, setKinds] = useState({ switch: true, coil: true, lamp: false, mark: true, board: true });
  const [name, setName] = useState("");
  const [find, setFind] = useState("");
  const evs = h.events || [];
  // the other makers send switches and game marks only
  const kindsHere = KINDS.filter(([k]) => !h.maker || k === "switch" || k === "mark");
  const names = useMemo(() => [...new Set(evs.filter((e) => e.name).map((e) => e.name))].sort(), [evs.length && evs[evs.length - 1].t]);
  const f = find.trim().toLowerCase();
  const shown = evs.filter((e) => kinds[e.k] !== false && (!name || e.name === name)
    && (!f || (e.name + " " + e.what).toLowerCase().includes(f))).slice(-150).reverse();
  const came = useArrivals(lastN(evs), [h.title, paused, name, f, ...KINDS.map(([k]) => kinds[k] !== false)].join("|"));
  return html`<${Card} cls="mh-card mh-events" title="What happens, live">
    <div class="row wrap mh-tools">
      ${kindsHere.map(([k, label, help]) => html`<button type="button" key=${k} class=${cx("mh-chip", kinds[k] !== false && "on")}
        aria-pressed=${kinds[k] !== false} ...${tip({ head: label, lines: [help, "Click to show or hide them."] })}
        onClick=${() => setKinds({ ...kinds, [k]: kinds[k] === false })}>${label}</button>`)}
    </div>
    <div class="row wrap mh-tools">
      <${Select} sm value=${name} onChange=${setName} title=${h.maker ? "Show one switch or mode only" : "Show one switch, coil or mode only"}
        options=${[{ value: "", label: "Every name" }, ...names.map((n) => ({ value: n, label: n }))]} />
      <input type="search" class="mh-find" placeholder="Search" value=${find} onInput=${(e) => setFind(e.target.value)}
        aria-label="Search what happens" />
      ${paused ? html`<span class="mh-paused">Paused</span>` : null}
    </div>
    <div class="mh-list" role="log" aria-live="off">
      ${shown.length ? shown.map((e) => html`<div class=${cx("mh-ev", "k-" + e.k, came(e.n) && "came")} key=${e.n}>
          <span class="mono muted">${clock(e.t)}</span><span class="mh-k">${e.k === "lamp" ? "out" : e.k}</span>
          <span class="mh-n">${e.name}</span><span class="muted">${e.what}</span></div>`)
        : html`<p class="muted small">${!h.maker ? "Nothing yet. Press a switch or start a game and it shows here."
          : !has(h, "trace") ? "This machine does not send its switches one by one. How often each one closed is in the Switches list."
          : h.has.pad === false ? NO_MODES : "Nothing yet. Start a game, and its switches show here."}</p>`}
    </div>
  <//>`;
}

function ModeLog({ h, paused }) {
  const lines = (h.log || []).slice(-150).reverse();
  const came = useArrivals(lastN(h.log || []), h.title + "|" + paused);
  return html`<${Card} cls="mh-card mh-log" title="Mode log">
    <span class="small muted">What the custom modes wrote, on the same clock as the list beside it.</span>
    <div class="mh-list">
      ${lines.length ? lines.map((l) => html`<div class=${cx("mh-ev", came(l.n) && "came")} key=${l.n}><span class="mono muted">${clock(l.t)}</span>
        <span class="mono mh-logtext">${l.text}</span></div>`)
        : html`<p class="muted small">${h.maker ? "No mode log on this machine. It has one when PAD's modes are on it."
          : "No mode log on this machine. It has one when its card has custom modes."}</p>`}
    </div>
  <//>`;
}

// what the numbers count from; the other makers' runtime writes them down once a minute, a game's switches aside
function countsNote(h, what) {
  if (what === "Hits" && h.counts_game) return "Hits count from the start of this game.";
  if (what === "Hits" && h.counts_last) return "Hits are the last game's.";
  if (h.maker) return `${what} count from when the game program started, and are updated once a minute.`;
  return h.counts_game ? `${what} count from the start of this game.` : `${what} count from when the machine started.`;
}
function Switches({ h, pf }) {
  const sw = h.switches || [];
  const [hover, setHover] = useState(null);
  const by = {};
  sw.forEach((s) => { by[s.node + "/" + s.bit] = s; });
  const named = sw.filter((s) => s.name || s.hits).sort(recent);
  return html`<${Card} cls="mh-card mh-switches" title="Switches">
    <span class="small muted">${countsNote(h, "Hits")} ${!h.maker || h.counts_game ? "A switch that is closed now is lit."
      : has(h, "trace") ? "What is closed now shows while a game is played." : ""}</span>
    <div class="mh-sw-body">
      ${pf ? html`<div class="mh-pf" style=${`width:${pf.w}px;height:${pf.h}px`}>
        <img src=${pf.art} alt="The playfield" width=${pf.w} height=${pf.h} />
        ${Object.entries(pf.at).map(([k, [x, y]]) => {
          const s = by[k] || {};
          const hot = hotRow(s);
          return html`<span key=${k} class=${cx("mh-dot", s.closed && "on", hot && "hot", hover === k && "hl")}
            style=${`left:${x}px;top:${y}px`} ...${tip({ head: s.name || k, lines: [
              s.closed ? "Closed now." : "Open now.", `${s.hits || 0} hits. Last change ${ago(s.ago)}.`] })}></span>`;
        })}
      </div>` : null}
      <div class="mh-table-wrap"><table class="mh-table">
        <thead><tr><th>Switch</th><th>Now</th><th>Hits</th><th>Last change</th></tr></thead>
        <tbody>${named.map((s) => html`<tr key=${s.node + "/" + s.bit} onMouseEnter=${() => setHover(s.node + "/" + s.bit)}
            onMouseLeave=${() => setHover(null)} class=${cx(hotRow(s) && "hot")}>
          <td>${s.name || `Board ${s.node}, input ${s.bit}`}</td>
          <td>${s.closed == null ? "–" : s.closed ? html`<b>closed</b>` : "open"}</td>
          <td class="num">${s.hits}</td><td class="muted">${ago(s.ago)}</td></tr>`)}</tbody>
      </table></div>
    </div>
  <//>`;
}

function Coils({ h }) {
  const coils = (h.coils || []).filter((c) => c.name || c.fires).sort(recent);
  return html`<${Card} cls="mh-card" title="Coils">
    <span class="small muted">${has(h, "coils") ? countsNote(h, "Fires")
      : "No coil counts yet. They come once a minute, and some games don't send any."}</span>
    <div class="mh-table-wrap"><table class="mh-table">
      <thead><tr><th>Coil</th><th>Fires</th><th>Last fire</th></tr></thead>
      <tbody>${coils.map((c) => html`<tr key=${c.node + "/" + c.idx} class=${cx(hotRow(c) && "hot")}>
        <td>${c.name || `Board ${c.node}, driver ${c.idx}`}</td><td class="num">${c.fires}</td>
        <td class="muted">${ago(c.ago)}</td></tr>`)}</tbody>
    </table></div>
  <//>`;
}

function Board({ b, w }) {
  const { cls, on } = useLook(w, "board" + b.node);
  const bad = boardBad(b);
  return html`<div class=${cx("mh-board", bad ? "bad" : "ok", cls)} ...${on} ...${tip({ head: "Board " + b.node, lines: [
      !b.answering ? "Not answering the game." : b.failing ? "Its last answer was wrong or never came." : "Answering the game.",
      b.faults ? `${b.faults} faults reported since the game started.` : "No faults reported.", bad ? PULSES : ""].filter(Boolean) })}>
    <b>Board ${b.node}</b><span>${!b.answering ? "not answering" : b.failing ? "failing" : "answering"}</span>
    <span class=${b.faults ? "err-ink" : "muted"}>${b.faults ? b.faults + " faults" : "no faults"}</span></div>`;
}

function Boards({ h, w }) {
  const boards = h.boards || [];
  return html`<${Card} cls="mh-card" title="Node boards">
    ${boards.length ? html`<div class="mh-boards">${boards.map((b) => html`<${Board} key=${b.node} b=${b} w=${w} />`)}</div>`
      : html`<p class="muted small">No board has been heard from yet.</p>`}
    <span class="small muted">Voltages are not shown: the boards do not report them to the game.</span>
  <//>`;
}

function Readings({ h, w }) {
  const s = h.series || {};
  const now = h.now || Date.now() / 1000;
  const dials = [
    { id: "cpu", label: "Processor", unit: "%", max: 100, lines: ["How busy the machine's processor is, of all its cores."] },
    { id: "mem", label: "Memory in use", unit: "%", max: 100,
      lines: [h.mem_avail_mb != null ? `${h.mem_avail_mb} MB free now.` : "How much of the machine's memory is taken."] },
    { id: "load", label: "Load", digits: 1, max: scaleFor(s.load, [1, 2, 4, 8, 16, 32, 64]),
      lines: ["How many programs were waiting for the processor, on average over a minute."] },
    // these two come only from some machines: last, so the others keep their place when they do
    (s.temp || []).length ? { id: "temp", label: "Temperature", unit: " °C", max: 110, red: HOT,
      lines: ["The processor's temperature.", `The red part starts at ${HOT} °C.`, w.bad("temp") ? "It is too hot now. " + PULSES : ""].filter(Boolean) } : null,
    (s.tick || []).length ? { id: "tick", label: "Tick time", unit: " ms", digits: 2, max: scaleFor(s.tick, [1, 2, 5, 10, 20, 50, 100, 200, 500]),
      lines: ["How long the custom modes take each time the game runs them, on average."] } : null,
  ].filter(Boolean);
  return html`<${Card} cls="mh-card" title="Readings">
    <div class="mh-gauges">${dials.map((d, i) => html`<${Gauge} key=${d.id} w=${w} ...${d} order=${i} pts=${s[d.id]} now=${now}
      help=${{ head: d.label, lines: d.lines }} />`)}</div>
    <span class="small muted">The line under each dial is its last 10 minutes.</span>
  <//>`;
}

function Modes({ h }) {
  const now = h.now || Date.now() / 1000;
  return html`<${Card} cls="mh-card" title="Custom modes, the last 10 minutes">
    ${(h.modes || []).length ? html`<div class="mh-sparks">${h.modes.map((m) => html`<${Spark} key=${m.name} label=${m.name} unit="%" pts=${m.series} now=${now}
        help=${{ head: m.name, lines: ["How much of one core this mode used, over the last 10 seconds.",
          m.max_ms != null ? `Its longest run took ${m.max_ms} ms.` : ""] }} />`)}</div>`
      : html`<span class="small muted">${h.has_runtime ? "No custom mode is running." : "Tick time and the cost of each mode show when the card has custom modes."}</span>`}
  <//>`;
}

function statusText(h, note) {
  if (note) return note;
  if (!h) return "Starting…";
  if (h.state === "failed") return h.note || "Couldn't follow it.";
  if (h.state === "ended") return "The stream ended. Pick it again to follow it afresh.";
  if (h.state === "connecting") return "Connecting… The game has to be running.";
  if (h.maker && h.has.pad === false) return `Live: ${h.title || "the machine"}. ${NO_MODES}`;
  if (h.maker && h.has.running === false) return "Live, but the game program is not running.";
  const lost = h.lost ? ` ${h.lost} events were dropped while the computer was busy.` : "";
  return `Live: ${h.title || "the game"}.${lost}`;
}

// inline: in My machines' slide-out (Simon, 2026-12-13) - no page of its own, no Escape or close of its own, and it
// follows the slide-out's machine
export function MachineHealth({ n, inline }) {
  const [paused, setPaused] = useState(null);
  const live = n.health;
  // before the first reading: another maker's page starts without the cards only a Stern fills
  const h = paused || live || (n.maker && n.maker !== "stern" ? { maker: n.maker, has: { boards: false, modes: false, coils: false } } : {});
  useEffect(() => {
    if (inline) return undefined;
    const onKey = (e) => {
      if (e.key !== "Escape" || e.defaultPrevented) return;
      if (document.querySelector(".scrim, body > div > .menu")) return;
      e.preventDefault();
      call("network.close_health");
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);
  const state = live ? live.state : "";
  const w = watcherOf(n);
  const temp = lastOf((h.series || {}).temp);
  w.see([...(h.boards || []).map((b) => ({ key: "board" + b.node, bad: boardBad(b) })),
    ...(temp == null ? [] : [{ key: "temp", bad: isHot(temp, w.bad("temp"), HOT) ? "hot" : "" }])]);
  return html`<div class=${cx("mh-wrap", inline && "mh-inline")} role=${inline ? "region" : "dialog"} aria-label="Machine health">
    <div class="mh-sheet">
      <div class="row mh-hd">
        ${inline ? null : html`<h2>Machine health</h2>
        <${Select} value=${n.health_target || ""} title="Which game to follow"
          options=${(n.health_choices || []).map((c) => ({ value: c.id, label: c.label }))}
          onChange=${(v) => { setPaused(null); call("network.open_health", v); }} />`}
        <span class=${cx("mh-state", state === "live" ? "ok" : state === "failed" || state === "ended" ? "bad" : "")}
          role="status">${statusText(live, n.health_note)}</span>
        <span class="grow"></span>
        <${Button} disabled=${!live} onClick=${() => setPaused(paused ? null : live)}>${paused ? "Go on" : "Pause"}<//>
        ${inline ? null : html`<${Button} kind="ghost" icon="x" title="Close (Esc). The machine stops sending." label="Close"
          onClick=${() => call("network.close_health")} />`}
      </div>
      <p class="small muted mh-intro">${h.maker ? "Watch the machine's switches and coils as the game plays, and how busy the machine is."
        : "Watch the machine's switches, coils and boards as the game plays."} Nothing on the machine is changed, and it sends only while this page is open.</p>
      <div class=${cx("mh-grid", h.maker && "mh-few")} key=${(n.health_target || "") + "|" + (n.address || "")}>
        <${Readings} h=${h} w=${w} />
        ${has(h, "boards") ? html`<${Boards} h=${h} w=${w} />` : null}
        <${Events} h=${h} paused=${!!paused} />
        ${h.maker ? null : html`<${ModeLog} h=${h} paused=${!!paused} />`}
        <${Switches} h=${h} pf=${n.health_pf} />
        <${Coils} h=${h} />
        ${h.maker ? html`<${ModeLog} h=${h} paused=${!!paused} />` : null}
        ${has(h, "modes") ? html`<${Modes} h=${h} />` : null}
      </div>
    </div>
  </div>`;
}

// the card on the Network tab that opens the page
export function HealthCard({ n }) {
  const stern = !n.maker || n.maker === "stern";
  return html`<${Card} cls="net-opt" title="Machine health">
    <p class="net-does">${stern ? "Watch your machine's switches, coils and boards live as the game plays, with its processor, memory and temperature."
      : "Watch your machine's switches and coils as the game plays, with its processor and memory."} Handy for finding a switch
      that doesn't register. It only watches: nothing on the machine is changed.</p>
    <div class="row"><${Button} kind="primary" cls="net-health-open" disabled=${n.running}
      onClick=${() => call("network.open_health")}>Open Machine health<//></div>
    <span class="small muted">${stern ? "It needs remote access on the machine's card. It can also follow a game on the emulator."
      : "It needs remote access on the machine. The switches and coils also need PAD's modes on it."} The machine sends only
      while the page is open, and stops by itself after 30 minutes.</span>
    ${stern || n.check_offered ? html`<div class="lbl">Check this machine</div>
    <p class="net-does">Looks over the games your machine recorded, its crashes and its ${stern ? "health numbers" : "free space"}, and lists
      what most likely went wrong, worst first. Each finding says whether it is PAD's software, the game or the
      machine itself, such as a switch that stopped working.</p>
    <div class="row">
      <${Button} cls="net-check-open" disabled=${n.running} onClick=${() => call("network.open_check")}>Check this machine<//>
      <${Button} cls="net-check-zip" disabled=${n.running} onClick=${() => call("network.check_zip")}>Check a logs zip…<//>
    </div>` : null}
  <//>`;
}

// PAD-1791: the Machine health page (core/machine_health.py, NetworkTab.open_health). While it is open, the
// machine (or an emulator rig's game) streams what its flight recorder sees and a few numbers; closing it stops
// the stream. David: "Machine health page: live switches, coils, boards and numbers".
import { html, useState, useEffect, useMemo, useRef, Card, Button, Select, call, cx, tip } from "../core/ui.js";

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

// a small chart of the last 10 minutes
function Spark({ label, pts, unit, now, help, max }) {
  const W = 220, H = 46;
  const last = pts && pts.length ? pts[pts.length - 1][1] : null;
  const top = max || Math.max(1, ...(pts || []).map((p) => p[1])) * 1.1;
  const x = (t) => W - ((now - t) / 600) * W;
  const y = (v) => H - 2 - (v / top) * (H - 4);
  const line = (pts || []).map((p) => `${x(p[0]).toFixed(1)},${y(p[1]).toFixed(1)}`).join(" ");
  return html`<div class="mh-spark" ...${tip(help)}>
    <div class="mh-spark-hd"><span>${label}</span><b>${last == null ? "–" : last + (unit || "")}</b></div>
    <svg viewBox=${`0 0 ${W} ${H}`} preserveAspectRatio="none" role="img" aria-label=${label + ", the last 10 minutes"}>
      <line x1="0" x2=${W} y1=${H - 1} y2=${H - 1} class="mh-axis" />
      ${line ? html`<polyline points=${line} class="mh-line" />` : null}
    </svg>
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
  const names = useMemo(() => [...new Set(evs.filter((e) => e.name).map((e) => e.name))].sort(), [evs.length && evs[evs.length - 1].t]);
  const f = find.trim().toLowerCase();
  const shown = evs.filter((e) => kinds[e.k] !== false && (!name || e.name === name)
    && (!f || (e.name + " " + e.what).toLowerCase().includes(f))).slice(-150).reverse();
  const came = useArrivals(lastN(evs), [h.title, paused, name, f, ...KINDS.map(([k]) => kinds[k] !== false)].join("|"));
  return html`<${Card} cls="mh-card mh-events" title="What happens, live">
    <div class="row wrap mh-tools">
      ${KINDS.map(([k, label, help]) => html`<button type="button" key=${k} class=${cx("mh-chip", kinds[k] !== false && "on")}
        aria-pressed=${kinds[k] !== false} ...${tip({ head: label, lines: [help, "Click to show or hide them."] })}
        onClick=${() => setKinds({ ...kinds, [k]: kinds[k] === false })}>${label}</button>`)}
    </div>
    <div class="row wrap mh-tools">
      <${Select} sm value=${name} onChange=${setName} title="Show one switch, coil or mode only"
        options=${[{ value: "", label: "Every name" }, ...names.map((n) => ({ value: n, label: n }))]} />
      <input type="search" class="mh-find" placeholder="Search" value=${find} onInput=${(e) => setFind(e.target.value)}
        aria-label="Search what happens" />
      ${paused ? html`<span class="mh-paused">Paused</span>` : null}
    </div>
    <div class="mh-list" role="log" aria-live="off">
      ${shown.length ? shown.map((e) => html`<div class=${cx("mh-ev", "k-" + e.k, came(e.n) && "came")} key=${e.n}>
          <span class="mono muted">${clock(e.t)}</span><span class="mh-k">${e.k === "lamp" ? "out" : e.k}</span>
          <span class="mh-n">${e.name}</span><span class="muted">${e.what}</span></div>`)
        : html`<p class="muted small">Nothing yet. Press a switch or start a game and it shows here.</p>`}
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
        : html`<p class="muted small">No mode log on this machine. It has one when its card has custom modes.</p>`}
    </div>
  <//>`;
}

function Switches({ h, pf }) {
  const sw = h.switches || [];
  const [hover, setHover] = useState(null);
  const by = {};
  sw.forEach((s) => { by[s.node + "/" + s.bit] = s; });
  const named = sw.filter((s) => s.name || s.hits).sort(recent);
  return html`<${Card} cls="mh-card mh-switches" title="Switches">
    <span class="small muted">${h.counts_game ? "Hits count from the start of this game." : "Hits count from when the machine started."} A switch that is closed now is lit.</span>
    <div class="mh-sw-body">
      ${pf ? html`<div class="mh-pf" style=${`width:${pf.w}px;height:${pf.h}px`}>
        <img src=${pf.art} alt="The playfield" width=${pf.w} height=${pf.h} />
        ${Object.entries(pf.at).map(([k, [x, y]]) => {
          const s = by[k] || {};
          const hot = s.ago != null && s.ago < 1.5;
          return html`<span key=${k} class=${cx("mh-dot", s.closed && "on", hot && "hot", hover === k && "hl")}
            style=${`left:${x}px;top:${y}px`} ...${tip({ head: s.name || k, lines: [
              s.closed ? "Closed now." : "Open now.", `${s.hits || 0} hits. Last change ${ago(s.ago)}.`] })}></span>`;
        })}
      </div>` : null}
      <div class="mh-table-wrap"><table class="mh-table">
        <thead><tr><th>Switch</th><th>Now</th><th>Hits</th><th>Last change</th></tr></thead>
        <tbody>${named.map((s) => html`<tr key=${s.node + "/" + s.bit} onMouseEnter=${() => setHover(s.node + "/" + s.bit)}
            onMouseLeave=${() => setHover(null)} class=${cx(s.ago != null && s.ago < 1.5 && "hot")}>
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
    <span class="small muted">${h.counts_game ? "Fires count from the start of this game." : "Fires count from when the machine started."}</span>
    <div class="mh-table-wrap"><table class="mh-table">
      <thead><tr><th>Coil</th><th>Fires</th><th>Last fire</th></tr></thead>
      <tbody>${coils.map((c) => html`<tr key=${c.node + "/" + c.idx} class=${cx(c.ago != null && c.ago < 1.5 && "hot")}>
        <td>${c.name || `Board ${c.node}, driver ${c.idx}`}</td><td class="num">${c.fires}</td>
        <td class="muted">${ago(c.ago)}</td></tr>`)}</tbody>
    </table></div>
  <//>`;
}

function Boards({ h }) {
  const boards = h.boards || [];
  return html`<${Card} cls="mh-card" title="Node boards">
    ${boards.length ? html`<div class="mh-boards">${boards.map((b) => html`<div key=${b.node}
        class=${cx("mh-board", b.answering ? "ok" : "bad")} ...${tip({ head: "Board " + b.node, lines: [
          b.answering ? "Answering the game." : "Not answering the game.",
          b.faults ? `${b.faults} faults reported since the game started.` : "No faults reported."] })}>
        <b>Board ${b.node}</b><span>${b.answering ? "answering" : "not answering"}</span>
        <span class=${b.faults ? "err-ink" : "muted"}>${b.faults ? b.faults + " faults" : "no faults"}</span></div>`)}</div>`
      : html`<p class="muted small">No board has been heard from yet.</p>`}
    <span class="small muted">Voltages are not shown: the boards do not report them to the game.</span>
  <//>`;
}

function Numbers({ h }) {
  const s = h.series || {};
  const now = h.now || Date.now() / 1000;
  return html`<${Card} cls="mh-card" title="Numbers, the last 10 minutes">
    <div class="mh-sparks">
      <${Spark} label="Processor" unit="%" pts=${s.cpu} now=${now} max=${100}
        help=${{ head: "Processor", lines: ["How busy the machine's processor is, of all its cores."] }} />
      <${Spark} label="Memory in use" unit="%" pts=${s.mem} now=${now} max=${100}
        help=${{ head: "Memory in use", lines: [h.mem_avail_mb != null ? `${h.mem_avail_mb} MB free now.` : "How much of the machine's memory is taken."] }} />
      ${(s.temp || []).length ? html`<${Spark} label="Temperature" unit=" °C" pts=${s.temp} now=${now}
        help=${{ head: "Temperature", lines: ["The processor's temperature."] }} />` : null}
      ${(s.tick || []).length ? html`<${Spark} label="Tick time" unit=" ms" pts=${s.tick} now=${now}
        help=${{ head: "Tick time", lines: ["How long the custom modes take each time the game runs them, on average."] }} />` : null}
      <${Spark} label="Load" pts=${s.load} now=${now}
        help=${{ head: "Load", lines: ["How many programs were waiting for the processor, on average over a minute."] }} />
    </div>
    ${(h.modes || []).length ? html`<div class="lbl">Custom modes</div>
      <div class="mh-sparks">${h.modes.map((m) => html`<${Spark} key=${m.name} label=${m.name} unit="%" pts=${m.series} now=${now}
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
  const lost = h.lost ? ` ${h.lost} events were dropped while the computer was busy.` : "";
  return `Live: ${h.title || "the game"}.${lost}`;
}

// inline: in My machines' slide-out (Simon, 2026-12-13) - no page of its own, no Escape or close of its own, and it
// follows the slide-out's machine
export function MachineHealth({ n, inline }) {
  const [paused, setPaused] = useState(null);
  const live = n.health;
  const h = paused || live || {};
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
      <p class="small muted mh-intro">Watch the machine's switches, coils and boards as the game plays. Nothing on the machine is changed, and it sends only while this page is open.</p>
      <div class="mh-grid">
        <${Events} h=${h} paused=${!!paused} />
        <${ModeLog} h=${h} paused=${!!paused} />
        <${Switches} h=${h} pf=${n.health_pf} />
        <div class="mh-side"><${Coils} h=${h} /><${Boards} h=${h} /></div>
        <${Numbers} h=${h} />
      </div>
    </div>
  </div>`;
}

// the card on the Network tab that opens the page
export function HealthCard({ n }) {
  return html`<${Card} cls="net-opt" title="Machine health">
    <p class="net-does">Watch your machine's switches, coils and boards live as the game plays, with its processor,
      memory and temperature. Handy for finding a switch that doesn't register. It only watches: nothing on the
      machine is changed.</p>
    <div class="row"><${Button} kind="primary" cls="net-health-open" disabled=${n.running}
      onClick=${() => call("network.open_health")}>Open Machine health<//></div>
    <span class="small muted">It needs remote access on the machine's card. It can also follow a game on the
      emulator. The machine sends only while the page is open, and stops by itself after 30 minutes.</span>
    <div class="lbl">Check this machine</div>
    <p class="net-does">Looks over the games your machine recorded, its crashes and its health numbers, and lists
      what most likely went wrong, worst first. Each finding says whether it is PAD's software, the game or the
      machine itself, such as a switch that stopped working.</p>
    <div class="row">
      <${Button} cls="net-check-open" disabled=${n.running} onClick=${() => call("network.open_check")}>Check this machine<//>
      <${Button} cls="net-check-zip" disabled=${n.running} onClick=${() => call("network.check_zip")}>Check a logs zip…<//>
    </div>
  <//>`;
}

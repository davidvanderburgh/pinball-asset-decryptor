// PAD-1792: a recorded machine game as a timeline (core/game_timeline.py, NetworkTab.timeline_*). Opened from
// the Network tab's Game history (this computer's copy), from a logs zip made on any computer, or from a mode's
// page in the mode maker. Every lane is on one clock: ms from the game's start.
import { html, useState, useEffect, useMemo, useRef, Card, Button, Select, call, cx, Twist, tip } from "../core/ui.js";

const CONTEXT_MS = 2000;            // a clicked event's surroundings, either side
const NAME_ROWS = 40;               // an opened lane shows at most this many names, the busiest first
const STEPS = [1, 2, 5, 10, 20, 50, 100, 200, 500, 1000, 2000, 5000, 10000, 15000, 30000, 60000, 120000, 300000, 600000];

export function clock(ms) {
  const neg = ms < 0;
  ms = Math.abs(Math.round(ms));
  const m = Math.floor(ms / 60000), s = Math.floor(ms / 1000) % 60, r = ms % 1000;
  return `${neg ? "-" : ""}${m}:${String(s).padStart(2, "0")}.${String(r).padStart(3, "0")}`;
}
function axisLabel(ms, step) {
  const c = clock(ms);
  if (step >= 1000) return c.slice(0, -4);
  if (step >= 100) return c.slice(0, -2);
  return c;
}
function span(ms) {
  if (ms >= 60000) return `${Math.round(ms / 6000) / 10} min`;
  if (ms >= 1000) return `${Math.round(ms / 100) / 10} s`;
  return `${Math.round(ms)} ms`;
}

function Summary({ p }) {
  const s = p.summary || {};
  const len = `${Math.floor(s.seconds / 60)} min ${s.seconds % 60} s`;
  const modes = s.modes || [];
  const never = s.never_hit || [];
  return html`<div class="tl-sum">
    <div class="tl-sum-item"><span>Length</span><b>${len}${s.finished ? "" : " (no game over)"}</b></div>
    <div class="tl-sum-item"><span>${s.players === 1 ? "Score" : "Scores"}</span>
      <b>${(s.scores || []).map((v) => v.toLocaleString()).join("  ") || "–"}</b></div>
    <div class="tl-sum-item"><span>Balls ended</span><b>${s.balls}</b></div>
    <div class="tl-sum-item tl-sum-wide"><span>Our modes played</span>
      <b>${modes.length ? modes.map((m) => m.starts > 1 ? `${m.name} ×${m.starts}` : m.name).join(", ") : "none"}</b>
      ${(s.refused || []).length ? html`<em>Refused: ${s.refused.join(", ")}</em>` : null}</div>
    <div class="tl-sum-item tl-sum-wide" ...${tip(never.length ? { head: "Switches never hit in this game",
      lines: never.slice(0, 60).concat(never.length > 60 ? [`and ${never.length - 60} more`] : []) } : "")}>
      <span>Switches never hit</span>
      <b>${s.switches ? `${never.length} of ${s.switches}` : "not known"}</b></div>
    <div class=${cx("tl-sum-item tl-sum-wide", (s.crashes || []).length && "bad")}><span>Crashes</span>
      <b>${(s.crashes || []).length ? s.crashes.join(" ") : "none"}</b>
      ${s.faults ? html`<em>${s.faults} board fault${s.faults === 1 ? "" : "s"}</em>` : null}</div>
  </div>`;
}

// the rows: a lane each, or (opened) a row per name in it
function useRows(p, open) {
  return useMemo(() => {
    if (!p) return [];
    const ev = p.events;
    const byLane = {};
    ev.forEach((e, i) => { (byLane[e[1]] = byLane[e[1]] || []).push(i); });
    const rows = [];
    for (const L of p.lanes) {
      const idx = byLane[L.id];
      if (!idx) continue;
      rows.push({ lane: L.id, label: L.label, help: L.help, idx, head: true, names: new Set(idx.map((i) => ev[i][2])).size });
      if (open[L.id] && L.id !== "health") {
        const by = new Map();
        for (const i of idx) { const n = ev[i][2]; if (!by.has(n)) by.set(n, []); by.get(n).push(i); }
        [...by.entries()].sort((a, b) => b[1].length - a[1].length).slice(0, NAME_ROWS)
          .forEach(([n, list]) => rows.push({ lane: L.id, label: n, idx: list, head: false }));
      }
    }
    return rows;
  }, [p, open]);
}

function Lanes({ p, rows, view, setView, sel, onPick, hits }) {
  const box = useRef(null);
  const [w, setW] = useState(1200);
  const drag = useRef(null);
  useEffect(() => {
    const el = box.current;
    if (!el) return;
    const ro = new ResizeObserver(() => setW(Math.max(400, el.clientWidth - 170)));
    ro.observe(el);
    return () => ro.disconnect();
  }, []);
  const [lo, hi] = view;
  const x = (t) => ((t - lo) / (hi - lo)) * w;
  const ev = p.events;
  const ROW = 22, HEAD = 26;
  const H = HEAD + rows.length * ROW + 4;
  let step = STEPS.find((s) => (hi - lo) / s <= Math.max(4, w / 110)) || STEPS[STEPS.length - 1];
  const ticks = [];
  for (let t = Math.ceil(lo / step) * step; t <= hi; t += step) ticks.push(t);
  const zoomAt = (fx, f) => {
    const at = lo + fx * (hi - lo);
    let nlo = at - (at - lo) * f, nhi = at + (hi - at) * f;
    if (nhi - nlo < 20) return;
    const full = p.hi - p.lo;
    if (nhi - nlo > full) { nlo = p.lo; nhi = p.hi; }
    setView([nlo, nhi]);
  };
  const fxOf = (e) => {
    const r = e.currentTarget.getBoundingClientRect();
    return Math.min(1, Math.max(0, (e.clientX - r.left) / r.width));
  };
  const onWheel = (e) => { e.preventDefault(); zoomAt(fxOf(e), e.deltaY > 0 ? 1.25 : 0.8); };
  const onDown = (e) => { drag.current = { x: e.clientX, lo, hi, moved: false }; e.currentTarget.setPointerCapture(e.pointerId); };
  const onMove = (e) => {
    const d = drag.current;
    if (!d) return;
    const dx = e.clientX - d.x;
    if (Math.abs(dx) > 3) d.moved = true;
    if (!d.moved) return;
    const r = e.currentTarget.getBoundingClientRect();
    const dt = (dx / r.width) * (d.hi - d.lo);
    setView([d.lo - dt, d.hi - dt]);
  };
  const onUp = (e) => {
    const d = drag.current;
    drag.current = null;
    if (!d || d.moved) return;
    // a click: the nearest event on that row, within 8 pixels
    const r = e.currentTarget.getBoundingClientRect();
    const px = ((e.clientX - r.left) / r.width) * w;
    const ri = Math.floor(((e.clientY - r.top) / r.height * H - HEAD) / ROW);
    const row = rows[ri];
    if (!row) return;
    let best = -1, bd = 9;
    for (const i of row.idx) {
      const dd = Math.abs(x(ev[i][0]) - px);
      if (dd < bd) { bd = dd; best = i; }
    }
    if (best >= 0) onPick(best, false);
  };
  return html`<div class="tl-lanes" ref=${box}>
    <div class="tl-names" style=${{ paddingTop: HEAD + "px" }}>
      ${rows.map((r) => html`<div class=${cx("tl-name", r.head ? "tl-head" : "tl-sub", "tl-k-" + r.lane)}
        style=${{ height: ROW + "px" }} ...${tip(r.head ? r.help : "")}>
        ${r.head && r.lane !== "health" && r.names > 1 ? html`<button class="tl-open" aria-label=${"Show each of " + r.label}
          onClick=${() => r.toggle && r.toggle()}><${Twist} open=${r.isOpen} /></button>` : html`<span class="tl-open-gap"></span>`}
        <span class="tl-label">${r.label}</span>${r.head ? html`<span class="tl-count">${r.idx.length}</span>` : null}</div>`)}
    </div>
    <svg class="tl-svg" width=${w} height=${H} viewBox=${`0 0 ${w} ${H}`} role="img"
      aria-label=${`The game from ${clock(lo)} to ${clock(hi)}`}
      onWheel=${onWheel} onPointerDown=${onDown} onPointerMove=${onMove} onPointerUp=${onUp}>
      ${ticks.map((t) => html`<g key=${"t" + t}><line x1=${x(t)} x2=${x(t)} y1=${HEAD - 6} y2=${H} class="tl-grid" />
        <text x=${x(t) + 3} y=${12} class="tl-tick">${axisLabel(t, step)}</text></g>`)}
      ${0 >= lo && 0 <= hi ? html`<line x1=${x(0)} x2=${x(0)} y1=${HEAD - 8} y2=${H} class="tl-edge" />` : null}
      ${p.end_ms != null && p.end_ms >= lo && p.end_ms <= hi
        ? html`<line x1=${x(p.end_ms)} x2=${x(p.end_ms)} y1=${HEAD - 8} y2=${H} class="tl-edge" />` : null}
      ${rows.map((r, ri) => html`<${Row} key=${r.lane + ":" + r.label + ":" + r.head} r=${r} y=${HEAD + ri * ROW}
        h=${ROW} ev=${ev} lo=${lo} hi=${hi} w=${w} x=${x} sel=${sel} hits=${hits} />`)}
    </svg>
  </div>`;
}

function Row({ r, y, h, ev, lo, hi, w, x, sel, hits }) {
  const vis = r.idx.filter((i) => ev[i][0] >= lo && ev[i][0] <= hi);
  const mid = y + h / 2;
  const cls = "tl-k-" + r.lane;
  const parts = [html`<line x1="0" x2=${w} y1=${y + h} y2=${y + h} class="tl-rowline" />`];
  if (r.lane === "health") {
    const pts = vis.filter((i) => ev[i][4] != null).map((i) => `${x(ev[i][0]).toFixed(1)},${(y + h - 2 - (ev[i][4] / 100) * (h - 4)).toFixed(1)}`);
    if (pts.length > 1) parts.push(html`<polyline points=${pts.join(" ")} class="tl-cpu" />`);
  }
  if (vis.length > w / 3) {
    // too many to tell apart: how many fall in each 3-pixel column
    const bins = new Map();
    for (const i of vis) { const b = Math.floor(x(ev[i][0]) / 3); bins.set(b, (bins.get(b) || 0) + 1); }
    const top = Math.max(...bins.values());
    for (const [b, n] of bins) parts.push(html`<rect x=${b * 3} y=${y + 3} width="3" height=${h - 6}
      class=${cx("tl-mark", cls)} style=${{ opacity: 0.25 + 0.75 * (n / top) }} />`);
  } else {
    let lastLabel = -1e9;
    for (const i of vis) {
      const e = ev[i], px = x(e[0]);
      const on = i === sel, hit = hits && hits.has(i);
      const big = r.lane === "mark" || r.lane === "crash" || (r.lane === "mode" && /^(started|stopped|start refused)/.test(e[3]));
      parts.push(html`<rect x=${px - (big ? 1.5 : 1)} y=${y + (big ? 2 : 5)} width=${big ? 3 : 2} height=${h - (big ? 4 : 10)}
        class=${cx("tl-mark", cls, on && "tl-sel", hit && "tl-hit")} />`);
      if (big && r.head && px - lastLabel > 90) {
        parts.push(html`<text x=${px + 4} y=${mid + 4} class="tl-evlabel">${r.lane === "mode" ? e[2] + " " + e[3].split(" ")[0] : e[3].slice(0, 28)}</text>`);
        lastLabel = px;
      }
    }
  }
  return html`<g>${parts}</g>`;
}

function Context({ p, sel, onPick }) {
  const [detail, setDetail] = useState("");
  const e = p.events[sel];
  useEffect(() => {
    setDetail("");
    if (p.has_detail.includes(sel)) call("network.timeline_detail", sel).then((d) => setDetail(d || ""));
  }, [sel, p]);
  if (!e) return null;
  const near = [];
  p.events.forEach((f, i) => { if (Math.abs(f[0] - e[0]) <= CONTEXT_MS) near.push(i); });
  return html`<${Card} cls="tl-card" title=${`${clock(e[0])}  ${e[2]}: ${e[3]}`}>
    <div class="small muted">Everything 2 seconds either side. Click a line to go to it.</div>
    <div class="tl-list">${near.slice(0, 400).map((i) => { const f = p.events[i]; return html`
      <div key=${i} class=${cx("tl-line", i === sel && "tl-line-sel")} onClick=${() => onPick(i, true)}>
        <span class="tl-at">${f[0] === e[0] ? clock(f[0]) : (f[0] > e[0] ? "+" : "−") + span(Math.abs(f[0] - e[0]))}</span>
        <span class=${cx("tl-dot", "tl-k-" + f[1])}></span><b>${f[2]}</b> ${f[3]}</div>`; })}</div>
    ${detail ? html`<pre class="tl-detail">${detail}</pre>` : null}
  <//>`;
}

export function GameTimeline({ n }) {
  const tl = n.tl || {};
  const p = tl.page;
  const [view, setView] = useState([0, 1]);
  const [open, setOpen] = useState({});
  const [sel, setSel] = useState(-1);
  const [find, setFind] = useState("");
  const [said, setSaid] = useState("");
  useEffect(() => {
    if (!p) return;
    setView([p.lo, p.hi]);
    setSel(-1);
    setSaid("");
    setOpen({});
    if (tl.focus) setFind(tl.focus);
  }, [p && p.key, p && p.origin]);
  useEffect(() => {
    const onKey = (e) => {
      if (e.key !== "Escape" || e.defaultPrevented) return;
      if (document.querySelector(".scrim, body > div > .menu")) return;
      e.preventDefault();
      call("network.timeline_close");
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);
  const base = useRows(p, open);
  const rows = base.map((r) => r.head ? { ...r, isOpen: !!open[r.lane], toggle: () => setOpen({ ...open, [r.lane]: !open[r.lane] }) } : r);
  const f = find.trim().toLowerCase();
  const hits = useMemo(() => {
    if (!p || !f) return null;
    const s = new Set();
    p.events.forEach((e, i) => { if ((e[2] + " " + e[3]).toLowerCase().includes(f)) s.add(i); });
    return s;
  }, [p, f]);
  useEffect(() => {
    // opened on a mode (a mode's page in the mode maker): its first start
    if (!p || !tl.focus) return;
    const want = tl.focus.toLowerCase();
    const i = p.events.findIndex((e) => e[1] === "mode" && e[2].toLowerCase() === want && e[3].startsWith("started"));
    if (i >= 0) pick(i, true);
  }, [p && p.key]);
  function pick(i, centre) {
    setSel(i);
    if (!centre || !p) return;
    const t = p.events[i][0];
    const [lo, hi] = view;
    if (t >= lo && t <= hi && hi - lo <= 60000) return;
    const half = Math.min(Math.max((hi - lo) / 2, 1000), 10000);
    setView([t - half, t + half]);
  }
  function jump(test, dir = 1) {
    if (!p) return;
    const from = sel >= 0 ? p.events[sel][0] : dir > 0 ? view[0] - 1 : view[1] + 1;
    const ev = p.events;
    if (dir > 0) {
      for (let i = 0; i < ev.length; i++) if (ev[i][0] > from && test(ev[i], i)) return pick(i, true);
    } else {
      for (let i = ev.length - 1; i >= 0; i--) if (ev[i][0] < from && test(ev[i], i)) return pick(i, true);
    }
    setSaid("None further on.");
  }
  const zoom = (fct) => {
    const [lo, hi] = view, c = sel >= 0 && p.events[sel][0] >= lo && p.events[sel][0] <= hi ? p.events[sel][0] : (lo + hi) / 2;
    let nlo = c - (c - lo) * fct, nhi = c + (hi - c) * fct;
    if (nhi - nlo < 20) return;
    if (nhi - nlo > p.hi - p.lo) { nlo = p.lo; nhi = p.hi; }
    setView([nlo, nhi]);
  };
  const copy = () => {
    const lanes = rows.filter((r) => r.head).map((r) => r.lane);
    call("network.timeline_copy", Math.floor(view[0]), Math.ceil(view[1]), lanes, find).then((t) => {
      const lines = t ? t.split("\n").length - 4 : 0;
      setSaid(t ? `Copied ${lines} line${lines === 1 ? "" : "s"}, ready to paste.` : "Nothing to copy.");
    });
  };
  const empty = p ? p.lanes.filter((L) => !rows.some((r) => r.lane === L.id)).map((L) => L.label.toLowerCase()) : [];
  return html`<div class="mh-wrap tl-wrap" role="dialog" aria-label="Game timeline">
    <div class="mh-sheet">
      <div class="row mh-hd">
        <h2>Game timeline</h2>
        ${(tl.games || []).length > 1 ? html`<${Select} value=${tl.sel || ""} title="Which game"
          options=${tl.games.map((g) => ({ value: g.key, label: g.label }))}
          onChange=${(v) => call("network.timeline_pick", v)} />` : null}
        <span class="mh-state" role="status">${tl.busy ? (tl.why || "Making the timeline…") : p
          ? `${p.title || "A game"}${p.started_text ? ", started " + p.started_text : ""}. From ${p.origin}.` : tl.why || ""}</span>
        <span class="grow"></span>
        <${Button} disabled=${!p} onClick=${() => call("network.timeline_replay")}
          title="Opens the Emulate tab with this game ready to play back, switch for switch, on the emulator.">Replay this on the emulator<//>
        <${Button} onClick=${() => call("network.timeline_open_zip")}>Open a logs zip…<//>
        <${Button} kind="ghost" icon="x" title="Close (Esc)" label="Close" onClick=${() => call("network.timeline_close")} />
      </div>
      ${p ? html`
        <${Summary} p=${p} />
        ${(p.notes || []).map((t) => html`<p class="small muted tl-note">${t}</p>`)}
        <div class="row tl-tools">
          <${Button} size="sm" onClick=${() => setView([p.lo, p.hi])} title="Show the whole game">Whole game<//>
          <${Button} size="sm" onClick=${() => zoom(0.5)} title="Zoom in. The mouse wheel zooms too.">Zoom in<//>
          <${Button} size="sm" onClick=${() => zoom(2)}>Zoom out<//>
          <span class="small muted">${span(view[1] - view[0])} shown. Drag to move along.</span>
          <span class="grow"></span>
          <input class="tl-find" type="search" placeholder="Find a switch, coil or mode" value=${find}
            onInput=${(e) => { setFind(e.target.value); setSaid(""); }}
            onKeyDown=${(e) => { if (e.key === "Enter") jump((ev, i) => hits && hits.has(i), e.shiftKey ? -1 : 1); }} />
          <${Button} size="sm" disabled=${!hits || !hits.size} onClick=${() => jump((ev, i) => hits.has(i), -1)} title="The one before">◀<//>
          <${Button} size="sm" disabled=${!hits || !hits.size} onClick=${() => jump((ev, i) => hits.has(i), 1)} title="The next one">▶<//>
          ${hits ? html`<span class="small muted">${hits.size} found</span>` : null}
        </div>
        <div class="row tl-tools">
          <span class="small">Next:</span>
          <${Button} size="sm" onClick=${() => jump((e) => e[1] === "mode" && e[3].startsWith("started"))}>Mode start<//>
          <${Button} size="sm" onClick=${() => jump((e) => e[1] === "mark" && / ended /.test(e[3]))}>Ball end<//>
          <${Button} size="sm" onClick=${() => jump((e) => e[1] === "crash")}>Crash<//>
          <span class="grow"></span>
          <${Button} size="sm" onClick=${copy}
            title="Copies what is shown, as text, ready to paste into a ticket or a message.">Copy what's shown<//>
          ${said ? html`<span class="small" role="status">${said}</span>` : null}
        </div>
        <${Lanes} p=${p} rows=${rows} view=${view} setView=${setView} sel=${sel} onPick=${pick} hits=${hits} />
        ${empty.length ? html`<p class="small muted tl-note">Nothing recorded: ${empty.join(", ")}.</p>` : null}
        ${sel >= 0 ? html`<${Context} p=${p} sel=${sel} onPick=${pick} />`
          : html`<p class="small muted tl-note">Click an event to see what happened 2 seconds either side of it.</p>`}
      ` : null}
    </div>
  </div>`;
}

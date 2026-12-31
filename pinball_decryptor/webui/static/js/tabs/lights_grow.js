// PAD-2731: a light show grows out of its song. Make it from the song, and Write with AI, put the finished show in the
// page at once; this shows it being made. The song's wave is drawn over the timeline in dots, the beats and the loud parts
// heard light up along it, then each step drops onto its lane in the song's order and the cabinet lights in its color.
//
// The listening itself is over in a fraction of a second, so the motion has its own pace: DOWN_BY ms at most from the end
// of the listening to the last step down. Any press ends it. It only ever covers what the page already has: the show is
// the server's from the start, and nothing here is saved. Server half: webui/tabs/lights.py (`grow`).

import { html, useEffect, useRef, useState } from "../core/ui.js";
import { still } from "../core/motion.js";
import { CabinetDrawing } from "./lights_shared.js";
import { compileStep, cxMix, showColours } from "./cabfx.js";

export const SWEEP = 600;                              // the wave drawn from left to right, at least
export const BEATS = 500;                              // the beats and loud parts, along it
export const LAND = 1600;                              // the first step's drop to the last one's, at most
export const DROP = 240;                               // one step's drop
export const DOWN_BY = SWEEP + BEATS + LAND + DROP;

// ------------------------------------------------------------------ the order they land in (no page needed: tests)
// Every lane's steps by their place in the song: [{ k: the lane, i, at, ms }]
export function order(show, lanes) {
  const out = [];
  lanes.forEach((k) => {
    let at = 0;
    ((show && show[k]) || []).forEach((st, i) => { const ms = Number(st.ms) || 0; out.push({ k, i, at, ms }); at += ms; });
  });
  return out.map((x, n) => [x, n]).sort((a, b) => a[0].at - b[0].at || a[1] - b[1]).map(([x]) => x);
}

// When each starts its drop (`wait`, ms), by its place in the song; `span`: the last one's
export function landing(steps) {
  const last = steps.length ? steps[steps.length - 1].at : 0;
  const span = last ? Math.min(LAND, 500 + 90 * steps.length) : 0;
  return { span, last, steps: steps.map((x) => ({ ...x, wait: last ? Math.round(span * x.at / last) : 0 })) };
}

// The newest step down on each lane `x` ms into the landing: { lane: { i, since } }
export function landed(steps, x) {
  const got = {};
  for (const st of steps) {
    const since = x - st.wait - DROP * 0.7;             // it touches the lane a little before it has settled
    if (since >= 0) got[st.k] = { i: st.i, since };
  }
  return got;
}

// Which times to mark on a wave of `cols` dots: every beat, or every bar (or second, fourth ... bar) where beats would touch
export function marks(g, total, cols) {
  const apart = (l) => (l.length > 1 ? ((l[l.length - 1] - l[0]) / (l.length - 1)) * cols / total : cols);
  if (apart(g.beats || []) >= 3) return g.beats || [];
  let l = g.bars || [];
  while (l.length > 1 && apart(l) < 3) l = l.filter((_x, i) => i % 2 === 0);
  return l;
}

// Where a run is at `now`: listen (the wave), beats, land, or over
export function stageOf(run, now) {
  if (run.beats === null || now < run.beats) return "listen";
  if (run.land === null || now < run.land) return "beats";
  return now < run.land + run.span + DROP ? "land" : "over";
}

// The times a run is waiting for, as the server's word comes in
export function hear(run, g, now, song) {
  if (g.state !== "listen" && run.beats === null) run.beats = song ? Math.max(run.t0 + SWEEP, now) : now;
  if (g.state === "done" && run.land === null) run.land = Math.max(run.beats + (g.beats.length || g.bars.length ? BEATS : 0), now);
}

// ------------------------------------------------------------------ the page's half
let seen = "";                                         // the last one played or passed over: each plays once
const keyOf = (g) => `${g.project}|${g.id}`;

// null: nothing grows. Else { show: the steps to have on the timeline }, and while it moves run, stage and drops
// ({ lane: [ms] }). `busy`: Write with AI is open over the page, so it waits; `away`: something else is on the page.
export function useGrow({ g, si, shows, project, lanes, show, song, busy, away }) {
  const run = useRef(null), last = useRef(null), first = useRef(true), [, redraw] = useState(0);
  const now = performance.now();
  if (first.current && project) {
    first.current = false;
    if (g && g.state === "done") seen = keyOf(g);       // made while the page was not there
  }
  if (run.current && (!g || run.current.key !== keyOf(g) || away || g.i !== si || project !== g.project)) run.current = null;
  let waits = false;
  if (!run.current && g && seen !== keyOf(g)) {
    if (still() || away || g.project !== project) seen = keyOf(g);
    else if (busy || g.i >= shows.length) waits = true;
    else if (g.i !== si) seen = keyOf(g);
    else {
      seen = keyOf(g);
      const old = last.current && last.current.si === si ? last.current.show : null;
      run.current = { key: keyOf(g), t0: now, beats: null, land: null, span: 0, down: null, late: 0, skip: false, old, g };
    }
  }
  const r = run.current;
  if (r) {
    r.g = g;
    hear(r, g, now, song);
    if (r.skip && g.state === "done") run.current = null;
  }
  let stage = run.current ? stageOf(r, now) : "";
  if (stage === "land" || stage === "over") {
    if (!r.down) { r.down = landing(order(shows[si], lanes)); r.span = r.down.span; r.late = now - r.land; }
    stage = stageOf(r, now);
    if (stage === "over") run.current = null;
  }
  const on = !!run.current;
  if (!on && !waits) last.current = { si, show };       // what a run that starts next covers

  useEffect(() => {                                     // on to the next stage
    if (!on) return undefined;
    const next = stage === "listen" ? r.beats : stage === "beats" ? r.land : r.land + r.span + DROP;
    if (next === null) return undefined;                // the server's word brings it on
    const id = setTimeout(() => redraw((n) => n + 1), Math.max(0, next - performance.now()) + 1);
    return () => clearTimeout(id);
  }, [on, stage, r && r.beats, r && r.land, r && r.span, r && r.key]);
  useEffect(() => {                                     // any press ends it, and still does what it does
    if (!on) return undefined;
    const end = (e) => {
      if (e.type === "keydown" && ["Shift", "Control", "Alt", "Meta"].includes(e.key)) return;
      if (run.current) { run.current.skip = true; redraw((n) => n + 1); }
    };
    addEventListener("pointerdown", end, true);
    addEventListener("keydown", end, true);
    return () => { removeEventListener("pointerdown", end, true); removeEventListener("keydown", end, true); };
  }, [on, r && r.key]);

  if (waits) return last.current && last.current.show && last.current.si === si ? { show: last.current.show } : null;
  if (!on) return null;
  if (stage !== "land") {                               // a new show: its lanes, with nothing on them yet
    const blank = { ...shows[si], ...Object.fromEntries(lanes.filter((k) => shows[si][k]).map((k) => [k, []])) };
    return { run: r, stage, show: r.old || blank };
  }
  const drops = {};
  for (const x of r.down.steps) (drops[x.k] = drops[x.k] || [])[x.i] = x.wait - r.late;
  return { run: r, stage, show: shows[si], drops };
}

// Something drawn again each frame while it is there
function useFrame(draw) {
  const fn = useRef(draw);
  fn.current = draw;
  useEffect(() => {
    let id = 0;
    const frame = () => { fn.current(performance.now()); id = requestAnimationFrame(frame); };
    frame();
    return () => cancelAnimationFrame(id);
  }, []);
}

// The song's wave on a dot-matrix display, over the page's own wave, which it fades back into
export function GrowWave({ run, peaks, total }) {
  const ref = useRef(null);
  useFrame((now) => {
    const cv = ref.current, ctx = cv && cv.getContext("2d");
    if (!ctx) return;
    const scale = (window.devicePixelRatio || 1) * (Number(document.documentElement.style.zoom) || 1);
    const W = Math.round(cv.clientWidth * scale), H = Math.round(cv.clientHeight * scale);
    if (!W || !H) return;
    if (cv.width !== W || cv.height !== H) { cv.width = W; cv.height = H; }
    const p = Math.max(2, Math.round(3 * scale)), cols = Math.floor(W / p), rows = Math.floor(H / p);
    const ox = Math.floor((W - cols * p) / 2), oy = Math.floor((H - rows * p) / 2);
    const css = getComputedStyle(cv), ink = (n) => css.getPropertyValue(n);
    const { t0, beats, land, span, g } = run, last = run.down ? run.down.last : 0;
    const drawn = Math.min(1, (now - t0) / SWEEP) * cols;                        // the wave, so far
    const heard = beats === null ? -1 : ((now - beats) / BEATS) * cols;          // the beats, so far
    const down = land === null || now < land ? -1 : (span ? Math.min(1, (now - land) / span) : 1) * (last / total) * cols;
    const scan = beats === null && drawn >= cols ? (((now - t0 - SWEEP) / 1200) % 1) * cols : -99;   // still listening
    const beat = new Set(marks(g, total, cols).map((ms) => Math.round((ms / total) * cols)));
    const loud = (x) => (g.loud || []).find(([a, b]) => x >= (a / total) * cols && x < (b / total) * cols);
    const mid = (rows - 1) / 2, lit = { off: [], glow: [], wave: [], loud: [], beat: [], hot: [] };
    for (let x = 0; x < cols; x++) {
      let v = 0;                                        // the loudest of the wave in this column
      if (peaks && peaks.length) {
        const to = Math.max(Math.floor((x / cols) * peaks.length) + 1, Math.floor(((x + 1) / cols) * peaks.length));
        for (let i = Math.floor((x / cols) * peaks.length); i < to; i++) v = Math.max(v, peaks[i] / 255);
      }
      const high = x < drawn ? Math.max(0.5, v * (rows / 2)) : 0;
      const on = x <= heard, part = on && loud(x), mark = on && beat.has(x);
      const flash = (x > heard - 5 && on && heard < cols + 5) || (down >= 0 && x <= down && x > down - 2) || Math.abs(x - scan) < 2
        || (x > drawn - 2 && x < drawn && drawn < cols);
      const start = part && part[2] && x - (part[0] / total) * cols < 2;         // a drop
      for (let y = 0; y < rows; y++) {
        const wave = high && Math.abs(y - mid) <= high, edge = mark && (y < 2 || y >= rows - 2);
        const to = wave || edge ? (flash || start ? "hot" : mark ? "beat" : part ? "loud" : "wave") : start ? "loud" : part ? "glow" : "off";      // a loud part glows from top to bottom
        lit[to].push(x, y);
      }
    }
    ctx.globalAlpha = 1;
    ctx.fillStyle = ink("--dmd-back");
    ctx.fillRect(0, 0, W, H);
    for (const k of Object.keys(lit)) {
      ctx.fillStyle = ink(`--dmd-${k}`);
      for (let i = 0; i < lit[k].length; i += 2) ctx.fillRect(ox + lit[k][i] * p, oy + lit[k][i + 1] * p, p - 1, p - 1);
    }
    cv.style.opacity = land === null ? 1 : String(Math.max(0, Math.min(1, 1 - (now - land - span) / DROP)));
  });
  return html`<canvas ref=${ref} class="xl-grow-wave" aria-hidden="true"></canvas>`;
}

// The cabinet, dark till the steps land: each lane in the color of its newest one
export function GrowCabinet({ lights, show, lanes, run, game, label }) {
  const [now, setNow] = useState(() => performance.now()), was = useRef("");
  useFrame((t) => {                                     // drawn again only when a step lands or its flash fades
    const got = run.down ? landed(run.down.steps, t - run.land) : {};
    const key = JSON.stringify(Object.keys(got).map((k) => [k, got[k].i, Math.min(9, Math.floor(got[k].since / 20))]));
    if (key !== was.current) { was.current = key; setNow(t); }
  });
  const got = run.down ? landed(run.down.steps, now - run.land) : {};
  const solid = (a) => ({ ...compileStep({ fx: "solid", ms: 1000 }), a });
  const at = lanes.map((k, n) => {
    if (!(show && show[k])) return n < 2 ? [] : null;
    if (run.down && !show[k].length) return [];         // the game's own lights
    const st = got[k] && show[k][got[k].i];
    if (!st) return [solid(0)];
    const c = compileStep(st);
    if (st.fx === "game" || st.fx === "rec") return [{ ...c, ms: 1000, blend: 0, rate: c.rate + Math.floor(c.ms / 2) }];
    return [solid(cxMix(c.a || c.b, 0xffffff, Math.max(0, Math.round(170 * (1 - got[k].since / 160)))))];
  });
  return html`<${CabinetDrawing} lights=${lights} cols=${showColours(lights, at, false, 0, game)} label=${label}
    tipOf=${(k) => ({ head: lights[k].name, lines: [] })} />`;
}

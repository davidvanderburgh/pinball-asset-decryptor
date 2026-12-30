// Modes: the games the bot played, drawn on the title's playfield picture (PAD-2613).
//
// On Spike 2 the paths are the ones the ball really rolled: the emulator's helper sends each with its shot (tools/spike2_emu/
// modebot.py), in the pixels of the title's picture. The other emulators make the shots' switches and roll no ball: there
// field.aimed is set, each path goes from the flipper to the shot (core/shot_ways.py), and the page says so (PAD-2679).
// field.art "" = nobody has a picture of this playfield: an outline with field.marks, the places of its shots. A game whose
// shots have no known place keeps the report as it is without this file.

import { html, useEffect, useMemo, useRef, useState, Button, Chip, cx, call } from "../core/ui.js";
import { still } from "../core/motion.js";

const AIMED = "This emulator doesn't roll the ball, so each line goes from the flipper to the shot.";
const SHOT_MS = 500, GAME_MS = 12000, LAST_MS = 900;
const clock = (s) => `${Math.floor(Math.round(s) / 60)}:${String(Math.round(s) % 60).padStart(2, "0")}`;

// What became of a shot: its class on the picture, its chip in the list
export function fate(s) {
  if (s.how === "drain") return ["lost", "err", "Lost the ball"];
  if (!s.made) return ["miss", "", "Missed"];
  return s.counted ? ["ok", "ok", "Counted"] : ["dud", "warn", "Did not count"];
}

export function shotLine(s) {
  return s.made && s.made !== s.aim ? `Aimed at ${s.aim}, hit ${s.made}` : s.aim;
}

const TO_THE_END = { drain: "the ball was lost", time: "time ran out", gave_up: "the bot gave up" };
const times = (n) => (n === 1 ? "once" : `${n} times`);

// The game in a sentence: what finished it, or what it got no further than
export function gameWords(g) {
  if (g.finisher != null) {
    const s = g.steps[g.finisher], n = g.finisher + 1;
    return n === 1 ? `${s.made} finished the mode with the first shot.` : `${s.made} finished the mode with shot ${n}, after ${clock(g.secs)}.`;
  }
  const k = g.stuck, end = TO_THE_END[g.how] || "the mode ended";
  if (!k) return "";
  if (k.why === "never") return `The ball made ${k.shot} ${times(k.times)}, but the mode never counted it.`;
  if (k.why === "again") return `The ball made ${k.shot} ${times(k.times)} more, but nothing counted any more.`;
  if (k.why === "last") return `${k.shot} was the last shot that counted. Then ${end}.`;
  return `The bot aimed at ${k.shot} ${times(k.times)} and did not make it before ${end}.`;
}

export const pathOf = (pts) => pts.map((p, i) => `${i ? "L" : "M"}${p[0]} ${p[1]}`).join("");

// Where a shot is: as the helper says, else the highest point its ball got to
export function placeOf(field, name, step) {
  if (field.at[name]) return field.at[name];
  const pts = (step && step.path) || [];
  return pts.length ? pts.reduce((a, p) => (p[1] < a[1] ? p : a)) : null;
}

// The picture for the job on the page, asked for once its helper has said where its shots go
export function useBotField(b) {
  const [field, setField] = useState(null);
  useEffect(() => {
    let live = true;
    if (!b.drawn) { setField(null); return undefined; }
    call("modes.bot_field").then((f) => { if (live) setField(f || null); });
    return () => { live = false; };
  }, [b.drawn, b.slug]);
  return field;
}

function Way({ s, state, ms }) {
  if (s.path.length < 2) return null;
  const d = pathOf(s.path), t = { animationDuration: `${ms}ms` };
  return html`<g class=${cx("bf-way", `bf-${fate(s)[0]}`, state)}>
    <path class="bf-edge" d=${d} pathLength="1" style=${t} /><path class="bf-line" d=${d} pathLength="1" style=${t} />
    ${state === "now" ? html`<path class="bf-ball" d=${d} pathLength="1" style=${t} />` : null}
  </g>`;
}

function Mark({ field, at, kind, label }) {
  if (!at) return null;
  const [x, y] = at, size = field.w / 21, wide = label.length * size * 0.56 + size;
  const cxAt = Math.max(wide / 2 + 3, Math.min(field.w - wide / 2 - 3, x));
  const ty = y > size * 3.4 ? y - size * 2.2 : y + size * 2.2;
  return html`<g class=${cx("bf-mark", kind)}>
    <circle class="bf-ring" cx=${x} cy=${y} r=${size * 0.9} /><circle class="bf-spot" cx=${x} cy=${y} r=${size * 0.9} />
    <rect x=${cxAt - wide / 2} y=${ty - size * 0.85} width=${wide} height=${size * 1.7} rx=${size * 0.4} />
    <text x=${cxAt} y=${ty} font-size=${size} text-anchor="middle" dominant-baseline="central">${label}</text>
  </g>`;
}

function Picture({ field, g, at, ms, pick, playing }) {
  const last = g.finisher != null ? g.steps[g.finisher] : null, k = g.stuck;
  const over = !playing && pick == null;
  const one = pick != null ? g.steps[pick] : null;
  const state = (i) => {
    if (pick != null) return i === pick ? "one" : "away";
    if (playing) return i === at ? "now" : "old";
    if (i === g.finisher) return "end";
    return "old";
  };
  const drawn = g.steps.map((s, i) => [s, i]).filter(([, i]) => !playing || pick != null || i <= at);
  if (pick != null) drawn.push(drawn.splice(pick, 1)[0]);                     // on top of the others
  return html`<svg class="bf-svg" viewBox=${`0 0 ${field.w} ${field.h}`} role="img" aria-label=${`Game ${g.n} on the playfield. ${gameWords(g)}`}>
    ${field.art ? html`<image class="pf-art" href=${field.art} width=${field.w} height=${field.h} preserveAspectRatio="none" />`
      : html`<rect class="pf-outline" x="3" y="3" width=${field.w - 6} height=${field.h - 6} rx=${field.w * 0.16} />
        ${(field.marks || []).map(([x, y], i) => html`<circle key=${i} class="bf-place" cx=${x} cy=${y} r=${field.w / 90} />`)}`}
    ${drawn.map(([s, i]) => html`<${Way} key=${i} s=${s} state=${state(i)} ms=${ms(i)} />`)}
    ${one && (one.made || field.at[one.aim]) ? html`<${Mark} field=${field} at=${placeOf(field, one.made || one.aim, one)} kind="one" label=${one.made || one.aim} />` : null}
    ${over && last ? html`<${Mark} field=${field} at=${placeOf(field, last.made, last)} kind="done" label="Finished here" />` : null}
    ${over && k ? html`<${Mark} field=${field} at=${placeOf(field, k.shot)} kind="stuck" label=${k.why === "last" ? "Got this far" : "Stuck here"} />` : null}
  </svg>`;
}

function Game({ field, g, head }) {
  const n = g.steps.length;
  const [at, setAt] = useState(still() ? n : 0);          // the shot being drawn; n: all of them are
  const [run, setRun] = useState(0);
  const [kept, setKept] = useState(null), [over, setOver] = useState(null);
  const list = useRef(null);
  const flown = useMemo(() => g.steps.filter((s) => s.path.length > 1).length, [g]);
  const each = Math.min(SHOT_MS, GAME_MS / (flown || 1));
  const ms = (i) => (g.steps[i].path.length < 2 ? 60 : i === g.finisher ? Math.max(each, LAST_MS) : each);
  const playing = at < n;
  useEffect(() => {
    if (at >= n) return undefined;
    const t = setTimeout(() => setAt(at + 1), ms(at));
    return () => clearTimeout(t);
  }, [at, run, g]);
  useEffect(() => {                                       // the list follows, without moving the dialog
    const el = list.current, row = el && el.children[Math.min(at, n - 1)];
    if (row && (playing || at === n)) el.scrollTop = Math.max(0, row.offsetTop - el.offsetTop - el.clientHeight / 2);
  }, [at]);
  const again = () => { setKept(null); setOver(null); setAt(still() ? n : 0); setRun(run + 1); };
  const pick = over != null ? over : kept;
  const words = gameWords(g);
  return html`<div class="bf-game">
    <${Picture} field=${field} g=${g} at=${at} ms=${ms} pick=${pick} playing=${playing} />
    <div class="bf-side">
      ${head(html`<${Button} size="sm" icon="play" disabled=${!n} onClick=${again}>Play again<//>`)}
      ${words ? html`<div class=${cx("bf-words", g.finisher != null ? "ok" : "err")}>${words}</div>` : null}
      ${n ? html`<ol class="bf-list" ref=${list} onMouseLeave=${() => setOver(null)}>${g.steps.map((s, i) => {
        const [, chip, says] = fate(s);
        return html`<li key=${i}><button type="button" aria-pressed=${kept === i ? "true" : "false"}
            class=${cx("bf-row", playing && i === at && "now", kept === i && "on", playing && i > at && "next")}
            onMouseEnter=${() => { if (!playing) setOver(i); }} onClick=${() => { setAt(n); setOver(null); setKept(kept === i ? null : i); }}>
          <span class="bf-n">${i + 1}</span><span class="bf-name">${shotLine(s)}</span><${Chip} kind=${chip} dot>${says}<//></button></li>`;
      })}</ol>
      <div class="small dim">Pick a shot to see only its path.${field.aimed ? html` <span>${AIMED}</span>` : null}</div>` : html`<div class="dim">The bot took no shot in this game.</div>`}
    </div>
  </div>`;
}

// One game at a time: the newest while the bot plays, then the best one, until somebody picks another
export function BotGames({ field, r, busy, want }) {
  const [own, setOwn] = useState(null);
  const [g, setG] = useState(null);
  useEffect(() => { if (want) setOwn(want.n); }, [want]);
  const ns = r.rows.map((p) => p.n);
  const n = own != null && ns.includes(own) ? own : busy ? ns[ns.length - 1] : r.best;
  useEffect(() => {
    let live = true;
    if (n) call("modes.bot_game", n).then((x) => { if (live && x) setG(x); });
    return () => { live = false; };
  }, [n]);
  if (!g) return null;
  const i = ns.indexOf(n);
  const head = (again) => html`<div class="bf-head"><b>${`Game ${g.n} of ${ns.length}: ${g.words}`}</b>
    <div class="row wrap bf-nav"><${Button} size="sm" disabled=${i <= 0} onClick=${() => setOwn(ns[i - 1])}>Previous<//>
      <${Button} size="sm" disabled=${i < 0 || i >= ns.length - 1} onClick=${() => setOwn(ns[i + 1])}>Next<//>${again}</div></div>`;
  return html`<${Game} key=${g.n} field=${field} g=${g} head=${head} />`;
}

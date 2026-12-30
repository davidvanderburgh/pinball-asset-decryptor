// Modes: the Light shows view of a blocks mode (PAD-646). David: "a way to create light-shows from scratch in a
// beautiful and elegant way ... pre-programmed presets with timing options and a way to preview it in the App ...
// multiple light shows throughout a mode".
//
// A mode keeps its own named shows (blocks.json `shows`: [{name, steps, repeat}], block_modes._norm_shows), and a
// Run the light show block runs one by name from any rule. This tab makes them: the mode's shows down the left
// (new from a ready-made one or blank, duplicate, rename, delete), the game's own playfield picture in the middle
// PLAYING the show picked - every placed insert painted by the same arithmetic the C runs on the machine
// (block_modes._SHOW_C fx_colour, mirrored below integer for integer, tests/test_pad646_light_shows.py proves the
// two agree) - and on the right the show's steps as a timeline (a bar per step, as wide as it is long, its two
// colors), the step picked with its pattern, time, colors, centre, pace, GI and blend-in, and the rules that run
// the show, with a way to add it to another.
//
// It is a tab over the one program (modes_blocks.js useModeProgram): an edit here is a step of the mode's one
// history and is saved to the same blocks.json; the Blocks tab's Run the light show block lists the shows made here.

import { html, useEffect, useRef, useState, Button, Field, Select, Note, tip, cx, openMenu, call } from "../core/ui.js";
import { loadPlayfield } from "./modes_playfield.js";
import { hatWords } from "./modes_views.js";
import { Level } from "./modes_blocks.js";
import { fxMix, fxColour, fxBlend, compileStep, showAt, monoColour, allOneColour, cvdRemap, css, i32 } from "../core/lightfx.js";

const TIP = {
  list: "The mode's own light shows: a Run the light show block runs one by name, from any rule.",
  newShow: "A new show for the mode: blank, or starting from one of the ready-made ones.",
  dup: "A copy of this show, to change.",
  del: "Take this show out of the mode. A rule that runs it is told so under Blocks.",
  name: "The show's name: what a Run the light show block picks. Renaming it renames it in every rule.",
  repeat: "How many times the show runs when a block runs it. Over and over: until the mode ends (the pass it is in finishes), or until another show runs.",
  play: "Play the show on the picture, as the machine will play it over the inserts.",
  stop: "Stop, back to the start.",
  loop: "Play it again when it ends.",
  scrub: "Where in the show the picture is: drag to any moment.",
  timeline: "The show's steps, one bar each, as wide as the step is long: press one to change it.",
  addStep: "A new step at the end of the show (a copy of the last).",
  fx: "The pattern this step paints over the inserts.",
  ms: "How long this step lasts, ms.",
  blend: "The step blends in from the one before over its first ms (0: it starts at once). The first step blends up from dark.",
  levelA: "How bright the pattern is, from 0 to 100 %. 0 is dark. This game's lights have one color each.",
  levelB: "How bright the rest of the inserts are, from 0 to 100 %. 0 is dark.",
  a: "Its first color: the ring, the band, the beam, the lit inserts.",
  b: "Its second color: the wake, the ground, the inserts the pattern is not on.",
  at: "Where the pattern centers: a place on the playfield, or a point of its own picked on the picture.",
  pick: "Press the picture where this step should center.",
  rate: "The pattern's pace, ms: how fast a strobe, a spin, a chase, ripples or a pulse move (0: its usual).",
  gi: "What the lights between the inserts (the GI strings) do during this step.",
  stepUp: "Move this step earlier", stepDown: "Move this step later", stepDup: "A copy of this step after it", stepDel: "Take this step out",
  runs: "The rules that run this show. Add it to another with Run it when…",
  runWhen: "Put a Run the light show block for this show at the end of a rule, or in a new one.",
  noArt: "The game's own playfield picture could not be read from the card, so the inserts are drawn on an outline.",
  legacy: "A Run the light show block with steps of its own, made in the Blocks tab before this page: bring it in here as one of the mode's shows, to preview and change.",
  real: "As the machine plays it: an RGB insert in the show's color; a single-color insert only gets brighter or dimmer and glows in its own color (Insert colors; white = not set).",
  rgb: "As if every insert were RGB: every insert in the show's color. The machine cannot show that on its single-color inserts.",
  cvdOff: "The colors as the game and the show set them.",
  red_green: "Red-green: the RGB inserts as a card with Color-blind insert colors (Play options) shows them on the red-green preset. One-color inserts keep their own color. The emulator's playfield window shows the same.",
  blue_yellow: "Blue-yellow: the RGB inserts as a card with Color-blind insert colors (Play options) shows them on the blue-yellow preset. One-color inserts keep their own color. The emulator's playfield window shows the same.",
  lens: "The game's single-color inserts: the show only sets how bright they are, and each glows in its own color. Give each its color here; the emulator's playfield window uses the same colors.",
  lensX: "Back to white (not set)",
};
const WORDS = { xy: "a point of its own" };
const SWATCHES = ["#ffffff", "#ffd000", "#ffb000", "#ff7800", "#ff3000", "#ff0000", "#ff40a0", "#a040ff", "#4000a0",
  "#0050ff", "#00a0ff", "#00e0ff", "#00c040", "#00ff60", "#000000"];
const TRACK_PX = 520;

// The show arithmetic is core/lightfx.js: the C's, line for line (block_modes._SHOW_C)
export { fxMix, fxColour, fxBlend, compileStep, showAt, monoColour, cvdRemap };

// ------------------------------------------------------------------ the program's shows
function walkBlocks(list, fn) {
  (list || []).forEach((b) => {
    if (!b) return;
    fn(b);
    if (b.op === "if") { walkBlocks(b.then, fn); walkBlocks(b.else, fn); }
  });
}
// the rules that run show `name`: [{si, words}]
function runsOf(prog, name, ch) {
  const out = [];
  (prog.scripts || []).forEach((sc, si) => walkBlocks(sc.do, (b) => {
    if (b.op === "show" && b.show === "mine" && b.name === name && !out.some((r) => r.si === si)) out.push({ si, words: hatWords(sc.hat, ch) });
  }));
  return out;
}
// the Run the light show blocks with steps of their own (the Blocks tab's way before this page): [{si, b}]
function legacyBlocks(prog) {
  const out = [];
  (prog.scripts || []).forEach((sc, si) => walkBlocks(sc.do, (b) => { if (b.op === "show" && b.show === "own") out.push({ si, b }); }));
  return out;
}
const secs = (ms) => (ms >= 1000 ? (ms / 1000).toFixed(ms % 1000 ? 1 : 0) + " s" : ms + " ms");
// the clock's room: its longest read over the show ("999 ms" or the show's length, then " / " and the length), so
// the playfield column keeps its width while the time counts (PAD-653: it grew and shrank with every read)
const clockWidth = (total) => `${Math.max(6, secs(total).length) + 3 + secs(total).length}ch`;
const lengthOf = (s) => (s.steps || []).reduce((a, x) => a + (Number(x.ms) || 0), 0);
// a name no other show has, of the letters a name may hold (block_modes.SHOW_NAME_RE)
const freeName = (shows, base) => {
  const taken = new Set(shows.map((s) => String(s.name || "").toLowerCase()));
  base = String(base || "").replace(/[^A-Za-z0-9 _'!-]/g, "").replace(/\s+/g, " ").trim().slice(0, 20) || "New show";
  let name = base, n = 2;
  while (taken.has(name.toLowerCase())) name = `${base} ${n++}`;
  return name.slice(0, 24);
};
const blankStep = () => ({ fx: "burst", ms: 800, a: "#ffffff", b: "#ffb000", at: "center", rate: 0, gi: "dark" });
const clone = (x) => JSON.parse(JSON.stringify(x));

// ------------------------------------------------------------------ the picture, playing the show
const fieldCache = {};
export function usePlayfield(slug, rpc) {
  const key = (rpc || "") + "|" + slug;
  const [pf, setPf] = useState(fieldCache[key] || null);
  useEffect(() => {
    let live = true;
    loadPlayfield(slug, false, rpc).then((r) => {
      // PAD-2574: a switch's place is no light
      if (r && r.why_lights) r = { ...r, inserts: r.inserts.filter((i) => !i.sw), why: r.why_lights };
      fieldCache[key] = r;
      if (live) setPf(r);
    });
    return () => { live = false; };
  }, [key]);
  return pf;
}

// the playfield picture with every insert on it in the color `colourOf(insert, k)` gives (0 dark); the Play options tab's
// lamp colors draw on it too (PAD-2609)
export function FieldPicture({ pf, svgRef, cls, label, onClick, colourOf, children }) {
  const ins = pf.inserts || [];
  const w = pf.w || Math.max(300, ...ins.map((i) => i.x + 24));
  const h = pf.h || Math.max(600, ...ins.map((i) => i.y + 40));
  return html`<svg ref=${svgRef} class=${cx("pf-svg ls-svg", !pf.art && "pf-none", cls)}
      viewBox=${`0 0 ${w} ${h}`} style=${{ aspectRatio: `${w} / ${h}` }} role="img" aria-label=${label} onClick=${onClick}>
    ${pf.art ? html`<image class="pf-art" href=${pf.art} x="0" y="0" width=${w} height=${h} />`
      : html`<rect class="pf-outline" x="3" y="3" width=${w - 6} height=${h - 6} rx="48" />`}
    ${ins.map((i, k) => {
      const c = colourOf(i, k);
      return html`<circle key=${i.name + i.x} class=${cx("ls-ins", c && "lit")} cx=${i.x} cy=${i.y} r="6"
        style=${c ? { fill: css(c), color: css(c) } : null} ...${tip({ head: i.name, lines: [i.shots.length ? "Shot: " + i.shots.join(", ") : "Not a shot's light"] })} />`;
    })}
    ${children}
  </svg>`;
}

function Preview({ pf, show, light, t, onPick, picking, centre, look, lens, marked, cvd }) {
  const ins = pf.inserts || [];
  const w = pf.w || Math.max(300, ...ins.map((i) => i.x + 24));
  const h = pf.h || Math.max(600, ...ins.map((i) => i.y + 40));
  const steps = (show.steps || []).map((s) => compileStep(s, light.place_xy || {}));
  const at = showAt(steps, show.repeat, t);
  const S = { seed: ((t * 7919) | 1) >>> 0 };
  const st = at.over ? null : steps[at.step];
  let gi = "keep";
  if (st) gi = st.gi === "flash" ? (i32(at.t / (st.rate || 100)) % 2 ? "dark" : "flash") : st.gi;
  const svgRef = useRef(null);
  const click = (e) => {
    if (!picking || !svgRef.current) return;
    const r = svgRef.current.getBoundingClientRect();
    onPick(Math.round((e.clientX - r.left) * w / r.width), Math.round((e.clientY - r.top) * h / r.height));
  };
  return html`<${FieldPicture} pf=${pf} svgRef=${svgRef} cls=${cx("ls-gi-" + gi, picking && "picking")}
      label="The playfield, playing the show" onClick=${click} colourOf=${(i, k) => {
      let c = st ? fxBlend(st, at.prev, i.x, i.y, k, at.t, S) : 0;
      if (c && !i.mono && cvd) c = cvdRemap(c, cvd);      // PAD-1589: the color-blind preset's colors
      if (c && i.mono && look !== "rgb") c = monoColour(c, (lens || {})[i.name] || i.own);
      return c;
    }}>
    ${marked ? ins.filter((i) => i.name === marked).map((i) => html`<circle key=${"m" + i.name + i.x} class="ls-mark" cx=${i.x} cy=${i.y} r="11" />`) : null}
    ${centre ? html`<g class="ls-centre" transform=${`translate(${centre[0]} ${centre[1]})`}>
      <circle r="11" /><line x1="-16" x2="16" y1="0" y2="0" /><line x1="0" x2="0" y1="-16" y2="16" /></g>` : null}
  <//>`;
}

// PAD-668: Real LEDs / All RGB, and the single-colour inserts' own colours - one table with the emulator's playfield
// window (insert_colours.py), so a color set here shows there too
function InsertLook({ look, setLook }) {
  return html`<div class="ls-look" role="group" aria-label="How the inserts show the colors">
    ${[["real", "Real LEDs"], ["rgb", "All RGB"]].map(([k, label]) => html`<button type="button" key=${k}
      class=${cx("ls-look-b", look === k && "on")} aria-pressed=${look === k} ...${tip(TIP[k])}
      onClick=${() => { if (look !== k) setLook(k); }}>${label}</button>`)}
  </div>`;
}

// PAD-1589: the color-blind preview: the RGB inserts in a preset's colors, as a card with Color-blind insert colors
// shows them; one table with the emulator's playfield window (insert_colours.py cvd_preview)
function CvdPreview({ cvd, setCvd }) {
  return html`<div class="ls-look" role="group" aria-label="Color-blind preview">
    <span class="small muted">Color-blind</span>
    ${[["", "Off", "cvdOff"], ["red_green", "Red-green", "red_green"], ["blue_yellow", "Blue-yellow", "blue_yellow"]].map(([k, label, t]) => html`<button type="button" key=${k || "off"}
      class=${cx("ls-look-b", cvd === k && "on")} aria-pressed=${cvd === k} ...${tip(TIP[t])}
      onClick=${() => { if (cvd !== k) setCvd(k); }}>${label}</button>`)}
  </div>`;
}

function InsertColours({ pf, lens, setColour, setMarked }) {
  const [open, setOpen] = useState(false);
  const names = [...new Set((pf.inserts || []).filter((i) => i.mono).map((i) => i.name))].sort();
  if (!names.length) return null;
  // PAD-1144: the colour a lamp's NAME says ("TOP GI-BLU (x10)") until the user sets one
  const own = {};
  for (const i of pf.inserts || []) if (i.mono && i.own) own[i.name] = i.own;
  const n = names.filter((x) => lens[x] || own[x]).length;
  return html`<div class="ls-lens">
    <button type="button" class="ls-lens-hd" aria-expanded=${open} ...${tip(TIP.lens)} onClick=${() => setOpen(!open)}>
      <span class=${cx("ls-caret", open && "open")}></span><span>Insert colors</span><span class="sp"></span>
      <span class="small muted">${n} of ${names.length} set</span></button>
    ${open ? html`<div class="ls-lens-list" onMouseLeave=${() => setMarked(null)}>
      ${names.map((name) => html`<div key=${name} class=${cx("ls-lens-row", (lens[name] || own[name]) && "set")} onMouseEnter=${() => setMarked(name)}>
        <input type="color" value=${lens[name] || own[name] || "#ffffff"} aria-label=${name + " color"}
          onChange=${(e) => setColour(name, e.target.value)} />
        <span class="ellip">${name}</span>
        <button type="button" class="ls-lens-x" style=${{ visibility: lens[name] ? "" : "hidden" }} ...${tip(TIP.lensX)}
          onClick=${() => setColour(name, null)}>×</button>
      </div>`)}
    </div>` : null}
  </div>`;
}

// Play / pause, stop, the loop tick and the scrubber: the show's clock in ms, run by the frames
function usePlayer(total, loop) {
  const [t, setT] = useState(0);
  const [playing, setPlaying] = useState(true);
  const ref = useRef({ t: 0, last: 0, raf: 0 });
  useEffect(() => {
    if (!playing || total <= 0) return undefined;
    ref.current.last = performance.now();
    const frame = (now) => {
      const st = ref.current;
      st.t += Math.min(100, now - st.last);
      st.last = now;
      if (st.t >= total) {
        if (loop) st.t = st.t % total; else { st.t = total; setT(total); setPlaying(false); return; }
      }
      setT(st.t);
      st.raf = requestAnimationFrame(frame);
    };
    ref.current.raf = requestAnimationFrame(frame);
    return () => cancelAnimationFrame(ref.current.raf);
  }, [playing, total, loop]);
  const seek = (ms) => { ref.current.t = Math.max(0, Math.min(total, ms)); setT(ref.current.t); };
  const play = () => { if (ref.current.t >= total) seek(0); setPlaying(true); };
  return { t, playing, seek, play, pause: () => setPlaying(false), stop: () => { setPlaying(false); seek(0); } };
}

// ------------------------------------------------------------------ the timeline and a step's card
function Timeline({ show, sel, onSel, t, total }) {
  const steps = show.steps || [];
  const pass = lengthOf(show);
  const pos = pass ? ((t % pass) / pass) * 100 : 0;
  return html`<div class="ls-track" ...${tip(TIP.timeline)}>
    ${steps.map((st, i) => html`<button type="button" key=${i} class=${cx("ls-bar", sel === i && "sel")}
      style=${{ flexGrow: Math.max(150, Number(st.ms) || 0), background: `linear-gradient(90deg, ${st.a || "#fff"}, ${st.b || "#000"})` }}
      aria-pressed=${sel === i} onClick=${() => onSel(i)} ...${tip({ head: `${i + 1}. ${st.fx}`, lines: [secs(Number(st.ms) || 0) + (st.blend ? `, blends in over ${st.blend} ms` : "")] })}>
      <span class="ls-bar-n">${i + 1}</span><span class="ls-bar-t">${secs(Number(st.ms) || 0)}</span>
      ${st.blend ? html`<span class="ls-bar-blend" style=${{ width: `${Math.min(100, (st.blend / (Number(st.ms) || 1)) * 100)}%` }}></span>` : null}
    </button>`)}
    ${pass ? html`<div class="ls-head" style=${{ left: `${pos}%` }}></div>` : null}
  </div>`;
}

function NumBox({ value, onChange, width = 64, title, min, max }) {
  return html`<${Field} sm mono width=${width} value=${value == null ? "" : String(value)} title=${title}
    onChange=${(v) => { const n = Number(String(v).replace(/,/g, "")); if (String(v).trim() !== "" && Number.isInteger(n)) onChange(min != null ? Math.max(min, Math.min(max, n)) : n); }} />`;
}

function ColorBox({ value, onChange, title }) {
  return html`<span class="ls-color">
    <input type="color" class="bk-color" value=${value || "#ffffff"} onInput=${(e) => onChange(e.target.value)} ...${tip(title)} />
    <span class="ls-swatches">${SWATCHES.map((c) => html`<button type="button" key=${c} class=${cx("ls-swatch", value === c && "on")}
      style=${{ background: c }} aria-label=${c} ...${tip(c)} onClick=${() => onChange(c)}></button>`)}</span>
  </span>`;
}

// PAD-2740: on a game whose every light has one color, a step has two brightnesses in place of its colors
const LevelBox = (p) => html`<span class="row ls-inl"><${Level} ...${p} /></span>`;

function StepCard({ show, si, i, light, one, set, edit, picking, setPicking }) {
  const st = (show.steps || [])[i];
  if (!st) return null;
  const groups = light.fx_groups || [];
  const words = Object.fromEntries(light.fx || []);
  const fxOpts = groups.length ? groups.flatMap(([g, keys]) => keys.map((k) => ({ value: k, label: words[k] || k, group: g })))
    : (light.fx || []).map(([k, l]) => ({ value: k, label: l }));
  const n = show.steps.length;
  const p = ["shows", si, "steps", i];
  const setK = (k, v) => set([...p, k], v);
  const move = (dir) => edit((d) => { const l = d.shows[si].steps; const [x] = l.splice(i, 1); l.splice(i + dir, 0, x); });
  const paced = ["strobe", "spin", "rainbow", "pulse", "chase", "bolts", "ripple", "sparkle", "fire"].includes(st.fx);
  return html`<div class="ls-step">
    <div class="row ls-step-hd">
      <span class="h3">Step ${i + 1} of ${n}</span><span class="sp"></span>
      <button type="button" class="bk-x" disabled=${i === 0} aria-label=${TIP.stepUp} ...${tip(TIP.stepUp)} onClick=${() => move(-1)}>↑</button>
      <button type="button" class="bk-x" disabled=${i === n - 1} aria-label=${TIP.stepDown} ...${tip(TIP.stepDown)} onClick=${() => move(1)}>↓</button>
      <button type="button" class="bk-x" disabled=${n >= (light.limits || {}).steps} aria-label=${TIP.stepDup} ...${tip(TIP.stepDup)}
        onClick=${() => edit((d) => { d.shows[si].steps.splice(i + 1, 0, clone(st)); })}>⧉</button>
      <button type="button" class="bk-x" disabled=${n <= 1} aria-label=${TIP.stepDel} ...${tip(TIP.stepDel)}
        onClick=${() => edit((d) => { d.shows[si].steps.splice(i, 1); })}>×</button>
    </div>
    <div class="ls-grid">
      <span class="lbl" ...${tip(TIP.fx)}>Pattern</span>
      <${Select} sm value=${st.fx} options=${fxOpts} width=${190} onChange=${(v) => setK("fx", v)} />
      <span class="lbl" ...${tip(TIP.ms)}>Lasts</span>
      <span class="row ls-inl"><${NumBox} value=${st.ms} min=${50} max=${10000} title=${TIP.ms} onChange=${(v) => setK("ms", v)} /><span class="small muted">ms</span>
        <span class="small muted" ...${tip(TIP.blend)}>· blends in over</span><${NumBox} value=${st.blend || 0} min=${0} max=${10000} title=${TIP.blend} onChange=${(v) => setK("blend", v)} /><span class="small muted">ms</span></span>
      <span class="lbl" ...${tip(one ? TIP.levelA : TIP.a)}>${one ? "Brightness" : "Color"}</span>
      <${one ? LevelBox : ColorBox} value=${st.a || "#ffffff"} title=${one ? TIP.levelA : TIP.a} onChange=${(v) => setK("a", v)} />
      <span class="lbl" ...${tip(one ? TIP.levelB : TIP.b)}>${one ? "The rest" : "Second color"}</span>
      <${one ? LevelBox : ColorBox} value=${st.b || (one ? "#000000" : "")} title=${one ? TIP.levelB : TIP.b} onChange=${(v) => setK("b", v)} />
      <span class="lbl" ...${tip(TIP.at)}>Center</span>
      <span class="row ls-inl">
        <${Select} sm value=${st.at || "center"} options=${(light.places || []).map(([k, l]) => ({ value: k, label: l }))} width=${150}
          onChange=${(v) => edit((d) => { const s = d.shows[si].steps[i]; s.at = v; if (v === "xy" && !(s.x >= 0)) { const c = (light.place_xy || {}).center || [150, 330]; s.x = c[0]; s.y = c[1]; } })} />
        ${st.at === "xy" ? html`<span class="small mono muted">${st.x ?? "?"}, ${st.y ?? "?"}</span>
          <${Button} size="xs" kind=${picking ? "" : "ghost"} icon="fit" title=${TIP.pick} onClick=${() => setPicking(!picking)}>${picking ? "Press the picture…" : "Pick on the picture"}<//>` : null}
      </span>
      <span class="lbl" ...${tip(TIP.gi)}>GI</span>
      <${Select} sm value=${st.gi || "keep"} options=${(light.gi || []).map(([k, l]) => ({ value: k, label: l }))} width=${150} onChange=${(v) => setK("gi", v)} />
      <span class="lbl" ...${tip(TIP.rate)}>Pace</span>
      <span class="row ls-inl"><${NumBox} value=${st.rate ?? 0} min=${0} max=${2000} title=${TIP.rate} onChange=${(v) => setK("rate", v)} /><span class="small muted">ms${paced ? "" : " (not used by this pattern)"}</span></span>
    </div>
  </div>`;
}

// ------------------------------------------------------------------ the view
export function LightShowsView({ c, pg }) {
  const ch = (c.blocks || {}).choices || {};
  const light = ch.light || {};
  const limits = light.limits || { steps: 32, shows: 24, repeat: 10 };
  const { prog, edit } = pg;
  const shows = prog.shows || [];
  const [selName, setSelName] = useState(() => (shows[0] || {}).name || "");
  let si = shows.findIndex((s) => s.name === selName);
  if (si < 0) si = shows.length ? 0 : -1;
  const show = si >= 0 ? shows[si] : null;
  const [stepSel, setStepSel] = useState(0);
  const [loop, setLoop] = useState(true);
  const [picking, setPicking] = useState(false);
  const pf = usePlayfield(c.slug, c.playfield_rpc);   // PAD-2036: a Pinball Brothers game's own
  const [look, setLookState] = useState(null);
  const [lens, setLens] = useState(null);
  const [marked, setMarked] = useState(null);
  const curLook = look || (pf && pf.look) || "real";
  const curLens = lens || (pf && pf.lens) || {};
  const setLook = (k) => { setLookState(k); if (pf) pf.look = k; call("modes.blocks_insert_look", k); };
  const [cvd, setCvdState] = useState(null);
  const curCvd = cvd !== null ? cvd : (pf && pf.cvd) || "";
  const setCvd = (k) => { setCvdState(k); if (pf) pf.cvd = k; call("modes.blocks_cvd_preview", k); };
  const setColour = (name, colour) => {
    const next = { ...curLens };
    if (colour) next[name] = colour; else delete next[name];
    setLens(next);
    if (pf) pf.lens = next;
    call("modes.blocks_insert_colour", pf ? pf.game : "", name, colour);
  };
  const pass = show ? lengthOf(show) : 0;
  const total = show ? pass * (show.repeat > 0 ? show.repeat : 1) : 0;
  const player = usePlayer(total, loop || (show && !show.repeat));
  const set = (path, v) => edit((d) => { path.slice(0, -1).reduce((o, k) => o[k], d)[path[path.length - 1]] = v; }, path.join("/"));
  const stepI = show ? Math.min(stepSel, show.steps.length - 1) : -1;
  const curStep = show && stepI >= 0 ? show.steps[stepI] : null;
  const centre = curStep ? (curStep.at === "xy" ? [curStep.x, curStep.y] : (light.place_xy || {})[curStep.at || "center"]) : null;
  const runs = show ? runsOf(prog, show.name, ch) : [];
  const allLegacy = legacyBlocks(prog);

  const addShow = (from) => edit((d) => {
    d.shows = d.shows || [];
    const name = freeName(d.shows, from ? from.label : "New show");
    d.shows.push({ name, steps: from ? clone(from.steps) : [blankStep()], repeat: 1 });
    setSelName(name);
    setStepSel(0);
    player.seek(0);
  });
  const newMenu = (e) => openMenu(e.currentTarget, [
    { label: "A blank show", onClick: () => addShow(null) },
    { sep: true }, { header: "From a ready-made show" },
    ...(light.shows || []).map((s) => ({ label: s.label, onClick: () => addShow(s) })),
  ]);
  const rename = (name) => edit((d) => {
    const old = d.shows[si].name;
    d.shows[si].name = name;
    (d.scripts || []).forEach((sc) => walkBlocks(sc.do, (b) => { if (b.op === "show" && b.show === "mine" && b.name === old) b.name = name; }));
    setSelName(name);
  }, "shows/" + si + "/name");
  const dup = () => edit((d) => {
    const name = freeName(d.shows, show.name.replace(/ \d+$/, "") + " copy");
    d.shows.splice(si + 1, 0, { ...clone(show), name });
    setSelName(name);
  });
  const del = () => edit((d) => { d.shows.splice(si, 1); setSelName((d.shows[Math.max(0, si - 1)] || {}).name || ""); });
  const runWhen = (e) => {
    const blk = () => ({ op: "show", show: "mine", name: show.name });
    const items = (prog.scripts || []).map((sc, i) => ({ label: hatWords(sc.hat, ch), disabled: runs.some((r) => r.si === i),
      onClick: () => edit((d) => { d.scripts[i].do.push(blk()); }) }));
    const fresh = [["mode_start", "When the mode starts"], ["mode_end", "When the mode ends"], ["seconds_left", "When 10 seconds are left"],
      ["any_shot", "When any shot is made while it runs"]];
    openMenu(e.currentTarget, [
      { header: "At the end of a rule" }, ...items,
      { sep: true }, { header: "In a new rule" },
      ...fresh.map(([kind, label]) => ({ label, onClick: () => edit((d) => {
        const hat = kind === "seconds_left" ? { kind, seconds: 10 } : kind === "any_shot" ? { kind, when: "running" } : { kind };
        d.scripts = [...(d.scripts || []), { hat, do: [blk()] }];
      }) })),
    ]);
  };
  // PAD-646: a block with its own steps (the Blocks tab's way before this page) becomes one of the mode's shows
  const bringIn = (si2, b) => edit((d) => {
    const name = freeName(d.shows || [], "Show " + ((d.shows || []).length + 1));
    d.shows = [...(d.shows || []), { name, steps: clone(b.steps || []), repeat: 1 }];
    walkBlocks(d.scripts[si2].do, (x) => { if (x === b || (x.op === "show" && x.show === "own" && JSON.stringify(x.steps) === JSON.stringify(b.steps))) { x.show = "mine"; x.name = name; delete x.steps; } });
    setSelName(name);
  });
  const repeatOpts = [{ value: "1", label: "once" }, ...[2, 3, 4, 5, 6, 8, 10].filter((n) => n <= limits.repeat).map((n) => ({ value: String(n), label: `${n} times` })),
    { value: "0", label: "over and over until the mode ends" }];

  return html`<div class="ls-view">
    <div class="ls-list" ...${tip(TIP.list)}>
      <div class="row ls-list-hd"><span class="h3">The mode's shows</span><span class="sp"></span>
        <${Button} size="sm" icon="plus" disabled=${shows.length >= limits.shows} title=${TIP.newShow} onClick=${newMenu}>New<//></div>
      ${shows.length ? shows.map((s, i) => {
        const n = runsOf(prog, s.name, ch).length;
        return html`<button type="button" key=${s.name + i} class=${cx("ls-row", i === si && "on")} aria-pressed=${i === si}
          onClick=${() => { setSelName(s.name); setStepSel(0); player.seek(0); player.play(); }}>
          <span class="ls-row-strip">${(s.steps || []).map((st, k) => html`<span key=${k} style=${{ flexGrow: Math.max(150, Number(st.ms) || 0), background: `linear-gradient(90deg, ${st.a || "#fff"}, ${st.b || "#000"})` }}></span>`)}</span>
          <span class="ls-row-name ellip">${s.name || "(no name)"}</span>
          <span class="small muted">${secs(lengthOf(s))}${s.repeat === 0 ? " · loops" : s.repeat > 1 ? ` · ×${s.repeat}` : ""} · ${n ? `${n} rule${n > 1 ? "s" : ""}` : "not run yet"}</span>
        </button>`;
      }) : html`<div class="small muted ls-none">No show of the mode's own yet. Press New: a blank one, or one of the ready-made shows to start from. A Run the light show block then runs it by name.</div>`}
      ${allLegacy.length ? html`<div class="ls-legacy"><${Note} kind="info">${allLegacy.length === 1 ? "A rule runs a light show of its own steps" : `${allLegacy.length} rules run light shows of their own steps`}, made under Blocks.</${Note}>
        ${allLegacy.map(({ si: s2, b }, k) => html`<div class="row small" key=${k}><span class="grow ellip">${hatWords((prog.scripts[s2] || {}).hat, ch)}: ${(b.steps || []).length} steps</span>
          <${Button} size="xs" kind="ghost" title=${TIP.legacy} onClick=${() => bringIn(s2, b)}>Bring it in<//></div>`)}</div>` : null}
    </div>
    <div class="ls-field">
      ${pf ? html`<${Preview} pf=${pf} show=${show || { steps: [], repeat: 1 }} light=${light} t=${player.t} picking=${picking} centre=${centre}
          look=${curLook} lens=${curLens} marked=${marked} cvd=${curCvd}
          onPick=${(x, y) => { edit((d) => { const s = d.shows[si].steps[stepI]; s.at = "xy"; s.x = x; s.y = y; }); setPicking(false); }} />`
        : html`<div class="small muted">Reading the playfield…</div>`}
      ${pf && !pf.art ? html`<div class="small muted pf-why">${pf.why || TIP.noArt}</div>` : null}
      <div class="row ls-transport">
        <${Button} size="sm" cls="ls-play" icon=${player.playing ? "pause" : "play"} disabled=${!total} title=${TIP.play}
          onClick=${() => (player.playing ? player.pause() : player.play())}>${player.playing ? "Pause" : "Play"}<//>
        <${Button} size="sm" kind="ghost" icon="stop" disabled=${!total} title=${TIP.stop} onClick=${player.stop}>Stop<//>
        <label class="chk" ...${tip(TIP.loop)}><input type="checkbox" checked=${loop} onChange=${(e) => setLoop(e.target.checked)} /><span>Loop</span></label>
        <span class="small mono muted ls-clock" style=${{ minWidth: clockWidth(total) }}>${secs(Math.round(player.t))} / ${secs(total)}</span>
      </div>
      <input type="range" class="ls-scrub" min="0" max=${total || 1} value=${Math.round(player.t)} disabled=${!total} ...${tip(TIP.scrub)}
        onInput=${(e) => { player.pause(); player.seek(Number(e.target.value)); }} />
      ${pf && !pf.plain ? html`<${InsertLook} look=${curLook} setLook=${setLook} />` : null}
      ${pf && !pf.plain ? html`<${CvdPreview} cvd=${curCvd} setCvd=${setCvd} />` : null}
    </div>
    <div class="ls-side">
      ${show ? html`
        <div class="row ls-name">
          <span class="row ls-inl"><span class="lbl" ...${tip(TIP.name)}>Name</span><${Field} sm width=${190} value=${show.name} maxLength=${24} title=${TIP.name} onChange=${rename} /></span>
          <span class="row ls-inl"><span class="lbl" ...${tip(TIP.repeat)}>Runs</span><${Select} sm value=${String(show.repeat ?? 1)} options=${repeatOpts} width=${230} title=${TIP.repeat}
            onChange=${(v) => set(["shows", si, "repeat"], Number(v))} /></span>
          <span class="sp"></span>
          <${Button} size="sm" kind="ghost" icon="copy" disabled=${shows.length >= limits.shows} title=${TIP.dup} onClick=${dup}>Duplicate<//>
          <${Button} size="sm" kind="ghost" icon="trash" title=${TIP.del} onClick=${del}>Delete<//>
        </div>
        <div class="row ls-tl-hd"><span class="h3">Steps</span><span class="small muted">${secs(pass)} a pass</span><span class="sp"></span>
          <${Button} size="xs" kind="ghost" icon="plus" disabled=${show.steps.length >= limits.steps} title=${TIP.addStep}
            onClick=${() => edit((d) => { const l = d.shows[si].steps; l.push(l.length ? clone(l[l.length - 1]) : blankStep()); setStepSel(l.length - 1); })}>Add a step<//></div>
        <${Timeline} show=${show} sel=${stepI} t=${player.t} total=${total}
          onSel=${(i) => { setStepSel(i); const before = show.steps.slice(0, i).reduce((a, x) => a + (Number(x.ms) || 0), 0); player.seek(before); }} />
        <${StepCard} show=${show} si=${si} i=${stepI} light=${light} one=${allOneColour(ch)} set=${set} edit=${edit} picking=${picking} setPicking=${setPicking} />
        <div class="ls-runs">
          <div class="row"><span class="h3" ...${tip(TIP.runs)}>Runs</span><span class="sp"></span>
            <${Button} size="xs" kind="ghost" icon="plus" title=${TIP.runWhen} onClick=${runWhen}>Run it when…<//></div>
          ${runs.length ? html`<ul class="ls-runlist">${runs.map((r) => html`<li key=${r.si}>${r.words}</li>`)}</ul>`
            : html`<div class="small muted">No rule runs this show yet: press Run it when… to put it in one.</div>`}
        </div>`
        : html`<div class="small muted">Pick a show, or press New.</div>`}
      ${pf ? html`<${InsertColours} pf=${pf} lens=${curLens} setColour=${setColour} setMarked=${setMarked} />` : null}
    </div>
  </div>`;
}

// Expression Lights tab (PAD-1040): light shows of the card's own for the cabinet's expression lights - the blades
// down its sides and the backbox speaker lights - each played with the song it goes with (BEN: "if songs are swapped
// out, the expression lighting is no longer in sync with the replaced audio track"). David: "an expression light show
// creator just like the playfield light show creator", and no Insider Connected lost for it.
//
// The shows down the left; THIS game's cabinet in the middle (its lights read off the card's program) PLAYING the
// show with its song, painted by the runtime's own arithmetic (cabfx.js); on the right the show's song, its two lanes
// of steps over the song's waveform, and the step picked. Python half: webui/tabs/lights.py.
//
// PAD-1063 (BEN: "does the existing Stern expression lighting patterns show up?"): under the project's shows, the
// game's own - a show for each of its songs, Original and Remix, read off its program - played here from their frames
// as the game plays them; "Make it a show of mine" makes one a show of the project's (a step of the game's show a
// lane, to cut, move, start later or mix with patterns of your own).
//
// PAD-1448 (Friday: "add speaker light effects to stern games that don't have them ... stranger things or Munsters"):
// a game whose cabinet has no expression lights of its own still lists a Cabinet Lights board (node 2). The owner
// says what is on his - speaker lights, blade pixels a side - and they are this cabinet's lights: the game itself
// lights them, with the shows made here (the card's addcab.cfg).

import { html, Roll, useEffect, useRef, useState, PageHead, Card, Button, Field, Select, SearchSelect, Check, Chip, Note, Empty, Spinner, Modal, Icon,
         tip, cx, call, openMenu, mediaUrl } from "../core/ui.js";
import { SkelBody } from "../core/skeleton.js";
import { useNs } from "../core/store.js";
import { openDialog } from "../core/dialogs.js";
import { compileStep, showColours, gameColour, recColour, CX_REC, srcOf } from "./cabfx.js";
import { secs, useClock, CabinetDrawing, Wave, ColorBox, NumBox, base64Of } from "./lights_shared.js";
import { useGrow, GrowWave, GrowCabinet } from "./lights_grow.js";
import { FramesEditor, openFrames, openIn, closeIn } from "./lights_frames.js";
import { bakeStep } from "./lights_model.js";

const FIND_SONG = { search: "Search the songs", none: "No song matches" };

export const css = true;

const TIP = {
  newShow: "A new show: blank, or starting from one of the ready-made ones.",
  dup: "A copy of this show, to change.",
  copySame: "A copy of this show in this project, with the song it goes with.",
  copyOther: "A copy of this show in this project. Its song is the other game's, so pick the song it goes with here.",
  noOthers: "None of the other projects the app knows has expression light shows of its own yet.",
  fromFile: "Adds the shows in a .json file saved with Save to file, from this project or any other. Your own shows stay.",
  saveFile: "Saves shows to a .json file, to keep as a backup or load into another project.",
  saveNone: "There are no shows of yours to save yet.",
  record: "Record what the game in the emulator shows on this cabinet's lights now (attract, or a game): start this project's card with Run in emulator first. The recording stays in this project and plays on any cabinet's lights, this one's or another game's.",
  attract: "Starts this project's card in the emulator without your changes, records its cabinet lights in attract mode for two minutes, and makes a show of them for you to change. The emulator stops when it is done.",
  recPick: "A recording of this game's own lights: play it here, then make it a show of yours.",
  fromRec: "A show of yours that plays this recording, over and over: pick what it plays with, cut it, or copy it to another game's project.",
  recDel: "Takes it out of this project. Shows that play it go dark.",
  recName: "The pattern or recording this step plays.",
  recFrom: "Where in it the step starts.",
  again: "Plays it over and over for as long as the step lasts. Off: the lights are dark once it ends. Off by default.",
  patPick: "Your own light by light pattern. Press to watch it.",
  frames: "Opens this pattern so you can change single lights.",
  framesRec: "Opens a copy of this recording so you can change single lights. The recording stays as it is.",
  framesStock: "Copies the game's show into a show of yours and opens it, so you can change single lights. The game's own stays as it is.",
  framesStep: "Turns this step into a pattern of its own and opens it, so you can change single lights. It looks the same until you do.",
  part: "Keeps this part as a pattern. Any show can play it, once or over and over.",
  partFrom: "Where the part starts, in ms.", partTo: "Where the part ends, in ms.",
  partHere: "Use where the playhead is now.",
  partName: "A name for the pattern.",
  patName: "The pattern's name. Shows that play it follow a new name.",
  patShow: "Adds a show that plays this pattern over and over. Then pick what it plays with.",
  patSave: "Saves this pattern to a .json file, for another project.",
  newPattern: "A pattern with every light off, to color light by light.",
  del: "Take this show out of the project.",
  name: "The show's name, for you (the log names it too).",
  when: "What starts this show. Attract mode: it plays while nobody is playing. While a game is played: it plays when no song with a show of its own is on. A song: the game starts the show whenever it plays this sound, from the song's start. Songs you replaced or added in the Audio tab are listed too.",
  song: "The song this show plays with: the game starts the show whenever it plays this sound, from the song's start. A song you replaced plays here as you replaced it. Songs you added in the Audio tab, for a music mode or to play in turn, are listed under the song they join, and each can have a show of its own. One without its own plays the original song's show.",
  loop: "When its steps are over before the song is, start them again. Off: the game's own lights come back after the last step.",
  loopWhen: "When its steps are over, start them again. Several shows for attract mode, or for a game, take turns. Off: it plays once each time attract mode or a game starts.",
  play: "Play the show with its song, as the machine will.",
  stop: "Stop, back to the start.",
  scrub: "Where in the show and the song you are: drag, or press the timeline.",
  lane: { 0: "The blades down the cabinet's sides: their steps, one bar each, as wide as the step is long.",
          1: "The backbox speaker lights: their steps. A lane with no steps leaves those lights to the game." },
  side: ["These steps play on the left side only.", "These steps play on the right side only."],
  apart: "Gives the left and right sides steps of their own, so they can turn opposite ways or use other colors. Off: both sides play the same steps. Turning it off keeps the left side's steps.",
  tierLane: ["These steps play on the top speakers only.", "These steps play on the bottom speakers only."],
  tiers: "Gives the top and bottom speakers steps of their own, so they can use different colors or turn opposite ways. Off: both play the same steps. Turning it off keeps the top speakers' steps.",
  addStep: "A new step at the end of this lane (a copy of its last).",
  split: "Cut the step under the playhead in two at the playhead: the way to start a new step on a beat.",
  fx: "The pattern this step paints over the lane's lights.",
  ms: "How long this step lasts, ms.",
  blend: "The step blends in from the one before over its first ms (0: at once). The first step blends up from dark.",
  a: "Its first color: the band, the dots, the lit lights.",
  b: "Its second color: the ground, the trail, the lights the pattern is not on.",
  rate: "The pattern's pace, ms: how fast a strobe, pulse, chase or rainbow moves (0: its usual).",
  stepUp: "Move this step earlier", stepDown: "Move this step later", stepDup: "A copy of this step after it",
  stepDel: "Take this step out",
  auto: "Listen to the song and make the show from it: its beat, its bars and its loud and quiet parts, every step on a bar line and every pattern in time with the beat. This show's steps are replaced. Bring back the old steps puts them back.",
  ai: "Describe the show in your own words and let an AI chat write it, such as ChatGPT, Claude or Gemini. You copy a text from here to the AI and paste its answer back.",
  aiCopy: "Copies your request together with this show, the song's timing and this game's lights. Paste it into any AI chat.",
  aiSave: "Saves the same text as a file, to attach to an AI chat.",
  aiAgent: "Copies a short request. Give it to the agent and it makes this show in PAD.",
  aiSetUp: "Sets up an AI agent on this PC to use PAD for you, step by step.",
  aiOpen: "Reads the AI's answer from a file.",
  aiReplace: "Puts the AI's steps in this show. Its name and song stay. Bring back the old steps puts them back.",
  back: "Puts back the steps this show had before they were replaced.",
  aiNew: "Makes a second show for the same song from the AI's answer. This show stays as it is.",
  tryit: "Start the emulator with this project's changes, these shows among them: play a game and watch the cabinet's lights.",
  game: "The game's own lights (this lane has no steps).",
  stock: "The game's own show for this song, as it plays on the machine: press to watch it with its song.",
  stockSet: { original: "The show the game plays with EXPRESSION LIGHTS MODE on ORIGINAL SHOWS (as shipped).",
              remix: "The other show the game has for this song: EXPRESSION LIGHTS MODE on REMIX SHOWS." },
  fromStock: "A show of your own that starts as this one: the game's show on both lanes, to cut, move, start later or mix with patterns of your own. Then pick the song it plays with.",
  gameSong: "Which of the game's shows this step plays: the game's show for that song.",
  gameSet: "The game's Original show for the song, or its Remix.",
  gameFrom: "Where in the game's show this step starts, ms: 0 from its start. The step then plays on from there for as long as it lasts.",
};
const SET_WORD = { original: "Original", remix: "Remix" };
// PAD-2675: a lane split into its two sides keeps the right side's steps in 2 or 3; without one both sides play the same
// PAD-2677: a Spike 3 cabinet has a small speaker over a big one on each side; a show with steps for each keeps the
// bottom one's in 4 (the right side's, when that is apart too, in 5), and 1 and 3 are then the top one's
const LANES = ["blades", "speakers", "blades_r", "speakers_r", "speakers_b", "speakers_rb"];
const RIGHT = 2;
const BOTTOM = 4;
const baseOf = (lane) => (lane >= BOTTOM ? 1 : lane % RIGHT);
const isRight = (lane) => (lane >= BOTTOM ? lane === BOTTOM + 1 : lane >= RIGHT);
const isSplit = (show, lane) => Array.isArray(show && show[LANES[baseOf(lane) + RIGHT]]);
const isTiered = (show, lane = 1) => baseOf(lane) === 1 && Array.isArray(show && show[LANES[BOTTOM]]);
// whether this cabinet has top and bottom speakers, or the show already has steps for them
const hasTiers = (s, show) => isTiered(show) || [-1, 1].every((t) => (s.lights || []).some((l) => l.tier === t));
const LANE_WORD = ["Blades", "Speaker lights"];
// PAD-2139: a JJP, Spooky or Pinball Brothers game's two lanes are its cabinet's lights and its backbox's
const laneWord = (s, lane, show) => {
  const part = [isSplit(show, lane) ? (isRight(lane) ? "right" : "left") : "",
                isTiered(show, lane) ? (lane >= BOTTOM ? "bottom" : "top") : ""].filter(Boolean).join(" ");
  return (s && s.maker ? s.maker.lanes[baseOf(lane)] : LANE_WORD[baseOf(lane)]) + (part ? `: ${part}` : "");
};
// PAD-2358: only the rows the game has lights for (Barrels of Fun: its backbox alone)
const lanesOf = (s, show) => [0, 1].filter((lane) => !s.maker || !(s.lights || []).length || s.lights.some((l) => l.lane === lane))
  .flatMap((lane) => (isSplit(show, lane) ? [lane, lane + RIGHT] : [lane]))
  .flatMap((lane) => (isTiered(show, lane) ? [lane, isRight(lane) ? BOTTOM + 1 : BOTTOM] : [lane])).map((lane) => [LANES[lane], lane]);
// the lanes with lights on both sides, and any already split
const sidesOf = (s, show) => [0, 1].filter((lane) => isSplit(show, lane)
  || [-1, 1].every((side) => (s.lights || []).some((l) => l.lane === lane && l.side === side)));
const MAKER_TIP = {
  tryit: "Start the game in the emulator with this game's modes and these shows. Play a game and watch the cabinet's lights.",
};
const makerLaneTip = (s, lane) => lane
  ? `The lights ${s.maker.where}: their steps. A lane with no steps leaves those lights to the game.`
  : "The lights down the cabinet's sides and rails: their steps, one bar each, as wide as the step is long.";
const clone = (x) => JSON.parse(JSON.stringify(x));
const laneLen = (steps) => (steps || []).reduce((a, s) => a + (Number(s.ms) || 0), 0);
// PAD-2637: a song's id in the list: its slot, and which added file of it ("3|m2t3")
const songId = (x) => !x || x.slot == null ? "" : x.ver ? `${x.slot}|${x.ver}` : String(x.slot);
// PAD-2835: what a show plays with in the picker: attract mode, a game, or its song
const withId = (x) => (x && x.when) || songId(x);
const whenOf = (s, x) => (x && x.when && (s.whens || []).find((w) => w.key === x.when)) || null;
const songOf = (s, x) => (songId(x) && (s.songs || []).find((y) => songId(y) === songId(x))) || null;
// PAD-2643: whether the game has two shows a song, Original and Remix (Fallout has one)
const twoSets = (s) => ((s.stock_meta && s.stock_meta.sets) || ["original", "remix"]).length > 1;
const stockName = (s, x) => {
  const g = x && songOf(s, { slot: x.slot });
  if (g) return g.name;
  return !x ? "?" : x.slot != null ? `idx${String(x.slot).padStart(4, "0")}` : `Song ${x.req}`;   // the Audio tab's name
};

// ------------------------------------------------------------------ the game's own shows' frames (PAD-1063)
// Each show's frames are a file the app wrote beside its cache: fetched once, when a show plays it.
function useFrames(stock) {
  const got = useRef({});
  const [, bump] = useState(0);
  const get = (req, set) => {
    const key = `${req}:${set}`;
    const have = got.current[key];
    if (have !== undefined) return have;
    const x = (stock || []).find((y) => y.req === req);
    const path = x && x.files ? x.files[set] : "";
    got.current[key] = null;
    if (path) {
      fetch(mediaUrl(path)).then((r) => (r.ok ? r.arrayBuffer() : null)).then((b) => {
        if (b) { got.current[key] = new Uint8Array(b); bump((n) => n + 1); }
      }).catch(() => {});
    }
    return null;
  };
  return get;
}

// PAD-1516: a recording's frames, fetched once, when a show plays it (PAD-2683: and again when an edit changed them)
function useRecFrames(recs) {
  const got = useRef({});
  const [, bump] = useState(0);
  return (name) => {
    const x = (recs || []).find((y) => y.name === name);
    if (!x) return null;
    const key = `${x.name}|${x.ver}`;
    if (got.current[key] !== undefined) return got.current[key];
    got.current[key] = null;
    fetch(`${mediaUrl(x.file)}&v=${encodeURIComponent(x.ver)}`).then((r) => (r.ok ? r.arrayBuffer() : null)).then((b) => {
      if (b) { got.current[key] = new Uint8Array(b, 20); bump((n) => n + 1); }
    }).catch(() => {});
    return null;
  };
}

// The color a step of the game's show or of a pattern gives light k (showColours' `game`)
const framesColour = (lights, meta, frames, recs, recFrames) => {
  const nLeft = lights.filter((l) => /^SPEAKER L /.test(l.name || "")).length;   // PAD-2150
  return (st, L, at, k) => (st.fx === CX_REC
    ? recColour(st, k, at, (recs || []).find((r) => r.name === st.rec), recFrames ? recFrames(st.rec) : null)
    : gameColour(st, srcOf(L.name, nLeft, meta ? meta.pixels : 0), at, meta, frames(st.a, st.b ? "remix" : "original")));
};

// ------------------------------------------------------------------ the cabinet, playing the show
function Cabinet({ lights, show, t, meta, frames, recs, recFrames }) {
  const lanes = LANES.map((k, i) => (show[k] || i < RIGHT ? (show[k] || []).map(compileStep) : null));
  const cols = showColours(lights, lanes, !!show.loop, Math.floor(t), framesColour(lights, meta, frames, recs, recFrames));
  return html`<${CabinetDrawing} lights=${lights} cols=${cols} label="The cabinet's expression lights, playing the show"
    tipOf=${(k, c) => ({ head: lights[k].name, lines: [c === null ? TIP.game : ""] })} />`;
}

// ------------------------------------------------------------------ the timeline: two lanes over the song
// `drops` (PAD-2731): each step's wait before it drops onto the lane, in ms, while the show grows
function Lane({ s, show, lane, steps, total, sel, onSel, onSeek, t, drops }) {
  const ref = useRef(null);
  const seekAt = (e) => {
    if (!ref.current || e.target.closest(".xl-bar")) return;
    const r = ref.current.getBoundingClientRect();
    onSeek(((e.clientX - r.left) / r.width) * total);
  };
  let at = 0;
  return html`<div class="xl-lane" ref=${ref} onClick=${seekAt} ...${tip({ lines: [isSplit(show, lane) ? TIP.side[isRight(lane) ? 1 : 0] : "", isTiered(show, lane) ? TIP.tierLane[lane >= BOTTOM ? 1 : 0] : "",
    s && s.maker ? makerLaneTip(s, baseOf(lane)) : TIP.lane[baseOf(lane)]] })}>
    ${steps.map((st, i) => {
      const left = (at / total) * 100, w = ((Number(st.ms) || 0) / total) * 100;
      at += Number(st.ms) || 0;
      const g = st.fx === "game" || st.fx === "rec";
      const head = st.fx === "rec" ? `${i + 1}. ${st.rec}`
        : g ? `${i + 1}. the game's show: ${stockName(s, (s.stock || []).find((x) => x.req === st.req))}${twoSets(s) ? ` (${SET_WORD[st.set] || ""})` : ""}`
        : `${i + 1}. ${st.fx.replace(/_/g, " ")}`;
      return html`<button type="button" key=${i} class=${cx("xl-bar", g && "xl-bar-game", drops && "xl-dropping", sel && sel.lane === lane && sel.i === i && "sel")}
        style=${{ left: `${left}%`, width: `${w}%`, background: g ? undefined : `linear-gradient(90deg, ${st.a}, ${st.b})`,
                 animationDelay: drops ? `${Math.round(drops[i])}ms` : undefined }}
        onClick=${() => onSel({ lane, i })} ...${tip({ head, lines: [g ? `${secs(st.ms)}, from ${secs(st.from || 0)} into it${st.again ? ", over and over" : ""}` : secs(st.ms)] })}>
        <span class="xl-bar-n">${i + 1}</span></button>`;
    })}
    ${!steps.length ? html`<span class="xl-lane-empty small muted">the game's own</span>` : null}
    <div class="xl-head" style=${{ left: `${Math.min(100, (t / total) * 100)}%` }}></div>
  </div>`;
}

// PAD-1448: the lights the owner's Cabinet Lights board carries, on a game with none of its own
const ADD_TIP = {
  speakers: "Speaker lights on the board, counted round both speakers (the left ring first). 23 is the newer games' two rings.",
  blades: "Pixels on each blade down the cabinet's sides (0: no blades). Their channels come before the speaker lights'.",
  add: "Add them: the game lights them as its own, with the shows you make here. Your cabinet needs a Cabinet Lights board (node 2) with these lights on it.",
  remove: "Take the added lights out: the card adds none, and this game's cabinet has no expression lights again.",
};

function AddedFields({ s, onChange }) {
  const a = s.added || {};
  const lim = s.added_limits || { speakers: 24, blades: 48 };
  return html`<span class="row xl-add-fields">
    <span class="lbl" ...${tip(ADD_TIP.speakers)}>Speaker lights</span>
    <${NumBox} value=${a.speakers ?? 23} min=${0} max=${lim.speakers} title=${ADD_TIP.speakers} onChange=${(v) => onChange(v, null)} />
    <span class="lbl" ...${tip(ADD_TIP.blades)}>Blade pixels a side</span>
    <${NumBox} value=${a.blades ?? 0} min=${0} max=${lim.blades} title=${ADD_TIP.blades} onChange=${(v) => onChange(null, v)} />
  </span>`;
}

function AddCabinet({ s }) {
  const [sp, setSp] = useState((s.added || {}).speakers ?? 23);
  const [bl, setBl] = useState((s.added || {}).blades ?? 0);
  const shown = { ...s, added: { speakers: sp, blades: bl } };
  return html`<div class="xl-add">
    <${AddedFields} s=${shown} onChange=${(a, b) => { if (a != null) setSp(a); if (b != null) setBl(b); }} />
    <${Button} kind="primary" icon="plus" title=${ADD_TIP.add} disabled=${!sp && !bl}
      onClick=${() => call("lights.set_added", true, sp, bl)}>Add these lights<//>
  </div>`;
}

function AddedBar({ s }) {
  return html`<div class="xl-add xl-add-on">
    <span class="small"><b>Added on your Cabinet Lights board</b> (node 2): this game has none of its own.</span>
    <${AddedFields} s=${s} onChange=${(a, b) => call("lights.set_added", true, a, b)} />
    <${Button} size="sm" icon="trash" title=${ADD_TIP.remove} onClick=${() => call("lights.set_added", false)}>Remove<//>
  </div>`;
}

function StepCard({ s, show, sel, edit, onFrames, busy }) {
  const steps = show[LANES[sel.lane]] || [];
  const st = steps[sel.i];
  if (!st) return null;
  const n = steps.length, lim = s.limits || {};
  const groups = [...new Set((s.fx || []).map((f) => f.group))];
  const fxOpts = groups.flatMap((g) => (s.fx || []).filter((f) => f.group === g && (!s.maker || s.maker.fx.includes(f.key)))
    .map((f) => ({ value: f.key, label: f.label, group: g })));
  const uses = ((s.fx || []).find((f) => f.key === st.fx) || {}).uses ?? "a";
  const setK = (k, v) => edit((d) => { d[LANES[sel.lane]][sel.i][k] = v; });
  // PAD-1063: a step of the game's own show names its song, its set and where in it it starts
  const stock = s.stock || [];
  const recs = s.recs || [];
  const setFx = (v) => edit((d) => {
    const x = d[LANES[sel.lane]][sel.i];
    x.fx = v;
    if (v === "game" && !stock.some((y) => y.req === x.req) && stock.length) {
      const own = stock.find((y) => y.slot === show.slot) || stock[0];
      Object.assign(x, { req: own.req, set: "original", from: 0 });
    }
    if (v === "rec" && !recs.some((y) => y.name === x.rec) && recs.length) {   // PAD-1516
      Object.assign(x, { rec: recs[0].name, from: 0, again: false, ms: Math.min(600000, recs[0].period * recs[0].frames) });
    }
  });
  const move = (dir) => edit((d) => { const l = d[LANES[sel.lane]]; const [x] = l.splice(sel.i, 1); l.splice(sel.i + dir, 0, x); }, { lane: sel.lane, i: sel.i + dir });
  return html`<div class="xl-step">
    <div class="row xl-step-hd">
      <span class="h3">${laneWord(s, sel.lane, show)}: step ${sel.i + 1} of ${n}</span><span class="sp"></span>
      <button type="button" class="bk-x" disabled=${sel.i === 0} aria-label=${TIP.stepUp} ...${tip(TIP.stepUp)} onClick=${() => move(-1)}>↑</button>
      <button type="button" class="bk-x" disabled=${sel.i === n - 1} aria-label=${TIP.stepDown} ...${tip(TIP.stepDown)} onClick=${() => move(1)}>↓</button>
      <button type="button" class="bk-x" disabled=${n >= lim.steps} aria-label=${TIP.stepDup} ...${tip(TIP.stepDup)}
        onClick=${() => edit((d) => { d[LANES[sel.lane]].splice(sel.i + 1, 0, clone(st)); }, { lane: sel.lane, i: sel.i + 1 })}>⧉</button>
      <button type="button" class="bk-x" aria-label=${TIP.stepDel} ...${tip(TIP.stepDel)}
        onClick=${() => edit((d) => { d[LANES[sel.lane]].splice(sel.i, 1); }, n > 1 ? { lane: sel.lane, i: Math.max(0, sel.i - 1) } : null)}>×</button>
    </div>
    <div class="xl-grid">
      <span class="lbl" ...${tip(TIP.fx)}>Pattern</span>
      <${Select} sm value=${st.fx} options=${fxOpts.filter((o) => (o.value !== "game" || stock.length) && (o.value !== "rec" || recs.length))} width=${190} onChange=${setFx} />
      <span class="lbl" ...${tip(TIP.ms)}>Lasts</span>
      <span class="row xl-inl"><${NumBox} value=${st.ms} min=${(lim.ms || [20])[0]} max=${(lim.ms || [0, 600000])[1]} title=${TIP.ms} onChange=${(v) => setK("ms", v)} /><span class="small muted">ms</span>
        <span class="small muted" ...${tip(TIP.blend)}>· blends in over</span><${NumBox} value=${st.blend || 0} min=${0} max=${st.ms} title=${TIP.blend} onChange=${(v) => setK("blend", v)} /><span class="small muted">ms</span></span>
      ${st.fx === "game" ? html`<span class="lbl" ...${tip(TIP.gameSong)}>Song</span>
        <${SearchSelect} value=${String(st.req)} width=${260} title=${TIP.gameSong} label="Song" ...${FIND_SONG}
          options=${stock.map((x) => ({ value: String(x.req), label: `${stockName(s, x)} (${secs(x.ms)})` }))}
          onChange=${(v) => setK("req", Number(v))} />
        ${twoSets(s) ? html`<span class="lbl" ...${tip(TIP.gameSet)}>Show</span>
        <${Select} sm value=${st.set || "original"} width=${140} title=${TIP.gameSet}
          options=${[{ value: "original", label: "Original" }, { value: "remix", label: "Remix" }]} onChange=${(v) => setK("set", v)} />` : null}
        <span class="lbl" ...${tip(TIP.gameFrom)}>Starts at</span>
        <span class="row xl-inl"><${NumBox} value=${st.from || 0} min=${0} max=${1200000} title=${TIP.gameFrom} onChange=${(v) => setK("from", v)} /><span class="small muted">ms into the game's show</span></span>` : null}
      ${st.fx === "rec" ? html`<span class="lbl" ...${tip(TIP.recName)}>Plays</span>
        <${SearchSelect} value=${st.rec || ""} width=${260} title=${TIP.recName} label="Pattern or recording" search="Search your patterns" none="No pattern matches"
          options=${recs.map((x) => ({ value: x.name, label: `${x.name} (${secs(x.seconds * 1000)})` }))}
          onChange=${(v) => setK("rec", v)} />
        <span class="lbl" ...${tip(TIP.recFrom)}>Starts at</span>
        <span class="row xl-inl"><${NumBox} value=${st.from || 0} min=${0} max=${1200000} title=${TIP.recFrom} onChange=${(v) => setK("from", v)} /><span class="small muted">ms into it</span></span>
        <span class="lbl"></span><${Check} checked=${!!st.again} label="Repeat until the step ends" title=${TIP.again} onChange=${(v) => setK("again", !!v)} />` : null}
      ${uses.includes("a") ? html`<span class="lbl" ...${tip(TIP.a)}>Color</span><${ColorBox} value=${st.a} title=${TIP.a} onChange=${(v) => setK("a", v)} />` : null}
      ${uses.includes("b") ? html`<span class="lbl" ...${tip(TIP.b)}>Second color</span><${ColorBox} value=${st.b} title=${TIP.b} onChange=${(v) => setK("b", v)} />` : null}
      ${uses.includes("r") ? html`<span class="lbl" ...${tip(TIP.rate)}>Pace</span>
        <span class="row xl-inl"><${NumBox} value=${st.rate ?? 0} min=${0} max=${lim.rate || 5000} title=${TIP.rate} onChange=${(v) => setK("rate", v)} /><span class="small muted">ms</span></span>` : null}
      <span class="lbl"></span><span class="row xl-inl">${st.fx === "rec"
        ? html`<${Button} size="sm" icon="edit" disabled=${busy || !recs.some((x) => x.name === st.rec)} title=${TIP.frames} onClick=${onFrames}>Edit its lights<//>`
        : html`<${Button} size="sm" icon="edit" disabled=${busy} title=${TIP.framesStep} onClick=${onFrames}>Turn into frames<//>`}
        ${busy ? html`<${Spinner} />` : null}</span>
    </div>
  </div>`;
}

// ------------------------------------------------------------------ PAD-2683: a part of a show or pattern, kept
// `save(from, to, name)`: the call that keeps it, {ok, problem, name}
function PartPicker({ total, t, save }) {
  const [from, setFrom] = useState(0);
  const [to, setTo] = useState(Math.min(total, 2000));
  const [name, setName] = useState("");
  const [said, setSaid] = useState(null);
  const [busy, setBusy] = useState(false);
  const keep = async () => {
    setBusy(true);
    try {
      const r = await save(from, to, name.trim());
      setSaid(r && r.ok ? `Kept as “${r.name}”. It is under Patterns, for any show to play.` : (r && r.problem) || "It could not be saved.");
      if (r && r.ok) setName("");
    } finally { setBusy(false); }
  };
  const box = (v, set, title) => html`<${NumBox} value=${v} min=${0} max=${total} title=${title} onChange=${set} />
    <${Button} size="xs" title=${TIP.partHere} onClick=${() => set(Math.round(t))}>Playhead<//>`;
  return html`<div class="xl-part">
    <div class="h3">Keep a part of it</div>
    <div class="row xl-inl">
      <span class="small">From</span>${box(from, setFrom, TIP.partFrom)}
      <span class="small">to</span>${box(to, setTo, TIP.partTo)}<span class="small muted">ms</span>
      <${Field} sm width="170px" value=${name} placeholder="Name" title=${TIP.partName} maxLength=${40} onChange=${setName} />
      <${Button} size="sm" icon="scissors" disabled=${busy || to <= from} title=${TIP.part} onClick=${keep}>Save this part as a pattern<//>
    </div>
    ${said ? html`<div class="small muted" role="status">${said}</div>` : null}
  </div>`;
}

// ------------------------------------------------------------------ PAD-2625: a show written with an AI chat
// silentcorp_co: "common language AI prompts to help craft a specific show for a specific song". The request goes to
// whichever AI the owner uses, by the clipboard, and its answer comes back the same way (plugins/stern/cab_words.py).
const aiWish = {};                                      // each show's request, kept while the app is open

function WriteWithAi({ s, si, show, onDone, onClose }) {
  const key = `${s.project}|${show.name}`;
  const [wish, setWish] = useState(aiWish[key] || "");
  const [answer, setAnswer] = useState("");
  const [copied, setCopied] = useState("");
  const [probs, setProbs] = useState([]);
  const [busy, setBusy] = useState(false);
  const ai = s.ai || {};
  const [agent, setAgent] = useState({ on: false, connected: [] });
  const [given, setGiven] = useState("");
  useEffect(() => { call("lights.ai_start", si); }, []);
  useEffect(() => {                                    // an agent connects or goes while the window is open
    let live = true;
    const look = () => call("shellx.agent_status").then((r) => { if (live && r) setAgent(r); }, () => {});
    look();
    const t = setInterval(look, 3000);
    return () => { live = false; clearInterval(t); };
  }, []);
  const type = (v) => { aiWish[key] = v; setWish(v); setCopied(""); setGiven(""); };
  const put = async (text) => {
    try { await navigator.clipboard.writeText(text); return true; } catch (e) { /* the older way below */ }
    const t = document.createElement("textarea");
    t.value = text; document.body.appendChild(t); t.select();
    let ok = false;
    try { ok = document.execCommand("copy"); } catch (e) { /* said below */ }
    t.remove();
    return ok;
  };
  const copy = async () => {
    const text = await call("lights.ai_brief", si, wish);
    setCopied(text && await put(text) ? "Copied. Paste it into an AI chat." : "It could not be copied. Save it as a file instead.");
  };
  const copyAgent = async () => {
    const text = await call("lights.ai_agent", si, wish);
    setGiven(text && await put(text) ? "Copied. Give it to the agent. The show changes here when it is done." : "It could not be copied.");
  };
  const who = agent.connected || [], panel = useNs("agentpanel");
  const askPanel = async () => {                 // PAD-2632: the agent in the panel beside the tabs
    const text = await call("lights.ai_agent", si, wish);
    if (!text || !await call("agentpanel.send", text)) return;
    call("agentpanel.show", true);
    setGiven("Asked. The show changes here when the agent is done.");
  };
  const apply = async (how) => {
    setBusy(true);
    try {
      const r = await call("lights.ai_apply", si, answer, how);
      if (r && r.ok) onDone(r);
      else setProbs((r && r.problems) || []);
    } finally { setBusy(false); }
  };
  const full = (s.shows || []).length >= s.max;
  return html`<${Modal} title="Write with AI" wide sticky onClose=${onClose} cls="xl-ai" footer=${html`
      <${Button} onClick=${onClose}>Close<//>
      <${Button} disabled=${!answer.trim() || busy || full} title=${TIP.aiNew} onClick=${() => apply("new")}>Add as a new show<//>
      <${Button} kind="primary" disabled=${!answer.trim() || busy} title=${TIP.aiReplace} onClick=${() => apply("replace")}>Replace this show<//>`}>
    <label class="h3" for="xl-ai-wish">1. What should the show do?</label>
    <textarea id="xl-ai-wish" class="area" rows="4" value=${wish} onInput=${(e) => type(e.target.value)}
      placeholder="From 0:45 to 1:10, the chorus: red and pink, and turn the speaker lights in a circle." />
    <div class="small muted">The app can't tell which part of the song is the chorus. Write its times if you know them. Without times, the AI works them out from the song's name and its loud parts.</div>
    <div class="h3">2. Give it to an AI</div>
    <div class="row xl-inl">
      <${Button} size="sm" kind="primary" disabled=${ai.busy} title=${TIP.aiCopy} onClick=${copy}>Copy for the AI<//>
      <${Button} size="sm" disabled=${ai.busy} title=${TIP.aiSave} onClick=${() => call("lights.ai_save", si, wish)}>Save as a file…<//>
      ${ai.busy ? html`<${Spinner} />` : null}
      <span class=${cx("small muted", !ai.busy && "xl-ai-ready")} role="status">${copied || ai.note}</span>
    </div>
    <div class="xl-ai-agent">
      <${Icon} name="robot" />
      <div class="xl-ai-agent-t">
        ${who.length ? html`<div><b>${who.join(", ")}</b> <span>is connected to PAD and can make the show here itself. There is nothing to paste back.</span></div>`
          : html`<div>An AI agent on this PC, such as Claude Desktop, Claude Code or Cursor, can make the show here itself. There is nothing to paste back.</div>`}
        <div class="row xl-inl">
          ${panel.enabled && panel.agent ? html`<${Button} size="sm" kind="primary" title="Sends the request to the agent panel and opens it." onClick=${askPanel}>Ask in the agent panel<//>
              <span class="small muted" role="status">${given}</span>` : who.length ? html`<${Button} size="sm" title=${TIP.aiAgent} onClick=${copyAgent}>Copy the request for the agent<//>
              <span class="small muted" role="status">${given}</span>`
            : html`<${Button} size="sm" title=${TIP.aiSetUp} onClick=${() => openDialog("agent_setup")}>Help me set it up…<//>`}
        </div>
      </div>
    </div>
    <div class="row xl-inl xl-ai-hd"><label class="h3" for="xl-ai-answer">3. Paste the AI's answer</label>
      <${Button} size="sm" kind="ghost" title=${TIP.aiOpen}
        onClick=${() => call("lights.ai_open").then((t) => { if (t) { setAnswer(t); setProbs([]); } })}>Open a file…<//></div>
    <textarea id="xl-ai-answer" class="area mono" rows="8" spellcheck="false" value=${answer}
      onInput=${(e) => { setAnswer(e.target.value); setProbs([]); }} />
    ${probs.length ? html`<${Note} kind="warn"><div class="xl-ai-probs">
      <div>The answer can't be used yet. Copy this back to the AI and ask it to correct the show.</div>
      <ul>${probs.slice(0, 12).map((p) => html`<li>${p}</li>`)}</ul>
      ${probs.length > 12 ? html`<div>And ${probs.length - 12} more.</div>` : null}
      <${Button} size="sm" onClick=${() => put("Your light show could not be read. Correct these and send the whole JSON again:\n- " + probs.join("\n- "))
        .then((ok) => setCopied(ok ? "Copied. Paste it into the same AI chat." : ""))}>Copy the problems<//>
    </div><//>` : null}
  <//>`;
}

// ------------------------------------------------------------------ the page
export default function LightsTab() {
  const s = useNs("lights");
  const shows = s.shows || [];
  const [pick, setPick] = useState(0);
  const [stockPick, setStockPick] = useState(null);   // PAD-1063: { req, set } - a show of the game's on the stage
  const [recPick, setRecPick] = useState(null);       // PAD-1516: a recording's name - on the stage
  const frames = useFrames(s.stock);
  const recFrames = useRecFrames(s.recs);
  const [sel, setSel] = useState(null);
  const [draft, setDraft] = useState(null);           // the show being edited, saved a moment after each change
  const [aiOpen, setAiOpen] = useState(false);        // PAD-2625: Write with AI's dialog
  const [aiNotes, setAiNotes] = useState([]);         // what was changed in the AI's answer to fit
  const [, setOpened] = useState(0);                  // PAD-2683: the light by light editor opened or closed
  const [want, setWant] = useState(null);             // the pattern to open in it, once the list has it: { name, step }
  const [baking, setBaking] = useState(false);
  const [oops, setOops] = useState("");               // why a pattern could not be made, opened or renamed
  const timer = useRef(0);
  const audioRef = useRef(null);
  const si = Math.min(pick, Math.max(0, shows.length - 1));
  const saved = shows[si] || null;
  const stockShow = stockPick && (s.stock || []).find((x) => x.req === stockPick.req);
  const gameShow = stockShow ? { name: stockName(s, stockShow), slot: stockShow.slot, loop: false,
    blades: [{ fx: "game", ms: stockShow.ms, req: stockShow.req, set: stockPick.set, from: 0, blend: 0 }],
    speakers: [{ fx: "game", ms: stockShow.ms, req: stockShow.req, set: stockPick.set, from: 0, blend: 0 }] } : null;
  // PAD-1516: a recording on the stage: it plays whole on each lane it has lights for here
  const rec = recPick && (s.recs || []).find((x) => x.name === recPick);
  const recLanes = rec ? new Set((s.lights || []).filter((L, k) => (rec.map || [])[k] >= 0).map((L) => L.lane)) : null;
  const isPattern = !!rec && rec.kind === "pattern";
  const recStep = rec ? { fx: "rec", ms: Math.min(600000, rec.period * rec.frames), rec: rec.name, from: 0, blend: 0 } : null;
  const recShow = !gameShow && rec ? { name: rec.name, slot: null, loop: true, blades: recLanes.has(0) ? [recStep] : [],
    speakers: recLanes.has(1) ? [recStep] : [] } : null;
  const show = gameShow || recShow || (draft && draft.si === si ? draft.show : saved);
  useEffect(() => { setDraft(null); setSel(null); }, [si, shows.length]);
  useEffect(() => { setOops(""); }, [si, stockPick, recPick, s.project]);
  // PAD-2683: the editor. A pattern plays with the song of the first show that plays it, from where that step starts
  const placeOf = (name, step) => {
    const at = (x, i) => {
      for (const k of LANES) {
        let ms = 0;
        for (const st of x[k] || []) {
          if (st.fx === "rec" && st.rec === name && songId(x)) return { slot: songId(x), shift: ms - (st.from || 0), i };
          ms += Number(st.ms) || 0;
        }
      }
      return null;
    };
    const own = step && shows[step.si] && at(shows[step.si], step.si);
    if (own) return own;
    for (let i = 0; i < shows.length; i++) { const got = at(shows[i], i); if (got) return got; }
    return null;
  };
  useEffect(() => {
    const x = want && (s.recs || []).find((y) => y.name === want.name);
    if (!x) return;
    setWant(null);
    clock.pause();
    openFrames(s.project, s.lights || [], x, want.step).then((ok) => {
      if (ok) setOpened((n) => n + 1); else setOops("The pattern could not be opened.");
    });
  }, [want, s.recs]);
  const made = (r, step) => {                         // a call of lights_patterns.py: open what it made, or say why not
    if (r && r.ok) { setOops(""); if (r.show >= 0) { setPick(r.show); setStockPick(null); setRecPick(null); } setWant({ name: r.name, step }); }
    else setOops((r && r.problem) || "It could not be saved.");
  };
  const named = (e, name) => {                        // an edited copy was saved: the step it was opened from plays it now
    const x = e.step && shows[e.step.si], st = x && ((x[e.step.lane] || [])[e.step.i]);
    if (st && st.fx === "rec" && st.rec === e.from) {
      const d = clone(x);
      d[e.step.lane][e.step.i].rec = name;
      clearTimeout(timer.current); setDraft(null);
      call("lights.save_show", e.step.si, d);
    } else if (!e.step) { setRecPick(name); setStockPick(null); }
  };
  const editStep = async () => {                      // Edit its lights, or Turn into frames
    const lane = LANES[sel.lane], st = show[lane][sel.i], step = { si, lane, i: sel.i };
    await flush();
    if (st.fx === "rec") { setWant({ name: st.rec, step }); return; }
    clock.pause();
    setBaking(true);
    try {
      const all = s.lights || [], meta = s.stock_meta;
      if (st.fx === "game" || (show[lane][sel.i - 1] || {}).fx === "game" || (show[lane][sel.i - 1] || {}).fx === "rec") await loaded(show[lane].slice(Math.max(0, sel.i - 1), sel.i + 1));
      const px = await bakeStep(all, LANES.map((k, i) => show[k] || (i < RIGHT ? [] : null)), sel.lane, sel.i, framesColour(all, meta, frames, s.recs, recFrames));
      if (!px) { setOops("That step is too long for one pattern. Split it first."); return; }
      const r = await call("lights.save_pattern", `${show.name} ${sel.i + 1}`.slice(0, 40), await base64Of(px), 25, false, show.name);
      if (!r || !r.ok) { made(r); return; }
      edit((d) => { d[lane][sel.i] = { ...d[lane][sel.i], fx: "rec", rec: r.name, from: 0, blend: 0, again: false }; });
      made(r, step);
    } finally { setBaking(false); }
  };
  // the frames the steps to be turned into frames play, fetched (they come when a show first plays them)
  const loaded = async (steps) => {
    for (let i = 0; i < 100; i++) {
      if (steps.every((st) => (st.fx === "game" ? frames(st.req, st.set === "remix" ? "remix" : "original") : st.fx === "rec" ? recFrames(st.rec) : true))) return;
      await new Promise((ok) => setTimeout(ok, 100));
    }
  };
  // PAD-2835: the show just made of the game's attract lights is the one to look at (not one made before this page opened)
  const madeN = (s.rec_made || {}).n || 0, madeSeen = useRef(madeN);
  useEffect(() => {
    if (madeN === madeSeen.current) return;
    madeSeen.current = madeN;
    setPick(s.rec_made.i); setStockPick(null); setRecPick(null); setSel(null); clock.stop();
  }, [madeN]);
  useEffect(() => { setAiNotes((n) => (n.i === si ? n : [])); }, [si, s.project]);
  const flush = async () => {                         // the edit still waiting to be saved, saved now
    clearTimeout(timer.current);
    if (draft && draft.si === si) await call("lights.save_show", si, draft.show);
  };
  const writeWithAi = async () => {                   // the edit still waiting goes into the text too
    await flush();
    setDraft(null); setSel(null); clock.pause(); setAiOpen(true);
  };
  const song = show && songOf(s, show);
  useEffect(() => { if (song) call("lights.song_peaks", songId(song)); }, [songId(song), song && song.path]);
  const songMs = song ? Math.round(song.seconds * 1000) : 0;
  const total = Math.max(1000, songMs, show ? Math.max(...LANES.map((k) => laneLen(show[k]))) : 0);
  const src = song ? mediaUrl(song.path) : "";
  const missingWhy = show && show.slot != null ? (s.song_missing || {})[String(show.slot)] || "" : "";   // PAD-1068
  const clock = useClock(total, audioRef, src);

  // PAD-2731: a show made from its song, or written with AI, grows on the timeline before it stands there finished
  const grow = useGrow({ g: s.grow, si, shows, project: s.project, lanes: LANES, show, song: !!song,
                         busy: aiOpen, away: !!gameShow || !!recShow || !!draft });
  const tl = grow ? grow.show : show;                 // the steps on the timeline: the old ones till the new ones land
  const tlTotal = grow ? Math.max(1000, songMs, ...LANES.map((k) => laneLen(tl[k]))) : total;

  const edit = (fn, nextSel) => {
    const d = clone(show);
    fn(d);
    setDraft({ si, show: d });
    if (nextSel !== undefined) setSel(nextSel);
    clearTimeout(timer.current);
    timer.current = setTimeout(() => call("lights.save_show", si, d), 350);
  };
  const addStep = (lane) => edit((d) => {
    const l = d[LANES[lane]];
    l.push(l.length ? clone(l[l.length - 1]) : { fx: "solid", ms: 2000, a: "#ff3000", b: "#000000", rate: 0, blend: 0 });
  }, { lane, i: (show[LANES[lane]] || []).length });
  // PAD-2675: the right side starts as the left's steps, so nothing changes until one of them is
  const apart = (lane, on) => edit((d) => {
    if (on) d[LANES[lane + RIGHT]] = clone(d[LANES[lane]] || []);
    else delete d[LANES[lane + RIGHT]];
    if (isTiered(d, lane)) { if (on) d[LANES[BOTTOM + 1]] = clone(d[LANES[BOTTOM]]); else delete d[LANES[BOTTOM + 1]]; }
  }, !on && sel && isRight(sel.lane) && baseOf(sel.lane) === lane ? null : undefined);
  // PAD-2677: the bottom speakers start as the top ones' steps, on each side that is apart
  const tiers = (on) => edit((d) => {
    for (const [top, bottom] of [[1, BOTTOM], [1 + RIGHT, BOTTOM + 1]]) {
      if (on && Array.isArray(d[LANES[top]])) d[LANES[bottom]] = clone(d[LANES[top]]);
      else delete d[LANES[bottom]];
    }
  }, !on && sel && sel.lane >= BOTTOM ? null : undefined);
  const split = () => {
    if (!sel) return;
    const l = show[LANES[sel.lane]] || [];
    let at = 0, i = 0;
    for (; i < l.length; i++) { if (clock.t < at + l[i].ms) break; at += l[i].ms; }
    if (i >= l.length) return;
    const cut = Math.round(clock.t - at);
    if (cut < 20 || l[i].ms - cut < 20) return;
    edit((d) => {
      const a = d[LANES[sel.lane]][i], b = clone(a);
      a.ms = cut; b.ms -= cut; a.blend = Math.min(a.blend || 0, a.ms); b.blend = Math.min(b.blend || 0, b.ms);
      d[LANES[sel.lane]].splice(i + 1, 0, b);
    }, { lane: sel.lane, i: i + 1 });
  };
  // PAD-1516: below the ready-made ones, the shows of the other projects the app knows, to copy in
  const fromOthers = (others) => {
    const copy = (f, which) => call("lights.copy_in", f, which).then((i) => { if (i >= 0) setPick(i); });
    const items = [];
    for (const p of others) {
      const ok = p.shows.filter((x) => !x.stays);
      items.push({ header: `${p.name} · ${p.game}` });
      if (ok.length > 1) items.push({ label: `Every show (${ok.length})`, title: p.same ? TIP.copySame : TIP.copyOther,
                                      onClick: () => copy(p.folder, null) });
      for (const x of p.shows) items.push({ label: x.name, disabled: !!x.stays || shows.length >= s.max,
                                            title: x.stays ? `Stays in ${p.name}: ${x.stays}.` : p.same ? TIP.copySame : TIP.copyOther,
                                            onClick: () => copy(p.folder, [x.i]) });
    }
    return items.length ? { label: "From another project", submenu: items }
                        : { label: "From another project", disabled: true, title: TIP.noOthers };
  };
  const recMenu = (e) => openMenu(e.currentTarget, [
    { label: "Bring in the attract lights", title: TIP.attract, disabled: shows.length >= s.max, onClick: () => flush().then(() => call("lights.attract_lights")) },
    { header: "Record the game's lights for" },
    ...[[30, "30 seconds"], [60, "1 minute"], [120, "2 minutes"]].map(([n, label]) => ({ label, title: TIP.record,
      onClick: () => call("lights.record", n) }))]);
  const newMenu = (e) => {
    const at = e.currentTarget;
    call("lights.other_shows").catch(() => []).then((others) => openMenu(at, [
      ...(s.presets || []).map((p) => ({
        label: p.key === "blank" ? "Blank" : `From “${p.label}”`,
        onClick: () => call("lights.new_show", p.key, show ? withId(show) || null : null).then((i) => { if (i >= 0) setPick(i); }) })),
      { label: "Blank pattern, light by light", title: TIP.newPattern, onClick: () => call("lights.new_pattern", "Pattern", 2000).then((x) => made(x)) },
      { sep: true }, ...(s.maker ? [] : [fromOthers(others || [])]),
      { label: "From a file…", title: TIP.fromFile, disabled: shows.length >= s.max,
        onClick: () => flush().then(() => call("lights.load_file")).then((i) => { if (i >= 0) { setPick(i); setStockPick(null); setRecPick(null); } }) }]));
  };
  const saveMenu = (e) => openMenu(e.currentTarget, [      // PAD-2676
    { label: "This show", disabled: !saved || !!gameShow || !!recShow, onClick: () => flush().then(() => call("lights.save_file", [si])) },
    { label: `Every show (${shows.length})`, onClick: () => flush().then(() => call("lights.save_file", null)) }]);

  const head = html`<${PageHead} title=${(s.maker && s.maker.page) || "Expression lights"} sub=${s.intro}>
    ${shows.length ? html`<${Chip} kind="acc"><${Roll}>${shows.length} of ${s.max} shows<//><//>` : null}
    <${Button} icon="refresh" disabled=${s.reading} onClick=${() => call("lights.refresh")}>Read again<//>
    <${Button} kind="primary" icon="play" disabled=${!s.available || s.running || !shows.length} title=${s.maker ? MAKER_TIP.tryit : TIP.tryit}
      onClick=${() => call("lights.try_it")}>Run in emulator<//>
  <//>`;
  if (s.reading && !(s.lights || []).length) {
    return html`<div class="page xl-page">${head}<${SkelBody} ns="lights" text="Reading the cabinet's lights off the card…" /></div>`;
  }
  if (!s.available) {
    return html`<div class="page xl-page">${head}<${Empty} title=${s.addable ? "No expression lights of its own" : "Nothing to light here"}
      icon="info" action=${s.addable ? html`<${AddCabinet} s=${s} />` : null}>${s.why}<//></div>`;
  }
  const editor = openIn(s.project, (s.lights || []).length);
  if (editor) {                                       // PAD-2683: one pattern, light by light, over the whole page
    const pageHead = (s.maker && s.maker.page) || "Expression lights";
    return html`<div class="page xl-page"><${PageHead} title=${pageHead} sub="Change a pattern one light at a time." />
      <${FramesEditor} key=${s.project} s=${s} e=${editor} at=${placeOf(editor.name, editor.step) || placeOf(editor.from, editor.step)} songs=${(id) => (s.songs || []).find((x) => songId(x) === id) || null}
        shows=${(name) => ((s.recs || []).find((x) => x.name === name) || {}).shows || 0} onNamed=${named}
        onClose=${() => { closeIn(s.project); setOpened((n) => n + 1); }} /></div>`;
  }
  const probs = (s.problems || [])[si] || [];
  return html`<div class="page xl-page">
    ${head}
    ${s.insider ? html`<${Note}>${s.insider}<//>` : null}
    ${s.addable && (s.added || {}).on ? html`<${AddedBar} s=${s} />` : null}
    <div class="xl-cols">
      <${Card} title="Shows" cls="xl-list">
        <div class="list" role="listbox" aria-label=${s.maker ? "The game's light shows" : "The project's expression light shows"}>
          ${shows.map((x, i) => {
            const sg = songOf(s, x);
            return html`<button type="button" key=${i} data-ak=${i} role="option" aria-selected=${i === si} class=${cx("li xl-li", i === si && "sel")}
              onClick=${() => { setPick(i); setStockPick(null); setRecPick(null); clock.stop(); }}>
              <span class="xl-li-name ellip">${x.name}</span>
              <span class="small muted ellip">${sg ? sg.name : (whenOf(s, x) || {}).label || "no song"} · ${secs(x.length || 0)}</span>
              ${((s.problems || [])[i] || []).length ? html`<span class="warn-ink small">!</span>` : null}
            </button>`;
          })}
          ${!shows.length ? html`<div class="small muted">No shows yet. New show… makes one: pick what it plays with, then its steps.</div>` : null}
        </div>
        ${(s.stock || []).length ? html`<div class="xl-stock-hd small muted">The game's own</div>
          <div class="list xl-stock" role="listbox" aria-label="The game's own expression light shows">
            ${s.stock.map((x) => html`<button type="button" key=${x.req} role="option" aria-selected=${!!stockPick && stockPick.req === x.req}
              class=${cx("li xl-li xl-li-game", stockPick && stockPick.req === x.req && "sel")} ...${tip(TIP.stock)}
              onClick=${() => { setStockPick({ req: x.req, set: (stockPick && stockPick.set) || "original" }); setRecPick(null); setSel(null); clock.stop(); }}>
              <span class="xl-li-name ellip">${stockName(s, x)}</span>
              <span class="small muted ellip">the game's · ${secs(x.ms)}</span>
            </button>`)}
          </div>` : s.stock_why ? html`<div class="small muted xl-stock-hd">${s.stock_why}</div>` : null}
        ${[["pattern", "Patterns", "Your light by light patterns"], ["", "Recorded", "Recordings of the game's own lights"]].map(([kind, head, aria]) => {
          const got = (s.recs || []).filter((x) => (x.kind === "pattern") === (kind === "pattern"));
          return got.length ? html`<div class="xl-stock-hd small muted">${head}</div>
          <div class="list xl-stock" role="listbox" aria-label=${aria}>
            ${got.map((x) => html`<button type="button" key=${x.name} role="option" aria-selected=${recPick === x.name}
              class=${cx("li xl-li xl-li-game", recPick === x.name && "sel")} ...${tip(kind ? TIP.patPick : TIP.recPick)}
              onClick=${() => { setRecPick(x.name); setStockPick(null); setSel(null); clock.stop(); }}>
              <span class="xl-li-name ellip">${x.name}</span>
              <span class="small muted ellip">${kind ? "pattern" : "recorded"} · ${secs(x.seconds * 1000)}</span>
            </button>`)}
          </div>` : null; })}
        ${s.rec_note ? html`<div class="small muted xl-stock-hd">${s.rec_note}</div>` : null}
        <div class="row xl-list-acts">
          <${Button} size="sm" kind="primary" icon="plus" iconRight="down" disabled=${shows.length >= s.max} title=${TIP.newShow} onClick=${newMenu}>New show<//>
          ${s.maker ? null : html`<${Button} size="sm" icon=${s.recording ? undefined : "video"} disabled=${!!s.recording || !s.lights || !s.lights.length} title=${TIP.record} onClick=${recMenu}>${s.recording ? html`<${Spinner} /> Recording` : "Record"}<//>`}
          <${Button} size="sm" disabled=${!saved || !!gameShow || !!recShow} title=${TIP.dup} onClick=${() => call("lights.duplicate", si).then((i) => { if (i >= 0) setPick(i); })}>Duplicate<//>
          <${Button} size="sm" kind="ghost" icon="trash" disabled=${!saved || !!gameShow || !!recShow} title=${TIP.del} onClick=${() => call("lights.delete", si)} />
          <${Button} size="sm" icon="save" iconRight="down" disabled=${!shows.length} title=${shows.length ? TIP.saveFile : TIP.saveNone} onClick=${saveMenu}>Save to file<//>
        </div>
      <//>
      ${show ? html`<${Card} title="The cabinet" cls="xl-stage">
        ${grow && grow.run ? html`<${GrowCabinet} lights=${s.lights || []} show=${saved} lanes=${LANES} run=${grow.run}
            game=${framesColour(s.lights || [], s.stock_meta, frames, s.recs, recFrames)} label="The cabinet's expression lights, playing the show" />`
          : html`<${Cabinet} lights=${s.lights || []} show=${tl} t=${clock.t} meta=${s.stock_meta} frames=${frames} recs=${s.recs} recFrames=${recFrames} />`}
        <audio ref=${audioRef} src=${src || undefined} preload="auto" />
        <div class="row xl-transport">
          <${Button} size="sm" kind="primary" icon=${clock.playing ? "pause" : "play"} title=${TIP.play}
            onClick=${() => (clock.playing ? clock.pause() : clock.play())}>${clock.playing ? "Pause" : "Play"}<//>
          <${Button} size="sm" kind="ghost" icon="stop" title=${TIP.stop} onClick=${clock.stop} />
          <input type="range" class="xl-scrub" min="0" max=${total} step="10" value=${Math.floor(clock.t)} ...${tip(TIP.scrub)}
            onInput=${(e) => clock.seek(Number(e.target.value))} />
          <span class="mono small xl-clock">${secs(clock.t)} / ${secs(total)}</span>
        </div>
        ${!song ? html`<span class="small muted">${(gameShow && missingWhy) || (whenOf(s, show) ? "No song goes with it, so it plays here without sound." : "Pick the show's song to hear it with the lights.")}</span>` : null}
      <//>
      ${gameShow ? html`<${Card} title="The game's own show" cls="xl-edit">
        <div class="xl-grid">
          <span class="lbl">Song</span><span>${gameShow.name}${song ? "" : html` <span class="small muted">(not one of this project's songs)</span>`}</span>
          ${twoSets(s) ? html`<span class="lbl">Show</span>
          <span class="row xl-inl">${["original", "remix"].map((k) => html`<${Button} key=${k} size="sm" kind=${stockPick.set === k ? "primary" : ""}
            title=${TIP.stockSet[k]} onClick=${() => setStockPick({ req: stockPick.req, set: k })}>${SET_WORD[k]}<//>`)}</span>` : null}
          <span class="lbl">Lasts</span><span>${secs(stockShow.ms)}</span>
          <span class="lbl"></span>
          <span class="row xl-inl"><${Button} size="sm" kind="primary" icon="plus" disabled=${shows.length >= s.max} title=${TIP.fromStock}
            onClick=${() => call("lights.from_stock", stockPick.req, stockPick.set).then((i) => { if (i >= 0) { setStockPick(null); setPick(i); clock.stop(); } })}>Make it a show of mine<//>
            <${Button} size="sm" icon="edit" disabled=${baking || !!want || shows.length >= s.max} title=${TIP.framesStock}
              onClick=${() => { setBaking(true); call("lights.stock_pattern", stockPick.req, stockPick.set, 0, null, "", true).then((x) => made(x, x && x.ok ? { si: x.show, lane: null } : null)).finally(() => setBaking(false)); }}>Edit its lights<//>
            ${baking || want ? html`<${Spinner} />` : null}</span>
        </div>
        ${oops ? html`<${Note} kind="warn">${oops}<//>` : null}
        <${PartPicker} key=${`${stockPick.req}:${stockPick.set}`} total=${stockShow.ms} t=${clock.t}
          save=${(a, b, name) => call("lights.stock_pattern", stockPick.req, stockPick.set, a, b, name)} />
        <${Note}>This is the game's own show, as the machine plays it with this song. Everything you make from it is a copy, so the game's own stays as it is.<//>
        <div class="xl-tl">
          <div class="xl-tl-wave"><${Wave} peaks=${song && ((s.peaks || {})[songId(song)] || {}).v} /></div>
          ${lanesOf(s).map(([k, lane]) => html`<div key=${k} class="xl-tl-row">
            <span class="xl-tl-lbl small">${laneWord(s, lane)}</span>
            <${Lane} s=${s} lane=${lane} steps=${show[k] || []} total=${total} sel=${null} t=${clock.t} onSel=${() => {}} onSeek=${clock.seek} />
          </div>`)}
        </div>
      <//>` : recShow ? html`<${Card} title=${isPattern ? "A pattern of yours" : "A recording of the game's lights"} cls="xl-edit">
        <div class="xl-grid">
          ${isPattern ? html`<span class="lbl" ...${tip(TIP.patName)}>Name</span>
          <${Field} key=${rec.name} sm value=${rec.name} title=${TIP.patName} maxLength=${40} onCommit=${(v) => { if (v.trim() && v.trim() !== rec.name) flush().then(() => call("lights.rename_pattern", rec.name, v.trim()))
            .then((x) => { if (x && x.ok) setRecPick(x.name); else setOops((x && x.problem) || "It could not be renamed."); }); }} />
          ${rec.source ? html`<span class="lbl">Made from</span><span>${rec.source}</span>` : null}
          <span class="lbl">Played by</span><span>${rec.shows === 1 ? "one show" : rec.shows ? `${rec.shows} shows` : "no show yet"}</span>`
          : html`<span class="lbl">Recorded</span><span>${rec.source || "the game"}: ${rec.speakers} speaker light(s), ${rec.blades} blade pixel(s)</span>`}
          <span class="lbl">Lasts</span><span>${secs(rec.seconds * 1000)}</span>
          <span class="lbl"></span>
          <span class="row xl-inl"><${Button} size="sm" kind=${isPattern ? "primary" : ""} icon="edit" disabled=${!!want} title=${isPattern ? TIP.frames : TIP.framesRec} onClick=${() => setWant({ name: rec.name, step: null })}>Edit its lights<//>
            <${Button} size="sm" kind=${isPattern ? "" : "primary"} icon="plus" disabled=${shows.length >= s.max} title=${isPattern ? TIP.patShow : TIP.fromRec}
            onClick=${() => call("lights.from_rec", rec.name).then((i) => { if (i >= 0) { setRecPick(null); setPick(i); clock.stop(); } })}>Make it a show of mine<//>
            <${Button} size="sm" icon="save" title=${TIP.patSave} onClick=${() => call("lights.save_pattern_file", rec.name)}>Save to file…<//>
            <${Button} size="sm" kind="ghost" icon="trash" title=${TIP.recDel} onClick=${() => call("lights.delete_rec", rec.name).then(() => setRecPick(null))}>Delete<//></span>
        </div>
        ${oops ? html`<${Note} kind="warn">${oops}<//>` : null}
        <${PartPicker} key=${rec.name} total=${rec.period * rec.frames} t=${clock.t} save=${(a, b, name) => call("lights.cut_pattern", rec.name, a, b, name)} />
        ${isPattern ? null : html`<${Note}>What the game showed on its cabinet lights while it was recorded in the emulator, played here on this cabinet's lights. Make it a show of yours to put it with a song, attract mode or a game. Copied to another game's project, it plays on that cabinet's lights.<//>`}
      <//>` : html`<${Card} title="Show" cls="xl-edit">
        <div class="xl-grid">
          <span class="lbl" ...${tip(TIP.name)}>Name</span>
          <${Field} sm value=${show.name} title=${TIP.name} onCommit=${(v) => edit((d) => { d.name = String(v).slice(0, (s.limits || {}).name || 31); })} />
          <span class="lbl" ...${tip(s.maker ? TIP.song : TIP.when)}>Plays with</span>
          <${SearchSelect} value=${withId(show)} width=${320} title=${s.maker ? TIP.song : TIP.when} label="Plays with" ...${FIND_SONG}
            options=${[{ value: "", label: (s.whens || []).length ? "(pick one)" : "(pick a song)" }, ...(s.whens || []).map((w) => ({ value: w.key, label: w.label })), ...(s.songs || []).map((g) => ({ value: songId(g),
              label: `${g.name}${g.seconds ? ` (${secs(g.seconds * 1000)})` : ""}${g.replaced ? " - replaced: " + g.file : ""}` }))]}
            onChange=${(v) => edit((d) => {
              const g = (s.songs || []).find((x) => songId(x) === v);
              delete d.ver; delete d.file; delete d.when;
              if ((s.whens || []).some((w) => w.key === v)) { d.when = v; d.slot = null; return; }
              d.slot = v === "" ? null : g ? g.slot : parseInt(v, 10);
              if (g && g.ver) { d.ver = g.ver; d.file = g.file; }
            })} />
          <span class="lbl"></span>
          <span class="row xl-inl">
            <${Button} size="sm" kind="primary" icon="music" iconRight="down" disabled=${!song || s.making} title=${TIP.auto}
              onClick=${(e) => openMenu(e.currentTarget, (s.styles || []).map((st) => ({ label: st.label,
                onClick: () => { clearTimeout(timer.current); setDraft(null); setSel(null); call("lights.auto_show", si, st.key); } })))}>
              ${s.making ? "Listening…" : "Make it from the song"}<//>
            <${Button} size="sm" icon="edit" disabled=${!!s.making} title=${TIP.ai} onClick=${writeWithAi}>Write with AI…<//>
          </span>
          ${s.auto_note ? html`<span class="lbl"></span><span class="small muted">${s.auto_note}</span>` : null}
          <span class="lbl"></span>
          <${Check} checked=${!!show.loop} label="Start again when its steps are over" title=${show.when ? TIP.loopWhen : TIP.loop} onChange=${(v) => edit((d) => { d.loop = !!v; })} />
        </div>
        ${probs.map((p) => html`<${Note} kind="warn">${p}<//>`)}
        ${oops ? html`<${Note} kind="warn">${oops}<//>` : null}
        ${aiNotes.length ? html`<${Note}>${aiNotes.map((n) => html`<div>${n}</div>`)}<//>` : null}
        ${s.back && s.back.i === si && s.back.project === s.project ? html`<div class="row xl-inl xl-back"><${Button} size="sm" icon="undo" title=${TIP.back}
          onClick=${() => { clearTimeout(timer.current); setDraft(null); setSel(null); setAiNotes([]); call("lights.bring_back", si); }}>Bring back the old steps<//></div>` : null}
        <div class=${cx("xl-tl", grow && grow.run && `xl-growing xl-grow-${grow.stage}`)}>
          <div class="xl-tl-wave"><${Wave} peaks=${song && ((s.peaks || {})[songId(song)] || {}).v} />
            ${grow && grow.run ? html`<${GrowWave} run=${grow.run} peaks=${song && ((s.peaks || {})[songId(song)] || {}).v} total=${tlTotal} />` : null}</div>
          ${lanesOf(s, tl).map(([k, lane]) => html`<div key=${k} class="xl-tl-row">
            <span class="xl-tl-lbl small">${laneWord(s, lane, show)}</span>
            <${Lane} s=${s} show=${tl} lane=${lane} steps=${tl[k] || []} total=${tlTotal} sel=${sel} t=${clock.t} drops=${grow && grow.drops ? grow.drops[k] : null}
              onSel=${(x) => { setSel(x); }} onSeek=${clock.seek} />
            <${Button} size="xs" kind="ghost" icon="plus" title=${TIP.addStep}
              disabled=${(show[k] || []).length >= (s.limits || {}).steps} onClick=${() => addStep(lane)} />
          </div>`)}
          ${sidesOf(s, show).length || hasTiers(s, show) ? html`<div class="row xl-tl-sides">
            ${sidesOf(s, show).map((lane) => html`<${Check} key=${lane} checked=${isSplit(show, lane)} title=${TIP.apart}
              label=${`${laneWord(s, lane)}: left and right apart`} onChange=${(v) => apart(lane, !!v)} />`)}
            ${hasTiers(s, show) ? html`<${Check} checked=${isTiered(show)} title=${TIP.tiers}
              label=${`${laneWord(s, 1)}: top and bottom apart`} onChange=${(v) => tiers(!!v)} />` : null}
          </div>` : null}
          <div class="row xl-tl-acts">
            <${Button} size="sm" icon="edit" disabled=${!sel} title=${TIP.split} onClick=${split}>Split at the playhead<//>
            <span class="small muted">${song ? `${song.name}: ${secs(songMs)}` : ""}</span>
          </div>
        </div>
        ${sel ? html`<${StepCard} s=${s} show=${show} sel=${sel} edit=${edit} onFrames=${editStep} busy=${baking || !!want} />`
          : html`<span class="small muted">Press a step to change it, or + to add one.</span>`}
      <//>`}` : html`<${Card} title="The cabinet" cls="xl-stage"><${Cabinet} lights=${s.lights || []} show=${{ blades: [], speakers: [] }} t=${0} meta=${s.stock_meta} frames=${frames} recs=${s.recs} recFrames=${recFrames} /><//>`}
    </div>
    ${aiOpen && saved ? html`<${WriteWithAi} s=${s} si=${si} show=${saved} onClose=${() => setAiOpen(false)}
      onDone=${(r) => { setAiOpen(false); setPick(r.i); clock.stop(); setAiNotes(Object.assign([...r.notes], { i: r.i })); }} />` : null}
  </div>`;
}

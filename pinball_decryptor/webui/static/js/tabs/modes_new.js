// Making a new mode (PAD-652): New opens a wizard instead of a drop-down. Its first step is
// three tiles, one per way of building a mode, each saying what it takes and what it can do:
// Blocks (recommended), C (recommended to hand to an AI agent) and the form (a playground).
// The second step is that way's own: a name for blocks; a name, an optional brief for an
// agent and the SDK's guide for C; a blank form or the form example (PAD-691: TARGET RUSH on every game).
// PAD-1659: a fourth way, Video mode: a short game on the screen while the ball is held, made and played on the
// Video modes tab (modes.new_video_mode makes it there). PAD-1670: its step offers the starter games (five since PAD-1757) to start from
// (a boat chase with a boss, a thrust flight, a rhythm and button-sequence fight), whole and playable, with placeholder
// art, music, sounds and clips made for PAD; or an empty mode.
// The first-mode page shows the same tiles in place, and a tile there opens the wizard at
// its second step. Python makes the mode (modes.new / example / new_blocks_mode /
// new_code_mode / blocks_example); this only asks.

import { html, useEffect, useRef, useState, Modal, Button, Field, Chip, Note, Icon, Progress, Seg, tip, cx, call, mediaUrl } from "../core/ui.js";
import { Arrive, Said } from "./modes_arrive.js";   // PAD-2658

// The three ways, in the order they are offered. level: how much it asks of a person (1-3).
export const KINDS = [
  { key: "blocks", icon: "blocks", title: "Blocks", badge: "Recommended", badgeKind: "ok",
    pitch: "Snap rules together: when a shot is made, score it; if a count gets high enough, start the mode.",
    level: 2, levelWords: "No coding",
    can: ["Rules of your own: counts, If … else, timers",
          "Light shows, words on screen, callouts, multiball",
          "Eight views of one mode: Blocks, Rule cards, Story, Playfield…"],
    cant: ["Calls the blocks don't have (Edit as C carries on in C)"],
    workIn: "The app turns the blocks into C for you." },
  { key: "c", icon: "edit", title: "C", badge: "Best with an AI agent", badgeKind: "info",
    pitch: "Write the mode in C on the Mode SDK, or have an AI agent write it: the SDK's guide is written for one.",
    level: 3, levelWords: "A programmer, or an AI agent",
    can: ["Everything the Mode SDK can do",
          "Boss fights, hurry-ups, combo chains, wizard modes",
          "A clip, picture, music and calls of its own"],
    cant: ["The app's editors: it is C, edited as text"],
    workIn: "Starts from the SDK's template or a C example." },
  { key: "form", icon: "list", title: "Form", badge: "Playground", badgeKind: "",
    pitch: "The bare minimum: fill in the boxes for a quick mode to play with.",
    level: 1, levelWords: "Anyone",
    can: ["What starts it, how long it runs, points per shot",
          "Its screen, clip, sounds and lights"],
    cant: ["Rules of your own: no counters, no If, no phases"],
    workIn: "Boxes to fill in; nothing to learn." },
  { key: "video", icon: "play", title: "Video mode", badge: "New", badgeKind: "",
    pitch: "A short video game on the screen, played with the flipper buttons and Action while the ball is held.",
    level: 2, levelWords: "No coding",
    can: ["Phases of ready-made game kinds: chase, boss, mash, thrust…",
          "Its own pictures, animations and scrolling backgrounds",
          "Played right here with the keyboard, a gamepad or the mouse"],
    cant: ["Shots and lights on the playfield: it plays while the ball is held"],
    workIn: "Made and played on the Video modes tab." },
];

const KIND = Object.fromEntries(KINDS.map((k) => [k.key, k]));

// why a way can't be used here, or ""
export function kindOff(s, key) {
  if (!s.project) return s.project_label || "Pick a project first.";
  if (key === "video") return "";
  if (key === "form") return s.new_ok || s.ex_ok ? "" : (s.cap_text || s.ex_tip || s.project_label);
  return s.no_port || "";
}

function Level({ n, words }) {
  return html`<div class="nmw-level" ...${tip("How much it asks of you: " + words)}>
    <span class="nmw-level-lbl">Skill</span>
    <span class="nmw-level-bar" aria-hidden="true">${[1, 2, 3].map((i) => html`<span key=${i} class=${cx(i <= n && "on")}></span>`)}</span>
    <span class="nmw-level-words">${words}</span>
  </div>`;
}

export function Tile({ k, off, onPick, compact }) {
  return html`<button type="button" class=${cx("nmw-tile", "nmw-" + k.key, off && "off", compact && "compact")} data-kind=${k.key}
      disabled=${!!off} onClick=${() => onPick(k.key)} ...${off ? tip(off) : {}}>
    <div class="nmw-tile-top">
      <span class="nmw-tile-ic"><${Icon} name=${k.icon} /></span>
      <span class="nmw-tile-title">${k.title}</span>
      ${k.badge ? html`<span class=${cx("nmw-badge", k.badgeKind)}>${k.badge}</span>` : null}
    </div>
    <div class="nmw-pitch">${k.pitch}</div>
    <${Level} n=${k.level} words=${k.levelWords} />
    <ul class="nmw-can">
      ${k.can.map((c) => html`<li key=${c}><${Icon} name="check" /><span>${c}</span></li>`)}
      ${k.cant.map((c) => html`<li key=${c} class="no"><${Icon} name="x" /><span>${c}</span></li>`)}
    </ul>
    <div class="nmw-tile-ft">
      <span class="nmw-work">${off || k.workIn}</span>
      <span class="nmw-go">${off ? null : html`Choose <${Icon} name="right" />`}</span>
    </div>
  </button>`;
}

// The three tiles: the wizard's first step, and the first-mode page's choice. PAD-1384: the JJP tab
// passes its own three (kinds) and says itself why one can't be used (offOf).
export function KindTiles({ s, onPick, compact, kinds = KINDS, offOf = kindOff }) {
  return html`<div class=${cx("nmw-tiles", compact && "compact", kinds.length === 4 && "n4")}>
    ${kinds.map((k) => html`<${Tile} key=${k.key} k=${k} off=${offOf(s, k.key)} onPick=${onPick} compact=${compact} />`)}
  </div>`;
}

export function EnterKey({ onEnter }) {
  const ref = useRef(onEnter);
  ref.current = onEnter;
  useEffect(() => {
    const onKey = (e) => {
      if (e.key !== "Enter" || e.shiftKey || (e.target && e.target.tagName === "TEXTAREA")) return;
      e.preventDefault(); ref.current();
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, []);
  return null;
}

async function copyText(text) {
  try { await navigator.clipboard.writeText(text); return true; } catch (e) { /* fall through */ }
  const ta = document.createElement("textarea");
  ta.value = text; ta.style.position = "fixed"; ta.style.opacity = "0";
  document.body.appendChild(ta); ta.select();
  let ok = false;
  try { ok = document.execCommand("copy"); } catch (e) { ok = false; }
  ta.remove();
  return ok;
}

// What an AI agent is told: the mode's file, the SDK's guide, and what the mode is to do.
// PAD-1410: mpfDoc, when the maker says the game was written in MPF: the porting guide beside the SDK's.
export function agentBrief({ game, file, sdkDoc, brief, mpfDoc }) {
  return [
    `Write a game mode in C for ${game || "this Stern Spike 2 game"}.`,
    brief && brief.trim() ? `What it does: ${brief.trim()}` : "What it does: (describe the mode here)",
    `Its file is ${file}: a copy of the Mode SDK's template, already in the card project. Change only that mode's folder.`,
    `Read ${sdkDoc} top to bottom first, then pad_mode.h and template_mode.c beside it. MODE_SDK.md says how to build the mode and test it in the emulator.`,
    ...(mpfDoc ? [`It ports a game written in the Mission Pinball Framework (MPF: YAML config and Python). Read ${mpfDoc} next: it maps MPF's modes, shots, counters, timers, player and machine variables, ball saves, multiballs, carousels and widgets onto the SDK, with a whole game ported as the worked example.`] : []),
  ].join("\n");
}

export function NameField({ id, name, setName, ask, placeholder }) {
  return html`<div class="stack nmw-name">
    <label class="lbl" for=${id}>${ask || "What is the mode called?"}</label>
    <${Field} id=${id} value=${name} onChange=${setName} placeholder=${placeholder || ""} autoFocus />
  </div>`;
}

// PAD-658: the blocks examples for this card's title (PAD-675: just TARGET RUSH, on every game)
function BlocksExamples({ s, onExample }) {
  const all = s.blocks_examples || [];
  if (!all.length) return null;
  const group = (title, list) => list.length ? html`<div class="stack">
      <div class="nmw-sub">${title}</div>
      <div class="nmw-exlist">${list.map((x) => html`<button type="button" key=${x.name} class="nmw-ex"
          onClick=${() => onExample(x.name)} ...${tip({ head: x.about || x.name, lines: (x.lost || []).length
            ? ["What the blocks lost against its C:", ...x.lost.map((l) => "- " + l)] : [] })}><${Icon} name="blocks" /><span class="ellip">${x.name}</span><${Icon} name="right" /></button>`)}</div>
    </div>` : null;
  return html`<div class="nmw-cols">
    <div class="stack nmw-col">${group("Or start from the example", all.filter((x) => !x.based_on))}</div>
    <div class="stack nmw-col">${group("Or one of the C examples, in blocks", all.filter((x) => x.based_on))}</div>
  </div>`;
}

// PAD-2607: say what the mode should do, and the app writes it (modes.words_start): in blocks, or in the form on a game
// whose modes are only that (w.form, PAD-2630). It makes a mode only
// when it could do all of the sentence; otherwise it says what is missing, with those words marked, and the sentence stays
// for changing. PAD-2658: a mode it made puts itself together under the sentence (w.built; none for a form).
export function WordsBox({ w, name }) {
  const [text, setText] = useState("");
  if (!w || !w.offered) return null;
  const busy = w.state === "work";
  const go = () => { if (text.trim() && !busy) call("modes.words_start", text, name.trim()); };
  return html`<div class="stack nmw-words">
    ${w.state === "made" && w.text ? null : html`<label class="nmw-sub" for="nmw-words">Or say what it should do</label>`}
    ${w.state === "made" && w.text ? html`
      ${w.built ? html`<${Arrive} key=${w.name} text=${w.text} built=${w.built} />` : html`<${Said} text=${w.text} />`}
      <div class="nmw-made"><${Note} kind="ok">
          <div>${w.name} is made.</div>${w.notes.map((m) => html`<div>${m}</div>`)}<//></div>`
    : w.blocked ? html`<${Note} kind="warn">${w.blocked}<//>` : html`
      <textarea id="nmw-words" class="nmw-brief" rows="2" value=${text} disabled=${busy}
        placeholder=${w.example}
        onInput=${(e) => setText(e.currentTarget.value)}
        onKeyDown=${(e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); e.stopPropagation(); go(); } }}></textarea>
      <div class="nmw-words-row">
        ${busy ? html`<${Button} onClick=${() => call("modes.words_cancel")}>Stop<//><span class="small muted">${w.said}</span>`
          : html`<${Button} icon="edit" disabled=${!text.trim()} onClick=${go}
                ...${tip(w.form ? "Fills in a mode's boxes with what you wrote. If a mode here can't do part of it, it makes nothing and says which part."
                  : "Makes a blocks mode that does what you wrote. If it can't do part of it, it makes nothing and says which part.")}>Write it<//>
              <span class="small muted">${w.size ? "The first time, this downloads a " + w.size + " language model (Qwen3-4B, Apache 2.0). It runs on this PC."
                : "Name the shots, points and seconds. It runs on this PC and takes up to a minute."}</span>`}
      </div>
      ${busy && w.pct ? html`<${Progress} pct=${w.pct} />` : null}
      ${busy && w.lines ? html`<pre class="nmw-lines">${w.lines}</pre>` : null}
      ${w.state === "missing" ? html`<div class="nmw-missing"><${Note} kind="warn">
          <div>No mode was made.</div>${(w.lost || []).length ? html`<${Said} text=${w.text} lost=${w.lost} />` : null}${w.missing.map((m) => html`<div>${m}</div>`)}<//></div>` : null}`}
  </div>`;
}

function BlocksStep({ s, name, setName, onExample }) {
  return html`<div class="nmw-step">
    ${(s.words || {}).state === "made" ? null : html`<${NameField} id="nmw-blocks-name" name=${name} setName=${setName} />`}
    <${WordsBox} w=${s.words} name=${name} />
    ${(s.words || {}).state === "made" ? null : html`<div class="nmw-how">
      <div class="nmw-how-row"><span class="nmw-num">1</span><span>It starts as a small working mode on this card's shots: a shot starts it, every shot scores.</span></div>
      <div class="nmw-how-row"><span class="nmw-num">2</span><span>Drag blocks from the left into its rules: when something happens, do this.</span></div>
      <div class="nmw-how-row"><span class="nmw-num">3</span><span>Try it builds it in and plays it in the emulator.</span></div>
    </div>`}
    ${(s.words || {}).state === "made" ? null : html`<${BlocksExamples} s=${s} onExample=${onExample} />`}
  </div>`;
}

// The starter games (PAD-1670), fetched once a session: [{id, title, kind, blurb, phases, preview, looks}]
let STARTERS = null;
export function useStarters() {
  const [list, setList] = useState(STARTERS || []);
  useEffect(() => {
    if (STARTERS) return undefined;
    let live = true;
    Promise.resolve(call("vmodes.starters")).then((r) => { STARTERS = Array.isArray(r) ? r : []; if (live) setList(STARTERS); })
      .catch(() => {});
    return () => { live = false; };
  }, []);
  return list;
}

// The cards' own stylesheet comes with them, whichever tab draws them (PAD-1671: the Video modes tab drew them bare).
const STARTERS_CSS = "/static/css/tabs/starters.css";
if (typeof document !== "undefined" && !document.querySelector(`link[href="${STARTERS_CSS}"]`)) {
  const l = document.createElement("link");
  l.rel = "stylesheet";
  l.href = STARTERS_CSS;
  document.head.appendChild(l);
}

// PAD-1757: the looks the starters' example art comes in ([{id, title, blurb}]: Simple, the drawn shapes, and
// Detailed, pictures generated for PAD), and the one picked, kept for the session: Detailed when there is one.
export function starterLooks(list) {
  const seen = new Map();
  for (const st of list || []) for (const l of st.looks || []) if (!seen.has(l.id)) seen.set(l.id, l);
  return [...seen.values()];
}
let LOOK = null;
export function useStarterLook(list) {
  const all = starterLooks(list);
  const [look, setLook] = useState(LOOK);
  const fallback = all.some((l) => l.id === "detailed") ? "detailed" : (all[0] ? all[0].id : "simple");
  const v = look && all.some((l) => l.id === look) ? look : fallback;
  return [v, (x) => { LOOK = x; setLook(x); }];
}
const lookOf = (st, look) => ((st.looks || []).find((l) => l.id === look) || {});

// The switch between the looks, under the cards: each card's picture follows it, and the mode is made in that look.
export function LookSwitch({ list, look, setLook, label = "Example art" }) {
  const all = starterLooks(list);
  if (all.length < 2) return null;
  return html`<div class="nmw-looks row" style="gap:10px;align-items:center">
    <span class="lbl">${label}</span>
    <${Seg} value=${look} onChange=${setLook} options=${all.map((l) => ({ value: l.id, label: l.title,
      title: l.id === "simple" ? "Plain drawn shapes: easy to see what each picture is, and what to swap"
        : "Painted pictures made for PAD, the same sizes and frames as the drawn ones: the same game, a richer look" }))} />
    <span class="small muted">Either way it is placeholder art; switch any time on the Video modes tab.</span>
  </div>`;
}

// Start from: a starter game or empty. pick: the starter's id, or "" for empty. look: which look's picture each
// card shows (PAD-1757).
export function StarterCards({ list, pick, onPick, compact = false, look = "" }) {
  const card = (st) => html`<button type="button" key=${st.id} data-starter=${st.id}
      class=${cx("nmw-starter", pick === st.id && "on", compact && "compact")} aria-pressed=${pick === st.id}
      onClick=${() => onPick(st.id)} ...${tip({ head: st.title + ": " + st.kind, lines: [st.blurb,
        "Its phases: " + (st.phases || []).map((p) => p.title || p.id).join(", ") + ", with an intro, a win and a loss clip."] })}>
    <span class="nmw-starter-pic">${(lookOf(st, look).preview || st.preview) ? html`<img src=${mediaUrl(lookOf(st, look).preview || st.preview)} alt="" draggable="false" />` : null}</span>
    <span class="nmw-starter-words"><b>${st.title}</b><span class="small muted">${st.kind}</span>
      ${compact ? null : html`<span class="nmw-starter-phases">${(st.phases || []).map((p) => html`<span key=${p.id} class="nmw-starter-phase">${p.title || p.id}</span>`)}</span>`}</span>
  </button>`;
  return html`<div class=${cx("nmw-starters", compact && "compact")} role="group" aria-label="Start from">
    ${list.map(card)}
    <button type="button" data-starter="" class=${cx("nmw-starter", "empty", !pick && "on", compact && "compact")} aria-pressed=${!pick}
        onClick=${() => onPick("")} ...${tip("An empty mode: one blank phase, nothing on the stage. Bring your own pictures in and pick game kinds for its phases.")}>
      <span class="nmw-starter-pic"><${Icon} name="plus" /></span>
      <span class="nmw-starter-words"><b>Empty</b><span class="small muted">Start from nothing</span></span>
    </button>
  </div>`;
}

function VideoStep({ name, setName, starters, starter, setStarter, look, setLook }) {
  const st = starters.find((x) => x.id === starter);
  return html`<div class="nmw-step">
    <div class="nmw-sub">Start from this</div>
    <${StarterCards} list=${starters} pick=${starter} onPick=${setStarter} look=${look} />
    ${st ? html`<${LookSwitch} list=${starters} look=${look} setLook=${setLook} />` : null}
    <${NameField} id="nmw-video-name" name=${name} setName=${setName} placeholder=${st ? st.title : ""} />
    <div class="nmw-how">
      ${st ? html`
        <div class="nmw-how-row"><span class="nmw-num">1</span><span>A copy of ${st.title} goes in this project's modes folder, whole and playable: its phases, its intro, win and loss clips, its music and sounds.</span></div>
        <div class="nmw-how-row"><span class="nmw-num">2</span><span>Its art is placeholder made for PAD. Swap it for your own first: the Video modes tab lists each placeholder with a Swap button.</span></div>
        <div class="nmw-how-row"><span class="nmw-num">3</span><span>Play tries it right there, with the flipper buttons on Left and Right Shift and Action on Space.</span></div>`
      : html`
        <div class="nmw-how-row"><span class="nmw-num">1</span><span>It starts empty in this project's modes folder and opens on the Video modes tab.</span></div>
        <div class="nmw-how-row"><span class="nmw-num">2</span><span>Bring its pictures in there: sprites, sprite sheets, GIFs, backgrounds.</span></div>
        <div class="nmw-how-row"><span class="nmw-num">3</span><span>Play tries it right there, with the flipper buttons on Left and Right Shift and Action on Space.</span></div>`}
    </div>
  </div>`;
}

function CStep({ s, name, setName, brief, setBrief, mpf, setMpf }) {
  return html`<div class="nmw-step">
    <div class="nmw-cols">
      <div class="stack nmw-col">
        <div class="nmw-sub">A blank mode</div>
        <${NameField} id="nmw-c-name" name=${name} setName=${setName} />
        <div class="small muted wrap">A copy of the Mode SDK's template (TARGET RUSH, which uses nearly every call) in this project's modes folder, opened for you.</div>
        <div class="nmw-agent">
          <div class="row"><${Icon} name="star" /><b>With an AI agent</b></div>
          <div class="small muted wrap">Say what the mode should do. Make it and copy for an agent makes the mode, then copies what to tell the agent: its file, the SDK's guide, and this.</div>
          <textarea class="nmw-brief" rows="3" placeholder="A two-minute hurry-up: the ramps light one by one, each pays more than the last…"
            value=${brief} onInput=${(e) => setBrief(e.currentTarget.value)}></textarea>
          <label class="row small nmw-mpf" ...${tip({ head: "A game written in MPF", lines: ["The agent is told to read MPF_PORTING.md too: how MPF's modes, shots, counters, timers, variables, ball saves, multiballs and widgets become the SDK's calls."] })}>
            <input type="checkbox" checked=${mpf} onChange=${(e) => setMpf(e.currentTarget.checked)} />
            It ports a game I wrote in MPF (YAML and Python)</label>
        </div>
      </div>
      <div class="stack nmw-col">
        <div class="nmw-sub">The SDK's guide</div>
        <div class="small muted wrap">Every call a mode can make, what each does on the machine, and how to build and try it.</div>
        <button type="button" class="modes-doc-link small nmw-sdk" ...${tip(s.sdk_doc || "")} onClick=${() => call("modes.open_sdk_doc")}>
          <${Icon} name="file" /> Open MODE_SDK.md, the SDK's guide</button>
        <div class="nmw-sub">From the Mission Pinball Framework</div>
        <div class="small muted wrap">A game written in MPF: its modes, shots, counters, timers, variables and widgets, and the SDK's call for each.</div>
        <button type="button" class="modes-doc-link small nmw-sdk" ...${tip(s.mpf_doc || "")} onClick=${() => call("modes.open_mpf_doc")}>
          <${Icon} name="file" /> Open MPF_PORTING.md, the porting guide</button>
      </div>
    </div>
  </div>`;
}

function FormStep({ s, onBlank, onExample }) {
  const ex = (s.examples || []).filter((x) => !x.code);
  return html`<div class="nmw-step">
    <div class="small muted wrap">A playground: a form mode can't have rules of its own. For more, make it from Blocks.</div>
    <div class="nmw-exgrid">
      <button type="button" class="nmw-ex big" disabled=${!s.new_ok} onClick=${onBlank} ...${s.new_ok ? {} : tip(s.cap_text || s.project_label)}>
        <${Icon} name="plus" /><span class="nmw-ex-words"><b>Blank mode</b><span class="small muted">Start empty and fill in the boxes.</span></span></button>
      ${ex.map((x) => html`<button type="button" key=${x.name} class="nmw-ex big"
          disabled=${!s.ex_ok || x.disabled} onClick=${() => onExample(x.name)}>
        <${Icon} name="play" /><span class="nmw-ex-words"><b>${x.name}</b><span class="small muted">A finished example to play and change.</span></span></button>`)}
    </div>
    ${!ex.length && s.ex_tip ? html`<div class="small dim">${s.ex_tip}</div>` : null}
  </div>`;
}

// The wizard. start: a way's key to open at its second step, or "" for the tiles.
export function NewModeWizard({ s, start = "", onClose: close }) {
  const onClose = () => { if ((s.words || {}).state === "work") call("modes.words_cancel"); close(); };
  const [kind, setKind] = useState(start || "");
  const [name, setName] = useState("");
  const [brief, setBrief] = useState("");
  const [mpf, setMpf] = useState(false);
  const [copied, setCopied] = useState("");
  const starters = useStarters();
  const [starter, setStarter] = useState(null);           // null: not picked yet, so the first starter
  const pickedStarter = starter === null ? (starters[0] ? starters[0].id : "") : starter;
  const starterTitle = (starters.find((x) => x.id === pickedStarter) || {}).title || "";
  const [look, setLook] = useStarterLook(starters);
  const k = KIND[kind];
  const words = (kind === "blocks" && s.words) || {};
  useEffect(() => { if (kind === "blocks") call("modes.words_open"); }, [kind]);
  const named = !!name.trim() || (kind === "video" && !!starterTitle);
  const make = async (agent) => {
    if (words.state === "work" || words.state === "made") return;
    if (kind === "blocks" && named) { call("modes.new_blocks_mode", name.trim()); onClose(); return; }
    if (kind === "video" && named) { call("modes.new_video_mode", name.trim() || starterTitle, pickedStarter || null, look); onClose(); return; }
    if (kind !== "c" || !named) return;
    const file = await call("modes.new_code_mode", name.trim());
    if (agent && file) {
      const ok = await copyText(agentBrief({ game: s.title_label || s.card_label, file, sdkDoc: s.sdk_doc, brief, mpfDoc: mpf ? s.mpf_doc : "" }));
      if (!ok) { setCopied("Could not copy: the mode is made, its file is " + file); return; }
    }
    onClose();
  };
  const back = html`<${Button} kind="ghost" icon="left" onClick=${() => { if (words.state === "work") call("modes.words_cancel"); setKind(""); setCopied(""); }}>Back<//>`;
  const limits = html`<button type="button" class="modes-doc-link small" ...${tip("Opens the Tips for this tab")}
      onClick=${() => call("modes.open_limits_doc")}>What a mode can and can't do</button>`;
  const footer = !k ? html`${limits}<span class="grow"></span><${Button} onClick=${onClose}>Cancel<//>`
    : words.state === "made" ? html`<span class="grow"></span><${Button} kind="primary" icon="blocks" onClick=${onClose}>Show its blocks<//>`
    : kind === "blocks" ? html`${back}<span class="grow"></span><${Button} onClick=${onClose}>Cancel<//>
        <${Button} kind="primary" icon="blocks" disabled=${!named || words.state === "work"} onClick=${() => make(false)}>Make it<//>`
    : kind === "video" ? html`${back}<span class="grow"></span><${Button} onClick=${onClose}>Cancel<//>
        <${Button} kind="primary" icon="play" disabled=${!named} onClick=${() => make(false)}>Make it<//>`
    : kind === "c" ? html`${back}<span class="grow"></span>${copied ? html`<span class="small warn-ink">${copied}</span>` : null}
        <${Button} onClick=${onClose}>Cancel<//>
        <${Button} icon="copy" disabled=${!named} onClick=${() => make(true)}
          title="Makes the mode, then copies what to tell an AI agent: the mode's file, the SDK's guide to read first, and what you said it should do.">Make it and copy for an agent<//>
        <${Button} kind="primary" icon="edit" disabled=${!named} onClick=${() => make(false)}>Make it<//>`
    : html`${back}<span class="grow"></span><${Button} onClick=${onClose}>Cancel<//>`;
  const title = !k ? "New mode" : kind === "form" ? "New mode: Form" : "New mode: " + k.title;
  const pick = (key) => { setKind(key); setCopied(""); };
  return html`<${Modal} title=${title} icon=${k ? k.icon : "plus"} xwide=${!k} wide=${!!k} cls="nmw" onClose=${onClose} footer=${footer}>
    ${!k ? html`<div class="nmw-intro">
        <div class="nmw-lead">How do you want to build it?</div>
        <div class="small muted wrap">Each way makes a mode that plays inside the game, with the game's own scoring, sound, lights and display. A project can mix them.</div>
      </div>
      ${!s.project ? html`<${Note} kind="warn">${s.project_label}<//>` : s.no_port ? html`<${Note} kind="warn">${s.no_port}<//>` : null}
      <${KindTiles} s=${s} onPick=${pick} />`
    : html`<div class="nmw-crumb"><span class=${cx("nmw-tile-ic", "nmw-" + kind)}><${Icon} name=${k.icon} /></span>
        <span class="nmw-pitch">${k.pitch}</span></div>
      ${kind === "blocks" ? html`<${BlocksStep} s=${s} name=${name} setName=${setName}
            onExample=${(n) => { call("modes.blocks_example", n); onClose(); }} />`
        : kind === "video" ? html`<${VideoStep} name=${name} setName=${setName} starters=${starters} starter=${pickedStarter} setStarter=${setStarter} look=${look} setLook=${setLook} />`
        : kind === "c" ? html`<${CStep} s=${s} name=${name} setName=${setName} brief=${brief} setBrief=${setBrief} mpf=${mpf} setMpf=${setMpf} />`
        : html`<${FormStep} s=${s} onBlank=${() => { call("modes.new"); onClose(); }}
            onExample=${(n) => { call("modes.example", n); onClose(); }} />`}`}
    ${k && kind !== "form" ? html`<${EnterKey} onEnter=${() => make(false)} />` : null}
  <//>`;
}

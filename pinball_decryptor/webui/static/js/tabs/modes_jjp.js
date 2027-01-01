// Modes on a Jersey Jack game (PAD-1350): custom modes for the JJP mode SDK. A title's modes are
// one folder of key = value files the runtime reads inside the retail game; this page edits them
// as forms, every name (switches, lamps, lamp groups, sounds, fonts) picked from the title's port
// report, runs the build's own check after each edit, and builds the stock install ISO again
// with the modes in it - or writes a USB stick the game's own Update USB hot fix installs them
// from, no reinstall (PAD-1375).
//
// PAD-1384: three ways to make a mode, as on Stern (modes_new.js): Blocks (the Stern Blocks editor with
// this game's palette: plugins/jjp/block_modes.py writes the C++), C++ against the JJP mode SDK's
// jjp_mode.h, or the form. A blocks or C++ mode has the form too, as its Settings page: start, scoring
// shots, seconds, sounds, lamps and the panel; its code adds rules of its own. Its C++ is built in the
// app's Linux after each change, and the Check card says how that went. The page scrolls as one.
//
// Python (webui/modes_jjp.py) owns every decision; this page renders modes.jjp and edits through
// call(R("set"), key, value).

import { useTurn } from "../core/agentmark.js";
import { useNs } from "../core/store.js";
import { BotButton } from "./modes_bot.js";   // PAD-2579
import { html, useEffect, useRef, useState, Button, Field, PathField, Select, Chip, Note, Empty, Modal, Icon, cx, Twist, tip,
         call, mediaUrl, useEnter, copyText } from "../core/ui.js";
import { Handicap, Difficulty, Coop, Competition, Practice, IdlePause, CoopExtra, ColourBlind, LampColours, SpokenScores, QuietHours, Captions } from "../core/title_options.js";
import { KindTiles, EnterKey, NameField, WordsBox } from "./modes_new.js";
import { NewScript, openProgram, useModeProgram, keepFolds, useEd, useMine, Palette, Workspace, Variables, Timers, Menus, Script, ProgramBar, useFull, FullButton,
         rowMarks, MarkNote, notePaths } from "./modes_blocks.js";
import { CEditor, CodeView, EXT_LANG } from "./modes_script.js";
import { LightShowsView } from "./modes_lightshows.js";
import { PickShots, PlayfieldView } from "./modes_playfield.js";
import { RuleCardsView, StoryView, ShotTableView, TimelineView, NodeGraphView } from "./modes_rules.js";
import { ScriptView } from "./modes_script.js";
import { usedShots, formOf } from "./modes_views.js";
import { LayoutEditor } from "./modes_layout.js";
import { RulesSheetDialog } from "./modes_sheet.js";
import { NotesPage, NOTES_TIP } from "./modes_notes.js";   // PAD-2221
import { ShareMenu, FilmButtons, ShareDialogs } from "./modes_share.js";   // PAD-2485
import { useModeOrder } from "./modes_order.js";   // PAD-2263
import { WatchStrip } from "./modes_watch.js";   // PAD-2392
import { useFolders, NewFolderButton } from "./modes_groups.js";   // PAD-2264
import { useOwnPick, OwnModes, OwnEditor } from "./modes_own.js";   // PAD-2494

// PAD-1417: the page serves Spooky too (webui/modes_spooky.py): its calls go to modes.<ns>_*, the
// namespace of the page on screen (JjpModes: jjp, SpookyModes: spk)
let NS = "jjp";
// PAD-2155: American Pinball (apm) and Dutch Pinball (dpm) pages are the Spooky page (webui/modes_proc.py)
const R = (n) => `modes.${NS}_${n}`;
const set = (k, v) => call(R("set"), k, v);
const words = (v) => String(v || "").split(/[\s,]+/).filter(Boolean);
function useStored(key, init) {          // modes.js's: the page picked last, kept across visits
  const [v, setV] = useState(() => { try { return localStorage.getItem(key) || init; } catch (e) { return init; } });
  const put = (x) => { setV(x); try { localStorage.setItem(key, x); } catch (e) { /* private window */ } };
  return [v, put];
}

// ------------------------------------------------------------------ hearing a game sound
let playing = null;
function Hear({ name, have }) {
  const [on, setOn] = useState(false);
  useEffect(() => () => { if (playing && playing.owner === setOn) { playing.audio.pause(); playing = null; } }, []);
  if (!name || !have || !have.has(name)) return null;
  const toggle = async (e) => {
    e.stopPropagation();
    if (playing) { playing.audio.pause(); playing.owner(false); const was = playing.name; playing = null; if (was === name) return; }
    const path = await call(R("sound_path"), name);
    if (!path) return;
    const audio = new Audio(mediaUrl(path));
    audio.onended = () => { setOn(false); if (playing && playing.audio === audio) playing = null; };
    audio.play().catch(() => setOn(false));
    playing = { audio, owner: setOn, name };
    setOn(true);
  };
  return html`<${Button} size="xs" kind="ghost" icon=${on ? "stop" : "play"} cls="jjpm-hear"
    title=${on ? "Stop" : "Hear " + name} onClick=${toggle}>${on ? "Stop" : "Hear"}<//>`;
}

// ------------------------------------------------------------------ the name picker
// A filtered list of the game's own names: one click picks (a list key adds or removes it).
function Picker({ names, value, multi, split = words, sound, have, onPick, onClose }) {
  const [q, setQ] = useState("");
  const ref = useRef(null);
  useEffect(() => {
    if (ref.current) ref.current.focus();
    const key = (e) => { if (e.key === "Escape") onClose(); };
    window.addEventListener("keydown", key);
    return () => window.removeEventListener("keydown", key);
  }, []);
  const on = new Set(multi ? split(value) : [value]);
  const terms = q.toLowerCase().split(/\s+/).filter(Boolean);
  const hits = (names || []).filter((n) => terms.every((t) => n.toLowerCase().includes(t)));
  const shown = hits.slice(0, 400);
  return html`<div class="jjpm-scrim" onClick=${onClose}>
    <div class="jjpm-picker card" onClick=${(e) => e.stopPropagation()}>
      <div class="row" style="gap:8px">
        <div class="field grow"><input ref=${ref} value=${q} placeholder=${`Search ${(names || []).length} names`}
          spellcheck="false" onInput=${(e) => setQ(e.target.value)} /></div>
        <${Button} size="sm" onClick=${onClose}>Done<//>
      </div>
      <div class="small muted">${hits.length} match${hits.length === 1 ? "" : "es"}${hits.length > shown.length ? `; the first ${shown.length} shown, type more to narrow it` : ""}${sound && have && have.size ? ` - ${have.size} of them can be heard` : ""}</div>
      <div class="jjpm-list">
        ${shown.map((n) => html`<div class=${cx("jjpm-item", on.has(n) && "on")} key=${n} onClick=${() => onPick(n)}>
          <span class="mono grow">${n}</span>${sound ? html`<${Hear} name=${n} have=${have} />` : null}
          ${on.has(n) ? html`<span class="jjpm-tick">✓</span>` : null}
        </div>`)}
      </div>
    </div>
  </div>`;
}

// PAD-2367: the game's own modes can have spaces in their names (Scooby-Doo's), so a list of them has commas
const modeList = (v, names) => {
  const s = (v || "").trim();
  if (s.includes(",") || (names || []).includes(s)) return s.split(",").map((x) => x.trim()).filter(Boolean);
  return words(s);
};
// field: the names are shots with places on the playfield, so they can be picked there too (PAD-2593)
function NamePick({ k, value, names, multi, comma, sound, have, title, inherit, field, onSet }) {
  const [open, setOpen] = useState(false);
  const put = onSet || ((v) => set(k, v));          // a part of a longer key hands its value up (PAD-1376)
  const split = (v) => (comma ? modeList(v, names) : words(v));
  const sep = comma ? ", " : " ";
  const list = multi ? split(value) : (value ? [value] : []);
  const pick = (n) => {
    if (!multi) { put(n); setOpen(false); return; }
    const cur = split(value);
    put((cur.includes(n) ? cur.filter((x) => x !== n) : cur.concat([n])).join(sep));
  };
  const drop = (n) => put(multi ? split(value).filter((x) => x !== n).join(sep) : "");
  return html`<div class="jjpm-pick" data-key=${k}>
    ${list.length ? list.map((n) => html`<span class="jjpm-name" key=${n}><span class="mono">${n}</span>
        ${sound ? html`<${Hear} name=${n} have=${have} />` : null}
        <button type="button" class="jjpm-x" ...${tip("Take it out")} onClick=${() => drop(n)}>×</button></span>`)
      : inherit ? html`<span class="muted small" ...${tip("Set under Every mode of this game")}><span class="mono">${inherit}</span> (every mode)</span>`
      : html`<span class="muted small">none</span>`}
    <${Button} size="xs" cls="jjpm-pick-open" title=${title} onClick=${() => setOpen(true)}>${multi ? "Add…" : (list.length ? "Change…" : "Pick…")}<//>
    ${field ? html`<${PickShots} value=${list} shots=${names || []} rpc=${R("blocks_playfield")} onPick=${pick} />` : null}
    ${open ? html`<${Picker} names=${names} value=${value} multi=${multi} split=${split} sound=${sound} have=${have}
      onPick=${pick} onClose=${() => setOpen(false)} />` : null}
  </div>`;
}

function Colour({ k, value, alpha, dflt }) {
  const v = (value || dflt || "ffffff").replace(/^#/, "");
  const rgb = "#" + (v.slice(0, 6).padEnd(6, "0"));
  const a = v.length >= 8 ? parseInt(v.slice(6, 8), 16) : 255;
  const put = (c, al) => set(k, c.replace(/^#/, "") + (alpha ? (al >= 255 ? "" : al.toString(16).padStart(2, "0")) : ""));
  return html`<div class="row nw" style="gap:8px">
    <label class="modes-swatch"><input type="color" value=${rgb} onChange=${(e) => put(e.target.value, a)} />
      <span class="chip-c" style=${`background:${rgb}`}></span></label>
    <span class="mono small">${v}</span>
    ${alpha ? html`<span class="small muted">see-through</span><input type="range" min="0" max="255" value=${255 - a}
      ...${tip("How much shows through")} onChange=${(e) => put(rgb, 255 - parseInt(e.target.value, 10))} />` : null}
    ${value ? html`<button type="button" class="jjpm-x" ...${tip("Back to the default")} onClick=${() => set(k, "")}>×</button>` : null}
  </div>`;
}

// light_shots (PAD-2493): "<rrggbb> <pattern>", empty = off
const SHOT_PATTERNS = [["solid", "Solid"], ["blink", "Blink"], ["pulse", "Pulse"], ["chase", "Chase"]];
function LightShots({ k, value }) {
  const w = words(value || "");
  const rgb = "#" + (w[0] || "ff8000").replace(/^#/, ""), pat = w[1] || "blink";
  const put = (c, p) => set(k, c.replace(/^#/, "") + " " + p);
  return html`<div class="row nw" style="gap:8px">
    <${Select} sm value=${value ? pat : ""} options=${[{ value: "", label: "Off" }].concat(SHOT_PATTERNS.map(([v, label]) => ({ value: v, label })))}
      onChange=${(p) => (p ? put(rgb, p) : set(k, ""))} />
    ${value ? html`<label class="modes-swatch"><input type="color" value=${rgb} onChange=${(e) => put(e.target.value, pat)} />
      <span class="chip-c" style=${`background:${rgb}`}></span></label><span class="mono small">${rgb.slice(1)}</span>` : null}
  </div>`;
}

// ------------------------------------------------------------------ balls and coils (PAD-1376)
// The runtime's keys of several words (MODES.md "Mode keys"), each word its own input: the coils
// picked from the title's port report (only those a mode may pulse, or hold), numbers in their
// ranges. Any part changed writes the whole line back; no first part (balls, coil, switch) clears it.
const isNum = (w) => /^\d+$/.test(w);
const line = (...parts) => parts.filter((p) => p !== "" && p != null).join(" ");

function Num({ value, placeholder, min, max, unit, width = 90, onSet, title }) {
  return html`<span class="jjpm-num" ...${title ? tip(title) : {}}><${Field} sm type="number" inputCls="num" width=${width}
    value=${value || ""} min=${min} max=${max} placeholder=${placeholder || ""} onChange=${() => {}}
    onCommit=${(v) => onSet(String(v || "").trim())} />${unit ? html`<span class="small muted">${unit}</span>` : null}</span>`;
}

function BallCoil({ k, kind, value, j }) {
  const names = j.names || {};
  const w = words(value);
  const put = (v) => set(k, v);
  if (kind === "multiball") {                      // <balls 2-6> [ball save s 0-120]
    const [balls = "", save = ""] = w;
    return html`<div class="row nw jjpm-parts">
      <${Select} sm value=${balls} onChange=${(v) => put(v ? line(v, save) : "")}
        options=${[{ value: "", label: "none" }].concat([2, 3, 4, 5, 6].map((n) => ({ value: String(n), label: `${n} balls in play` })))} />
      ${balls ? html`<span class="small muted">ball save</span>
        <${Num} value=${save} placeholder="10" min="0" max="120" unit="s" title="Drained balls are served back for this long (10 s when empty)"
          onSet=${(v) => put(line(balls, v))} />` : null}
    </div>`;
  }
  if (kind === "ball_save") {
    return html`<div class="row nw jjpm-parts"><${Num} value=${value} placeholder="none" min="1" max="120" unit="s"
      title="A ball that drains in this time after the start is served back (1-120 s)" onSet=${put} /></div>`;
  }
  if (kind === "add_ball") {                       // <switches> [times 1-6]
    const times = w.length > 1 && isNum(w[w.length - 1]) ? w[w.length - 1] : "";
    const sw = (times ? w.slice(0, -1) : w).join(" ");
    return html`<div class="row wrap jjpm-parts">
      <${NamePick} k=${k} value=${sw} names=${names.switches} multi field=${j.field_shots} title="The game's switches"
        onSet=${(v) => put(v ? line(v, times) : "")} />
      ${sw ? html`<span class="small muted">up to</span><${Num} value=${times} placeholder="1" min="1" max="6" width=${70} unit="times a run"
        onSet=${(v) => put(line(sw, v))} />` : null}
    </div>`;
  }
  if (kind === "coil_pulse") {                     // <coil> [ms]
    const [coil = "", ms = ""] = w;
    return html`<div class="row wrap jjpm-parts">
      <${NamePick} k=${k} value=${coil} names=${names.coil_pulse || []} title="The game's coils a mode may fire"
        onSet=${(v) => put(v ? line(v, ms) : "")} />
      ${coil ? html`<${Num} value=${ms} placeholder="own pulse" min="1" max="1000" width=${110} unit="ms"
        title="Shorter than the coil's own pulse only; empty is its own" onSet=${(v) => put(line(coil, v))} />` : null}
    </div>`;
  }
  if (kind === "coil_hold") {                      // <coil> <ms 100-5000> [power 1-16 of 32]
    const [coil = "", ms = "", power = ""] = w;
    const off = (j.title_cfg || {}).coil_holds !== "on";
    return html`<div class="jjpm-parts">
      <div class="row wrap" style="gap:8px">
        <${NamePick} k=${k} value=${coil} names=${names.coil_hold || []}
          title="The game's coils built to stay on: magnets, diverters, posts, gates, the shaker, lights"
          onSet=${(v) => put(v ? line(v, ms || "1000", power) : "")} />
        ${coil ? html`<span class="small muted">for</span>
          <${Num} value=${ms} min="100" max="5000" width=${90} unit="ms" title="100-5000 ms"
            onSet=${(v) => put(line(coil, v || "1000", power))} />
          <span class="small muted">at</span>
          <${Select} sm value=${power} onChange=${(v) => put(line(coil, ms || "1000", v))}
            options=${[{ value: "", label: "8 of 32 (default)" }].concat(Array.from({ length: 16 }, (_, i) => ({ value: String(i + 1), label: `${i + 1} of 32` })))} />
          <span class="small muted">power</span>` : null}
      </div>
      ${coil && off ? html`<div class="small warn-ink">Off on this game until Every mode of this game sets Coil holds on this title to on (after watching it on the machine).</div>` : null}
    </div>`;
  }
  if (kind === "hold_on") return html`<${HoldOn} k=${k} value=${value} names=${names} field=${j.field_shots} />`;
  if (kind === "multiball_on") return html`<${MultiballOn} k=${k} value=${value} names=${names} field=${j.field_shots} />`;
  if (kind === "game_sounds") return html`<${GameSounds} k=${k} value=${value} />`;
  if (kind === "music_duck") return html`<${MusicDuck} k=${k} value=${value} />`;
  return null;
}
// multiball_on (PAD-1971): switches of its own, or code (its code serves the balls with jm_multiball)
function MultiballOn({ k, value, names, field }) {
  const [pickSw, setPickSw] = useState(false);
  const how = !value ? (pickSw ? "switches" : "") : (value === "code" ? "code" : "switches");
  const choose = (v) => {
    setPickSw(v === "switches");
    if (v !== "switches") set(k, v);
    else if (how !== "switches") set(k, "");
  };
  return html`<div class="row wrap jjpm-parts">
    <${Select} sm value=${how} onChange=${choose}
      options=${[{ value: "", label: "(default: at the start)" }, { value: "switches", label: "when the ball hits a switch" },
                 { value: "code", label: "when its code says" }]} />
    ${how === "switches" ? html`<${NamePick} k=${k} value=${value} names=${names.switches} multi field=${field} title="The game's switches" />` : null}
  </div>`;
}
// game_sounds (PAD-1971): all | none | the channels heard; the mode's own sounds always play
const GAME_SOUNDS = [["fx", "Effects"], ["speech", "Speech"], ["fanfare", "Fanfares"]];
function GameSounds({ k, value }) {
  const v = (value || "all").trim();
  const on = new Set(v === "all" ? GAME_SOUNDS.map((g) => g[0]) : v === "none" ? [] : words(v).map((w) => w.replace(/^effects$/, "fx").replace(/^fanfares$/, "fanfare")));
  const flip = (w) => {
    const next = GAME_SOUNDS.map((g) => g[0]).filter((x) => (x === w ? !on.has(x) : on.has(x)));
    set(k, next.length === GAME_SOUNDS.length ? "" : next.length ? next.join(" ") : "none");
  };
  return html`<div class="row nw jjpm-parts" ...${tip("Untick the game's own sounds that should stay quiet while this mode runs. Its own music and sounds always play.")}>
    ${GAME_SOUNDS.map(([w, label]) => html`<label class="row nw small" style="gap:4px" key=${w}>
      <input type="checkbox" checked=${on.has(w)} onChange=${() => flip(w)} />${label}</label>`)}
  </div>`;
}
// music_duck (PAD-1982): game | light | none | a percent 0-100
function MusicDuck({ k, value }) {
  const v = (value || "").trim();
  const [pickPct, setPickPct] = useState(false);
  const how = !v ? (pickPct ? "pct" : "") : (v === "game" || v === "light" || v === "none" ? v : "pct");
  const choose = (c) => { setPickPct(c === "pct"); if (c !== "pct") set(k, c); };
  return html`<div class="row nw jjpm-parts" ...${tip("How far the game's music dips while a callout or fanfare plays. The game's own dip is the default. A share is how much of the music stays, 0 to 100%.")}>
    <${Select} sm value=${how} onChange=${choose}
      options=${[{ value: "", label: "(default: the game's own dip)" }, { value: "game", label: "the game's own dip" },
                 { value: "light", label: "a small dip" }, { value: "none", label: "no dip" }, { value: "pct", label: "keep a share of the music" }]} />
    ${how === "pct" ? html`<${Field} sm value=${/^\d+$/.test(v) ? v : ""} width=${90} type="number" inputCls="num" placeholder="% kept"
        onChange=${() => {}} onCommit=${(n) => set(k, String(Math.max(0, Math.min(100, parseInt(n, 10) || 0))))} />` : null}
  </div>`;
}
// coil_hold_on: shots | start | switches; "switches of its own" stays picked while none is chosen yet
function HoldOn({ k, value, names, field }) {
  const [pickSw, setPickSw] = useState(false);
  const how = !value ? (pickSw ? "switches" : "") : (value === "shots" || value === "start" ? value : "switches");
  const choose = (v) => {
    setPickSw(v === "switches");
    if (v !== "switches") set(k, v);
    else if (how !== "switches") set(k, "");
  };
  return html`<div class="row wrap jjpm-parts">
    <${Select} sm value=${how} onChange=${choose}
      options=${[{ value: "", label: "(default: each scoring shot)" }, { value: "shots", label: "each scoring shot" },
                 { value: "start", label: "the mode's start" }, { value: "switches", label: "switches of its own" }]} />
    ${how === "switches" ? html`<${NamePick} k=${k} value=${value} names=${names.switches} multi field=${field} title="The game's switches" />` : null}
  </div>`;
}
const BALL_COIL = new Set(["multiball", "ball_save", "add_ball", "coil_pulse", "coil_hold", "hold_on", "multiball_on", "game_sounds", "music_duck"]);
// PAD-1508: keys given on several lines (one rule a line), and what a line looks like
const LINES = { shot_lamp: "switch_name lamp_name lamp_name", shot_points: "switch_name 5000000", start_also: "switch_name 2", sound_at: "10 sound_name",
  screen_move: "sp_brat_charlie 5 -3 1.2", screen_hide: "sp_camera_disabled",
  setting: "speed | HOW FAST | Slow, Normal, Fast | Normal",   // PAD-2019, PAD-2367
  progress: "BoxingMode pane_boxing.png pane_boxing_grey.png", online: "won cities_saved 1" };
function Lines({ k, kind, value }) {
  const lines = (value || "").split("\n").length;
  return html`<textarea class="jjpm-lines mono" rows=${Math.max(2, lines + 1)} spellcheck="false"
    placeholder=${"one a line, e.g. " + LINES[kind]}
    onBlur=${(e) => { if (e.target.value !== (value || "")) set(k, e.target.value); }}>${value || ""}</textarea>`;
}

// sound_by_mode (PAD-2492): <music mode> <which sound> <sound or file>, one a line; music mode 1 is the rows above
const BY_MODE = [["sound_start", "Start sound"], ["sound_shot", "Shot sound"], ["sound_complete", "Completed sound"],
  ["sound_end", "End sound"], ["music", "Music"]];
function ByMode({ k, value, j, have }) {
  const names = j.names || {}, modes = j.music_modes || [];
  const saved = (value || "").split("\n").map((l) => { const w = words(l); return [w[0] || "", w[1] || "", w.slice(2).join(" ")]; }).filter((r) => r[0]);
  const [fresh, setFresh] = useState(null);        // the row being added: a line needs its sound before it counts
  useEffect(() => setFresh(null), [j.open]);
  const save = (rows) => set(k, rows.map((r) => r.join(" ")).join("\n"));
  const put = (i, r) => {
    if (i < saved.length) { save(r ? saved.map((x, n) => (n === i ? r : x)) : saved.filter((_x, n) => n !== i)); return; }
    if (r && r[2]) { setFresh(null); save(saved.concat([r])); } else setFresh(r);
  };
  const top = Math.max(modes.length, 2, ...saved.map((r) => parseInt(r[0], 10) || 0));
  const modeOpts = Array.from({ length: top - 1 }, (_x, n) => ({ value: String(n + 2), label: modes[n + 1] || "Music mode " + (n + 2) }));
  const add = () => {
    const taken = new Set(saved.map((r) => r[0] + " " + r[1]));
    for (const m of modeOpts) for (const [s] of BY_MODE) if (!taken.has(m.value + " " + s)) { setFresh([m.value, s, ""]); return; }
  };
  return html`<div class="col jjpm-bymode" style="gap:6px">
    ${saved.concat(fresh ? [fresh] : []).map((r, i) => html`<div class="row wrap jjpm-parts" key=${i}>
      <${Select} sm value=${r[0]} options=${modeOpts} onChange=${(v) => put(i, [v, r[1], r[2]])} />
      <${Select} sm value=${r[1]} options=${BY_MODE.map(([v, label]) => ({ value: v, label }))}
        onChange=${(v) => put(i, [r[0], v, v === "music" && !(names.sound_file || []).includes(r[2]) ? "" : r[2]])} />
      <${NamePick} k=${k} value=${r[2]} names=${r[1] === "music" ? names.sound_file : names.sound_or_file} sound have=${have}
        title=${r[1] === "music" ? "The sound files of yours in this game's mode folder" : "The game's sounds, or a sound file of yours in this game's mode folder"}
        onSet=${(v) => put(i, v ? [r[0], r[1], v] : null)} />
      ${r[2] ? null : html`<button type="button" class="jjpm-x" ...${tip("Take it out")} onClick=${() => put(i, null)}>×</button>`}
    </div>`)}
    <div><${Button} size="xs" disabled=${!!fresh || saved.length >= 16} title="Give this mode another sound or song in one of your music modes. The rows above play in every other one."
      onClick=${add}>Add a sound<//></div>
  </div>`;
}

// one key of a mode (or of title.cfg: prefix "title:")
function Row({ k, prefix = "", meta, value, j, have }) {
  // an empty key of a mode takes Every mode of this game's value, else the runtime's default
  const inherit = prefix ? "" : ((j.title_cfg || {})[k] || "");
  const m = meta || {};
  const key = prefix + k;
  const names = j.names || {};
  const word = (c) => (m.words || {})[c] || c;       // a choice in plain words, where the row has them
  let input;
  if (BALL_COIL.has(m.kind)) input = html`<${BallCoil} k=${key} kind=${m.kind} value=${value} j=${j} />`;
  else if (m.kind === "sound_by_mode") {
    // only a project with music modes of its own has another one to give a sound to
    if (!value && (j.music_modes || []).length < 2) return null;
    input = html`<${ByMode} k=${key} value=${value} j=${j} have=${have} />`;
  } else if (LINES[m.kind]) input = html`<${Lines} k=${key} kind=${m.kind} value=${value} />`;
  else if (m.kind === "switches") input = html`<${NamePick} k=${key} value=${value} names=${names.switches} multi field=${j.field_shots} title="The game's switches" />`;
  else if (m.kind === "lamps") input = html`<${NamePick} k=${key} value=${value} names=${names.lamps} multi title="The game's lamps (lp_) and lamp groups (ls_)" />`;
  else if (m.kind === "events") input = html`<${NamePick} k=${key} value=${value} names=${names.events || []} multi title="The game's own events (its hook lists)" />`;
  else if (m.kind === "after") input = html`<${NamePick} k=${key} value=${value} names=${names.after || []} multi title="The game's own modes (a global or a class), or any" />`;
  else if (m.kind === "played") input = html`<${NamePick} k=${key} value=${value} names=${names.played || []} multi comma title="The game's own modes and multiballs a player must have played (PAD-1512)" />`;
  else if (m.kind === "held_names") {          // PAD-2487: the game's modes let through while ours runs
    const held = names.held || (names.after || []).filter((n) => n !== "any");
    input = html`<${NamePick} k=${key} value=${value} names=${held} multi comma=${held.some((n) => n.includes(" "))} title="The game's own modes and multiballs" />`;
  } else if (m.kind === "in_place") input = html`<${NamePick} k=${key} value=${value} names=${names.in_place || (names.after || []).filter((n) => n !== "any")} multi comma title="The game's own modes this one starts instead of" />`;
  else if (m.kind === "sound") input = html`<${NamePick} k=${key} value=${value} names=${names.sound} sound have=${have} title="The game's sounds" inherit=${inherit} />`;
  else if (m.kind === "sound_or_file") input = html`<${NamePick} k=${key} value=${value} names=${names.sound_or_file} sound have=${have} title="The game's sounds, or a sound file of yours in this game's mode folder" inherit=${inherit} />`;
  else if (m.kind === "sound_file" || m.kind === "picture_file" || m.kind === "video_file") input = html`<${NamePick} k=${key} value=${value} names=${names[m.kind] || []} title="A file of yours in this game's mode folder (Open the mode folder, put it there, then pick it)" inherit=${inherit} />`;
  else if (m.kind === "font") input = html`<${NamePick} k=${key} value=${value} names=${names.font} title="The game's fonts" inherit=${inherit} />`;
  else if (m.kind === "rgb" || m.kind === "rgba") input = html`<${Colour} k=${key} value=${value} alpha=${m.kind === "rgba"} dflt=${inherit || m.default} />`;
  else if (m.kind === "light_shots") input = html`<${LightShots} k=${key} value=${value || inherit} />`;
  else if (m.kind === "handicap") input = html`<${Handicap} value=${value} put=${(x) => set(key, x)} />`;
  else if (m.kind === "difficulty") input = html`<${Difficulty} value=${value} put=${(x) => set(key, x)} />`;
  else if (m.kind === "coop") input = html`<${Coop} value=${value} put=${(x) => set(key, x)} />`;
  else if (m.kind === "competition") input = html`<${Competition} value=${value} put=${(x) => set(key, x)} />`;   // PAD-2131
  else if (m.kind === "practice") input = html`<${Practice} value=${value} put=${(x) => set(key, x)} />`;
  else if (m.kind === "idle_pause") input = html`<${IdlePause} value=${value} put=${(x) => set(key, x)} />`;   // PAD-2164
  else if (m.kind === "colour_blind") input = html`<${ColourBlind} value=${value} put=${(x) => set(key, x)} />`;
  else if (m.kind === "lamp_colours") input = html`<${LampColours} value=${value} put=${(x) => set(key, x)} />`;   // PAD-2635
  else if (m.kind === "awards" || m.kind === "characters") input = html`<${CoopExtra} k=${key} value=${value} put=${(x) => set(key, x)} />`;   // PAD-2496
  else if (m.kind === "quiet_hours") input = html`<${QuietHours} value=${value} quiet=${m.quiet} put=${(x) => set(key, x)} />`;   // PAD-2488
  else if (m.kind === "captions") input = html`<${Captions} value=${value} look=${m.look} put=${(x) => set(key, x)} />`;   // PAD-2489
  else if (m.kind === "spoken_scores") input = html`<${SpokenScores} value=${value} put=${(x) => set(key, x)} />`;
  else if (m.kind === "choice") input = html`<${Select} sm value=${value || ""} onChange=${(v) => set(key, v)}
      options=${[{ value: "", label: inherit ? `(every mode: ${word(inherit)})` : `(default: ${word(m.default)})` }].concat(m.choices.map((c) => ({ value: c, label: word(c) })))} />`;
  else input = html`<${Field} sm value=${value || ""} width=${m.kind === "int" ? 140 : 320} placeholder=${inherit ? "every mode: " + inherit : (m.default ? "default " + m.default : "")}
      type=${m.kind === "int" ? "number" : "text"} inputCls=${m.kind === "int" ? "num" : ""} onChange=${() => {}} onCommit=${(v) => set(key, v)} />`;
  return html`<div class="jjpm-row" data-key=${k}><span class="jjpm-lbl" ...${m.help ? tip(m.help) : {}}>${m.label || k}</span><div class="jjpm-in">${input}</div></div>`;
}

// ------------------------------------------------------------------ the three ways (PAD-1384)
export const JJP_KINDS = [
  { key: "blocks", icon: "blocks", title: "Blocks", badge: "Recommended", badgeKind: "ok",
    pitch: "Snap rules together on this game's switches, lamps and sounds: when a switch is hit, score it; if a count gets high enough, end it.",
    level: 2, levelWords: "No coding",
    can: ["Rules of your own: variables, If … else, every N seconds",
          "The game's sounds, lamps and coils, and the panel's title",
          "Its own start: a switch hit before it runs",
          "Every setting of the form as well"],
    cant: ["Calls the blocks don't have (Edit as C++ carries on in C++)"],
    workIn: "The app turns the blocks into C++ for you." },
  { key: "cpp", icon: "edit", title: "C++", badge: "Best with an AI agent", badgeKind: "info",
    pitch: "Write the mode's rules in C++ against the JJP mode API (jjp_mode.h), or have an AI agent write them.",
    level: 3, levelWords: "A programmer, or an AI agent",
    can: ["Everything the mode API can do",
          "Shots it takes over, growing bonuses, hurry-ups, its own start",
          "Classes, templates and lambdas (no standard library)",
          "Every setting of the form as well"],
    cant: ["The app's editors: it is C++, edited as text"],
    workIn: "Starts from the API's template." },
  { key: "form", icon: "list", title: "Form", badge: "Playground", badgeKind: "",
    pitch: "The bare minimum: fill in the boxes for a mode to play with.",
    level: 1, levelWords: "Anyone",
    can: ["What starts it, its scoring shots, points and time",
          "Its panel, sounds, lamps, picture, video, balls and coils"],
    cant: ["Rules of your own: no variables, no If"],
    workIn: "Boxes to fill in; nothing to learn." },
  // PAD-1674: the Stern tab's video mode, the same document and editor, played by the same engine on this game
  { key: "video", icon: "play", title: "Video mode", badge: "New", badgeKind: "",
    pitch: "A short video game on the screen, played with the flipper buttons and this cabinet's third button while the ball is held.",
    level: 2, levelWords: "No coding",
    can: ["Phases of ready-made game kinds: chase, boss, mash, thrust…",
          "Its own pictures, animations, sounds and clips",
          "Played right here with the keyboard, a gamepad or the mouse",
          "Pays into the game; its code can read whether it was won"],
    cant: ["Shots and lamps on the playfield: it plays while the ball is held"],
    workIn: "Made and played on the Video modes tab." },
];
// PAD-2035: a Pinball Brothers game's two ways: its game plays the blocks as they are, nothing is built
const PB_KINDS = [
  { key: "blocks", icon: "blocks", title: "Blocks", badge: "Recommended", badgeKind: "ok",
    pitch: "Snap rules together on this game's switches, lamps and sounds: when a switch is hit, score it; if a count gets high enough, end it.",
    level: 2, levelWords: "No coding",
    can: ["Rules of your own: variables, timers, If … else, every N seconds",
          "The game's sounds, lamps and coils, its light shows and your own, and words on the screen",
          "A gauge, a number on the panel, and menus picked with the flippers",
          "Its own start: a lit switch hit before it runs",
          "Every setting of the form as well"],
    cant: ["Flipper and ball-hold blocks: a mode can't switch the flippers off or hold a ball, except while one of its menus is open"],
    workIn: "The game plays the blocks as they are: nothing to build." },
  JJP_KINDS.find((k) => k.key === "form"),
];
// PAD-2039: a Spooky game's: Build writes the blocks into the update with the other modes
const SPK_KINDS = [
  { key: "blocks", icon: "blocks", title: "Blocks", badge: "Recommended", badgeKind: "ok",
    pitch: "Snap rules together on this game's switches, lamps and sounds: when a switch is hit, score it; if a count gets high enough, end it.",
    level: 2, levelWords: "No coding",
    can: ["Rules of your own: variables, timers, If … else, every N seconds",
          "The game's sounds, lamps and coils, light shows along its rows of lamps, and words on the screen",
          "Its own start: a lit switch hit before it runs",
          "Every setting of the form as well"],
    cant: ["Flipper and ball-hold blocks, menus and the gauge"],
    workIn: "Build puts the blocks in the update with the other modes." },
  JJP_KINDS.find((k) => k.key === "form"),
];
// PAD-2156: a Barrels of Fun game's: the same runtime as Looney Tunes, so Spooky's kinds; Build writes a folder
const BOF_KINDS = SPK_KINDS.map((k) => (k.key === "blocks" ? { ...k, workIn: "Build puts the blocks in the modes folder with the other modes." } : k));
// the pages whose runtime is Spooky's (Looney Tunes' Godot runtime runs Barrels of Fun's too)
const spkLike = (ns) => ns === "spk" || ns === "bof" || ns === "apm" || ns === "dpm" || ns === "s1m" || ns === "cgm" || ns === "pgm";   // PAD-2155: AP, DP (Spooky P-ROC)
// PAD-2495: a mode written in the language the game's own mode runtime runs, offered where it runs one
const codeKind = (lg) => ({ key: "code", icon: "edit", title: lg.name, badge: "Best with an AI agent", badgeKind: "info",
  pitch: `Write the mode's rules in ${lg.name}, or have an AI agent write them.`,
  level: 3, levelWords: "A programmer, or an AI agent",
  can: ["Everything the blocks can do, with loops, lists and math of your own",
        "Shots it takes over, growing bonuses, hurry-ups, its own start",
        lg.key === "pinheck" ? "Values kept per player (whole numbers, until the machine is switched off)" : "Values kept per player or saved on the machine",
        "Every setting of the form as well"],
  cant: ["The block editors: it is edited as text"],
  workIn: lg.builds ? "Starts as a small working mode. Save builds it." : "Starts as a small working mode. The game runs the file as it is." });
const makerKinds = (ns, j) => {
  const kinds = ns === "bof" ? BOF_KINDS : spkLike(ns) ? SPK_KINDS : PB_KINDS;
  const lg = j.code_lang;
  const can = kinds.filter((k) => k.key !== "blocks" || ns === "pb" || j.blocks_ok);
  return lg ? [...can.slice(0, -1), codeKind(lg), ...can.slice(-1)] : can;
};
const kindPill = (kind, j) => (kind === "code" ? [(j.code_lang || {}).name || "Code", "Its own code", ""] : KIND_PILL[kind]);

// Copies what a coding agent needs to write the open mode
function AgentButton() {
  const [done, setDone] = useState(false);
  const copy = async () => {
    const text = await call(R("code_brief"));
    if (text) { await copyText(text); setDone(true); setTimeout(() => setDone(false), 2500); }
  };
  return html`<${Button} size="xs" kind="ghost" icon="copy" title="Copies the instructions a coding agent needs to write this mode" onClick=${copy}>${done ? "Copied" : "Copy for an AI agent"}<//>`;
}

const KIND_PILL = { blocks: ["Blocks", "Made of blocks", "bk-pill"], cpp: ["C++", "Its own C++", ""],
                    video: ["Video", "A video mode: its game is made on the Video modes tab", "vm-pill"] };

// PAD-2630: the box that takes a sentence is on the Blocks step, or on the form's where a game has no blocks
function NewJjpMode({ s, j, onClose: close, kinds = JJP_KINDS }) {
  const only = kinds.length === 1 ? kinds[0].key : "";                 // nothing to choose from: straight to its step
  const [kind, setKind] = useState(only);
  const [name, setName] = useState("");
  const k = kinds.find((x) => x.key === kind);
  const named = !!name.trim();
  const boxed = kind === (kinds.some((x) => x.key === "blocks") ? "blocks" : "form");
  const words = (boxed && s.words) || {};
  useEffect(() => { if (boxed) call("modes.words_open"); }, [boxed]);
  const stop = () => { if (words.state === "work") call("modes.words_cancel"); };
  const onClose = () => { stop(); close(); };
  const busy = words.state === "work" || words.state === "made";
  const make = () => {
    if (!k || !named || busy) return;
    if (kind === "video") call(R("new_video_mode"), name.trim());     // PAD-1674: opens on the Video modes tab
    else call(R("new"), name.trim(), kind);
    onClose();
  };
  const full = (j.modes || []).length >= (j.max || 24);
  const offOf = () => (full ? "A game takes 24 custom modes: delete one first." : "");
  const how = {
    blocks: NS === "pb" || spkLike(NS) ? ["It starts as a small working mode: a bonus that grows with each scoring shot. Pick its start and scoring shots on its Settings page.",
             "Drag blocks from the left into its rules: when something happens, do this.",
             "Its Settings page is the form: start, scoring shots, seconds, sounds, lamps, the panel."]
      : ["It starts as a small working mode: the form's start and scoring shots, and a bonus that grows with each shot.",
             "Drag blocks from the left into its rules: when something happens, do this.",
             "Its Settings page is the form: start, scoring shots, seconds, sounds, lamps, the panel."],
    cpp: ["It starts as a copy of the API's template: a bonus on each scoring shot and more time at the fifth.",
          "Edit it here; Save builds it in the app's Linux and Check says if it built.",
          "Its Settings page is the form: start, scoring shots, seconds, sounds, lamps, the panel."],
    code: ["It starts as a small working mode: a bonus that grows with each scoring shot.",
           `Edit it here, or copy the instructions for an AI agent from its page. Save checks it${(j.code_lang || {}).builds ? " and builds it in the app's Linux" : ""}.`,
           "Its Settings page is the form: start, scoring shots, seconds, sounds, lamps, the panel."],
    form: NS === "pb" ? ["Fill in the boxes: what starts it, its scoring shots, points and time.", "Every name is picked from the game's own."]
      : ["It starts from this game's starter picks.", "Fill in the boxes: every name is picked from the game's own."],
    video: ["It opens on the Video modes tab: add phases, pictures and sounds there, and play it with the keyboard.",
            "It starts when a ball goes into " + (((j.video_place || {}).holders || [])[0] || "a VUK or scoop") + ", held there while it plays; its Settings page changes what starts it.",
            "Its third button is this cabinet's " + ({ START: "Start button (there is no Action button)", LAUNCH: "Launch button" }[(j.video_place || {}).button] || "Action button") + ", and its prompts say so."],
  }[kind] || [];
  const footer = !k ? html`<span class="grow"></span><${Button} onClick=${onClose}>Cancel<//>`
    : words.state === "made" ? html`<span class="grow"></span><${Button} kind="primary" icon=${k.icon} onClick=${onClose}>${words.form ? "Show the mode" : "Show its blocks"}<//>`
    : html`${only ? null : html`<${Button} kind="ghost" icon="left" onClick=${() => { stop(); setKind(""); }}>Back<//>`}<span class="grow"></span>
        <${Button} onClick=${onClose}>Cancel<//>
        <${Button} kind="primary" icon=${k.icon} disabled=${!named || busy} onClick=${make}>Make it<//>`;
  return html`<${Modal} title=${only ? "New mode" : k ? "New mode: " + k.title : "New mode"} icon=${k ? k.icon : "plus"} xwide=${!k} wide=${!!k}
      cls="nmw jjpm-new" onClose=${onClose} footer=${footer}>
    ${!k ? html`<div class="nmw-intro">
        <div class="nmw-lead">How do you want to build it?</div>
        <div class="small muted wrap">Each way makes a mode that plays inside ${(j.title || {}).name || "the game"}, with the game's own scoring, timer, sounds, lamps and fonts. A game can mix them.</div>
      </div>
      <${KindTiles} s=${j} kinds=${kinds} offOf=${offOf} onPick=${setKind} />`
    : html`<div class="nmw-crumb"><span class=${cx("nmw-tile-ic", "nmw-" + (kind === "cpp" || kind === "code" ? "c" : kind))}><${Icon} name=${k.icon} /></span>
        <span class="nmw-pitch">${k.pitch}</span></div>
      <div class="nmw-step">
        ${words.state === "made" ? null : html`<${NameField} id="jjpm-new-name" name=${name} setName=${setName} />`}
        ${boxed ? html`<${WordsBox} w=${s.words} name=${name} />` : null}
        ${words.state === "made" ? null
          : html`<div class="nmw-how">${how.map((t, i) => html`<div class="nmw-how-row" key=${i}><span class="nmw-num">${i + 1}</span><span>${t}</span></div>`)}</div>`}
        ${kind === "cpp" ? html`<button type="button" class="modes-doc-link small" ...${tip(j.api || "")} onClick=${() => call(R("open_api"))}>
          <${Icon} name="file" /> Open jjp_mode.h, the C++ API</button>` : null}
        ${kind === "code" ? html`<button type="button" class="modes-doc-link small" ...${tip("The file that lists every call a mode can make")} onClick=${() => call(R("code_api"))}>
          <${Icon} name="file" /> Open ${j.code_lang.api}, every call a mode can make</button>` : null}
      </div>
      <${EnterKey} onEnter=${make} />`}
  <//>`;
}

// PAD-1675: on a Spooky game New mode makes a form mode; a video mode has its own button, offered only where the
// title's runtime plays one (the plan's verdict per runtime and title), its name asked for in place
function SpkNewVideo({ j, full }) {
  const [open, setOpen] = useState(false);
  const [name, setName] = useState("");
  if (!j.video_ok) {
    return html`<div class="small muted jjpm-novideo" ...${tip({ head: "No video modes on this game", lines: [j.video_why || ""] })}>
      <${Icon} name="play" /> No video modes on this game</div>`;
  }
  const go = () => { if (!name.trim()) return; call(R("new_video_mode"), name.trim()); setOpen(false); setName(""); };
  if (!open) {
    return html`<${Button} size="sm" icon="play" disabled=${full}
      title=${full ? "A game takes 24 custom modes" : "A short video game on the screen, played with the flipper buttons and " +
        ({ START: "Start", LAUNCH: "Launch" }[(j.video_place || {}).button] || "Action") + " while the ball is held"}
      onClick=${() => setOpen(true)}>New video mode<//>`;
  }
  return html`<div class="row nw" style="gap:6px;width:100%">
    <${Field} sm value=${name} placeholder="Its name" autoFocus width="160px" onChange=${setName} maxLength=${40} />
    <${Button} size="sm" kind="primary" disabled=${!name.trim()} onClick=${go}>Make it<//>
    <${Button} size="sm" kind="ghost" onClick=${() => { setOpen(false); setName(""); }}>Cancel<//>
    <${EnterKey} onEnter=${go} />
  </div>`;
}

// PAD-1948: ready-made modes for this game (Godfather's Kiss the Ring). Adding one copies its files into the
// person's modes and takes the game's own pictures and videos it uses from their extract of the game.
function Packs({ j, full }) {
  const packs = j.packs || [];
  if (!packs.length) return null;
  const last = j.pack;
  return html`<div class="jjpm-packs" style="margin-top:12px">
    <div class="small muted" style="margin-bottom:4px">Ready-made modes for this game</div>
    ${packs.map((p) => html`<div key=${p.id} style="margin-bottom:6px">
      <${Button} size="sm" icon=${p.added ? "check" : "plus"} disabled=${full && !p.added}
        ...${tip({ head: p.name, lines: [p.about, "Its pictures and videos come from your own extract of the game.",
          p.added ? "It is in your modes. Adding it again brings back any of its files you deleted and keeps your changes." : ""].filter(Boolean) })}
        onClick=${() => call(R("add_pack"), p.id)}>${p.added ? "Add " + p.name + " again" : "Add " + p.name}<//>
      ${last && last.id === p.id ? (last.ok
        ? html`<div class="small" style="margin-top:4px">${p.name} is in your modes.${(last.kept || []).length ? " Your own " + last.kept.join(" and ") + " were kept." : ""}</div>`
        : html`<div class="small warn" style="margin-top:4px">${p.name} was not added. ${(last.missing || [])[0] || ""}${(last.missing || []).length > 1 ? " (and " + (last.missing.length - 1) + " more)" : ""}</div>`) : null}
    </div>`)}
  </div>`;
}

// PAD-2041: Rules sheet…, as on a Stern game: the printable sheet of this game's modes (webui/modes_sheet.py)
function SheetButton({ j, onOpen }) {
  return html`<${Button} size="sm" icon="file" disabled=${!(j.modes || []).length} onClick=${() => { onOpen(); call("modes.sheet_open", NS); }}
    title="A printable sheet of these modes for the cabinet: how each one starts, its stages and how it ends. Save it as a PDF or a web page.">Rules sheet…<//>`;
}

function ModeList({ j, onNew, own }) {
  const ord = useModeOrder(j.label ? `${NS}:${j.label}` : "", j.modes || [], (m) => m.file, j.open, j.mode_groups);   // PAD-2263
  const modes = ord.rows;
  const full = modes.length >= (j.max || 24);
  const dir = useFolders({ place: NS + ":" + j.label, groups: j.mode_groups, rows: modes, keyOf: (m) => m.file,   // PAD-2264
    drop: ord.drop, open: j.open, act: (op, args) => call(R("group"), op, args) });
  return html`<section class="card jjpm-list-card">
    <div class="hd"><span class="h2">Your modes</span><span class="muted small">${modes.length} of ${j.max}</span><span class="sp"></span>${ord.button}</div>
    <div class="bd" ...${dir.boxProps}>
      ${dir.list((m) => html`<div class=${cx("jjpm-mode", m.file === j.open && !own.row && "on")} key=${m.file} data-ak=${m.file} onClick=${() => { own.pick(""); call(R("open"), m.file); }} ...${dir.rowProps(m.file)}>
        <div class="grow"><div class="row nw" style="gap:6px"><span class="grow ellip">${m.name}</span>${kindPill(m.kind, j)
          ? html`<span class=${cx("pill", kindPill(m.kind, j)[2])} title=${kindPill(m.kind, j)[1]}>${kindPill(m.kind, j)[0]}</span>` : null}</div>
          <div class="small muted mono">${m.starts || m.start || "nothing starts it yet"}</div></div></div>`)}
      ${!modes.length ? html`<div class="small muted">No modes yet.</div>` : null}
      <div class="row wrap" style="gap:6px;margin-top:10px">
        <${Button} size="sm" kind="primary" icon="plus" disabled=${full} title=${full ? "A game takes 24 custom modes" : j.code_lang ? `Make a new mode: from blocks, in ${j.code_lang.name} or with the form` : spkLike(j.ns) ? (j.blocks_ok ? "Make a new mode: from blocks or with the form" : "Make a new mode") : j.ns === "pb" ? "Make a new mode: from blocks or with the form" : "Make a new mode: from blocks, in C++, or with the form"} onClick=${onNew}>New mode<//>
        <${NewFolderButton} disabled=${!modes.length} onClick=${() => dir.make()} />
        <${Button} size="sm" disabled=${!j.open || full} onClick=${() => call(R("duplicate"))}>Duplicate<//>
        <${Button} size="sm" kind="ghost" disabled=${!j.open} onClick=${() => { const place = NS + ":" + j.label, fn = j.open; Promise.resolve(call(R("delete"))).then((gone) => { if (gone) keepFolds(place, fn, []); }); }}>Delete<//>
      </div>
      ${["spk", "pb", "bof", "apm", "dpm"].includes(j.ns) ? html`<div class="row wrap" style="gap:6px;margin-top:6px"><${SpkNewVideo} j=${j} full=${full} /></div>` : null}
      <div style="margin-top:6px"><${ShareMenu} j=${j} ns=${NS} full=${full} /></div>
      <div style="margin-top:8px"><${Button} size="xs" kind="ghost" icon="folder" title=${j.folder} onClick=${() => call(R("reveal"), "folder")}>Open the mode folder<//></div>
      <${Packs} j=${j} full=${full} />
    </div>
    ${dir.dialog}
  </section>`;
}

// PAD-1515: the places the layout editor sets are not form rows: the editor shows their numbers
const MODE_PLACES = new Set(["panel", "panel_at", "title_at", "value_at", "timer_at", "picture_at", "video_at", "video_end_at", "progress_at"]);
const TITLE_PLACES = new Set(["panel", "panel_at", "title_at", "value_at", "timer_at", "game_type_at", "game_type_picture_at",
  "game_type_title_at", "game_type_lines_at", "game_type_hint_at", "screen_move", "screen_hide"]);

// PAD-1515: the game's own screen: its parts (named by the game's objects) moved, scaled or hidden
function GameScreen({ j }) {
  const g = (j.layout || {}).game;
  if (!g) return null;
  const sc = j.screens || {};
  const bar = html`<div class="row wrap jjpl-show">
    <${Button} size="sm" icon="play" disabled=${sc.running || !sc.iso} onClick=${() => call(R("show_in_game"))}
      title=${sc.iso ? "Runs the game from the stock ISO on this PC's emulator, hidden and muted, with these modes; takes its attract and in-game screens with every part named" : "Pick the stock install ISO under Build first"}>
      ${(g.censuses || []).length ? "Take the game's screens again" : "Show it in the game"}<//>
    ${sc.running ? html`<${Button} size="sm" kind="ghost" onClick=${() => call(R("screens_cancel"))}>Stop<//>` : null}
    <span class=${cx("small", sc.done && !sc.ok ? "err" : "muted")}>${sc.msg || ""}</span>
  </div>`;
  if (!(g.censuses || []).length) return html`<div class="jjpl" data-screen="game"><div class="jjpl-hd row"><span class="jjpl-title">The game's own screen</span></div>
    <div class="small muted">Its HUD, pictures, animations and videos, moved where you want them. Take the game's screens first:
      the game runs hidden and muted, and each part it draws comes back named, to drag.</div>${bar}</div>`;
  return html`<div><${ModeLayout} j=${j} screen="game" title="The game's own screen"
    hint="The parts the game draws, each named by the game's own object: drag one to move it, a corner to size it. A moved part leaves a striped ghost where the game draws it." />${bar}</div>`;
}

// the layout editor's backdrop list, with Choose a file... (any picture or video, remembered)
function useBackdrops(j) {
  const lay = j.layout || {};
  return lay.backdrops || [];
}

export function ModeLayout({ j, screen, title, hint }) {
  const lay = (j.layout || {})[screen];
  if (!lay || !(lay.elements || []).length) return null;
  return html`<${LayoutEditor} key=${screen + (j.open || "")} lay=${lay} size=${(j.layout || {}).size} backdrops=${useBackdrops(j)}
    title=${title} hint=${hint} ns=${NS} onBrowse=${() => call(R("backdrop_browse"))} />`;
}

function FormGroups({ j, have }) {
  const f = j.form || {};
  const meta = j.fields || {};
  const editor = j.layout && j.layout.mode;
  // a group whose every key the title cannot do (Picture and video on Alice Cooper and the pinHeck
  // DMD games, PAD-1469) is not drawn at all
  const groups = (j.groups || []).filter((g) => g.keys.length);
  const pic = groups.find((g) => g.keys.includes("video") || g.keys.includes("picture"));   // PAD-2485: the film's buttons go under it
  return groups.map((g) => html`<div class="jjpm-group" key=${g.title}>
    <div class="jjpm-gt">${g.title}</div>
    ${editor && g.keys.includes("panel_at") ? html`<${ModeLayout} j=${j} screen="mode" title="Its screen"
      hint="Its panel, title, total and timer, and its picture and video, over the game's screen: drag them where you want them." />` : null}
    ${g.keys.filter((k) => !(editor && MODE_PLACES.has(k))).map((k) => html`<${Row} key=${k} k=${k} meta=${meta[k]} value=${f[k]} j=${j} have=${have} />`)}
    ${editor && g.keys.includes("progress_at") ? html`<${ModeLayout} j=${j} screen="progress" title="Its progress board"
      hint="Each progress picture's place: in the shared box, or a box of its own." />` : null}
  </div>${g === (pic || groups[groups.length - 1]) ? html`<${FilmButtons} j=${j} ns=${NS} />` : null}`);
}

// PAD-1384: the pages of a blocks or C++ mode; a form mode is its Settings. PAD-2221: and every kind's Notes, last.
const SETTINGS = ["settings", "Settings", "The form: start, scoring shots, seconds, sounds, lamps, the panel"];
const NOTES = ["notes", "Notes", NOTES_TIP];
const PAGES = {
  form: [SETTINGS, NOTES],
  cpp: [["cpp", "C++", "Its rules, in C++ against jjp_mode.h"], SETTINGS, NOTES],
  video: [["video", "Video mode", "Its game: made and played on the Video modes tab"], ["settings", "Settings", "The form: what starts it, its title and its time"], NOTES],
};

// PAD-2041: a blocks mode's pages, the same as a Stern mode's (modes.js BLOCKS_PAGES), every one a view of the one
// program. PAD-2035: a Pinball Brothers or Spooky game reads the blocks themselves, so there is no C++ to show.
// PAD-2036: Light shows, on a game whose lamps have places on the playfield (PAD-2369: Jersey Jack too).
const VIEWS = {
  cards: ["Rule cards", "Each rule as a card that reads When … Then, with a choice in every blank.", RuleCardsView],
  story: ["Story", "The mode's life: what starts it, what each rule does while it waits and while it runs, and what ends it.", StoryView],
  playfield: ["Playfield", "The mode's shots and the rules each one sets off: pick a shot to see and change what it does.", PlayfieldView],
  shows: ["Light shows", "The mode's own light shows: made step by step from a ready-made one or blank, played on the playfield, run by name from any rule.", LightShowsView],
  table: ["Shot table", "One row per shot, one column for each time it can count: what every shot does, and which do nothing yet.", ShotTableView],
  timeline: ["Timeline", "The mode's clock as a track: what happens at its start, at each moment and at its end.", TimelineView],
  graph: ["Node graph", "Every rule wired to the variables and timers it shares with the others.", NodeGraphView],
  script: ["Script", "The same mode as text, to type: it goes to blocks and back with nothing lost.", ScriptView],
};
export function blocksPages(ns, j) {
  const shows = ((j.blocks || {}).choices || {}).light;
  return [["blocks", "Blocks", "Its rules as snapped blocks"],
    ...["cards", "story", "playfield", ...(shows ? ["shows"] : []), "table", "timeline", "graph", "script"]
      .map((k) => [k, VIEWS[k][0], VIEWS[k][1]]),
    SETTINGS,
    ...(ns === "jjp" ? [["cpp", "C++ it makes", "What the blocks make: built and loaded by the game"]] : []),
    NOTES];
}

// PAD-2041: the Blocks page and every view, over one program: an edit on any of them is one step of its history
function BlocksPages({ j, page }) {
  const b = j.blocks || {};
  const pg = useModeProgram({ slug: j.open, blocks: b, save_rpc: R("blocks_save") }, NS + ":" + j.label);
  const f = j.form || {};
  const used = [...usedShots(pg.prog)];
  const c = { slug: j.open, blocks: b, save_rpc: R("blocks_save"), playfield_rpc: R("blocks_playfield"),
    script_rpc: R("blocks_script"), read_script_rpc: R("blocks_read_script"), form: formOf(f),
    shots: [...new Set([...words(f.start), ...words(f.shots), ...used])] };
  const View = page !== "blocks" && VIEWS[page] ? VIEWS[page][2] : null;
  return html`<div class="stack jjpm-blocks">
    <${ProgramBar} pg=${pg} c=${c} name=${f.name || j.open} saved=${NS === "pb" || spkLike(NS) ? "Saved, then checked" : "Saved · built in the app's Linux, then checked"} />
    ${View ? html`<${View} c=${c} pg=${pg} />` : html`<${JjpBlocks} j=${j} pg=${pg} />`}
  </div>`;
}

// PAD-1674: a video mode's page: what it is, how it plays on this cabinet, the way to its editor
function JjpVideo({ j }) {
  const v = j.video || {};
  const pl = v.place || {};
  const b = v.built;
  const screens = (pl.screens || []).map((s) => s.w + "×" + s.h + (s.bars === "none" ? "" : " (bars " + s.bars + ")")).join(", ");
  return html`<div class="stack jjpm-video">
    ${v.broken ? html`<${Note} kind="warn">Its video_mode.json does not load: ${v.broken}<//>` : null}
    <div class="row wrap" style="gap:10px;align-items:center">
      <span class="grow"><span class="h3">${v.title || v.slug}</span>
        <span class="muted small"> · ${v.phases} phase${v.phases === 1 ? "" : "s"}</span></span>
      <${Button} kind="primary" icon="play" onClick=${() => call(R("open_video"))}>Open in the Video modes editor<//>
    </div>
    <div class="jjpm-vm-facts">
      <div><span class="jjpm-lbl">Buttons</span><span>Left flipper, right flipper and ${pl.button === "START"
        ? html`<b>Start</b> <span class="muted">(this cabinet has no Action button: the prompts say START)</span>` : html`<b>${pl.button === "LAUNCH" ? "Launch" : "Action"}</b>`}</span></div>
      <div><span class="jjpm-lbl">The ball</span><span>Held where it went in (${(j.form || {}).start || "its start switch"}), the flippers off, until the game is won or lost${(j.form || {}).video_hold
        ? html` <span class="muted">(held in ${j.form.video_hold})</span>` : null}</span></div>
      <div><span class="jjpm-lbl">Screens</span><span>Made on 1360×768; drawn on ${screens || "the game's screen"} at one scale, centered</span></div>
      <div><span class="jjpm-lbl">Built</span><span>${b ? html`${b.pictures} pictures, ${b.sounds} sounds, ${b.clips} clips, ${Math.round((b.pack_bytes || 0) / 1024)} KB of game: goes on the game with ${spkLike(j.ns) ? "Build, Write or Try it" : j.ns === "pb" ? "the custom modes, in the same update" : "Build or the stick"}`
        : html`<span class="muted">not yet: Check builds it</span>`}</span></div>
      ${j.ns === "pb" ? html`<div><span class="jjpm-lbl">Drawn</span><span>By the game's own screen program, frame by frame, in place of its screen until the play ends</span></div>` : null}
      ${["spk", "bof", "apm", "dpm"].includes(j.ns) ? html`<div><span class="jjpm-lbl">Drawn</span><span>By the engine itself, frame by frame, over the game's screen (the same game the editor plays)</span></div>` : null}
    </div>
  </div>`;
}

function Editor({ j, have }) {
  const f = j.form || {};
  const lg = j.code_lang || { name: "Code", ext: "" };
  const pages = (j.kind === "blocks" ? blocksPages(NS, j) : j.kind === "code"
    ? [["code", lg.name, "Its rules, in " + lg.name], SETTINGS, NOTES] : PAGES[j.kind]) || null;
  const pill = kindPill(j.kind, j);
  const [stored, setPage] = useStored("pad.modes.jjppage", "");
  useTurn((token) => setPage(token.blocks ? "blocks" : "settings"));      // PAD-2671
  const page = pages && pages.some(([k]) => k === stored) ? stored : pages ? pages[0][0] : "settings";
  useEffect(() => {                                     // PAD-2757: Accept in the bot's window with the form or the notes open
    if (j.kind !== "blocks") return undefined;
    const show = () => setPage("blocks");
    openProgram.show = show;
    return () => { if (openProgram.show === show) openProgram.show = null; };
  }, [j.kind]);
  const pane = useEnter(page);
  const [full, onFull] = useFull(j.kind === "blocks" ? j.open : "");   // PAD-2570
  if (!j.open) return html`<section class="card jjpm-editor"><${Empty} icon="modes" title="No mode open">Make one with New mode.<//></section>`;
  return html`<section class=${cx("card jjpm-editor", full && "bk-full")}>
    <div class="hd"><span class="h2">${f.name || j.open}</span>${pill
      ? html`<span class=${cx("pill", pill[2])} title=${pill[1]}>${pill[0]}</span>` : null}
      <span class="muted small mono">${j.open}${f.code ? " + " + f.code + (j.kind === "blocks" ? ".blocks.json" : j.kind === "code" ? lg.ext : ".cpp") : ""}</span>
      ${j.kind !== "form" && j.kind !== "video" && NS !== "pb" && !spkLike(NS) ? html`<span class="sp"></span><${Button} size="xs" kind="ghost" icon="file" title=${j.api || ""}
        onClick=${() => call(R("open_api"))}>C++ API<//>` : null}
      ${j.kind === "code" ? html`<span class="sp"></span><${AgentButton} />
        <${Button} size="xs" kind="ghost" icon="file" title="Opens the file that lists every call a mode can make" onClick=${() => call(R("code_api"))}>${lg.name} API<//>` : null}</div>
    ${pages ? html`<div class="jjpm-pages row"><div class="pages" role="tablist">
        ${pages.map(([k, l, t]) => html`<button type="button" role="tab" key=${k} aria-selected=${page === k} class=${page === k ? "on" : ""}
          title=${t} onClick=${() => setPage(k)}>${l}</button>`)}</div>
        ${j.kind === "blocks" ? html`<${FullButton} full=${full} onFull=${onFull} />` : null}</div>` : null}
    <div class="bd" ref=${pane}>
      ${page === "notes" ? html`<${NotesPage} id=${j.open} text=${j.notes || ""} save=${(text, fn) => call(R("notes_save"), text, fn || "")} />`
        : page === "settings" ? html`<${FormGroups} j=${j} have=${have} />`
        : j.kind === "video" ? html`<${JjpVideo} j=${j} />`
        : j.kind === "blocks" && page !== "cpp" ? html`<${BlocksPages} j=${j} page=${page} key=${j.open} />`
        : j.kind === "blocks" ? html`<${BlocksCpp} j=${j} />`
        : j.kind === "code" ? html`<${CEditor} c=${{ slug: j.open }} key=${NS + j.open} textRpc=${R("code_text")} saveRpc=${R("code_save")}
            file=${(f.code || "mode") + lg.ext} lang=${EXT_LANG[lg.ext] || "c"} />`
        : html`<${CEditor} c=${{ slug: j.open }} key=${j.open} textRpc="modes.jjp_code_text" saveRpc="modes.jjp_code_save"
            file=${(f.code || "mode") + ".cpp"} />`}
    </div>
  </section>`;
}

// The Blocks page: the Stern editor's palette, variables and scripts, with this game's names
function JjpBlocks({ j, pg }) {
  const b = j.blocks || {};
  const ed = useEd(pg, b.choices || {});
  ed.marks = rowMarks(b.marks);   // PAD-2223
  useMine(ed);                    // PAD-2711
  const scripts = pg.prog.scripts || [];
  const n = (list) => (list || []).length || "";
  const sections = [                                              // PAD-2268: each folds away
    ["Variables", html`<${Variables} prog=${pg.prog} ed=${ed} />`, n(pg.prog.vars)],
    ["Timers", html`<${Timers} prog=${pg.prog} ed=${ed} />`, n(pg.prog.timers)],
    (((ed.ch || {}).has || {}).ops || ["menu_open"]).includes("menu_open")
      ? ["Menus", html`<${Menus} prog=${pg.prog} ed=${ed} />`, n(pg.prog.menus)] : null,
  ];
  return html`<div class="bk-editor">
      <${Palette} ed=${ed} />
      <${Workspace} pg=${pg} ed=${ed} sections=${sections}
          notes=${(b.problems || []).map((t) => html`<${MarkNote} kind="warn" key=${t} text=${t} paths=${notePaths(b.marks, t)} reveal=${pg.reveal} />`)}>
        <${WatchStrip} pg=${pg} />
        <div class="bk-scripts">
          ${scripts.map((sc, si) => html`<${Script} key=${si} s=${sc} si=${si} n=${scripts.length} ed=${ed} fold=${pg.folds} />`)}
          <${NewScript} ed=${ed} any=${scripts.length > 0} />
        </div>
      <//>
    </div>`;
}

function BlocksCpp({ j }) {
  const b = j.blocks || {};
  return html`<div class="stack" style="gap:10px">
    <div class="row wrap">
      <span class="small muted grow">What the game loads: the tab writes it again from the blocks at every change (${b.code || "its"}.cpp), and builds it.</span>
      <${Button} size="sm" icon="edit" title="Turn this mode into C++ for good, to carry on where the blocks stop" onClick=${() => call(R("blocks_to_cpp"))}>Edit as C++ (one way)…<//>
    </div>
    <${CodeView} text=${b.cpp || ""} lang="c" />
  </div>`;
}

function TitleSettings({ j, have }) {
  const [open, setOpen] = useState(false);
  const t = j.title_cfg || {};
  return html`<section class="card jjpm-title-card">
    <div class="hd" style="cursor:pointer" onClick=${() => setOpen(!open)}><span class="h2"><${Twist} open=${open} /> Every mode of this game</span>
      <span class="muted small">defaults a mode's own settings override: ${(j.title_keys || []).some((k) => k.startsWith("font") || k.endsWith("color")) ? "fonts, colors, the panel" : "the panel"}${(j.title_keys || []).includes("game_type_at") ? ", and the attract menu's game type picker" : ""}${t.game ? ` - loads only into ${j.game_name || t.game}` : ""}</span></div>
    ${open ? html`<div class="bd">
      ${j.layout ? html`<${ModeLayout} j=${j} screen="title_mode" title="Every mode's screen"
        hint="Where every mode's panel, title, total and timer go, unless a mode places its own." />
        <${ModeLayout} j=${j} screen="menu" title="The attract game type menu"
        hint="The menu a player opens in attract (both flipper buttons held a second), with its lines as the game lists them." />
        ${NS === "jjp" ? html`<${GameScreen} j=${j} />` : null}` : null}
      ${(j.title_keys || []).filter((k) => !((j.layout || {}).title_mode && TITLE_PLACES.has(k))).map((k) => html`<${Row} key=${k} k=${k} prefix="title:" meta=${(j.fields || {})[k]} value=${t[k]} j=${j} have=${have} />`)}</div>` : null}
  </section>`;
}

function CheckCard({ j }) {
  const c = j.check || {};
  const probs = c.problems || [];
  const code = j.code || {};                     // PAD-1384: the modes' C++, built in the app's Linux
  const codeLines = code.lines || [];
  return html`<section class=${cx("card jjpm-check", c.ok ? "ok" : "bad")}>
    <div class="hd"><span class="h2">Check</span><span class="muted small">${c.ok ? `${c.n} mode${c.n === 1 ? "" : "s"}, no problems` : `${probs.length} problem${probs.length === 1 ? "" : "s"}`}${c.when ? " - " + c.when : ""}</span>
      <span class="sp"></span><${Button} size="sm" onClick=${() => call(R("check"))}>Check again<//></div>
    ${probs.length || code.running || (code.msg && !code.ok) ? html`<div class="bd">
      ${code.running ? html`<div class="small muted">Building the ${j.code_lang ? j.code_lang.name : "C++"} in the app's Linux…</div>` : null}
      ${!code.running && code.msg && !code.ok ? html`<div class="small warn-ink">${code.msg}</div>
        ${codeLines.length ? html`<pre class="jjpm-log">${codeLines.join("\n")}</pre>` : null}` : null}
      ${probs.length ? html`<ul class="jjpm-probs">${probs.map((p) => html`<li class="mono small">${p}</li>`)}</ul>` : null}
    </div>` : null}
  </section>`;
}

function SoundsRow({ j }) {
  const s = j.sounds || {};
  return html`<div class="jjpm-sounds small">
    <span class="lbl">Hear sounds from</span>
    <${PathField} ns="modes" k="jjp_sounds" value=${s.folder} placeholder="this game's extract folder"
      onBrowse=${() => call(R("sounds_browse"))} onCommit=${(v) => call(R("set_sounds"), v)} />
    <span class="muted">${s.folder ? `${(s.have || []).length} of ${s.total} sounds found` : "Extract this game to hear its sounds"}</span>
  </div>`;
}

// PAD-1605: these modes in the Emulate tab, on the stock ISO, as Spike 2 and Spooky try theirs
function JjpTryCard({ j }) {
  const t = j.try || {};
  const c = j.check || {};
  const lines = t.lines || [];
  const why = !t.have ? "The Emulate tab is not in this app" : !c.ok ? "Fix what the check found first"
    : !t.iso ? "Pick the stock install ISO under Build first: the game runs from it" : (t.busy || (j.build || {}).busy) && !t.running ? "Wait for the build, the stick or the screens run to finish" : "";
  return html`<section class="card jjpm-try">
    <div class="hd"><span class="h2">Try it</span><span class="muted small">these modes in the emulator, on the stock ISO, without building an ISO or writing a stick</span></div>
    <div class="bd"><div class="row" style="gap:8px">
      <${Button} kind="primary" icon="play" busy=${t.running} done=${!!t.ok} disabled=${!!why || t.running}
        title=${why || "Starts the game in the Emulate tab with these modes in it. The first time for this ISO, the mode runtime is built in the app's Linux as administrator first"}
        onClick=${() => call(R("try"))}>${t.running ? "Getting ready…" : "Try it"}<//>
      ${t.running ? html`<${Button} kind="ghost" onClick=${() => call(R("try_cancel"))}>Cancel<//>` : null}
      <span class=${cx("small", t.done ? (t.ok ? "ok-ink" : "warn-ink") : "muted")}>${t.running || t.done ? t.msg || "" : "Then start a game there and make a mode's start shots: it runs inside the game."}${blocksNote(j)}</span>
    ${j.kind === "blocks" ? html`<${BotButton} slug=${j.open} />` : null}</div>
    <${LiveChange} page="jjp" label=${j.label} />
    ${lines.length && (t.running || (t.done && !t.ok)) ? html`<pre class="jjpm-log">${lines.join("\n")}</pre>` : null}
    </div>
  </section>`;
}

function BuildCard({ j }) {
  const b = j.build || {};
  const c = j.check || {};
  const lines = b.lines || [];
  return html`<section class="card jjpm-build">
    <div class="hd"><span class="h2">Build the install ISO</span><span class="muted small">the stock ISO again, with the mode runtime and these modes in it; install it the way the stock one installs</span></div>
    <div class="bd">
      <div class="jjpm-row"><span class="jjpm-lbl">Stock ISO</span><div class="jjpm-in"><${PathField} ns="modes" k="jjp_iso" value=${b.iso}
        placeholder=${`${(j.title || {}).label || "the game"}.iso`} onBrowse=${() => call(R("iso_browse"))} onCommit=${(v) => call(R("set_iso"), v)} disabled=${b.running} /></div></div>
      <div class="jjpm-row"><span class="jjpm-lbl">New ISO</span><div class="jjpm-in"><${PathField} ns="modes" k="jjp_out" value=${b.out}
        onBrowse=${() => call(R("out_browse"))} onCommit=${(v) => call(R("set_out"), v)} disabled=${b.running} /></div></div>
      <div class="row" style="gap:8px;margin-top:8px">
        <${Button} kind="primary" icon="disk" busy=${b.running} done=${!!b.ok} disabled=${b.busy || !c.ok || !b.iso}
          title=${!c.ok ? "Fix what the check found first" : "Runs in the app's Linux as administrator: it opens the ISO's game partition"}
          onClick=${() => call(R("build"))}>${b.running ? "Building…" : b.button || "Build"}<//>
        ${b.running ? html`<${Button} kind="ghost" onClick=${() => call(R("build_cancel"))}>Cancel<//>` : null}
        ${b.done && b.ok && !b.in_project ? html`<${Button} kind="ghost" onClick=${() => call(R("reveal"), "out")}>Show it<//>` : null}
        <span class=${cx("small", b.done ? (b.ok ? "ok-ink" : "warn-ink") : "muted")}>${b.msg || ""}</span>
      </div>
      ${lines.length && (b.running || (b.done && !b.ok)) ? html`<pre class="jjpm-log">${lines.join("\n")}</pre>` : null}
      <div class="small muted" style="margin-top:6px">On the machine, a file named <span class="mono">/jjpe/perm/padmodes.off</span> turns the modes off without reinstalling.</div>
    </div>
  </section>`;
}

const STICK_TIP = {
  install: "Copies these modes and the mode runtime to the stick, for the game's Update USB hot fix to install",
  off: "A stick that turns the custom modes off (they stay installed)",
  on: "A stick that turns the custom modes back on",
  remove: "A stick that takes the custom modes out and puts the game's start script back as shipped",
};

function StickCard({ j }) {
  const k = j.stick || {};
  const c = j.check || {};
  const lines = k.lines || [];
  const install = k.action === "install";
  const fsBad = k.fs && !/^FAT/i.test(k.fs);
  const why = !k.path ? "Put in a USB stick, or pick a folder to copy to one"
    : k.owner === "other" ? "This stick already has another hot fix on it"
    : install && !c.ok ? "Fix what the check found first"
    : install && !k.iso ? "Pick the stock ISO under Build first: the mode runtime is built against its system"
    : "";
  const busy = k.busy;
  const note = install && k.iso && !k.runtime_ready
    ? "The first stick for this ISO builds the mode runtime in the app's Linux as administrator. If this ISO's game has not been unpacked before, that takes a few minutes, or longer if the ISO is on a slow drive. Later sticks take seconds."
    : "";
  return html`<section class="card jjpm-stick">
    <div class="hd"><span class="h2">Write to USB stick</span><span class="muted small">no reinstall: the game's own Update USB hot fix installs the modes, scores and settings kept</span></div>
    <div class="bd">
      <div class="jjpm-row"><span class="jjpm-lbl">USB stick</span><div class="jjpm-in"><${PathField} ns="modes" k="jjp_stick" value=${k.path}
        history=${k.drives || []} placeholder="Put in a USB stick (FAT32)" browseLabel="Pick…"
        onBrowse=${() => call(R("stick_browse"))} onCommit=${(v) => call(R("set_stick"), v)} disabled=${busy} /></div></div>
      <div class="jjpm-row"><span class="jjpm-lbl">The stick</span><div class="jjpm-in row" style="gap:8px">
        <${Select} value=${k.action} options=${k.actions || []} width=${240} disabled=${busy}
          title=${STICK_TIP[k.action] || ""} onChange=${(v) => call(R("stick_action"), v)} />
        <${Button} kind="ghost" size="sm" icon="refresh" disabled=${busy} title="Look for USB sticks again"
          onClick=${() => call(R("stick_refresh"))}>Find sticks<//>
      </div></div>
      ${k.whole_can ? html`<div class="jjpm-row"><span class="jjpm-lbl"></span><div class="jjpm-in">
        <label class="row nw small" style="gap:6px" ...${tip(k.action === "remove"
          ? "Takes remote access and key borrowing out as well as the modes."
          : "Also lets this PC reach the machine over the network, and lets the machine borrow its security key from a PC running PAD's key server. The stick gets a PC setup folder and a printable sheet for whoever is at the machine.")}>
          <input type="checkbox" checked=${!!k.whole} disabled=${busy} onChange=${(e) => call(R("stick_whole"), e.target.checked)} />
          Remote access and key borrowing too</label></div></div>` : null}
      ${fsBad ? html`<${Note} kind="warn">This stick is ${k.fs}. The machine reads FAT32 sticks: format it FAT32 first.<//>` : null}
      ${k.owner === "other" ? html`<${Note} kind="warn">This stick already has a hotfix folder that is not a modes stick. Use another stick, or delete that folder first.<//>` : null}
      <div class="row" style="gap:8px;margin-top:8px">
        <${Button} kind="primary" icon="download" busy=${k.running} done=${!!k.ok} disabled=${busy || !!why}
          title=${why || (k.owner === "pad" ? "Replaces the modes stick already on it" : "Writes a hotfix folder to the top of the stick")}
          onClick=${() => call(R("write_stick"))}>${k.running ? "Writing…" : "Write to USB stick"}<//>
        ${k.running && !k.runtime_ready ? html`<${Button} kind="ghost" onClick=${() => call(R("stick_cancel"))}>Cancel<//>` : null}
        ${k.done && k.ok ? html`<${Button} kind="ghost" onClick=${() => call(R("reveal_stick"))}>Show it<//>` : null}
        <span class=${cx("small", k.done ? (k.ok ? "ok-ink" : "warn-ink") : "muted")}>${k.msg || note}</span>
      </div>
      ${lines.length && (k.running || (k.done && !k.ok)) ? html`<pre class="jjpm-log">${lines.join("\n")}</pre>` : null}
      <div class=${cx("jjpm-steps", k.done && k.ok && "jjpm-steps-now")}>
        <div class="small jjpm-steps-hd">At the machine</div>
        <ol>${(k.steps || []).map((st) => html`<li>${st}</li>`)}</ol>
      </div>
    </div>
  </section>`;
}

export function JjpModes({ s }) {
  NS = "jjp";
  const j = s.jjp || {};
  const [newMode, setNewMode] = useState(false);
  const [sheet, setSheet] = useState(false);
  const own = useOwnPick(j);   // PAD-2494
  const titles = j.titles || [];
  const have = new Set(((j.sounds || {}).have) || []);
  // PAD-1412: the game is the selected card's, no picker
  const runs = titles.filter((t) => t.can_run).map((t) => t.name);
  const selectCard = () => call("ui.select_tab", "card");
  return html`<div class="page modes-page jjpm-page">
    <div class="pagehead"><div class="grow"><h1 class="h1">Modes</h1>
      <p>Custom modes that run inside a Jersey Jack game: started by its switches or its own events, timed by its mode timer, scored by its scoring, lit with its lamps and drawn in its fonts. The game's own modes wait until yours ends, and can be changed too.</p></div>
      ${j.label ? html`<div class="actions">${j.can_run ? html`<${SheetButton} j=${j} onOpen=${() => setSheet(true)} />` : null}<span class="jjpm-game" ...${tip({ head: "The selected card's game", lines: [j.card_name || ""] })}>${(j.title || {}).name || j.label}</span></div>` : null}
    </div>
    ${!titles.length ? html`<${Empty} icon="modes" title="No games">No port reports were found in tools/jjp_emu/modes/ports.<//>` : null}
    ${titles.length && !j.card ? html`<${Empty} icon="modes" title="No card selected">Select the Jersey Jack card to make modes for: its game is the one these modes are for.
      <div style="margin-top:10px"><${Button} size="sm" kind="primary" icon="sd" onClick=${selectCard}>Select card<//></div><//>` : null}
    ${titles.length && j.card && !j.label ? html`<${Note} kind="warn">${j.card_name} isn't a game custom modes know. Modes are made for: ${runs.join(", ")}.
      <div style="margin-top:8px"><${Button} size="xs" icon="sd" onClick=${selectCard}>Select another card<//></div><//>` : null}
    ${j.label && !j.can_run ? html`<${Note} kind="warn">${(j.title || {}).name} can't run custom modes: ${(j.title || {}).why}.<//>` : null}
    ${j.can_run ? html`
      <${SoundsRow} j=${j} />
      <div class="jjpm-body">
        <div class="jjpm-side">
          <${ModeList} j=${j} own=${own} onNew=${() => setNewMode(true)} />
          <${OwnModes} j=${j} own=${own} />
        </div>
        <div class="jjpm-main">
          ${own.row ? html`<${OwnEditor} j=${j} own=${own} ns=${NS} Pick=${NamePick} />` : html`<${Editor} j=${j} have=${have} />`}
          <${TitleSettings} j=${j} have=${have} />
          <${CheckCard} j=${j} />
          <${JjpTryCard} j=${j} />
          <${StickCard} j=${j} />
          <${BuildCard} j=${j} />
        </div>
      </div>` : null}
    ${newMode ? html`<${NewJjpMode} s=${s} j=${j} onClose=${() => setNewMode(false)} />` : null}
    ${sheet && s.sheet ? html`<${RulesSheetDialog} s=${s} onClose=${() => setSheet(false)} />` : null}
    <${ShareDialogs} s=${s} ns=${NS} />
  </div>`;
}

// ------------------------------------------------------------------ Spooky (PAD-1417)
// The same page on a Spooky game: the form (the keys the Spooky runtime runs), the check, Try it
// in the Emulate tab, and the update built again with the runtime and the modes in it.
function SpookyBuildCard({ j }) {
  const b = j.build || {};
  const c = j.check || {};
  const lines = b.lines || [];
  return html`<section class="card jjpm-build">
    <div class="hd"><span class="h2">${b.head || "Build the update"}</span><span class="muted small">${b.sub || j.build_head || "the stock update again, with the mode runtime and these modes in it, under the same name"}</span></div>
    <div class="bd">
      ${b.in_project ? null : html`<div class="jjpm-row"><span class="jjpm-lbl">${b.iso_label || "Stock update"}</span><div class="jjpm-in"><${PathField} ns="modes" k=${NS + "_stock"} value=${b.iso}
        placeholder=${b.iso_hint || "the game's update as " + (j.maker || "Spooky") + " ships it"} onBrowse=${() => call(R("iso_browse"))} onCommit=${(v) => call(R("set_iso"), v)} disabled=${b.running} /></div></div>`}
      ${b.in_project ? null : html`<div class="jjpm-row"><span class="jjpm-lbl">${b.out_label || "New update"}</span><div class="jjpm-in"><${PathField} ns="modes" k=${NS + "_out"} value=${b.out}
        onBrowse=${() => call(R("out_browse"))} onCommit=${(v) => call(R("set_out"), v)} disabled=${b.running} /></div></div>`}
      <div class="row" style="gap:8px;margin-top:8px">
        <${Button} kind="primary" icon="disk" busy=${b.running} done=${!!b.ok} disabled=${b.busy || !c.ok || !b.iso || !!b.no_build}
          title=${b.no_build ? b.no_build : !c.ok ? "Fix what the check found first" : b.tip || j.build_tip || "Copies the stock update with the modes added: a minute or two"}
          onClick=${() => call(R("build"))}>${b.running ? "Building…" : b.button || "Build"}<//>
        ${b.running ? html`<${Button} kind="ghost" onClick=${() => call(R("build_cancel"))}>Cancel<//>` : null}
        ${b.done && b.ok && !b.in_project ? html`<${Button} kind="ghost" onClick=${() => call(R("reveal"), "out")}>Show it<//>` : null}
        <span class=${cx("small", b.done ? (b.ok ? "ok-ink" : "warn-ink") : "muted")}>${b.msg || ""}</span>
      </div>
      ${lines.length && (b.running || (b.done && !b.ok)) ? html`<pre class="jjpm-log">${lines.join("\n")}</pre>` : null}
      <div class="small muted" style="margin-top:6px">${b.install_note || "Install it the way a stock update installs: on a USB stick, under its own name. The game restarts once by itself on its first start after the update, to take up the modes."}</div>
    </div>
  </section>`;
}

function SpookyTryCard({ j }) {
  const b = j.build || {};
  const c = j.check || {};
  const why = !c.ok ? "Fix what the check found first" : !b.iso ? b.try_need || "Pick the stock update under Build first" : "";
  return html`<section class="card jjpm-try">
    <div class="hd"><span class="h2">Try it</span><span class="muted small">${b.try_sub || "these modes in the emulator, on the stock update, without building anything"}</span></div>
    <div class="bd"><div class="row" style="gap:8px">
      <${Button} kind="primary" icon="play" disabled=${!!why} title=${why || "Starts the game in the Emulate tab with these modes in it"}
        onClick=${() => call(R("try"))}>Try it<//>
      <span class="small muted">${b.try_note || "Then start a game there and make a mode's start shots: its panel shows over the game's screen."}${blocksNote(j)}</span>
    ${j.kind === "blocks" ? html`<${BotButton} slug=${j.open} />` : null}</div>
    <${LiveChange} page=${NS} label=${j.label} /></div>
  </section>`;
}

const blocksNote = (j) => j.kind === "blocks" && !j.no_live ? " Change this mode while the game runs, and the game gets the new rules by itself." : "";

/** PAD-2746: what became of a change saved while its game runs. */
function LiveChange({ page, label }) {
  const c = useNs("modes").live_change;
  if (!c || c.page !== page || c.label !== label) return null;
  return html`<div class=${cx("small live-change", c.warn ? "warn-ink" : "ok-ink")} style="margin-top:6px">${c.text}</div>`;
}

export function SpookyModes({ s }) {
  return html`<${MakerModes} s=${s} ns="spk" />`;
}

// PAD-2032: the same page on a Pinball Brothers game (webui/modes_pb.py)
export function PbModes({ s }) {
  return html`<${MakerModes} s=${s} ns="pb" />`;
}

// PAD-2156: the same page on a Barrels of Fun game (webui/modes_bof.py)
export function BofModes({ s }) {
  return html`<${MakerModes} s=${s} ns="bof" />`;
}

// PAD-2155: the same page on an American Pinball or Dutch Pinball game (webui/modes_proc.py)
export function ApModes({ s }) {
  return html`<${MakerModes} s=${s} ns="apm" />`;
}

export function DpModes({ s }) {
  return html`<${MakerModes} s=${s} ns="dpm" />`;
}

// PAD-2162: and on a Stern Spike 1 game (webui/modes_proc.py, the padrules engine)
export function S1Modes({ s }) {
  return html`<${MakerModes} s=${s} ns="s1m" />`;
}

// PAD-2162: and on a Chicago Gaming game: the project folder is the card, Build puts the modes into it, Try it starts the Emulate tab's image
export function CgModes({ s }) {
  return html`<${MakerModes} s=${s} ns="cgm" />`;
}

// PAD-2384: and on a Pedretti game: the project folder again, Write puts the modes into the update
export function PgModes({ s }) {
  return html`<${MakerModes} s=${s} ns="pgm" />`;
}

function MakerModes({ s, ns }) {
  NS = ns;
  const j = s[ns] || {};
  const [newMode, setNewMode] = useState(false);
  const [sheet, setSheet] = useState(false);
  const own = useOwnPick(j);   // PAD-2494
  const maker = j.maker || "Spooky";
  const titles = j.titles || [];
  const have = new Set(((j.sounds || {}).have) || []);
  const runs = titles.filter((t) => t.can_run).map((t) => t.name);
  const selectCard = () => call("ui.select_tab", "card");
  // PAD-2162: a Spike 1 card or a Chicago Gaming project in place of an update
  const nc = j.no_card || ["No update selected", `Select the ${maker} game's update to make modes for: its game is the one these modes are for.`, "Select card"];
  const scale = j.points_scale > 1 ? ` The game multiplies its own awards by ${j.points_scale} inside; the points set here are what the player gets.` : "";
  return html`<div class="page modes-page jjpm-page">
    <div class="pagehead"><div class="grow"><h1 class="h1">Modes</h1>
      <p>${j.intro || "Custom modes that run inside a Spooky game: started by its switches, scored by its own scoring, announced with its own callouts and shown on a panel in its fonts. The game's own modes wait until yours ends, and can be changed too."}${scale}</p></div>
      ${j.label ? html`<div class="actions">${j.can_run ? html`<${SheetButton} j=${j} onOpen=${() => setSheet(true)} />` : null}<span class="jjpm-game" ...${tip({ head: "The selected update's game", lines: [j.card_name || ""] })}>${(j.title || {}).name || j.label}</span></div>` : null}
    </div>
    ${!titles.length ? html`<${Empty} icon="modes" title="No games">No port reports were found in ${j.ports_dir || "tools/spooky_emu/modes/ports"}.<//>` : null}
    ${titles.length && !j.card ? html`<${Empty} icon="modes" title=${nc[0]}>${nc[1]}
      <div style="margin-top:10px"><${Button} size="sm" kind="primary" icon="sd" onClick=${selectCard}>${nc[2]}<//></div><//>` : null}
    ${titles.length && j.card && !j.label ? html`<${Note} kind="warn">${j.card_why ? j.card_why : html`${j.card_name} isn't a game custom modes know. Modes are made for: ${runs.join(", ")}.`}
      <div style="margin-top:8px"><${Button} size="xs" icon="sd" onClick=${selectCard}>Select another update<//></div><//>` : null}
    ${j.label && !j.can_run ? html`<${Note} kind="warn">${(j.title || {}).name} can't run custom modes: ${(j.title || {}).why}.<//>` : null}
    ${j.can_run ? html`
      ${ns === "pgm" ? null : html`<${SoundsRow} j=${j} />`}
      <div class="jjpm-body">
        <div class="jjpm-side">
          <${ModeList} j=${j} own=${own} onNew=${() => setNewMode(true)} />
          <${OwnModes} j=${j} own=${own} />
        </div>
        <div class="jjpm-main">
          ${own.row ? html`<${OwnEditor} j=${j} own=${own} ns=${NS} Pick=${NamePick} />` : html`<${Editor} j=${j} have=${have} />`}
          <${TitleSettings} j=${j} have=${have} />
          <${CheckCard} j=${j} />
          ${(j.build || {}).no_try ? null : html`<${SpookyTryCard} j=${j} />`}
          <${SpookyBuildCard} j=${j} />
        </div>
      </div>` : null}
    ${newMode ? html`<${NewJjpMode} s=${s} j=${j} kinds=${makerKinds(ns, j)} onClose=${() => setNewMode(false)} />` : null}
    ${sheet && s.sheet ? html`<${RulesSheetDialog} s=${s} onClose=${() => setSheet(false)} />` : null}
    <${ShareDialogs} s=${s} ns=${NS} />
  </div>`;
}

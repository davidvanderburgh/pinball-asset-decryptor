// Replace Audio: the slot list, the Original / Replacement preview panes and
// every per-slot action of the Tk tab.  Python (webui/tabs/audio.py) decides
// everything; this page renders it and plays sound with two <audio> players
// (Python says what to play with "audio_play" / "audio_stop" events, and hears
// back when a clip ends on its own, for "Play sequentially").

import { html, Roll, useEffect, useLayoutEffect, useMemo, useRef, useState, Button, Field, Select, Seg, Check, Card, Chip,
  Note, Table, useLanding, Modal, openMenu, tip, Icon, PageHead, Spinner, mediaUrl, pageZoom, call, cx, Twist, WAITING_TIP } from "../core/ui.js";
import { MarkCell, MARK_TIP, MARK_W, PickBar, markMenu, markWord, showMarks } from "../core/marks.js";
import { fonts, headWidth, rowMin, widest } from "../core/colfit.js";
import { skelRows } from "../core/skeleton.js";
import { useNs, useEvent, state } from "../core/store.js";
import { UndoButtons } from "../core/undobuttons.js";
import { useBoxMark } from "../core/undomark.js";
import { LevelBars, WaveBand, soundClock, useLevels } from "../core/soundmeter.js";
import { still } from "../core/motion.js";
import { EqCurve } from "../core/eqview.js";
import { LoudBars } from "../core/loudbars.js";
import { letGo } from "../core/letgo.js";
import { OriginalsWindow } from "./originals.js";
import { VoiceModal } from "./voice.js";
import { SongCutModal } from "./song_cut.js";
import { MIX_TIP, MixDeskModal } from "./mix_desk.js";
import { MakeSound } from "./make_sound.js";
import { SayModal, VoiceTools } from "./voices.js";
import { VoiceGather } from "./voices_gather.js";
import { TranslateButton, TranslateModal } from "./translate.js";
import { ContentSearch } from "../core/content_search.js";
import { testCol } from "../core/testtick.js";
import { compareCells, nextSort } from "../core/colsort.js";

export const css = true;

// PAD-1908: the audio profile picker at the top of the tab: which profile's loudness and EQ the tab shows
function Profiles({ pr, staged }) {
  const names = pr ? pr.names : ["Profile A"];
  const shown = pr ? pr.shown : 1;
  const opts = names.map((n, i) => ({ value: String(i + 1), label: `${i + 1}  ${n}` }));
  return html`<div class="row small aud-profiles">
    <span class="lbl nw">Audio profile:</span>
    <${Select} sm value=${String(shown)} options=${opts} title=${staged ? T.profileStaged : T.profile} width=${240} disabled=${!pr}
      onChange=${(v) => call("audio.profile_select", Number(v))} />
    <${Button} size="sm" kind="ghost" icon="plus" title=${T.profileAdd} disabled=${pr && names.length >= pr.max}
      onClick=${() => call("audio.profile_add")}>Add profile<//>
    ${pr ? html`<${Button} size="sm" kind="ghost" icon="edit" title=${staged ? T.profileRenameStaged : T.profileRename}
      onClick=${() => call("audio.profile_rename", shown)}>Rename…<//>` : null}
    ${pr && shown > 1 ? html`<${Button} size="sm" kind="ghost" icon="trash" title=${T.profileDelete}
      onClick=${() => call("audio.profile_delete", shown)}>Delete…<//>` : null}
  </div>`;
}

// ------------------------------------------------------------------ words
// (the Tk tab's tooltips, unchanged)
const T = {
  // PAD-1908: the audio profiles
  profile: "Picks the audio profile this tab shows and changes. Each profile has its own loudness and EQ for every sound and music mode file. On the machine, the operator picks one with the AUDIO PROFILE row (tick Audio Profile on the Service menu tab).",
  profileAdd: "Adds an audio profile: a copy of the one shown, which you then change. Up to 8.",
  profileRename: "Names the profile shown. The operator menu shows the name.",
  // PAD-2124: a maker whose card has no menu row for the profiles
  profileStaged: "Picks the audio profile this tab shows and changes. Each profile has its own loudness and EQ for every sound. The card is built with the profile shown here, so pick the one for the machine before you write.",
  profileRenameStaged: "Names the profile shown.",
  advLoud: "Sets how loud every replacement plays. By default each one matches the sound it replaces. You can also turn the whole build up or down.",
  profileDelete: "Deletes the profile shown, with its loudness and EQ. Profile 1 stays.",
  intro: "Assign a replacement track to any slot — almost any audio format is accepted and auto-converted — then build the update on the Write tab.",
  folder: "The project folder — shared by every tab. It is set on the Extract tab. Click to open it.",
  originals: "Find the files your replacements were made from in a folder of your own, by how they sound: the names don't matter.\n\nFor picks that are copies off a card, like the ones \"Transfer Mods to New Version\" takes from an extract of a built card: those sounds were already converted once by the Write that built that card. With your own files picked instead, the next Write converts from them. Nothing changes until you press Use.",
  fromFolder: "Pick a folder of your own files and each one becomes the replacement for the slot with the same name — for a whole set you reworked outside the app, like every clip made black and white. The file type and capital letters don't have to match (Intro.mp4 is used for Intro.mov and converted to suit it), and subfolders are fine. Nothing changes until you confirm, and every file left out is named in the log.\n\nKeep the extract's own files where they are: files dropped into the project folder only count under the card's exact name.",
  clear: "Drop every replacement picked on this tab in one go — for starting a project over without clearing 48 rows one at a time. It only drops the picks: your own files are untouched, and a slot already built into the project folder keeps the bytes it has (use “Revert all changes…” on the Write tab for those). To clear only some, select the rows — click, then Shift-click or Ctrl-click — and right-click the selection.",
  csv: "Save the whole audio table (every slot, not just the filtered view) as a CSV — name, length, format, type, replacement and changed-on-disk status — for tracking a big replacement project in a spreadsheet.",
  mixer: "Names the songs with the names the game's DJ Mixer shows, without extracting the card again. The names are read from the card this project came from. Only songs with no real name are renamed: a Sound Test name, a music ID title or a name you typed stays. The songs are filed under Music.",
  callouts: "Rename every sound to the words in the text column of this project's callouts.csv, the file Auto-name call-outs writes. Correct the words there (by hand or in a spreadsheet), save it in the project folder, then press this to bring them all back in one go. Each sound keeps its idx number, characters a file name can't hold become _, and the names are remembered for future extracts like a rename in Audio Properties.",
  updCallouts: "The other way round: write every sound's name as it is now into this project's callouts.csv, so names you gave in Audio Properties are kept there too. A row whose sound was renamed gets the new file name and words, a named sound with no row gets one, and rows for sounds this project doesn't have are kept as they are. Makes the file if the project has none. A rename in Audio Properties also updates its own row from now on.",
  comCallouts: "Take every sound's comment from the comment column of this project's callouts.csv as it is now, after you filled it in by hand, in a spreadsheet or with another tool. Each row finds its sound by its file name, or its idx number when the sound was renamed since. Only the comments change: names, types and the other columns stay as they are. A header of comment, comments or notes all work.",
  type: "Show only one kind of audio — every row matches the Type column, so a filtered list only ever holds that Type. Music = the game's song/bank tracks. Sound FX = effects named by the game's own Sound Test menu. Callouts = spoken lines found by Auto-name call-outs. Other = the rest — short unnamed effects. On a game that identifies no music at all (some pins store their songs as Sound-Test-named sequences), anything 20 seconds or longer counts as Music instead, and the Type column says so.",
  dups: "Group the slots that carry byte-identical factory audio under one row, so every copy of a sound sits together. The first tick scans the sound banks (about ten seconds). The game may play any copy of a duplicated sound, so mod them together — assign a replacement to one copy, then right-click it and choose \"Apply to all copies\".",
  show: "Narrow the list by what you've already done to it. Changed = the slots with a pending replacement or already changed on disk by a previous build. Unchanged = everything you haven't touched yet, so a part-finished pass is what's left in front of you instead of something to scroll past.",
  unused: "Ticked, the list shows every sound. Untick it to leave out the sounds whose Requests column reads None: no sound request in the game's code plays them, so the game program never asks for them and they are most likely leftovers the game does not use. Sounds with a blank Requests cell (a music bank's songs) stay in the list.\n\nThe count beside the buttons says how many are shown.",
  comments: "Show the Comment column: the notes you give sounds in Audio Properties (right-click a row, or F2), such as who says a callout or the mode it belongs to. Click its heading to sort by it, and the search box finds words in comments too.\n\nThe comments themselves live in this project's callouts.csv; this tick only shows or hides the column, and the app remembers it.",
  seq: "When a clip finishes, select and play the next row in the list, following whatever sort, search and Type filter are showing.\n\nStops at the end of the list, and any ■ (or clicking another row) stops it.",
  subst: "While playing sequentially, a row that has a replacement (picked now, or already changed on disk) plays the replacement instead of the original — the whole list sounds the way the built card will.\n\nSo anything that still sounds stock is a clip you haven't replaced yet.\n\nIt applies to the ▶ buttons too: with this ticked, pressing ▶ under Original on a row you have replaced plays your replacement, so what you hear is always what the card will play.\n\nTicking this turns on \"Play sequentially\" as well.",
  adv: "Fine-tune how replacements are encoded: experimental head/tail block handling and the anti-pop codec seed — plus machine-render preview WAVs on Build.\n\nThese are levers for chasing clicks heard on the real machine. Defaults match the standard behavior.\n\nA * on the button means at least one option is currently OFF its default (they persist between sessions) — open the dialog to see which, or to set everything back.",
  profile: "Measures every sound in the project: its level, how fast it starts and stops, and how bright it is. Flags replacements that stand out from the sounds they replace. Saves the numbers as audio_profile.csv in the project folder.",
  loop: "Loop this replacement in-game.\n\nThese music stems normally play once — there's no built-in loop — so a replacement that's shorter than the original goes silent partway through its mode. Ticking Loop bakes a forward-loop flag into the rebuilt audio (the same loop_mode flag Godot's importer would set), so the engine repeats your clip to fill the mode; the game stops or fades it on the next song change.\n\nDefaults ON for tracks with \"LOOP\" in the name (the mode music). Leave it OFF for one-shot sound effects and callouts.",
  leftOut: "The game plays nothing where it asks for this sound, and your own sounds can use its space on the card. Right-click the row and untick Leave out of the game to put it back.",
  cutOne: "This replacement is cut to the length of the sound it replaces when you Write. Its music mode files are cut the same way. Right-click the row to untick it.",
  undoNone: "Nothing to undo yet. Choosing or clearing a replacement, and a sound's loudness, EQ and length settings, can all be undone.",
  cut: "Cut every replacement that runs longer than the sound it replaces to that sound's length when you Write, instead of playing it whole.\n\nMusic mode files are cut to their sound's length the same way, and so are files in turn or at random. A song the game plays in parts is cut to the whole song's length.\n\nA shorter replacement still ends at its own length.\n\nTo cut only some replacements, leave this unticked, right-click them and tick Cut to the original's length.",
  keep: "Keep this replacement's full length.\n\nBy default every track is trimmed (or padded) to its original slot length on Write. Tick Full to skip that for this one slot, so a longer replacement plays at its full length.\n\nThe file validates and boots at any length (the game's checksums are re-forged regardless of size). Whether it actually plays to the end is up to the game: best for a cue nothing plays over — e.g. the end-of-game track before attract — since the show may still cut it short. Test on the machine.",
  level: "How loud THIS replacement lands, in dB.\n\nEvery replacement is normally gained to the loudness of the sound it replaces, so it sits with its neighbours instead of jumping out — and that ignores the level you mixed your own file at, so exporting the same track louder changes nothing. This is the way to overrule it for one clip.\n\nIt stacks on the build-wide \"Replacement loudness\" offset in Advanced Audio Options: that one moves every replacement together, this one moves this clip relative to the rest. 0 dB = whatever the rest of the build does.\n\nHandy for music, which most games mix as a bed under the callouts. Boosts are soft-limited, never hard-clipped, and the build log lists every clip you leveled by hand.\n\nA music mode's sound has a loudness of its own: play it from the row's Music modes menu and this box becomes \"Mode N's loudness\", for that file only. A sound's own offset never reaches its mode files, and on a sound with no replacement it leaves the stock sound as it is.\n\nThe Replacement preview redraws and plays at this offset, so you can see and hear it. What the preview can't show is the automatic match to the stock sound's own level: that happens when the card is built.",
  prev: "Play the row above in the list, as the sort, search and filters show it.",
  next: "Play the row below in the list, as the sort, search and filters show it.\n\nUnder Replacement, a row with a replacement plays the replacement; one without plays its original.",
  // PAD-1916: Audio balancing
  balance: "Shows how loud each replacement will play, and evens out their loudness. Audio balance report saves a spreadsheet of every replacement file by music mode, with its levels, its loudness boost and PAD's advice. Auto loudness balancing turns the files you pick up or down so they all play as loud as one file.",
  balReport: "Saves a CSV of every replacement file in the project, sorted by music mode. For each file: its length, how loud it and the stock sound are, its loudness boost, how loud it will play in the game, and PAD's warnings, such as a clipped file or peaks the limiter has to squash.",
  balAuto: "Opens a window where you pick music modes and one file, and PAD sets the other files' loudness boosts so they play as loud as that file.",
  balModes: "Tick the music modes whose files to balance. Mode 1 is each sound's own replacement.",
  balType: "Narrows the files to one type of sound. It is the list's own Type filter, so the list changes with it.",
  balIdeal: "The file the others are balanced to. Automatic lets PAD pick it. Manual lets you pick it from the files in the selection.",
  part: "Keeps only a section of a song as this sound's replacement, such as 29 seconds from the middle. Your own file is not changed.",
  paneRemove: "Takes the replacement off this sound, so the game plays the original.",
  paneRevert: "Puts the original sound back in place of the changed one.",
  splitGo: "Splits the song into its vocals and its music. Nothing is uploaded: this PC does the work.",
  splitStop: "Stops the split. Nothing is saved.",
  splitClose: "Closes this window. The split carries on. Its icon in the status bar shows how far it is, and opens this window again.",
  splitPlay: "Plays this part.",
  splitUse: "Makes this part the replacement for the sound.",
  splitFolder: "Opens the folder both parts are saved in.",
  balGo: "Sets each file's loudness boost so it plays as loud as the ideal balancing point. The ideal file keeps its own boost. Each boost stays between -12 and +12 dB.",
  balUndo: "Puts back the loudness boosts the last balancing changed.",
  levelAllMode: "A music mode's sound is in the Replacement pane, so this box is that file's own loudness, one file at a time. Load a sound's own replacement to set the rows together.",
  levelAllModes: "Give the listed sounds this same offset: pick their own replacements, one music mode's files, or every music mode's files.\n\nThe list's search box, Type filter and Show: Changed/Unchanged narrow what \"listed\" means, so set Type to Music and pick a mode to move every song's file for that mode at once. A mode's files in turn with it go too, and each file can still be set on its own afterwards from the row's Music modes menu.\n\nSetting it back to 0 the same way clears them.",
  makeSound: "Makes a new effect or a piece of music for this sound from a description. This PC does the work.",
  voice: "Makes a new callout for this sound. Type a line and a voice speaks it, or record one, then keep the part you want.",
  eq: "Shapes the tone of this replacement before it goes on the card. Cut boom, tame harsh highs, even out the level, or match it to the sound it replaces. The Replacement preview plays it with the EQ.",
  eqPreset: "Fills in ready-made settings. You can change any of them after.",
  eqMatch: "Measures the stock sound and your replacement, then sets the filters, compressor and gain so your file comes close to the stock sound's tone, evenness and loudness. You can change the result after.",
  eqMatchAll: "Matches every replacement file of the listed sounds, music modes and sounds in turn included, each to its sound's stock sound. It replaces their EQ settings.",
  eqApplyAll: "Puts these settings on every replacement file of the listed sounds, music modes and sounds in turn included. The search box and the filters decide what is listed.",
  eqMatchAllModes: "Matches replacement files of the listed sounds to their stock sounds. Pick which: every file, the sounds' own replacements, one music mode's files or every music mode's. It replaces their EQ settings.",
  eqApplyAllModes: "Puts these settings on replacement files of the listed sounds. Pick which: every file, the sounds' own replacements, one music mode's files or every music mode's. Reset first, then apply, to take the EQ off them.",
  eqHp: "Cuts everything below this pitch. Small cabinet speakers can't play deep bass, so cutting it leaves room for the rest. 0 is off.",
  eqLs: "Turns the bass up or down, below the pitch you set.",
  eqBell: "Turns one range of pitches up or down, around the pitch you set. A higher Q makes the range narrower.",
  eqHs: "Turns the treble up or down, above the pitch you set.",
  eqLp: "Cuts everything above this pitch, to take away hiss or harsh highs. 0 is off.",
  eqDeess: "Softens harsh S and T sounds in speech.",
  eqComp: "Evens out the level: quiet parts come up, loud parts come down. Heavy helps a callout cut through the game.",
  eqGain: "Turns the whole sound up or down after the EQ. A limiter stops any boost from clipping. Stern games still match each replacement's loudness to the stock sound, so there the Loudness box sets how loud it is.",
  eqPlay: "Plays the replacement with these settings in the Replacement pane.",
  levelAll: "Give every row the list is currently showing this same offset — the search box, the Type filter and Show: Changed/Unchanged all narrow what \"shown\" means.\n\nSo: set Type to Music, type this box to +4, and every song sits 4 dB above stock while the callouts stay where they are.\n\nSetting it back to 0 the same way clears them.",
};
const TYPES = ["All types", "Music", "Sound FX", "Callouts", "Other"];
const SHOWS = ["All", "Changed", "Unchanged"];
const SHOWS_OUT = [...SHOWS, "Left out"];        // PAD-2685

// ---------------------------------------------------------------- players
// One <audio> per pane, kept outside Preact so a play command can act on it
// the moment it arrives.
let actx = null;
const players = {};
function player(side) {
  if (!players[side]) {
    players[side] = { side, el: null, path: null, v: -1, playing: false, limit: null, gainDb: 0,
      node: null, raf: 0, subs: new Set(), tried: false, want: false, pendingPos: null, last: 0 };
  }
  return players[side];
}
function notify(p) { for (const fn of [...p.subs]) fn(); }
function elOf(p) {
  if (p.el) return p.el;
  const a = new Audio();
  a.preload = "metadata";
  a.addEventListener("ended", () => finished(p));
  a.addEventListener("error", () => onError(p));
  a.addEventListener("loadedmetadata", () => {
    if (p.pendingPos != null) { try { a.currentTime = p.pendingPos; } catch (e) { /* not seekable yet */ } p.pendingPos = null; }
    notify(p);
  });
  p.el = a;
  p.time = soundClock(a);      // the playhead's time, steady between the player's own updates
  return a;
}
function syncPlayer(side, pane) {
  const p = player(side);
  if (!pane) return p;
  p.limit = pane.limit ?? null;
  if (p.gainDb !== (pane.gain || 0)) { p.gainDb = pane.gain || 0; if (p.el) applyGain(p); }
  if (p.v === pane.v) return p;
  p.v = pane.v;
  stopPlayer(p);
  p.path = pane.path || null;
  p.tried = false;
  p.pendingPos = p.left && p.left.path === p.path ? p.left.pos : null;
  p.left = null;
  const a = elOf(p);
  if (p.path) { a.src = mediaUrl(p.path); a.load(); } else { a.removeAttribute("src"); try { a.load(); } catch (e) { /* empty */ } }
  notify(p);
  return p;
}
function applyGain(p) {
  const a = elOf(p);
  const db = Number(p.gainDb) || 0;
  if (db > 0 && !p.node) {
    try {
      actx = actx || new (window.AudioContext || window.webkitAudioContext)();
      const src = actx.createMediaElementSource(a);
      const g = actx.createGain();
      src.connect(g); g.connect(actx.destination);
      p.node = g;
    } catch (e) { p.node = null; }
  }
  const lin = Math.pow(10, db / 20);
  if (p.node) { p.node.gain.value = lin; a.volume = 1; } else { a.volume = Math.max(0, Math.min(1, lin)); }
}
function seekTo(p, pos) {
  const a = elOf(p);
  if (a.readyState >= 1) { try { a.currentTime = pos; } catch (e) { p.pendingPos = pos; } } else p.pendingPos = pos;
  notify(p);
}
function stopPlayer(p) {
  p.want = false;
  if (p.raf) { cancelAnimationFrame(p.raf); p.raf = 0; }
  if (p.el && !p.el.paused) p.el.pause();
  if (p.playing) { p.playing = false; notify(p); }
}
function stopAll() { for (const k of Object.keys(players)) stopPlayer(players[k]); }
// PAD-2638: the players outlive this page, and each kept a connection of the window's six.  What was loaded is loaded
// again, at the same place, when the tab comes back.
function letGoAll() {
  for (const p of Object.values(players)) {
    if (!p.el || !p.path) continue;
    p.left = { path: p.path, pos: p.el.currentTime || 0 };
    p.path = null;
    p.v = -1;
    letGo(p.el);
  }
}
function playingSide() {
  if (players.orig && players.orig.playing) return "orig";
  if (players.rep && players.rep.playing) return "rep";
  return null;
}
async function startPlayer(p, pos) {
  for (const k of Object.keys(players)) if (players[k] !== p) stopPlayer(players[k]);   // never over the sibling
  const a = elOf(p);
  if (!p.path) return;
  const dur = isFinite(a.duration) ? a.duration : 0;
  if (pos != null) seekTo(p, pos);
  else {
    const stopAt = p.limit != null ? p.limit : dur;
    if (stopAt > 0 && a.currentTime >= stopAt - 0.05) seekTo(p, 0);
  }
  applyGain(p);
  if (actx && actx.state === "suspended") actx.resume().catch(() => {});
  p.want = true;
  try {
    await a.play();
    if (!p.want) { a.pause(); return; }
    p.playing = true;
    tick(p);
  } catch (e) {
    p.playing = false;   // an unreadable file also raises "error" (see onError)
  }
  notify(p);
}
function tick(p) {
  if (p.raf) cancelAnimationFrame(p.raf);
  const step = (t) => {
    p.raf = 0;
    if (!p.playing || !p.el) return;
    if (p.limit != null && p.el.currentTime >= p.limit) {   // the trim point: what the machine plays
      p.el.pause();
      finished(p);
      return;
    }
    if (t - p.last > 50) { p.last = t; notify(p); }
    p.raf = requestAnimationFrame(step);
  };
  p.raf = requestAnimationFrame(step);
}
function finished(p) {
  if (p.raf) { cancelAnimationFrame(p.raf); p.raf = 0; }
  const was = p.playing;
  p.playing = false; p.want = false;
  try { p.el.currentTime = 0; } catch (e) { /* ignore */ }
  notify(p);
  if (was) call("audio.clip_finished", p.side, p.path);
}
async function onError(p) {
  const path = p.path;
  if (!path) return;
  if (p.tried) {
    if (p.want) { stopPlayer(p); call("audio.cant_preview", path); }
    return;
  }
  p.tried = true;
  const alt = await call("audio.playable", path);
  if (p.path !== path) return;
  if (alt) {
    const a = elOf(p);
    a.src = mediaUrl(alt); a.load();
    if (p.want) startPlayer(p, 0);
  } else if (p.want) {
    stopPlayer(p);
    call("audio.cant_preview", path);
  }
}
function usePlayer(side) {
  const [, force] = useState(0);
  useEffect(() => {
    const p = player(side);
    const fn = () => force((n) => n + 1);
    p.subs.add(fn);
    return () => p.subs.delete(fn);
  }, [side]);
  return player(side);
}

// ---------------------------------------------------------------- helpers
const clock = (s) => { s = Math.max(0, Math.floor(s || 0)); return Math.floor(s / 60) + ":" + String(s % 60).padStart(2, "0"); };
const byIndex = (list, index) => [...list].sort((a, b) => (index.get(a) ?? 1e9) - (index.get(b) ?? 1e9));

// The Tk tree's keyboard (ttk::treeview::Keynav): the arrows move from the
// FOCUS row (the cursor: the row last clicked, Ctrl-clicked, Shift-clicked or
// arrowed to), never from "the selection", so Down after Ctrl-clicking rows 3
// and 6 lands on 7.  Up/Down select only the new row; Right opens a closed
// duplicate group, Left closes an open one or steps from a copy up to its
// group row, and each then selects the focus row, as Tk did.  Shift+Up/Down
// extends from the anchor to the new row (Tk 8.6 had no Shift binding, so
// there it moved like a plain arrow).  Nothing above the top or below the
// bottom.  -> {cursor, anchor, sel, toggle?} or null (nothing to do).
export function keyNav(rows, index, cur, key, shift) {
  const n = rows ? rows.length : 0;
  if (!n) return null;
  let idx = cur.cursor != null && index.has(cur.cursor) ? index.get(cur.cursor) : -1;
  if (idx < 0) {
    for (const k of cur.sel || []) if (index.has(k) && (idx < 0 || index.get(k) < idx)) idx = index.get(k);
  }
  const r = idx >= 0 ? rows[idx] : null;
  const only = (x, extra) => ({ cursor: x.k, anchor: x.k, sel: [x.k], ...extra });
  if (key === "ArrowRight") {
    if (!r) return null;
    return only(r, r.g && !r.open ? { toggle: r.k } : {});
  }
  if (key === "ArrowLeft") {
    if (!r) return null;
    if (r.g) return r.open ? only(r, { toggle: r.k }) : null;
    if (r.d) {
      for (let j = idx - 1; j >= 0; j--) if (rows[j].g) return only(rows[j]);
    }
    return null;
  }
  if (key !== "ArrowDown" && key !== "ArrowUp") return null;
  let next;
  if (idx < 0) next = 0;
  else if (key === "ArrowDown") { if (idx >= n - 1) return null; next = idx + 1; }
  else { if (idx <= 0) return null; next = idx - 1; }
  const nr = rows[next];
  if (shift) {
    const a = cur.anchor != null && index.has(cur.anchor) ? index.get(cur.anchor) : (idx >= 0 ? idx : next);
    const lo = Math.min(a, next), hi = Math.max(a, next);
    const range = rows.slice(lo, hi + 1).filter((x) => !x.g).map((x) => x.k);
    if (range.length) return { cursor: nr.k, anchor: rows[a].k, sel: range };
  }
  return only(nr);
}

function NameCell({ r, prefix }) {
  if (r.g) return html`<span class="aud-name aud-glabel">${r.label}</span>`;
  let rel = r.k;
  if (prefix && rel.startsWith(prefix)) rel = rel.slice(prefix.length);
  const slash = rel.lastIndexOf("/");
  const dir = slash >= 0 ? rel.slice(0, slash + 1) : "";
  const base = rel.slice(slash + 1);
  const m = base.match(/^((?:\d+m\d+s\d+ - )?(?:idx\d+|music_cat\d+_\d+)) - (.+)$/);
  return html`<span class=${cx("aud-name", r.d && "aud-child")}>${dir ? html`<span class="muted">${dir}</span>` : null}${m
    ? html`<span class="mono muted">${m[1]}</span> ${m[2]}` : html`<span class=${/^(idx\d+|music_cat)/.test(base) ? "mono" : ""}>${base}</span>`}</span>`;
}

// ------------------------------------------------------------------ panes
function Pane({ side, pane, actions, extra, onPlay, onStep }) {
  const p = usePlayer(side);
  const strip = useRef(null);
  const a = p.el;
  const dur = (pane && pane.dur) || (a && isFinite(a.duration) ? a.duration : 0);
  const pos = a && p.path ? a.currentTime : 0;
  const loaded = !!(pane && pane.path);
  const lim = loaded ? pane.limit : null;
  const grow = loaded && lim == null ? pane.grow_from : null;
  let time = "0:00 / 0:00";
  if (loaded && dur > 0) {
    if (lim != null) time = `${clock(Math.min(pos, lim))} / ${clock(lim)}  (trimmed from ${clock(dur)})`;
    else if (grow) time = `${clock(pos)} / ${clock(dur)}  (original ${clock(grow)}; the sound bank grows)`;
    else time = `${clock(pos)} / ${clock(dur)}`;
  }
  const seek = (e) => {
    if (!loaded || dur <= 0 || e.button !== 0) return;
    e.preventDefault();
    const at = (ev) => {
      const r = strip.current.getBoundingClientRect();
      const frac = Math.max(0, Math.min(1, (ev.clientX - r.left) / Math.max(1, r.width)));
      let t = frac * dur;
      if (lim != null) t = Math.min(t, Math.max(0, lim - 0.05));   // nothing to hear in the trimmed tail
      syncPlayer(side, pane);
      seekTo(p, t);
    };
    at(e);
    const move = (ev) => at(ev);
    const up = () => { window.removeEventListener("mousemove", move); window.removeEventListener("mouseup", up); };
    window.addEventListener("mousemove", move); window.addEventListener("mouseup", up);
  };
  const levels = useLevels("audio.levels", loaded ? pane.path : null, pane ? pane.v : 0);
  // the playhead and the waveform's played part move every frame, outside Preact (the clock text keeps its own pace)
  const paint = useRef(null);
  paint.current = () => {
    if (!strip.current) return;
    const t = p.time && p.path ? p.time(lim ?? undefined) : 0;
    strip.current.style.setProperty("--at", dur > 0 ? Math.max(0, Math.min(1, t / dur)).toFixed(5) : "0");
  };
  useLayoutEffect(() => { paint.current(); });
  useEffect(() => {
    if (!p.playing) return undefined;
    let raf = requestAnimationFrame(function step() { paint.current(); raf = requestAnimationFrame(step); });
    return () => cancelAnimationFrame(raf);
  }, [p.playing]);
  const pct = (t) => `${Math.max(0, Math.min(100, (t / dur) * 100))}%`;
  const hint = !loaded ? (pane ? pane.hint : "")
    : pane.spec_state === "rendering" ? "rendering preview…" : pane.spec ? "" : "(preview needs ffmpeg)";
  return html`<div class="aud-pane">
    <div class="row aud-pane-hd">
      <span class="eyebrow nw">${pane ? pane.base : ""}</span>
      ${loaded ? html`<span class=${cx("mono small ellip", side === "rep" ? "acc-ink" : "muted")} title=${pane.path}>— ${pane.name}</span>` : null}
      <span class="grow"></span>
      ${actions}
    </div>
    <div ref=${strip} class=${cx("aud-strip", loaded && "live", levels && "waved", !loaded && hint && hint.length > 60 && "tall")} onMouseDown=${seek}
      role=${loaded ? "slider" : undefined} aria-label=${loaded ? "Seek" : undefined}
      aria-valuemin="0" aria-valuemax=${Math.round(dur)} aria-valuenow=${Math.round(pos)}>
      ${loaded && pane.spec ? html`<img src=${mediaUrl(pane.spec)} alt="" draggable="false" />` : null}
      ${levels ? html`<${WaveBand} data=${levels} gain=${pane.gain} />` : null}
      ${hint ? html`<span class="aud-hint">${hint}</span>` : null}
      ${loaded && dur > 0 && lim != null ? html`<i class="aud-cut" style=${`left:${pct(lim)}`}><b>trimmed</b></i>` : null}
      ${loaded && dur > 0 && grow && grow < dur ? html`<i class="aud-grow" style=${`left:${pct(grow)}`}><b>original ended; bank grows</b></i>` : null}
      ${loaded && pane.eq ? html`<b class="aud-eq" title=${pane.eq}>EQ</b>` : null}
      ${loaded && pane.gain ? html`<b class="aud-gain">${(pane.gain > 0 ? "+" : "") + Math.round(pane.gain)} dB</b>` : null}
      ${loaded && dur > 0 ? html`<i class="aud-head"></i>` : null}
    </div>
    <div class="row aud-transport">
      <span class="row aud-keys">
        <${Button} size="sm" kind="ghost" icon="prev" label="Previous" title=${T.prev} onClick=${() => onStep(side, -1)} />
        <${Button} size="sm" icon=${p.playing ? "pause" : "play"} label=${p.playing ? "Pause" : "Play"}
          onClick=${() => { if (p.playing) stopPlayer(p); else onPlay(side); }}>${p.playing ? "Pause" : "Play"}<//>
        <${Button} size="sm" kind="ghost" icon="next" label="Next" title=${T.next} onClick=${() => onStep(side, 1)} />
        <${Button} size="sm" kind="ghost" icon="stop" label="Stop" onClick=${() => {
          stopAll(); seekTo(p, 0); call("audio.stop"); }} />
      </span>
      <span class="mono small muted nw aud-clock">${time}</span>
      <${LevelBars} data=${levels} playing=${p.playing} time=${() => p.time(lim ?? undefined)} gain=${() => p.gainDb} />
      ${extra ? html`<span class="grow"></span>${extra}` : null}
    </div>
  </div>`;
}

function Loudness({ s, selRel, onBalance }) {
  const [val, setVal] = useState(s.level ?? "0");
  const modes = s.level_modes || [];
  const focused = useRef(false);
  const timer = useRef(0);
  useEffect(() => { if (!focused.current) setVal(s.level ?? "0"); }, [s.level, selRel]);
  const send = (v, rel) => {
    clearTimeout(timer.current);
    timer.current = setTimeout(() => { if (rel) call("audio.set_level", rel, v); }, 200);
  };
  return html`<span class="row aud-loud" style="gap:8px">
    <label class="lbl nw" for="aud-db" ...${tip(T.level)}>${s.level_label || "Loudness for this clip:"}</label>
    <span class=${cx("field sm aud-db", !s.level_enabled && "disabled")} ...${tip(T.level)}>
      <input id="aud-db" type="number" min="-12" max="12" step="1" value=${val} disabled=${!s.level_enabled}
        aria-label="Loudness in dB"
        onFocus=${() => { focused.current = true; }} onBlur=${() => { focused.current = false; }}
        onInput=${(e) => { setVal(e.target.value); send(e.target.value, selRel); }} />
      <span class="muted">dB</span>
    </span>
    <${Button} size="sm" kind="ghost" disabled=${!s.level_enabled || (s.level_all === false && !modes.length)}
      title=${modes.length ? T.levelAllModes : s.level_all === false ? T.levelAllMode : T.levelAll}
      onClick=${(e) => modes.length ? openMenu(e.currentTarget, [
        { label: "The listed sounds' own replacements", icon: "audio", disabled: s.level_all === false,
          title: s.level_all === false ? T.levelAllMode : T.levelAll,
          onClick: () => call("audio.level_apply_all", val, "own") },
        { sep: true },
        ...modes.map((x) => ({ label: `${x.label}'s files (${x.files})`, icon: "music",
          onClick: () => call("audio.level_apply_all", val, `mode:${x.m}`) })),
        modes.length > 1 ? { label: `Every music mode's files (${modes.reduce((a, x) => a + x.files, 0)})`, icon: "music",
          onClick: () => call("audio.level_apply_all", val, "modes") } : null,
      ], { align: "right" }) : call("audio.level_apply_all", val)}>Apply to all shown<//>
    <${Button} size="sm" kind="ghost" icon="wave" busy=${!!s.bal_busy} disabled=${!s.level_enabled} title=${T.balance}
      onClick=${(e) => openMenu(e.currentTarget, [
        { label: "Audio balance report…", icon: "download", title: T.balReport, disabled: !!s.bal_busy,
          onClick: () => call("audio.balance_report") },
        { label: "Auto loudness balancing…", icon: "audio", title: T.balAuto, onClick: onBalance },
      ], { align: "right" })}>Audio balancing…<//>
  </span>`;
}

// ---------------------------------------------------------------- Audio balancing (PAD-1916)
export function BalanceModal({ data, s, onClose, onReload }) {
  const [ticked, setTicked] = useState(() => new Set(data.modes.filter((x) => x.files).map((x) => x.m)));
  const [ideal, setIdeal] = useState(null);
  const [files, setFiles] = useState(null);
  const [done, setDone] = useState(null);
  const [err, setErr] = useState("");
  const [bars, setBars] = useState(null);       // PAD-2759: {files, now: {key: bar}, was (before balancing), leveling}
  const run = useRef(Date.now());               // this selection's number: what an older one still measures is dropped
  const busy = !!s.bal_busy;
  const mods = data.modes.filter((x) => ticked.has(x.m));
  const count = mods.reduce((a, x) => a + x.files, 0);
  const reset = () => { run.current += 1; setIdeal(null); setFiles(null); setDone(null); setErr(""); setBars(null); };
  const mine = (fn) => (e) => { if (e.run == null || e.run === run.current) fn(e); };
  useEffect(() => {        // the list's filter changed: the counts did, and a picked file may be gone
    reset();
  }, [data]);
  useEvent("balance_bars", mine((e) => setBars({ files: e.files, now: {} })));
  useEvent("balance_bar", mine((e) => setBars((b) => b && { ...b, now: { ...b.now, ...e.bars } })));
  useEvent("balance_ideal", mine((e) => { setErr(""); setFiles(null); setIdeal(e); }));
  useEvent("balance_applied", mine((e) => {
    setErr(""); setDone(e);
    setBars((b) => b && { ...b, now: e.bars, was: e.was, leveling: true });
  }));
  useEvent("balance_error", mine((e) => setErr(e.error || "")));
  const tick = (m, on) => { const n = new Set(ticked); if (on) n.add(m); else n.delete(m); setTicked(n); reset(); };
  const manual = async () => {
    const got = await call("audio.balance_files", [...ticked]);
    setIdeal(null); setDone(null); setErr("");
    setFiles(got || []);
    if (bars) unshort(); else if (got && got.length) call("audio.balance_measure", [...ticked], run.current);
  };
  // another ideal file: a bar that stopped short of the last one's line has not of this one's
  const unshort = () => setBars((b) => b && { ...b,
    now: Object.fromEntries(Object.entries(b.now).map(([k, v]) => [k, v.state === "short" ? { ...v, state: "ok" } : v])) });
  const undo = async () => {
    if (!await call("audio.balance_undo")) return;
    setDone(null);
    setBars((b) => b && b.was ? { ...b, now: b.was, was: null } : b);
  };
  const plays = ideal && (bars && bars.now[ideal.key] ? bars.now[ideal.key].est : ideal.est);
  const what = [data.type && data.type !== "All types" ? `Type: ${data.type}` : "",
    data.voice ? `Voice: ${data.voice}` : "", data.search ? `search "${data.search}"` : ""].filter(Boolean).join(", ");
  return html`<${Modal} title="Auto loudness balancing" icon="audio" wide cls="aud-bal" onClose=${onClose}
    footer=${html`
      <${Button} kind="ghost" icon="download" title=${T.balReport} disabled=${busy}
        onClick=${() => call("audio.balance_report")}>Audio balance report…<//>
      ${done && done.undo ? html`<${Button} kind="ghost" icon="undo" title=${T.balUndo}
        onClick=${undo}>Undo balancing<//>` : null}
      <span class="grow"></span>
      ${busy ? html`<${Spinner} /><span class="muted small">${s.bal_busy}</span>` : null}
      <${Button} onClick=${onClose}>Close<//>
      <${Button} kind="primary" title=${T.balGo} disabled=${busy || !ideal || !count}
        onClick=${() => { setDone(null); setErr(""); call("audio.balance_apply", [...ticked], ideal.key, run.current); }}>Auto balance loudness<//>`}>
    <div class="stack" style="gap:12px">
      <p class="aud-expl">Turns the chosen files up or down so they all play as loud as one file, the ideal balancing point. It works on the sounds the list shows${what ? html` (now ${what}, ${data.shown} sounds)` : html` (${data.shown} sounds)`}.</p>
      <div class="stack" style="gap:6px" ...${tip(T.balModes)}>
        <span class="eyebrow">Music modes</span>
        <div class="aud-bal-grid">
          ${data.modes.map((x) => html`<${Check} checked=${ticked.has(x.m)} disabled=${!x.files}
            label=${`${x.label} · ${x.files} file${x.files === 1 ? "" : "s"}`} onChange=${(v) => tick(x.m, v)} />`)}
        </div>
        <div class="row small" style="gap:8px">
          <${Button} size="sm" kind="ghost" onClick=${() => { setTicked(new Set(data.modes.filter((x) => x.files).map((x) => x.m))); reset(); }}>All<//>
          <${Button} size="sm" kind="ghost" onClick=${() => { setTicked(new Set()); reset(); }}>None<//>
        </div>
      </div>
      <div class="row" style="gap:8px;align-items:center" ...${tip(T.balType)}>
        <span class="lbl nw">Type</span>
        <${Seg} value=${data.type} options=${TYPES} onChange=${async (v) => { await call("audio.set_type", v); onReload(); }} />
        <span class="muted small">${count} file${count === 1 ? "" : "s"} selected</span>
      </div>
      <div class="stack" style="gap:6px">
        <div class="row" style="gap:8px;align-items:center">
          <span class="eyebrow grow">Ideal balancing point</span>
          <${Button} size="sm" drop title=${T.balIdeal} disabled=${busy || !count}
            onClick=${(e) => openMenu(e.currentTarget, [
              { label: "Automatic: PAD picks the file", icon: "search", onClick: () => { reset(); call("audio.balance_ideal", [...ticked], run.current); } },
              { label: "Manual: I pick the file…", icon: "edit", onClick: manual },
            ], { align: "right" })}>Set ideal balancing point<//>
        </div>
        ${files ? html`<${Select} value=${ideal ? ideal.key : ""} width=${640} title=${T.balIdeal}
          options=${[{ value: "", label: files.length ? "Pick the file to balance to…" : "No files in the selection" },
            ...files.map((f) => ({ value: f.key, label: f.label }))]}
          onChange=${(v) => { const f = files.find((x) => x.key === v); setDone(null); unshort(); setIdeal(f ? { key: f.key, label: f.label, why: "Picked by you." } : null); }} />` : null}
        <div class=${cx("field aud-bal-ideal", !ideal && "muted")} aria-label="Ideal balancing point">
          <span class="mono ellip">${ideal ? ideal.label : "Not set yet"}</span>
          ${plays != null ? html`<span class="grow"></span><span class="muted small nw">plays at ${plays.toFixed(1)} LUFS</span>` : null}
        </div>
      </div>
      ${bars ? html`<${LoudBars} files=${bars.files} bars=${bars.now} ideal=${ideal ? ideal.key : ""} leveling=${bars.leveling} />` : null}
      ${ideal && ideal.why ? html`<span class="muted small wrap">${ideal.why}</span>` : null}
      ${err ? html`<${Note} kind="err">${err}<//>` : null}
      ${done ? html`<${Note} kind="ok">${done.text}<//>` : null}
    </div>
  <//>`;
}

// ---------------------------------------------------------------- EQ (PAD-1774)
function EqNum({ eq, k, min, max, step = 1, unit, set, label, width = 64 }) {
  const [txt, setTxt] = useState(String(eq[k]));
  useEffect(() => { setTxt(String(eq[k])); }, [eq[k]]);
  return html`<span class="field sm" style=${`width:${width + (unit ? 30 : 0)}px;gap:4px`}>
    <input type="number" min=${min} max=${max} step=${step} value=${txt} aria-label=${label}
      style=${`width:${width - 12}px;text-align:right`}
      onInput=${(e) => { setTxt(e.target.value); const v = Number(e.target.value); if (e.target.value !== "" && Number.isFinite(v)) set(k, v); }} />
    ${unit ? html`<span class="muted">${unit}</span>` : null}
  </span>`;
}

// PAD-2758: the sound under the curve, with a line going through it while the Replacement pane plays it.  Every edit makes
// the pane a new copy, so the last one's waveform stays until the next is read.
function EqSound({ pane, name }) {
  const p = usePlayer("rep");
  const strip = useRef(null), kept = useRef(null);
  const mine = !!(pane && pane.path && pane.name === name), blank = !!pane && !pane.path, calm = still();
  const got = useLevels("audio.levels", mine ? pane.path : null, pane ? pane.v : 0);
  if (mine && got) kept.current = got;
  else if (!mine && !blank) kept.current = null;
  const levels = kept.current, on = mine && p.path === pane.path, moving = on && p.playing;
  const dur = (mine && pane.dur) || (levels && levels.seconds) || 0, lim = mine && pane.limit != null ? pane.limit : undefined;
  const paint = useRef(null);
  paint.current = () => {
    if (!strip.current) return;
    let t = on && p.time ? p.time(lim) : 0;
    if (calm) t = Math.floor(t);
    strip.current.style.setProperty("--at", dur > 0 ? Math.max(0, Math.min(1, t / dur)).toFixed(5) : "0");
  };
  useLayoutEffect(() => { paint.current(); });
  useEffect(() => {
    if (!moving || calm) return undefined;           // calm: the player's own updates repaint it often enough
    let raf = requestAnimationFrame(function step() { paint.current(); raf = requestAnimationFrame(step); });
    return () => cancelAnimationFrame(raf);
  }, [moving, calm]);
  return html`<div ref=${strip} class="eqv-sound" aria-hidden="true">
    ${levels ? html`<${WaveBand} data=${levels} gain=${pane ? pane.gain : 0} /><i class="eqv-head"></i>`
      : html`<span class="small muted">${blank && pane.hint ? pane.hint : "Play shows the sound here."}</span>`}
  </div>`;
}

// PAD-1781: data.extra = a flipper sound in attract, a sound on a shot or a jukebox song:
// no stock sound to match and no shown rows to share with, so those buttons stay off
export function EqModal({ data, s, onClose }) {
  const [eq, setEq] = useState(data.eq);
  const [desc, setDesc] = useState(data.desc || "");
  const [err, setErr] = useState("");
  const [preset, setPreset] = useState("");
  const [tone, setTone] = useState(null), [slow, setSlow] = useState(false);
  const timer = useRef(0);
  const busy = !!s.eq_busy;
  const push = (next) => {
    clearTimeout(timer.current);
    timer.current = setTimeout(async () => {
      const got = await call("audio.eq_set", data.rel, next);
      if (got) setDesc(got.desc || "");
    }, 250);
  };
  const set = (k, v) => { const next = { ...eq, [k]: v }; setSlow(false); setEq(next); setPreset(""); push(next); };
  const setAll = (next) => { setSlow(false); setEq(next); push(next); };
  useEffect(() => {
    let live = true;
    call("audio.eq_tone", data.rel).then((got) => { if (live && got) setTone(got); });
    return () => { live = false; };
  }, [data.rel]);
  useEvent("eq_done", (e) => {
    if (e.rel !== data.rel) return;
    if (e.error) { setErr(e.error); return; }
    if (e.state) { setErr(""); setSlow(true); setEq(e.state.eq); setDesc(e.state.desc || ""); setPreset(""); }
  });
  const num = (k, min, max, unit, step, label) => html`<${EqNum} eq=${eq} k=${k} min=${min} max=${max}
    step=${step || 1} unit=${unit} set=${set} label=${label} width=${unit === "Hz" ? 76 : 60} />`;
  const row = (name, tipText, ...cells) => html`<div class="row" style="gap:8px;align-items:center" ...${tip(tipText)}>
    <span class="lbl nw" style="width:96px">${name}</span>${cells}</div>`;
  // PAD-1893: with music mode files listed, the bulk buttons ask which files: all, the sounds'
  // own replacements, one music mode's or every music mode's
  const modes = data.modes || [];
  const scopeMenu = (go) => [
    { label: `Every file listed (${data.shown})`, icon: "audio", onClick: () => go("all") },
    { label: `The listed sounds' own replacements (${data.own || 0})`, icon: "audio", disabled: !data.own,
      onClick: () => go("own") },
    { sep: true },
    ...modes.map((x) => ({ label: `${x.label}'s files (${x.files})`, icon: "music", onClick: () => go(`mode:${x.m}`) })),
    modes.length > 1 ? { label: `Every music mode's files (${modes.reduce((a, x) => a + x.files, 0)})`, icon: "music",
      onClick: () => go("modes") } : null,
  ];
  const presets = [{ value: "", label: "Presets…" }, ...data.presets.map((p, i) => ({ value: String(i), label: p.name }))];
  return html`<${Modal} title=${`EQ: ${data.name}`} icon="audio" onClose=${onClose}
    footer=${html`
      ${data.extra ? null : html`<${Button} kind="ghost" title=${modes.length ? T.eqMatchAllModes : T.eqMatchAll} disabled=${busy}
        onClick=${(e) => modes.length ? openMenu(e.currentTarget, scopeMenu((sc) => call("audio.eq_match_all", sc)), { align: "right" })
          : call("audio.eq_match_all")}>Match all shown<//>
      <${Button} kind="ghost" title=${modes.length ? T.eqApplyAllModes : T.eqApplyAll} disabled=${busy || !data.shown}
        onClick=${(e) => modes.length ? openMenu(e.currentTarget, scopeMenu((sc) => call("audio.eq_apply_all", eq, sc)), { align: "right" })
          : call("audio.eq_apply_all", eq)}>Apply to all shown<//>`}
      <span class="grow"></span>
      <${Button} kind="ghost" onClick=${() => { setPreset(""); setAll({ ...data.defaults }); }}>Reset<//>
      <${Button} icon="play" title=${T.eqPlay} onClick=${() => call("audio.eq_play", data.rel)}>Play<//>
      <${Button} kind="primary" onClick=${onClose}>Close<//>`}>
    <div class="stack" style="gap:10px">
      <div class="eqv">
        <${EqCurve} eq=${eq} data=${data} tone=${tone} slow=${slow} desc=${desc} />
        <${EqSound} pane=${(s.panes || {}).rep} name=${data.pane} />
      </div>
      <div class="row" style="gap:8px;align-items:center">
        <${Select} sm value=${preset} options=${presets} title=${T.eqPreset} width=${220}
          onChange=${(v) => { setPreset(v); if (v !== "") setAll({ ...data.defaults, ...data.presets[Number(v)].eq }); }} />
        <span class="grow"></span>
        ${busy ? html`<${Spinner} />` : null}
        ${data.extra ? null : html`<${Button} size="sm" icon="search" title=${T.eqMatch} disabled=${busy || !data.can_match}
          onClick=${() => { setErr(""); call("audio.eq_match", data.rel); }}>${busy ? "Matching…" : "Match the stock sound"}<//>`}
      </div>
      ${err ? html`<${Note} kind="err">Could not match it: ${err}<//>` : null}
      ${row("High-pass", T.eqHp, num("hp", 0, 1000, "Hz", 10, "High-pass frequency"))}
      ${row("Low shelf", T.eqLs, num("ls_f", 30, 600, "Hz", 10, "Low shelf frequency"), num("ls_g", -12, 12, "dB", 0.5, "Low shelf gain"))}
      ${row("Bell 1", T.eqBell, num("b1_f", 40, 16000, "Hz", 10, "Bell 1 frequency"), num("b1_g", -12, 12, "dB", 0.5, "Bell 1 gain"),
        html`<span class="muted small">Q</span>`, num("b1_q", 0.3, 8, "", 0.1, "Bell 1 Q"))}
      ${row("Bell 2", T.eqBell, num("b2_f", 40, 16000, "Hz", 10, "Bell 2 frequency"), num("b2_g", -12, 12, "dB", 0.5, "Bell 2 gain"),
        html`<span class="muted small">Q</span>`, num("b2_q", 0.3, 8, "", 0.1, "Bell 2 Q"))}
      ${row("High shelf", T.eqHs, num("hs_f", 1500, 16000, "Hz", 100, "High shelf frequency"), num("hs_g", -12, 12, "dB", 0.5, "High shelf gain"))}
      ${row("Low-pass", T.eqLp, num("lp", 0, 20000, "Hz", 100, "Low-pass frequency"))}
      ${row("De-esser", T.eqDeess, html`<${Check} checked=${!!eq.deess} onChange=${(v) => set("deess", v ? 1 : 0)} label="Soften S sounds" />`)}
      ${row("Compressor", T.eqComp, html`<${Seg} value=${eq.comp} onChange=${(v) => set("comp", v)}
        options=${[{ value: 0, label: "Off" }, { value: 1, label: "Light" }, { value: 2, label: "Medium" }, { value: 3, label: "Heavy" }]} />`)}
      ${row("Gain", T.eqGain, num("gain", -18, 18, "dB", 0.5, "Output gain"))}
      <div class="small muted">${desc ? `In use: ${desc}.` : (data.extra ? "No EQ: the file goes on as it is." : "No EQ: the replacement goes on as it is.")}</div>
    </div>
  <//>`;
}

// PAD-1781: the EQ button on a jukebox song, a sound on a shot or an attract flipper sound.
// *target* is "@juke:k", "@shot:k" or "@attract:k"; onDone runs when its EQ window closes.
// *own*: away from the Audio tab (the Attract tab) nothing else plays the Replacement pane, so the
// window's Play is heard through PanePlayHere while it is open
function PanePlayHere() {
  useEvent("audio_play", (e) => {
    const pane = ((state.audio || {}).panes || {})[e.pane];
    const p = syncPlayer(e.pane, pane);
    if (!pane || pane.path !== e.path) return;
    startPlayer(p, e.pos);
  }, []);
  useEffect(() => () => stopPlayer(player("rep")), []);
  return null;
}

export function FileEq({ target, on, disabled, own, onDone }) {
  const s = useNs("audio");
  const [data, setData] = useState(null);
  const open = async () => { const got = await call("audio.eq_open", target); if (got) setData(got); };
  // a set width: "EQ on" and "EQ" keep the row's next button in line
  return html`<span style="display:inline-block;min-width:60px;text-align:center"><${Button} size="sm" kind="ghost" disabled=${disabled} onClick=${open}
      title=${on ? "Its own EQ is on. Click to change it or switch it off."
        : "Change how this sound plays on the machine: bass, treble, loudness. Off by default."}>${on ? "EQ on" : "EQ"}<//></span>
    ${data && own ? html`<${PanePlayHere} />` : null}
    ${data ? html`<${EqModal} data=${data} s=${s} onClose=${() => { setData(null); if (onDone) onDone(); }} />` : null}`;
}

// ---------------------------------------------------------------- dialogs
// PAD-1069: a comment on any sound (who says it, the mode, what plays it), kept in the
// project's callouts.csv; a sound whose name can't change gets only the comment
function PropsModal({ data, onClose }) {
  const [name, setName] = useState(data.label || "");
  const [cat, setCat] = useState(data.category || "other");
  const [note, setNote] = useState(data.comment || "");
  const renamable = data.renamable !== false;
  const ok = () => {
    onClose();
    if (renamable) call("audio.rename", data.rel, name, cat, note);
    else call("audio.set_comment", data.rel, note);
  };
  return html`<${Modal} title="Audio Properties" icon="edit" onClose=${onClose}
    footer=${html`<${Button} kind="danger" onClick=${onClose}>Cancel<//><${Button} kind="primary" onClick=${ok}>OK<//>`}>
    <div onKeyDown=${(e) => { if (e.key === "Enter") { e.preventDefault(); ok(); } }} class="stack" style="gap:10px">
      <div class=${cx("msg", !renamable && "mono")}>${data.prompt}</div>
      ${renamable ? html`
      ${data.suggestions && data.suggestions.length ? html`<div class="small muted" style="font-style:italic">Pick one of the game's own Sound Test names, or type anything:</div>` : null}
      <${Field} value=${name} onChange=${setName} list="aud-sugg" autoFocus />
      <datalist id="aud-sugg">${(data.suggestions || []).map((x) => html`<option value=${x} />`)}</datalist>
      <div class="row wrap">
        <span class="lbl">Type:</span>
        <${Select} value=${cat} options=${data.cats} onChange=${setCat} width=${150} />
        <span class="small muted" style="font-style:italic">(the Type is remembered with the name)</span>
      </div>` : null}
      <label class="lbl" for="aud-note">Comment:</label>
      <span class="field"><input id="aud-note" type="text" aria-label="Comment" value=${note} autoFocus=${!renamable}
        placeholder="Who says it, the mode it belongs to, what plays it…" onInput=${(e) => setNote(e.target.value)} /></span>
      <div class="small muted" style="font-style:italic">Kept in this project's callouts.csv (comment column), so it stays with the sound when you extract again or share the file.</div>
    </div>
  <//>`;
}

function AdvancedModal({ data, onClose }) {
  const [cfg, setCfg] = useState({ ...data.cfg });
  const put = (k) => (v) => setCfg((c) => ({ ...c, [k]: v }));
  // macOS has no SD card size control on the Write tab (write.card_size_supported)
  const plat = (state.write || {}).platform;
  const mac = plat ? plat === "darwin" : /Mac/.test(navigator.platform || "");
  const ok = () => { onClose(); call("audio.advanced_set", cfg); };
  // builds other than Spike 2's read only the loudness row (PAD-588): the rest
  // are Spike 2 encoder levers, left as they are when restoring from here
  const full = data.full !== false;
  const defaults = () => setCfg((c) => ({ ...c, loudness: "match", loudness_db: 0,
    ...(full ? { head_mode: "encode", leadout: "silence", previews: false,
      experiment_idxs: "", slot_seed: false, slot_seed_db: 65 } : {}) }));
  const num = (k, lo, hi, step) => html`<span class="field sm aud-num"><input type="number" min=${lo} max=${hi} step=${step}
    value=${cfg[k]} onInput=${(e) => put(k)(e.target.value)} /></span>`;
  return html`<${Modal} title="Advanced Audio Options" icon="gear" wide onClose=${onClose}
    footer=${html`<${Button} onClick=${defaults}>Restore defaults<//><span class="grow"></span>
      <${Button} onClick=${onClose}>Cancel<//><${Button} kind="primary" onClick=${ok}>OK<//>`}>
    <div class="stack aud-adv" style="gap:10px" onKeyDown=${(e) => { if (e.key === "Enter" && e.target.tagName === "INPUT") { e.preventDefault(); ok(); } }}>
      ${full ? html`<p class="aud-p">How Stern Spike 2 audio replacements are encoded. The loudness setting below is an everyday one; the rest are experiment levers. Defaults match the standard behavior; change one thing at a time when chasing a click on the real machine.</p>
      <hr />` : null}
      <div class="row wrap"><span class="lbl nw">Replacement loudness:</span>
        <${Select} value=${cfg.loudness} options=${data.loudness} onChange=${put("loudness")} width=${340} />
        <span class="lbl">then</span>${num("loudness_db", -12, 12, 1)}<span class="lbl">dB</span></div>
      ${full ? null : html`<p class="aud-expl">This row moves every replacement in the build together. For one clip on its own, use the "Loudness for this clip" box beside the Replacement preview; its dB adds to this one.
By default each replacement is matched to the loudness of the sound it replaces, so it sits with its neighbours. Use the dB box to sit above or below stock. "Normalize each replacement to full scale" turns the match off: each replacement is made as loud as it can go, plus the dB box. Boosts are soft-limited, never hard-clipped.</p>`}
      ${data.own ? html`<p class="aud-expl">"Keep each replacement's own level" plays each file as loud as you mixed it, plus the dB box.</p>` : null}
      ${full ? html`<p class="aud-expl">This row is the setting for the WHOLE build: it moves every replacement together. For one clip on its own, use the "Loudness for this clip" box beside the Replacement preview on the Audio tab (its dB stacks on top of this one).
By default every replacement is gained to the same loudness as the sound it replaces, so it sits with its neighbours instead of jumping out. That match ignores the level you mixed your own file at: exporting the same track louder and rebuilding produces exactly the same card. Use the dB box to sit deliberately above or below stock — handy for music, which Stern mixes as a bed under the callouts. "Normalize to full scale" ignores the stock level instead and pushes each replacement as loud as the codec will carry. Boosts are soft-limited, never hard-clipped. The build log records whichever setting built the card.</p>
      <hr />
      <div class="kv aud-kv">
        <span class="k">Head block (first 4.5 ms):</span><${Select} value=${cfg.head_mode} options=${data.head} onChange=${put("head_mode")} />
        <span class="k">Tail block (last 4.5 ms):</span><${Select} value=${cfg.leadout} options=${data.leadout} onChange=${put("leadout")} />
        <span class="k">Only these idx numbers:</span>
        <div class="row wrap"><${Field} sm value=${cfg.experiment_idxs} onChange=${put("experiment_idxs")} width=${180} />
          <span class="small muted" style="font-style:italic">head/tail modes only, e.g. 231, 258 — blank = all; lets one card carry treated slots and untouched controls</span></div>
      </div>
      <hr />
      <div class="row wrap"><${Check} checked=${cfg.slot_seed} onChange=${put("slot_seed")} label="Anti-pop codec seed for silent / quiet callouts" />
        <span class="lbl">level -</span>${num("slot_seed_db", 40, 90, 5)}<span class="lbl">dBFS</span></div>
      <p class="aud-expl">Mixes an inaudible low tone (default -65 dBFS) into replacements so a callout is never completely silent. On some machines a silent or very quiet replacement clicks at the start while audible ones and the stock callouts do not — the machine's audio output adds that pop on dead silence (the decoded audio itself is correct). Keeping a whisper-level signal present is meant to stop that. Turn on if silent or quiet replacements click at the start; combine with the 'only these idx numbers' box above to seed some slots and leave others as an on-card A/B. Experimental, hardware-unverified.</p>
      <hr />
      <div class="row wrap"><span class="lbl"><b>Blip-free callouts: always on.</b> A replaced sound plays your audio for its whole length, with no scrap of the original inside it. There is nothing to switch on.</span></div>
      <p class="aud-expl">What it does, technically. At boot the game reads two ~512-byte windows out of every sound's body to work out that sound's decoder settings, and each result feeds the next, so the whole sound bank is one forward chain. Re-encoding a sound changes those bytes and desyncs the chain, which makes the machine reboot the moment any audio plays. The old fix put the original bytes back in just those two windows, but they sit inside the audible part, so you heard a ~6 ms scrap of the ORIGINAL sound twice inside every replacement (the "blip"). Instead, every build now stashes a copy of the original window bytes inside the game program and adds a small piece of code that points the boot-time read at the copy, for the replaced sounds only. The game then sees exactly what it saw on a stock card while the card itself carries your audio end to end. Because the game program gets longer, this needs the Linux filesystem driver, the same as full-size video replacement. A direct-SD write, a computer without that driver, or a game program it can't safely patch gets the old fix instead (the ~6 ms scrap stays), and the Write Complete message says which one your card got. Every build checks all the sounds' settings against the patched program first and uses the old fix if anything would drift.</p>
      <hr />
      <div class="row wrap"><span class="lbl"><b>Longer and shorter replacements: always on.</b> Each replacement plays at its own length, longer or shorter than the sound it replaces. There is nothing to switch on.</span></div>
      <p class="aud-expl">What it does. The card's sound bank records where every sound starts and how long it is, so a sound can't get longer in place without stranding every sound after it. Instead, a replacement of a different length goes into new space at the end of the bank, and a copy of that sound's record is added pointing at it. Nothing that already exists moves, so every other sound on the card is untouched, and the game's play tables are re-pointed at the copy so it is the one that plays. Confirmed on a real machine: longer cues play, do not loop, and cut off correctly. A replacement that ends at least 0.1 s before the sound it replaces gets its own length the same way, so the game stops playing it where your audio ends instead of holding it through silence. A sound with files to play in turn keeps the original's length, because those files play for as long as it does. The file gets bigger, so this needs the Linux filesystem driver, the same as full-size video replacement; a direct-SD write fits each replacement to the original's length instead (longer is trimmed, shorter padded with silence). How much fits. The game can only open a sound bank up to about 2 GB, and every lengthened sound is added on top of the original bank at its whole length, not just the extra (on Godzilla 1.16 that is room for about 45 minutes of lengthened stereo sound). Past that, the lengthened sounds go into extra sound banks of their own beside it (image-sc01.bin and on, the way Stern's music titles keep their songs), so they are not trimmed for it, songs the game plays in parts (an intro, the song, an outro) included. A few sounds stay in the main bank and are trimmed there when it is full (for example one the game never plays through its sound list, or one that shares its sound ids with a music mode's file kept in the main bank); the log names them. The lengthened sounds need room on the card's games partition, which they share with full-size replacement videos, and a stock 8 GB card can have only a few hundred MB free. When that room runs short, longer sounds are trimmed to fit it and named in the log. ${mac ? "A build for a bigger SD card, which this app can make on Windows and Linux, gives" : "SD card size on the Write tab gives"} the games partition more room.</p>
      <hr />
      <${Check} wrap checked=${cfg.previews} onChange=${put("previews")} label="On Build, export machine-render WAVs of every changed sound (hear exactly what the card will play)" />
      <p class="aud-expl">Previews land in a ${"<build name>"}_machine_previews folder next to the built image. Note: they show what our decoder renders — an artifact the real machine adds on its own cannot appear in a preview.</p>` : null}
    </div>
  <//>`;
}

// -------------------------------------------------------------------- tab
// The columns that only hold a control or a mark (px); the others fit their cells (useFit)
const FIXED = { play: 30, mark: MARK_W, loop: 58, keep: 58 };
// Simon (2026-11-21): "another column (Probably audio, video, images and even text) to account for whether the
// asset is original or custom (custom being an asset that isn't original but has been extracted from the current
// card)" - the Images tab's Origin column and words
const ORG_TIP = "Origin: Original is the official card's asset; Custom is not the official card's, but was on the card this project was extracted from.";
const ROW_H = 32;
const isWaiting = (r) => !!r.w;      // PAD-2280: its file is still to come
const MIN_W = { "#0": 220, rep: 110, cm: 90 };   // the columns that stretch (cm: PAD-1069's Comment)
// PAD-2442: heading, narrowest and widest px of the columns that fit their cells
const FIT = { org: ["Origin", 58, 120], len: ["Length", 66, 160], fmt: ["Format", 104, 260], type: ["Type", 64, 160],
              voice: ["Voice", 64, 200], rq: ["Requests", 58, 120], lvl: ["Level", 58, 120] };
const NO_ROWS = [];
// The rows here are the filtered ones, so a column only grows until the next scan: typing in Search doesn't make the
// columns jump.  Measured again once the web fonts load.
function useFit(rows, scanning) {
  const [loaded, setLoaded] = useState(false);
  useEffect(() => {
    let alive = true;
    if (document.fonts && document.fonts.ready) document.fonts.ready.then(() => { if (alive) setLoaded(true); });
    return () => { alive = false; };
  }, []);
  const kept = useRef({});
  return useMemo(() => {
    const f = fonts(), sans = `13px ${f.sans}`, mono = `12.5px ${f.mono}`;
    const seen = {};
    for (const k in FIT) seen[k] = new Set();
    for (const r of rows) {
      seen.org.add(r.og); seen.len.add(r.len); seen.fmt.add(r.fmt); seen.type.add(r.type);
      seen.voice.add(r.vo); seen.rq.add(r.rq || "None"); seen.lvl.add(r.lvl);
    }
    const was = scanning || kept.current.loaded !== loaded ? {} : kept.current;
    const out = { loaded };
    for (const [k, [label, min, max]] of Object.entries(FIT)) {
      const cells = widest(["len", "rq", "lvl"].includes(k) ? mono : sans, seen[k], max);
      out[k] = Math.max(min, was[k] || 0, Math.min(max, Math.max(cells, headWidth(f.cond, label))));
    }
    kept.current = out;
    return out;
  }, [rows, loaded, scanning]);
}
// A control inside a row: its second click of a double-click does nothing
// (one picker, one play, one toggle), and the double-click never reaches the
// row, whose double-click opens the replacement picker.
const once = (fn) => (e) => { e.stopPropagation(); if (e.detail > 1) return; fn(e); };
const noDbl = (e) => e.stopPropagation();

// PAD-998: a window row's ▶ plays its file in the Replacement pane behind the window, where the
// pane's own Stop can't be reached: while that file plays the button turns into ■ and stops it
function RowPlay({ path, title, onPlay }) {
  const p = usePlayer("rep");
  const on = !!path && p.path === path && (p.playing || p.want);
  return html`<${Button} size="sm" kind="ghost" icon=${on ? "stop" : "play"} title=${on ? "Stop" : title}
    onClick=${() => { if (on) { stopPlayer(p); call("audio.stop"); } else onPlay(); }} />`;
}

// PAD-1074: the list's own ▶ turns into ■ while that row's sound plays in either pane (the pane
// says which row it holds), and stops it as the pane's ■ does; a mode's file or a jukebox song
// playing in the pane names no row, so every row keeps its ▶ then
function TrackPlay({ r, panes, onPlay }) {
  const po = usePlayer("orig"), pr = usePlayer("rep");
  const live = (p, pane) => !!pane && pane.rel === r.k && !!p.path && p.path === pane.path && (p.playing || p.want);
  const p = live(po, panes.orig) ? po : live(pr, panes.rep) ? pr : null;
  const label = p ? "Stop" : "Play";
  return html`<button type="button" class=${"aud-rowplay" + (p ? " on" : "")} aria-label=${label} ...${tip(label)} onDblClick=${noDbl}
    onClick=${once(() => { if (p) { stopAll(); seekTo(p, 0); call("audio.stop"); } else onPlay(); })}><${Icon} name=${p ? "stop" : "play"} /></button>`;
}

// PAD-998: ▶ / ■ that plays a file right where it is, on a page with no Replacement pane (the Attract
// page's flipper sounds: their ▶ played into the Audio tab's pane, which isn't mounted there, so it
// played nothing): a player of its own, never one of the panes
let fileV = 0;
export function FilePlay({ path, title }) {
  const p = usePlayer("file");
  const on = !!path && p.path === path && (p.playing || p.want);
  useEffect(() => () => { const f = player("file"); if (f.path === path) stopPlayer(f); }, [path]);
  return html`<${Button} size="sm" kind="ghost" icon=${on ? "stop" : "play"} title=${on ? "Stop" : title} disabled=${!path}
    onClick=${() => { if (on) stopPlayer(p); else startPlayer(syncPlayer("file", { path, v: ++fileV }), 0); }} />`;
}

// PAD-2286: a song split into its vocals and its music. Python (webui/split_song.py) holds the state, so a
// split carries on while the window is closed (the dock, core/dock.js).
// PAD-2479: the song's waveform stands over the split and then parts into the two, once per split.
const SPLIT_PARTS = [["vocals", "Vocals", "The singing on its own"], ["instrumental", "Instrumental", "The music without the singing"]];
// a waveform on its dark strip; with onSeek a press or a drag on it moves the playhead
function SplitStrip({ data, kind, box, onSeek }) {
  const mine = useRef(null), el = box || mine;
  const down = (e) => {
    if (e.button !== 0) return;
    e.preventDefault();
    const at = (ev) => {
      const r = el.current && el.current.getBoundingClientRect();
      if (r) onSeek(Math.max(0, Math.min(1, (ev.clientX - r.left) / Math.max(1, r.width))));
    };
    const up = () => { window.removeEventListener("mousemove", at); window.removeEventListener("mouseup", up); };
    window.addEventListener("mousemove", at); window.addEventListener("mouseup", up);
    at(e);
  };
  return html`<div ref=${el} class=${cx("aud-split-strip", kind, onSeek && "live")} onMouseDown=${onSeek && down}>
    ${data ? html`<${WaveBand} data=${data} />` : null}
    ${onSeek ? html`<i class="aud-head"></i>` : null}
  </div>`;
}

// One part: its play button, its level and its waveform. The "file" player is shared, so one part sounds at a time.
export function SplitPart({ path, kind, label, what, levels, used, onUse, playTip = T.splitPlay, useTip = T.splitUse }) {
  const p = usePlayer("file");
  const strip = useRef(null);
  const mine = p.path === path, on = mine && (p.playing || p.want), calm = still();
  const dur = (levels && levels.seconds) || (mine && p.el && isFinite(p.el.duration) ? p.el.duration : 0);
  const load = () => (mine ? p : syncPlayer("file", { path, v: ++fileV }));
  const seek = (part) => {
    const q = load(), end = dur || (isFinite(q.el.duration) ? q.el.duration : 0);
    if (end > 0) seekTo(q, Math.min(part * end, Math.max(0, end - 0.05)));
  };
  useEffect(() => () => { const f = player("file"); if (f.path === path) stopPlayer(f); }, [path]);
  // the playhead moves every frame; on a computer set to reduce motion it steps once a second
  const paint = useRef(null);
  paint.current = () => {
    if (!strip.current) return;
    let t = !mine || !p.el ? 0 : p.pendingPos ?? (p.playing ? p.time() : p.el.currentTime);
    if (calm && p.playing) t = Math.floor(t);
    strip.current.style.setProperty("--at", dur > 0 ? Math.max(0, Math.min(1, t / dur)).toFixed(5) : "0");
  };
  useLayoutEffect(() => { paint.current(); });
  const moving = mine && p.playing;
  useEffect(() => {
    if (!moving || calm) return undefined;           // calm: the player's own updates repaint it often enough
    let raf = requestAnimationFrame(function step() { paint.current(); raf = requestAnimationFrame(step); });
    return () => cancelAnimationFrame(raf);
  }, [moving, calm]);
  const pos = mine && p.el ? p.pendingPos ?? p.el.currentTime : 0;
  return html`<div class=${cx("aud-split-part", used && "on")}>
    <div class="aud-split-row">
      <${Button} cls="aud-split-play" size="sm" kind="ghost" icon=${on ? "pause" : "play"} title=${on ? "Pause" : playTip}
        onClick=${() => { if (on) stopPlayer(p); else startPlayer(load(), null); }} />
      <div class="aud-split-name"><div class="b">${label}</div><div class="muted small">${what}</div></div>
      <span class="aud-split-now">
        ${levels && !calm ? html`<${LevelBars} quiet data=${levels} playing=${moving} time=${() => p.time()} />` : null}
        ${dur ? html`<span class="mono small muted nw">${`${clock(pos)} / ${clock(dur)}`}</span>` : null}
      </span>
      ${used ? html`<span class="aud-split-used"><${Icon} name="check" />In use</span>`
        : html`<${Button} size="sm" title=${useTip} onClick=${onUse}>Use as replacement<//>`}
    </div>
    ${levels === null ? null : html`<${SplitStrip} box=${strip} kind=${kind} data=${levels} onSeek=${seek} />`}
  </div>`;
}

// The two parts. A split nobody has seen the end of parts first: the song's waveform, from where it stood (top: its place
// on the screen), fades into the two and they move to their rows. phase: wait (their levels are being read), part, "".
function SplitParts({ d, song, top }) {
  const [v] = useState(() => ++fileV);
  const vocals = useLevels("audio.levels", d.parts.vocals, v), music = useLevels("audio.levels", d.parts.instrumental, v);
  const data = { vocals, instrumental: music };
  const [phase, setPhase] = useState(() => (d.fresh && song && !still() ? "wait" : ""));
  const list = useRef(null);
  useEffect(() => { if (d.fresh) call("audio.split_seen"); }, []);
  useEffect(() => {
    if (phase !== "wait") return undefined;
    if (vocals === null || music === null) { setPhase(""); return undefined; }       // no picture of one: just the rows
    if (vocals && music) { setPhase("part"); return undefined; }
    const late = setTimeout(() => setPhase(""), 5000);
    return () => clearTimeout(late);
  }, [phase, vocals, music]);
  useLayoutEffect(() => {
    const el = list.current;
    if (!phase || !el) return;
    const strips = [...el.querySelectorAll(".aud-split-part .aud-split-strip")];
    const h = strips.length ? strips[0].offsetHeight : 0;
    const had = top == null ? el.offsetHeight / 2 - h / 2 : (top - el.getBoundingClientRect().top) / pageZoom();
    const from = Math.max(0, Math.min(el.offsetHeight - h, had));
    el.style.setProperty("--from", `${from}px`);
    if (strips.length) el.style.setProperty("--fit", strips[0].offsetWidth / el.offsetWidth);
    for (const s of strips) s.style.setProperty("--dy", `${from - s.offsetTop}px`);
  }, [phase]);
  const ended = (e) => { if (e.animationName === "aud-part") setPhase(""); };
  return html`<div ref=${list} class=${cx("stack aud-split-parts", phase)} onAnimationEnd=${ended}>
    ${phase ? html`<div class="aud-split-whole" aria-hidden="true"><${SplitStrip} data=${song} /></div>` : null}
    ${SPLIT_PARTS.map(([k, label, what]) => html`<${SplitPart} key=${k} kind=${k} path=${d.parts[k]} label=${label} what=${what}
      levels=${data[k]} used=${d.used === k} onUse=${() => call("audio.split_use", k)} />`)}
  </div>`;
}

export function SplitModal({ d }) {
  const close = () => call("audio.split_close");
  const go = () => call("audio.split_start");
  const st = d.state;
  const [v] = useState(() => ++fileV);
  const song = useLevels("audio.levels", st === "error" ? null : d.source, v);
  const strip = useRef(null), top = useRef(null);      // where the song's waveform stood when the split ended
  useLayoutEffect(() => { if (strip.current) top.current = strip.current.getBoundingClientRect().top; });
  const foot = st === "ask" ? html`<span class="grow"></span><${Button} onClick=${close}>Cancel<//>
      <${Button} kind="primary" title=${T.splitGo} onClick=${go}>${d.size ? `Download ${d.size} MB and split` : "Split the song"}<//>`
    : st === "work" ? html`<${Button} kind="ghost" icon="stop" title=${T.splitStop} disabled=${d.stopping}
        onClick=${() => call("audio.split_cancel")}>${d.stopping ? "Stopping…" : "Stop"}<//>
      <span class="grow"></span><${Button} title=${T.splitClose} onClick=${close}>Close<//>`
    : st === "done" ? html`<${Button} kind="ghost" icon="folder" title=${T.splitFolder} onClick=${() => call("audio.split_reveal")}>${d.reveal}<//>
      <span class="grow"></span><${Button} onClick=${close}>Close<//>`
    : html`<span class="grow"></span><${Button} onClick=${close}>Close<//>
      ${d.retry ? html`<${Button} kind="primary" title=${T.splitGo} onClick=${go}>Try again<//>` : null}`;
  return html`<${Modal} dock="split" title="Split vocals and music" icon="music" onClose=${close} footer=${foot}>
    <div class="stack" style="gap:12px">
      <div class="mono ellip" ...${tip(d.name)}>${d.name}</div>
      ${(st === "ask" || st === "work") && song !== null ? html`<${SplitStrip} box=${strip} data=${song} />` : null}
      ${st === "ask" ? html`<p class="aud-split-p">Makes two files from this song: the vocals on their own, and the music without them. Both are saved in your project, and you can use either one as the replacement.</p>
        <p class="aud-split-p muted">${d.size ? `The first split downloads the song splitter once (${d.size} MB). ` : ""}This PC does the work, and nothing is uploaded. It takes a few minutes at most on most PCs, and needs about 5 GB of free memory.</p>
        <p class="aud-split-p muted small">Uses Demucs by Meta and ONNX Runtime by Microsoft, both under the MIT license.</p>` : null}
      ${st === "work" ? html`<div class="row" style="gap:10px;align-items:center">
          <div class=${cx("pbar", d.pct ? "live" : "busy")} role="progressbar" aria-valuemin="0" aria-valuemax="100" aria-valuenow=${d.pct}>
            <i style=${d.pct ? `width:${d.pct}%` : ""}></i></div>
          <span class="aud-split-pct">${d.pct ? `${d.pct}%` : ""}</span></div>
        <span class="muted small">${d.stopping ? "Stopping…" : d.text}</span>` : null}
      ${st === "done" ? html`<${SplitParts} d=${d} song=${song} top=${top.current} />
        ${d.quiet ? html`<${Note}>Hardly any vocals were found in this song.<//>` : null}
        <span class="muted small">${`The replacement goes on ${d.slot}.`}</span>` : null}
      ${st === "error" ? html`<${Note} kind="err">${d.error}<//>` : null}
    </div>
  <//>`;
}

// PAD-1004: the Jukebox and Sounds on shots lists sort by a column's title: the first click sorts by it
// (A to Z, or most first where the column says desc), the second turns it round, the third gives the
// list its own order back. Only the view sorts: the list's own order (#) stays as it was.
// cols: {key: {val(row), desc}}
function useColSort(rows, cols) {
  const [by, setBy] = useState(null);
  const click = (k) => setBy((c) => nextSort(c, k, !!cols[k].desc));
  const shown = useMemo(() => {
    if (!by || !cols[by.key]) return rows;
    const val = cols[by.key].val;
    return [...rows].sort((a, b) => compareCells(val(a), val(b), by.desc) || a.k - b.k);
  }, [rows, by]);
  const Th = ({ k, children }) => html`<th><button type="button" class="aud-sort"
    ...${tip(by && by.key === k && by.desc !== !!cols[k].desc ? "Click for the list's own order" : "Click to sort by this")}
    onClick=${() => click(k)}>${children}${by && by.key === k ? (by.desc ? " ▼" : " ▲") : ""}</button></th>`;
  return { shown, Th, sorted: !!by && !(by.key === "k" && !by.desc) };
}

// PAD-685: the jukebox - the song modes play one of these songs, drawn at random, each with its own
// intro video: the header button opens its song list
function JukeboxButton({ j, onOpen }) {
  return html`<span ...${tip({ head: "Jukebox", lines: j.tip || [] })}><${Button} kind="ghost" icon="audio"
    onClick=${() => (j.why ? call("audio.jukebox_action", "why") : onOpen())}>${j.n ? `Jukebox (${j.n})` : "Jukebox"}<//></span>`;
}

// PAD-1003: a song's intro video, watched in a window over the jukebox's. A file the page's engine
// can't play as it is (an .avi, .wmv, .mpg, ProRes...), or plays with no picture, plays from a copy
// Python makes of it
const H264 = 'video/mp4; codecs="avc1.42E01E"';
function JukeVideo({ k, path, name, onClose }) {
  const [src, setSrc] = useState(path);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  useEffect(() => { stopAll(); call("audio.stop"); }, []);
  const onError = async () => {
    if (src !== path || busy) { setErr(err || "This video can't be played here."); return; }
    setBusy(true);
    const fmt = document.createElement("video").canPlayType(H264) ? "mp4" : "webm";
    const got = (await call("audio.jukebox_preview", k, fmt)) || {};
    setBusy(false);
    if (got.path) setSrc(got.path); else setErr(got.error || "This video can't be played here.");
  };
  return html`<${Modal} title=${name} icon="video" wide onClose=${onClose}
    footer=${html`<span class="small mono muted grow ellip">${path}</span><${Button} kind="primary" onClick=${onClose}>Close<//>`}>
    <div class="thumb aud-juke-video">
      ${err ? html`<span class="err-ink">${err}</span>`
        : busy ? html`<span class="row"><${Spinner} /><span>Preparing a preview copy…</span></span>`
        : html`<video key=${src} src=${mediaUrl(src)} controls autoplay playsinline onError=${onError}
            onLoadedMetadata=${(e) => { if (!e.currentTarget.videoWidth && src === path) onError(); }}></video>`}
    </div>
  <//>`;
}
const JUKE_COLS = { k: { val: (g) => g.k }, audio: { val: (g) => g.audio }, video: { val: (g) => g.video || "" },
  weight: { val: (g) => Number(g.weight), desc: true } };

// PAD-1007: the jukebox's pools - each of the game's musics draws from its own pool's songs (the song
// modes, the special modes, the background music): the window shows one pool at a time.
// PAD-1008: a song's ▶ sits before its name, as the intro video's button does before the video's (and
// a sound's in the Sounds on shots window before the sound's)
function JukeboxModal({ data, onClose }) {
  const [d, setD] = useState(data);
  const [watch, setWatch] = useState(null);
  const act = async (a) => { const got = await call("audio.jukebox_action", a); if (got) setD(got); };
  const songs = d.songs || [];
  const pools = d.pools || [];
  const pool = pools.find((p) => p.key === d.pool) || pools[0] || { intro: true };
  const full = (d.total ?? songs.length) >= (d.max || 0);
  const weights = (d.weights || []).map((w) => ({ value: String(w.w), label: w.label }));
  const { shown, Th, sorted } = useColSort(songs, JUKE_COLS);
  const moveTip = sorted ? "Sort by # to move songs: the list is sorted by another column" : undefined;
  return html`<${Modal} title="Jukebox" icon="audio" wide remember="jukebox" onClose=${onClose}
    footer=${html`<${Button} icon="plus" disabled=${d.running || full || !!d.why}
        title=${full ? `At most ${d.max} songs` : "Choose songs' audio files, and their intro videos with them: a video goes with the song of the same name"}
        onClick=${() => act("add")}>Add songs…<//>
      <${Button} kind="ghost" icon="trash" disabled=${d.running || !songs.length}
        title="Take every song out of the jukebox to start over (it asks first)"
        onClick=${() => act("clear")}>Clear all…<//>
      <span class="muted small" title="Every pool's songs count toward the most the jukebox takes">${d.total ?? songs.length} of ${d.max} songs in all</span>
      <span class="grow"></span>
      <${Button} kind="primary" onClick=${onClose}>Close<//>`}>
    <div class="stack" style="gap:10px">
      <p class="aud-p">${d.tip}</p>
      ${d.why ? html`<${Note} kind="warn">${d.why}<//>` : null}
      ${pools.length > 1 ? html`<div class="row aud-juke-pools" style="gap:10px;flex-wrap:wrap">
        <${Seg} value=${d.pool} options=${pools.map((p) => ({ value: p.key, label: `${p.name} (${p.n || 0})`, title: p.about }))}
          onChange=${(v) => act(`pool:${v}`)} />
        <span class="muted small">${pool.about}</span></div>` : null}
      ${songs.length ? html`<div class="aud-juke"><table>
        <thead><tr><${Th} k="k">#<//><${Th} k="audio">Song<//><${Th} k="video">Intro video<//><${Th} k="weight">How often<//><th></th></tr></thead>
        <tbody>${shown.map((g) => html`<tr class=${cx(g.gone && "gone")} title=${g.gone ? "A file of this song is not on this PC any more" : ""}>
          <td class="muted">${g.n ?? g.k}</td>
          <td><span class="nw"><${RowPlay} path=${g.path} title="Play this song" onPlay=${() => act(`play:${g.k}`)} /> ${g.audio}</span></td>
          <td>${!pool.intro ? html`<span class="muted" title="This music opens with no intro video of its own, so its songs show none">none</span>`
            : g.video ? html`<span class="nw"><${Button} size="sm" kind="ghost" icon="video" title="Watch this intro video"
              onClick=${() => setWatch(g)} /> ${g.video}</span>`
            : html`<span class="muted">its song mode's own</span>`}</td>
          <td><${Select} sm value=${String(g.weight)} options=${weights} disabled=${d.running}
            onChange=${(v) => act(`weight:${g.k}:${v}`)} width=${110} /></td>
          <td class="nw">
            <${FileEq} target=${`@juke:${g.k}`} on=${g.eq} disabled=${d.running} onDone=${() => act(`pool:${d.pool}`)} />
            <${Button} size="sm" kind="ghost" icon="more" title="More for this song" onClick=${(e) => openMenu(e.currentTarget, [
              pool.intro ? { label: g.video ? "Change the intro video…" : "Choose an intro video…", icon: "video", disabled: d.running,
                title: "The video the song mode opens with when this song is drawn, the song's name in it", onClick: () => act(`video:${g.k}`) } : null,
              pool.intro && g.video ? { label: "Watch the intro video", icon: "play", onClick: () => setWatch(g) } : null,
              pool.intro && g.video ? { label: "Use the song mode's own intro", icon: "undo", disabled: d.running, onClick: () => act(`novideo:${g.k}`) } : null,
              pool.intro ? { sep: true } : null,
              { label: "Move up", icon: "up", disabled: d.running || sorted || (g.n ?? g.k) === 1, title: moveTip, onClick: () => act(`up:${g.k}`) },
              { label: "Move down", icon: "down", disabled: d.running || sorted || (g.n ?? g.k) === songs.length, title: moveTip, onClick: () => act(`down:${g.k}`) },
              { sep: true },
              { label: "Take out of the jukebox", icon: "x", disabled: d.running, onClick: () => act(`off:${g.k}`) },
            ].filter(Boolean), { align: "right" })} />
          </td></tr>`)}</tbody></table></div>`
        : pools.length > 1 ? html`<div class="muted">No songs in ${pool.name} yet: the game plays its own music there.</div>`
        : html`<div class="muted">No songs yet. Add the songs' audio files, and their intro videos with them: Hey Jude.mp4 is the intro of Hey Jude.wav.</div>`}
    </div>
    ${watch ? html`<${JukeVideo} k=${watch.k} path=${watch.vpath} name=${watch.video} onClose=${() => setWatch(null)} />` : null}
  <//>`;
}

// PAD-945: sounds on the shots of the game's modes - a hit on a shot while one of the game's modes
// runs plays a sound: the header button (and a row's right-click) opens the list
function ShotsButton({ g, onOpen }) {
  return html`<span ...${tip({ head: "Sounds on shots", lines: g.tip || [] })}><${Button} kind="ghost" icon="audio"
    onClick=${() => (g.why ? call("audio.shots_action", "why") : onOpen())}>${g.n ? `Sounds on shots (${g.n})` : "Sounds on shots"}<//></span>`;
}

const SHOT_COLS = { k: { val: (r) => r.k }, mode: { val: (r) => r.mode }, shot: { val: (r) => r.shot },
  sound: { val: (r) => r.sound } };

function ShotsModal({ data, onClose }) {
  const [d, setD] = useState(data);
  const [mode, setMode] = useState("");
  const [shot, setShot] = useState("");
  const [lit, setLit] = useState("");
  const act = async (a) => { const got = await call("audio.shots_action", a); if (got) setD(got); };
  const rows = d.rows || [];
  const modes = d.modes || [];
  const shots = d.shots || [];
  const m = mode || (modes[0] || {}).value || "";
  const s = shot || (shots[0] || {}).value || "";
  const litOk = (d.lit_ok || []).includes(s);
  const l = litOk ? lit : "";
  const full = rows.length >= (d.max || 0);
  const { shown, Th } = useColSort(rows, SHOT_COLS);
  return html`<${Modal} title="Sounds on shots" icon="audio" wide remember="shots" onClose=${onClose}
    footer=${html`<span class="grow"></span><${Button} kind="primary" onClick=${onClose}>Close<//>`}>
    <div class="stack" style="gap:10px">
      <p class="aud-p">${d.tip}</p>
      ${d.why ? html`<${Note} kind="warn">${d.why}<//>` : null}
      ${rows.length ? html`<div class="aud-juke"><table>
        <thead><tr><${Th} k="k">#<//><${Th} k="mode">In the game's mode<//><${Th} k="shot">When this shot is hit<//><${Th} k="sound">It plays<//><th></th></tr></thead>
        <tbody>${shown.map((r) => html`<tr class=${cx(r.gone && "gone")} title=${r.gone ? "This sound's file is not on this PC any more" : ""}>
          <td class="muted">${r.k}</td>
          <td><span class="nw">${r.mode}</span></td>
          <td><span class="nw">${r.shot}</span></td>
          <td><span class="nw"><${RowPlay} path=${r.path} title="Play this sound" onPlay=${() => act(`play:${r.k}`)} /> ${r.sound}</span></td>
          <td class="nw">
            <${FileEq} target=${`@shot:${r.k}`} on=${r.eq} disabled=${d.running} onDone=${() => act("rows")} />
            <${Button} size="sm" kind="ghost" icon="x" title="Take this one out" disabled=${d.running} onClick=${() => act(`off:${r.k}`)} />
          </td></tr>`)}</tbody></table></div>`
        : html`<div class="muted">None yet. Pick a mode, a shot and a sound below, then Add.</div>`}
      ${d.why ? null : html`<div class="row wrap" style="gap:8px">
        <span class="lbl nw">In</span>
        <${Select} sm value=${m} options=${modes} onChange=${setMode} width=${200} title="One of the game's modes" />
        <span class="lbl nw">when</span>
        <${Select} sm value=${s} options=${shots} onChange=${setShot} width=${200} title="The shot (the game's own switch name)" />
        <span class="lbl nw">is hit</span>
        ${(d.lits || []).length > 1 ? html`<${Select} sm value=${l} options=${d.lits || []} onChange=${setLit} width=${140} disabled=${!litOk}
          title=${litOk ? "Any time, or only while the shot's light shows this color (the color it was lit when it was hit). A shot can have a sound for each color." : "The app cannot read this shot's light, so its sound plays at any hit."} />` : null}
        <span class="lbl nw">play</span>
        <${Button} size="sm" drop title="The sound: one of the game's own (in the project's audio folder) or a file of yours"
          onClick=${() => act("choose")}>${d.pick || "Choose a sound…"}<//>
        <${Button} size="sm" kind="primary" icon="plus" disabled=${!d.pick || !m || !s || full || d.running}
          title=${full ? `At most ${d.max}` : !d.pick ? "Choose the sound first" : "Add this sound on that shot"}
          onClick=${() => act(`add:${m}:${s}:${l}`)}>Add<//>
      </div>`}
    </div>
  <//>`;
}

export default function AudioTab() {
  const s = useNs("audio");
  useBoxMark(s.undo_mark, ".aud-page .aud-box-");
  const shell = useNs("shell");
  const rows = s.rows || NO_ROWS;
  const fitW = useFit(rows, !!s.scanning);
  const panes = s.panes || {};
  const [sel, setSel] = useState(s.sel || []);
  const selRef = useRef(sel); selRef.current = sel;
  const anchor = useRef(null);
  const cursor = useRef(null);         // the Tk tree's focus row (see keyNav)
  const sentSel = useRef(null);        // the last selection this page sent
  const wrapRef = useRef(null);
  const [props, setProps] = useState(null);
  const [eqData, setEqData] = useState(null);
  const [voice, setVoice] = useState(null);       // PAD-2284: the Voice studio's data
  const [say, setSay] = useState(null);           // PAD-2335: the data of "Speak the lines"
  const [adv, setAdv] = useState(null);
  const [bal, setBal] = useState(null);           // PAD-1916: the Auto loudness balancing window's data
  const openBal = async () => { const d = await call("audio.balance_open"); if (d) setBal(d); };
  const [juke, setJuke] = useState(null);
  const [shotsWin, setShotsWin] = useState(null);
  const selKey = JSON.stringify(s.sel || []);
  useEffect(() => {
    const next = s.sel || [];
    setSel(next);
    // a selection Python made (sequential play, a pick, a rename) moves the
    // focus row to it; the echo of the page's own selection leaves it be
    if (selKey !== sentSel.current && next.length) { cursor.current = next[0]; anchor.current = next[0]; }
    // PAD-592: a row sent here from another tab (the Video tab's clip sounds) comes to the
    // middle of the list when it is out of sight or at its very edge (under the header)
    if (selKey !== sentSel.current && next.length === 1) {
      requestAnimationFrame(() => {
        const el = wrapRef.current && wrapRef.current.querySelector(".scroller");
        const i = indexRef.current.get(next[0]);
        if (!el || i == null) return;
        const y = i * ROW_H;
        if (y < el.scrollTop + ROW_H || y + ROW_H * 3 > el.scrollTop + el.clientHeight) {
          el.scrollTop = Math.max(0, y - Math.floor(el.clientHeight / 2));
        }
      });
    }
  }, [selKey]);
  const index = useMemo(() => new Map(rows.map((r, i) => [r.k, i])), [rows]);
  const indexRef = useRef(index); indexRef.current = index;

  // keep the players on what the panes hold
  useEffect(() => { syncPlayer("orig", panes.orig); }, [panes.orig && panes.orig.v, panes.orig && panes.orig.limit, panes.orig && panes.orig.gain]);
  useEffect(() => { syncPlayer("rep", panes.rep); }, [panes.rep && panes.rep.v, panes.rep && panes.rep.limit, panes.rep && panes.rep.gain]);
  useEvent("audio_play", (e) => {
    const pane = ((state.audio || {}).panes || {})[e.pane];
    const p = syncPlayer(e.pane, pane);
    if (!pane || pane.path !== e.path) return;
    startPlayer(p, e.pos);
  }, []);
  useEvent("audio_stop", () => stopAll(), []);
  // leaving the tab silences it (the Tk tab change did the same): Python's
  // select_tab stops every preview, but its "audio_stop" can land after this
  // page has unmounted, and the players outlive it
  useEffect(() => () => { stopAll(); letGoAll(); }, []);
  useEffect(() => { if (s.song_cut || s.mix_desk) stopAll(); }, [!s.song_cut, !s.mix_desk]);

  const select = (next) => {
    const ordered = byIndex(next, index);
    sentSel.current = JSON.stringify(ordered);
    setSel(ordered);
    call("audio.select", ordered, playingSide());
  };
  // one row, as a plain click or a row control does
  // a picked or dropped file: it flies to its row, and the row is swept once it is set (PAD-2297)
  const landing = useLanding();
  const choose = (k) => landing.land(k, call("audio.choose", k));
  const selectOne = (k) => { cursor.current = k; anchor.current = k; select([k]); };
  // a mouse click on a row (the Table's keyboard never gets here: onKeyCapture)
  const onSelect = (r, i, e) => {
    if (!r) return;
    const click = !e || e.type === "click";
    if (r.g) {
      // a group row: select it (Tk's press did) and open / close it; the
      // second click of a double-click leaves it as the first one set it
      if (!click || (e && e.detail > 1)) return;
      selectOne(r.k);
      call("audio.toggle_group", r.k);
      return;
    }
    const cur = selRef.current;
    cursor.current = r.k;
    if (e && (e.ctrlKey || e.metaKey) && click) {
      anchor.current = r.k;
      select(cur.includes(r.k) ? cur.filter((k) => k !== r.k) : [...cur, r.k]);
      return;
    }
    if (e && e.shiftKey && anchor.current != null && index.has(anchor.current)) {
      const a = index.get(anchor.current), b = i;
      const lo = Math.min(a, b), hi = Math.max(a, b);
      select(rows.slice(lo, hi + 1).filter((x) => !x.g).map((x) => x.k));
      return;
    }
    selectOne(r.k);
  };
  // keep the focus row in view when the keyboard moves it (the Table only
  // follows a single selection)
  const reveal = (k) => {
    const el = wrapRef.current && wrapRef.current.querySelector(".scroller");
    const i = index.get(k);
    if (!el || i == null) return;
    const y = i * ROW_H;
    if (y < el.scrollTop) el.scrollTop = y;
    else if (y + ROW_H > el.scrollTop + el.clientHeight - ROW_H) el.scrollTop = y - el.clientHeight + ROW_H * 2;
  };
  // the arrows (and Enter on a group row), ahead of the Table's own keys
  const onKeyCapture = (e) => {
    if (e.altKey || e.ctrlKey || e.metaKey) return;
    if (e.target && e.target.closest && e.target.closest("input, textarea, select")) return;
    const k = e.key;
    if (k === "Enter") {
      const i = cursor.current != null ? index.get(cursor.current) : null;
      const r = i != null ? rows[i] : null;
      if (r && r.g && selRef.current.length === 1 && selRef.current[0] === r.k) {
        e.preventDefault(); e.stopPropagation();
        call("audio.toggle_group", r.k);
      }
      return;
    }
    if (k !== "ArrowDown" && k !== "ArrowUp" && k !== "ArrowLeft" && k !== "ArrowRight") return;
    e.preventDefault(); e.stopPropagation();
    const got = keyNav(rows, index, { cursor: cursor.current, anchor: anchor.current, sel: selRef.current }, k, e.shiftKey);
    if (!got) return;
    cursor.current = got.cursor;
    anchor.current = got.anchor;
    select(got.sel);
    if (got.toggle) call("audio.toggle_group", got.toggle);
    reveal(got.cursor);
  };
  const doAction = async (action, rel, cur) => {
    const res = await call("audio.menu_action", action, rel, cur);
    if (res && res.open === "props" && res.data) setProps(res.data);
    if (res && res.open === "shots" && res.data) setShotsWin(res.data);
    if (res && res.open === "voice" && res.data) { stopAll(); setVoice(res.data); }
  };
  const onContext = async (r, i, e) => {
    if (!r || r.g) return;
    const x = e.clientX, y = e.clientY;
    let cur = selRef.current;
    if (!(cur.includes(r.k) && cur.length >= 2)) { cur = [r.k]; selectOne(r.k); }
    const items = await call("audio.menu", r.k, cur);
    if (!items || !items.length) return;
    // a toggle entry reads as a box, ticked or not ("☑  Keep this song
    // whole…" / "☐  …", the Tk menu's own labels); PAD-494: an entry may open
    // a submenu of its own ("Music modes")
    // (PAD-638: a header names a part of a submenu, "Mode 2 (Custom A): Orch.wav")
    const item = (it) => it.sep ? { sep: true } : it.header ? { header: it.header } : ({
      label: it.checked == null ? it.label : (it.checked ? "☑  " : "☐  ") + it.label,
      icon: it.icon, kbd: it.kbd, disabled: it.disabled, title: it.title, guide: it.action === "choose" ? "menu-choose" : undefined,
      submenu: it.submenu ? it.submenu.map(item) : undefined,
      onClick: it.action ? () => doAction(it.action, r.k, cur) : undefined });
    const have = new Map((s.rows || []).map((q) => [q.k, q.mk]));
    openMenu({ x, y }, items.map(item).concat([{ sep: true }, markMenu("audio", cur, cur.map((k) => have.get(k)))]));
  };
  const openProps = async () => {
    const data = await call("audio.props_info");
    if (data) setProps(data);
  };
  const openAdv = async () => {
    const data = await call("audio.advanced_get");
    if (data) setAdv(data);
  };
  const openJuke = async () => {
    const data = await call("audio.jukebox_open");
    if (data) setJuke(data);
  };
  const openShots = async () => {
    const data = await call("audio.shots_open");
    if (data) setShotsWin(data);
  };
  const onKey = (e) => {
    if (e.key === " " || e.code === "Space") {
      e.preventDefault();
      const side = playingSide();
      if (side) stopPlayer(player(side)); else call("audio.space");
    } else if (e.key === "F2") {
      e.preventDefault();
      openProps();
    } else if ((e.ctrlKey || e.metaKey) && !e.altKey && !e.shiftKey && e.key.toLowerCase() === "a"
        && !(e.target.closest && e.target.closest("input, textarea, select"))) {
      e.preventDefault();                       // PAD-2685: every sound the list shows
      select(rows.filter((r) => !r.g).map((r) => r.k));
    }
  };
  const playPane = (side) => {
    syncPlayer(side, panes[side]);
    call("audio.play", side);
  };
  // PAD-701: ⏮ / ⏭ play the row before / after (starting it silences the old one)
  const stepPane = (side, delta) => call("audio.step", side, delta);

  // ---- the table
  const col = s.col;
  const flagName = col === "loop" ? "Loop" : "Full";
  // A dragged column keeps its width (saved by audio.save_widths).  Original Track and Replacement share what is left,
  // never under their minimum; the others fit their cells.  Wider than the window, the list scrolls sideways.
  const tblWidths = s.widths || {};
  const fitPx = (k) => fitW[k] + "px";
  const columns = [
    { key: "play", label: "", width: FIXED.play + "px", cls: "aud-pc",
      render: (r) => r.g
        ? html`<span class="aud-caret"><${Twist} open=${r.open} /></span>`
        : html`<${TrackPlay} r=${r} panes=${panes}
            onPlay=${() => { cursor.current = r.k; anchor.current = r.k; sentSel.current = JSON.stringify([r.k]); setSel([r.k]); call("audio.play_row", r.k); }} />` },
    { key: "#0", label: "Original Track", sort: "#0", width: `minmax(${MIN_W["#0"]}px,1.25fr)`, titleOf: (r) => r.g ? r.label : r.k,
      render: (r) => html`<${NameCell} r=${r} prefix=${s.prefix} />` },
    // Simon (2026-11-21): Origin after the name, Replacement after the original (the Images tab's order)
    { key: "org", label: "Origin", sort: "org", width: fitPx("org"), title: ORG_TIP,
      render: (r) => r.g ? "" : !r.og ? html`<span class="muted">—</span>`
        : html`<span class=${r.og === "Custom" ? "aud-org-custom" : "dim"} ...${tip(ORG_TIP)}>${r.og}</span>` },
    ...(showMarks(s) ? [{ key: "mark", label: "Mark", sort: "mark", width: FIXED.mark + "px", title: MARK_TIP,
      render: (r) => r.g ? "" : html`<${MarkCell} mk=${r.mk} />` }] : []),
    { key: "len", label: "Length", sort: "len", width: fitPx("len"), num: true, render: (r) => r.len },
    // PAD-637: a file of several variants of one sound says so, and how Write takes it
    { key: "fmt", label: "Format", sort: "fmt", width: fitPx("fmt"), titleOf: (r) => (r.fmt_tip || r.w ? undefined : r.fmt),
      render: (r) => html`<span class="dim" ...${r.w ? tip(WAITING_TIP) : r.fmt_tip ? tip({ head: "Variants", lines: r.fmt_tip }) : {}}>${r.fmt || ""}</span>` },
    { key: "type", label: "Type", sort: "type", width: fitPx("type"), render: (r) => r.type || "" },
    ...(s.voices && s.voices.have ? [{ key: "voice", label: "Voice", sort: "voice", width: fitPx("voice"), titleOf: (r) => r.vo,
      title: "Who says it. Right-click a line to name its voice or move it to another.",
      render: (r) => r.vo ? html`<span class=${cx("ellip", r.vn && "dim")}>${r.vo}</span>` : "" }] : []),
    { key: "rep", label: "Replacement", sort: "rep", width: `minmax(${MIN_W.rep}px,1fr)`, titleOf: (r) => (r.t === "out" ? undefined : r.rep),
      render: (r) => r.g ? html`<span class="muted">${r.rep}</span>`
        : html`<span class="aud-repcell"><button type="button" class=${cx("aud-rep", r.t === "picked" && "picked", r.t === "ondisk" && "ondisk", (r.t === "stray" || r.t === "missing") && "stray", (!r.t || r.t === "out") && "choose", r.t === "out" && "out")}
            ...${r.mt ? tip(r.mt) : r.t === "out" ? tip({ head: r.rep, lines: [T.leftOut] }) : {}} onDblClick=${noDbl} onClick=${once(() => { selectOne(r.k); choose(r.k); })}>${r.rep}</button>${r.md
          ? html`<span class="aud-modes" aria-label=${`Sounds for music modes ${r.md.join(", ")}`} ...${tip({ head: "Music modes", lines: [r.md_tip, ...(r.md_paths || [])] })}><${Icon} name="music" />${r.md.join(" ")}</span>`
          : null}${r.tn
          ? html`<span class="aud-modes" aria-label=${r.tr ? `Plays ${r.tn} sounds at random` : `Plays ${r.tn} sounds in turn`} ...${tip({ head: r.tr ? "Play at random" : "Play in turn", lines: [r.tn_tip, ...(r.tn_paths || [])] })}><${Icon} name="shuffle" />${r.tn}</span>`
          : null}${r.sp
          ? html`<span class="aud-modes" aria-label=${r.sp} ...${tip({ head: "Song in parts", lines: r.sp_tip })}><${Icon} name="link" />${r.spn}</span>`
          : null}${r.cut
          ? html`<span class="aud-modes" aria-label="Cut to the original's length" ...${tip({ head: "Cut to the original's length", lines: [T.cutOne] })}><${Icon} name="scissors" /></span>`
          : null}</span>` },
    // PAD-635: how many of the game code's sound requests play the sound
    ...(s.req_cap ? [{ key: "rq", label: "Requests", sort: "rq", title: s.req_tip, width: fitPx("rq"), num: true,
      render: (r) => r.rq == null ? "" : html`<span class=${cx(!r.rq && "warn-ink")} aria-label=${r.rq ? `Played by ${r.rq} sound requests` : "No sound request plays it"}
        ...${tip({ head: "Sound requests", lines: r.rq_tip })}>${r.rq || "None"}</span>` }] : []),
    ...(col === "loop" || col === "keep" ? [{ key: col, label: html`<span class="aud-hc">${flagName}</span>`, sort: col,
      title: col === "loop" ? T.loop : T.keep, width: FIXED[col] + "px", cls: "aud-flagc",
      titleOf: () => (col === "loop" ? T.loop : T.keep),
      render: (r) => r.g ? "" : html`<button type="button" role="checkbox" aria-checked=${!!r[col]} aria-label=${flagName}
        class=${cx("aud-flag", r[col] && "on")} onDblClick=${noDbl}
        onClick=${once(() => call("audio.toggle_flag", r.k, col))}>${r[col] ? html`<${Icon} name="check" />` : null}</button>` }] : []),
    ...(s.level_cap ? [{ key: "lvl", label: "Level", sort: "lvl", title: T.level, width: fitPx("lvl"), num: true,
      titleOf: () => T.level, render: (r) => r.lvl || "" }] : []),
    // PAD-1069: the user's comments, once a sound has one (Audio Properties)
    ...(s.comments ? [{ key: "cm", label: "Comment", sort: "cm", width: `minmax(${MIN_W.cm}px,0.8fr)`,
      titleOf: (r) => r.cm || undefined, render: (r) => r.cm ? html`<span class="dim">${r.cm}</span>` : "" }] : []),
    // PAD-1279: TEST puts the sound on the test card
    ...(s.test_on ? [testCol({ ns: "audio", tags: s.test_tags, full: s.test_full,
      keyOf: (r) => (r.g || r.k == null || String(r.k).startsWith("::") ? null : r.k) })] : []),
  ];
  // Replacement stretches (it used to be last); the last column keeps its own width (the Table stretches a last
  // column given in plain px, and takes no dragged width for it)
  {
    const i = columns.length - 1, c = columns[i];
    const w = c.key !== "rep" && (tblWidths[c.key] ? tblWidths[c.key] + "px" : c.width);
    if (w && /px$/.test(w)) columns[i] = { ...c, width: `minmax(${w},${w})` };
  }
  const selected = sel.length === 1 ? sel[0] : new Set(sel);
  const selRel = sel.find((k) => index.has(k) && !String(k).startsWith("::dupgrp::")) || null;
  const cur = s.cur;

  const empty = s.scanning || s.dup_scanning ? skelRows(s.empty || "Scanning for audio files…")
    : html`<div class="aud-empty"><span class="wrap">${s.empty || ""}</span></div>`;

  const repActions = html`
    <${Button} drop size="sm" guide="audio-choose" disabled=${!cur} onClick=${() => landing.land(selRel, call("audio.choose_selected"))}>Choose…<//>
    <${Button} size="sm" disabled=${!cur || !selRel} title=${T.voice}
      onClick=${async () => { const d = await call("audio.voice_open", selRel); if (d) { stopAll(); setVoice(d); } }}>Voice studio…<//>
    <${Button} size="sm" disabled=${!cur || !selRel} title=${T.part}
      onClick=${() => call("audio.cut_open", selRel)}>Use part…<//>
    <${Button} size="sm" disabled=${!cur || !selRel} title=${MIX_TIP}
      onClick=${() => call("audio.mix_open", selRel)}>Mix…<//>
    <${Button} size="sm" disabled=${!cur || !selRel} title=${T.makeSound}
      onClick=${() => { stopAll(); call("audio.ms_open", selRel); }}>Make a sound…<//>
    ${cur && cur.built ? html`<${Button} size="sm" kind="ghost" icon="undo" title=${T.paneRevert} onClick=${() => call("audio.remove_selected")}>Revert<//>`
      : cur && cur.assigned ? html`<${Button} size="sm" kind="ghost" title=${T.paneRemove} onClick=${() => call("audio.remove_selected")}>Remove<//>` : null}
    <${Button} size="sm" kind="ghost" disabled=${!s.eq_enabled} title=${s.eq_enabled ? T.eq : (s.eq_why || T.eq)}
      onClick=${async () => { const d = await call("audio.eq_open", selRel); if (d) setEqData(d); }}>${s.eq_desc ? "EQ (on)…" : "EQ…"}<//>`;

  return html`<div class="page aud-page">
    <${PageHead} title="Audio" sub=${T.intro}>
      ${s.arrived ? html`<${Chip} title="Files from this Extract that are ready so far."><${Roll}>${s.arrived}<//><//>` : null}
      ${s.status && !(s.arrived && s.status.startsWith("0 of ")) ? html`<${Chip} kind="acc"><${Roll}>${s.status}<//><//>` : null}
      ${s.mem ? html`<${Chip} kind=${s.mem.kind} dot=${!!s.mem.kind} title=${{ head: s.mem.head, lines: s.mem.lines }}><${Roll}>${s.mem.text}<//><//>` : null}
      ${s.left_out ? html`<${Chip} title=${{ head: "Left out of the game", lines: s.left_out.lines }}><${Roll}>${s.left_out.text}<//><//>` : null}
      <${UndoButtons} ns="audio" s=${s} disabled=${s.running || s.scanning} none=${T.undoNone} cls="aud" />
      <${Button} onClick=${() => call("audio.scan")} icon=${s.scanning ? "x" : "refresh"}>${s.scanning ? "Cancel scan" : "Scan"}<//>
      <${Button} drop icon="folder" disabled=${s.running} title=${T.fromFolder} onClick=${() => call("audio.replace_from_folder")}>Replace from folder…<//>
      <${Button} icon="search" disabled=${s.running} title=${T.originals} onClick=${() => call("audio.originals_open")}>Find originals…<//>
      <${TranslateButton} ns="audio" s=${s} disabled=${s.running || s.scanning || !s.folder} />
      ${s.attract ? html`<${Button} kind="ghost" icon="audio" title="The attract flipper sounds are on the Attract page now"
        onClick=${() => call("ui.select_tab", "attract")}>Attract flipper sounds…<//>` : null}
      ${s.jukebox ? html`<${JukeboxButton} j=${s.jukebox} onOpen=${openJuke} />` : null}
      ${s.shots ? html`<${ShotsButton} g=${s.shots} onOpen=${openShots} />` : null}
      ${s.adv_cap ? html`<${Button} kind="ghost" icon="gear" title=${s.adv_full ? T.adv : T.advLoud} onClick=${openAdv}>${s.adv_marker ? "Advanced…*" : "Advanced…"}<//>` : null}
      <${Button} kind="ghost" icon="more" label="More" busy=${s.profile_busy}
        title=${"More: Export CSV, Rename from callouts.csv" + (s.mixer ? ", Name songs from the DJ Mixer" : "") + ", Update callouts.csv, Update comments, Clear replacements…, Save / load settings" + (s.modes_share ? ", Save / load / find lost music modes" : "") + (s.adv_profile ? ", Profile vs stock" : "")}
        onClick=${(e) => openMenu(e.currentTarget, [
          { label: "Export CSV", icon: "download", title: T.csv, onClick: () => call("audio.export_csv") },
          { label: "Rename from callouts.csv…", icon: "edit", title: T.callouts, disabled: s.running,
            onClick: () => call("audio.rename_from_callouts") },
          s.mixer ? { label: s.mixer_busy ? "Reading the DJ Mixer…" : "Name songs from the DJ Mixer…", icon: "edit", title: T.mixer,
            disabled: s.running || s.mixer_busy, onClick: () => call("audio.name_mixer_songs") } : null,
          { label: "Update callouts.csv from the names…", icon: "upload", title: T.updCallouts, disabled: s.running,
            onClick: () => call("audio.update_callouts") },
          { label: "Update comments from callouts.csv…", icon: "edit", title: T.comCallouts,
            onClick: () => call("audio.comments_from_callouts") },
          { label: "Clear replacements…", icon: "trash", title: T.clear, disabled: !s.can_clear || s.running,
            onClick: () => call("audio.clear_all") },
          { sep: true },
          { label: "Save settings to a file…", icon: "download", title: "Which file replaces which slot, and this tab's ticks and options, in one small file to keep or to send. The sounds themselves are not in it.",
            onClick: () => call("audio.settings_save") },
          { label: "Load settings from a file…", icon: "upload", disabled: s.running,
            title: "Put the settings in a file saved here or by someone else onto the same slots of this card. A slot this card does not have is left out.",
            onClick: () => call("audio.settings_load") },
          s.modes_share ? { sep: true } : null,
          s.modes_share ? { label: "Save the music modes to a file…", icon: "download",
            title: "The music modes' names, every sound's files for the other modes with their loudness, and those files, in one file to keep or to load into another project.",
            onClick: () => call("audio.modes_save") } : null,
          s.modes_share ? { label: "Load music modes from a file…", icon: "upload", disabled: s.running,
            title: "Give this project's sounds the music modes in a file saved here or on another PC. A sound this card names otherwise is found by what it is.",
            onClick: () => call("audio.modes_load") } : null,
          s.modes_share ? { label: "Find lost music modes…", icon: "search", disabled: s.running,
            title: "Looks for music modes your sounds lost when an earlier version of the app renamed them, and offers to put them back.",
            onClick: () => call("audio.find_lost_modes") } : null,
          s.adv_profile ? { sep: true } : null,
          s.adv_profile ? { label: s.profile_busy ? "Profiling…" : "Profile vs stock", icon: "wave", title: T.profile,
            disabled: s.profile_busy, onClick: () => call("audio.profile") } : null,
        ], { align: "right" })} />
    <//>
    <div class="row small aud-folder">
      <span class="lbl nw">Project Folder:</span>
      ${s.folder ? html`<a class="mono ellip" href="#" onClick=${(e) => { e.preventDefault(); call("audio.open_folder"); }} ...${tip(T.folder)}>${s.folder}</a>`
        : html`<span class="muted ellip">${s.folder_note}</span>`}
    </div>
    ${s.level_cap && s.folder ? html`<${Profiles} pr=${s.profiles} staged=${s.level_staged} />` : null}
    ${s.ffmpeg_missing ? html`<${Note} kind="err">${s.ffmpeg_text}<//>` : null}
    ${s.req_note && !s.scanning ? html`<${Note} kind="info">${s.req_note}<//>` : null}
    <${Card} cls="aud-card" bodyCls="flush aud-body" footer=${html`<div class="aud-panes">
        <${Pane} side="orig" pane=${panes.orig} onPlay=${playPane} onStep=${stepPane} />
        <span class="aud-vsep"></span>
        <${Pane} side="rep" pane=${panes.rep} onPlay=${playPane} onStep=${stepPane} actions=${repActions}
          extra=${s.level_cap ? html`<${Loudness} s=${s} selRel=${selRel} onBalance=${openBal} />` : null} />
      </div>`}>
      <${PickBar} ns="audio" s=${s} />
      ${s.like ? html`<div class="pick-bar">
        <span>Sounds like</span> <b class="notr" ...${tip(s.like.rel)}>${s.like.name}</b>
        <span class="muted">nearest first</span>
        <span class="grow"></span>
        <${Button} kind="ghost" icon="x" title="Shows every sound again." onClick=${() => call("audio.clear_like")}>Clear<//>
      </div>` : null}
      <div class="toolbar aud-tools">
        <${Field} cls="search" ns="audio" k="search" value=${s.search} placeholder="Search" prefix=${html`<${Icon} name="search" />`} />
        <${ContentSearch} ns="audio" content=${s.content} />
        ${s.type_useful ? html`<span class="row aud-seg" ...${tip(T.type)}><span class="lbl">Type</span>
          <${Seg} value=${s.type} options=${TYPES} onChange=${(v) => call("audio.set_type", v)} /></span>` : null}
        <${VoiceTools} s=${s} onSay=${setSay} />
        ${s.dups_cap ? html`<${Check} checked=${s.group_dups} label="Group duplicates" title=${T.dups}
          onChange=${(v) => call("audio.set_group_dups", v)} />` : null}
        <span class="row aud-seg" ...${tip(T.show)}><span class="lbl">Show</span>
          <${Seg} value=${s.leave_out || s.show !== "Left out" ? s.show : "All"} options=${s.leave_out ? SHOWS_OUT : SHOWS} onChange=${(v) => call("audio.set_show", v)} /></span>
        ${s.req_cap ? html`<${Check} checked=${!s.hide_unused} label="Show unused" title=${T.unused}
          onChange=${(v) => call("audio.set_hide_unused", !v)} />` : null}
        <${Check} checked=${!!s.comments} label="Show comments" title=${T.comments}
          onChange=${(v) => call("audio.set_show_comments", v)} />
        <span class="sp"></span>
        ${s.trim_visible ? html`<${Check} cls="small aud-box-trim" checked=${s.trim} label="Trim / pad replacements to the original slot length" title=${s.trim_tip}
          onChange=${(v) => call("audio.set_trim", v)} />` : null}
        ${s.cut_visible ? html`<${Check} cls="small aud-box-cut" checked=${!!s.cut} label="Cut to the original's length" title=${T.cut}
          onChange=${(v) => call("audio.set_cut", v)} />` : null}
        <${Check} cls="small" ns="audio" k="play_through" checked=${s.play_through} label="Play sequentially" title=${T.seq} />
        <${Check} cls="small" checked=${s.play_subst} label="Play replacements" title=${T.subst}
          onChange=${(v) => call("audio.set_play_subst", v)} />
      </div>
      <${VoiceGather} v=${s.voices} rows=${rows} wrapRef=${wrapRef} rowH=${ROW_H} />
      <div class="aud-tblwrap" ref=${wrapRef} onKeyDown=${onKey} onKeyDownCapture=${onKeyCapture}>
        <${Table} cls="aud-tbl" agent="audio" mark=${s.undo_mark} columns=${columns} rows=${rows} rowKey=${(r) => r.k} selected=${selected}
          onSelect=${onSelect} onActivate=${(r) => { if (!r.g) choose(r.k); }} onContext=${onContext}
          sort=${s.sort || {}} onSort=${(k) => call("audio.sort", k)}
          resizable keepOthers widths=${tblWidths} onResize=${(w) => call("audio.save_widths", w)}
          style=${`--aud-minw:${rowMin(columns, tblWidths)}px`}
          rowClass=${(r) => cx(r.g && "aud-grp", r.w && "row-waiting", r.t === "stray" && "aud-stray")} empty=${empty} rowHeight=${ROW_H} waiting=${isWaiting}
          fileDropOk=${(r) => !r.g} onFileDrop=${(r) => { selectOne(r.k); choose(r.k); }} landing=${landing} />
      </div>
    <//>
    ${props ? html`<${PropsModal} data=${props} onClose=${() => setProps(null)} />` : null}
    ${eqData ? html`<${EqModal} data=${eqData} s=${s} onClose=${() => setEqData(null)} />` : null}
    ${s.song_cut ? html`<${SongCutModal} key=${s.song_cut.rel} v=${s.song_cut} />` : null}
    ${s.mix_desk ? html`<${MixDeskModal} key=${s.mix_desk.rel} v=${s.mix_desk} />` : null}
    ${s.mksnd && s.mksnd.open ? html`<${MakeSound} key=${s.mksnd.name} d=${s.mksnd} />` : null}
    ${voice ? html`<${VoiceModal} data=${voice} v=${s.voice} onClose=${() => setVoice(null)} />` : null}
    <${TranslateModal} ns="audio" />
    ${say ? html`<${SayModal} data=${say} v=${s.vsay} onClose=${() => setSay(null)} />` : null}
    ${adv ? html`<${AdvancedModal} data=${adv} onClose=${() => setAdv(null)} />` : null}
    ${bal ? html`<${BalanceModal} data=${bal} s=${s} onClose=${() => setBal(null)} onReload=${openBal} />` : null}
    ${juke ? html`<${JukeboxModal} data=${juke} onClose=${() => setJuke(null)} />` : null}
    ${shotsWin ? html`<${ShotsModal} data=${shotsWin} onClose=${() => setShotsWin(null)} />` : null}
    ${s.split && s.split.open ? html`<${SplitModal} d=${s.split} />` : null}
    ${s.originals && s.originals.open ? html`<${OriginalsWindow} ns="audio" o=${s.originals} />` : null}
  </div>`;
}

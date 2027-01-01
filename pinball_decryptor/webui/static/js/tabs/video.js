// Replace Video tab: scan the project folder's clips, pick a replacement per
// slot (or a whole folder of them), compare Original and Replacement side by
// side, and decide per clip whether Write converts it.  Python half:
// webui/tabs/video.py (every rule, message and file operation lives there).

import { html, Roll, useEffect, useLayoutEffect, useMemo, useRef, useState, PageHead, Button, Field, Check, Seg, Chip,
         Note, Table, useLanding, Empty, Modal, Icon, Spinner, Select, openMenu, menuOpen, tip, call, cx, Twist, mediaUrl,
         WAITING_TIP }
  from "../core/ui.js";
import { MarkCell, MARK_TIP, MARK_W, PickBar, markMenu, markWord, showMarks } from "../core/marks.js";
import { rowMin } from "../core/colfit.js";
import { skelRows } from "../core/skeleton.js";
import { useWipe, useWipeOn, WipeCover, WipeSwitch } from "../core/wipe.js";
import { follow } from "../core/follow.js";
import { UndoButtons } from "../core/undobuttons.js";
import { useBoxMark } from "../core/undomark.js";
import { holdPicture } from "../core/dropmotion.js";
import { letGo } from "../core/letgo.js";
import { useEvent, useNs } from "../core/store.js";
import { openDialog } from "../core/dialogs.js";
import { LookRow } from "../core/look.js";
import { ColorBar, barOpenAtStart, rememberBarOpen } from "./color_pane.js";
import { LookGL } from "./video_gl.js";
import { ThemeFade } from "../core/themefade.js";
import { testCol } from "../core/testtick.js";
import { UnlockBox } from "../core/unlock_box.js";
import { SharpenRow, SharpFilm, SharpLayer } from "../core/sharpen.js";
import { ContentSearch } from "../core/content_search.js";
import { goTo } from "../core/goto.js";
import { useClipScrub } from "../core/clipscrub.js";
import { SetPicker, SetStrip } from "../core/image_sets.js";
import { ClipCutModal, takeKept } from "./clip_cut.js";
import { CuttingRoomModal, ROOM_TIP } from "./cutting_room.js";
import { RECORD_TIP, VideoRecordModal } from "./video_record.js";
import { CutoutModal, CUTOUT_CLIP_TIP } from "./cutout.js";
import { STILL_AGAIN_TIP, STILL_TIP, StillClipModal } from "./still_clip.js";
import { CLIP_TIP, MakeClip } from "./make_clip.js";
import { DRAFT_TIP, FilmDraftModal } from "./film_draft.js";

export const css = true;

// Word for word from the Tk tab (gui/main_window.py _build_video_tab).
// PAD-2180: the open / folded state of the clip notes above the players, kept between sessions
const NOTES_KEY = "pad.video.notes";
// a warning or an error about the clip stays in sight when the notes are folded
const noteFolds = (n) => n.kind !== "err" && n.kind !== "warn";
// the random clips submenu's last lines: each file, shown in the file browser
const showClips = (rel, files) => (files.length ? [{ sep: true }, ...files.map((f) => (
  { label: f.show, onClick: () => call("video.reveal_pick", rel, f.i) }))] : []);

const T = {
  // PAD-2440 (DoomWalrus666: "best size for every clip")
  keepAll: "On: every replacement clip keeps its own size. Off: a clip larger than native is resized to native. One clip can be set in its row.",
  bestSize: "Puts every replacement clip on at the biggest size that needs no more video memory than the original. For most clips that is the original's size. PAD shows what changes and asks first.",
  // PAD-2440 (DoomWalrus666: "seen full frame as they are intended")
  zooms: "Saves a list of how far the game zooms each clip, in every part of the game that plays it.",
  fullFrame: "Shows the whole picture of every in-game clip. The game normally zooms in on many of them and cuts off the edges. Applies to the game's own clips too. Score panels still cover part of the screen. Off by default.",
  part: "Keeps only a stretch of a clip, and crops its picture to the slot's shape. Your own file is not changed.",
  notesHide: "Hides the notes about this clip (its size, its sound, where it plays) so the players get more room. Warnings stay in sight. PAD remembers your choice.",
  notesShow: "Shows the notes about this clip again: its size, its sound and where it plays.",
  intro: "Assign a replacement clip to any slot — a matching clip is used as-is, anything else is auto-re-encoded — then build the update on the Write tab.",
  ffmpeg: "ffmpeg not found — replacing video needs ffmpeg to re-encode + preview clips. Install it with “Install Missing” above the tabs.",
  project: "The project folder — shared by every tab. It is set on the Extract tab. Click to open it.",
  csave: "Save a copy of each clip, its replacement if it has one, with its color profile baked in, into a folder you pick. Same size, frame rate and sound; the project and the card are not changed.",
  csaveAll: "Save a copy of every clip with a color profile attached (green palette), with that profile baked in, into a folder you pick. To save others, select them, right-click and save them. The project and the card are not changed.",
  csv: "Save the whole video table (every slot, not just the filtered view) as a CSV — name, length, resolution, format, audio, replacement and changed-on-disk status — for tracking a big replacement project in a spreadsheet.",
  compareCsv: "Save a CSV with a row for every replacement, every random clip and every mode's row of a shared clip, beside the game's own clip it plays in place of: both lengths in seconds to two decimals and the difference, the length it will have on the card after Write, resolution, frame rate, frames, codec, audio and file size.",
  check: "Measure every clip already written to a card image and list the ones low enough in bitrate to look blocky — the Write-time \"it will look very blocky\" check, asked of a finished card. Reads the image only; nothing is written.",
  folder: "Pick a folder of your own files and each one becomes the replacement for the slot with the same name — for a whole set you reworked outside the app, like every clip made black and white. The file type and capital letters don't have to match (Intro.mp4 is used for Intro.mov and converted to suit it), and subfolders are fine. Nothing changes until you confirm, and every file left out is named in the log.\n\nKeep the extract's own files where they are: files dropped into the project folder only count under the card's exact name.",
  clear: "Drop every replacement picked on this tab in one go — for starting a project over without clearing 48 rows one at a time. It only drops the picks: your own files are untouched, and a slot already built into the project folder keeps the bytes it has (use “Revert all changes…” on the Write tab for those). To clear only some, select the rows — click, then Shift-click or Ctrl-click — and right-click the selection.",
  show: "Narrow the list by what you've already done to it. Changed = the slots with a pending replacement or already changed on disk by a previous build. Unchanged = everything you haven't touched yet, so a part-finished pass is what's left in front of you instead of something to scroll past.",
  noconv: "Use my files as-is — never re-encode (all slots)",
  unused: "Ticked, the list shows every clip. Untick it to leave out the clips the game never plays (Played in: Not played): nothing in the card's game program asks for them, so they are most likely cut content or leftovers the machine never shows.\n\nThe count beside the buttons says how many are shown. Picking \"Not played by the game\" in the mode list shows them all the same.",
  seq: "When a clip finishes, select and play the next row in the list, following whatever sort, search, Show and mode filter are showing.\n\nIt plays on the same side: under Replacement, a row with no replacement plays its original.\n\nStops at the end of the list, on ■, on a click on another row, or when you go to another tab.",
  noconvTip: "Applies to every replacement you have picked, not just the selected one — tick or untick it any time and the Convert column re-answers for the whole list. Nothing has to be picked again.\n\nOn: replacements are copied in byte-for-byte, so each one has to already be the clip's container, codec, resolution and frame rate. Lossless and fast, but the file has to be game-ready — a clip the machine can't decode plays its sound over a black picture, and the Convert column says \"✗ wrong format\" when it can see that coming.\n\nOff: anything that isn't already a match is converted to suit the slot, at full size — and a clip that is already this slot's video in the wrong container is repackaged rather than re-encoded, so it loses nothing either.\n\nOn a Stern Spike 2 machine, a clip that goes on untouched is stretched to fill its place if its shape is different. A converted clip keeps its proportions, with black bars.\n\nFor a single clip, right-click its row and use \"This clip's conversion\" — that setting wins over this box, either way, so one hand-encoded clip can go on untouched in a project that converts everything else.",
  trim: "Trim / pad to the original clip length",
  specIntro: "A replacement matching this goes onto the card untouched, at full quality. Anything else has to be converted first — untick \"Use my files as-is\" and the app will do it.",
  specCmd: "To encode your own, start from this and tune whatever you like around it (bitrate, preset, and the key-frame interval unless Key frames is listed above) — the flags below are the parts that have to match:",
  specAn: "The -an leaves the sound out: this slot's clip has none. The game plays its own sounds next to the clip.",
  // PAD-2661 (Franken Pinball)
  ownSound: "Plays the sound inside your clips on the machine, in place of the game's sound for each clip. PAD puts each one on the Audio tab for you. Off by default.",
  ownUse: "Takes the sound out of your clip and puts it on the Audio tab, in place of the game's sound for this clip.",
  ownBack: "Takes your clip's sound back off the Audio tab. The game's own sound plays with this clip again.",
  ownChoose: "Pick the game's sound that goes with this clip from the project's audio folder.",
  ownForget: "Forgets the sound you chose for this clip.",
  best: "Convert every replaced clip at full quality from your own files, for a card built with room to spare (Write tab → SD card size). If this project doesn't know which files your clips came from, it finds them: point it at a card built with your videos and the folder they are in.",
  compare: "Play the selected clips side by side, big, beside the Color profiles bar: up to 4 (Ctrl-click or Shift-click rows to select them). One clip shows its Original beside its Replacement.\n\nClick a clip there and the bar changes its colors, so you see a profile or a slider on it against the others as you go.",
  // PAD-444: which of the game's modes plays each clip, read off the card's game program
  // PAD-827
  seen: "What the emulator saw the game do with this clip: the switch made just before it started, and \"loops\" when the game starts it again each time it ends. It fills in as you play games on the Emulate tab, where the playfield window lists the clips as they play. The words the game draws over a clip are on the game's screen there. Beside it, what the card's game program says: a clip the game plays in turn with others, one of a set it picks from, or one it asks for as a loop.",
  modes: "Which of the game's battles, multiballs and other modes play this clip, read from the card's game program. A clip two modes share has a row for each: choose a replacement in one mode's row to change it for that mode only. Not played: nothing in the game asks for the clip, so the machine never shows it. Click the header to sort by it: the clips of one mode together, the ones not played after them.",
  modeFilter: "List only the clips one mode of the game plays.",
  modesBusy: "Reading which mode plays each clip…",
  // PAD-453 (DragonRR)
  undoNone: "Nothing to undo yet: choosing or clearing a replacement, Replace from folder, a clip's conversion, length, colors or random clips, and the boxes over the list each make a step.",
  redoNone: "Nothing to redo: Redo does again what Undo just took back, until the next change.",
  soundGo: "Show this sound on the Audio tab",
  wipe: "Lays the replacement over the original and plays both together. Drag the line to compare them. You hear the replacement's sound.",
  noWipe: "Pick a replacement for this clip to compare the two.",
  songSync: "Play it with the clip",
  songSyncTip: "Plays this sound alongside whichever player (Original or Replacement) is playing, kept to the clip's playhead: pause, seek and stop follow it. The game plays the song from its own file, so this is how the clip looks and sounds on the machine.",
  qTitle: "Check the videos already on a card",
  qIntro: "Measures every clip on a built card image and lists the ones whose bitrate is low enough to look blocky — the same test a Write applies to a replacement, applied after the fact to what is actually on the card. This reads the card image only; nothing is written and nothing is extracted.",
};

// ------------------------------------------------------------ playback
// The page's two players.  Starting one pauses the other so the soundtracks
// never overlap (the Tk panes' sibling rule).
const players = { orig: null, rep: null, pick: null };   // pick: the clip as picked, over its sharpened copy (PAD-2766)
// PAD-2298: in Wipe the two play together, one over the other: the replacement leads (its sound, its
// clock) and the original follows it, muted.  `rate` is the replacement's own (PAD-1232).
const wiped = { on: false, rate: 1 };
function wipeFollow() {
  if (wiped.on) follow(players.orig, players.rep, wiped.rate);
}
// PAD-2766: the picked clip under the line keeps the sharpened one's place and speed
function pickFollow(v, rate) {
  if (v) follow(players.pick, v, 1, rate);
}
function playingSide() {
  for (const side of wiped.on ? ["rep"] : ["orig", "rep"]) {
    const v = players[side];
    if (v && !v.paused && !v.ended) return side;
  }
  return null;
}
function pauseAll() {
  for (const side of ["orig", "rep"]) {
    const v = players[side];
    if (v && !v.paused) v.pause();
  }
}

// PAD-592: the clip sounds' own player (one at a time; the panes keep theirs)
let soundEl = null;
function stopSound() {
  if (soundEl) { soundEl.pause(); soundEl = null; }
}

// PAD-1190: a clip's song (JJP: a separate file the game plays with it), played along with
// whichever pane plays and kept to its playhead
const songSync = { path: null, on: true };
let songEl = null;
function songStop() {
  if (songEl) { letGo(songEl); songEl = null; }
}
function songFollow(v, kind) {
  if (!v) return;
  if (!songSync.on || !songSync.path) { songStop(); return; }
  if (kind === "play") {
    if (!songEl || songEl.__src !== songSync.path) {
      songStop();
      songEl = new Audio(mediaUrl(songSync.path));
      songEl.__src = songSync.path;
    }
    stopSound();
    songEl.__v = v;
    try { songEl.currentTime = v.currentTime; } catch (e) { /* not loaded yet */ }
    const p = songEl.play();
    if (p && p.catch) p.catch(() => {});
    return;
  }
  if (!songEl || songEl.__v !== v) return;
  if (kind === "pause") songEl.pause();
  else if (kind === "stop") songStop();
  else if (Math.abs(songEl.currentTime - v.currentTime) > 0.35) {
    try { songEl.currentTime = v.currentTime; } catch (e) { /* not loaded yet */ }
  }
}
function playingPane() {
  for (const side of wiped.on ? ["rep"] : ["orig", "rep"]) {
    const v = players[side];
    if (v && !v.paused) return v;
  }
  return null;
}

// The callout's "Play it with the clip" box: the song it names follows the players while the
// row is on show.
function SongSync({ it }) {
  const [on, setOn] = useState(songSync.on);
  useEffect(() => {
    songSync.path = it.path;
    const v = playingPane();
    if (v) songFollow(v, "play");
    return () => { if (songSync.path === it.path) songSync.path = null; songStop(); };
  }, [it.path]);
  const flip = (val) => {
    songSync.on = !!val;
    setOn(songSync.on);
    if (!songSync.on) { songStop(); return; }
    const v = playingPane();
    if (v) songFollow(v, "play");
  };
  return html`<div class="vid-song-sync"><${Check} checked=${on} onChange=${flip} label=${T.songSync}
    title=${T.songSyncTip} /></div>`;
}

// One of the sounds the game plays with a clip: ▷ plays its file here, its name shows it on the
// Audio tab. A sound the extract has no file for is its words alone.
function SoundItem({ it }) {
  const [on, setOn] = useState(false);
  useEffect(() => () => { if (on) stopSound(); }, [on]);
  const play = () => {
    if (on) { stopSound(); setOn(false); return; }
    stopSound();
    songStop();
    const a = new Audio(mediaUrl(it.path));
    soundEl = a;
    const off = () => { if (soundEl === a) soundEl = null; setOn(false); };
    a.onended = off; a.onerror = off; a.onpause = off;
    a.play().then(() => setOn(true), off);
  };
  return html`<li ...${tip(it.tip)}>
    ${it.path ? html`<button type="button" class="vid-sound-play" aria-label=${on ? "Stop" : "Play this sound"}
      onClick=${play}><${Icon} name=${on ? "stop" : "play"} /></button>` : null}
    ${it.rel ? html`<a href="#" class="vid-sound-go" title=${T.soundGo}
      onClick=${(e) => { e.preventDefault(); stopSound(); call("video.open_sound", it.rel); }}><b>${it.text}</b></a>`
      : html`<b>${it.text}</b>`} <span class="muted">${it.how}</span></li>`;
}

// PAD-2661: the sound inside the user's own clip - whether the machine plays it, and the buttons to change that.
function OwnSound({ rel, own, running }) {
  const btn = (words, fn, title) => (words ? html`<${Button} cls="sm" title=${title} disabled=${running}
    onClick=${() => { stopSound(); call(fn[0], rel, ...fn.slice(1)); }}>${words}<//>` : null);
  return html`<div class="vid-own">
    ${own.text ? html`<div class="vid-own-text">${own.text}</div>` : null}
    <div class="vid-own-btns">
      ${btn(own.use, ["video.own_sound", true], T.ownUse)}
      ${btn(own.back, ["video.own_sound", false], T.ownBack)}
      ${btn(own.choose, ["video.choose_clip_sound"], T.ownChoose)}
      ${btn(own.forget, ["video.forget_clip_sound"], T.ownForget)}
    </div></div>`;
}

const probe = typeof document !== "undefined" ? document.createElement("video") : null;
const can = (t) => { try { return !!(probe && probe.canPlayType(t)); } catch (e) { return false; } };
const H264 = 'video/mp4; codecs="avc1.42E01E"';
const OK_PIX = ["", "yuv420p", "yuvj420p", "yuva420p"];
// Whether this engine plays the clip as it is (Qt WebEngine has no H.264,
// no engine has ProRes or a custom .cdmd); if not, Python makes a copy.
function enginePlays(f) {
  if (!f || f.backend) return false;
  if (!OK_PIX.includes(f.pix_fmt || "")) return false;
  const c = f.codec || "";
  if (["mp4", "m4v", "mov"].includes(f.ext)) {
    if (c === "h264") return can(H264);
    if (c === "hevc") return can('video/mp4; codecs="hvc1.1.6.L93.B0"');
    if (c === "av1") return can('video/mp4; codecs="av01.0.05M.08"');
    return false;
  }
  if (f.ext === "webm") {
    if (c === "vp9") return can('video/webm; codecs="vp9"');
    if (c === "vp8") return can('video/webm; codecs="vp8"');
    if (c === "av1") return can('video/webm; codecs="av01.0.05M.08"');
    return false;
  }
  if (f.ext === "ogv") return c === "theora" && can('video/ogg; codecs="theora"');
  return false;
}
const proxyFormat = () => (can(H264) ? "mp4" : "webm");

// _VideoPreviewPane._update_time: m:ss, or 0:00.mmm for a sub-second clip.
function clock(pos, dur) {
  if (!(dur > 0)) return "0:00 / 0:00";
  const fine = dur < 1;
  const f = (s) => {
    s = Math.max(0, Number(s) || 0);
    if (fine) return "0:00." + String(Math.floor(Math.min(s, dur) * 1000)).padStart(3, "0");
    s = Math.floor(s);
    return Math.floor(s / 60) + ":" + String(s % 60).padStart(2, "0");
  };
  return f(pos) + " / " + f(dur);
}

// ------------------------------------------------------------ column fit
// MainWindow._autosize_tree_columns: a column the user hasn't dragged fits
// its widest cell (the header included), capped at 480 px, never under the
// Tk tree's minwidth.  Measured over every slot, not only the filtered view,
// so typing in Search doesn't make the columns jump.
const FIT_MAX = 480;
const COL_MIN = { rel: 160, len: 46, res: 70, imp: 64, cur: 64, wri: 64, keep: 64, full: 56, fmt: 80, aud: 70, org: 58, mark: 58, rep: 110, fit: 70, col: 56, conv: 60, modes: 110, seen: 120 };
const HEADS = { rel: "Original Video", len: "Length", res: "Original", imp: "Imported", cur: "Current", wri: "Written", keep: "Keep original size", full: "Full frame", fmt: "Format",
                aud: "Audio", org: "Origin", mark: "Mark", rep: "Replacement", fit: "Vs stock", col: "Color", conv: "Convert", modes: "Played in",
                seen: "When it plays" };
// Simon (2026-11-21): "another column (Probably audio, video, images and even text) to account for whether the
// asset is original or custom (custom being an asset that isn't original but has been extracted from the current
// card)" - the Images tab's Origin column and words
// Simon (2026-11-21): "Same as pictures" - the Images tab's resolution columns, for a clip
const RES_TIPS = {
  res: "Original: the resolution of the original clip pulled from the raw image.",
  imp: "Imported: the resolution of the video you chose. It stays full size in your project however big it is; only the card gets the Written size.",
  // Simon (2026-11-21): "The tooltip for the "current" size is pretty awful" - his words
  cur: "Current: this is the size the machine's video player plays the video at, although the actual screen may be a lower or higher resolution.",
  wri: "Written: the resolution PAD will write to the card - your video in the slot's shape, never bigger than you imported it, than Current, or than the 1920×1088 the machine's video decoder plays. Orange: smaller than you imported it.",
};
// Simon (2026-11-21): "the image rules need to apply to the video rules" - the Images tab's Imported size
const KEEP_TIP = "Keep original size. On: your clip keeps its own size, in the slot's shape - at most what the machine's video player shows (Current, where PAD can measure it) and what its decoder plays (the Written column). Off: it is converted to the slot's size, even with \"Use my files as-is\" ticked on a Spike 2 game. Off by default.";
const ORG_TIP = "Origin: Original is the official card's asset; Custom is not the official card's, but was on the card this project was extracted from.";
// PAD-1232 (DoomWalrus666): the Vs stock column's header tip
const FIT_TIP = { head: "Vs stock", lines: [
  "How much longer (+) or shorter (−) your file runs than the clip it replaces, and the speed change that would make it run exactly as long.",
  "Right-click a clip → This clip's length → Speed my file to the stock clip's length to have the build do that. Click the header to sort by it."] };
// PAD-444: a row's Played in cell, in words
const modesText = (r) => (r.unplayed ? "Not played" : r.other ? "Other parts of the game"
  : (r.modes || []).join(", "));
// PAD-312: the chosen-files color profile, baked into this clip as it is converted
const COLOR_TIP = "Green: a color profile is attached to this file. The Color profile tab's individual files profile is baked into it when you build (it is re-encoded for that). Red: no color profile is attached; it goes on the card as it is. Blue lock: the game's own clip, never touched (tick Advanced to unlock it). Click a palette to attach or detach it. Select several clips (Shift-click or Ctrl-click) and pick a profile in the Colors bar to give it to all of them.";
// PAD-336: the Advanced box unlocks the game's own clips on this tab only
const ADV_TIP = { head: "Advanced: unlock the game's own clips", lines: [
  "Gives the game's own clips a Color palette too, on this tab only (the Images tab has its own box for pictures, and Scenes keeps its locks).",
  "A clip you attach the color profile to is re-encoded from its original with the Color profile tab's individual files profile when you build.",
  "Untick it to lock them again; any clip already built that way gets its original back."] };
// PAD-368: the profile a clip has, for its tooltips (null where the Color column is not offered);
// PAD-369: a {profile} line, drawn in the one color every tooltip gives it (core/ui.js)
const profileLine = (r, cs) => (r.col_lock ? { profile: "None" } : r.col == null ? null
  : { profile: r.col ? ((cs.own_names || {}).videos || {})[r.rel] || cs.asset_name || "Recommended" : "None" });
// PAD-334: the same blue lock / red / green palette as a picture's switch in Scenes
const colorTip = (r, cs) => (r.col_lock
  ? { head: "Color: the game's own clip", lines: [
      profileLine(r, cs),
      "Stern made it for the machine's screen, so the individual files profile is not offered on it.",
      "Choose a replacement to correct a clip of your own, or tick Advanced to unlock it."] }
  : r.col_stock
  ? { head: r.col ? "Color profile attached to this file" : "No color profile attached to this file", lines: [
      profileLine(r, cs),
      ["Click", r.col ? "detach the color profile" : "attach the color profile"],
      r.col ? "It is re-encoded from its original with its color profile when you build."
        : "Unlocked by Advanced. It stays as the game shipped it.",
      "Set for this clip only."] }
  : { head: r.col ? "Color profile attached to this file" : "No color profile attached to this file", lines: [
      profileLine(r, cs),
      ["Click", r.col ? "detach the color profile" : "attach the color profile"],
      r.col ? "Its color profile is baked into this clip when you build (it is re-encoded for that). Open Colors with it selected to give it one of its own."
        : "It goes on the card as it is.",
      r.col_own ? "Set for this clip." : r.col ? "Attached by the old Every replaced video box, still ticked in this project." : null] });
// The long-named columns share the width that is left over (more or less
// of it); the others keep the width that fits them, so a narrow window
// shortens names, never "MP4 h264 30fps" or a length.
const FULL_TIP = "Shows the whole picture of this clip. The game normally zooms in on many clips and cuts off the edges. Works on the game's own clips and on yours. Off by default.";
const FLEX = ["rel", "rep", "modes", "seen"];
const ROW_H = 34;
const isWaiting = (r) => !!r.w;      // PAD-2280: its file is still to come
let measurer = null;
const textCache = new Map();
function textWidth(text, font) {
  if (!text) return 0;
  const k = font + "|" + text;
  let w = textCache.get(k);
  if (w == null) {
    if (!measurer) measurer = document.createElement("canvas").getContext("2d");
    measurer.font = font;
    w = measurer.measureText(text).width;
    if (textCache.size > 50000) textCache.clear();
    textCache.set(k, w);
  }
  return w;
}
function tableFonts() {
  const cs = getComputedStyle(document.documentElement);
  const v = (n, d) => (cs.getPropertyValue(n) || "").trim() || d;
  return { body: "13.5px " + v("--sans", "sans-serif"), mono: "12.5px " + v("--mono", "monospace"),
           head: "600 12px " + v("--cond", "sans-serif"), headNum: "600 12.5px " + v("--mono", "monospace") };
}
let rowFits = new WeakMap();
function rowFit(r, f) {
  let w = rowFits.get(r);
  if (!w) {
    w = { rel: textWidth(r.dir, f.mono) + textWidth(r.name, f.body), len: textWidth(r.len, f.mono) + (r.scr ? textWidth(r.scr, f.body) + 34 : 0),
          res: textWidth(r.ro || r.res, f.body), imp: textWidth(r.ri || "", f.body), cur: textWidth(r.rc || "", f.body),
          wri: textWidth(r.rw || "", f.body), fmt: textWidth(r.fmt, f.body), aud: textWidth(r.aud, f.body),
          org: textWidth(r.og || "—", f.body), mark: textWidth(markWord(r.mk), f.body) + 20,
          rep: textWidth(r.rep, f.body), fit: textWidth(r.fit || "", f.mono), col: 0, conv: textWidth(r.conv, f.body),
          modes: textWidth(modesText(r), f.body), seen: textWidth(r.seen || "", f.body) };
    rowFits.set(r, w);
  }
  return w;
}
function fitColumns(rows) {
  const f = tableFonts();
  const out = {};
  for (const k in HEADS) {
    const label = HEADS[k].toUpperCase();
    // the header's letters, its .06em tracking, and room for the ▲ / ▼
    // (Length's header is set in the numbers' mono face)
    out[k] = textWidth(label, k === "len" ? f.headNum : f.head) + label.length * 0.72 + 18;
  }
  for (const r of rows) {
    const w = rowFit(r, f);
    for (const k in w) if (w[k] + 6 > out[k]) out[k] = w[k] + 6;
  }
  for (const k in out) out[k] = Math.round(Math.max(COL_MIN[k], Math.min(out[k], FIT_MAX)));
  return out;
}
const zoomOf = () => parseFloat(document.documentElement.style.zoom) || 1;

// PAD-329/330: the preview's colour switches.  The service hands each player its colour
// steps (core/colour_profile.py filter_step: a saturation matrix, a gamma
// curve per channel, and a machine screen's curves as tables); they become one SVG filter the <video> is drawn
// through, live on the GPU, in sRGB as the profile's maths is.
function LookFilter({ id, steps }) {
  if (!steps || !steps.length) return null;
  const prims = [];
  steps.forEach((st, i) => {
    if (st.m) prims.push(html`<feColorMatrix key=${"m" + i} type="matrix" values=${st.m.join(" ")} />`);
    if (st.f) prims.push(html`<feComponentTransfer key=${"f" + i}>
      <feFuncR type="gamma" amplitude=${st.f[0][0]} exponent=${st.f[0][1]} offset=${st.f[0][2]} />
      <feFuncG type="gamma" amplitude=${st.f[1][0]} exponent=${st.f[1][1]} offset=${st.f[1][2]} />
      <feFuncB type="gamma" amplitude=${st.f[2][0]} exponent=${st.f[2][1]} offset=${st.f[2][2]} />
    </feComponentTransfer>`);
    // PAD-339: a machine screen's curves, as tables
    if (st.t) prims.push(html`<feComponentTransfer key=${"t" + i}>
      <feFuncR type="table" tableValues=${st.t[0].join(" ")} />
      <feFuncG type="table" tableValues=${st.t[1].join(" ")} />
      <feFuncB type="table" tableValues=${st.t[2].join(" ")} />
    </feComponentTransfer>`);
  });
  return html`<svg class="vid-lookdefs" width="0" height="0" aria-hidden="true" focusable="false">
    <filter id=${id} color-interpolation-filters="sRGB">${prims}</filter>
  </svg>`;
}

// PAD-454 (DragonRR): Compare's Original / With its color profile switch, on each of the two
// players: the clip as it is, or drawn through its color profile, attached or not.  Only the
// player changes (video.py set_pane_view); the palette is what attaches it.
const PROFILE_WORDS = "With its color profile";
function PaneView({ side, view, look }) {
  if (!view) return null;
  const filesOn = !!(look.on && (look.sw || {}).files);
  const plainTip = side === "orig" ? "The game's clip without its color profile."
    : view.stock ? "The game's clip as it shipped, without its color profile."
    : "Your replacement as you made it, without its color profile.";
  const options = [
    { value: "plain", label: view.plain, title: { head: view.plain, lines: [plainTip,
      "The other Preview colors switches still apply."] } },
    { value: "profile", label: PROFILE_WORDS, disabled: !filesOn, title: { head: PROFILE_WORDS, lines: [
      { profile: view.name },
      filesOn ? (view.on ? "The clip drawn through the color profile attached to it, as the card gets it."
        : "The clip drawn through its color profile as it would be attached. It is not attached: click its palette for that.")
        : "Tick Individual files under Preview colors to see it.",
      "Only this player changes: nothing is attached or changed."] } },
  ];
  return html`<div class="row vid-view">
    <${Seg} value=${view.view} options=${options} onChange=${(v) => call("video.set_pane_view", side, v)} />
    <span class="small ellip">${!filesOn ? html`<span class="muted">Individual files is off under Preview colors.</span>`
      : html`Color profile: <span class="vcm-cp">${view.name}</span>${view.on ? null
        : html`<span class="muted">, not attached</span>`}`}</span>
  </div>`;
}

// ------------------------------------------------------------- Full screen
// PAD-1191 (Ben): a player goes full screen, as on YouTube: its button (or a double-click
// on the picture) fills the screen with the clip and its play / seek bar, Esc or the
// button again brings it back.  The page fills the window with the player itself (a page
// asking for full screen is ignored by the app's window: WebView2 fills only its own
// control, Qt WebEngine refuses it), and the app takes its window full screen with it
// (shell.fullscreen).  In a browser there is no app window: the page asks the browser.
const FULL_IDLE_MS = 2500;   // a still pointer over a playing clip hides the bar, as YouTube does

async function screenFull(on) {
  if (await call("shell.fullscreen", on)) return;
  try {
    if (on && !document.fullscreenElement && document.documentElement.requestFullscreen) {
      await document.documentElement.requestFullscreen();
    } else if (!on && document.fullscreenElement) {
      await document.exitFullscreen();
    }
  } catch (e) { /* the browser said no: the player still fills the page */ }
}

export function useFullView(playing) {
  const [full, setFull] = useState(false);
  const [idle, setIdle] = useState(false);
  const timer = useRef(0);
  useEffect(() => {
    if (!full) return undefined;
    screenFull(true);
    const onKey = (e) => {
      if (e.key !== "Escape") return;
      e.preventDefault();
      e.stopPropagation();
      setFull(false);
    };
    // the browser's own Esc (or F11) leaves its full screen: the player comes back with it
    let wasFull = false;
    const onChange = () => {
      if (document.fullscreenElement) wasFull = true;
      else if (wasFull) setFull(false);
    };
    document.addEventListener("keydown", onKey, true);
    document.addEventListener("fullscreenchange", onChange);
    return () => {
      document.removeEventListener("keydown", onKey, true);
      document.removeEventListener("fullscreenchange", onChange);
      screenFull(false);
    };
  }, [full]);
  const wake = () => {
    setIdle(false);
    clearTimeout(timer.current);
    timer.current = setTimeout(() => setIdle(true), FULL_IDLE_MS);
  };
  useEffect(() => { if (full) wake(); else { clearTimeout(timer.current); setIdle(false); } }, [full, playing]);
  useEffect(() => () => clearTimeout(timer.current), []);
  return {
    full,
    toggle: () => setFull((f) => !f),
    // on the player's box: the class that fills the screen, and the pointer that wakes its bar
    cls: full ? cx("vid-full", idle && playing && "vid-idle") : "",
    onMouseMove: full ? wake : undefined,
  };
}

export function FullButton({ fv, size = "sm" }) {
  const label = fv.full ? "Exit full screen" : "Full screen";
  return html`<${Button} size=${size} kind="ghost" icon=${fv.full ? "unfit" : "fit"} label=${label}
    title=${fv.full ? "Exit full screen (Esc)" : "Full screen (or double-click the picture). Esc comes back."}
    onClick=${(e) => { e.stopPropagation(); fv.toggle(); }} />`;
}

// PAD-2298: the two players, side by side or (Wipe) the original over the replacement, cut at a
// line you drag.  The same two players either way, laid out by css/tabs/video.css, so switching
// neither reloads a clip nor loses its place.
function Panes({ orig, rep, wipeOn, sharp, pick, compare, ...rest }) {
  const wipe = useWipe("Compare the original with the replacement");
  const [playing, setPlaying] = useState(false);
  const [shapes, setShapes] = useState({});   // width / height of each: the box takes the wider one's
  const onShape = (side, el) => {
    const r = (el.videoWidth || el.naturalWidth) / (el.videoHeight || el.naturalHeight);
    if (r > 0) setShapes((v) => (v[side] === r ? v : { ...v, [side]: r }));
  };
  const fv = useFullView(playing);
  const on = !!(wipeOn && orig.path && rep.path);
  useLayoutEffect(() => {
    if (!on) return undefined;
    const o = players.orig, r = players.rep;
    // the original was the one playing: Wipe has one Play, the replacement's
    if (o && !o.paused && !(r && !r.paused)) o.pause();
    wiped.on = true;
    wipeFollow();
    return () => {
      wiped.on = false;
      const v = players.orig;
      if (v) { v.pause(); v.playbackRate = 1; }
    };
  }, [on]);
  // a row with nothing to compare has no Wipe: leave full screen with it
  useEffect(() => { if (!on && fv.full) fv.toggle(); }, [on]);
  const pane = (side, p, head) => html`<${Pane} key=${side} pane=${p} side=${side} head=${head} wipe=${on}
    wfv=${on ? fv : null} onPlaying=${side === "rep" ? setPlaying : undefined} onShape=${onShape}
    ...${side === "rep" ? { sharp, pick, compare } : {}} ...${rest} />`;
  return html`<div class=${cx("vid-panes", on && "vid-wipe", on && fv.cls)} style=${on ? `${wipe.style};--ar:${Math.max(shapes.orig || 0, shapes.rep || 0) || 1.78}` : undefined}
      onMouseMove=${on ? fv.onMouseMove : undefined}>
    ${pane("orig", orig, rest.origHead)}
    <span class="vid-vsep" key="sep"></span>
    ${pane("rep", rep, rest.repHead)}
    ${on ? html`<${WipeCover} key="wipe" wipe=${wipe} cls="vid-cover" onDblClick=${fv.toggle} />` : null}
  </div>`;
}

// PAD-2558: what a player really shows now, for a theme's fade: {shown, busy, onTable}.  Its still (or, with none, the
// clip's first frame) has to be in, and drawn with the colors it goes by.
function useSeen(vref, { pane, src, mediaKey, lut, steps, glLive }) {
  const poster = pane.poster || "";
  const [still, setStill] = useState("");
  const [clip, setClip] = useState("");
  const [table, setTable] = useState({ lut: null, gl: false });
  const img = useRef(null);
  useEffect(() => {
    img.current = null;
    if (!poster) return undefined;
    const im = img.current = new Image();
    im.onload = im.onerror = () => setStill(poster);
    im.src = mediaUrl(poster);
    return () => { im.onload = im.onerror = null; };
  }, [poster]);
  useEffect(() => { if (vref.current) vref.current.still = img.current; });
  useEffect(() => {
    const v = vref.current;
    if (!mediaKey || !v) return undefined;
    const got = () => setClip(mediaKey);
    if (v.readyState >= 2) got();
    v.addEventListener("loadeddata", got);
    return () => v.removeEventListener("loadeddata", got);
  }, [mediaKey]);
  const pic = !pane.path || (pane.proxy_err && !src)
    || (poster ? still === poster : mediaKey ? clip === mediaKey : !!(pane.facts && pane.poster_note));
  const colors = !pane.path || !lut || (table.lut === lut && (glLive || !table.gl));
  const last = useRef("");
  const ready = !!(pic && colors);
  if (ready) last.current = [pane.seq, poster, lut || JSON.stringify(steps || [])].join("|");
  return { shown: last.current, busy: !ready, onTable: (l, gl) => setTable({ lut: l, gl }) };
}

function Pane({ pane, side, play, stopSeq, onEmptyPlay, head, look, onFinished, what = "", wipe = false, wfv = null, onPlaying, onShape,
                sharp = null, pick = null, compare = false }) {
  const vref = useRef(null);
  const [glLive, setGlLive] = useState(false);
  const [playing, setPlaying] = useState(false);
  const [pos, setPos] = useState(0);
  const [failed, setFailed] = useState(false);
  const wantPlay = useRef(0);
  const asked = useRef(0);
  const facts = pane.facts;
  const dur = (facts && facts.dur) || 0;
  // PAD-1232: a clip set to "Speed my file to the stock clip's length"
  // plays here at the speed the build will give it, its clock in the
  // stock clip's time
  const rate = pane.fit_to > 0 && dur > 0 ? Math.min(16, Math.max(0.0625, dur / pane.fit_to)) : 1;
  const direct = !!(pane.path && facts && enginePlays(facts) && !failed);
  const src = pane.proxy || (direct ? pane.path : null);
  const own = useFullView(playing);
  const fv = wfv || own;
  const led = wipe && side === "orig";   // PAD-2298: follows the replacement, silent
  useEffect(() => { if (onPlaying) onPlaying(playing); }, [playing]);
  useEffect(() => { if (wipe && own.full) own.toggle(); }, [wipe]);

  useEffect(() => { setFailed(false); setPos(0); setPlaying(false); wantPlay.current = 0; }, [pane.seq]);
  // Ask Python for a playable copy when the engine can't take the file.
  useEffect(() => {
    if (!pane.path || !facts || pane.proxy || pane.proxy_busy || pane.proxy_err) return;
    if (direct) return;
    if (asked.current === pane.seq) return;
    asked.current = pane.seq;
    call("video.make_proxy", side, pane.seq, proxyFormat());
  }, [pane.seq, !!facts, direct, pane.proxy, pane.proxy_busy]);
  useEffect(() => { players[side] = vref.current; return () => { if (players[side] === vref.current) players[side] = null; }; });
  useEffect(() => { const v = vref.current; if (v) {
    v.muted = led;
    v.defaultPlaybackRate = rate;
    if (!led) v.playbackRate = rate;
    if (wipe && side === "rep") wiped.rate = rate;
  } });
  // autoplay: a row change while playing resumes on the same pane
  useEffect(() => {
    if (!play || (wipe ? "rep" : play.side) !== side || !play.seq) return;
    wantPlay.current = play.seq;
    const v = vref.current;
    if (v && src && v.readyState >= 2) { wantPlay.current = 0; start(); }
  }, [play && play.seq]);
  useEffect(() => { const v = vref.current; if (v && !v.paused) v.pause(); }, [stopSeq]);

  function start() {
    const v = vref.current;
    if (!v) return;
    const other = players[side === "orig" ? "rep" : "orig"];
    if (other && !other.paused && !wipe) other.pause();
    if (v.ended || (dur > 0 && v.currentTime >= dur - 0.05)) v.currentTime = 0;
    const p = v.play();
    if (p && p.catch) p.catch(() => {});
  }
  function toggle() {
    const v = vref.current;
    if (!pane.path) { onEmptyPlay && onEmptyPlay(side); return; }
    if (!v || !src) { wantPlay.current = -1; return; }
    if (v.paused) start(); else v.pause();
  }
  function stop() {
    // ■ stops the sibling too (it keeps its playhead); this pane goes back
    // to the still it opened with and its button to ▶ (Tk stop_to_start).
    const other = players[side === "orig" ? "rep" : "orig"];
    if (other && !other.paused) other.pause();
    const v = vref.current;
    wantPlay.current = 0;
    setPlaying(false);
    setPos(0);
    call("video.stopped");      // PAD-1527: a queued "Play sequentially" step is dropped
    if (!v) return;
    songFollow(v, "stop");
    v.pause();
    // load() drops the queued "pause" event, so the state is set above
    if (src) v.load();
    if (wipe && other) other.load();
    pickHome();
  }
  function pickHome() {
    const o = side === "rep" && players.pick;
    if (o) { o.pause(); o.load(); }
  }
  const onEnded = (e) => {
    if (led) return;       // it holds its last frame until the replacement ends
    // played to the end: back to 0:00 and the still, as ■ does (Tk _tick)
    setPlaying(false);
    setPos(0);
    const v = e.currentTarget;
    songFollow(v, "stop");
    if (v && src) v.load();
    if (wipe && players.orig) { players.orig.pause(); players.orig.load(); }
    pickHome();
    // PAD-1527: "Play sequentially" moves the list on to the next row
    if (onFinished && pane.path) onFinished(side, pane.path);
  };
  const onError = () => {
    if (!pane.proxy && src) { setFailed(true); asked.current = 0; }
  };
  const onReady = () => {
    if (led) { if (players.rep && (players.rep.currentTime > 0 || !players.rep.paused)) wipeFollow(); return; }
    if (wantPlay.current) { wantPlay.current = 0; start(); }
  };

  let overlay = null;
  if (!pane.path) overlay = html`<div class="hint">${pane.hint || ""}</div>`;
  else if (pane.proxy_busy && !src) overlay = html`<div class=${cx("hint", sharp && pane.poster && "vid-prep")}><${Spinner} /><span>Preparing a preview copy…</span></div>`;
  else if (pane.proxy_err && !src) overlay = html`<div class="hint err-ink">${pane.proxy_err}</div>`;
  else if (!facts) overlay = html`<div class="hint">loading frame…</div>`;
  else if (!playing && pos === 0 && pane.poster_note && !pane.poster) overlay = html`<div class="hint">${pane.poster_note}</div>`;

  const steps = look && look.on ? look[side] : null;
  // PAD-448: the exact colour table where WebGL draws it, else the SVG filter
  const lut = look && look.on && look.lut ? look.lut[side] : null;
  const fid = "vid-look-" + side;
  const fstyle = steps && steps.length && !glLive ? `filter: url(#${fid})` : undefined;
  // what a player's own events do: tell the song (PAD-1190), and in Wipe bring the original along
  const moved = (v, kind) => {
    if (led) return;
    songFollow(v, kind);
    if (wipe) wipeFollow();
    if (side === "rep") pickFollow(v, rate);
  };
  const mediaKey = pane.path && src ? pane.seq + ":" + src : "";
  const seen = useSeen(vref, { pane, src, mediaKey, lut: look && look.offered ? lut : null, steps, glLive });
  // PAD-2766: the clip as picked: this pane's own until the sharpened copy takes it over
  const asPicked = !sharp || !sharp.pick ? null : pane.path === sharp.pick ? pane : pick && pick.path === sharp.pick ? pick : null;
  return html`<div class=${cx("vid-pane", !wfv && fv.cls)} onMouseMove=${wfv ? undefined : fv.onMouseMove}>
    ${fv.full ? null : head}
    <${LookFilter} id=${fid} steps=${steps} />
    <div class=${cx("vid-screen", led && "wipe-before")} onDblClick=${pane.path ? fv.toggle : undefined}>
      ${mediaKey ? html`<video key=${mediaKey} ref=${vref} src=${mediaUrl(src)} style=${fstyle}
          poster=${pane.poster ? mediaUrl(pane.poster) : undefined} preload="metadata" playsinline
          onPlay=${(e) => { setPlaying(true); moved(e.currentTarget, "play"); }}
          onPause=${(e) => { setPlaying(false); moved(e.currentTarget, "pause"); }} onEnded=${onEnded}
          onSeeked=${(e) => moved(e.currentTarget, "seek")}
          onTimeUpdate=${(e) => { if (!e.currentTarget.paused) { setPos(e.currentTarget.currentTime); moved(e.currentTarget, "time"); } }} onError=${onError}
          onLoadedMetadata=${(e) => onShape(side, e.currentTarget)} onLoadedData=${onReady} onCanPlay=${onReady}></video>`
        : pane.poster ? html`<img src=${mediaUrl(pane.poster)} alt="" onLoad=${(e) => onShape(side, e.currentTarget)} style=${fstyle} />` : null}
      ${look && look.offered && pane.path ? html`<${LookGL} media=${vref} mediaKey=${mediaKey} poster=${pane.poster}
        lut=${lut} onLive=${setGlLive} onTable=${seen.onTable} />` : null}
      ${overlay}
      ${asPicked && asPicked.path && !pane.proxy_err ? html`<${SharpLayer} key=${`${sharp.rel}|${sharp.pick}`} s=${sharp}
        ratio=${asPicked.facts && asPicked.facts.height ? asPicked.facts.width / asPicked.facts.height : 0}
        ready=${!!pane.path && pane.path !== sharp.pick && !seen.busy} idle=${!playing && pos === 0} compare=${compare}
        style=${steps && steps.length ? `filter: url(#${fid})` : undefined}>
        <${PickedClip} pane=${asPicked} live=${asPicked === pick ? compare || !asPicked.poster : !asPicked.poster} rate=${rate} steps=${steps} lut=${lut} fid=${fid}
          offered=${!!(look && look.offered)} /><//>` : null}
      <${ThemeFade} shown=${seen.shown} busy=${seen.busy} what=${what} />
    </div>
    ${led ? null : html`<div class="row vid-transport">
      <${Button} size="sm" icon=${playing ? "pause" : "play"} onClick=${toggle}
        disabled=${!!pane.path && !src && !pane.proxy_busy && !!facts && !!pane.proxy_err}>${playing ? "Pause" : "Play"}<//>
      <${Button} size="sm" kind="ghost" icon="stop" title="Stop" onClick=${stop} disabled=${!pane.path} />
      <input type="range" class="vid-seek" min="0" max=${dur || 0} step="0.01" value=${Math.min(pos, dur || 0)}
        disabled=${!src || !(dur > 0)} aria-label=${"Seek " + (pane.title || "")}
        onInput=${(e) => { const v = vref.current; const t = Number(e.target.value); setPos(t); if (v) v.currentTime = t; }} />
      <span class="mono small muted nw">${clock(pos / rate, pane.path ? dur / rate : 0)}</span>
      ${pane.path ? html`<${FullButton} fv=${fv} />` : null}
    </div>`}
    ${!fv.full && rate !== 1 ? html`<div class="small acc-ink vid-speed" ...${tip({ head: "Speed my file to the stock clip's length",
      lines: [`Your file runs ${dur.toFixed(2)} s and the stock clip ${pane.fit_to.toFixed(2)} s, so it plays at ${(rate * 100).toFixed(1)}% speed here, as the build will make it.`] })}>
      Playing ${speedWords(rate)} to fill the stock clip's ${clock(pane.fit_to, pane.fit_to).split(" / ").pop()}</div>` : null}
    ${fv.full ? null : look && look.offered && pane.path ? html`<${PaneView} side=${side} view=${(look.views || {})[side]} look=${look} />` : null}
  </div>`;
}

// PAD-2766: the clip as picked, laid over its sharpened copy: its still, and (live, or with no still) the clip itself,
// silent, kept to the place the sharpened one is at.  It is loaded before the copy is ready, so the line starts on a
// picture.  Drawn through the Replacement's colors.
function PickedClip({ pane, live, rate, steps, lut, fid, offered }) {
  const vref = useRef(null);
  const [glLive, setGlLive] = useState(false);
  const [failed, setFailed] = useState(false);
  const facts = pane.facts;
  const direct = !!(pane.path && facts && enginePlays(facts) && !failed);
  const src = live ? pane.proxy || (direct ? pane.path : null) : null;
  useEffect(() => {
    if (pane.side === "pick" && live && facts && !direct && !pane.proxy && !pane.proxy_busy && !pane.proxy_err) call("video.make_proxy", "pick", pane.seq, proxyFormat());
  }, [live, pane.seq, !!facts, direct, pane.proxy, pane.proxy_busy, pane.proxy_err]);
  useEffect(() => { players.pick = pane.side === "pick" ? vref.current : null; return () => { players.pick = null; }; });
  const lead = () => { const r = players.rep; if (r && (r.currentTime > 0 || !r.paused)) pickFollow(r, rate); };
  const fstyle = steps && steps.length && !glLive ? `filter: url(#${fid})` : undefined;
  const mediaKey = src || "";
  return html`${pane.poster ? html`<img src=${mediaUrl(pane.poster)} alt="As picked" style=${fstyle} />` : null}
    ${src ? html`<video key=${mediaKey} ref=${vref} src=${mediaUrl(src)} poster=${pane.poster ? mediaUrl(pane.poster) : undefined}
      muted preload="metadata" playsinline style=${fstyle} onLoadedData=${lead} onCanPlay=${lead}
      onError=${() => { if (!pane.proxy) setFailed(true); }}></video>` : null}
    ${offered ? html`<${LookGL} media=${vref} mediaKey=${mediaKey} poster=${pane.poster} lut=${lut} onLive=${setGlLive} />` : null}`;
}

// PAD-1232: "2.5% slower" for a player rate of 0.975 (core.video.speed_words)
function speedWords(rate) {
  const pct = (1 - rate) * 100;
  const n = Math.abs(pct);
  return `${n < 10 ? n.toFixed(1) : Math.round(n)}% ${pct > 0 ? "slower" : "faster"}`;
}

// ----------------------------------------------------------------- Compare
// PAD-440 (DragonRR): up to four clips side by side, big, beside the Color profiles bar.
// Each player draws through its own clip's colour steps (video.py _cmp_steps), so a
// profile picked or a slider moved shows on the clip clicked, against the others, as it
// is made.  The clip clicked is the one the bar changes and the one heard.
const cmpPlayers = new Map();          // tile id -> <video>
const LOOP_KEY = "pad.video.compare.loop";
const loopAtStart = () => { try { return localStorage.getItem(LOOP_KEY) !== "0"; } catch (e) { return true; } };

// PAD-448: a game's own clip says so under its player: locked, or (Advanced) its palette,
// so its color profile is attached from here as from the list
function CmpColor({ t, row, cs }) {
  if (!row || (row.col == null && !row.col_lock)) return null;
  if (row.col_lock) return html`<div class="row vcm-color">
    <span class="vid-color locked" ...${tip(colorTip(row, cs))}><${Icon} name="lock" /></span>
    <span class="small ellip muted">The game's own clip, locked: tick Advanced to give it a color profile.</span>
  </div>`;
  if (t.side !== "rep" && !row.col_stock) return html`<div class="row vcm-color"><span class="small muted">The original, as it is now.</span></div>`;
  const line = profileLine(row, cs);
  return html`<div class="row vcm-color">
    <button type="button" class=${cx("vid-color", row.col ? "on" : "off", row.col_own && "own")}
      aria-pressed=${row.col ? "true" : "false"} aria-label="Attach or detach this clip's color profile" ...${tip(colorTip(row, cs))}
      onClick=${(e) => { e.stopPropagation(); call("video.set_color", row.rel, !row.col); }}><${Icon} name="palette" /></button>
    <span class="small ellip">${!row.col ? "No color profile attached"
      : t.side !== "rep" ? "The original, as it is now."
      : html`Color profile: <span class="vcm-cp">${line ? line.profile : ""}</span>`}</span>
  </div>`;
}

// PAD-448 (DragonRR): a clear mark on each clip in Compare that is the game's own, locked or not
function CmpBadge({ row, cs }) {
  if (!row) return null;
  if (row.col_lock) return html`<span class="vcm-badge locked" ...${tip(colorTip(row, cs))}><${Icon} name="lock" />Locked</span>`;
  if (row.col_stock) return html`<span class="vcm-badge unlocked" ...${tip(colorTip(row, cs))}><${Icon} name="unlock" />Game's own clip</span>`;
  return null;
}

function CmpTile({ t, row, cs, offered, active, onPick, stopSeq, loop, canRemove, onState }) {
  const vref = useRef(null);
  const [glLive, setGlLive] = useState(false);
  const pane = t.pane || {};
  const [playing, setPlaying] = useState(false);
  const [pos, setPos] = useState(0);
  const [failed, setFailed] = useState(false);
  const asked = useRef(0);
  const facts = pane.facts;
  const dur = (facts && facts.dur) || 0;
  const direct = !!(pane.path && facts && enginePlays(facts) && !failed);
  const src = pane.proxy || (direct ? pane.path : null);
  const fv = useFullView(playing);

  useEffect(() => { setFailed(false); setPos(0); setPlaying(false); }, [pane.seq]);
  useEffect(() => {
    if (!pane.path || !facts || pane.proxy || pane.proxy_busy || pane.proxy_err || direct) return;
    if (asked.current === pane.seq) return;
    asked.current = pane.seq;
    call("video.compare_make_proxy", t.id, pane.seq, proxyFormat());
  }, [pane.seq, !!facts, direct, pane.proxy, pane.proxy_busy]);
  useEffect(() => {
    const v = vref.current;
    if (v) cmpPlayers.set(t.id, v);
    return () => { if (cmpPlayers.get(t.id) === v) cmpPlayers.delete(t.id); };
  });
  useEffect(() => { const v = vref.current; if (v && !v.paused) v.pause(); }, [stopSeq]);

  const toggle = (e) => {
    e.stopPropagation();
    onPick();
    const v = vref.current;
    if (!v || !src) return;
    if (v.paused) { const p = v.play(); if (p && p.catch) p.catch(() => {}); } else v.pause();
  };
  const heard = (on) => { setPlaying(on); onState(); };

  let overlay = null;
  if (!pane.path) overlay = html`<div class="hint">${pane.hint || "nothing to show"}</div>`;
  else if (pane.proxy_busy && !src) overlay = html`<div class="hint"><${Spinner} /><span>Preparing a preview copy…</span></div>`;
  else if (pane.proxy_err && !src) overlay = html`<div class="hint err-ink">${pane.proxy_err}</div>`;
  else if (!facts) overlay = html`<div class="hint">loading frame…</div>`;

  const steps = t.look || [];
  const fid = "vcm-look-" + t.id;
  const fstyle = steps.length && !glLive ? `filter: url(#${fid})` : undefined;
  const mediaKey = pane.path && src ? pane.seq + ":" + src : "";
  const seen = useSeen(vref, { pane, src, mediaKey, lut: offered ? t.lut : null, steps, glLive });
  const sides = (t.sides || []).map(([value, label]) => ({ value, label }));
  const name = (row && row.name) || t.rel.split("/").pop();
  return html`<div class=${cx("vcm-tile", active && "on", fv.cls)} onMouseMove=${fv.onMouseMove}>
    ${fv.full ? null : html`<div class="row vcm-tilehd">
      <span class="mono small ellip vcm-name" ...${tip({ head: t.rel, lines: [pane.label ? `${pane.title}: ${pane.label}` : pane.title] })}>${name}</span>
      <span class="grow"></span>
      ${sides.length > 1 ? html`<${Seg} value=${t.side} options=${sides} onChange=${(v) => call("video.compare_side", t.id, v)} />`
        : html`<span class="small muted nw">${pane.title || "Original"}</span>`}
      <${Button} size="xs" kind="ghost" icon="x" title="Take this clip out of Compare" disabled=${!canRemove}
        onClick=${() => call("video.compare_remove", t.id)} />
    </div>`}
    <${LookFilter} id=${fid} steps=${steps} />
    <div class="vid-screen vcm-screen" role="button" tabindex="0" aria-pressed=${active ? "true" : "false"}
        aria-label=${"Pick " + name + " for the Color profiles bar"}
        onClick=${onPick} onDblClick=${pane.path ? fv.toggle : undefined}
        onKeyDown=${(e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); onPick(); } }}
        ...${fv.full ? {} : tip(active ? "The clip the Color profiles bar changes, and the one you hear." : "Click: the Color profiles bar changes this clip's colors, and it is the one you hear.")}>
      ${mediaKey ? html`<video key=${mediaKey} ref=${vref} src=${mediaUrl(src)} style=${fstyle}
          poster=${pane.poster ? mediaUrl(pane.poster) : undefined} preload="auto" playsinline loop=${loop} muted=${!active}
          onPlay=${() => heard(true)} onPause=${() => heard(false)} onEnded=${() => heard(false)}
          onTimeUpdate=${(e) => setPos(e.currentTarget.currentTime)} onSeeked=${(e) => setPos(e.currentTarget.currentTime)}
          onError=${() => { if (!pane.proxy && src) { setFailed(true); asked.current = 0; } }}></video>`
        : pane.poster ? html`<img src=${mediaUrl(pane.poster)} alt="" style=${fstyle} />` : null}
      ${offered && pane.path ? html`<${LookGL} media=${vref} mediaKey=${mediaKey} poster=${pane.poster}
        lut=${t.lut || null} onLive=${setGlLive} onTable=${seen.onTable} />` : null}
      ${overlay}
      <${ThemeFade} shown=${seen.shown} busy=${seen.busy} what=${t.rel} />
      ${fv.full ? null : html`<${CmpBadge} row=${row} cs=${cs} />`}
    </div>
    <div class="row vid-transport">
      <${Button} size="sm" icon=${playing ? "pause" : "play"} onClick=${toggle} disabled=${!src}>${playing ? "Pause" : "Play"}<//>
      <input type="range" class="vid-seek" min="0" max=${dur || 0} step="0.01" value=${Math.min(pos, dur || 0)}
        disabled=${!src || !(dur > 0)} aria-label=${"Seek " + name}
        onInput=${(e) => { const v = vref.current; const x = Number(e.target.value); setPos(x); if (v) v.currentTime = x; }} />
      <span class="mono small muted nw">${clock(pos, pane.path ? dur : 0)}</span>
      ${pane.path ? html`<${FullButton} fv=${fv} />` : null}
    </div>
    ${fv.full ? null : html`<${CmpColor} t=${t} row=${row} cs=${cs} />`}
  </div>`;
}

function CompareView({ cmp, byRel, cs, look, active, setActive, stopSeq, onOpenColors, colorOffered, colorStock }) {
  const tiles = cmp.tiles || [];
  const [loop, setLoopState] = useState(loopAtStart);
  const [anyPlaying, setAnyPlaying] = useState(false);
  const ref = useRef(null);
  const setLoop = (v) => { setLoopState(v); try { localStorage.setItem(LOOP_KEY, v ? "1" : "0"); } catch (e) { /* kept for this page */ } };
  const onState = () => setAnyPlaying([...cmpPlayers.values()].some((v) => v && !v.paused && !v.ended));
  useEffect(() => { if (ref.current) ref.current.focus({ preventScroll: true }); }, []);
  useEffect(() => () => { for (const v of cmpPlayers.values()) if (v && !v.paused) v.pause(); }, []);
  const each = (fn) => { for (const t of tiles) { const v = cmpPlayers.get(t.id); if (v) fn(v); } };
  const play = (v) => { const p = v.play(); if (p && p.catch) p.catch(() => {}); };
  const playAll = () => (anyPlaying ? each((v) => v.pause()) : each(play));
  // every clip from its first frame at once, so they keep in step
  const fromStart = () => each((v) => { v.currentTime = 0; play(v); });
  const close = () => call("video.compare_close");
  const onKey = (e) => { if (e.key === "Escape" && !menuOpen()) { e.stopPropagation(); close(); } };
  const n = tiles.length;
  return html`<div class="page fill vid-page vcm-page" ref=${ref} tabindex="-1" onKeyDown=${onKey}>
    <section class="card vcm" aria-label="Compare clips">
      <div class="vcm-hd">
        <div class="row vcm-hdrow">
          <${Icon} name="compare" cls="lg" />
          <span class="h2">Compare</span>
          <span class="grow"></span>
          <${Button} icon=${anyPlaying ? "pause" : "play"} onClick=${playAll}>${anyPlaying ? "Pause all" : "Play all"}<//>
          <${Button} icon="refresh" onClick=${fromStart} title="Play every clip from its first frame at once, so they keep in step">From the start<//>
          <${Check} checked=${loop} label="Loop" cls="small" title="Play each clip over and over" onChange=${setLoop} />
          <${Button} kind="ghost" icon="x" onClick=${close} title="Back to the list (Esc)">Close<//>
        </div>
        <div class="small muted">${look.offered
          ? "Click a clip: the Color profiles bar changes its colors while you watch the others. It is the one you hear."
          : "Click a clip to hear it."}</div>
      </div>
      <div class="vcm-look lookbar-row">${look.offered ? html`<${LookRow} look=${look} ns="video" onOpen=${onOpenColors} />` : null}
        ${colorOffered ? html`<${UnlockBox} />` : null}</div>
      <div class=${cx("vcm-grid", "n" + Math.min(n, 4))}>
        ${tiles.map((t) => html`<${CmpTile} key=${t.id} t=${t} row=${byRel.get(t.rel)} cs=${cs} offered=${!!look.offered} active=${t.id === active}
          onPick=${() => setActive(t.id)} stopSeq=${stopSeq} loop=${loop} canRemove=${n > 1} onState=${onState} />`)}
      </div>
    </section>
  </div>`;
}

// ----------------------------------------------------------------- dialogs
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

function SpecDialog({ spec, onClose }) {
  const copy = async () => { if (await copyText(spec.cmd)) call("video.copied_command", spec.rel); };
  return html`<${Modal} title="What this slot needs" icon="info" wide onClose=${onClose}
    footer=${html`${spec.cmd ? html`<${Button} icon="copy" onClick=${copy}>Copy command<//>` : null}<span class="grow"></span>
      <${Button} kind="primary" onClick=${onClose}>Close<//>`}>
    <div class="stack" style="gap:10px">
      <div class="mono" style="font-weight:600">${spec.rel}</div>
      <p class="msg" style="margin:0">${T.specIntro}</p>
      <div class="kv">${(spec.spec || []).map(([k, v]) => html`<span class="k">${k}:</span><span>${v}</span>`)}</div>
      ${spec.cmd ? html`<p style="margin:6px 0 0">${T.specCmd}</p>
        <textarea class="area mono vid-cmd" readonly rows="3" value=${spec.cmd}
          onFocus=${(e) => e.target.select()}></textarea>
        ${spec.silent ? html`<div class="small muted">${T.specAn}</div>` : null}` : null}
    </div>
  <//>`;
}

// The report is a window of its own over the tab, not a modal: the tab stays
// usable while a check runs, a click elsewhere never closes it, and only
// Close, its × and Escape do (Tk: a non-modal transient Toplevel).  Drag it
// by its title bar.
function QualityWindow({ q, w = {} }) {
  const card = useRef(q.card || "");
  useEffect(() => { card.current = q.card || ""; }, [q.card]);
  const ref = useRef(null);
  const [off, setOff] = useState({ x: 0, y: 0 });
  useEffect(() => { if (ref.current) ref.current.focus({ preventScroll: true }); }, []);
  const startDrag = (e) => {
    if (e.button !== 0 || e.target.closest("button")) return;
    e.preventDefault();
    const z = zoomOf();
    const x0 = e.clientX, y0 = e.clientY, o0 = off;
    const lim = (v, m) => Math.max(-m, Math.min(m, v));
    const move = (ev) => {
      // keep the title bar on screen
      const mx = Math.max(0, (window.innerWidth / z) / 2 - 80), my = Math.max(0, (window.innerHeight / z) / 2 - 40);
      setOff({ x: lim(o0.x + (ev.clientX - x0) / z, mx), y: lim(o0.y + (ev.clientY - y0) / z, my) });
    };
    const up = () => { window.removeEventListener("mousemove", move); window.removeEventListener("mouseup", up); };
    window.addEventListener("mousemove", move); window.addEventListener("mouseup", up);
  };
  const onKey = (e) => { if (e.key === "Escape" && !menuOpen()) { e.stopPropagation(); close(); } };
  const rows = q.rows || [];
  const cols = [
    { key: "name", label: "Clip", width: "minmax(0,1fr)" },
    { key: "len", label: "Length", width: "80px" },
    { key: "res", label: "Resolution", width: "100px" },
    { key: "rate", label: "Bitrate", width: "100px" },
    { key: "quality", label: "Quality", width: "190px" },
  ];
  const copy = async () => {
    const text = await call("video.quality_report_text");
    if (text && await copyText(text)) call("video.quality_copied");
  };
  function close() { call("video.quality_close"); }
  return html`<div class="modal wide vid-qwin" ref=${ref} role="dialog" aria-modal="false"
      aria-label=${w.q_win || "Check the videos on a card"} tabindex="-1" onKeyDown=${onKey}
      style=${`translate:calc(-50% + ${off.x}px) calc(-50% + ${off.y}px)`}>
    <div class="hd vid-qwin-hd" onMouseDown=${startDrag}><${Icon} name="film" cls="lg" /><span class="h2">${w.q_win || "Check the videos on a card"}</span>
      <${Button} kind="ghost" size="sm" icon="x" title="Close" onClick=${close} /></div>
    <div class="bd">
      <div><div class="h2">${w.q_title || T.qTitle}</div><p class="muted small" style="margin:4px 0 0">${w.q_intro || T.qIntro}</p></div>
      <div class="row" style="gap:8px">
        <label class="lbl nw" for="vid-q-card">${w.q_label || "Card image:"}</label>
        <${Field} id="vid-q-card" value=${q.card} mono cls="grow" disabled=${q.busy}
          onChange=${(v) => { card.current = v; }} onCommit=${(v) => call("video.quality_set_card", v)} />
        <${Button} drop onClick=${() => call("video.quality_browse")} disabled=${q.busy}>Browse…<//>
        <${Button} kind="primary" onClick=${() => call("video.quality_check", card.current)}>${q.busy ? "Stop" : "Check"}<//>
      </div>
      <div class="row small" style="gap:8px">${q.busy ? html`<${Spinner} />` : null}<span>${q.summary}</span></div>
      <${Table} cls="vid-qtbl" columns=${cols} rows=${rows} rowKey=${(r, i) => i}
        rowClass=${(r) => (r.verdict === "blocky" ? "bad" : r.verdict === "unknown" ? "muted" : "")}
        empty=${html`<div class="small muted" style="padding:14px">${q.busy ? "" : "No clips listed yet."}</div>`} />
    </div>
    <div class="ft">
      <${Check} checked=${q.only_bad} label="Show only the clips below the bar"
        onChange=${(v) => call("video.quality_only_bad", v)} />
      <span class="grow"></span>
      <${Button} onClick=${close}>Close<//>
      <${Button} icon="copy" onClick=${copy} disabled=${!q.can_copy}>Copy report<//>
    </div>
  </div>`;
}

// "Best quality…": the option, and finding the files a built card's clips
// were made from (webui/video_best.py).  A window over the tab like the
// quality report: a search can run for minutes and the tab stays usable.
function BestWindow({ b, w = {} }) {
  const ref = useRef(null);
  // what is typed in each field, sent when Find is pressed; each follows the
  // store only when ITS value changes there (one field's commit must not
  // put the others back to what they were)
  const fields = useRef({ card: b.card || "", stock: b.stock || "", folder: b.folder || "" });
  useEffect(() => { fields.current.card = b.card || ""; }, [b.card]);
  useEffect(() => { fields.current.stock = b.stock || ""; }, [b.stock]);
  useEffect(() => { fields.current.folder = b.folder || ""; }, [b.folder]);
  const [off, setOff] = useState({ x: 0, y: 0 });
  useEffect(() => { if (ref.current) ref.current.focus({ preventScroll: true }); }, []);
  const startDrag = (e) => {
    if (e.button !== 0 || e.target.closest("button")) return;
    e.preventDefault();
    const z = zoomOf();
    const x0 = e.clientX, y0 = e.clientY, o0 = off;
    const lim = (v, m) => Math.max(-m, Math.min(m, v));
    const move = (ev) => {
      const mx = Math.max(0, (window.innerWidth / z) / 2 - 80), my = Math.max(0, (window.innerHeight / z) / 2 - 40);
      setOff({ x: lim(o0.x + (ev.clientX - x0) / z, mx), y: lim(o0.y + (ev.clientY - y0) / z, my) });
    };
    const up = () => { window.removeEventListener("mousemove", move); window.removeEventListener("mouseup", up); };
    window.addEventListener("mousemove", move); window.addEventListener("mouseup", up);
  };
  function close() { call("video.best_close"); }
  const onKey = (e) => { if (e.key === "Escape" && !menuOpen()) { e.stopPropagation(); close(); } };
  const rows = b.rows || [];
  const cols = [
    { key: "use", label: "", width: "34px",
      render: (r) => (r.path ? html`<input type="checkbox" checked=${!!r.use} aria-label=${"Use the file found for " + r.name}
        onClick=${(e) => e.stopPropagation()} onChange=${(e) => call("video.best_use_row", r.rel, e.target.checked)} />` : null) },
    { key: "name", label: "Clip", width: "minmax(0,1fr)" },
    { key: "file", label: "Your file", width: "minmax(0,1.2fr)", titleOf: (r) => r.path || undefined,
      render: (r) => (r.path ? r.file : html`<span class="muted">not found</span>`) },
    { key: "match", label: "Match", width: "70px" },
    { key: "res", label: "Resolution", width: "96px" },
    { key: "rate", label: "Bitrate", width: "86px" },
    { key: "note", label: "", width: "minmax(0,.9fr)", titleOf: (r) => r.note || undefined,
      render: (r) => html`<span class="small muted">${r.note}</span>` },
  ];
  const field = (id, k, label) => html`<div class="row" style="gap:8px">
    <label class="lbl nw vid-blbl" for=${id}>${label}</label>
    <${Field} id=${id} value=${b[k]} mono cls="grow" disabled=${b.busy}
      onChange=${(v) => { fields.current[k] = v; }} onCommit=${(v) => call("video.best_set", k, v)} />
    <${Button} drop onClick=${() => call("video.best_browse", k)} disabled=${b.busy}>Browse…<//>
  </div>`;
  // a typed path counts even if the field never lost focus
  const find = async () => {
    if (!b.busy) {
      const f = { ...fields.current };
      await call("video.best_set", "card", f.card);
      await call("video.best_set", "stock", f.stock);
      await call("video.best_set", "folder", f.folder);
    }
    call("video.best_find");
  };
  return html`<div class="modal wide vid-qwin vid-bwin" ref=${ref} role="dialog" aria-modal="false"
      aria-label="Best quality" tabindex="-1" onKeyDown=${onKey}
      style=${`translate:calc(-50% + ${off.x}px) calc(-50% + ${off.y}px)`}>
    <div class="hd vid-qwin-hd" onMouseDown=${startDrag}><${Icon} name="film" cls="lg" /><span class="h2">Best quality from your own files</span>
      <${Button} kind="ghost" size="sm" icon="x" title="Close" onClick=${close} /></div>
    <div class="bd">
      <p class="muted small" style="margin:0">${b.intro}</p>
      <div class="row" style="gap:12px">
        ${w.best_tick === false ? null : html`<${Check} checked=${b.on} label="Convert replacements at best quality" onChange=${(v) => call("video.set_best_quality", v)} />`}
        <span class="small muted grow">${b.summary}</span>
      </div>
      <div class="vid-bfind">
        <div class="eyebrow">Find your source files</div>
        <p class="muted small" style="margin:2px 0 6px">${b.find_intro}</p>
        ${field("vid-b-card", "card", w.b_card || "Built card:")}
        ${field("vid-b-stock", "stock", w.b_stock || "Stock card:")}
        <div class="row" style="gap:8px">
          <label class="lbl nw vid-blbl" for="vid-b-folder">Your videos:</label>
          <${Field} id="vid-b-folder" value=${b.folder} mono cls="grow" disabled=${b.busy}
            onChange=${(v) => { fields.current.folder = v; }} onCommit=${(v) => call("video.best_set", "folder", v)} />
          <${Button} drop onClick=${() => call("video.best_browse", "folder")} disabled=${b.busy}>Browse…<//>
          <${Button} onClick=${find}>${b.busy ? "Stop" : "Find"}<//>
        </div>
      </div>
      <div class="row small" style="gap:8px">${b.busy ? html`<${Spinner} />` : null}<span>${b.status}</span></div>
      <${Table} cls="vid-qtbl vid-btbl" columns=${cols} rows=${rows} rowKey=${(r) => r.rel}
        rowClass=${(r) => (!r.path ? "muted" : !r.sure ? "warn" : "")}
        onActivate=${(r) => r.path && call("video.best_reveal", r.rel)}
        empty=${html`<div class="small muted" style="padding:14px">${b.busy ? "" : "Nothing searched yet."}</div>`} />
    </div>
    <div class="ft">
      ${rows.length ? html`<${Button} kind="ghost" size="sm" onClick=${() => call("video.best_use_all", true)} disabled=${b.busy}>Tick all<//>
        <${Button} kind="ghost" size="sm" onClick=${() => call("video.best_use_all", false)} disabled=${b.busy}>Untick all<//>` : null}
      <span class="grow"></span>
      <${Button} onClick=${close}>Close<//>
      <${Button} kind="primary" onClick=${() => call("video.best_apply")} disabled=${b.busy}
        title=${w.best_tick === false ? "Use every ticked file as its clip's replacement." : "Turn best quality on, and use every ticked file as its clip's replacement."}>${w.best_tick === false ? "Use these files" : b.can_apply ? "Use these files at best quality" : "Use best quality"}<//>
    </div>
  </div>`;
}

// -------------------------------------------------------------------- tab
// Simon (2026-12-16): the themes' video looks (Themes tab) are a filter over every video as it plays - say so here, so
// they can be found from the Video tab, and take the owner to them
const LOOK_TIP = "A theme's video look is a color filter the machine puts over every video as it plays, the game's own "
  + "clips included. Nothing is re-encoded and no file is stored twice. It is made on the Themes tab, a look for each "
  + "theme. A clip with a color profile of its own (here on the Video tab) gets the theme's look on top of it.";

// PAD-2497: the makers whose Write draws the look into copies of the clips
const LOOK_TIP_COPIES = "A theme's video look is a color look over the videos the game plays while that theme is picked. "
  + "It is made on the Themes tab, a look for each theme.";

function ThemeLooks() {
  const t = useNs("themes");
  useEffect(() => { call("themes.refresh").catch(() => {}); }, []);
  if (!t.stern || !t.on) return null;
  const looks = (t.enabled && t.themes || []).filter((x) => x.video_on);
  const words = looks.length
    ? "Video looks: " + looks.map((x) => `theme ${x.n} (${x.name})${x.video_name ? " " + x.video_name : ""}`).join(", ")
    : "Video looks: none";
  return html`<${Button} kind="ghost" icon="palette" cls="vid-theme-looks" title=${t.page ? LOOK_TIP_COPIES : LOOK_TIP}
    onClick=${() => goTo({ tab: "themes" })}>${words}<//>`;
}

export default function VideoTab() {
  const s = useNs("video");
  const shell = useNs("shell");
  const running = !!shell.running;
  const allRows = s.rows || [];
  const view = s.view || [];
  const rows = useMemo(() => view.map((i) => allRows[i]).filter(Boolean), [s.rows, s.view]);
  const pv = s.preview || {};
  const look = s.look || {};
  const orig = pv.orig || {};
  const rep = pv.rep || {};
  const q = s.quality || {};
  const best = s.best || {};
  useEffect(() => { call("video.gpu_check"); }, []);
  const [sel, setSel] = useState(() => new Set());
  const anchor = useRef(null);
  const selectJob = useRef(null);
  const [spec, setSpec] = useState(null);
  const [wipeOn, setWipeOn] = useWipeOn("video");   // PAD-2298
  const [sharpCmp, setSharpCmp] = useWipeOn("sharpen", true);      // PAD-2766: the picked one over the sharpened one
  const cardRef = useRef(null);
  // PAD-364 (DragonRR): the Color profiles bar on the right edge, as on the Scenes tab,
  // so a profile is picked from the Saved profiles list with each clip's Color switch in
  // view; the players draw through it.  It opens on Files the first time: the profile
  // that column attaches.  A name under Preview colors opens the bar on that profile.
  const colorNs = useNs("color");
  const cmp = s.compare || {};
  const cmpOpen = !!cmp.open;
  const byRel = useMemo(() => new Map(allRows.map((r) => [r.rel, r])), [s.rows]);
  const [cmpActive, setCmpActive] = useState(null);
  const cmpTiles = cmp.tiles || [];
  const activeTile = cmpTiles.find((t) => t.id === cmpActive) || cmpTiles[0] || null;
  const [colors, setColorsState] = useState(() => barOpenAtStart("video"));
  const setColors = (v) => { setColorsState(v); rememberBarOpen(v, "video"); };
  const openColors = async (mode) => { await call("color.set_mode", mode); setColors(true); };
  // the first highlighted row in list order (Tk: tree.selection()[0])
  const firstOf = (set) => { const f = rows.find((x) => set.has(x.rel)); return f ? f.rel : null; };
  const firstSel = useMemo(() => firstOf(sel), [rows, sel]);
  // PAD-368: the clip clicked, whose own profile the Color profiles bar shows (PAD-440: in
  // Compare, the clip clicked there)
  const selRow = cmpOpen ? (activeTile ? byRel.get(activeTile.rel) : null)
    : firstSel ? rows.find((x) => x.rel === firstSel) : null;
  // PAD-462 (DragonRR): several rows selected: the bar is on every one of them that is not
  // locked (the first of those named), and a change gives them all the profile, attached
  const selOpen = useMemo(() => (cmpOpen || sel.size < 2 ? []
    : rows.filter((x) => sel.has(x.rel) && x.col != null)), [rows, sel, cmpOpen]);
  const barRow = selRow && selRow.col != null ? selRow : selOpen[0] || null;
  const colorFile = barRow
    ? { kind: "videos", rel: barRow.rel, label: barRow.name, on: !!barRow.col, attach: { ns: "video" },
        more: selOpen.filter((x) => x.rel !== barRow.rel).map((x) => x.rel) } : null;
  // Simon (2026-11-19): "X Assets selected" in the Colors bar - the rows selected, and the locked ones among them
  const picked = cmpOpen ? null : { n: sel.size,
    locked: rows.filter((x) => sel.has(x.rel) && x.col == null).length };

  const loadRow = (rel, delay = 200) => {
    clearTimeout(selectJob.current);
    if (!rel) return;
    selectJob.current = setTimeout(() => call("video.select", rel, playingSide()), delay);
  };
  // Python (re)selects rows: after a scan, a pick, a clear.  As Tk's
  // selection_set did (through <<TreeviewSelect>>), the first of them is
  // the row the panes show.
  useEffect(() => {
    const r = (s.select && s.select.rels) || [];
    if (!s.select || !s.select.seq) return;
    const next = new Set(r);
    setSel(next);
    const first = firstOf(next);
    anchor.current = first || r[0] || null;
    if (first) loadRow(first);
  }, [s.select && s.select.seq]);
  useEffect(() => () => { clearTimeout(selectJob.current); pauseAll(); stopSound(); }, []);
  // PAD-2618: a box over the list that an undo moved (the rows are the Table's)
  useBoxMark(s.undo_mark, ".vid-page .vid-box-");

  const onSelect = (r, i, e) => {
    if (!r) return;
    const rel = r.rel;
    let next = null;
    if (e && (e.ctrlKey || e.metaKey)) {
      next = new Set(sel);
      if (next.has(rel)) next.delete(rel); else next.add(rel);
      anchor.current = rel;
    } else if (e && e.shiftKey && anchor.current) {
      const a = rows.findIndex((x) => x.rel === anchor.current);
      const b = rows.findIndex((x) => x.rel === rel);
      if (a >= 0 && b >= 0) {
        const [lo, hi] = a < b ? [a, b] : [b, a];
        next = new Set(rows.slice(lo, hi + 1).map((x) => x.rel));
      }
    }
    if (!next) { next = new Set([rel]); anchor.current = rel; }
    setSel(next);
    // every selection change previews the first selected row (Tk's 250 ms
    // job); the row already on show is left playing
    loadRow(firstOf(next));
  };
  // Python loads the row into the panes before the picker opens.  The file flies to its row, and the row is swept
  // once it is set (PAD-2297)
  const landing = useLanding();
  // PAD-2345: the clip under the pointer, wherever on its row that is
  const scrubRef = useClipScrub("video", LookFilter, [s.rows, s.view, s.look, s.sharp]);
  const choose = (rel) => { clearTimeout(selectJob.current); pauseAll(); landing.land(rel, call("video.choose", rel)); };
  // PAD-2344: a stretch of a clip, and a piece of its picture
  const cutClip = (rel) => { clearTimeout(selectJob.current); pauseAll(); call("video.clipcut_open", rel); };
  // What was kept there, a recording or a part of a clip, flies to its row once the window is gone (PAD-2727). One from the
  // cutting room has no picture to fly: its row is swept.
  useEvent("clip_kept", ({ rel }) => {
    const k = takeKept(rel);
    if (k) holdPicture(k.rect, k.copy);
    landing.land(rel, true);
  });
  // PAD-2667: parts of films, clips and pictures joined into one
  const cuttingRoom = (rel) => { clearTimeout(selectJob.current); pauseAll(); call("video.room_open", rel, proxyFormat()); };
  // PAD-2602: a clip filmed with a webcam, or recorded from the screen
  const record = (rel) => { clearTimeout(selectJob.current); pauseAll(); call("video.record_open", rel); };
  // PAD-2551: a moving clip from one picture
  const makeClip = (rel) => { clearTimeout(selectJob.current); pauseAll(); landing.land(rel, call("video.mc_open", rel)); };
  const bringToLife = (rel) => { clearTimeout(selectJob.current); pauseAll(); landing.land(rel, call("video.still_open", rel)); };
  const cutOut = (rel) => { clearTimeout(selectJob.current); pauseAll(); call("video.cutout_open", rel); };
  // PAD-838: a video file dropped on a row from the desktop is its replacement
  const dropOn = (rel) => {
    setSel(new Set([rel])); anchor.current = rel;
    choose(rel);
  };
  const clipFinished = (side, path) => call("video.clip_finished", side, path);
  const playRow = (rel, side = "orig") => {
    setSel(new Set([rel])); anchor.current = rel;
    clearTimeout(selectJob.current);
    call("video.play", rel, side);
  };
  // the row the panes' buttons act on: the highlighted one, as Tk's did
  const currentRel = firstSel || pv.rel || null;
  useEffect(() => { stopSound(); }, [currentRel]);
  // PAD-440: the selected rows, in list order, side by side; the Colors bar opens beside them
  const openCompare = async (rels) => {
    clearTimeout(selectJob.current);
    pauseAll();
    const n = await call("video.compare_open", rels);
    if (!n) return;
    setCmpActive(null);
    if (look.offered && colorNs.has_project && !colors) setColors(true);
  };
  const compareRels = () => {
    const picked = rows.filter((x) => sel.has(x.rel)).map((x) => x.rel);
    return picked.length ? picked : currentRel ? [currentRel] : [];
  };

  const onContext = async (r, i, e) => {
    let rels;
    if (sel.has(r.rel) && sel.size >= 2) rels = rows.filter((x) => sel.has(x.rel)).map((x) => x.rel);
    else {
      // Tk _right_click_selection: outside a multi-row selection the click
      // selects just that row, and the panes follow it
      setSel(new Set([r.rel])); anchor.current = r.rel; rels = [r.rel];
      loadRow(r.rel);
    }
    const at = { x: e.clientX, y: e.clientY };
    const info = await call("video.row_menu", rels);
    if (!info) return;
    const marked = (ids) => markMenu("video", ids, ids.map((k) => (allRows.find((q) => q.rel === k) || {}).mk));
    if (info.multi) {
      openMenu(at, [
        { label: `${info.rows} slot${info.rows === 1 ? "" : "s"} selected`, disabled: true },
        { sep: true },
        { label: `Compare ${Math.min(info.rows, cmp.max || 4)} clips side by side`, onClick: () => openCompare(rels) },
        { sep: true },
        info.targets
          ? { label: `Clear ${info.targets} replacement${info.targets === 1 ? "" : "s"} in this selection`, onClick: () => call("video.clear", rels) }
          : { label: "No replacements in this selection", disabled: true },
        info.sharp && { label: info.sharp.label, onClick: () => call("video.set_sharpen", rels, info.sharp.on) },
        info.ff && { label: info.ff.label, title: FULL_TIP, onClick: () => call("video.set_full_clips", rels, info.ff.on) },
        info.csave && { sep: true },
        info.csave && { label: info.csave, title: T.csave, onClick: () => call("video.colour_save", rels) },
        { sep: true }, marked(rels),
      ]);
      return;
    }
    const rel = info.rel;
    openMenu(at, [
      { label: "▶  Play original", onClick: () => playRow(rel, "orig") },
      { label: "Choose replacement…", guide: "menu-choose", onClick: () => choose(rel) },
      info.cut && { label: "Use part of a clip…", onClick: () => cutClip(rel) },
      info.cut && { label: "Cutting room…", title: ROOM_TIP, onClick: () => cuttingRoom(rel) },
      info.cut && { label: "Record a clip…", title: RECORD_TIP, onClick: () => record(rel) },
      info.still && { label: "Bring a picture to life…", title: STILL_TIP, onClick: () => bringToLife(rel) },
      info.make && { label: "Make a clip…", title: CLIP_TIP, onClick: () => makeClip(rel) },
      info.cutout && { label: "Cut out the subject…", title: CUTOUT_CLIP_TIP, onClick: () => cutOut(rel) },
      info.has_pick && { label: "▶  Play replacement", onClick: () => playRow(rel, "rep") },
      { label: "Compare side by side", onClick: () => openCompare([rel]) },
      info.see && { label: info.see.label, title: info.see.tip, onClick: () => call("video.see_game", rel) },
      info.sharp && { label: info.sharp.label, onClick: () => call("video.set_sharpen", [rel], info.sharp.on) },
      info.ff && { label: info.ff.label, title: FULL_TIP, onClick: () => call("video.set_full_clips", [rel], info.ff.on) },
      info.can_clear && { sep: true },
      info.can_clear && { label: "Clear replacement", onClick: () => call("video.clear", [rel]) },
      info.stern && info.scenes && { sep: true },
      info.stern && info.scenes && { label: "Show scene contents…", onClick: () => call("video.scene_contents", rel) },
      info.back && { sep: true },
      info.back && { label: info.back_label || `Use the same clip as ${info.back} again…`, onClick: () => call("video.shared_again", rel) },
      { sep: true },
      { label: "This clip's conversion", submenu: [
        { label: `Follow the box below (${info.follow})`, checked: info.asis === "box", onClick: () => call("video.set_asis", rel, null) },
        { label: "Always use my file as-is", checked: info.asis === "asis", onClick: () => call("video.set_asis", rel, true) },
        { label: "Always convert this clip", checked: info.asis === "convert", onClick: () => call("video.set_asis", rel, false) },
      ] },
      info.color && { label: "This clip's colors", submenu: [
        { label: `Follow the Color profile tab's box (${info.color_follow})`, checked: info.color === "box", onClick: () => call("video.set_color", rel, null) },
        { label: "Attach the color profile", checked: info.color === "on", onClick: () => call("video.set_color", rel, true) },
        { label: "No color profile attached", checked: info.color === "off", onClick: () => call("video.set_color", rel, false) },
      ] },
      // PAD-446: more clips for this slot, one of them played at random each time
      info.variants && { label: info.variants.n ? `Random clips (${info.variants.n + 1} in turn)` : "Random clips", submenu: info.variants.why
        ? [{ label: "Why not this clip?", onClick: () => call("video.variants_why", rel) },
           ...info.variants.files.map((f) => ({ label: `Take off ${f.name}`, onClick: () => call("video.remove_variant", rel, f.i) })),
           ...showClips(rel, info.variants.files)]
        : [
          { label: info.variants.n ? "Add more clips to play at random…" : "Add clips to play at random…",
            disabled: info.variants.n >= info.variants.max, onClick: () => call("video.add_variants", rel) },
          ...(info.variants.n ? [{ sep: true }] : []),
          ...info.variants.files.map((f) => ({ label: `Take off ${f.name}`, onClick: () => call("video.remove_variant", rel, f.i) })),
          ...(info.variants.n > 1 ? [{ label: "Take them all off", onClick: () => call("video.clear_variants", rel) }] : []),
          ...showClips(rel, info.variants.files),
        ] },
      { label: "This clip's length", submenu: [
        { label: `Follow the Trim / pad box (${info.length_follow})`, checked: info.length === "box", onClick: () => call("video.set_length", rel, null) },
        { label: "Match the stock clip", checked: info.length === "stock", onClick: () => call("video.set_length", rel, "stock") },
        { label: "Loop my file to the stock clip's length", checked: info.length === "loop", onClick: () => call("video.set_length", rel, "loop") },
        { label: "Speed my file to the stock clip's length", checked: info.length === "stretch", onClick: () => call("video.set_length", rel, "stretch") },
        { label: "Keep my file's full length", checked: info.length === "full", onClick: () => call("video.set_length", rel, "full") },
        { label: info.length === "custom" ? `Set a length… (${info.length_secs} s)` : "Set a length…", checked: info.length === "custom", onClick: () => call("video.set_length", rel, "custom") },
      ] },
      { sep: true },
      { label: "What this slot needs…", onClick: async () => { const d = await call("video.target_spec", rel); if (d) setSpec(d); } },
      info.csave && { label: info.csave, title: T.csave, onClick: () => call("video.colour_save", [rel]) },
      { label: "Open in default app", onClick: () => call("video.open_default", rel, "orig") },
      info.open_rep && { label: "Open replacement in default app", onClick: () => call("video.open_default", rel, "rep") },
      { label: info.reveal, onClick: () => call("video.reveal", rel) },
      info.show_rep && { label: info.show_rep, onClick: () => call("video.reveal_pick", rel) },
      (info.show_rep || (info.variants && info.variants.n > 0)) && { label: "File locations…", onClick: () => openDialog("project_files", { slot: rel }) },
      info.partition && { label: "Find in Partition Explorer", onClick: () => call("video.find_in_partition", rel) },
      { sep: true }, marked([rel]),
    ]);
  };

  // ---- column widths: the dragged ones are kept (settings.json), the
  // others fit their content (MainWindow._persist_tree_columns +
  // _autosize_tree_columns)
  const savedKey = JSON.stringify(s.widths || {});
  const [tuned, setTuned] = useState(() => ({ ...(s.widths || {}) }));
  useEffect(() => { setTuned({ ...(s.widths || {}) }); }, [savedKey]);
  const [fontTick, setFontTick] = useState(0);
  useEffect(() => {
    const fs = document.fonts;
    if (!fs) return undefined;
    const again = () => { textCache.clear(); rowFits = new WeakMap(); setFontTick((n) => n + 1); };
    if (fs.ready) fs.ready.then(again);
    if (fs.addEventListener) fs.addEventListener("loadingdone", again);
    return () => { if (fs.removeEventListener) fs.removeEventListener("loadingdone", again); };
  }, []);
  const fit = useMemo(() => fitColumns(allRows), [s.rows, fontTick]);
  // Simon (2026-11-21): "In videos lets reduce the default filename/path width to perhaps a third of what it currently
  // is ... User can always re-adjust if they want"
  const width = (k) => (FLEX.includes(k) ? `minmax(${COL_MIN[k]}px,${k === "rel" ? fit[k] / 3 : fit[k]}fr)` : `${fit[k]}px`);
  // the last column never takes a drag; it only stretches once every
  // stretching column is one the user sized (Tk _pin_tree_columns)
  const convWidth = `${fit.conv}px`;              // the space left over now goes to the filler after it
  const colorCol = allRows.some((r) => r.col != null || r.col_lock);
  // PAD-444: Played in, once the card's program has been read and names a mode
  const md = s.modes || {};
  const modesCol = !!(md.ready && (md.list || []).length);
  // PAD-1232: Vs stock, once a clip has a replacement to compare
  const fitCol = allRows.some((r) => r.fit);
  // PAD-2440: Full frame, on a card whose game can show one clip whole
  const fullCol = allRows.some((r) => r.ff != null);
  // a dragged column's width, never under its minimum
  const onResize = (out) => {
    const w = {};
    for (const k in out) w[k] = Math.max(COL_MIN[k] || 36, out[k]);
    setTuned((t) => ({ ...t, ...w }));
    call("video.save_widths", w);
  };

  const columns = [
    { key: "play", label: "", width: "30px", cls: "playc",
      render: (r) => html`<button type="button" class="btn sm ghost vid-rowplay" aria-label=${"Play " + r.rel}
        onClick=${(e) => { e.stopPropagation(); playRow(r.rel, "orig"); }}><${Icon} name="play" /></button>` },
    { key: "rel", label: "Original Video", width: width("rel"), sort: "#0",
      render: (r) => html`<span class=${cx("vid-name", (r.follow || r.copy) && "vid-pairrow")} ...${tip({ head: r.rel, lines: [profileLine(r, colorNs)] })}>${r.follow || r.copy
        ? html`<span class="vid-pairmark" aria-hidden="true">↳</span>` : null}${r.dir
        ? html`<span class="mono muted">${r.dir}</span>` : null}${r.name}</span>` },
    // Simon (2026-11-21): Origin after the name, Replacement after the original (the Images tab's order)
    { key: "org", label: "Origin", width: width("org"), sort: "org", title: ORG_TIP,
      render: (r) => (!r.og ? html`<span class="muted">—</span>`
        : html`<span class=${r.og === "Custom" ? "vid-org-custom" : "dim"} ...${tip(ORG_TIP)}>${r.og}</span>`) },
    ...(showMarks(s) ? [{ key: "mark", label: "Mark", width: width("mark"), sort: "mark", title: MARK_TIP,
      render: (r) => html`<${MarkCell} mk=${r.mk} />` }] : []),
    // PAD-1115: a clip a game screen shows for a fixed time: that time, amber when the clip freezes or is cut
    { key: "len", label: "Length", width: width("len"), num: true, sort: "len",
      render: (r) => (r.scr
        ? html`<span class="vid-lencell">${r.len}<span class=${cx("vid-scr", r.scr_cls)} aria-label=${r.scr_head}
            ...${tip({ head: r.scr_head, lines: r.scr_tip || [] })}><${Icon} name="clock" />${r.scr}</span></span>`
        : r.len) },
    { key: "res", label: "Original", width: width("res"), sort: "res", title: RES_TIPS.res,
      render: (r) => html`<span ...${tip(RES_TIPS.res)}>${r.ro || r.res}</span>` },
    // PAD-369 (DragonRR): the chosen file's name tells its color profile too
    // Simon (2026-11-21): Replacement "AT MOST the same size as the filename column", the space left at the end
    { key: "rep", label: "Replacement", sort: "rep",
      width: tuned.rel ? `minmax(${COL_MIN.rep}px,${Math.max(COL_MIN.rep, tuned.rel)}px)`
        : `minmax(${COL_MIN.rep}px,${Math.min(fit.rep, fit.rel / 3)}fr)`,
      render: (r) => html`<span class="vid-repcell"><button type="button" class=${cx("vid-rep", r.rep_cls || "muted")}
        ...${tip(r.rep_tip ? r.rep_tip : r.rep_cls && profileLine(r, colorNs) ? { head: r.rep, lines: [profileLine(r, colorNs)] } : r.rep)}
        onClick=${(e) => { e.stopPropagation(); setSel(new Set([r.rel])); anchor.current = r.rel; choose(r.rel); }}>${r.rep}</button>${r.var
        ? html`<span class="vid-var" aria-label=${`${r.var} more clips play at random`} ...${tip({ head: "Random clips", lines: [r.var_tip, ...(r.var_paths || [])] })}><${Icon} name="shuffle" />+${r.var}</span>`
        : null}</span>` },
    { key: "imp", label: "Imported", width: width("imp"), sort: "imp", title: RES_TIPS.imp,
      render: (r) => (r.ri ? html`<span ...${tip(RES_TIPS.imp)}>${r.ri}</span>` : "") },
    { key: "cur", label: "Current", width: width("cur"), sort: "cur", title: RES_TIPS.cur,
      render: (r) => (r.rc ? html`<span class=${cx("dim", r.rcu && "vid-res-unknown")} ...${tip(r.rcu
        ? { head: RES_TIPS.cur, lines: ["PAD can't measure how big this machine plays this slot."] }
        : RES_TIPS.cur)}>${r.rc}</span>` : "") },
    { key: "wri", label: "Written", width: width("wri"), sort: "wri", title: RES_TIPS.wri,
      render: (r) => (r.rw ? html`<span class=${cx(r.rd && "vid-res-down")} ...${tip(r.rd
        ? { head: RES_TIPS.wri, lines: [{ text: "Smaller than you imported it: the screen never shows more, or the machine can't play more.", tone: "accent" }] }
        : RES_TIPS.wri)}>${r.rw}</span>` : "") },
    { key: "fmt", label: "Format", width: width("fmt"), sort: "fmt", titleOf: (r) => (r.w ? undefined : r.fmt),
      render: (r) => html`<span class=${r.fmt_bad ? "err-ink" : "dim"} ...${r.w ? tip(WAITING_TIP) : null}>${r.fmt}</span>` },
    { key: "aud", label: "Audio", width: width("aud"), sort: "aud", render: (r) => html`<span class="dim">${r.aud}</span>` },
    { key: "keep", label: "Keep original size", width: width("keep"), cls: "vid-keepcell", title: KEEP_TIP,
      // Simon (2026-12-27): there with no clip picked too, greyed
      render: (r) => (!r.kr && r.k != null
        ? html`<input type="checkbox" class="vid-keep" disabled checked=${!!r.k} aria-label="Keep original size: choose a replacement clip first"
            ...${tip({ head: KEEP_TIP, lines: ["Choose a replacement clip first."] })} />`
        : r.k == null
          ? html`<input type="checkbox" class="vid-keep" disabled aria-label="Keep original size: not available for this clip"
              ...${tip({ head: "Keep original size", lines: [{ text: "Not available: " + (r.k_why || "this slot can't change size") + ".", tone: "warn" }] })} />`
          : html`<input type="checkbox" class="vid-keep" checked=${!!r.k} aria-label="Keep original size: keep your clip's own size"
              ...${tip(r.kb ? { head: KEEP_TIP, lines: ["This clip goes on at its best size."] } : r.k_risk ? { head: KEEP_TIP, lines: [{ text: r.k_risk, tone: "warn" }] } : KEEP_TIP)}
              onClick=${(e) => { e.stopPropagation(); e.preventDefault(); if (e.detail > 1) return; call("video.set_keep", r.rel, !r.k); }} />`) },
    fullCol && { key: "full", label: "Full frame", width: width("full"), cls: "vid-keepcell", title: FULL_TIP,
      render: (r) => (r.ff == null ? "" : html`<input type="checkbox" class="vid-keep" checked=${!!r.ff} disabled=${r.ff_all || running}
        aria-label="Full frame: show the whole picture of this clip" ...${tip(r.ff_all ? { head: FULL_TIP, lines: ["Full frame for all clips is on."] } : FULL_TIP)}
        onClick=${(e) => { e.stopPropagation(); e.preventDefault(); if (e.detail > 1) return; call("video.set_full_clips", [r.rel], !r.ff); }} />`) },
    fitCol && { key: "fit", label: "Vs stock", width: width("fit"), num: true, sort: "fit", title: FIT_TIP,
      render: (r) => (r.fit
        ? html`<span class=${cx("vid-fit", r.fit_cls === "on" ? "acc-ink" : "dim")}
            ...${tip(r.fit_tip || r.fit)}>${r.fit}</span>`
        : "") },
    modesCol && { key: "modes", label: "Played in", width: width("modes"), sort: "modes", title: T.modes,
      render: (r) => (r.unplayed
        ? html`<span class="vid-modes-cell unplayed" ...${tip({ head: "Not played", lines: [
            "Nothing in the game's program asks for this clip, so the machine never shows it."] })}>${modesText(r)}</span>`
        : (r.modes || []).length || r.other
          ? html`<span class=${cx("vid-modes-cell", r.pair && "pair", r.other && "other")} ...${tip(r.follow
            ? { head: r.modes[0], lines: ["Plays the same clip as " + r.follow + " until you choose a replacement in this row."] }
            : r.copy ? { head: r.modes[0], lines: ["Plays a clip of its own: a new clip on the card after the next image build."] }
            : r.pair ? { head: r.modes[0], lines: ["Another mode plays this clip too: it has its own row below."] }
            : modesText(r))}>${modesText(r)}</span>`
          : "") },
    // PAD-827: what the emulator saw (beside Played in, on the cards that column is read for)
    modesCol && { key: "seen", label: "When it plays", width: width("seen"), sort: "seen", title: T.seen,
      render: (r) => (r.seen
        ? html`<span class="vid-seen-cell" ...${tip({ head: r.seen_head || "When it plays", lines: r.seen_tip || [] })}>${r.seen}</span>`
        : "") },
    // PAD-1279: TEST puts the clip on the test card
    s.test_on && testCol({ ns: "video", tags: s.test_tags, full: s.test_full, keyOf: (r) => (r.rel ? r.rel : null) }),
    colorCol && { key: "col", label: "Color", width: width("col"), cls: "vid-colorcell", title: COLOR_TIP,
      render: (r) => (r.col_lock
        ? html`<span class="vid-color locked" aria-label="The game's own clip: no color profile can be attached" ...${tip(colorTip(r, colorNs))}><${Icon} name="lock" /></span>`
        : r.col == null ? "" : html`<button type="button" class=${cx("vid-color", r.col ? "on" : "off", r.col_own && "own")}
        aria-label=${r.col_stock ? "Correct the game's own clip's colors for the machine" : "Correct this clip's colors for the machine"} aria-pressed=${r.col ? "true" : "false"} ...${tip(colorTip(r, colorNs))}
        onClick=${(e) => { e.stopPropagation(); if (e.detail > 1) { e.preventDefault(); return; } call("video.set_color", r.rel, !r.col); }}>
        <${Icon} name="palette" /></button>`) },
    { key: "conv", label: "Convert", width: convWidth, sort: "conv", titleOf: (r) => r.conv,
      render: (r) => html`<span class=${r.conv_cls === "bad" ? "err-ink" : r.conv_cls === "stray" ? "warn-ink" : ""}>${r.conv}</span>` },
    { key: "_fill", label: "", width: `minmax(0,${fit.rel / 3}fr)`, render: () => "" },
  ].filter(Boolean);
  const selected = sel.size === 1 ? [...sel][0] : sel;
  const emptyNode = s.scanning
    ? skelRows(s.empty || "Scanning for video files…")
    : s.empty ? html`<${Empty} icon="film">${s.empty}<//>` : null;

  // The table gives up height when the WRONG FORMAT callout (or anything
  // else) takes some: a selected row that was in view stays in view.
  const keepRel = useRef(null);
  keepRel.current = firstSel;
  const rowsRef = useRef(rows);
  rowsRef.current = rows;
  useEffect(() => {
    const el = cardRef.current && cardRef.current.querySelector(".vid-tbl .scroller");
    if (!el || typeof ResizeObserver === "undefined") return undefined;
    let prevH = el.clientHeight;
    const ro = new ResizeObserver(() => {
      const h = el.clientHeight, oldH = prevH;
      prevH = h;
      if (h >= oldH || !keepRel.current) return;
      const idx = rowsRef.current.findIndex((x) => x.rel === keepRel.current);
      if (idx < 0) return;
      const head = el.querySelector(".th");
      const hh = head ? head.offsetHeight : 0;
      const y = idx * ROW_H, st = el.scrollTop;
      const wasIn = y >= st && hh + y + ROW_H <= st + oldH + 1;
      if (wasIn && hh + y + ROW_H > st + h) el.scrollTop = hh + y + ROW_H - h;
    });
    ro.observe(el);
    return () => ro.disconnect();
  }, [cmpOpen]);

  // PAD-2180: the clip's info notes fold into one bar so the players get the room; remembered between sessions
  const [notesOpen, setNotesOpen] = useState(() => { try { return localStorage.getItem(NOTES_KEY) !== "0"; } catch (e) { return true; } });
  const infoCount = (pv.note && noteFolds(pv.note) ? 1 : 0) + (pv.modes && pv.modes.rel === currentRel ? 1 : 0)
    + (pv.sounds && pv.sounds.rel === currentRel ? 1 : 0) + (pv.seen && pv.seen.rel === currentRel ? 1 : 0);
  const flipNotes = () => setNotesOpen((o) => { try { localStorage.setItem(NOTES_KEY, o ? "0" : "1"); } catch (e) { /* private mode */ } return !o; });

  // PAD-369: the replacement's name over its player tells its color profile too
  const curRow = currentRel ? rows.find((x) => x.rel === currentRel) : null;
  const repLine = curRow ? profileLine(curRow, colorNs) : null;
  // PAD-454: a game's own clip turned to Original on this player says so
  const repView = look.offered && rep.path ? (look.views || {}).rep : null;
  const repTitle = repView && repView.stock && repView.view === "plain" ? repView.plain : rep.title;
  const repHead = html`<div class="row vid-panehead">
    <span class="eyebrow">${repTitle || "Replacement"}</span>
    ${rep.path ? html`<span class="mono small nw ellip acc-ink" ...${tip(repLine
      ? { head: rep.path, lines: [repLine] } : rep.path)}>— ${rep.label}</span>` : null}
    <span class="grow"></span>
    <${Button} drop size="sm" guide="video-choose" onClick=${() => currentRel && choose(currentRel)} disabled=${!currentRel}>Choose…<//>
    ${pv.cut !== false ? html`<${Button} size="sm" title=${T.part} onClick=${() => currentRel && cutClip(currentRel)} disabled=${!currentRel}>Use part…<//>` : null}
    ${pv.cut !== false ? html`<${Button} size="sm" title=${ROOM_TIP} onClick=${() => currentRel && cuttingRoom(currentRel)} disabled=${!currentRel}>Cutting room…<//>` : null}
    ${pv.cut !== false ? html`<${Button} size="sm" title=${RECORD_TIP} onClick=${() => currentRel && record(currentRel)} disabled=${!currentRel}>Record…<//>` : null}
    ${pv.still && pv.still_made ? html`<${Button} size="sm" title=${STILL_AGAIN_TIP} onClick=${() => currentRel && bringToLife(currentRel)} disabled=${!currentRel}>Change the move…<//>` : null}
    ${pv.cutout ? html`<${Button} size="sm" icon="scissors" title=${CUTOUT_CLIP_TIP} onClick=${() => currentRel && cutOut(currentRel)} disabled=${!currentRel}>Cut out…<//>` : null}
    ${pv.can_clear ? html`<${Button} size="sm" kind="ghost" title="Takes the replacement out of this slot." onClick=${() => call("video.clear", [pv.rel])}>Clear<//>` : null}
  </div>`;
  const sharp = s.sharp && s.sharp.rel === currentRel ? s.sharp : null;      // PAD-2290
  const sharpCompare = sharpCmp && !(wipeOn && orig.path && rep.path);
  const origHead = html`<div class="row vid-panehead">
    <span class="eyebrow">${orig.title || "Original"}</span>
    ${orig.path ? html`<span class="mono small muted nw ellip" title=${orig.path}>— ${orig.label}</span>` : null}
    <span class="grow"></span>
    ${currentRel ? html`<${WipeSwitch} on=${wipeOn} onChange=${setWipeOn} why=${orig.path && rep.path ? "" : T.noWipe}
      wipeTip=${T.wipe} />` : null}
  </div>`;
  // ▶ on an empty pane: load the highlighted row and play that pane
  const emptyPlay = (side) => { if (currentRel) call("video.activate_pane", currentRel, side); };

  const withBar = (page) => html`<div class="cpd-shell">${page}${colorNs.has_project ? html`<${ColorBar} host="video" startMode="assets"
    open=${colors} setOpen=${setColors} file=${colorFile} picked=${picked} />` : null}</div>`;
  if (cmpOpen) {
    return withBar(html`<${CompareView} cmp=${cmp} byRel=${byRel} cs=${colorNs} look=${look}
      active=${activeTile ? activeTile.id : null} setActive=${setCmpActive} stopSeq=${s.stop_seq}
      onOpenColors=${colorNs.has_project ? openColors : undefined} colorOffered=${!!s.color_offered} colorStock=${!!s.color_stock} />`);
  }
  return withBar(html`<div class="page vid-page">
    <${PageHead} title="Video" sub=${html`${T.intro}<span class="vid-project small"><span class="lbl0">Project folder:</span>
        <button type="button" class=${cx("vid-link", !s.project && "none")} onClick=${() => call("video.open_project_folder")}
          ...${tip(T.project)}>${s.project_text}</button></span>`}>
      ${s.arrived ? html`<${Chip} title="Files from this Extract that are ready so far."><${Roll}>${s.arrived}<//><//>` : null}
      ${s.status && !(s.arrived && s.status.startsWith("0 of ")) ? html`<${Chip} kind="acc"><${Roll}>${s.status}<//><//>` : null}
      <${ThemeLooks} />
      ${s.csave ? html`<${Chip} kind="acc">${s.csave.text}<//>
        <${Button} kind="ghost" icon="x" onClick=${() => call("video.colour_save_cancel")}>Cancel save<//>` : null}
      <${UndoButtons} ns="video" s=${s} disabled=${running} none=${T.undoNone} noneRedo=${T.redoNone} cls="vid" />
      <${Button} icon=${s.scanning ? "x" : "refresh"} onClick=${() => call(s.scanning ? "video.cancel_scan" : "video.scan")}>${s.scanning ? "Cancel scan" : "Scan"}<//>
      <${Button} icon="compare" cls="vid-cmp-open" onClick=${() => openCompare(compareRels())} disabled=${!currentRel}
        title=${T.compare}>Compare<//>
      <${Button} drop icon="folder" onClick=${() => call("video.replace_from_folder")} disabled=${running} title=${T.folder}>Replace from folder…<//>
      ${s.film_drafts ? html`<${Button} icon="video" cls="vid-draft" disabled=${running} onClick=${() => call("video.draft_open", proxyFormat())} title=${DRAFT_TIP}>${
        s.film_draft && (s.film_draft.step === "work" || s.film_draft.step === "use") ? `Drafting: ${s.film_draft.pct}%` : "Draft from a movie…"}<//>` : null}
      ${s.best_supported ? html`<${Button} kind="ghost" icon="star" onClick=${() => call("video.best_open")} title=${(s.words || {}).best_btn_tip || T.best}>${(s.words || {}).best_tick === false ? "Find source files…" : "Best quality…"}<//>` : null}
      ${s.best_size ? html`<${Button} kind="ghost" icon="video" cls="vid-bestsize" disabled=${running} onClick=${() => call("video.best_sizes")} title=${T.bestSize}>Best size for every clip<//>` : null}
      <${Button} kind="ghost" icon="more" label="More"
        title=${"More: Export CSV, Export compare report, " + (s.color_offered ? "Save clips with their color profiles…, " : "") + "Clear replacements…, Save / load settings" + (s.var_share ? ", Save / load random clips" : "") + (s.quality_report ? ", " + ((s.words || {}).check_menu || "Check card…") : "")}
        onClick=${(e) => openMenu(e.currentTarget, [
          { label: "Export CSV", icon: "download", title: T.csv, onClick: () => call("video.export_csv") },
          s.full_frame ? { label: "Export zoom list (CSV)…", icon: "download", title: T.zooms, onClick: () => call("video.export_zooms") } : null,
          { label: "Export compare report (CSV)…", icon: "download", title: T.compareCsv, disabled: s.report_busy,
            onClick: () => call("video.export_compare") },
          s.color_offered ? { label: "Save clips with their color profiles…", icon: "download", title: T.csaveAll,
            onClick: () => call("video.colour_save") } : null,
          { label: "Clear replacements…", icon: "trash", title: T.clear, disabled: !s.can_clear || running,
            onClick: () => call("video.clear_all") },
          { sep: true },
          s.size_warnings_off ? { label: "Show the video size warnings again", icon: "warn", title: "Brings back the size pop-ups you told PAD not to show.",
            onClick: () => call("video.size_warnings_on") } : null,
          { label: "Save settings to a file…", icon: "download", title: "Which file replaces which slot, and this tab's ticks and options, in one small file to keep or to send. The clips themselves are not in it.",
            onClick: () => call("video.settings_save") },
          { label: "Load settings from a file…", icon: "upload", disabled: running,
            title: "Put the settings in a file saved here or by someone else onto the same slots of this card. A slot this card does not have is left out.",
            onClick: () => call("video.settings_load") },
          s.var_share ? { sep: true } : null,
          s.var_share ? { label: "Save the random clips to a file…", icon: "download",
            title: "Every clip's random clips, the clips themselves too, in one file to keep or to load into another project.",
            onClick: () => call("video.variants_save") } : null,
          s.var_share ? { label: "Load random clips from a file…", icon: "upload", disabled: running,
            title: "Give this project's clips the random clips in a file saved here or on another PC. A clip this card names otherwise is found by what it is.",
            onClick: () => call("video.variants_load") } : null,
          s.quality_report ? { sep: true } : null,
          s.quality_report ? { label: (s.words || {}).check_menu || "Check card…", icon: "check", title: (s.words || {}).check_tip || T.check,
            onClick: () => call("video.quality_open") } : null,
        ], { align: "right" })} />
    <//>
    ${s.ffmpeg_missing ? html`<${Note} kind="err">${T.ffmpeg}<//>` : null}
    <section class="card vid-card" ref=${cardRef}>
      <${PickBar} ns="video" s=${s} />
      <div class="toolbar">
        <${Field} ns="video" k="search" value=${s.search} placeholder="Search" cls="search"
          prefix=${html`<${Icon} name="search" />`} />
        <span class="vid-show" ...${tip(T.show)}><${Seg} value=${s.change_filter || "All"} options=${["All", "Changed", "Unchanged"]}
          onChange=${(v) => call("video.set_change_filter", v)} /></span>
        ${md.ready ? html`<${Check} checked=${!s.hide_unused} label="Show unused" title=${T.unused}
          onChange=${(v) => call("video.set_hide_unused", !v)} />` : null}
        <${ContentSearch} ns="video" content=${s.content} />
        ${modesCol ? html`<${Select} cls="vid-modefilter" sm value=${md.filter || ""} title=${T.modeFilter}
          options=${[{ value: "", label: "Every mode" }].concat((md.list || []).map((m) => ({ value: m.id, label: `${m.label} (${m.n})` })))}
          onChange=${(v) => call("video.set_mode_filter", v)} />`
          : md.busy ? html`<span class="small muted nw vid-modes-busy"><${Spinner} /> ${T.modesBusy}</span>`
          : md.why ? html`<span class="small muted nw vid-modes-why" ...${tip(md.why.tip)}>${md.why.line}</span>` : null}
        <${SetPicker} cls="vid-theme-pick" />
        <span class="sp"></span>
        <span class="vid-opts">
          <${Check} cls="small" ns="video" k="play_through" checked=${s.play_through} label="Play sequentially" title=${T.seq} />
          <${Check} checked=${s.no_conversion} label=${T.noconv} title=${T.noconvTip} cls="small vid-box-no_conversion"
            onChange=${(v) => call("video.set_no_conversion", v)} />
          ${s.own_offer ? html`<${Check} checked=${s.own_sound} label="Use my clips' own sound" title=${T.ownSound} cls="small vid-ownsound vid-box-own_sound" disabled=${running}
            onChange=${(v) => call("video.set_own_sound", v)} />` : null}
          ${s.keep_all ? html`<${Check} checked=${s.keep_all.on} label="Keep original size" cls="small vid-keepall" disabled=${!!s.keep_all.why || running}
            title=${s.keep_all.why ? { head: T.keepAll, lines: [{ text: s.keep_all.why, tone: "warn" }] } : T.keepAll}
            onChange=${async (v) => {                  // No to the warning: the tick goes back
              if (await call("video.set_keep_all", v) !== true) { const el = document.querySelector(".vid-keepall input"); if (el) el.checked = !v; }
            }} />` : null}
          <${Check} checked=${s.trim} label=${T.trim} title=${s.trim_tip} cls="small vid-box-trim" disabled=${!s.trim_enabled}
            onChange=${(v) => call("video.set_trim", v)} />
          ${s.best_supported && (s.words || {}).best_tick !== false ? html`<${Check} checked=${s.best_quality} label="Best quality" title=${s.best_tip} cls="small vid-box-best_quality"
            onChange=${(v) => call("video.set_best_quality", v)} />` : null}
          ${s.full_frame ? html`<${Check} checked=${s.full_frame.on} label="Full frame for all clips" title=${T.fullFrame} cls="small" disabled=${running}
            onChange=${(v) => call("video.set_full_frame", v)} />` : null}
          <${Check} checked=${s.gpu && s.gpu_ok !== false} label="Use graphics card" title=${s.gpu_tip} cls="small" disabled=${s.gpu_ok === false}
            onChange=${(v) => call("video.set_gpu", v)} />
        </span>
      </div>
      <${SetStrip} what="clips" />
      <div class="vid-tblwrap" ref=${scrubRef}>
        <${Table} cls="vid-tbl" agent="video" mark=${s.undo_mark} columns=${columns} rows=${rows} rowKey=${(r) => r.rel} rowHeight=${ROW_H}
          selected=${selected} onSelect=${onSelect} onActivate=${(r) => choose(r.rel)} onContext=${onContext}
          sort=${s.sort} onSort=${(k) => call("video.sort", k)}
          resizable keepOthers widths=${tuned} onResize=${onResize} style=${`--vid-minw:${rowMin(columns, tuned)}px`}
          rowClass=${(r) => cx(r.w && "row-waiting", r.rep_cls === "stray" && "vid-foreign")}
          onFileDrop=${(r) => dropOn(r.rel)} landing=${landing} waiting=${isWaiting}
          empty=${emptyNode} />
      </div>
      <div class="vid-preview">
        ${pv.note && !noteFolds(pv.note) ? html`<${Note} kind=${pv.note.kind}><b>${pv.note.text.replace(/^[⚠✗]\s*/, "")}</b><//>` : null}
        ${infoCount ? html`<button type="button" class=${cx("vid-notes-bar", !notesOpen && "folded")} aria-expanded=${notesOpen ? "true" : "false"}
          onClick=${flipNotes} ...${tip(notesOpen ? T.notesHide : T.notesShow)}><${Twist} open=${notesOpen} />
          <span>Clip notes</span>${notesOpen ? null : html`<span class="muted">${infoCount} hidden</span>`}</button>` : null}
        ${infoCount && notesOpen ? html`<div class="vid-notes">
        ${pv.note && noteFolds(pv.note) ? html`<${Note} kind=${pv.note.kind}><b>${pv.note.text.replace(/^[⚠✗]\s*/, "")}</b><//>` : null}
        ${pv.modes && pv.modes.rel === currentRel ? html`<div class="vid-modes">
          <${Note} kind="info" action=${pv.modes.back ? html`<${Button} size="sm" onClick=${() => call("video.shared_again", pv.modes.rel)}
            disabled=${running}>${pv.modes.back_label || `Use the same clip as ${pv.modes.back} again…`}<//>` : null}>${pv.modes.text}<//>
        </div>` : null}
        ${pv.sounds && pv.sounds.rel === currentRel && pv.sounds.inline ? html`<div class="vid-sounds inline">
          <${Note} kind="info"><div class="vid-song-row">
            <span class="vid-song-label" ...${tip(pv.sounds.head_tip)}>${pv.sounds.head}</span>
            <ul class="vid-sound-list inline">${(pv.sounds.items || []).map((it) => html`
              <${SoundItem} key=${it.rel || it.text} it=${it} />`)}</ul>
            ${pv.sounds.sync && (pv.sounds.items || []).length ? html`<${SongSync} key=${pv.sounds.items[0].path} it=${pv.sounds.items[0]} />` : null}
          </div><//>
        </div>` : pv.sounds && pv.sounds.rel === currentRel ? html`<div class="vid-sounds">
          <${Note} kind="info"><div>
            ${pv.sounds.head ? html`<span>${pv.sounds.head}</span>` : null}
            ${(pv.sounds.items || []).length ? html`<ul class="vid-sound-list">${pv.sounds.items.map((it) => html`
              <${SoundItem} key=${it.rel || it.text} it=${it} />`)}</ul>` : null}
            ${pv.sounds.more ? html`<div class="small muted">${pv.sounds.more}</div>` : null}
            ${pv.sounds.maybe_head ? html`<span>${pv.sounds.maybe_head}</span>` : null}
            ${(pv.sounds.maybe || []).length ? html`<ul class="vid-sound-list maybe">${pv.sounds.maybe.map((it) => html`
              <${SoundItem} key=${it.rel || it.text} it=${it} />`)}</ul>` : null}
            ${pv.sounds.maybe_more ? html`<div class="small muted">${pv.sounds.maybe_more}</div>` : null}
            ${pv.sounds.none ? html`<span>${pv.sounds.none}</span>` : null}
            ${pv.sounds.sync && (pv.sounds.items || []).length ? html`<${SongSync} key=${pv.sounds.items[0].path} it=${pv.sounds.items[0]} />` : null}
            ${pv.sounds.foot ? html`<div class="small muted">${pv.sounds.foot}</div>` : null}
            ${pv.sounds.own ? html`<${OwnSound} rel=${currentRel} own=${pv.sounds.own} running=${running} />` : null}</div><//>
        </div>` : null}
        ${pv.seen && pv.seen.rel === currentRel ? html`<div class="vid-seen">
          <${Note} kind="info"><div>
            ${pv.seen.head ? html`<span>${pv.seen.head}</span>
            <ul class="vid-sound-list">${pv.seen.lines.map((t) => html`<li key=${t}>${t}</li>`)}</ul>` : null}
            ${pv.seen.prog_head ? html`<span>${pv.seen.prog_head}</span>
            <ul class="vid-sound-list">${pv.seen.prog_lines.map((t) => html`<li key=${t}>${t}</li>`)}</ul>` : null}</div><//>
        </div>` : null}
        </div>` : null}
        <div class="lookbar-row">${look.offered ? html`<${LookRow} look=${look} ns="video" onOpen=${colorNs.has_project ? openColors : undefined} />` : null}
          <${UnlockBox} /></div>
        ${sharp ? html`<${SharpenRow} ns="video" s=${sharp} disabled=${running} compare=${sharpCompare}
          onCompare=${(v) => { if (v) setWipeOn(false); setSharpCmp(v); }} />` : null}
        <${Panes} orig=${orig} rep=${rep} wipeOn=${wipeOn} sharp=${sharp} pick=${pv.pick || null} compare=${sharpCompare} origHead=${origHead} repHead=${repHead} play=${s.play} stopSeq=${s.stop_seq}
          onEmptyPlay=${emptyPlay} look=${look} what=${currentRel || ""} onFinished=${s.play_through ? clipFinished : null} />
        <${SharpFilm} s=${sharp} seconds=${rep.facts ? rep.facts.dur : 0}
          style=${look && look.on && look.rep && look.rep.length ? "filter: url(#vid-look-rep)" : ""} />
      </div>
    </section>
    ${spec ? html`<${SpecDialog} spec=${spec} onClose=${() => setSpec(null)} />` : null}
    ${q.open ? html`<${QualityWindow} q=${q} w=${s.words || {}} />` : null}
    ${best.open ? html`<${BestWindow} b=${best} w=${s.words || {}} />` : null}
    ${s.cutout && s.cutout.open ? html`<${CutoutModal} c=${s.cutout} ns="video" />` : null}
    ${s.film_draft && s.film_draft.open ? html`<${FilmDraftModal} d=${s.film_draft} rows=${s.fd_rows} songs=${s.fd_songs} lines=${s.fd_lines} left=${s.fd_left} keep=${s.fd_keep || {}}
      files=${s.fd_files} strip=${s.fd_strip} proxyFormat=${proxyFormat} />` : null}
    ${s.still_clip ? html`<${StillClipModal} key=${`still ${s.still_clip.rel}`} v=${s.still_clip} />` : null}
    ${s.mkclip && s.mkclip.open ? html`<${MakeClip} d=${s.mkclip} proxyFormat=${proxyFormat} />` : null}
    ${s.record ? html`<${VideoRecordModal} key=${`record ${s.record.id}`} v=${s.record} />` : null}
    ${s.cut_room ? html`<${CuttingRoomModal} key=${`room ${s.cut_room.rel}`} v=${s.cut_room} plays=${enginePlays} proxyFormat=${proxyFormat} />` : null}
    ${s.clip_cut ? html`<${ClipCutModal} key=${s.clip_cut.rel} v=${s.clip_cut} plays=${enginePlays} proxyFormat=${proxyFormat} />` : null}
  </div>`);
}

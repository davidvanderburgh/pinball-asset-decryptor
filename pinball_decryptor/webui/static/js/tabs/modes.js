// Modes: make a game mode of your own, saved in the card project and put on the card by
// Write (item 127). The web port of the Tk ModesPanel in the audit's re-hang design:
// one list of both kinds (with the game's own modes as a group below them, each with a
// page of its numbers, the shots that count as its own and its rewrite in C), a five-page
// editor, a code mode's Code/Assets panes, every game mode's numbers in one dialog too,
// the video cutter, a pinned Try it footer, and the progress of reading a card's game
// build the first time the tab sees it. Everything that makes a mode is under New mode; the
// page head carries no buttons, and every tool sits on the page of the mode it changes.
//
// Python (tabs/modes.py) owns every decision; this page renders modes.* and edits the
// form through ui.set("modes", "f:<key>" | "shot:<name>" | "award:<name>", value).

import { html, useEffect, useRef, useState, Button, Field, Select, Check, Radio, Chip, Note, Empty,
         InfoBadge, Icon, Progress, tip, cx, Twist, call, setField, openMenu, mediaUrl, fmtClock, useEnter } from "../core/ui.js";
import { ListBones, ModeBones } from "../core/skeleton.js";
import { useNs } from "../core/store.js";
import { rowsOf, turnTo, useTurn } from "../core/agentmark.js";
import { StockDialog, FilmDialog, ClipDialog, PlayButton,
         HandicapLevelsDialog, RecordsDialog, ScreenLayoutDialog } from "./modes_dialogs.js";
import { NewModeWizard, KindTiles } from "./modes_new.js";
import { BlocksEditor, BlocksCode, ProgramBar, useFull, useModeProgram, keepFolds } from "./modes_blocks.js";
import { PlayfieldView } from "./modes_playfield.js";
import { RecordedGamesList } from "./recorded_games.js";   // PAD-1838: shared with the Video modes tab
import { LightShowsView } from "./modes_lightshows.js";
import { useShowNumber } from "./modes_shownum.js";   // PAD-1475 reopened
import { RuleCardsView, StoryView, ShotTableView, TimelineView, NodeGraphView } from "./modes_rules.js";
import { ScriptView, CodeView, CEditor } from "./modes_script.js";
import { BotButton } from "./modes_bot.js";   // PAD-2554
import { RulesSheetDialog } from "./modes_sheet.js";
import { NotesPage, NOTES_TIP } from "./modes_notes.js";   // PAD-2221
import { useModeOrder, projectScope } from "./modes_order.js";   // PAD-2263
import { useFolders, NewFolderButton } from "./modes_groups.js";   // PAD-2264
import { JjpModes, SpookyModes, PbModes, BofModes, ApModes, DpModes, S1Modes, CgModes, PgModes } from "./modes_jjp.js";   // PAD-1350: the tab on a JJP game; PAD-1417 Spooky

export const css = true;

// the Tk tab's tooltips, word for word
const T = {
  name: "What the mode is called. It is the title on its screen and clip unless you give those their own.",
  startShot: "The shot that starts the mode.",
  itsShot: "The mode starts when its shot is made that many times in one ball.",
  select: "Its shot opens Mode Select instead of starting it: a list of modes on the screen. The list holds every mode set this way whose shot was just made. The flippers move up and down the list, and Action or Start picks. The mode picked starts. If the player picks nothing in 10 seconds, the highlighted mode starts. On games with a scoop, the ball waits in the scoop while the player chooses.",
  selectTitle: "The heading at the top of Mode Select. CHOOSE A MODE by default. Modes that share a shot share one list, under the heading of the first of them.",
  startOr: "Another shot whose hits count toward starting the mode, together with its shot's: pick the three pop bumpers and 120 starts it on the 120th hit of any of them.",
  alsoShot: "Another shot the player has to make as well, that many times in the same ball, before the mode starts. The shots can be made in any order.",
  sequence: "The mode starts when the player makes these shots in this order, in one ball: a combo of your own. A shot of the sequence made out of turn sends the player back to the start (it counts as the first shot again if it is the first). Pick a shot in the next list to add one; up to 8.",
  seqReset: "On: every other shot of the game made out of turn sends the player back to the start too, so only the sequence, cleanly, starts the mode. Off: other shots do not matter, only the order of these.",
  afterMode: "The mode can only start once this other mode has run for the same player. Until then its shots do not count toward starting it. Only one of your modes runs at a time, so if this one is ready while the other still runs, the next start shot after it ends starts it.",
  startEvent: "Something the game itself does: a ball starting, a multiball starting, the skill shot being made. The mode starts the moment the game does it.",
  drain: "The mode ends when its time runs out, or sooner if the ball drains.",
  clock: "The mode keeps running into the next ball until its time runs out.",
  endEvent: "The mode ends when the game does this, when its time runs out, or when the ball drains, whichever comes first.",
  award: "Points for the first scoring shot. The second pays twice this, the third three times, and so on. The game's own scoring is used, so its playfield multiplier applies. Advanced can change this: Award ladder Fixed pays every shot once, and Points per shot gives a shot its own points.",
  raw: "Replace the color sweep with light commands of your own, in the game's own light language. Leave both empty to use the color above.",
  screenTitle: "The title on the panel. Empty uses the mode's name. Under it, the mode writes what each shot paid, and the total at the end.",
  clipTitle: "The title card's words, over the panel color with a sweep in the title color. Empty uses the mode's name.",
  cooldown: "0 = no wait. The wait runs from the moment the mode ends, and carries on through the end of a ball.",
  starts: "Counted for each player. Once a ball starts again on the player's next ball; once a game, and up to N times, start again in the next game.",
  // PAD-1401: several of my modes at once
  layer: "One at a time (the usual): while it runs no other mode of yours starts. Over them, as a layer: it starts while your other modes run and runs on top of them - a mode that is the whole game, the modes stacking on it, and a multiball or wizard over those. The top one's screen shows; an insert it lights stays its while one under it lights the same one.",
  layerPriority: "Which layer is on top when several run: the higher number is over the lower (0-255). At the same number the one that began last is on top. Every layer is over a mode that runs one at a time.",
  inside: "A mode it lives inside: it starts only while that one runs, and ends when that one ends. Any: it starts whenever its start is met, over whatever of yours runs.",
  layerPause: "While it runs, your modes under it stand still: their clocks stop and their shots pay nothing, and they carry on where they were when it ends.",
  layerShots: "While it runs, the shots made are its alone: your modes under it don't see them.",
  stack: "On: the mode starts whenever its shot is made, even during one of the game's own battles or multiballs. Off: it waits until the game's own battle or multiball ends, and the next start shot after that starts it.",
  gameModes: "Cannot start (the usual): while this mode runs it is the only thing going - the modes ticked below cannot start, and none of the game's features lights, locks, counts or awards unless you tick it under Keep counting. Switched off: this mode is the whole game - it starts with every game, lasts every ball and player, and the game's own scoring, calls, multiballs and ball saves are off underneath it. May start: the game's modes start as usual while this one runs, and its screen moves to the edges so their words stay readable. End this one: it starts only while none of the game's modes runs, and one of them starting ends it.",
  keepRule: "Ticked: this feature of the game's goes on counting its shots while this mode runs (its progress, its jackpots, its locks and the multiball it leads to). Not ticked: it sees none of them until this mode ends.",
  blockPick: "While this mode runs, the game does not start this one of its modes. A shot that would have started it does what it does when the mode is not lit.",
  multiball: "When the mode starts (or on the shot Balls come names), the game serves balls from the trough until this many are in play, through the game's own ball code, with a ball save of its own. The mode ends when one ball is left (and when its time runs out, if it has a clock). The shots that score are its jackpots; the game's own multiball screens and music stay off, so the mode's screen, clip, sounds and lights are what the player sees and hears.",
  balls: "How many balls are in play together, 2 to 6. A machine with fewer balls serves what it has.",
  ballSave: "For this many seconds after the balls are served, a drained ball is served back.",
  startSave: "When the mode starts, the game's own ball saver is on for this many seconds: a ball that drains in that time is served back, and the ball does not end. A multiball uses its own ball save instead.",
  coilWait: "The mode's seconds stand still while this holds, and its clock starts when it lets go. Hold the ball at a post as the mode starts (James Bond's right return up post when the mode starts at the Right ramp, as the game's own mini-wizards do) and the start clip plays with the ball held, then the ball is let go and the clock starts. Not when the mode starts as a challenge: that ball starts in the shooter lane, so it does not hold and the clock runs.",
  toys: "Moves this toy the way the game itself does: as the mode starts, or on every hit of a shot while it runs. When the mode ends, the ball drains or the game tilts, the game puts the toy back where it wants it.",
  coils: "Holds this mechanism the same way as the magnet: one command at the power the game itself uses for it, for this long (0.1 to 5 seconds; a post the game keeps up itself as long as the game's own longest hold there), then it is let go. As the mode starts, or on every hit of a shot while it runs. The same limits as the magnet: one hold at a time, 3 seconds between holds, at most 6 a minute, never while the game is using it, and let go when the mode or the ball ends or the game tilts.",
  online: "Online co-op (the Network tab): numbers this mode adds to the game's online counts, sent with each game's report to the campaign's server - a campaign that counts one of these names (like rescued) takes its regions as every machine's add up. Won is its end shot made, or its clock run out when it has none. A name is letters, digits and _ - . (no spaces). With online co-op off nothing is counted.",
  shaker: "Shakes the cabinet's shaker motor: as the mode starts, on every hit of a shot while it runs, or as it ends (that one runs out after the mode). A shake is one of the game's own (on Godzilla its jackpot shake, its multiball start...; on the other games the one it plays most of each length) or one of the mode's own at a strength the game itself shakes at (some games have one only), never longer than the game's own longest at that strength (shown beside the time). It goes the way the game shakes, so the operator's Shaker Motor setting always applies: switched off (or no shaker fitted), nothing shakes. The limits are the app's and cannot be changed: one shake at a time (a longer one takes over, a shorter one is skipped, as in the game), never over one of the game's own, the motor running at most 30 seconds a minute (the game's own shakes count too); it runs out when the mode ends and stops when the ball or the game ends.",
  shield: "While the mode runs, the shield targets face the player: the platform turns 1.5 seconds after the mode starts (once the ball that started it is clear of it) and turns back when the mode ends, the ball drains, or the game ends or tilts. The game's ball search swings the platform when no switch closes for a while; it is turned back after that. The limits are the app's and cannot be changed: never while one of the game's own modes or multiballs runs, 1.5 seconds between moves, at most 12 a minute. It stays turned only while the game's modes cannot start and its own shield feature does not keep counting: that feature turns the platform back about 2 seconds after every move. An operator who switched the shield motor off in the game's settings keeps it where it is.",
  battle: "The mode takes the place of one of the game's battles on its selection screen: when the player picks that battle (its ramps lit, then the scoop), this mode starts instead, once the screen has closed, and the game's own battle never runs. The game counts the mode as that battle: won when its end shot ends it (with no end shot, when its clock runs out) - Completed on the screen, the city won, the battle's audits - and lost any other way, when the next lit scoop plays the mode again, as the game does with a lost battle. One mode per battle. The screen keeps the battle's picture and name, and the battle's own callout is silent. King of the Monsters, the operator menu and the audits still name the old battle.",
  building: "Moves the building to one of the game's own floors (the ones the game itself uses; floor 3 is the furthest it ever goes), 1.5 seconds after the mode starts or on every hit of a shot while it runs, at the speed the operator set. When the mode ends, the ball drains, or the game ends or tilts, it goes back to the floor it was on, unless the game has moved it since. The limits are the app's and cannot be changed: never while the building is already moving or the game is using it, 3 seconds between moves, at most 6 a minute. It moves only while the game's modes cannot start and its own building locks do not keep counting. An operator who switched the building off in the game's settings keeps it where it is.",
  scoop: "While the mode runs, a ball that lands in the scoop stays there this long once the game is done with it (its own awards and screens always come first), then the game kicks it out the way it always does, at the kick power the operator set. Your mode never fires the scoop itself. 0.1 to 10 seconds; the ball goes at once when the mode ends or the game tilts.",
  magnet: "While the mode runs, every hit of the shot the magnet sits at (the one that starts the mode too) holds the ball on the magnet for this long, then lets it go. The magnet runs at the power the operator set for it in the game's settings. To keep the coil safe, the app always holds the same limits: 0.1 to 5 seconds a grab, one grab at a time, 3 seconds between grabs, at most 6 a minute, never while the game is using the magnet itself, and it lets go when the mode or the ball ends or the game tilts. A grab it refuses is skipped and the mode carries on.",
  addBall: "A shot that puts one more ball in play while the multiball runs, up to that many times. It still scores if it is also a scoring shot.",
  mbOn: "When the game serves the balls. On a shot (the Action button, say), the mode's clock is the time the player has to hit it: time up ends the mode with no multiball. Once the balls come, the clock stops and one ball left ends it. Light the shots that score lights that shot too.",
  wizard: "Make this mode the game's own mini-wizard: when it starts (on its shot, an event such as a film done, or shots in order), the player gets the game's mode itself, with its own shots, lights, screens, sounds and award. Lit (where the game lights that one for a start shot), it waits for the game's own start shot, as when the game lights one; started, it begins at once, or the moment none of the game's own modes is in its way, and if the ball ends first it is lit for the start shot where the game has one. On James Bond 007 it is the only one lit until it starts, so the game's own choosing cannot swap it for another, and the game no longer lights it by itself (its own way: a henchman, villain, Q Branch or gadget in all six films), so only this mode hands it out. On the other games the game's own rules still light and start it too. A mini-wizard the player has already played this game plays again.",
  gameShows: "One of the game's own playfield light shows as the mode starts, another as it ends, and one on each hit of a shot that scores: flashy ones suit a start, subdued ones an end, accents a hit (one on a hit plays in place of the shot's white flash). Or one a mode of the game's own plays, listed under that mode: only the ones the app has seen light the playfield on their own (many light just that mode's shots, and only while it runs); on a game not checked yet they are all listed and marked so. Or any of the game's shows by its own number (Another, by its number…, last in the list): the box beside it names the show where the app knows it and says whether it was seen lighting the playfield; one that stops the game cannot be picked. Each plays for its own few seconds, one at a time (a new one takes the place of one still playing). The one at the end is skipped when the mode ends because the ball drained: the game stops its own shows then.",
  lit: "While the mode runs, the insert in front of every shot that scores (and every shot with its own points) shows this color and pattern, over the game's own light shows; every other insert keeps doing what the game wants. They go back to the game the moment the mode ends. Blink and Pulse repeat about twice a second and every 1.6 s; Chase lights one of them at a time.",
  priority: "Kept for modes made before it changed: it no longer holds the game's displays back. A mode never makes the game's screens wait (holding one kept Godzilla's Magna-Grab magnet on until the machine was switched off), so the game's awards, starts and jackpots always come through, and the mode's screen is back when they end. 0 = none.",
  film: "Cut this mode's clip, its sound or its screen's picture from a video file of your own (a film, an episode, anything): pick the video, a start time and a length (up to 30 seconds), and whether to keep its letterbox or fill the frame. The mode keeps only the cut (clip.mp4, end.wav, art.png), never the video.",
  rising: "The Nth scoring shot pays N times its points: 1x, 2x, 3x...",
  fixed: "Every scoring shot pays its points once.",
  endShot: "A shot that ends the mode at once, before its clock: a sniper's mode. It pays first if it is a scoring shot. \"Any shot that does not score\" is every shot of the game but the ones that score (and, in a multiball, the shots that add a ball or bring the balls); the cabinet buttons never end it. \"These shots\" lets you tick the ones that end it.",
  endPick: "Any one of the ticked shots ends the mode at once. A ticked shot that also scores pays first.",
  secondClip: "A clip at the OTHER end from the one under Clip: at the end when that one plays at the start, and the other way round.",
  clip2Title: "The second title card's words. Empty uses the mode's name.",
  callouts: "One of the game's own callouts, by number, when that many seconds are left. Pick names the ones measured to play on this game; the countdown under Sound adds its own.",
  restore: "How long the mode's own screen (Screen, above) shows its total after the mode ends. With no screen of its own this does nothing.",
  tryit: "Try it builds this project's modes as Write puts them on a card (their screens, clips and own sounds, from the card itself) and starts the card in the Emulate tab with them. Then start a game: a mode starts on its shots, or at once with Start mode now. Edits you make while the game runs reach it within a second, and a Blocks mode's new rules within a few seconds. A new clip or screen needs Try it again.",
  ownSoundCost: " Change a mode's sound file while the game runs and the game plays the new one a few seconds later. A longer sound needs Try it again.",
  startNow: "Start the mode open on the left in the running game, without its starting shots. A game must be in play.",
  endNow: "End whichever of this project's modes is running.",
  codeMode: "A mode written in C, for what the form cannot do: a copy of the Mode SDK's template in this project's modes folder. Try it builds it in with the others.",
  challengeLaunch: "The challenge's ball waits in the shooter lane as the mode starts. The game launches it for the player once the mode's start clip is over (at once with no start clip), a set number of seconds after the mode starts, or not at all: the player launches it. Otherwise the ball starts as any other ball does: on James Bond, the left flipper button held at the launch opens the loop.",
  done: "The mode starts once the player has completed this many of the game's own modes in one game, counting only the ones ticked. A mode counts when the game itself records it completed (as its audits do), once a game, whichever ball it was. When the count is reached and something is in the way (another mode of yours, or one of the game's modes this one waits for), it starts as soon as nothing is, that game. A mode of yours running in a game mode's place counts as that mode when it ends completed. Use it for a mini-wizard after a few of the game's modes and a bigger wizard after all of them: two modes, each with its own count.",
  with: "The mode runs with one of the game's own modes, for an intro and an outro of your own: when the game starts that mode (the player earned it, as in any game), this mode starts too, and when the game's mode ends, this one ends. The game's mode runs exactly as always. Give this mode a clip at its start and a sound for when it starts (the intro), and a clip at its end and a sound for when it ends (the outro). While those sounds play, the game's own music is turned down; where the game plays a clip of its own as its mode starts or ends, yours plays in its place. It takes no shots, scores nothing unless you give it shots, and holds none of the game's modes off.",
  place: "The mode runs in the place of one of the game's own modes: when the game starts that mode (the player earned it, as in any game), this mode starts instead and the game's own never runs. Where the app knows the game's mode framework, the game counts the mode as its own: the mode's start counts as the game's mode starting (its start count, its STARTED audit), and when the mode ends, its end shot ending it (or, with no end shot, its clock running out) counts as the game's mode completed - its COMPLETED audit, its wins, and the wizards and unlocks the game opens for it - and anything else counts as not completed. One mode per game mode.",
  challenge: "The mode is played in the game's own Player Challenge mode: a one-ball game, picked on the game's start menu (both flipper buttons held in attract) as a game starts, or every game when the service menu's Default Game Mode is set to a challenge. Pick one of the game's own challenges and this mode starts as the ball starts in its place, the game's own never running, and the start menu shows the mode's name there; or pick A new challenge of its own and the start menu lists the mode after the game's own entries. The game ends when the ball ends. A quick way to play a mode that is hard to reach in a normal game. One mode per challenge.",
  countsAs: "A shot of your choosing counts as one of this mode's own while it runs: a Left ramp can reach the battle vs Ebirah as a left spin (its points, and the count down by one). One ramp is one spin, so a ramp standing in for a spinner needs the spinner's count of hits. \"Instead of\" moves the mode's shot: yours counts, and the mode's own no longer does while it is lit (its insert stays dark, yours blinks): the battle vs Gigan can take the Big loop instead of the Left ramp. Saved with this project and put on the card by Write with the modes; with no rows the mode plays as it always did.",
  rewrite: "This mode is compiled into the game. A rewrite is a mode in C of this project whose code runs INSTEAD of this mode's shot handling: which shots, in what order and what they pay is yours, while its start, clock, screens and ending stay the game's own. It starts from the SDK's example for the mode; delete it and the mode plays as it always did.",
  leaveOut: "Build this Try it without the modes' own sounds: the game's own calls play, and the sound bank is not grown (the slow part of a build). A card Written from the project still carries them.",
  pointsFor: (n) => `What ${n} pays instead of the first shot's points. Blank = the usual points. A shot with its own points scores even when it is not ticked under Shots that score. A minus number takes that many points away each time ${n} is hit while the mode runs: a wrong shot costs the player, never below 0.`,
  penalty: "A minus number takes points away: a wrong shot costs the player that much each time, as a flat amount, and the score stops at 0. A shot with a minus number cannot also be one that scores.",
};

// PAD-323: the Show page's way into the Scenes editor with the mode's screen in it
// PAD-707: a new monster on the battle selection screen, in one battle's place (modes.py MORE_PREFIX)
const MORE_PREFIX = "A new monster, in ";
const MORE_FORM_NOTE = "This mode is a new monster on the battle selection screen: the card build adds its tile and portrait to the game's screen beside the seven battles, and picking it there starts this mode. It stands in the place of the battle picked here and counts as that battle, won or lost. Its picture is monster.png in the mode's folder (else its screen's picture, else a tile lettered with its name).";

// PAD-2507: a game whose modes' screens the runtime draws (Spike 3) has its own editor, on this page
const DRAWN_TIP = "Opens the mode's screen on a picture of the display. Drag its panel, title, value and timer where you want them. Each move is saved into the mode.";
const layoutTip = (s) => ((s.profile || {}).drawn_screens ? DRAWN_TIP : LAYOUT_TIP);
const placedWords = (s, laid) => (!laid ? "Placed automatically" : (s.profile || {}).drawn_screens ? "Where you put it" : "Where you put it in the Scenes editor");
const LAYOUT_TIP = "Opens the Scenes editor on the game's HUD with this screen in it: drag it, size it, move its words on their own, or send it to the back to put it under the HUD's own pictures. Saved into the mode as you go; without it the app places the screen itself.";
const PAGES = [["mode", "Mode"], ["show", "Show"], ["lights", "Lights"], ["sounds", "Sounds"], ["scoring", "Scoring"], ["notes", "Notes"]];   // PAD-2221: Notes
const PATTERNS = ["Solid", "Blink", "Pulse", "Chase"];
// PAD-436: a mode that is the game's own mini-wizard runs nothing of its own, so only its Mode page is used
const WIZ_NONE = "(none)";
const handsOver = (f, dis) => !dis.wizard && !!f.game_wizard && f.game_wizard !== WIZ_NONE;
const STATE_WORDS = { preflight: "Preparing", building: "Building", installing: "Installing", starting: "Starting",
                      live: "Live", ended: "Ended", failed: "Failed" };

const setF = (k, v, flush) => setField("modes", "f:" + k, v, { flush: !!flush, delay: 250 });

function useStored(key, init) {
  const [v, setV] = useState(() => { try { return localStorage.getItem(key) || init; } catch (e) { return init; } });
  const put = (x) => { setV(x); try { localStorage.setItem(key, x); } catch (e) { /* private window */ } };
  return [v, put];
}

// ---------------------------------------------------------------- small pieces
// A reason a part is off: yellow while the app may still find what it needs, grey (limit) when it is the
// game's own limit and nothing is left to find (PAD-479).
function Reason({ text, limit }) {
  if (!text) return null;
  return html`<div class=${cx("modes-reason small", limit && "limit")}>${text}</div>`;
}

function Sec({ title, reason, limit, note, children, extra, tipText }) {
  return html`<section class="modes-sec">
    <div class="modes-sec-hd"><span class="lbl" ...${tip(tipText)}>${title}</span><span class="grow"></span>${extra}</div>
    ${children}
    <${Reason} text=${reason} limit=${limit} />
    <${Reason} text=${note} limit />
  </section>`;
}

function Swatch({ k, value, disabled, title }) {
  const v = /^#[0-9a-fA-F]{6}$/.test(value || "") ? value : "#000000";
  return html`<label class=${cx("modes-swatch", disabled && "disabled")} ...${tip(title)}>
    <input type="color" value=${v} disabled=${!!disabled} aria-label=${title}
      onInput=${(e) => setF(k, e.target.value)} onChange=${(e) => setF(k, e.target.value, true)} />
    <span class="chip-c" style=${`background:${v}`}></span>
  </label>`;
}

// The Tk tab's ttk.Spinbox: arrows, Up/Down stepping and its from_/to bounds, published by
// Python as modes.spin (key -> [from, to, step]). The bounds only guide the arrows, as a
// Spinbox's did: a typed value out of range is still sent, and the status line's sentence
// says what is wrong with it. A title card's seconds may be a fraction, so its step is
// "any" (the arrows still move it by one).
let SPIN = {};
function Num({ k, value, disabled, width = 64, title }) {
  const b = SPIN[k] || SPIN[k.replace(/_\d+$/, "")] || null;
  return html`<${Field} ns="modes" k=${"f:" + k} value=${value} disabled=${disabled} width=${width} sm title=${title}
    inputCls="num" type=${b ? "number" : "text"} min=${b ? b[0] : undefined} max=${b ? b[1] : undefined}
    step=${b ? (b[2] || 1) : undefined} />`;
}

// ------------------------------------------------------------------ the head
function Head({ s }) {
  const proj = s.project || "";
  const nForm = s.n_form || 0;
  const nVideo = (s.rows || []).filter((r) => r.kind === "video").length;      // PAD-1659
  const counts = `${nForm} mode${nForm === 1 ? "" : "s"}${s.n_blocks ? ` + ${s.n_blocks} from blocks` : ""}${s.n_code ? ` + ${s.n_code} in C` : ""}${nVideo ? ` + ${nVideo} video` : ""}`;
  const modesDir = proj ? proj.replace(/[\\/]+$/, "").split(/[\\/]/).pop() + (proj.includes("\\") ? "\\" : "/") + "modes" : "";
  // one line: the card's game and version (its full words in the tooltip), the counts, the folder
  const compact = proj && (s.title_label || s.card_label) && (s.title_text || "").startsWith("Card:");
  const r = s.reading || {};
  const readLine = r.state === "done" && r.seconds >= 0 ? `Read ${r.label} in ${(r.seconds || 0).toFixed(1)} s.` : "";
  const headTip = [s.title_text, s.title_port ? "Its port: " + s.title_port : "", readLine, s.project_label].filter(Boolean).join("\n");
  // PAD-2065 (David): the Insider Connected note takes no room of its own: a chip on this line, its words in the tooltip
  return html`<div class="pagehead modes-head">
    <div class="grow">
      <div class="row" style="gap:8px"><h1 class="h1">Modes</h1><${InfoBadge} text=${s.about} /></div>
      <p class="modes-sub">${!proj ? html`<span>${s.project_label}</span>`
        : compact ? html`<span ...${tip(headTip)}><b>${s.title_label || s.card_label}</b>${s.title_label ? ` · ${s.title_shots} shots` : ""}</span> · ${counts} · <span class="mono" ...${tip(s.project_label)}>${modesDir}</span>`
        : html`<span ...${tip(headTip)}>${s.title_text}</span>${s.title_text ? " · " : ""}${counts} · <span class="mono" ...${tip(s.project_label)}>${modesDir}</span>`}
      ${proj && s.insider_note ? html`<span class="modes-insider small" tabindex="0" ...${tip(s.insider_note)}><${Icon} name="info" />Insider Connected</span>` : null}</p>
    </div>
  </div>`;
}

// ------------------------------------------------------------------ reading the card
// The first look at a card's game build reads it on a worker (tabs/modes.py through
// modes_reading.py): a bar for the whole read, the steps as a checklist, and Cancel. A
// read that failed or was stopped says so, with Read again. A finished read shows one
// quiet line (how long it took, and anything the reader wants said).
const READ_STATE = { reading: "Reading", failed: "Could not read", cancelled: "Stopped" };

function ReadingPanel({ r }) {
  if (!r || !r.state) return null;
  if (r.state === "done") return null;          // the head's tooltip says how long; the log has the rest
  const working = r.state === "reading";
  const kind = r.state === "failed" ? "err" : working ? "acc" : "warn";
  return html`<section class="card modes-read" role="status" aria-live="polite">
    <div class="bd modes-read-bd">
      <div class="row modes-read-top">
        <${Chip} kind=${kind} dot>${READ_STATE[r.state] || r.state}<//>
        <span class="modes-read-what"><b>${r.label}</b> <span class="mono small muted">${r.card}</span></span>
        <span class="grow"></span>
        ${working ? html`<span class="mono small muted">${r.pct || 0}%</span><${Elapsed} started=${r.started} />` : null}
        ${working ? html`<${Button} size="sm" kind="danger" icon="x" onClick=${() => call("modes.read_cancel")}
            title="Stop reading. Nothing is kept of a read that was stopped; Read again starts it over.">Cancel<//>`
          : html`<${Button} size="sm" icon="refresh" onClick=${() => call("modes.read_again")}>Read again<//>`}
      </div>
      ${working ? html`<${Progress} pct=${r.pct || 0} />` : null}
      <div class="phases modes-read-steps">
        ${(r.steps || []).map((x) => html`<span key=${x.key} class=${cx("phase", x.state === "done" && "done", x.state === "doing" && "now", x.state === "failed" && "fail")}
            title=${x.state === "done" ? "Done" : x.state === "doing" ? "Now" : x.state === "failed" ? "This step failed" : "Not yet"}>
          ${x.state === "done" ? "✓ " : ""}${x.words}</span>`)}
      </div>
      ${working && r.text ? html`<div class="small dim modes-read-text">${r.text}</div>` : null}
      ${r.state === "failed" && r.error ? html`<div class="small err-ink modes-read-text">${r.error}</div>` : null}
      ${r.state === "cancelled" ? html`<div class="small dim modes-read-text">Stopped before it was done, so this card's game build is not known yet.</div>` : null}
    </div>
  </section>`;
}

// ------------------------------------------------------------------ the list
// New opens the new-mode wizard (modes_new.js, PAD-652): Blocks, C or the form, then that
// way's own step. It used to be a drop-down of every way in.

// One row of the list: the person's modes (form, and code with a C pill) and the game's own
// modes (kind "game", with a count of staged changes).
function ListRow({ r, i, selIdx, isSel, more }) {
  const where = r.blocks ? "modes/" + r.slug + " (made of blocks)"
    : r.kind === "code" ? "modes/" + r.slug + "/" + r.slug + ".c"
    : r.kind === "video" ? "modes/" + r.slug + "/video_mode.json"
    : r.kind === "game" ? "One of the game's own modes: its timers and awards" : "modes/" + r.slug;
  return html`<button type="button" role="option" key=${r.kind + r.slug} data-ak=${r.slug}
      aria-selected=${isSel(r)} tabindex=${i === Math.max(0, selIdx) ? 0 : -1}
      class=${cx("li", isSel(r) && "sel", r.kind === "game" && "game", r.bare && "bare")}
      onClick=${() => call("modes.select", r.slug, r.kind)} ...${more || {}}
      ...${tip(where + (r.chip_tip ? "\n" + r.chip_tip : ""))}>
      <span class="ellip">${r.name}</span>
      ${r.blocks ? html`<span class="r pill bk-pill" title="Made of blocks">Blocks</span>`
        : r.kind === "code" ? html`<span class="r pill" title="Written in C">C</span>`
        : r.kind === "video" ? (r.warn ? html`<span class="r chip warn sm">${r.chip}</span>`
          : html`<span class="r pill vm-pill">Video</span>`)
        : r.kind === "game" ? (r.chip ? html`<span class="r chip acc sm">${r.chip}</span>` : null)
        : r.chip === "ready" ? html`<span class="r chip ok sm">ready</span>`
        : r.chip ? html`<span class="r chip warn sm">${r.chip}</span>` : null}
    </button>`;
}

// The game's own modes sit BELOW the person's, folded by default when there are more than
// GAME_FOLD_AT of them (a person's choice to open or fold them is kept in this browser).
const GAME_FOLD_AT = 6;

function ModeList({ s, reading, onNew, onAllNumbers, onSheet, onHandLevels, onRecords }) {
  const [fold, setFold] = useStored("pad.modes.game_fold2", "auto");
  const sel = s.sel || {};
  const allGame = s.game_rows || [];
  const closed = fold === "closed" || (fold === "auto" && allGame.length > GAME_FOLD_AT);
  const folded = closed && sel.kind !== "game";
  const game = folded ? [] : allGame;
  const ord = useModeOrder(projectScope(s.project), s.rows || [], (r) => r.slug, sel.kind === "game" ? null : sel.slug, s.mode_groups);   // PAD-2263
  const own = ord.rows;
  const listRef = useRef(null);
  const dir = useFolders({ place: s.project, groups: s.mode_groups, rows: own, keyOf: (r) => r.slug,   // PAD-2264
    drop: ord.drop, box: listRef, open: sel.kind === "game" ? "" : sel.slug, act: (op, args) => call("modes.list_group", op, args) });
  const rows = [...dir.shown, ...game];
  const isSel = (r) => sel.slug === r.slug && sel.kind === r.kind;
  const selIdx = rows.findIndex(isSel);
  useEffect(() => {
    const el = listRef.current && listRef.current.querySelector('[aria-selected="true"]');
    if (el && el.scrollIntoView) el.scrollIntoView({ block: "nearest" });
  }, [sel.slug, sel.kind, rows.length]);
  // the Tk Listbox: Up/Down (and Home/End) move the selection, and the mode opens
  const onKey = (e) => {
    if (!rows.length || !["ArrowDown", "ArrowUp", "Home", "End"].includes(e.key)) return;
    e.preventDefault();
    if (e.altKey) { if (e.key === "ArrowUp") ord.move(-1); else if (e.key === "ArrowDown") ord.move(1); return; }
    const last = rows.length - 1;
    const next = e.key === "Home" ? 0 : e.key === "End" ? last
      : e.key === "ArrowDown" ? Math.min(last, selIdx + 1) : Math.max(0, selIdx - 1);
    const opts = e.currentTarget.querySelectorAll('[role="option"]');
    if (opts[next]) opts[next].focus();
    if (next !== selIdx) call("modes.select", rows[next].slug, rows[next].kind);
  };
  return html`<section class="card modes-list">
    <div class="hd"><span class="h2">Modes</span><span class="sp"></span>${ord.button}
      <${NewFolderButton} disabled=${!own.length} onClick=${() => dir.make()} />
      <${Button} kind="primary" size="sm" icon="plus" title="Make a new mode: from blocks, in C, with the form, or a video mode" onClick=${() => onNew("")}>New mode<//></div>
    <div class="bd modes-list-bd">
      ${rows.length || allGame.length ? html`<div class="list" role="listbox" aria-label="Modes in this project" onKeyDown=${onKey} ...${dir.boxProps}>
        ${allGame.length ? html`<div class="modes-list-grp" role="presentation">Yours</div>` : null}
        ${dir.list((r) => html`<${ListRow} key=${r.kind + r.slug} r=${r} i=${rows.indexOf(r)} selIdx=${selIdx} isSel=${isSel} more=${dir.rowProps(r.slug)} />`)}
        ${allGame.length && !own.length && s.project ? html`<div class="small muted modes-list-empty">No modes of your own yet.</div>` : null}
        ${allGame.length ? html`<button type="button" class="modes-list-grp" aria-expanded=${!folded}
            title=${folded ? "Show the game's own modes: their timers and awards" : "Fold the game's own modes away"}
            onClick=${() => setFold(folded ? "open" : "closed")}>
            <${Twist} open=${!folded} /> The game's own (${allGame.length})</button>` : null}
        ${game.map((r, i) => html`<${ListRow} key=${"g" + r.slug} r=${r} i=${i + dir.shown.length} selIdx=${selIdx} isSel=${isSel} />`)}
        ${game.length ? html`<button type="button" class="li modes-list-all" onClick=${onAllNumbers}
            ...${tip("Every timer and award of the game's own modes in one table, with All to stock.")}>
            <${Icon} name="list" /> <span>All timers and awards…</span></button>` : null}
      </div>` : reading ? html`<${ListBones} />` : s.project ? html`<div class="small muted modes-list-empty">No modes yet.</div>` : null}
    </div>
    <div class="ft modes-list-ft">
      ${/* Simon (2026-12-02): "Move the following from Modes Tab to the Co-Op/Teams section of Play Options: Awards
          designer, Characters designer, Save button, and Load button" - co-op has one home now.
          PAD-2065: one button, not a line and a button: the list keeps its room on a small screen */
        s.coop_shown ? html`<${Button} size="sm" kind="ghost" iconRight="right" cls=${cx("modes-coop-btn", !s.coop_on && "muted")}
          onClick=${() => call("playopts.open_sub", "coop")}
          title="Co-op play, its awards and characters, the styles each game offers and the service menu's co-op rows. Opens Play options › Co-op & Teams.">Co-op play: ${s.coop_on ? "on" : "off"}<//>` : null}
      ${s.cap_text ? html`<span class="small muted">${s.cap_text}</span>` : null}
      ${/* PAD-2065: the rarer ones live in More, so the buttons take one row under the list */ ""}
      <div class="row modes-list-acts">
        <${Button} size="sm" disabled=${!s.dup_ok} onClick=${() => call("modes.duplicate")}>Duplicate<//>
        <${Button} size="sm" iconRight="down" disabled=${!s.project}
          title="High scores, the rules sheet, and copying, porting, saving and loading this project's modes."
          onClick=${(e) => openMenu(e.currentTarget, [
            s.recs_shown ? { label: s.recs_n ? `High scores… (${s.recs_n} record${s.recs_n === 1 ? "" : "s"})` : "High scores…",
              icon: "star", onClick: onRecords,
              title: "Records of your own on the game's high-score table: points or shots during one of the game's modes, one of yours, or the whole game. A player who beats one enters their initials for it after the game." } : null,
            { label: "Rules sheet…", icon: "file", disabled: !own.length, onClick: onSheet,
              title: "The printable rules sheet of this project's modes, made from the mode files: how each starts, its stages and its cash out. Save it as a PDF or a web page." },
            { sep: true },
            { label: "Copy to…", icon: "folder", disabled: !s.copy_ok, onClick: () => call("modes.copy_to"),
              title: "Copy every mode here into another card's project: pick that project's folder. Each is matched to that card's shots by name, and the app says which need a look there." },
            s.port_shown ? { label: s.port_word ? `Port to ${s.port_word}` : "Port to…", icon: "right", disabled: !s.port_ok,
              title: `Every mode here, made to run on this game's ${s.port_word || "other model"} in one go: shots matched by their switches, mechanisms that model does not have left out. Each mode keeps its version for this model, and porting again replaces the earlier port and keeps what you set there.`,
              submenu: [
                ...(s.port_targets || []).map((t) => ({ label: t.label, icon: "folder", title: t.folder,
                  onClick: () => call("modes.port_to", t.folder) })),
                ...((s.port_targets || []).length ? [{ sep: true }] : []),
                { label: "Another project…", icon: "folder",
                  title: "Pick the folder of a project made from this game's other model",
                  onClick: () => call("modes.port_to") },
              ] } : null,
            { label: "Save / load", icon: "download", submenu: [
              { label: "Save this mode to a file…", icon: "download", disabled: !s.del_ok,
                title: "The open mode, with its picture, clip and sounds, in one .zip file",
                onClick: () => call("modes.save_file", "this") },
              { label: "Save every mode to a file…", icon: "download", disabled: !s.copy_ok,
                title: "Every mode of your own in this project, in one .zip file",
                onClick: () => call("modes.save_file", "all") },
              { sep: true },
              { label: "Load modes from a file…", icon: "upload",
                title: "Add the modes in a file saved here or by someone else. Each is matched to this card's shots by name, and the app says which need a look.",
                onClick: () => call("modes.load_file") },
              { label: "Load modes from a card image…", icon: "upload",
                title: "Add the modes on a card the app wrote modes onto: another version, model or custom image of this game too. Each is matched to this card's shots by name, and the app says what could not carry over.",
                onClick: () => call("modes.load_card") },
              { label: "Save a card image's modes to a file…", icon: "download",
                title: "The modes on a card the app wrote modes onto, in one .zip file to keep or load into another project",
                onClick: () => call("modes.save_card") },
              { sep: true },
              { label: "Crashes of the modes you share…", icon: "file",
                title: "Shows crashes in your modes that machine owners chose to share with you. You don't see which machine they came from.",
                onClick: () => call("modes.maker_crashes") },
            ] },
          ])}>More<//>
        <${Button} size="sm" kind="ghost" icon="trash" disabled=${!s.del_ok} title="Delete the open mode."
          onClick=${() => { const slug = (s.code || {}).slug; Promise.resolve(call("modes.delete")).then((gone) => { if (gone && slug) keepFolds(s.project || "", slug, []); }); }} />
      </div>
    </div>
    ${dir.dialog}
  </section>`;
}

// ------------------------------------------------------------------ the pages
// PAD-1792: the games this computer holds that this mode ran in, from every machine's game history
function RecordedGames({ name }) {
  if (!name) return null;
  return html`<${Sec} title="Recorded games"
    tipText="Games your machine recorded that this mode started in. Open one to see the mode, the switches and the coils on one timeline.">
    <${RecordedGamesList} ns="modes" arg=${name} />
  <//>`;
}

function ModePage({ s, f, off, dis, rs, lim }) {
  const hide = s.hide || {};   // PAD-420: the parts this machine has no hardware for
  const prof = s.profile || {};
  const shots = prof.shots || [];
  const on = new Set(s.shots_on || []);
  const events = (prof.events || []).map((x) => ({ value: x, label: x }));
  const withBlank = (list, v) => (!v ? [{ value: "", label: "(choose an event)", disabled: true }, ...list]
    : !list.some((o) => o.value === v) ? [{ value: v, label: v }, ...list] : list);
  const shotOpts = f.start_shot && !shots.includes(f.start_shot)
    ? [{ value: f.start_shot, label: f.start_shot }, ...shots.map((x) => ({ value: x, label: x }))]
    : shots.map((x) => ({ value: x, label: x }));
  const evOff = off || dis.events;
  // PAD-227: the "and also" shots and the mode it waits for
  const ALSO_NONE = "(nothing else)", AFTER_NONE = "(any time)";
  const withValue = (list, v) => (v && !list.some((o) => o.value === v) ? [{ value: v, label: v }, ...list] : list);
  const alsoOpts = (v) => withValue([{ value: ALSO_NONE, label: ALSO_NONE }, ...shots.map((x) => ({ value: x, label: x }))], v);
  const afterOpts = withValue([{ value: AFTER_NONE, label: AFTER_NONE }, ...(s.other_modes || []).map((x) => ({ value: x, label: x }))], f.after_mode);
  const afterOff = off || !f.after_mode || f.after_mode === AFTER_NONE;
  // PAD-518: up to two more shots whose hits count with the start shot's
  const OR_NONE = "(no other shot)";
  const orOpts = (v) => withValue([{ value: OR_NONE, label: OR_NONE }, ...shots.filter((x) => x !== f.start_shot).map((x) => ({ value: x, label: x }))], v);
  const orSet = [0, 1].some((i) => f["start_or_" + i] && f["start_or_" + i] !== OR_NONE);
  const mbOff = off || dis.multiball;
  const mbIn = mbOff || !f.multiball;
  const bsOff = off || dis.ball_save || f.multiball;
  const magOff = off || dis.magnet;                                            // PAD-381
  const scoopOff = off || dis.scoop;                                           // PAD-381
  const coilsOff = off || dis.coils;                                           // PAD-381
  // PAD-392: the shield targets stay turned only while the game's own shield feature sees no shots
  const shieldFeature = prof.shield_rule || "shield";
  const holds = (f.game_modes || "block") === "block" || f.game_modes === "own_game";   // PAD-1400: the whole game holds them off too
  const shieldLive = !holds || (!!prof.shield_rule && (s.keep_on || []).includes(prof.shield_rule));
  const shieldOff = off || dis.shield || (shieldLive && !f.shield);
  // PAD-589: the building moves only while the game's own building locks see no shots
  const BUILDING_NONE = "(leave it where it is)";
  const buildingLive = !holds || (!!prof.building_rule && (s.keep_on || []).includes(prof.building_rule));
  const buildingSet = !!f.building_floor && f.building_floor !== BUILDING_NONE;
  const buildingOff = off || dis.building || (buildingLive && !buildingSet);
  // PAD-414: the shaker - a shake of the mode's own at a strength, or one of the game's
  const shakeOff = off || dis.shaker;
  const shakeWhat = (v) => withValue(prof.shakes || [], v);
  const shakeOwn = (v) => !String(v || "").startsWith("game:");
  const shakeTop = (v) => { const i = ["hard", "strong", "medium", "soft"].indexOf(v); const m = (prof.shake_max || [])[i]; return m ? m / 1000 : 0; };
  const shakeShots = withValue([{ value: "", label: "(choose a shot)", disabled: true }, ...shots.map((x) => ({ value: x, label: x }))], f.shake_shot);
  const shakeRow = (when, label, extra) => html`<div>
    <div class="row wrap">
      <${Check} label=${label} checked=${f["shake_on_" + when]} disabled=${shakeOff} title=${T.shaker} ns="modes" k=${"f:shake_on_" + when} />
      ${extra || null}
    </div>
    <div class="row wrap" style="padding-left:26px">
      <${Select} value=${f["shake_what_" + when]} options=${shakeWhat(f["shake_what_" + when])} ns="modes" k=${"f:shake_what_" + when} disabled=${shakeOff || !f["shake_on_" + when]} width=${230} title=${T.shaker} />
      ${shakeOwn(f["shake_what_" + when]) ? html`<span class="dim nw">for</span>
        <${Num} k=${"shake_s_" + when} value=${f["shake_s_" + when]} disabled=${shakeOff || !f["shake_on_" + when]} width=${56} title=${T.shaker} />
        <span class="dim nw">s${shakeTop(f["shake_what_" + when]) ? ` (up to ${shakeTop(f["shake_what_" + when])})` : ""}</span>` : null}
    </div>
  </div>`;
  const balls = (prof.ball_shots || ["(none)"]).map((x) => ({ value: x, label: x }));
  const ballOpts = f.add_ball_shot && !balls.some((o) => o.value === f.add_ball_shot) ? [{ value: f.add_ball_shot, label: f.add_ball_shot }, ...balls] : balls;
  const mbOnOpts = withValue((prof.mb_on_shots || ["(when it starts)"]).map((x) => ({ value: x, label: x })), f.mb_on_shot);
  // PAD-314: the shots in order (one list each; the next list appears as the last one is filled), and
  // the shot that ends the mode early (moved here from Scoring, with "any shot that does not score")
  const SEQ_NONE = "(no more shots)", SEQ_MAX = 8;
  const seqOpts = (v) => withValue([{ value: SEQ_NONE, label: SEQ_NONE }, ...shots.map((x) => ({ value: x, label: x }))], v);
  const seqSet = Array.from({ length: SEQ_MAX }, (_, i) => !!f["seq_shot_" + i] && f["seq_shot_" + i] !== SEQ_NONE);
  const seqRows = Math.min(SEQ_MAX, Math.max(2, seqSet.lastIndexOf(true) + 2));
  const seqOn = f.starts_kind === "sequence";
  const battleOn = f.starts_kind === "battle";                                  // PAD-589
  const roster = prof.roster || [];
  const battleOff = off || dis.roster || !roster.length;
  // PAD-707: "A new monster, in <battle>'s place" - its own tile on the screen, in that battle's place
  const rosterOpts = withValue([{ value: "", label: "(choose a battle)", disabled: true }, ...roster.map((x) => ({ value: x, label: x })),
    ...roster.map((x) => ({ value: MORE_PREFIX + x + "'s place", label: MORE_PREFIX + x + "'s place" }))], f.roster_slot);
  const moreOn = String(f.roster_slot || "").startsWith(MORE_PREFIX);
  const challengeOn = f.starts_kind === "challenge";                            // PAD-615
  const challenges = prof.challenges || [];
  const challengeNew = prof.challenge_new || "";                                // round 2: one of its own
  const challengeOff = off || dis.challenge || (!challenges.length && !challengeNew);   // PAD-619: or only its own
  const challengeOpts = withValue([{ value: "", label: "(choose a challenge)", disabled: true }, ...challenges.map((x) => ({ value: x, label: x })),
    ...(challengeNew ? [{ value: challengeNew, label: challengeNew }] : [])], f.challenge);
  const challengeIsNew = challengeOn && !!challengeNew && f.challenge === challengeNew;
  const placeOn = f.starts_kind === "game_mode";                                // PAD-710
  const places = prof.places || [];
  const placeOff = off || dis.place || !places.length;
  const placeOpts = withValue([{ value: "", label: "(choose one of its modes)", disabled: true }, ...places.map((x) => ({ value: x.name, label: x.name }))], f.place_mode);
  const placeCounts = (places.find((x) => x.name === f.place_mode) || {}).counts;
  const doneOn = f.starts_kind === "completed";                                  // PAD-747
  const doneModes = prof.done_modes || [];
  const doneOff = off || dis.done || !doneModes.length;
  const doneSet = new Set(s.done_on || []);
  const withOn = f.starts_kind === "with_game";                                  // PAD-1537
  const follows = prof.follows || [];
  const withOff = off || dis.with || !follows.length;
  const withOpts = withValue([{ value: "", label: "(choose one of its modes)", disabled: true }, ...follows.map((x) => ({ value: x.name, label: x.name }))], f.with_mode);
  const withEnds = (follows.find((x) => x.name === f.with_mode) || {}).ends;
  const selectOn = f.starts_kind === "select";                                    // PAD-2107
  const selectOff = off || dis.screen;
  const END_PICK = "(these shots)";
  const endOpts = withValue((prof.end_shots || ["(no shot)"]).map((x) => ({ value: x, label: x })), f.end_shot);
  const endOn = new Set(s.end_shots_on || []);
  // PAD-363: what the mode does about the game's own modes, and the ones it holds off
  const gms = prof.game_modes || [];
  const blockOn = new Set(s.block_on || []);
  const rules = prof.game_rules || [];                       // PAD-398
  const keepOn = new Set(s.keep_on || []);
  const gmOpts = [{ value: "stack", label: "may start (this one moves aside)" },
    { value: "give_way", label: "may start, and end this one", disabled: !!dis.give_way },
    { value: "block", label: "cannot start (the ones ticked)", disabled: !!dis.block && f.game_modes !== "block" }];
  // PAD-1400: the mode is the whole game - the game's own rules switched off underneath it
  gmOpts.push({ value: "own_game", label: "are off: this is the whole game", disabled: !!dis.own_game && f.game_modes !== "own_game" });
  // PAD-436: the game's own mini-wizard instead of a mode of its own
  const wizOff = off || dis.wizard;
  const handOff = handsOver(f, dis);
  const canLight = !handOff || (prof.wizard_lights || []).includes(f.game_wizard);   // PAD-473: the rest are started
  const wizOpts = withValue([{ value: WIZ_NONE, label: "(nothing: this mode runs)" },
    ...(prof.game_wizards || []).map((w) => ({ value: w.name, label: w.film ? `${w.name} (${w.film})` : w.name }))], f.game_wizard);
  const nameRow = html`<div class="stack">
        <label class="lbl" for="m-name">Name</label>
        <${Field} id="m-name" ns="modes" k="f:name" value=${f.name} disabled=${off} title=${T.name} />
      </div>`;
  const wizSec = html`<${Sec} title="The game's mini-wizard" tipText=${T.wizard} reason=${rs.wizard}>
        <div class="row wrap">
          <span class="dim nw">Hand the player</span>
          <${Select} value=${f.game_wizard || WIZ_NONE} options=${wizOpts} ns="modes" k="f:game_wizard" disabled=${wizOff} width=${320} title=${T.wizard} />
        </div>
        <div class="row wrap" style="padding-left:26px">
          <${Radio} name="m-wiz" value="light" label=${`Light it: the ${prof.wizard_shot || "game's start shot"} starts it`} checked=${canLight && f.wizard_how !== "start"} disabled=${wizOff || !handOff || !canLight} title=${T.wizard} onChange=${(v) => setF("wizard_how", v, true)} />
          <${Radio} name="m-wiz" value="start" label="Start it at once" checked=${!canLight || f.wizard_how === "start"} disabled=${wizOff || !handOff} title=${T.wizard} onChange=${(v) => setF("wizard_how", v, true)} />
        </div>
        ${handOff ? html`<div class="small muted wrap">When it starts, the player gets the game's own ${f.game_wizard}, with its shots, lights, screens and sounds. Nothing of this mode's own runs, so the other pages are not used. ${prof.wizard_claims ? "The game no longer lights it by itself: only this mode hands it out." : "The game's own rules can still start it too."}${canLight ? "" : " The game lights it for no start shot of its own, so it is started: at once, or the moment none of the game's own modes is in its way, that ball."}</div>` : null}
      <//>`;
  const startsSec = html`<${Sec} title="Starts on" reason=${rs.events}>
        <div class="row wrap">
          <${Radio} name="m-starts" value="shot" label="its shot" checked=${!["event", "sequence", "battle", "challenge", "game_mode", "completed", "with_game", "select"].includes(f.starts_kind)} disabled=${off} title=${T.itsShot} onChange=${(v) => setF("starts_kind", v, true)} />
          <${Select} value=${f.start_shot} options=${shotOpts} ns="modes" k="f:start_shot" disabled=${off || !shots.length} width=${180} title=${T.startShot} />
        </div>
        <div class="row wrap" style="padding-left:26px">
          ${[0, 1].map((i) => html`<span key=${"or" + i} class="row nw" style="gap:8px"><span class="dim nw">or</span>
            <${Select} value=${f["start_or_" + i] || OR_NONE} options=${orOpts(f["start_or_" + i])} ns="modes" k=${"f:start_or_" + i} disabled=${off || !shots.length} width=${170} title=${T.startOr} /></span>`)}
        </div>
        <div class="row wrap" style="padding-left:26px">
          <span class="row nw" style="gap:8px"><${Num} k="start_count" value=${f.start_count} disabled=${off} width=${64} />
          <span class="dim nw">${orSet ? "hits in one ball, all of them together" : "times in one ball"}</span></span>
        </div>
        <div class="row wrap">
          <${Radio} name="m-starts" value="select" label="the player picking it on Mode Select, which that shot opens" checked=${selectOn} disabled=${selectOff && !selectOn} title=${T.select} onChange=${(v) => setF("starts_kind", v, true)} />
        </div>
        ${selectOn ? html`<div class="row wrap" style="padding-left:26px">
          <span class="dim nw" title=${T.selectTitle}>its heading</span>
          <${Field} ns="modes" k="f:select_title" value=${f.select_title} disabled=${selectOff} title=${T.selectTitle} placeholder="CHOOSE A MODE" width=${260} maxLength=${32} />
        </div>
        <div class="small muted wrap" style="padding-left:26px">Give each mode on the list the same shot and count. When the player makes it, Mode Select lists them all and the player picks one with the flippers and Action or Start. With no pick in 10 seconds, the highlighted mode starts.</div>` : null}
        <div class="row wrap">
          <${Radio} name="m-starts" value="event" label="an event" checked=${f.starts_kind === "event"} disabled=${evOff} onChange=${(v) => setF("starts_kind", v, true)} />
          <${Select} value=${f.start_event} options=${withBlank(events, f.start_event)} ns="modes" k="f:start_event" disabled=${evOff} width=${230} title=${T.startEvent} />
        </div>
        <div class="row wrap">
          <${Radio} name="m-starts" value="sequence" label="these shots, in order" checked=${seqOn} disabled=${off} title=${T.sequence} onChange=${(v) => setF("starts_kind", v, true)} />
          ${Array.from({ length: seqRows }, (_, i) => html`<${Select} key=${"seq" + i} value=${f["seq_shot_" + i] || SEQ_NONE} options=${seqOpts(f["seq_shot_" + i])} ns="modes" k=${"f:seq_shot_" + i} disabled=${off || !seqOn || !shots.length} width=${150} title=${T.sequence} />`)}
        </div>
        <div class="row wrap" style="padding-left:26px">
          <${Check} label="any other shot starts the sequence over" checked=${f.seq_reset_any} disabled=${off || !seqOn} title=${T.seqReset} ns="modes" k="f:seq_reset_any" />
        </div>
        ${!prof.roster_found ? null : html`<div class="row wrap">
          <${Radio} name="m-starts" value="battle" label="the player picking" checked=${battleOn} disabled=${battleOff && !battleOn} title=${T.battle} onChange=${(v) => setF("starts_kind", v, true)} />
          <${Select} value=${f.roster_slot || ""} options=${rosterOpts} ns="modes" k="f:roster_slot" disabled=${battleOff || !battleOn} width=${330} title=${T.battle} />
          <span class="dim nw">on the battle selection screen</span>
        </div>
        ${battleOn && !dis.roster && moreOn ? html`<div class="small muted wrap" style="padding-left:26px">${MORE_FORM_NOTE}</div>` : null}
        ${battleOn && !dis.roster && !moreOn ? html`<div class="small muted wrap" style="padding-left:26px">${prof.roster_counts ? "Picking it starts this mode instead of that battle, 3 seconds later once the screen has closed. The game counts it as that battle: its end shot ending it wins the battle (with no end shot, its clock running out does), and the battle shows Completed and counts for the city and its audits; anything else loses it, and the next lit scoop plays the mode again. The screen shows the battle's own picture and name until you change them on the Scenes tab." : "Picking it starts this mode instead of that battle, 3 seconds later once the screen has closed. It counts toward the player's city as the battle would, and when the mode ends the ramps light a battle again. The screen shows the battle's own picture and name until you change them on the Scenes tab."}</div>` : null}
        ${rs.roster ? html`<div class="small muted wrap" style="padding-left:26px">${rs.roster}</div>` : null}`}
        ${!prof.challenge_found ? null : html`<div class="row wrap">
          <${Radio} name="m-starts" value="challenge" label="a challenge game of" checked=${challengeOn} disabled=${challengeOff && !challengeOn} title=${T.challenge} onChange=${(v) => setF("starts_kind", v, true)} />
          <${Select} value=${f.challenge || ""} options=${challengeOpts} ns="modes" k="f:challenge" disabled=${challengeOff || !challengeOn} width=${250} title=${T.challenge} />
        </div>
        ${challengeOn && !dis.challenge && challengeIsNew ? html`<div class="small muted wrap" style="padding-left:26px">The game's start menu (both flipper buttons in attract) lists it after the game's own entries, under this mode's name. Picked, the game is a one-ball challenge game and this mode starts as the ball starts. The menu has room for ${prof.challenge_room} of these.</div>` : null}
        ${challengeOn && !dis.challenge && !challengeIsNew ? html`<div class="small muted wrap" style="padding-left:26px">In a Player Challenge game with this challenge picked, this mode starts as the ball starts, in place of the game's own challenge, and the game ends when the ball ends.${challengeNew ? " The game's start menu shows this mode's name in that challenge's place." : ""}${prof.challenge_by_default ? " To start every game this way, set Default Game Mode in the service menu to this challenge." : ""}</div>` : null}
        ${challengeOn && !dis.challenge ? html`<div class="row wrap" style="padding-left:26px">
          <span class="dim nw" title=${T.challengeLaunch}>its ball launched</span>
          <${Select} value=${f.challenge_launch || "clip"} options=${[{ value: "clip", label: "when its start clip ends" }, { value: "time", label: "a set time after it starts" }, { value: "player", label: "by the player" }]} ns="modes" k="f:challenge_launch" disabled=${off} width=${200} title=${T.challengeLaunch} />
          ${f.challenge_launch === "time" ? html`<div class="row"><${Num} k="challenge_launch_s" value=${f.challenge_launch_s} disabled=${off} width=${56} title=${T.challengeLaunch} /><span class="dim">s</span></div>` : null}
        </div>` : null}
        ${rs.challenge ? html`<div class="small muted wrap" style="padding-left:26px">${rs.challenge}</div>` : null}`}
        ${!prof.place_found ? null : html`<div class="row wrap">
          <${Radio} name="m-starts" value="game_mode" label="the game starting its" checked=${placeOn} disabled=${placeOff && !placeOn} title=${T.place} onChange=${(v) => setF("starts_kind", v, true)} />
          <${Select} value=${f.place_mode || ""} options=${placeOpts} ns="modes" k="f:place_mode" disabled=${placeOff || !placeOn} width=${260} title=${T.place} />
          <span class="dim nw">(it runs in that one's place)</span>
        </div>
        ${placeOn && !dis.place && f.place_mode ? html`<div class="small muted wrap" style="padding-left:26px">${placeCounts ? "When the game starts that mode, this one starts instead. The game counts it as its own: its end shot ending it (with no end shot, its clock running out) counts as that mode completed - its audits, its wins, and what the game opens for it - and anything else as not completed." : "When the game starts that mode, this one starts instead. The app does not know this build's mode framework, so the game does not count it as its own mode: it is played, not completed."}</div>` : null}
        ${rs.place ? html`<div class="small muted wrap" style="padding-left:26px">${rs.place}</div>` : null}`}
        ${!prof.done_found ? null : html`<div class="row wrap">
          <${Radio} name="m-starts" value="completed" label="the player completing" checked=${doneOn} disabled=${doneOff && !doneOn} title=${T.done} onChange=${(v) => setF("starts_kind", v, true)} />
          <span class="row nw" style="gap:8px"><${Num} k="done_count" value=${f.done_count} disabled=${doneOff || !doneOn} width=${64} title=${T.done} />
          <span class="dim nw">of the game's modes ticked, in one game</span></span>
        </div>
        ${doneOn && !dis.done ? html`<div class="modes-shots" style="padding-left:26px;grid-template-columns:repeat(auto-fill, minmax(220px, 1fr))">
          ${doneModes.map((m) => html`<${Check} key=${"d" + m.id} label=${m.name} checked=${doneSet.has(m.id)} disabled=${off || (doneSet.size === 1 && doneSet.has(m.id))} title=${T.done}
              onChange=${(v) => setField("modes", "done:" + m.id, v, { flush: true })} />`)}
        </div>` : null}
        ${doneOn && !dis.done ? html`<div class="small muted wrap" style="padding-left:26px">It starts the moment the player has completed ${f.done_count || "?"} of the ${doneSet.size} ticked in one game. Each counts once, when the game records it completed.</div>` : null}
        ${rs.done ? html`<div class="small muted wrap" style="padding-left:26px">${rs.done}</div>` : null}`}
        ${!prof.follow_found ? null : html`<div class="row wrap">
          <${Radio} name="m-starts" value="with_game" label="with the game's" checked=${withOn} disabled=${withOff && !withOn} title=${T.with} onChange=${(v) => setF("starts_kind", v, true)} />
          <${Select} value=${f.with_mode || ""} options=${withOpts} ns="modes" k="f:with_mode" disabled=${withOff || !withOn} width=${260} title=${T.with} />
          <span class="dim nw">(its intro and outro)</span>
        </div>
        ${withOn && !dis.with && f.with_mode ? html`<div class="small muted wrap" style="padding-left:26px">${withEnds === "stop"
          ? "It starts as the game starts that mode, and ends as the game's mode ends, completed or not. Its clip and sound for the start play as the intro, its clip and sound for the end as the outro, while the game's mode runs as always. Seconds is the longest it runs: 0 runs it until the game's mode ends."
          : withEnds === "completed"
          ? "It starts as the game starts that mode. The app sees that mode end only when the player completes it, so it ends then or when its own clock runs out, whichever is first: set its seconds to about how long the game's mode runs. Its clip and sound for the start play as the intro, its clip and sound for the end as the outro."
          : "It starts as the game starts that mode. The app cannot see that mode end on this build, so its own clock ends it: set its seconds to about how long the game's mode runs. Its clip and sound for the start play as the intro, its clip and sound for the end as the outro."}</div>` : null}
        ${rs.with ? html`<div class="small muted wrap" style="padding-left:26px">${rs.with}</div>` : null}`}
        ${[0, 1].map((i) => html`<div class="row wrap">
          <span class="dim nw">and also</span>
          <${Select} value=${f["also_shot_" + i]} options=${alsoOpts(f["also_shot_" + i])} ns="modes" k=${"f:also_shot_" + i} disabled=${off || !shots.length} width=${180} title=${T.alsoShot} />
          <span class="row nw" style="gap:8px"><${Num} k=${"also_count_" + i} value=${f["also_count_" + i]} disabled=${off || f["also_shot_" + i] === ALSO_NONE} width=${64} title=${T.alsoShot} />
          <span class="dim nw">times</span></span>
        </div>`)}
        <div class="row wrap">
          <span class="dim nw">Only after</span>
          <${Select} value=${f.after_mode || AFTER_NONE} options=${afterOpts} ns="modes" k="f:after_mode" disabled=${off} width=${160} title=${T.afterMode} />
          <span class="dim nw">has run this</span>
          <${Select} value=${f.after_when} options=${[{ value: "ball", label: "ball" }, { value: "game", label: "game" }]} ns="modes" k="f:after_when" disabled=${afterOff} width=${80} title=${T.afterMode} />
        </div>
      <//>`;
  const oftenSec = html`<${Sec} title="How often it can start" tipText=${T.starts}>
        <div class="row wrap" style="gap:4px 16px">
          ${[["once_per_game", "once a game"], ["once_per_ball", "once a ball"], ["unlimited", "any number of times"]].map(([v, l]) =>
            html`<${Radio} name="m-often" value=${v} label=${l} checked=${f.starts_policy === v} disabled=${off} onChange=${(x) => setF("starts_policy", x, true)} />`)}
        </div>
        <div class="row wrap">
          <${Radio} name="m-often" value="count" label="up to" checked=${f.starts_policy === "count"} disabled=${off} onChange=${(x) => setF("starts_policy", x, true)} />
          <${Num} k="starts_count" value=${f.starts_count} disabled=${off} width=${64} /><span class="dim nw">times a game</span>
        </div>
        <div class="row">
          <span class="dim nw">Wait</span><${Num} k="cooldown" value=${f.cooldown} disabled=${off} width=${76} title=${T.cooldown} />
          <span class="dim">seconds after it ends before it can start again</span>
        </div>
        <div class="small muted">${s.starts_words}</div>
      <//>`;
  if (handOff) {
    return html`<div class="modes-grid2">
      ${nameRow}
      <div class="stack">
        <span class="lbl">Runs</span>
        <div class="row"><span class="dim">the game's own ${f.game_wizard}</span></div>
      </div>
      ${startsSec}
      ${hide.wizard ? null : wizSec}
      ${oftenSec}
    </div>`;
  }
  return html`<div class="modes-grid2">
      ${nameRow}
      <div class="stack">
        <span class="lbl">Runs for</span>
        <div class="row"><${Num} k="seconds" value=${f.seconds} disabled=${off} width=${84} /><span class="dim">seconds${f.multiball ? " (0 = until one ball is left)" : ""}</span></div>
      </div>
      ${startsSec}
      <${Sec} title="Ends on">
        <div class="row wrap">
          <${Radio} name="m-ends" value="drain" label="its clock, or the ball draining" checked=${f.ends_kind === "drain"} disabled=${off} title=${T.drain} onChange=${(v) => setF("ends_kind", v, true)} />
          <${Radio} name="m-ends" value="clock" label="its clock only" checked=${f.ends_kind === "clock"} disabled=${off} title=${T.clock} onChange=${(v) => setF("ends_kind", v, true)} />
        </div>
        <div class="row wrap">
          <${Radio} name="m-ends" value="event" label="an event" checked=${f.ends_kind === "event"} disabled=${evOff} onChange=${(v) => setF("ends_kind", v, true)} />
          <${Select} value=${f.end_event} options=${withBlank(events, f.end_event)} ns="modes" k="f:end_event" disabled=${evOff} width=${230} title=${T.endEvent} />
        </div>
        <div class="row wrap">
          <span class="dim nw">and sooner, on</span>
          <${Select} value=${f.end_shot} options=${endOpts} ns="modes" k="f:end_shot" disabled=${off || !shots.length} width=${260} title=${T.endShot} />
        </div>
        ${f.end_shot === END_PICK && shots.length ? html`<div class="modes-shots" style="padding-left:26px">
          ${shots.map((n) => html`<${Check} key=${"e" + n} label=${n} checked=${endOn.has(n)} disabled=${off} title=${T.endPick}
              onChange=${(v) => setField("modes", "endshot:" + n, v, { flush: true })} />`)}
        </div>` : null}
      <//>
      ${oftenSec}
      <${Sec} title="The game's own modes" reason=${rs.stack} limit=${lim.stack}>
        <div class="row wrap">
          <span class="dim nw">While it runs, the game's modes</span>
          <${Select} value=${f.game_modes || "block"} options=${gmOpts} ns="modes" k="f:game_modes" disabled=${off} width=${260} title=${T.gameModes} />
        </div>
        ${f.game_modes === "own_game" ? html`<div class="small muted wrap">${rs.own_game || "This mode starts with every game and runs through every ball and every player (each keeps their own count), ending with the game; its start shot and clock are not used. While a ball is in play the game's own rules are off: its shots, points, calls, award screens, light shows, multiballs and ball saves do nothing, so every point scored in play is this mode's. The game still runs the balls, tilt, its own end-of-ball bonus and the high scores."}</div>` : null}
        ${holds && gms.length ? html`<div class="modes-shots" style="padding-left:26px;grid-template-columns:repeat(auto-fill, minmax(220px, 1fr))">
          ${gms.map((m) => html`<${Check} key=${"b" + m.id} label=${m.label} checked=${blockOn.has(m.id)} disabled=${off || (blockOn.size === 1 && blockOn.has(m.id))} title=${T.blockPick}
              onChange=${(v) => setField("modes", "block:" + m.id, v, { flush: true })} />`)}
        </div>` : null}
        ${holds && rs.block ? html`<div class="small muted">${rs.block}</div>` : null}
        ${holds && rules.length ? html`
          <div class="row wrap" style="margin-top:6px"><span class="dim nw" title=${T.keepRule}>The game's features that keep counting while it runs</span></div>
          <div class="modes-shots" style="padding-left:26px;grid-template-columns:repeat(auto-fill, minmax(220px, 1fr))">
            ${rules.map((n) => html`<${Check} key=${"k" + n} label=${n} checked=${keepOn.has(n)} disabled=${off} title=${T.keepRule}
                onChange=${(v) => setField("modes", "keep:" + n, v, { flush: true })} />`)}
          </div>
          <div class="small muted">${keepOn.size ? "The ones ticked go on counting; every other feature of the game's waits until this mode ends." : "None ticked: only this mode counts while it runs."}</div>` : null}
        <${Check} label="Can run during the game's own modes" checked=${f.stack} disabled=${off || dis.stack || (f.game_modes || "block") !== "stack"} title=${T.stack} ns="modes" k="f:stack" />
      <//>
      ${(() => {      /* PAD-1401: several of my modes at once - one at a time, or over them as a layer */
        const own = f.game_modes === "own_game";
        const layer = !!f.layer && !own;
        const names = (s.my_modes || []).filter((n) => n !== f.name);
        const inOpts = withValue([{ value: "", label: "any of them" }, ...names.map((n) => ({ value: n, label: n }))], f.inside || "");
        return html`<${Sec} title="My other modes">
          <div class="row wrap">
            <span class="dim nw" title=${T.layer}>With my other modes, it runs</span>
            <${Select} value=${layer ? "layer" : "alone"} disabled=${off} width=${200} title=${T.layer}
              options=${[{ value: "alone", label: "one at a time" }, { value: "layer", label: "over them, as a layer", disabled: own }]}
              onChange=${(v) => setField("modes", "f:layer", v === "layer", { flush: true })} />
            ${layer ? html`
              <span class="dim nw" title=${T.layerPriority}>at priority</span>
              <${Field} ns="modes" k="f:layer_priority" value=${f.layer_priority} disabled=${off} width=${50} title=${T.layerPriority} />
              <span class="dim nw" title=${T.inside}>inside</span>
              <${Select} value=${f.inside || ""} options=${inOpts} ns="modes" k="f:inside" disabled=${off} width=${200} title=${T.inside} />` : null}
          </div>
          ${layer ? html`<div class="row wrap">
            <${Check} label="The ones under it wait while it runs" checked=${f.layer_pause} disabled=${off} title=${T.layerPause} ns="modes" k="f:layer_pause" />
            <${Check} label="The shots are its alone while it runs" checked=${f.layer_shots} disabled=${off} title=${T.layerShots} ns="modes" k="f:layer_shots" />
          </div>` : null}
          <div class="small muted wrap">${own ? "This mode is the whole game: your other modes run over it, as layers."
            : layer ? (f.inside ? `It starts only while ${f.inside} runs, and ends with it.` : "It starts while your other modes run, on top of them.")
            : "While it runs, no other mode of yours starts (unless that one runs over it, as a layer)."}</div>
        <//>`;
      })()}
      <${Sec} title="Ball save" reason=${rs.ball_save}>
        <div class="row wrap">
          <${Check} label="A ball save when it starts, for" checked=${f.start_save} disabled=${bsOff} title=${T.startSave} ns="modes" k="f:start_save" />
          <${Num} k="start_save_s" value=${f.start_save_s} disabled=${bsOff || !f.start_save} width=${64} title=${T.startSave} /><span class="dim">seconds</span>
        </div>
        ${f.multiball && !dis.ball_save ? html`<div class="small muted">A multiball has its own ball save, below.</div>` : null}
      <//>
      ${hide.magnet ? null : html`<${Sec} title="Magnet" reason=${rs.magnet} limit=${lim.magnet}>
        <${Check} label=${`Hold the ball on the magnet when ${prof.magnet_shot ? `the ${prof.magnet_shot}` : "its shot"} is hit`} checked=${f.magnet} disabled=${magOff} title=${T.magnet} ns="modes" k="f:magnet" />
        <div class="row wrap" style="padding-left:26px">
          <span class="dim nw">for</span>
          <${Num} k="magnet_s" value=${f.magnet_s} disabled=${magOff || !f.magnet} width=${64} title=${T.magnet} /><span class="dim">seconds (up to 5)</span>
        </div>
      <//>`}
      ${hide.scoop ? null : html`<${Sec} title="Scoop" reason=${rs.scoop}>
        <${Check} label="Hold a ball that lands in the scoop" checked=${f.scoop} disabled=${scoopOff} title=${T.scoop} ns="modes" k="f:scoop" />
        <div class="row wrap" style="padding-left:26px">
          <span class="dim nw">for</span>
          <${Num} k="scoop_s" value=${f.scoop_s} disabled=${scoopOff || !f.scoop} width=${64} title=${T.scoop} /><span class="dim">seconds (up to 10), then the game kicks it out</span>
        </div>
      <//>`}
      ${hide.coils ? null : html`<${Sec} title="Other mechanisms" reason=${rs.coils}>
        ${(prof.held_coils || []).length ? (prof.held_coils || []).map((c, i) => html`<div key=${c.name || i}>
          <${Check} label=${`Hold the ${c.label}`} checked=${f["coil_on_" + i]} disabled=${coilsOff} title=${T.coils} ns="modes" k=${"f:coil_on_" + i} />
          <div class="row wrap" style="padding-left:26px">
            <span class="dim nw">for</span>
            <${Num} k=${"coil_s_" + i} value=${f["coil_s_" + i]} disabled=${coilsOff || !f["coil_on_" + i]} width=${64} title=${T.coils} /><span class="dim nw">seconds (up to ${c.max_s || 5}),</span>
            <${Select} value=${f["coil_when_" + i]} options=${withValue((prof.mb_on_shots || ["(when it starts)"]).map((x) => ({ value: x, label: x === "(when it starts)" ? x : "on " + x })), f["coil_when_" + i])} ns="modes" k=${"f:coil_when_" + i} disabled=${coilsOff || !f["coil_on_" + i]} width=${180} title=${T.coils} />
          </div>
          <div style="padding-left:26px">
            <${Check} label="Its clock waits until it lets go" checked=${f["coil_wait_" + i]} disabled=${coilsOff || !f["coil_on_" + i]} title=${T.coilWait} ns="modes" k=${"f:coil_wait_" + i} />
          </div>
        </div>`) : null}
        ${(prof.mode_toys || []).slice(0, 1).map((t) => {
          const moves = (t.actions || []).map((a) => ({ value: a, label: a }));
          const toyShots = withValue([{ value: "", label: "(choose a shot)", disabled: true }, ...shots.map((x) => ({ value: x, label: x }))], f.toy_shot);
          return html`<div key=${"toy:" + t.name}>
          <div class="row wrap">
            <${Check} label=${`Move the ${t.label}`} checked=${f.toy_on_start} disabled=${coilsOff} title=${T.toys} ns="modes" k="f:toy_on_start" />
            <${Select} value=${f.toy_move_start} options=${withValue(moves, f.toy_move_start)} ns="modes" k="f:toy_move_start" disabled=${coilsOff || !f.toy_on_start} width=${90} title=${T.toys} />
            <span class="dim nw">as it starts</span>
          </div>
          <div class="row wrap">
            <${Check} label=${`Move the ${t.label}`} checked=${f.toy_on_shot} disabled=${coilsOff} title=${T.toys} ns="modes" k="f:toy_on_shot" />
            <${Select} value=${f.toy_move_shot} options=${withValue(moves, f.toy_move_shot)} ns="modes" k="f:toy_move_shot" disabled=${coilsOff || !f.toy_on_shot} width=${90} title=${T.toys} />
            <span class="dim nw">on every hit of</span>
            <${Select} value=${f.toy_shot || ""} options=${toyShots} ns="modes" k="f:toy_shot" disabled=${coilsOff || !f.toy_on_shot} width=${170} title=${T.toys} />
          </div>
          ${!coilsOff ? html`<div class="small muted">The game puts it back when the mode ends.</div>` : null}
        </div>`; })}
        ${(prof.held_coils || []).length || (prof.mode_toys || []).length ? null : html`<div class="small muted">This game has no other mechanism a mode can hold.</div>`}
      <//>`}
      ${hide.shield ? null : html`<${Sec} title="Shield targets" reason=${rs.shield}>
        <${Check} label="Turn the shield targets toward the player while it runs" checked=${f.shield} disabled=${shieldOff} title=${T.shield} ns="modes" k="f:shield" />
        ${!dis.shield && shieldLive ? html`<div class="small muted" style="padding-left:26px">Only while the game's modes cannot start and ${shieldFeature} does not keep counting: otherwise the game turns them back.</div>` : null}
      <//>`}
      ${hide.building ? null : html`<${Sec} title="The building" reason=${rs.building}>
        <div class="row wrap">
          <span class="dim nw">Move the building to</span>
          <${Select} value=${f.building_floor || BUILDING_NONE} options=${withValue((prof.building_floors || [BUILDING_NONE]).map((x) => ({ value: x, label: x })), f.building_floor)} ns="modes" k="f:building_floor" disabled=${buildingOff} width=${280} title=${T.building} />
        </div>
        <div class="row wrap" style="padding-left:26px">
          <${Select} value=${f.building_shot || "(when it starts)"} options=${withValue((prof.mb_on_shots || ["(when it starts)"]).map((x) => ({ value: x, label: x === "(when it starts)" ? x : "on every hit of " + x })), f.building_shot)} ns="modes" k="f:building_shot" disabled=${buildingOff || !buildingSet} width=${240} title=${T.building} />
        </div>
        ${!dis.building ? html`<div class="small muted">It goes back where it was when the mode ends.</div>` : null}
        ${!dis.building && buildingLive ? html`<div class="small muted">Only while the game's modes cannot start and ${prof.building_rule || "the building locks"} does not keep counting: otherwise it stays where it is.</div>` : null}
      <//>`}
      ${hide.shaker ? null : html`<${Sec} title="Shaker" reason=${rs.shaker}>
        ${shakeRow("start", "Shake the cabinet as it starts")}
        ${shakeRow("shot", "Shake it on every hit of", html`<${Select} value=${f.shake_shot || ""} options=${shakeShots} ns="modes" k="f:shake_shot" disabled=${shakeOff || !f.shake_on_shot} width=${170} title=${T.shaker} />`)}
        ${shakeRow("end", "Shake it as it ends")}
        ${!dis.shaker ? html`<div class="small muted">The operator's Shaker Motor setting still applies: switched off, or no shaker fitted, nothing shakes.</div>` : null}
      <//>`}
      <${Sec} title="Multiball" reason=${rs.multiball}>
        <${Check} label="A multiball: the game serves more balls" checked=${f.multiball} disabled=${mbOff} title=${T.multiball} ns="modes" k="f:multiball" />
        <div class="row wrap">
          <span class="dim nw">Balls come</span>
          <${Select} value=${f.mb_on_shot} options=${mbOnOpts} ns="modes" k="f:mb_on_shot" disabled=${mbIn || !shots.length} width=${180} title=${T.mbOn} />
        </div>
        <div class="row wrap">
          <span class="dim nw">Balls in play</span><${Num} k="balls" value=${f.balls} disabled=${mbIn} width=${56} title=${T.balls} />
          <span class="dim nw" style="margin-left:10px">Ball save</span><${Num} k="ball_save" value=${f.ball_save} disabled=${mbIn} width=${64} title=${T.ballSave} /><span class="dim">seconds</span>
        </div>
        <div class="row wrap">
          <span class="dim nw">Add a ball on</span>
          <${Select} value=${f.add_ball_shot} options=${ballOpts} ns="modes" k="f:add_ball_shot" disabled=${mbIn || !shots.length} width=${180} title=${T.addBall} />
          <span class="dim nw">up to</span><${Num} k="add_ball_max" value=${f.add_ball_max} disabled=${mbIn} width=${56} title=${T.addBall} /><span class="dim nw">times</span>
        </div>
      <//>
      ${hide.wizard ? null : wizSec}
    </div>
    <${Sec} title="Shots that score while it runs"
      extra=${html`<span class="muted small">${on.size} of ${shots.length}</span>
        <${Button} size="xs" kind="ghost" disabled=${off || !shots.length} onClick=${() => call("modes.set_shots", shots)}>All<//>
        <${Button} size="xs" kind="ghost" disabled=${off || !shots.length} onClick=${() => call("modes.set_shots", [])}>None<//>`}>
      ${shots.length ? html`<div class="modes-shots">
        ${shots.map((n) => html`<${Check} key=${n} label=${n} checked=${on.has(n)} disabled=${off}
            onChange=${(v) => setField("modes", "shot:" + n, v, { flush: true })} />`)}
      </div>` : html`<div class="small muted">${s.shots_text || "(no shots)"}</div>`}
    <//>
    <${RecordedGames} name=${f.name} />`;
}

function ShowPage({ s, f, off, dis, rs, labels, files, showClip }) {
  if (dis.show_order) {
    return html`<div class="modes-show-off"><${Reason} text=${rs.show_all} /></div>`;
  }
  const pv = s.preview;
  const scrOff = off || dis.screen;
  const clipOff = off || dis.clip;
  const c2Off = off || dis.clip_both;
  const radio = (name, key, v, label, extra = {}) => html`<${Radio} name=${name} value=${v} label=${label}
    checked=${f[key] === v} disabled=${extra.disabled} title=${extra.title}
    onChange=${(x) => (extra.choose ? call("modes.choose", extra.choose) : setF(key, x, true))} />`;
  return html`<div class="modes-grid2">
    <${Sec} title="Screen" reason=${rs.screen}>
      <${Check} label="Show a screen of its own while it runs" checked=${f.screen} disabled=${scrOff} ns="modes" k="f:screen" />
      <div class="modes-kv">
        <span class="lbl">Title</span>
        <${Field} ns="modes" k="f:screen_title" value=${f.screen_title} disabled=${scrOff} title=${T.screenTitle} placeholder=${f.name} />
        <span class="lbl">Picture</span>
        <div class="row wrap">
          ${radio("m-art", "art_mode", "panel", "A panel in these colors", { disabled: scrOff })}
          ${radio("m-art", "art_mode", "file", "My picture…", { disabled: scrOff, choose: "art" })}
        </div>
        <span class="lbl">Colors</span>
        <div class="row">
          <span class="dim">Panel</span><${Swatch} k="panel_color" value=${f.panel_color} disabled=${scrOff} title="Panel color" />
          <span class="dim" style="margin-left:10px">Title</span><${Swatch} k="title_color" value=${f.title_color} disabled=${scrOff} title="Title color" />
        </div>
      </div>
      ${labels.art ? html`<div class="row small"><span class="dim">${labels.art}</span>
        ${f.art_mode === "file" && !scrOff ? html`<${Button} size="xs" kind="ghost" onClick=${() => call("modes.choose", "art")}>Change…<//>` : null}</div>` : null}
      <div class="thumb modes-preview">${pv && pv.path ? html`<img src=${mediaUrl(pv.path)} alt="The mode's screen" />`
        : pv && pv.text ? html`<span class="small">${pv.text}</span>` : html`<span class="small muted">${f.screen ? "" : "No screen of its own"}</span>`}</div>
      <div class="row small modes-layout">
        <${Button} size="xs" disabled=${scrOff || !f.screen} title=${layoutTip(s)}
          onClick=${() => call("modes.lay_out_screen")}>Lay out on the screen…<//>
        <span class="dim">${placedWords(s, s.screen_laid_out)}</span>
      </div>
    <//>
    <div class="stack" style="gap:14px">
      <${Sec} title="Clip" reason=${rs.clip}>
        <div class="row wrap">
          ${radio("m-clip", "clip", "none", "None", { disabled: clipOff })}
          ${radio("m-clip", "clip", "title", "A title card", { disabled: clipOff })}
          ${radio("m-clip", "clip", "file", "My video…", { disabled: clipOff, choose: "clip" })}
        </div>
        <div class="row">
          <span class="lbl nw">Title card text</span>
          <${Field} ns="modes" k="f:clip_title" value=${f.clip_title} disabled=${clipOff} title=${T.clipTitle} cls="grow" placeholder=${f.name} />
          <${Num} k="clip_seconds" value=${f.clip_seconds} disabled=${clipOff} width=${64} /><span class="dim">seconds</span>
        </div>
        ${labels.clip ? html`<div class="row small"><span class="dim">${labels.clip}</span>
          ${files.clip ? html`<${Button} size="xs" kind="ghost" icon="play" onClick=${() => showClip(files.clip, "Clip")}>Play<//>` : null}
          ${!clipOff ? html`<${Button} size="xs" kind="ghost" onClick=${() => call("modes.choose", "clip")}>Change…<//>` : null}</div>` : null}
        <div class="row wrap">
          <span class="lbl">Plays</span>
          ${radio("m-when", "clip_when", "start", "When it starts", { disabled: clipOff })}
          ${radio("m-when", "clip_when", "end", "When it ends", { disabled: clipOff })}
        </div>
      <//>
      <${Sec} title="Second clip" tipText=${T.secondClip} reason=${rs.clip_both}>
        <div class="row wrap">
          ${[["none", "None"], ["same", "The same clip"], ["title", "A title card"]].map(([v, l]) => radio("m-clip2", "clip_both", v, l, { disabled: c2Off }))}
          ${radio("m-clip2", "clip_both", "file", "My video…", { disabled: c2Off, choose: "clip2" })}
        </div>
        <div class="row">
          <span class="lbl nw">Its title</span>
          <${Field} ns="modes" k="f:clip_both_title" value=${f.clip_both_title} disabled=${c2Off} title=${T.clip2Title} cls="grow" />
          <${Num} k="clip_both_seconds" value=${f.clip_both_seconds} disabled=${c2Off} width=${64} /><span class="dim">seconds</span>
        </div>
        ${labels.clip2 ? html`<div class="row small"><span class="dim">${labels.clip2}</span>
          ${files.clip2 ? html`<${Button} size="xs" kind="ghost" icon="play" onClick=${() => showClip(files.clip2, "Second clip")}>Play<//>` : null}
          ${f.clip_both === "file" && !c2Off ? html`<${Button} size="xs" kind="ghost" onClick=${() => call("modes.choose", "clip2")}>Change…<//>` : null}</div>` : null}
      <//>
      <${Sec} title="On the screen">
        <div class="row wrap">
          <span class="lbl nw" ...${tip(T.restore)}>Screen stays up</span>
          <${Num} k="restore_after" value=${f.restore_after} disabled=${off || dis.show_order} width=${64} title=${T.restore} />
          <span class="dim">seconds after it ends</span>
        </div>
        <div class="row wrap">
          <span class="lbl nw">Display priority</span>
          <${Num} k="priority" value=${f.priority} disabled=${off || dis.show_order} width=${72} title=${T.priority} />
          <span class="small muted">0 = none; it no longer holds the game's displays</span>
        </div>
      <//>
      <${FilmSec} f=${f} off=${off} dis=${dis} rs=${rs} labels=${labels} />
    </div>
  </div>`;
}

function FilmSec({ off, dis, rs, labels, only }) {
  const btn = (take, text) => html`<${Button} size="sm" icon="film" disabled=${off || dis["film_" + take]} title=${T.film}
    onClick=${() => call("modes.film_open", take)}>${text}<//>`;
  return html`<${Sec} title="Cut from a video" tipText=${T.film} reason=${rs.film}>
    <div class="row wrap">
      <span class="dim">From a video file:</span>
      ${!only || only === "clip" ? btn("clip", "Clip…") : null}
      ${!only || only === "sound" ? btn("sound", "Sound…") : null}
      ${!only || only === "still" ? btn("still", "Picture…") : null}
    </div>
    <div class="small muted wrap">${labels.film || ""}</div>
  <//>`;
}

// PAD-418: the game's own light shows, grouped by the port's kind for them, for a pick list (none first; a name
// the title does not have stays shown as it is, so the problem line can name it)
const SHOW_KINDS = [["flashy", "Flashy (a start)"], ["subdued", "Subdued (an end)"], ["accent", "Accent (a moment)"]];
// PAD-1476: and the shows the game's own modes start (s.mode_shows, read off the card: "#211"), grouped by the mode
function showOptions(shows, value, modeShows = [], pick = null) {
  const out = [{ value: "(none)", label: "(none)" }];
  for (const [kind, words] of SHOW_KINDS)
    for (const x of shows.filter((y) => y.kind === kind)) out.push({ value: x.name, label: `${x.name} (${x.secs} s)`, group: words });
  for (const x of modeShows) out.push({ value: x.value, label: `${x.label}${x.checked === false ? " (not checked on this game)" : ""}`, group: `From ${x.group}` });
  // PAD-1475 reopened: a number the lists do not have goes in the number box beside it (useShowNumber)
  if (value && value !== "(none)" && !shows.some((x) => x.name === value) && !modeShows.some((x) => x.value === value)
      && !(pick && pick.max && /^#\d+$/.test(value)))
    out.push({ value, label: /^#\d+$/.test(value) ? `Light show ${value.slice(1)}` : `${value} (not on this game)` });
  return out;
}

// PAD-1475 reopened: one of the Lights page's show picks, with Another, by its number
function ShowSelect({ k, value, shows, ms, pick, disabled }) {
  const n = useShowNumber(value, showOptions(shows, value, ms, pick), pick, (v) => setF(k, v, true));
  return html`<div class="row wrap" style="gap:6px">
    <${Select} value=${n.sel} options=${n.opts} onChange=${n.onSel} disabled=${disabled} width=${240} sm />${disabled ? null : n.box}</div>`;
}

function LightsPage({ s, f, off, dis, rs }) {
  const lOff = off || dis.lights;
  const shows = (s.profile || {}).game_shows || [];
  const ms = s.mode_shows || [];                                   // PAD-1476: the game's own modes' shows
  const sOff = off || dis.shows;
  return html`<div class="modes-grid2">
    <${Sec} title="Sweep the playfield" reason=${rs.lights}>
      <${Check} label="Sweep the playfield in a color while it runs" checked=${f.lights} disabled=${lOff} ns="modes" k="f:lights" />
      <div class="row"><span class="lbl">Color</span><${Swatch} k="light_color" value=${f.light_color} disabled=${lOff} title="Light color" />
        <span class="mono small muted">${f.light_color}</span></div>
      <${Check} label="Advanced" checked=${f.advanced} disabled=${lOff} title=${T.raw} ns="modes" k="f:advanced" />
      ${f.advanced ? html`<div class="modes-kv">
        <span class="lbl">On command</span><${Field} ns="modes" k="f:light_on_raw" value=${f.light_on_raw} disabled=${lOff} mono />
        <span class="lbl">Off command</span><${Field} ns="modes" k="f:light_off_raw" value=${f.light_off_raw} disabled=${lOff} mono />
      </div>` : null}
    <//>
    <${Sec} title="The shots that score" reason=${rs.lit_shots}>
      <div class="row wrap">
        <${Check} label="Light the shots that score" checked=${f.light_shots_on} disabled=${off || dis.lit_shots} title=${T.lit} ns="modes" k="f:light_shots_on" />
        <${Swatch} k="light_shots_color" value=${f.light_shots_color} disabled=${off || dis.lit_shots} title="Color of the lit shots" />
        <${Select} value=${f.light_shots_pattern} options=${PATTERNS.includes(f.light_shots_pattern) ? PATTERNS : [f.light_shots_pattern, ...PATTERNS]}
          ns="modes" k="f:light_shots_pattern" disabled=${off || dis.lit_shots} width=${110} sm />
      </div>
      ${dis.lit_shots ? null : html`<div class="small muted wrap">${T.lit}</div>`}
    <//>
    <${Sec} title="The game's light shows" tipText=${T.gameShows} reason=${rs.shows}>
      <div class="modes-kv">
        <span class="lbl">When it starts</span><${ShowSelect} k="show_start" value=${f.show_start} shows=${shows} ms=${ms} pick=${s.show_pick} disabled=${sOff} />
        <span class="lbl">When it ends</span><${ShowSelect} k="show_end" value=${f.show_end} shows=${shows} ms=${ms} pick=${s.show_pick} disabled=${sOff} />
        <span class="lbl">When a shot is hit</span><${ShowSelect} k="show_hit" value=${f.show_hit} shows=${shows} ms=${ms} pick=${s.show_pick} disabled=${sOff} />
      </div>
      ${dis.shows ? null : html`<div class="small muted wrap">${T.gameShows}</div>`}
    <//>
  </div>`;
}

// PAD-1637: each of the mode's own sounds can have a file of its own for each MUSIC MODE the operator picks
function OwnByMode({ om, off }) {
  const [open, setOpen] = useState(false);
  const rows = (om && om.rows) || [], cols = (om && om.modes) || [];
  if (!rows.length) return null;
  const n = rows.reduce((k, r) => k + Object.keys(r.files || {}).length, 0);
  return html`<${Sec} title="By music mode">
    <div class="row wrap" style="gap:8px">
      <${Button} size="sm" kind=${open ? "" : "ghost"} icon="wave" disabled=${off} onClick=${() => setOpen(!open)}
        title="Give the mode's own sounds a file of their own for each MUSIC MODE the operator can pick in the service menu.">${n ? `By music mode (${n}) ✓` : "By music mode…"}<//>
      <span class="small dim wrap">${n ? `${n} of its sounds change with the MUSIC MODE. A music mode with no file of its own plays the sound above.` : "Let its sounds change with the MUSIC MODE the operator picks, as the game's own music does with music mode files on the Audio tab."}</span>
    </div>
    ${open ? html`<table class="sg-table" style="margin-top:6px">
      <thead><tr><th>Sound</th><th>Mode 1</th>${cols.map((c) => html`<th key=${c.m}>${c.m}: ${c.name}</th>`)}</tr></thead>
      <tbody>${rows.map((r) => html`<tr key=${r.key}>
        <th>${r.label}</th>
        <td class="small dim" style="overflow:hidden; text-overflow:ellipsis; white-space:nowrap">${r.plain || "nothing"}</td>
        ${cols.map((c) => { const fl = (r.files || {})[String(c.m)]; return html`<td key=${c.m}><div class="row" style="gap:2px; flex-wrap:nowrap">
          <${Button} size="xs" kind=${fl ? "" : "ghost"} disabled=${off} onClick=${() => call("modes.choose_own_mode", r.key, c.m, false)}
            title=${fl ? `${r.label} in music mode ${c.m} (${c.name}): ${fl}. Choose another.` : `A sound of its own for "${r.label}" while MUSIC MODE is ${c.m} (${c.name}). Without one it plays mode 1's.`}>${fl ? "✓ Set" : "Choose…"}<//>
          ${fl ? html`<${Button} size="xs" kind="ghost" icon="x" disabled=${off} title=${`Music mode ${c.m} plays mode 1's again.`}
            onClick=${() => call("modes.choose_own_mode", r.key, c.m, true)} />` : null}
        </div></td>`; })}
      </tr>`)}</tbody>
    </table>` : null}
    ${open ? html`<div class="small muted wrap">${(om && om.off) || "Each music mode's file plays in place of mode 1's while the operator's MUSIC MODE is set to it, each on a stock call of its own. Name the modes, or add more, on the Audio tab."}</div>` : null}
  <//>`;
}

function SoundsPage({ s, f, off, dis, rs, lim, labels, files }) {
  const prof = s.profile || {};
  const choices = prof.callouts || [];
  const pickMenu = (e, i) => openMenu(e.currentTarget, choices.length
    ? choices.map((c) => ({ label: c.label, onClick: () => setF("callout_id_" + i, String(c.number), true) }))
    : [{ label: prof.callouts_none || "(no callouts measured: type an id)", disabled: true }]);
  const own = [["sound_start", "start_sound_mode", "When it starts"], ["sound_shot", "shot_sound_mode", "On a scoring shot"],
               ["music", "music_mode", "Music underneath"]];
  return html`<div class="modes-grid2">
    <div class="stack" style="gap:14px">
      <${Sec} title="Sound" reason=${rs.sound} note=${rs.sound_limit}>
        <${Check} label="Count down the last seconds in the game's own voice" checked=${f.countdown} disabled=${off || dis.countdown} ns="modes" k="f:countdown" />
        <div class="row wrap">
          <span class="lbl nw">${f.starts_kind === "with_game" ? "When it ends" : "When time is up"}</span>
          <${Radio} name="m-end" value="game" label="The game's own call" checked=${f.end_mode === "game"} disabled=${off || dis.end_game} onChange=${(v) => setF("end_mode", v, true)} />
          <${Radio} name="m-end" value="file" label="My sound…" checked=${f.end_mode === "file"} disabled=${off || dis.own_sound} onChange=${() => call("modes.choose", "end")} />
        </div>
        ${labels.sound ? html`<div class="row small"><span class="dim">${labels.sound}</span><${PlayButton} path=${files.end} />
          ${f.end_mode === "file" && !(off || dis.own_sound) ? html`<${Button} size="xs" kind="ghost" onClick=${() => call("modes.choose", "end")}>Change…<//>` : null}</div>` : null}
        ${rs.sound_unheard ? html`<div class="modes-reason small">${rs.sound_unheard}</div>` : null}
      <//>
      <${Sec} title="Sounds of its own" reason=${rs.own_extra}>
        <div class="modes-kv top">
          ${own.map(([attr, mv, words]) => { const offA = off || dis.own_extra || (attr === "music" && dis.own_music); return html`
            <span class="lbl">${words}</span>
            <div class="stack" style="gap:2px">
              <div class="row wrap">
                <${Radio} name=${"m-" + attr} value="none" label="Nothing" checked=${f[mv] !== "file"} disabled=${offA} onChange=${(v) => setF(mv, v, true)} />
                <${Radio} name=${"m-" + attr} value="file" label="My sound…" checked=${f[mv] === "file"} disabled=${offA} onChange=${() => call("modes.choose", attr)} />
              </div>
              ${attr === "sound_shot" ? html`<div class="row"><span class="dim nw">on every</span><${Num} k="sound_shot_every" value=${f.sound_shot_every} disabled=${off || dis.own_extra} width=${64} /><span class="dim nw">scoring shot(s)</span></div>` : null}
              ${labels[attr] ? html`<div class="row small"><span class="dim">${labels[attr]}</span><${PlayButton} path=${files[attr]} />
                ${!offA ? html`<${Button} size="xs" kind="ghost" onClick=${() => call("modes.choose", attr)}>Change…<//>` : null}</div>` : null}
              ${attr === "music" ? html`<${Reason} text=${rs.own_music} limit=${lim.own_music} />` : null}
            </div>`; })}
        </div>
        ${dis.own_extra ? null : html`<div class="small muted wrap">Each plays in place of a stock call the game never makes. Write puts them on the card, and names any it cannot carry.</div>`}
      <//>
      <${OwnByMode} om=${s.own_modes} off=${off || dis.own_extra} />
    </div>
    <div class="stack" style="gap:14px">
      <${Sec} title="Callouts" tipText=${T.callouts}>
        ${[0, 1, 2, 3].map((i) => html`<div class="row" key=${i}>
          <span class="dim">at</span><${Num} k=${"callout_secs_" + i} value=${f["callout_secs_" + i]} disabled=${off} width=${68} />
          <span class="dim nw">s left, callout</span>
          <${Field} ns="modes" k=${"f:callout_id_" + i} value=${f["callout_id_" + i]} disabled=${off} width=${84} sm mono />
          <${Button} size="xs" iconRight="down" disabled=${off} onClick=${(e) => pickMenu(e, i)}>Pick<//>
        </div>`)}
        <div class="small muted wrap">${T.callouts}</div>
      <//>
      <${FilmSec} off=${off} dis=${dis} rs=${rs} labels=${labels} only="sound" />
    </div>
  </div>`;
}

// PAD-1479: online co-op - what this mode adds to the game's online counts, sent with each game's report
const ONLINE_ROWS = [["start", "As it starts"], ["shot", "On every hit of"], ["won", "When it is won"], ["end", "As it ends"]];
function OnlineCounts({ f, off, shots }) {
  const withValue = (list, v) => (v && !list.some((o) => o.value === v) ? [{ value: v, label: v }, ...list] : list);
  const shotOpts = withValue([{ value: "", label: "(choose a shot)", disabled: true }, ...shots.map((x) => ({ value: x, label: x }))], f.online_shot);
  return html`<${Sec} title="Online co-op counts">
    ${ONLINE_ROWS.map(([when, label]) => html`<div key=${when}>
      <div class="row wrap">
        <${Check} label=${label.replace(/, add$/, "")} checked=${f["online_on_" + when]} disabled=${off} title=${T.online} ns="modes" k=${"f:online_on_" + when} />
        ${when === "shot" ? html`<${Select} value=${f.online_shot || ""} options=${shotOpts} ns="modes" k="f:online_shot"
          disabled=${off || !f.online_on_shot} width=${170} title=${T.online} />` : null}
      </div>
      <div class="row wrap" style="padding-left:26px">
        <span class="dim nw">add</span>
        <${Num} k=${"online_n_" + when} value=${f["online_n_" + when]} disabled=${off || !f["online_on_" + when]} width=${56} title=${T.online} />
        <span class="dim nw">to</span>
        <${Field} ns="modes" k=${"f:online_count_" + when} value=${f["online_count_" + when] || ""} disabled=${off || !f["online_on_" + when]}
          width=${160} mono placeholder="rescued" maxLength=${23} title=${T.online} />
      </div>
    </div>`)}
    <div class="small muted wrap">${T.online}</div>
  <//>`;
}

function ScoringPage({ s, f, off }) {
  const prof = s.profile || {};
  const shots = prof.shots || [];
  const awards = s.awards || {};
  return html`<div class="modes-grid2">
    <div class="stack" style="gap:14px">
      <${Sec} title="First shot pays">
        <div class="row"><${Field} ns="modes" k="f:award" value=${f.award} disabled=${off} width=${160} mono title=${T.award} /><span class="dim">points</span></div>
        <div class="small muted wrap">${T.award}</div>
      <//>
      <${Sec} title="Award ladder">
        <div class="row wrap">
          <${Radio} name="m-ladder" value="rising" label="Rising" checked=${f.award_ladder === "rising"} disabled=${off} title=${T.rising} onChange=${(v) => setF("award_ladder", v, true)} />
          <${Radio} name="m-ladder" value="fixed" label="Fixed" checked=${f.award_ladder === "fixed"} disabled=${off} title=${T.fixed} onChange=${(v) => setF("award_ladder", v, true)} />
        </div>
      <//>
      <${OnlineCounts} f=${f} off=${off} shots=${shots} />
    </div>
    <${Sec} title="Points per shot">
      ${shots.length ? html`<div class="modes-points">
        ${shots.map((n) => html`<label class="lbl ellip" key=${"l" + n} title=${n}>${n}</label>
          <${Field} key=${"f" + n} ns="modes" k=${"award:" + n} value=${awards[n] || ""} disabled=${off} sm mono placeholder="usual" title=${T.pointsFor(n)} />`)}
      </div>` : html`<div class="small muted">(no shots)</div>`}
      <div class="small muted wrap">${T.penalty}</div>
    <//>
  </div>`;
}

// ------------------------------------------------------------------ the editor
function Editor({ s, showClip }) {
  const [page, setPage] = useStored("pad.modes.page", "mode");
  const pane = useEnter(page);
  useTurn((token) => !token.blocks && turnTo(PAGES.map(([k]) => k), page, setPage, () => rowsOf("modes", token.keys).length));   // PAD-2671
  const f = s.form || {};
  const off = !s.editor_on;
  const dis = s.dis || {};
  const rs = s.reasons || {};
  const lim = s.limits || {};
  const labels = s.labels || {};
  const files = s.files || {};
  const ready = !!s.ready;
  const fixPages = new Set(s.fix_pages || []);
  const saveWords = s.no_port ? "" : s.save_state === "editing" ? "Saving…"
    : s.save_state === "saved" ? (s.write_waits ? "Saved · Write carries it after a Try it" : "Saved · put on the card by Write") : "";
  const handOff = handsOver(f, dis);                                           // PAD-436
  const offPages = new Set(handOff ? ["show", "lights", "sounds", "scoring"] : dis.show_order ? ["show"] : []);
  const props = { s, f, off, dis, rs, lim, labels, files, showClip };
  const P = { mode: ModePage, show: ShowPage, lights: LightsPage, sounds: SoundsPage, scoring: ScoringPage, notes: SternNotes }[page] || ModePage;
  const offTip = handOff ? "This mode is the game's own mini-wizard: nothing on this page is used."
    : "Nothing on this page works on this game yet: the page says why.";
  return html`<section class="card modes-editor">
    <div class="hd">
      <span class="h2 ellip">${f.name || "—"}</span>
      ${s.status ? html`<span class=${cx("chip", ready ? "ok" : "warn")}><span class="dot"></span>${ready ? "Ready to build" : s.no_port ? "Read-only" : "To fix"}</span>` : null}
      <span class="sp"></span>
      <span class="small muted">${saveWords}</span>
    </div>
    ${s.status && s.status !== "Ready to build." ? html`<div class=${cx("modes-status", s.no_port || ready ? "info" : "warn")} role="status">${s.status}</div>` : null}
    <div class="pages" role="tablist">
      ${PAGES.map(([k, l]) => html`<button type="button" role="tab" aria-selected=${page === k} class=${cx(page === k && "on", offPages.has(k) && "off")} onClick=${() => setPage(k)}
        ...${tip(fixPages.has(k) ? "What the line above says to fix is on this page." : offPages.has(k) ? offTip : "")}>${l}${fixPages.has(k) ? html`<span class="m" aria-label="to fix">•</span>` : null}</button>`)}
    </div>
    <div class="bd modes-editor-bd" ref=${pane}>${handOff && page !== "mode" && page !== "notes"
      ? html`<div class="modes-show-off"><${Reason} text=${`This mode is the game's own ${f.game_wizard}: when it starts, the player gets the game's mode, with its own screens, lights, sounds and award, so nothing on this page is used. The Mode page sets it.`} /></div>`
      : html`<${P} ...${props} />`}</div>
  </section>`;
}

// A mode made of blocks (PAD-232): its views, and the C it makes. PAD-612: each view is a tab over the one program
// (David, 2026-10-18: "switch visualizations at any point and not be beholden to one or another"), with one Undo and
// Redo for the mode beside the tabs; switching never converts or asks.
// PAD-614: Rule cards, Story, Script, Shot table, Timeline and Node graph (PAD-611's plan, steps 3-6).
const BLOCKS_PAGES = [["blocks", "Blocks", "The mode's rules as snapped blocks, with its settings.", BlocksEditor],
  ["cards", "Rule cards", "Each rule as a card that reads When … Then, with a choice in every blank.", RuleCardsView],
  ["story", "Story", "The mode's life: what starts it, what each rule does while it waits and while it runs, and what ends it.", StoryView],
  ["playfield", "Playfield", "The game's playfield with the mode's lit shots: press a shot to see and change what it does.", PlayfieldView],
  ["shows", "Light shows", "The mode's own light shows: made step by step from a ready-made one or blank, played on the playfield picture, run by name from any rule.", LightShowsView],   // PAD-646
  ["table", "Shot table", "One row per shot, one column for each time it can count: what every shot does, and which do nothing yet.", ShotTableView],
  ["timeline", "Timeline", "The mode's clock as a track: what happens at its start, at each moment and at its end.", TimelineView],
  ["graph", "Node graph", "Every rule wired to the variables and timers it shares with the others.", NodeGraphView],
  ["script", "Script", "The same mode as text, to type: it goes to blocks and back with nothing lost.", ScriptView],
  ["c", "C it makes", "What Try it and Write build: the C the blocks make, to read.", null],
  ["notes", "Notes", NOTES_TIP, SternNotes]];   // PAD-2221

// PAD-2221: the open mode's own notes (notes.md in its folder), on every kind of mode's tab strip
function SternNotes({ s }) {
  const n = s.notes || {};
  return html`<${NotesPage} id=${n.slug || ""} text=${n.text || ""} save=${(text, slug) => call("modes.notes_save", text, slug || "")} />`;
}

function BlocksPane({ s }) {
  const c = s.code || {};
  const b = c.blocks || {};
  const ready = c.status === "Ready to build.";
  const [full, onFull] = useFull(b.program ? c.slug : "");   // PAD-2570
  return html`<section class=${cx("card modes-editor bk-pane", full && "bk-full")}>
    <div class="hd">
      <span class="h2 ellip">${c.name}</span><span class="pill bk-pill" title="Made of blocks">Blocks</span>
      ${c.status ? html`<span class=${cx("chip", ready ? "ok" : "warn")}><span class="dot"></span>${ready ? "Ready to build" : "To fix"}</span>` : null}
      <span class="sp"></span><span class="small muted ellip">${b.summary || ""}</span>
    </div>
    ${c.status && !ready ? html`<div class="modes-status warn">${c.status}</div>` : null}
    ${c.error || b.error ? html`<div class="modes-status warn">${c.error || b.error}</div>` : null}
    ${b.program ? html`<${BlocksViews} s=${s} c=${c} full=${full} onFull=${onFull} key=${c.slug} />` : null}
  </section>`;
}

function BlocksViews({ s, c, full, onFull }) {
  const [stored, setPage] = useStored("pad.modes.blockspage", "blocks");
  const page = BLOCKS_PAGES.some(([k]) => k === stored) ? stored : "blocks";
  const View = BLOCKS_PAGES.find(([k]) => k === page)[3];
  const pg = useModeProgram(c, s.project || "");
  const pane = useEnter(page);
  useTurn((token) => token.blocks && setPage("blocks"));             // PAD-2671
  return html`<div class="bk-views row">
      <div class="pages" role="tablist">
        ${BLOCKS_PAGES.map(([k, l, t]) => html`<button type="button" role="tab" aria-selected=${page === k} class=${page === k ? "on" : ""}
          title=${t} onClick=${() => setPage(k)}>${l}</button>`)}
      </div>
      <${ProgramBar} pg=${pg} c=${c} name=${c.name} full=${full} onFull=${onFull}
        saved=${(s.tryit || {}).takes ? "Saved · the running game gets it" : undefined} />
    </div>
    <div class="bd modes-editor-bd bk-pane-bd" ref=${pane}>
      ${View ? html`<${View} s=${s} c=${c} pg=${pg} />` : html`<${BlocksCode} c=${c} View=${CodeView} />`}
    </div>`;
}

function CodePane({ s }) {
  const [page, setPage] = useStored("pad.modes.codepage", "code");
  const pane = useEnter(page);
  const c = s.code || {};
  const ready = c.status === "Ready to build.";
  return html`<section class="card modes-editor">
    <div class="hd">
      <span class="h2 ellip">${c.name}</span><span class="pill" title="Written in C">C</span>
      ${c.status ? html`<span class=${cx("chip", ready ? "ok" : "warn")}><span class="dot"></span>${ready ? "Ready to build" : "To fix"}</span>` : null}
      <span class="sp"></span><span class="small muted">A mode written in C</span>
    </div>
    ${c.status && !ready ? html`<div class="modes-status warn">${c.status}</div>` : null}
    ${c.error ? html`<div class="modes-status warn">${c.error}</div>` : null}
    <div class="pages" role="tablist">
      ${[["code", "Code", ""], ["assets", "Assets", ""], ["notes", "Notes", NOTES_TIP]].map(([k, l, t]) => html`<button type="button" role="tab" aria-selected=${page === k} class=${page === k ? "on" : ""} title=${t || undefined} onClick=${() => setPage(k)}>${l}</button>`)}
    </div>
    <div class="bd modes-editor-bd" ref=${pane}>
      ${page === "notes" ? html`<${SternNotes} s=${s} />` : page === "code" ? html`
        <div class="kv">
          <span class="k">Source</span><span class="mono small ellip" title=${c.source}>${c.source}</span>
          <span class="k">Test trigger</span><span class="mono small">${c.trigger || "(none: its folder name is not a trigger name; use letters, digits and _)"}</span>
          <span class="k">Summary</span><span class="small">${c.summary || ""}</span>
        </div>
        <div class="row wrap">
          <${Button} icon="edit" title="Open it in the editor your computer uses for .c files" onClick=${() => call("modes.open_code")}>Open ${c.slug}.c in my editor<//>
          <${Button} icon="file" onClick=${() => call("modes.open_sdk_doc")}>Open MODE_SDK.md<//>
        </div>
        <${Note}>${s.code_words}<//>
        <div class="small muted wrap">${T.codeMode}</div>
        <${CEditor} c=${c} key=${c.slug} />`
      : html`
        <div class="kv">
          <span class="k">Runs for</span><span>${c.seconds != null ? c.seconds + " seconds" : ""}</span>
          <span class="k">Screen</span><span>${c.screen ? (c.screen_art ? "its own, with its picture " + c.screen_art : "its own panel") : "none"}
            ${c.screen && !c.screen_art ? html` <span class="swatch" style=${`background:${c.panel_color};width:14px;height:14px;vertical-align:-2px`}></span> <span class="swatch" style=${`background:${c.title_color};width:14px;height:14px;vertical-align:-2px`}></span>` : null}</span>
          <span class="k">Clip</span><span class="row">${c.clip || "none"}${c.files && c.files.clip ? html`<${Button} size="xs" kind="ghost" icon="play" onClick=${() => s._showClip(c.files.clip, c.name)}>Play<//>` : null}</span>
          <span class="k">Music</span><span class="row">${c.music || "none"}<${PlayButton} path=${c.files && c.files.music} /></span>
          ${c.game_modes ? html`<span class="k">The game's modes</span><span class="small wrap">${c.game_modes}</span>` : null}
        </div>
        ${c.files && c.files.art ? html`<div class="thumb modes-preview"><img src=${mediaUrl(c.files.art)} alt="The mode's picture" /></div>` : null}
        ${c.screen ? html`<div class="row small modes-layout">
          <${Button} size="xs" title=${layoutTip(s)}
            onClick=${() => call("modes.lay_out_screen", c.slug)}>Lay out on the screen…<//>
          <span class="dim">${placedWords(s, c.laid_out)}</span></div>` : null}
        ${(c.calls || []).length ? html`<div class="stack" style="gap:2px"><span class="lbl">Calls</span>
          ${c.calls.map((x) => html`<div class="row small" key=${x.cue}><span class="mono">${x.cue}</span><span class="dim">${x.wav}</span><span class="muted">priority ${x.priority}</span><${PlayButton} path=${x.path} /></div>`)}</div>` : null}
        ${c.describe ? html`<div class="small muted wrap">${c.describe}</div>` : null}`}
    </div>
  </section>`;
}

// ------------------------------------------------------------------ one of the game's own modes
// Its numbers (timer, shot counts, awards), each with the game's own value, a new value,
// Set and Stock. A number the app cannot change is greyed with the reason. The same
// backend as "The game's own timers and awards" (stock_modes stage / unstage; an operator
// setting is staged for the Defaults tab too).
function GameRow({ r }) {
  const [val, setVal] = useState(r.current || "");
  useEffect(() => { setVal(r.current || ""); }, [r.current, r.key]);
  const same = String(val).replace(/[,\s]/g, "") === String(r.current || "").replace(/[,\s]/g, "");
  const set = () => { if (String(val).trim() && !same) call("modes.game_set", r.key, val); };
  return html`<div class=${cx("modes-gm-row", r.readonly && "readonly", r.changed && "changed")}>
    <div class="modes-gm-what">
      <span class="lbl">${r.number}</span>
      <span class="small muted" ...${tip(r.hint || r.where)}>${r.where}</span>
    </div>
    <div class="modes-gm-stock small"><span class="dim">Stock</span> <span class="mono">${r.stock}</span></div>
    ${r.readonly ? html`<div class="modes-gm-why small" ...${tip(r.hint)}>${r.why}</div>`
      : html`<div class="row modes-gm-edit" onKeyDown=${(e) => { if (e.key === "Enter") set(); }}>
          <${Field} value=${val} onChange=${setVal} mono sm width=${120} title=${r.hint} />
          <${Button} size="sm" kind="primary" disabled=${!String(val).trim() || same} onClick=${set}>Set<//>
          <${Button} size="sm" disabled=${!r.changed} title="Put this number back to the game's own value."
            onClick=${() => call("modes.game_stock", r.key)}>Stock<//>
          ${r.changed ? html`<${Chip} kind="acc" sm>changed<//>` : null}
        </div>`}
  </div>`;
}

// Shots: the "counts as" rows of THIS mode (item 160; the project's modes/stock.json holds
// every mode's), an Add row, and Remove on each.
function CountsAsSec({ s, g }) {
  const st = s.remap || {};
  const shots = st.shots || [];
  const mine = (st.rows || []).filter((r) => r.rule === g.id);
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const [how, setHow] = useState("instead of");
  useEffect(() => {
    if (!from && shots.length) setFrom(shots[0]);
    if (!to && shots.length > 1) setTo(shots[1]);
  }, [shots.length]);
  const note = st.note && (st.sel == null || mine.some((r) => r.i === st.sel)) ? st.note : "";
  return html`<${Sec} title="Shots" tipText=${T.countsAs}>
    ${!st.on ? html`<div class="small muted wrap">${st.msg}</div>` : html`
      <div class="small muted wrap">A shot of your choosing can count as one of this mode's own while it runs, or take its place.</div>
      ${mine.length ? html`<div class="stack" style="gap:4px">${mine.map((r) => html`<div class="row modes-ca-row" key=${r.i}>
          <span><b>${r.from}</b> <span class="dim">${r.verb || "counts as"}</span> <b>${r.to}</b></span>
          ${r.problem ? html`<${Chip} kind="warn" sm title=${r.problem}>cannot be written<//>` : null}
          <span class="grow"></span>
          <${Button} size="xs" kind="ghost" icon="trash" title="Take this row out."
            onClick=${() => call("modes.remap_delete", r.i)}>Remove<//>
        </div>`)}</div>` : html`<div class="small dim">No shot counts as another here: the mode plays as it always did.</div>`}
      <div class="row wrap">
        <${Select} sm width=${160} value=${from} onChange=${setFrom} options=${shots} title="The shot the player makes." />
        <${Select} sm width=${110} value=${how} onChange=${setHow} options=${["instead of", "counts as"]}
          title="Instead of: the mode's own shot no longer counts while yours stands in for it. Counts as: both count." />
        <${Select} sm width=${160} value=${to} onChange=${setTo} options=${shots} title="The mode's own shot it stands in for." />
        <${Button} size="sm" disabled=${!from || !to} onClick=${() => call("modes.remap_add", g.id, from, to, how === "instead of")}>Add<//>
      </div>
      ${note ? html`<div class="small muted wrap">${note}</div>` : null}`}
  <//>`;
}

// Advanced: this mode's shot handling rewritten in C (item 161), or where its rewrite is.
function RewriteSec({ s, g }) {
  const st = s.rewrite || {};
  const row = (st.rows || []).find((r) => r.id === g.id);
  const note = st.note && st.sel === g.id ? st.note : "";
  return html`<${Sec} title="Advanced" tipText=${T.rewrite}>
    ${!st.on || !row ? html`<div class="small muted wrap">${st.msg || "This card's port does not let this mode be rewritten."}</div>`
      : row.slug ? html`<div class="row wrap">
          <span><span class="pill">C</span> Its shots are rewritten by <span class="mono">modes/${row.slug}/${row.slug}.c</span></span>
          <${Button} size="sm" onClick=${() => call("modes.select", row.slug, "code")}>Open it<//>
        </div>`
      : html`<div class="row wrap">
          <${Button} icon="edit" disabled=${!row.template} title=${row.template ? T.rewrite : row.status}
            onClick=${() => call("modes.rewrite_new", g.id)}>Rewrite this mode's shots in C…<//>
          ${!row.template ? html`<span class="small muted">${row.status}</span>` : null}
        </div>`}
    ${note ? html`<div class="small muted wrap">${note}</div>` : null}
  <//>`;
}

// PAD-1064: what the app reads off the game program about one of its own modes - what starts it, the clips and the
// sounds its own code plays - read-only (there is no source to show: the game's modes are compiled into it).
// PAD-1475: and the light shows it starts, named where the app knows the show, else by the game's number
function HowSec({ h, onClip }) {
  const starts = h.starts || [], clips = h.clips || [], sounds = h.sounds || [], shows = h.shows || [];
  // PAD-1274: a clip with an extracted file plays on a click, Previous / Next walk the mode's other clips
  const playable = clips.filter((c) => c.path);
  const clipEl = (c) => (c.path && onClip
    ? html`<button type="button" key=${c.key} class="modes-how-clip mono link" ...${tip(c.tip)}
        onClick=${() => onClip(playable, playable.indexOf(c))}><${Icon} name="play" /> ${c.text}</button>`
    : html`<span key=${c.key} class="modes-how-clip mono" ...${tip(c.tip)}>${c.text}</span>`);
  return html`<${Sec} title="How it works" tipText=${h.note}>
    <div class="modes-how">
      <div class="modes-how-k">What starts it</div>
      ${starts.length ? html`<ul class="modes-how-list">${starts.map((t) => html`<li key=${t}>${t}</li>`)}</ul>`
        : html`<div class="small muted">The app did not find what starts it in the game program.</div>`}
      ${h.unread ? html`<div class="small muted">${h.unread}</div>` : html`
        <div class="modes-how-k">Clips it plays <span class="muted">(${clips.length || "none found"})</span></div>
        ${clips.length ? html`<div class="modes-how-clips">${clips.map(clipEl)}</div>` : null}
        ${h.clips_more ? html`<div class="small muted">${h.clips_more}</div>` : null}
        <div class="modes-how-k">Sounds and callouts it plays <span class="muted">(${sounds.length || "none found"})</span></div>
        ${sounds.length ? html`<ul class="modes-how-list">${sounds.map((x) => html`<li key=${x.key} ...${tip(x.tip)}>
          ${x.path ? html`<${PlayButton} path=${x.path} />` : null} <b>${x.text}</b>${x.name ? html` <span class="muted">${x.name}</span>` : null}</li>`)}</ul>` : null}
        ${h.sounds_more ? html`<div class="small muted">${h.sounds_more}</div>` : null}
        <div class="small muted wrap">${h.sounds_note}</div>
        <div class="modes-how-k">Light shows it plays <span class="muted">(${shows.length || "none found"})</span></div>
        ${shows.length ? html`<ul class="modes-how-list">${shows.map((x) => html`<li key=${x.key} ...${tip(x.tip)}>
          ${x.named ? html`<b>${x.text}</b> <span class="muted">show ${x.num}</span>` : x.text}</li>`)}</ul>` : null}
        ${h.shows_more ? html`<div class="small muted">${h.shows_more}</div>` : null}
        ${h.shows_note ? html`<div class="small muted wrap">${h.shows_note}</div>` : null}`}
    </div>
  <//>`;
}

// PAD-1537: an intro and an outro of the player's own for one of the game's modes - a mode of theirs that runs with it
function IntroOutroSec({ g }) {
  const f = g.follow;
  const mine = f.mine || [];
  const ends = f.ends === "stop" ? "and its end clip and sound when the game's mode ends, completed or not"
    : f.ends === "completed" ? "and its end clip and sound when the player completes it, or when its own clock runs out (the app cannot see this mode end any other way on this build)"
    : "and its end clip and sound when its own clock runs out (the app cannot see this mode end on this build)";
  return html`<${Sec} title="Intro and outro">
    <div class="small muted wrap">A video and a sound of your own as ${g.name} starts, and another as it ends. The game's mode plays as always. While your sound plays, the game's music is turned down; where the game shows a clip of its own as the mode starts or ends, yours plays in its place, under the game's own words.</div>
    ${mine.length ? html`<div class="row wrap">${mine.map((m) => html`<${Button} key=${m.slug} size="xs" kind="ghost"
        title="Open this mode of yours: its clips and sounds are on its Show and Sounds pages" onClick=${() => call("modes.select", m.slug, "form")}>${m.name}<//>`)}</div>` : null}
    <div class="row wrap">
      <${Button} size="sm" disabled=${!f.can} title=${f.can ? `A new mode of yours that runs with ${g.name}: it plays its start clip and sound as the intro, ${ends}. Pick the clips and sounds on its Show and Sounds pages.` : f.why}
        onClick=${() => call("modes.intro_outro")}>${mine.length ? "Add another…" : "Add an intro and outro…"}<//>
    </div>
    ${f.can ? null : html`<div class="small muted wrap">${f.why}</div>`}
  <//>`;
}

function GameModePage({ g, s, onClip }) {
  const rows = g.rows || [];
  return html`<section class="card modes-editor">
    <div class="hd">
      <span class="h2 ellip">${g.name}</span>
      <span class="chip info"><span class="dot"></span>The game's own</span>
      <span class="sp"></span>
      <span class="small muted">${g.n_changed ? `${g.n_changed} change(s) for the next Write` : g.build}</span>
    </div>
    <div class="modes-status info" role="status">${g.about}</div>
    <div class="bd modes-editor-bd">
      ${g.how ? html`<${HowSec} h=${g.how} onClip=${onClip} />` : null}
      <${Sec} title="Timers and awards">
        ${rows.length ? html`<div class="modes-gm">${rows.map((r) => html`<${GameRow} key=${r.key} r=${r} />`)}</div>`
          : html`<div class="small muted">No numbers to show.</div>`}
        ${g.note ? html`<${Note} kind=${g.note.startsWith("Read-only") ? "" : "info"}>${g.note}<//>` : null}
      <//>
      ${g.follow ? html`<${IntroOutroSec} g=${g} />` : null}
      ${g.rule ? html`<${CountsAsSec} s=${s} g=${g} />` : null}
      ${g.rule ? html`<${RewriteSec} s=${s} g=${g} />` : null}
      <div class="small muted wrap">To rename it, edit its title on the Text tab.</div>
    </div>
  </section>`;
}

// ------------------------------------------------------------------ Try it
function Elapsed({ started }) {
  const [, tick] = useState(0);
  useEffect(() => {
    if (!started) return undefined;
    const id = setInterval(() => tick((n) => n + 1), 1000);
    return () => clearInterval(id);
  }, [started]);
  return started ? html`<span class="mono muted small">${fmtClock(Date.now() / 1000 - started)}</span>` : null;
}

function idleWords(s) {
  const n = s.n_form || 0, c = s.n_code || 0;
  const what = `${n} mode${n === 1 ? "" : "s"}${c ? ` and ${c} in C` : ""}`;
  return `${what}, built as Write puts them on a card.${s.own_any_ok === false ? "" : T.ownSoundCost}`;
}

const tryTip = (s) => T.tryit + (s.own_any_ok === false ? "" : T.ownSoundCost);

// A long card path shows its END (the image's file name, which says which card) unless it is
// being edited: the Emulate tab's own card box does the same.
function useEndScroll(ref, value) {
  useEffect(() => {
    const el = ref.current && ref.current.querySelector("input");
    if (!el) return undefined;
    const toEnd = () => { if (document.activeElement !== el) el.scrollLeft = el.scrollWidth; };
    toEnd();
    el.addEventListener("blur", toEnd);
    const ro = typeof ResizeObserver !== "undefined" ? new ResizeObserver(toEnd) : null;
    if (ro) ro.observe(el);
    return () => { el.removeEventListener("blur", toEnd); if (ro) ro.disconnect(); };
  }, [value]);
}

const TRY_ON_TIP = "The Emulate tab's card: Try it boots it and builds the modes for it.";
//: what the empty "Try it on" box says: a project that never visited the Emulate tab names no card yet,
//: and the box alone did not say that Browse… is how to give it one (the preview testers asked)
const NO_CARD = "No card to try it on yet: press Browse… and pick the card image (the same box as the Emulate tab's).";

function TryFooter({ s }) {
  const t = s.tryit || {};
  const emu = s.emu || {};
  const cardRef = useRef(null);
  useEndScroll(cardRef, emu.card);
  const working = !!t.working;
  const prog = t.progress;
  const pct = prog && prog[1] != null ? prog[1] : null;
  const live = t.state === "live";
  const stateKind = t.state === "failed" ? "err" : live ? "ok" : working ? "acc" : "";
  return html`<section class="card modes-foot">
    <div class="bd modes-foot-bd">
      <div class="row modes-tryon">
        <span class="lbl nw">Try it on</span>
        <div class="grow modes-tryon-path" ref=${cardRef}>
          <${Field} value=${emu.card} mono readOnly=${!emu.box} placeholder=${NO_CARD}
            onCommit=${(v) => setField("modes", "try_on", v, { flush: true })} title=${emu.card ? emu.card + "\n" + TRY_ON_TIP : TRY_ON_TIP} />
        </div>
        <${Button} drop kind=${emu.box && !emu.card && s.project ? "primary" : undefined} disabled=${!emu.box || working}
          title=${emu.card ? "Pick another card image to try the modes on." : NO_CARD}
          onClick=${() => call("modes.browse_card")}>Browse…<//>
        ${emu.verdict ? html`<${Chip} kind=${emu.verdict_kind} dot title=${emu.verdict_tip}>${emu.verdict}<//>` : null}
      </div>
      <div class="row modes-tryrow">
        <${Button} kind=${working ? "danger" : "primary"} size="big" icon=${working ? "x" : "play"}
          title=${!working && s.no_port ? s.no_port : tryTip(s)}
          disabled=${!s.project || (!working && !!s.no_port)} onClick=${() => call("modes.tryit")}>${working ? "Cancel" : "Try it"}<//>
        <${Check} label=${html`leave out own sounds<span class="modes-long"> (the game's calls play; skips the sound bank)</span>`} title=${T.leaveOut}
          checked=${s.leave_out} disabled=${working} ns="modes" k="leave_out" />
        <button type="button" class="chip modes-tryon-chip" data-drop disabled=${!emu.box || working} onClick=${() => call("modes.browse_card")}
          ...${tip((emu.card ? emu.card + "\n" : "") + TRY_ON_TIP + " Click to pick another.")}>
          <${Icon} name="file" /><span class="ellip">${emu.card ? emu.card.split(/[\\/]/).pop() : "Pick a card…"}</span></button>
        <span class="vsep"></span>
        <${Button} disabled=${!emu.up} title=${emu.up ? T.startNow : "The emulator is not running: press Try it first."} onClick=${() => call("modes.start_now")}>Start mode now<//>
        <${Button} disabled=${!emu.up} title=${emu.up ? T.endNow : "The emulator is not running."} onClick=${() => call("modes.end_now")}>End mode<//>
        ${s.code && s.code.blocks ? html`<${BotButton} slug=${s.code.slug} />` : null}
        <span class="vsep"></span>
        <${Button} disabled=${!s.check_offer || working || live || !!(s.check || {}).working} title=${s.check_tip}
          onClick=${() => call("modes.check_game")}>Check this game<//>
        <span class="grow"></span>
        ${working || live ? html`<${Button} kind="ghost" size="sm" icon="emulate" onClick=${() => call("modes.goto_emulate")}>Emulate tab<//>`
          : s.project && !s.tryit_line && emu.box && !emu.card ? null   /* PAD-2065: the empty box above says it already */
          : s.project && !s.tryit_line ? html`<span class="small dim modes-tryhint" ...${tip(tryTip(s))}>${idleWords(s)}</span>` : null}
      </div>
      ${(t.state && t.state !== "idle") || s.tryit_line ? html`<div class="row modes-tryline" role="status">
        ${t.state && t.state !== "idle" ? html`<${Chip} kind=${stateKind} dot>${STATE_WORDS[t.state] || t.state}<//>` : null}
        ${working ? html`<div class=${cx("modes-bar", pct == null && "busy")}><i style=${`width:${pct == null ? 30 : pct}%`}></i></div>` : null}
        ${working ? html`<${Elapsed} started=${t.started} />` : null}
        <span class="small dim modes-tryline-text">${s.tryit_line}</span>
      </div>` : null}
    </div>
  </section>`;
}

// ------------------------------------------------------------------ the title's note
// What the card's build cannot do yet, or what a person should do first. On a short window
// it is one line with "more"; the details for someone who writes C are in a tooltip.
function TitleNote({ s }) {
  const [more, setMore] = useState(false);
  const details = s.no_port_details ? html`<${InfoBadge} text=${s.no_port_details} />` : null;
  return html`<div class=${cx("modes-note", more && "open")}><${Note} kind="warn" action=${html`<span class="row nw modes-note-act">${details}
      ${s.check_wanted && !(s.check || {}).working ? html`<${CheckButton} s=${s} />` : null}
      <button type="button" class="linkish small modes-note-more" onClick=${() => setMore(!more)}>${more ? "less" : "more"}</button></span>`}>${s.title_note}<//></div>`;
}

// ------------------------------------------------------------------ check this game
// One scripted game in the emulator proves (or not) what the app knows of the card's build.
function CheckButton({ s, again }) {
  return html`<${Button} size="sm" kind=${again ? "ghost" : "primary"} icon="play" title=${s.check_tip}
    onClick=${() => call("modes.check_game")}>${again ? "Check again" : "Check this game"}<//>`;
}

function CheckNote({ s }) {
  const c = s.check || {};
  const done = s.check_done;
  if (c.working) {
    return html`<div class="modes-note"><${Note} kind="info" icon="emulate" action=${html`<span class="row nw modes-note-act">
        <${Elapsed} started=${c.started} />
        ${c.state === "preparing" ? html`<${Button} size="sm" kind="ghost" onClick=${() => call("modes.check_game")}>Cancel<//>` : null}</span>`}>
      <b>Checking this game</b> (about two minutes). ${c.line}<//></div>`;
  }
  const again = s.check_offer ? html`<span class="row nw modes-note-act"><${CheckButton} s=${s} again /></span>` : null;
  if (c.state === "passed" || c.state === "failed") {
    return html`<div class="modes-note"><${Note} kind=${c.state === "passed" ? "ok" : "err"} action=${again}>${c.line}<//></div>`;
  }
  if (c.line) return html`<div class="modes-note"><${Note} kind="info">${c.line}<//></div>`;
  if (done) {
    return html`<div class="modes-note"><${Note} kind=${done.ok ? "ok" : "warn"} action=${again}>${done.text} <span class="small dim">(${done.when})</span><//></div>`;
  }
  return null;
}

// ------------------------------------------------------------------ the first mode
// A project with no mode of its own yet: the new-mode wizard's three ways, in place. A way
// opens the wizard at its own step.
function FirstMode({ s, onNew }) {
  return html`<section class="card modes-editor modes-first">
    <div class="bd modes-editor-bd">
      <div class="stack" style="gap:4px">
        <div class="row wrap" style="justify-content:space-between">
          <h2 class="h2">Make your first mode</h2>
          <button type="button" class="modes-doc-link small" ...${tip("Opens the Tips for this tab")} onClick=${() => call("modes.open_limits_doc")}>What a mode can and can't do</button>
        </div>
        <div class="small muted wrap">A mode is something new for the game to do: what starts it, how long it runs, which shots score, and what the display, lights and speakers do meanwhile.</div>
        ${s.no_port ? html`<div class="small warn-ink wrap">${s.no_port}</div>` : null}
      </div>
      ${s.check_wanted && !(s.check || {}).working ? html`<${Note} kind="warn" action=${html`<span class="row nw modes-note-act"><${CheckButton} s=${s} /></span>`}>
        <b>Check this game first.</b> What the app knows of ${s.title_label || "this game"} has never run in the emulator. The check plays one game by itself (about two minutes) and says which shots and events work, before you make a mode.<//>` : null}
      <${KindTiles} s=${s} onPick=${onNew} compact />
      ${(s.game_rows || []).length ? html`<div class="small muted wrap">Or change one of the game's own modes: they're listed on the left, under yours, each with its timers, awards and shots.</div>` : null}
    </div>
  </section>`;
}

// ------------------------------------------------------------------ the tab
export default function ModesTab() {
  const s = useNs("modes");
  if (s.spin) SPIN = s.spin;
  const [stock, setStock] = useState(false);
  const [recs, setRecs] = useState(false);                                    // PAD-1280
  const [handLv, setHandLv] = useState(false);                                // PAD-1033
  const [sheet, setSheet] = useState(false);        // PAD-664: the rules sheet dialog
  const [newMode, setNewMode] = useState(null);      // the wizard: { kind: "" | "blocks" | "c" | "form" }
  const [clip, setClip] = useState(null);
  const showClip = (path, title) => setClip({ path, title });
  const showClips = (list, at) => setClip({ list, at, path: (list[at] || {}).path });   // PAD-1274
  const withClip = Object.assign({}, s, { _showClip: showClip });
  const hasProject = !!s.project;
  if (s.jjp && s.jjp.on) return html`<${JjpModes} s=${s} />`;
  if (s.spk && s.spk.on) return html`<${SpookyModes} s=${s} />`;
  if (s.pb && s.pb.on) return html`<${PbModes} s=${s} />`;   // PAD-2032
  if (s.bof && s.bof.on) return html`<${BofModes} s=${s} />`;   // PAD-2156
  if (s.apm && s.apm.on) return html`<${ApModes} s=${s} />`;  // PAD-2155
  if (s.dpm && s.dpm.on) return html`<${DpModes} s=${s} />`;
  if (s.s1m && s.s1m.on) return html`<${S1Modes} s=${s} />`;   // PAD-2162
  if (s.cgm && s.cgm.on) return html`<${CgModes} s=${s} />`;
  if (s.pgm && s.pgm.on) return html`<${PgModes} s=${s} />`;   // PAD-2384
  // the card is being read and there is no mode to show yet: bones where the list and the editor go
  const firstRead = !!s.reading && s.reading.state === "reading" && !(s.rows || []).length && !(s.game_rows || []).length;
  return html`<div class="page modes-page">
    <${Head} s=${s} />
    <${ReadingPanel} r=${s.reading} />
    ${s.title_note ? html`<${TitleNote} s=${s} />` : null}
    <${CheckNote} s=${s} />
    <div class="modes-body">
      <${ModeList} s=${s} reading=${firstRead} onNew=${(k) => setNewMode({ kind: k })} onAllNumbers=${() => setStock(true)}
        onSheet=${() => { setSheet(true); call("modes.sheet_open"); }}
        onRecords=${() => setRecs(true)}
        onHandLevels=${() => setHandLv(true)} />
      ${s.game_mode ? html`<${GameModePage} g=${s.game_mode} s=${s} onClip=${showClips} />`
        : s.code && s.code.blocks ? html`<${BlocksPane} s=${withClip} />`
        : s.code ? html`<${CodePane} s=${withClip} />`
        : s.open ? html`<${Editor} s=${s} showClip=${showClip} />`
        : firstRead ? html`<${ModeBones} />`
        : hasProject && !(s.rows || []).length ? html`<${FirstMode} s=${s} onNew=${(k) => setNewMode({ kind: k })} />`
        : html`<section class="card modes-editor modes-empty">
            <${Empty} icon="modes" title=${hasProject ? "No mode open" : "No project"}>
              ${hasProject ? (s.status || "Pick a mode on the left.") : s.project_label}
            <//>
          </section>`}
    </div>
    <${TryFooter} s=${s} />
    ${stock ? html`<${StockDialog} s=${s} onClose=${() => setStock(false)} />` : null}
    ${s.s3_layout ? html`<${ScreenLayoutDialog} lay=${s.s3_layout} key=${s.s3_layout.slug} />` : null}
    ${recs ? html`<${RecordsDialog} s=${s} onClose=${() => setRecs(false)} />` : null}
    ${handLv ? html`<${HandicapLevelsDialog} s=${s} onClose=${() => setHandLv(false)} />` : null}
    ${sheet && s.sheet ? html`<${RulesSheetDialog} s=${s} onClose=${() => setSheet(false)} />` : null}
    ${s.film ? html`<${FilmDialog} film=${s.film} key=${s.film.seq} />` : null}
    ${newMode ? html`<${NewModeWizard} s=${s} start=${newMode.kind} onClose=${() => setNewMode(null)} />` : null}
    ${clip ? html`<${ClipDialog} path=${clip.path} title=${clip.title} list=${clip.list} at=${clip.at}
      proxy=${s.clip_proxy} onClose=${() => setClip(null)} />` : null}
  </div>`;
}

// Modes: a mode made of BLOCKS (PAD-232). The third way to make a mode, beside the form and C:
// scripts, each a "When ..." block with the blocks it runs under it, snapped together from the
// palette on the left (drag a block in, or press it to add it to the script picked last, or use
// a stack's own +). Values and conditions sit in the slots of a block and nest: a sum of a
// variable and a number, "hits of Left ramp >= 3 and not a game mode runs".
//
// Python (plugins/stern/block_modes.py) owns what a program means: it saves blocks.json, writes
// the C the program makes (a code mode, so Try it and Write build it like any other) and says
// what is wrong with it. This page edits its own copy of the program and sends the whole of it
// after each change (modes.blocks_save), a moment after the person stops.
//
// PAD-375: Its HUD gives the mode what the examples have at the glass's edges (the title and an
// instruction line, three counters, a timer badge, a gauge, an award line); the HUD blocks write it.
// PAD-374: a mode's OWN clips and sounds sit above its scripts (picked from files, copied into its
// folder by modes.blocks_pick), each with the name its Play a clip / Play a sound blocks call it by.
//
// PAD-378: Undo and Redo, here in the page (the program is the page's own copy): every change is a
// step, a run of typing or dragging in one box is one step, and Ctrl+Z / Ctrl+Y / Ctrl+Shift+Z
// work them as on the Color profile tab (a text box keeps its own undo).

import { html, render, useEffect, useLayoutEffect, useRef, useState, Button, Field, Select, Check, Note, Icon, tip, cx, Twist, call,
         holdUnsent, dropUnsent, openMenu, pageZoom } from "../core/ui.js";
import { keepOrder, nextSort, sortedOrder } from "../core/colsort.js";
import { still, OVERLAYS } from "../core/motion.js";
import { LINE, LINE_EMPTY, ROOM_MIN, roomFor, makeAim, aimY, landPath, lift, popSlot, stopLanding } from "../core/blockmotion.js";   // PAD-2349
import { changedPaths, markChanged, useUndoMark } from "../core/undomark.js";   // PAD-2618
import { drawsBlocks } from "../core/agentmark.js";                             // PAD-2671
import { useNs } from "../core/store.js";
import { levelPct, pctColour, allOneColour } from "../core/lightfx.js";          // PAD-2740
import { PlayButton } from "./modes_dialogs.js";
import { useShowNumber } from "./modes_shownum.js";   // PAD-1475 reopened
import { paletteTip, paletteHelp } from "./modes_palette_help.js";   // PAD-2195: a tooltip of its own for each block
import { WatchStrip, VarNow, TimerNow, useWatching } from "./modes_watch.js";   // PAD-2338
import { MAX_INPUTS, BLOCK_NAME_MAX, HELP_MAX, INPUT_MAX, KIND_WORDS, refOf, defsOf, defOf, usedIds, freeBlockName, newBlockId,
         nextN, callOf, outOf, defAt, dropInput, soundOps, bring, carry, makeBlock, askMake } from "./modes_myblocks.js";   // PAD-2711
import { onBits, bitTruth, pickTruth, varRefs, stmtWords, hatWords, dropHitName } from "./modes_views.js";   // PAD-2267: a check of bits is true or false

const WHEN = [["any", "any time"], ["idle", "while it is not running"], ["running", "while it runs"]];
const SPARE_CLOSED = [["low", "reads low when closed"], ["high", "reads high when closed"]];   // PAD-826
// PAD-1402: "saved" keeps it on the card between games (each player's; "saved_all": one for everyone)
const RESETS = [["ball", "each ball"], ["mode", "each time it starts"], ["game", "each game"],
  ["saved", "saved over games, each player's"], ["saved_all", "saved over games, for everyone"]];
const SHARED_RESETS = RESETS.filter(([r]) => r !== "mode");
// MODE_SDK.md "Display priority": a mode's 180 lets jackpots, starts and the tilt warning through
const DISPLAY_PRIORITIES = [[0, "none"], [180, "a mode's (180)"], [190, "a wizard mode's (190)"]];
const PATTERNS = [["solid", "solid"], ["blink", "blinking"], ["pulse", "pulsing"], ["chase", "chasing"],
  ["hurry", "blinking faster"], ["off", "off (dark)"]];   // PAD-601: off holds it dark
const PACED = ["blink", "pulse", "chase"];
const LIT_PATTERNS = PATTERNS.filter(([p]) => p !== "hurry" && p !== "off");   // PAD-503: no clock runs while a mode is lit
const LIT_INSERTS_MAX = 8;                                        // PAD-521: block_modes.LIT_INSERTS_MAX
const OPS = [["+", "+"], ["-", "−"], ["*", "×"], ["/", "÷"],
  ["&", "AND"], ["|", "OR"], ["^", "XOR"], ["&~", "AND NOT"], ["<<", "shift left"], [">>", "shift right"]];   // PAD-2267: bits (core/block_change.py)
const CMPS = [["<", "<"], ["<=", "≤"], ["=", "="], ["!=", "≠"], [">=", "≥"], [">", ">"]];
const TRUTHS = [["true", "is true"], ["false", "is false"]];   // PAD-2267: after bits, saved as != 0 and = 0
const SCOOP_WHICH = [["next", "the next ball"], ["every", "every ball"]];   // PAD-395
const HOLD_CLOCK = [["", "its clock runs"], ["wait", "its clock waits until it lets go"]];   // PAD-621 (block_modes.HOLD_CLOCK)
const DEVICE_KEEP = [["hold", "keeps every ball that lands"], ["let_go", "lets its balls go"]];   // PAD-1406
const POP_TO = [["set", "to"], ["normal", "back to normal"]];   // PAD-2682
// PAD-2742: the spinning disc: which part of it, how, which way (Turtles Premium/LE turns it both ways)
const DISC_RUN = [["disc", "Spin the disc"], ["magnet", "Turn on the disc's magnet"], ["both", "Spin the disc with its magnet on"]];
const DISC_STOP = [["both", "Stop the disc and its magnet"], ["disc", "Stop the disc"], ["magnet", "Turn off the disc's magnet"]];
const DISC_PULSE = [["steady", "without a break"], ["pulses", "in pulses of"]];
const DISC_DIRS = [["", "the way it last went"], ["cw", "clockwise"], ["ccw", "counterclockwise"]];
const FLIPPERS_TO = [["off", "off"], ["on", "back on"]];   // PAD-1406
const GI_HOLD = [["dark", "dark until the mode ends"], ["game", "the game's again"]];   // PAD-767
const SHIELD_WHERE = [["toward", "toward the player"], ["away", "away"], ["leave", "where they are"]];   // PAD-392
const BUILDING_FLOOR = [["1", "floor 1"], ["2", "floor 2"], ["3", "floor 3"], ["0", "back where the game keeps it"]];   // PAD-589
const SHAKE_STRENGTH = [["hard", "a hard"], ["strong", "a strong"], ["medium", "a medium"], ["soft", "a soft"]];   // PAD-414
// PAD-474: only the strengths the card's game shakes at (a one-power shaker: hard alone)
const shakeStrengths = (ch) => { const m = ch.shake_max || []; return m.some((v) => v) ? SHAKE_STRENGTH.filter((_s, i) => m[i]) : SHAKE_STRENGTH; };
const CLIP_WHERE = [["full", "full screen"], ["behind", "behind the HUD, once"], ["loop", "behind the HUD, over and over"]];
const PRIORITIES = [3, 4, 5, 6, 7].map((p) => [String(p), "priority " + p]);
const SAVE_MS = 450;
const UNDO_STEPS = 100;
const MERGE_MS = 1000;        // the same box changed again within this is the same step

// PAD-2235: what a Change block does with its number (none = add, as every Change block saved before it)
const CHANGE_HOWS = [["add", "plus"], ["sub", "minus"], ["mul", "multiply by"], ["div", "divide by"],
  ["and", "AND"], ["or", "OR"], ["xor", "XOR"], ["clear", "AND NOT"], ["shl", "shift left"], ["shr", "shift right"]];   // PAD-2267
const TIP = {
  mine: "The blocks of your own this mode uses. A change here goes into every mode that uses the block.",   // PAD-2711
  makeMine: "Makes one block of your own out of this block and the ones under it, to use in any mode of this project",
  myCall: "A block of your own",
  editMine: "Opens this block to change it. The change goes into every mode that uses it.",
  input: "What each use of the block fills in for itself",
  inputValue: "What the block uses where nothing else is filled in",
  addInput: "Adds something each use of the block can set for itself. Then pick it inside the block, from a value slot's menu or a list of shots or sounds.",
  full: "Fills the window with this mode's blocks. Esc brings the rest back.",   // PAD-2570
  fullOff: "Brings the mode list and the rest of the page back (Esc).",
  saveText: "Saves the mode's blocks as a plain text file, to read or print.",
  logWhat: "Text writes a line of your own. Data writes what a variable, another value or a condition is at that moment, such as shots = 4.",   // PAD-2413
  grip: "Drag to move this block. Hold Ctrl (Option on a Mac) as you drop it to leave this one here and drop a copy.",   // PAD-2306
  changeHow: "What it does to the variable. Plus adds the number, minus takes it away. Divide by drops any fraction, so 7 divided by 2 is 3, and dividing by 0 gives 0. The rest work on bits, so one variable can remember many targets (worth 1, 2, 4, 8 and so on). OR 4 marks the third target, AND NOT 4 unmarks it, XOR 4 flips it, AND 4 keeps only that one.",
  opPick: "+ − × ÷ do sums. The rest work on bits, for a variable that remembers many targets (worth 1, 2, 4, 8 and so on). targets AND 4 is 0 until the third target is marked. OR marks, AND NOT unmarks, XOR flips. Shift left and shift right move every bit along.",
  truePick: "Is true: at least one of the bits you check is on. Is false: none of them is. Or compare with a number: (targets AND 3) = 3 needs both of the first two targets.",
  meters: "Bars it shows while it runs, each filled with a value out of the most it can be (a health bar per character, an energy meter), its label over it. Up to four, down the right edge of the screen. Hidden under the game's own displays and gone at its end.",
  meterNumbers: "Show the value and its most after the label: CYCLOPS 3/5.",
  metersOff: "This card's game cannot take a mode's screens, so its meters would not show: the mode runs the same without them.",
  fade: "The whole screen fades to a color, over the time given (0 = at once): 100% is the color full, 0% clear again. \"edge glow\" is the color at the screen's edges only. Its meters and words stay over it; it clears at its end. Up to three colors and looks a mode.",
  menus: "A list the player picks from with the flippers, as the game's own choose screens: the left flipper button moves up, the right one down, Action or Start takes the one highlighted, and when its seconds run out the one highlighted is taken (it opens on the default). Open it with Open the menu; When the player picks from it runs on the pick, and \"the item picked\" is its number (1 = the first). While it is open its buttons are its own (the game sees no Start, no launch, no lane change from them) and the mode's clock waits. Up to two menus, twelve items each; five show at once and the rest scroll.",
  menuHold: "How the ball waits while it is open. In the shooter lane: for a menu at a ball's start, the launch button is the menu's and a plunge takes the one highlighted. In the scoop: the ball is held there (a title with a scoop, while the mode runs; 9 seconds at most). Not held: the ball plays on.",
  menusOff: "This card's game cannot take a mode's screens, so its menus would not show: they still run and pick, unseen.",
  videoPlay: "Plays one of the project's video modes (made in the Video modes tab) over this mode: the ball is held where it is, the flippers and Action play the video game, and this mode stands still underneath (its clock too) until it is over. What it pays goes to the player as it plays. When the video mode is over runs then, and \"how a video mode went\" reads its phases won, the add-a-balls it earned and the rest - start a multiball of one ball more for each phase won, light a jackpot, keep a best score.",
  videoMult: "A multiplier earned before it starts (1 = none): a video mode that takes one (its Pays: Multiplier in) multiplies everything it pays by it.",
  videoDone: "Runs once a video mode this mode played is over: played to its end, cut short (a tilt, the game's end) or not played at all (the operator's VIDEO MODES is Off, or it is not on this card). Read how it went with \"how a video mode went\".",
  videoResult: "How the last play of the video mode went: phases won and lost, whether a phase was won, won or lost, the points it paid, its own score, the add-a-balls, extra balls and jackpots it earned. 0 before it has been played.",
  menuOpen: "Shows the menu in the middle of the screen until the player picks or its time runs out. The mode's clock waits meanwhile. Its end or the ball's closes it with nothing picked.",
  menuClose: "Takes the menu away with nothing picked.",
  menuPick: "The number of the item the player picked from the menu (1 = the first), the player up's last pick this game; 0 before they pick.",
  hat: "A script: what sets it off, and the blocks it runs, top to bottom.",
  vars: "A variable holds a number for each player. It goes back to its starting number each time it resets. A saved one never does: the card keeps it between games and over a power-off (a story's chapter, a character unlocked), each player's by their Insider login while they are logged in, else by their player number; \"for everyone\" is one number for the whole machine. The service menu's SAVED PROGRESS (Clear) and a factory reset clear them.",
  screen: "The build makes the mode a screen of its own: a panel with its name, and a line the Show words block writes. It costs a little build time.",
  seconds: "How long the mode runs once it starts. 0 = no clock: it runs until a block ends it (or the ball drains, if ticked).",
  drain: "The ball draining ends the mode.",
  // PAD-2743
  saveFor: "How long the ball save light stays on: 1 to 120 seconds.",
  saveMore: "Adds its light, its grace time, who launches a saved ball and how many balls it saves.",
  saveLight: "The light that shows the ball save. The game's own is its shoot again light.",
  saveFlash: "The light flashes for this long before it goes out, to warn the player. 0: it does not flash.",
  saveGrace: "A ball that drains this soon after the light goes out is still saved. 0 to 10000.",
  saveLaunch: "Whether the game launches a saved ball by itself, or the ball waits in the shooter lane for the player.",
  saveAuto: "This game always launches a saved ball itself. PAD has found no way to hold the ball for the player here.",
  saveAgain: "What happens when this block runs while a ball save it can change is still on. Start it over: it gets this block's time and options. Let it run on: nothing changes.",
  saveMax: "The ball save ends once it has given back this many balls. Leave it empty for no limit.",
  undo: "Undo the last change to the blocks (Ctrl+Z)",
  redo: "Redo the change just undone (Ctrl+Y or Ctrl+Shift+Z)",
  asC: "One way: the mode becomes C for good, starting from the C its blocks made. C can't be turned back into blocks; press Duplicate first to keep a blocks copy.",
  hits: "How many times the player up has made this shot in this ball (while the mode runs or not).",
  modeHits: "How many times this shot has been made while the mode runs, since it started (the shot that starts it is not one). Its progress: a mini-wizard's ramp, the bar filling with it out of 12, when only that shot counts.",
  scored: "How many times a Score block has paid since the mode started.",
  total: "The points the mode's Score blocks have paid since it started.",
  stock: "One of the game's own modes, battles or multiballs is running.",
  addTime: "Adds this many seconds to the mode's clock (less than 0 takes some off). Any value: a number, a variable, a sum.",
  hud: "The mode's HUD at the edges of the screen, as the game's own battles have: its name and an instruction line above the score, up to three counters along the top, a timer badge counting its clock and a gauge on the right. It steps out of the way of the game's own displays and modes by itself. Built on Godzilla cards.",
  hudOff: "This card's game has no HUD scene for it: the mode runs the same with nothing at the edges.",
  hudLine: "The white line under the mode's name: what to shoot. The Show on the HUD block changes it.",
  counter: "A counter along the top: a label, a big number and a smaller line under it. No label = not shown.",
  follows: "The number it shows, kept up to date by itself (a variable, points so far). Empty: a Set counter block sets it.",
  timer: "The badge on the left edge counting the mode's clock down, with its label and icon (a mode with no clock has none).",
  gauge: "Pips on the right edge, lit up to a number: a gauge of how far along the mode is.",
  gaugeFollows: "How many pips are lit, kept up to date by itself. Empty: a Fill the gauge block sets it.",
  gaugeBar: "A meter in the top-right corner, in the manner of the game's own POWERUP meter in the top left: it fills to a PERCENT (0-100), the percent under its two words, its full word at 100.",
  gaugeMeter: "Show it while the mode is not running too, beside any other mode's HUD: a meter of how near the mode is to starting (a rage meter). It needs a value to follow.",
  hudAward: "A big line, and a smaller one under it, for a moment (a jackpot). Before the mode starts it is a note shown alone, when no other mode's HUD is up. With no HUD it shows on the mode's own screen (the big line only), and an End the mode after it lets it show before the TOTAL. It shows points, it does not score them: add a Score block for that.",
  setTime: "Puts the mode's clock at this many seconds, up or down (0 = time is up). Put up, a When that many seconds are left does not run again.",
  atLeast: "A good shot keeps the mode going: the clock goes back up to this many seconds when it has run under it, and is left alone when it has more (the examples use 15 on every successful shot).",
  start: "The number this variable starts at, and goes back to at each reset. Empty: 0.",
  sharedStart: "The number this variable starts at, and goes back to at each reset. Set it in one mode and leave it empty in the others: an empty one uses that mode's number. Empty in all of them: 0.",
  shared: "Shared with the other modes: every mode with a variable of this name reads and writes the same number, so one mode can be lit by what another did (played it, won it). It resets each ball or each game.",
  varNow: "This variable's value in the running game, for the player who is up.",
  varRefs: "How many times your blocks set it, read it or start on it. A shared variable also counts your other modes that share it. Press a number to list the places.",
  varUsed: "Your other blocks modes with a variable of the same name, shared or not. They use one number only when it is shared in both modes.",
  timers: "A timer counts down in milliseconds, apart from the mode's clock: start it from a block (any value, so a window can get shorter), and a When it runs out script runs the moment it does. A ball ending stops every timer.",
  timerStart: "Starts the timer (again, if it runs) at this many milliseconds: 1000 = one second. Any value: a variable makes a window that shrinks.",
  timerLeft: "The milliseconds the timer has left; 0 when it is not running.",
  combo: "A combo: these shots made one after another, in this order, each within this many seconds of the one before. Two shots: the second follows the first; more: an ordered combo (ramp, then loop, then ramp). A step may be any shot, a lit shot (one this mode has lit as it is made, so a lit shot, then a lit shot, chains every lit shot made in time), or one of several shots (press or). Other shots made between do not break it (the ball passes spinners and lanes on its way), its first shot made again begins it again, and only the window running out ends it. Judged on the shots the mode hears, the same on every game. Each shot that makes a combo is one more of the combos in a row; its name lets the shots made so far of it be counted.",
  comboStep: "A step of the combo: a shot of the game's, any shot, or a lit shot (one this mode has lit as it is made, not held dark)",
  comboOr: "Or another shot: this step is made by any one of them (a pop bumper or the Mecha lane), up to four",
  comboName: "Its name, for the value \"shots made of a combo\" (a HUD counter's 2 of 3); none is needed otherwise",
  women_mult: "James Bond's Bond Women multiplier as it is now: 2 to 7 while the game's own runs, 1 when none does. The game already multiplies every Score block's points by it, as it does its own shots, so use it to show it (a HUD counter, Show words) or to decide on it in an If, not to multiply a score by again.",
  combo_chain: "The combos in a row for the player up: one more for each shot that makes a combo, back to 0 when the window of the last one lapses with no other, when the ball ends, and as the mode starts and ends. The \"x combo\" to multiply a score by, or a COMBO counter on the HUD.",
  comboSteps: "How many of a combo's shots the player has made so far, in its order and in its window (2 after the ramp and the loop of ramp, then loop, then ramp); 0 once its window lapses.",
  wait: "A Start the mode block while a multiball or one of the game's own modes runs does nothing, and the mode stays ready: the next one after it starts it, as the example modes do.",
  lit: "A Light the mode at block has lit it for the player up, and it has not started since.",
  canStart: "The mode is not running, a game is on, and (with waits out a multiball) no multiball is running: a Start the mode block now would start it.",
  displayPriority: "Kept for the total on its own screen. It no longer makes the game's displays wait: a mode always gives way to them (holding one kept Godzilla's Magna-Grab magnet on until the machine was switched off).",
  // PAD-1401: several of the maker's own modes at once
  layer: "One at a time (the usual): while it runs no other mode of yours starts, and it waits for one that runs. Over them, as a layer: it starts while your other modes run and runs on top of them - a mode that is the whole game, the modes stacking on it, and a multiball or wizard over those. Up to 8 layers at once. The top one's screen and HUD show; an insert it lights stays its while one under it lights the same one, which gets it back when the top one lets go.",
  layerPriority: "Which layer is on top when several run: the higher number is over the lower (0-255). At the same number the one that began last is on top. Every layer is over the mode that runs one at a time.",
  inside: "A mode it lives inside: it starts only while that one runs, and ends when that one ends. Any: it starts whenever it would, over whatever of yours runs.",
  layerPause: "While it runs, your modes under it stand still: their clocks stop, their shots don't count, and they carry on where they were when it ends (a wizard over the modes it came from).",
  layerShots: "While it runs, the shots made are its alone: your modes under it don't see them (their clocks still run unless they wait too).",
  gameModes: "Cannot start (the usual): while this mode runs it is the only thing going - the modes ticked below cannot start, and none of the game's features lights, locks, counts or awards unless you tick it under Keep counting. May start: the game's modes start as usual while this one runs. End this one: it starts only while none of the game's modes runs (a Start the mode then waits, and the next one starts it), and one of them starting ends it. Its own Multiball block does not end it. Switched off: this mode is the whole game - it starts with every game, lasts every ball and player, and the game's own scoring, calls, multiballs and ball saves are off underneath it.",
  keepRule: "Ticked: this feature of the game's goes on counting its shots while this mode runs (its progress, its jackpots, its locks and the multiball it leads to). Not ticked: it sees none of them until this mode ends.",
  blockPick: "While this mode runs, the game does not start this one of its modes. A shot that would have started it does what it does when the mode is not lit.",
  blockLast: "One at least: to let them all start, choose \"may start\" above.",
  bed: "More music of the mode's own: a Play the music block switches to one while the mode runs (a multiball of its own, a stage), and back to its own music. Each is a WAV copied into its folder; Write carries up to six.",
  own: "Clips and sounds of the mode's own, picked from your files and copied into its folder. Write and Try it carry them onto the card; a Play a clip or Play a sound block plays one by its name.",
  where: "Full screen plays over everything, the HUD too, half a second after it is asked for (so the game's own clip for the same shot does not take its place). Behind the HUD, over and over, plays in the city's place under the score while the mode runs. Behind the HUD, once, plays in that loop's place and then the loop again.",
  fallback: "What to say instead when the card could not carry this sound (a card with no spare sound for it): one of the game's own callouts, or nothing.",
  priority: "Its priority on the voice bus: it fades the game's lower speech and waits for higher. 4 is a call's usual; 3 for one that repeats (a play while the last still sounds is skipped).",
  music: "Its own music: it plays instead of the game's while the mode runs, and the game's comes back at the end.",
  name: "The name its blocks call it by: lower-case letters, digits and _.",
  rate: "How fast it blinks, pulses or chases: one beat every this many ms (20 to 5000). Any value: a number, a variable, a sum. Empty = its usual pace.",
  hurry: "Blinks slowly with most of the time left, faster as the clock runs down, and flickers in the last three seconds.",
  show: "A light show over the playfield's inserts (the ones the game's port places), a few seconds long: the shots' own lights come back when it is over. A new show takes the place of one still running. The mode's own shows are made under Light shows, step by step with a preview; the ready-made ones run as they are.",
  ownShow: "Its own steps, one after another: each a pattern over the inserts for some ms, in two colors, from a place on the playfield.",
  stepRate: "The pattern's pace, ms (a strobe's flash, a beam's turn, a chase's step). 0 = its usual.",
  lightShot: "Lights a shot's inserts, or one of the game's own lights by name (an insert, a GI string or a flasher, under The game's lights), in this color and pattern, over what the game shows there; off holds it dark. A light of one color has on / off and a brightness instead of a color. It stays so until a Hand back block or the end of the mode gives it back: to another of your modes that had it lit before, else to the game. To light the mode itself, so that a shot starts it, use Light the mode at.",
  handBack: "Gives these lights back: to another of your modes that had one lit before this mode lit it over theirs (its light comes back as it was), else to the game. The end of the mode gives back every light it holds.",
  gi: "The lights between the inserts (the general illumination) during this step: the game's, dark, or flashing white.",
  holdClock: "Its clock runs: the mode's seconds go on counting while it holds. Its clock waits: the seconds stand still until the hold lets go, so a ball held as the mode starts (James Bond's right return up post when the mode starts at the Right ramp, as the game's own mini-wizards do) waits out the start clip and the clock starts when the ball is let go.",
  hold: "Holds the mechanism this many ms (100 to 5000) at its own power settings, then lets go. Only while the mode runs, never while the game uses it, 3 s apart and 6 a minute at most; the mode ending, the ball draining or a tilt lets go at once. Any value: a number, a variable, a sum.",
  scoopHold: "A ball that settles in the scoop waits this many ms (100 to 10000), then the game kicks it out as always. The next ball, or every ball while the mode runs. The game's own use of the scoop comes first; the mode ending lets it go.",
  letGo: "Lets go of a held mechanism now, or stops holding balls in the scoop (a ball held there goes).",
  shake: "Shakes the cabinet's shaker motor for this long, the way the game shakes it: the operator's Shaker Motor setting still applies (switched off, or no shaker fitted: nothing). A strength the game itself shakes at (some games have one only), never longer than the game's own longest at that strength. One at a time - a longer one takes over, a shorter one is skipped, as in the game - never over one of the game's own, the motor running 30 seconds a minute at most (the game's own shakes count too); it runs out when the mode ends, and the ball or the game ending stops it.",
  // PAD-826: hardware a mod adds, on what the game never uses
  spareSwitch: "A switch you wired to a node board input the game has no switch on. Board and input are the board's own numbers (the node, and the input bit 0 to 63). Only an input with no switch of the game's on it is read: anything else is refused and left alone. Closed is the input reading low, Stern's way for a switch; pick high for one that reads high when made (an opto). A bounce is not a hit.",
  spareDrive: "Sends ONE command to a driver output you wired something to that the game never fires: the power (1 to 255) for the pulse's ms, then an optional hold power for more ms. Board and output are the board's own numbers (the node, output 0 to 8). It is 48 V into wiring PAD has never seen, so the limits cannot be raised: only while the mode runs in a game, a pulse of at most 1000 ms, at most 5 s in all, the output on at most half of any 10 seconds, and it goes off when the mode ends, the ball ends or the game ends or tilts. An output the game uses is refused.",
  onlineAdd: "Online co-op: adds to one of this game's online counts (a name like rescued: letters, digits and _ - .). Each game's report carries its counts to the campaign's server, which adds every machine's up for its team; a campaign that counts this name takes its regions as they grow. Up to 8 names a game. Online co-op is set up on the Network tab; without it nothing is counted.",
  shakeGame: "Plays one of the game's own shakes, as the game does: on Godzilla its hit (a battle's shot), its big hit, its jackpot (every super jackpot), its long rumble or its multiball start (five shakes over 4 seconds); on the other games the one it plays most of each length (a tap, a short, medium or long shake, a rumble). The same limits as Shake the cabinet.",
  gameShow: "One of the game's own playfield light shows, played as the game plays it, for its own few seconds (or one a mode of the game's own plays, listed under that mode, or any of them by its own number: Another, by its number…); a new one takes the place of one still playing. Only while the mode runs or as it ends (When the mode ends), never as the ball drains: the game stops its own shows then.",
  level: "How bright it is, from 1 to 100 %. A pattern dims with it.",
  stepA: "How bright the pattern is, from 0 to 100 %. 0 is dark.",
  stepB: "How bright the rest is, from 0 to 100 %. 0 is dark.",
  lightMode: "Lights this mode for the player up, as the game lights one of its own mini-wizards: the shot's lights and the inserts picked (a villain's; several take turns with Chase) shine in this color while the mode is not running, ball after ball, and that shot made starts the mode. As the game's own do, it waits while the game says one of its modes is in the way (on James Bond: a henchman, villain or Q Branch mode, or one of its mini-wizards) and, as this mode is set, while another of the game's modes or a multiball runs; it stays lit for the next shot. While the game says one of its modes is in the way, only the insert held solid shows: the shot's lights and the inserts picked light once that mode is over, as the game's own wait to cycle their villains. Once it could start, its shot is its own: the game does not start one of its own modes on it (on James Bond's Right ramp, a henchman or villain), which waits for a later shot. It stays lit when a ball or one of the game's modes ends. Starting, however it starts, puts the light out, and so does a new game. Each player's is their own.",
  startMode: "Starts this mode, or another of your modes. To hand over to another mode, end this one in the same script.",
  endMode: "Ends this mode, or another of your modes if it is running.",
  unlight: "Puts out a Light the mode at for the player up: this mode's, or another mode of yours on the card (another target's when this one is qualified, so only one is ready at a time). It lights again only when a Light the mode at block runs again.",
  setHits: "Sets a shot's hits this ball for the player up. The hits are one count for every mode of yours on the card, so setting another target's hits back below what qualifies it takes it back for its own mode too. A ball ending or a new game puts every count back to 0.",
  litMore: "Another insert lit with it. With more than one, Chase runs the light across them in turn, as James Bond cycles its villains on the Right ramp while one of its mini-wizards is lit; the other patterns light them all at once.",
  litSolid: "One insert more, held solid in its own color while the mode is lit and handed back with the rest: the film's insert (Y.O.L.T., DIAMONDS ARE FOREVER) as the game holds it for one of its own mini-wizards. It shows even while one of the game's modes is in the way.",
  bar: "While it runs, its name goes in the game's own status bar under the screen, in this color, with its clock draining along it, as the game shows its own modes (James Bond: Goldfinger's Jackpot in gold). At the end the bar stays full through its total, then the game has it back; a drain gives it back at once.",
  barFill: "What fills the bar: its clock draining along it, or a value out of another filling it, as the game's own mini-wizards fill theirs with the shots made. \"Hits since it started\" of its progress shot out of 12 fills a twelfth each time that shot is made, and no other shot moves it; \"times it has scored\" counts every Score block that pays instead; any value will do (a variable a block counts up). It stays as it was through its total.",
  barOff: "This card's game has no status bar a mode can use: the mode runs the same without it.",
  info: "A line under its name while it runs: its words and a value as it changes, \"SUPER JACKPOT = 53,200,000\", as the game's own modes show one (James Bond: under the status bar). Out of the way of the game's own displays; gone at its end.",
  infoPlace: "An editor on the game's screen with the line (and its own screen, if it has one) where they will show: drag or size it there, and it is saved into the mode. Untouched, it goes where the game shows its own (James Bond: under the status bar).",
  infoOff: "This card's game cannot take a mode's screens, so the line would not show: the mode runs the same without it.",
  screenStyle: "As a panel: its name on a panel in the middle of the screen, there all the time it runs, its TOTAL on it at the end. As words over the video: no panel, its words alone, large and white over the game's video as the game letters its own - its name over its intro for 4 s, a Words block's line for 3 s. A number a Words or Award block shows goes large under the status bar instead, as the game pops up a scored shot (the line under its name makes way meanwhile), and its TOTAL goes there at its end for 3 s.",
  wordsPlace: "An editor on the game's screen with its words, its scored number (and the line under its name, if it has one) where they will show: drag or size any of them there, and it is saved into the mode. Untouched, the number goes where the game pops up its own (James Bond: large under the status bar).",
  gameWizard: "Hands the player one of the game's own mini-wizards, the game's mode itself with its own shots, lights, screens, sounds and award. Light it (where the game lights that one for a start shot): it waits for the game's own start shot, as when the game lights one. Start it: it begins at once, or the moment none of the game's own modes is in its way (nor this mode holding the game's modes off), that ball. On James Bond 007, until it starts it is the only one lit, so the game's own choosing cannot swap it for another, and the game no longer lights one named here by itself; on the other games the game's own rules still light and start their mini-wizards too. Works whether this mode runs or not: in When the game does an event it is a mini-wizard for that event. One the player has played this game plays again.",
  building: "Moves Godzilla Premium/LE's building to one of the game's own floors (floor 3 is the furthest it ever goes), at the speed the operator set; back where the game keeps it puts it on floor 0. When the mode ends, the ball drains or the game tilts, it goes back where it was, unless the game has moved it since. Only while the mode runs, never while the building is already moving or the game is using it, 3 s between moves, 6 a minute at most, and only while the game's modes cannot start and its own building locks do not keep counting.",
  toy: "Only in a mode that is the whole game (The game's own modes: are off). Gives the game's own command for a move of one of its toys (X-Men LE: the Sentinel head up or down - its motor runs it to its own switch, as the service menu's test does). The game ignores it while the toy is moving or unless it is at the other end. At most one move a second.",   // PAD-1406
  drops_one: "True when this drop target is in the position you pick, up or down.",   // PAD-2739
  drops_bank: "True when the drop targets are the way you pick: all down, partly down (at least one down and one up), or all up.",
  drop_up: "Stands the drop targets back up. The targets of a bank share one coil, so they all come up together. The game's own rules can knock them down again. Does nothing on a tilt or if the operator has switched them off. Works at most once a second.",   // PAD-2681
  drop_down: "Knocks the drop targets down. The targets of a bank share one coil, so they all go down together. The game's own rules can stand them back up. Does nothing on a tilt or if the operator has switched them off. Works at most once a second.",   // PAD-2681
  kickback: "Only in a mode that is the whole game (The game's own modes: are off). Switches every kickback the game has on or off, through the game's own switch for them (its board then fires each from its own switch, at the game's power). Each is put back as the game had it when the mode ends.",   // PAD-1406
  device: "Only in a mode that is the whole game (The game's own modes: are off). A lock, scoop or eject of the game's: keeps every ball that lands in it, or lets them go - kicked out the game's own way, at its own power, with its own retries (the call the game's own lock rules make). The game keeps what it kept before when the mode ends.",   // PAD-1406
  pulse: "Only in a mode that is the whole game (The game's own modes: are off). Fires one of the game's own devices once, through the game's own code for it, at the power and time the operator set for it (X-Men: the Sentinel's kicking target). At most once a second.",   // PAD-1406
  disc: "Spins the disc in the playfield, turns on the magnet under it, or both. The disc turns for up to 30000 ms at a time, then needs an equal rest. While the game turns the disc itself, yours waits, then turns for what is left of its time. The magnet holds for up to 5000 ms, or longer in pulses, then rests 3 seconds. Both stop when the mode or the ball ends.",
  discPulse: "In pulses, it switches on and off over and over until the time is up. Each on or off lasts 100 to 5000 ms.",
  discStop: "Stops the disc, its magnet or both before their time is up.",
  popPower: "Makes the pop bumpers kick softer or harder while this mode runs. 100 is the machine's normal strength, 25 the softest and 150 the hardest. They go back to normal when the mode or the ball ends.",
  slingPower: "Makes the slingshots kick softer or harder while this mode runs. 100 is the machine's normal strength, 25 the softest and 150 the hardest. They never go past the machine's own top setting, so on a machine already set that high more than 100 changes nothing. They go back to normal when the mode or the ball ends.",
  flippers: "Only in a mode that is the whole game (The game's own modes: are off). Off: the flippers go dead for the rest of the ball (the flippers alone: slingshots, pop bumpers and the ball devices play on), through the game's own switch for them. Back on: only flippers a mode switched off; a tilt stays the game's. They come back by themselves when the mode ends and at the next ball.",   // PAD-1406
  gi: "Puts the playfield's general illumination out and keeps it out while the mode runs, so only the mode's own lights and light shows light the playfield; a light show's own GI steps still play. The game's again: back on now. It comes back by itself when the mode ends.",   // PAD-767
  shield: "Turns the platform the shield targets sit on (about a second) and keeps it there while the mode runs: the game's ball search swings it, and it is turned back after. Where they are: stop keeping them. Only while the mode runs, never while one of the game's own modes runs, 1.5 s between moves, 12 a minute at most; the mode ending, the ball draining or a tilt turns them back where they were. They stay turned only while the game's modes cannot start and its own shield feature does not keep counting.",
};

// ------------------------------------------------------------------ the blocks there are
const num = (v) => ({ k: "num", v });

// ------------------------------------------------------------------ PAD-1384: a Jersey Jack game's palette
// A JJP mode made of blocks (plugins/jjp/block_modes.py) has the form's settings beside it, so its program is only
// its rules: When a switch is hit (while it runs, or before, to start it), a scoring shot, every N seconds, N
// seconds left; and blocks that score, keep the clock, play the game's sounds, light its lamps, fire its coils and
// write the panel's title. ch.kit === "jjp" picks these everywhere below.
// PAD-2035: a Pinball Brothers game (kit "pb") uses the same blocks; ch.has lists those its game can run.
const isJjp = (ch) => ["jjp", "pb", "spk"].includes((ch || {}).kit);
const isPb = (ch) => ["pb", "spk"].includes((ch || {}).kit);     // PAD-2039: a Spooky game's ("spk") too
const keepHas = (ch, key, list, name) => {
  const has = ((ch || {}).has || {})[key];
  return has ? list.filter((x) => has.includes(name(x))) : list;
};
// PAD-2369: the palette alone also shows the blocks the game cannot run, greyed: ch.off gives each one's reason
const paletteCh = (ch) => (isJjp(ch) && ch.off ? { ...ch, all: true, has: Object.fromEntries(
  ["hats", "ops", "values", "conds"].map((g) => [g, [...((ch.has || {})[g] || []), ...Object.keys(ch.off[g] || {})]])) } : ch);
const offWhy = (ch, group, name) => ((((ch || {}).off || {})[group]) || {})[name] || "";
const VAR_TESTS = [["is", "becomes"], ["any", "changes"]];   // PAD-2234
const JJP_WHEN = [["running", "while it runs"], ["idle", "while it is not running"], ["any", "at any time"]];
// PAD-2133: JJP, Pinball Brothers and Spooky keep saved ones on the machine as Stern does on the card
const JJP_RESETS = [["mode", "each time it starts"], ["kept", "kept between runs"],
  ["saved", "saved over games, each player's"], ["saved_all", "saved over games, for everyone"]];
const JJP_VALUE_WORDS = { hits: "hits of a switch since it started", scored: "scoring shots made",
  all_played: "the player's start_all modes played", weapon_mult: "the weapon multiplier",
  setting: "a setting of the mode", video_result: "how its video mode went" };
// PAD-2040: the words the JJP blocks show in their tips, said for a JJP game
const JTIP = {
  drop_up: "Stands the drop targets back up. One already up is left alone. The game's own rules can knock them down again. Does nothing with no ball in play or on a tilt.",   // PAD-2691
  drop_down: "Knocks the drop targets down. One already down is left alone. The game's own rules can stand them back up. Does nothing with no ball in play or on a tilt.",   // PAD-2691
  switchHat: "Runs each time the game passes on a switch hit: its shots and the cabinet buttons. Slings, the trough and other switches the game handles itself don't count.",
  ballEnd: "Runs when the player's ball is over, after the last ball drains, whether the mode runs or not.",
  drain: "Runs each time a ball drains, in multiball too, whether the mode runs or not.",
  ballSaved: "Runs each time a ball save gives a ball back, the game's own or a mode's.",   // PAD-2743
  dropHit: "Runs each time a drop target is hit, once for each target. Pick any drop target, or one bank. A target a block knocks down doesn't count.",   // PAD-2789
  videoDone: "Runs when its video mode is over. Its result values tell how it went.",
  menus: "A list the player picks from with the flipper buttons: left moves up, right moves down, Action takes the one highlighted. When its seconds run out it takes the one highlighted. The mode's clock waits while it is open.",
  menuHold: "Held: no ball moves while the menu is open, so a ball in the shooter lane waits for the pick.",
  comboStep: "A step of the combo: the switch to hit.",
  lightMode: "Lights a lamp at a switch for the player up. Hitting that switch starts the mode, and the lamp goes back to the game. Use it before the mode runs.",
  unlightMode: "Puts out the lamp a Light the mode block lit, and hitting its switch no longer starts the mode.",
  lightsOff: "Hands every lamp and light show this mode lit back to the game.",
  lampFade: "Fades the lamp from the color it shows now to this one. Black fades it out.",
  lightShow: "Runs a pattern along a row of the game's lamps (numbered lamps in a row). Each show number is one pattern at a time: a new one replaces it.",
  lightShowOff: "Stops that show number and hands its lamps back to the game.",
  flippers: "Off: the flippers go dead while the mode runs, as a tilt makes them. On: back. They come back by themselves when it ends.",
  holdBall: "Hold: no ball moves (kicks and the launch wait). Let go: they move again. Its end lets go by itself.",
  setHits: "Sets the hits since it started of a switch, for the value hits of a switch.",
  scoreWeapon: "Scores the points times the game's weapon multiplier (Godfather's 1x to 10x).",
  words: "Big words in the middle of the screen while it runs. Empty words take them away.",
  hudText: "The mode's line under its title on the screen, or its title.",
  hudCounter: "A number with a label down the screen's right side: up to 3 of them.",
  panel: "Shows or hides the mode's own panel (its title, points and clock).",
  gameSounds: "None: the game's own sounds go quiet while the mode runs, its own still play. All: they come back. Its end brings them back.",
  musicDuck: "How much of the music stays when a callout plays. 0: the game's own dip. 100: no dip. Its end puts it back.",
  clip: "Plays one of the mode's own video or picture files: over the whole screen once, or behind the game's screen once or looping. No file takes it away.",
  sound: "Plays one of the mode's own sound files.",
  music: "Plays one of the mode's own sound files as the music from now on, looping. The mode's own music goes back to its first file.",
  weaponMult: "The game's weapon multiplier now (1 when the game has none).",
  setting: "The value of one of the mode's own settings rows (a number, or the place of the choice: 0 = the first).",
  videoResult: "How its video mode went the last time: 1 if won, its own score, or the points it paid.",
  played: "The player up has played that mode or multiball of the game this game.",
  lampFitted: "That lamp is on this machine (a Collector's Edition topper is not on a Limited Edition).",
  videoPlaying: "Its video mode is on the screen now.",
};
const JJP_FX = [["chase", "a chase"], ["wave", "a wave"], ["fill", "all in one color"], ["rise", "filling up"],
  ["drain", "emptying"], ["breathe", "breathing"], ["dark", "dark"]];
const JJP_SHOWS = Array.from({ length: 8 }, (_, i) => [String(i), "show " + (i + 1)]);
const JJP_BLINK = [["0", "solid"], ["1", "flashing once a second"], ["2", "flashing twice a second"], ["4", "flashing 4 times a second"], ["8", "flashing fast"]];
const JJP_CLIP_WHERE = [["full", "over the whole screen"], ["once", "behind the game's screen, once"], ["loop", "behind the game's screen, looping"]];
const PB_CLIP_WHERE = [["full", "over the whole screen, once"], ["loop", "over the whole screen, looping"]];
// PAD-2035: the tips that read differently on a Pinball Brothers game (place and pass: Jersey Jack and Spooky too)
const PBTIP = {
  switchHat: "Runs each time any switch is hit while a ball is in play.",
  clip: "Plays one of the mode's own video files over the whole screen, once or looping. Nothing takes it away.",
  // PAD-2038
  place: "Runs when the game is about to start this one of its own modes, and the game's mode does not start. Put Start the mode in it to run this mode instead. The game may still play its own callout for it.",
  pass: "Plays the game's own mode after all. If this script does not start the mode, the game's mode starts at once. If it does, the game's mode starts when the mode ends, unless the ball ended first. It only works in a When the game starts one of its modes script.",
};
const jtip = (ch, k) => (isPb(ch) && PBTIP[k]) || JTIP[k];
const JJP_VIDEO_WHAT = [["won", "won it (1 or 0)"], ["score", "its own score"], ["paid", "the points it paid"]];
const JJP_PLAYED = [["started", "starts"], ["ended", "ends"]];   // PAD-1512
const valueWord = (ch, k) => (isJjp(ch) && JJP_VALUE_WORDS[k]) || VALUE_WORDS[k] || k;
const valueTplWord = (ch, t) => (t.k === "op" && t.op === "&" ? "bits (AND, OR, XOR)" : valueWord(ch, t.k));   // PAD-2267
// PAD-2743: the Ball save block's options (core/ball_save.py), and which of them this game's modes can keep
const SAVE_NEW = { flash_ms: 3000, grace_ms: 3000, launch: "auto", again: "restart", max_saves: 0, insert: "" };
const saveOpts = (ch) => (isJjp(ch) ? ch.ball_save_opts || [] : Object.keys(SAVE_NEW));
const saveIsFull = (b) => Object.keys(SAVE_NEW).some((k) => k in b);
const saveFilled = (ch) => Object.fromEntries(saveOpts(ch).map((k) => [k, SAVE_NEW[k]]));
const newBallSave = (ch) => ({ op: "ball_save", seconds: 15, ...saveFilled(ch) });
function jjpHats(ch, timers = [], menus = [], vars = []) {
  const sw = (ch.shots || [])[0] || "";
  return [{ kind: "mode_start" }, { kind: "mode_end" }, { kind: "shot", shot: sw, when: "running" },
    { kind: "shot", shot: sw, when: "idle" }, { kind: "any_shot" }, { kind: "switch", when: "running" },   // PAD-2040
    { kind: "every", seconds: 5 }, { kind: "seconds_left", seconds: 10 },
    { kind: "played", mode: (ch.played || [])[0] || "", when: "started" },
    { kind: "ball_end" }, { kind: "drain" }, { kind: "ball_saved" }, ...dropHats(ch),        // PAD-2040, PAD-2743, PAD-2789
    { kind: "timer_done", timer: (timers[0] || {}).name || "" },
    { kind: "var_changed", var: (vars[0] || {}).name || "", test: "is", value: 3, when: "running" },   // PAD-2234
    { kind: "menu_pick", menu: (menus[0] || {}).name || "" },
    { kind: "combo", shots: [sw, (ch.shots || [])[1] || sw], seconds: 3, when: "running" },
    { kind: "video_done" },
    // PAD-2038/2042: a game whose own mode starts PAD can take (Pinball Brothers, Jersey Jack, Spooky)
    ...((ch.places || []).length || ch.all ? [{ kind: "game_mode", mode: ((ch.places || [])[0] || {}).id, name: ((ch.places || [])[0] || {}).name || "" }] : [])];
}
function jjpStmts(ch, vars, prog = {}) {
  const v = (vars[0] || {}).name || "";
  const sw = (ch.shots || [])[0] || "";
  const lamp = (ch.lamps || [])[0] || "";
  const t = ((prog.timers || [])[0] || {}).name || "";
  const m = ((prog.menus || [])[0] || {}).name || "";
  const st = (ch.strips || [])[0] || { lamps: "", first: 0, last: 0 };
  return [
    ["Mode", [{ op: "start_mode" }, { op: "light_mode", shot: sw, lamp, color: "#ffd000", blink: 2 }, { op: "unlight_mode" },
      { op: "end_mode" }, { op: "add_time", seconds: num(5) }, { op: "set_time", seconds: num(10) },
      { op: "set_time", seconds: num(15), at_least: true },
      ...((ch.places || []).length || ch.all ? [{ op: "place_pass" }] : [])]],   // PAD-2038/2042
    ["Ball", [newBallSave(ch), { op: "ball_save_stop" }, { op: "multiball", balls: 2, save: 10 }]],   // PAD-2743
    ["Balls and flippers", [{ op: "flippers", to: "off" }, { op: "flippers", to: "on" },
      { op: "hold_ball", to: "on" }, { op: "hold_ball", to: "off" }]],
    ["Score and variables", [{ op: "score", points: num(1000000) }, { op: "score_weapon", points: num(1000000) },
      { op: "set", var: v, value: num(0) }, { op: "change", var: v, by: num(1) }, { op: "set_hits", shot: sw, value: num(0) },
      { op: "online_add", count: "rescued", by: num(1) }]],   // PAD-2369: online co-op, Spike 2's
    ["Timers", [{ op: "timer_start", timer: t, ms: num(5000) }, { op: "timer_stop", timer: t }]],
    ["Menus", [{ op: "menu_open", menu: m }, { op: "menu_close", menu: m }]],
    ["Control", [{ op: "if", cond: null, then: [], else: null }, { op: "if", cond: null, then: [], else: [] }]],
    ["Screen", [{ op: "words", text: "JACKPOT", value: null, color: "#ffffff" },
      { op: "hud_text", which: "line", text: "SHOOT THE LIT SHOT", value: null },
      { op: "hud_counter", counter: 1, label: "HITS", value: num(0) },
      { op: "hud_award", text: "JACKPOT", value: null, sub: "", seconds: 2 },
      { op: "jjp_title", text: "JACKPOT", value: null }, { op: "panel", show: "off" },
      { op: "hud_gauge", value: num(1) }, { op: "hud_progress", value: num(0) }]],   // PAD-2036: PB's
    ["Lights", [{ op: "jjp_lamp", lamp, color: "#ffd000", blink: 4 }, { op: "jjp_lamp_fade", lamp, color: "#000000", ms: 500 },
      { op: "jjp_lamp_off", lamp }, { op: "lights_off" },
      // PAD-2036: Spike 2's drawn shows and the game's own, on PB
      { op: "show", show: "burst" }, { op: "game_show", name: ((ch.game_shows || [])[0] || {}).name || "" },
      ...((ch.strips || []).length || ch.all ? [{ op: "light_show", strip: 0, lamps: st.lamps, first: st.first, last: st.last, fx: "chase",
        color: "#ffd000", color2: "#000000", ms: 1000, size: 3 }, { op: "light_show_off", strip: 0 }] : [])]],
    ["The game's sounds and coils", [{ op: "jjp_sound", sound: (ch.sounds || [])[0] || "" },
      { op: "game_sounds", which: "none" }, { op: "game_sounds", which: "all" }, { op: "music_duck", keep: 70 },
      { op: "jjp_coil", coil: (ch.coils || [])[0] || "", ms: 0 },
      { op: "drop", what: (ch.drops || []).length === 1 ? ch.drops[0].name : "*", to: "up" },   // PAD-2691
      ...(ch.drops || []).filter((m) => m.knock).slice(0, 1).map((m) => ({ op: "drop", what: m.name, to: "down" })),
      { op: "log", text: "" }]],
    ["Its own sounds and clips", [{ op: "sound", sound: (ch.own_sounds || [])[0] || "" },
      { op: "music", bed: (ch.own_sounds || [])[0] || "" }, { op: "clip", clip: (ch.own_clips || [])[0] || "", where: "full" }]],
  ];
}

export function hatTemplates(ch, timers, menus = [], vars = []) {
  if (isJjp(ch)) return keepHas(ch, "hats", jjpHats(ch, timers, menus, vars), (h) => h.kind);
  const shot = (ch.shots || [])[0] || "";
  const ev = ((ch.events || [])[0] || {}).name || "";
  return [
    { kind: "mode_start" }, { kind: "mode_end" },
    { kind: "shot", shot, when: "running" }, { kind: "any_shot", when: "running" },
    { kind: "switch", when: "idle" },                // PAD-675: every playfield switch's hit
    { kind: "every", seconds: 5 }, { kind: "seconds_left", seconds: 10 },
    { kind: "ball_end" }, { kind: "drain", when: "running" }, { kind: "ball_saved", when: "any" }, ...dropHats(ch), { kind: "event", event: ev, when: "any" },
    { kind: "timer_done", timer: (timers[0] || {}).name || "" },
    { kind: "var_changed", var: (vars[0] || {}).name || "", test: "is", value: 3, when: "running" },   // PAD-2234
    { kind: "menu_pick", menu: (menus[0] || {}).name || "" },          // PAD-1404
    { kind: "video_done", video: ((ch.videos || [])[0] || {}).slug || "" },   // PAD-1668
    // PAD-708: a combo of two shots (an ordered one: add shots to it), and a chain of lit shots
    { kind: "combo", shots: [shot, (ch.shots || [])[1] || shot], seconds: 3, when: "running" },
    { kind: "combo", shots: ["lit", "lit"], seconds: 3, when: "running" },
    // PAD-615: only where the game names challenges a mode may take the place of
    ...((ch.challenges || []).length ? [{ kind: "challenge", challenge: ch.challenges[0] }] : []),
    // PAD-706: only where the game has a battle selection a mode may take a place on (proven builds)
    ...((ch.roster || []).length ? [{ kind: "battle", slot: 0, name: ch.roster[0] }] : []),
    // PAD-710: only where the game lets a mode run in the place of one of its own modes (proven builds)
    ...((ch.places || []).length ? [{ kind: "game_mode", mode: ch.places[0].id, name: ch.places[0].name }] : []),
    // PAD-747: only where the app sees the game's own modes completed (proven builds): its main modes ticked, 4 of them
    ...((ch.done || []).length ? [doneHat(ch)] : []),
    // PAD-826: only where the runtime can read a spare switch input on this build (proven builds)
    ...((ch.spare || []).includes("in") ? [{ kind: "spare_switch", node: 9, input: 0, closed: "low", when: "any" }] : []),
  ];
}

// PAD-747: a When the player has completed hat as the palette offers it - the game's main modes (the ones the app names
// a start of; else every one it sees completed) ticked, and a count of 4 (or all of them, when there are fewer)
function doneHat(ch) {
  const all = ch.done || [];
  const main = all.filter((x) => x.main);
  const ids = (main.length ? main : all).map((x) => x.id);
  return { kind: "completed", count: Math.min(4, ids.length), modes: ids };
}

// PAD-503: where a mode is lit at first - the shot the game starts its own mini-wizards from (Bond's Right ramp: the
// ramp's exit, the ramp made), else the card's first shot
function litShot(ch) {
  const shots = ch.shots || [];
  const ws = ch.wizard_shot || "";
  return shots.find((n) => n === ws) || (ws && (shots.find((n) => n.startsWith(ws) && /exit/i.test(n))
    || shots.find((n) => n.startsWith(ws)))) || shots[0] || "";
}

export function stmtTemplates(ch, vars, prog = {}) {
  if (isJjp(ch)) {
    return jjpStmts(ch, vars, prog).map(([g, l]) => [g, keepHas(ch, "ops", l, (b) => b.op)]).filter(([, l]) => l.length);
  }
  const shot = (ch.shots || [])[0] || "";
  const v = (vars[0] || {}).name || "";
  const t = ((prog.timers || [])[0] || {}).name || "";
  const clip = ((prog.clips || [])[0] || {}).name || "";
  const sound = ((prog.sounds || [])[0] || {}).name || "";
  return [
    ["Mode", [{ op: "start_mode" }, { op: "light_mode", shot: litShot(ch), insert: "", color: "#ffd000", pattern: "blink" },
      { op: "unlight_mode", mode: "" }, { op: "end_mode" }, { op: "add_time", seconds: num(5) },
      { op: "set_time", seconds: num(10) }, { op: "set_time", seconds: num(15), at_least: true },
      { op: "game_wizard", name: ((ch.game_wizards || [])[0] || {}).name || "", how: "light" },
      ...((ch.places || []).length ? [{ op: "place_pass" }] : [])]],   // PAD-2005
    ["Ball", [newBallSave(ch), { op: "ball_save_stop" }, { op: "multiball", balls: 2, save: 10 }, { op: "drain_to_one" }]],   // PAD-2743
    // PAD-395: the mechanisms the form's Magnet, Scoop and Other mechanisms hold (greyed where the game cannot)
    ["Mechanisms", [{ op: "hold", what: ((ch.mechs || [])[0] || {}).name || "magnet", ms: num(2000) },
      { op: "scoop_hold", ms: num(3000), which: "next" }, { op: "let_go", what: "*" },
      { op: "flippers", to: "off" }, { op: "flippers", to: "on" },   // PAD-1406
      ...((ch.drops || []).length ? [{ op: "drop", what: ch.drops.length > 1 ? "*" : ch.drops[0].name, to: "up" }] : []),   // PAD-2681
      ...(ch.drops || []).filter((m) => m.knock).slice(0, 1).map((m) => ({ op: "drop", what: m.name, to: "down" })),   // PAD-2681
      { op: "pop_power", which: "all", to: "set", percent: num(150) }, { op: "pop_power", which: "all", to: "normal" },   // PAD-2682
      { op: "disc", to: "run", what: "both", dir: "", ms: num(5000), pulse: "steady", on: num(500), off: num(500) }, { op: "disc", to: "stop", what: "both" },   // PAD-2742
      { op: "sling_power", which: "all", to: "set", percent: num(150) }, { op: "sling_power", which: "all", to: "normal" },   // PAD-2741
      ...((ch.pulses || []).length ? [{ op: "pulse", what: ch.pulses[0].name }] : []),   // PAD-1406: the game's one-shot devices
      ...((ch.toys || []).length ? ch.toys[0].actions.map((a) => ({ op: "toy", what: ch.toys[0].name, action: a })) : []),   // PAD-1406
      ...(ch.kickbacks ? [{ op: "kickback", to: "on" }, { op: "kickback", to: "off" }] : []),   // PAD-1406: Guardians
      ...((ch.devices || []).length ? [{ op: "device", what: ch.devices[0].name, keep: "hold" }, { op: "device", what: ch.devices[0].name, keep: "let_go" }] : []),   // PAD-1406
      { op: "shield", where: "toward" }, { op: "building", floor: "3" }, { op: "shake", ms: num(500), strength: "hard" },
      { op: "shake_game", shake: ((ch.shakes || [])[0] || {}).name || "jackpot" },
      // PAD-826: a driver output the game never fires (proven builds only)
      ...((ch.spare || []).includes("out") ? [{ op: "spare_drive", node: 9, output: 0, power: 255, ms: 40, hold_power: 0, hold_ms: 0 }] : []),
    ].filter((t) => !machineLacks(t, ch))],
    ["Score and variables", [{ op: "score", points: num(1000000) }, { op: "set", var: v, value: num(0) },
      { op: "change", var: v, by: num(1) }, { op: "set_hits", shot, value: num(0) },
      { op: "online_add", count: "rescued", by: num(1) }]],   // PAD-1479: online co-op
    ["Timers", [{ op: "timer_start", timer: t, ms: num(5000) }, { op: "timer_stop", timer: t }]],
    ["Menus", [{ op: "menu_open", menu: ((prog.menus || [])[0] || {}).name || "" },          // PAD-1404
      { op: "menu_close", menu: ((prog.menus || [])[0] || {}).name || "" }]],
    ["Video modes", [{ op: "video_play", video: ((ch.videos || [])[0] || {}).slug || "", multiplier: num(1) }]],   // PAD-1668
    ["Control", [{ op: "if", cond: null, then: [], else: null }, { op: "if", cond: null, then: [], else: [] }]],
    ["Show and sound", [{ op: "callout", role: "ten_seconds" }, { op: "words", text: "JACKPOT", value: null },
      { op: "light_shot", shot, color: "#ffd000", pattern: "blink", rate: null }, { op: "lights_off", shot: "*" }, { op: "gi", gi: "dark" },
      { op: "show", show: "burst" }, { op: "game_show", name: (ch.game_shows || []).find((x) => x.kind === "flashy")?.name || ((ch.game_shows || [])[0] || {}).name || "" },
      { op: "fade", color: "#000000", style: "flat", to: num(80), ms: num(1000) },          // PAD-1405
      { op: "log", text: "" }]],
    ["Its own clips and sounds", [{ op: "clip", clip, where: "full" }, { op: "sound", sound, fallback: null },
      { op: "music", bed: ((prog.beds || [])[0] || {}).name || "" }]],
    ["HUD", [{ op: "hud_text", which: "line", text: "SHOOT THE LIT SHOT", value: null },
      { op: "hud_counter", counter: 1, value: num(0), sub: null }, { op: "hud_gauge", value: num(1) },
      { op: "hud_progress", value: num(0) }, { op: "roster_progress", done: num(0), of: num(5) },
      { op: "hud_award", text: "JACKPOT", value: null, sub: "", seconds: 2 }]],
  ];
}

function valueTemplates(ch, vars, timers, prog = {}) {
  if (isJjp(ch)) return keepHas(ch, "values", [num(1000), { k: "var", name: (vars[0] || {}).name || "" }, { k: "hits", shot: (ch.shots || [])[0] || "" },
    { k: "scored" }, { k: "total" }, { k: "secs_left" }, { k: "all_played" }, { k: "balls" }, { k: "player" },   // PAD-2040
    { k: "timer_left", timer: ((timers || [])[0] || {}).name || "" }, { k: "combo_chain" }, { k: "combo_steps", combo: comboNames(prog)[0] || "" },
    { k: "menu_pick", menu: ((prog.menus || [])[0] || {}).name || "" }, { k: "video_result", what: "won" }, { k: "weapon_mult" },
    ...((ch.settings || []).length || offWhy(ch, "values", "setting") ? [{ k: "setting", key: (ch.settings || [])[0] || "" }] : []),
    { k: "op", op: "+", a: null, b: null }, { k: "op", op: "&", a: null, b: null }], (v) => v.k);
  return [num(1000), { k: "var", name: (vars[0] || {}).name || "" }, { k: "hits", shot: (ch.shots || [])[0] || "" }, { k: "mode_hits", shot: (ch.shots || [])[0] || "" },
    { k: "scored" }, { k: "total" }, { k: "secs_left" }, { k: "timer_left", timer: ((timers || [])[0] || {}).name || "" },
    { k: "combo_chain" }, { k: "combo_steps", combo: comboNames(prog)[0] || "" },          // PAD-708
    { k: "menu_pick", menu: ((prog.menus || [])[0] || {}).name || "" },                     // PAD-1404
    ...((ch.videos || []).length ? [{ k: "video_result", video: ch.videos[0].slug, what: "phases_won" }] : []),   // PAD-1668
    { k: "balls" }, { k: "player" },
    ...(ch.bond_women ? [{ k: "women_mult" }] : []),                                      // PAD-889: Bond LE / Pro only
    { k: "op", op: "+", a: null, b: null }, { k: "op", op: "&", a: null, b: null }];          // PAD-2267: the bits, findable
}

// PAD-708: the names of the program's combos (a When shots are made one after another's own name)
function comboNames(prog) {
  return [...new Set((prog.scripts || []).map((s) => s.hat || {}).filter((h) => h.kind === "combo" && (h.name || "").trim())
    .map((h) => h.name.trim()))];
}

const condTemplates = (ch) => isJjp(ch) ? keepHas(ch, "conds", [{ k: "cmp", op: ">=", a: null, b: null }, { k: "and", a: null, b: null },
  { k: "or", a: null, b: null }, { k: "not", a: null }, { k: "running" }, { k: "can_start" }, { k: "lit" }, { k: "stock" }, { k: "ball_save_on" },   // PAD-2040
  { k: "played", mode: (ch.played || [])[0] || "" }, { k: "lamp_fitted", lamp: (ch.lamps || [])[0] || "" }, { k: "video_playing" },
  ...dropConds(ch)], (c) => c.k) : [{ k: "cmp", op: ">=", a: null, b: null }, { k: "and", a: null, b: null },
  { k: "or", a: null, b: null }, { k: "not", a: null }, { k: "running" }, { k: "can_start" }, { k: "lit" }, { k: "stock" },
  { k: "ball_save_on" }, { k: "shields_away" }, ...dropConds(ch)];

// PAD-2789: When a drop target is hit: any of them, or any of one bank ("a bank" of one is that target). Offered where the
// game's modes can tell its targets apart from its other switches
const dropHitBanks = (ch) => (isJjp(ch) ? az(ch.drops || [], byLabel) : dropsRead(ch));
function dropHitOpts(ch, now) {
  const l = dropHitBanks(ch).map((m) => [m.name, dropHitName(ch, m.name)]);
  return l.length > 1 || now === "*" ? [["*", dropHitName(ch, "*")], ...l] : l;
}
const dropHats = (ch) => dropHitOpts(ch).slice(0, 1).map(([what]) => ({ kind: "drop_hit", what, when: "running" }));

// PAD-2739: whether one drop target, or a whole bank, is up or down. A game with no targets whose state can be read has
// neither piece; a bank of one target is asked about as a target only.
const dropsRead = (ch) => az((ch.drops || []).filter((m) => (m.names || []).length), byLabel);
const dropOne = (ch) => dropsRead(ch).flatMap((m) => m.names.map((n, i) => [`${m.name}:${i + 1}`, m.names.length > 1 ? `${m.label}: ${n}` : m.label]));
function dropMany(ch, now) {
  const l = dropsRead(ch).filter((m) => m.names.length > 1).map((m) => [m.name, m.label]);
  return dropsRead(ch).length > 1 || now === "*" ? [["*", "drop targets (all)"], ...l] : l;
}
function dropConds(ch) {
  const one = dropOne(ch)[0], many = dropMany(ch);
  const bank = many.find(([v]) => v !== "*") || many[0];
  return [...(one ? [{ k: "drops", what: one[0].split(":")[0], target: 1, state: "down" }] : []),
    ...(bank ? [{ k: "drops", what: bank[0], target: 0, state: "down" }] : [])];
}
const DROP_ONE = [["down", "down"], ["up", "up"]];
const DROP_MANY = [["down", "all down"], ["some", "partly down"], ["up", "all up"]];
const condWord = (t) => t.k === "drops" ? (t.target ? "a drop target is up or down" : "a drop target bank is up or down") : COND_WORDS[t.k];

const VALUE_WORDS = { num: "a number", var: "a variable", hits: "hits of a shot this ball", mode_hits: "hits of a shot since it started", scored: "times it has scored",
  total: "points so far", secs_left: "seconds left", timer_left: "ms left on a timer", balls: "balls in play",
  player: "the player up", op: "a sum", combo_chain: "combos in a row", combo_steps: "shots made of a combo",
  women_mult: "the Bond Women multiplier", menu_pick: "the item picked from a menu",
  video_result: "how a video mode went" };
const COND_WORDS = { cmp: "compare two values", and: "both", or: "either", not: "not", running: "the mode is running",
  can_start: "the mode could start now", lit: "the mode is lit", stock: "a game mode of its own runs",
  ball_save_on: "ball save is on", shields_away: "the shield targets face away", played: "the player has played a game mode",
  lamp_fitted: "a lamp is on this machine", video_playing: "its video mode is playing", drops: "a drop target is up or down" };
export const STMT_CLASS = { start_mode: "mode", place_pass: "mode", light_mode: "mode", unlight_mode: "mode", set_hits: "var", online_add: "var", end_mode: "mode", add_time: "mode", set_time: "mode", multiball: "mode", ball_save: "mode", ball_save_stop: "mode", drain_to_one: "mode", game_wizard: "mode", score: "score",
  set: "var", change: "var", if: "flow", callout: "show", words: "show", fade: "show", light_shot: "show", lights_off: "show", gi: "show", show: "show", game_show: "show", log: "show",
  clip: "own", sound: "own", music: "own", timer_start: "timer", timer_stop: "timer", hud_text: "hud", hud_counter: "hud",
  hud_gauge: "hud", hud_award: "hud", hud_progress: "hud", roster_progress: "hud", hold: "mech", scoop_hold: "mech", let_go: "mech", shield: "mech", building: "mech",
  shake: "mech", shake_game: "mech", spare_drive: "mech", drop: "mech", flippers: "mech", pop_power: "mech", sling_power: "mech", disc: "mech", pulse: "mech", device: "mech", kickback: "mech", toy: "mech",
  menu_open: "show", menu_close: "show", video_play: "mode",
  jjp_sound: "show", jjp_lamp: "show", jjp_lamp_off: "show", jjp_coil: "mech", jjp_title: "show",
  jjp_lamp_fade: "show", light_show: "show", light_show_off: "show", hold_ball: "mech", score_weapon: "score", panel: "hud",
  game_sounds: "show", music_duck: "show", my: "my" };
const WHICH = [["title", "title"], ["line", "instruction line"]];
const COUNTERS = [[1, "counter 1"], [2, "counter 2"], [3, "counter 3"]];
const GAUGES = [["diamond", "diamonds"], ["segment", "a bar of segments"], ["spike", "spikes"],
  ["bar", "a meter in the top-right corner"]];      // PAD-658: PAD-416's POWERUP-style meter

// ------------------------------------------------------------------ the program, by path
const clone = (x) => JSON.parse(JSON.stringify(x));
function at(obj, path) { return path.reduce((o, k) => (o == null ? o : o[k]), obj); }
function put(obj, path, value) { at(obj, path.slice(0, -1))[path[path.length - 1]] = value; }
const samePath = (a, b) => a && b && a.length === b.length && a.every((x, i) => x === b[i]);
const within = (inner, outer) => inner.length >= outer.length && outer.every((x, i) => inner[i] === x);

// Ctrl+Z / Ctrl+Y / Ctrl+Shift+Z: undo (false), redo (true), or null for another key. A text box
// keeps its own undo; a list box has none, so there it is the blocks'.
function undoKeyOf(e) {
  if (!(e.ctrlKey || e.metaKey) || e.altKey) return null;
  const k = (e.key || "").toLowerCase();
  const redo = k === "y" || (k === "z" && e.shiftKey);
  if (k !== "z" && !redo) return null;
  const el = e.target;
  if (el && (el.isContentEditable || el.tagName === "TEXTAREA"
      || (el.tagName === "INPUT" && !/^(range|checkbox|radio|button|color)$/.test(el.type)))) return null;
  return redo;
}

// what is being dragged: {tpl} from the palette, or {from: stack path, i} a block in a script
let dragging = null;

// ------------------------------------------------------------------ small inline controls
function Num({ value, onChange, width = 58, title, placeholder, cls = "" }) {
  return html`<${Field} sm mono cls=${cls} width=${width} value=${value == null ? "" : String(value)} title=${title} placeholder=${placeholder}
    onChange=${(t) => { const n = Number(String(t).replace(/,/g, "")); onChange(t.trim() !== "" && Number.isInteger(n) ? n : t); }} />`;
}

// PAD-2265: a list of the game's own names, A to Z with numbers as numbers (Ball 2 before Ball 10). What the person made
// (variables, timers, menus, the mode's own sounds and clips) keeps the order they made it in, and fixed choices keep theirs.
// `key` reads the words shown. Kept per list: a page of blocks asks for the same few lists over and over.
const AZ = new Intl.Collator(undefined, { numeric: true, sensitivity: "base" });
const azKept = new WeakMap();
export function az(list, key = (x) => x) {
  if (!list) return [];
  const had = azKept.get(list);
  if (had && had.n === list.length) return had.out;
  const out = [...list].sort((a, b) => AZ.compare(String(key(a) ?? ""), String(key(b) ?? "")));
  azKept.set(list, { n: list.length, out });
  return out;
}
// ... with one entry that is not a name of the game's kept at the end
const azThen = (list, last) => { const all = az(list); return all.includes(last) ? [...all.filter((x) => x !== last), last] : all; };
const byLabel = (x) => x.label;
const byItsName = (x) => x.name;

function Pick({ value, options, onChange, width, title, label, missing = "(not on this card)" }) {
  const opts = options.map((o) => (Array.isArray(o) ? { value: o[0], label: o[1] } : typeof o === "object" ? o : { value: o, label: o }));
  if (value != null && value !== "" && !opts.some((o) => o.value === value)) opts.unshift({ value, label: `${value} ${missing}` });
  if ((value == null || value === "") && !opts.some((o) => o.value === "")) opts.unshift({ value: "", label: "(choose)" });
  return html`<${Select} sm value=${value ?? ""} options=${opts} onChange=${onChange} width=${width} title=${title} label=${label} />`;
}

// PAD-1475 reopened: the game's light show block's pick, with Another, by its number (any of the game's table)
function GameShowPick({ value, opts, pick, onChange }) {
  const n = useShowNumber(value, opts, pick, onChange);
  return html`<${Pick} value=${n.sel} options=${n.opts} missing="(not on this game)" width=${200} onChange=${n.onSel} />${n.box}`;
}

// PAD-614: the Playfield is every view's shot picker: modes_playfield.js puts its button here (it imports this file,
// so this one cannot import it back). A shot's list keeps working without it.
export const pickers = { shot: null };
// PAD-2711: the inputs of the user's own block being changed, as entries of a list of shots or sounds
const inputOpts = (ed, kind) => (ed.own ? ed.own.inputs.filter((i) => i.kind === kind).map((i) => ({ value: refOf(i.n), label: "the input " + i.name })) : []);
function ShotPick({ value, onChange, ed, lamps = false, width }) {
  const P = pickers.shot;
  return html`<${Pick} value=${value} options=${[...inputOpts(ed, "shot"), ...az(ed.ch.shots)]} width=${width} onChange=${onChange} />${P ? html`<${P} value=${value} ed=${ed} lamps=${lamps} onPick=${onChange} />` : null}`;
}

// PAD-598: what a Light or Hand back block lights: a shot's inserts, or one of the game's own lights by name (an
// insert, a GI string, a flasher: the port's lamp lines), kept in the block's `insert` instead of its `shot`
const LAMP = "lamp:";
function LightPick({ b, path, ed, every }) {
  const lamps = ed.ch.inserts || [];
  const opts = [...inputOpts(ed, "shot"), ...(every ? [{ value: "*", label: "every shot" }] : []),
    ...az(ed.ch.shots).map((n) => ({ value: n, label: n, group: "Shots" })),
    ...az(lamps).map((n) => ({ value: LAMP + n, label: n, group: "The game's lights" }))];
  if (b.insert && !lamps.includes(b.insert)) opts.unshift({ value: LAMP + b.insert, label: `${b.insert} (not on this game)` });
  const pick = (v) => ed.edit((d) => {
    const t = at(d, path);
    if (v.startsWith(LAMP)) { t.insert = v.slice(LAMP.length); delete t.shot; } else { t.shot = v; delete t.insert; }
  });
  const P = pickers.shot;
  return html`<${Pick} value=${b.insert ? LAMP + b.insert : b.shot} options=${opts} onChange=${pick} />${P
    ? html`<${P} value=${b.insert ? LAMP + b.insert : b.shot} ed=${ed} lamps=${LAMP} onPick=${pick} />` : null}`;
}

// PAD-2743 (Ben): the ball save with its light, grace, launch and limit in one block. A block from before (its seconds
// only) stays the plain save it was, with a button that adds the rest.
const SAVE_LAUNCH = [["auto", "launch it for the player"], ["manual", "the player launches it"]];
const SAVE_AGAIN = [["restart", "start it over"], ["keep", "let it run on"]];
function BallSave({ b, path, ed, set }) {
  const opts = saveOpts(ed.ch);
  const has = (k) => opts.includes(k) || (k in b && saveIsFull(b) && b[k] !== SAVE_NEW[k]);
  const secs = html`<span class="bk-w" ...${tip(TIP.saveFor)}>Ball save for</span><${Num} value=${b.seconds} width=${44} onChange=${(v) => set("seconds", v)} /><span class="bk-w">s</span>`;
  if (!opts.length && !saveIsFull(b)) return secs;
  if (!saveIsFull(b)) {
    return html`${secs}<button type="button" class="bk-add" onClick=${() => ed.edit((d) => { Object.assign(at(d, path), saveFilled(ed.ch)); })}
      ...${tip(TIP.saveMore)}>+ options</button>`;
  }
  const of = (k) => (k in b ? b[k] : SAVE_NEW[k]);
  const ms = (k, word, t) => (has(k) ? html`<span class="bk-w" ...${tip(t)}>${word}</span><${Num} value=${of(k)} width=${58} title=${t} onChange=${(v) => set(k, v)} /><span class="bk-w">ms</span>` : null);
  const lamps = az(isJjp(ed.ch) ? ed.ch.lamps : ed.ch.inserts) || [];
  const lights = [["", "the game's own"], ["none", "none"], ...lamps.map((n) => [n, n])];
  return html`${secs}
    ${has("insert") ? html`<span class="bk-w" ...${tip(TIP.saveLight)}>light</span><${Pick} value=${of("insert")} options=${lights} missing="(not on this game)" width=${170} title=${TIP.saveLight} onChange=${(v) => set("insert", v)} />` : null}
    ${of("insert") === "none" ? null : ms("flash_ms", "flash the last", TIP.saveFlash)}
    ${ms("grace_ms", "grace", TIP.saveGrace)}
    ${has("launch") ? html`<span class="bk-w" ...${tip(TIP.saveLaunch)}>saved ball</span><${Pick} value=${of("launch")} options=${SAVE_LAUNCH} title=${TIP.saveLaunch} onChange=${(v) => set("launch", v)} />`
      : html`<span class="bk-w" ...${tip(TIP.saveAuto)}>a saved ball is launched</span>`}
    ${has("again") ? html`<span class="bk-w" ...${tip(TIP.saveAgain)}>if one is on</span><${Pick} value=${of("again")} options=${SAVE_AGAIN} title=${TIP.saveAgain} onChange=${(v) => set("again", v)} />` : null}
    ${has("max_saves") ? html`<span class="bk-w" ...${tip(TIP.saveMax)}>at most</span><${Num} value=${of("max_saves") || null} width=${62} placeholder="no limit" title=${TIP.saveMax}
      onChange=${(v) => set("max_saves", v === "" ? 0 : v)} /><span class="bk-w">saves</span>` : null}`;
}

// PAD-2521 (Ben): a light of one color takes a level and no color, so its row has On / Off where a color light has a
// color. PAD-2740 (Ben): and how bright it is, 1 to 100 %. The program keeps the level as a grey: the machine takes a
// color's brightest part as the level of such a light. Off is black.
const oneColour = (ch, shot, insert) => (insert ? (ch.one_colour || []).includes(insert) : (ch.one_colour_shots || []).includes(shot));
// the percent is taken on Enter or on leaving the box, not at each key: a 0 on the way to another number is not "off"
export function Level({ value, onChange, title }) {
  const pct = levelPct(value);
  const [redo, setRedo] = useState(0);        // a number that was not taken as typed: the box is drawn again with the one kept
  const take = (t) => {
    const n = /^\s*\d+\s*%?\s*$/.test(t) ? Math.min(100, parseInt(t, 10)) : pct;
    if (n !== pct) onChange(pctColour(n));
    if (String(n) !== t) setRedo(redo + 1);
  };
  return html`<${Field} key=${redo} sm mono cls="bk-level" width=${48} value=${String(pct)} title=${title} onCommit=${take} /><span class="bk-w">%</span>`;
}
function LightColor({ one, value, onChange, title }) {
  if (!one) return html`<input type="color" class="bk-color" value=${value} onInput=${(e) => onChange(e.target.value)} ...${tip(title)} />`;
  const pct = levelPct(value);
  return html`<${Pick} value=${pct ? "on" : "off"} options=${[["on", "on"], ["off", "off"]]} width=${70}
      title="This light has one color of its own. Turn it on or off here." onChange=${(v) => onChange(pctColour(v === "on" ? 100 : 0))} />
    ${pct ? html`<span class="bk-w">at</span><${Level} value=${value} title=${TIP.level} onChange=${onChange} />` : null}`;
}

// PAD-1404: one of the mode's menus, by its name
// PAD-1668: one of the project's video modes (the Video modes tab's), by folder; what a result value reads
function VideoPick({ value, ed, onChange }) {
  return html`<${Pick} value=${value} options=${(ed.ch.videos || []).map((v) => [v.slug, v.name])} missing="(no such video mode)" width=${180} onChange=${onChange} />`;
}
const VIDEO_WHAT = [["phases_won", "phases won"], ["phases_lost", "phases lost"], ["phase_won", "phase N won (1 or 0)"],
  ["won", "won it (1 or 0)"], ["points", "points it paid"], ["score", "its own score"], ["add_a_balls", "add-a-balls"],
  ["extra_balls", "extra balls"], ["jackpots", "jackpots lit"], ["multiplier", "multiplier steps"], ["kills", "hits"],
  ["pickups", "pickups"], ["best_combo", "best combo"], ["played", "played (1 end, 0 not, -1 cut short)"]];

function MenuPick({ value, ed, onChange }) {
  return html`<${Pick} value=${value} options=${(ed.prog.menus || []).map((m) => m.name)} missing="(no such menu)" onChange=${onChange} />`;
}

function TimerPick({ value, ed, onChange }) {
  return html`<${Pick} value=${value} options=${ed.timers.map((t) => t.name)} missing="(no such timer)" onChange=${onChange} />`;
}

function Text({ value, onChange, width = 150, placeholder, max = 60, title }) {
  return html`<${Field} sm width=${width} value=${value || ""} maxLength=${max} placeholder=${placeholder} title=${title} onChange=${onChange} />`;
}

function X({ onClick, title = "Take this block out" }) {
  return html`<button type="button" class="bk-x" aria-label=${title} ...${tip(title)}
    onClick=${(e) => { e.stopPropagation(); onClick(); }}>×</button>`;
}
// PAD-2306: the copy goes right under what it copies
export function Dup({ onClick, title }) {
  return html`<button type="button" class="bk-x bk-dup" aria-label=${title} ...${tip(title)}
    onClick=${(e) => { e.stopPropagation(); onClick(); }}><${Icon} name="copy" /></button>`;
}
// PAD-2404: a comment, the mode maker's own words on a block or a When (its "comment" key; the game never gets it).
// The pen shows it on hover and opens a box to write it in. What is typed is kept as it is typed, so nothing is lost
// however the box closes, and Undo takes it back.
export const COMMENT_MAX = 2000;
export function Pen({ b, path, ed, add = "Add a comment" }) {
  const words = typeof b.comment === "string" ? b.comment : "";
  const shut = useRef(null);
  useEffect(() => () => { if (shut.current) shut.current(false); }, []);
  const label = words ? "Change this comment" : add;
  return html`<button type="button" class=${cx("bk-x bk-pen", words && "on")} aria-label=${label} aria-haspopup="dialog"
    ...${tip(words ? { head: "Comment", lines: words.split("\n") } : label)}
    onClick=${(e) => { e.stopPropagation(); shut.current = openComment(e.currentTarget, words, (v) => ed.setComment(path, v)); }}><${Icon} name="edit" /></button>`;
}
// PAD-2585: a When's comment, on a line of its own above it (Ben: to find a script without reading its blocks). One line
// high, the rest on hover; a press opens the box. Always drawn, so the box stays open while its words are all deleted.
export const HAT_COMMENT = "Add a comment, shown on a line above this block";
export function Says({ b, path, ed }) {
  const words = typeof b.comment === "string" ? b.comment : "";
  const shut = useRef(null);
  useEffect(() => () => { if (shut.current) shut.current(false); }, []);
  if (!words.trim()) return null;
  return html`<button type="button" class="bk-says notr" aria-haspopup="dialog" ...${tip({ head: "Comment", lines: words.split("\n") })}
    onClick=${(e) => { e.stopPropagation(); shut.current = openComment(e.currentTarget, words, (v) => ed.setComment(path, v)); }}>${words.trim()}</button>`;
}
let shutComment = null;
function openComment(anchor, words, onChange) {
  if (shutComment) shutComment(false);
  const host = document.createElement("div");
  document.body.appendChild(host);
  const close = (back = true) => {
    if (shutComment !== close) return;
    shutComment = null;
    document.removeEventListener("mousedown", away, true);
    render(null, host);
    host.remove();
    if (back && anchor.isConnected) anchor.focus();
  };
  const away = (e) => { if (!host.contains(e.target)) close(false); };
  document.addEventListener("mousedown", away, true);
  shutComment = close;
  render(html`<${CommentBox} anchor=${anchor} words=${words} onChange=${onChange} close=${close} />`, host);
  return close;
}
function CommentBox({ anchor, words, onChange, close }) {
  const box = useRef(null);
  const [v, setV] = useState(words);
  const place = () => {
    if (!box.current || !anchor.isConnected) return;                 // its line went with its last word: stay put
    const el = box.current, r = anchor.getBoundingClientRect(), z = pageZoom();
    const x = Math.min(window.innerWidth / z - el.offsetWidth - 8, r.right / z - el.offsetWidth);
    let y = r.bottom / z + 4;
    if (y + el.offsetHeight > window.innerHeight / z - 8) y = r.top / z - el.offsetHeight - 4;
    el.style.left = Math.max(8, x) + "px";
    el.style.top = Math.max(8, y) + "px";
  };
  // the first word puts a line above a When and the last takes it away, which moves the pen (the second frame: it is drawn)
  useEffect(() => { requestAnimationFrame(() => requestAnimationFrame(place)); }, [!v.trim()]);
  useLayoutEffect(() => {
    place();
    const t = box.current.querySelector("textarea");
    t.focus();
    t.setSelectionRange(t.value.length, t.value.length);
  }, []);
  const type = (e) => { setV(e.target.value); onChange(e.target.value); };
  const onKey = (e) => {
    if (e.key !== "Escape" && !(e.key === "Enter" && (e.ctrlKey || e.metaKey))) return;
    e.preventDefault(); e.stopPropagation();
    close();
  };
  return html`<div class="menu bk-comment" ref=${box} role="dialog" aria-label="Comment" onKeyDown=${onKey}>
    <textarea class="area" rows="4" maxlength=${COMMENT_MAX} value=${v} onInput=${type} aria-label="Comment"
      placeholder="What this does, or why it is here…"></textarea>
    <div class="row"><span class="small muted grow">The game never shows comments.</span>
      ${v ? html`<${Button} size="sm" kind="ghost" onClick=${() => { onChange(""); close(); }}>Delete<//>` : null}
      <${Button} size="sm" onClick=${() => close()}>Done<//></div>
  </div>`;
}

// ------------------------------------------------------------------ values and conditions
// A slot: empty, it is a hole to drop a value into (or press for a menu); filled, the value's
// own block, which can hold slots of its own.
// PAD-2537: a number just put in a slot is ready to type over: its box takes the keys with the whole number highlighted.
function typeOver(root, path, tpl) {
  if (tpl.k !== "num" || !root) return;
  // the second frame: the box is drawn by then, and holds the new number when it took another number's place
  requestAnimationFrame(() => requestAnimationFrame(() => {
    const box = root.querySelector(`[data-bk-slot="${path.join("/")}"] input`);
    if (box) { box.focus({ preventScroll: true }); box.select(); }
  }));
}
function slotMenu(e, kind, ed, path) {
  const root = e.currentTarget.closest(".bk-ws, .rc-grid") || document;
  const conds = () => condTemplates(ed.ch).map((t) => ({ label: condWord(t), onClick: () => ed.set(path, t) }));
  const values = () => valueTemplates(ed.ch, ed.vars, ed.timers, ed.prog).map((t) => ({ label: valueTplWord(ed.ch, t), onClick: () => { ed.set(path, t); typeOver(root, path, t); } }));
  const inputs = (kind !== "bool" && ed.own ? ed.own.inputs : []).filter((i) => i.kind === "num")
    .map((i) => ({ label: "the input " + i.name, onClick: () => ed.set(path, { k: "input", n: i.n }) }));   // PAD-2711
  openMenu(e.currentTarget, kind === "bool" ? conds() : kind === "any" ? [...inputs, ...values(), ...conds()] : [...inputs, ...values()]);   // PAD-2413: any = both
}

function Slot({ kind, value, path, ed, optional, empty }) {
  const over = useLit(ed, (to) => !!(to && samePath(to.slot, path)));
  const drop = { "data-bk-slot": path.join("/"), "data-bk-kind": kind };   // dropZone finds it by these
  if (!value) {
    return html`<button type="button" class=${cx("bk-slot", kind, over && "over")} ...${drop}
      onClick=${(e) => slotMenu(e, kind, ed, path)} ...${tip(kind === "bool" ? "A condition: drop one here, or press to pick" : kind === "any" ? "A value or a condition: drop one here, or press to pick" : "A value: drop one here, or press to pick")}>
      ${kind === "bool" ? "condition" : kind === "any" ? "data" : empty || (optional ? "(no number)" : "value")}</button>`;
  }
  const shape = kind === "any" ? (value.k in COND_WORDS ? "bool" : "num") : kind;
  return html`<span class=${cx("bk-rep", shape, over && "over")} ...${drop}>
    ${shape === "bool" ? html`<${Cond} e=${value} path=${path} ed=${ed} />` : html`<${Val} e=${value} path=${path} ed=${ed} />`}
    <${X} title="Empty this slot" onClick=${() => ed.set(path, null)} />
  </span>`;
}

function Val({ e, path, ed }) {
  const set = (k, v) => ed.set([...path, k], v);
  switch (e.k) {
    case "num": return html`<${Num} value=${e.v} onChange=${(v) => set("v", v)} width=${96} />`;
    case "input": return html`<span class="bk-w" ...${tip(TIP.input)}>input</span><${Pick} value=${String(e.n)} missing="(taken out)"
      options=${(ed.own ? ed.own.inputs : []).filter((i) => i.kind === "num").map((i) => [String(i.n), i.name])} onChange=${(v) => set("n", Number(v))} />`;   // PAD-2711
    case "var": return html`<${Pick} value=${e.name} options=${ed.vars.map((v) => v.name)} missing="(no such variable)"
      onChange=${(v) => set("name", v)} />`;
    case "hits": return isJjp(ed.ch) ? html`<span class="bk-w" ...${tip("How many times the switch was hit since the mode started")}>hits since it started of</span><${ShotPick} value=${e.shot} ed=${ed} onChange=${(v) => set("shot", v)} />`
      : html`<span class="bk-w" ...${tip(TIP.hits)}>hits of</span><${ShotPick} value=${e.shot} ed=${ed} onChange=${(v) => set("shot", v)} />`;
    case "mode_hits": return html`<span class="bk-w" ...${tip(TIP.modeHits)}>hits since it started of</span><${ShotPick} value=${e.shot} ed=${ed} onChange=${(v) => set("shot", v)} />`;
    case "timer_left": return html`<span class="bk-w" ...${tip(TIP.timerLeft)}>ms left on</span><${TimerPick} value=${e.timer} ed=${ed} onChange=${(v) => set("timer", v)} />`;
    case "menu_pick": return html`<span class="bk-w" ...${tip(TIP.menuPick)}>the item picked from</span><${MenuPick} value=${e.menu} ed=${ed} onChange=${(v) => set("menu", v)} />`;
    case "video_result": if (isJjp(ed.ch)) return html`<span class="bk-w" ...${tip(JTIP.videoResult)}>its video mode:</span><${Pick} value=${e.what || "won"} options=${JJP_VIDEO_WHAT} width=${150} onChange=${(v) => set("what", v)} />`;
      return html`<${Pick} value=${e.what || "phases_won"} options=${VIDEO_WHAT} width=${150} onChange=${(v) => set("what", v)} />
      ${e.what === "phase_won" ? html`<${Pick} value=${String(e.phase || 1)} options=${Array.from({ length: 8 }, (_, i) => [String(i + 1), String(i + 1)])} width=${54} onChange=${(v) => set("phase", Number(v))} />` : null}
      <span class="bk-w" ...${tip(TIP.videoResult)}>of the last play of</span><${VideoPick} value=${e.video} ed=${ed} onChange=${(v) => set("video", v)} />`;
    case "setting": return html`<span class="bk-w" ...${tip(JTIP.setting)}>the setting</span><${Pick} value=${e.key} options=${ed.ch.settings || []} missing="(not a row of the mode)" onChange=${(v) => set("key", v)} />`;
    case "weapon_mult": return html`<span class="bk-w" ...${tip(JTIP.weaponMult)}>the weapon multiplier</span>`;
    case "combo_steps": return html`<span class="bk-w" ...${tip(TIP.comboSteps)}>shots made of</span><${Pick} value=${e.combo} options=${comboNames(ed.prog)} missing="(no combo has that name)" onChange=${(v) => set("combo", v)} />`;
    case "op": return html`<span class="bk-w">(</span><${Slot} kind="num" value=${e.a} path=${[...path, "a"]} ed=${ed} />
      <${Pick} value=${e.op} options=${OPS} width=${/<<|>>/.test(e.op) ? undefined : e.op === "&~" ? 104 : /[&|^]/.test(e.op) ? 78 : 58} title=${TIP.opPick} onChange=${(v) => set("op", v)} />
      <${Slot} kind="num" value=${e.b} path=${[...path, "b"]} ed=${ed} /><span class="bk-w">)</span>`;
    default: return html`<span class="bk-w" ...${tip(TIP[e.k] || "")}>${valueWord(ed.ch, e.k)}</span>`;
  }
}

function Cond({ e, path, ed }) {
  switch (e.k) {
    case "cmp": return html`<${Slot} kind="num" value=${e.a} path=${[...path, "a"]} ed=${ed} />
      ${onBits(e.a) ? html`<${Pick} value=${bitTruth(e) || e.op} options=${[...TRUTHS, ...CMPS]} width=${bitTruth(e) ? 90 : 54} title=${TIP.truePick} onChange=${(v) => ed.set(path, pickTruth(e, v))} />`
        : html`<${Pick} value=${e.op} options=${CMPS} width=${54} onChange=${(v) => ed.set([...path, "op"], v)} />`}
      ${bitTruth(e) ? null : html`<${Slot} kind="num" value=${e.b} path=${[...path, "b"]} ed=${ed} />`}`;
    case "and": case "or": return html`<${Slot} kind="bool" value=${e.a} path=${[...path, "a"]} ed=${ed} />
      <span class="bk-w b">${e.k}</span><${Slot} kind="bool" value=${e.b} path=${[...path, "b"]} ed=${ed} />`;
    case "not": return html`<span class="bk-w b">not</span><${Slot} kind="bool" value=${e.a} path=${[...path, "a"]} ed=${ed} />`;
    case "played": return html`<span class="bk-w" ...${tip(JTIP.played)}>the player has played</span><${Pick} value=${e.mode} options=${az(ed.ch.played)} width=${200} missing="(not on this game)" onChange=${(v) => ed.set([...path, "mode"], v)} />`;
    case "lamp_fitted": return html`<${Pick} value=${e.lamp} options=${az(ed.ch.lamps)} width=${200} missing="(not on this game)" onChange=${(v) => ed.set([...path, "lamp"], v)} /><span class="bk-w" ...${tip(JTIP.lampFitted)}>is on this machine</span>`;
    case "drops": {                                                                                                // PAD-2739
      const pick = (what) => ed.set(path, { ...e, what: what.split(":")[0], target: Number(what.split(":")[1] || 0) });
      const one = e.target > 0;
      return html`<${Pick} value=${one ? `${e.what}:${e.target}` : e.what} options=${one ? dropOne(ed.ch) : dropMany(ed.ch, e.what)} width=${260} missing="(not on this game)" onChange=${pick} />
        <span class="bk-w" ...${tip(one ? TIP.drops_one : TIP.drops_bank)}>${one ? "is" : "are"}</span><${Pick} value=${e.state} options=${one ? DROP_ONE : DROP_MANY} onChange=${(v) => ed.set([...path, "state"], v)} />`;
    }
    case "video_playing": return html`<span class="bk-w" ...${tip(JTIP.videoPlaying)}>its video mode is playing</span>`;
    default: return html`<span class="bk-w" ...${tip(TIP[e.k] || "")}>${COND_WORDS[e.k] || e.k}</span>`;
  }
}

// ------------------------------------------------------------------ statements
function StmtBody({ b, path, ed }) {
  const set = (k, v) => ed.set([...path, k], v);
  if (b.op === "my") return html`<${MyCall} b=${b} path=${path} ed=${ed} />`;   // PAD-2711
  if (isJjp(ed.ch)) {
    const jj = jjpStmtBody(b, path, ed, set);
    if (jj) return jj;
  }
  switch (b.op) {
    case "start_mode": return modeTarget(b, ed, set, "Start", html`<span class="bk-w">Start the mode</span>`);
    case "place_pass": return html`<span class="bk-w" ...${tip(isJjp(ed.ch) ? PBTIP.pass : PASS_TIP)}>Let the game's mode run</span>`;   // PAD-2005
    case "end_mode": {   // PAD-706: the battle it took the place of, won; PAD-710: the game's mode, completed
      const hats = ((ed.prog || {}).scripts || []).map((sc) => (sc.hat || {}).kind);
      const place = hats.includes("game_mode") && !hats.includes("battle");
      const words = modeTarget(b, ed, set, "End", html`<span class="bk-w">End the mode</span>`);
      return !b.mode && ((ed.ch.roster || []).length || (ed.ch.places || []).length || b.won)   // PAD-2240: won is this mode's only
        ? html`${words}<${Pick} value=${b.won ? "won" : "-"} options=${place ? END_PLACE_OPTS : END_OPTS} onChange=${(v) => set("won", v === "won")} title=${place ? END_PLACE_TIP : END_WON_TIP} />`
        : words;
    }
    case "light_mode": {
      // PAD-503: lit at a shot, with one more insert of the card's (a villain's), as the game's mini-wizards are
      // PAD-521: several inserts (a chase runs across them, as the game cycles its villains), and one more held solid
      const ins = ed.ch.inserts || [];
      const opts = [["-", "none"], ...az(ins).map((n) => [n, n])];
      const names = String(b.insert || "").split(",").map((n) => n.trim()).filter(Boolean);
      const setNames = (list) => set("insert", list.filter(Boolean).join(","));
      const none = ins.length ? undefined : "This card's game has no inserts a mode can light: only the mode is lit.";
      const more = ins.find((n) => !names.includes(n));
      return html`<span class="bk-w" ...${tip(TIP.lightMode)}>Light the mode at</span><${ShotPick} value=${b.shot} ed=${ed} onChange=${(v) => set("shot", v)} />
        <span class="bk-w">and the insert${names.length > 1 ? "s" : ""}</span>
        ${(names.length ? names : ["-"]).map((n, i) => html`<${Pick} value=${n} options=${opts} missing="(not on this game)" width=${200} title=${none}
          onChange=${(v) => { const l = [...names]; if (v === "-") l.splice(i, 1); else l[i] = v; setNames(l); }} />`)}
        ${names.length && names.length < LIT_INSERTS_MAX && more ? html`<button type="button" class="bk-add" onClick=${() => setNames([...names, more])}
          ...${tip(TIP.litMore)}>+ insert</button>` : null}
        <${LightColor} one=${oneColour(ed.ch, b.shot) && names.every((n) => oneColour(ed.ch, "", n))} value=${b.color || "#ffd000"} onChange=${(v) => set("color", v)}
          title=${oneColour(ed.ch, b.shot) ? "The inserts' color. The shot's own light has one color, so it does not show there." : "The lights' color"} />
        <${Pick} value=${b.pattern} options=${LIT_PATTERNS} onChange=${(v) => set("pattern", v)} />
        <span class="bk-w" ...${tip(TIP.litSolid)}>and hold</span><${Pick} value=${b.solid || "-"} options=${opts} missing="(not on this game)" width=${200}
          title=${none} onChange=${(v) => set("solid", v === "-" ? "" : v)} />
        ${b.solid ? html`<${LightColor} one=${oneColour(ed.ch, "", b.solid)} value=${b.solid_color || "#ffffff"} onChange=${(v) => set("solid_color", v)}
          title="That insert's color" />` : null}<span class="bk-w">solid</span>`;
    }
    case "unlight_mode": {
      // PAD-600: this mode's light, or another mode's of the project (only one target qualified at a time)
      const others = (ed.ch.modes || []).map((m) => [m.slug, m.name]);
      return html`<span class="bk-w" ...${tip(TIP.unlight)}>Put out the light of</span><${Pick} value=${b.mode || "-"}
        options=${[["-", "this mode"], ...others]} missing="(no such mode)" width=${200} onChange=${(v) => set("mode", v === "-" ? "" : v)} />`;
    }
    case "online_add": return html`<span class="bk-w" ...${tip(TIP.onlineAdd)}>Add</span><${Slot} kind="num" value=${b.by} path=${[...path, "by"]} ed=${ed} />
      <span class="bk-w">to the online count</span><${Text} value=${b.count} width=${130} max=${23} placeholder="rescued" onChange=${(v) => set("count", v.replace(/[^A-Za-z0-9_.-]/g, "_"))} />`;   // PAD-1479
    case "set_hits": return html`<span class="bk-w" ...${tip(TIP.setHits)}>Set the hits of</span><${ShotPick} value=${b.shot} ed=${ed} onChange=${(v) => set("shot", v)} />
      <span class="bk-w">to</span><${Slot} kind="num" value=${b.value} path=${[...path, "value"]} ed=${ed} />`;
    case "score": return html`<span class="bk-w">Score</span><${Slot} kind="num" value=${b.points} path=${[...path, "points"]} ed=${ed} /><span class="bk-w">points</span>`;
    case "set": return html`<span class="bk-w">Set</span><${Pick} value=${b.var} options=${ed.vars.map((v) => v.name)} missing="(no such variable)" onChange=${(v) => set("var", v)} />
      <span class="bk-w">to</span><${Slot} kind="num" value=${b.value} path=${[...path, "value"]} ed=${ed} />`;
    case "change": return html`<span class="bk-w">Change</span><${Pick} value=${b.var} options=${ed.vars.map((v) => v.name)} missing="(no such variable)" onChange=${(v) => set("var", v)} />
      <${Pick} value=${b.how || "add"} options=${CHANGE_HOWS} title=${TIP.changeHow}
        onChange=${(v) => set("how", v === "add" ? undefined : v)} /><${Slot} kind="num" value=${b.by} path=${[...path, "by"]} ed=${ed} />`;   // PAD-2235
    case "callout": {
      const opts = [...inputOpts(ed, "sound"), ...az(ed.ch.callouts, byLabel).map((c) => ({ value: c.role || String(c.id), label: c.label }))];
      const cur = b.role || (b.id != null ? String(b.id) : "");
      return html`<span class="bk-w">Say</span><${Pick} value=${cur} options=${opts}
        onChange=${(v) => { const c = (ed.ch.callouts || []).find((x) => (x.role || String(x.id)) === v);
          ed.edit((d) => { const t = at(d, path); delete t.role; delete t.id; if (v.startsWith("@in")) t.role = v; else if (c && c.role) t.role = c.role; else t.id = Number(v); }); }} />`;
    }
    case "words": return html`<span class="bk-w">Show</span><${Text} value=${b.text} onChange=${(v) => set("text", v)} placeholder="words" />
      <span class="bk-w">and</span><${Slot} kind="num" optional value=${b.value} path=${[...path, "value"]} ed=${ed} /><span class="bk-w">on its screen</span>`;
    case "light_shot": {
      const one = oneColour(ed.ch, b.shot, b.insert);
      const dark = one && (b.pattern === "off" || !levelPct(b.color || "#ffd000"));     // PAD-2521: off has no pattern
      return html`<span class="bk-w" ...${tip(TIP.lightShot)}>Light</span><${LightPick} b=${b} path=${path} ed=${ed} />
      ${one || b.pattern !== "off" ? html`<${LightColor} one=${one} value=${b.pattern === "off" ? "#000000" : b.color || "#ffd000"} title="The insert's color"
        onChange=${(v) => ed.edit((d) => { const t = at(d, path); t.color = v; if (t.pattern === "off") t.pattern = "solid"; })} />` : null}
      ${dark ? null : html`<${Pick} value=${b.pattern} options=${one ? PATTERNS.filter(([p]) => p !== "off") : PATTERNS} title=${b.pattern === "hurry" ? TIP.hurry : undefined} onChange=${(v) => set("pattern", v)} />`}
      ${!dark && PACED.includes(b.pattern) ? html`<span class="bk-w" ...${tip(TIP.rate)}>every</span><${Slot} kind="num" optional empty="its usual pace"
        value=${b.rate} path=${[...path, "rate"]} ed=${ed} /><span class="bk-w">ms</span>` : null}`;
    }
    case "show": {
      const shows = (ed.ch.light || {}).shows || [];
      const mine = (ed.prog.shows || []).map((s) => s.name).filter(Boolean);        // PAD-646: the mode's own, by name
      const MINE = "mine:";
      const pick = (v) => ed.edit((d) => {
        const t = at(d, path);
        if (v.startsWith(MINE)) { t.show = "mine"; t.name = v.slice(MINE.length); delete t.steps; return; }
        delete t.name;
        if (v === "own") {
          const from = shows.find((x) => x.key === t.show) || shows[0];
          if (!(t.steps || []).length) t.steps = clone((from || {}).steps || []);
        } else delete t.steps;
        t.show = v;
      });
      const cur = b.show === "mine" ? MINE + (b.name || "") : b.show;
      const opts = [...mine.map((n) => ({ value: MINE + n, label: n, group: "The mode's own (Light shows)" })),
        ...shows.map((x) => ({ value: x.key, label: x.label, group: "Ready-made" })), { value: "own", label: "its own steps…", group: "Ready-made" }];
      if (b.show === "mine" && !mine.includes(b.name || "")) opts.unshift({ value: cur, label: b.name ? `${b.name} (not one of the mode's shows)` : "(one of the mode's shows: make it under Light shows)" });
      return html`<span class="bk-w" ...${tip(TIP.show)}>Run the light show</span><${Pick} value=${cur} options=${opts} onChange=${pick} />`;
    }
    case "lights_off": return html`<span class="bk-w" ...${tip(TIP.handBack)}>Hand back the lights of</span><${LightPick} b=${b} path=${path} ed=${ed} every />`;
    case "add_time": return html`<span class="bk-w" ...${tip(TIP.addTime)}>Add</span><${Slot} kind="num" value=${b.seconds} path=${[...path, "seconds"]} ed=${ed} /><span class="bk-w">seconds</span>`;
    case "set_time": return b.at_least   // PAD-658: Keep at least N seconds on the clock
      ? html`<span class="bk-w" ...${tip(TIP.atLeast)}>Keep at least</span><${Slot} kind="num" value=${b.seconds} path=${[...path, "seconds"]} ed=${ed} /><span class="bk-w">seconds on the clock</span>`
      : html`<span class="bk-w" ...${tip(TIP.setTime)}>Set the clock to</span><${Slot} kind="num" value=${b.seconds} path=${[...path, "seconds"]} ed=${ed} /><span class="bk-w">seconds</span>`;
    case "multiball": {
      // PAD-1668: a fixed count, or one worked out as it runs (1 + the phases a video mode won), kept to 2..6
      const worked = b.balls && typeof b.balls === "object";
      return html`<span class="bk-w">Multiball of</span>${worked
        ? html`<${Slot} kind="num" value=${b.balls} path=${[...path, "balls"]} ed=${ed} />`
        : html`<${Num} value=${b.balls} width=${44} onChange=${(v) => set("balls", v)} />`}
      <button type="button" class="bk-x" aria-label=${worked ? "A fixed number of balls" : "Balls worked out as it runs"}
        ...${tip(worked ? "A fixed number of balls instead" : "Work the balls out as it runs: 1 + the phases a video mode won, a variable... (kept to 2 to 6)")}
        onClick=${() => set("balls", worked ? 2 : { k: "op", op: "+", a: num(1), b: null })}>${worked ? "#" : "ƒ"}</button>
      <span class="bk-w">balls, ball save</span><${Num} value=${b.save} width=${44} onChange=${(v) => set("save", v)} /><span class="bk-w">s</span>`;
    }
    case "drain_to_one": return html`<span class="bk-w">Take the extra balls away (the flippers off until they drain, one ball back to the plunger)</span>`;
    case "ball_save": return html`<${BallSave} b=${b} path=${path} ed=${ed} set=${set} />`;
    case "ball_save_stop": return html`<span class="bk-w">Stop the ball save</span>`;   // PAD-2743
    case "log": {                                                         // PAD-2413: a line of text, or a value's state
      const data = b.what === "data";
      const as = (v) => { const { what, value, ...rest } = b; ed.set(path, v === "data" ? { ...rest, what: "data", value: null } : rest); };
      return html`<span class="bk-w">Write</span><${Pick} value=${data ? "data" : "text"} options=${[["text", "text"], ["data", "data"]]} width=${68} label="Text or data" title=${TIP.logWhat} onChange=${as} />
        ${data ? html`<${Slot} kind="any" value=${b.value} path=${[...path, "value"]} ed=${ed} /><span class="bk-w">named</span>` : null}
        <${Text} value=${b.text} onChange=${(v) => set("text", v)} placeholder=${data ? "its own name" : "a line"} /><span class="bk-w">in the log</span>`;
    }
    case "hud_text": return html`<span class="bk-w">Show</span><${Text} value=${b.text} max=${40} width=${220} onChange=${(v) => set("text", v)} placeholder="words" />
      <span class="bk-w">and</span><${Slot} kind="num" optional value=${b.value} path=${[...path, "value"]} ed=${ed} />
      <span class="bk-w">as the HUD's</span><${Pick} value=${b.which} options=${WHICH} onChange=${(v) => set("which", v)} />`;
    case "hud_counter": return html`<span class="bk-w">Set the HUD's</span><${Pick} value=${b.counter} options=${COUNTERS}
        onChange=${(v) => set("counter", Number(v))} /><span class="bk-w">to</span><${Slot} kind="num" value=${b.value} path=${[...path, "value"]} ed=${ed} />
      <${Check} checked=${b.sub != null} label="and its line to" onChange=${(on) => set("sub", on ? "" : null)} />
      ${b.sub != null ? html`<${Text} value=${b.sub} max=${16} width=${120} onChange=${(v) => set("sub", v)} placeholder="words" />` : null}
      <${Check} checked=${b.label != null} label="and its label to" onChange=${(on) => set("label", on ? "" : null)} />
      ${b.label != null ? html`<${Text} value=${b.label} max=${16} width=${110} onChange=${(v) => set("label", v)} placeholder="label" />` : null}`;
    case "menu_open": return html`<span class="bk-w" ...${tip(TIP.menuOpen)}>Open the menu</span><${MenuPick} value=${b.menu} ed=${ed} onChange=${(v) => set("menu", v)} />`;
    case "video_play": return html`<span class="bk-w" ...${tip(TIP.videoPlay)}>Play the video mode</span><${VideoPick} value=${b.video} ed=${ed} onChange=${(v) => set("video", v)} />
      <span class="bk-w" ...${tip(TIP.videoMult)}>with a multiplier of</span><${Slot} kind="num" value=${b.multiplier} path=${[...path, "multiplier"]} ed=${ed} />`;
    case "menu_close": return html`<span class="bk-w" ...${tip(TIP.menuClose)}>Close the menu</span><${MenuPick} value=${b.menu} ed=${ed} onChange=${(v) => set("menu", v)} />`;
    case "fade": return html`<span class="bk-w" ...${tip(TIP.fade)}>Fade the screen to</span>
      <input type="color" class="bk-color" value=${b.color || "#000000"} onInput=${(e) => set("color", e.target.value)} ...${tip("The color it fades to")} />
      <${Pick} value=${b.style || "flat"} options=${FADE_STYLES} onChange=${(v) => set("style", v)} />
      <${Slot} kind="num" value=${b.to} path=${[...path, "to"]} ed=${ed} /><span class="bk-w">% over</span>
      <${Slot} kind="num" value=${b.ms} path=${[...path, "ms"]} ed=${ed} /><span class="bk-w">ms</span>`;
    case "hud_gauge": return html`<span class="bk-w">Fill the HUD's gauge to</span><${Slot} kind="num" value=${b.value} path=${[...path, "value"]} ed=${ed} /><span class="bk-w">pips</span>`;
    case "hud_progress": return html`<span class="bk-w">Show on the progress panel</span><${Slot} kind="num" value=${b.value} path=${[...path, "value"]} ed=${ed} />`;
    case "roster_progress": return html`<span class="bk-w">Show on its selection screen tile</span><${Slot} kind="num" value=${b.done} path=${[...path, "done"]} ed=${ed} /><span class="bk-w">of</span><${Slot} kind="num" value=${b.of} path=${[...path, "of"]} ed=${ed} />`;
    case "hud_award": return html`<span class="bk-w" ...${tip(TIP.hudAward)}>Award</span><${Text} value=${b.text} max=${40} width=${120} onChange=${(v) => set("text", v)} placeholder="words" />
      <span class="bk-w">and</span><${Slot} kind="num" optional value=${b.value} path=${[...path, "value"]} ed=${ed} />
      <span class="bk-w">over</span><${Text} value=${b.sub} max=${40} width=${120} onChange=${(v) => set("sub", v)} placeholder="a smaller line" />
      <span class="bk-w">for</span><${Num} value=${b.seconds} width=${40} onChange=${(v) => set("seconds", v)} /><span class="bk-w">s</span>`;
    case "timer_start": return html`<span class="bk-w" ...${tip(TIP.timerStart)}>Start timer</span><${TimerPick} value=${b.timer} ed=${ed} onChange=${(v) => set("timer", v)} />
      <span class="bk-w">at</span><${Slot} kind="num" value=${b.ms} path=${[...path, "ms"]} ed=${ed} /><span class="bk-w">ms</span>`;
    case "timer_stop": return html`<span class="bk-w">Stop timer</span><${TimerPick} value=${b.timer} ed=${ed} onChange=${(v) => set("timer", v)} />`;
    case "clip": return html`<span class="bk-w">Play the clip</span><${Pick} value=${b.clip} options=${(ed.prog.clips || []).map((x) => x.name)} missing="(not one of its own)" onChange=${(v) => set("clip", v)} />
      <${Pick} value=${b.where} options=${CLIP_WHERE} title=${TIP.where} onChange=${(v) => set("where", v)} />`;
    case "music": return html`<span class="bk-w" ...${tip(TIP.bed)}>Play the music</span><${Pick} value=${b.bed || ""}
        options=${[["", "its own music"], ...(ed.prog.beds || []).map((x) => [x.name, x.name])]} missing="(not one of its beds)"
        onChange=${(v) => set("bed", v)} />`;
    case "sound": {
      const opts = [["-", "nothing"], ...az(ed.ch.callouts, byLabel).map((c) => [c.role || String(c.id), c.label])];
      const cur = b.fallback == null || b.fallback === "" ? "-" : String(b.fallback);
      return html`<span class="bk-w">Play the sound</span><${Pick} value=${b.sound} options=${[...inputOpts(ed, "sound"), ...(ed.prog.sounds || []).map((x) => x.name)]} missing="(not one of its own)" onChange=${(v) => set("sound", v)} />
        <span class="bk-w" ...${tip(TIP.fallback)}>else say</span><${Pick} value=${cur} options=${opts} title=${TIP.fallback}
          onChange=${(v) => set("fallback", v === "-" ? null : (/^[0-9]+$/.test(v) ? Number(v) : v))} />`;
    }
    case "disc": return b.to === "stop"     // PAD-2742
      ? html`<${Pick} value=${b.what || "both"} options=${DISC_STOP} title=${TIP.discStop} onChange=${(v) => set("what", v)} />`
      : html`<${Pick} value=${b.what || "both"} options=${DISC_RUN} title=${TIP.disc} onChange=${(v) => set("what", v)} />
      <span class="bk-w">for</span><${Slot} kind="num" value=${b.ms} path=${[...path, "ms"]} ed=${ed} /><span class="bk-w">ms,</span>
      <${Pick} value=${b.pulse || "steady"} options=${DISC_PULSE} title=${TIP.discPulse} onChange=${(v) => set("pulse", v)} />
      ${b.pulse === "pulses" ? html`<${Slot} kind="num" value=${b.on} path=${[...path, "on"]} ed=${ed} /><span class="bk-w">ms on,</span>
        <${Slot} kind="num" value=${b.off} path=${[...path, "off"]} ed=${ed} /><span class="bk-w">ms off</span>` : null}
      ${b.what !== "magnet" && (ed.ch.disc_dirs > 1 || b.dir) ? html`<${Pick} value=${b.dir || ""} options=${DISC_DIRS} label="Direction" onChange=${(v) => set("dir", v)} />` : null}`;
    case "hold": return html`<span class="bk-w" ...${tip(TIP.hold)}>Hold the</span><${Pick} value=${b.what}
        options=${az(ed.ch.mechs, byLabel).map((m) => [m.name, m.label])} missing="(not on this game)" onChange=${(v) => set("what", v)} />
      <span class="bk-w">for</span><${Slot} kind="num" value=${b.ms} path=${[...path, "ms"]} ed=${ed} /><span class="bk-w">ms,</span>
      <${Pick} value=${b.clock || ""} options=${HOLD_CLOCK} title=${TIP.holdClock} onChange=${(v) => set("clock", v)} />`;
    case "scoop_hold": return html`<span class="bk-w" ...${tip(TIP.scoopHold)}>Hold</span><${Pick} value=${b.which || "next"} options=${SCOOP_WHICH} onChange=${(v) => set("which", v)} />
      <span class="bk-w">in the scoop for</span><${Slot} kind="num" value=${b.ms} path=${[...path, "ms"]} ed=${ed} /><span class="bk-w">ms</span>`;
    case "let_go": return html`<span class="bk-w" ...${tip(TIP.letGo)}>Let go of</span><${Pick} value=${b.what}
        options=${[["*", "everything it holds"], ...az(ed.ch.mechs, byLabel).map((m) => [m.name, "the " + m.label]), ["scoop", "the scoop"]]}
        missing="(not on this game)" onChange=${(v) => set("what", v)} />`;
    case "game_show": {
      // PAD-418: by the port's name, grouped by its kind for it
      // PAD-2036: a Pinball Brothers game's shows have no kind or length: one group, by name
      const groups = { flashy: "Flashy (a start)", subdued: "Subdued (an end)", accent: "Accent (a moment)", game: "The game's light shows" };
      const opts = Object.keys(groups).flatMap((k) => az(ed.ch.game_shows, byItsName).filter((x) => x.kind === k)
        .map((x) => ({ value: x.name, label: x.secs ? `${x.name} (${x.secs} s)` : x.name, group: groups[k] })))
        // PAD-1476: and the shows the game's own modes start, by the game's number, under the mode
        .concat((ed.ch.mode_shows || []).map((x) => ({ value: x.value, label: `${x.label}${x.checked === false ? " (not checked on this game)" : ""}`, group: `From ${x.group}` })));
      return html`<span class="bk-w" ...${tip(TIP.gameShow)}>Play the game's light show</span><${GameShowPick} value=${b.name}
        opts=${opts} pick=${ed.ch.show_pick} onChange=${(v) => set("name", v)} />`;
    }
    case "game_wizard": {
      // PAD-436: by the port's name; lit for the game's start shot, or started at once
      const shotWord = ed.ch.wizard_shot ? `the ${ed.ch.wizard_shot} starts it` : "its start shot starts it";
      // PAD-473: one the game lights for no start shot of its own (most games but Bond) can only be started
      const canLight = !b.name || (ed.ch.wizard_lights || []).includes(b.name);
      const how = canLight ? (b.how || "light") : "start";
      return html`<${Pick} value=${how} options=${canLight ? [["light", "Light"], ["start", "Start"]] : [["start", "Start"]]} onChange=${(v) => set("how", v)} />
        <span class="bk-w" ...${tip(TIP.gameWizard)}>the game's mini-wizard</span><${Pick} value=${b.name}
        options=${az(ed.ch.game_wizards, byItsName).map((w) => [w.name, w.film ? `${w.name} (${w.film})` : w.name])} missing="(not on this game)" width=${260}
        onChange=${(v) => set("name", v)} />${how === "light" ? html`<span class="bk-w">: ${shotWord}</span>` : null}`;
    }
    case "building": return html`<span class="bk-w" ...${tip(TIP.building)}>Move the building to</span><${Pick} value=${String(b.floor ?? "3")} options=${BUILDING_FLOOR} onChange=${(v) => set("floor", v)} />`;
    case "toy": return html`<span class="bk-w" ...${tip(TIP.toy)}>Move the</span><${Pick} value=${b.what}
        options=${az(ed.ch.toys, byLabel).map((m) => [m.name, m.label])} missing="(not on this game)" onChange=${(v) => set("what", v)} />
      <${Pick} value=${b.action} options=${(((ed.ch.toys || []).find((m) => m.name === b.what) || {}).actions || []).map((a) => [a, a])} missing="(?)" onChange=${(v) => set("action", v)} />`;   // PAD-1406
    case "drop": return dropBody(b, ed, set, TIP.drop_up, TIP.drop_down);   // PAD-2681
    case "kickback": return html`<span class="bk-w" ...${tip(TIP.kickback)}>Kickbacks</span><${Pick} value=${b.to || "on"} options=${[["on", "on"], ["off", "off"]]} onChange=${(v) => set("to", v)} />`;   // PAD-1406
    case "device": return html`<span class="bk-w" ...${tip(TIP.device)}>The</span><${Pick} value=${b.what}
        options=${az(ed.ch.devices, byLabel).map((m) => [m.name, m.label])} missing="(not on this game)" onChange=${(v) => set("what", v)} />
      <${Pick} value=${b.keep || "hold"} options=${DEVICE_KEEP} onChange=${(v) => set("keep", v)} />`;   // PAD-1406
    case "pulse": return html`<span class="bk-w" ...${tip(TIP.pulse)}>Fire the</span><${Pick} value=${b.what}
        options=${az(ed.ch.pulses, byLabel).map((m) => [m.name, m.label])} missing="(not on this game)" onChange=${(v) => set("what", v)} />`;   // PAD-1406
    case "pop_power": case "sling_power": return html`<span class="bk-w" ...${tip(b.op === "sling_power" ? TIP.slingPower : TIP.popPower)}>Set</span><${Pick} value=${b.which || "all"}
        options=${b.op === "sling_power" ? [["all", "all slingshots"], ...(ed.ch.slings || []).map((n) => [n, n])] : [["all", "all pop bumpers"], ...(ed.ch.pops || []).map((n) => [n, n])]} missing="(not on this game)" onChange=${(v) => set("which", v)} />
      <${Pick} value=${b.to || "set"} options=${POP_TO} onChange=${(v) => set("to", v)} />
      ${b.to === "normal" ? null : html`<${Slot} kind="num" value=${b.percent} path=${[...path, "percent"]} ed=${ed} /><span class="bk-w">% power</span>`}`;   // PAD-2682
    case "flippers": return html`<span class="bk-w" ...${tip(TIP.flippers)}>Flippers</span><${Pick} value=${b.to || "off"} options=${FLIPPERS_TO} onChange=${(v) => set("to", v)} />`;   // PAD-1406
    case "gi": return html`<span class="bk-w" ...${tip(TIP.gi)}>Turn the GI</span><${Pick} value=${b.gi || "dark"} options=${GI_HOLD} onChange=${(v) => set("gi", v)} />`;   // PAD-767
    case "shield": return html`<span class="bk-w" ...${tip(TIP.shield)}>Turn the shield targets</span><${Pick} value=${b.where || "toward"} options=${SHIELD_WHERE} onChange=${(v) => set("where", v)} />`;
    case "shake": return html`<span class="bk-w" ...${tip(TIP.shake)}>Shake the cabinet:</span><${Pick} value=${b.strength || "hard"} options=${shakeStrengths(ed.ch)} missing="(not on this game)" onChange=${(v) => set("strength", v)} />
      <span class="bk-w">shake for</span><${Slot} kind="num" value=${b.ms} path=${[...path, "ms"]} ed=${ed} /><span class="bk-w">ms</span>`;
    case "spare_drive": return html`<span class="bk-w" ...${tip(TIP.spareDrive)}>Spare output on board</span><${Num} value=${b.node} width=${40} onChange=${(v) => set("node", v)} />
      <span class="bk-w">output</span><${Num} value=${b.output} width=${36} onChange=${(v) => set("output", v)} /><span class="bk-w">: power</span><${Num} value=${b.power} width=${44} onChange=${(v) => set("power", v)} />
      <span class="bk-w">for</span><${Num} value=${b.ms} width=${52} onChange=${(v) => set("ms", v)} /><span class="bk-w">ms, then hold at</span><${Num} value=${b.hold_power} width=${44} onChange=${(v) => set("hold_power", v)} />
      <span class="bk-w">for</span><${Num} value=${b.hold_ms} width=${52} onChange=${(v) => set("hold_ms", v)} /><span class="bk-w">ms</span>`;
    case "shake_game": return html`<span class="bk-w" ...${tip(TIP.shakeGame)}>Shake the cabinet with</span><${Pick} value=${b.shake}
        options=${az(ed.ch.shakes, byLabel).map((m) => [m.name, m.label])} missing="(not on this game)" onChange=${(v) => set("shake", v)} />`;
    default: return html`<span class="bk-w">${b.op}</span>`;
  }
}

// PAD-2223: the checker's warnings, by the row they are about.  marks = [{text, paths, kind}], a path
// being the row's place in the program (["scripts", 0, "do", 2] or ["scripts", 0, "hat"]).
export function rowMarks(marks) {
  const by = {};
  for (const m of marks || []) for (const p of m.paths || []) {
    const k = p.join("/");
    if (!(by[k] || []).some((x) => x.text === m.text)) (by[k] = by[k] || []).push(m);
  }
  return by;
}
const rowOf = (ed, path) => (ed.marks || {})[path.join("/")] || [];
function RowWarn({ list }) {
  if (!list.length) return null;
  const bad = list.some((m) => m.kind === "problem");
  return html`<span class=${cx("bk-warn-icon", bad && "bad")} tabindex="0" role="img"
    aria-label=${list.map((m) => m.text).join(" ")} ...${tip({ head: bad ? "This row has a problem" : "Check this row", lines: list.map((m) => m.text) })}
    onClick=${(e) => e.stopPropagation()}><${Icon} name=${bad ? "error" : "warn"} /></span>`;
}
// Scroll to a warning's first row and flash it.
export function showRow(paths) {
  const el = (paths || []).map((p) => document.querySelector(`[data-bk-path="${p.join("/")}"]`)).find(Boolean);
  if (el) markChanged(() => el);
}
// A note at the top, with a way to its row when it is about one.  reveal opens the script the row is folded into;
// extra: another button after it (PAD-2304: Hide, Show again).
export function MarkNote({ text, kind, paths, reveal, extra }) {
  const show = () => {
    if (!reveal) { showRow(paths); return; }
    reveal(paths);
    setTimeout(() => showRow(paths), 50);                        // once the opened script is drawn
  };
  const go = (paths || []).length ? html`<${Button} size="xs" kind="ghost" title="Scroll to the row this is about"
    onClick=${show}>Show the row<//>` : null;
  return html`<${Note} kind=${kind} action=${extra ? html`<span class="bk-note-acts">${go}${extra}</span>` : go}>${text}<//>`;
}
export function notePaths(marks, text) {
  return (marks || []).filter((m) => m.text === text).flatMap((m) => m.paths || []);
}

function Stmt({ b, path, ed }) {
  const [stack, i] = [path.slice(0, -1), path[path.length - 1]];
  // only the grip drags (a drag that starts in a box would steal its text selection)
  const grip = html`<span class="bk-grip" draggable="true" aria-hidden="true" ...${tip(TIP.grip)}
    onDragStart=${(e) => { e.stopPropagation(); const el = e.currentTarget.closest(".bk");
      const mine = dragging = { from: stack, i, el, high: el ? el.getBoundingClientRect().height / (pageZoom() || 1) : 0 };
      e.dataTransfer.effectAllowed = "copyMove"; e.dataTransfer.setData("text/plain", "block"); if (el) e.dataTransfer.setDragImage(el, 12, 12);
      setTimeout(() => { if (dragging === mine) dim(true); }, 0); }}
    onDragEnd=${() => { dim(false); dragging = null; ed.setOver(null); }}>⋮⋮</span>`;
  if (b.op === "if") {
    const warn = rowOf(ed, path);
    return html`<div class=${cx("bk bk-flow bk-c", warn.length && "bk-marked")} data-bk-path=${path.join("/")}>
      <div class="bk-line">${grip}<span class="bk-w b">If</span>
        <${Slot} kind="bool" value=${b.cond} path=${[...path, "cond"]} ed=${ed} /><span class="bk-w">then</span>
        <span class="sp"></span>
        <${Check} checked=${Array.isArray(b.else)} label="else" onChange=${(on) => ed.set([...path, "else"], on ? (b.else || []) : null)} />
        <${RowWarn} list=${warn} /><${MakeMine} stack=${stack} i=${i} ed=${ed} /><${Pen} b=${b} path=${path} ed=${ed} /><${Dup} title="Duplicate this block" onClick=${() => ed.duplicate(stack, i)} /><${X} onClick=${() => ed.remove(stack, i)} /></div>
      <div class="bk-in"><${Stack} list=${b.then || []} path=${[...path, "then"]} ed=${ed} /></div>
      ${Array.isArray(b.else) ? html`<div class="bk-line bk-else"><span class="bk-w b">else</span></div>
        <div class="bk-in"><${Stack} list=${b.else} path=${[...path, "else"]} ed=${ed} /></div>` : null}
      <div class="bk-foot"></div>
    </div>`;
  }
  const warn = rowOf(ed, path);
  return html`<div class=${cx("bk", "bk-" + (STMT_CLASS[b.op] || "show"), warn.length && "bk-marked")} data-bk-path=${path.join("/")}>
    <div class="bk-line">${grip}<${StmtBody} b=${b} path=${path} ed=${ed} />
      <span class="sp"></span><${RowWarn} list=${warn} /><${MakeMine} stack=${stack} i=${i} ed=${ed} /><${Pen} b=${b} path=${path} ed=${ed} /><${Dup} title="Duplicate this block" onClick=${() => ed.duplicate(stack, i)} /><${X} onClick=${() => ed.remove(stack, i)} /></div>
    ${b.op === "show" && b.show === "own" ? html`<${ShowSteps} steps=${b.steps || []} path=${[...path, "steps"]} ed=${ed} />` : null}
  </div>`;
}

// A Light show block's own steps: one line each, in the order they run.
const SHOW_STEPS = 32;          // block_modes.SHOW_STEPS (PAD-646: was 10)
function ShowSteps({ steps, path, ed }) {
  const light = ed.ch.light || {};
  const one = allOneColour(ed.ch);
  const move = (i, dir) => ed.edit((d) => { const l = at(d, path); const [x] = l.splice(i, 1); l.splice(i + dir, 0, x); });
  const add = () => ed.edit((d) => {
    const l = at(d, path);
    l.push(l.length ? clone(l[l.length - 1]) : { fx: "burst", ms: 800, a: "#ffffff", b: "#ffb000", at: "center", rate: 0, gi: "keep" });
  });
  return html`<div class="bk-steps" ...${tip(TIP.ownShow)}>
    ${steps.map((st, i) => {
      const p = [...path, i];
      const set = (k, v) => ed.set([...p, k], v);
      return html`<div class="bk-line bk-step" key=${i}>
        <span class="bk-w">${i + 1}.</span>
        <${Pick} value=${st.fx} options=${light.fx || []} width=${140} onChange=${(v) => set("fx", v)} />
        <${Num} value=${st.ms} width=${52} title="How long this step lasts, ms" onChange=${(v) => set("ms", v)} /><span class="bk-w">ms</span>
        ${one ? html`<${Level} value=${st.a || "#ffffff"} title=${TIP.stepA} onChange=${(v) => set("a", v)} />
          <span class="bk-w">and</span><${Level} value=${st.b || "#000000"} title=${TIP.stepB} onChange=${(v) => set("b", v)} />`
    : html`<${LightColor} value=${st.a || "#ffffff"} onChange=${(v) => set("a", v)} title="Its first color" />
          <${LightColor} value=${st.b || "#000000"} onChange=${(v) => set("b", v)} title="Its second color" />`}
        <span class="bk-w">at</span><${Pick} value=${st.at || "center"} options=${light.places || []} width=${104} onChange=${(v) => set("at", v)} />
        <span class="bk-w" ...${tip(TIP.stepRate)}>pace</span><${Num} value=${st.rate ?? 0} width=${44} title=${TIP.stepRate} onChange=${(v) => set("rate", v)} />
        <${Pick} value=${st.gi || "keep"} options=${light.gi || []} width=${118} title=${TIP.gi} onChange=${(v) => set("gi", v)} />
        <button type="button" class="bk-x" disabled=${i === 0} aria-label="Move this step up" ...${tip("Move this step up")} onClick=${() => move(i, -1)}>↑</button>
        <button type="button" class="bk-x" disabled=${i === steps.length - 1} aria-label="Move this step down" ...${tip("Move this step down")} onClick=${() => move(i, 1)}>↓</button>
        <${X} title="Take this step out" onClick=${() => ed.edit((d) => { at(d, path).splice(i, 1); })} />
      </div>`;
    })}
    ${steps.length < SHOW_STEPS ? html`<button type="button" class="bk-add" onClick=${add} ...${tip("Add a step at the end of the show")}>+ step</button>` : null}
  </div>`;
}

// PAD-2306: a block dropped with Ctrl held (Option on a Mac) is copied, and the pointer says so on the way
const copyKey = (e) => !!(e.ctrlKey || e.altKey);
function dropCursor(e) { e.dataTransfer.dropEffect = dragging.from && !copyKey(e) ? "move" : "copy"; }
// PAD-2349: the block being moved is dimmed where it stands, once the browser has taken its drag picture
function dim(on) { if (dragging && dragging.el) dragging.el.classList.toggle("bk-moving", on); }

// PAD-2322: a drag is taken by the whole area that holds the blocks, not by the thin lines between them: a block goes to
// the line nearest the pointer, a value to the slot nearest it in the row under it. What is lit (ed.aim: {path, i} a
// line, {slot} a slot, {hat} the strip for a new script) is where it lands. A block let go on that strip, or under it,
// starts a script at once, under When the mode starts; Change on the When picks another.
// PAD-2349: open: the lit line opens to the block's height and the blocks part. Lines are compared where they are with
// none open (aimY), measured once a drag and again when the editor is drawn anew (a script unfolds) or its width changes.
const pathOf = (text) => text.split("/").map((k) => (/^\d+$/.test(k) ? Number(k) : k));
export function nearestLine(y, lines) {
  let best = null;
  for (const l of lines) {
    const d = Math.abs(y - (l.top + l.bottom) / 2);
    if (!best || d < best.d) best = { d, l };
  }
  return best && best.l;
}
function slotAt(e, ed) {
  const tpl = dragging.tpl;
  const has = { bool: condTemplates(ed.ch), num: valueTemplates(ed.ch, ed.vars, ed.timers, ed.prog) };
  has.any = [...has.num, ...has.bool];
  const fits = (el) => (has[el.dataset.bkKind] || has.num).some((t) => t.k === tpl.k);
  let el = e.target.closest("[data-bk-slot]");
  while (el && !fits(el)) el = el.parentElement.closest("[data-bk-slot]");
  if (!el) {
    const row = e.target.closest(".bk-line");
    const all = row ? [...row.querySelectorAll("[data-bk-slot]")].filter(fits) : [];
    const empty = all.filter((x) => x.classList.contains("bk-slot"));        // a hole before a value already there
    const off = (x) => { const r = x.getBoundingClientRect();
      return Math.hypot(Math.max(r.left - e.clientX, 0, e.clientX - r.right), Math.max(r.top - e.clientY, 0, e.clientY - r.bottom)); };
    el = (empty.length ? empty : all).sort((a, b) => off(a) - off(b))[0];
  }
  return el ? { slot: pathOf(el.dataset.bkSlot) } : null;
}
// mine: the block of the user's own the pointer is in (PAD-2711), whose lines are then the only ones; else they are left out
function restLines(zone, ed, mine) {
  const ref = mine || zone.querySelector(".bk-scripts") || zone;
  const box = ref.getBoundingClientRect();
  let m = dragging.lines;
  if (!m || m.zone !== zone || m.ref !== ref || m.ed !== ed || m.width !== box.width) {
    stopLanding();                                                   // a block still sliding is not where it will be
    const zoom = pageZoom() || 1;
    let opened = 0;                                                  // how far the gaps above are open just now
    const gaps = [...(mine || zone).querySelectorAll("[data-bk-gap]")].filter((el) => mine || !(el.closest && el.closest(".bk-mine")));
    const lines = gaps.map((el) => {
      const r = el.getBoundingClientRect();
      const folded = el.classList.contains("bk-shut");
      const high = folded ? r.bottom - r.top : (el.parentElement.classList.contains("bk-empty") ? LINE_EMPTY : LINE) * zoom;
      const top = r.top - box.top - opened;
      opened += Math.max(0, r.bottom - r.top - high);
      return { path: pathOf(el.dataset.bkGap), i: Number(el.dataset.i), top, bottom: top + high, folded };
    });
    const room = roomFor(dragging.high || ROOM_MIN);
    zone.style.setProperty("--bk-room", room + "px");
    const strip = zone.querySelector(".bk-newscript");
    m = dragging.lines = { zone, ref, ed, width: box.width, lines, room: room * zoom,
      strip: strip ? strip.getBoundingClientRect().top - box.top - opened : Infinity };
  }
  return { ...m, top: box.top };
}
function aim(e, ed) {
  if (!dragging) return null;
  const { tpl, from, i } = dragging;
  const zone = e.currentTarget;
  if (tpl && tpl.hat) return zone.querySelector(".bk-newscript") ? { hat: true } : null;
  if (tpl && !tpl.op) return slotAt(e, ed);
  const mine = e.target && e.target.closest ? e.target.closest(".bk-mine") : null;                // PAD-2711
  const scripts = mine ? null : zone.querySelector(".bk-scripts");
  const { top, lines, room, strip } = restLines(zone, ed, mine);
  if (scripts && e.clientY < top) return null;                                       // over the mode's settings
  const now = ed.aim.get();
  const lit = now && now.open && lines.find((l) => l.i === now.i && samePath(l.path, now.path));
  const y = aimY(e.clientY - top, lit && { mid: (lit.top + lit.bottom) / 2, extra: room - (lit.bottom - lit.top) });
  if (scripts && y >= strip) return { hat: true };
  const l = nearestLine(y, lines.filter((q) => !(from && within(q.path, [...from, i]))));   // not into itself
  if (l) {
    const stays = from && !copyKey(e) && samePath(l.path, from) && (l.i === i || l.i === i + 1);   // it is there already
    return { path: l.path, i: l.i, ...(stays || l.folded || still() ? {} : { open: true }) };
  }
  return tpl && scripts ? { hat: true } : null;                                      // no script yet: it makes one
}
const sameAim = (a, b) => a === b || !!(a && b && a.i === b.i && !a.hat === !b.hat && !a.open === !b.open
  && (a.path ? samePath(a.path, b.path) : !b.path) && (a.slot ? samePath(a.slot, b.slot) : !b.slot));
// Redraws what calls it only when its own answer about the lit place changes
function useLit(ed, test) {
  const [, redraw] = useState(0);
  const last = useRef(null);
  const now = test(ed.aim.get());
  last.current = { test, now };
  useEffect(() => {
    const look = () => { if (last.current.test(ed.aim.get()) !== last.current.now) redraw((n) => n + 1); };
    look();                                                          // it may have changed since this was drawn
    return ed.aim.subscribe(look);
  }, [ed.aim]);
  return now;
}
export function dropZone(ed) {
  const over = (e) => {
    if (!dragging) return;
    // taken even with nowhere to go: a text box under the pointer would take the drag itself, and type its text
    e.preventDefault(); e.stopPropagation();
    const to = aim(e, ed);
    if (to) dropCursor(e); else e.dataTransfer.dropEffect = "none";
    dim(!copyKey(e));
    ed.setOver((now) => (sameAim(to, now) ? now : to));   // against what is set by now: a dragleave may have just cleared it
  };
  return {
    // entered counts as over: a gap that opens under a still pointer is entered, and a block let go right then must land
    onDragEnter: over,
    onDragOver: over,
    onDragLeave: (e) => {
      if (!dragging || e.currentTarget.contains(e.relatedTarget)) return;
      const r = e.currentTarget.getBoundingClientRect();
      if (e.clientX <= r.left || e.clientX >= r.right || e.clientY <= r.top || e.clientY >= r.bottom) ed.setOver(null);
    },
    onDrop: (e) => {
      if (!dragging) return;
      e.preventDefault(); e.stopPropagation();
      const to = ed.aim.get() || aim(e, ed), { tpl, from, i } = dragging;             // what is lit is where it lands
      dim(false);
      const zone = e.currentTarget, x = e.clientX, y = e.clientY;
      if (to && to.hat && !(tpl && tpl.hat) && (ed.prog.scripts || []).length) {
        const taken = from && !copyKey(e) ? { stack: from, i } : null;
        dragging = null;
        ed.setOver(null);
        const hats = hatsOf(ed), n = ed.prog.scripts.length;
        const slide = lift(zone.closest(".bk-ws") || zone, pageZoom() || 1);
        ed.startScript(clone(hats.find((h) => h.kind === "mode_start") || hats[0]), from ? outOf(ed.prog, from, ["scripts"], clone(at(ed.prog, from)[i])) : clone(tpl), taken);
        if (slide) slide({ land: [["scripts", n], "script"], x, y, carried: !!from });
        return;
      }
      const land = to && !to.slot ? lift(zone.closest(".bk-ws, .rc-grid") || zone, pageZoom() || 1) : null;
      if (to && to.path) {
        const move = { from: from && !copyKey(e) ? from : null, i, to: to.path, j: to.i };
        ed.dropAt(to.path, to.i, copyKey(e));
        if (land) land({ move, land: [landPath(move), ""], x, y, carried: !!from });
        return;
      }
      dragging = null;
      ed.setOver(null);
      if (!to) return;
      if (to.slot) { ed.set(to.slot, clone(tpl)); popSlot(zone, to.slot); typeOver(zone, to.slot, tpl); return; }
      const n = tpl.hat ? (ed.prog.scripts || []).length : 0;
      if (tpl.hat) ed.addScript(clone(tpl.hat));
      else ed.addToTarget(clone(tpl));
      if (land) land({ land: [["scripts", n], "script"], x, y });
    },
  };
}

// A drop line between two blocks of a stack: lit while a block let go now would land there, and open to make room for it.
function Gap({ path, i, ed }) {
  const lit = useLit(ed, (to) => (to && to.i === i && samePath(to.path, path) ? (to.open ? "on open" : "on") : ""));
  return html`<div class=${cx("bk-gap", lit)} data-bk-gap=${path.join("/")} data-i=${i}></div>`;
}

export function Stack({ list, path, ed }) {
  const picked = samePath(ed.target, path);
  return html`<div class=${cx("bk-stack", picked && "picked", !list.length && "bk-empty")} onClick=${(e) => { e.stopPropagation(); ed.setTarget(path); }}>
    <${Gap} path=${path} i=${0} ed=${ed} />
    ${list.map((b, i) => html`<div key=${i}><${Stmt} b=${b} path=${[...path, i]} ed=${ed} /><${Gap} path=${path} i=${i + 1} ed=${ed} /></div>`)}
    <button type="button" class="bk-add" onClick=${(e) => { e.stopPropagation(); ed.setTarget(path); openMenu(e.currentTarget, addMenu(ed, path)); }}
      ...${tip("Add a block at the end of this stack")}>+ ${list.length ? "" : "add a block"}</button>
  </div>`;
}

// The When blocks a script can start with, and the list to pick one from
const hatsOf = (ed) => hatTemplates(ed.ch, ed.timers, ed.prog.menus || [], ed.vars);
const hatMenu = (ed, pick) => [{ header: "Pick what starts this script" },
  ...hatsOf(ed).map((h) => ({ label: paletteHatLabel(ed.ch, h), onClick: () => pick(clone(h)) }))];

function addMenu(ed, path) {
  const out = [];
  const mine = ed.mine ? defsOf(ed.prog, ed.mine) : [];                              // PAD-2711
  if (mine.length) {
    out.push({ header: MY_GROUP }, ...mine.map((d) => ({ label: d.name, onClick: () => ed.insert(path, at(ed.prog, path).length, callOf(d)) })), { sep: true });
  }
  stmtTemplates(ed.ch, ed.vars, ed.prog).filter(([_g, items]) => items.length).forEach(([group, items], gi) => {
    if (gi) out.push({ sep: true });
    out.push({ header: group });
    items.forEach((t) => out.push({ label: stmtLabel(t), onClick: () => ed.insert(path, at(ed.prog, path).length, clone(t)) }));
  });
  return out;
}

// ------------------------------------------------------------------ folding (PAD-2268)
// The groups of the palette and the sections above the scripts fold away; which are shut is kept for good, for every
// mode and game (a group this game lacks stays shut for the one that has it). Scripts fold too, kept for
// good for each project's mode (SCRIPT_FOLDS): nothing here touches the program.
const PAL_FOLDS = "pad.blocks.palette_shut";
const SEC_FOLDS = "pad.blocks.sections_shut";
export function readShut(text) {
  try { const v = JSON.parse(text || "[]"); return Array.isArray(v) ? v.filter((x) => typeof x === "string") : []; } catch (e) { return []; }
}
export function flipShut(shut, ids, open) {
  return open ? shut.filter((x) => !ids.includes(x)) : [...new Set([...shut, ...ids])];
}
function useFolds(key) {
  const [shut, setShut] = useState(() => { try { return readShut(localStorage.getItem(key)); } catch (e) { return []; } });
  return { isOpen: (id) => !shut.includes(id),
    set: (ids, open) => {
      const next = flipShut(shut, ids, open);
      setShut(next);
      try { localStorage.setItem(key, JSON.stringify(next)); } catch (e) { /* private window */ }
    } };
}

// PAD-2522 (Ben): a mode's scripts stay folded when another mode is opened, and over a restart. The list holds
// [project, mode, [[a folded script's place, its hat's kind], ...]], the newest change last.
const SCRIPT_FOLDS = "pad.blocks.scripts_shut";
const FOLDS_MAX = 400, FOLDS_CHARS = 48000;                      // ui_prefs keeps at most 64 KB a key
const hatKind = (sc) => ((sc || {}).hat || {}).kind || "";
export function readScriptFolds(text) {
  try {
    const v = JSON.parse(text || "[]");
    return Array.isArray(v) ? v.filter((x) => Array.isArray(x) && x.length === 3 && typeof x[0] === "string"
      && typeof x[1] === "string" && Array.isArray(x[2]) && x[2].every((r) => Array.isArray(r) && r.length === 2)) : [];
  } catch (e) { return []; }
}
// The list with a mode's folded scripts put in place of what it had (none = the mode taken out); the oldest go when full.
export function putScriptFolds(list, place, slug, rows) {
  const next = list.filter((x) => !(x[0] === place && x[1] === slug));
  if (rows.length) next.push([place, slug, rows]);
  while (next.length > FOLDS_MAX || JSON.stringify(next).length > FOLDS_CHARS) next.shift();
  return next;
}
// The folded scripts of a program, to keep; and the ids of the kept ones that are still there.
export const foldRows = (prog, ids, shut) => (prog.scripts || []).map((sc, i) => [i, hatKind(sc)]).filter(([i]) => shut.includes(ids[i]));
export const foldIds = (prog, ids, rows) => (rows || []).filter(([i, kind]) => (prog.scripts || [])[i] && hatKind(prog.scripts[i]) === kind).map(([i]) => ids[i]);
const keptFolds = () => { try { return readScriptFolds(localStorage.getItem(SCRIPT_FOLDS)); } catch (e) { return []; } };
const foldsOf = (place, slug) => (keptFolds().find((x) => x[0] === place && x[1] === slug) || [])[2] || [];
export function keepFolds(place, slug, rows) {
  if (JSON.stringify(foldsOf(place, slug)) === JSON.stringify(rows)) return;
  try { localStorage.setItem(SCRIPT_FOLDS, JSON.stringify(putScriptFolds(keptFolds(), place, slug, rows))); } catch (e) { /* private window */ }
}

// ------------------------------------------------------------------ hidden notes (PAD-2304)
// Ben: a note can be right and still not matter for a mode. Hide puts it (and its row's icon) away behind one line under
// the notes, for that project's mode, kept for good. By the note's own words, so one that comes to say something else
// shows again. Only notes: a problem stops a build, so it always shows.
const HIDDEN_NOTES = "pad.blocks.hidden_notes";
const HIDDEN_MAX = 200, HIDDEN_CHARS = 48000;                    // ui_prefs keeps at most 64 KB a key
export function readHidden(text) {
  try {
    const v = JSON.parse(text || "[]");
    return Array.isArray(v) ? v.filter((x) => Array.isArray(x) && x.length === 3 && x.every((t) => typeof t === "string")) : [];
  } catch (e) { return []; }
}
// What a note is hidden by: its words without the number of its script, which changes as scripts are added, moved or
// deleted (Ben: a hidden note "keeps expanding on its own"). Kept notes are read through it too, so older hides hold.
export const noteKey = (text) => text.replace(/^Script \d+ /, "Script ");
// The list with a note of a mode hidden (as its newest) or shown again; the oldest go when it is full.
export function flipHidden(list, project, slug, text, hide) {
  const next = list.filter((x) => !(x[0] === project && x[1] === slug && noteKey(x[2]) === noteKey(text)));
  if (hide) next.push([project, slug, text]);
  while (next.length > HIDDEN_MAX || JSON.stringify(next).length > HIDDEN_CHARS) next.shift();
  return next;
}
// A mode's notes and marks as [notes shown, notes hidden, marks shown]
export function splitNotes(list, project, slug, notes, marks) {
  const off = new Set(list.filter((x) => x[0] === project && x[1] === slug).map((x) => noteKey(x[2])));
  const gone = (t) => off.has(noteKey(t));
  return [(notes || []).filter((t) => !gone(t)), (notes || []).filter(gone),
    (marks || []).filter((m) => m.kind !== "note" || !gone(m.text))];
}
function useHiddenNotes(project, slug) {
  const read = () => { try { return readHidden(localStorage.getItem(HIDDEN_NOTES)); } catch (e) { return []; } };
  const [list, setList] = useState(read);
  return { list, flip: (text, hide) => {
    const next = flipHidden(read(), project, slug, text, hide);
    setList(next);
    try { localStorage.setItem(HIDDEN_NOTES, JSON.stringify(next)); } catch (e) { /* private window */ }
  } };
}
// The one line the hidden notes fold into; shut each time the mode is opened.
function HiddenNotes({ notes, children }) {
  const [open, setOpen] = useState(false);
  if (!notes.length) return null;
  return html`<div class="bk-hidden">
    <button type="button" class="bk-hidden-h small" aria-expanded=${open ? "true" : "false"}
      ...${tip(open ? "Folds the hidden notes away" : "Shows the notes you hid on this mode")}
      onClick=${(e) => { e.stopPropagation(); setOpen(!open); }}><${Twist} open=${open} />${notes.length === 1 ? "1 hidden note" : `${notes.length} hidden notes`}</button>
    ${open ? children : null}
  </div>`;
}

function FoldAll({ onAll, openTip, shutTip }) {
  return html`<div class="bk-foldall">
    <${Button} size="xs" kind="ghost" title=${openTip} onClick=${(e) => { e.stopPropagation(); onAll(true); }}>Expand all<//>
    <${Button} size="xs" kind="ghost" title=${shutTip} onClick=${(e) => { e.stopPropagation(); onAll(false); }}>Collapse all<//>
  </div>`;
}

// The sections above the scripts: [name, what is in it, a count or a word for its folded line]; a null is not shown now.
export function Workspace({ pg, ed, sections, notes, children }) {
  const folds = useFolds(SEC_FOLDS);
  const list = [...sections, mySection(ed)].filter(Boolean);
  useEffect(() => { if (ed.mineAsked) folds.set([SECTION.my_blocks], true); }, [ed.mineAsked]);   // PAD-2711: one of them opened from its row
  const all = (open) => { folds.set(list.map(([name]) => name), open); pg.folds.all(open); };
  return html`<div class="bk-ws" ...${dropZone(ed)} onClick=${() => ed.setTarget(null)}>
    <${FoldAll} onAll=${all} openTip="Opens every section and script" shutTip="Folds every section and script down to one line" />
    ${list.map(([name, body, extra]) => {
      const open = folds.isOpen(name);
      return html`<div class=${cx("bk-sec", !open && "shut")} key=${name} data-bk-sec=${name}>
        <button type="button" class="bk-sec-h" aria-expanded=${open ? "true" : "false"} aria-label=${name}
          ...${tip(open ? "Fold this section away" : "Open this section")}
          onClick=${(e) => { e.stopPropagation(); folds.set([name], !open); }}><${Twist} open=${open} />${open ? null
            : html`<span class="lbl">${name}</span>${extra ? html`<span class="small muted">${extra}</span>` : null}`}</button>
        ${open ? html`<div class="bk-sec-bd">${body}</div>` : null}
      </div>`;
    })}
    ${notes}
    ${children}
  </div>`;
}

// How many blocks a stack holds, the ones inside its Ifs too
export function countBlocks(list) {
  return (list || []).reduce((n, b) => n + 1 + countBlocks(b.then) + countBlocks(b.else), 0);
}

// ids for a program's scripts, following each through an edit: the edit's own copy still holds the same script objects.
// The Script view puts in a whole new program (PAD-2522): a script there is the old one that reads the same, or else the
// one of its kind that was in its place.
let scriptIds = 0;
export const newIds = (prog) => (prog.scripts || []).map(() => ++scriptIds);
export function keepIds(draft, ids, fn) {
  const was = (draft.scripts || []).map((x, i) => ({ x, id: ids[i], kind: hatKind(x), text: JSON.stringify(x) }));
  const by = new Map(was.map((w) => [w.x, w.id]));
  fn(draft);
  const now = draft.scripts || [];
  const out = now.map((x) => by.get(x));
  const left = was.map((w) => (out.includes(w.id) ? null : w));      // the scripts gone from it, by their old places
  const take = (i, at) => { if (at >= 0 && left[at]) { out[i] = left[at].id; left[at] = null; } };
  if (left.some(Boolean)) {
    now.forEach((x, i) => { if (!out[i]) { const t = JSON.stringify(x); take(i, left.findIndex((w) => w && w.text === t)); } });
    now.forEach((x, i) => { if (!out[i] && left[i] && left[i].kind === hatKind(x)) take(i, i); });
  }
  return out.map((id) => id || ++scriptIds);
}

// A folded script's blocks: one line saying how many. A press opens it; a block dropped on it goes at its end, and a
// drag that waits over it opens it.
const DWELL_MS = 500;
function ShutBody({ s, si, ed, fold }) {
  const since = useRef(0);
  const path = ["scripts", si, "do"];
  const n = countBlocks(s.do);
  const warn = [];
  for (const [k, list] of Object.entries(ed.marks || {})) {
    if (k.startsWith(path.join("/") + "/")) for (const m of list) if (!warn.some((x) => x.text === m.text)) warn.push(m);
  }
  const lit = useLit(ed, (to) => !!(to && samePath(to.path, path)));
  return html`<div class=${cx("bk-shut", lit && "over", ed.target && within(ed.target, path) && "picked")} data-bk-gap=${path.join("/")} data-i=${(s.do || []).length}
    onDragOver=${() => {
      if (!dragging || (dragging.tpl && dragging.tpl.hat)) return;
      if (!since.current) since.current = Date.now();
      if (Date.now() - since.current > DWELL_MS) fold.set(si, true);
    }}
    onDragLeave=${(e) => { if (!e.currentTarget.contains(e.relatedTarget)) since.current = 0; }}>
    <button type="button" class="bk-shut-n" ...${tip("Open this script")} onClick=${(e) => { e.stopPropagation(); fold.set(si, true); }}>${n === 0 ? "No blocks" : n === 1 ? "1 block" : `${n} blocks`}</button>
    <${RowWarn} list=${warn} />
  </div>`;
}

// ------------------------------------------------------------------ scripts
// PAD-706: what the battle hat does, and End the mode's "the battle won"
const BATTLE_TIP = "On the game's BATTLE SELECTION screen (the scoop, once the ramps have lit a battle), picking this battle runs this script instead of the game's own battle: put Start the mode in it. It runs once the screen has closed (about 3 s). The game counts the battle as its own: when the mode ends, the battle is won if an End the mode, the battle won block ended it (a mode with no such block wins by its own end: its clock, or an End the mode block), and lost if the ball drains first - then the next lit scoop plays the mode again, as the game does with its own. Won, the battle shows Completed on the screen, counts in the city and the audits, and opens what winning it opens. One mode per battle. The screen keeps the battle's own picture and name (the Scenes tab changes them).";
const END_WON_TIP = "For a mode the player picked on the battle selection screen: the battle won. The game then counts it as a battle won (Completed on the screen, the city, the audits). A drain before it ends loses it.";
const END_OPTS = [["-", "(the battle lost)"], ["won", ", the battle won"]];
// PAD-707: a new monster on the battle selection screen, in one battle's place
const MORE_TIP = "A new monster on the battle selection screen: the game's seven battles are fixed in its program, but the card build adds tiles of your own to its screen, laid out with the game's seven in two columns (smaller when they must be) and drawn in the card's own style. This mode's tile stands in the place of the battle you pick here: the flippers walk the cursor onto it, the Action button (or the screen's timer) picks it, and it runs this script; its mode counts as that place's battle, won or lost, and a lost one plays again at the next lit scoop. The place's own battle stays on the screen. At most 5 new monsters on a card.";
const MORE_PIC_TIP = "The monster's picture on the battle selection screen (a PNG: its tile and its portrait, in the card's own frames). With none, its badge's picture, else a tile lettered with its name.";
// PAD-710: what the game-mode hat does, and End the mode's "completed"
const PLACE_TIP = "When the game starts this one of its own modes (the player earned it, as in any game), this script runs instead of the game's own mode: put Start the mode in it. Add Let the game's mode run to play the game's own mode after all. Where the app knows the game's mode framework, the game counts the mode as its own: its start as that mode starting (its start count and STARTED audit), and when the mode ends, an End the mode, completed block ending it (a mode with no such block: its own end, its clock or an End the mode block) as that mode completed - its COMPLETED audit, its wins and the wizards and unlocks the game opens for it - and the ball draining first as not completed. One mode per game mode.";
const END_PLACE_TIP = "For a mode that runs in the place of one of the game's own modes: that mode completed. The game then counts it as completed (its audits, its wins, what it opens). A drain before it ends: not completed.";
// PAD-2005: hand the game's mode back
const PASS_TIP = "Plays the game's own mode after all. If this script does not start the mode, the game's mode starts as soon as the script is done. If the mode runs, the game's mode starts when the mode ends. A drain or a tilt counts it as not completed instead. It only works in a mode with a When the game starts one of its modes script.";
const END_PLACE_OPTS = [["-", "(not completed)"], ["won", ", completed"]];
// PAD-747: what the completed hat does
const DONE_TIP = "This script runs once the player has completed this many of the game's own modes ticked here, in one game: put Start the mode in it. A mode counts when the game itself records it completed (as its audits do), once a game, whichever ball it was. When the count is reached and something is in the way (another mode of yours, or one of the game's modes this one gives way to), it runs as soon as nothing is, that game. A mode of yours running in a game mode's place counts as that mode when it ends completed. Two scripts with two counts make a mini-wizard after a few of the game's modes and a bigger wizard after all of them (one per blocks mode).";

// PAD-615: what the challenge hat does
// PAD-643: who launches the challenge ball, and when (block_modes.CHALLENGE_LAUNCH; a number = seconds after it starts)
const LAUNCH_OPTS = [["clip", "when its start clip is over"], ["2", "2 s after it starts"], ["4", "4 s after it starts"], ["6", "6 s after it starts"], ["10", "10 s after it starts"], ["player", "by the player"]];
const LAUNCH_TIP = "The challenge's ball waits in the shooter lane as the mode starts. The game launches it for the player once the mode's start clip is over (or at once, with no start clip), a set time after the mode starts, or not at all: the player launches it. Otherwise the ball starts as any other ball does: on James Bond, the left flipper button held at the launch opens the loop.";
// PAD-1715: a challenge of its own in a folder of the start menu (block_modes.CHALLENGE_FOLDER_MAX letters at most)
const FOLDER_TIP = "Where the game's start menu has one MODE CHALLENGE entry whose flippers step through the modes (Godzilla), the challenges with the same folder name are one step there, under that name: the Action button on it opens the folder (a Start there does nothing), the flippers step through its modes, and Start begins one. Past either end of the folder the flippers go back out to it. Leave it empty for a step of its own.";
const CHALLENGE_TIP = "In the game's own Player Challenge mode (a one-ball game picked on the game's start menu, both flipper buttons held in attract, as a game starts, or every game when the service menu's Default Game Mode is set to a challenge), this script runs as the ball starts when this challenge is picked, and the game's own challenge does not start: put Start the mode in it. The game ends when the ball ends. A quick way to play a mode that is hard to reach in a normal game. One mode per challenge. The start menu shows this mode's name in that challenge's place; A new challenge of its own adds it after the game's own entries instead.";

// PAD-708: a combo's steps - each a shot, any shot or a lit shot - with "then" between, a shot more, a shot less
const COMBO_STEPS_MAX = 6;
function Secs({ value, onChange, width = 48, title }) {
  return html`<${Field} sm mono width=${width} value=${value == null ? "" : String(value)} title=${title}
    onChange=${(t) => { const n = Number(String(t).trim()); onChange(String(t).trim() !== "" && Number.isFinite(n) ? n : t); }} />`;
}

const COMBO_ALTS_MAX = 4;
function ComboSteps({ h, path, ed }) {
  const steps = Array.isArray(h.shots) ? h.shots : [];
  const shots = az(ed.ch.shots).map((n) => [n, n]);
  const opts = isJjp(ed.ch) ? shots : [["lit", "a lit shot"], ["*", "any shot"], ...shots];   // PAD-2040: JJP steps are switches
  const setSteps = (list) => ed.set([...path, "shots"], list);
  const setStep = (i, v) => setSteps(steps.map((y, j) => (j === i ? v : y)));
  const named = (x) => x !== "lit" && x !== "*";
  // a step of one of several shots: each with "or" between, and a × while there are two or more
  const alts = (x, i) => x.map((y, a) => html`${a ? html`<span class="bk-w b">or</span>` : null}<${Pick} value=${y} options=${shots}
      title=${TIP.comboStep} onChange=${(v) => setStep(i, x.map((z, b) => (b === a ? v : z)))} />${x.length > 1
      ? html`<${X} title="Take this shot out of the step" onClick=${() => setStep(i, x.length === 2 ? x[1 - a] : x.filter((_z, b) => b !== a))} />` : null}`);
  const orButton = (x, i) => (named(x) && (!Array.isArray(x) || x.length < COMBO_ALTS_MAX)
    ? html`<button type="button" class="bk-x" aria-label="Or another shot" ...${tip(TIP.comboOr)}
        onClick=${(e) => { e.stopPropagation(); setStep(i, [...(Array.isArray(x) ? x : [x]), (ed.ch.shots || [])[0] || ""]); }}>or</button>` : null);
  return html`${steps.map((x, i) => html`${i ? html`<span class="bk-w b">, then</span>` : null}${Array.isArray(x) ? alts(x, i)
      : html`<${Pick} value=${x} options=${opts} title=${TIP.comboStep} onChange=${(v) => setStep(i, v)} />`}${orButton(x, i)}${steps.length > 2
      ? html`<${X} title="Take this shot out of the combo" onClick=${() => setSteps(steps.filter((_y, j) => j !== i))} />` : null}`)}
    ${steps.length < COMBO_STEPS_MAX ? html`<button type="button" class="bk-x" aria-label="A shot more" ...${tip("A shot more, after the last: an ordered combo")}
      onClick=${(e) => { e.stopPropagation(); const last = steps[steps.length - 1]; setSteps([...steps, Array.isArray(last) ? last[0] : last || (isJjp(ed.ch) ? (ed.ch.shots || [])[0] || "" : "lit")]); }}>+</button>` : null}`;
}

// PAD-2234: When fab [changes | becomes 3]
function varChanged(h, ed, set) {
  const is = h.test !== "any";
  return html`<span class="bk-w b">When</span><${Pick} value=${h.var} options=${ed.vars.map((v) => v.name)} missing="(no such variable)" onChange=${(v) => set("var", v)} />
    <${Pick} value=${is ? "is" : "any"} options=${VAR_TESTS} onChange=${(v) => set("test", v)} />
    ${is ? html`<${Num} value=${h.value} width=${58} onChange=${(v) => set("value", v)} />` : null}`;
}

export function HatBody({ h, path, ed }) {
  const set = (k, v) => ed.set([...path, k], v);
  const when = html`<${Pick} value=${h.when || "any"} options=${WHEN} onChange=${(v) => set("when", v)} />`;
  const dropHit = h.kind === "drop_hit" && html`<span class="bk-w b" ...${tip(JTIP.dropHit)}>When</span><${Pick} value=${h.what || "*"} options=${dropHitOpts(ed.ch, h.what || "*")} width=${260} missing="(not on this game)" onChange=${(v) => set("what", v)} /><span class="bk-w b">is hit</span>`;   // PAD-2789
  if (isJjp(ed.ch)) {
    const jwhen = html`<${Pick} value=${h.when === "idle" || h.when === "any" ? h.when : "running"} options=${JJP_WHEN} onChange=${(v) => set("when", v)} />`;
    if (h.kind === "shot") return html`<span class="bk-w b">When</span><${ShotPick} value=${h.shot} ed=${ed} onChange=${(v) => set("shot", v)} /><span class="bk-w b">is hit</span>${jwhen}`;
    if (h.kind === "switch") return html`<span class="bk-w b" ...${tip(jtip(ed.ch, "switchHat"))}>When any switch is hit</span>${jwhen}`;   // PAD-2040
    if (h.kind === "ball_end") return html`<span class="bk-w b" ...${tip(JTIP.ballEnd)}>When the ball ends</span>`;
    if (h.kind === "drain") return html`<span class="bk-w b" ...${tip(JTIP.drain)}>When a ball drains</span>`;
    if (h.kind === "ball_saved") return html`<span class="bk-w b" ...${tip(JTIP.ballSaved)}>When a ball is saved</span>`;   // PAD-2743
    if (dropHit) return html`${dropHit}${jwhen}`;
    if (h.kind === "video_done") return html`<span class="bk-w b" ...${tip(JTIP.videoDone)}>When its video mode is over</span>`;
    if (h.kind === "var_changed") return html`${varChanged(h, ed, set)}${jwhen}`;   // PAD-2234
    if (h.kind === "menu_pick") return html`<span class="bk-w b" ...${tip(JTIP.menus)}>When the player picks from</span><${MenuPick} value=${h.menu} ed=${ed} onChange=${(v) => set("menu", v)} />`;
    if (h.kind === "combo") return html`<span class="bk-w b" ...${tip(TIP.combo)}>When</span><${ComboSteps} h=${h} path=${path} ed=${ed} />
      <span class="bk-w b">${(h.shots || []).length > 2 ? "each within" : "within"}</span><${Secs} value=${h.seconds} title="Seconds from one switch to the next (0.5 to 60)" onChange=${(v) => set("seconds", v)} /><span class="bk-w b">s</span>${jwhen}
      <span class="bk-w" ...${tip(TIP.comboName)}>called</span><${Text} value=${h.name} max=${24} width=${110} placeholder="(no name)" title=${TIP.comboName} onChange=${(v) => set("name", v)} />`;
    if (h.kind === "any_shot") return html`<span class="bk-w b" ...${tip("After the form scored one of its scoring shots (its Settings)")}>When a scoring shot is made</span>`;
    if (h.kind === "played") return html`<span class="bk-w b" ...${tip("In a game, whether this mode runs or not: one of the game's own modes or multiballs (PAD-1512). Start the mode works here.")}>When the game</span>
      <${Pick} value=${h.when === "ended" ? "ended" : "started"} options=${JJP_PLAYED} onChange=${(v) => set("when", v)} />
      <${Pick} value=${h.mode} options=${az(ed.ch.played)} width=${240} missing="(not on this game)" onChange=${(v) => set("mode", v)} />`;
  }
  switch (h.kind) {
    case "mode_start": return html`<span class="bk-w b">When the mode starts</span>`;
    case "mode_end": return html`<span class="bk-w b">When the mode ends</span>`;
    case "ball_end": return html`<span class="bk-w b">When the ball drains</span>`;
    case "drain": return html`<span class="bk-w b">When a ball goes into the trough</span>${when}`;
    case "ball_saved": return html`<span class="bk-w b">When a ball is saved</span>${when}`;   // PAD-2743
    case "drop_hit": return html`${dropHit}${when}`;   // PAD-2789
    case "shot": return html`<span class="bk-w b">When</span><${ShotPick} value=${h.shot} ed=${ed} onChange=${(v) => set("shot", v)} /><span class="bk-w b">is made</span>${when}`;
    case "any_shot": return html`<span class="bk-w b">When any shot is made</span>${when}`;
    case "switch": return html`<span class="bk-w b">When any playfield switch is hit</span>${when}`;
    case "spare_switch": return html`<span class="bk-w b" ...${tip(TIP.spareSwitch)}>When the spare switch on board</span><${Num} value=${h.node} width=${40} onChange=${(v) => set("node", v)} />
      <span class="bk-w b">input</span><${Num} value=${h.input} width=${40} onChange=${(v) => set("input", v)} /><span class="bk-w b">closes, it</span><${Pick} value=${h.closed || "low"} options=${SPARE_CLOSED} onChange=${(v) => set("closed", v)} />${when}`;
    case "every": return html`<span class="bk-w b">Every</span><${Num} value=${h.seconds} width=${48} onChange=${(v) => set("seconds", v)} /><span class="bk-w b">seconds while it runs</span>`;
    case "seconds_left": return html`<span class="bk-w b">When</span><${Num} value=${h.seconds} width=${48} onChange=${(v) => set("seconds", v)} /><span class="bk-w b">seconds are left</span>`;
    case "event": return html`<span class="bk-w b">When</span><${Pick} value=${h.event} options=${az(ed.ch.events, byLabel).map((x) => [x.name, x.label])} onChange=${(v) => set("event", v)} />${when}`;
    case "var_changed": return html`${varChanged(h, ed, set)}${when}`;   // PAD-2234
    case "timer_done": return html`<span class="bk-w b">When timer</span><${TimerPick} value=${h.timer} ed=${ed} onChange=${(v) => set("timer", v)} /><span class="bk-w b">runs out</span>`;
    case "menu_pick": return html`<span class="bk-w b" ...${tip(TIP.menus)}>When the player picks from</span><${MenuPick} value=${h.menu} ed=${ed} onChange=${(v) => set("menu", v)} />`;
    case "video_done": return html`<span class="bk-w b" ...${tip(TIP.videoDone)}>When the video mode</span><${VideoPick} value=${h.video} ed=${ed} onChange=${(v) => set("video", v)} /><span class="bk-w b">is over</span>`;
    case "combo": return html`<span class="bk-w b" ...${tip(TIP.combo)}>When</span><${ComboSteps} h=${h} path=${path} ed=${ed} />
      <span class="bk-w b">${(h.shots || []).length > 2 ? "each within" : "within"}</span><${Secs} value=${h.seconds} title="Seconds from one shot to the next (0.5 to 60)" onChange=${(v) => set("seconds", v)} /><span class="bk-w b">s</span>${when}
      <span class="bk-w" ...${tip(TIP.comboName)}>called</span><${Text} value=${h.name} max=${24} width=${110} placeholder="(no name)" title=${TIP.comboName} onChange=${(v) => set("name", v)} />`;
    case "battle": {                                 // PAD-706
      const roster = ed.ch.roster || [];
      // PAD-707: "m<n>" = a new monster on the screen, in battle n's place
      const opts = [...roster.map((x, i) => [String(i), x]), ...roster.map((x, i) => ["m" + i, "A new monster, in " + x + "'s place"])];
      const value = h.slot == null ? "" : (h.more ? "m" : "") + String(h.slot);
      const pick = (v) => {
        const more = v.startsWith("m"), slot = Number(more ? v.slice(1) : v);
        const next = { ...h, slot, name: roster[slot] || "" };
        if (more) next.more = true; else { delete next.more; delete next.picture; }
        ed.set(path, next);
      };
      const picture = async () => {
        const got = await call("modes.blocks_pick", "monster", []);
        if (got) ed.set(path, { ...h, picture: got.file });
      };
      if (h.more) return html`<span class="bk-w b" ...${tip(MORE_TIP)}>When the player picks it on</span><${Pick} value=${value} options=${opts} onChange=${pick} /><button type="button" class="bk-x bk-pic" ...${tip(MORE_PIC_TIP)} onClick=${picture}>${h.picture ? "Picture: " + h.picture : "Picture…"}</button>`;
      return html`<span class="bk-w b" ...${tip(BATTLE_TIP)}>When the player picks</span><${Pick} value=${value} options=${opts} onChange=${pick} /><span class="bk-w b" ...${tip(BATTLE_TIP)}>on the battle selection screen</span>`;
    }
    case "game_mode": {                              // PAD-710
      const places = ed.ch.places || [];
      const opts = az(places, byItsName).map((x) => [String(x.id), x.name]);
      const pt = isJjp(ed.ch) ? PBTIP.place : PLACE_TIP;   // PAD-2038/2042
      return html`<span class="bk-w b" ...${tip(pt)}>When the game starts its</span><${Pick} value=${h.mode == null ? "" : String(h.mode)} options=${opts} onChange=${(v) => ed.set(path, { ...h, mode: Number(v), name: (places.find((x) => String(x.id) === v) || {}).name || "" })} /><span class="bk-w b" ...${tip(pt)}>(in its place)</span>`;
    }
    case "completed": {                              // PAD-747
      const all = ed.ch.done || [];
      const on = new Set((h.modes || []).map(Number));
      const flip = (id, v) => {
        const next = all.map((x) => x.id).filter((i) => (i === id ? v : on.has(i)));
        if (next.length) ed.set(path, { ...h, modes: next, count: Math.min(Math.max(1, Number(h.count) || 1), next.length) });
      };
      return html`<span class="bk-w b" ...${tip(DONE_TIP)}>When the player has completed</span><${Num} value=${h.count} width=${48} onChange=${(v) => set("count", v)} /><span class="bk-w b" ...${tip(DONE_TIP)}>of these ${on.size} of the game's modes in one game:</span>
        <div class="bk-done">${all.map((x) => html`<label key=${"d" + x.id} class="bk-w nw"><input type="checkbox" checked=${on.has(x.id)} disabled=${on.size === 1 && on.has(x.id)} onChange=${(e) => flip(x.id, e.target.checked)} /> ${x.name}</label>`)}</div>`;
    }
    case "challenge": return html`<span class="bk-w b" ...${tip(CHALLENGE_TIP)}>When the player picks the challenge</span><${Pick} value=${h.challenge} options=${azThen(ed.ch.challenges, "A new challenge of its own").map((x) => [x, x])} onChange=${(v) => set("challenge", v)} /><span class="bk-w b" ...${tip(LAUNCH_TIP)}>, its ball launched</span><${Pick} value=${h.launch || "clip"} options=${LAUNCH_OPTS} onChange=${(v) => set("launch", v)} />${h.challenge === "A new challenge of its own" ? html`<span class="bk-w" ...${tip(FOLDER_TIP)}>, in the menu's folder</span><${Text} value=${h.folder || ""} max=${23} width=${130} placeholder="none" onChange=${(v) => set("folder", v)} />` : null}`;
    default: return html`<span class="bk-w b">${h.kind}</span>`;
  }
}

// PAD-2240: Start the mode / End the mode naming this mode or another of the project's blocks modes (as Put out
// the light of does, PAD-600). With no other mode to pick, the block keeps its plain words.
function modeTarget(b, ed, set, verb, plain) {
  const others = (ed.ch.modes || []).map((m) => [m.slug, m.name]);
  if (!others.length && !b.mode) return plain;
  return html`<span class="bk-w" ...${tip(verb === "Start" ? TIP.startMode : TIP.endMode)}>${verb}</span><${Pick} value=${b.mode || "-"}
    options=${[["-", "this mode"], ...others]} missing="(no such mode)" width=${200} onChange=${(v) => set("mode", v === "-" ? "" : v)} />`;
}

// PAD-2681: drop targets stood back up or knocked down; PAD-2691: on JJP, PB, Spooky, BoF and AP too
function dropBody(b, ed, set, upTip, downTip) {
  const down = b.to === "down", l = az((ed.ch.drops || []).filter((m) => m.knock || !down), byLabel).map((m) => [m.name, m.label]);
  return html`<span class="bk-w" ...${tip(down ? downTip : upTip)}>${down ? "Knock down the" : "Reset the"}</span><${Pick} value=${b.what}
    options=${!down && (l.length > 1 || b.what === "*") ? [["*", "drop targets (all)"], ...l] : l} missing="(not on this game)" onChange=${(v) => set("what", v)} />`;
}

// PAD-1384: the JJP blocks, each picking the game's own names
function jjpStmtBody(b, path, ed, set) {
  const ch = ed.ch;
  switch (b.op) {
    case "start_mode": return modeTarget(b, ed, set, "Start", html`<span class="bk-w" ...${tip("From a When … is hit while it is not running script: it starts at the next free moment, as a start rule does")}>Start the mode</span>`);
    case "jjp_sound": return html`<span class="bk-w">Play the game's sound</span><${Pick} value=${b.sound} options=${[...inputOpts(ed, "sound"), ...az(ch.sounds)]} width=${300} missing="(not on this game)" onChange=${(v) => set("sound", v)} />`;
    case "jjp_lamp": return html`<span class="bk-w">Light</span><${Pick} value=${b.lamp} options=${az(ch.lamps)} width=${220} missing="(not on this game)" onChange=${(v) => set("lamp", v)} />
      <input type="color" class="bk-color" value=${b.color || "#ffd000"} onInput=${(e) => set("color", e.target.value)} ...${tip("Its color")} />
      <${Pick} value=${String(b.blink ?? 0)} options=${[["0", "solid"], ["1", "flashing once a second"], ["2", "flashing twice a second"], ["4", "flashing 4 times a second"], ["8", "flashing fast"]]}
        onChange=${(v) => set("blink", Number(v))} />`;
    case "jjp_lamp_off": return html`<span class="bk-w">Give</span><${Pick} value=${b.lamp} options=${az(ch.lamps)} width=${220} missing="(not on this game)" onChange=${(v) => set("lamp", v)} /><span class="bk-w">back to the game</span>`;
    case "jjp_coil": return html`<span class="bk-w">Fire</span><${Pick} value=${b.coil} options=${az(ch.coils)} width=${220} missing="(not one a mode may fire)" onChange=${(v) => set("coil", v)} />
      <span class="bk-w">for</span><${Num} value=${b.ms} width=${48} title="ms (0: the coil's own pulse)" onChange=${(v) => set("ms", v)} /><span class="bk-w">ms</span>`;
    case "drop": return dropBody(b, ed, set, JTIP.drop_up, JTIP.drop_down);   // PAD-2691
    case "jjp_title": return html`<span class="bk-w">Title the panel</span><${Text} value=${b.text} max=${40} onChange=${(v) => set("text", v)} placeholder="JACKPOT" />
      <span class="bk-w">and</span><${Slot} kind="num" value=${b.value} path=${[...path, "value"]} ed=${ed} optional empty="(no number)" />`;
    // PAD-2040: the rest of the Spike 2 catalogue, as a JJP game does it
    case "light_mode": return html`<span class="bk-w" ...${tip(JTIP.lightMode)}>Light the mode at</span><${ShotPick} value=${b.shot} ed=${ed} onChange=${(v) => set("shot", v)} />
      <span class="bk-w">with</span><${Pick} value=${b.lamp} options=${az(ch.lamps)} width=${200} missing="(not on this game)" onChange=${(v) => set("lamp", v)} />
      <input type="color" class="bk-color" value=${b.color || "#ffd000"} onInput=${(e) => set("color", e.target.value)} ...${tip("Its color")} />
      <${Pick} value=${String(b.blink ?? 2)} options=${JJP_BLINK} onChange=${(v) => set("blink", Number(v))} />`;
    case "unlight_mode": return html`<span class="bk-w" ...${tip(JTIP.unlightMode)}>Put out the mode's light</span>`;
    case "lights_off": return html`<span class="bk-w" ...${tip(JTIP.lightsOff)}>Hand back every lamp it lit</span>`;
    case "jjp_lamp_fade": return html`<span class="bk-w" ...${tip(JTIP.lampFade)}>Fade</span><${Pick} value=${b.lamp} options=${az(ch.lamps)} width=${200} missing="(not on this game)" onChange=${(v) => set("lamp", v)} />
      <span class="bk-w">to</span><input type="color" class="bk-color" value=${b.color || "#000000"} onInput=${(e) => set("color", e.target.value)} ...${tip("The color it ends on. Black fades it out.")} />
      <span class="bk-w">over</span><${Num} value=${b.ms} width=${56} onChange=${(v) => set("ms", v)} /><span class="bk-w">ms</span>`;
    case "light_show": {
      const strips = ch.strips || [];
      const at_ = strips.findIndex((s) => s.lamps === b.lamps && Number(s.first) === Number(b.first) && Number(s.last) === Number(b.last));
      const opts = strips.map((s, i) => [String(i), s.label || s.lamps]);
      if (at_ < 0) opts.unshift(["-1", (b.lamps || "no lamps") + " (not on this game)"]);
      const pick = (v) => { const s = strips[Number(v)]; if (s) ed.edit((d) => { const t = at(d, path); t.lamps = s.lamps; t.first = s.first; t.last = s.last; }); };
      return html`<span class="bk-w" ...${tip(JTIP.lightShow)}>Run</span><${Pick} value=${String(b.strip ?? 0)} options=${JJP_SHOWS} width=${80} onChange=${(v) => set("strip", Number(v))} />
        <span class="bk-w">as</span><${Pick} value=${b.fx || "chase"} options=${JJP_FX} width=${140} onChange=${(v) => set("fx", v)} />
        <span class="bk-w">on</span><${Pick} value=${String(at_)} options=${opts} width=${200} onChange=${pick} />
        <input type="color" class="bk-color" value=${b.color || "#ffd000"} onInput=${(e) => set("color", e.target.value)} ...${tip("Its color")} />
        <input type="color" class="bk-color" value=${b.color2 || "#000000"} onInput=${(e) => set("color2", e.target.value)} ...${tip("Its second color, between (black: dark)")} />
        <span class="bk-w">every</span><${Num} value=${b.ms} width=${56} onChange=${(v) => set("ms", v)} /><span class="bk-w">ms,</span>
        <${Num} value=${b.size} width=${40} title="How many lamps the chase or wave lights at once" onChange=${(v) => set("size", v)} /><span class="bk-w">lamps wide</span>`;
    }
    case "light_show_off": return html`<span class="bk-w" ...${tip(JTIP.lightShowOff)}>Stop</span><${Pick} value=${String(b.strip ?? 0)} options=${JJP_SHOWS} width=${80} onChange=${(v) => set("strip", Number(v))} />`;
    case "flippers": return html`<span class="bk-w" ...${tip(JTIP.flippers)}>Flippers</span><${Pick} value=${b.to || "off"} options=${FLIPPERS_TO} onChange=${(v) => set("to", v)} />`;
    case "hold_ball": return html`<span class="bk-w" ...${tip(JTIP.holdBall)}>Every ball:</span><${Pick} value=${b.to === "off" ? "off" : "on"} options=${[["on", "hold"], ["off", "let go"]]} onChange=${(v) => set("to", v)} />`;
    case "set_hits": return html`<span class="bk-w" ...${tip(JTIP.setHits)}>Set the hits of</span><${ShotPick} value=${b.shot} ed=${ed} onChange=${(v) => set("shot", v)} />
      <span class="bk-w">to</span><${Slot} kind="num" value=${b.value} path=${[...path, "value"]} ed=${ed} />`;
    case "score_weapon": return html`<span class="bk-w" ...${tip(JTIP.scoreWeapon)}>Score, times the weapon,</span><${Slot} kind="num" value=${b.points} path=${[...path, "points"]} ed=${ed} />`;
    case "words": return html`<span class="bk-w" ...${tip(JTIP.words)}>Show</span><${Text} value=${b.text} max=${40} width=${130} onChange=${(v) => set("text", v)} placeholder="(take away)" />
      <${Slot} kind="num" value=${b.value} path=${[...path, "value"]} ed=${ed} optional empty="(no number)" />
      <input type="color" class="bk-color" value=${b.color || "#ffffff"} onInput=${(e) => set("color", e.target.value)} ...${tip("Its color")} />`;
    case "hud_text": return html`<span class="bk-w" ...${tip(JTIP.hudText)}>Show as its</span><${Pick} value=${b.which || "line"} options=${WHICH} onChange=${(v) => set("which", v)} />
      <${Text} value=${b.text} max=${40} width=${160} onChange=${(v) => set("text", v)} placeholder="SHOOT THE LIT SHOT" />
      <${Slot} kind="num" value=${b.value} path=${[...path, "value"]} ed=${ed} optional empty="(no number)" />`;
    case "hud_counter": return html`<span class="bk-w" ...${tip(JTIP.hudCounter)}>Set</span><${Pick} value=${b.counter || 1} options=${COUNTERS} onChange=${(v) => set("counter", Number(v))} />
      <span class="bk-w">to</span><${Text} value=${b.label} max=${24} width=${90} onChange=${(v) => set("label", v)} placeholder="HITS" />
      <${Slot} kind="num" value=${b.value} path=${[...path, "value"]} ed=${ed} />`;
    case "panel": return html`<span class="bk-w" ...${tip(JTIP.panel)}>Its panel:</span><${Pick} value=${b.show === "on" ? "on" : "off"} options=${[["off", "hidden"], ["on", "shown"]]} onChange=${(v) => set("show", v)} />`;
    case "game_sounds": return html`<span class="bk-w" ...${tip(JTIP.gameSounds)}>The game's own sounds:</span><${Pick} value=${b.which === "all" ? "all" : "none"} options=${[["none", "none"], ["all", "all"]]} onChange=${(v) => set("which", v)} />`;
    case "music_duck": return html`<span class="bk-w" ...${tip(JTIP.musicDuck)}>Callouts keep</span><${Num} value=${b.keep} width=${48} onChange=${(v) => set("keep", v)} /><span class="bk-w">% of the music</span>`;
    case "sound": return html`<span class="bk-w" ...${tip(JTIP.sound)}>Play its sound</span><${Pick} value=${b.sound} options=${[...inputOpts(ed, "sound"), ...az(ch.own_sounds)]} width=${200} missing="(not in the mode's folder)" onChange=${(v) => set("sound", v)} />`;
    case "music": return html`<span class="bk-w" ...${tip(JTIP.music)}>Play as the music</span><${Pick} value=${b.bed || ""} options=${[["", "its own music"], ...az(ch.own_sounds).map((x) => [x, x])]} width=${200} missing="(not in the mode's folder)" onChange=${(v) => set("bed", v)} />`;
    case "clip": return html`<span class="bk-w" ...${tip(jtip(ch, "clip"))}>Play</span><${Pick} value=${b.clip || ""} options=${[["", "nothing (take it away)"], ...az(ch.own_clips).map((x) => [x, x])]} width=${200} missing="(not in the mode's folder)" onChange=${(v) => set("clip", v)} />
      <${Pick} value=${isPb(ch) && b.where === "once" ? "full" : b.where || "full"} options=${isPb(ch) ? PB_CLIP_WHERE : JJP_CLIP_WHERE} width=${220} onChange=${(v) => set("where", v)} />`;
    default: return null;
  }
}

// fold: the Blocks view's (pg.folds), where a script folds to its When block; the other views pass none (and have no
// Workspace round the scripts to take a drag, so each script takes its own)
export function Script({ s, si, n, ed, fold }) {
  const warn = rowOf(ed, ["scripts", si, "hat"]);
  const open = !fold || fold.isOpen(si);
  return html`<div class="bk-script" ...${fold ? {} : dropZone(ed)}>
    <${Says} b=${s.hat || {}} path=${["scripts", si, "hat"]} ed=${ed} />
    <div class=${cx("bk bk-hat", warn.length && "bk-marked")} data-bk-path=${`scripts/${si}/hat`}><div class="bk-line">
      ${fold ? html`<button type="button" class="bk-x bk-foldx" aria-expanded=${open ? "true" : "false"} aria-label="The blocks of this script"
        ...${tip(open ? "Fold this script away" : "Open this script")} onClick=${(e) => { e.stopPropagation(); fold.set(si, !open); }}><${Twist} open=${open} /></button>` : null}
      <${HatBody} h=${s.hat || {}} path=${["scripts", si, "hat"]} ed=${ed} />
      <button type="button" class="bk-x bk-pic" aria-label="Change what starts this script" ...${tip("Picks something else to start this script. Its blocks stay.")}
        onClick=${(e) => { e.stopPropagation(); openMenu(e.currentTarget, hatMenu(ed, (hat) => ed.set(["scripts", si, "hat"], hat))); }}>Change</button>
      <span class="sp"></span><${RowWarn} list=${warn} />
      <button type="button" class="bk-x" disabled=${si === 0} aria-label="Move this script up" ...${tip("Move this script up")} onClick=${() => ed.moveScript(si, -1)}>↑</button>
      <button type="button" class="bk-x" disabled=${si === n - 1} aria-label="Move this script down" ...${tip("Move this script down")} onClick=${() => ed.moveScript(si, 1)}>↓</button>
      <${Pen} b=${s.hat || {}} path=${["scripts", si, "hat"]} ed=${ed} add=${HAT_COMMENT} />
      <${Dup} title="Duplicate this script, with its blocks" onClick=${() => ed.duplicateScript(si)} />
      <${X} title="Take this script out, with its blocks" onClick=${() => ed.removeScript(si)} />
    </div></div>
    <div class="bk-body">${open ? html`<${Stack} list=${s.do || []} path=${["scripts", si, "do"]} ed=${ed} />`
      : html`<${ShutBody} s=${s} si=${si} ed=${ed} fold=${fold} />`}</div>
  </div>`;
}

// The strip under the scripts that starts a new one, with a When block or any other let go on it
export function NewScript({ ed, any }) {
  const over = useLit(ed, (to) => !!(to && to.hat));
  return html`<div class=${cx("bk-newscript small muted", over && "over")}>
    <button type="button" class="bk-add" aria-label="New script" onClick=${(e) => { e.stopPropagation(); openMenu(e.currentTarget, hatMenu(ed, (hat) => ed.startScript(hat))); }}
      ...${tip("Starts a new script. Pick what starts it from the list.")}>+</button>
    <span>${any ? "Drag a block here, or press +, for another script." : "Start with a When block from the left: drag it here or press it."}</span>
  </div>`;
}

// ------------------------------------------------------------------ blocks of the user's own (PAD-2711)
const MY_GROUP = "My blocks";
const andList = (names) => (names.length < 2 ? names.join("") : names.slice(0, -1).join(", ") + " and " + names[names.length - 1]);
// The name a definition carries for a variable, timer or menu of the mode's follows a rename, as the blocks in it do
function renameIn(d, key, old, name, walk) {
  (d.my_blocks || []).forEach((def) => {
    walk(def.do);
    (def[key] || []).forEach((v) => { if (v.name === old) v.name = name; });
  });
}
// Called by an editor that has the My blocks section: a block's row can open it there
export function useMine(ed) {
  if (!ed.mine) return;
  ed.openMine = (id) => {
    ed.edit((d) => { if (!(d.my_blocks || []).some((x) => x.id === id)) { const def = defOf(d, ed.mine, id); if (def) carry(d, def); } });
    ed.askMine(id);
    setTimeout(() => {
      const el = document.querySelector(`[data-bk-my="${id}"]`);
      if (el) markChanged(() => el);
    }, 80);
  };
}
// The little button on a row: these blocks into one
function MakeMine({ stack, i, ed }) {
  if (!ed.mine || stack[0] !== "scripts") return null;
  const make = () => {
    const taken = defsOf(ed.prog, ed.mine);
    askMake({ blocks: at(ed.prog, stack).slice(i), ch: ed.ch, taken: taken.map((d) => d.name), onMake: (o) => {
      const id = newBlockId(o.name, taken.map((d) => d.id));
      ed.edit((d) => { makeBlock(d, stack, i, o.n, { ...o, id }); });
      flash([...stack, i]);
    } });
  };
  return html`<button type="button" class="bk-x bk-dup" aria-label="Make a block of your own" ...${tip(TIP.makeMine)}
    onClick=${(e) => { e.stopPropagation(); make(); }}><${Icon} name="blocks" /></button>`;
}
// The sounds an input can be: the lists of the blocks it is used in
function soundPicks(ed, def, i) {
  const defs = defsOf(ed.prog, ed.mine), ops = soundOps(def, i.n, defs);
  const jjp = isJjp(ed.ch);
  if (!ops.length) ops.push(jjp ? "jjp_sound" : "callout");
  const of = (list, group) => list.map((x) => (typeof x === "object" ? { ...x, group } : { value: x, label: x, group }));
  return [
    ...(ops.includes("callout") ? of(az(ed.ch.callouts, byLabel).map((c) => ({ value: c.role || String(c.id), label: c.label })), "The game's callouts") : []),
    ...(ops.includes("jjp_sound") ? of(az(ed.ch.sounds), "The game's sounds") : []),
    ...(ops.includes("sound") ? of(jjp ? az(ed.ch.own_sounds) : (ed.prog.sounds || []).map((x) => x.name), "Its own sounds") : []),
  ];
}
// What goes in one input: on a row (value may be missing: the block's default), or the default itself
function InputBox({ def, i, value, path, ed }) {
  if (i.kind === "num") return html`<${Slot} kind="num" value=${value} path=${path} ed=${ed} empty="(the usual)" />`;
  if (i.kind === "shot") return html`<${ShotPick} value=${value || i.value} ed=${ed} onChange=${(v) => ed.set(path, v)} />`;
  return html`<${Pick} value=${value || i.value} options=${[...inputOpts(ed, "sound"), ...soundPicks(ed, def, i)]} width=${180} missing="(not in this mode)" onChange=${(v) => ed.set(path, v)} />`;
}
function MyCall({ b, path, ed }) {
  const def = defOf(ed.prog, ed.mine, b.block);
  if (!def) return html`<span class="bk-w b">One of your blocks</span><span class="bk-w">(not in this project any more)</span>`;
  return html`<span class="bk-w b notr" ...${tip(def.help || TIP.myCall)}>${def.name}</span>
    ${def.inputs.map((i) => html`<span class="bk-w notr" key=${i.n}>${i.name}</span><${InputBox} def=${def} i=${i} value=${b["in" + i.n]} path=${[...path, "in" + i.n]} ed=${ed} />`)}
    ${ed.openMine ? html`<button type="button" class="bk-x bk-pic" ...${tip(TIP.editMine)} onClick=${(e) => { e.stopPropagation(); ed.openMine(def.id); }}>Edit</button>` : null}`;
}
const myTip = (tpl, ed) => { const d = defOf(ed.prog, ed.mine, tpl.block) || {}; return [d.help, HOW_MY].filter(Boolean).join(" "); };
const HOW_MY = "A block of your own. Drag it into a script, or press it to add it to the script with the lit edge.";
function MyPalette({ ed, piece }) {
  const defs = defsOf(ed.prog, ed.mine), page = ed.mine.page;
  const away = (d) => Promise.resolve(call("modes.my_block_delete", page, d.id)).then((gone) => {
    if (gone) ed.edit((p) => { if (!usedIds(p, ed.mine).includes(d.id)) p.my_blocks = (p.my_blocks || []).filter((x) => x.id !== d.id); });
  });
  const more = (d) => [
    ...(ed.openMine ? [{ label: "Edit", onClick: () => ed.openMine(d.id) }] : []),
    { label: "Save to a file…", onClick: () => call("modes.my_blocks_save_file", page, [d.id]) },
    ...(defs.length > 1 ? [{ label: "Save all to a file…", onClick: () => call("modes.my_blocks_save_file", page, defs.map((x) => x.id)) }] : []),
    { label: "Delete", onClick: () => away(d) }];
  return html`${defs.map((d) => html`<div class="bk-pal-mine" key=${d.id}>${piece("bk-my notr", d.name, callOf(d), () => ed.addToTarget(callOf(d)), "my")}
      <button type="button" class="bk-pal-more" aria-label="More" ...${tip("Change, save or delete this block")} onClick=${(e) => { e.stopPropagation(); openMenu(e.currentTarget, more(d)); }}>⋯</button></div>`)}
    ${defs.length ? null : html`<div class="small muted">None yet. Press <${Icon} name="blocks" /> on a block to make one of it and the blocks under it.</div>`}
    <${Button} size="xs" kind="ghost" icon="folder" title="Adds the blocks in a file you saved from another project" onClick=${() => call("modes.my_blocks_load_file", page)}>Load from a file…<//>`;
}
// The section over the scripts: the ones this mode uses, and any other opened to change it
function mySection(ed) {
  if (!ed.openMine) return null;
  const used = usedIds(ed.prog, ed.mine);
  const list = (ed.prog.my_blocks || []).map((def, at_) => ({ def, at_ })).filter(({ def }) => used.includes(def.id) || ed.mineOpen.includes(def.id));
  return list.length ? [SECTION.my_blocks, html`<div class="bk-vars bk-mines"><span class="lbl" ...${tip(TIP.mine)}>My blocks</span>${list.map(({ def, at_ }) => html`<${MyDef} key=${def.id} def=${def} at_=${at_} ed=${ed} />`)}</div>`, list.length] : null;
}
function MyDef({ def, at_, ed }) {
  const open = ed.mineOpen.includes(def.id), base = ["my_blocks", at_];
  const names = (ed.mine.uses || {})[def.id] || [];
  const own = { ...ed, own: def };
  const others = defsOf(ed.prog, ed.mine).filter((d) => d.id !== def.id).map((d) => d.name);
  const twin = others.some((n) => n.toLowerCase() === def.name.trim().toLowerCase());
  const first = { num: { k: "num", v: 0 }, shot: az(ed.ch.shots)[0] || "", sound: "" };
  const add = (kind) => ed.edit((d) => {
    const t = at(d, base), i = { n: nextN(t.inputs), kind, name: freeBlockName(KIND_WORDS[kind], t.inputs.map((x) => x.name)), value: clone(first[kind]) };
    if (kind === "sound") i.value = (soundPicks(ed, def, i)[0] || {}).value || "";
    t.inputs.push(i);
  });
  return html`<div class="bk bk-my bk-mine" data-bk-my=${def.id} data-bk-at=${base.join("/")}>
    <div class="bk-line">
      <button type="button" class="bk-x bk-foldx" aria-expanded=${open ? "true" : "false"} aria-label="The blocks in it" ...${tip(open ? "Fold it away" : "Open it to change it")}
        onClick=${(e) => { e.stopPropagation(); ed.flipMine(def.id, !open); }}><${Twist} open=${open} /></button>
      ${open ? html`<${Text} value=${def.name} max=${BLOCK_NAME_MAX} width=${170} title="Its name" onChange=${(v) => ed.set([...base, "name"], v)} />
        <${Text} value=${def.help} max=${HELP_MAX} width=${260} title="What it does, shown as its tooltip" placeholder="what it does" onChange=${(v) => ed.set([...base, "help"], v)} />`
        : html`<span class="bk-w b notr">${def.name}</span><span class="bk-w small notr">${def.help}</span>`}
      <span class="sp"></span>
      <span class="bk-w small">${names.length ? html`Used in <span class="notr">${andList(names)}</span>` : "Not used yet"}</span></div>
    ${open && (!def.name.trim() || twin) ? html`<div class="bk-line"><span class="bk-w b">${twin ? "Another of your blocks has this name. Give this one its own." : "It needs a name. It keeps its last one until you type a new one."}</span></div>` : null}
    ${open ? html`${def.inputs.map((i, k) => html`<div class="bk-line" key=${i.n}>
        <span class="bk-w" ...${tip(TIP.input)}>Input (a ${KIND_WORDS[i.kind]})</span><${Text} value=${i.name} max=${INPUT_MAX} width=${120} title="Its name on the block" onChange=${(v) => ed.set([...base, "inputs", k, "name"], v)} />
        <span class="bk-w" ...${tip(TIP.inputValue)}>usually</span><${InputBox} def=${def} i=${i} value=${i.value} path=${[...base, "inputs", k, "value"]} ed=${ed} />
        <${X} title="Take this input out. The block keeps its usual value." onClick=${() => ed.edit((d) => dropInput(d, def.id, i.n))} /></div>`)}
      ${def.inputs.length < MAX_INPUTS ? html`<div class="bk-line"><button type="button" class="bk-add" ...${tip(TIP.addInput)} onClick=${(e) => { e.stopPropagation(); openMenu(e.currentTarget, [
        { label: "A number", onClick: () => add("num") }, { label: "A shot", onClick: () => add("shot") }, { label: "A sound", onClick: () => add("sound") }]); }}>+ input</button></div>` : null}
      <div class="bk-in"><${Stack} list=${def.do} path=${[...base, "do"]} ed=${own} /></div>` : null}
  </div>`;
}

// ------------------------------------------------------------------ the palette
export function hatLabel(h) {
  return { mode_start: "When the mode starts", mode_end: "When the mode ends", shot: "When a shot is made",
    any_shot: "When any shot is made", switch: "When any playfield switch is hit", every: "Every N seconds", seconds_left: "When N seconds are left",
    ball_end: "When the ball drains", drain: "When a ball goes into the trough", ball_saved: "When a ball is saved", drop_hit: "When a drop target is hit", event: "When the game does…", timer_done: "When a timer runs out",
    var_changed: "When a variable changes",
    menu_pick: "When the player picks from a menu", video_done: "When a video mode is over",
    challenge: "When the player picks a challenge", battle: "When the player picks a battle",
    game_mode: "When the game starts one of its modes",
    completed: "When the player has completed some of the game's modes",
    played: "When the game starts or ends one of its modes",
    spare_switch: "When a spare switch closes",
    combo: (h.shots || []).every((x) => x === "lit") ? "When a lit shot follows a lit shot" : "When a shot follows a shot (a combo)" }[h.kind] || h.kind;
}
// the palette's words for a JJP hat (PAD-1384)
export const paletteHatLabel = (ch, h) => (isJjp(ch) ? jjpHatLabel(h) : hatLabel(h));   // PAD-2041: the views' menus too
function jjpHatLabel(h) {
  if (h.kind === "shot") return h.when === "idle" ? "When a switch is hit (before it runs)" : "When a switch is hit";
  if (h.kind === "any_shot") return "When a scoring shot is made";
  if (h.kind === "switch") return "When any switch is hit";                        // PAD-2040
  if (h.kind === "ball_end") return "When the ball ends";
  if (h.kind === "drain") return "When a ball drains";
  if (h.kind === "ball_saved") return "When a ball is saved";
  if (h.kind === "combo") return "When a switch follows a switch (a combo)";
  if (h.kind === "video_done") return "When its video mode is over";
  return hatLabel(h);
}

export function stmtLabel(b) {
  return { start_mode: "Start the mode", place_pass: "Let the game's mode run", light_mode: "Light the mode at a shot", unlight_mode: "Put out the light", end_mode: "End the mode", add_time: "Add seconds", set_time: b.at_least ? "Keep time on the clock" : "Set the clock", multiball: "Multiball", ball_save: "Ball save", ball_save_stop: "Stop the ball save", drain_to_one: "Take the extra balls away",
    score: "Score points", set: "Set a variable", change: "Change a variable", set_hits: "Set the hits of a shot", callout: "Say a callout",
    words: "Show words", fade: "Fade the screen", light_shot: "Light a shot or insert", lights_off: "Hand back lights", gi: "Turn the GI dark", show: "Run a light show", game_show: "Play the game's light show", log: "Write in the log",
    clip: "Play a clip", sound: "Play a sound", music: "Play the music",
    hud_text: "Show on the HUD", hud_counter: "Set a counter", hud_gauge: "Fill the gauge", hud_award: "Award line",
    hud_progress: "Progress panel number", roster_progress: "Selection screen count",
    timer_start: "Start a timer", timer_stop: "Stop a timer",
    hold: "Hold a mechanism", scoop_hold: "Hold a ball in the scoop", let_go: "Let go", shield: "Turn the shield targets", flippers: b.to === "on" ? "Flippers back on" : "Flippers off", drop: b.to === "down" ? "Knock down drop targets" : "Reset drop targets", disc: b.to === "stop" ? "Stop the disc" : "Spin the disc or its magnet", pop_power: b.to === "normal" ? "Pop bumpers back to normal" : "Set pop bumper power", sling_power: b.to === "normal" ? "Slingshots back to normal" : "Set slingshot power", pulse: "Fire a device", device: b.keep === "let_go" ? "Let go of the balls in" : "Hold the balls in", kickback: b.to === "off" ? "Kickbacks off" : "Kickbacks on", toy: "Move a toy", building: "Move the building to",
    online_add: "Add to an online count",
    shake: "Shake the cabinet for", shake_game: "Shake it the game's way", game_wizard: "The game's mini-wizard",
    spare_drive: "Drive a spare output", menu_open: "Open the menu", menu_close: "Close the menu",
    video_play: "Play a video mode",
    jjp_sound: "Play a game sound", jjp_lamp: "Light a lamp", jjp_lamp_off: "Hand back a lamp", jjp_coil: "Fire a coil", jjp_title: "Title the panel",
    jjp_lamp_fade: "Fade a lamp", light_show: "Run a show along a lamp row", light_show_off: "Stop the lamp-row show", hold_ball: b.to === "off" ? "Let the balls go" : "Hold every ball",
    score_weapon: "Score with the weapon", panel: b.show === "on" ? "Show its panel" : "Hide its panel",
    game_sounds: b.which === "all" ? "Game sounds back" : "Quiet the game's sounds", music_duck: "Music under callouts",
    my: "One of your blocks", if: b.else ? "If … else" : "If" }[b.op] || b.op;
}

// PAD-420: a mechanism block for hardware this machine does not have is left out of the palette (PAD-473: and
// the mini-wizard block on a game that has none)
function machineLacks(t, ch) {
  const no = new Set(ch.absent || []);
  if (t.op === "hold") return no.has("magnet") && no.has("coils");
  if (t.op === "scoop_hold") return no.has("scoop");
  if (t.op === "let_go") return no.has("magnet") && no.has("coils") && no.has("scoop");
  if (t.op === "shield") return no.has("shield");
  if (t.op === "building") return no.has("building");
  if (t.op === "shake" || t.op === "shake_game") return no.has("shaker");
  if (t.op === "game_wizard") return no.has("wizard");   // PAD-473: a game with no mini-wizards of its own
  return false;
}

// PAD-395: why a palette block cannot be used on this card's game ("" = it can)
function whyOff(t, ch) {
  if (isJjp(ch)) return offWhy(ch, "ops", t.op);   // PAD-2369
  if (t.op === "hold") return ch.mechs_off || "";
  if (t.op === "scoop_hold") return ch.scoop_off || "";
  if (t.op === "let_go") return ch.mechs_off && ch.scoop_off ? ch.mechs_off : "";
  if (t.op === "shield") return ch.shield_off || "";
  if (t.op === "flippers") return ch.flippers_off || "";   // PAD-1406
  if (t.op === "pop_power") return ch.pops_off || "";   // PAD-2682
  if (t.op === "disc") return ch.disc_off || "";        // PAD-2742
  if (t.op === "sling_power") return ch.slings_off || "";   // PAD-2741
  if (t.op === "building") return ch.building_off || "";   // PAD-589
  if (t.op === "shake" || t.op === "shake_game") return ch.shaker_off || "";   // PAD-414
  if (t.op === "game_show") return ch.game_shows_off || "";   // PAD-418
  if (t.op === "game_wizard") return ch.game_wizards_off || "";   // PAD-436
  return "";
}

export function Palette({ ed }) {
  const piece = (cls, label, tpl, onPress, part, off) => html`<button type="button" class=${cx("bk-pal", cls)} draggable=${off ? "false" : "true"}
    aria-disabled=${off ? "true" : undefined}
    onDragStart=${(e) => { if (off) { e.preventDefault(); return; } dragging = { tpl: clone(tpl) }; e.dataTransfer.effectAllowed = "copy"; e.dataTransfer.setData("text/plain", "block"); }}
    onDragEnd=${() => { dragging = null; ed.setOver(null); }}
    onClick=${off ? null : onPress} ...${tip(part === "my" ? myTip(tpl, ed) : off ? [off, paletteHelp(ed.ch, part, tpl.hat || tpl)].filter(Boolean).join(" ") : paletteTip(ed.ch, part, tpl.hat || tpl))}>${label}</button>`;
  const folds = useFolds(PAL_FOLDS);
  const ch = paletteCh(ed.ch);
  const groups = [
    ...(ed.mine ? [[MY_GROUP, () => html`<${MyPalette} ed=${ed} piece=${piece} />`]] : []),   // PAD-2711
    ["When", () => hatTemplates(ch, ed.timers, ed.prog.menus || [], ed.vars).map((h) => piece("bk-hat", isJjp(ed.ch) ? jjpHatLabel(h) : hatLabel(h), { hat: h }, () => ed.addScript(clone(h)), "hat", offWhy(ch, "hats", h.kind)))],
    ...stmtTemplates(ch, ed.vars, ed.prog).filter(([_g, items]) => items.length).map(([group, items]) => [group,
      () => items.map((t) => piece("bk-" + (STMT_CLASS[t.op] || "show"), stmtLabel(t), t, () => ed.addToTarget(clone(t)), "stmt", whyOff(t, ed.ch)))]),
    ["Values", () => valueTemplates(ch, ed.vars, ed.timers, ed.prog).map((t) => piece("bk-num", valueTplWord(ed.ch, t), t, null, "value", offWhy(ch, "values", t.k)))],
    ["Conditions", () => condTemplates(ch).map((t) => piece("bk-bool", condWord(t), t, null, "cond", offWhy(ch, "conds", t.k)))],
  ];
  return html`<div class="bk-palette" aria-label="Blocks">
    <${FoldAll} onAll=${(open) => folds.set(groups.map(([name]) => name), open)} openTip="Opens every group of blocks" shutTip="Folds every group of blocks down to its name" />
    ${groups.map(([name, blocks]) => {
      const open = folds.isOpen(name);
      return html`<button type="button" key=${"h" + name} class="bk-pal-h" aria-expanded=${open ? "true" : "false"}
        ...${tip(open ? "Fold this group away" : "Open this group")} onClick=${() => folds.set([name], !open)}><${Twist} open=${open} />${name}</button>
        ${open ? blocks() : null}`;
    })}
  </div>`;
}

// ------------------------------------------------------------------ the HUD (PAD-375)
function Hud({ prog, ed }) {
  const h = prog.hud || {};
  const can = ed.ch.hud !== false;
  const icons = ed.ch.icons || ["xilien"];
  const counters = h.counters || [{}, {}, {}];
  const timer = h.timer || {};
  const gauge = h.gauge || {};
  const at_ = (...k) => ["hud", ...k];
  return html`<div class="bk bk-hud bk-hudset">
    <div class="bk-line"><span class="bk-w b" ...${tip(TIP.hud)}>Its HUD</span>
      <span class="bk-w">${prog.name || "its name"}, and under it</span>
      <${Text} value=${h.line} max=${40} width=${340} title=${TIP.hudLine} onChange=${(v) => ed.set(at_("line"), v)} placeholder="what to shoot" />
      ${can ? null : html`<span class="bk-w small" ...${tip(TIP.hudOff)}>(not on this card's game)</span>`}</div>
    ${counters.map((c, k) => html`<div class="bk-line" key=${k} data-bk-at=${"hud/counters/" + k}>
      <span class="bk-w" ...${tip(TIP.counter)}>Counter ${k + 1}</span>
      <${Text} value=${c.label} max=${16} width=${120} onChange=${(v) => ed.set(at_("counters", k, "label"), v)} placeholder="its label" />
      <span class="bk-w">shows</span><${Slot} kind="num" value=${c.value} path=${at_("counters", k, "value")} ed=${ed} empty="(set by a block)" />
      <span class="bk-w">over</span><${Text} value=${c.sub} max=${16} width=${120} onChange=${(v) => ed.set(at_("counters", k, "sub"), v)} placeholder="a smaller line" />
    </div>`)}
    <div class="bk-line" data-bk-at="hud/timer">
      <${Check} checked=${timer.on !== false} label="timer badge" title=${TIP.timer} onChange=${(v) => ed.set(at_("timer", "on"), v)} />
      ${timer.on !== false ? html`<${Text} value=${timer.label} max=${12} width=${110} onChange=${(v) => ed.set(at_("timer", "label"), v)} placeholder=${(prog.name || "").slice(0, 12) || "its label"} />
        <${Pick} value=${timer.icon} options=${icons} onChange=${(v) => ed.set(at_("timer", "icon"), v)} title="Its icon" />` : null}
    </div>
    <div class="bk-line" data-bk-at="hud/gauge">
      <${Check} checked=${!!gauge.on} label="gauge" title=${TIP.gauge} onChange=${(v) => ed.set(at_("gauge", "on"), v)} />
      ${gauge.on ? html`<${Text} value=${gauge.label} max=${16} width=${110} onChange=${(v) => ed.set(at_("gauge", "label"), v)} placeholder="its label" />
        <span class="bk-w">of</span><${Num} value=${gauge.count} width=${40} onChange=${(v) => ed.set(at_("gauge", "count"), v)} />
        <${Pick} value=${gauge.kind} options=${GAUGES} onChange=${(v) => ed.set(at_("gauge", "kind"), v)} />
        <input type="color" class="bk-color" value=${gauge.color || "#ff7800"} onInput=${(e) => ed.set(at_("gauge", "color"), e.target.value)} ...${tip("The lit pips' color")} />
        <span class="bk-w" ...${tip(gauge.kind === "bar" ? TIP.gaugeBar : TIP.gaugeFollows)}>${gauge.kind === "bar" ? "filled to (percent)" : "lit to"}</span><${Slot} kind="num" value=${gauge.value} path=${at_("gauge", "value")} ed=${ed} empty="(set by a block)" />
        <${Check} checked=${!!gauge.meter} label="before it starts too" title=${TIP.gaugeMeter} onChange=${(v) => ed.set(at_("gauge", "meter"), v)} />` : null}
    </div>
    ${gauge.on && gauge.kind === "bar" ? html`<div class="bk-line">
      <span class="bk-w" ...${tip(TIP.gaugeBar)}>Its words</span>
      <${Text} value=${(gauge.words || [])[0] || ""} max=${16} width=${110} onChange=${(v) => ed.set(at_("gauge", "words"), [v, (gauge.words || [])[1] || ""])} placeholder="GODZILLA" />
      <${Text} value=${(gauge.words || [])[1] || ""} max=${16} width=${110} onChange=${(v) => ed.set(at_("gauge", "words"), [(gauge.words || [])[0] || "", v])} placeholder="RAGE" />
      <span class="bk-w">full, it says</span>
      <${Text} value=${gauge.full} max=${16} width=${110} onChange=${(v) => ed.set(at_("gauge", "full"), v)} placeholder="100%" />
      <${Pick} value=${gauge.icon || "rage"} options=${icons} onChange=${(v) => ed.set(at_("gauge", "icon"), v)} title="Its icon" />
    </div>` : null}
  </div>`;
}

// PAD-1405: its bar meters - each a label, a color, a value out of its most
const FADE_STYLES = [{ value: "flat", label: "all over" }, { value: "glow", label: "edge glow" }];
const METER_COLORS = ["#e02020", "#20b0ff", "#ffcc00", "#30d040"];
function Meters({ prog, ed }) {
  const ms = prog.meters || [];
  const add = () => ed.edit((d) => {
    d.meters = [...(d.meters || []), { label: "METER " + ((d.meters || []).length + 1), color: METER_COLORS[(d.meters || []).length % 4],
      value: null, max: { k: "num", v: 100 }, numbers: false }];
  });
  return html`<div class="bk bk-hud bk-hudset">
    <div class="bk-line"><span class="bk-w b" ...${tip(TIP.meters)}>Meters</span>
      ${ed.ch.info_line === false ? html`<span class="bk-w small" ...${tip(TIP.metersOff)}>(not on this card's game)</span>` : null}</div>
    ${ms.map((m, i) => html`<div class="bk-line" key=${i} data-bk-at=${"meters/" + i}>
      <${Text} value=${m.label} max=${24} width=${120} onChange=${(v) => ed.set(["meters", i, "label"], v)} placeholder="ENERGY" />
      <input type="color" class="bk-color" value=${m.color || "#e02020"} onInput=${(e) => ed.set(["meters", i, "color"], e.target.value)} ...${tip("Its color")} />
      <span class="bk-w">filled with</span><${Slot} kind="num" value=${m.value} path=${["meters", i, "value"]} ed=${ed} />
      <span class="bk-w">out of</span><${Slot} kind="num" value=${m.max} path=${["meters", i, "max"]} ed=${ed} />
      <${Check} checked=${!!m.numbers} label="with numbers" title=${TIP.meterNumbers} onChange=${(v) => ed.set(["meters", i, "numbers"], v)} />
      <${X} title="Take this meter out" onClick=${() => ed.edit((d) => { d.meters.splice(i, 1); })} />
    </div>`)}
    ${ms.length < 4 ? html`<div class="bk-line"><${Button} size="xs" kind="ghost" icon="plus" onClick=${add}>Meter<//></div>` : null}
  </div>`;
}

// PAD-547: the line under its name - its words, then " = " and the value it follows
function InfoLine({ prog, ed, slug }) {
  const i = prog.info || {};
  return html`<div class="bk bk-hud bk-hudset">
    <div class="bk-line"><span class="bk-w b" ...${tip(TIP.info)}>Under its name</span>
      <${Text} value=${i.text} max=${40} width=${220} onChange=${(v) => ed.set(["info", "text"], v)} placeholder="SUPER JACKPOT" />
      <span class="bk-w">=</span><${Slot} kind="num" value=${i.value} path=${["info", "value"]} ed=${ed} empty="(words alone)" />
      ${ed.ch.info_line === false ? html`<span class="bk-w small" ...${tip(TIP.infoOff)}>(not on this card's game)</span>`
        : html`<${Button} size="xs" kind="ghost" title=${TIP.infoPlace} onClick=${() => call("modes.lay_out_screen", slug)}>Place on the screen…<//>`}</div>
  </div>`;
}

// PAD-721: the game's bar filling with a value out of another (its shots made of 12), not with its clock
// PAD-721: what it fills with at first: the hits since it started of the first shot it scores on while it runs
// (a mini-wizard's progress shot), else the times it has scored
function progressShot(scripts) {
  const s = (scripts || []).find((x) => (x.hat || {}).kind === "shot" && x.hat.shot && x.hat.when === "running"
    && JSON.stringify(x.do || []).includes('"op":"score"'));
  return s ? { k: "mode_hits", shot: s.hat.shot } : { k: "scored" };
}

function barFill(bar, fill, scripts) {
  const b = { ...(bar || {}) };
  if (fill !== "value") {
    delete b.fill; delete b.value; delete b.of;
    return b;
  }
  return { ...b, fill: "value", value: b.value || progressShot(scripts), of: b.of || { k: "num", v: 10 } };
}

function BarFill({ prog, ed }) {
  const b = prog.bar || {};
  return html`<div class="bk bk-hud bk-hudset">
    <div class="bk-line"><span class="bk-w b" ...${tip(TIP.barFill)}>The bar fills with</span>
      <${Slot} kind="num" value=${b.value} path=${["bar", "value"]} ed=${ed} />
      <span class="bk-w">out of</span><${Slot} kind="num" value=${b.of} path=${["bar", "of"]} ed=${ed} /></div>
  </div>`;
}

// ------------------------------------------------------------------ the whole editor
export function Variables({ prog, ed }) {
  const vars = prog.vars || [];
  const jjp = isJjp(ed.ch);
  const add = () => {
    let n = 1;
    while (vars.some((v) => (v.name || "").toLowerCase() === ("count " + n))) n++;
    ed.edit((d) => { d.vars = [...(d.vars || []), { name: "count " + n, reset: jjp ? "mode" : "ball" }]; });
  };
  return html`<div class="bk-vars">
    <span class="lbl" ...${tip(TIP.vars)}>Variables</span>
    <${Button} size="sm" kind="ghost" icon="plus" onClick=${add}>Variable<//>
    ${vars.length ? html`<${VarTable} vars=${vars} jjp=${jjp} ed=${ed} />` : null}
  </div>`;
}

// PAD-2269: the variables as one table. A column's right edge drags it wider or narrower (kept for every mode);
// the last column takes what is left. "Also in" names the other modes with a variable of the same name.
// A column's title sorts the table by it (kept for every mode too). The program keeps its variables in the order they
// were added, and rows stay put while one is edited: a title clicked, or the mode opened again, sorts anew.
const NAME_MAX = 48;   // PAD-2622: a variable's or a timer's name (block_vars.NAME_MAX)
const VAR_COLS = "pad.modes.varcols";
const VAR_SORT = "pad.modes.varsort";
const readKept = (key) => { try { return JSON.parse(localStorage.getItem(key)); } catch (e) { return null; } };
const varIdent = (name) => String(name || "").toLowerCase().replace(/[^a-z0-9]/g, "_");   // block_modes.py's var_ident
function varUse(v, u) {
  if (v.shared && u.shared) return { text: u.title + ": shared", tip: u.title + " reads and writes this same number." };
  if (v.shared) return { warn: true, text: u.title + ": not shared there",
    tip: u.title + " has a variable of this name that is not shared, so it keeps a number of its own. Tick shared there too to use one number." };
  if (u.shared) return { warn: true, text: u.title + ": shared there, not here",
    tip: u.title + " shares a variable of this name. This one is not shared, so it keeps a number of its own. Tick shared to use one number." };
  return { text: u.title + ": separate", tip: u.title + " has a variable of this name too. Neither is shared, so each mode keeps its own number." };
}
// PAD-2567: how often a variable is used, and the list of the places
const timesWord = (n) => (n === 1 ? "once" : n + " times");
const HOW = { sets: "set", reads: "read", starts: "starts a script" };
const PARTS = { my_blocks: "One of your blocks", hud: "The HUD", info: "The info line", bar: "The bar", meters: "A meter" };
function refWords(refs) {
  const n = (how) => refs.filter((r) => r.how === how).length;
  const said = Object.keys(HOW).filter(n).map((how) => HOW[how] + " " + timesWord(n(how)));
  return said.length ? "In this mode: " + said.join(", ") + "." : "Not used in this mode.";
}
function VarPlaces({ refs, also, ed }) {
  const rows = [];                                                 // one row a block: it may name the variable twice
  refs.forEach((r) => {
    const key = r.path.join("/"), had = rows.find((x) => x.key === key);
    if (had) had.n += 1; else rows.push({ key, path: r.path, n: 1 });
  });
  const words = ({ path }) => {
    if (path[0] !== "scripts") return PARTS[path[0]];
    const o = at(ed.prog, path) || {};
    return "Script " + (path[1] + 1) + ": " + (path[2] === "hat" ? hatWords(o, ed.ch) : o.op === "if" ? "an If block" : stmtWords(o, ed.ch));
  };
  const times = (n) => (n > 1 ? " (" + n + " times)" : "");
  const go = (path) => { if (ed.reveal) ed.reveal([path]); setTimeout(() => showRow([path]), 50); };
  return html`<div class="bk-vt-places small">
    ${rows.map((r) => (r.path[0] === "scripts" ? html`<button type="button" key=${r.key} ...${tip("Scroll to this block")} onClick=${() => go(r.path)}>${words(r)}${times(r.n)}</button>`
      : html`<span key=${r.key}>${words(r)}${times(r.n)}</span>`))}
    ${also.map((u) => html`<button type="button" key=${"mode/" + u.slug + "/" + u.name} ...${tip("Open this mode")} onClick=${() => call("modes.select", u.slug, "code")}>${u.title}: ${u.uses ? "used " + timesWord(u.uses) : "not used there"}</button>`)}
  </div>`;
}
function VarTable({ vars, jjp, ed }) {
  const head = useRef(null);
  const [widths, setWidths] = useState(() => readKept(VAR_COLS) || {});
  const [picked, setPicked] = useState(() => readKept(VAR_SORT));
  // parity: JJP modes cannot share a variable, so a name used in another mode is never the same number
  const watching = useWatching();   // PAD-2338
  const cols = [["name", "Name", "minmax(112px, 1.8fr)"], ...(watching ? [["now", "Now", "88px", TIP.varNow]] : []), ["reset", "Reset", jjp ? "minmax(110px, 2fr)" : "minmax(110px, 1fr)"],
    ["start", "Starts at", "72px", jjp ? TIP.start : TIP.sharedStart],
    ["refs", "Used", "minmax(56px, 104px)", TIP.varRefs],
    ...(jjp ? [] : [["shared", "Shared", "64px", TIP.shared], ["used", "Also in", "minmax(90px, 1fr)", TIP.varUsed]])];
  const resets = (v) => (jjp ? JJP_RESETS : v.shared ? SHARED_RESETS : RESETS);
  const resetOf = (v) => v.reset || (jjp ? "mode" : "ball");
  const usesOf = (v) => (jjp || !v.name ? [] : (ed.varUses || []).filter((u) => varIdent(u.name) === varIdent(v.name)).map((u) => varUse(v, u)));
  const [listed, setListed] = useState(null);   // PAD-2567: the variable whose places are listed under it
  const refsOf = (v) => varRefs(ed.prog, v.name);
  const alsoOf = (v) => (jjp || !v.name || !v.shared ? [] : (ed.varUses || []).filter((u) => u.shared && varIdent(u.name) === varIdent(v.name)));
  const inAll = (v) => refsOf(v).length + alsoOf(v).reduce((n, u) => n + (u.uses || 0), 0);
  const vals = {
    name: (v) => v.name,
    refs: inAll,
    reset: (v) => (resets(v).find(([k]) => k === resetOf(v)) || [])[1],
    start: (v) => (typeof v.start === "number" ? v.start : v.shared ? null : 0),   // a shared one left empty may start elsewhere
    shared: (v) => (v.shared ? 1 : 0),
    used: (v) => usesOf(v).map((u) => u.text).join(", "),
  };
  const by = picked && cols.some(([k]) => k === picked.key) ? picked : null;   // JJP has no Shared or Also in to sort by
  const sortBy = (k) => {
    const next = nextSort(by, k, k === "shared");                // the ticked ones first
    setPicked(next);
    try { localStorage.setItem(VAR_SORT, JSON.stringify(next)); } catch (err) { /* private window */ }
  };
  const drawn = useRef({});
  const names = vars.map((v) => v.name);
  const order = (drawn.current.picked === picked && keepOrder(drawn.current.order, drawn.current.names, names))
    || sortedOrder(vars, by && vals[by.key], by && by.desc);
  drawn.current = { picked, names, order };
  const last = cols.length - 1;
  const template = cols.map(([k, , w], i) => (i === last ? "minmax(90px, 1fr)"
    : Number(widths[k]) > 0 ? "minmax(60px, " + Number(widths[k]) + "px)" : w)).join(" ") + " 24px";
  const drag = (e, idx) => {
    e.preventDefault(); e.stopPropagation();
    const z = pageZoom(), x0 = e.clientX, start = {};
    cols.slice(0, last).forEach(([k], i) => { start[k] = Math.round(head.current.children[i].getBoundingClientRect().width / z); });
    const key = cols[idx][0];
    let cur = start;
    const move = (ev) => { cur = { ...start, [key]: Math.max(60, Math.round(start[key] + (ev.clientX - x0) / z)) }; setWidths(cur); };
    const up = () => {
      window.removeEventListener("mousemove", move); window.removeEventListener("mouseup", up);
      try { localStorage.setItem(VAR_COLS, JSON.stringify(cur)); } catch (err) { /* private window */ }
    };
    window.addEventListener("mousemove", move); window.addEventListener("mouseup", up);
  };
  return html`<div class="bk-vt">
    <div class="bk-vt-head" ref=${head} style=${"grid-template-columns:" + template}>
      ${cols.map(([k, label, , t], i) => html`<span key=${k} class="c">${k === "now" ? html`<span ...${tip(t)}>${label}</span>` : html`<button type="button" ...${tip((t ? t + " " : "") + (by && by.key === k && by.desc !== (k === "shared")
        ? "Click for the order they were added in." : "Click to sort by this."))} onClick=${() => sortBy(k)}>${label}${by && by.key === k ? (by.desc ? " ▼" : " ▲") : ""}</button>`}${i < last
        ? html`<span class="col-grip" aria-hidden="true" onMouseDown=${(e) => drag(e, i)}></span>` : null}</span>`)}
    </div>
    ${order.map((i) => {
      const v = vars[i], uses = usesOf(v), refs = refsOf(v), also = alsoOf(v), all = inAll(v), open = listed === i && all > 0;
      return html`<div class="bk-vt-item" key=${i} data-bk-at=${"vars/" + i}><div class="bk-vt-row" key=${i} style=${"grid-template-columns:" + template}>
        <${Field} sm width="100%" value=${v.name} maxLength=${NAME_MAX} onChange=${(t) => ed.renameVar(i, t)} title=${v.name || "Its name"} />
        ${watching ? html`<${VarNow} name=${v.name} />` : null}
        <${Select} sm width="100%" value=${resetOf(v)} options=${resets(v).map(([value, label]) => ({ value, label }))}
          onChange=${(r) => ed.set(["vars", i, "reset"], r)} />
        <span><${Num} value=${v.start} placeholder=${v.shared ? "" : "0"} title=${v.shared ? TIP.sharedStart : TIP.start}
          onChange=${(n) => ed.edit((d) => { if (n === "" || n == null) delete d.vars[i].start; else d.vars[i].start = n; })} /></span>
        <span>${all ? html`<button type="button" class="bk-vt-n small" aria-expanded=${open} onClick=${() => setListed(open ? null : i)}
          ...${tip(refWords(refs) + (also.length ? " " + all + " in all modes that share it." : "") + " Press to list the places.")}>${also.length ? `${refs.length} here, ${all} in all` : timesWord(all)}</button>`
          : html`<span class="small warn" ...${tip("No block uses it" + (also.length ? ", here or in the modes that share it" : "") + ". You can take it out.")}>not used</span>`}</span>
        ${jjp ? null : html`<${Check} checked=${!!v.shared} title=${TIP.shared}
          onChange=${(on) => ed.edit((d) => { d.vars[i].shared = on; if (on && d.vars[i].reset === "mode") d.vars[i].reset = "game"; })} />
        <span class="bk-vt-in">${uses.map((u, n) => html`<span key=${n} class=${cx("small", u.warn ? "warn" : "muted")} ...${tip(u.tip)}>${u.text}</span>`)}</span>`}
        <${X} title="Take this variable out" onClick=${() => { setListed(null); ed.edit((d) => { d.vars.splice(i, 1); }); }} />
      </div>
      ${open ? html`<${VarPlaces} refs=${refs} also=${also} ed=${ed} />` : null}</div>`;
    })}
  </div>`;
}

// PAD-1404: its menus - a name the blocks pick it by, its title, its items (one per line), the one it opens on,
// its seconds, how the ball waits, its color
const MENU_HOLDS = [{ value: "lane", label: "in the shooter lane" }, { value: "scoop", label: "in the scoop" },
  { value: "none", label: "not held" }];
export function Menus({ prog, ed }) {
  const ms = prog.menus || [];
  const add = () => ed.edit((d) => {
    let n = 1;
    while ((d.menus || []).some((m) => (m.name || "").toLowerCase() === ("menu " + n))) n++;
    d.menus = [...(d.menus || []), { name: "menu " + n, title: "CHOOSE ONE", items: ["FIRST", "SECOND", "THIRD"],
      default: 1, seconds: 10, hold: "lane", color: "#ffb000" }];
  });
  return html`<div class="bk-vars bk-menus">
    <span class="lbl" ...${tip(isJjp(ed.ch) ? JTIP.menus : TIP.menus)}>Menus</span>
    ${ed.ch.info_line === false && ms.length ? html`<span class="bk-w small" ...${tip(TIP.menusOff)}>(not shown on this card's game)</span>` : null}
    ${ms.map((m, i) => html`<div class="bk bk-hud bk-hudset" key=${i} data-bk-at=${"menus/" + i}>
      <div class="bk-line">
        <${Field} sm width=${110} value=${m.name} maxLength=${24} onChange=${(name) => ed.renameMenu(i, name)} title="Its name: the blocks pick it by this" />
        <${Text} value=${m.title} max=${32} width=${220} onChange=${(v) => ed.set(["menus", i, "title"], v)} placeholder="CHOOSE YOUR EPISODE" title="Its title, over the list" />
        <input type="color" class="bk-color" value=${m.color || "#ffb000"} onInput=${(e) => ed.set(["menus", i, "color"], e.target.value)} ...${tip("Its color: the title, the frame and the bar on the one highlighted")} />
        <${X} title="Take this menu out" onClick=${() => ed.edit((d) => { d.menus.splice(i, 1); })} />
      </div>
      <div class="bk-line">
        <span class="bk-w">items, one a line</span>
        <textarea class="bk-menu-items" rows=${Math.min(6, Math.max(3, (m.items || []).length))} maxlength=${12 * 29}
          value=${(m.items || []).join("\n")} ...${tip("What the player picks from, one a line: 12 at most, 28 letters each")}
          onChange=${(e) => ed.set(["menus", i, "items"], e.target.value.split("\n").map((x) => x.trim()).filter((x) => x).slice(0, 12))} />
      </div>
      <div class="bk-line">
        <span class="bk-w">opens on</span>
        <${Pick} value=${String(m.default || 1)} width=${170} options=${(m.items || []).map((x, k) => [String(k + 1), (k + 1) + ". " + x])}
          onChange=${(v) => ed.set(["menus", i, "default"], parseInt(v, 10) || 1)} />
        <span class="bk-w">for</span><${Num} value=${m.seconds} width=${48} onChange=${(v) => ed.set(["menus", i, "seconds"], v)} />
        <span class="bk-w">s, the ball</span>
        ${isJjp(ed.ch) ? html`<${Pick} value=${m.hold === "none" ? "none" : "lane"} options=${[["lane", "held"], ["none", "not held"]]} title=${JTIP.menuHold} onChange=${(v) => ed.set(["menus", i, "hold"], v)} />`
          : html`<${Pick} value=${m.hold || "lane"} options=${MENU_HOLDS} title=${TIP.menuHold} onChange=${(v) => ed.set(["menus", i, "hold"], v)} />`}
      </div>
    </div>`)}
    ${ms.length < 2 ? html`<${Button} size="sm" kind="ghost" icon="plus" onClick=${add}>Menu<//>` : null}
  </div>`;
}

export function Timers({ prog, ed }) {
  const timers = prog.timers || [];
  const add = () => {
    let n = 1;
    while (timers.some((t) => (t.name || "").toLowerCase() === ("timer " + n))) n++;
    ed.edit((d) => { d.timers = [...(d.timers || []), { name: "timer " + n }]; });
  };
  return html`<div class="bk-vars">
    <span class="lbl" ...${tip(TIP.timers)}>Timers</span>
    ${timers.map((t, i) => html`<span class="bk-varbox timer" key=${i} data-bk-at=${"timers/" + i}>
      <${Field} sm width=${320} value=${t.name} maxLength=${NAME_MAX} onChange=${(name) => ed.renameTimer(i, name)} title=${t.name || "Its name"} />
      <${TimerNow} name=${t.name} />
      <${X} title="Take this timer out" onClick=${() => ed.edit((d) => { d.timers.splice(i, 1); })} />
    </span>`)}
    <${Button} size="sm" kind="ghost" icon="plus" onClick=${add}>Timer<//>
  </div>`;
}

// PAD-373: what the mode does about the game's own modes, as the form asks it (PAD-363). No ticks
// saved = the title's usual ones, shown ticked; the last tick stays, so the list never goes back to
// those by itself.
// PAD-1400: what "are off: this is the whole game" does, under the choice
const OWN_GAME_NOTE = "This mode starts with every game and runs through every ball and every player (each keeps their own scores and total), ending with the game; its clock and draining are not used. While a ball is in play the game's own rules are off: its shots, points, calls, award screens, light shows, multiballs and ball saves do nothing, so every point scored in play is this mode's. The game still runs the balls, tilt, its own end-of-ball bonus and the high scores. Your other modes run inside it as layers (With my other modes: over them, as a layer)."
function GameModes({ prog, ed }) {
  const ch = ed.ch;
  const gm = prog.game_modes || "block";
  const rows = ch.game_modes || [];
  const rules = ch.game_rules || [];                         // PAD-398
  const keep = new Set(prog.keep_rules || []);
  const keepTick = (n, v) => {
    const next = new Set(keep);
    if (v) next.add(n); else next.delete(n);
    ed.set(["keep_rules"], [...next].sort());
  };
  const on = new Set(prog.block_modes && prog.block_modes.length ? prog.block_modes : (ch.game_modes_default || []));
  const opts = [{ value: "stack", label: "may start (this one carries on)" },
    { value: "give_way", label: "may start, and end this one", disabled: !!ch.give_way_off && gm !== "give_way" },
    { value: "block", label: "cannot start (the ones ticked)", disabled: !!ch.block_off && gm !== "block" },
    // PAD-1400: the mode is the whole game - the game's own rules switched off underneath it
    { value: "own_game", label: "are off: this is the whole game", disabled: !!ch.own_game_off && gm !== "own_game" }];
  const holds = gm === "block" || gm === "own_game";
  const tick = (id, v) => {
    const next = new Set(on);
    if (v) next.add(id); else next.delete(id);
    ed.set(["block_modes"], [...next].sort((a, b) => a - b));
  };
  const why = gm === "give_way" ? ch.give_way_off : gm === "own_game" ? (ch.own_game_off || OWN_GAME_NOTE) : gm === "block" ? (ch.block_off
    || (rows.length && !on.size ? "None ticked: none is held off, and one of them starting ends this mode." : "")) : "";
  return html`<div class="bk-gamemodes">
    <div class="row wrap">
      <span class="lbl" ...${tip(TIP.gameModes)}>While it runs, the game's modes</span>
      <${Select} sm value=${gm} options=${opts} width=${260} title=${TIP.gameModes} onChange=${(v) => ed.set(["game_modes"], v)} />
    </div>
    ${holds && rows.length ? html`<div class="modes-shots">
      ${rows.map((m) => {
        const last = on.size === 1 && on.has(m.id);
        return html`<${Check} key=${"b" + m.id} label=${m.label} checked=${on.has(m.id)} disabled=${last}
          title=${last ? TIP.blockLast : TIP.blockPick} onChange=${(v) => tick(m.id, v)} />`;
      })}
    </div>` : null}
    ${why ? html`<div class="small muted">${why}</div>` : null}
    ${holds && rules.length ? html`
      <div class="row wrap"><span class="lbl" ...${tip(TIP.keepRule)}>The game's features that keep counting while it runs</span></div>
      <div class="modes-shots">
        ${rules.map((n) => html`<${Check} key=${"k" + n} label=${n} checked=${keep.has(n)} title=${TIP.keepRule}
          onChange=${(v) => keepTick(n, v)} />`)}
      </div>
      <div class="small muted">${keep.size ? "The ones ticked go on counting; every other feature of the game's waits until this mode ends." : "None ticked: only this mode counts while it runs."}</div>` : null}
  </div>`;
}

// PAD-1401: with the maker's other modes - one at a time (the base), or over them as a layer: its priority, the mode
// it lives inside, whether the ones under it wait, and whether the shots are its alone while it runs.
function WithMyModes({ prog, ed }) {
  const own = prog.game_modes === "own_game";
  const layer = !!prog.layer && !own;
  const names = ed.ch.my_modes || [];
  const opts = [{ value: "alone", label: "one at a time" },
    { value: "layer", label: "over them, as a layer", disabled: own }];
  const inside = [{ value: "", label: "any of them" }, ...names.map((n) => ({ value: n, label: n }))];
  if (prog.inside && !names.includes(prog.inside)) inside.push({ value: prog.inside, label: `${prog.inside} (no mode of that name)` });
  const why = own ? "A mode that is the whole game is the one your other modes run over: set them to run over it, as layers."
    : layer ? (prog.inside ? `It starts only while ${prog.inside} runs, and ends with it.` : "It starts while your other modes run, on top of them.")
    : "";
  return html`<div class="bk-gamemodes">
    <div class="row wrap">
      <span class="lbl" ...${tip(TIP.layer)}>With my other modes, it runs</span>
      <${Select} sm value=${layer ? "layer" : "alone"} options=${opts} width=${200} title=${TIP.layer}
        onChange=${(v) => ed.edit((d) => { d.layer = v === "layer"; if (!d.layer) d.inside = ""; })} />
      ${layer ? html`
        <span class="lbl" ...${tip(TIP.layerPriority)}>at priority</span>
        <${Num} value=${prog.layer_priority ?? 10} width=${50} title=${TIP.layerPriority}
          onChange=${(v) => ed.set(["layer_priority"], Number.isInteger(v) ? Math.max(0, Math.min(255, v)) : 10)} />
        <span class="lbl" ...${tip(TIP.inside)}>inside</span>
        <${Select} sm value=${prog.inside || ""} options=${inside} width=${200} title=${TIP.inside} onChange=${(v) => ed.set(["inside"], v)} />
        <${Check} checked=${!!prog.layer_pause} label="the ones under it wait" title=${TIP.layerPause} onChange=${(v) => ed.set(["layer_pause"], v)} />
        <${Check} checked=${!!prog.layer_takes_shots} label="the shots are its alone" title=${TIP.layerShots}
          onChange=${(v) => ed.set(["layer_takes_shots"], v)} />` : null}
    </div>
    ${why ? html`<div class="small muted">${why}</div>` : null}
  </div>`;
}

// PAD-374: the mode's own clips, sounds and music: each a file in its folder and a name.
function OwnMedia({ prog, ed, s, folder }) {
  const ch = ed.ch;
  const clips = prog.clips || [];
  const sounds = prog.sounds || [];
  const beds = prog.beds || [];     // PAD-658: more music beds a Play the music block switches to
  const sep = String(folder || "").includes("/") ? "/" : "\\";
  const pathOf = (f) => (folder && f ? folder + sep + f : "");
  const pick = async (what) => {
    const got = await call("modes.blocks_pick", what, (what === "clip" ? clips : what === "bed" ? beds : sounds).map((x) => x.name));
    if (!got) return;
    ed.edit((d) => {
      if (what === "music") d.music = got.file;
      else if (what === "clip") d.clips = [...(d.clips || []), { name: got.name, file: got.file }];
      else if (what === "bed") d.beds = [...(d.beds || []), { name: got.name, file: got.file }];
      else d.sounds = [...(d.sounds || []), { name: got.name, file: got.file, priority: 4 }];
    });
  };
  const name = (kind, i, x) => html`<${Field} sm mono width=${104} value=${x.name} maxLength=${15} title=${TIP.name}
    onChange=${(t) => ed.renameMedia(kind, i, String(t).toLowerCase())} />`;
  const file = (f) => html`<span class="small dim ellip bk-file" ...${tip(pathOf(f))}>${f}</span>`;
  return html`<div class="bk-vars bk-media">
    <span class="lbl" ...${tip(TIP.own)}>Its own clips and sounds</span>
    ${clips.map((x, i) => html`<span class="bk-varbox bk-ownbox" key=${"c" + i} data-bk-at=${"clips/" + i}>
      <span class="small muted">clip</span>${name("clips", i, x)}${file(x.file)}
      ${s._showClip ? html`<${Button} size="xs" kind="ghost" icon="play" onClick=${() => s._showClip(pathOf(x.file), x.name)}>Play<//>` : null}
      <${X} title="Take this clip out (its file stays in the folder)" onClick=${() => ed.edit((d) => { d.clips.splice(i, 1); })} />
    </span>`)}
    ${sounds.map((x, i) => html`<span class="bk-varbox bk-ownbox" key=${"s" + i} data-bk-at=${"sounds/" + i}>
      <span class="small muted">sound</span>${name("sounds", i, x)}${file(x.file)}
      <${Select} sm value=${String(x.priority || 4)} options=${PRIORITIES.map(([value, label]) => ({ value, label }))} title=${TIP.priority}
        onChange=${(v) => ed.set(["sounds", i, "priority"], Number(v))} />
      <${PlayButton} path=${pathOf(x.file)} />
      <${X} title="Take this sound out (its file stays in the folder)" onClick=${() => ed.edit((d) => { d.sounds.splice(i, 1); })} />
    </span>`)}
    ${prog.music ? html`<span class="bk-varbox bk-ownbox" ...${tip(TIP.music)}>
      <span class="small muted">music</span>${file(prog.music)}<${PlayButton} path=${pathOf(prog.music)} />
      <${X} title="No music of its own (the game's plays on)" onClick=${() => ed.set(["music"], "")} />
    </span>` : null}
    ${beds.map((x, i) => html`<span class="bk-varbox bk-ownbox" key=${"b" + i} data-bk-at=${"beds/" + i} ...${tip(TIP.bed)}>
      <span class="small muted">music bed</span>${name("beds", i, x)}${file(x.file)}<${PlayButton} path=${pathOf(x.file)} />
      <${X} title="Take this music bed out (its file stays in the folder)" onClick=${() => ed.edit((d) => { d.beds.splice(i, 1); })} />
    </span>`)}
    <${Button} size="sm" kind="ghost" icon="plus" disabled=${!!ch.why_clip} title=${ch.why_clip || "Pick a video for the mode to play (it is copied into its folder)."} onClick=${() => pick("clip")}>Clip…<//>
    <${Button} size="sm" kind="ghost" icon="plus" disabled=${!!ch.why_sound} title=${ch.why_sound || "Pick a WAV for the mode to play (it is copied into its folder)."} onClick=${() => pick("sound")}>Sound…<//>
    ${prog.music ? html`<${Button} size="sm" kind="ghost" icon="plus" disabled=${!!ch.why_music || beds.length >= 6} title=${ch.why_music || TIP.bed} onClick=${() => pick("bed")}>Music bed…<//>`
      : html`<${Button} size="sm" kind="ghost" icon="plus" disabled=${!!ch.why_music} title=${ch.why_music || TIP.music} onClick=${() => pick("music")}>Music…<//>`}
  </div>`;
}

// PAD-612: the one program every view of a mode edits (David, 2026-10-18: "switch visualizations at any point"), with
// its one history and its saving. A view is a tab over it: an edit in any tab is a step here, Undo in another tab
// takes it back, and the next tab opened draws what is here.
// place: the project (or game) the mode is in, which its folded scripts are kept by
// PAD-2665: the program on screen, for the bot's window, which stands beside the editor: accepted values go in as an edit
export const openProgram = { pg: null, show: null };      // show: turns a page that only has it on some views to one that does
export function useModeProgram(c, place = "") {
  const b = c.blocks || {};
  const [prog, setProg] = useState(() => clone(b.program || {}));
  const [saving, setSaving] = useState(false);
  const timer = useRef(null);
  const slugRef = useRef(c.slug);
  const progRef = useRef(prog);
  // the steps back and forward; key + when: the last change's box, to fold typing into one step
  const hist = useRef({ past: [], future: [], key: null, when: 0 });
  // PAD-2268: the scripts folded away. By an id that follows a script through edits, moves and undo; never in the program
  const [mark, setMark] = useState({ seq: 0, keys: [] });   // PAD-2618
  const ids = useRef(new WeakMap());
  const idsOf = (p) => { if (!ids.current.has(p)) ids.current.set(p, newIds(p)); return ids.current.get(p); };
  const kept = (p) => foldIds(p, idsOf(p), foldsOf(place, c.slug));
  const [shut, setShut] = useState(() => kept(prog));
  // PAD-2522: kept as they change, and as an edit moves them. Above the effect that takes another mode's program, so
  // slugRef is still the mode these are of
  useEffect(() => keepFolds(place, slugRef.current, foldRows(prog, idsOf(prog), shut)), [shut, prog]);
  const folds = {
    isOpen: (si) => !shut.includes(idsOf(prog)[si]),
    // by the program as it is now, so a script an edit just made or moved is the one meant
    set: (si, open) => { const id = idsOf(progRef.current)[si]; if (id) setShut((was) => flipShut(was, [id], open)); },
    all: (open) => { const every = idsOf(progRef.current); setShut((was) => flipShut(was, every, open)); },
  };
  // the script that the first of a note's rows is in, opened
  const reveal = (paths) => { const p = (paths || []).find((x) => x[0] === "scripts"); if (p) folds.set(p[1], true); };
  // another mode opened (or this one duplicated, or put back by Python): take its program
  useEffect(() => {
    if (slugRef.current === c.slug) return;
    slugRef.current = c.slug;
    progRef.current = clone(b.program || {});
    hist.current = { past: [], future: [], key: null, when: 0 };
    setProg(progRef.current);
    setShut(kept(progRef.current));
  }, [c.slug]);
  // PAD-2411: the save that waits, sent at once by any other call (rpc.js) and when the editor closes
  const waiting = useRef(null);
  useEffect(() => () => { if (waiting.current) waiting.current(); }, []);

  const save = (next) => {
    clearTimeout(timer.current);
    dropUnsent(waiting.current);
    setSaving(true);
    const slug = slugRef.current;
    const send = () => {
      clearTimeout(timer.current);
      dropUnsent(send);
      waiting.current = null;
      return Promise.resolve(call(c.save_rpc || "modes.blocks_save", slug, next))   // PAD-1384
        .finally(() => { if (!waiting.current) setSaving(false); });
    };
    waiting.current = send;
    holdUnsent(send);
    timer.current = setTimeout(send, SAVE_MS);
  };
  const show = (next) => { progRef.current = next; setProg(next); save(next); };
  // key: the box changed, so a run of changes to it is one step (none = a step of its own)
  const edit = (fn, key = null) => {
    const was = progRef.current;
    const d = clone(was);
    ids.current.set(d, keepIds(d, idsOf(was), fn));
    if (JSON.stringify(d) === JSON.stringify(was)) return;      // a box giving back what it had
    const h = hist.current, now = Date.now();
    if (!(key && key === h.key && now - h.when < MERGE_MS)) {
      h.past.push(was);
      if (h.past.length > UNDO_STEPS) h.past.shift();
    }
    h.future = [];
    h.key = key;
    h.when = now;
    show(d);
  };
  const undo = (redo = false) => {
    const h = hist.current;
    const [from, to] = redo ? [h.future, h.past] : [h.past, h.future];
    if (!from.length) return;
    const was = progRef.current;
    to.push(was);
    h.key = null;
    show(from.pop());
    // PAD-2618: what it changed, in view and marked. The scripts it is in are opened; the page finds the rows (useBlockMarks)
    const paths = changedPaths(was, progRef.current);
    const opened = [...new Set(paths.filter((p) => p[0] === "scripts" && p.length > 2 && p[2] !== "hat").map((p) => p[1]))];
    opened.forEach((si) => folds.set(si, true));
    setMark((m) => ({ seq: m.seq + 1, keys: paths }));
  };
  // PAD-2671: an agent saved this mode: its blocks are taken in, as a step Undo takes back. Without this the next edit here
  // would save the old ones over them
  const outside = useNs("agentpanel").outside || {};
  const heard = useRef(outside.n);
  useEffect(() => {
    if (heard.current === outside.n) return;
    heard.current = outside.n;
    const was = progRef.current, next = b.program;
    if (outside.open !== slugRef.current || !next || JSON.stringify(next) === JSON.stringify(was)) return;
    clearTimeout(timer.current);
    dropUnsent(waiting.current);
    waiting.current = null;
    setSaving(false);
    const h = hist.current;
    h.past.push(was);
    if (h.past.length > UNDO_STEPS) h.past.shift();
    h.future = [];
    h.key = null;
    progRef.current = clone(next);
    setProg(progRef.current);
    setShut(foldIds(progRef.current, idsOf(progRef.current), foldRows(was, idsOf(was), shut)));
  }, [outside.n]);
  // ... and shown: the scripts they are in are unfolded, then the page has them
  const unfold = useRef(null);
  unfold.current = (paths) => [...new Set(paths.filter((p) => p[0] === "scripts" && p.length > 1).map((p) => p[1]))].forEach((si) => folds.set(si, true));
  useEffect(() => drawsBlocks((paths, open) => {
    if (open) unfold.current(paths);
    return [...new Set(paths.map((p) => drawnAt(p, document, p[0] === "scripts")).filter(Boolean))];
  }), []);
  const undoRef = useRef(undo);
  undoRef.current = undo;
  useEffect(() => {
    const onKey = (e) => {
      if (document.querySelector(".scrim, .menu")) return;          // a window or a menu is open
      const redo = undoKeyOf(e);
      if (redo == null) return;
      e.preventDefault();
      e.stopPropagation();
      undoRef.current(redo);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);
  const pg = { prog, edit, undo, mark, saving, folds, reveal, slug: c.slug, canUndo: hist.current.past.length > 0, canRedo: hist.current.future.length > 0 };
  const own = useRef(null);
  if (openProgram.pg === own.current) openProgram.pg = pg;
  own.current = pg;
  useEffect(() => {
    openProgram.pg = own.current;
    return () => { if (openProgram.pg === own.current) openProgram.pg = null; };
  }, []);
  return pg;
}

// PAD-2570: a mode's editor over the whole window. The section holding it takes the class bk-full, so nothing in it is
// drawn again and its scroll and folds stay. Another mode starts beside the list as usual; Escape leaves.
export function useFull(slug) {
  const [on, setOn] = useState("");
  const full = !!slug && on === slug;
  useEffect(() => {
    if (!full) return undefined;
    // before the page's own listeners: a menu closing on this same Escape is still up to be seen
    const key = (e) => {
      if (e.key !== "Escape" || e.defaultPrevented || document.querySelector(OVERLAYS + ", .menu")) return;
      if ((e.target.tagName || "") === "TEXTAREA") return;        // there Escape lets Tab leave the box (tabkey.js)
      e.preventDefault();
      e.stopImmediatePropagation();
      setOn("");
    };
    window.addEventListener("keydown", key, true);
    return () => window.removeEventListener("keydown", key, true);
  }, [full]);
  return [full, () => setOn(full ? "" : slug)];
}
export function FullButton({ full, onFull }) {
  return html`<${Button} size="sm" kind="ghost" icon=${full ? "shrink" : "expand"} title=${full ? TIP.fullOff : TIP.full}
    onClick=${onFull}>${full ? "Leave full screen" : "Full screen"}<//>`;
}

// PAD-2618: what an Undo or Redo changed, as it is on the page: the block, else the smallest thing around it that is drawn
// (the block it was in, its script's first line, its section).  On a view that doesn't draw it, nothing.
const SECTION = { vars: "Variables", timers: "Timers", menus: "Menus", hud: "Its HUD", info: "Under its name", bar: "The bar", meters: "Meters",
  clips: "Its own clips and sounds", sounds: "Its own clips and sounds", beds: "Its own clips and sounds", music: "Its own clips and sounds",
  game_modes: "The game's modes", block_modes: "The game's modes", keep_rules: "The game's modes", layer: "My other modes",
  my_blocks: "My blocks", inside: "My other modes", layer_priority: "My other modes", layer_pause: "My other modes", layer_takes_shots: "My other modes" };
export function drawnAt(path, root = document, near = false) {
  const one = (sel) => [...root.querySelectorAll(sel)].find((el) => el.getClientRects().length);
  for (let n = path.length; n > 0; n--) {
    const at = path.slice(0, n).join("/");
    const el = one(`[data-bk-path="${at}"]`) || (n > 1 && one(`[data-bk-slot="${at}"]`)) || one(`[data-bk-at="${at}"]`)
      || (n === 2 && path[0] === "scripts" && one(`[data-bk-path="${at}/hat"]`));
    if (el) return el;
  }
  if (near) return null;                 // near: only it or what it is in, no section that stands for it
  return (path[0] !== "scripts" && (one(`.bk-at-${path[0]}`) || one(`[data-bk-sec="${SECTION[path[0]] || "Settings"}"]`)))
    || one('[data-bk-sec="Settings"]');
}

// Undo, Redo and the saved line: one for the mode, above whichever view is open. PAD-2570: with `c` its script goes to a
// text file (`name` the file's), with `onFull` the editor takes the whole window.
export function ProgramBar({ pg, saved = "Saved · Try it builds it in", c = null, name = "", full = false, onFull = null }) {
  const saveText = () => Promise.resolve(call(c.script_rpc || "modes.blocks_script", pg.prog))
    .then((r) => (r && r.text != null ? call("modes.blocks_save_text", r.text, name) : null));
  useUndoMark(pg.mark, (paths) => paths.map((p) => drawnAt(p)).filter(Boolean));
  return html`<div class="bk-progbar row">
    <${Button} size="sm" kind="ghost" icon="undo" disabled=${!pg.canUndo} title=${TIP.undo} onClick=${() => pg.undo()}>Undo<//>
    <${Button} size="sm" kind="ghost" icon="redo" disabled=${!pg.canRedo} title=${TIP.redo} onClick=${() => pg.undo(true)}>Redo<//>
    ${c ? html`<${Button} size="sm" kind="ghost" icon="save" title=${TIP.saveText} onClick=${saveText}>Save as text…<//>` : null}
    ${onFull ? html`<${FullButton} full=${full} onFull=${onFull} />` : null}
    <span class="small muted">${pg.saving ? "Saving…" : saved}</span>
  </div>`;
}

const flash = (path) => setTimeout(() => showRow([path]), 50);   // once the copy is drawn

// What a view's blocks edit through: the program's paths, and the view's own pick (the stack a pressed palette
// block goes to) and drop line. Every view that shows blocks makes its own.
export function useEd(pg, ch) {
  const [picked, setTarget] = useState(null);
  const lit = useRef(null);
  const aim = lit.current || (lit.current = makeAim());               // PAD-2349: what a drag would drop on, see dropZone
  const setOver = aim.set;
  const { prog } = pg;
  const mine = (ch && ch.mine) || null;                              // PAD-2711: the blocks of the user's own this maker's modes can use
  const [mineOpen, setMineOpen] = useState({ ids: [], asked: 0 });
  // a mode carries the ones it uses, so a call that any edit puts in brings its block
  const edit = mine ? (fn, key) => pg.edit((d) => { fn(d); bring(d, mine); }, key) : pg.edit;
  // a stack that an undo (here or in another tab) took away is not picked
  const target = picked && Array.isArray(at(prog, picked)) ? picked : null;
  let opens = null;
  const ed = {
    prog, ch, slug: pg.slug, reveal: pg.reveal, vars: prog.vars || [], timers: prog.timers || [], target, aim, setOver,
    setTarget, edit, mine, mineOpen: mineOpen.ids, mineAsked: mineOpen.asked,
    askMine: (id) => setMineOpen((o) => ({ ids: [...o.ids.filter((x) => x !== id), id], asked: o.asked + 1 })),
    flipMine: (id, open) => setMineOpen((o) => ({ ...o, ids: open ? [...o.ids, id] : o.ids.filter((x) => x !== id) })),
    set: (path, v) => edit((d) => put(d, path, v), path.join("/")),
    setComment: (path, v) => edit((d) => {                           // PAD-2404: an empty one leaves no key behind
      const b = at(d, path);
      if (!b) return;
      if (v.trim()) b.comment = v; else delete b.comment;
    }, path.join("/") + "/comment"),
    remove: (stack, i) => edit((d) => { at(d, stack).splice(i, 1); }),
    // PAD-2306: a copy of the block, with all it holds, right under it; the copy flashes so it can be told from the first
    duplicate: (stack, i) => {
      edit((d) => { const l = at(d, stack); l.splice(i + 1, 0, clone(l[i])); });
      setTarget(stack);
      flash([...stack, i + 1]);
    },
    insert: (stack, i, blk) => edit((d) => { at(d, stack).splice(i, 0, blk); }),
    addScript: (hat) => edit((d) => { d.scripts = [...(d.scripts || []), { hat, do: [] }]; setTarget(["scripts", d.scripts.length - 1, "do"]); }),
    startScript: (hat, blk, taken) => {
      let n = 0;
      edit((d) => {
        if (taken) at(d, taken.stack).splice(taken.i, 1);
        n = (d.scripts || []).length;
        d.scripts = [...(d.scripts || []), { hat, do: blk ? [blk] : [] }];
        setTarget(["scripts", n, "do"]);
      });
      pg.folds.set(n, true);
      const whole = () => {                                          // all of it, not its When alone
        const el = document.querySelector(`[data-bk-path="scripts/${n}/hat"]`);
        if (el) el.closest(".bk-script").scrollIntoView({ block: "nearest", behavior: "smooth" });
      };
      setTimeout(() => { showRow([["scripts", n, "hat"]]); whole(); }, 50);   // once it is drawn
      setTimeout(whole, 800);                                        // and once checked: a note at the top pushes it down
    },
    addToTarget: (blk) => { edit((d) => {
      let path = target && at(d, target) ? target : null;
      if (!path) {
        if (!(d.scripts || []).length) d.scripts = [{ hat: { kind: "mode_start" }, do: [] }];
        path = ["scripts", d.scripts.length - 1, "do"];
        setTarget(path);
      }
      at(d, path).push(blk);
      opens = path;
    }); if (opens && opens[0] === "scripts") pg.folds.set(opens[1], true); },   // PAD-2268: a folded script shows what it got
    duplicateScript: (si) => {
      edit((d) => { d.scripts.splice(si + 1, 0, clone(d.scripts[si])); });
      setTarget(["scripts", si + 1, "do"]);
      flash(["scripts", si + 1, "hat"]);
    },
    removeScript: (si) => edit((d) => { d.scripts.splice(si, 1); setTarget(null); }),
    moveScript: (si, dir) => edit((d) => { const [x] = d.scripts.splice(si, 1); d.scripts.splice(si + dir, 0, x); setTarget(null); }),
    renameVar: (i, name) => edit((d) => {
      const old = (d.vars[i] || {}).name;
      d.vars[i].name = name;
      // every block naming the variable follows it
      const walk = (o) => {
        if (Array.isArray(o)) { o.forEach(walk); return; }
        if (!o || typeof o !== "object") return;
        if ((o.op === "set" || o.op === "change" || o.kind === "var_changed") && o.var === old) o.var = name;
        if (o.k === "var" && o.name === old) o.name = name;
        Object.values(o).forEach(walk);
      };
      walk(d.scripts);
      walk(d.hud);                                                // PAD-375: what its counters and gauge follow
      walk(d.info);                                               // PAD-547: what its info line follows
      walk(d.bar);                                                // PAD-721: what its bar fills with
      walk(d.meters);                                             // PAD-2567: what its meters are filled with
      renameIn(d, "vars", old, name, walk);                       // PAD-2711
    }, "vars/" + i + "/name"),
    renameTimer: (i, name) => edit((d) => {
      const old = (d.timers[i] || {}).name;
      d.timers[i].name = name;
      // every block naming the timer follows it
      const walk = (o) => {
        if (Array.isArray(o)) { o.forEach(walk); return; }
        if (!o || typeof o !== "object") return;
        if (o.timer === old) o.timer = name;
        Object.values(o).forEach(walk);
      };
      walk(d.scripts);
      walk(d.hud);
      walk(d.info);
      walk(d.bar);                                                // PAD-721
      renameIn(d, "timers", old, name, walk);                     // PAD-2711
    }, "timers/" + i + "/name"),
    // PAD-1404: a menu renamed: every block, hat and value naming it follows it
    renameMenu: (i, name) => edit((d) => {
      const old = (d.menus[i] || {}).name;
      d.menus[i].name = name;
      const walk = (o) => {
        if (Array.isArray(o)) { o.forEach(walk); return; }
        if (!o || typeof o !== "object") return;
        if (o.menu === old) o.menu = name;
        Object.values(o).forEach(walk);
      };
      walk(d.scripts);
      walk(d.hud);
      walk(d.info);
      walk(d.bar);
      walk(d.meters);
      renameIn(d, "menus", old, name, walk);                      // PAD-2711
    }, "menus/" + i + "/name"),
    // a clip or sound renamed: every block playing it follows it
    renameMedia: (kind, i, name) => edit((d) => {
      const old = (d[kind][i] || {}).name;
      d[kind][i].name = name;
      const op = kind === "clips" ? "clip" : kind === "beds" ? "music" : "sound";
      const key = kind === "beds" ? "bed" : op;
      const walk = (o) => {
        if (Array.isArray(o)) { o.forEach(walk); return; }
        if (!o || typeof o !== "object") return;
        if (o.op === op && o[key] === old) o[key] = name;
        Object.values(o).forEach(walk);
      };
      walk(d.scripts);
      walk((d.my_blocks || []).map((x) => x.do));                 // PAD-2711
    }, kind + "/" + i + "/name"),
    dropAt: (path, i, copy = false) => {
      const drag = dragging;
      dragging = null;
      setOver(null);
      if (!drag) return;
      if (path[0] === "scripts") pg.folds.set(path[1], true);     // PAD-2268
      if (drag.tpl && drag.tpl.op) { ed.insert(path, i, clone(drag.tpl)); setTarget(path); return; }
      if (!drag.from) return;
      if (copy) { edit((d) => { at(d, path).splice(i, 0, outOf(d, drag.from, path, clone(at(d, drag.from)[drag.i]))); }); setTarget(path); return; }   // PAD-2306
      edit((d) => {
        const src = at(d, drag.from), dst = at(d, path);             // before the splice: it moves the paths below it
        const [was] = src.splice(drag.i, 1);
        const blk = outOf(d, drag.from, path, was);                  // PAD-2711
        let j = i;
        if (samePath(drag.from, path) && drag.i < i) j -= 1;       // the stack closed up above the gap
        dst.splice(j, 0, blk);
      });
    },
  };
  return ed;
}

// The Blocks view: the palette, the mode's settings and its scripts as snapped blocks.
export function BlocksEditor({ s, c, pg }) {
  const b = c.blocks || {};
  const { prog } = pg;
  const ed = useEd(pg, { ...(b.choices || {}), mode_shows: s.mode_shows || [], show_pick: s.show_pick || {} });   // PAD-1476; PAD-1475 reopened
  const hidden = useHiddenNotes(s.project || "", c.slug);   // PAD-2304
  const [shown, away, marks] = splitNotes(hidden.list, s.project || "", c.slug, b.notes, b.marks);
  ed.marks = rowMarks(marks);   // PAD-2223
  ed.varUses = b.var_uses || [];   // PAD-2269
  useMine(ed);   // PAD-2711
  const scripts = prog.scripts || [];
  const n = (list) => (list || []).length || "";
  const settings = html`<div class="bk-settings row wrap">
        <label class="lbl" for="bk-name">Name</label>
        <${Field} id="bk-name" cls="bk-at-name" sm width=${180} value=${prog.name || ""} maxLength=${40} onChange=${(t) => ed.set(["name"], t)} />
        <span class="lbl" ...${tip(TIP.seconds)}>Runs for</span>
        <${Num} cls="bk-at-seconds" value=${prog.seconds} width=${56} title=${TIP.seconds} onChange=${(v) => ed.set(["seconds"], v)} /><span class="small muted">seconds</span>
        <${Check} cls="bk-at-ends_on_drain" checked=${prog.ends_on_drain !== false} label="ends when the ball drains" title=${TIP.drain} onChange=${(v) => ed.set(["ends_on_drain"], v)} />
        <${Check} cls="bk-at-screen" checked=${!!prog.screen} label="its own screen" title=${TIP.screen} onChange=${(v) => ed.set(["screen"], v)} />
        ${prog.screen ? html`<${Select} cls="bk-at-screen_style" sm value=${prog.screen_style || "panel"} title=${TIP.screenStyle} onChange=${(v) => ed.set(["screen_style"], v)}
          options=${[{ value: "panel", label: "as a panel" }, { value: "words", label: "as words over the video" }]} />` : null}
        ${prog.screen && prog.screen_style === "words" && ed.ch.info_line !== false ? html`<${Button} size="xs" kind="ghost" title=${TIP.wordsPlace}
          onClick=${() => call("modes.lay_out_screen", c.slug)}>Place on the screen…<//>` : null}
        <${Check} cls="bk-at-wait_multiball" checked=${!!prog.wait_multiball} label="waits out a multiball" title=${TIP.wait} onChange=${(v) => ed.set(["wait_multiball"], v)} />
        <span class="lbl" ...${tip(TIP.displayPriority)}>Display priority</span>
        <${Select} cls="bk-at-priority" sm value=${String(prog.priority || 0)} title=${TIP.displayPriority} onChange=${(v) => ed.set(["priority"], Number(v))}
          options=${[...DISPLAY_PRIORITIES, ...(DISPLAY_PRIORITIES.some(([n]) => n === (prog.priority || 0)) ? [] : [[prog.priority, String(prog.priority)]])]
            .map(([value, label]) => ({ value: String(value),
              // PAD-375: a HUD keeps a priority of its own, so its words wait under the game's displays
              label: value === 0 && (prog.hud || {}).on ? "the HUD's (180)" : label }))} />
        <${Check} cls="bk-at-hud" checked=${!!(prog.hud || {}).on} label="its HUD" title=${TIP.hud} onChange=${(v) => ed.set(["hud", "on"], v)} />
        ${ed.ch.status_bar || (prog.bar || {}).on ? html`<${Check} cls="bk-at-bar" checked=${!!(prog.bar || {}).on} label="its name in the game's bar"
          title=${ed.ch.status_bar ? TIP.bar : TIP.barOff} onChange=${(v) => ed.set(["bar", "on"], v)} />
          ${(prog.bar || {}).on ? html`<input type="color" class="bk-color" value=${(prog.bar || {}).color || "#00c040"}
            onInput=${(e) => ed.set(["bar", "color"], e.target.value)} ...${tip("The bar's color")} />
            <${Select} sm value=${(prog.bar || {}).fill === "value" ? "value" : "clock"} title=${TIP.barFill}
              onChange=${(v) => ed.edit((d) => { d.bar = barFill(d.bar, v, d.scripts); })}
              options=${[{ value: "clock", label: "its clock along it" }, { value: "value", label: "filling as shots are made" }]} />` : null}` : null}
        <${Check} cls="bk-at-info" checked=${!!(prog.info || {}).on} label="a line under its name" title=${ed.ch.info_line === false ? TIP.infoOff : TIP.info}
          onChange=${(v) => ed.set(["info", "on"], v)} />
        <${Check} cls="bk-at-meters" checked=${(prog.meters || []).length > 0} label="meters" title=${ed.ch.info_line === false ? TIP.metersOff : TIP.meters}
          onChange=${(v) => ed.edit((d) => { d.meters = v ? [{ label: "ENERGY", color: "#20b0ff", value: null, max: { k: "num", v: 100 }, numbers: false }] : []; })} />
      </div>`;
  const sections = [
    ["Settings", settings, prog.name],
    (prog.bar || {}).on && prog.bar.fill === "value" ? ["The bar", html`<${BarFill} prog=${prog} ed=${ed} />`] : null,
    (prog.info || {}).on ? ["Under its name", html`<${InfoLine} prog=${prog} ed=${ed} slug=${c.slug} />`] : null,
    (prog.meters || []).length ? ["Meters", html`<${Meters} prog=${prog} ed=${ed} />`, n(prog.meters)] : null,
    ["The game's modes", html`<${GameModes} prog=${prog} ed=${ed} />`],
    ["My other modes", html`<${WithMyModes} prog=${prog} ed=${ed} />`],
    ["Variables", html`<${Variables} prog=${prog} ed=${ed} />`, n(prog.vars)],
    ["Timers", html`<${Timers} prog=${prog} ed=${ed} />`, n(prog.timers)],
    ["Menus", html`<${Menus} prog=${prog} ed=${ed} />`, n(prog.menus)],
    (prog.hud || {}).on ? ["Its HUD", html`<${Hud} prog=${prog} ed=${ed} />`] : null,
    ["Its own clips and sounds", html`<${OwnMedia} prog=${prog} ed=${ed} s=${s} folder=${c.folder} />`,
      n([...(prog.clips || []), ...(prog.sounds || []), ...(prog.beds || []), ...(prog.music ? [prog.music] : [])])],
  ];
  const note = (t, hide) => html`<${MarkNote} key=${t} text=${t} paths=${notePaths(b.marks, t)} reveal=${pg.reveal}
    extra=${html`<${Button} size="xs" kind="ghost" title=${hide ? "Hides this note on this mode. It stays in the hidden notes line below."
      : "Puts this note back with the others"} onClick=${(e) => { e.stopPropagation(); hidden.flip(t, hide); }}>${hide ? "Hide" : "Show again"}<//>`} />`;
  return html`<div class="bk-editor">
    <${Palette} ed=${ed} />
    <${Workspace} pg=${pg} ed=${ed} sections=${sections}
        notes=${html`${shown.map((t) => note(t, true))}
          <${HiddenNotes} key=${"hidden " + c.slug} notes=${away}>${away.map((t) => note(t, false))}<//>`}>
      <${WatchStrip} pg=${pg} />
      <div class="bk-scripts">
        ${scripts.map((sc, si) => html`<${Script} key=${si} s=${sc} si=${si} n=${scripts.length} ed=${ed} fold=${pg.folds} />`)}
        <${NewScript} ed=${ed} any=${scripts.length > 0} />
      </div>
    <//>
  </div>`;
}

// The C the blocks make, to read (and the way out to C for good: PAD-611 says it is one way, beside the button).
export function BlocksCode({ c, View }) {
  const b = c.blocks || {};
  return html`<div class="stack" style="gap:10px">
    <div class="row wrap">
      <span class="small muted grow">What Try it and Write build: the Modes tab writes it again from the blocks at every change (modes/${c.slug}/${c.slug}.c).</span>
      <${Button} size="sm" icon="edit" title=${TIP.asC} onClick=${() => call("modes.blocks_to_code")}>Edit as C (one way)…<//>
    </div>
    <${Note} kind="warn">Edit as C is a one-way step: the mode becomes C for good, and C can't be turned back into blocks. To try C and keep the blocks, press Duplicate first and turn the copy into C.<//>
    ${View ? html`<${View} text=${b.c || ""} lang="c" />` : html`<pre class="bk-c-src mono">${b.c || ""}</pre>`}
  </div>`;
}

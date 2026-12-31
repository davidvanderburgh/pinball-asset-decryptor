// PAD-2195: what each block on the Blocks palette does, for its tooltip. Before, every block said the same "drag it
// into a script" line, so blocks that read alike (When the ball drains, When a ball goes into the trough) could not be
// told apart without trying them. Each entry says what the block does in a sentence or two; paletteTip() adds the
// short line on how to place it. A JJP, Pinball Brothers or Spooky game (isJjp in modes_blocks.js) reads its own
// entry where the block works differently there, else the Spike 2 one.

const HOW = {
  hat: "Press it to start a new script with it, or drag it under the scripts.",
  stmt: "Drag it into a script, or press it to add it to the script with the lit edge.",
  value: "Drag it into a round slot in a block.",
  cond: "Drag it into an If block's condition slot.",
};

// the When blocks, by kind (combo: two of them, see hatKey)
const HATS = {
  mode_start: "Runs once, the moment the mode starts.",
  mode_end: "Runs once as the mode ends, however it ends.",
  shot: "Runs each time the shot you pick is made. Choose when it counts: while the mode runs, while it is not running, or any time.",
  any_shot: "Runs each time any of the game's shots is made, whichever one it is.",
  switch: "Runs each time any switch on the playfield is hit, not only the shots: slings, pop bumpers, lanes and targets too.",
  every: "Runs over and over while the mode runs, once every so many seconds.",
  seconds_left: "Runs once, when the mode's clock gets down to this many seconds left. Good for a hurry-up callout.",
  ball_end: "Runs once when the player's ball is over: the last ball in play has drained.",
  drain: "Runs each time any ball goes into the trough, in multiball too, even one a ball save serves back.",
  ball_saved: "Runs each time a ball save gives a ball back, the game's own or a mode's.",
  drop_hit: "Runs each time a drop target is hit, once for each target. Pick any drop target, or one bank. A target a block knocks down doesn't count.",
  event: "Runs when the game does the thing you pick from its list, one of the game's own moments.",
  timer_done: "Runs the moment one of the mode's timers runs out. A Start a timer block starts it.",
  var_changed: "Runs when a variable's value changes, for example a counter that each drop target adds 1 to. Pick becomes to run it only when the count reaches a number. Its starting value at the start of the mode, ball or game doesn't count.",
  menu_pick: "Runs when the player picks an item from one of the mode's menus. The value \"the item picked from a menu\" says which.",
  video_done: "Runs when a video mode this mode played is over: won, lost, cut short or not played at all.",
  combo: "Runs when the player makes these shots one after another, each within the seconds you set. Add shots for a longer combo.",
  combo_lit: "Runs when the player makes a lit shot and then another lit shot within the seconds you set. Use it to chain lit shots.",
  challenge: "Runs when the player picks this challenge in the game's Player Challenge mode, instead of the game's own challenge. Put Start the mode in it.",
  battle: "Runs when the player picks this battle on the game's battle selection screen, instead of the game's own battle. Put Start the mode in it.",
  game_mode: "Runs when the game is about to start this one of its own modes, instead of that mode. Put Start the mode in it to play your mode in its place.",
  completed: "Runs once the player has completed a number of the game's own modes in one game. You tick which modes count. Good for a wizard mode.",
  spare_switch: "Runs when a switch you wired to a spare input on a node board closes. For mods that add a switch the game does not have.",
};
const JJP_HATS = {
  var_changed: "Runs when a variable's value changes, for example a counter that each switch adds 1 to. Pick becomes to run it only when the count reaches a number. The value it starts with when the mode starts doesn't count.",
  shot: "Runs each time the switch you pick is hit while the mode runs.",
  shot_idle: "Runs each time the switch you pick is hit while the mode is not running. Put Start the mode in it to start the mode from that switch.",
  any_shot: "Runs each time the mode scores one of its scoring shots (the ones set in its Settings).",
  switch: "Runs each time the game passes on a switch hit: its shots and the cabinet buttons. Slings, the trough and other switches the game handles itself don't count.",
  played: "Runs when the game starts or ends one of its own modes or multiballs (you pick which), whether this mode runs or not.",
  ball_end: "Runs once when the player's ball is over, after the last ball drains, whether the mode runs or not.",
  drain: "Runs each time a ball drains, in multiball too, whether the mode runs or not.",
  ball_saved: "Runs each time a ball save gives a ball back, the game's own or a mode's.",
  drop_hit: "Runs each time a drop target is hit, once for each target. Pick any drop target, or one bank. A target a block knocks down doesn't count.",
  combo: "Runs when the player hits these switches one after another, each within the seconds you set.",
  video_done: "Runs when its video mode is over. Its result values say how it went.",
  game_mode: "Runs when the game is about to start this one of its own modes, and the game's mode does not start. Put Start the mode in it to run this mode instead.",
};
const PB_HATS = { switch: "Runs each time any switch is hit while a ball is in play." };

// the blocks a script runs, by op (with a variant where one op makes two palette blocks, see stmtKey)
const STMTS = {
  start_mode: "Starts the mode. Most often put in a script that runs while the mode is not running.",
  place_pass: "Lets the game's own mode play after all: at once if this script does not start your mode, or when your mode ends if it does. Only works in a When the game starts one of its modes script.",
  light_mode: "Lights the mode at a shot for the player up: the shot's inserts shine, and making that shot starts the mode. It stays lit from ball to ball until then.",
  unlight_mode: "Puts out the light a Light the mode at block lit, so that shot no longer starts the mode. It can put out another of your modes' lights too.",
  end_mode: "Ends the mode now. When the mode took the place of one of the game's battles or modes, you can say it was won.",
  add_time: "Adds seconds to the mode's clock. A number below 0 takes time off.",
  set_time: "Sets the mode's clock to this many seconds, up or down. 0 means time is up.",
  set_time_least: "Tops the mode's clock back up to this many seconds when it has less, and leaves it alone when it has more. Use it on a good shot to keep the mode going.",
  multiball: "Starts a multiball with this many balls in play, with a ball save for the seconds you set.",
  ball_save: "Gives the player a ball save for this many seconds: a ball that drains in that time comes back. It goes on after the mode ends.",
  ball_save_stop: "Ends a mode's ball save early. Its light flashes and goes out as it does when the time runs out, and a ball is still saved until then. The game's own ball save is left alone.",
  drain_to_one: "Ends a multiball: the flippers go off until the extra balls drain, then one ball comes back to the plunger.",
  game_wizard: "Gives the player one of the game's own mini-wizard modes, with its own shots, lights, screens and award. Light it at its start shot, or start it at once.",
  hold: "Holds a magnet or other mechanism on for this many ms, then lets go. Only while the mode runs, and never while the game is using it.",
  scoop_hold: "Keeps a ball in the scoop for this many ms before the game kicks it out: the next ball only, or every ball while the mode runs.",
  let_go: "Lets go of a held mechanism now, or stops holding balls in the scoop.",
  flippers_off: "Turns the flippers off for the rest of the ball. Only in a mode that is the whole game. They come back when the mode ends.",
  flippers_on: "Turns the flippers back on after a Flippers off block.",
  disc_run: "Spins the disc in the playfield, turns on the magnet under it, or both, for a time you set. It can also run in pulses.",
  disc_stop: "Stops the disc, its magnet or both before their time is up. They also stop when the mode or the ball ends.",
  pop_power_set: "Makes the pop bumpers kick softer or harder while this mode runs. 100 is the machine's normal strength.",
  pop_power_normal: "Puts the pop bumpers back to the machine's normal strength. This also happens by itself when the mode or the ball ends.",
  sling_power_set: "Makes the slingshots kick softer or harder while this mode runs. 100 is the machine's normal strength.",
  sling_power_normal: "Puts the slingshots back to the machine's normal strength. This also happens by itself when the mode or the ball ends.",
  pulse: "Fires one of the game's own devices once, at the power the operator set for it. Only in a mode that is the whole game.",
  toy: "Moves one of the game's toys the way the game does, such as the X-Men LE Sentinel head. Only in a mode that is the whole game.",
  drop_up: "Stands drop targets back up. The targets of a bank all come up together.",   // PAD-2681
  drop_down: "Knocks drop targets down. The targets of a bank all go down together.",   // PAD-2681
  kickback_on: "Turns every kickback on. Only in a mode that is the whole game. They go back as the game had them when the mode ends.",
  kickback_off: "Turns every kickback off. Only in a mode that is the whole game. They go back as the game had them when the mode ends.",
  device_hold: "Keeps every ball that lands in this lock, scoop or eject. Only in a mode that is the whole game.",
  device_let_go: "Lets the balls held in this lock, scoop or eject go, kicked out the game's own way. Only in a mode that is the whole game.",
  shield: "Turns the shield targets to face toward or away from the player, and keeps them there while the mode runs.",
  building: "Moves Godzilla's building to one of its floors. It goes back where it was when the mode ends.",
  shake: "Shakes the cabinet's shaker motor for this long, at the strength you pick. The operator's Shaker Motor setting still applies.",
  shake_game: "Plays one of the game's own shaker shakes, such as its jackpot shake. The operator's Shaker Motor setting still applies.",
  spare_drive: "Fires a driver output you wired something to that the game never uses. For mods. Its power and time are kept to safe limits.",
  score: "Adds points to the player's score.",
  set: "Sets one of the mode's variables to a value.",
  change: "Changes one of the mode's variables by a number: adds it, takes it away, multiplies or divides by it.",
  set_hits: "Sets how many times the player has made a shot this ball, most often back to 0. The count is shared by all your modes on the card.",
  online_add: "Adds to one of the game's online co-op counts, which the campaign's server adds up for the team. Online co-op is set up on the Network tab.",
  timer_start: "Starts one of the mode's timers counting down from this many ms (1000 is one second). Its When a timer runs out script runs when it gets to 0.",
  timer_stop: "Stops a timer before it runs out, so its When a timer runs out script does not run.",
  menu_open: "Opens one of the mode's menus for the player to pick from with the flipper buttons. The mode's clock waits while it is open.",
  menu_close: "Takes the menu away with nothing picked.",
  video_play: "Plays one of the project's video modes over this mode. The ball is held and the flippers play the video game until it is over.",
  if: "Runs the blocks inside it only when its condition is true.",
  if_else: "Runs the first blocks inside it when its condition is true, and the second ones when it is not.",
  callout: "Plays one of the game's own speech callouts.",
  words: "Shows words, and a number if you add one, on the mode's own screen.",
  light_shot: "Lights a shot's inserts, or one of the game's own lights, in a color and pattern. It stays lit until a Hand back lights block or the mode's end.",
  lights_off: "Gives the lights this mode lit back to the game, or to another of your modes that had them lit before.",
  gi: "Turns the playfield's general illumination dark while the mode runs, so only the mode's own lights show, or brings it back. It comes back by itself when the mode ends.",
  show: "Runs a light show over the playfield's inserts for a few seconds: a ready-made one, or one you made on the Light shows tab.",
  game_show: "Plays one of the game's own playfield light shows, the way the game plays it.",
  fade: "Fades the whole screen to a color over the time you set, or back to clear. Edge glow colors only the edges of the screen.",
  log: "Writes a line in the log when you try the mode. Text: a line of your own, so you can see a script ran. Data: what a variable, another value or a condition is right then.",
  clip: "Plays one of the mode's own video clips: full screen, or behind the HUD once or over and over.",
  sound: "Plays one of the mode's own sounds.",
  music: "Switches to one of the mode's own music tracks while it runs. The game's music comes back when the mode ends.",
  hud_text: "Changes the line under the mode's name on its HUD (what to shoot), or its title.",
  hud_counter: "Sets one of the counters along the top of the HUD to a value.",
  hud_gauge: "Lights the HUD's gauge up to this many pips, to show how far along the mode is.",
  hud_progress: "Sets the number on this mode's badge in the game's progress panel. It shows while the mode is not running: how near it is to starting.",
  roster_progress: "Sets the count on this mode's tile on the battle selection screen, such as 2 of 5.",
  hud_award: "Shows a big line, and a smaller one under it, for a few seconds (a jackpot). It does not score: add a Score points block for that.",
};
const JJP_STMTS = {
  start_mode: "Starts the mode at the next free moment. Most often put in a script that runs while the mode is not running.",
  light_mode: "Lights a lamp at a switch for the player up. Hitting that switch starts the mode, and the lamp goes back to the game.",
  unlight_mode: "Puts out the lamp a Light the mode block lit, so hitting its switch no longer starts the mode.",
  flippers_off: "Turns the flippers off while the mode runs, as a tilt does. They come back by themselves when it ends.",
  flippers_on: "Turns the flippers back on after a Flippers off block.",
  hold_ball_on: "Holds every ball where it is: kicks and the launch wait. The mode's end lets them go.",
  hold_ball_off: "Lets the balls held by Hold every ball move again.",
  score_weapon: "Scores the points times the game's weapon multiplier (Godfather's 1x to 10x).",
  set_hits: "Sets how many times a switch has been hit since the mode started.",
  words: "Shows big words in the middle of the screen while the mode runs. Empty words take them away.",
  hud_text: "Changes the mode's line under its title on the screen, or its title.",
  hud_counter: "Sets a number with a label down the right side of the screen. Up to 3 of them.",
  jjp_title: "Changes the title on the mode's panel, with a number after it if you add one.",
  panel_on: "Shows the mode's own panel: its title, points and clock.",
  panel_off: "Hides the mode's own panel.",
  hud_gauge: "Fills the mode's gauge on the screen to this many.",
  hud_progress: "Shows a number on the mode's panel.",
  jjp_lamp: "Lights one of the game's lamps in a color, solid or flashing, until it is handed back or the mode ends.",
  jjp_lamp_fade: "Fades a lamp from the color it shows now to this one. Black fades it out.",
  jjp_lamp_off: "Gives one lamp back to the game.",
  lights_off: "Gives every lamp and light show this mode lit back to the game.",
  light_show: "Runs a pattern along a row of the game's lamps: a chase, a wave, a fill and more. A new show on the same number takes its place.",
  light_show_off: "Stops that light show number and gives its lamps back to the game.",
  jjp_sound: "Plays one of the game's own sounds or callouts.",
  game_sounds_none: "Quiets the game's own sounds while the mode runs. The mode's own sounds still play.",
  game_sounds_all: "Brings the game's own sounds back after Quiet the game's sounds.",
  music_duck: "Sets how much of the music stays when a callout plays. 0 is the game's own dip, 100 no dip.",
  jjp_coil: "Fires one of the game's coils that a mode may fire, for this many ms. 0 uses the coil's own pulse.",
  sound: "Plays one of the mode's own sound files.",
  music: "Plays one of the mode's own sound files as the music from now on, looping.",
  clip: "Plays one of the mode's own video or picture files: over the whole screen once, or behind the game's screen once or looping.",
  place_pass: "Lets the game's own mode play after all: at once if this script does not start your mode, or when your mode ends if it does. Only works in a When the game starts one of its modes script.",
};
const PB_STMTS = { clip: "Plays one of the mode's own video files over the whole screen, once or looping." };

// the round values, by k
const VALUES = {
  num: "A number you type.",
  var: "The value of one of the mode's variables.",
  hits: "How many times the player has made a shot this ball, while the mode runs or not.",
  mode_hits: "How many times a shot has been made since the mode started.",
  scored: "How many times a Score points block has paid since the mode started.",
  total: "The points the mode has scored since it started.",
  secs_left: "The seconds left on the mode's clock.",
  timer_left: "The ms a timer has left. 0 when it is not running.",
  combo_chain: "How many combos the player has made in a row. Use it to multiply a combo's score.",
  combo_steps: "How many of a combo's shots the player has made so far, in order and in time. Name the combo in its When block.",
  menu_pick: "The number of the item the player picked from a menu (1 is the first). 0 before they pick.",
  video_result: "How the last play of a video mode went: phases won, points paid, its own score and more.",
  balls: "How many balls are in play now.",
  player: "The number of the player up (1 to 4).",
  women_mult: "James Bond's Bond Women multiplier now. The game already multiplies Score points by it, so use it to show or test it.",
  op: "Works out a number from two values: add, take away, multiply or divide. It can also do AND, OR, XOR and shifts on their bits.",
  op_bits: "Checks or changes single bits, so one variable can remember many drop targets (worth 1, 2, 4, 8 and so on). In an If, targets AND 4 ≠ 0 is true once the third target is marked.",   // PAD-2267
};
const JJP_VALUES = {
  hits: "How many times a switch has been hit since the mode started.",
  scored: "How many of its scoring shots the mode has scored since it started.",
  all_played: "How many of the game modes picked under Starts once the player has played all of these game modes the player up has played.",
  weapon_mult: "The game's weapon multiplier now (1 when the game has none).",
  setting: "The value of one of the mode's own settings rows: a number, or the place of the choice (0 is the first).",
  video_result: "How its video mode went the last time: 1 if won, its own score, or the points it paid.",
};

// the conditions, by k
const CONDS = {
  cmp: "True when two values compare the way you pick: less, more, equal or not equal.",
  and: "True when both conditions in it are true.",
  or: "True when either condition in it is true, or both.",
  not: "True when the condition in it is false.",
  running: "True while the mode is running.",
  can_start: "True when a Start the mode block would start the mode now: it is not running, a game is on, and nothing is in its way.",
  lit: "True when a Light the mode at block has lit the mode for the player up, and it has not started since.",
  stock: "True while one of the game's own modes, battles or multiballs is running.",
  ball_save_on: "True while a ball that drains would be given back, by a mode's ball save or the game's own.",
  shields_away: "True when the shield targets are turned away from the player.",
  drops: "True when one drop target is up, or when it is down. You pick the target.",   // PAD-2739
  drops_bank: "True when a bank of drop targets is all down, partly down or all up. You pick the bank.",
  played: "True when the player up has played that mode or multiball of the game this game.",
  lamp_fitted: "True when that lamp is on this machine (a Collector's Edition topper is not on a Limited Edition).",
  video_playing: "True while its video mode is on the screen.",
};

const isJjpKit = (ch) => ["jjp", "pb", "spk"].includes((ch || {}).kit);
const isPbKit = (ch) => ["pb", "spk"].includes((ch || {}).kit);

export function hatKey(h, jjp) {
  if (h.kind === "combo" && !jjp && (h.shots || []).every((x) => x === "lit")) return "combo_lit";
  if (h.kind === "shot" && jjp && h.when === "idle") return "shot_idle";
  return h.kind;
}

export function stmtKey(b) {
  if (b.op === "set_time" && b.at_least) return "set_time_least";
  if (b.op === "if" && b.else) return "if_else";
  if (b.op === "disc") return b.to === "stop" ? "disc_stop" : "disc_run";
  if (b.op === "pop_power") return b.to === "normal" ? "pop_power_normal" : "pop_power_set";
  if (b.op === "sling_power") return b.to === "normal" ? "sling_power_normal" : "sling_power_set";
  if (b.op === "flippers") return b.to === "on" ? "flippers_on" : "flippers_off";
  if (b.op === "drop") return b.to === "down" ? "drop_down" : "drop_up";   // PAD-2681
  if (b.op === "kickback") return b.to === "off" ? "kickback_off" : "kickback_on";
  if (b.op === "device") return b.keep === "let_go" ? "device_let_go" : "device_hold";
  if (b.op === "hold_ball") return b.to === "off" ? "hold_ball_off" : "hold_ball_on";
  if (b.op === "panel") return b.show === "on" ? "panel_on" : "panel_off";
  if (b.op === "game_sounds") return b.which === "all" ? "game_sounds_all" : "game_sounds_none";
  return b.op;
}

// what the block does on this card's game ("" when it has no entry)
export function paletteHelp(ch, part, t) {
  const jjp = isJjpKit(ch), pb = isPbKit(ch);
  const pick = (key, base, jj, p) => (pb && p[key]) || (jj && jj[key]) || base[key] || "";
  if (part === "hat") { const k = hatKey(t, jjp); return pick(k, HATS, jjp ? JJP_HATS : null, PB_HATS); }
  if (part === "stmt") {
    const what = pick(stmtKey(t), STMTS, jjp ? JJP_STMTS : null, PB_STMTS);
    // the palette has a Move a toy block for each of the toy's moves: say which this one is
    return t.op === "toy" && t.action && what ? what + " This one is its \"" + t.action + "\" move." : what;
  }
  if (part === "value") return pick(t.k === "op" && t.op === "&" ? "op_bits" : t.k, VALUES, jjp ? JJP_VALUES : null, {});
  if (part === "cond") return pick(t.k === "drops" ? (t.target ? "drops" : "drops_bank") : t.k, CONDS, null, {});
  return "";
}

// the palette block's tooltip: what it does, then how to place it
export function paletteTip(ch, part, t) {
  const what = paletteHelp(ch, part, t);
  return what ? what + " " + HOW[part] : HOW[part];
}

export const PALETTE_HELP = { HATS, JJP_HATS, PB_HATS, STMTS, JJP_STMTS, PB_STMTS, VALUES, JJP_VALUES, CONDS, HOW };

// Modes: what every view of a blocks mode reads off its program (PAD-612): which shots and lights it lights and in
// what color, which rules name a shot, and a rule's When in words. PAD-614: and what the Rule cards, Story, Shot
// table, Timeline and Node graph tabs place where: a block in words, the state a rule works in, a shot's cell, a
// moment on the clock, who uses a variable. No imports, so a test loads it alone.

// a When with a "while": the words modes_blocks.js WHEN gives it
const WHILE = { idle: ", while it is not running", running: ", while it runs" };

// PAD-2041: a JJP, Pinball Brothers or Spooky program (modes_blocks.js isJjp): its shots are the game's switches,
// its lamps named ones, its clock and start in the mode's form
export const isJjp = (ch) => ["jjp", "pb", "spk"].includes((ch || {}).kit);

// PAD-2041: the program as the views read it: a JJP-family mode's clock, start and scoring shots are in its form, which
// the page passes as c.form ({seconds, start_words, ends_on_drain}); a Spike 2 program has them itself
const formWords = (v) => String(v || "").split(/[\s,]+/).filter(Boolean);
// PAD-2041: what the views take from the mode's Settings: how it starts and ends, and its scoring shots
export function formOf(f) {
  f = f || {};
  const start = formWords(f.start), n = +f.start_count || 1, done = +f.complete || 0;
  return { seconds: +f.seconds || 0, ends_on_drain: true,
    start_words: start.length ? [`${start.join(" or ")} is hit${n > 1 ? ` ${n} times` : ""}`] : [],
    end_words: done > 0 ? [`${done} scoring shot${done === 1 ? " is" : "s are"} made`] : [] };
}

export function withForm(prog, form) {
  if (!form) return prog;
  const out = { ...prog };
  ["seconds", "ends_on_drain", "start_words", "end_words"].forEach((k) => { if (out[k] === undefined && form[k] !== undefined) out[k] = form[k]; });
  if (form.seconds !== undefined) out.seconds = form.seconds;   // PAD-2665: an accepted program has the clock as it was then
  return out;
}

// every block of a stack, If's branches included
function eachStmt(list, fn) {
  (list || []).forEach((b) => {
    fn(b);
    if (b.op === "if") { eachStmt(b.then, fn); eachStmt(b.else, fn); }
  });
}

// every object of a script (its hat, blocks, values, conditions)
function eachPart(o, fn) {
  if (Array.isArray(o)) { o.forEach((x) => eachPart(x, fn)); return; }
  if (!o || typeof o !== "object") return;
  fn(o);
  Object.values(o).forEach((x) => eachPart(x, fn));
}

// PAD-2567: every place a program names the variable: [{how, path}], how = sets, reads or starts (a When it changes),
// path = the block it is in (the hat, or the HUD, info line, bar or meter). block_modes.py's var_counts counts the same.
export function varRefs(prog, name) {
  const want = String(name || "").toLowerCase(), out = [];
  if (!want) return out;
  const walk = (o, path, at) => {
    if (Array.isArray(o)) { o.forEach((x, i) => walk(x, [...path, i], at)); return; }
    if (!o || typeof o !== "object") return;
    const here = o.op && !o.k ? path : at;                       // a block, not a sum's own op
    const is = (n) => String(n || "").toLowerCase() === want;
    if ((o.op === "set" || o.op === "change") && !o.k && is(o.var)) out.push({ how: "sets", path: here });
    else if (o.kind === "var_changed" && is(o.var)) out.push({ how: "starts", path: here });
    else if (o.k === "var" && is(o.name)) out.push({ how: "reads", path: here });
    Object.entries(o).forEach(([k, x]) => walk(x, [...path, k], here));
  };
  (prog.scripts || []).forEach((sc, i) => {
    walk(sc.hat, ["scripts", i, "hat"], ["scripts", i, "hat"]);
    walk(sc.do, ["scripts", i, "do"], ["scripts", i, "hat"]);
  });
  ["hud", "info", "bar", "meters"].forEach((k) => walk(prog[k], [k], [k]));
  (prog.my_blocks || []).forEach((d, i) => walk(d.do, ["my_blocks", i, "do"], ["my_blocks", i]));   // PAD-2711
  return out;
}

const insertNames = (b) => String(b.insert || "").split(",").map((n) => n.trim()).filter(Boolean);

// What the mode lights: {shots: {name: {color, pattern}}, lamps: {...}}, the first block's color for each
export function lights(prog) {
  const shots = {}, lamps = {};
  const note = (map, name, color, pattern) => { if (name && name !== "*" && !map[name]) map[name] = { color, pattern }; };
  (prog.scripts || []).forEach((sc) => eachStmt(sc.do, (b) => {
    if (b.op === "light_shot") {
      const color = b.pattern === "off" ? "" : (b.color || "#ffd000");
      if (b.insert) note(lamps, b.insert, color, b.pattern); else note(shots, b.shot, color, b.pattern);
    } else if (b.op === "light_mode") {
      const pattern = b.pattern || (b.blink === undefined ? undefined : +b.blink ? "blink" : "solid");   // PAD-2041: JJP's blink
      note(shots, b.shot, b.color || "#ffd000", pattern);
      if (b.lamp) note(lamps, b.lamp, b.color || "#ffd000", pattern);
      insertNames(b).forEach((n) => note(lamps, n, b.color || "#ffd000", b.pattern));
      if (b.solid) note(lamps, b.solid, b.solid_color || "#ffffff", "solid");
    } else if (b.op === "jjp_lamp") note(lamps, b.lamp, b.color || "#ffd000", +b.blink ? "blink" : "solid");   // PAD-2041
    else if (b.op === "jjp_lamp_fade") note(lamps, b.lamp, String(b.color || "").toLowerCase() === "#000000" ? "" : b.color, "solid");
  }));
  return { shots, lamps };
}

// Does script `sc` name the shot (or, with lamp, the light) anywhere: its hat, a block, a value
export function names(sc, name, lamp = false) {
  let hit = false;
  eachPart(sc, (o) => {
    if (lamp) { if ((o.op && insertNames(o).includes(name)) || o.solid === name || (o.op && o.lamp === name)) hit = true; }
    else if (o.shot === name || (Array.isArray(o.shots) && o.shots.flat().includes(name))) hit = true;   // PAD-708: a combo's
  });
  return hit;
}

export function usedShots(prog) {
  const out = new Set();
  eachPart(prog.scripts || [], (o) => {
    if (typeof o.shot === "string" && o.shot && o.shot !== "*") out.add(o.shot);
    if (Array.isArray(o.shots)) o.shots.flat().forEach((x) => { if (typeof x === "string" && x && x !== "*" && x !== "lit") out.add(x); });   // PAD-708
  });
  return out;
}

// PAD-2789: the drop targets a When a drop target is hit waits for, in words
export function dropHitName(ch, what) {
  if (!what || what === "*") return "any drop target";
  const label = (((ch || {}).drops || []).find((m) => m.name === what) || {}).label || `${String(what).replaceAll("_", " ")} drop targets`;
  return /targets$/.test(label) ? `any of the ${label}` : `the ${label}`;
}

export function hatWords(h = {}, ch = {}) {
  const when = WHILE[h.when] || "";
  if (isJjp(ch)) {                                    // PAD-2041: the Blocks tab's words for a JJP-family When
    switch (h.kind) {
      case "shot": return `When ${h.shot || "a switch"} is hit${when}`;
      case "any_shot": return "When a scoring shot is made";
      case "switch": return `When any switch is hit${when}`;
      case "ball_end": return "When the ball ends";
      case "drain": return "When a ball drains";
      case "ball_saved": return "When a ball is saved";
      case "drop_hit": return `When ${dropHitName(ch, h.what)} is hit${when}`;   // PAD-2789
      case "video_done": return "When its video mode is over";
      case "played": return `When the game ${h.when === "ended" ? "ends" : "starts"} ${h.mode || "one of its modes"}`;
      case "game_mode": return `When the game starts ${h.mode || "one of its modes"}, in its place`;
      default: break;
    }
  }
  switch (h.kind) {
    case "mode_start": return "When the mode starts";
    case "mode_end": return "When the mode ends";
    case "ball_end": return "When the ball drains";
    case "drain": return `When a ball goes into the trough${when}`;
    case "ball_saved": return `When a ball is saved${when}`;                  // PAD-2743
    case "drop_hit": return `When ${dropHitName(ch, h.what)} is hit${when}`;   // PAD-2789
    case "shot": return `When ${h.shot || "a shot"} is made${when}`;
    case "any_shot": return `When any shot is made${when}`;
    case "switch": return `When any playfield switch is hit${when}`;
    case "var_changed": return `When ${h.var || "a variable"} ${h.test === "any" ? "changes" : "becomes " + h.value}${when}`;   // PAD-2234
    case "spare_switch": return `When the spare switch on board ${h.node} input ${h.input} closes${when}`;   // PAD-826
    case "every": return `Every ${h.seconds} seconds while it runs`;
    case "seconds_left": return `When ${h.seconds} seconds are left`;
    case "event": return `When ${eventLabel(h.event, ch)}${when}`;
    case "timer_done": return `When timer ${h.timer} runs out`;
    case "menu_pick": return `When the player picks from ${h.menu || "a menu"}`;
    case "video_done": return `When the video mode ${h.video || "?"} is over`;   // PAD-1668
    case "combo": return `When ${comboWords(h)}${when}`;      // PAD-708
    case "battle": return h.more   // PAD-707: a new monster on the screen, in that battle's place
      ? `When the player picks it on the battle selection screen, a new monster in ${h.name || `battle ${h.slot}`}'s place`
      : `When the player picks ${h.name || (h.slot == null ? "a battle" : `battle ${h.slot}`)} on the battle selection screen`;   // PAD-706
    case "challenge": return `When the player picks the challenge ${h.challenge || "?"}${h.launch === "player" ? ", the player launching its ball" : /^\d+$/.test(h.launch || "") ? `, its ball launched ${h.launch} s after it starts` : ""}`;   // PAD-615, PAD-643
    default: return h.kind || "";
  }
}

// PAD-708: a combo's shots and window in words: block_modes.combo_words
const COMBO_STEP = { lit: "a lit shot", "*": "any shot" };
export function comboWords(h = {}) {
  const steps = (Array.isArray(h.shots) ? h.shots : []).map((x) => (Array.isArray(x) ? x.join(" or ") : COMBO_STEP[x] || x) || "?");
  return `${steps.join(", then ") || "?"}${steps.length > 2 ? ", each" : ""} within ${h.seconds ?? "?"} s${h.name ? ` (${h.name})` : ""}`;
}

const eventLabel = (name, ch = {}) => ((ch.events || []).find((x) => x.name === name) || {}).label || name;

export function countBlocks(sc) {
  let n = 0;
  eachStmt(sc.do, () => { n += 1; });
  return n;
}

// ------------------------------------------------------------------ a block in words (PAD-614)
// PAD-2743: a Ball save block in words, as core/ball_save.py's words() says them (a test keeps the two the same)
export function ballSaveWords(b) {
  const head = `Ball save for ${b.seconds} s`;
  const s = (ms) => `${ms / 1000} s`;
  const parts = [];
  if (b.insert === "none") parts.push("no light");
  else if ("insert" in b || "flash_ms" in b) parts.push((b.insert ? `light ${b.insert}` : "light on") + (b.flash_ms ? `, flashing for the last ${s(b.flash_ms)}` : ""));
  if (b.grace_ms) parts.push(`${s(b.grace_ms)} of grace`);
  if (b.launch) parts.push(b.launch === "manual" ? "the player launches it" : "a saved ball is launched");
  if (b.max_saves) parts.push(`at most ${b.max_saves} ball${b.max_saves === 1 ? "" : "s"}`);
  if (b.again === "keep") parts.push("a running one keeps its time");
  return parts.length ? `${head}: ${parts.join("; ")}` : head;
}
// The block's family, as the Blocks tab colors it: modes_blocks.js STMT_CLASS (a test keeps the two the same)
export const FAMILY = { start_mode: "mode", place_pass: "mode", light_mode: "mode", unlight_mode: "mode", set_hits: "var", online_add: "var", end_mode: "mode",
  add_time: "mode", set_time: "mode", multiball: "mode", ball_save: "mode", ball_save_stop: "mode", drain_to_one: "mode", game_wizard: "mode", score: "score", set: "var", change: "var",
  if: "flow", callout: "show", words: "show", light_shot: "show", lights_off: "show", gi: "show", show: "show", game_show: "show",
  log: "show", clip: "own", sound: "own", music: "own", timer_start: "timer", timer_stop: "timer", hud_text: "hud", hud_counter: "hud",
  hud_gauge: "hud", fade: "show", hud_award: "hud", hud_progress: "hud", roster_progress: "hud", hold: "mech", scoop_hold: "mech", let_go: "mech", shield: "mech", building: "mech",
  shake: "mech", shake_game: "mech", spare_drive: "mech", drop: "mech", flippers: "mech", pop_power: "mech", sling_power: "mech", disc: "mech", pulse: "mech", device: "mech", kickback: "mech", toy: "mech",
  menu_open: "show", menu_close: "show", video_play: "mode",
  jjp_sound: "show", jjp_lamp: "show", jjp_lamp_off: "show", jjp_coil: "mech", jjp_title: "show",
  jjp_lamp_fade: "show", light_show: "show", light_show_off: "show", hold_ball: "mech", score_weapon: "score", panel: "hud",
  game_sounds: "show", music_duck: "show", my: "my" };
const COLOR_NAMES = { "#ffd000": "yellow", "#00a0ff": "blue", "#ff0000": "red", "#00c040": "green", "#ffffff": "white",
  "#ff7800": "orange", "#a040ff": "purple", "#00ff00": "green", "#00ff40": "green", "#000000": "black" };
const PATTERN_WORDS = { solid: "solid", blink: "blinking", pulse: "pulsing", chase: "chasing",
  hurry: "blinking faster as time runs out", off: "dark" };
const SYM = { "&": "AND", "|": "OR", "^": "XOR", "&~": "AND NOT", "<<": "shift left", ">>": "shift right", "*": "×", "/": "÷", "-": "−", "+": "+", ">=": "≥", "<=": "≤", "!=": "≠", "=": "=", "<": "<", ">": ">" };
const big = (v) => (Number.isInteger(v) && Math.abs(v) >= 10000 ? v.toLocaleString("en-US") : String(v));
// PAD-2740: a grey is a light's brightness: "white at 50 %"
const GREY = /^#([0-9a-f]{2})\1\1$/i;
const colorWord = (c) => COLOR_NAMES[String(c || "").toLowerCase()] || (GREY.test(c) ? `white at ${Math.max(1, Math.round(parseInt(c.slice(1, 3), 16) / 2.55))} %` : String(c || ""));
const msWords = (v) => (v && v.k === "num" && Number.isInteger(v.v) ? (v.v >= 1000 ? `${v.v / 1000} s` : `${v.v} ms`) : `${valWords(v)} ms`);
const quote = (t) => `“${t || ""}”`;

// A value in words
export function valWords(e) {
  if (e == null) return "?";
  if (typeof e !== "object") return String(e);
  switch (e.k) {
    case "num": return big(e.v);
    case "var": return String(e.name || "?");
    case "input": return "an input";                                       // PAD-2711
    case "hits": return `hits of ${e.shot || "?"}`;
    case "mode_hits": return `hits of ${e.shot || "?"} since it started`;     // PAD-721
    case "scored": return "times it has scored";
    case "total": return "points so far";
    case "secs_left": return "seconds left";
    case "balls": return "balls in play";
    case "player": return "the player up";
    case "women_mult": return "the Bond Women multiplier";                // PAD-889
    case "timer_left": return `ms left on ${e.timer || "?"}`;
    case "menu_pick": return `the item picked from ${e.menu || "?"}`;
    case "video_result": if (!e.video) return ({ won: "whether its video mode was won", score: "its video mode's score", paid: "what its video mode paid" })[e.what || "won"] || `its video mode's ${e.what}`;
      return `${(e.what || "phases_won").replace(/_/g, " ")}${e.what === "phase_won" ? " " + (e.phase || 1) : ""} of the video mode ${e.video || "?"}`;   // PAD-1668
    case "combo_chain": return "combos in a row";                         // PAD-708
    case "combo_steps": return `shots made of ${e.combo || "?"}`;
    case "all_played": return "the modes the player has played";             // PAD-2041: JJP's
    case "weapon_mult": return "the weapon multiplier";
    case "setting": return `the setting ${e.key || "?"}`;
    case "op": return `(${valWords(e.a)} ${SYM[e.op] || e.op} ${valWords(e.b)})`;
    default: return condWords(e);
  }
}

// PAD-2267: a check of bits, (targets AND 4) ≠ 0, reads "is true", and = 0 "is false"; null for any other compare
export const onBits = (e) => !!e && e.k === "op" && ["&", "|", "^", "&~"].includes(e.op);
export function bitTruth(e) {
  if (!onBits(e.a) || !e.b || e.b.k !== "num" || e.b.v !== 0) return null;
  return e.op === "!=" ? "true" : e.op === "=" ? "false" : null;
}

// PAD-2267: a compare of bits with v picked. "Is true" hides its 0, so = or ≠ picked from it starts at the bits checked
export function pickTruth(e, v) {
  if (v === "true" || v === "false") return { ...e, op: v === "true" ? "!=" : "=", b: { k: "num", v: 0 } };
  return { ...e, op: v, b: bitTruth(e) && (v === "=" || v === "!=") ? structuredClone(e.a.b) : e.b };
}

// A condition in words
export function condWords(e) {
  if (e == null) return "?";
  switch (e.k) {
    case "cmp": return bitTruth(e) ? `${valWords(e.a)} is ${bitTruth(e)}` : `${valWords(e.a)} ${SYM[e.op] || e.op} ${valWords(e.b)}`;
    case "and": return `${condWords(e.a)} and ${condWords(e.b)}`;
    case "or": return `${condWords(e.a)} or ${condWords(e.b)}`;
    case "not": return `not (${condWords(e.a)})`;
    case "running": return "the mode is running";
    case "stock": return "a game mode of its own runs";
    case "can_start": return "the mode could start now";
    case "lit": return "the mode is lit";
    case "ball_save_on": return "ball save is on";                            // PAD-2743
    case "shields_away": return "the shield targets face away";
    case "drops": {                                                              // PAD-2739
      const bank = `${!e.what || e.what === "*" ? "" : `${String(e.what).replace(/_/g, " ")} `}drop targets`;
      return e.target ? `${bank}: target ${e.target} is ${e.state || "down"}` : `${bank} are ${{ down: "all down", some: "partly down", up: "all up" }[e.state] || "all down"}`;
    }
    case "played": return `the player has played ${e.mode || "?"}`;           // PAD-2041: JJP's
    case "lamp_fitted": return `${e.lamp || "?"} is on this machine`;
    case "video_playing": return "its video mode is playing";
    default: return typeof e === "object" && e.k ? valWords(e) : "?";
  }
}

const blinkWords = (n) => (+n ? (+n >= 8 ? "flashing fast" : `flashing ${n === 1 || n === "1" ? "once" : n === 2 || n === "2" ? "twice" : n + " times"} a second`) : "solid");
const lightName = (b) => b.insert || (b.shot === "*" ? "every shot" : b.shot) || "?";

// One block (not an If) in words, for the views that list blocks instead of drawing them
export function stmtWords(b, ch = {}) {
  if (!b || typeof b !== "object") return "?";
  const withValue = (t, v) => (v ? `${t} and ${valWords(v)}` : t);
  switch (b.op) {
    case "start_mode": return "Start the mode";
    case "my": {                                                                  // PAD-2711
      const def = ((ch.mine || {}).blocks || []).find((d) => d.id === b.block);
      const ins = def ? (def.inputs || []).map((i) => (i.kind === "num" ? valWords(b["in" + i.n] || i.value) : b["in" + i.n] || i.value)).filter(Boolean) : [];
      return (def ? def.name : "One of your blocks") + (ins.length ? ` (${ins.join(", ")})` : "");
    }
    case "end_mode": return b.won ? "End the mode, the battle won" : "End the mode";   // PAD-706
    case "place_pass": return "Let the game's mode run";   // PAD-2005
    case "light_mode": return b.lamp !== undefined   // PAD-2041: JJP's lights a lamp of its own choosing
      ? `Light the mode at ${b.shot || "?"} with ${b.lamp || "?"} (${colorWord(b.color)}, ${blinkWords(b.blink)})`
      : `Light the mode at ${b.shot || "?"} (${colorWord(b.color)}, ${PATTERN_WORDS[b.pattern] || b.pattern || ""})`;
    case "unlight_mode": return `Put out the light of ${((ch.modes || []).find((m) => m.slug === b.mode) || {}).name || b.mode || "this mode"}`;
    case "add_time": return `Add ${valWords(b.seconds)} seconds`;
    case "set_time": return b.at_least ? `Keep at least ${valWords(b.seconds)} seconds on the clock`   // PAD-658
      : `Set the clock to ${valWords(b.seconds)} seconds`;
    case "multiball": return `Multiball of ${b.balls && typeof b.balls === "object" ? valWords(b.balls) : b.balls} balls, ball save ${b.save || 0} s`;
    case "ball_save": return ballSaveWords(b);
    case "ball_save_stop": return "Stop the ball save";
    case "drain_to_one": return "Take the extra balls away: the flippers off until they drain, one ball back to the plunger";
    case "toy": return `Move the ${b.what || "toy"} ${b.action || ""}`.trim();   // PAD-1406
    case "drop": return `${b.to === "down" ? "Knock down" : "Reset"} the ${!b.what || b.what === "*" || b.what === "drop_target" ? "" : `${String(b.what).replace(/_/g, " ")} `}drop targets`;   // PAD-2681
    case "kickback": return b.to === "off" ? "Kickbacks off" : "Kickbacks on";   // PAD-1406
    case "device": return b.keep === "let_go" ? `The ${b.what || "device"} lets its balls go` : `The ${b.what || "device"} keeps every ball that lands`;   // PAD-1406
    case "pulse": return `Fire the ${b.what || "device"} once (the game's own)`;   // PAD-1406
    case "disc": {   // PAD-2742
      if (b.to === "stop") return b.what === "disc" ? "Stop the disc" : b.what === "magnet" ? "Turn off the disc's magnet" : "Stop the disc and its magnet";
      const w = b.what === "disc" ? "Spin the disc" : b.what === "magnet" ? "Turn on the disc's magnet" : "Spin the disc with its magnet on";
      const way = b.what === "magnet" || !b.dir ? "" : b.dir === "cw" ? " clockwise" : " counterclockwise";
      return `${w}${way} for ${msWords(b.ms)}${b.pulse === "pulses" ? `, in pulses of ${msWords(b.on)} on, ${msWords(b.off)} off` : ""}`;
    }
    case "pop_power": case "sling_power": { const w = !b.which || b.which === "all" ? (b.op === "sling_power" ? "all slingshots" : "all pop bumpers") : b.which; return b.to === "normal" ? `Set ${w} back to normal` : `Set ${w} to ${valWords(b.percent)}% power`; }   // PAD-2682
    case "flippers": return b.to === "on" ? "Flippers back on" : "Flippers off for the rest of the ball";   // PAD-1406
    case "game_wizard": return `${b.how === "start" ? "Start" : "Light"} the game's ${b.name || "mini-wizard"}`;
    case "hold": return `Hold the ${b.what || "magnet"} for ${msWords(b.ms)}${b.clock === "wait" ? ", its clock waiting until it lets go" : ""}`;
    case "scoop_hold": return `Hold ${b.which === "every" ? "every ball" : "the next ball"} in the scoop for ${msWords(b.ms)}`;
    case "let_go": return `Let go of ${b.what === "*" ? "everything it holds" : b.what || "?"}`;
    case "shield": return `Turn the shield targets ${({ toward: "toward the player", away: "away", leave: "where they are" })[b.where] || b.where || "?"}`;
    case "building": return `Move the building to ${String(b.floor) === "0" ? "where the game keeps it" : "floor " + b.floor}`;
    case "shake": return `Shake the cabinet (${b.strength || "hard"}) for ${msWords(b.ms)}`;
    case "shake_game": return `Shake the cabinet with ${b.shake || "?"}`;
    case "spare_drive": return `Drive spare output ${b.node}:${b.output} at ${b.power} for ${b.ms} ms${+b.hold_power ? `, then ${b.hold_power} for ${b.hold_ms} ms` : ""}`;   // PAD-826
    case "score": return `Score ${valWords(b.points)} points`;
    case "set": return `Set ${b.var || "?"} to ${valWords(b.value)}`;
    case "change": return `Change ${b.var || "?"} ${({ sub: "minus", mul: "multiply by", div: "divide by", and: "AND", or: "OR", xor: "XOR", clear: "AND NOT", shl: "shift left", shr: "shift right" })[b.how] || "plus"} ${valWords(b.by)}`;   // PAD-2235
    case "online_add": return `Add ${valWords(b.by)} to the online count ${b.count || "?"}`;   // PAD-1479
    case "set_hits": return `Set the hits of ${b.shot || "?"} to ${valWords(b.value)}`;
    case "timer_start": return `Start timer ${b.timer || "?"} at ${msWords(b.ms)}`;
    case "menu_open": return `Open the menu ${b.menu || "?"}`;
    case "video_play": return `Play the video mode ${b.video || "?"}${b.multiplier && !(b.multiplier.k === "num" && Number(b.multiplier.v) === 1) ? " with a multiplier of " + valWords(b.multiplier) : ""}`;   // PAD-1668
    case "menu_close": return `Close the menu ${b.menu || "?"}`;
    case "timer_stop": return `Stop timer ${b.timer || "?"}`;
    case "callout": {
      const c = (ch.callouts || []).find((x) => (x.role || String(x.id)) === (b.role || String(b.id)));
      return `Say ${quote(c ? c.label : b.role || b.id)}`;
    }
    case "words": return withValue(`Show ${quote(b.text)}`, b.value);
    case "light_shot": return b.pattern === "off" ? `Hold ${lightName(b)} dark`
      : `Light ${lightName(b)} ${colorWord(b.color)}, ${PATTERN_WORDS[b.pattern] || b.pattern || ""}`;
    case "gi": return b.gi === "game" ? "Turn the GI back to the game's" : "Turn the GI dark until the mode ends";   // PAD-767
    case "lights_off": return b.insert || b.shot ? `Hand back the lights of ${lightName(b)}` : "Hand back every lamp it lit";
    case "show": {
      if (b.show === "own") return `Run its own light show (${(b.steps || []).length} steps)`;
      if (b.show === "mine") return `Run the mode's light show ${quote(b.name || "?")}`;     // PAD-646
      const s = ((ch.light || {}).shows || []).find((x) => x.key === b.show);
      return `Run the light show ${quote(s ? s.label : b.show)}`;
    }
    case "game_show": return `Play the game's light show ${/^#\d+$/.test(b.name || "") ? b.name.slice(1) : b.name || "?"}`;
    case "log": return b.what === "data" ? `Write ${valWords(b.value)}${b.text ? ` named ${quote(b.text)}` : ""} in the log`
      : `Write ${quote(b.text)} in the log`;
    case "clip": return `Play the clip ${b.clip || "?"}`;
    case "sound": return `Play the sound ${b.sound || "?"}`;
    case "music": return b.bed ? `Play the music bed ${b.bed}` : "Play its own music";     // PAD-658
    case "hud_text": return withValue(`HUD ${b.which === "title" ? "title" : "line"}: ${quote(b.text)}`, b.value);
    case "hud_counter": return `HUD counter ${b.counter} to ${valWords(b.value)}`;
    case "hud_gauge": return `Fill the HUD's gauge to ${valWords(b.value)} pips`;
    case "fade": return `Fade the screen to ${b.color || "#000000"}${b.style === "glow" ? " at its edges" : ""}: ${valWords(b.to)}% over ${valWords(b.ms)} ms`;
    case "hud_progress": return `Show ${valWords(b.value)} on the progress panel`;
    case "roster_progress": return `Show ${valWords(b.done)} of ${valWords(b.of)} on its selection screen tile`;
    case "hud_award": return withValue(`Award ${quote(b.text)}`, b.value);
    case "if": return `If ${condWords(b.cond)}`;
    // PAD-2041: the JJP family's own blocks
    case "jjp_sound": return `Play the game's sound ${b.sound || "?"}`;
    case "jjp_lamp": return `Light ${b.lamp || "?"} ${colorWord(b.color)}, ${blinkWords(b.blink)}`;
    case "jjp_lamp_off": return `Give ${b.lamp || "?"} back to the game`;
    case "jjp_lamp_fade": return `Fade ${b.lamp || "?"} to ${colorWord(b.color)} over ${b.ms ?? "?"} ms`;
    case "jjp_title": return withValue(`Title the panel ${quote(b.text)}`, b.value);
    case "jjp_coil": return `Fire ${b.coil || "?"}${+b.ms ? ` for ${b.ms} ms` : ""}`;
    case "light_show": return `Run a ${b.fx || "chase"} show along ${b.lamps || "a lamp row"} (show ${b.strip ?? 0})`;
    case "light_show_off": return `Stop light show ${b.strip ?? 0}`;
    case "hold_ball": return b.to === "off" ? "Let the held balls go" : "Hold every ball";
    case "score_weapon": return `Score ${valWords(b.points)} points times the weapon`;
    case "panel": return b.show === "on" ? "Show its panel" : "Hide its panel";
    case "game_sounds": return b.which === "all" ? "Give the game its sounds back" : "Quiet the game's own sounds";
    case "music_duck": return `Keep ${b.keep ?? "?"}% of the music under callouts`;
    default: return `(${b.op})`;
  }
}

// A rule's blocks as lines in words: {depth, fam, words}, an If as its condition, "Otherwise", and its branches
export function ruleLines(stack, ch = {}, depth = 0) {
  const out = [];
  (stack || []).forEach((b) => {
    if (b && b.op === "if") {
      out.push({ depth, fam: "flow", words: stmtWords(b, ch) });
      out.push(...ruleLines(b.then, ch, depth + 1));
      if (Array.isArray(b.else)) {
        out.push({ depth, fam: "flow", words: "Otherwise" });
        out.push(...ruleLines(b.else, ch, depth + 1));
      }
    } else out.push({ depth, fam: FAMILY[(b || {}).op] || "show", words: stmtWords(b, ch) });
  });
  return out;
}

// ------------------------------------------------------------------ Story: the mode's life (PAD-614)
// A shot, any-shot or game-event rule has a "when" (not running / runs / any time): the Story moves it between boxes
export const MOVABLE = new Set(["shot", "any_shot", "switch", "event", "drain", "ball_saved", "drop_hit", "combo", "var_changed"]);   // PAD-2234   // PAD-708: a combo too

// Where each rule sits: waiting / running / any (a movable rule's when), start / end (on the arrows), drain (the
// ball drains), and the clock's rules inside running
export function storyOf(prog) {
  const out = { waiting: [], running: [], any: [], start: [], end: [], drain: [] };
  (prog.scripts || []).forEach((sc, si) => {
    const h = sc.hat || {};
    if (MOVABLE.has(h.kind)) out[h.when === "idle" ? "waiting" : h.when === "running" ? "running" : "any"].push(si);
    else if (h.kind === "mode_start") out.start.push(si);
    else if (h.kind === "mode_end") out.end.push(si);
    else if (h.kind === "ball_end") out.drain.push(si);
    else if (h.kind === "challenge" || h.kind === "battle") out.waiting.push(si);   // PAD-615, PAD-706: the pick comes before the mode starts
    else if (h.kind === "menu_pick") out.any.push(si);   // PAD-1404: a menu's pick, running or not
    else if (h.kind === "played") out.any.push(si);      // PAD-2041: JJP's: the game's own modes, running or not
    else if (h.kind === "game_mode") out.waiting.push(si);   // PAD-2041: PB's: the game's mode starts it in its place
    else if (h.kind === "video_done") out.running.push(si);   // PAD-1668: a video mode it played is over
    else out.running.push(si);                       // every, seconds left, a timer: they work while it runs
  });
  return out;
}

// The "when" a movable rule takes in a box
export const BOX_WHEN = { waiting: "idle", running: "running", any: "any" };

// What starts the mode and what ends it, in words, each with the rule it comes from (si; -1: the mode's settings)
export function storyArrows(prog, ch = {}) {
  const ins = [], outs = [];
  const find = (list, op, path = []) => {
    const hits = [];
    (list || []).forEach((b) => {
      if (!b) return;
      if (b.op === op) hits.push(path);
      if (b.op === "if") {
        hits.push(...find(b.then, op, [...path, condWords(b.cond)]));
        hits.push(...find(b.else, op, [...path, `not (${condWords(b.cond)})`]));
      }
    });
    return hits;
  };
  (prog.scripts || []).forEach((sc, si) => {
    const h = hatWords(sc.hat, ch);
    find(sc.do, "start_mode").forEach((conds) => ins.push({ si, words: conds.length ? `${h}, if ${conds.join(" and ")}` : h }));
    find(sc.do, "end_mode").forEach((conds) => outs.push({ si, words: conds.length ? `${h}, if ${conds.join(" and ")}` : h }));
  });
  (prog.start_words || []).forEach((w) => ins.unshift({ si: -1, words: w }));   // PAD-2041: a JJP-family form's start
  if (prog.seconds) outs.unshift({ si: -1, words: `The clock runs out (${prog.seconds} seconds)` });
  (prog.end_words || []).forEach((w) => outs.push({ si: -1, words: w }));       // PAD-2041: its form's own end
  if (prog.ends_on_drain !== false) outs.push({ si: -1, words: "The ball drains" });
  return { ins, outs };
}

// ------------------------------------------------------------------ Shot table (PAD-614)
// One row per shot (and "any shot", and each game event the mode uses): which rules fire there, by when
export const ANY_SHOT = "*any";
export function shotGrid(prog, shots = [], ch = {}) {
  const rows = [...shots.map((n) => ({ key: n, kind: "shot", label: n })), { key: ANY_SHOT, kind: "any_shot", label: "Any shot" }];
  const events = [];
  (prog.scripts || []).forEach((sc) => {
    const h = sc.hat || {};
    if (h.kind === "event" && !events.includes(h.event)) events.push(h.event);
    if (h.kind === "shot" && !shots.includes(h.shot)) rows.push({ key: h.shot, kind: "shot", label: h.shot, missing: true });
  });
  events.forEach((e) => rows.push({ key: "event:" + e, kind: "event", event: e, label: eventLabel(e, ch) }));
  rows.forEach((r) => { r.cells = { idle: [], running: [], any: [] }; });
  const by = Object.fromEntries(rows.map((r) => [r.key, r]));
  const others = [];
  (prog.scripts || []).forEach((sc, si) => {
    const h = sc.hat || {};
    const key = h.kind === "shot" ? h.shot : h.kind === "any_shot" ? ANY_SHOT : h.kind === "event" ? "event:" + h.event : null;
    if (key == null || !by[key]) { others.push(si); return; }
    by[key].cells[h.when === "idle" || h.when === "running" ? h.when : "any"].push(si);
  });
  rows.forEach((r) => { r.used = Object.values(r.cells).some((l) => l.length); });
  return { rows, others };
}

// The hat a new rule in a cell starts with
export function cellHat(row, when) {
  if (row.kind === "any_shot") return { kind: "any_shot", when };
  if (row.kind === "event") return { kind: "event", event: row.event, when };
  return { kind: "shot", shot: row.key, when };
}

// ------------------------------------------------------------------ Timeline (PAD-614)
export const LANES = [["clock", "Mode and clock"], ["lights", "Lights"], ["shows", "Light shows"], ["sound", "Sound"],
  ["screen", "Screen and HUD"], ["score", "Score and variables"], ["other", "Mechanisms and the rest"]];
const LANE_OF = { start_mode: "clock", end_mode: "clock", place_pass: "clock", add_time: "clock", set_time: "clock", timer_start: "clock",
  timer_stop: "clock", multiball: "clock", ball_save: "clock", ball_save_stop: "clock", drain_to_one: "clock", game_wizard: "clock", light_mode: "lights", unlight_mode: "lights",
  light_shot: "lights", lights_off: "lights", gi: "lights", show: "shows", game_show: "shows", callout: "sound", sound: "sound",
  words: "screen", clip: "screen", hud_text: "screen", hud_counter: "screen", hud_gauge: "screen", fade: "screen", hud_award: "screen", hud_progress: "screen", roster_progress: "screen", menu_open: "screen", menu_close: "screen", video_play: "screen",
  score: "score", set: "score", change: "score", set_hits: "score", online_add: "score",
  // PAD-2041: the JJP family's own
  jjp_lamp: "lights", jjp_lamp_off: "lights", jjp_lamp_fade: "lights", light_show: "shows", light_show_off: "shows",
  jjp_sound: "sound", music: "sound", game_sounds: "sound", music_duck: "sound", jjp_title: "screen", panel: "screen",
  score_weapon: "score" };
export const laneOf = (op) => LANE_OF[op] || "other";
const TRACK_PX = 640;           // about how wide the Timeline's track is drawn, to keep its clips apart

// The mode's moments on its clock: {seconds, moments: [{t, si, label, repeat}], clips: [{lane, t, si, words, cond,
// row, path}], whenever: [si]} - a rule with no fixed time (a shot, a timer, the drain) is listed under it
export function timelineOf(prog, ch = {}) {
  const S = Number(prog.seconds) || 0;
  const moments = [], whenever = [];
  (prog.scripts || []).forEach((sc, si) => {
    const h = sc.hat || {};
    if (h.kind === "mode_start") moments.push({ t: 0, si, label: "It starts" });
    else if (h.kind === "mode_end") moments.push({ t: S, si, label: "It ends", end: true });
    else if (h.kind === "seconds_left" && S && h.seconds > 0 && h.seconds < S) moments.push({ t: S - h.seconds, si, label: `${h.seconds} s left` });
    else if (h.kind === "every" && S && h.seconds > 0) moments.push({ t: Math.min(h.seconds, S), si, label: `Every ${h.seconds} s`, repeat: h.seconds });
    else whenever.push(si);
  });
  const clips = [];
  moments.forEach((m) => {
    const add = (list, cond, at) => (list || []).forEach((b, i) => {
      if (!b) return;
      const path = `${at}/${i}`;
      if (b.op === "if") { add(b.then, true, path + "/then"); add(b.else, true, path + "/else"); return; }
      clips.push({ path, lane: laneOf(b.op), fam: FAMILY[b.op] || "show", t: m.t, si: m.si, words: stmtWords(b, ch), cond, row: 0, end: !!m.end });
    });
    add((prog.scripts[m.si] || {}).do, false, `scripts/${m.si}/do`);
  });
  // each lane's clips in rows, none over another: a clip is about as wide as its words (a share of TRACK_PX), and an
  // end's runs back from the end
  const span = (x) => {
    const w = S ? (Math.min(220, x.words.length * 6.4 + 18) / TRACK_PX) * S : 0;
    return x.end ? [x.t - w, x.t] : [x.t, x.t + w];
  };
  const taken = {};
  clips.forEach((x) => {
    const [a, b] = span(x);
    const rows = taken[x.lane] || (taken[x.lane] = []);
    let r = 0;
    while ((rows[r] || []).some(([c, d]) => a < d && c < b)) r += 1;
    (rows[r] || (rows[r] = [])).push([a, b]);
    x.row = r;
  });
  return { seconds: S, moments, clips, whenever };
}

// ------------------------------------------------------------------ the running mode (PAD-2761)
// Where the Timeline's line stands, in seconds from the mode's start. The seconds left are counted up to a whole number,
// so n left is the second from S - n to S - n + 1: the line starts at its beginning and goes no further than its end
// until the next one is heard. Time added past the mode's length leaves it at the start.
export function clockAt(S, secs, ms) {
  return Math.max(0, Math.min(S, S - secs + Math.max(0, Math.min(1, ms / 1000))));
}

// The Story's box a running mode is in: waiting, running, or over for a few seconds after its end (it can start again).
// was: what this gave for the last report; a pause holds the time Over has left
export const OVER_MS = 4000;
export function lifeNext(was, w, now) {
  const last = was && was.slug === w.slug ? was : null;
  const at = (box, left = 0) => ({ slug: w.slug, box, left, at: now, paused: !!w.paused });
  if (w.on) return at("running");
  if (!last || last.box === "waiting") return at("waiting");
  if (last.box === "running") return at("over", OVER_MS);
  const left = last.left - (last.paused ? 0 : now - last.at);
  return left > 0 ? at("over", left) : at("waiting");
}

// ------------------------------------------------------------------ Node graph: who uses what (PAD-614)
// What one block writes, as [kind, name], or null
function writes(o) {
  if ((o.op === "set" || o.op === "change") && o.var) return ["var", o.var];
  if ((o.op === "timer_start" || o.op === "timer_stop") && o.timer) return ["timer", o.timer];
  if ((o.op === "menu_open" || o.op === "menu_close") && o.menu) return ["menu", o.menu];
  if (o.op === "video_play" && o.video) return ["video mode", o.video];   // PAD-1668
  if (o.op === "set_hits" && o.shot) return ["hits", o.shot];
  return null;
}
// The keys of sharedUses the block at a path ("scripts/2/do/0/then/1") sets when it runs (PAD-2761)
export function wiresSet(prog, path) {
  let b = prog;
  for (const k of path.split("/")) b = b == null ? null : b[k];
  const t = b && b.op ? writes(b) : null;
  return t ? [t.join(":")] : [];
}
// Every variable, timer and shot count the rules share: [{key, kind, name, uses: [{si, how}]}], how = sets (writes
// it), reads, or starts (a timer's run-out sets the rule off)
export function sharedUses(prog) {
  const things = new Map();
  const thing = (kind, name) => {
    const key = kind + ":" + name;
    if (!things.has(key)) things.set(key, { key, kind, name, uses: [] });
    return things.get(key);
  };
  (prog.vars || []).forEach((v) => thing("var", v.name));
  (prog.timers || []).forEach((t) => thing("timer", t.name));
  (prog.menus || []).forEach((m) => thing("menu", m.name));                     // PAD-1404
  const use = (t, si, how) => { if (!t.uses.some((u) => u.si === si && u.how === how)) t.uses.push({ si, how }); };
  (prog.scripts || []).forEach((sc, si) => {
    const h = sc.hat || {};
    if (h.kind === "timer_done" && h.timer) use(thing("timer", h.timer), si, "starts");
    if (h.kind === "menu_pick" && h.menu) use(thing("menu", h.menu), si, "starts");
    if (h.kind === "var_changed" && h.var) use(thing("var", h.var), si, "starts");   // PAD-2234
    if (h.kind === "video_done" && h.video) use(thing("video mode", h.video), si, "starts");   // PAD-1668
    eachPart(sc.do, (o) => {
      const set = writes(o);
      if (set) use(thing(...set), si, "sets");
      if (o.k === "var" && o.name) use(thing("var", o.name), si, "reads");
      else if (o.k === "timer_left" && o.timer) use(thing("timer", o.timer), si, "reads");
      else if (o.k === "menu_pick" && o.menu) use(thing("menu", o.menu), si, "reads");
      else if (o.k === "video_result" && o.video) use(thing("video mode", o.video), si, "reads");   // PAD-1668
      else if (o.k === "hits" && o.shot) use(thing("hits", o.shot), si, "reads");
    });
  });
  return [...things.values()];
}

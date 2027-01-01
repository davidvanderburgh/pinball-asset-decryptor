// What the screen layout editor shows while it plays (PAD-2762): a screen's state so many milliseconds after Play,
// as the mode runtime draws it (tools/jjp_emu/jjpmodes.c proc_run, draw_screen, draw_progress, draw_menu; the other
// makers' runtimes keep the same clock). No DOM here: modes_layout.js draws what frameAt returns.
//
// `play` is the screen's facts from Python (core/screen_layout.py mode_play, board_play, menu_play).

export const SHOT_MS = 2000;       // nobody is at the machine: a made-up scoring shot this often
export const PANE_MS = 1000;       // the board: one more of its modes played this often
export const PRESS_MS = 1500;      // the menu: a flipper press this often
export const END_MAX_MS = 30000;   // the runtimes' longest end video (VEND_MAX_MS)

const commas = (n) => String(Math.round(n)).replace(/\B(?=(\d{3})+(?!\d))/g, ",");

// whether anything on the screen changes as it plays
export function playable(play) {
  if (!play) return false;
  if (play.kind === "menu") return true;
  if (play.kind === "board") return play.panes > 0;
  return play.seconds > 0 || play.points > 0 || !!play.media;
}

// how many shots have scored by `ms`, and the one that completes the mode (0: none does)
const shotsBy = (p, ms) => (p.points > 0 ? Math.floor(ms / SHOT_MS) : 0);
const shotPays = (p, n) => (p.rising ? p.points * n : p.points);
function totalAfter(p, n) {
  const all = p.rising ? p.points * n * (n + 1) / 2 : p.points * n;
  return all + (p.complete > 0 && n >= p.complete ? p.complete_points || 0 : 0);
}

// when the mode ends: its last second, or the shot that completes it. Infinity: it runs until Stop.
// `zero`: the game's own Mode timer shows 0 for a second before the mode is over (filmed on Guns N' Roses).
export function modeEnd(p) {
  const clock = p.seconds > 0 ? (p.seconds + (p.zero ? 1 : 0)) * 1000 : Infinity;
  const done = p.complete > 0 && p.points > 0 ? p.complete * SHOT_MS : Infinity;
  return Math.min(clock, done);
}

function clockText(p, left) {
  if (!(p.seconds > 0)) return "";                             // no clock: nothing there
  return p.clock === "m:ss" ? `${Math.floor(left / 60)}:${String(left % 60).padStart(2, "0")}` : String(left);
}

function modeFrame(p, ms, endMs) {
  const over = modeEnd(p), t = Math.min(ms, over);
  const n = p.complete > 0 ? Math.min(shotsBy(p, t), p.complete) : shotsBy(p, t);
  const total = totalAfter(p, n);
  const texts = {};
  if (ms < over) {
    texts.timer_at = clockText(p, p.seconds - Math.floor(ms / 1000));
    // Spike 3 has no running total: what a shot pays, then what the last one paid
    if (p.says === "award") texts.value_at = n ? `+${commas(shotPays(p, n))}` : `${commas(p.award)} A SHOT`;
    else if (p.says !== "own") texts.value_at = commas(total);
    return { done: false, phase: "mode", texts, hide: ["video_end_at"] };
  }
  const after = ms - over;
  if (p.says === "award") {                                    // its total stays up a while
    return { done: after >= p.after * 1000, phase: "end", texts: { timer_at: "", value_at: `TOTAL ${commas(total)}` }, hide: [] };
  }
  const clip = p.end_video ? Math.min(endMs || END_MAX_MS, END_MAX_MS) : 0;
  const held = p.end_words ? p.after * 1000 : 0;               // Pinball Brothers: the panel stays up over it
  const hide = ["video_at", "picture_at"];
  if (after < held) {
    texts.value_at = commas(total);
    texts.timer_at = p.complete > 0 && n >= p.complete ? p.end_words[0] : p.end_words[1];
  } else hide.push("panel_at", "title_at", "value_at", "timer_at");
  if (after >= clip) hide.push("video_end_at");
  return { done: after >= Math.max(clip, held), phase: "end", texts, hide };
}

function boardFrame(p, ms) {
  const lit = Math.min(p.panes, Math.floor(ms / PANE_MS));
  return { done: ms >= p.panes * PANE_MS + p.seconds * 1000, phase: "board", texts: {}, hide: [], lit };
}

function menuFrame(p, ms) {
  const all = p.rows.length, press = Math.min(all, Math.floor(ms / PRESS_MS));   // right round the lines, back to the first
  const left = p.seconds - Math.floor((ms - press * PRESS_MS) / 1000);
  const pick = press % all, n = Math.min(all, p.window), first = Math.max(0, pick - (n - 1));
  const texts = {};
  if (all > n) texts.game_type_title_at = `${p.heading} (${pick + 1} of ${all})`;
  if (p.hint) texts.game_type_hint_at = `${p.hint}   ${Math.max(0, left)}`;
  return { done: left <= 0, phase: "menu", texts, hide: [], rows: p.rows.slice(first, first + n), pick: pick - first };
}

// the screen `ms` after Play. `endMs`: how long the mode's end video is, once the page knows
export function frameAt(play, ms, endMs) {
  if (play.kind === "board") return boardFrame(play, ms);
  if (play.kind === "menu") return menuFrame(play, ms);
  return modeFrame(play, ms, endMs);
}

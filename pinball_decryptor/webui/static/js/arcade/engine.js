// Runs one made-up table on one canvas (PAD-2541): keeps time, plays the game's fixed steps and draws. The same in the
// worker (worker.js) and, on a web view without canvases in workers, on the page (field.js).

import { makeTable, dress, TABLES } from "./table.js";
import { STEP } from "./physics.js";
import { Game } from "./rules.js";
import { Painter } from "./draw.js";
import { WIPE } from "./wipe.js";

export function startArcade(canvas, o, post) {
  const raf = typeof requestAnimationFrame === "function" ? requestAnimationFrame.bind(globalThis) : (f) => setTimeout(() => f(performance.now()), 16);
  const paint = new Painter(canvas, o.mode === "saver");
  let { w, h, dpr = 1, mode = "saver", calm = false, look = "" } = o, dead = false, paused = false, last = 0, owed = 0, told = "", felt = "", since = 0, wipe = null, opened = 0;
  let game = null, seed = o.seed;
  paint.size(w, h, dpr);
  const deal = (n) => {
    seed = n || 1 + Math.floor(Math.random() * TABLES);
    game = new Game(dress(makeTable(seed), look), mode, calm);
    seed = game.table.seed; since = 0; told = "";
    paint.table(game.table);
  };
  const say = () => {                                      // what the page shows in words
    const now = [game.score, game.ball, game.over, game.sim.waiting(), game.table.theme].join();
    if (mode !== "game" || (now === told)) return;
    told = now;
    post({ type: "game", seed, name: game.table.name.join(" "), made: game.table.made.theme, theme: game.table.theme, score: game.score, ball: game.ball, over: game.over, wait: !!game.sim.waiting() });
  };
  const hear = () => {                                     // what the page may play, and whether a multiball is on
    const list = game.cues.splice(0), mood = game.over ? "over" : game.multi ? "multi" : "play";
    if (mode === "game" && (list.length || mood !== felt)) post({ type: "cues", list, mood });
    felt = mood;
  };
  const draw = () => { paint.frame(game); if (wipe) wipe.draw(paint.out, canvas.width, canvas.height, Math.min(1, opened / WIPE)); say(); hear(); };
  const loop = (at) => {
    if (dead) return;
    const dt = Math.min(0.05, (at - last) / 1000);
    if (last && at - last < 12) { raf(loop); return; }     // a fast screen: 60 pictures a second are plenty
    last = at;
    if (!paused) {
      owed += Math.max(0, dt);
      while (owed >= STEP) { game.tick(); owed -= STEP; }
      since += dt;
      if (wipe) opened += dt;
      else if (mode === "saver" && since > 90) deal(0);         // a new table now and then
      draw();
      if (wipe && opened >= WIPE) { dead = true; post({ type: "gone" }); return; }
    }
    raf(loop);
  };
  deal(seed);
  draw();
  post({ type: "ready", seed, made: game.table.made.theme });
  const frozen = calm && mode !== "game";                  // reduced motion: one lit picture, nothing running
  if (!frozen) raf(loop);
  return {
    message(m) {
      if (dead) return;
      if (m.type === "size") { ({ w, h, dpr } = m); paint.size(w, h, dpr); draw(); }
      else if (m.type === "flip") game.flip(m.side, m.on);
      else if (m.type === "plunger") game.plunger(m.on);
      else if (m.type === "pause") { paused = !!m.on; last = 0; if (paused) { game.flip(-1, false); game.flip(1, false); } }
      else if (m.type === "deal") { deal(m.seed); draw(); }
      else if (m.type === "look") {                        // another look for the table and the game that are on
        look = m.look; dress(game.table, look); game.dress(); paint.table(game.table); draw();
      } else if (m.type === "leave") {                      // the screensaver opens up from the ball onto the app
        if (!wipe) wipe = paint.opening(game);
      } else if (m.type === "stop") dead = true;
    },
    get game() { return game; },
  };
}

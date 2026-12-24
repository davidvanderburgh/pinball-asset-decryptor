// PAD-2353: playing a recorded game along its timeline (js/tabs/game_timeline.js): the clock, and what was on at a
// moment. Nothing here touches the page. A page is core/game_timeline.py's: events [ms, lane, name, words, value] in
// time order, scores [ms, player, score].

export const SPEEDS = [1, 2, 4, 8];
const LONGEST_FRAME = 250;            // a page that stood still (a hidden window) goes on from there, not further along
export const LIT_MS = 250;            // how long a coil, or a switch touched for less, stays lit

// The place of the first of *list* (sorted numbers) that is after *t*.
export function after(list, t) {
  let lo = 0, hi = list.length;
  while (lo < hi) { const m = (lo + hi) >> 1; if (list[m] <= t) lo = m + 1; else hi = m; }
  return lo;
}

// What the recording says of each switch, coil and player, to ask about a moment.
export function indexOf(p) {
  const switches = new Map(), coils = new Map(), players = new Map(), balls = [];
  const at = (map, k, make) => { if (!map.has(k)) map.set(k, make()); return map.get(k); };
  p.events.forEach((e) => {
    if (e[1] === "switch" && (e[3] === "closed" || e[3] === "opened")) {
      const s = at(switches, e[2], () => ({ at: [], closed: [], hits: [] }));
      s.at.push(e[0]);
      s.closed.push(e[3] === "closed");
      if (e[3] === "closed") s.hits.push(e[0]);
    } else if (e[1] === "coil") {
      const c = at(coils, e[2], () => ({ hits: [] }));
      if (e[3] !== "off") c.hits.push(e[0]);
    } else if (e[1] === "mark" && (/^ball \d+ started/.test(e[3]) || e[3].startsWith("game over"))) {
      balls.push([e[0], e[3].startsWith("game over") ? "Game over" : e[2]]);
    }
  });
  for (const [k, c] of coils) if (!c.hits.length) coils.delete(k);
  for (let n = 1; n <= ((p.summary || {}).players || 1); n++) players.set(n, { at: [], score: [] });
  (p.scores || []).forEach(([t, who, v]) => {
    const s = at(players, who, () => ({ at: [], score: [] }));
    s.at.push(t);
    s.score.push(v);
  });
  return { switches, coils, players, balls, times: p.events.map((e) => e[0]) };
}

// Whether a switch is closed at *t*. Before it first moved it was the other way round from that first move.
export function closedAt(s, t) {
  const i = after(s.at, t);
  return i ? s.closed[i - 1] : !s.closed[0];
}
// Whether one of *hits* came in the *ms* up to *t*.
export function litAt(hits, t, ms) { const i = after(hits, t); return i > 0 && hits[i - 1] > t - ms; }
export function scoreAt(s, t) { const i = after(s.at, t); return i ? s.score[i - 1] : 0; }
export function ballAt(ix, t) {
  let was = "";
  for (const [at, words] of ix.balls) if (at <= t) was = words;
  return was;
}
// The places in the page's events of those after *from*, up to and with *to*.
export function between(ix, from, to) { return [after(ix.times, from), after(ix.times, to)]; }

// The playhead of a game from *lo* to *hi*. *frame* asks for the next picture (requestAnimationFrame), *drop* takes
// that back. Those who watch() are told how(now, before, how): "play" a picture on, "seek" moved there by hand,
// "state" started, stopped or another speed.
export function makePlayer({ lo, hi, frame, drop }) {
  const watching = new Set();
  let last = null, asked = 0, held = false;
  const pl = {
    lo, hi, t: lo, speed: 1, playing: false,
    watch(fn) { watching.add(fn); return () => watching.delete(fn); },
    play() {
      if (pl.playing) return;
      if (pl.t >= hi) { const was = pl.t; pl.t = lo; tell(was, "seek"); }
      pl.playing = true;
      go();
      tell(pl.t, "state");
    },
    pause() {
      if (!pl.playing) return;
      pl.playing = false;
      drop(asked);
      tell(pl.t, "state");
    },
    setSpeed(x) { pl.speed = x; tell(pl.t, "state"); },
    seek(t) {
      const was = pl.t;
      pl.t = Math.min(hi, Math.max(lo, t));
      tell(was, "seek");
    },
    // the hand is on the playhead: it goes where the hand does, and plays on from there when let go
    hold(on) { held = on; last = null; },
  };
  const tell = (was, how) => { for (const fn of [...watching]) fn(pl.t, was, how); };
  const go = () => { last = null; asked = frame(step); };
  function step(now) {
    if (!pl.playing) return;
    const wall = last === null || held ? 0 : Math.min(LONGEST_FRAME, Math.max(0, now - last));
    last = now;
    asked = frame(step);
    if (!wall) return;
    const was = pl.t;
    pl.t = Math.min(hi, was + wall * pl.speed);
    tell(was, "play");
    if (pl.t >= hi) pl.pause();
  }
  return pl;
}

// PAD-2725: a duel between two machines drawn as a race, on a dot-matrix display: each machine has a lane with its name, its
// score and a bar. The leader has the top lane and the arrow; when the lead changes the lanes slide past each other. Each
// ball that ended is a notch in the bar. The TV page and the app's Duel card share it; core/duel_race.py tells the races.
// What is drawn is worked out first, as plain functions, then come the pictures.
import { layout, missing } from "./dots.js";
import { BACK, OFF, ON, canvas, champion, darkDots, dot } from "./moments.js";

export const GROW = 700, SLIDE = 600;     // ms: a bar to its new length, two lanes past each other
const LANE = 17, HEAD = 7, EDGE = 3, ARROW = 7, MARK = 1300;

// ---------------------------------------------------------------- what is so
const plain = (text) => String(text).replace(/\s+/g, " ").trim();

// The score at the bars' right end: 1, 2 or 5 and noughts, with some room before it. Both bars have the same, so both grow.
export function ceiling(scores) {
  const top = Math.max(1, ...scores.map(Number)) * 1.1;
  for (let n = 1000; ; n *= 10) for (const k of [1, 2, 5]) if (n * k >= top) return n * k;
}

// 0 or 1 is ahead; level, nobody is (null)
export function leader(race) {
  const [a, b] = race.sides.map((s) => BigInt(s.score));
  return a === b ? null : a > b ? 0 : 1;
}

// the race with the scores as they are shown: they roll up, and who leads goes by what can be read
export const seen = (race, scores) => ({ ...race, sides: race.sides.map((s, i) => ({ ...s, score: String(scores[i]) })) });

// who has the top lane: the leader, and level whoever had it
export const onTop = (race, was = 0) => leader(race) ?? was;

export function nameOf(race, i, t) {
  return race.sides[i].name || t("Machine {}", i + 1);
}

// the line over the lanes, on the right
export function saying(race, t) {
  const first = leader(race);
  if (race.state === "won") return t("{} wins", nameOf(race, race.winner, t));
  if (race.state === "tied") return t("A tie");
  if (race.state === "left") return race.left === null ? "" : t("{} left", nameOf(race, race.left, t));
  return first === null ? t("Scores level") : t("{} leads", nameOf(race, first, t));
}

// Whether this look at a race is the one that has its result: not for a page that opens after it.
export const finished = (was, race) => Boolean(was && was.id === race.id && was.state === "on" && (race.state === "won" || race.state === "tied"));

const ease = (k) => (k < 0.5 ? 2 * k * k : 1 - (2 - 2 * k) ** 2 / 2);
// from one score to another: whole numbers, and exact at its end
export function between(from, to, k) {
  return k >= 1 ? to : from + ((to - from) * BigInt(Math.round(ease(Math.max(0, k)) * 10000))) / 10000n;
}

// The dots of the whole display for a picture of *width* x *most* pixels: {cols, rows, p, bar: a bar's height, big}, p the
// size of a dot. big: the scores in letters of twice the size. Null when a letter has no dots, or they would be too small.
export function plan(race, t, digits, width, most) {
  const names = [0, 1].map((i) => plain(nameOf(race, i, t))), score = race.sides.map((s) => plain(digits(s.score)));
  const words = [...names, ...score, t("Duel"), t("Done"), t("Ball {}", 9), t("{} leads", names[0]), t("{} wins", names[0]),
    t("{} left", names[0]), t("A tie"), t("Scores level")];
  if (words.some((w) => missing(plain(w)).length)) return null;
  const long = (list) => Math.max(...list.map((w) => layout(plain(w)).cols)), name = long([...names, t("Done"), t("Ball {}", 9)]);
  const header = long([t("Duel")]) + 8 + long([t("{} leads", ""), t("{} wins", ""), t("{} left", "")]) + 6 + long(names);
  // one figure more than there is now, so the dots do not change size all the time
  const number = Math.max(layout("9,999,999").cols, long(score) + 6);
  for (const big of [true, false]) {
    const need = Math.max(132, header, ARROW + name + 8 + number * (big ? 2 : 1)) + 2 * EDGE + 2;
    const rows = 2 * EDGE + HEAD + 2 * (LANE + 3 + 6) + 11;
    const p = Math.floor(Math.min(width / need, most / rows));
    if (p < (big ? 3 : 2)) continue;
    // what height is left makes the bars thicker
    const bar = Math.min(10, 6 + Math.max(0, Math.floor((Math.floor(most / p) - rows) / 2)));
    return { cols: Math.floor(width / p), rows: rows + 2 * (bar - 6), p, bar, big };
  }
  return null;
}

// Where a lane's parts are, in dots: y is its top row, 0 the top lane's place and 1 the other's
export const laneAt = (g, place) => EDGE + HEAD + 5 + Math.round(place * (LANE + 3 + g.bar + 5));

// One frame, a brightness for each dot: 0 off, 1 dim, 2 the one behind, 3 full. now: {scores: [BigInt, BigInt], top: how far
// the ceiling is, places: [0..1, 0..1], front: the lane that passes in front, arrow: shown, hide: a lane without its words}.
export function frame(race, g, now, t, digits) {
  const { cols, rows } = g, out = new Uint8Array(cols * rows), first = leader(seen(race, now.scores));
  const put = (x, y, v) => { if (x >= 0 && y >= 0 && x < cols && y < rows) out[y * cols + x] = v; };
  const write = (text, x, y, v, s = 1, right = false) => {
    const l = layout(plain(text)), x0 = right ? x - l.cols * s : x;
    for (const [dx, dy] of l.dots) for (let a = 0; a < s; a++) for (let b = 0; b < s; b++) put(x0 + dx * s + a, y + dy * s + b, v);
    return [x0, y, l.cols * s, l.rows * s];
  };
  const words = [];
  write(t("Duel"), EDGE + 1, EDGE, 2);
  write(saying(seen(race, now.scores), t), cols - EDGE - 1, EDGE, 3, 1, true);
  for (let x = EDGE + 1; x < cols - EDGE - 1; x += 2) put(x, EDGE + HEAD + 2, 1);
  const left = EDGE + 1, wide = cols - 2 * left;
  const x = (score) => Math.min(wide, Math.round((Number(score) / now.top) * wide));
  const lane = (i) => {
    const s = race.sides[i], y = laneAt(g, now.places[i]), v = race.state === "won" ? (i === race.winner ? 3 : 2) : i === first || first === null ? 3 : 2;
    const all = LANE + 3 + g.bar + 1;
    for (let dy = -1; dy < all; dy++) for (let dx = 0; dx < cols; dx++) put(dx, y + dy, 0);       // the one in front hides the other
    if (now.hide !== i) {
      const score = digits(String(now.scores[i])), name = write(nameOf(race, i, t), left + ARROW, y, v);
      words[i] = { who: name, score: write(score, cols - left, y + (g.big ? 1 : 5), v, g.big ? 2 : 1, true) };
      write(s.over ? t("Done") : t("Ball {}", Math.max(1, s.ball)), left + ARROW, y + 10, 2);
      if (i === first && now.arrow) for (let dy = 0; dy < 7; dy++) for (let dx = 0; dx < 4 - Math.abs(3 - dy); dx++) put(left + dx, y + dy, 3);
    }
    const end = x(now.scores[i]), by = y + LANE + 2;
    for (let dx = 0; dx < wide; dx++) for (let dy = 0; dy < g.bar; dy++) {
      if (dx < end) put(left + dx, by + dy, v); else if (dy === g.bar - 1 && dx % 2 === 0) put(left + dx, by + dy, 1);
    }
    for (const tick of s.ticks) {         // a notch through the bar, and a dot on each side of it
      const tx = left + Math.min(Math.max(1, x(tick)), Math.max(1, end - 1));
      for (let dy = 0; dy < g.bar; dy++) put(tx, by + dy, 0);
      put(tx, by - 1, 3);
      put(tx, by + g.bar, 3);
    }
  };
  lane(1 - now.front);
  lane(now.front);
  return { dots: out, words };
}

// ---------------------------------------------------------------- the pictures
// A race in *el*. update(race, {width, height}) draws it there, in at most that many pixels of the page; t and digits say
// words and numbers in the page's language. still: every change at once.
export function raceBoard(el, { t, digits, still = () => false }) {
  let race = null, g = null, size = null, view = null, ctx = null, lit = null, sprites = null;
  let was = null, to = null, begun = 0, slide = null, leadAt = -1e9, ending = 0, raf = 0, hide = null, words = [], over = false, lane = 0;
  el.classList.add("race");
  el.setAttribute("role", "img");
  const said = document.createElement("p");
  said.className = "said";
  said.setAttribute("role", "status");

  function at(time) {
    const k = (time - begun) / GROW, scores = to.scores.map((v, i) => between(was.scores[i], v, k));
    const top = onTop(seen(race, scores), lane);
    if (top !== lane) { lane = top; slide = { at: time }; leadAt = time; }        // the one that takes the lead passes in front
    const s = slide ? Math.min(1, (time - slide.at) / SLIDE) : 1;
    const place = (i) => (i === top ? 1 - ease(s) : ease(s));
    return {
      scores,
      top: k >= 1 ? to.ceiling : was.ceiling + (to.ceiling - was.ceiling) * ease(Math.max(0, k)),
      places: slide ? [place(0), place(1)] : [0, 1].map((i) => (i === top ? 0 : 1)),
      front: top, arrow: time - leadAt > MARK || Math.floor((time - leadAt) / 130) % 2 === 0, hide,
    };
  }

  function paint(time) {
    if (slide && time - slide.at >= SLIDE) slide = null;
    const f = frame(race, g, at(time), t, digits);
    words = f.words;
    for (let i = 0; i < f.dots.length; i++) if (f.dots[i] !== lit[i]) {
      ctx.drawImage(sprites[f.dots[i]], (i % g.cols) * g.p, Math.floor(i / g.cols) * g.p);
    }
    lit = f.dots;
  }

  // frames until everything stands still. The last one comes from a timer: a page nobody sees gets no frames
  function play(until) {
    cancelAnimationFrame(raf);
    clearTimeout(ending);
    let drawn = -100;
    const step = () => {
      const now = performance.now();
      if (now - drawn >= 30) { drawn = now; paint(now); }
      raf = requestAnimationFrame(step);
    };
    step();
    ending = setTimeout(() => { cancelAnimationFrame(raf); if (view) { lane = to.lane; slide = null; paint(performance.now()); } }, until - performance.now() + 20);
  }

  function letters() {                    // a letter without dots, or no room: the same as words and plain bars
    view = null;
    el.classList.add("plain");
    const top = to.lane, end = ceiling(race.sides.map((s) => s.score)), share = (v) => Math.min(100, (Number(v) / end) * 100) + "%";
    const make = (tag, cls, text = "") => Object.assign(document.createElement(tag), { className: cls, textContent: text });
    const rows = [top, 1 - top].flatMap((i) => {
      const s = race.sides[i], cls = leader(race) === 1 - i ? " behind" : "", line = make("div", "race-lane" + cls), bar = make("div", "race-bar" + cls);
      line.append(make("span", "", `${nameOf(race, i, t)}  ·  ${s.over ? t("Done") : t("Ball {}", Math.max(1, s.ball))}`), make("span", "", digits(s.score)));
      const fill = make("i", "");
      fill.style.width = share(s.score);
      bar.append(fill, ...s.ticks.map((tick) => { const b = make("b", ""); b.style.left = share(tick); return b; }));
      return [line, bar];
    });
    el.replaceChildren(make("div", "", saying(race, t)), ...rows, said);
  }

  function room() {                       // the display, in the size there is
    const scale = devicePixelRatio || 1, now = plan(race, t, digits, Math.round(size.width * scale), Math.round(size.height * scale));
    if (!now) { g = null; letters(); return; }
    if (view && JSON.stringify(now) === JSON.stringify(g)) return;
    g = now;
    el.classList.remove("plain");
    view = canvas("", g.cols * g.p, g.rows * g.p);
    view.style.width = (g.cols * g.p) / scale + "px";
    ctx = darkDots(view, g.p);
    lit = new Uint8Array(g.cols * g.rows);
    sprites = [OFF, "#6b430f", "#c27a1c", ON].map((c) => dot(g.p, c, BACK));
    el.replaceChildren(view, said);
  }

  return {
    update(next, room2) {
      const time = performance.now(), old = race, fresh = !old || old.id !== next.id;
      const shown = fresh || !view ? null : at(time);
      size = room2;
      const goal = { scores: next.sides.map((s) => BigInt(s.score)), lane: onTop(next, fresh ? 0 : to.lane), ceiling: ceiling(next.sides.map((s) => s.score)) };
      const calm = fresh || !shown || still();
      if (!calm && JSON.stringify(old) === JSON.stringify(next)) { const had = view; room(); if (view && view !== had) paint(time); return; }
      if (fresh) hide = null;
      race = next;
      was = calm ? goal : { scores: shown.scores, ceiling: shown.top };
      to = goal;
      begun = calm ? time - GROW : time;
      if (calm) { lane = goal.lane; slide = null; leadAt = -1e9; }
      room();
      const line = saying(race, t);
      if (said.textContent !== line) said.textContent = line;
      el.setAttribute("aria-label", [line, ...race.sides.map((s, i) => `${nameOf(race, i, t)} ${digits(s.score)}`)].filter(Boolean).join(", "));
      if (!view) return;
      if (calm) paint(time); else play(lane !== goal.lane ? time + GROW + MARK + 140 : Math.max(time + GROW, leadAt + MARK + 140));
    },
    // the result as a screen of its own: over the page, or over this display (inside). The winner's dots go back to its lane
    async finish(game, inside) {
      const won = race.state === "won", one = race;
      if (over || (!won && race.state !== "tied")) return;
      over = true;
      const score = digits(race.sides[won ? race.winner : 0].score);
      const land = () => {
        if (!view || !view.isConnected || !won || race.id !== one.id || !words[race.winner]) return null;
        const k = view.getBoundingClientRect().width / g.cols, box = view.getBoundingClientRect(), w = words[race.winner];
        // fly() and champion() aim at a line of text, whose letters are the middle 0.6 of its height
        const rect = ([x, y, wide, high]) => ({ left: box.left + x * k, top: box.top + y * k - (high * k) / 3, width: wide * k, height: (high * k) / 0.6 });
        hide = race.winner;
        paint(performance.now());
        return { who: rect(w.who), score: rect(w.score), show: () => { if (hide !== null) { hide = null; if (view) paint(performance.now()); } } };
      };
      try {
        await champion({ head: won ? t("Winner") : t("Duel"), game, who: won ? nameOf(race, race.winner, t) : t("A tie"), score }, land, undefined, inside ? el : null);
      } finally { hide = null; over = false; }
    },
    end() { cancelAnimationFrame(raf); clearTimeout(ending); view = null; },
  };
}

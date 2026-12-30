// PAD-2670: what happens in a game, told by the phone page in a dot-matrix display: a new ball or turn and a mode's start in a
// strip over the page's title, a game over in a panel over the page. What there is to tell comes first (plain functions, no
// page), then the pictures. Served with the page (core/phone_page.py SHARED): it may import only files that are too.
import { REVEAL, layout, litAt, missing } from "./dots.js";
import { canvas, darkDots, dot, edge, fade, ranked, run } from "./moments.js";

const wait = (ms) => new Promise((done) => setTimeout(done, ms));

// ---------------------------------------------------------------- what happened
// After a longer wait between two looks (the phone was locked) it is old news.
export const GAP = 15000;
const machine = (id) => id.slice(0, id.lastIndexOf("/"));

// What came between two looks at the page's game: [{kind: "ball", ball, player}, {kind: "mode", name}, {kind: "over", player,
// score}]. had: {game} of the last look, its game null when no machine had posted; null itself on the first look. ms: how long
// ago that was. Another machine's game is not news.
export function gameNews(had, now, ms) {
  if (!had || !now || ms > GAP) return [];
  const was = had.game, same = !!was && was.id === now.id, out = [];
  if (was && machine(was.id) !== machine(now.id)) return [];
  if (now.playing) {
    const going = same && was.playing;
    // a game that was going on already when the app first heard of it has no first ball to tell
    if (now.player && (going ? now.ball !== was.ball || now.player !== was.player : now.ball === 1)) {
      out.push({ kind: "ball", ball: now.ball, player: now.player });
    }
    for (const name of now.modes) if (going ? !was.modes.includes(name) : now.ball === 1) out.push({ kind: "mode", name });
  } else if (now.last.length && (!was || (was.playing ? same : !same))) {      // the second: a machine that only sends reports
    const best = ranked(now.last)[0];
    if (now.last[best] !== "0") out.push({ kind: "over", player: best + 1, score: now.last[best] });
  }
  return out;
}

// One moment at a time, in the order they were asked for: show(kind, play) is done when play() is, or when it was dropped. Of the
// balls and modes only the newest waits, and none once the game is over.
export function stage() {
  const line = [], small = (kind) => kind === "ball" || kind === "mode";
  let on = false;
  async function go() {
    if (on) return;
    on = true;
    while (line.length) {
      const { play, done, fail } = line.shift();
      try { done(await play()); } catch (e) { fail(e); }
    }
    on = false;
  }
  return (kind, play) => new Promise((done, fail) => {
    if (small(kind) || kind === "over") {
      for (let i = line.length - 1; i >= 0; i--) if (small(line[i].kind)) line.splice(i, 1)[0].done();
    }
    line.push({ kind, play, done, fail });
    go();
  });
}

// ---------------------------------------------------------------- where the dots are
const clean = (text) => String(text).replace(/\s+/g, " ").trim();
const dotless = (lines) => lines.some((l) => missing(clean(l)).length > 0);

// A text on one line, or on two at any of its spaces.
export function broken(text) {
  const words = clean(text).split(" ");
  return [[words.join(" ")], ...words.slice(1).map((_, i) => [words.slice(0, i + 1).join(" "), words.slice(i + 1).join(" ")])];
}

// Of several ways to put a text in lines, the one with the biggest dots: {p, cols, rows, dots: [[x, y, ms]...]}, or null when
// there are no dots for a letter or they would be too small to read.
export function stripOf(ways, width, height, least = 3) {
  let best = null;
  for (const lines of ways) {
    if (dotless(lines)) continue;
    const ls = lines.map((l) => layout(clean(l))), tall = ls.reduce((n, l) => n + l.rows, 2 * (ls.length - 1));
    const p = Math.floor(Math.min(width / (Math.max(...ls.map((l) => l.cols)) + 4), height / (tall + 2)));
    if (p >= least && (!best || p > best.p)) best = { p, ls, tall };
  }
  if (!best) return null;
  const { p, ls, tall } = best, cols = Math.floor(width / p), rows = Math.floor(height / p), dots = [];
  let y = Math.floor((rows - tall) / 2);
  for (const l of ls) {
    const x0 = Math.floor((cols - l.cols) / 2);
    for (const [x, ly] of l.dots) dots.push([x0 + x, y + ly, litAt(x0 + x, y + ly, cols) * 0.6]);
    y += l.rows + 2;
  }
  return { p, cols, rows, dots };
}

// The panel of a game over: its lines one under the other, each as big as fits, up to its *most* times the smallest letters.
export function panelOf(lines, width, height) {
  if (dotless(lines.map((l) => l.text))) return null;
  const ls = lines.map((l) => layout(clean(l.text))), cols = Math.max(84, ...ls.map((l) => l.cols + 10)), p = Math.floor(width / cols);
  if (p < 2) return null;
  const sizes = ls.map((l, i) => Math.max(1, Math.min(lines[i].most, Math.floor((cols - 10) / l.cols))));
  const rows = ls.reduce((n, l, i) => n + l.rows * sizes[i] + 5, 9);
  if (rows * p > height) return null;
  const dots = [];
  let y = 7, from = 0;
  ls.forEach((l, i) => {
    const s = sizes[i], x0 = Math.floor((cols - l.cols * s) / 2);
    for (const [x, ly] of l.dots) for (let a = 0; a < s; a++) for (let b = 0; b < s; b++) {
      const dx = x * s + a, dy = ly * s + b;
      dots.push([x0 + dx, y + dy, from + litAt(dx, dy, l.cols * s) * 0.6]);
    }
    y += l.rows * s + 5;
    from += 280;
  });
  return { p, cols, rows, dots };
}

// ---------------------------------------------------------------- the pictures
const MOST = 720;                         // a picture's width in its own pixels: more is slow on an old phone and looks the same
const scaleOf = () => Math.min(devicePixelRatio || 1, MOST / innerWidth);

function box(cls, texts) {
  const el = document.createElement("div"), said = document.createElement("p");
  el.className = cls;
  said.setAttribute("role", "status");
  said.append(...texts.map((text) => Object.assign(document.createElement("span"), { textContent: text + " " })));
  el.append(said);
  return { el, said };
}

function lightUp(ctx, s) {
  const on = dot(s.p, "#ffa22b"), order = [...s.dots].sort((a, b) => a[2] - b[2]);
  let lit = 0;
  return (age) => {
    for (; lit < order.length && order[lit][2] <= age; lit++) ctx.drawImage(on, order[lit][0] * s.p, order[lit][1] * s.p);
  };
}

// A strip over all of head, wiped on and off again. ways: the lines to choose from. Not when head is scrolled out of sight.
export const STRIP = 1800, WIPE = 200;
export async function ticker(head, ways) {
  if (head.getBoundingClientRect().bottom < head.offsetHeight * 0.6) return;
  const { el, said } = box("ticker", ways[0]);
  head.append(el);
  try {
    const k = scaleOf(), w = Math.round(el.clientWidth * k), h = Math.round(el.clientHeight * k), s = stripOf(ways, w, h);
    const wipe = (from, to) => el.animate([{ clipPath: from }, { clipPath: to }], { duration: WIPE, easing: "ease-in-out", fill: "both" });
    wipe("inset(0 100% 0 0)", "inset(0)");
    if (s) {
      const picture = canvas("", w, h);
      said.className = "said";
      el.prepend(picture);
      await run(STRIP - WIPE, lightUp(darkDots(picture, s.p), s));
    } else {
      await wait(STRIP - WIPE);
    }
    wipe("inset(0)", "inset(0 0 0 100%)");
    await wait(WIPE);
  } finally {
    el.remove();
  }
}

// A game is over: the words, the winner and the score. The page under it can still be used.
export const PANEL = 2600;
export async function overPanel({ head, who, score }) {
  const { el, said } = box("over-panel", [head, who, score]), k = scaleOf();
  const s = panelOf([{ text: head, most: 1 }, { text: who, most: 2 }, { text: score, most: 2 }], Math.round(innerWidth * 0.94 * k), Math.round(innerHeight * 0.9 * k));
  document.body.append(el);
  try {
    if (s) {
      const picture = canvas("", s.cols * s.p, s.rows * s.p), ctx = darkDots(picture, s.p), light = lightUp(ctx, s);
      const on = dot(s.p, "#ffa22b"), off = dot(s.p, "#2b1a09", "#0d0905");
      let step = -1, was = [];
      picture.style.width = picture.width / k + "px";
      said.className = "said";
      el.prepend(picture);
      await run(PANEL, (age) => {
        light(age);
        const now = Math.floor(age / 130);
        if (now === step) return;
        step = now;
        for (const [x, y] of was) ctx.drawImage(off, x * s.p, y * s.p);
        was = edge(s.cols, s.rows, step);
        for (const [x, y] of was) ctx.drawImage(on, x * s.p, y * s.p);
      });
    } else {
      await wait(PANEL);
    }
    fade(el, 250);
    await wait(250);
  } finally {
    el.remove();
  }
}

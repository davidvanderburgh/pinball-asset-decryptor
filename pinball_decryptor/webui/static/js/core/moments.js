// PAD-2657: what a room looks up for, shown as a moment: a game's score goes to its place in Today's best, a new champion
// forms from dots. The TV page, the stream overlay and the phone page (PAD-2670) share it. Which moments there are is decided first (plain functions, no page), then come the dot-matrix pictures.
//
// Nothing here waits for a frame: a page nobody sees, and OBS, may get none.
import { REVEAL, layout, litAt, missing } from "./dots.js";

const wait = (ms) => new Promise((done) => setTimeout(done, ms));

// ---------------------------------------------------------------- what happened
// The players' numbers (0 first) in the order of their scores; who plays first is first among equals.
export function ranked(scores) {
  const n = scores.map(BigInt);
  return n.map((_, i) => i).sort((a, b) => (n[a] === n[b] ? a - b : n[a] > n[b] ? -1 : 1));
}

// Whether *scores* are the same game a moment later, so a new order is a lead that changed. was: {playing, scores} as last
// drawn. After a game's end comes another game: a machine that only sends finished games goes from one to the next.
export function goesOn(was, scores) {
  return Boolean(was && was.playing) && scores.every((s, i) => i >= was.scores.length || BigInt(s) >= BigInt(was.scores[i]));
}

// look(state, now) says what is new since the last look: {landed: ids of new rows in Today's best, crowned: champions who
// beat another one}. Nothing on the first look, nor after a gap of a minute: that is old news. ms from any clock.
export const GAP = 60000;
export function watcher() {
  let rows = null, kings = null, at = 0;
  return (state, now) => {
    const had = rows && now - at <= GAP ? { rows, kings } : null;
    const all = state.today.flatMap((g) => g.top.map((p) => p.id));
    rows = new Set(all);
    kings = new Set(state.champions.map((c) => c.id));
    at = now;
    if (!had) return { landed: [], crowned: [] };
    return { landed: all.filter((id) => !had.rows.has(id)), crowned: state.champions.filter((c) => c.new && !had.kings.has(c.id)) };
  };
}

// The champions whose moment is still to come. One without a name waits for the initials, NAMELESS ms at most; every one
// waits AFTER ms, so its score is seen landing first. play(champion) shows one and is done when it is over.
export const NAMELESS = 30000, AFTER = 1500;
export function crowning({ play, clock = () => performance.now(), after = AFTER, later = (go, ms) => setTimeout(go, ms), stop = clearTimeout }) {
  const line = new Map();                 // title's key -> { c, at }
  let timer = 0, busy = false;
  async function next() {
    stop(timer);
    if (busy || !line.size) return;
    const due = (x) => x.at + (x.c.who ? after : NAMELESS);
    const [key, x] = [...line].sort((a, b) => due(a[1]) - due(b[1]))[0], ms = due(x) - clock();
    if (ms > 0) { timer = later(next, ms); return; }
    busy = true;
    try { await play(x.c); } finally {
      if (line.get(key) === x) line.delete(key);
      busy = false;
      next();
    }
  }
  return {
    // each answer's new champions, and all of them as they are now: initials come later, a cleared list ends the waiting
    take(crowned, champions) {
      for (const c of crowned) line.set(c.key, { c, at: clock() });
      for (const [key, x] of line) {
        const now = champions.find((c) => c.key === key);
        if (now && now.id === x.c.id) x.c = now; else line.delete(key);
      }
      next();
    },
    drop() { line.clear(); stop(timer); },
    has: (key) => line.has(key),
    done(c) { if (line.has(c.key) && line.get(c.key).c.id === c.id) line.delete(c.key); },
  };
}

// ---------------------------------------------------------------- where the dots are
// a language's own spaces between digits are spaces to the display too
const plain = (text) => String(text).replace(/\s+/g, " ").trim();
const MARGIN = 4;                         // dots to the border, left and right

// The whole screen of a new champion: {cols, rows, p, dots: [[x, y, ms it lights, part]...], box: {who, score}}, p the size of
// a dot in the picture's own pixels. Parts: 0 the words on top, 1 the name, 2 the score. Null when the display has no dots
// for a letter, or its dots would be too small to read.
export function scene({ head, game, who, score }, width, height) {
  const words = [head, game, who, score].map(plain);
  if (words.some((w) => missing(w).length)) return null;
  const [top, title, name, number] = words.map(layout);
  const widest = Math.max(...[top, title, name, number].map((l) => l.cols)) + 2 * MARGIN;
  const p = Math.floor(width / Math.max(width >= height ? 160 : 92, widest));
  if (p < 2) return null;
  const cols = Math.ceil(width / p), rows = Math.ceil(height / p);
  const room = cols - 2 * MARGIN, big = (l, most) => Math.max(1, Math.min(most, Math.floor(room / l.cols)));
  let ns = big(name, 5), ss = big(number, 2);
  const tall = () => top.rows + title.rows + name.rows * ns + number.rows * ss;
  while (tall() + 26 > rows && ns > 1) ns--;
  while (tall() + 26 > rows && ss > 1) ss--;
  if (tall() + 12 > rows) return null;
  const gap = Math.min(8, Math.floor((rows - tall() - 6) / 3)), dots = [], box = {};
  let y = Math.floor((rows - tall() - 3 * gap) / 2);
  const put = (l, s, part, from) => {
    const x0 = Math.floor((cols - l.cols * s) / 2);
    for (const [x, ly] of l.dots) for (let a = 0; a < s; a++) for (let b = 0; b < s; b++) {
      const dx = x * s + a, dy = ly * s + b;
      dots.push([x0 + dx, y + dy, from + litAt(dx, dy, l.cols * s), part]);
    }
    if (part) box[part === 1 ? "who" : "score"] = [x0, y, l.cols * s, l.rows * s];
    y += l.rows * s + gap;
  };
  put(top, 1, 0, 0);
  put(title, 1, 0, 150);
  put(name, ns, 1, 500);
  put(number, ss, 2, 1000);
  return { cols, rows, p, dots, box };
}
const FORMED = 1000 + REVEAL;

// The lights round the edge: one in four, going round.
export function edge(cols, rows, step) {
  const out = [], last = cols - 1, low = rows - 1;
  let i = 0;
  const go = (x, y) => { if ((((i++ - step) % 4) + 4) % 4 === 0) out.push([x, y]); };
  for (let x = 0; x < last; x++) go(x, 0);
  for (let y = 0; y < low; y++) go(last, y);
  for (let x = last; x > 0; x--) go(x, low);
  for (let y = low; y > 0; y--) go(0, y);
  return out;
}

// ---------------------------------------------------------------- the pictures
export const BACK = "#0d0905", OFF = "#2b1a09", ON = "#ffa22b";
const MOST = 1920;                        // a 4K screen gets the picture of a full HD one: its browser is no faster

export function canvas(cls, w, h) {
  const el = document.createElement("canvas");
  el.className = cls;
  el.setAttribute("aria-hidden", "true");
  el.width = w;
  el.height = h;
  return el;
}

export function dot(p, color, back) {
  const el = canvas("", p, p), ctx = el.getContext("2d");
  if (back) { ctx.fillStyle = back; ctx.fillRect(0, 0, p, p); }
  ctx.fillStyle = color;
  if (p < 5) ctx.fillRect(0, 0, p - 1, p - 1);
  else { ctx.beginPath(); ctx.arc(p / 2, p / 2, p * 0.43, 0, 7); ctx.fill(); }
  return el;
}

export function darkDots(el, p) {
  const ctx = el.getContext("2d");
  ctx.fillStyle = ctx.createPattern(dot(p, OFF, BACK), "repeat");
  ctx.fillRect(0, 0, el.width, el.height);
  return ctx;
}

// Calls paint(age) some 30 times a second until ms are over. The end comes from a timer, not from the last frame.
export async function run(ms, paint) {
  const start = performance.now();
  let raf = 0, drawn = -100;
  const frame = () => {
    const age = performance.now() - start;
    if (age - drawn >= 30) { drawn = age; paint(Math.min(age, ms)); }
    raf = requestAnimationFrame(frame);
  };
  frame();
  await wait(ms);
  cancelAnimationFrame(raf);
  paint(ms);
}

export const fade = (el, ms) => el.animate([{ opacity: 1 }, { opacity: 0 }], { duration: ms, fill: "forwards", easing: "ease-in" });
const slow = (t) => (t < 0.5 ? 4 * t ** 3 : 1 - (2 - 2 * t) ** 3 / 2);

const STANDS = 2300, SETTLE = 900, SPREAD = 250;

// A new champion over the whole page. words: {head, game, who, score}. land() draws the champion into its list, out of
// sight, and returns {who, score: the two texts' rects, show()}, or null when there is no place to go to on this screen. most:
// the picture's width in its own pixels. inside: the part of the page it takes instead of all of it (PAD-2725).
export async function champion(words, land, most = MOST, inside = null) {
  const over = document.createElement("div"), said = document.createElement("p");
  over.className = "crown-moment";
  said.setAttribute("role", "status");
  const at = inside ? inside.getBoundingClientRect() : { left: 0, top: 0, width: innerWidth, height: innerHeight };
  const w = Math.min(most, Math.round(at.width * (devicePixelRatio || 1))), scale = at.width / w;
  const h = Math.round(at.height / scale), s = scene(words, w, h), page = inside || document.body;
  for (const text of [words.head, words.game, words.who, words.score]) said.append(Object.assign(document.createElement("span"), { textContent: text }));
  said.className = s ? "said" : "";
  over.append(said);
  let to = null;
  try {
    if (!s) {                             // a letter without dots: the words as they are
      page.append(over);
      await wait(FORMED + STANDS);
      to = land();
      if (to) to.show();
      fade(over, 400);
      await wait(400);
      return;
    }
    const { p } = s, under = canvas("", w, h), front = canvas("", w, h), ctx = darkDots(under, p), top = front.getContext("2d");
    const on = dot(p, ON), off = dot(p, OFF, BACK);
    // the last column and row may stick out a little: the lights round the edge stay whole
    const cols = Math.floor(w / p), rows = Math.floor(h / p);
    over.prepend(under, front);
    page.append(over);
    const order = [...s.dots].sort((a, b) => a[2] - b[2]);
    let lit = 0, step = -1, was = [];
    await run(FORMED + STANDS, (age) => {
      for (; lit < order.length && order[lit][2] <= age; lit++) {
        const [x, y, , part] = order[lit];
        (part ? top : ctx).drawImage(on, x * p, y * p);
      }
      const now = Math.floor(age / 130);
      if (now === step) return;
      step = now;
      for (const [x, y] of was) ctx.drawImage(off, x * p, y * p);
      was = edge(cols, rows, step);
      for (const [x, y] of was) ctx.drawImage(on, x * p, y * p);
    });
    to = land();
    if (!to) {
      fade(over, 500);
      await wait(500);
      return;
    }
    // each dot goes from its place in the name or the score to the same place in the list's
    const trips = s.dots.filter((d) => d[3]).map(([x, y, , part]) => {
      const [bx, by, bw, bh] = part === 1 ? s.box.who : s.box.score, r = part === 1 ? to.who : to.score;
      const size = Math.max(1, r.height * 0.6 / bh / scale);
      return [x * p, y * p, (r.left - at.left + (x - bx) / bw * r.width) / scale, (r.top - at.top + r.height * (0.2 + 0.6 * (y - by) / bh)) / scale,
        size, litAt(x - bx, y - by, bw) / REVEAL * SPREAD];
    });
    fade(under, SETTLE * 0.7);
    setTimeout(to.show, SETTLE - 120);
    setTimeout(() => fade(front, 160), SETTLE - 120);
    await run(SETTLE, (age) => {
      top.clearRect(0, 0, w, h);
      for (const [x, y, tx, ty, size, late] of trips) {
        const t = slow(Math.min(1, Math.max(0, (age - late) / (SETTLE - SPREAD - 120)))), px = p + (size - p) * t;
        top.drawImage(on, x + (tx - x) * t, y + (ty - y) * t, px, px);
      }
    });
    await wait(60);
  } finally {
    if (to) to.show();
    over.remove();
  }
}

// A line of dots as wide as its text, with a dark edge of one dot: a small display. Null for a letter without dots.
function strip(text, height) {
  const words = plain(text);
  if (!words || missing(words).length) return null;
  const l = layout(words), p = Math.max(2, Math.min(24, Math.round(height * Math.min(2, devicePixelRatio || 1) / (l.rows + 2))));
  const el = canvas("flight", (l.cols + 2) * p, (l.rows + 2) * p), ctx = darkDots(el, p), on = dot(p, ON);
  for (const [x, y] of l.dots) ctx.drawImage(on, (x + 1) * p, (y + 1) * p);
  return el;
}

// A score leaves one place on the page for another, both given as rects. Done when it is there.
export const FLIGHT = 900;
export async function fly(text, from, to, delay) {
  const el = strip(text, from.height);
  if (!el) return;
  const k = to.height / from.height, w = from.height * el.width / el.height;
  // right edges on right edges, as numbers stand
  el.style.cssText = `left:${from.right - w}px;top:${from.top}px;width:${w}px;height:${from.height}px`;
  document.body.append(el);
  const x = to.right - from.right, y = to.top - from.top, go = `translate(${x}px, ${y}px) scale(${k})`;
  const mid = `translate(${x * 0.45}px, ${y * 0.45 - Math.min(70, innerHeight * 0.06)}px) scale(${1 + (k - 1) * 0.3 + 0.12})`;
  el.animate([{ transform: "none", opacity: 0, easing: "ease-out" }, { transform: "none", opacity: 1, offset: 0.14, easing: "ease-in" },
    { transform: mid, opacity: 1, offset: 0.55, easing: "ease-out" }, { transform: go, opacity: 1 }], { duration: FLIGHT, delay, fill: "both" });
  await wait(delay + FLIGHT);
  fade(el, 180);
  setTimeout(() => el.remove(), 200);
}

export const onScreen = (r) => r.width > 0 && r.top >= 0 && r.bottom <= innerHeight + 1;

// row, about to be taken out of its list, drops out of sight: the one that is out of the best three.
export function leaves(row) {
  const r = row.getBoundingClientRect(), over = document.createElement("div");
  if (!onScreen(r)) return;
  over.className = "gone";
  over.style.cssText = `left:${r.left}px;top:${r.top}px;width:${r.width}px;font-size:${getComputedStyle(row).fontSize}`;
  over.append(row.cloneNode(true));
  document.body.append(over);
  over.animate([{ opacity: 1, transform: "none" }, { opacity: 0, transform: `translateY(${r.height}px)` }], { duration: 450, fill: "forwards", easing: "ease-in" });
  setTimeout(() => over.remove(), 460);
}

// The score text flies from a place on the page to its new row, whose last part shows it; the row is out of sight until then.
export function arrives(row, text, from, delay) {
  const to = row && row.lastElementChild.getBoundingClientRect();
  if (!to || !from || !onScreen(to) || !onScreen(from)) return;
  row.style.visibility = "hidden";
  fly(text, from, to, delay);
  setTimeout(() => {
    row.style.visibility = "";
    row.classList.add("glow");
    setTimeout(() => row.classList.remove("glow"), 1300);
  }, delay + FLIGHT - 20);
}

// A new champion on the stream overlay: one line in box, from the left on and from the left off again.
const LINE = 6000, WIPE = 500;
export async function banner(box, { head, who, score }) {
  const words = [head, who, score].map(plain);
  box.replaceChildren();
  box.hidden = false;
  try {
    const scale = Math.min(2, devicePixelRatio || 1), w = Math.round(box.clientWidth * scale), h = Math.round(box.clientHeight * scale);
    const lines = words.some((x) => missing(x).length) ? null : words.map(layout);
    const gap = 9, need = lines && lines.reduce((n, l) => n + l.cols, 2 * gap), tall = lines && Math.max(...lines.map((l) => l.rows));
    const p = lines ? Math.min(Math.floor(h / (tall + 2)), Math.floor(w / (need + 6))) : 0;
    box.setAttribute("aria-label", words.join(" "));
    if (p < 2) {
      box.append(...words.map((x) => Object.assign(document.createElement("span"), { textContent: x })));
      await wait(LINE);
      return;
    }
    const el = canvas("", w, h), ctx = el.getContext("2d"), rows = Math.floor(h / p), cols = Math.floor(w / p);
    const dark = canvas("", w, h), on = dot(p, ON);
    darkDots(dark, p);
    let x0 = Math.floor((cols - need) / 2);
    const y0 = Math.floor((rows - tall) / 2), dots = [];
    for (const l of lines) {
      for (const [x, y] of l.dots) dots.push([x0 + x, y0 + tall - l.rows + y]);
      x0 += l.cols + gap;
    }
    const timed = dots.map(([x, y]) => [x, y, WIPE * 0.4 + litAt(x, y, cols)]);
    box.append(el);
    const picture = (from, to, age) => {              // the panel between two edges, and its lit dots
      ctx.clearRect(0, 0, w, h);
      if (to <= from) return;
      ctx.drawImage(dark, from, 0, to - from, h, from, 0, to - from, h);
      for (const [x, y, ms] of timed) if (ms <= age && x * p >= from && x * p < to) ctx.drawImage(on, x * p, y * p);
    };
    const col = (t) => Math.round(cols * slow(Math.min(1, t))) * p;
    const edgeAt = (t) => (t >= 1 ? w : col(t));
    await run(WIPE * 0.4 + REVEAL, (age) => picture(0, edgeAt(age / WIPE), age));
    await wait(LINE - WIPE - REVEAL);
    await run(WIPE, (age) => picture(edgeAt(age / WIPE), w, 1e9));
  } finally {
    box.hidden = true;
    box.replaceChildren();
  }
}

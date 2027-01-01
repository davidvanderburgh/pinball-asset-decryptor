// PAD-2760: between games the TV page runs an attract show, as a machine does: "press Start", each champion with their
// photo, today's best, the latest trophies. One dot-matrix panel over the page: the dots of a page light while the last one's go out.
//
// What there is to show, when, and where its dots are come first (plain functions, no page); then the panel.
import { REVEAL, layout, litAt, missing } from "./dots.js";
import { canvas, darkDots, dot, edge, BACK } from "./moments.js";
import { SHADES, shades, wrap } from "./trophymoment.js";

// ---------------------------------------------------------------- when
// look(state, now): true once nobody has played for *after* ms and nothing new came. touch(now): somebody is at the page.
export function quiet({ after = 60000 } = {}) {
  let since = null, had = new Set();
  return {
    look(state, now) {
      const seen = new Set([...state.today.flatMap((g) => g.top.map((p) => "today " + p.id)), ...state.champions.map((c) => "champion " + c.id),
        ...state.trophies.map((x) => "trophy " + x.id), ...state.machines.map((m) => `last ${m.id} ${m.game} ${m.last}`)]);
      const plays = state.machines.some((m) => m.playing) || state.duels.some((d) => d.state === "on");
      if (plays || since === null || [...seen].some((x) => !had.has(x))) since = now;
      had = seen;
      return now - since >= after;
    },
    touch(now) { since = now; },
  };
}

// ---------------------------------------------------------------- what
const TROPHIES = 3;

// The pages in their order, each {id, kind, ...its words}; none when there is nothing to show. words: {start, champion, today,
// trophy: the heads, player(n), digits(score)}.
export function showPages(state, words) {
  const { champions, today, trophies, machines } = state, name = (p) => p.who || words.player(p.player), once = (list) => [...new Set(list)];
  if (!champions.length && !today.length && !trophies.length) return [];
  const last = [champions[0], today[0], trophies[0]].find((x) => x && x.game);
  const games = once(machines.map((m) => m.game)), start = games.length || !last ? games : [last.game];
  return mixed([
    start.map((game) => ({ id: "start " + game, kind: "start", head: words.start, game })),
    champions.map((c) => ({ id: "champion " + c.key, kind: "champion", head: words.champion, game: c.game, who: name(c), score: words.digits(c.score), picture: c.photo || "" })),
    today.map((g) => ({ id: "today " + g.key, kind: "today", head: words.today, game: g.game, top: g.top.slice(0, 3).map((p) => ({ who: name(p), score: words.digits(p.score) })) })),
    trophies.slice(0, TROPHIES).map((x) => ({ id: "trophy " + x.id, kind: "trophy", head: words.trophy, title: x.title, who: x.who, picture: x.picture || "" })),
  ]);
}

// The kinds take turns, each spread over the whole round; one comes twice running only when the others are used up.
function mixed(kinds) {
  const lists = kinds.filter((l) => l.length).map((l) => ({ left: [...l], all: l.length, credit: 0 })), total = lists.reduce((n, l) => n + l.all, 0), out = [];
  for (let was = null; out.length < total;) {
    const rest = lists.filter((l) => l.left.length), most = rest.reduce((a, b) => (b.left.length > a.left.length ? b : a));
    for (const l of rest) l.credit += l.all;
    const may = rest.filter((l) => l !== was), must = most !== was && most.left.length * 2 > total - out.length;
    const next = !out.length ? lists[0] : must ? most : (may.length ? may : rest).reduce((a, b) => (b.credit > a.credit ? b : a));
    next.credit -= total;
    out.push(next.left.shift());
    was = next;
  }
  return out;
}

// ---------------------------------------------------------------- where
const EDGE = 6, GAP = [6, 10], TIGHT = 3;  // dots to the border, and between two texts: at least, at most, and when it is narrow
const tidy = (text) => String(text).replace(/\s+/g, " ").trim().normalize("NFC").toUpperCase();
const wide = (text, s) => (text.length * 6 - 1) * s;
const fits = (room) => Math.floor((room + 1) / 6);
const cut = (text, n) => (text.length <= n ? text : text.slice(0, Math.max(1, n - 2)).trimEnd() + "..");

// every page has the same dots, so one can turn into the next. w, h: the picture's size in its own pixels
export function gridOf(w, h) {
  const p = Math.max(2, Math.floor(w >= h ? Math.min(w / 192, h / 76) : w / 92));
  return { p, cols: Math.floor(w / p), rows: Math.floor(h / p) };
}

// text on at most *most* lines: too long a one ends in two dots, as the page's lists cut theirs
function cutLines(text, room, most) {
  const n = fits(room), lines = wrap(text.split(" ").map((word) => cut(word, n)).join(" "), room, 1);
  return lines.length <= most ? lines : [...lines.slice(0, most - 1), cut(lines.slice(most - 1).join(" ") + "...", n)];
}

// Each text in the biggest letters that leave room for the others: [{lines, s, ...}], or null. A number is never cut.
function column(blocks, room, tall, least) {
  const set = (b, i) => {
    const s = b.sizes[i], lines = wrap(b.text, room, s), good = lines && lines.length <= b.most;
    if (!good && i + 1 < b.sizes.length) return set(b, i + 1);
    if (!good && b.number) {
      const bare = b.text.replace(/\D/g, "");
      return wide(bare, 1) <= room ? { ...b, i, s, lines: [layout(bare)] } : null;
    }
    return { ...b, i, s, lines: (good ? lines : cutLines(b.text, room, b.most)).map(layout) };
  };
  const out = blocks.map((b) => set(b, 0));
  if (out.includes(null)) return null;
  while (out.reduce((n, b) => n + highOf(b), least * (out.length - 1)) > tall) {
    const big = out.filter((b) => b.i + 1 < b.sizes.length).sort((a, b) => b.s - a.s)[0];
    if (!big) return null;
    out[out.indexOf(big)] = set(blocks[out.indexOf(big)], big.i + 1);
  }
  return out;
}
const highOf = (b) => b.lines.reduce((n, l) => n + l.rows * b.s, 0) + (b.lines.length - 1) * 3 * b.s;

// {shade: how bright each dot is, row by row, blink: the dots that go on and off, picture: {x, y, side} or null}, or null when
// the display has no dots for a letter or no room.
export function pageScene(page, { cols, rows }) {
  const texts = [page.head, page.game, page.title, page.who, page.score, ...(page.top || []).flatMap((r) => [r.who, r.score])].filter((x) => x !== undefined);
  if (texts.some((x) => !tidy(x) || missing(tidy(x)).length)) return null;
  const shade = new Uint8Array(cols * rows), blink = [], flat = cols >= rows;
  const put = (l, x0, y0, s, bright, blinks) => {
    for (const [x, y] of l.dots) for (let a = 0; a < s; a++) for (let b = 0; b < s; b++) {
      const at = (y0 + y * s + b) * cols + x0 + x * s + a;
      shade[at] = bright;
      if (blinks) blink.push(at);
    }
  };
  const text = (x, sizes, most, bright, more) => ({ text: tidy(x), sizes, most, bright, ...more });
  // the texts under each other in the middle of a part of the panel, then extra dots for what stands below them
  const stack = (blocks, x0, room, y0, tall, extra = 0, least = GAP[0]) => {
    let set = column(blocks, room, tall - extra, least);
    if (!set) set = column(blocks, room, tall - extra, least = TIGHT);
    if (!set) return null;
    const high = set.reduce((n, b) => n + highOf(b), 0), parts = set.length - 1 + (extra ? 1 : 0);
    const gap = Math.max(least, Math.min(GAP[1], Math.floor((tall - high - extra) / (parts + 1))));
    let y = y0 + Math.max(0, Math.floor((tall - high - extra - gap * parts) / 2));
    for (const b of set) {
      for (const l of b.lines) {
        put(l, x0 + Math.floor((room - wideOf(l, b.s)) / 2), y, b.s, b.bright, b.blink);
        y += (l.rows + 3) * b.s;
      }
      y += gap - 3 * b.s;
    }
    return y;
  };
  const room = cols - 2 * EDGE, tall = rows - 2 * EDGE;
  if (page.kind === "start") {
    const ok = stack([text(page.head, [6, 5, 4, 3, 2, 1], 3, 5, { blink: true }), text(page.game, [2, 1], 2, 4)], EDGE, room, EDGE, tall, 0, 12);
    return ok === null ? null : { shade, blink, picture: null };
  }
  if (page.kind === "today") {
    const t = table(page.top, room, flat);
    if (!t) return null;
    for (const heads of [[2, 1], [1]]) {
      const y = stack([text(page.head, heads, 2, 3), text(page.game, heads, 2, 4)], EDGE, room, EDGE, tall, t.high + GAP[0]);
      if (y === null) continue;
      for (const [words, x, ty, bright] of t.texts) put(layout(words), EDGE + t.left + x, y + ty, t.s, bright);
      return { shade, blink, picture: null };
    }
    return null;
  }
  const words = page.kind === "champion"
    ? [text(page.head, [1], 2, 3), text(page.game, [1], 2, 4), text(page.who, [4, 3, 2, 1], 2, 5), text(page.score, [2, 1], 1, 4, { number: true })]
    : [text(page.head, [1], 2, 3), text(page.title, [2, 1], 3, 5), text(page.who, [2, 1], 2, 4)];
  for (const share of [0.42, 0.33]) {                                   // long words get some of the picture's room
    const side = Math.min(flat ? tall : room, Math.floor((flat ? cols : rows) * share));
    const ok = flat ? stack(words, side + 2 * EDGE, cols - side - 3 * EDGE, EDGE, tall) : stack(words, EDGE, room, side + 2 * EDGE, tall - side - EDGE);
    if (ok !== null) return { shade, blink, picture: { x: flat ? EDGE : Math.floor((cols - side) / 2), y: flat ? Math.floor((rows - side) / 2) : EDGE, side } };
  }
  return null;
}
const wideOf = (l, s) => l.cols * s;

// The places, names and scores of today's best: {s, left, high, texts: [[text, x, y, shade]...]}. A tall panel has the score under
// the name. Null when a score has no room.
function table(top, room, flat) {
  const list = top.map((r) => [tidy(r.who), tidy(r.score)]), score = Math.max(...list.map((r) => r[1].length)), who = Math.max(...list.map((r) => r[0].length));
  for (const s of [2, 1]) {
    const chars = Math.floor((room / s + 1) / 6), most = flat ? chars - score - 4 : chars - 2;
    if (most < (s > 1 ? who : 3) || score > chars) continue;
    const n = flat ? Math.min(chars, 2 + Math.min(who, most) + 2 + score + 2) : chars, width = wide(" ".repeat(n), s), texts = [];
    let y = 0;
    list.forEach(([name, points], i) => {
      const rows = (words) => layout(words).rows * s, bright = i ? 3 : 5, named = cut(name, most), deep = rows(named), low = (deep - 7 * s);
      texts.push([String(i + 1), 0, y + low, 2], [named, 12 * s, y, bright]);
      if (!flat) y += deep + 3 * s;
      texts.push([points, width - wide(points, s), y + (flat ? low : 0), bright]);
      y += (flat ? deep : 7 * s) + 6 * s;
    });
    return { s, left: Math.floor((room - width) / 2), high: y - 6 * s, texts };
  }
  return null;
}

// ---------------------------------------------------------------- the panel
const TURN = 7500, AHEAD = 5000, BLINK = 800, MOST = 1920;              // AHEAD: a picture that is slow to come has this long
export const WIPE = 450;

// The show over the whole page. still(): whether the browser asks for less motion: then a page is there at once and nothing moves.
export function attractShow({ still = () => false, turn = TURN } = {}) {
  let v = null, pages = [];

  function build() {
    const w = Math.min(MOST, Math.round(innerWidth * (devicePixelRatio || 1))), h = Math.round(innerHeight * w / innerWidth), g = gridOf(w, h);
    const box = document.createElement("div"), inner = document.createElement("div"), plain = document.createElement("p"), line = document.createElement("i");
    box.className = "attract";
    box.setAttribute("aria-hidden", "true");                            // it would be read out all evening
    const el = canvas("", w, h), ctx = darkDots(el, g.p), on = SHADES.map((c) => dot(g.p, c, BACK)), px = g.p * innerWidth / w;
    Object.assign(line.style, { backgroundImage: `url(${on[5].toDataURL()})`, backgroundSize: `${px}px ${px}px`, width: px + "px" });
    plain.hidden = true;
    inner.append(el, plain);
    box.append(inner, line);
    return { ...g, box, inner, line, plain, el, ctx, on, lit: new Uint8Array(g.cols * g.rows), todo: [], page: null, ready: null, asked: false, began: 0, turns: 0, step: -1, edge: [], dark: false, blink: [], drawn: 0, raf: 0 };
  }

  const set = (at, shade) => {
    if (v.lit[at] === shade) return;
    v.lit[at] = shade;
    v.ctx.drawImage(v.on[shade], (at % v.cols) * v.p, Math.floor(at / v.cols) * v.p);
  };

  async function prepare(page) {
    const mine = v, s = pageScene(page, v);
    v.asked = true;
    if (s && s.picture) {
      const { x, y, side } = s.picture, pic = await shades(page.picture, side);
      pic.forEach((shade, i) => { s.shade[(y + Math.floor(i / side)) * mine.cols + x + i % side] = shade; });
    }
    if (v === mine) v.ready = { page, s };
  }

  function begin({ page, s }, now) {
    const again = v.page && v.page.id === page.id, to = s ? s.shade : new Uint8Array(v.cols * v.rows), todo = [];
    to.forEach((shade, at) => {
      const ms = litAt(at % v.cols, Math.floor(at / v.cols), v.cols);
      if (again && v.lit[at]) todo.push([ms, at, 0]);                   // the only page there is goes out and comes again
      if (again ? shade : shade !== v.lit[at]) todo.push([ms + (again ? REVEAL / 2 : 0), at, shade]);
    });
    todo.sort((a, b) => a[0] - b[0]);
    Object.assign(v, { page, todo, done: 0, ready: null, asked: false, began: now, blink: s ? s.blink : [], dark: false });
    v.box.dataset.kind = page.kind;
    v.box.dataset.turn = ++v.turns;
    v.plain.hidden = Boolean(s);
    v.plain.replaceChildren(...(s ? [] : [page.head, page.game, page.title, page.who, page.score, ...(page.top || []).map((r) => `${r.who}  ${r.score}`)]
      .filter(Boolean).map((x) => Object.assign(document.createElement("span"), { textContent: x }))));
  }

  // The page after the one that stands, in the list as it is now.
  function following() {
    const at = v.page ? pages.findIndex((p) => p.id === v.page.id) : -1;
    return pages[(at + 1) % pages.length];
  }

  function paint(now) {
    const quietly = still();
    if (v.ready && (!v.page || now - v.began >= turn)) begin(v.ready, now);
    if (!v.page) return;
    const age = now - v.began;
    if (!v.asked && age >= turn - AHEAD) prepare(following());
    for (; v.done < v.todo.length && (quietly || v.todo[v.done][0] <= age); v.done++) set(v.todo[v.done][1], v.todo[v.done][2]);
    const dark = !quietly && age > REVEAL + BLINK && Math.floor((age - REVEAL) / BLINK) % 2 === 1;
    if (dark !== v.dark && v.done === v.todo.length) {
      v.dark = dark;
      for (const at of v.blink) set(at, dark ? 1 : 5);
    }
    const step = quietly ? -1 : Math.floor(now / 130);
    if (step === v.step) return;
    v.step = step;
    for (const [x, y] of v.edge) set(y * v.cols + x, 0);
    v.edge = quietly ? [] : edge(v.cols, v.rows, step);
    for (const [x, y] of v.edge) set(y * v.cols + x, 4);
  }

  // The panel comes in from the left and goes out to the right, a column of lit dots in front.
  function slide(one, [from, to]) {
    one.line.style.left = from ? "auto" : "0";
    one.line.style.right = from ? "0" : "auto";
    const how = { duration: WIPE, easing: "ease-in-out", fill: "forwards" };
    one.box.animate([{ transform: `translateX(${from}%)` }, { transform: `translateX(${to}%)` }], how);
    one.inner.animate([{ transform: `translateX(${-from}%)` }, { transform: `translateX(${-to}%)` }], how);
    one.line.hidden = false;
  }

  function away(one) {
    one.box.remove();
    one.el.width = one.el.height = 0;                                   // the picture's memory, now and not some time
  }

  function open(first, quickly) {
    v = build();
    v.line.hidden = true;
    document.body.append(v.box);
    if (!quickly && !still()) {
      const mine = v;
      slide(v, [-100, 0]);
      setTimeout(() => { mine.line.hidden = v === mine; }, WIPE);
    }
    prepare(first);
    const frame = () => {
      const now = performance.now();
      v.raf = requestAnimationFrame(frame);
      if (now - v.drawn < 30) return;
      v.drawn = now;
      paint(now);
    };
    frame();
  }

  return {
    get on() { return Boolean(v); },
    start(list) { if (!v && list.length) { pages = list; open(list[0]); } },
    // the lists changed: from the next page on
    update(list) { if (list.length) pages = list; },
    // the page has another size
    resize() {
      if (!v) return;
      const page = v.page || pages[0], turns = v.turns;
      cancelAnimationFrame(v.raf);
      away(v);
      open(page, true);
      v.turns = turns;
    },
    // The page is seen again. Gives the ms until all of it is.
    stop(wipe) {
      if (!v) return 0;
      const one = v, slow = wipe && !still();
      cancelAnimationFrame(v.raf);
      v = null;
      if (!slow) { away(one); return 0; }
      slide(one, [0, 100]);
      setTimeout(() => away(one), WIPE);
      return WIPE;
    },
  };
}

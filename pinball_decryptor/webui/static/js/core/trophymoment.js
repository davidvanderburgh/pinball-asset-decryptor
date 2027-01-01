// PAD-2718: somebody earned a trophy. Its picture forms in amber dots beside the words, a gleam goes over it, and it flies
// to its place in the page's list. The TV page and the phone page share it, and the app shows the cup of a trophy that
// has no picture of its own.
//
// Nothing here waits for a frame, as in moments.js.
import { REVEAL, layout, litAt, missing } from "./dots.js";
import { canvas, darkDots, dot, edge, fade, onScreen, run } from "./moments.js";

const wait = (ms) => new Promise((done) => setTimeout(done, ms));
export const SHADES = ["#2b1a09", "#5f3a0f", "#99601a", "#d08322", "#ffa22b", "#ffd08a"], BACK = "#0d0905", GLEAM = "#fff3d6";

// ---------------------------------------------------------------- the cup: 1 to 3 is how bright a dot is
export const CUP = [
  "....333333333333333....",
  "....322222222222221....",
  ".333322222232222221222.",
  ".3..322222232222221..2.",
  ".3..322333333333221..2.",
  ".3..322233333332221..2.",
  ".33.322223333322221.22.",
  "..3332223332333222122..",
  "....322232222232221....",
  ".....3222222222221.....",
  "......32222222221......",
  ".......322222221.......",
  "........3222221........",
  "..........321..........",
  "..........321..........",
  "..........321..........",
  ".........32221.........",
  ".......322222221.......",
  "......33333333333......",
  "......32222222221......",
  "......32222222221......",
  ".....3333333333333.....",
];
const BRIGHT = [0, 2, 3, 5];

// The cup in the middle of a square of side dots: a shade for each, row by row.
export function cupShades(side) {
  const s = Math.max(1, Math.floor((side - 2) / CUP[0].length)), out = new Uint8Array(side * side);
  const x0 = Math.floor((side - CUP[0].length * s) / 2), y0 = Math.floor((side - CUP.length * s) / 2);
  CUP.forEach((row, y) => [...row].forEach((ch, x) => {
    const shade = BRIGHT[Number(ch) || 0];
    if (!shade) return;
    for (let a = 0; a < s; a++) for (let b = 0; b < s; b++) {
      const at = (y0 + y * s + b) * side + x0 + x * s + a;
      if (at >= 0 && at < out.length) out[at] = shade;
    }
  }));
  return out;
}

let cup = "";
// ...as a picture for a list.
export function cupUrl() {
  if (cup) return cup;
  const side = 25, p = 6, el = canvas("", side * p, side * p), ctx = darkDots(el, p), on = SHADES.map((c) => dot(p, c));
  cupShades(side).forEach((shade, i) => { if (shade) ctx.drawImage(on[shade], (i % side) * p, Math.floor(i / side) * p); });
  return (cup = el.toDataURL());
}

// ---------------------------------------------------------------- a picture in six shades
const BAYER = [0, 8, 2, 10, 12, 4, 14, 6, 3, 11, 1, 9, 15, 7, 13, 5];

// rgba: side * side dots of four bytes. The darkest part of the picture is off and the lightest full on, whatever its colours.
export function shadesOf(rgba, side) {
  const light = new Float32Array(side * side), seen = [];
  for (let i = 0; i < light.length; i++) {
    const [r, g, b, a] = rgba.subarray(i * 4, i * 4 + 4);
    light[i] = a < 128 ? -1 : (0.3 * r + 0.59 * g + 0.11 * b) / 255;
    if (a >= 128) seen.push(light[i]);
  }
  seen.sort((a, b) => a - b);
  const low = seen[Math.floor(seen.length * 0.04)] || 0, high = seen[Math.floor(seen.length * 0.96)] || 0;
  const most = SHADES.length - 1;
  return Uint8Array.from(light, (v, i) => {
    if (v < 0) return 0;
    if (high - low < 0.06) return 4;                                     // one colour: its shape is the picture
    const share = Math.min(1, Math.max(0, (v - low) / (high - low))) * most;
    return Math.min(most, Math.floor(share + (BAYER[(Math.floor(i / side) % 4) * 4 + (i % side) % 4] + 0.5) / 16));
  });
}

export async function shades(src, side) {
  if (!src) return cupShades(side);
  try {
    const im = new Image();
    im.src = src;
    await Promise.race([im.decode(), wait(4000).then(() => { throw new Error("slow"); })]);
    const el = canvas("", side, side), ctx = el.getContext("2d"), k = side / Math.max(im.naturalWidth, im.naturalHeight);
    const w = im.naturalWidth * k, h = im.naturalHeight * k;
    ctx.imageSmoothingQuality = "high";
    ctx.drawImage(im, (side - w) / 2, (side - h) / 2, w, h);
    return shadesOf(ctx.getImageData(0, 0, side, side).data, side);
  } catch {
    return cupShades(side);               // gone since, or not on its way: the moment does not wait for it
  }
}

// ---------------------------------------------------------------- where it all stands
// text on lines of at most room dots with letters s dots a dot, null when a word is wider
export function wrap(text, room, s) {
  const lines = [];
  for (const word of text.split(" ")) {
    const wide = (x) => (x.length * 6 - 1) * s;
    if (wide(word) > room) return null;
    const last = lines[lines.length - 1];
    if (last && wide(last + " " + word) <= room) lines[lines.length - 1] = last + " " + word; else lines.push(word);
  }
  return lines;
}

const SIZES = [[2, 3], [2, 2], [1, 3], [1, 2], [1, 1]], EDGE = 6;        // [the trophy's name, the player's]

// {cols, rows, p, side, px, py: the picture's square, dots: [[x, y, ms it lights]...] of the words}, in dots; p is a dot's
// size in the picture's own pixels. A wide screen has the picture on the left, a tall one on top. Null when the display has
// no dots for a letter, or its dots would be too small to read.
export function trophyScene({ head, title, who }, width, height) {
  const text = [head, title, who].map((x) => String(x).replace(/\s+/g, " ").trim());
  if (text.some((x) => !x || missing(x).length)) return null;
  const wide = width >= height;
  for (let want = wide ? 160 : 92; ; want = Math.ceil(want * 1.1)) {
    const p = Math.floor(width / want);
    if (p < 2) return null;
    const cols = Math.floor(width / p), rows = Math.floor(height / p);
    const side = wide ? Math.min(rows - 2 * EDGE, Math.floor(cols * 0.4)) : Math.min(cols - 2 * EDGE, Math.floor(rows * 0.42));
    if (side < 24) continue;
    const room = wide ? cols - side - 3 * EDGE : cols - 2 * EDGE, tall = wide ? rows - 2 * EDGE : rows - side - 3 * EDGE;
    for (const [ts, ws] of SIZES) {
      const blocks = [[text[0], 1, 1, 250], [text[1], ts, 3, 600], [text[2], ws, 2, 1100]].map(([x, s, most, from]) => {
        const lines = wrap(x, room, s);
        return lines && lines.length <= most ? { lines: lines.map(layout), s, from } : null;
      });
      if (blocks.includes(null)) continue;
      const gap = 8, high = (b) => b.lines.reduce((n, l) => n + l.rows * b.s, 0) + (b.lines.length - 1) * 3 * b.s;
      const all = blocks.reduce((n, b) => n + high(b), 0) + gap * (blocks.length - 1);
      if (all > tall) continue;
      const px = wide ? EDGE : Math.floor((cols - side) / 2), py = wide ? Math.floor((rows - side) / 2) : EDGE + Math.floor((tall - all) / 3);
      const x0 = wide ? side + 2 * EDGE : EDGE, dots = [];
      let y = wide ? Math.floor((rows - all) / 2) : py + side + EDGE + Math.floor((rows - py - side - 2 * EDGE - all) / 2);
      for (const { lines, s, from } of blocks) {
        for (const l of lines) {
          const left = x0 + Math.floor((room - l.cols * s) / 2);
          for (const [x, ly] of l.dots) for (let a = 0; a < s; a++) for (let b = 0; b < s; b++) {
            dots.push([left + x * s + a, y + ly * s + b, from + litAt(x * s + a, ly * s + b, l.cols * s)]);
          }
          y += (l.rows + 3) * s;
        }
        y += gap - 3 * s;
      }
      return { cols, rows, p, side, px, py, dots };
    }
  }
}

// ---------------------------------------------------------------- the moment
const FORMED = 1100 + REVEAL, SHINES = 750, STANDS = 2300, SETTLE = 800, MOST = 1920;

// words: {head, title, who, picture: its address, or ""}. land() draws the trophy into the page's list, its picture out of
// sight, and returns {rect: where that is, show()}, or null when it is not on this screen. most: the picture's width in
// its own pixels.
export async function earned(words, land, most = MOST) {
  const w = Math.min(most, Math.round(innerWidth * (devicePixelRatio || 1))), scale = innerWidth / w;
  const s = trophyScene(words, w, Math.round(innerHeight / scale)), pic = s && await shades(words.picture, s.side);
  const over = document.createElement("div"), said = document.createElement("p");
  over.className = "crown-moment";
  said.setAttribute("role", "status");
  for (const text of [words.head, "", words.title, words.who]) said.append(Object.assign(document.createElement("span"), { textContent: text }));
  said.className = s ? "said" : "";
  over.append(said);
  let to = null;
  try {
    if (!s) {                             // a letter without dots: the words as they are
      document.body.append(over);
      await wait(FORMED + STANDS);
      to = land();
      if (to) to.show();
      fade(over, 400);
      await wait(400);
      return;
    }
    const { p, side } = s, under = canvas("", w, Math.round(innerHeight / scale)), ctx = darkDots(under, p);
    const cut = canvas("", side * p, side * p), top = darkDots(cut, p), at = { x: s.px * p * scale, y: s.py * p * scale, d: side * p * scale };
    Object.assign(cut.style, { inset: "auto", left: at.x + "px", top: at.y + "px", width: at.d + "px", height: at.d + "px" });
    const on = SHADES.map((c) => dot(p, c)), full = on[4], off = dot(p, SHADES[0], BACK), gleam = dot(p, GLEAM);
    over.prepend(under, cut);
    document.body.append(over);
    const text = [...s.dots].sort((a, b) => a[2] - b[2]), rise = [];
    // it fills from its foot, like a glass
    pic.forEach((shade, i) => { if (shade) rise.push([i % side, Math.floor(i / side), shade, (1 - i / pic.length) * 900 + Math.random() * 260]); });
    rise.sort((a, b) => a[3] - b[3]);
    const lit = [0, 0], shone = new Set();
    let step = -1, was = [];
    await run(FORMED + STANDS, (age) => {
      for (; lit[0] < text.length && text[lit[0]][2] <= age; lit[0]++) ctx.drawImage(full, text[lit[0]][0] * p, text[lit[0]][1] * p);
      for (; lit[1] < rise.length && rise[lit[1]][3] <= age; lit[1]++) top.drawImage(on[rise[lit[1]][2]], rise[lit[1]][0] * p, rise[lit[1]][1] * p);
      const front = (age - FORMED + 300) / SHINES * 2.3 * side;          // the gleam, from the left top to the right foot
      if (front > 0 && (front < 2.4 * side || shone.size)) {
        rise.forEach((d, i) => {
          const far = front - d[0] - d[1], in_ = far > 0 && far < side * 0.22;
          if (in_ === shone.has(i)) return;
          top.drawImage(in_ ? gleam : on[d[2]], d[0] * p, d[1] * p);
          if (in_) shone.add(i); else shone.delete(i);
        });
      }
      const now = Math.floor(age / 130);
      if (now === step) return;
      step = now;
      for (const [x, y] of was) ctx.drawImage(off, x * p, y * p);
      was = edge(s.cols, s.rows, step);
      for (const [x, y] of was) ctx.drawImage(full, x * p, y * p);
    });
    to = land();
    if (!to || !onScreen(to.rect)) {
      fade(over, 500);
      await wait(500);
      return;
    }
    const { rect } = to, go = `translate(${rect.left - at.x}px, ${rect.top - at.y}px) scale(${rect.width / at.d}, ${rect.height / at.d})`;
    cut.style.transformOrigin = "0 0";
    fade(under, SETTLE * 0.7);
    cut.animate([{ transform: "none" }, { transform: go }], { duration: SETTLE, easing: "cubic-bezier(.5, 0, .2, 1)", fill: "forwards" });
    await wait(SETTLE - 60);
    to.show();
    fade(cut, 220);
    await wait(230);
  } finally {
    if (to) to.show();
    over.remove();
  }
}

// look(list, now): the trophies in list (newest first) that are new since the last look, oldest first. Nothing on the first
// look nor after a gap of a minute: that is old news.
export function trophyNews(gap = 60000) {
  let had = null, at = 0;
  return (list, now) => {
    const fresh = had && now - at <= gap ? list.filter((x) => !had.has(x.id)).reverse() : [];
    had = new Set([...(had || []), ...list.map((x) => x.id)]);
    at = now;
    return fresh;
  };
}

// PAD-2721: how "Cut out the subject" (cutout.js) shows what it made.  A picture: a line of dots runs round the subject, the
// background falls away, the subject settles.  A clip: a strip of its frames fills in while they are cut.
// All of it is only looked at: the picture and the mask that get saved are never drawn on.
import { BACK, ON, canvas, darkDots, dot, run } from "../core/moments.js";

const SPECK = 8, LOOPS = 6;               // cells round the smallest piece that gets a line; how many pieces do

// The closed lines round what is there in *alpha* (0 to 255, cols x rows cells): lists of [x, y], each cell next to the one
// before it, from the top one on, clockwise.  The line lies on the subject's own cells, so one that is cut off by the
// picture's edge is closed too.  Longest first.
export function outlines(alpha, cols, rows) {
  const there = (x, y) => x >= 0 && y >= 0 && x < cols && y < rows && alpha[y * cols + x] >= 128;
  const STEP = [[1, 0], [0, 1], [-1, 0], [0, -1]];                   // right, down, left, up
  const sides = new Map(), at = (x, y) => y * (cols + 1) + x;        // corner -> the cell sides that start there
  const add = (x, y, d, cell) => { const k = at(x, y); if (!sides.has(k)) sides.set(k, []); sides.get(k).push({ x, y, d, cell }); };
  for (let y = 0; y < rows; y++) for (let x = 0; x < cols; x++) {
    if (!there(x, y)) continue;
    const cell = [x, y];
    if (!there(x, y - 1)) add(x, y, 0, cell);
    if (!there(x + 1, y)) add(x + 1, y, 1, cell);
    if (!there(x, y + 1)) add(x + 1, y + 1, 2, cell);
    if (!there(x - 1, y)) add(x, y + 1, 3, cell);
  }
  const take = (k, d) => {                // where two pieces touch at a corner, stay with the piece
    const all = sides.get(k);
    const i = Math.max(0, all.findIndex((s) => s.d === (d + 1) % 4));
    const [s] = all.splice(i, 1);
    if (!all.length) sides.delete(k);
    return s;
  };
  const loops = [];
  while (sides.size) {
    const cells = [], start = sides.keys().next().value;
    let s = take(start, 3);
    for (;;) {
      const last = cells[cells.length - 1];
      if (!last || last[0] !== s.cell[0] || last[1] !== s.cell[1]) cells.push(s.cell);
      const k = at(s.x + STEP[s.d][0], s.y + STEP[s.d][1]);
      if (k === start) break;
      s = take(k, s.d);
    }
    const [a, b] = [cells[0], cells[cells.length - 1]];
    if (cells.length > 1 && a[0] === b[0] && a[1] === b[1]) cells.pop();
    if (cells.length < SPECK) continue;
    const top = cells.reduce((m, c, i) => (c[1] < cells[m][1] ? i : m), 0);
    loops.push([...cells.slice(top), ...cells.slice(0, top)]);
  }
  return loops.sort((p, q) => q.length - p.length).slice(0, LOOPS);
}

// How much of a line is drawn after *age* ms: [first, past the last] of its *n* dots.  It runs round, stays, and goes out the
// way it came.
export const ROUND = 750, FADE = [600, 1250], OUT = [1150, 1500], SETTLE = [1150, 1700], MS = SETTLE[1];
export function lit(age, n) {
  const share = (from, to) => Math.min(1, Math.max(0, (age - from) / (to - from)));
  const slow = (t) => (t < 0.5 ? 2 * t * t : 1 - 2 * (1 - t) ** 2);
  return [Math.floor(n * share(...OUT)), Math.ceil(n * slow(share(0, ROUND)))];
}

// Plays the arrival.  layer: the box over the picture, taken out of sight at the end; was: the canvas in it that shows the
// picture as it was; front: the canvas with the result; mask: the canvas whose see-through part goes.  *over* is called once,
// when it has played or was cut short with the function this returns.
export function arrive({ layer, was, front, mask, over }) {
  let done = false, moves = [];
  const land = () => {
    if (done) return;
    done = true;
    moves.forEach((m) => m.cancel());
    over();
  };
  const scale = Math.min(2, devicePixelRatio || 1), p = Math.max(4, Math.round(6 * scale));
  const w = Math.round(layer.clientWidth * scale), h = Math.round(layer.clientHeight * scale);
  const cols = Math.ceil(w / p), rows = Math.ceil(h / p);
  if (!w || !h) { land(); return land; }
  const small = canvas("", cols, rows), g = small.getContext("2d", { willReadFrequently: true });
  g.imageSmoothingQuality = "high";
  g.drawImage(mask, 0, 0, w / p, h / p);
  const alpha = g.getImageData(0, 0, cols, rows).data.filter((_, i) => i % 4 === 3);
  const loops = outlines(alpha, cols, rows);
  if (!loops.length) { land(); return land; }
  const el = canvas("co-line", w, h), ctx = el.getContext("2d");
  const on = dot(p, ON, BACK), head = dot(p, "#fff3d6", BACK);
  layer.append(el);
  const at = (i) => `${(100 * (Math.min(...loops[0].map((c) => c[i])) + Math.max(...loops[0].map((c) => c[i])) + 1)) / 2 / (i ? h / p : w / p)}%`;
  const move = (what, frames, [from, to], easing) => what.animate(frames, { delay: from, duration: to - from, easing, fill: "both" });
  moves = [move(was, [{ opacity: 1 }, { opacity: 0 }], FADE, "ease-in-out"),
    move(front, [{ transform: "none", transformOrigin: `${at(0)} ${at(1)}` }, { transform: "scale(1.03)", offset: 0.35 },
      { transform: "none", transformOrigin: `${at(0)} ${at(1)}` }], SETTLE, "ease-out")];
  run(MS, (age) => {
    if (done) return;
    ctx.clearRect(0, 0, w, h);
    for (const line of loops) {
      const [from, to] = lit(age, line.length), bright = to < line.length ? to - 6 : line.length;
      for (let i = from; i < to; i++) ctx.drawImage(i >= bright ? head : on, line[i][0] * p, line[i][1] * p);
    }
  }).then(land);
  return land;
}

// ---------------------------------------------------------------- the strip of a clip's frames
// How far the cutter is on the way to the frame of cell *i*, 0 to 1.  want: the frame each cell shows; at: frames done.
export function onTheWay(want, i, at) {
  const from = i ? want[i - 1] + 1 : 0, need = want[i] + 1 - from;
  return Math.min(1, Math.max(0, (at - from) / Math.max(1, need)));
}

// An empty cell: dark dots, the first *share* of them lit, column by column.
const P = 5;
export function drawCell(el, share) {
  const scale = Math.min(2, devicePixelRatio || 1), p = Math.round(P * scale);
  const w = Math.round(el.clientWidth * scale), h = Math.round(el.clientHeight * scale);
  if (!w || !h) return;
  el.width = w;
  el.height = h;
  const ctx = darkDots(el, p), on = dot(p, ON, BACK), rows = Math.ceil(h / p);
  const n = Math.round(share * Math.ceil(w / p) * rows);
  for (let i = 0; i < n; i++) ctx.drawImage(on, Math.floor(i / rows) * p, (i % rows) * p);
}

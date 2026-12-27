// PAD-2551: the moves of "Bring a picture to life", as core/still_clip.py makes them. A view is the piece of the picture
// seen at one moment: [x, y, width, height] in parts of the picture, 0 to 1. Change both files together.

export const AMOUNTS = { gentle: 0.08, medium: 0.18, strong: 0.35 };
export const WAYS = { pan: ["left", "right", "up", "down"], depth: ["in", "left", "right"] };
const DEPTH_PART = 0.5, FAR = 0.35, RAMP = 0.15;

export const clamp = (v, lo, hi) => Math.max(lo, Math.min(hi, v));

export function progress(t, back) {
  if (back) return 0.5 - 0.5 * Math.cos(2 * Math.PI * t);
  const r = RAMP;
  if (t < r) return (t * t) / (2 * r * (1 - r));
  if (t > 1 - r) return 1 - ((1 - t) * (1 - t)) / (2 * r * (1 - r));
  return (t - r / 2) / (1 - r);
}

export const inBox = ([fx, fy], [x, y, w, h]) => [clamp(fx, x, x + w), clamp(fy, y, y + h)];

function closer(box, focus, by) {
  const [x, y, w, h] = box, [fx, fy] = inBox(focus, box), s = 1 - by;
  return [fx - (fx - x) * s, fy - (fy - y) * s, w * s, h * s];
}

// whether the picture goes on past the box for more than a strong pan
export function roomFor(box, way) {
  const size = way === "left" || way === "right" ? box[2] : box[3];
  return 1 - size > AMOUNTS.strong * size;
}

function path([x, y, w, h], way, amount) {
  const side = way === "left" || way === "right";
  let [at, size, across, wide] = side ? [x, w, y, h] : [y, h, x, w];
  let far, lo, k;
  if (amount == null && 1 - size > AMOUNTS.strong * size) { far = 1 - size; lo = 0; k = 1; }
  else {
    const a = amount == null ? AMOUNTS.strong : amount;
    k = Math.min(1, 1 / ((1 + a) * size));
    far = a * size * k;
    lo = clamp(at + size / 2 - (size * k) / 2 - far / 2, 0, Math.max(0, 1 - size * k - far));
  }
  size *= k; across += (wide - wide * k) / 2; wide *= k;
  const ends = way === "left" || way === "up" ? [lo + far, lo] : [lo, lo + far];
  return ends.map((v) => (side ? [v, across, size, wide] : [across, v, wide, size]));
}

const between = (a, b, p) => a.map((v, i) => v + (b[i] - v) * p);

// the view of every layer at t (0 to 1) of the clip, back to front
export function views(spec, t) {
  const { box, move, focus, way } = spec;
  if (move === "still") return [box];
  const p = progress(t, spec.back);
  let amount = AMOUNTS[spec.amount];
  if (move === "zoom_in" || move === "zoom_out") return [closer(box, focus, amount * (move === "zoom_in" ? p : 1 - p))];
  if (move === "pan") return [between(...path(box, way, amount), p)];
  amount *= DEPTH_PART;
  if (way === "in") return [closer(box, focus, amount * FAR * p), closer(box, focus, amount * p)];
  const [a, b] = path(box, way, amount), near = between(a, b, p);
  return [between(between(a, b, 0.5), near, FAR), near];
}

// *spec* with another move: what does not go with it changes too
export function withMove(spec, move) {
  const ways = WAYS[move] || [""];
  return { ...spec, move, way: ways.includes(spec.way) ? spec.way : ways[0], whole: move === "still" && spec.whole,
    amount: move !== "pan" && spec.amount === "all" ? "strong" : spec.amount };
}

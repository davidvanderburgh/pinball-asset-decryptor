// The EQ window's picture in numbers (PAD-2758): what a sound's settings do at every pitch, and the lines that show it.
// The filters are core/audio_eq.py's (response_db, normalize), worked out here so the curve keeps up with the typing;
// tests/test_pad2758_eq_curve.py holds the two together.  The limits and the compressor's numbers come from there too, as
// *draw* (audio_eq.drawing()).

const LOW = 30, HIGH = 18000, STEPS = 240;
// Where a pitch stands across the chart, 0 to 1, and the pitches the curve is worked out at: always the same ones, so a
// change moves each point straight up or down.
export const acrossAt = (f) => Math.log(f / LOW) / Math.log(HIGH / LOW);
export const PITCHES = Array.from({ length: STEPS + 1 }, (_, i) => LOW * (HIGH / LOW) ** (i / STEPS));

// Python's round(): a half goes to the even number.
const round = (v) => { const r = Math.round(v); return Math.abs(v % 1) === .5 && r % 2 ? r - 1 : r; };

// *eq* as the machine gets it: the window holds what has been typed so far, such as a Q of 0 on the way to 0.7.
export function clean(eq, defaults, draw) {
  const out = { ...defaults };
  for (const k of Object.keys(defaults)) {
    const raw = (eq || {})[k];
    if (raw == null || raw === "" || !Number.isFinite(Number(raw))) continue;
    const v = Number(raw), [lo, hi] = draw.limits[k];
    const held = (k === "hp" || k === "lp") && v <= 0 ? 0 : Math.min(hi, Math.max(lo, v));
    out[k] = draw.ints.includes(k) ? round(held) : Math.round(held * 100) / 100;
  }
  return out;
}

// One filter's change at *freqs*, in dB (the RBJ cookbook's formulas, as ffmpeg's filters use them).
function filter(kind, f, g, q, freqs, rate) {
  const w0 = 2 * Math.PI * Math.min(f, rate * .49) / rate, c = Math.cos(w0), al = Math.sin(w0) / (2 * q), A = 10 ** (g / 40);
  const s = 2 * Math.sqrt(A) * al, up = A + 1, dn = A - 1;
  const [b, a] = {
    peak: () => [[1 + al * A, -2 * c, 1 - al * A], [1 + al / A, -2 * c, 1 - al / A]],
    lowshelf: () => [[A * (up - dn * c + s), 2 * A * (dn - up * c), A * (up - dn * c - s)],
      [up + dn * c + s, -2 * (dn + up * c), up + dn * c - s]],
    highshelf: () => [[A * (up + dn * c + s), -2 * A * (dn + up * c), A * (up + dn * c - s)],
      [up - dn * c + s, 2 * (dn - up * c), up - dn * c - s]],
    highpass: () => [[(1 + c) / 2, -(1 + c), (1 + c) / 2], [1 + al, -2 * c, 1 - al]],
    lowpass: () => [[(1 - c) / 2, 1 - c, (1 - c) / 2], [1 + al, -2 * c, 1 - al]],
  }[kind]();
  const size = (k, w) => Math.hypot(k[0] + k[1] * Math.cos(w) + k[2] * Math.cos(2 * w), k[1] * Math.sin(w) + k[2] * Math.sin(2 * w));
  return freqs.map((x) => { const w = 2 * Math.PI * x / rate; return 20 * Math.log10(size(b, w) / size(a, w) + 1e-20); });
}

// What the filters of *n* (clean()'s answer) do at *freqs*, in dB.
export function response(n, freqs, rate) {
  const all = [];
  const add = (...x) => all.push(filter(...x, freqs, rate));
  if (n.hp) add("highpass", n.hp, 0, .707);
  if (n.ls_g) add("lowshelf", n.ls_f, n.ls_g, .707);
  for (const b of ["b1", "b2"]) if (n[`${b}_g`]) add("peak", n[`${b}_f`], n[`${b}_g`], n[`${b}_q`]);
  if (n.hs_g) add("highshelf", n.hs_f, n.hs_g, .707);
  if (n.lp) add("lowpass", n.lp, 0, .707);
  return freqs.map((_, i) => all.reduce((sum, r) => sum + r[i], 0));
}

// How much further down the loudest parts go: the compressor at every pitch, the de-esser at the high ones only.
function held(n, draw) {
  const c = draw.comp[n.comp], far = c ? -c.thr * (1 - 1 / c.ratio) : 0, soft = 10 ** (-draw.deess.cut / 20);
  return PITCHES.map((f) => {
    const r = (f / draw.deess.f) ** 4;                         // the de-esser's crossover
    return far - (n.deess ? 20 * Math.log10((1 + soft * r) / (1 + r)) : 0);
  });
}

// ---------------------------------------------------------------- the lines
const SCALES = [12, 24, 48, 96];
export const GRID = [-48, -24, -12, -6, 0, 6, 12, 24, 48];
// Far outside the chart is as good as further: a filter's floor would otherwise race through on its way.
const inside = (y) => Math.round(Math.max(-1, Math.min(2, y)) * 1e4) / 1e4;
const across = (f) => Math.round(acrossAt(f) * 1e5) / 1e5;

// A sound's tone as the matcher compares it: levelled on its middle, and tilted so that music looks level.
function shape(bands, change, draw) {
  const all = bands.map((b, i) => b + change[i]);
  const mid = all.filter((_, i) => draw.centres[i] >= 200 && draw.centres[i] <= 4000);
  const level = mid.reduce((a, b) => a + b, 0) / mid.length;
  return all.map((v, i) => [across(draw.centres[i]),
    Math.max(0, Math.min(1, inside(.5 - (v - level + 3 * Math.log2(draw.centres[i] / 1000)) / 48)))]);
}

// Every line of the picture as [[x, y], ...] in shares of the chart, y from the top: "curve", "low" (where the loudest
// parts end up), "stock" and "rep" when *tone* has them, and a "g<dB>" for each line of the grid, so a change of scale
// glides with the rest.
export function curveLines(eq, defaults, draw, tone) {
  const n = clean(eq, defaults, draw), makeup = draw.comp[n.comp] ? draw.comp[n.comp].makeup : 0;
  const curve = response(n, PITCHES, draw.rate).map((v) => v + makeup + n.gain);
  const down = held(n, draw), low = curve.map((v, i) => v - down[i]);
  const far = Math.max(Math.max(...curve), -Math.max(...curve), -Math.max(...low));
  const scale = SCALES.find((s) => far < s - .25) || SCALES[SCALES.length - 1];
  const high = (v) => inside(.5 - v / (2 * scale));
  const lines = { curve: curve.map((v, i) => [across(PITCHES[i]), high(v)]), low: low.map((v, i) => [across(PITCHES[i]), high(v)]) };
  for (const g of GRID) lines[`g${g}`] = [[0, high(g)], [1, high(g)]];
  if (tone && tone.stock) lines.stock = shape(tone.stock, tone.stock.map(() => 0), draw);
  if (tone && tone.rep) lines.rep = shape(tone.rep, response(n, draw.centres, draw.rate), draw);
  return lines;
}

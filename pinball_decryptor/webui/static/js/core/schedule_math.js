// The sums behind the schedule pictures (PAD-2615, schedule_art.js): times and days of the year as places on a ring.
// Nothing imported and nothing drawn, so a test can run it under Node.
//
// A span is { s, len } on a ring of n units: minutes of a day (n 1440) or days of a leap year (n 366).

export const DAY = 1440, YEAR = 366;
export const MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
  "November", "December"];
export const MONTH_DAYS = [31, 29, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31];
export const two = (n) => String(n).padStart(2, "0");
export const mod = (v, n) => ((v % n) + n) % n;

export const minutesOf = (text) => { const [h, m] = String(text || "").split(":"); return mod((+h || 0) * 60 + (+m || 0), DAY); };
export const timeOf = (min) => { const m = mod(min, DAY); return `${two(Math.floor(m / 60))}:${two(m % 60)}`; };

export const MONTH_AT = MONTH_DAYS.map((_d, i) => MONTH_DAYS.slice(0, i).reduce((a, b) => a + b, 0));
export const dayOf = (text) => { const [m, d] = text.split("-").map(Number); return MONTH_AT[m - 1] + d - 1; };
export const dateOf = (day) => {
  const at = mod(day, YEAR);
  let m = 11;
  while (MONTH_AT[m] > at) m--;
  return `${two(m + 1)}-${two(at - MONTH_AT[m] + 1)}`;
};
export const sayDate = (text) => { const [m, d] = text.split("-").map(Number); return `${MONTHS[m - 1]} ${d}`; };

// What each setting's two values mean. min and max are the lengths a drag can reach.
//   quiet: the same two times are "never quiet", so a length of 0 and never a whole day
//   play:  the same two times are "no hours limit", so a whole day and never 0
//   dates: both days count, so one day at least
export const KINDS = {
  quiet: { n: DAY, step: 15, min: 0, max: DAY - 1, read: minutesOf, write: timeOf, inclusive: 0 },
  play: { n: DAY, step: 15, min: 1, max: DAY, read: minutesOf, write: timeOf, inclusive: 0 },
  dates: { n: YEAR, step: 1, min: 1, max: YEAR, read: dayOf, write: dateOf, inclusive: 1 },
};

export function spanOf(kind, from, to) {
  const k = KINDS[kind], s = k.read(from);
  const len = mod(k.read(to) - s, k.n) + k.inclusive;
  return { s, len: len < k.min ? k.n : len };
}

// v moved by delta and laid on the step's grid. Less than half a step moves nothing, so a click keeps a typed 22:07.
function moved(v, delta, step) {
  const k = Math.round(delta / step);
  if (!k) return v;
  return (k > 0 ? Math.floor(v / step) : Math.ceil(v / step)) * step + k * step;
}

// The span after its which ("start", "end" or "both") was dragged delta units from where it was, a whole drag at a
// time: an end pulled past the other stops there instead of going round.
export function dragSpan(kind, { s, len }, which, delta) {
  const { n, step, min, max } = KINDS[kind];
  if (which === "both") return { s: mod(moved(s, delta, step), n), len };
  // both handles in one place: the way it is pulled says which one is meant
  if (len === 0 || len === n) {
    const wrong = (which === "start") === (len === 0 ? delta > 0 : delta < 0);
    if (wrong && !KINDS[kind].inclusive) which = which === "start" ? "end" : "start";
  }
  const e = s + len;
  if (which === "end") {
    let to = moved(e, delta, step);
    if (to === e) return { s, len };
    if (to - s < min) to = min ? Math.ceil((s + min) / step) * step : s;
    if (to - s > max) to = max === n ? s + n : Math.floor((s + max) / step) * step;
    return { s, len: to - s };
  }
  let from = moved(s, delta, step);
  if (from === s) return { s, len };
  if (e - from < min) from = min ? Math.floor((e - min) / step) * step : e;
  if (e - from > max) from = max === n ? e - n : Math.ceil((e - max) / step) * step;
  return { s: mod(from, n), len: e - from };
}

// The two values of a dragged span. An end that did not move keeps its own text.
export function valuesOf(kind, span, was) {
  const k = KINDS[kind];
  const from = mod(span.s, k.n), to = mod(span.s + span.len - k.inclusive, k.n);
  return { from: was && k.read(was.from) === from ? was.from : k.write(from),
           to: was && k.read(was.to) === to ? was.to : k.write(to) };
}

// ---- drawing: 0 at the top, clockwise, v out of n
export const spot = (v, n, r, c) => { const a = (v / n) * 2 * Math.PI; return [c + r * Math.sin(a), c - r * Math.cos(a)]; };
export function arcPath(s, len, n, r, c) {
  if (len <= 0) return "";
  const p = (v) => spot(v, n, r, c).map((x) => x.toFixed(2)).join(" ");
  if (len >= n) return `M ${p(s)} A ${r} ${r} 0 1 1 ${p(s + n / 2)} A ${r} ${r} 0 1 1 ${p(s)}`;
  return `M ${p(s)} A ${r} ${r} 0 ${len > n / 2 ? 1 : 0} 1 ${p(s + len)}`;
}
// where on the ring a point (dx, dy) from its middle is
export const ringAt = (dx, dy, n) => mod((Math.atan2(dx, -dy) / (2 * Math.PI)) * n, n);
// the short way round from a to b
export const turn = (a, b, n) => mod(b - a + n / 2, n) - n / 2;
// the parts of a row 0..n a span covers: two when it goes over the end
export const pieces = ({ s, len }, n) => (s + len <= n ? [[s, len]] : [[0, s + len - n], [s, n - s]]);
export const sayLength = (min) => {
  const h = Math.floor(min / 60), m = min % 60;
  return [h && `${h} h`, m && `${m} min`].filter(Boolean).join(" ") || "0 h";
};

// PAD-2477: the sums behind the Change history timeline (shellx_history.js), without a page, so node can test them.
// Points stand at even steps, oldest to newest, in a column of their own per day: a week has points minutes apart and
// nights with none, which real time would pile up at one end of it.

export const PAD = 16;            // room left and right of the days
export const DAY_GAP = 10;
export const MIN_STEP = 14, MAX_STEP = 60;
export const MIN_DAY = 66;        // a day's name fits
export const BAR = 46;            // the tallest bar

// {xs, days: [{day, from, to, x, w}], width, step} of *points* ({day}), oldest first, in *room* px.  Wider than the room
// when they don't fit at MIN_STEP: the track scrolls then.
export function layout(points, room) {
  const days = [];
  points.forEach((p, i) => {
    const last = days[days.length - 1];
    if (last && last.day === p.day) last.to = i; else days.push({ day: p.day, from: i, to: i });
  });
  const wide = (step) => days.reduce((sum, d) => sum + Math.max(MIN_DAY, (d.to - d.from + 1) * step), 0)
    + Math.max(0, days.length - 1) * DAY_GAP + 2 * PAD;
  let step = MIN_STEP;
  for (let s = MAX_STEP; s > MIN_STEP; s -= 1) if (wide(s) <= room) { step = s; break; }
  const xs = [];
  let x = PAD;
  for (const d of days) {
    const n = d.to - d.from + 1;
    d.x = x;
    d.w = Math.max(MIN_DAY, n * step);
    const lead = (d.w - n * step) / 2 + step / 2;
    for (let i = 0; i < n; i++) xs.push(x + lead + i * step);
    x += d.w + DAY_GAP;
  }
  return { xs, days, step, width: Math.max(Math.round(wide(step)), Math.floor(room) || 0) };
}

// The index of the point nearest to *x*; -1 without points.
export function nearest(xs, x) {
  let lo = 0, hi = xs.length - 1;
  while (lo < hi) {
    const mid = (lo + hi) >> 1;
    if (x > (xs[mid] + xs[mid + 1]) / 2) lo = mid + 1; else hi = mid;
  }
  return hi;
}

// The first point of the day before or after the one *i* is in (Page Down / Page Up); the ends stay where they are.
export function dayStep(days, i, by) {
  const at = days.findIndex((d) => i >= d.from && i <= d.to);
  if (at < 0) return i;
  const to = days[Math.max(0, Math.min(days.length - 1, at + by))];
  return to === days[at] ? (by > 0 ? to.to : to.from) : to.from;
}

// How long the playhead runs over *stops* points: a few are quick, a long way is never slow.
export const runMs = (stops) => (stops > 0 ? Math.min(1600, 260 + 75 * stops) : 0);
export const ease = (f) => (f < 0.5 ? 2 * f * f : 1 - 2 * (1 - f) * (1 - f));

// The five colors of the bars: a color for each kind of change would be a rainbow nobody can read.
export const GROUPS = [["sounds", "Sounds"], ["videos", "Videos"], ["pictures", "Images and scenes"], ["text", "Text"],
  ["modes", "Modes and settings"]];
const GROUP_OF = { sounds: "sounds", videos: "videos", images: "pictures", scenes: "pictures", fonts: "pictures",
  colours: "pictures", text: "text", modes: "modes", settings: "modes" };
export const groupOf = (kind) => GROUP_OF[kind] || "modes";

// [{group, h}] bottom up, for a point's kinds ([[kind, how many]]).  By the root of the count: one sound can be seen beside
// five hundred.
export function bar(kinds) {
  const sum = {};
  let all = 0;
  for (const [k, n] of kinds || []) { sum[groupOf(k)] = (sum[groupOf(k)] || 0) + n; all += n; }
  if (!all) return [];
  const h = Math.min(BAR, 8 + 7 * Math.sqrt(all));
  return GROUPS.filter(([g]) => sum[g]).map(([group]) => ({ group, h: Math.max(2, Math.round(h * sum[group] / all)) }));
}

// "Tue 22 Dec" of "Tuesday 22 December 2026"; Today and Yesterday stay.
export function shortDay(day) {
  const m = /^(\p{L}+) (\d+) (\p{L}+) \d{4}$/u.exec(day || "");
  return m ? `${m[1].slice(0, 3)} ${m[2]} ${m[3].slice(0, 3)}` : day;
}

// The revision graph on Extract, what moves in it: only a revision that was not there at the last look, never the whole graph.  The rest makes room,
// its line runs up from the card it was built over, and its dot lands.  The first look at a project stands still.
export function rgNews(was, rows) {
  const keys = rows.map((r) => r.key);
  if (!was) return { keys, fresh: [] };
  if (keys.join() === was.keys.join()) return was;
  return { keys, fresh: rows.filter((r) => r.kind === "rev" && !was.keys.includes(r.key)).map((r) => r.key) };
}

// PAD-2313: a place in a song, or a length of it, as it is typed and shown: 1:05.50, and in a movie 1:35:58.10

// seconds of what was typed ("1:05.5", "65.5", "65,5", "1:35:58.1"), or null when it is not a time
export function parseTime(text) {
  const m = /^(?:(?:(\d+):)?(\d+):)?(\d+(?:[.,]\d*)?|[.,]\d+)$/.exec(String(text).trim());
  if (!m) return null;
  const s = Number(m[3].replace(",", "."));
  if ((m[2] !== undefined && s >= 60) || (m[1] !== undefined && Number(m[2]) >= 60)) return null;
  return Number(m[1] || 0) * 3600 + Number(m[2] || 0) * 60 + s;
}

export function showTime(t) {
  const h = Math.max(0, Math.round(t * 100));
  const s = (((h % 6000) / 100).toFixed(2)).padStart(5, "0"), m = Math.floor(h / 6000);
  return m < 60 ? `${m}:${s}` : `${Math.floor(m / 60)}:${String(m % 60).padStart(2, "0")}:${s}`;
}

// the kept part of a song *total* long, moved to start at *start* with its length kept where there is room
export function startAt(part, start, total, least) {
  const at = Math.max(0, Math.min(start, total - least));
  return { start: at, end: Math.min(total, at + part.end - part.start) };
}

// the kept part made *length* long: it starts earlier when the song ends too soon
export function madeLong(part, length, total, least) {
  const n = Math.max(least, Math.min(length, total));
  const at = Math.min(part.start, total - n);
  return { start: at, end: at + n };
}

// ---- PAD-2728: the beats of a song (seconds, in order) ------------------------------------------------------------------
const REACH = 0.5;     // seconds: further from a beat than this a handle is free (a stretch of the song without any)

// where a handle can land from *lo* to *hi*: the beats, and *ends* (the song's own start or end), in order
const places = (beats, ends, lo, hi) => [...new Set([...beats, ...ends])].filter((b) => b >= lo && b <= hi).sort((a, b) => a - b);

// the place nearest to *t*; *t* itself when there is none in reach
export function nearestBeat(beats, t, lo, hi, ends = []) {
  const at = Math.max(lo, Math.min(t, hi));
  let best = null;
  for (const b of places(beats, ends, lo, hi)) if (best === null || Math.abs(b - at) < Math.abs(best - at)) best = b;
  return best !== null && Math.abs(best - at) <= REACH ? best : at;
}

// *by* places on from *t* (back when negative), no further than the last; *t* itself when there is none that way
export function beatStep(beats, t, by, lo, hi, ends = []) {
  const e = 0.0005, all = places(beats, ends, lo, hi);
  const way = by > 0 ? all.filter((b) => b > t + e) : all.filter((b) => b < t - e).reverse();
  return way.length ? way[Math.min(Math.abs(by), way.length) - 1] : t;
}

// the gap between two beats, as most of them are
export function usualGap(beats) {
  const gaps = beats.slice(1).map((b, i) => b - beats[i]).sort((a, b) => a - b);
  return gaps.length ? gaps[gaps.length >> 1] : 0;
}

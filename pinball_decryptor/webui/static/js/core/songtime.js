// PAD-2313: a place in a song, or a length of it, as it is typed and shown: 1:05.50

// seconds of what was typed ("1:05.5", "65.5", "65,5"), or null when it is not a time
export function parseTime(text) {
  const m = /^(?:(\d+):)?(\d+(?:[.,]\d*)?|[.,]\d+)$/.exec(String(text).trim());
  if (!m) return null;
  const s = Number(m[2].replace(",", "."));
  return m[1] !== undefined && s >= 60 ? null : Number(m[1] || 0) * 60 + s;
}

export function showTime(t) {
  const h = Math.max(0, Math.round(t * 100));
  return `${Math.floor(h / 6000)}:${(((h % 6000) / 100).toFixed(2)).padStart(5, "0")}`;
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

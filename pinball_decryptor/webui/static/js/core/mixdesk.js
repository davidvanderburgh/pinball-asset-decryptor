// PAD-2780 The mix desk's sums, in whole samples: the same as core/mix_desk.py's. The row's are the cutting room's.

import { lengths, starts } from "./cutroom.js";

// Where everything lies, in seconds of the mix. row: {from, to, into} (into: seconds of the crossfade into it). over: {from,
// to, track} (track: the line it is drawn on, so that two at the same time do not hide each other).
export function layout(mix, rate) {
  const whole = (s) => Math.floor(s * rate + 0.5);
  const sums = lengths(mix.parts, rate), at = starts(sums), ends = [];
  const row = mix.parts.map((_p, i) => ({ from: at[i] / rate, to: (at[i] + sums.long[i]) / rate, into: sums.fades[i] / rate }));
  let total = sums.total;
  const over = mix.over.map((p) => {
    const from = whole(p.at), to = from + Math.max(1, whole(p.end - p.start));
    total = Math.max(total, to);
    return { from: from / rate, to: to / rate, track: 0 };
  });
  for (const o of over.slice().sort((a, b) => a.from - b.from)) {
    const free = ends.findIndex((end) => end <= o.from + 1e-6);
    o.track = free < 0 ? ends.length : free;
    ends[o.track] = o.to;
  }
  return { row, over, rowEnd: sums.total / rate, total: total / rate, tracks: ends.length };
}

// the seconds between two marks of a ruler that shows *seconds* with room for *n* marks
export function markStep(seconds, n) {
  return [0.1, 0.2, 0.5, 1, 2, 5, 10, 15, 30, 60, 120, 300, 600].find((s) => seconds / s <= n) || 1800;
}

// the stretch *start* to *end* (seconds) of a sound's levels, for a wave of it alone
export function stretch(data, start, end) {
  const n = data.peaks.length, a = Math.min(n - 1, Math.floor((start / data.seconds) * n));
  return { ...data, peaks: data.peaks.slice(a, Math.max(a + 1, Math.ceil((end / data.seconds) * n))) };
}

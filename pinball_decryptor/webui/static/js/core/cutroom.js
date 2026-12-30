// PAD-2667 The cutting room's sums, in whole frames of the slot: the same as core/cutting_room.py's lengths().

// frames of each part, of the fade into each part, and in all, at *rate* frames a second
export function lengths(parts, rate) {
  const whole = (s) => Math.floor(s * rate + 0.5);
  const long = parts.map((p) => Math.max(1, whole(p.end - p.start)));
  const fades = parts.map(() => 0);
  for (let i = 1; i < parts.length; i++) {
    if (parts[i].join === "fade") fades[i] = Math.max(0, Math.min(whole(parts[i].fade), long[i - 1] - 1 - fades[i - 1], long[i] - 1));
  }
  const sum = (list) => list.reduce((a, b) => a + b, 0);
  return { long, fades, total: sum(long) - sum(fades) };
}

// the frame each part starts on
export function starts({ long, fades }) {
  let at = 0;
  return long.map((n, i) => { const from = at - fades[i]; at = from + n; return from; });
}

export function moved(list, from, to) {
  const out = list.slice(), [one] = out.splice(from, 1);
  out.splice(to, 0, one);
  return out;
}

// The parts made *seconds* long together, as far as that can go: all of them longer or shorter by the same share, and
// what a part cannot give comes from the others, the last one first. *longest(part)*: where its file ends.
export function filled(parts, seconds, rate, longest) {
  const now = lengths(parts, rate), sum = now.long.reduce((a, b) => a + b, 0), goal = Math.round(seconds * rate);
  const share = sum ? (goal + sum - now.total) / sum : 1;
  const out = parts.map((p) => ({ ...p, end: Math.max(p.start + 0.1, Math.min(longest(p), p.start + (p.end - p.start) * share)) }));
  for (let i = out.length - 1; i >= 0; i--) {
    const off = Math.round(seconds * rate) - lengths(out, rate).total, p = out[i];
    if (!off) break;
    out[i] = { ...p, end: Math.max(p.start + 0.1, Math.min(longest(p), p.end + off / rate)) };
  }
  return out;
}

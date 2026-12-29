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

// the parts with the last one made longer or shorter, so that they last *seconds* as far as it can go
export function filled(parts, seconds, rate) {
  if (!parts.length) return parts;
  const p = parts[parts.length - 1];
  const off = seconds - lengths(parts, rate).total / rate;
  const most = p.kind === "picture" ? 600 : p.seconds;
  return [...parts.slice(0, -1), { ...p, end: Math.min(most, Math.max(p.start + 0.1, p.end + off)) }];
}

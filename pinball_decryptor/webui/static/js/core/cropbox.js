// PAD-2344: the box laid over a clip's picture. [x, y, width, height] in parts of the picture, 0 to 1. It always has the
// shape of the slot: its width is its height times *k* (kOf).

const LEAST = 0.05;             // of the picture, either way

export const kOf = (w, h, sw, sh) => (w > 0 && h > 0 && sw > 0 && sh > 0 ? (sw / sh) * (h / w) : 1);

const clamp = (v, lo, hi) => Math.max(lo, Math.min(hi, v));

// the largest box there is, in the middle
export function largest(k) {
  const w = Math.min(1, k), h = Math.min(1, 1 / k);
  return [(1 - w) / 2, (1 - h) / 2, w, h];
}

export function moved([x, y, w, h], dx, dy) {
  return [clamp(x + dx, 0, 1 - w), clamp(y + dy, 0, 1 - h), w, h];
}

// *corner* ("nw", "ne", "sw", "se") pulled by dx, dy; the corner across from it stays where it is
export function pulled([x, y, w, h], corner, dx, dy, k) {
  const left = corner[1] === "w", top = corner[0] === "n";
  const ax = left ? x + w : x, ay = top ? y + h : y;                      // the corner that stays
  const most = Math.min(left ? ax : 1 - ax, (top ? ay : 1 - ay) * k);
  const least = Math.min(most, Math.max(LEAST, LEAST * k));
  const byX = w + (left ? -dx : dx), byY = (h + (top ? -dy : dy)) * k;
  const nw = clamp(Math.abs(byX - w) > Math.abs(byY - w) ? byX : byY, least, most), nh = nw / k;
  return [left ? ax - nw : ax, top ? ay - nh : ay, nw, nh];
}

// where a w x h picture lies in a cw x ch frame when all of it is shown: [x, y, width, height]
export function whole(w, h, cw, ch) {
  const s = Math.min(cw / w, ch / h);
  return [(cw - w * s) / 2, (ch - h * s) / 2, w * s, h * s];
}

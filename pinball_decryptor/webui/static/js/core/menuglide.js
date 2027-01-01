// How the boot menu moves in the Multi-boot tab's preview (PAD-2764): the arithmetic alone, no page.  It is the machine's
// own: the times and the curve are tools/spike2_emu/codeselect/motion.h and motion.c, the lists are scene_row() and
// scene_grow() in codeselect.c, and tests/test_pad2764_menu_motion.py holds the two together.
//
// m is what the menu program wrote with --sheet-out: one picture with every piece in it, and where each goes.  A list is
// [{ from: "sheet" | "load" | "fill", sx, sy, sw, sh, x, y, w, h, a }], drawn in order.

export const MOVE_MS = 170;
export const GROW_MS = 260;
export const LEAD_MS = 16;

export function ease(t) {
  if (t <= 0) return 0;
  if (t >= 1) return 1;
  return 1 - (1 - t) ** 3;
}
const lerp = (a, b, t) => a + (b - a) * t;
const iround = (v) => Math.round(v);

// ------------------------------------------------------------ where the highlight is, in cards (struct motion)
export const rest = (hl) => ({ from: hl, to: hl, t0: 0, on: false });
export const posAt = (v, now) => (v.on ? v.from + (v.to - v.from) * ease((now - v.t0) / MOVE_MS) : v.to);
export const doneAt = (v, now) => !v.on || now - v.t0 >= MOVE_MS;

// The highlight went to card hl.  The move starts from wherever the last one had got to.  A carousel goes the way the
// flipper pointed, past the end too; null when hl is so far off that the machine has no move for it (a click in the list).
export function press(v, m, hl, now) {
  const n = m.menu[2];
  let to = hl;
  if (m.menu[3]) {
    let d = (((hl - v.to) % n) + n) % n;
    if (d > n / 2) d -= n;
    if (Math.abs(d) > 3) return null;
    to = v.to + d;
  }
  return { from: posAt(v, now), to, t0: now - LEAD_MS, on: true };
}

// ------------------------------------------------------------ the row (scene_row)
const piece = (p, x, y, a = 1) => ({ from: "sheet", sx: p[0], sy: p[1], sw: p[2], sh: p[3], x, y, w: p[2], h: p[3], a });

// { list, clips: [{ card, x }] }: everything over the clips, and where each card's clip stands
export function row(m, pos) {
  const [W, , n, carousel] = m.menu;
  const [cw, ch, top, pitch, x0, x1] = m.tile;
  const lo = Math.floor(pos);
  const k0 = carousel ? lo - 2 : 0;
  const k1 = carousel ? lo + 3 : n - 1;
  const list = [], clips = [];
  for (let k = k0; k <= k1; k++) {
    const d = k - pos, a = Math.abs(d);
    const i = ((k % n) + n) % n;
    const x = carousel ? x1 + iround(d * pitch) : x0 + k * pitch;
    if (x >= W || x + cw <= 0) continue;
    const look = (on, al) => list.push(piece([...m.look[on][i], cw, ch], x, top, al));
    look(0, 1);
    clips.push({ card: i, x });
    if (a < 1) look(1, 1 - a);
    // the cards at the edges stand as bare frames: the picture comes in with the card
    if (carousel && a > 1.6) list.push(piece(m.parts.peek, x, top, Math.min(1, (a - 1.6) / 0.4)));
  }
  list.push({ ...piece(m.parts.ring, carousel ? x1 : x0 + iround(pos * pitch), top), ring: true });
  for (const side of ["left", "right"]) {
    const p = m.parts[side];
    if (carousel && p) list.push(piece(p, p[4], p[5]));
  }
  return { list, clips };
}

// ------------------------------------------------------------ START: the card grows into the loading screen (scene_grow)
// a rounded piece at any size: the corners kept, the rest stretched
function nine(p, r, x, y, w, h) {
  const sx = [0, r, p[2] - r, p[2]], sy = [0, r, p[3] - r, p[3]];
  const dx = [x, x + r, x + w - r, x + w], dy = [y, y + r, y + h - r, y + h];
  const out = [];
  for (let j = 0; j < 3; j++) {
    for (let i = 0; i < 3; i++) {
      out.push({ from: "sheet", sx: p[0] + sx[i], sy: p[1] + sy[j], sw: sx[i + 1] - sx[i], sh: sy[j + 1] - sy[j],
                 x: dx[i], y: dy[j], w: dx[i + 1] - dx[i], h: dy[j + 1] - dy[j], a: 1 });
    }
  }
  return out;
}

// hl: the chosen card; b: the page's "black" ({ pic: [x, y, w, h], words, group }); pos: where the row stood at the
// press; t: 0 to 1.  A random card's picture gives way to the picked game's on the way.
export function grow(m, hl, b, pos, t) {
  const [W, H, , carousel] = m.menu;
  const [cw, ch, top, pitch, tx0, tx1, rad, under] = m.tile;
  const k = H / 768, e = ease(t), inn = 1 - 2 * t, over = Math.min(1, 2 * t - 1);
  const x0 = carousel ? tx1 + iround((iround(pos) - pos) * pitch) : tx0 + hl * pitch;
  const rx = iround(lerp(x0, -16 * k, e)), ry = iround(lerp(top, -16 * k, e));
  const rw = iround(lerp(cw, W + 32 * k, e)), rh = iround(lerp(ch, H + 32 * k, e));
  const list = nine(m.parts.body, rad, rx, ry, rw, rh);
  const art = m.art[hl], look = m.look[1][hl];
  const full = !!(art && art[8]);
  if (!full && inn > 0) {
    // the card's own words, on the card's own colour, before the ground covers it
    const tx = Math.trunc(8 * k), ty = under, tw = cw - 2 * tx, th = ch - tx - ty;
    list.push({ from: "sheet", sx: look[0] + tx, sy: look[1] + ty, sw: tw, sh: th, x: rx + Math.trunc((rw - tw) / 2),
                y: iround(lerp(top + ty, top + ty + 60 * k, e)), w: tw, h: th, a: inn });
  }
  const g = Math.trunc(12 * k), gx = Math.max(0, rx + g), gy = Math.max(0, ry + g);
  const gw = Math.min(W, rx + rw - g) - gx, gh = Math.min(H, ry + rh - g) - gy, al = Math.min(1, 1.4 * t);
  if (m.back) list.push({ from: "sheet", sx: m.back[0] + gx, sy: m.back[1] + gy, sw: gw, sh: gh, x: gx, y: gy, w: gw, h: gh, a: al });
  else list.push({ from: "fill", x: gx, y: gy, w: gw, h: gh, a: al });
  if (art) {
    let [sx, sy, sw, sh] = art;
    const [, , , , ax, ay, aw, ah] = art;
    if (full) {
      // the middle of it, as the tile shows it
      if (sw * ah > aw * sh) { const c = (sh * aw) / ah; sx += ((sw - c) / 2) * (1 - e); sw = lerp(c, sw, e); }
      else { const c = (sw * ah) / aw; sy += ((sh - c) / 2) * (1 - e); sh = lerp(c, sh, e); }
    }
    const to = b.pic || [x0 + ax, top + ay, aw, ah];
    const at = { x: iround(lerp(x0 + ax, to[0], e)), y: iround(lerp(top + ay, to[1], e)),
                 w: iround(lerp(aw, to[2], e)), h: iround(lerp(ah, to[3], e)) };
    list.push({ from: "sheet", sx, sy, sw, sh, ...at, a: b.group && !b.pic ? 1 - t : 1 });
    if (b.group && b.pic) list.push({ from: "load", sx: b.pic[0], sy: b.pic[1], sw: b.pic[2], sh: b.pic[3], ...at, a: Math.min(1, t * 1.5) });
    if (full && inn > 0) {
      const c = Math.trunc(7 * k);          // the name over a tile-filling picture
      list.push({ from: "sheet", sx: look[0] + c, sy: look[1] + c, sw: cw - 2 * c, sh: ch - 2 * c, ...at, a: inn });
    }
  }
  if (over > 0) {
    const h = Math.min(H - b.words, Math.trunc(190 * k));
    list.push({ from: "load", sx: 0, sy: b.words, sw: W, sh: h, x: 0, y: b.words, w: W, h, a: over });
  }
  return [...list, ...nine(m.parts.ring, rad, rx, ry, rw, rh)];
}

// Rows of a plain list glide to their new place when its order changes (PAD-2471).
//
// places() before the change, glide() after it.  Positions are the layout's own (offsetTop, in CSS px), so the page's zoom,
// a scrolled list and a glide that is still running don't upset them.  transform and opacity only.
//
// This file imports nothing: the league night page on a TV (static/night) is served on its own and loads it too.
// In the app use MoveList (movelist.js).

const running = new WeakMap();           // row -> { x, y, anim }: the glide it is in

function offset(row) {
  const r = running.get(row);
  const p = r ? r.anim.effect.getComputedTiming().progress : null;
  return p == null ? { x: 0, y: 0 } : { x: r.x * (1 - p), y: r.y * (1 - p) };
}

function spot(row, box) {
  const inside = row.offsetParent === box;         // else both are measured from the same ancestor
  return { x: row.offsetLeft - (inside ? 0 : box.offsetLeft), y: row.offsetTop - (inside ? 0 : box.offsetTop) };
}

// Where each of box's rows is seen now, inside box.  A hidden row has no place.
export function places(box) {
  const at = new Map();
  for (const row of box.children) {
    if (!row.offsetParent) continue;
    const s = spot(row, box), o = offset(row);
    at.set(row, { x: s.x + o.x, y: s.y + o.y });
  }
  return at;
}

// Bring the rows from where they were (places()) to where they are.  A row that wasn't there fades in.  A list that shares
// no row with the one before is another list: nothing moves.  With arrive (PAD-2475) a new row has just been found: it slides
// in from the left, one after the other, in an empty list too.
export const ARRIVE_X = -24, ARRIVE_GAP = 60;         // px, and ms from one new row to the next
export function glide(was, box, { ms, easing, arrive = false }) {
  const rows = [...box.children].filter((row) => row.offsetParent);
  if (!ms || (!arrive && !rows.some((row) => was.has(row)))) return 0;
  let moved = 0, came = 0;
  const now = rows.map((row) => spot(row, box));             // all read before anything is written
  rows.forEach((row, i) => {
    const from = was.get(row), old = running.get(row);
    if (old) { old.anim.cancel(); running.delete(row); }
    if (!from && arrive) {
      row.animate([{ opacity: 0, transform: `translateX(${ARRIVE_X}px)` }, { opacity: 1, transform: "none" }],
        { duration: ms, easing, delay: ARRIVE_GAP * came++, fill: "backwards" });
      return;
    }
    if (!from) {
      row.animate([{ opacity: 0 }, { opacity: 1 }], { duration: ms, easing });
      return;
    }
    const x = from.x - now[i].x, y = from.y - now[i].y;
    if (Math.abs(x) < 1 && Math.abs(y) < 1) return;
    const anim = row.animate([{ transform: `translate(${x}px, ${y}px)` }, { transform: "none" }], { duration: ms, easing });
    running.set(row, { x, y, anim });
    moved++;
  });
  return moved;
}

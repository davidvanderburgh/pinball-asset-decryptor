// PAD-2564: how a picked shot is shown on the playfield picture: which lights are its own, and the ball's way to them
// from the flipper that makes it. Pure, so the tests run it in Node.
//
// pf is what the maker's playfield call answers: inserts [{name, x, y, shots}] and, where the app knows the flippers,
// aim {flippers: {side: [x, y] of the raised tip}, low, from: {route name: side, "" for a shot no known flipper makes}},
// all in the picture's own pixels. PAD-2574: an insert with sw is no light but a switch's place, for a shot without one.

// "Left ramp" is the route left_ramp
export const routeName = (shot) => String(shot || "").toLowerCase().replace(/[^a-z0-9]+/g, "_").replace(/^_+|_+$/g, "");

// Shots by name that no flipper makes, wherever the game puts them: the ball rolls or bounces there by itself
const NOT_AIMED = /return lane|outlane|sling|drain/i;

const dist = (a, b) => Math.hypot(a[0] - b[0], a[1] - b[1]);

// The flipper a shot at x is made from: the one its route names, else the far one of the two at the bottom
export function flipperFor(aim, shot, x) {
  const f = (aim && aim.flippers) || {};
  const named = ((aim && aim.from) || {})[routeName(shot)];
  if (named === "") return null;
  if (named && f[named]) return f[named];
  if (!f.left || !f.right) return null;
  return x < (f.left[0] + f.right[0]) / 2 ? f.right : f.left;
}

// {lamps: every insert of the pick, to: the one the ball rolls to, from: the flipper's tip}. No to and from for a light
// that is no shot's, a shot no flipper makes (a return lane, a slingshot) and a game whose flippers the app doesn't know.
export function aimFor(pf, pick) {
  const ins = (pf && pf.inserts) || [];
  const none = { to: null, from: null };
  if (!pick || !pick.name) return { lamps: [], ...none };
  if (pick.kind !== "shot") return { lamps: ins.filter((i) => i.name === pick.name), ...none };
  const lamps = ins.filter((i) => i.shots.includes(pick.name));
  const aim = pf && pf.aim;
  const up = aim && aim.flippers && !NOT_AIMED.test(pick.name) ? lamps.filter((i) => i.y < aim.low) : [];
  if (!up.length) return { lamps, ...none };
  const from = flipperFor(aim, pick.name, up.reduce((t, i) => t + i.x, 0) / up.length);
  if (!from) return { lamps, ...none };
  const near = [...up].sort((a, b) => dist(from, [a.x, a.y]) - dist(from, [b.x, b.y]));
  // on through the lights that stand in one line up the shot, else to the first the ball meets
  const way = (i) => Math.atan2(i.y - from[1], i.x - from[0]);
  let to = near[0];
  for (const i of near.slice(1)) {
    if (Math.abs(way(i) - way(near[0])) > 0.1) break;
    to = i;
  }
  return { lamps, to, from };
}

// The path's d: nearly straight, as a shot is, leaving the flipper a little steeper than it arrives
export function pathTo(from, to) {
  const r = (v) => Math.round(v * 10) / 10;
  const cx = from[0] + (to.x - from[0]) * 0.4;
  const cy = from[1] + (to.y - from[1]) * 0.5;
  return `M${r(from[0])} ${r(from[1])}Q${r(cx)} ${r(cy)} ${r(to.x)} ${r(to.y)}`;
}

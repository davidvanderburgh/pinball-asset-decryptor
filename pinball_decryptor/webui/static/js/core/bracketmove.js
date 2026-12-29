// The winner of a knockout match travels along its line to the next round (PAD-2614).
//
// moves() says who goes on between two drawings of the bracket, travel() shows it.  The names are already in their new places
// by then: a copy travels, and the name at the end of the line is unseen until the copy is there.  That is done with
// animations only, so a page that is drawn again meanwhile can't leave a name hidden.  Positions are the layout's own
// (offsetTop, in CSS px), so the page's zoom and a scrolled bracket don't upset them.
//
// This file imports nothing: the league night page on a TV (static/night) is served on its own and loads it too.

export const HOP = 1000, ALL = 1300, FADE = 300;     // ms: one trip, all trips one after the other, a line going dark again
const EASE = "cubic-bezier(.45,.05,.3,1)";

// The winner of match i of a round is player i & 1 of match i >> 1 of the next one.  Returns the matches whose winner has just
// gone on.  wave: how many trips have to be over first (two results of one player came together).  Another draw: none.
export function moves(was, now) {
  if (!was || was.length !== now.length || !now.length || was.some((ties, r) => ties.length !== now[r].length)) return [];
  if (now[0].some((tie, i) => tie.players.some((p, j) => p.name !== was[0][i].players[j].name))) return [];
  const out = [];
  for (let r = 0; r + 1 < now.length; r++) {
    now[r].forEach((tie, i) => {
      const at = (rounds) => rounds[r + 1][i >> 1].players[i & 1].name;
      const name = at(now), j = tie.players.findIndex((p) => p.won && p.name === name);
      if (!name || name === at(was) || j < 0) return;
      const first = out.find((m) => m.r === r - 1 && m.i === 2 * i + j);
      out.push({ r, i, j, wave: first ? first.wave + 1 : 0 });
    });
  }
  return out;
}

const flying = new WeakMap();            // box -> the trips under way

function place(el, box) {
  let x = 0, y = 0;
  for (let at = el; at && at !== box; at = at.offsetParent) { x += at.offsetLeft; y += at.offsetTop; }
  return { x, y, w: el.offsetWidth, h: el.offsetHeight };
}

// The corners of a trip: out of the middle of the match, half the gap across, up or down, and into the next match.
export function corners(from, to, next) {
  const x1 = from.x + from.w, y1 = from.y + from.h / 2, y2 = to.y + to.h / 2, half = (to.x - x1) / 2;
  return [[x1, y1], [x1 + half, y1], [x1 + half, y2], [next, y2]];
}

function lengths(points) {
  let sum = 0;
  return points.map(([x, y], k) => (sum += k ? Math.hypot(x - points[k - 1][0], y - points[k - 1][1]) : 0));
}

function svg(tag, set) {
  const el = document.createElementNS("http://www.w3.org/2000/svg", tag);
  for (const k in set) el.setAttribute(k, set[k]);
  return el;
}

// Call it after every drawing, with an empty list too: a trip whose name is gone from the end of its line is dropped.
// box: the positioned element all matches are in.  at(r, i): { tie, names: [el, el] }.  landed(name) at the end of each trip.
export function travel(box, list, at, { still = false, landed = () => {} } = {}) {
  const trips = flying.get(box) || new Set();
  flying.set(box, trips);
  for (const trip of [...trips]) {
    if (!trip.name.isConnected || trip.name.textContent !== trip.text || list.some((m) => m.r === trip.r && m.i === trip.i)) trip.stop();
  }
  if (!list.length) return 0;
  const ends = list.map((m) => at(m.r + 1, m.i >> 1).names[m.i & 1]);
  if (still || !box.offsetParent || !box.animate) { ends.forEach(landed); return 0; }

  const hop = Math.min(HOP, ALL / (1 + Math.max(...list.map((m) => m.wave))));
  const layers = list.map((m, k) => {
    const layer = document.createElement("span"), copy = document.createElement("span");   // no div: the last div is the final
    layer.className = "trip";
    layer.setAttribute("aria-hidden", "true");
    copy.className = "trip-name";
    copy.textContent = ends[k].textContent;
    copy.style.fontSize = getComputedStyle(ends[k]).fontSize;
    copy.style.maxWidth = ends[k].offsetWidth + "px";
    layer.append(copy);
    return { layer, copy };
  });
  const width = box.scrollWidth - 1, height = box.scrollHeight - 1;   // no more than there is, or a scroll bar shows up
  for (const { layer } of layers) {
    layer.style.width = width + "px";
    layer.style.height = height + "px";
  }
  box.append(...layers.map((l) => l.layer));
  const ways = list.map((m, k) => {                          // all read before anything moves
    const here = at(m.r, m.i), w = layers[k].copy.offsetWidth, h = layers[k].copy.offsetHeight;
    const pad = parseFloat(getComputedStyle(layers[k].copy).paddingLeft) || 0;
    const from = place(here.tie, box), to = place(at(m.r + 1, m.i >> 1).tie, box);
    const middle = (el) => { const p = place(el, box); return [p.x + Math.min(w / 2 - pad, p.w / 2), p.y + p.h / 2]; };
    return { w, h, line: corners(from, to, to.x), start: middle(here.names[m.j]), end: middle(ends[k]) };
  });

  list.forEach((m, k) => {
    const { layer, copy } = layers[k], { w, h, line, start, end } = ways[k], name = ends[k];
    const points = [start, ...line, end], far = lengths(points), all = far[far.length - 1] || 1;
    const long = far[4] - far[1], delay = m.wave * hop;
    const path = svg("polyline", { points: line.join(" "), "stroke-dasharray": long, "stroke-dashoffset": long });
    const pic = svg("svg", { width, height });
    pic.append(path);
    layer.prepend(pic);
    const frames = points.map(([x, y], n) => ({ offset: far[n] / all, opacity: 1, transform: `translate(${x - w / 2}px, ${y - h / 2}px)` }));
    const timing = { duration: hop, delay, easing: EASE, fill: "both" };
    const anims = [
      copy.animate([{ ...frames[0], opacity: 0 }, { ...frames[0], offset: 0 }, ...frames.slice(1)], timing),
      path.animate([{ strokeDashoffset: long }, { strokeDashoffset: long, offset: far[1] / all },
        { strokeDashoffset: 0, offset: far[4] / all }, { strokeDashoffset: 0 }], timing),
      pic.animate([{ opacity: 1 }, { opacity: 0 }], { duration: FADE, delay: delay + hop, fill: "forwards" }),
      name.animate([{ opacity: 0 }, { opacity: 0 }], { duration: delay + hop }),
    ];
    const trip = { r: m.r, i: m.i, name, text: name.textContent, stop() {
      trips.delete(trip);
      for (const a of anims) { a.onfinish = null; a.cancel(); }
      layer.remove();
    } };
    anims[0].onfinish = () => { copy.remove(); landed(name); };
    anims[2].onfinish = () => trip.stop();
    trips.add(trip);
  });
  return list.length;
}

// How a chart moves (PAD-2472): it draws in the first time it is seen, and changes into the new numbers after that.
// The Play statistics tab uses it.  Nothing here moves under reduced motion (motion.js dur() is 0 then).
import { useEffect, useLayoutEffect, useRef, useState } from "../vendor/preact-htm.js";
import { dur, still, EASE_OUT } from "./motion.js";

// ---------------------------------------------------------------- lines
// A line is its points [[x, y], ...] from left to right, in shares of the plot (0 to 1), so a plot that changes size is
// not a change of the line.

// How high the line is at *x*: straight between two points, level past its ends.
export function heightAt(pts, x) {
  let lo = 0, hi = pts.length - 1;
  if (x <= pts[0][0]) return pts[0][1];
  if (x >= pts[hi][0]) return pts[hi][1];
  while (hi - lo > 1) {
    const mid = (lo + hi) >> 1;
    if (pts[mid][0] <= x) lo = mid; else hi = mid;
  }
  const [ax, ay] = pts[lo], [bx, by] = pts[hi];
  return ay + (by - ay) * (x - ax) / (bx - ax);
}

// The line on its way from *was* to *now*, *k* from 0 to 1.  They may hold different numbers of games, so the line on the
// way bends wherever either of them does.
export function between(was, now, k) {
  if (k >= 1 || !was || !was.length || !now.length) return now;
  const xs = [...new Set([...was, ...now].map((p) => p[0]))].sort((a, b) => a - b);
  return xs.map((x) => {
    const from = heightAt(was, x);
    return [x, from + (heightAt(now, x) - from) * k];
  });
}

const eased = (t) => 1 - (1 - t) ** 3;

// *lines* ({name: points}) as they are to be drawn now.  A change starts from what is on the screen, so one that comes
// while another is under way doesn't jump.  A line that wasn't there is drawn where it belongs at once.
export function useMorph(lines, token, times = 1) {
  const me = useRef(null);
  const [, draw] = useState(0);
  const key = JSON.stringify(lines);
  if (!me.current) me.current = { key, shown: lines, frame: 0 };
  const m = me.current;
  if (m.key !== key) {
    m.key = key;
    m.ms = dur(token) * times;
    m.from = m.shown;
    if (!m.ms) m.shown = lines;
    else m.shown = mixed(m.from, lines, 0);
  }
  useLayoutEffect(() => {
    if (!m.ms) return undefined;
    let start = null;
    const step = (now) => {
      if (start == null) start = now;
      const t = Math.min(1, (now - start) / m.ms);
      m.shown = mixed(m.from, lines, eased(t));
      if (t < 1) m.frame = requestAnimationFrame(step); else m.ms = 0;
      draw((n) => n + 1);
    };
    m.frame = requestAnimationFrame(step);
    return () => cancelAnimationFrame(m.frame);
  }, [key]);
  return m.shown;
}
const mixed = (from, to, k) => Object.fromEntries(Object.entries(to).map(([n, pts]) => [n, between(from[n], pts, k)]));

// ---------------------------------------------------------------- the first time
// False until a third of the chart can be seen: one further down the page then draws in when it is scrolled to, not before
// anybody looks.
export function useArrive(ref) {
  const [seen, setSeen] = useState(() => still() || typeof IntersectionObserver === "undefined");
  useEffect(() => {
    if (seen || !ref.current) return undefined;
    const o = new IntersectionObserver((all) => {
      const e = all[all.length - 1], page = e.target.closest(".page");
      const most = Math.min(e.boundingClientRect.height, page ? page.clientHeight : Infinity);
      if (e.isIntersecting && e.intersectionRect.height >= most / 3) setSeen(true);
    }, { threshold: Array.from({ length: 51 }, (_, i) => i / 50) });
    o.observe(ref.current);
    return () => o.disconnect();
  }, [seen]);
  return seen;
}

// The first value each name was given.  An element's wait before it comes in must stay as it was: a new one sets off an
// animation that is long over again.
export function useFirst() {
  const had = useRef(new Map()).current;
  return (name, value) => {
    if (!had.has(name)) had.set(name, value);
    return had.get(name);
  };
}

// ---------------------------------------------------------------- bars
// The bars ([data-bar], a name of its own each) inside *ref* grow from nothing when *seen*, and from the width they have
// when *now* changes.  Not a CSS transition: a row that changes places is taken out and put back, which drops those.
export function useBars(ref, seen, now, token, times = 1) {
  const me = useRef({ key: null, was: new Map(), runs: [], grown: false }).current;
  const key = JSON.stringify(now);
  const bars = () => (ref.current ? [...ref.current.querySelectorAll("[data-bar]")] : []);
  const wide = (b) => b.getBoundingClientRect().width;
  // the page still shows the old bars while the new ones are being worked out
  if (me.grown && me.key !== key) me.was = new Map(bars().map((b) => [b.dataset.bar, wide(b)]));
  me.key = key;
  useLayoutEffect(() => {
    const ms = dur(token) * times;
    if (!seen) return;
    const first = !me.grown;
    me.grown = true;
    me.runs.forEach((r) => r.cancel());
    me.runs = [];
    if (!ms) return;
    const all = bars(), to = all.map(wide), rows = new Map();
    all.forEach((b, i) => {
      const from = me.was.get(b.dataset.bar) || 0;
      if (Math.abs(from - to[i]) < .5) return;
      const row = b.parentNode;
      if (!rows.has(row)) rows.set(row, rows.size);
      me.runs.push(b.animate([{ width: `${from}px`, minWidth: 0 }, { width: `${to[i]}px`, minWidth: 0 }],
        { duration: ms, easing: EASE_OUT, delay: first ? Math.min(14, rows.get(row)) * 30 : 0, fill: "backwards" }));
    });
  }, [key, seen]);
}

// PAD-2473: a number counts up to its new value (the scores and points of the League night and phone pages).
//
// This file imports nothing: those pages (static/night, static/phone, static/live) are served on their own and load it.

const STILL = matchMedia("(prefers-reduced-motion: reduce)");

// Returns count(key, el, value, text, still).  value is a BigInt (scores go past what a page's own numbers hold) or null
// for no number, text what el says in the end, format how a value on the way there looks.  The number counts on from what
// is seen under that key now, so a new value in mid-count, or a new element for it, doesn't jump.  A smaller value (a
// correction, a new game) and a still one are there at once.  count.keep(keys) forgets the other keys.
export function counter({ ms, format }) {
  const at = new Map();                   // key -> { el, seen, from, to, text, start }
  let raf = 0;

  const end = (c) => {
    c.start = null;
    c.seen = c.to;
    c.el.textContent = c.text;
    c.el.style.minWidth = "";
  };
  const show = (c) => { c.el.textContent = format(c.seen); };
  // the room of the final number from the start, so what stands beside it stays where it is
  const room = (c) => {
    c.el.textContent = c.text;
    const px = c.el.offsetWidth;
    if (px) c.el.style.minWidth = px + "px";
    show(c);
  };

  function frame() {
    raf = 0;
    const now = performance.now();
    for (const c of at.values()) {
      if (c.start === null) continue;
      const p = Math.min(1, (now - c.start) / ms);
      if (p >= 1) { end(c); continue; }
      const eased = 1 - (1 - p) ** 3;     // fast first: the last digits are read while it slows
      c.seen = c.from + (c.to - c.from) * BigInt(Math.round(eased * 1e6)) / 1000000n;
      show(c);
      raf = raf || requestAnimationFrame(frame);
    }
  }

  function count(key, el, value, text, still) {
    let c = at.get(key);
    if (value === null) {
      at.delete(key);
      el.textContent = text;
      el.style.minWidth = "";
      return;
    }
    if (!c) at.set(key, c = { el, seen: 0n, from: 0n, to: 0n, text: "", start: null });
    const same = c.to === value && c.text === text, other = c.el !== el;
    c.el = el;
    c.text = text;
    if (same && !other) return;
    if (!same) {
      c.to = value;
      if (still || STILL.matches || value <= c.seen) { end(c); return; }
      c.from = c.seen;
      c.start = performance.now();
    } else if (c.start === null) {
      end(c);
      return;
    }
    room(c);
    raf = raf || requestAnimationFrame(frame);
  }
  count.keep = (keys) => { for (const key of at.keys()) if (!keys.has(key)) at.delete(key); };
  return count;
}

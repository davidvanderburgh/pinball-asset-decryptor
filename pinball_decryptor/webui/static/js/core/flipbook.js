// PAD-2499: plays an animation made of single pictures in the page, at its own speed.
//
// images.py anim_play hands over the pictures, each one's place in the animation's own area, and the
// steps [picture, ms].  A pane draws them on a canvas, so a step costs one drawImage and no re-render.
// Both panes run on one clock (the player's), so the original and the replacement stay in step.

import { html, useEffect, useRef, useState, thumbUrl } from "./ui.js";

const HOLD = 700;                  // ms the last picture of a play-once animation stays before it stops
const PIC_W = 640, PIC_H = 360;    // the size the pictures are asked for: enough for the panes

// what each step shows and when it ends; a step's time is never under a millisecond
export function timeline(steps) {
  const ends = [];
  let t = 0;
  for (const [, ms] of steps) { t += Math.max(1, ms); ends.push(t); }
  return { ends, total: t };
}

// the step on screen `ms` after the start, or -1 once a play-once animation is over
export function stepAt(line, ms, loop) {
  if (!line.total) return -1;
  if (ms >= line.total) {
    if (!loop) return ms < line.total + HOLD ? line.ends.length - 1 : -1;
    ms %= line.total;
  }
  let lo = 0, hi = line.ends.length - 1;
  while (lo < hi) {
    const mid = (lo + hi) >> 1;
    if (ms < line.ends[mid]) hi = mid; else lo = mid + 1;
  }
  return lo;
}

function fetchPic(src) {
  return new Promise((done) => {
    const im = new Image();
    im.onload = () => done(im);
    im.onerror = () => done(null);
    im.src = src;
  });
}

// Play / Stop for one animation.  key: what is on show (it stops when that changes); load() gives anim_play's answer
export function useFlipbook(key, load) {
  const [state, setState] = useState("");          // "" | "load" | "play"
  const player = useRef(null);
  const turn = useRef(0);
  const stop = () => { turn.current += 1; player.current = null; setState(""); };
  useEffect(() => stop, [key]);
  const start = async () => {
    const mine = ++turn.current;
    setState("load");
    let a = null;
    try { a = await load(); } catch (e) { /* the page's own error line says it */ }
    if (turn.current !== mine) return;
    if (!a || !a.steps.length) { stop(); return; }
    const url = (f) => (f ? thumbUrl(f[0], PIC_W, PIC_H, f[1]) : "");
    const got = new Map();
    const want = [...new Set(a.pics.flatMap((p) => [url(p.orig), url(p.rep)]).filter(Boolean))];
    // a few at a time: an animation can have hundreds of pictures
    const worker = async () => {
      while (want.length && turn.current === mine) {
        const src = want.shift();
        got.set(src, await fetchPic(src));
      }
    };
    await Promise.all(Array.from({ length: 8 }, worker));
    if (turn.current !== mine) return;
    const pics = a.pics.map((p) => {
      const orig = got.get(url(p.orig)) || null;
      return { box: p.box, orig, rep: got.get(url(p.rep)) || orig };
    });
    player.current = { area: a.area, pics, steps: a.steps, loop: a.loop, line: timeline(a.steps), t0: performance.now(), stop };
    setState("play");
  };
  return { state, player: state === "play" ? player.current : null, toggle: () => (state ? stop() : start()) };
}

// one pane's picture of a playing animation.  side: "orig" | "rep"
export function FlipbookCanvas({ player, side, label }) {
  const ref = useRef(null);
  useEffect(() => {
    const el = ref.current;
    if (!el || !player) return;
    const [aw, ah] = player.area;
    let raf = 0, last = -2;
    const size = () => {
      const pane = el.parentElement;
      const dpr = Math.min(2, window.devicePixelRatio || 1);
      const w = Math.max(20, pane.clientWidth - 8), h = Math.max(20, pane.clientHeight - 8);
      const k = Math.min(w / aw, h / ah);
      el.style.width = `${Math.round(aw * k)}px`;
      el.style.height = `${Math.round(ah * k)}px`;
      el.width = Math.max(1, Math.round(aw * k * dpr));
      el.height = Math.max(1, Math.round(ah * k * dpr));
      last = -2;
    };
    size();
    const ro = typeof ResizeObserver === "undefined" ? null : new ResizeObserver(size);
    if (ro) ro.observe(el.parentElement);
    const cx2 = el.getContext("2d");
    const tick = (now) => {
      const i = stepAt(player.line, Math.max(0, now - player.t0), player.loop);
      if (i < 0) { player.stop(); return; }
      if (i !== last) {
        last = i;
        const p = player.pics[player.steps[i][0]];
        const k = el.width / aw;
        cx2.clearRect(0, 0, el.width, el.height);
        if (p[side]) cx2.drawImage(p[side], p.box[0] * k, p.box[1] * k, p.box[2] * k, p.box[3] * k);
      }
      raf = requestAnimationFrame(tick);
    };
    raf = requestAnimationFrame(tick);
    return () => { cancelAnimationFrame(raf); if (ro) ro.disconnect(); };
  }, [player, side]);
  return html`<canvas ref=${ref} role="img" aria-label=${label}></canvas>`;
}

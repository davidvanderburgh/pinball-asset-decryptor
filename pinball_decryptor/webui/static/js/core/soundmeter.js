// Level bars, a waveform and a steady clock for a sound that is playing (PAD-2302), shared by the Audio tab and the
// video modes' Sound card. The levels are read ahead from the file (core/audio_levels.py) and looked up by the player's
// own time, so nothing here touches how the sound plays. Per-frame drawing goes straight to the elements, not through
// Preact, and every loop ends once there is nothing left to move.

import { html, useEffect, useLayoutEffect, useRef, useState, tip, call, cx } from "./ui.js";
import { useEvent } from "./store.js";

const FALL = 20 / 60;      // a bar falls 20 dB a second (the bar is 60 dB long)
const HOLD = 0.8;          // the peak mark waits this long, in seconds, before it falls too
const MIC_TIP = "How loud the microphone is right now.";
const TIP = "How loud the sound is right now. Two bars are left and right, one bar is a mono sound.";

const still = () => typeof matchMedia === "function" && matchMedia("(prefers-reduced-motion: reduce)").matches;

// ---- the maths (pure: tests/test_pad2302_sound_levels.py runs it in Node) -------------------------------------------
// what Python sent, with its level bytes unpacked
export function openLevels(d) {
  if (!d || !d.levels) return null;
  const s = atob(d.levels), bytes = new Uint8Array(s.length);
  for (let i = 0; i < s.length; i++) bytes[i] = s.charCodeAt(i);
  return { ...d, bytes };
}

// each channel's level at t seconds, 0 (-60 dB or quieter) to 1 (full scale), with the player's gain added
export function levelAt(d, t, gainDb = 0) {
  const ch = (d && d.channels) || 1, out = new Array(ch).fill(0);
  if (!d || !(t >= 0)) return out;
  const i = Math.floor(t * d.rate) * ch;
  for (let c = 0; c < ch; c++) {
    const b = d.bytes[i + c] || 0;
    out[c] = b ? Math.max(0, Math.min(1, b / 255 + gainDb / 60)) : 0;
  }
  return out;
}

// a microphone's peak, 0 to 1 of full scale, as a place on the same bar
export function peakLevel(peak) {
  return peak > 0 ? Math.max(0, Math.min(1, 1 + Math.log10(peak) / 3)) : 0;
}

// one bar's next state: up at once, down steadily, with a mark that stays at the last peak for a moment
export function ballistics(prev, target, dt, eased = true) {
  if (!eased) return { v: target, hold: target, age: 0 };
  const v = Math.max(target, prev.v - FALL * dt);
  if (v >= prev.hold) return { v, hold: v, age: 0 };
  const age = prev.age + dt;
  return { v, hold: age > HOLD ? Math.max(v, prev.hold - FALL * dt) : prev.hold, age };
}

// A player's time, carried forward between its own updates: some web views move currentTime only a few times a second.
// -> the next state; .t is the time to draw
export function clockStep(s, ct, paused, now, end = Infinity) {
  if (paused || !s || s.paused) return { ct, base: ct, at: now, t: Math.min(ct, end), paused };
  const guess = s.base + Math.min(now - s.at, 0.3);       // never far past a player that stalled
  if (ct === s.ct) return { ...s, t: Math.min(Math.max(s.t, guess), end) };
  const off = ct - guess;
  if (Math.abs(off) > 0.15) return { ct, base: ct, at: now, t: Math.min(ct, end), paused };    // a seek, or a loop
  const base = guess + off * 0.2;                         // the player's word, taken in gently
  return { ct, base, at: now, t: Math.min(Math.max(s.t, base), end), paused };
}

export function soundClock(el) {
  let s = null;
  return (end) => {
    s = clockStep(s, el.currentTime, el.paused, performance.now() / 1000, end ?? (el.duration > 0 ? el.duration : Infinity));
    return s.t;
  };
}

// ---- the levels of a file -------------------------------------------------------------------------------------------
const cache = new Map();   // the last few files' answers: "rpc|path|version" -> promise
function fetchLevels(rpc, path, v) {
  const key = `${rpc}|${path}|${v}`;
  let p = cache.get(key);
  if (!p) {
    p = Promise.resolve(call(rpc, path)).then(openLevels).catch(() => null);
    cache.set(key, p);
    if (cache.size > 32) cache.delete(cache.keys().next().value);
  }
  return p;
}
// -> the levels, null when there are none to read, undefined while the answer is on its way
export function useLevels(rpc, path, v) {
  const key = path ? `${path}|${v}` : "";
  const [got, setGot] = useState({ key: "", data: null });
  useEffect(() => {
    if (!path) return undefined;
    let live = true;       // an answer for a sound that has since been swapped is dropped
    fetchLevels(rpc, path, v).then((data) => { if (live) setGot({ key, data }); });
    return () => { live = false; };
  }, [key]);
  return got.key === key ? got.data : undefined;
}

// ---- the parts ------------------------------------------------------------------------------------------------------
// data: useLevels' answer. playing: whether it sounds. time() and gain(): the player's time and its gain in dB.
export function LevelBars({ data, playing, time, gain, quiet }) {
  const root = useRef(null);
  const cur = useRef({}), stop = useRef(() => {});
  cur.current = { data, playing, time, gain };
  const ch = data ? data.channels : 2;
  useEffect(() => {
    const el = root.current;
    if (!el || !playing) return undefined;
    stop.current();          // the last play's bars may still be falling
    let raf = 0, last = 0, bars = [];
    const step = (now) => {
      const c = cur.current, dt = last ? Math.min(0.1, (now - last) / 1000) : 0, eased = !still();
      last = now;
      const want = c.playing && c.data ? levelAt(c.data, c.time(), c.gain ? c.gain() : 0) : [];
      let moving = c.playing;
      [...el.children].forEach((bar, i) => {
        const s = bars[i] = ballistics(bars[i] || { v: 0, hold: 0, age: 0 }, want[i] || 0, dt, eased);
        bar.style.setProperty("--v", s.v.toFixed(3));
        bar.style.setProperty("--hold", s.hold.toFixed(3));
        if (s.hold > 0) moving = true;
      });
      el.classList.toggle("on", moving);
      raf = moving ? requestAnimationFrame(step) : 0;
    };
    raf = requestAnimationFrame(step);
    stop.current = () => cancelAnimationFrame(raf);
    return undefined;      // it runs on after a stop until the bars have fallen
  }, [playing]);
  useEffect(() => () => stop.current(), []);
  return html`<span ref=${root} class=${cx("snd-bars", quiet && "quiet")} role="presentation" ...${tip(TIP)}>
    ${Array.from({ length: ch }, (_, i) => html`<i key=${i}></i>`)}
  </span>`;
}

// One bar for a microphone that is on now: *event* carries its peak about twenty times a second (PAD-2727). It falls back
// to nothing once they stop coming.
export function LiveBars({ event }) {
  const root = useRef(null), now = useRef({ want: 0, at: 0, raf: 0, last: 0, bar: { v: 0, hold: 0, age: 0 } });
  const step = (t) => {
    const s = now.current, el = root.current;
    if (!el) { s.raf = 0; return; }
    s.bar = ballistics(s.bar, t - s.at < 250 ? s.want : 0, s.last ? Math.min(0.1, (t - s.last) / 1000) : 0, !still());
    s.last = t;
    el.style.setProperty("--v", s.bar.v.toFixed(3));
    el.style.setProperty("--hold", s.bar.hold.toFixed(3));
    s.raf = s.bar.hold > 0 || t - s.at < 250 ? requestAnimationFrame(step) : 0;
    if (!s.raf) s.last = 0;
  };
  useEvent(event, (e) => {
    const s = now.current;
    s.want = peakLevel(e.peak); s.at = performance.now();
    if (!s.raf) s.raf = requestAnimationFrame(step);
  });
  useEffect(() => () => cancelAnimationFrame(now.current.raf), []);
  return html`<span class="snd-bars" role="presentation" ...${tip(MIC_TIP)}><i ref=${root}></i></span>`;
}

// The waveform twice, muted and lit; the lit one is cut at the playhead (the --at of a parent, 0 to 1).
export function WaveBand({ data, gain = 0 }) {
  const root = useRef(null);
  useLayoutEffect(() => {
    const box = root.current;
    const paint = () => {
      const w = box.clientWidth, h = box.clientHeight, dpr = window.devicePixelRatio || 1;
      const k = Math.pow(10, (gain || 0) / 20), n = data.peaks.length;
      for (const c of box.children) {
        c.width = Math.round(w * dpr); c.height = Math.round(h * dpr);
        const g = c.getContext("2d");
        g.scale(dpr, dpr);
        g.fillStyle = getComputedStyle(c).color;
        for (let x = 0; x < w; x++) {
          let lo = 0, hi = 0;
          const to = Math.max(Math.floor((x * n) / w) + 1, Math.floor(((x + 1) * n) / w));
          for (let i = Math.floor((x * n) / w); i < to && i < n; i++) { lo = Math.min(lo, data.peaks[i][0]); hi = Math.max(hi, data.peaks[i][1]); }
          const y0 = (h / 2) * (1 - Math.min(1, hi * k)), y1 = (h / 2) * (1 - Math.max(-1, lo * k));
          g.fillRect(x, Math.min(y0, h / 2 - 0.5), 1, Math.max(1, y1 - y0));
        }
      }
    };
    paint();
    const ro = new ResizeObserver(paint);
    ro.observe(box);
    return () => ro.disconnect();
  }, [data, gain]);
  return html`<span ref=${root} class="snd-wave"><canvas></canvas><canvas class="lit"></canvas></span>`;
}

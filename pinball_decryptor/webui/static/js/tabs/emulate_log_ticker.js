// What is playing now, for the Sound and video log (PAD-2722): the bar that runs along a playing row, and a clip's
// picture, which plays while the clip does.
//
// Nothing here runs per frame. Each bar and picture is one browser animation (transform only) started part-way in, at the
// place the sound has really got to: the app sends when a row started, what time it is there, and the game's pauses.

import { html, useEffect, useLayoutEffect, useRef, useState, mediaUrl, cx } from "../core/ui.js";

const CELLS = 24;                        // core/clip_strip.py N
const PIC_W = 45, PIC_H = 25;            // a row's picture, in CSS pixels
const LOOK_BACK = 4000;                  // rows: far more than play within the longest song
const SAMPLES = 20;

// The app's clock as this page knows it. An answer is always a little old when it gets here, so the largest difference of
// the last few is the nearest to the truth.
export function logClock() {
  let diffs = [], pauses = [], since = 0, off = 0, held = false;
  return {
    hear(r, at = Date.now() / 1000) {
      diffs = diffs.slice(1 - SAMPLES).concat(r.now - at);
      const best = Math.max(...diffs);
      if (Math.abs(best - off) > 0.03) off = best;
      pauses = r.pauses || [];
      since = r.since || 0;
      held = pauses.length > 0 && pauses[pauses.length - 1][1] == null;
    },
    paused: () => held,
    since: () => since,
    // what the animations depend on: they are placed again when it changes
    key: () => [off.toFixed(3), pauses.length, held, since].join(),
    // seconds the game has played since *t*
    played(t, at = Date.now() / 1000) {
      const now = held ? pauses[pauses.length - 1][0] : at + off;
      let s = now - t;
      for (let i = pauses.length - 1; i >= 0; i--) {
        const [from, to] = pauses[i];
        if (to == null) continue;
        if (to <= t) break;
        s -= Math.max(0, Math.min(to, now) - Math.max(from, t));
      }
      return Math.max(0, s);
    },
  };
}

// The rows still playing: {i: seconds left}, Infinity for a clip that loops. A clip is over when its place on the screen
// (the video host's channel) is given to another, whatever its length, and a song when the next song starts.
export function playingRows(rows, clock, at) {
  const live = new Map(), taken = new Set();
  for (let k = rows.length - 1; k >= 0 && k >= rows.length - LOOK_BACK; k--) {
    const r = rows[k];
    if (r.t < clock.since()) break;
    if (r.kind === "video") {
      const ch = r.ch == null ? "any" : r.ch;
      if (taken.has(ch)) continue;
      taken.add(ch);
    }
    if (r.song) {
      if (taken.has("song")) continue;
      taken.add("song");
    }
    if (r.unplayed || !(r.secs > 0)) continue;
    const left = r.loop ? Infinity : r.secs - clock.played(r.t, at);
    if (left > 0) live.set(r.i, left);
  }
  return live;
}

// *frames* run over the row's length on *ref*'s element, from where the row has got to
function useRun(ref, r, clock, frames, easing, ready = true) {
  useLayoutEffect(() => {
    const el = ref.current;
    if (!el || !ready) return undefined;
    const a = el.animate(frames, { duration: r.secs * 1000, easing, fill: "both", iterations: r.loop ? Infinity : 1 });
    a.currentTime = clock.played(r.t) * 1000;
    if (clock.paused()) a.pause();
    return () => a.cancel();
  }, [r.i, r.secs, clock.key(), ready]);
}

const FILL = [{ transform: "scaleX(0)" }, { transform: "scaleX(1)" }];
export function RowBar({ r, clock }) {
  const ref = useRef(null);
  useRun(ref, r, clock, FILL, "linear");
  return html`<span class=${cx("elog-bar-run", "is-" + r.kind)} ref=${ref} aria-hidden="true"></span>`;
}

// Pictures are asked for two at a time, the ones of playing clips first: each may start an ffmpeg, and a burst of clips
// must not start a pile of them beside the game.
const AT_ONCE = 2;
let busy = 0;
const waiting = [];
const loaded = new Map();                // address -> {w, h}, or null when there is no picture
function pump() {
  while (busy < AT_ONCE && waiting.length) {
    const k = Math.max(0, waiting.findIndex((x) => x.first));
    const { url, done } = waiting.splice(k, 1)[0];
    if (loaded.has(url)) { done(loaded.get(url)); continue; }
    busy += 1;
    const im = new Image();
    const end = (size) => {
      busy -= 1;
      loaded.set(url, size);
      done(size);
      pump();
    };
    im.onload = () => end({ w: im.naturalWidth, h: im.naturalHeight });
    im.onerror = () => end(null);
    im.src = url;
  }
}
function usePicture(url, first) {
  const [got, setGot] = useState(null);  // {url, size}
  useEffect(() => {
    if (!url) return undefined;
    if (loaded.has(url)) { setGot({ url, size: loaded.get(url) }); return undefined; }
    const job = { url, first, done: (size) => { if (job) setGot({ url, size }); } };
    waiting.push(job);
    pump();
    return () => {
      const k = waiting.indexOf(job);
      if (k >= 0) waiting.splice(k, 1);
      job.done = () => {};
    };
  }, [url]);
  return got && got.url === url ? got.size : null;
}

const SHEET = [{ transform: "translateX(0)" }, { transform: "translateX(-100%)" }];
export function ClipPic({ root, r, live, clock }) {
  const at = mediaUrl(root + "/" + r.rel).replace("/media?", "/clip?") + `&w=${PIC_W * 2}&h=${PIC_H * 2}`;
  const still = usePicture(at, false);
  const sheetUrl = live ? `${at}&strip=1&d=${r.secs}` : "";
  const sheet = usePicture(sheetUrl, true);
  const ref = useRef(null);
  useRun(ref, r, clock, SHEET, `steps(${CELLS})`, !!(live && sheet));
  const scale = sheet ? Math.min(PIC_H / sheet.h, PIC_W * CELLS / sheet.w) : 0;
  return html`<span class="elog-pic" aria-hidden="true">${live && sheet
    ? html`<span class="elog-cell" style=${`width:${sheet.w / CELLS * scale}px;height:${sheet.h * scale}px`}><img
        ref=${ref} src=${sheetUrl} alt="" style=${`width:${sheet.w * scale}px;height:${sheet.h * scale}px`} /></span>`
    : still ? html`<img class="elog-still" src=${at} alt="" />` : null}</span>`;
}

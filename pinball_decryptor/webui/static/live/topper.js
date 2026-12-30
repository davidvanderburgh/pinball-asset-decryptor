// PAD-2669: the topper screen. It plays the waiting clip over and over, a moment's clip once as the app tells of it, then
// the waiting clip again. The app picks the clips (core/topper.py); here is only what plays now.
//
// It runs for days: there are two <video> elements for ever, the one not shown lets go of its clip, and a clip that stops
// moving or can't be played never leaves the screen stuck.
import { $, t, say, follow } from "./live.js";

const PICTURE_MS = 8000;            // a moment's picture stays this long
const OLD_S = 5;                    // a moment that is older has passed
const FADE_MS = 200;                // as in topper.css
const LOAD_MS = 6000, STUCK_MS = 5000;
const AHEAD_BYTES = 150e6, ONE_BYTES = 60e6;    // fetched ahead: so much in all, and of one clip

const layers = [...document.querySelectorAll(".layer")].map((el) => ({
  el, video: el.querySelector("video"), img: el.querySelector("img"), clip: null }));
let front = 0;                      // the layer that is shown
let turn = 0;                       // counts what was asked to play: a clip that loads late knows it is not wanted any more
let now = null;                     // {clip, moment}: what is shown or loading
let wait = null, sound = false, mutedByBrowser = false, any = true;
let timer = 0;
const seen = new Set();

// ---- the clips, fetched ahead so they start at once and go on while the app is away
const kept = new Map();             // id -> a blob's address
const failed = new Set();           // ids that did not play from a blob, or did not fit
const address = (clip) => kept.get(clip.id) || `/live/clip/${clip.id}`;

let ahead = [], fetching = false;
async function fetchAhead() {
  if (fetching) return;
  fetching = true;
  try {
    for (;;) {
      let room = AHEAD_BYTES;
      const want = ahead.filter((c) => !failed.has(c.id) && c.size <= ONE_BYTES && (room -= c.size) >= 0);
      const using = new Set([...want.map((c) => c.id), ...layers.map((l) => l.clip && l.clip.id)]);
      for (const [id, url] of kept) if (!using.has(id)) { URL.revokeObjectURL(url); kept.delete(id); }
      const next = want.find((c) => !kept.has(c.id));
      if (!next) return;
      const res = await fetch(`/live/clip/${next.id}`);
      if (!res.ok) { failed.add(next.id); continue; }
      kept.set(next.id, URL.createObjectURL(await res.blob()));
    }
  } catch { /* the app is away: the next state starts it again */ } finally { fetching = false; }
}

// ---- one clip on the screen
function empty(layer) {
  layer.clip = null;
  layer.el.className = "layer";
  layer.video.pause();
  if (layer.video.hasAttribute("src")) { layer.video.removeAttribute("src"); layer.video.load(); }
  layer.img.removeAttribute("src");
}

async function start(video) {
  video.muted = !sound || mutedByBrowser;
  try { await video.play(); } catch (e) {
    if (e.name !== "NotAllowedError" || video.muted) return;
    mutedByBrowser = true;          // it wants a tap on the page first
    video.muted = true;
    try { await video.play(); } catch { /* the look below notices that it stands still */ }
  }
}

function ready(layer, clip) {
  return new Promise((done) => {
    const el = clip.kind === "video" ? layer.video : layer.img;
    const good = clip.kind === "video" ? "loadeddata" : "load";
    const end = (ok) => { clearTimeout(late); el.removeEventListener(good, yes); el.removeEventListener("error", no); done(ok); };
    const yes = () => end(true), no = () => end(false), late = setTimeout(no, LOAD_MS);
    el.addEventListener(good, yes);
    el.addEventListener("error", no);
    el.dataset.clip = clip.id;      // the proofs look at it
    el.src = address(clip);
    if (clip.kind === "video") el.load();
  });
}

async function play(clip, moment) {
  const mine = ++turn, layer = layers[1 - front];
  clearTimeout(timer);
  now = { clip, moment };
  empty(layer);
  if (!clip) {                      // nothing to wait with: black
    layers[front].el.className = "layer";
    timer = setTimeout(() => empty(layers[front]), FADE_MS);
    return;
  }
  layer.clip = clip;
  layer.video.loop = !moment;
  layer.el.className = "layer " + clip.kind;
  let ok = await ready(layer, clip);
  if (mine !== turn) return;
  if (!ok && kept.has(clip.id)) {   // not every TV plays a clip that was fetched ahead
    failed.add(clip.id);
    URL.revokeObjectURL(kept.get(clip.id));
    kept.delete(clip.id);
    ok = await ready(layer, clip);
    if (mine !== turn) return;
  }
  if (!ok) {
    if (moment) return void play(wait, false);
    timer = setTimeout(() => play(wait, false), 5000);
    return;
  }
  if (clip.kind === "video") await Promise.race([start(layer.video), new Promise((done) => setTimeout(done, 1000))]);
  if (mine !== turn) return;
  const old = layers[front];
  front = 1 - front;
  old.el.style.zIndex = 0;          // the new one fades in over it, so there is no dip to black between two clips
  layer.el.style.zIndex = 1;
  layer.el.classList.add("up");
  old.video.muted = true;
  setTimeout(() => { if (layers[front] !== old && turn === mine) empty(old); }, FADE_MS + 40);
  if (moment && clip.kind === "picture") timer = setTimeout(() => play(wait, false), PICTURE_MS);
}

for (const layer of layers) {
  layer.video.addEventListener("ended", () => {
    if (layer === layers[front] && now && now.moment && layer.clip === now.clip) play(wait, false);
  });
}

// a clip that stands still (the network went, the browser gave up on it): on with it, else the waiting clip from its start
let at = -1, still = 0;
setInterval(() => {
  const layer = layers[front], v = layer.video;
  if (document.hidden || !now || layer.clip !== now.clip || !layer.clip || layer.clip.kind !== "video") { still = 0; return; }
  if (v.currentTime !== at) { at = v.currentTime; still = 0; return; }
  still += 1000;
  if (still === 2000) start(v);
  if (still >= STUCK_MS) { still = 0; play(wait, false); }
}, 1000);
document.addEventListener("visibilitychange", () => { if (!document.hidden && layers[front].clip && layers[front].clip.kind === "video") start(layers[front].video); });

// a tap: the whole screen, and the sound a browser holds back until then
document.addEventListener("click", () => {
  const root = document.documentElement, full = root.requestFullscreen || root.webkitRequestFullscreen;
  if (full && !document.fullscreenElement) Promise.resolve(full.call(root)).catch(() => {});
  mutedByBrowser = false;
  layers[front].video.muted = !sound;
});

// ---- what the app tells
const same = (a, b) => (a && a.id) === (b && b.id);
function draw(state) {
  ahead = state.ahead;
  any = state.any;
  if (sound !== state.sound) { sound = state.sound; layers[front].video.muted = !sound || mutedByBrowser; }
  const changed = !same(wait, state.wait);
  wait = state.wait;
  const fresh = state.moments.filter((m) => !seen.has(m.id));
  seen.clear();
  for (const m of state.moments) seen.add(m.id);
  const next = fresh.filter((m) => m.age < OLD_S).pop();
  if (next) play(next.clip, true);
  else if (!now || (changed && !now.moment)) play(wait, false);
  say($("empty"), any ? "" : t("Nothing to play yet. Pick a clip for the topper screen in the app."));
  fetchAhead();
}
follow(draw, () => {}, "/live/topper" + location.search);

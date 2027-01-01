// What Save a video shows while it works (PAD-2763): the picture of the game being filmed, the game's line with the
// replay's place on it, the two steps, and at the end the finished video. The state is webui/emulate_clip.py's
// mreplay.clip; every maker's card has it through ClipPart (mreplay_shared.js).

import { html, useEffect, useRef, useState, cx, mediaUrl, tip, Icon, Note, Progress } from "../core/ui.js";
import { t } from "../core/i18n.js";
import { layout, missing } from "../core/dots.js";
import { loadCss } from "../core/loadcss.js";

loadCss("/static/css/tabs/mreplay_film.css");

const calm = () => matchMedia("(prefers-reduced-motion: reduce)").matches;
const LOOK = 180;                 // ms from one picture shown to asking for the next: the recorder keeps 5 a second
const AHEAD = 900;                // ms the line runs on by itself after the last word from the replay

const clock = (ms) => {
  const s = Math.max(0, Math.round((ms || 0) / 1000));
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
};

/** Where the line stands dt ms after it stood at shown. target: where the replay is now, speed: how fast it goes.
 *  It runs with the replay and makes up a difference in about a fifth of a second, and it never runs back. */
export function follow(shown, target, speed, dt) {
  if (shown === null) return target;
  const run = shown + speed * dt;
  return Math.max(shown, run + (target - run) * (1 - Math.exp(-dt / 200)));
}

// A film's countdown leader on a dot-matrix display: there until the first picture of the game is.
function Leader({ words }) {
  const ref = useRef(null);
  useEffect(() => {
    const el = ref.current, ctx = el.getContext("2d"), P = 5, W = 112, H = 63, still = calm();
    el.width = W * P; el.height = H * P;
    const says = t(words), grid = missing(says).length ? null : layout(says);
    const letters = new Set(grid && grid.cols <= W - 4 ? grid.dots.map(([x, y]) =>
      `${Math.floor((W - grid.cols) / 2) + x},${H - 10 - (grid.rows - 7) + y}`) : []);
    const cx0 = (W - 1) / 2, cy0 = 25, R = 20;
    const draw = (turn) => {
      const css = getComputedStyle(el);
      const on = css.getPropertyValue("--dmd-on"), off = css.getPropertyValue("--dmd-off");
      const half = css.getPropertyValue("--dmd-half");
      ctx.fillStyle = css.getPropertyValue("--dmd-back");
      ctx.fillRect(0, 0, el.width, el.height);
      for (let y = 0; y < H; y++) for (let x = 0; x < W; x++) {
        const dx = x - cx0, dy = y - cy0, r = Math.hypot(dx, dy);
        const a = (Math.atan2(dx, -dy) / (2 * Math.PI) + 1) % 1;        // 0 at the top, clockwise
        const hand = Math.abs(a - turn) * 2 * Math.PI * r < 0.8 && r < R;
        const ring = Math.abs(r - R) < 0.55 || Math.abs(r - R + 4) < 0.55;
        const cross = y <= cy0 + R + 2 && (Math.abs(dy) < 0.5 || Math.abs(dx) < 0.6) && r > R + 2;
        ctx.fillStyle = letters.has(`${x},${y}`) || ring || hand ? on : (r < R - 4 && a < turn) || cross ? half : off;
        ctx.beginPath(); ctx.arc((x + 0.5) * P, (y + 0.5) * P, P * 0.4, 0, 7); ctx.fill();
      }
    };
    if (still) { draw(0.25); return undefined; }
    const from = performance.now();
    draw(0);
    const beat = setInterval(() => { if (!document.hidden) draw(((performance.now() - from) / 2000) % 1); }, 66);
    return () => clearInterval(beat);
  }, [words]);
  return html`<canvas class="mrf-leader" ref=${ref} aria-hidden="true"></canvas>`;
}

/** The picture: a leader, the game being filmed, the video being drawn. */
function Live({ c }) {
  const ref = useRef(null), now = useRef(c);
  const [seen, setSeen] = useState(-1);               // the take whose picture is up
  now.current = c;
  const moving = (c.state === "replay" || c.state === "draw") && !c.stopping;
  useEffect(() => {
    if (!moving) return undefined;
    let gone = false, timer = 0, n = 0, had = "";
    const look = async () => {
      const at = now.current, path = at.pic;
      // while it films it is one file, written over and over; the drawn ones each have a name of their own
      if (path && !document.hidden && (at.state === "replay" || path !== had)) {
        try {
          const im = new Image();
          im.src = `${mediaUrl(path)}&n=${at.take}.${++n}`;
          await im.decode();
          const el = ref.current;
          if (gone || !el || now.current.take !== at.take) throw new Error("late");
          if (el.width !== im.naturalWidth || el.height !== im.naturalHeight) {
            el.width = im.naturalWidth; el.height = im.naturalHeight;
          }
          el.getContext("2d").drawImage(im, 0, 0);
          had = path;
          setSeen(at.take);
        } catch { /* caught while it was being replaced: the next one */ }
      }
      if (!gone) timer = setTimeout(look, LOOK);
    };
    look();
    return () => { gone = true; clearTimeout(timer); };
  }, [moving]);
  // the video's first drawn picture takes a second: the last one filmed stays up until then
  const up = seen === c.take || (c.state === "draw" && seen >= 0);
  return html`<div class=${cx("mrf-film", c.stopping && "still")}>
    <canvas ref=${ref} class="mrf-pic" style=${up ? "" : "visibility:hidden"} role="img"
      aria-label=${c.state === "draw" ? "The video being drawn" : "The game being filmed"}></canvas>
    ${up || c.stopping ? null : html`<${Leader} words="Getting ready" />`}
    ${c.rec ? html`<span class="mrf-rec"><i></i>REC</span>` : null}
  </div>`;
}

/** The finished video, in the place of the picture. */
function Finished({ c }) {
  const ref = useRef(null);
  const [on, setOn] = useState(false), [bad, setBad] = useState(false);
  const src = `${mediaUrl(c.path)}&v=${c.ver || 0}`;
  useEffect(() => { setOn(false); setBad(false); }, [src]);
  if (bad) return html`<${Note}>The video cannot play inside the app on this computer. Open video plays it in your own player.<//>`;
  return html`<div class="mrf-film">
    <video key=${src} ref=${ref} class="mrf-pic" src=${src} controls=${on} playsinline preload="auto"
      aria-label="The finished video" onPlay=${() => setOn(true)} onError=${() => setBad(true)}></video>
    ${on ? null : html`<button type="button" class="mrf-play" aria-label="Play the video"
      onClick=${() => { const p = ref.current && ref.current.play(); if (p) p.catch(() => setOn(true)); }}>
      <span><${Icon} name="play" /></span></button>`}
  </div>`;
}

export function Film({ c }) {
  if (c.state === "replay" || c.state === "draw") return html`<${Live} c=${c} />`;
  return c.state === "done" && c.path ? html`<${Finished} c=${c} />` : null;
}

/** The whole game as a line: its balls, its biggest scores, the chosen part, and where the replay is in it.
 *  part: [from, to] in ms, the one picked while nothing is being made. */
export function FilmTrack({ c, part }) {
  const tl = c.tl || { balls: [], big: [] };
  const live = (c.state === "replay" || c.state === "draw") && c.at_ms != null;
  const whole = Math.max(1, (c.length || 0) * 1000, ...tl.balls.map((b) => b[1]));
  const at = (ms) => `${Math.max(0, Math.min(100, (ms / whole) * 100)).toFixed(3)}%`;
  const line = useRef(null), says = useRef(null), ends = useRef(null);
  const last = useRef({ take: -1, shown: null, at: 0, speed: 0, when: 0 });
  const [passed, setPassed] = useState(-1);
  const m = last.current;
  if (live && m.take !== c.take) Object.assign(m, { take: c.take, shown: null });
  if (live && (m.at !== c.at_ms || m.speed !== c.speed || m.shown === null)) {
    Object.assign(m, { at: c.at_ms, speed: c.speed || 0, when: performance.now() });
  }
  const stops = [...tl.balls.map((b) => b[1]), ...tl.big.map((b) => b[0])].sort((x, y) => x - y);
  const key = stops.join();
  useEffect(() => {
    if (!live) { m.shown = null; setPassed(-1); return undefined; }
    const still = c.stopping || calm();
    let frame = 0, before = performance.now();
    const place = (now) => {
      const target = m.at + (still ? 0 : Math.min(AHEAD, Math.max(0, now - m.when)) * m.speed);
      // no more word from the replay: the line waits where it is
      const speed = now - m.when > AHEAD ? 0 : m.speed;
      m.shown = Math.min(c.part ? c.part[1] : whole, still ? (m.shown === null || !c.stopping ? target : m.shown)
        : follow(m.shown, target, speed, Math.min(200, Math.max(0, now - before))));
      before = now;
      if (line.current) line.current.style.left = at(m.shown);
      if (says.current) {
        // the time stays inside the line's ends and takes the place of the one it would run into
        const share = Math.max(0, Math.min(1, m.shown / whole));
        says.current.textContent = clock(m.shown);
        says.current.style.transform = `translateX(${(-100 * share).toFixed(1)}%)`;
        if (ends.current) ends.current.className = cx("mrf-ends", share < 0.1 && "no-first", share > 0.9 && "no-last");
      }
      setPassed(stops.filter((s) => s <= m.shown).length);
      if (!still) frame = requestAnimationFrame(place);
    };
    place(before);
    return () => cancelAnimationFrame(frame);
  }, [live, c.take, c.stopping, key, whole, calm() ? c.at_ms : 0]);
  const lit = (ms) => live && passed > 0 && ms <= stops[passed - 1];
  const many = new Set(tl.balls.map((b) => b[3])).size > 1;
  const span = c.part || part;
  const ball = ([from, to, n, player, points]) => {
    const name = !n ? "Last ball" : many ? `Ball ${n}, player ${player}` : `Ball ${n}`;
    return html`<span class=${cx("mrf-ball", lit(to) && "lit")} style=${`left:${at(from)};width:${at(to - from)}`}
      ...${tip(points ? `${name}: ${points.toLocaleString("en-US")} points` : name)}><b>${name}</b></span>`;
  };
  return html`<div class="mrf-track">
    <div class="mrf-balls">${tl.balls.map(ball)}</div>
    <div class="mrf-rail">
      ${span && span[1] > span[0] ? html`<span class="mrf-part" style=${`left:${at(span[0])};width:${at(span[1] - span[0])}`}
        ...${tip(`The video: ${clock(span[0])} to ${clock(span[1])}`)}></span>` : null}
      ${tl.big.map(([ms, player, points]) => html`<span class=${cx("mrf-big", lit(ms) && "lit")} style=${`left:${at(ms)}`}
        ...${tip(many ? `${clock(ms)}, player ${player}: ${points.toLocaleString("en-US")} points`
          : `${clock(ms)}: ${points.toLocaleString("en-US")} points`)}></span>`)}
      ${live ? html`<i class=${cx("mrf-line", c.rec && "rec")} ref=${line}><em class="notr" ref=${says}></em></i>` : null}
    </div>
    <div class="mrf-ends small muted notr" ref=${ends}><span>0:00</span><span>${clock(whole)}</span></div>
  </div>`;
}

/** The bar, in its two steps. */
export function FilmSteps({ c }) {
  const draw = c.state === "draw";
  const busy = c.frac == null, pct = (c.frac || 0) * 100;
  return html`<div class="mrf-steps">
    <div class=${cx("mrf-step", !draw && "on")}><span class="small">1. Play the game again</span>
      <${Progress} busy=${!draw && busy && !c.stopping} pct=${draw ? 100 : pct} /></div>
    <div class=${cx("mrf-step", draw && "on")}><span class="small">2. Draw the video</span>
      <${Progress} busy=${draw && busy && !c.stopping} pct=${draw ? pct : 0} /></div>
  </div>`;
}

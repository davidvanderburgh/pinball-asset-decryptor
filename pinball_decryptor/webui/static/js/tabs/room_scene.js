// PAD-2616: the room on the Room lights page: a pinball machine at night, a floor lamp and a shelf with a light strip, on a
// dot-matrix display. What the lights show is room_light.js's; this draws it.
import { html, useRef, useEffect, useState, Button, Note, call } from "../core/ui.js";
import { still } from "../core/motion.js";
import { RoomLight, shown } from "./room_light.js";

export const W = 176, H = 80;                       // the display's dots
const WALL = [30, 146], TOP = 7, FLOOR = 55;        // the back wall
const LAMP = [37, 25], SHELF = [118, 143, 30];

// ---- the room, once: how much of the light each dot gives back, how much of it reaches there, and what glows by itself
let room = null;
function build() {
  const alb = new Float32Array(W * H), lit = new Float32Array(W * H), own = new Float32Array(W * H * 3);
  const glass = new Float32Array(W * H);            // the lamps themselves
  const put = (x, y, a) => { if (x >= 0 && y >= 0 && x < W && y < H) alb[y * W + x] = a; };
  const box = (x0, y0, x1, y1, a) => { for (let y = y0; y <= y1; y++) for (let x = x0; x <= x1; x++) put(x, y, typeof a === "function" ? a(x, y) : a); };
  const slope = (y0, y1, l0, l1, r0, r1, a) => { for (let y = y0; y <= y1; y++) { const t = (y - y0) / Math.max(1, y1 - y0);
    box(Math.round(l0 + (l1 - l0) * t), y, Math.round(r0 + (r1 - r0) * t), y, a); } };
  const glow = (x, y, r, g, b) => { const i = (y * W + x) * 3; own[i] = r; own[i + 1] = g; own[i + 2] = b; };
  // the walls, the ceiling and the floor
  for (let y = 0; y < H; y++) for (let x = 0; x < W; x++) {
    const dx = x < WALL[0] ? WALL[0] - x : x > WALL[1] ? x - WALL[1] : 0;
    const ceil = y < TOP - dx * 0.24, floor = y > FLOOR + dx * 0.82;
    put(x, y, ceil ? 0.3 : floor ? ((x + Math.floor((y - FLOOR) / 4) * 9) % 18 === 0 || (y - FLOOR) % 4 === 0 ? 0.3 : 0.44)
      : dx ? 0.5 : 0.66);
    if (!ceil && !floor && Math.abs(y - (FLOOR + dx * 0.82)) < 1.6) put(x, y, 0.95);        // the skirting board
  }
  // the rug
  for (let y = 60; y < H; y++) for (let x = 0; x < W; x++) {
    const d = ((x - 88) / 46) ** 2 + ((y - 71) / 8.5) ** 2;
    if (d < 1) put(x, y, d > 0.86 ? 0.8 : d > 0.66 ? 0.32 : 0.56);
  }
  // a picture, and the window with the night behind it
  box(51, 15, 65, 33, 0.95); box(52, 16, 64, 32, 0.2);
  for (const [x, y] of [[55, 20], [61, 18], [58, 23], [54, 27], [62, 26], [63, 30]]) { put(x, y, 0.9); glow(x, y, 0.13, 0.15, 0.24); }
  box(58, 16, 58, 32, 0.95); box(52, 24, 64, 24, 0.95);
  // the shelf
  box(SHELF[0], SHELF[2], SHELF[1], SHELF[2] + 1, 0.9);
  const books = [[119, 9, .9], [121, 8, .5], [123, 10, .75], [126, 7, .4], [128, 9, .85]];
  for (const [x, h, a] of books) box(x, SHELF[2] - h, x + 1, SHELF[2] - 1, a);
  box(134, 24, 140, 25, 0.95); box(135, 26, 139, 27, 0.95); box(137, 28, 137, 28, 0.9); box(135, 29, 139, 29, 0.9);        // a cup
  // an armchair
  box(120, 45, 144, 60, (x, y) => (y < 47 && (x < 122 || x > 142) ? 0.6 : 0.52)); box(124, 56, 140, 63, 0.72); box(118, 52, 123, 67, 0.62);
  box(141, 52, 146, 67, 0.62); box(124, 64, 140, 67, 0.4); box(119, 68, 120, 69, 0.2); box(144, 68, 145, 69, 0.2);
  // the floor lamp
  box(37, 30, 37, 66, 0.8); box(33, 67, 41, 68, 0.7);
  // the machine: its back box, the playfield under glass, the cabinet's front and the legs
  box(71, 12, 105, 36, 0.62); box(73, 14, 103, 27, 0.12); box(73, 29, 103, 35, 0.06);
  slope(37, 57, 74, 69, 102, 107, 0.55); slope(38, 56, 76, 72, 100, 104, 0.1);
  box(69, 58, 107, 67, 0.7); box(83, 60, 93, 67, 0.22); box(85, 62, 86, 64, 0.8); box(90, 62, 91, 64, 0.8);
  box(70, 68, 72, 76, 0.75); box(104, 68, 106, 76, 0.75);
  // what the machine shows by itself: the back glass, its display and the inserts
  for (let y = 14; y <= 27; y++) for (let x = 73; x <= 103; x++) {
    const d = Math.hypot(x - 88, (y - 22) * 1.5), a = Math.atan2(y - 22, x - 88), ray = Math.sin(a * 8) > 0.2;
    if (d < 6) glow(x, y, 0.95, 0.62, 0.16);
    else if (ray) glow(x, y, 0.5, 0.13, 0.12); else glow(x, y, 0.2, 0.05, 0.2);
  }
  const SAYS = ["11101010010110001001000100", "10101011010101010101000100", "11101010110110011101000100", "10001010010101010101000100", "10001010010110010101110111"];
  SAYS.forEach((row, r) => [...row].forEach((c, i) => { if (c === "1") glow(75 + i, 30 + r, 1, 0.56, 0.12); }));
  const inserts = [[88, 40, 1, .2, .1], [82, 42, .1, .8, .3], [94, 42, .1, .8, .3], [79, 45, .2, .4, 1], [97, 45, .2, .4, 1], [85, 46, 1, .75, .1],
    [91, 46, 1, .75, .1], [88, 49, 1, .2, .1], [80, 50, .9, .9, .9], [96, 50, .9, .9, .9], [84, 53, .9, .5, .1], [92, 53, .9, .5, .1]];
  for (const [x, y, r, g, b] of inserts) { glow(x, y, r, g, b); glow(x + 1, y, r * .8, g * .8, b * .8); }
  for (const [x0, d] of [[82, 1], [94, -1]]) for (let i = 0; i < 4; i++) put(x0 + i * d, 54 + (i >> 1), 0.95);
  // how far the light reaches
  for (let y = 0; y < H; y++) for (let x = 0; x < W; x++) {
    const under = y > FLOOR, dy = y - LAMP[1];
    let v = 1.5 / (1 + (Math.hypot(x - LAMP[0], dy * (under ? 0.8 : 1.15)) / 19) ** 2);
    if (y > 28 && y < FLOOR && Math.abs(x - LAMP[0]) < (y - 24) * 0.75) v *= 1.18;                  // the cone under the shade
    const sx = Math.max(SHELF[0] - x, 0, x - SHELF[1]);
    const sy = y - SHELF[2] - 1;
    if (sy > 0) v += 1.3 / (1 + ((Math.hypot(sx, sy)) / 11) ** 2); else v += 0.35 / (1 + (Math.hypot(sx, sy) / 9) ** 2);
    if (x > 74 && x < 114 && y > 68) v *= 0.45;                                                     // the machine's own shadow
    if (x > 105 && x < 113 && y > 12 && y < 68) v *= 0.62;
    lit[y * W + x] = v + 0.12;
  }
  for (let y = 18; y <= 29; y++) { const w = 4 + Math.round((y - 18) * 0.36); for (let x = 37 - w; x <= 37 + w; x++) glass[y * W + x] = y > 27 ? 1.5 : 1.15; }
  for (let x = SHELF[0] + 1; x < SHELF[1]; x++) glass[(SHELF[2] + 2) * W + x] = x % 2 ? 1.6 : 0.9;
  return { alb, lit, own, glass };
}

// The dots of the room under a light of *rgb* (0..1) at *level* (0..100), into *data* (RGBA)
export function dots(data, rgb, level) {
  room = room || build();
  const { alb, lit, own, glass } = room, k = Math.pow(Math.max(0, level) / 100, 0.75) * 1.25;
  const NIGHT = [0.05, 0.06, 0.11], hot = Math.max(0, k - 0.8) * 0.5;
  for (let i = 0; i < W * H; i++) for (let c = 0; c < 3; c++) {
    const l = alb[i] * (NIGHT[c] + rgb[c] * k * lit[i]) + own[i * 3 + c] + glass[i] * (rgb[c] * (0.25 + k) + hot);
    data[i * 4 + c] = Math.round(Math.round((1 - Math.exp(-1.35 * l)) * 30) * 8.5);        // a display has steps, not every shade
    data[i * 4 + 3] = 255;
  }
}

function paint(canvas, kept, light) {
  const dpr = window.devicePixelRatio || 1;
  const cell = Math.max(4, Math.ceil(canvas.parentElement.clientWidth * dpr / W));
  if (canvas.width !== W * cell) {
    Object.assign(canvas, { width: W * cell, height: H * cell });
    kept.mask = null;
  }
  if (!kept.small) { kept.small = Object.assign(document.createElement("canvas"), { width: W, height: H }); kept.image = new ImageData(W, H); }
  const g = canvas.getContext("2d");
  if (!kept.mask) {                     // the dark between the dots
    const one = Object.assign(document.createElement("canvas"), { width: cell, height: cell }), m = one.getContext("2d");
    m.fillStyle = "rgba(8,7,10,.86)";
    m.fillRect(0, 0, cell, cell);
    m.globalCompositeOperation = "destination-out";
    m.beginPath(); m.arc(cell / 2, cell / 2, cell * 0.44, 0, 7); m.fill();
    kept.mask = g.createPattern(one, "repeat");
  }
  dots(kept.image.data, light.rgb, light.level);
  kept.small.getContext("2d").putImageData(kept.image, 0, 0);
  g.imageSmoothingEnabled = false;
  g.drawImage(kept.small, 0, 0, canvas.width, canvas.height);
  g.fillStyle = kept.mask;
  g.fillRect(0, 0, canvas.width, canvas.height);
}

// What shows, in the list's own words: [the moment, its look, how bright]
function says(moments, light) {
  const m = moments.find((x) => x.key === light.key);
  if (!m) return "No game|Your lights as they always are|";
  return `${m.name}|${(m.looks.find((l) => l[0] === m.look) || ["", ""])[1]}|${m.level}%`;
}

const FOLLOWS = "The room follows the game in the emulator.";
function Follow({ room: r, busy }) {
  if (!r || !r.emu) return null;
  if (!r.up) return html`<div class="rl-room-row">
    <${Button} size="sm" icon="play" busy=${r.busy} disabled=${r.busy || !!busy} title="Starts the game in the emulator. The room then changes with it, as your lights would."
      onClick=${() => call("network.room_start")}>Play the game and watch the room<//>
    ${r.note ? html`<span class="small muted" role="status">${r.note}</span>` : null}</div>`;
  const text = r.ready ? (r.playing ? FOLLOWS : `${FOLLOWS} Start a game in it.`)
    : r.known === "none" ? "The game in the emulator was started without PAD's code, so the room can't follow it. Stop it on the Emulate tab, then start it from here."
      : "The game in the emulator is starting. The room follows it once it is up.";
  return html`<p class="small muted rl-room-says" role="status">${text}</p>`;
}

// *moments*: the page's, with what a slider being dragged says; *picked*: {key, at, hold}: the moment picked in the list
export function RoomScene({ moments, room: r, picked, busy }) {
  const canvas = useRef(null), kept = useRef({}), [text, setText] = useState("");
  const live = useRef({});
  const run = r && r.up && r.ready ? r : null;
  const k = kept.current;
  if (!k.light) k.light = new RoomLight({ still: still() });
  if (!run) k.shots = 0;
  else if (k.shots === undefined || run.shots < k.shots) k.shots = run.shots;
  else if (run.shots > k.shots) { k.shots = run.shots; k.shotAt = performance.now(); }
  Object.assign(live.current, { moments, run, picked });
  useEffect(() => {
    let frame = 0, timer = 0, on = true;
    const draw = () => {
      frame = timer = 0;
      if (!on || !canvas.current) return;
      const { moments: ms, run: g, picked: p } = live.current, now = performance.now();
      const looks = Object.fromEntries(ms.map((m) => [m.key, m])), age = p ? now - p.at : 0;
      const preview = p && (p.hold ? age < 2500 || !g : !g || age < 4000);
      const s = preview ? (p.hold ? { hold: p.key } : shown(p.key, age))
        : g ? { playing: g.playing, multiball: g.multiball, shot: g.shot, shots: g.shots, shotAge: now - (k.shotAt || -1e9) }
          : { playing: false, multiball: false, shots: 0 };
      if (p !== k.was) { k.was = p; k.light.seq = 0; if (p) k.light.until = 0; }
      const light = k.light.at(looks, s, now);
      paint(canvas.current, k, light);
      setText(says(ms, light));
      if (light.moving && !still()) frame = requestAnimationFrame(draw);
      else if (preview || light.moving) timer = setTimeout(draw, 100);
    };
    k.draw = () => { if (!frame && !timer) draw(); else if (timer) { clearTimeout(timer); draw(); } };
    draw();
    const seen = new ResizeObserver(() => k.draw());
    seen.observe(canvas.current.parentElement);
    return () => { on = false; cancelAnimationFrame(frame); clearTimeout(timer); seen.disconnect(); };
  }, []);
  useEffect(() => { if (k.draw) k.draw(); });
  const [name, look, level] = text.split("|");
  return html`<div class="rl-room">
    <div class="rl-room-view"><canvas ref=${canvas} role="img" aria-label="A drawn room with a pinball machine, a lamp and a light strip"></canvas></div>
    <div class="rl-room-cap"><b>${name}</b> <span class="muted">${look}</span> <span class="muted">${level}</span></div>
    <${Follow} room=${r} busy=${busy} />
  </div>`;
}

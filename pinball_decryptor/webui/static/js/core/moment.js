// PAD-2473: the winner's moment.  When a round of League night is over, its winner's name forms from dots over the page,
// like a pinball machine's dot-matrix display; at the end of the night the night's winner does.
//
// Loaded by the TV page and the phone page, which are served on their own (core/phone_page.py): it may import only files
// that are served with them.  Its words are MOMENT_TEXT there.

import { REVEAL, layout, litAt, missing } from "./dots.js";

const wait = (ms) => new Promise((done) => setTimeout(done, ms));

// ---------------------------------------------------------------- when
// What came between two looks at the night ({state, won, winners}): [{round, names}...], round 0 for the whole night.
// Nothing on the first look, so a page that is opened late or loaded again plays no old news; nothing when a result is put
// right, as no round came to its end by that.
export function news(had, now) {
  if (!had || !now) return [];
  const out = now.won.map((names, i) => ({ round: i + 1, names })).slice(had.won.length).slice(-2);
  if (had.state === "on" && now.state === "done") out.push({ round: 0, names: now.winners });
  return out.filter((n) => n.names.length);
}

// Returns show(now), called with each answer.  While a moment plays the answers are kept, not drawn: the newest is looked
// at when it is over.  ending(now, list) draws the page as it was when the round ended, settle ms before the moment.
export function follow({ settle, draw, ending, play }) {
  let had = null, latest = null, busy = false;
  return async (now) => {
    latest = now;
    if (busy) return;
    busy = true;
    try {
      for (;;) {
        const at = latest, list = news(had, at);
        had = at;
        if (!list.length) { draw(at); return; }
        ending(at, list);
        await wait(settle);
        await play(list);
      }
    } finally {
      busy = false;
    }
  };
}

// ---------------------------------------------------------------- the display
const ROWS = 32, WIDE = 128, OUT = 300;
const NAME = [11, 20];                    // the first row for names, and how many there are down to the border
const seed = (n) => { const h = Math.sin(n * 91.7) * 43758.5453; return h - Math.floor(h); };

// The names of one piece of news, as many at once as there is time for.
export function pages(names) {
  const each = names.length > 3 ? 2 : 1, out = [];
  for (let i = 0; i < names.length; i += each) out.push(names.slice(i, i + each));
  return out;
}

// {cols, dots: [[x, y, ms it lights]...], box}: the head small on top, the names under it, twice as big when that fits
export function scene(head, names) {
  const top = layout(head), lines = names.map(layout), widest = Math.max(...lines.map((l) => l.cols));
  const size = names.length === 1 && widest * 2 + 8 <= WIDE ? 2 : 1;
  let cols = Math.max(WIDE, top.cols + 8, widest * size + 8);
  cols += cols % 2;                       // the lights round the border come out even
  const dots = [], x0 = Math.floor((cols - top.cols) / 2);
  for (const [x, y] of top.dots) dots.push([x0 + x, y + (top.rows > 7 ? 0 : 2) + 1, 0]);
  const tall = Math.floor(NAME[1] / names.length);
  let left = cols, right = 0;
  lines.forEach((line, i) => {
    const nx = Math.floor((cols - line.cols * size) / 2);
    const ny = NAME[0] + i * tall + Math.floor((tall - line.rows * size) / 2);
    left = Math.min(left, nx);
    right = Math.max(right, nx + line.cols * size);
    for (const [x, y] of line.dots) {
      for (let a = 0; a < size; a++) {
        for (let b = 0; b < size; b++) {
          const dx = nx + x * size + a;
          dots.push([dx, ny + y * size + b, 150 + litAt(dx - nx, y * size + b, line.cols * size)]);
        }
      }
    }
  });
  return { cols, dots, box: [left - 2, right + 1] };
}

// Which dots are lit at age ms of a page that shows for long ms.  The night's own page has fireworks beside the name.
export function lit(s, age, long, big) {
  const out = [], { cols } = s, going = age - (long - OUT);
  const gone = (x) => going > 0 && x / cols < going / OUT;
  const put = (x, y) => { if (!gone(x)) out.push([x, y]); };
  const since = age - 150 - REVEAL;                          // the name stands: it blinks twice, slowly
  const blink = since > 250 && since < 1450 && (since - 250) % 600 < 170;
  for (const [x, y, ms] of s.dots) if (ms <= age && !(ms && blink)) put(x, y);
  const step = Math.floor(age / 130), last = cols - 1;       // the border: one dot in four, going round
  let i = 0;
  const edge = (x, y) => { if ((i++ - step) % 4 === 0) put(x, y); };
  for (let x = 0; x < last; x++) edge(x, 0);
  for (let y = 0; y < ROWS - 1; y++) edge(last, y);
  for (let x = last; x > 0; x--) edge(x, ROWS - 1);
  for (let y = ROWS - 1; y > 0; y--) edge(0, y);
  if (big) {
    for (let n = Math.max(0, Math.floor((age - 900) / 380)); n * 380 + 500 <= age; n++) {
      const t = (age - 500 - n * 380) / 800;
      if (t >= 1) continue;
      const cx = seed(n) * (s.box[0] < 16 ? cols : s.box[0]), side = n % 2 ? cols - 1 - cx : cx, cy = 14 + seed(n + 50) * 12;
      const r = 10 * (1 - (1 - t) ** 2);
      for (let k = 0; k < 12; k++) {
        for (const back of t < 0.7 ? [0, 2] : [0]) {
          const a = k * Math.PI / 6, x = Math.round(side + Math.cos(a) * (r - back)), y = Math.round(cy + Math.sin(a) * (r - back) + t * t * 3);
          const name = x >= s.box[0] && x <= s.box[1];
          if (r > back && x > 0 && x < last && y > 10 && y < ROWS - 1 && !name) put(x, y);
        }
      }
    }
  }
  return out;
}

const OFF = "#2b1a09", ON = "#ffa22b";

function painter(canvas, cols, room) {
  const scale = window.devicePixelRatio || 1;
  const p = Math.max(2, Math.floor(room * scale / cols)), r = p * 0.43;
  canvas.width = cols * p;
  canvas.height = ROWS * p;
  canvas.style.width = canvas.width / scale + "px";
  canvas.style.maxWidth = "100%";
  const ctx = canvas.getContext("2d");
  const shape = (to, x, y, color) => {
    to.fillStyle = color;
    if (p < 5) { to.fillRect(x * p, y * p, p - 1, p - 1); return; }
    to.beginPath();
    to.arc((x + 0.5) * p, (y + 0.5) * p, r, 0, 7);
    to.fill();
  };
  // the dark dots once, and one lit dot to stamp: a TV's own browser is slow
  const dark = document.createElement("canvas"), one = document.createElement("canvas");
  dark.width = canvas.width; dark.height = canvas.height;
  one.width = one.height = p;
  for (let y = 0; y < ROWS; y++) for (let x = 0; x < cols; x++) shape(dark.getContext("2d"), x, y, OFF);
  shape(one.getContext("2d"), 0, 0, ON);
  return (dots) => {
    ctx.clearRect(0, 0, canvas.width, canvas.height);
    ctx.drawImage(dark, 0, 0);
    for (const [x, y] of dots) ctx.drawImage(one, x * p, y * p);
  };
}

const node = (tag, cls) => {
  const el = document.createElement(tag);
  el.className = cls;
  return el;
};

// Plays list (from news()) over the page, one name after the other, and is done when it is gone again.  Never waits for a
// frame: a page nobody sees gets none.
export async function playMoment(list, { t }) {
  const still = matchMedia("(prefers-reduced-motion: reduce)").matches;
  const over = node("div", "moment"), panel = node("div", "moment-panel"), canvas = node("canvas", "");
  const said = node("p", "moment-said"), head = node("b", ""), who = node("span", "");
  canvas.setAttribute("aria-hidden", "true");
  said.setAttribute("role", "status");
  said.append(head, " ", who);
  panel.append(canvas, said);
  over.append(panel);
  document.body.append(over);
  let raf = 0;
  try {
    for (const { round, names } of list) {
      const many = names.length > 1;
      const words = round ? t(many ? "Round {} winners" : "Round {} winner", round)
        : t(many ? "Winners of the night" : "Winner of the night");
      const shown = pages(names);
      const plain = missing(words + names.join("")).length > 0;       // a letter the display has no dots for
      panel.classList.toggle("plain", plain);
      head.textContent = words;
      if (!plain) who.textContent = names.join(", ");
      for (const some of shown) {
        const long = (shown.length === 1 ? 3000 : 1900) + (round ? 0 : 900);
        if (plain) {
          who.textContent = some.join(", ");
        } else {
          const s = scene(words, some), paint = painter(canvas, s.cols, Math.min(innerWidth * 0.92, innerHeight * 2.4));
          if (still) {
            paint(s.dots);
          } else {
            const start = performance.now();
            let drawn = -1;
            const frame = () => {
              const age = performance.now() - start;
              if (age - drawn >= 30 || drawn < 0) { paint(lit(s, age, long, !round)); drawn = age; }
              if (age < long) raf = requestAnimationFrame(frame);
            };
            frame();
          }
        }
        await wait(long);
        cancelAnimationFrame(raf);
      }
    }
  } finally {
    cancelAnimationFrame(raf);
    over.remove();
  }
}

// PAD-2562: a movie as a strip of film that is cut into scenes, and each scene flies to the row it was picked for. It
// plays once, when "Draft from a movie" is done (tabs/film_draft.js). transform and opacity only.

const ROLL_MS = 400, CUTS_MS = 600, PART_MS = 450, HOLD_MS = 220, EACH_MS = 90, FLY_MS = 500, LIGHT_MS = 520;
const CUT_MS = 160;               // one cut, from top to bottom
const LEAST = 14;                 // px: a scene's piece of the strip is never narrower
const GAP = 10;                   // px between two scenes
const WIDEST = 200;               // px, a scene
const SHAPE = 88 / 50;            // of the picture in a row (.fd-still)
const SOON_MS = 700;              // how long the pictures may take to load
const LATE_MS = 12000;            // whatever happens, the rows are complete by then

// ------------------------------------------------ pure: tests run these in Node
// The scenes that have a row in view (*keys*). The pieces of the others go to their neighbours, so the strip stays whole.
export function inView(scenes, keys) {
  const want = new Set(keys), out = scenes.filter((s) => want.has(s.key)).map((s) => ({ ...s }));
  if (!out.length) return out;
  out[0].from = scenes[0].from;
  out.forEach((s, i) => { s.to = i + 1 < out.length ? out[i + 1].from : scenes[scenes.length - 1].to; });
  return out;
}

// Where each scene is in a stage of *w* x *h*: its piece of the strip (x, w), and the card (cx, cy, cw, ch) it turns into.
export function layout(scenes, w, h) {
  const n = scenes.length, first = scenes[0].from, long = Math.max(1e-6, scenes[n - 1].to - first);
  const least = Math.min(LEAST, w / n), free = w - least * n;
  const cw = Math.min(WIDEST, (w - GAP * (n - 1)) / n, h * SHAPE), ch = cw / SHAPE;
  const gap = n > 1 ? Math.min(GAP * 4, (w - cw * n) / (n - 1)) : 0, left = (w - cw * n - gap * (n - 1)) / 2;
  let x = 0;
  return scenes.map((s, i) => {
    const own = least + (free * (s.to - s.from)) / long, at = x;
    x += own;
    return { x: at, w: own, cx: left + i * (cw + gap), cy: (h - ch) / 2, cw, ch };
  });
}

// When everything starts, in ms from the beginning: the cut before each scene, the parting, each scene's flight.
export function timing(n) {
  const cuts = Array.from({ length: Math.max(0, n - 1) }, (_, i) => ROLL_MS + ((CUTS_MS - CUT_MS) * i) / Math.max(1, n - 2));
  const part = ROLL_MS + (n > 1 ? CUTS_MS : 0), go = part + PART_MS + HOLD_MS;
  const fly = Array.from({ length: n }, (_, i) => go + i * EACH_MS);
  return { cuts, part, go, fly, end: go + (n - 1) * EACH_MS + FLY_MS };
}

const at = (x, y, sx, sy = sx) => `translate(${x.toFixed(2)}px,${y.toFixed(2)}px) scale(${sx.toFixed(4)},${sy.toFixed(4)})`;

// A card's way from its place to the box *to* of a row's picture ({x, y, w, h}); its corner at the top left is its origin.
export function flight(from, to) {
  const s = to.w / from.w, mid = 1 + (s - 1) * 0.45, far = Math.hypot(to.x - from.x, to.y - from.y);
  return [
    { transform: at(from.x, from.y, 1), offset: 0, easing: "cubic-bezier(.5,0,.8,.6)" },
    { transform: at(from.x + (to.x - from.x) * 0.45, from.y + (to.y - from.y) * 0.35 - Math.min(24, far * 0.06), mid), offset: 0.5,
      easing: "cubic-bezier(.2,.5,.3,1)" },
    { transform: at(to.x, to.y, s, to.h / from.h), offset: 1 },
  ];
}

// PAD-2724, the strip of the share reel (shellx_reel.js). Where each of its *parts* is, *scale* px to a second.
export function spans(parts, scale) {
  let x = 0;
  return parts.map((p) => { const w = Math.max(LEAST, p.seconds * scale), at = x; x += w; return { x: at, w }; });
}

// Where the playhead is on it, *seconds* into the video.
export function headAt(parts, places, seconds) {
  let from = 0;
  for (let i = 0; i < parts.length; i++) {
    const long = parts[i].seconds;
    if (seconds < from + long || i === parts.length - 1) {
      return places[i].x + places[i].w * Math.max(0, Math.min(1, (seconds - from) / long));
    }
    from += long;
  }
  return 0;
}

// Whether a piece moved *dy* px up or down is clear of a strip *h* px high: letting go there leaves it out.
export const isOut = (dy, h) => Math.abs(dy) > h * 0.7;

// ------------------------------------------------ the page
const make = (cls, up, css) => { const el = document.createElement("div"); el.className = cls; if (css) el.style.cssText = css; up.appendChild(el); return el; };
const picture = (url, up) => { const im = document.createElement("img"); im.alt = ""; im.src = url; up.appendChild(im); return im; };

function strip(up, tiles, css) {
  const row = make("fc-tiles", make("fc-strip", up, css));
  for (const t of tiles) { const el = make("fc-tile", row); if (t) picture(t, el); }
}

// The boxes of *els* as *stage* counts them, whatever the page's zoom is.
function boxes(stage, els) {
  const s = stage.getBoundingClientRect(), k = stage.offsetWidth / (s.width || 1);
  return els.map((el) => { const r = el.getBoundingClientRect(); return { x: (r.left - s.left) * k, y: (r.top - s.top) * k, w: r.width * k, h: r.height * k }; });
}

// {key: the element a scene lands on} of the rows of *list* that show the whole of it
export function landings(list) {
  const scroller = list && list.querySelector(".scroller"), out = {};
  if (!scroller) return out;
  const view = scroller.getBoundingClientRect(), head = scroller.querySelector(".th");
  const top = head ? head.getBoundingClientRect().bottom : view.top;
  for (const row of scroller.querySelectorAll("[data-rk]")) {
    const el = row.querySelector(".fd-movie"), r = el && el.getBoundingClientRect();
    if (r && r.height && r.top >= top - 1 && r.bottom <= view.bottom + 1) out[row.dataset.rk] = el;
  }
  return out;
}

// Play it in *stage*, over the rows of *list*. *begin(keys)*: these scenes will fly. *land(key)*: one is in its row.
// *done()*: it is over, once, however it ended. *tiles* and *pics*
// are addresses of pictures. Any press, key or wheel ends it, and still does what it always does.
// Returns the function that ends it.
export function play({ stage, list, scenes, tiles, pics, begin, land, done }) {
  let over = false;
  const running = [], waits = [];
  const later = (fn, ms) => waits.push(setTimeout(fn, ms));
  const run = (el, steps, how) => { const a = el.animate(steps, { fill: "both", ...how }); running.push(a); return a; };
  const stop = ["pointerdown", "keydown", "wheel"];
  const finish = () => {
    if (over) return;
    over = true;
    for (const t of stop) window.removeEventListener(t, finish, true);
    waits.forEach(clearTimeout);
    running.forEach((a) => a.cancel());
    stage.replaceChildren();
    done();
  };
  for (const t of stop) window.addEventListener(t, finish, { capture: true, passive: true });
  later(finish, LATE_MS);

  const start = () => {
    if (over) return;
    const some = inView(scenes, Object.keys(landings(list)));
    if (!some.length || !stage.offsetWidth) { finish(); return; }
    begin(some.map((s) => s.key));
    const w = stage.offsetWidth, h = stage.offsetHeight, places = layout(some, w, h), when = timing(some.length);
    const film = make("fc-film", stage);
    run(film, [{ transform: `translateX(${-w - 40}px)` }, { transform: "none" }], { duration: ROLL_MS, easing: "cubic-bezier(.2,.75,.25,1)" });
    const cards = some.map((s, i) => {
      const p = places[i], middle = p.x + p.w / 2, small = Math.min(1, p.w / p.cw), lean = i % 2 ? 1.5 : -1.5;
      const piece = make("fc-piece", film, `left:${p.x}px;width:${p.w}px`);
      strip(piece, tiles, `left:${-p.x}px;width:${w}px`);
      run(piece, [{ transform: "none", opacity: 1 }, { transform: `scale(.94) rotate(${lean}deg)`, opacity: 1, offset: 0.35 },
        { transform: `translateX(${(p.cx + p.cw / 2 - middle) * 0.6}px) scale(.9) rotate(${lean}deg)`, opacity: 0 }],
      { delay: when.part, duration: PART_MS, easing: "ease-in-out" });
      if (i) {
        const cut = make("fc-cut", film, `left:${p.x}px`);
        run(cut, [{ transform: "scaleY(0)", opacity: 1 }, { transform: "scaleY(1)", opacity: 1 }], { delay: when.cuts[i - 1], duration: CUT_MS, easing: "ease-in" });
        run(cut, [{ opacity: 1 }, { opacity: 0 }], { delay: when.part, duration: PART_MS / 3, fill: "forwards" });
      }
      const card = make("fc-card", stage, `width:${p.cw}px;height:${p.ch}px`);
      card.dataset.key = s.key;
      picture(pics[s.key], card);
      run(card, [{ transform: at(middle - (p.cw * small) / 2, p.cy + (p.ch * (1 - small)) / 2, small), opacity: 0 },
        { opacity: 1, offset: 0.55 }, { transform: at(p.cx, p.cy, 1), opacity: 1 }],
      { delay: when.part + PART_MS * 0.25, duration: PART_MS * 0.75 + HOLD_MS * 0.4, easing: "cubic-bezier(.2,.75,.25,1)" });
      return card;
    });
    // where the rows are is asked for only now: the window may have been growing until a moment ago
    run(stage, [{ opacity: 1 }, { opacity: 1 }], { duration: when.go }).onfinish = () => {
      const now = landings(list);
      let left = some.length;
      some.forEach((s, i) => {
        const p = places[i], el = now[s.key];
        const landed = () => {
          if (over) return;
          land(s.key);
          if (el) light(el);
          later(() => { cards[i].remove(); if (--left === 0) finish(); }, 50);      // the row draws its picture first
        };
        if (!el) { landed(); return; }
        const [to] = boxes(stage, [el]);
        run(cards[i], flight({ x: p.cx, y: p.cy, w: p.cw, h: p.ch }, to), { delay: i * EACH_MS, duration: FLY_MS, fill: "forwards" }).onfinish = landed;
      });
    };
  };
  // the pictures first: a card must not fly empty
  const all = [...tiles, ...scenes.map((s) => pics[s.key])].filter(Boolean).map((p) => { const im = new Image(); im.src = p; return im.decode().catch(() => {}); });
  let begun = false;
  const once = () => { if (!begun) { begun = true; start(); } };
  Promise.all(all).then(() => later(once, 60));
  later(once, SOON_MS);
  return finish;
}

function light(el) {
  try { el.animate([{ opacity: 0.75 }, { opacity: 0 }], { duration: LIGHT_MS, easing: "ease-out", pseudoElement: "::after" }); } catch (_) { /* an older browser: no light */ }
}

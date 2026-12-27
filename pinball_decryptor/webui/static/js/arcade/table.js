// A made-up pinball table from a number (PAD-2541): the same number is always the same table. Plain data in the light
// shows' own space, 300 wide and 600 tall, y down: no drawing, no rules and no document here, so a worker and a test
// can both load it.
//
// The bottom end (flippers, slings, inlanes, outlanes, shooter lane) and the arch come in two widths, the usual one and a
// wide body with a second inlane each side, because they are what makes a table playable. Everything above them, with one
// or two more flippers on some, is drawn from the number. No layout, name or art is taken
// from a real machine; tests/test_pad2541_arcade.py checks the names against a list of them.

export const W = 300, H = 600, BALL = 8;
export const GAP = 2 * BALL + 5;          // the narrowest way through between two parts that aren't joined
export const LEFT = 12, TOP_Y = 130;
// how wide a table is and where that puts its right wall, its middle and its shooter lane
const size = (wide) => {
  const e = wide ? 60 : 0;
  return { wide: !!wide, W: W + e, right: 264 + e, mid: 138 + e / 2, laneR: 288 + e, arch: { x: 150 + e / 2, y: TOP_Y, rx: 138 + e / 2, ry: 116 } };
};
export const FLIP = { y: 520, dx: 53, len: 43, r: 4.5, rest: 0.49, up: -0.5 };
export const TABLES = 999999;

export function rng(seed) {                // mulberry32
  let a = seed >>> 0;
  return () => {
    a = (a + 0x6d2b79f5) >>> 0;
    let t = a;
    t = Math.imul(t ^ (t >>> 15), t | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

// Each look: its colors from the darkest up, its lamps, and the words its names are made from
export const THEMES = {
  city: { sky: ["#0b0722", "#24104a", "#571a72", "#a82a7c", "#f2607a"], sun: "#ffc04a", line: "#2fe0ee", metal: "#8d92b8",
    lamps: ["#ff3a8c", "#26d8ff", "#ffd23a", "#a45cff", "#ff7a2a"],
    a: ["VELVET", "CHROME", "DOWNTOWN", "PLASMA", "ROOFTOP"], b: ["TRANSIT", "SKYLINE", "OVERPASS", "ARCADIA", "MONORAIL"] },
  space: { sky: ["#040718", "#0b1740", "#1c3478", "#3a63b4", "#7cb0e8"], sun: "#ffd98a", line: "#ff6a86", metal: "#93a6c4",
    lamps: ["#4aa8ff", "#ffffff", "#ff4a5e", "#ffc83a", "#5affc8"],
    a: ["ORBITAL", "QUIET", "RINGED", "OUTER", "COPPER"], b: ["PARALLAX", "SATELLITE", "PERIGEE", "AIRLOCK", "MOONRISE"] },
  sea: { sky: ["#03101c", "#07304a", "#0c5c74", "#1f9a96", "#8fe0b8"], sun: "#ffe9a0", line: "#ff8a5a", metal: "#8fb2b4",
    lamps: ["#2affd0", "#ff8a3a", "#3a9cff", "#fff0a0", "#ff4a6a"],
    a: ["SALTY", "LANTERN", "SUNKEN", "BRASS", "TIDAL"], b: ["HARBOR", "FATHOM", "LIGHTSHIP", "ANCHORAGE", "CURRENT"] },
  desert: { sky: ["#16070e", "#421222", "#86282a", "#cc5a2c", "#f6a84a"], sun: "#fff0a8", line: "#46dcc8", metal: "#b29a86",
    lamps: ["#ff5a1e", "#ffd040", "#2ee6c4", "#ff2f4e", "#ffffff"],
    a: ["DUSTY", "AMBER", "BURNING", "PAINTED", "CANYON"], b: ["MIRAGE", "MESA", "CARAVAN", "OBELISK", "HORIZON"] },
  peaks: { sky: ["#050e18", "#102c44", "#22566c", "#4a9088", "#c4dca8"], sun: "#fff6d0", line: "#ff9a40", metal: "#9aaeb0",
    lamps: ["#ffb02a", "#5adcff", "#7cff6a", "#ff5a3a", "#fff4d0"],
    a: ["NORTHERN", "FROSTED", "TIMBER", "ECHO", "HIGH PASS"], b: ["SUMMIT", "GONDOLA", "RIDGELINE", "CAMPFIRE", "AVALANCHE"] },
  circuit: { sky: ["#030d0c", "#06302a", "#0c5a42", "#1c9a58", "#9af070"], sun: "#eaff8a", line: "#ff58b0", metal: "#8fb09c",
    lamps: ["#7cff3a", "#ff3aa4", "#30e0ff", "#ffe23a", "#ff6a2a"],
    a: ["STATIC", "PARALLEL", "BINARY", "MAGNETIC", "COLD"], b: ["RELAY", "SOLENOID", "OVERCLOCK", "CAPACITOR", "MAINFRAME"] },
};

// ---------------------------------------------------------------- the sums of shapes: everything solid is a capsule
export function segPoint(px, py, s) {      // the closest point of a segment
  const dx = s.x2 - s.x1, dy = s.y2 - s.y1, l = dx * dx + dy * dy;
  const t = l ? Math.max(0, Math.min(1, ((px - s.x1) * dx + (py - s.y1) * dy) / l)) : 0;
  return [s.x1 + dx * t, s.y1 + dy * t, t];
}
const cross = (a, b, c, d, e, f) => (c - a) * (f - b) - (d - b) * (e - a);
export function segGap(a, b) {             // the clear space between two capsules
  if (cross(a.x1, a.y1, a.x2, a.y2, b.x1, b.y1) * cross(a.x1, a.y1, a.x2, a.y2, b.x2, b.y2) < 0
    && cross(b.x1, b.y1, b.x2, b.y2, a.x1, a.y1) * cross(b.x1, b.y1, b.x2, b.y2, a.x2, a.y2) < 0) return -1;
  const d = (px, py, s) => { const [x, y] = segPoint(px, py, s); return Math.hypot(px - x, py - y); };
  return Math.min(d(a.x1, a.y1, b), d(a.x2, a.y2, b), d(b.x1, b.y1, a), d(b.x2, b.y2, a)) - a.r - b.r;
}
const cap = (x1, y1, x2, y2, r = 2, more) => ({ x1, y1, x2, y2, r, ...more });
const dot = (x, y, r) => cap(x, y, x, y, r);
export const archY = (x, A) => A.y - A.ry * Math.sqrt(Math.max(0, 1 - ((x - A.x) / A.rx) ** 2));

// what every table has: walls first, then the bottom end
function frame(D) {
  const { right: RIGHT, mid: MID, laneR: LANE_R, arch: ARCH } = D;
  const walls = [cap(LEFT, ARCH.y, LEFT, H + 40, 1.5, { edge: 1 }), cap(LANE_R, ARCH.y, LANE_R, H, 1.5, { edge: 1 }),
    cap(RIGHT, 152, RIGHT, H + 40, 1.5, { edge: 1 }), cap(RIGHT, 578, LANE_R, 578, 2, { floor: 1 })];
  const n = 36;
  let px = LEFT, py = ARCH.y;
  for (let i = 1; i <= n; i++) {
    const a = Math.PI - (Math.PI * i) / n, x = ARCH.x + ARCH.rx * Math.cos(a), y = ARCH.y - ARCH.ry * Math.sin(a);
    walls.push(cap(px, py, x, y, 1.5, { arch: 1 }));
    px = x; py = y;
  }
  const mir = (x, side) => (side < 0 ? x : 2 * MID - x);
  const slings = [], flippers = [], ins = [], sl = MID - 78, sr = MID - 51;    // a sling's back and its low corner
  for (const side of [-1, 1]) {
    const m = (x) => mir(x, side);
    walls.push(cap(m(35), 424, m(35), 484, 2, { guide: 1 }), cap(m(35), 484, m(MID - FLIP.dx - 3), FLIP.y - 1, 2, { guide: 1 }));
    // a ball running down the side wall is thrown clear of the outlane under it
    walls.push(cap(m(LEFT), 366, m(LEFT + 15), 386, 2, { edge: 1, guide: 1, guard: 1 }));
    walls.push(cap(m(sl), 420, m(sl), 464, 2.5, { sling: 1 }), cap(m(sl), 464, m(sr), 483, 2.5, { sling: 1 }));
    if (D.wide) { walls.push(cap(m(63), 428, m(63), 464, 2, { guide: 1 })); ins.push({ x: m(49), w: 26 }, { x: m(76.5), w: 27 }); } else ins.push({ x: m(47.5), w: 25 });
    const f = cap(m(sl), 420, m(sr), 483, 2.5), l = Math.hypot(27, 63);
    slings.push({ ...f, side, nx: -side * 63 / l, ny: -27 / l, x: m(sl + 9), y: 456 });
    flippers.push({ side, x: m(MID - FLIP.dx), y: FLIP.y, len: FLIP.len, r: FLIP.r, rest: FLIP.rest, up: FLIP.up });
  }
  // the lane's one-way gate: a ball goes up through it and can't come back
  const gx = LANE_R - 7, gy = 116, l = Math.hypot(gx - RIGHT, gy - 152);
  const gate = cap(RIGHT, 152, gx, gy, 1, { nx: -(152 - gy) / l, ny: -(gx - RIGHT) / l });
  return { walls, slings, flippers, gate, ins, outs: [23.5, 2 * MID - 23.5] };
}

const BUMPER_SHAPES = [                     // where the pop bumpers stand about their middle, in bumper spacings
  [[0, -0.55], [-0.55, 0.4], [0.55, 0.4]], [[-0.55, -0.4], [0.55, -0.4], [0, 0.55]],
  [[0, -0.75], [-0.72, 0], [0.72, 0], [0, 0.75]], [[-0.95, -0.25], [0, 0.2], [0.95, -0.25]],
  [[-0.95, 0.25], [0, -0.3], [0.95, 0.25]], [[-0.8, -0.5], [0.2, -0.45], [-0.25, 0.45], [0.75, 0.5]],
  [[-0.5, -0.5], [0.52, -0.45], [-0.45, 0.55], [0.55, 0.52]],
];
const BUMPER_WIDE = [[[-1.05, -0.35], [0, -0.7], [1.05, -0.35], [-0.55, 0.55], [0.55, 0.55]], [[-1.1, 0.3], [-0.5, -0.6], [0.5, -0.6], [1.1, 0.3]]];

export function nameOf(themeKey, r) {
  const t = THEMES[themeKey];
  return [t.a[Math.floor(r() * t.a.length)], t.b[Math.floor(r() * t.b.length)]];
}

// The same table in another look: its colors and its name change, nothing on it moves. No look = the one it was made with
export function dress(T, look) {
  const theme = THEMES[look] ? look : T.made.theme, L = THEMES[theme].lamps;
  T.theme = theme;
  T.name = theme === T.made.theme ? T.made.name : nameOf(theme, rng(T.seed ^ 0x3c6ef372));
  for (const o of T.inserts) if (o.tone >= 0) o.color = L[o.tone];
  return T;
}

export function makeTable(seed) {
  seed = Math.max(1, Math.floor(Number(seed) || 1) % (TABLES + 1));
  // a draw that comes out too bare is thrown away for the next one of the same number
  const v = rng(seed ^ 0x51ab3c7), wide = v() < 0.3, k = v(), more = wide ? (k < 0.35 ? 0 : k < 0.7 ? 1 : 2) : (k < 0.6 ? 0 : k < 0.86 ? 1 : 2);
  for (let go = 0; ; go++) {
    const t = draw(seed, rng(Math.imul(seed, 2654435761) + go * 7919), wide, more);
    if (go >= 200 || (t.bumpers.length >= 3 && t.banks.length >= 1 && t.lanes.length >= 2 && t.saucer && t.flippers.length === 2 + more && t.mechs.length >= (wide ? 2 : 1))) return t;
  }
}

function draw(seed, r, wide, more) {
  const pick = (list) => list[Math.floor(r() * list.length)];
  const span = (a, b) => a + (b - a) * r();
  const keys = Object.keys(THEMES), theme = keys[Math.floor(r() * keys.length)];
  const D = size(wide), { right: RIGHT, mid: MID } = D, E = D.W - W;
  const T = { seed, theme, name: nameOf(theme, r), ...D, ...frame(D), mechs: [], ramp: null, captive: null, magnet: null, disc: null, bumpers: [], targets: [], banks: [], lanes: [], posts: [],
    rails: [], spinners: [], saucer: null, inserts: [], gi: [], motif: Math.floor(r() * 4), sunX: span(70, 200 + E) };
  const solid = [...T.walls, ...T.slings, T.gate];
  const parts = [];                         // solid things of this table, to keep clear of each other
  const far = (a, b) => {                   // boxes this far apart need no closer look
    const d = GAP + a.r + b.r;
    return Math.min(a.x1, a.x2) - Math.max(b.x1, b.x2) >= d || Math.min(b.x1, b.x2) - Math.max(a.x1, a.x2) >= d
      || Math.min(a.y1, a.y2) - Math.max(b.y1, b.y2) >= d || Math.min(b.y1, b.y2) - Math.max(a.y1, a.y2) >= d;
  };
  const ok = (c, s) => far(c, s) || segGap(c, s) >= GAP;
  const clear = (list, join) => list.every((c) => parts.every((s) => ok(c, s)) && solid.every((s) => (join && join(s)) || ok(c, s)));
  const put = (list, join) => { if (!clear(list, join)) return false; parts.push(...list); return true; };
  const tries = (n, fn) => { for (let i = 0; i < n; i++) if (fn()) return true; return false; };

  // rollover lanes under the arch
  tries(12, () => {
    const n = pick(wide ? [3, 4, 4, 5] : [2, 3, 3, 4]), gap = 27, cx = span(108, 178) + E / 2, y = span(70, 84), tilt = span(-3, 3);
    const list = [];
    for (let i = 0; i <= n; i++) list.push(cap(cx + (i - n / 2) * gap, y + tilt * (i - n / 2), cx + (i - n / 2) * gap, y + 20 + tilt * (i - n / 2), 2.5, { rail: 1 }));
    // the walls of one lane are nearer each other than two parts may be: checked against the rest only
    if (!clear(list)) return false;
    parts.push(...list); T.rails.push(...list);
    for (let i = 0; i < n; i++) T.lanes.push({ x: cx + (i + 0.5 - n / 2) * gap, y: y + 11 + tilt * (i + 0.5 - n / 2), w: gap });
    return true;
  });
  // one or two more flippers, up on the side walls: each has a slope over it that brings the ball down onto it
  const side0 = r() < 0.5 ? -1 : 1;
  for (let i = 0; i < more; i++) tries(20, () => {
    const s = i ? -side0 : side0, m = (x) => (s < 0 ? x : 2 * MID - x), y = span(244, 316), x = LEFT + 18, len = 38;
    const f = { side: s, x: m(x), y, len, r: 4.2, rest: FLIP.rest, up: FLIP.up, upper: 1 };
    const slope = cap(m(LEFT), y - 17, m(x), y - 3, 2, { edge: 1, guide: 1 });
    const swing = [f.rest, 0, f.up].map((a) => cap(f.x, y, m(x + Math.cos(a) * len), y + Math.sin(a) * len, f.r));
    if (!put([...swing, slope], (o) => o.edge)) return false;
    T.walls.push(slope); T.flippers.push(f);
    return true;
  });
  // which of the special parts it gets: a ramp takes the most room, so it goes in first
  const kinds = ["captive", "magnet", "disc"].sort(() => r() - 0.5), parted = pick(wide ? [2, 3, 3, 4] : [1, 2, 2]);
  if (r() < (wide ? 0.8 : 0.6)) kinds.unshift("ramp");
  kinds.length = Math.min(kinds.length, parted);
  if (kinds[0] === "ramp") tries(40, () => ramp(T, span, pick, put));
  // an orbit lane up one side or both, with a spinner in it
  const orbit = pick(["l", "r", "lr", "l", "r", ""]);
  for (const side of orbit) tries(6, () => {
    const s = side === "l" ? -1 : 1, x = side === "l" ? LEFT + 30 : RIGHT - 30;
    const y1 = span(176, 204), y2 = span(268, 312), lean = span(6, 16) * -s;
    const list = [cap(x, y1, x, y2 - 26, 2.5, { rail: 1 }), cap(x, y2 - 26, x + lean, y2, 2.5, { rail: 1 })];
    if (!put(list)) return false;
    T.rails.push(...list);
    T.spinners.push({ x: side === "l" ? LEFT + 15 : RIGHT - 15, y: (y1 + y2) / 2 - 8, w: 22, side: s });
    return true;
  });
  // pop bumpers
  tries(60, () => {
    const shape = pick(wide ? [...BUMPER_SHAPES, ...BUMPER_WIDE, ...BUMPER_WIDE] : BUMPER_SHAPES), sp = span(55, 64), cx = span(92, 190 + E), cy = span(158, 214), flip = r() < 0.5 ? -1 : 1;
    const list = shape.map(([x, y]) => dot(cx + x * sp * flip, cy + y * sp * 0.96, 15));
    for (let i = 0; i < list.length; i++) for (let j = 0; j < i; j++) if (segGap(list[i], list[j]) < GAP) return false;
    if (!put(list)) return false;
    T.bumpers = list.map((c) => ({ x: c.x1, y: c.y1, r: 15 }));
    return true;
  });
  // the other special parts, none of them under the ramp's wire lane
  const roofed = (x, y, d) => T.ramp && T.ramp.pts.some((p) => Math.hypot(p[0] - x, p[1] - y) < d + 9);
  for (const kind of kinds) if (kind !== "ramp") tries(30, () => {
    const x = span(44, 232 + E), y = span(150, 366);
    if (kind === "captive") {                              // a ball of its own in a short lane, with a target at the far end
      const a = span(-0.4, 0.4), at = (u, v) => [x + u * Math.cos(a) - v * Math.sin(a), y + u * Math.sin(a) + v * Math.cos(a)], w = BALL + 3.4;
      const lane = [[[-w, -3], [-w, -42]], [[w, -3], [w, -42]], [[-w, -42], [0, -52]], [[0, -52], [w, -42]]].map(([p, q]) => cap(...at(...p), ...at(...q), 2.5, { rail: 1 }));
      if (roofed(...at(0, -2), 12) || roofed(...at(0, -26), 20) || !put([...lane, dot(x, y, BALL), { ...cap(...at(0, 12), ...at(0, 34), 6), ghost: 1 }])) return false;
      T.rails.push(...lane);
      T.captive = { x, y, ux: Math.sin(a), uy: -Math.cos(a), len: 30, roof: [at(-w, -42), at(0, -52), at(w, -42)] };
    } else if (kind === "magnet") {
      if (roofed(x, y, 12) || !put([dot(x, y, 12)])) return false;
      T.magnet = { x, y, r: 12 };
    } else {
      const q = wide ? 28 : 22;
      if (roofed(x, y, q) || !put([dot(x, y, q)])) return false;
      T.disc = { x, y, r: q, dir: r() < 0.5 ? -1 : 1 };
    }
    T.mechs.push(kind);
    return true;
  });
  // target banks: on a side wall, or hanging in the field with a peaked back so no ball can sit on it
  const want = 1 + (r() < 0.72 ? 1 : 0), where = ["l", "r", "mid", "mid"].sort(() => r() - 0.5);
  for (let w = 0; w < where.length && T.banks.length < want; w++) tries(14, () => {
    const n = pick([3, 3, 4]), bank = T.banks.length, sp = 19;
    if (where[w] !== "mid") {
      const s = where[w] === "l" ? -1 : 1, x = s < 0 ? LEFT + 5 : RIGHT - 5, y0 = span(284, 350 - (n - 1) * sp);
      const list = [];
      for (let i = 0; i < n; i++) list.push(cap(x, y0 + i * sp - 6.5, x, y0 + i * sp + 6.5, 2.5));
      if (!put(list, (o) => o.edge)) return false;
      list.forEach((c, i) => T.targets.push({ ...c, bank, i, nx: -s, ny: 0 }));
    } else {
      const a = span(-0.42, 0.42), cx = span(82, 194 + E), cy = span(262, 346), ux = Math.cos(a), uy = Math.sin(a), half = (n * sp) / 2;
      const at = (u, v) => [cx + ux * u - uy * v, cy + uy * u + ux * v];
      const back = [[-half, -5], [span(-9, 9), -26], [half, -5]].map(([u, v]) => at(u, v));
      const box = [cap(...back[0], ...back[1], 2.5, { rail: 1, back: 1 }), cap(...back[1], ...back[2], 2.5, { rail: 1, back: 1 }),
        cap(...back[0], ...back[2], 2.5, { rail: 1, back: 1 })];
      const list = [];
      for (let i = 0; i < n; i++) list.push(cap(...at((i + 0.5 - n / 2) * sp - 6.5, 2), ...at((i + 0.5 - n / 2) * sp + 6.5, 2), 2.5));
      if (!put([...box, ...list])) return false;
      T.rails.push(...box);
      T.roofs = [...(T.roofs || []), back];
      list.forEach((c, i) => T.targets.push({ ...c, bank, i, nx: -uy, ny: ux }));
    }
    T.banks.push({ n, where: where[w] });
    return true;
  });
  // the saucer, and loose posts where there is room
  tries(60, () => {
    const x = span(40, 236 + E), y = span(110, 372);
    if (!put([dot(x, y, 10)])) return false;
    T.saucer = { x, y, r: 10, dir: x < MID ? 1 : -1 };
    return true;
  });
  const posts = Math.floor(r() * 4);
  for (let i = 0; i < posts; i++) tries(8, () => {
    const x = span(36, 240 + E), y = span(150, 384);
    if (!put([dot(x, y, 4)])) return false;
    T.posts.push({ x, y, r: 4 });
    return true;
  });
  lights(T, r, parts, span, pick);
  T.made = { theme: T.theme, name: T.name };
  for (const o of T.inserts) o.tone = o.role === "save" || o.role === "out" ? -1 : THEMES[T.theme].lamps.indexOf(o.color);
  return T;
}

// A ramp: a mouth the ball is shot into from below, and a wire lane that brings it back over everything to an inlane,
// passing an upper flipper on its inner side so that it stays in sight
function ramp(T, span, pick, put) {
  const x = span(56, T.right - 44), y = span(250, 344), a = span(-0.3, 0.3), c = Math.cos(a), s = Math.sin(a);
  const at = (u, v) => [x + u * c - v * s, y + u * s + v * c], w = 15.5;
  const box = [[[-w, 0], [-w, -30]], [[w, 0], [w, -30]], [[-w, -30], [0, -43]], [[0, -43], [w, -30]]].map(([p, q]) => cap(...at(...p), ...at(...q), 2.5, { rail: 1 }));
  const to = pick(T.ins), left = to.x < T.mid, held = T.flippers.some((f) => f.upper && (f.side < 0) === left) ? 82 : 20, side = left ? LEFT + held : T.right - held, top = at(0, -80), low = Math.max(150, top[1] + 34);
  if (Math.abs(top[0] - side) < 40) return false;          // the lane must not fold back over its own slope
  const curve = (p, q, u, v, n) => Array.from({ length: n }, (_, i) => {
    const t = (i + 1) / n, k = 1 - t;
    return [0, 1].map((d) => k * k * k * p[d] + 3 * k * k * t * q[d] + 3 * k * t * t * u[d] + t * t * t * v[d]);
  });
  const pts = [at(0, -6), top, ...curve(top, at(0, -140), [side, low - 75], [side, low], 16), ...curve([side, low], [side, low + 60], [to.x, 350], [to.x, 408], 12)];
  if (T.flippers.some((f) => f.upper && pts.some((p) => segGap(cap(f.x, f.y, f.x - f.side * Math.cos(f.rest) * f.len, f.y + Math.sin(f.rest) * f.len, f.r), dot(p[0], p[1], 8)) < 0))) return false;
  if (!put([...box, { ...cap(...at(0, 10), ...at(0, 52), 8), ghost: 1 }])) return false;
  const sum = [0];
  for (let i = 1; i < pts.length; i++) sum.push(sum[i - 1] + Math.hypot(pts[i][0] - pts[i - 1][0], pts[i][1] - pts[i - 1][1]));
  T.rails.push(...box);
  T.ramp = { x, y, ux: s, uy: -c, w, pts, sum, len: sum[sum.length - 1], climb: sum[1], roof: [at(-w, -30), at(0, -43), at(w, -30)] };
  T.mechs.push("ramp");
  return true;
}

// the inserts, each with what it stands for: rules.js lights them by `role`
function lights(T, r, parts, span, pick) {
  const { right: RIGHT, mid: MID } = T, E = T.W - W, L = THEMES[T.theme].lamps, all = [...parts.filter((p) => !p.ghost), ...T.walls, ...T.slings];
  const free = (x, y, room, apart) => x > LEFT + 8 && x < RIGHT - 8 && y > 40 && all.every((s) => { const [a, b] = segPoint(x, y, s); return Math.hypot(a - x, b - y) - s.r >= room; })
    && T.inserts.every((o) => Math.hypot(o.x - x, o.y - y) >= apart);
  const add = (x, y, shape, color, role, more, room = 6, apart = 14) => {
    if (!free(x, y, room, apart)) return false;
    T.inserts.push({ x, y, shape, color, role, ...more });
    return true;
  };
  const off = Math.floor(r() * L.length), col = (i) => L[(off + i) % L.length];
  T.lanes.forEach((l, i) => add(l.x, l.y + 1, "round", col(0), "lane", { i }, 5));
  T.targets.forEach((t, i) => add((t.x1 + t.x2) / 2 + t.nx * 15, (t.y1 + t.y2) / 2 + t.ny * 15, "bar", col(1 + t.bank), "target", { i, ang: Math.atan2(t.ny, t.nx) }, 5, 12));
  if (T.saucer) {
    const a = Math.atan2(480 - T.saucer.y, MID - T.saucer.x);
    for (let k = 0; k < 3; k++) add(T.saucer.x + Math.cos(a) * (24 + k * 15), T.saucer.y + Math.sin(a) * (24 + k * 15), "arrow", col(3), "saucer", { i: k, ang: a + Math.PI });
  }
  for (const [m, role, tone] of [[T.ramp, "ramp", 1], [T.captive, "captive", 2]]) {
    if (m) for (let k = 0; k < 3; k++) { const d = (role === "ramp" ? 12 : 22) + k * 15; add(m.x - m.ux * d, m.y - m.uy * d, "arrow", col(tone), role, { i: k, ang: Math.atan2(m.uy, m.ux) }, 5); }
  }
  T.spinners.forEach((s) => { for (let k = 0; k < 3; k++) add(s.x, s.y + 62 + k * 15, "arrow", col(4), "orbit", { i: k, ang: -Math.PI / 2 }, 5); });
  // the bonus lights over the flippers: an arc, a wedge or two rows
  const n = pick([5, 6, 7]), kind = pick(["arc", "smile", "wedge"]), y = span(420, 446);
  for (let i = 0; i < n; i++) {
    const u = i - (n - 1) / 2;
    add(MID + u * 15.5, y + (kind === "arc" ? u * u * 2.4 : kind === "smile" ? -u * u * 2.4 : Math.abs(u) * 8), "round", col(i % 2 ? 0 : 3), "bonus", { i });
  }
  add(MID, 492, "big", "#ffffff", "save", { i: 0 }, 8);
  for (const x of T.outs) add(x, 452, "round", "#ff3a2a", "out", { i: x < MID ? 0 : 1 }, 5);
  T.ins.forEach((l, i) => add(l.x, 446, "round", col(2), "in", { i }, 5));
  // a path of dots up the middle, for the shows to run along
  const px = span(100, 176) + E / 2, bend = span(-26, 26);
  for (let k = 0; k < 7; k++) add(px + bend * Math.sin(k / 2.2), 408 - k * 19, k % 3 ? "round" : "diamond", col(2 + (k % 2)), "path", { i: k });
  // the little white bulbs between everything
  const bulb = (x, y) => { if (all.every((s) => { const [a, b] = segPoint(x, y, s); return Math.hypot(a - x, b - y) - s.r >= 1; })) T.gi.push({ x, y }); };
  for (const m of [(x) => x, (x) => 2 * MID - x]) { bulb(m(MID - 71), 447); bulb(m(MID - 71), 460); bulb(m(26), 408); bulb(m(24), 340); bulb(m(24), 250); bulb(m(22), 160); }
  for (let k = 0; k < 6; k++) { const x = 40 + k * (42 + E / 5); bulb(x, archY(x, T.arch) + 9); }
  T.bumpers.forEach((b, i) => bulb(b.x + (i % 2 ? 22 : -22), b.y + 16));
}

// How a pinball screen hands over to the app (PAD-2541): a ring of dot-matrix dots runs out from the ball, and the app
// is behind it. It is drawn on the picture that is leaving, in that picture's own worker, so the app is never held up.
// Plain 2D canvas only.

export const WIPE = 0.6;                    // seconds
const ROWS = 80, BAND = 9, RING = 7;        // dots down the window; how ragged the edge is and how wide the ring, in dots
const BAYER = [0, 8, 2, 10, 12, 4, 14, 6, 3, 11, 1, 9, 15, 7, 13, 5];

// how many dots out from the ball the app shows, `f` (0 to 1) of the way through; `far` is the farthest corner
export const reach = (f, far) => -RING + (far + BAND + RING) * f ** 1.7;

export class Wipe {
  // x, y: the ball, in the canvas's own pixels; rgb: the ring's colour; power: how bright it is
  constructor(x, y, rgb, power = 1) { this.x = x; this.y = y; this.rgb = rgb; this.power = power; }

  size(w, h) {
    if (this.w === w && this.h === h) return;
    // the ball stays where it was in the window when the window changes size
    if (this.w) { this.x *= w / this.w; this.y *= h / this.h; }
    this.w = w; this.h = h;
    const d = this.dot = Math.max(2, Math.round(h / ROWS)), n = this.n = Math.ceil(w / d), m = this.m = Math.ceil(h / d);
    const cx = this.x / d, cy = this.y / d;
    this.far = Math.hypot(Math.max(cx, n - cx), Math.max(cy, m - cy));
    this.at = new Float32Array(n * m);
    for (let j = 0; j < m; j++) for (let i = 0; i < n; i++) this.at[j * n + i] = Math.hypot(i + 0.5 - cx, j + 0.5 - cy) + BAYER[(j & 3) * 4 + (i & 3)] / 16 * BAND;
  }

  // over the finished picture, `f` of the way through
  draw(g, w, h, f) {
    this.size(w, h);
    const { at, n, m, dot: d, rgb } = this, r = reach(f, this.far), big = Math.max(1, d - Math.max(1, Math.round(d / 5)));
    g.save();
    g.globalAlpha = 1; g.globalCompositeOperation = "destination-out"; g.fillStyle = "#000";
    // whole runs of dots at a time: what is open, and the dark ground the ring's dots stand on
    for (let j = 0; j < m; j++) for (let i = 0, from = -1; i <= n; i++) {
      const open = i < n && at[j * n + i] < r;
      if (open && from < 0) from = i;
      else if (!open && from >= 0) { g.fillRect(from * d, j * d, (i - from) * d, d); from = -1; }
    }
    g.globalCompositeOperation = "source-over";
    for (let k = 0; k < 4; k++) {           // the ring: near white where it opens, its own colour further out
      const a = r + RING * k / 4, b = r + RING * (k + 1) / 4, white = [0.75, 0.3, 0, 0][k];
      g.fillStyle = `rgb(${rgb.map((c) => Math.round(c + (255 - c) * white)).join()})`; g.globalAlpha = [1, 0.9, 0.6, 0.3][k] * this.power;
      for (let q = 0; q < at.length; q++) if (at[q] >= a && at[q] < b) g.fillRect(q % n * d, Math.floor(q / n) * d, big, big);
    }
    g.restore();
  }
}

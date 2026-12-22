// PAD-2307: the dot-matrix display in the Animal shelters window.
//
// A 128 x 32 amber dot display, the kind a 90s pinball machine has, with
// four brightness steps (off, low, mid, full).  It plays the window's
// "shows": an attract loop (the total as a score, how far the next goal is,
// the newest milestone, the top place, the latest gift), a celebration the
// first time a milestone is seen, the "is that right?" step and the thank
// you when an entry lands.
//
// The animals and objects are sprites made from pictures out of the image
// generator (scripts/pad2307_dmd_art.py, static/img/donate/): strips of
// equal cells, grey 85/170/255 = the dot's step, alpha 0 = see through.
// The small text is the classic 5 x 7 dot font; the big figures are the
// app's own condensed face, set small and snapped to dots.
//
// The words on the display are English capitals only, as on a machine; the
// canvas's label says the same in a sentence the app can translate.  When
// the app holds still (core/motion.js) the display shows one frame of the
// show and does not run.
//
// The same scenes play in three looks, picked under the display: amber dots,
// colour dots (each picture and each kind of text has its own three-step
// palette, the way a colour kit recolours a mono game) and LCD (the scenes
// drawn smooth: the generator's pictures at full detail from
// static/img/donate/lcd/, the app's font for the words).

import { html, useEffect, useRef, useState, Icon, tip, cx } from "./core/ui.js";
import { still } from "./core/motion.js";

export const DMD_W = 128, DMD_H = 32, DMD_FPS = 20;
const W = DMD_W, H = DMD_H;

// name -> frames in the strip
export const DMD_SPRITES = {
  pup_walk: 3, pup_run: 2, cat_walk: 3, pets: 1, hug: 1, pup_face: 1, cat_face: 1,
  rosette: 1, trophy: 1, house: 1, heart: 1, paw: 1, star: 1, bone: 1,
};

// ------------------------------------------------------------ the 5x7 font
// space to Z, five columns a glyph, bit 0 the top row
const FONT = "0000000000" + "00005F0000" + "0007000700" + "147F147F14" + "242A7F2A12" + "2313086462" + "3649552250" + "0005030000" +
  "001C224100" + "0041221C00" + "14083E0814" + "08083E0808" + "0050300000" + "0808080808" + "0060600000" + "2010080402" +
  "3E5149453E" + "00427F4000" + "4261514946" + "2141454B31" + "1814127F10" + "2745454539" + "3C4A494930" + "0171090503" +
  "3649494936" + "064949291E" + "0036360000" + "0056360000" + "0814224100" + "1414141414" + "0041221408" + "0201510906" +
  "324979413E" + "7E1111117E" + "7F49494936" + "3E41414122" + "7F4141221C" + "7F49494941" + "7F09090901" + "3E4149497A" +
  "7F0808087F" + "00417F4100" + "2040413F01" + "7F08142241" + "7F40404040" + "7F020C027F" + "7F0408107F" + "3E4141413E" +
  "7F09090906" + "3E4151215E" + "7F09192946" + "4649494931" + "01017F0101" + "3F4040403F" + "1F2040201F" + "3F4038403F" +
  "6314081463" + "0708700807" + "6151494543";

// what the small font can show: capitals, no accents
export function dmdText(s) {
  return String(s == null ? "" : s).normalize("NFD").replace(/[\u0300-\u036f]/g, "").toUpperCase()
    .replace(/[^ -Z]/g, "").replace(/\s+/g, " ").trim();
}

// ------------------------------------------------------------- big figures
const BIG_FACE = '600 %px "IBM Plex Sans Condensed", "Arial Narrow", sans-serif';
const bigCache = new Map();
function bigGlyphs(text, h) {
  const key = h + "|" + text;
  let g = bigCache.get(key);
  if (g) return g;
  if (bigCache.size > 400) bigCache.clear();
  const size = Math.round(h / 0.7);                    // capitals and figures are 0.7 em tall
  const c = document.createElement("canvas");
  const pad = 4;
  let ctx = c.getContext("2d", { willReadFrequently: true });
  ctx.font = BIG_FACE.replace("%", size);
  const w = Math.max(1, Math.ceil(ctx.measureText(text).width) + pad * 2);
  c.width = w; c.height = size + pad * 2;
  ctx = c.getContext("2d", { willReadFrequently: true });
  ctx.font = BIG_FACE.replace("%", size);
  ctx.textBaseline = "alphabetic";
  ctx.fillStyle = "#fff";
  ctx.fillText(text, pad, pad + h);
  const d = ctx.getImageData(0, 0, c.width, c.height).data;
  let x0 = c.width, x1 = -1, y0 = c.height, y1 = -1;
  const on = new Uint8Array(c.width * c.height);
  for (let y = 0; y < c.height; y++) for (let x = 0; x < c.width; x++) {
    if (d[(y * c.width + x) * 4 + 3] > 105) {
      on[y * c.width + x] = 1;
      if (x < x0) x0 = x; if (x > x1) x1 = x; if (y < y0) y0 = y; if (y > y1) y1 = y;
    }
  }
  if (x1 < 0) { g = { w: 0, h: 0, on: new Uint8Array(0), top: 0 }; bigCache.set(key, g); return g; }
  const gw = x1 - x0 + 1, gh = y1 - y0 + 1;
  const out = new Uint8Array(gw * gh);
  for (let y = 0; y < gh; y++) for (let x = 0; x < gw; x++) out[y * gw + x] = on[(y + y0) * c.width + x + x0];
  g = { w: gw, h: gh, on: out, top: y0 - pad };
  bigCache.set(key, g);
  return g;
}

// ---------------------------------------------------------------- sprites
const sprites = {};
let spritesWanted = false;
const waiting = new Set();                     // players to repaint when art or the face arrives
function loadSprites() {
  if (spritesWanted) return;
  spritesWanted = true;
  const ready = () => { bigCache.clear(); waiting.forEach((p) => p.refresh()); };
  for (const name of Object.keys(DMD_SPRITES)) {
    const im = new Image();
    im.onload = () => {
      const c = document.createElement("canvas");
      c.width = im.naturalWidth; c.height = im.naturalHeight;
      const ctx = c.getContext("2d", { willReadFrequently: true });
      ctx.drawImage(im, 0, 0);
      const d = ctx.getImageData(0, 0, c.width, c.height).data;
      const px = new Uint8Array(c.width * c.height);
      for (let i = 0; i < px.length; i++) px[i] = d[i * 4 + 3] < 128 ? 255 : Math.round(d[i * 4] / 85);
      const n = DMD_SPRITES[name];
      sprites[name] = { w: c.width / n, h: c.height, n, sw: c.width, px };
      ready();
    };
    im.src = new URL("../img/donate/" + name + ".png", import.meta.url).href;
  }
  if (document.fonts && document.fonts.load) {
    document.fonts.load(BIG_FACE.replace("%", 20), "$0123456789").then(ready, () => {});
  }
}

// ------------------------------------------------------------------ inks
// the colour looks: [low, mid, full] for each kind of thing on the display
const INK = {
  base: ["#7a3a06", "#e88a1c", "#fff3d0"],
  text: ["#6a3200", "#ff9a1f", "#ffe24a"],
  fig: ["#14601e", "#35c648", "#a8ff7a"],
  spark: ["#6a6a6a", "#cfcfcf", "#ffffff"],
  pup: ["#6b3d17", "#cf9254", "#fff1d6"],
  cat: ["#6a2f08", "#e8801c", "#ffdca6"],
  heart: ["#6a0c20", "#e0244f", "#ff7a98"],
  gold: ["#6a4c00", "#dba800", "#fff27a"],
  ribbon: ["#14307a", "#2f72ff", "#a6caff"],
  house: ["#6a2012", "#dc4a2c", "#ffd4b6"],
  paw: ["#6a1e44", "#e2609e", "#ffc4de"],
  bone: ["#555555", "#bdbdbd", "#ffffff"],
};
const INKS = Object.keys(INK);
const SPRITE_INK = {
  pup_walk: "pup", pup_run: "pup", pup_face: "pup", pets: "pup", hug: "pup", cat_walk: "cat", cat_face: "cat",
  rosette: "ribbon", trophy: "gold", star: "gold", house: "house", heart: "heart", paw: "paw", bone: "bone",
};
const inkOf = (name) => INKS.indexOf(name);
export const DMD_LOOKS = ["amber", "color", "lcd"];

// the LCD look's pictures: the same cells as the dot sprites at six times
// the detail, grey = light and dark, tinted here with the sprite's ink
const lcdArt = {};
let lcdWanted = false;
const rgb = (hex) => [1, 3, 5].map((k) => parseInt(hex.substr(k, 2), 16));
function loadLcd() {
  if (lcdWanted) return;
  lcdWanted = true;
  for (const name of Object.keys(DMD_SPRITES)) {
    const im = new Image();
    im.onload = () => {
      const c = document.createElement("canvas");
      c.width = im.naturalWidth; c.height = im.naturalHeight;
      const ctx = c.getContext("2d", { willReadFrequently: true });
      ctx.drawImage(im, 0, 0);
      const id = ctx.getImageData(0, 0, c.width, c.height), d = id.data;
      const ink = INK[SPRITE_INK[name] || "base"];
      const lo = rgb(ink[0]).map((v) => v * 0.3), mid = rgb(ink[1]), hi = rgb(ink[2]);
      for (let i = 0; i < d.length; i += 4) {
        const l = d[i] / 255;
        for (let k = 0; k < 3; k++) d[i + k] = l < 0.5 ? lo[k] + (mid[k] - lo[k]) * l * 2 : mid[k] + (hi[k] - mid[k]) * (l * 2 - 1);
      }
      ctx.putImageData(id, 0, 0);
      lcdArt[name] = c;
      waiting.forEach((p) => p.refresh());
    };
    im.src = new URL("../img/donate/lcd/" + name + ".png", import.meta.url).href;
  }
  if (document.fonts && document.fonts.load) {
    document.fonts.load("700 20px " + LCD_FACE, "ABC").then(() => waiting.forEach((p) => p.refresh()), () => {});
  }
}
const LCD_FACE = '"IBM Plex Sans", "Segoe UI", Arial, sans-serif';

// ------------------------------------------------------------- the buffer
class Buf {
  constructor() { this.px = new Uint8Array(W * H); this.ink = new Uint8Array(W * H); this.pen = 0; }
  clear(v = 0) { this.px.fill(v); this.ink.fill(0); }
  set(x, y, v) { if (x >= 0 && x < W && y >= 0 && y < H) { this.px[y * W + x] = v; this.ink[y * W + x] = this.pen; } }
  // what follows is drawn in this ink, until the next call says otherwise
  dip(name) { const was = this.pen; this.pen = inkOf(name); return was; }
  rect(x, y, w, h, v) { for (let j = 0; j < h; j++) for (let i = 0; i < w; i++) this.set(x + i, y + j, v); }
  invert() { for (let i = 0; i < this.px.length; i++) this.px[i] = 3 - this.px[i]; }
  // a sprite's frame with its left top at x, y; dim > 0 lowers every dot,
  // flip turns it to face the other way
  blit(name, frame, x, y, dim = 0, flip = false) {
    const s = sprites[name];
    if (!s) return;
    x = Math.round(x); y = Math.round(y);
    const f = ((frame % s.n) + s.n) % s.n;
    const was = this.dip(SPRITE_INK[name] || "base");
    for (let j = 0; j < s.h; j++) for (let i = 0; i < s.w; i++) {
      const v = s.px[j * s.sw + f * s.w + (flip ? s.w - 1 - i : i)];
      if (v !== 255) this.set(x + i, y + j, Math.max(v ? 1 : 0, v - dim));
    }
    this.pen = was;
  }
  spriteW(name) { return sprites[name] ? sprites[name].w : 0; }
  textW(str, scale = 1) { return str.length ? (str.length * 6 - 1) * scale : 0; }
  text(str, x, y, v = 3, scale = 1) {
    x = Math.round(x);
    const was = this.dip("text");
    for (const ch of str) {
      const k = ch.charCodeAt(0) - 32;
      if (k >= 0 && k * 10 < FONT.length) {
        for (let col = 0; col < 5; col++) {
          const bits = parseInt(FONT.substr(k * 10 + col * 2, 2), 16);
          for (let row = 0; row < 7; row++) if (bits & (1 << row)) this.rect(x + col * scale, y + row * scale, scale, scale, v);
        }
      }
      x += 6 * scale;
    }
    this.pen = was;
  }
  ctext(str, cx, y, v = 3, scale = 1) { this.text(str, cx - this.textW(str, scale) / 2, y, v, scale); }
  // text that ends at xr
  rtext(str, xr, y, v = 3) { this.text(str, xr - this.textW(str), y, v); }
  // a line that fits its box, or slides through it when it is too long
  line(str, x, w, y, t, v = 3) {
    const tw = this.textW(str);
    if (tw <= w) { this.text(str, x + (w - tw) / 2, y, v); return; }
    const over = tw - w, lap = over + 50;
    const k = Math.max(0, Math.min(over, (t % lap) - 20));
    const first = Math.floor(k / 6);
    for (let i = first; i < str.length; i++) {
      const gx = x + i * 6 - k;
      if (gx + 5 > x + w) break;
      if (gx >= x) this.text(str[i], gx, y, v);
    }
  }
  // big figures centred on cx, the top of their capitals at y (a dollar
  // sign reaches a dot or two past it); `rim` puts a ring of that step around them
  big(str, cx, y, h, v = 3, rim = 0) {
    const g = bigGlyphs(str, h);
    y += g.top;
    const x = Math.round(cx - g.w / 2);
    const was = this.dip("fig");
    if (rim) {
      for (let j = 0; j < g.h; j++) for (let i = 0; i < g.w; i++) {
        if (g.on[j * g.w + i]) for (let b = -1; b <= 1; b++) for (let a = -1; a <= 1; a++) this.set(x + i + a, y + j + b, rim);
      }
    }
    for (let j = 0; j < g.h; j++) for (let i = 0; i < g.w; i++) if (g.on[j * g.w + i]) this.set(x + i, y + j, v);
    this.pen = was;
    return g.w;
  }
  bigW(str, h) { return bigGlyphs(str, h).w; }
  // the tallest of the heights that lets the figures fit in w
  bigFit(str, w, heights) {
    for (const h of heights) if (bigGlyphs(str, h).w <= w) return h;
    return heights[heights.length - 1];
  }
  // a twinkle: a point that opens into a small cross and closes again
  twinkle(x, y, age) {
    if (age < 0 || age > 7) return;
    const was = this.dip("spark");
    this.set(x, y, 3);
    if (age > 1 && age < 6) { this.set(x - 1, y, 2); this.set(x + 1, y, 2); this.set(x, y - 1, 2); this.set(x, y + 1, 2); }
    if (age === 3 || age === 4) { this.set(x - 2, y, 1); this.set(x + 2, y, 1); this.set(x, y - 2, 1); this.set(x, y + 2, 1); }
    this.pen = was;
  }
  twinkles(t, spots, every = 9) {
    spots.forEach((p, i) => this.twinkle(p[0], p[1], (t + i * 5) % (every * spots.length / 2 | 0 || every)));
  }
}

// The LCD look: the same calls, drawn smooth on a canvas `S` pixels to the dot.
class LcdBuf extends Buf {
  begin(g, S) { this.g = g; this.S = S; }
  col(v, ink) { return v <= 0 ? "#060b18" : INK[ink][Math.min(3, v) - 1]; }
  clear(v = 0) {
    const g = this.g, S = this.S;
    g.globalAlpha = 1; g.globalCompositeOperation = "source-over";
    g.shadowColor = "transparent";
    if (v) { g.fillStyle = "#fff6dc"; g.fillRect(0, 0, W * S, H * S); return; }
    const gr = g.createLinearGradient(0, 0, 0, H * S);
    gr.addColorStop(0, "#15305f"); gr.addColorStop(0.55, "#0a1836"); gr.addColorStop(1, "#040814");
    g.fillStyle = gr; g.fillRect(0, 0, W * S, H * S);
  }
  set(x, y, v) { this.rect(x, y, 1, 1, v); }
  rect(x, y, w, h, v) { const g = this.g, S = this.S; g.fillStyle = this.col(v, "spark"); g.fillRect(x * S, y * S, w * S, h * S); }
  invert() {
    const g = this.g, S = this.S;
    g.globalCompositeOperation = "difference"; g.fillStyle = "#fff"; g.fillRect(0, 0, W * S, H * S);
    g.globalCompositeOperation = "source-over";
  }
  blit(name, frame, x, y, dim = 0, flip = false) {
    const s = sprites[name], im = lcdArt[name], g = this.g, S = this.S;
    if (!s || !im) return;
    const f = ((frame % s.n) + s.n) % s.n, cw = im.width / s.n;
    g.save();
    g.globalAlpha = 1 - dim * 0.3;
    g.translate((flip ? x + s.w : x) * S, y * S);
    if (flip) g.scale(-1, 1);
    g.drawImage(im, f * cw, 0, cw, im.height, 0, 0, s.w * S, s.h * S);
    g.restore();
  }
  // words in the app's face, capitals seven dots tall, no wider than the dot font sets them
  put(str, x, y, v, scale, align) {
    if (!str) return;
    const g = this.g, S = this.S;
    g.save();
    g.font = "700 " + (10 * scale * S) + "px " + LCD_FACE;
    g.textAlign = align; g.textBaseline = "alphabetic";
    g.shadowColor = "rgba(0, 0, 0, .7)"; g.shadowOffsetY = S * 0.5; g.shadowBlur = S * 0.6;
    g.fillStyle = this.col(v, "text");
    g.fillText(str, x * S, (y + 7 * scale) * S, this.textW(str, scale) * S);
    g.restore();
  }
  text(str, x, y, v = 3, scale = 1) { this.put(str, x, y, v, scale, "left"); }
  ctext(str, cx, y, v = 3, scale = 1) { this.put(str, cx, y, v, scale, "center"); }
  rtext(str, xr, y, v = 3) { this.put(str, xr, y, v, 1, "right"); }
  line(str, x, w, y, t, v = 3) {
    const tw = this.textW(str);
    if (tw <= w) { this.put(str, x + w / 2, y, v, 1, "center"); return; }
    const over = tw - w, lap = over + 50, g = this.g, S = this.S;
    const k = Math.max(0, Math.min(over, (t % lap) - 20));
    g.save();
    g.beginPath(); g.rect(x * S, (y - 2) * S, w * S, 12 * S); g.clip();
    this.put(str, x - k, y, v, 1, "left");
    g.restore();
  }
  big(str, cx, y, h, v = 3) {
    const g = this.g, S = this.S;
    g.save();
    g.font = BIG_FACE.replace("%", (h / 0.7) * S);
    g.textAlign = "center"; g.textBaseline = "alphabetic";
    g.shadowColor = "rgba(0, 0, 0, .7)"; g.shadowOffsetY = S * 0.6; g.shadowBlur = S * 0.8;
    g.fillStyle = this.col(v, "fig");
    g.fillText(str, cx * S, (y + h) * S);
    g.restore();
    return this.bigW(str, h);
  }
  // a four-point star that opens and closes
  twinkle(x, y, age) {
    if (age < 0 || age > 7) return;
    const g = this.g, S = this.S, r = (age < 4 ? age + 1 : 8 - age) * 0.8 * S;
    const px = (x + 0.5) * S, py = (y + 0.5) * S, q = r * 0.22;
    g.fillStyle = "#fff";
    g.beginPath();
    g.moveTo(px, py - r); g.lineTo(px + q, py - q); g.lineTo(px + r, py); g.lineTo(px + q, py + q);
    g.lineTo(px, py + r); g.lineTo(px - q, py + q); g.lineTo(px - r, py); g.lineTo(px - q, py - q);
    g.fill();
  }
}

// ------------------------------------------------------------------ shows
const WALK = [0, 1, 2, 1];
const up = dmdText;
const flashAll = (b, t) => b.clear(t % 4 < 2 ? 3 : 0);
// figures counting up to their value over `over` frames
function counted(text, t, over) {
  if (t >= over) return text;
  const m = /[\d,]+/.exec(text);
  if (!m) return text;
  const n = Number(m[0].replace(/,/g, ""));
  if (!isFinite(n) || n <= 0) return text;
  const k = Math.round(n * (t / over) * (t / over));
  return text.replace(m[0], k.toLocaleString("en-US"));
}

const sTotal = {
  len: 100, stillAt: 60,
  draw(b, t, d) {
    b.blit("pets", 0, 2, 4);
    b.ctext(d.known ? "SHELTER GIFTS" : "ANIMAL SHELTERS", 85, 1, 2);
    const text = d.known ? d.totalText : "ADD YOURS";
    const h = b.bigFit(text, 82, [19, 16, 13, 11]);
    b.big(counted(text, t, 24), 85, 11 + ((19 - h) >> 1), h);
    if (t > 26) b.twinkles(t, [[46, 13], [124, 27], [121, 11], [47, 28]], 10);
  },
};
const sToGo = {
  len: 132, stillAt: 60, on: (d) => !!d.toGo,
  draw(b, t, d) {
    b.ctext(t < 66 ? up("NEXT GOAL " + d.nextText) : up(d.toGo), 64, 2, 3);
    const x = -32 + t * 1.6;
    const bob = Math.floor(t / 3) % 2;
    b.blit("cat_walk", WALK[Math.floor(t / 3) % 4], x - 40, 14);
    b.blit("pup_walk", WALK[Math.floor(t / 3 + 1) % 4], x, 13);
    b.blit("bone", 0, x + 40, 17 + bob);
  },
};
const sMilestone = {
  len: 90, stillAt: 40, on: (d) => !!d.milestone,
  draw(b, t, d) {
    b.blit("trophy", 0, 3, 2);
    b.ctext("WE REACHED", 83, 1, 2);
    b.big(d.milestone.text, 83, 10, b.bigFit(d.milestone.text, 84, [13, 11]));
    if (d.milestone.date) b.ctext(up(d.milestone.date).slice(0, 14), 83, 25, t % 20 < 14 ? 3 : 2);
    b.twinkles(t, [[40, 5], [125, 20], [38, 27], [124, 4]], 10);
  },
};
// the place given the most, the way a machine names its grand champion
const sChamp = {
  len: 110, stillAt: 16, on: (d) => !!d.top,
  draw(b, t, d) {
    b.blit("house", 0, 3, 3);
    b.ctext("GRAND CHAMPION", 83, 1, t % 12 < 8 ? 3 : 1);
    b.line(up(d.top.where), 40, 86, 10, t, 2);
    b.big(d.top.amount, 83, 20, b.bigFit(d.top.amount, 84, [11, 9]));
  },
};
// the next three places, one row at a time
const sScores = {
  len: 120, stillAt: 70, on: (d) => !!(d.places && d.places.length > 1),
  draw(b, t, d) {
    b.ctext("HIGH SCORES", 64, 0, t % 12 < 8 ? 3 : 2);
    d.places.slice(1, 4).forEach((p, r) => {
      if (t < 8 + r * 10) return;
      const y = 9 + r * 8, amount = up(p.amount), aw = b.textW(amount);
      b.text(String(r + 2), 2, y, 2);
      b.text(up(p.where).slice(0, Math.max(0, Math.floor((108 - aw) / 6))), 14, y, 3);
      b.rtext(amount, 126, y, 3);
    });
  },
};
// the pets find each other
const sPlay = {
  len: 140, stillAt: 100,
  draw(b, t) {
    if (t < 58) {
      const k = Math.min(t, 44), step = t < 44 ? WALK[Math.floor(t / 3) % 4] : 1;
      b.ctext("AT THE SHELTER", 64, 1, 2);
      b.blit("pup_walk", step, -31 + k * 1.4, 13);
      b.blit("cat_walk", step, 128 - k * 1.4, 14, 0, true);
      if (t >= 44 && t % 6 < 4) b.blit("heart", 0, 57, 9);
      return;
    }
    b.blit("hug", 0, 47, 1);
    b.ctext("BEST", 23, 22, 3);
    b.ctext("FRIENDS", 105, 22, 3);
    for (let i = 0; i < 2; i++) {
      const k = (t + i * 13) % 26;
      b.blit("heart", 0, 16 + i * 82, 11 - k, k > 18 ? 2 : k > 12 ? 1 : 0);
    }
  },
};
const sLatest = {
  len: 100, stillAt: 10, on: (d) => !!d.latest,
  draw(b, t, d) {
    b.blit("pup_face", 0, 1, 1);
    b.ctext("LATEST GIFT", 84, 1, 2);
    b.big(d.latest.amount, 84, 10, b.bigFit(d.latest.amount, 84, [11, 9]));
    const where = up(d.latest.where);
    b.line(where ? "FROM " + where : "TO A SHELTER", 41, 86, 24, t, 3);
    const k = t % 30;
    if (k < 16) b.blit("heart", 0, 112, 12 - (k >> 2), k > 11 ? 1 : 0);
  },
};
// what a machine says where its credits go: nothing to pay here
const sFree = {
  len: 110, stillAt: 66,
  draw(b, t) {
    if (t < 46) {
      b.blit("paw", 0, 4, 12);
      b.blit("paw", 0, 110, 12);
      b.big("FREE PLAY", 64, 9, b.bigFit("FREE PLAY", 84, [15, 13, 11]), t % 14 < 9 ? 3 : 2);
      return;
    }
    b.ctext("NO MONEY TAKEN HERE", 64, 3, 3);
    b.ctext("GIVE TO ANY SHELTER", 64, 13, 2);
    b.ctext("THEN ADD IT HERE", 64, 23, t % 16 < 10 ? 3 : 1);
  },
};
const sAsk = {
  len: 80, stillAt: 4,
  draw(b, t) {
    b.blit("cat_face", 0, 92, 1);
    b.ctext("DID YOU GIVE?", 46, 3, 3);
    b.ctext("ADD IT TO", 46, 14, t % 16 < 10 ? 3 : 1);
    b.ctext("THE TALLY", 46, 23, t % 16 < 10 ? 3 : 1);
  },
};

// the first sight of a milestone the total has passed
const cFlash = { len: 12, draw: flashAll };
const cBig = {
  len: 56, stillAt: 20,
  draw(b, t, d) {
    const text = d.cheer.text;
    b.big(text, 64, 5, b.bigFit(text, 110, [22, 18, 14]));
    b.twinkles(t, [[8, 6], [118, 24], [14, 25], [112, 7], [24, 14], [104, 16]], 6);
    if (t % 10 < 4) b.invert();
  },
};
const cRun = {
  len: 64, stillAt: 30,
  draw(b, t) {
    b.ctext("MILESTONE REACHED", 64, 2, t % 8 < 5 ? 3 : 2);
    const x = -36 + t * 2.8;
    b.blit("cat_walk", WALK[Math.floor(t / 2) % 4], x - 44, 14);
    b.blit("pup_run", Math.floor(t / 3) % 2, x, 14);
    for (let i = 1; i < 4; i++) b.blit("heart", 0, x - 44 - i * 17, 17 + ((t + i * 3) % 6 < 3 ? 0 : 2), i - 1);
  },
};
const cTrophy = {
  len: 90, stillAt: 40,
  draw(b, t, d) {
    b.blit("rosette", 0, 4, 0);
    b.blit("trophy", 0, 95, 2);
    const text = d.cheer.text;
    b.big(text, 63, 3, b.bigFit(text, 58, [15, 13, 11, 9]));
    b.ctext("REACHED!", 63, 22, t % 10 < 6 ? 3 : 2);
    b.twinkles(t, [[36, 4], [91, 27], [34, 26], [92, 5]], 8);
  },
};

const sConfirm = {
  len: 40, stillAt: 0,
  draw(b, t, d) {
    b.blit("pup_face", 0, 2, 1);
    b.ctext("IS THAT RIGHT?", 84, 3, 3);
    b.big(d.amount, 84, 14, b.bigFit(d.amount, 84, [14, 12, 10]), t < 26 ? 3 : 2);
  },
};

const tThanks = {
  len: 60, stillAt: 30,
  draw(b, t) {
    b.blit("hug", 0, 3, 1);
    b.big("THANK YOU", 84, 4, 11);
    b.ctext("FROM ALL OF US", 84, 21, 2);
    for (let i = 0; i < 3; i++) {
      const k = (t + i * 9) % 27;
      if (t > i * 6) b.blit("heart", 0, 44 + i * 32, 16 - k, k > 18 ? 2 : k > 12 ? 1 : 0);
    }
  },
};
const tJackpot = {
  len: 76, stillAt: 46,
  draw(b, t, d) {
    if (d.held) {
      b.big(counted(d.hit, t, 22), 64, 3, b.bigFit(d.hit, 110, [15, 13, 11]));
      b.ctext("COUNTS AFTER A CHECK", 64, 23, 2);
    } else {
      b.big(counted(d.hit, t, 22), 64, 5, b.bigFit(d.hit, 96, [22, 18, 14, 11]));
    }
    b.twinkles(t, [[7, 7], [120, 24], [12, 24], [116, 6]], 6);
    if (!d.held && t > 24 && t < 60 && t % 10 < 4) b.invert();
  },
};

const SHOWS = {
  attract: { scenes: [sTotal, sToGo, sChamp, sScores, sPlay, sMilestone, sLatest, sFree, sAsk], loop: true, still: 0 },
  celebrate: { scenes: [cFlash, cBig, cRun, cTrophy], still: 3 },
  confirm: { scenes: [sConfirm], loop: true, still: 0 },
  thanks: { scenes: [cFlash, tThanks, tJackpot], still: 2 },
};

// ----------------------------------------------------------------- player
// amber: the display's glass, then a dot at each step
const GLASS = "#0c0603";
const STEP = ["#2a1405", "#8a4206", "#d9740c", "#ffb433"];
const WIPE = 8;

export class DmdPlayer {
  constructor(canvas) {
    this.canvas = canvas;
    this.buf = new Buf();
    this.lcd = new LcdBuf();
    this.look = "amber";
    this.prev = new Uint8Array(W * H); this.prevInk = new Uint8Array(W * H);
    this.out = new Uint8Array(W * H); this.outInk = new Uint8Array(W * H);
    this.shown = new Uint16Array(W * H).fill(0xffff);
    this.dots = new Map();
    this.show = null; this.data = {}; this.i = 0; this.t = 0; this.wipe = 0; this.kind = 0;
    this.pitch = 0; this.raf = 0; this.last = 0; this.done = null;
    this.paused = false; this.onScene = null;
    waiting.add(this);
    loadSprites();
  }
  // the dots' size: whole device pixels, enough to fill the box (the page
  // scales the canvas the last few percent)
  fit(width) {
    const dpr = window.devicePixelRatio || 1;
    const p = Math.max(3, Math.min(Math.ceil(width * dpr / W), 12));
    if (p === this.pitch) return;
    this.pitch = p;
    this.canvas.width = W * p; this.canvas.height = H * p;
    this.dots = new Map();
    this.shown.fill(0xffff);
    // the LCD look draws on `cur`; `old` keeps the last scene for the fade
    this.cur = document.createElement("canvas"); this.old = document.createElement("canvas");
    this.cur.width = this.old.width = W * p; this.cur.height = this.old.height = H * p;
    if (still()) this.refresh(); else this.paint();
  }
  // one dot's picture: its step, and in the colour look its ink
  dot(code) {
    let c = this.dots.get(code);
    if (c) return c;
    const p = this.pitch, step = code & 3, color = this.look === "color";
    c = document.createElement("canvas");
    c.width = c.height = p;
    const g = c.getContext("2d");
    g.fillStyle = GLASS; g.fillRect(0, 0, p, p);
    g.fillStyle = !step ? (color ? "#1f1a16" : STEP[0]) : color ? INK[INKS[code >> 2] || "base"][step - 1] : STEP[step];
    g.beginPath(); g.arc(p / 2, p / 2, p * (step ? 0.43 : 0.36), 0, Math.PI * 2); g.fill();
    this.dots.set(code, c);
    return c;
  }
  // amber | color | lcd
  setLook(look) {
    if (DMD_LOOKS.indexOf(look) < 0 || look === this.look) return;
    this.look = look;
    this.dots = new Map();
    this.shown.fill(0xffff);
    this.wipe = 0;
    if (look === "lcd") loadLcd();
    if (still()) this.refresh();
  }
  // keep what is up now, for the wipe to the next picture
  snap() {
    if (this.look === "lcd") { if (this.old) this.old.getContext("2d").drawImage(this.canvas, 0, 0); return; }
    this.prev.set(this.out); this.prevInk.set(this.outInk);
  }
  // a scene's frame, drawn in the look that is on
  render(sc, t) {
    let b = this.buf;
    if (this.look === "lcd") {
      if (!this.cur) return;
      b = this.lcd;
      b.begin(this.cur.getContext("2d"), this.pitch);
    }
    b.clear();
    try { sc.draw(b, t, this.data); } catch (e) { /* a frame without its figures */ }
  }
  present() {
    if (this.look !== "lcd") { this.mix(); this.paint(); return; }
    if (!this.cur) return;
    const g = this.canvas.getContext("2d");
    g.globalAlpha = 1;
    if (this.wipe > 0) {
      g.drawImage(this.old, 0, 0);
      g.globalAlpha = 1 - (this.wipe - 1) / WIPE;
      this.wipe--;
    }
    g.drawImage(this.cur, 0, 0);
    g.globalAlpha = 1;
  }
  play(show, data, done) {
    this.data = data || {};
    this.done = done || null;
    if (show === this.show) return;                // new figures, the same show: carry on
    this.snap();
    this.show = show; this.i = -1; this.t = 0;
    this.advance(true);
    clearTimeout(this.hold);
    if (still()) {
      // a show that ends is held as one frame, then makes way like any other
      if (!(SHOWS[show] || SHOWS.attract).loop) this.hold = setTimeout(() => this.end(), 6000);
      this.refresh();
      return;
    }
    this.wipe = WIPE;
    if (!this.raf) { this.last = 0; this.raf = requestAnimationFrame((ts) => this.frame(ts)); }
  }
  scenes() { return (SHOWS[this.show] || SHOWS.attract).scenes; }
  // the next scene that has something to say; true when the show ran out
  advance(first) {
    const sh = SHOWS[this.show] || SHOWS.attract;
    for (let n = 0; n <= sh.scenes.length; n++) {
      this.i++;
      if (this.i >= sh.scenes.length) {
        if (!sh.loop && !first) return true;
        this.i = 0;
      }
      const sc = sh.scenes[this.i];
      if (!sc.on || sc.on(this.data)) break;
    }
    this.t = 0;
    if (this.onScene) this.onScene();
    return false;
  }
  // the scenes with something to say, by their place in the show
  active() {
    const out = [];
    this.scenes().forEach((sc, k) => { if (!sc.on || sc.on(this.data)) out.push(k); });
    return out;
  }
  // "2/9": the third of nine screens is up
  where() {
    const a = this.active();
    return Math.max(0, a.indexOf(this.i)) + "/" + a.length;
  }
  // the attract show turned to another screen by hand: `dir` steps, or `to` names one
  go(dir, to) {
    if (this.show !== "attract") return;
    const a = this.active(), n = a.length;
    if (!n) return;
    const k = to != null ? to : Math.max(0, a.indexOf(this.i)) + dir;
    this.snap();
    this.i = a[((k % n) + n) % n];
    this.t = this.paused ? this.scenes()[this.i].stillAt || 0 : 0;
    if (still()) this.refresh(); else { this.wipe = WIPE; this.kind++; }
    if (this.onScene) this.onScene();
  }
  // a paused attract show holds its frame; the other shows still play
  pause(flag) { this.paused = !!flag; }
  frame(ts) {
    this.raf = requestAnimationFrame((x) => this.frame(x));
    if (!this.last) this.last = ts - 1000 / DMD_FPS;
    if (ts - this.last < 1000 / DMD_FPS - 1) return;
    this.last = ts - this.last > 250 ? ts : this.last + 1000 / DMD_FPS;
    this.step();
  }
  step() {
    const sc = this.scenes()[this.i];
    this.render(sc, this.t);
    this.present();
    if (this.paused && this.show === "attract") return;
    this.t++;
    if (this.t >= sc.len) {
      this.snap();
      if (this.advance(false)) {
        this.end();
        return;
      }
      if (this.scenes().length > 1 || this.scenes()[this.i] !== sc) { this.wipe = WIPE; this.kind++; }
    }
  }
  // a show ran out: tell its owner, and go back to the attract show
  end() {
    const done = this.done;
    this.done = null;
    this.show = null;
    if (done) done();
    if (!this.show) this.play("attract", this.data);
  }
  // the wipe from the last scene's picture to this one's
  mix() {
    const a = this.prev, b = this.buf.px, o = this.out;
    const ai = this.prevInk, bi = this.buf.ink, oi = this.outInk;
    if (this.wipe <= 0) { o.set(b); oi.set(bi); return; }
    const k = 1 - (this.wipe - 1) / WIPE;
    this.wipe--;
    const kind = this.kind % 4;
    for (let y = 0; y < H; y++) for (let x = 0; x < W; x++) {
      let fresh;
      if (kind === 0) fresh = (x % 16) < 16 * k;                              // blinds
      else if (kind === 1) fresh = Math.abs(x - W / 2) < (W / 2) * k;         // curtains open
      else if (kind === 2) fresh = ((x * 7 + y * 13) % 16) < 16 * k;          // dissolve
      else fresh = (y % 8) < 8 * k;                                           // shutters
      o[y * W + x] = fresh ? b[y * W + x] : a[y * W + x];
      oi[y * W + x] = fresh ? bi[y * W + x] : ai[y * W + x];
    }
  }
  paint() {
    if (!this.pitch || this.look === "lcd") return;
    const g = this.canvas.getContext("2d");
    const p = this.pitch, o = this.out, oi = this.outInk, s = this.shown, color = this.look === "color";
    for (let i = 0; i < o.length; i++) {
      const code = color && o[i] ? oi[i] * 4 + o[i] : o[i];
      if (code === s[i]) continue;
      s[i] = code;
      g.drawImage(this.dot(code), (i % W) * p, ((i / W) | 0) * p);
    }
  }
  // one frame again: the art or the face arrived, or the app holds still
  refresh() {
    if (!this.show) return;
    if (still()) {
      const sh = SHOWS[this.show] || SHOWS.attract;
      let sc = sh.loop ? sh.scenes[this.i] : null;
      if (!sc || (sc.on && !sc.on(this.data))) sc = sh.scenes[sh.still];
      this.wipe = 0;
      this.render(sc, sc.stillAt || 0);
      this.present();
      return;
    }
    this.paint();
  }
  stop() {
    clearTimeout(this.hold);
    if (this.raf) cancelAnimationFrame(this.raf);
    this.raf = 0;
    waiting.delete(this);
  }
}

// `show`: attract | celebrate | confirm | thanks.  `data`: the figures the
// scenes print.  `onDone`: a show that ends (celebrate, thanks) ran out.
// Under the dots, the attract show's controls: back, a pip for each screen,
// pause, on.  A click on the dots turns to the next screen too.  The look
// (amber dots, colour dots, LCD) is picked there as well and kept.
const LOOK_KEY = "pad.donate.look";
const LOOK_NAMES = { amber: "Amber", color: "Color", lcd: "LCD" };
const LOOK_TIPS = {
  amber: "Amber dots, like a 90s machine.",
  color: "The same dots in color.",
  lcd: "A smooth color screen, like a newer machine.",
};
export function Dmd({ show, data, label, onDone }) {
  const box = useRef(null);
  const cv = useRef(null);
  const pl = useRef(null);
  const [at, setAt] = useState("0/1");
  const [paused, setPaused] = useState(false);
  const [look, setLook] = useState(() => {
    try { const v = localStorage.getItem(LOOK_KEY); return DMD_LOOKS.indexOf(v) < 0 ? "amber" : v; } catch (e) { return "amber"; }
  });
  const pick = (v) => { setLook(v); try { localStorage.setItem(LOOK_KEY, v); } catch (e) { /* private mode */ } };
  useEffect(() => {
    const p = new DmdPlayer(cv.current);
    pl.current = p;
    p.onScene = () => setAt(p.where());
    const size = () => p.fit(cv.current.clientWidth || box.current.clientWidth);
    size();
    const ro = typeof ResizeObserver === "function" ? new ResizeObserver(size) : null;
    if (ro) ro.observe(box.current);
    return () => { if (ro) ro.disconnect(); p.onScene = null; p.stop(); };
  }, []);
  useEffect(() => {
    pl.current.pause(paused);
    pl.current.setLook(look);
    pl.current.play(show, data, onDone);
    if (still()) pl.current.refresh();
    setAt(pl.current.where());
  });
  const [i, n] = at.split("/").map(Number);
  const live = show === "attract" && n > 1;
  const go = (dir, to) => { if (pl.current) pl.current.go(dir, to); };
  return html`<div class=${"sx-dmd is-" + look} ref=${box}>
    <canvas ref=${cv} role="img" aria-label=${label} class=${cx(live && "is-live")} onClick=${() => go(1)}></canvas>
    <div class="sx-dmd-ctl">
      <button type="button" class="sx-dmd-btn" disabled=${!live} aria-label="Previous screen" onClick=${() => go(-1)}
        ...${tip("Previous screen")}><${Icon} name="prev" /></button>
      <span class="sx-dmd-pips">${live ? Array.from({ length: n }, (_, k) => html`<button type="button" key=${k}
        class=${cx("sx-dmd-pip", k === i && "is-on")} aria-label=${"Screen " + (k + 1) + " of " + n}
        aria-current=${k === i ? "true" : null} onClick=${() => go(0, k)}></button>`) : null}</span>
      <span class="sx-dmd-look" role="group" aria-label="How the display looks">${DMD_LOOKS.map((v) => html`<button type="button"
        key=${v} class=${cx("sx-dmd-pick", v === look && "is-on")} aria-pressed=${v === look} onClick=${() => pick(v)}
        ...${tip(LOOK_TIPS[v])}>${LOOK_NAMES[v]}</button>`)}</span>
      ${still() ? null : html`<button type="button" class="sx-dmd-btn" disabled=${!live} aria-pressed=${paused}
        aria-label=${paused ? "Play the display" : "Pause the display"} onClick=${() => setPaused(!paused)}
        ...${tip(paused ? "Play the display" : "Pause the display")}><${Icon} name=${paused ? "play" : "pause"} /></button>`}
      <button type="button" class="sx-dmd-btn" disabled=${!live} aria-label="Next screen" onClick=${() => go(1)}
        ...${tip("Next screen")}><${Icon} name="next" /></button>
    </div>
  </div>`;
}

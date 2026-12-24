// Column widths fitted to what the cells hold (Audio, Images).
let ctx = null;
export function textWidth(font, text, spacing = 0) {
  if (!ctx) ctx = document.createElement("canvas").getContext("2d");
  if (!ctx) return 0;
  ctx.font = font;
  return ctx.measureText(text).width + spacing * text.length;
}

export function fonts() {
  const cs = getComputedStyle(document.documentElement);
  const v = (n, d) => cs.getPropertyValue(n).trim() || d;
  const sans = v("--sans", "sans-serif");
  return { sans, mono: v("--mono", "monospace"), cond: v("--cond", sans) };
}

// the widest of the values, up to max px
export function widest(font, values, max = 480) {
  let w = 0;
  for (const v of values) {
    const x = textWidth(font, String(v == null ? "" : v));
    if (x > w) { w = x; if (w >= max) break; }
  }
  return Math.ceil(w) + 6;
}

// a heading, with room for the ▲/▼ and the drag grip
export function headWidth(cond, label) {
  const font = `600 12px ${cond}`;
  return Math.ceil(textWidth(font, label.toUpperCase(), 0.72) + textWidth(font, " ▼", 0.72)) + 16;
}

// The narrowest a row can be: past that the list scrolls sideways, and rows given this as their min-width keep their
// background all the way across.  Each column counts its dragged width, or the first px in its own ("minmax(220px,1fr)").
export function rowMin(columns, widths, { gap = 10, pad = 20 } = {}) {
  return Math.ceil(columns.reduce((a, c, i) => {
    const px = /([\d.]+)px/.exec(c.width || "");
    return a + ((i < columns.length - 1 && widths && widths[c.key]) || (px ? +px[1] : 0));
  }, 0) + gap * (columns.length - 1) + pad);
}

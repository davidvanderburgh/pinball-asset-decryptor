// PAD-2759: the files of the Auto loudness balancing window as bars, one per file, as high as each plays.
// The scale is fixed, so bars don't shift while others come in. A bar stands in its file's place in the list and keeps it.
// The moves are CSS (css/tabs/audio.css .lb-*), so they are at once with reduced motion.
import { html, useRef, useState, cx } from "./ui.js";

export const LOW = -40, HIGH = 0;              // LUFS at the foot and the top
const LEVEL_SPREAD = 250;                      // ms from the first bar setting off to the last, when they level

// LUFS as a share of the height, 0 to 100
export const heightOf = (est) => Math.max(0, Math.min(100, (est - LOW) / (HIGH - LOW) * 100));

// What the line under the bars says of one file
export function barWords(bar, line) {
  if (!bar) return "Not measured yet.";
  if (bar.state === "none") return "PAD can't measure this file, so it keeps its loudness.";
  const at = `Plays at ${bar.est.toFixed(1)} LUFS`;
  if (bar.state === "kept") return `${at}. The stock sound is too quiet to match to, so it keeps its loudness.`;
  if (line == null) return `${at}.`;
  const d = bar.est - line, by = Math.abs(d).toFixed(1);
  if (bar.state === "short") return d < 0 ? `${at}, ${by} dB under the line. Its boost is at the 12 dB limit.`
    : `${at}, ${by} dB over the line. Its boost is at the 12 dB limit.`;
  if (Math.abs(d) < 0.55) return `${at}, on the line.`;
  return d < 0 ? `${at}, ${by} dB under the line.` : `${at}, ${by} dB over the line.`;
}

// files: [{key, label}] in the list's order. bars: {key: {est, state}}, a file's once it is measured. ideal: the ideal
// file's key. leveling: the bars move to or from the line (slower, one after the other) rather than come in.
export function LoudBars({ files, bars, ideal, leveling }) {
  const [at, setAt] = useState(-1);
  const row = useRef(null);
  const n = files.length;
  const mark = ideal && bars[ideal];
  const line = mark && mark.est != null ? mark.est : null;
  const seen = files.map((f) => bars[f.key]).filter(Boolean);
  const count = (state) => seen.filter((b) => b.state === state).length;
  const short = count("short"), kept = count("kept"), none = count("none");
  const cur = at >= 0 && at < n ? files[at] : null;
  const point = (e) => {
    const cols = row.current.children, x = e.clientX;
    if (!cols.length) return;
    const a = cols[0].getBoundingClientRect(), z = cols[n - 1].getBoundingClientRect();
    setAt(x < a.left || x > z.right ? -1 : Math.min(n - 1, Math.floor((x - a.left) / (z.right - a.left) * n)));
  };
  const key = (e) => {
    const to = { ArrowLeft: at < 0 ? n - 1 : Math.max(0, at - 1), ArrowRight: Math.min(n - 1, at + 1), Home: 0, End: n - 1 }[e.key];
    if (to == null || e.ctrlKey || e.altKey || e.metaKey) return;
    e.preventDefault();
    setAt(to);
    const c = row.current.children[to];
    if (c) c.scrollIntoView({ block: "nearest", inline: "nearest" });
  };
  const total = `${n} file${n === 1 ? "" : "s"}`;
  const rest = seen.length < n ? `Measured ${seen.length} of ${n} files`
    : short ? `${total}, ${short} stopped short of the line` : total;
  return html`<div class="lb">
    <div class="lb-box">
      <div class="lb-scale" aria-hidden="true">${[-10, -20, -30].map((v) => html`<span style=${`bottom:${heightOf(v)}%`}>${v}</span>`)}</div>
      <div class="lb-view" tabindex="0" role="group" aria-label=${`How loud each file plays: ${rest}`} onKeyDown=${key}
        onBlur=${() => setAt(-1)}>
        <div class=${cx("lb-plot", leveling && "leveling")} style=${`min-width:${n * 2}px;--gap:${n > 110 ? 1 : n > 40 ? 2 : 6}px`}
          onPointerMove=${point} onPointerLeave=${() => setAt(-1)}>
          ${[-10, -20, -30].map((v) => html`<i class="lb-grid" style=${`bottom:${heightOf(v)}%`}></i>`)}
          <div class="lb-row" ref=${row}>
            ${files.map((f, i) => {
              const b = bars[f.key], h = b && b.est != null ? heightOf(b.est) : 0;
              const gap = b && b.state === "short" && line != null ? heightOf(line) - h : 0;
              return html`<div key=${f.key} class=${cx("lb-col", b && b.state, f.key === ideal && "ideal", i === at && "at")}
                style=${`--h:${h}%;--wait:${n > 1 ? Math.round(i / (n - 1) * LEVEL_SPREAD) : 0}ms`}>
                ${b ? html`<b></b>` : null}
                ${gap ? html`<i class=${cx("lb-gap", gap < 0 && "over")} style=${`bottom:${Math.min(h, h + gap)}%;height:${Math.abs(gap)}%`}></i>` : null}
                ${f.key === ideal && b ? html`<i class="lb-mark"></i>` : null}
              </div>`;
            })}
          </div>
          ${line != null ? html`<i class="lb-line" style=${`bottom:${heightOf(line)}%`}></i>` : null}
        </div>
      </div>
      <div class="lb-scale lb-name" aria-hidden="true">${line != null ? html`<span style=${`bottom:${heightOf(line)}%`}>${line.toFixed(1)} LUFS</span>` : null}</div>
    </div>
    <div class="lb-read small" aria-live="polite">
      <div class=${cx("ellip", cur && "mono")}>${cur ? cur.label : rest}</div>
      <div class="muted ellip">${cur ? barWords(bars[cur.key], line) : "Point at a bar to see which file it is."}</div>
    </div>
    <div class="lb-legend small muted">
      ${line != null ? html`<span><i class="lb-key ideal"></i>Ideal balancing point</span>` : null}
      ${short ? html`<span><i class="lb-key short"></i>Stopped short</span>` : null}
      ${kept ? html`<span><i class="lb-key kept"></i>Keeps its loudness</span>` : null}
      ${none ? html`<span><i class="lb-key none"></i>Can't be measured</span>` : null}
    </div>
  </div>`;
}

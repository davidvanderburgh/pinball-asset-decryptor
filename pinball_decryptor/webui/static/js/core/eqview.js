// The chart at the top of the EQ window (PAD-2758): the curve of the settings, over the tone of the stock sound and of the
// replacement.  It is only to look at; the number boxes under it are the way to edit.  The Attract tab opens the window too, without
// the Audio tab's stylesheet, so this has its own.
import { html, tip } from "./ui.js";
import { loadCss } from "./loadcss.js";
import { useMorph } from "./chartmotion.js";
import { GRID, acrossAt, curveLines } from "./eqcurve.js";

if (typeof document !== "undefined") loadCss("/static/css/tabs/eqview.css");

const HZ = [[50, "50"], [100, "100"], [200, "200"], [500, "500"], [1000, "1k"], [2000, "2k"], [5000, "5k"], [10000, "10k"]];
const TIP = "How much each pitch is turned up or down, from bass on the left to treble on the right. The paler band under the "
  + "line is how far the loudest parts are turned down.";
const TIP_TONE = `${TIP} The shapes behind it show which pitches each sound is made of.`;

const at = (p) => `${p[0].toFixed(4)} ${p[1].toFixed(4)}`;
const along = (pts) => pts.map(at).join("L");
// a shape's few points as one round hill, standing on the bottom of the chart
const hill = (pts) => {
  let d = `M${pts[0][0]} 1L${at(pts[0])}`;
  for (let i = 1; i < pts.length - 1; i++) d += `Q${at(pts[i])} ${at([(pts[i][0] + pts[i + 1][0]) / 2, (pts[i][1] + pts[i + 1][1]) / 2])}`;
  return `${d}L${at(pts[pts.length - 1])}L${pts[pts.length - 1][0]} 1Z`;
};
// a grid line too near the middle one fades out, and its number with it
const near = (y) => Math.max(0, Math.min(1, (Math.abs(y - .5) - .13) / .1));

// *slow*: a Match, one long move of the curve and the replacement's shape together
export function EqCurve({ eq, data, tone, slow, desc }) {
  const shown = useMorph(curveLines(eq, data.defaults, data.draw, tone), "--dur-slow", slow ? 4 : 1.5);
  const grid = GRID.map((g) => ({ g, y: shown[`g${g}`][0][1] })).filter((l) => l.y > -.01 && l.y < 1.01);
  const yours = data.extra ? "This sound" : "Replacement";
  return html`<div class="eqv-chart" role="img" aria-label=${desc ? `The EQ's curve: ${desc}.` : "The EQ's curve: level, no EQ."}
      ...${tip(tone && (tone.stock || tone.rep) ? TIP_TONE : TIP)}>
    <div class="eqv-plot">
      <svg viewBox="0 0 1 1" preserveAspectRatio="none" aria-hidden="true">
        ${HZ.map(([f]) => html`<path key=${f} class="eqv-grid" d=${`M${acrossAt(f)} 0V1`} />`)}
        ${shown.stock ? html`<path key="stock" class="eqv-stock" d=${hill(shown.stock)} />` : null}
        ${shown.rep ? html`<path key="rep" class="eqv-rep" d=${hill(shown.rep)} />` : null}
        ${grid.map((l) => html`<path key=${`g${l.g}`} class=${l.g ? "eqv-grid" : "eqv-grid zero"} opacity=${l.g ? near(l.y) : 1} d=${`M0 ${l.y}H1`} />`)}
        <path key="band" class="eqv-band" d=${`M${along(shown.curve)}L${along([...shown.low].reverse())}Z`} />
        <path key="curve" class="eqv-curve" d=${`M${along(shown.curve)}`} />
      </svg>
      ${grid.filter((l) => l.y > .05 && l.y < .95).map((l) => html`<span key=${`n${l.g}`} class="eqv-db"
        style=${`top:${(l.y * 100).toFixed(2)}%;opacity:${l.g ? near(l.y).toFixed(2) : 1}`}>${(l.g > 0 ? "+" : "") + l.g}</span>`)}
      ${HZ.map(([f, name]) => html`<span key=${`h${f}`} class="eqv-hz" style=${`left:${(acrossAt(f) * 100).toFixed(2)}%`}>${name}</span>`)}
    </div>
    <div class="eqv-key small muted">
      <span><i class="curve"></i>EQ curve</span>
      ${tone && tone.stock ? html`<span><i class="stock"></i>Stock sound</span>` : null}
      ${tone && tone.rep ? html`<span><i class="rep"></i>${yours}</span>` : null}
    </div>
  </div>`;
}

// The line chart of the Play statistics tab and of a machine's report (PAD-2341, PAD-2603). Styles: .ps-* in
// css/tabs/playstats.css, which whoever shows one loads.
import { html, useState, useEffect, useRef, cx } from "./ui.js";
import { heightAt, useArrive, useFirst, useMorph } from "./chartmotion.js";

function useWidth(ref) {
  const [w, setW] = useState(600);
  useEffect(() => {
    if (!ref.current) return undefined;
    const o = new ResizeObserver((e) => setW(Math.max(240, Math.round(e[0].contentRect.width))));
    o.observe(ref.current);
    return () => o.disconnect();
  }, []);
  return w;
}

const TIME_STEPS = [5, 10, 15, 30, 60, 120, 300, 600, 900, 1800, 3600, 7200, 10800, 21600, 43200, 86400, 172800];   // seconds, as a clock is read

function ticks(most, time, whole) {
  const raw = most / 4, p = 10 ** Math.floor(Math.log10(raw || 1));
  const step = (time && TIME_STEPS.find((s) => s >= raw))
    || [1, 2, 2.5, 5, 10].map((m) => m * p).find((s) => s >= raw && (!whole || Number.isInteger(s))) || (whole ? 1 : raw);
  const out = [];
  for (let v = 0; v <= most * 1.0001 + step * 0.999; v += step) out.push(v);
  return out;
}

// One line per series over the rows (games, weeks), oldest on the left. A row's `when` names it; a series' `get` gives its value or null.
// `whole`: counts, so no line at a half.  `onOpen(row)`: a click on a row, or Enter, opens it; without it the chart is only read.
export function Trend({ title, rows, series, say, axis, time, whole, onOpen }) {
  const box = useRef(null);
  const w = useWidth(box);
  const [at, setAt] = useState(-1);
  const H = 190, L = 48, R = 12, T = 10, B = 26;
  const used = series.filter((s) => rows.some((r) => s.get(r) != null));
  const most = Math.max(1, ...used.flatMap((s) => rows.map((r) => s.get(r) || 0)));
  const ys = ticks(most, time, whole), top = ys[ys.length - 1];
  const over = (i) => (rows.length < 2 ? .5 : i / (rows.length - 1));                       // 0 at the left, 1 at the right
  const px = (f) => L + (w - L - R) * f, py = (f) => T + (H - T - B) * (1 - f);
  const x = (i) => px(over(i)), y = (v) => py(v / top);
  const seen = useArrive(box), first = useFirst();
  const drawn = useMorph(Object.fromEntries(used.map((s) => [s.cls,
    rows.map((g, i) => [over(i), s.get(g)]).filter((q) => q[1] != null).map(([f, v]) => [f, v / top])])), "--dur-slow", 2);
  const near = (e) => {
    const left = e.clientX - box.current.getBoundingClientRect().left;
    return Math.min(rows.length - 1, Math.max(0, Math.round((left - L) / Math.max(1, w - L - R) * (rows.length - 1))));
  };
  const open = (i) => onOpen && rows[i] && onOpen(rows[i]);
  const key = (e) => {
    if (e.key === "Enter" && at >= 0) open(at);
    else if (e.key === "ArrowLeft") setAt(Math.max(0, (at < 0 ? rows.length : at) - 1));
    else if (e.key === "ArrowRight") setAt(Math.min(rows.length - 1, at + 1));
    else return;
    e.preventDefault();
  };
  const r = rows[at];
  return html`<div class="ps-trend">
    <div class="ps-trend-hd"><h4>${title}</h4>
      ${used.length > 1 ? html`<div class="ps-legend">${used.map((s) => html`<span><i class=${s.cls}></i>${s.name}</span>`)}</div>` : null}</div>
    <div class=${cx("ps-plot", !seen && "ps-wait")} ref=${box} tabindex="0" role="img" aria-label=${title}
      onPointerMove=${(e) => setAt(near(e))} onPointerLeave=${() => setAt(-1)} onBlur=${() => setAt(-1)}
      onKeyDown=${key} onClick=${(e) => open(near(e))}>
      <svg width=${w} height=${H} viewBox=${`0 0 ${w} ${H}`}>
        ${ys.map((v) => html`<line class=${v ? "ps-grid" : "ps-base"} x1=${L} x2=${w - R} y1=${y(v)} y2=${y(v)} />
          <text class="ps-tick" x=${L - 6} y=${y(v) + 4} text-anchor="end">${axis(v)}</text>`)}
        ${rows.length ? html`<text class="ps-tick" x=${L} y=${H - 6}>${rows[0].when.slice(0, 10)}</text>` : null}
        ${rows.length > 1 ? html`<text class="ps-tick" x=${w - R} y=${H - 6} text-anchor="end">${rows[rows.length - 1].when.slice(0, 10)}</text>` : null}
        ${r ? html`<line class="ps-cross" x1=${x(at)} x2=${x(at)} y1=${T} y2=${H - B} />` : null}
        ${used.map((s) => {
          const line = drawn[s.cls], pts = rows.map((_, i) => i).filter((i) => s.get(rows[i]) != null), few = pts.length <= 40;
          return html`<g key=${s.cls} class=${s.cls}>
            <polyline class="ps-line" pathLength="1" points=${line.map(([f, v]) => `${px(f)},${py(v)}`).join(" ")} />
            ${pts.filter((i) => few || i === at).map((i) => html`<circle key=${i} class=${few ? "ps-pt ps-in" : "ps-pt"}
              style=${few ? `--at:${first(s.cls + i, over(i).toFixed(3))}` : null}
              cx=${x(i)} cy=${py(heightAt(line, over(i)))} r=${i === at ? 5.5 : 4} />`)}</g>`;
        })}
      </svg>
      ${r ? html`<div class=${cx("ps-say", x(at) > w / 2 && "left")} style=${`left:${x(at)}px`}>
        <span>${r.when}</span>
        ${used.filter((s) => s.get(r) != null).map((s) => html`<div><i class=${s.cls}></i><b>${say(s.get(r))}</b> ${used.length > 1 ? s.name : ""}</div>`)}
      </div>` : null}
    </div></div>`;
}

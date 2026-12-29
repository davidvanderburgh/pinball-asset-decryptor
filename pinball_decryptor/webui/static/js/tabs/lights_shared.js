// What the Expression Lights page (lights.js) and its light by light editor (lights_frames.js) both draw with: the
// cabinet, the song's waveform, the clock that runs a show with its song, and the color and number boxes.

import { html, useEffect, useMemo, useRef, useState, Field, tip, cx } from "../core/ui.js";

const SWATCHES = ["#ffffff", "#ffd000", "#ffb000", "#ff7800", "#ff3000", "#ff0000", "#ff40a0", "#a040ff", "#4000a0",
  "#0050ff", "#00a0ff", "#00e0ff", "#00c040", "#00ff60", "#000000"];

export const secs = (ms) => {
  const s = Math.max(0, ms) / 1000;
  return s >= 60 ? `${Math.floor(s / 60)}:${(s % 60).toFixed(1).padStart(4, "0")}` : `${s.toFixed(1)} s`;
};
export const hexOf = (c) => "#" + (c >>> 0).toString(16).padStart(6, "0");

// a pattern's bytes as the text a call carries
export const base64Of = (px) => new Promise((ok, no) => {
  const f = new FileReader();
  f.onload = () => ok(String(f.result).split(",")[1] || "");
  f.onerror = () => no(f.error);
  f.readAsDataURL(new Blob([px]));
});

// ------------------------------------------------------------------ the clock: the song's, or its own
// `shift`: where in the song (ms) the clock's 0 is
export function useClock(total, audioRef, src, shift = 0) {
  const [t, setT] = useState(0);
  const [playing, setPlaying] = useState(false);
  const ref = useRef({ t: 0, last: 0, raf: 0 });
  useEffect(() => {
    const a = audioRef.current;
    if (!playing) { if (a) a.pause(); return undefined; }
    if (a && src) { a.currentTime = (ref.current.t + shift) / 1000; a.play().catch(() => {}); }
    ref.current.last = performance.now();
    const frame = (now) => {
      const st = ref.current, au = audioRef.current;
      if (au && src && !au.paused) st.t = Math.max(0, au.currentTime * 1000 - shift);
      else st.t += Math.min(100, now - st.last);
      st.last = now;
      if (st.t >= total) { st.t = total; setT(total); setPlaying(false); return; }
      setT(st.t);
      st.raf = requestAnimationFrame(frame);
    };
    ref.current.raf = requestAnimationFrame(frame);
    return () => cancelAnimationFrame(ref.current.raf);
  }, [playing, total, src, shift]);
  const seek = (ms) => {
    ref.current.t = Math.max(0, Math.min(total, ms));
    setT(ref.current.t);
    const a = audioRef.current;
    if (a && src) a.currentTime = (ref.current.t + shift) / 1000;
  };
  return { t, playing, seek, play: () => { if (ref.current.t >= total) seek(0); setPlaying(true); },
           pause: () => setPlaying(false), stop: () => { setPlaying(false); seek(0); } };
}

// ------------------------------------------------------------------ the cabinet
// `cols`: each light's color as a number (null: the game's own). With `onPick(lights, add)` the lights can be pressed,
// or a box dragged round several; `picked` (a Set) are drawn with a ring. `tipOf(k, color)`: a light's tooltip.
export function CabinetDrawing({ lights, cols, label, tipOf, picked, onPick }) {
  const ref = useRef(null);
  const [box, setBox] = useState(null);
  const ring = lights.filter((l) => l.lane === 1);
  const blade = lights.filter((l) => l.lane === 0);
  const strips = lights.some((l) => l.row !== undefined);     // PAD-2139: a JJP / Spooky / PB game's strips of lamps
  // the backbox's speakers: a grille under each ring of lights (left and right, top and bottom), centred on its lights
  const grilles = strips ? [] : [-1, 0, 1].flatMap((side) => [1, 0, -1].map((tier) => [side, tier])).map(([side, tier]) => {
    const r = ring.filter((l) => l.side === side && (l.tier || 0) === tier);
    if (!r.length) return null;
    const x = r.reduce((a, l) => a + l.x, 0) / r.length, y = r.reduce((a, l) => a + l.y, 0) / r.length;
    return { key: `${side}:${tier}`, x, y, r: Math.max(14, Math.max(...r.map((l) => Math.hypot(l.x - x, l.y - y))) - 7) };
  }).filter(Boolean);
  const pitch = blade.length > 1 ? Math.max(4, Math.min(12, (600 - 140) / (blade.length / 2) - 1.5)) : 9;
  const at = (e) => {
    const m = ref.current.getScreenCTM();
    return m ? { x: (e.clientX - m.e) / m.a, y: (e.clientY - m.f) / m.d } : { x: 0, y: 0 };
  };
  const down = (e) => {
    if (e.button) return;
    const p = at(e);
    setBox({ x0: p.x, y0: p.y, x1: p.x, y1: p.y });
    ref.current.setPointerCapture(e.pointerId);
  };
  const move = (e) => { if (box) { const p = at(e); setBox({ ...box, x1: p.x, y1: p.y }); } };
  const up = (e) => {
    if (!box) return;
    const p = at(e), far = Math.hypot(p.x - box.x0, p.y - box.y0) > 4;
    const [xa, xb] = [Math.min(box.x0, p.x), Math.max(box.x0, p.x)], [ya, yb] = [Math.min(box.y0, p.y), Math.max(box.y0, p.y)];
    setBox(null);
    let got = [];
    if (far) lights.forEach((l, k) => { if (l.x >= xa && l.x <= xb && l.y >= ya && l.y <= yb) got.push(k); });
    else {                                            // the light nearest the press, if there is one there
      let best = 10;
      lights.forEach((l, k) => { const d = Math.hypot(l.x - p.x, l.y - p.y); if (d < best) { best = d; got = [k]; } });
    }
    onPick(got, e.shiftKey || e.ctrlKey);
  };
  const press = onPick ? { onPointerDown: down, onPointerMove: move, onPointerUp: up, onPointerCancel: () => setBox(null) } : {};
  return html`<svg ref=${ref} class=${cx("xl-cab", onPick && "xl-cab-pick")} viewBox="0 0 300 610" role="img" aria-label=${label} ...${press}>
    <rect class="xl-box" x="40" y="2" width="220" height="132" rx="10" />
    <path class="xl-body" d="M28 150 L272 150 L262 606 L38 606 Z" />
    ${grilles.map((g) => html`<g key=${g.key}><circle class="xl-grille" cx=${g.x} cy=${g.y} r=${g.r} />
      <circle class="xl-cone" cx=${g.x} cy=${g.y} r=${g.r * 0.45} /></g>`)}
    ${lights.map((l, k) => {
      const c = cols[k];
      const style = c ? { fill: hexOf(c), color: hexOf(c) } : null;
      const cls = cx("xl-led", c === null && "game", c && "lit", picked && picked.has(k) && "picked");
      return l.lane === 1
        ? html`<circle key=${k} class=${cls} cx=${l.x} cy=${l.y} r=${l.r || 5.5} style=${style} ...${tip(tipOf(k, c))} />`
        : html`<rect key=${k} class=${cls} x=${l.x - 5} y=${l.y - pitch / 2} width="10" height=${pitch} rx="2" style=${style}
            ...${tip(tipOf(k, c))} />`;
    })}
    ${!ring.length ? html`<text class="xl-none" x="150" y="72" text-anchor="middle">${strips ? "no backbox lights" : "no speaker lights"}</text>` : null}
    ${!blade.length ? html`<text class="xl-none" x="150" y="380" text-anchor="middle">${strips ? "no cabinet lights on this game" : "no blades on this game"}</text>` : null}
    ${box ? html`<rect class="xl-rubber" x=${Math.min(box.x0, box.x1)} y=${Math.min(box.y0, box.y1)}
      width=${Math.abs(box.x1 - box.x0)} height=${Math.abs(box.y1 - box.y0)} />` : null}
  </svg>`;
}

// ------------------------------------------------------------------ the song's waveform, whole or a part (0..1 of it)
export function Wave({ peaks, from = 0, to = 1 }) {
  const d = useMemo(() => (peaks || []).map((v, i) => `M${i} ${32 - (v / 255) * 30}V${32 + (v / 255) * 30}`).join(""), [peaks]);
  if (!peaks || !peaks.length) return null;
  const n = peaks.length;
  return html`<svg class="xl-wave" viewBox=${`${from * n} 0 ${Math.max(0.01, (to - from) * n)} 64`} preserveAspectRatio="none" aria-hidden="true"><path d=${d} /></svg>`;
}

// ------------------------------------------------------------------ the boxes
export function ColorBox({ value, onChange, title }) {
  return html`<span class="xl-color">
    <input type="color" value=${value || "#ffffff"} onInput=${(e) => onChange(e.target.value)} ...${tip(title)} />
    <span class="xl-swatches">${SWATCHES.map((c) => html`<button type="button" key=${c} class=${cx("xl-swatch", value === c && "on")}
      style=${{ background: c }} aria-label=${c} ...${tip(c)} onClick=${() => onChange(c)}></button>`)}</span>
  </span>`;
}

export function NumBox({ value, onChange, title, min, max }) {
  return html`<${Field} sm mono width="76px" value=${String(value ?? "")} title=${title}
    onChange=${(v) => { const n = Number(String(v).replace(/,/g, "")); if (String(v).trim() !== "" && Number.isInteger(n)) onChange(Math.max(min, Math.min(max, n))); }} />`;
}

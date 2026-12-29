// Schedules as pictures to drag (PAD-2615): Quiet hours on a day dial, Play times on a week grid, Themes by date round
// a year. Each stands beside the boxes that hold the same two values. useSpan() is the drag: while it goes on the
// picture and the boxes both show where it is, and the setter is called once, when it is let go.
import { html, useState, useEffect, useRef, tip } from "./ui.js";
import { KINDS, MONTHS, MONTH_AT, YEAR, DAY, spanOf, dragSpan, valuesOf, spot, arcPath, ringAt, turn, pieces, sayDate,
         sayLength, minutesOf } from "./schedule_math.js";

const hold = (e) => e.stopPropagation();
const clock12 = () => !!new Intl.DateTimeFormat(undefined, { hour: "numeric" }).resolvedOptions().hour12;
const sayTime = (text) => { const m = minutesOf(text); return new Date(2000, 0, 1, Math.floor(m / 60), m % 60)
  .toLocaleTimeString(undefined, { hour: "numeric", minute: "2-digit" }); };

// from and to are the setting's two values and put(from, to) saves them. onLive(values or null) hears each step.
export function useSpan({ kind, from, to, put, onLive }) {
  const [live, setLive] = useState(null);
  const d = useRef(null), late = useRef(0), nth = useRef(0), busy = useRef(0), pressed = useRef(false);
  const show = (v) => { setLive(v); if (onLive) onLive(v); };
  const now = live || { from, to };
  // The saved values changed: they are what shows. Not during a drag, nor while a later save is on its way, when these
  // are the answer to the one before it
  useEffect(() => {
    if (!live || d.current || (busy.current && (live.from !== from || live.to !== to))) return;
    clearTimeout(late.current);
    show(null);
  }, [from, to]);
  useEffect(() => () => { clearTimeout(late.current); if (d.current && d.current.off) d.current.off(); }, []);

  // The new values show from now on, and until the app has answered: it can be busy for seconds. Refused, the kept ones
  // show again.
  const save = async (v) => {
    const mine = ++nth.current;
    clearTimeout(late.current);
    show(v);
    busy.current++;
    try { await put(v.from, v.to); } catch (_e) { /* said by call() */ }
    busy.current--;
    if (mine === nth.current && !d.current) late.current = setTimeout(() => show(null), 1500);
  };
  // a value typed in its box: { from } or { to }. An emptied box is only passed on, there is nothing to show for it
  const type = (part) => { const v = { ...now, ...part }; if (v.from && v.to) save(v); else put(v.from, v.to); };
  const start = (which) => { clearTimeout(late.current); d.current = { which, acc: 0, was: now, span: spanOf(kind, now.from, now.to), now }; };
  const by = (delta) => {
    const g = d.current;
    g.acc += delta;
    const v = valuesOf(kind, dragSpan(kind, g.span, g.which, g.acc), g.was);
    if (v.from !== g.now.from || v.to !== g.now.to) { g.now = v; show(v); }
  };
  const end = (keep) => {
    const g = d.current;
    if (!g) return;
    d.current = null;
    if (g.off) g.off();
    if (keep && (g.now.from !== g.was.from || g.now.to !== g.was.to)) save(g.now);
    else show(null);
  };

  // place(event, svg) is where the pointer is, in units; ring: the way round is the short way
  const grab = (which, place, ring) => (e) => {
    e.stopPropagation();
    if (e.button || d.current) return;
    const el = e.currentTarget, svg = el.ownerSVGElement, n = KINDS[kind].n;
    pressed.current = true;                         // the focus of a press shows no tooltip over the drag
    if (el.focus) el.focus({ preventScroll: true });
    pressed.current = false;
    el.setPointerCapture(e.pointerId);
    start(which);
    let at = place(e, svg);
    const move = (ev) => { const p = place(ev, svg); by(ring ? turn(at, p, n) : p - at); at = p; };
    const up = () => end(true), stop = () => end(false);
    const key = (ev) => { if (ev.key === "Escape") { ev.preventDefault(); ev.stopPropagation(); end(false); } };
    el.addEventListener("pointermove", move);
    el.addEventListener("pointerup", up);
    el.addEventListener("pointercancel", stop);
    window.addEventListener("keydown", key, true);
    d.current.off = () => {
      el.removeEventListener("pointermove", move);
      el.removeEventListener("pointerup", up);
      el.removeEventListener("pointercancel", stop);
      window.removeEventListener("keydown", key, true);
    };
  };
  // the arrow keys move a handle a step; it is saved when the key is let go
  const keys = (which) => ({
    onKeyDown: (e) => {
      const way = { ArrowRight: 1, ArrowUp: 1, ArrowLeft: -1, ArrowDown: -1 }[e.key];
      if (!way) return;
      e.preventDefault(); e.stopPropagation();
      if (!d.current) { start(which); d.current.keyed = true; }
      if (d.current.keyed) by(way * KINDS[kind].step);
    },
    onKeyUp: (e) => { if (d.current && d.current.keyed && e.key.startsWith("Arrow")) end(true); },
    onBlur: () => { if (d.current && d.current.keyed) end(true); },
  });
  return { ...now, kind, span: spanOf(kind, now.from, now.to), grab, keys, type, pressed };
}

// What a handle is to the keyboard and to a screen reader
function handle(sp, which, label, say) {
  const text = sp[which === "start" ? "from" : "to"], { n, read } = KINDS[sp.kind];
  const t = tip(`${label}. Drag it, or use the arrow keys.`), k = sp.keys(which);
  return { ...t, ...k, onFocus: (e) => { if (!sp.pressed.current) t.onFocus(e); }, onBlur: (e) => { k.onBlur(e); if (t.onBlur) t.onBlur(e); }, tabindex: 0, role: "slider", "aria-label": label,
    "aria-valuemin": 0, "aria-valuemax": n - 1, "aria-valuenow": read(text), "aria-valuetext": say(text) };
}
// the svg of a picture: a press on it is never the start of dragging the tile it stands on
const still = { onClick: hold, onMouseDown: (e) => { e.preventDefault(); e.stopPropagation(); } };
const onRing = (n) => (e, svg) => {
  const r = svg.getBoundingClientRect();
  return ringAt(e.clientX - r.left - r.width / 2, e.clientY - r.top - r.height / 2, n);
};

const HOURS12 = [[0, "12 AM"], [6, "6 AM"], [12, "12 PM"], [18, "6 PM"]];
const HOURS24 = [[0, "0"], [6, "6"], [12, "12"], [18, "18"]];

// 24 hours round a dial, midnight at the top, the quiet part shaded
export function DayDial({ sp }) {
  const C = 80, R = 48, at = onRing(DAY), { s, len } = sp.span;
  const knob = (which, label) => {
    const [x, y] = spot(which === "start" ? s : s + len, DAY, R, C);
    return html`<circle class="sa-knob" cx=${x} cy=${y} r="8" ...${handle(sp, which, label, sayTime)}
      onPointerDown=${sp.grab(which, at, true)} />`;
  };
  return html`<svg class="sa sa-dial" viewBox="0 0 160 160" ...${still}>
    <circle class="sa-track" cx=${C} cy=${C} r=${R} />
    ${Array.from({ length: 24 }, (_x, i) => {
      const [x1, y1] = spot(i, 24, 58, C), [x2, y2] = spot(i, 24, i % 6 ? 60.5 : 63, C);
      return html`<line key=${i} class="sa-tick" x1=${x1} y1=${y1} x2=${x2} y2=${y2} />`;
    })}
    ${(clock12() ? HOURS12 : HOURS24).map(([hr, text]) => {
      const [x, y] = spot(hr, 24, hr % 12 ? 66 : 71, C);
      return html`<text key=${hr} class="sa-t" x=${hr === 6 ? x : hr === 18 ? x : C} y=${y + 3}
        text-anchor=${hr === 6 ? "start" : hr === 18 ? "end" : "middle"}>${hr % 12 && clock12()
          ? html`<tspan x=${x} dy="-4">${text.split(" ")[0]}</tspan><tspan x=${x} dy="9">${text.split(" ")[1]}</tspan>` : text}</text>`;
    })}
    <path class="sa-on" d=${arcPath(s, len, DAY, R, C)} onPointerDown=${sp.grab("both", at, true)} />
    <text class="sa-mid" x=${C} y=${len ? C : C + 4} text-anchor="middle">${len ? sayLength(len) : "Never quiet"}</text>
    ${len ? html`<text class="sa-t" x=${C} y=${C + 13} text-anchor="middle">quiet</text>` : null}
    ${knob("end", "End of the quiet hours")}${knob("start", "Start of the quiet hours")}
  </svg>`;
}

const DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];

// A week of 24-hour days, the hours games start without the PIN shaded. The setting is one pair of times for every
// day, so each end is one handle down all seven. say: a line to show in place of the usual one under it.
export function WeekGrid({ sp, say }) {
  const X = 28, W = 192, TOP = 14, ROW = 10, H = ROW * 7, { s, len } = sp.span, x = (m) => X + (m / DAY) * W;
  const at = (e, svg) => { const r = svg.getBoundingClientRect(); return (((e.clientX - r.left) / r.width) * 232 - X) / W * DAY; };
  const knob = (which, label) => {
    const px = x(which === "start" ? s : (s + len) % DAY || (len ? DAY : 0));
    return html`<g class="sa-edge" ...${handle(sp, which, label, sayTime)} onPointerDown=${sp.grab(which, at)}>
      <rect class="sa-hit" x=${px - 7} y=${TOP - 5} width="14" height=${H + 12} />
      <line x1=${px} x2=${px} y1=${TOP - 2} y2=${TOP + H + 2} />
      <rect class="sa-grip" x=${px - 3.5} y=${TOP + H / 2 - 9} width="7" height="18" rx="3" /></g>`;
  };
  return html`<div class="sa-week-box" ...${still}><svg class="sa sa-week" viewBox="0 0 232 92">
    ${[0, 6, 12, 18, 24].map((h) => html`<text key=${h} class="sa-t" x=${x(h * 60)} y="8" text-anchor="middle">${!clock12() ? h
      : h % 24 === 0 ? "12 AM" : h === 12 ? "12 PM" : h > 12 ? `${h - 12} PM` : `${h} AM`}</text>`)}
    ${DAYS.map((name, i) => html`<g key=${name}>
      <text class="sa-t" x=${X - 5} y=${TOP + i * ROW + 7.5} text-anchor="end">${name}</text>
      <rect class="sa-cell" x=${X} y=${TOP + i * ROW} width=${W} height=${ROW - 1.5} />
      ${pieces(sp.span, DAY).map(([a, l]) => l > 0 && html`<rect key=${a} class="sa-play" x=${x(a)} y=${TOP + i * ROW} width=${(l / DAY) * W}
        height=${ROW - 1.5} onPointerDown=${sp.grab("both", at)} />`)}</g>`)}
    ${Array.from({ length: 7 }, (_x, i) => html`<line key=${i} class="sa-tick" x1=${x((i + 1) * 180)} x2=${x((i + 1) * 180)} y1=${TOP} y2=${TOP + H - 1.5} />`)}
    ${knob("end", "End of the play times")}${knob("start", "Start of the play times")}
  </svg><span class=${say ? "sa-say sa-note" : "sa-say"}>${say || "The hours are the same every day."}</span></div>`;
}

const RC = 150, ROUT = 116;
function Lane({ t, i, count, onLive, put }) {
  const pitch = Math.min(17, 84 / count), r = ROUT - pitch * (i + 0.5), knobR = Math.min(6.5, pitch / 2 - 0.5);
  const sp = useSpan({ kind: "dates", from: t.dates.from, to: t.dates.to, put, onLive });
  const { s, len } = sp.span, at = onRing(YEAR), out = ((knobR + 1) / (2 * Math.PI * r)) * YEAR;
  // each handle stands just outside its own day, so the two of a one-day theme are apart
  const knob = (which, label) => {
    const [x, y] = spot(which === "start" ? s - out : s + len + out, YEAR, r, RC);
    return html`<circle class="sa-knob" cx=${x} cy=${y} r=${knobR} ...${handle(sp, which, label, sayDate)}
      onPointerDown=${sp.grab(which, at, true)} />`;
  };
  return html`<g class=${`sa-lane sa-c${i % 7}`}>
    <circle class="sa-track" cx=${RC} cy=${RC} r=${r} style=${{ strokeWidth: pitch - 4 }} />
    <path class="sa-on" d=${arcPath(s, len, YEAR, r, RC)} style=${{ strokeWidth: pitch - 4 }} onPointerDown=${sp.grab("both", at, true)} />
    ${knob("end", `Last day of ${t.name}`)}${knob("start", `First day of ${t.name}`)}
  </g>`;
}

// The year round a ring, January at the top, a lane for each theme with dates. onLive(n, values or null) hears a drag
// as it goes, for the boxes on that theme's card.
export function YearRing({ themes, onLive, put }) {
  const list = themes.filter((t) => t.dates);
  return html`<div class="sa-year-box"><svg class="sa sa-year" viewBox="0 0 300 300" ...${still}>
    ${MONTHS.map((name, i) => {
      const [x1, y1] = spot(MONTH_AT[i], YEAR, ROUT + 3, RC), [x2, y2] = spot(MONTH_AT[i], YEAR, ROUT - 88, RC);
      const [x, y] = spot(MONTH_AT[i] + 15, YEAR, ROUT + 17, RC);
      return html`<g key=${name}><line class="sa-tick" x1=${x1} y1=${y1} x2=${x2} y2=${y2} />
        <text class="sa-t" x=${x} y=${y + 4} text-anchor="middle">${name.slice(0, 3)}</text></g>`;
    })}
    ${list.map((t, i) => html`<${Lane} key=${`${t.n}:${t.name}`} t=${{ ...t, dates: t.saved_dates || t.dates }} i=${i} count=${list.length}
      onLive=${(v) => onLive(t.n, v)} put=${(from, to) => put(t.n, from, to)} />`)}
  </svg>
  <div class="sa-legend">
    ${list.map((t, i) => html`<div key=${t.n} class="sa-leg"><i class=${`sa-dot sa-c${i % 7}`}></i><b>${t.name}</b>
      <span class="small muted">${t.dates.from === t.dates.to ? sayDate(t.dates.from) : `${sayDate(t.dates.from)} to ${sayDate(t.dates.to)}`}</span></div>`)}
    <p class="small muted">Drag a handle to change a theme's first or last day. Drag its band to move both.
      ${list.length > 1 ? " If two themes have the same day, the one with fewer days shows." : ""}</p>
  </div></div>`;
}

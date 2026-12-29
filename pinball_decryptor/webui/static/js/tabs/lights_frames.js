// The light by light editor of the Expression Lights page (PAD-2683; silentcorp_co: "Convert factory shows into editable
// lighting timelines. Expose individual LED colors and positions."). A pattern's frames over time, one line a light, with
// the cabinet beside it: pick lights and a stretch of time on either, then color, darken, copy, or put time in and out.
//
// What is open is kept outside the page (`open_`), so another tab can be looked at without losing an edit. The frames and
// every change to them are lights_model.js; saving is webui/tabs/lights_patterns.py.

import { html, useEffect, useLayoutEffect, useMemo, useRef, useState, Card, Button, Field, Note, Modal, tip, cx, call, mediaUrl } from "../core/ui.js";
import { undoKeyOf } from "../core/undobuttons.js";
import { CabinetDrawing, ColorBox, NumBox, Wave, useClock, secs, hexOf, base64Of } from "./lights_shared.js";
import * as M from "./lights_model.js";

const TIP = {
  play: "Plays the pattern, with the song when a show plays it. Space does the same.",
  prev: "One frame back. The left arrow key does the same.",
  next: "One frame on. The right arrow key does the same.",
  undo: "Takes back the last change.",
  redo: "Does it again.",
  save: "Saves the pattern in this project.",
  close: "Goes back to the shows.",
  zoomIn: "Shows less time, larger.",
  zoomOut: "Shows more time, smaller.",
  fit: "Shows the whole pattern.",
  colour: "The color Set color paints with.",
  set: "Gives the picked lights this color for the picked time.",
  dark: "Turns the picked lights off for the picked time. The Delete key does the same.",
  copy: "Copies the picked lights over the picked time.",
  paste: "Puts the copy in at the playhead, on the lights it came from. Pick the same number of other lights to put it on those.",
  all: "Picks every light.",
  whole: "Picks the time from start to end.",
  none: "Picks nothing.",
  insert: "Holds the lights at the playhead for this much longer. What comes after moves later.",
  remove: "Takes the picked time out, on every light. What comes after moves earlier.",
  part: "Keeps the picked time, with every light, as a pattern of its own. Any show can play it.",
  name: "The name the new pattern gets.",
  one: "This light's color for the picked time.",
  strip: "Press to pick every light of this strip. Shift adds them.",
  ruler: "Press or drag to move the playhead.",
};
const RULER = 20, WAVE = 30, GAP = 5;
const STEPS = [100, 200, 500, 1000, 2000, 5000, 10000, 15000, 30000, 60000, 120000];
const PICKED_ROWS = 48;                                    // lights the list on the right writes out

const stamp = (ms) => `${Math.floor(ms / 60000)}:${((ms % 60000) / 1000).toFixed(3).padStart(6, "0")}`;
const rgbOf = (hex) => parseInt(String(hex).slice(1), 16) >>> 0;

// ------------------------------------------------------------------ what is open, a project
const open_ = {};
export const openIn = (project, li) => { const e = open_[project]; return e && e.m.li === li ? e : null; };
export const closeIn = (project) => { delete open_[project]; };

// `rec`: the pattern or recording (the page's list); `step`: the show's step it was opened from, put on the new pattern when saving makes one. True when it is open.
export async function openFrames(project, lights, rec, step) {
  const r = await fetch(`${mediaUrl(rec.file)}&v=${encodeURIComponent(rec.ver)}`).catch(() => null);
  if (!r || !r.ok) return false;
  const bytes = new Uint8Array(await r.arrayBuffer()), li = lights.length;
  if (bytes.length < M.HEAD + rec.frames * rec.lights * 3) return false;
  const own = rec.kind === "pattern" && rec.lights === li && rec.map.length === li && rec.map.every((v, k) => v === k);
  open_[project] = { m: M.model(li, rec.period, M.fromFile(bytes, rec, li)), name: own ? rec.name : `${rec.name} edited`,
    from: rec.name, kind: rec.kind, source: rec.source || "", over: own, step, rev: 0, sel: new Set(), span: null, clip: null,
    colour: "#ff3000", ppf: 0, left: 0, hold: 500 };
  return true;
}

// ------------------------------------------------------------------ the timeline: one line a light
function Timeline({ e, groups, cur, t, peaks, songMs, shift, bump, pick, seek }) {
  const { m } = e, total = m.n * m.period;
  const scroll = useRef(null), canvas = useRef(null), drag = useRef(null);
  const [w, setW] = useState(600);
  const [box, setBox] = useState(null);
  const rowH = m.li <= 60 ? 7 : m.li <= 130 ? 4 : 3;
  const { lines, height, tops } = useMemo(() => {            // each light's line, and where each strip starts
    const got = [], at = [];
    let y = 0;
    for (const g of groups) { at.push(y); g.order.forEach((k) => { got.push({ k, y }); y += rowH; }); y += GAP; }
    return { lines: got, height: Math.max(rowH, y - GAP), tops: at };
  }, [groups, rowH]);
  useLayoutEffect(() => {
    const el = scroll.current, look = () => setW(Math.max(120, el.clientWidth));
    look();
    const ro = new ResizeObserver(look);
    ro.observe(el);
    return () => ro.disconnect();
  }, []);
  const fit = w / m.n, ppf = Math.max(fit, Math.min(24, e.ppf || fit)), wide = Math.max(w, Math.round(m.n * ppf));
  const left = Math.max(0, Math.min(wide - w, e.left)), f0 = left / ppf, xOf = (f) => f * ppf - left;
  useLayoutEffect(() => { if (Math.abs(scroll.current.scrollLeft - left) > 1) scroll.current.scrollLeft = left; }, [left, wide]);
  // the playhead stays in sight while it plays
  useEffect(() => {
    const x = xOf(t / m.period);
    if (!drag.current && (x < 0 || x > w)) { e.left = Math.max(0, (t / m.period) * ppf - w * 0.1); bump(); }
  }, [cur]);
  useEffect(() => {
    const cv = canvas.current, g = cv.getContext("2d");
    const im = g.createImageData(w, height), out = new Uint32Array(im.data.buffer);
    out.fill(0xff000000);
    const at = new Int32Array(w);
    for (let x = 0; x < w; x++) at[x] = Math.min(m.n - 1, Math.floor((x + 0.5) / ppf + f0)) * m.li;
    const thick = rowH > 3 ? rowH - 1 : rowH;
    for (const { k, y } of lines) {
      const y0 = y * w;
      for (let x = 0; x < w; x++) {
        const p = (at[x] + k) * 3, r = m.px[p], gr = m.px[p + 1], b = m.px[p + 2];
        out[y0 + x] = r | gr | b ? (0xff000000 | (b << 16) | (gr << 8) | r) >>> 0 : 0xff1c1614;
      }
      for (let j = 1; j < thick; j++) out.copyWithin((y + j) * w, y0, y0 + w);
    }
    g.putImageData(im, 0, 0);
  }, [m, e.rev, w, ppf, left, lines, height, rowH]);

  const frameAt = (ev) => {
    const r = canvas.current.getBoundingClientRect();
    return Math.max(0, Math.min(m.n - 1, Math.floor((ev.clientX - r.left + left) / ppf)));
  };
  const lineAt = (ev) => {
    const y = ev.clientY - canvas.current.getBoundingClientRect().top;
    let best = 0;
    for (let i = 0; i < lines.length; i++) if (lines[i].y <= y) best = i;
    return best;
  };
  const down = (ev) => {
    if (ev.button) return;
    ev.currentTarget.setPointerCapture(ev.pointerId);
    drag.current = { f: frameAt(ev), l: lineAt(ev), x: ev.clientX, y: ev.clientY, far: false };
  };
  const spanOf = (ev) => {
    const d = drag.current, f = frameAt(ev), l = lineAt(ev);
    return { fa: Math.min(d.f, f), fb: Math.max(d.f, f) + 1, la: Math.min(d.l, l), lb: Math.max(d.l, l) };
  };
  const move = (ev) => {
    const d = drag.current;
    if (!d) return;
    if (!d.far && Math.hypot(ev.clientX - d.x, ev.clientY - d.y) < 4) return;
    d.far = true;
    setBox(spanOf(ev));
  };
  const up = (ev) => {
    const d = drag.current;
    if (!d) return;
    const b = spanOf(ev), add = ev.shiftKey || ev.ctrlKey;
    drag.current = null;
    setBox(null);
    if (d.far) {
      e.span = b.fb - b.fa > 1 ? [b.fa, b.fb] : null;
      pick(lines.slice(b.la, b.lb + 1).map((x) => x.k), add, true);
    } else {
      if (!add) e.span = null;
      pick([lines[b.la].k], add);
    }
    if (d.far || !add) seek(b.fa);
  };
  const rule = (ev) => { if (ev.buttons & 1) { ev.currentTarget.setPointerCapture(ev.pointerId); seek(frameAt(ev)); } };
  const every = STEPS.find((ms) => (ms / m.period) * ppf >= 70) || 300000;
  const ticks = [];
  for (let ms = Math.ceil((f0 * m.period) / every) * every; ms <= Math.min(total, ((left + w) / ppf) * m.period); ms += every) ticks.push(ms);
  const [a, b] = e.span || [cur, cur + 1];
  const runs = [];                                          // the picked lines, neighbours together
  for (const { k, y } of lines) {
    if (!e.sel.has(k)) continue;
    const last = runs[runs.length - 1];
    if (last && last.y1 === y) last.y1 = y + rowH; else runs.push({ y0: y, y1: y + rowH });
  }
  const songAt = (f) => (f * m.period + shift) / Math.max(1, songMs);
  return html`<div class="xl-fr-tl">
    <div class="xl-fr-side" style=${{ height: `${RULER + WAVE + height}px` }}>
      ${groups.map((g, i) => html`<button type="button" key=${g.key} class=${cx("xl-fr-strip small", g.idx.every((k) => e.sel.has(k)) && "on")}
        style=${{ top: `${RULER + WAVE + tops[i]}px`, height: `${g.idx.length * rowH}px` }} ...${tip({ head: g.label, lines: [TIP.strip] })}
        onClick=${(ev) => pick(g.idx, ev.shiftKey || ev.ctrlKey, true)}>${g.label}</button>`)}
    </div>
    <div class="xl-fr-scroll" ref=${scroll} onScroll=${(ev) => { const x = ev.currentTarget.scrollLeft; if (Math.abs(x - e.left) > 0.5) { e.left = x; bump(); } }}>
      <div style=${{ width: `${wide}px` }}>
        <div class="xl-fr-view" style=${{ width: `${w}px` }}>
          <div class="xl-fr-ruler" style=${{ height: `${RULER}px` }} onPointerDown=${rule} onPointerMove=${rule} ...${tip(TIP.ruler)}>
            ${ticks.map((ms) => html`<span key=${ms} class="xl-fr-tick mono" style=${{ left: `${xOf(ms / m.period)}px` }}>${secs(ms)}</span>`)}</div>
          <div class="xl-fr-wave" style=${{ height: `${WAVE}px` }} onPointerDown=${rule} onPointerMove=${rule}>
            ${songMs ? html`<${Wave} peaks=${peaks} from=${songAt(f0)} to=${songAt((left + w) / ppf)} />` : null}</div>
          <div class="xl-fr-lines" style=${{ height: `${height}px` }} role="img" aria-label="Every light over time, one line each"
            onPointerDown=${down} onPointerMove=${move} onPointerUp=${up} onPointerCancel=${() => { drag.current = null; setBox(null); }}>
            <canvas ref=${canvas} width=${w} height=${height}></canvas>
            ${e.span ? html`<div class="xl-fr-span" style=${{ left: `${xOf(a)}px`, width: `${(b - a) * ppf}px` }}></div>` : null}
            ${runs.map((r) => html`<div key=${r.y0} class="xl-fr-sel" style=${{ left: `${xOf(a)}px`, width: `${Math.max(3, (b - a) * ppf)}px`,
              top: `${r.y0}px`, height: `${r.y1 - r.y0}px` }}></div>`)}
            ${box ? html`<div class="xl-fr-box" style=${{ left: `${xOf(box.fa)}px`, width: `${(box.fb - box.fa) * ppf}px`,
              top: `${lines[box.la].y}px`, height: `${lines[box.lb].y + rowH - lines[box.la].y}px` }}></div>` : null}
          </div>
          <div class="xl-head" style=${{ left: `${xOf(t / m.period)}px` }}></div>
        </div>
      </div>
    </div>
  </div>`;
}

// ------------------------------------------------------------------ the lights picked: where each is, and its color
function Picked({ e, lights, names, cur, setLight }) {
  const [a, b] = e.span || [cur, cur + 1], got = [...e.sel];
  return html`<div class="xl-fr-list">
    ${got.slice(0, PICKED_ROWS).map((k) => {
      const c = hexOf(M.colourAt(e.m, a, k));
      return html`<div key=${k} class="xl-fr-one">
        <input type="color" value=${c} aria-label=${`Color of ${lights[k].name}`} ...${tip(TIP.one)}
          onChange=${(ev) => setLight(k, ev.target.value, a, b)} />
        <${Field} sm mono width="78px" value=${c} title=${TIP.one}
          onCommit=${(v) => { const x = /^#?([0-9a-f]{6})$/i.exec(String(v).trim()); if (x && `#${x[1].toLowerCase()}` !== c) setLight(k, `#${x[1].toLowerCase()}`, a, b); }} />
        <span class="xl-fr-who"><span class="ellip">${names[k]}</span>
          <span class="small muted ellip">x ${Math.round(lights[k].x)}, y ${Math.round(lights[k].y)} · ${lights[k].name}</span></span>
      </div>`;
    })}
    ${got.length > PICKED_ROWS ? html`<div class="small muted">And ${got.length - PICKED_ROWS} more.</div>` : null}
  </div>`;
}

// ------------------------------------------------------------------ the editor
// `at`: {slot, shift} the song the pattern plays with and where in it it starts, or null; `shows(name)`: how many play it
export function FramesEditor({ s, e, at, songs, shows, onClose, onNamed }) {
  const [, redraw] = useState(0);
  const bump = () => redraw((n) => n + 1);
  const audioRef = useRef(null), root = useRef(null), keys = useRef(null);
  const [busy, setBusy] = useState(false);
  const [ask, setAsk] = useState(false);                    // closing with changes not saved
  const [note, setNote] = useState(null);
  const [part, setPart] = useState("");
  const { m } = e, lights = s.lights || [];
  const total = m.n * m.period;
  const song = (at && songs(at.slot)) || null;
  const src = song && at.shift >= 0 ? mediaUrl(song.path) : "";
  const songMs = src ? Math.round(song.seconds * 1000) : 0;
  useEffect(() => { if (song) call("lights.song_peaks", at.slot); }, [src]);
  const clock = useClock(total, audioRef, src, src ? at.shift : 0);
  const cur = Math.max(0, Math.min(m.n - 1, Math.floor(clock.t / m.period + 1e-6)));
  const groups = useMemo(() => M.linesOf(s.rows || []), [s.rows]);
  const order = useMemo(() => groups.flatMap((g) => g.order), [groups]);
  const names = useMemo(() => {                             // "Left blade, inner strip 12"
    const out = [];
    for (const g of groups) g.idx.forEach((k, i) => { out[k] = `${g.label} ${i + 1}`; });
    return out;
  }, [groups]);
  const area = () => e.span || [cur, cur + 1];
  const sel = order.filter((k) => e.sel.has(k));
  const seek = (f) => { clock.seek(Math.max(0, Math.min(m.n - 1, f)) * m.period); };
  const pick = (got, add, all) => {
    if (!add) e.sel = new Set(got);
    else if (all || got.length > 1) e.sel = new Set([...e.sel, ...got]);
    else { e.sel = new Set(e.sel); for (const k of got) if (!e.sel.delete(k)) e.sel.add(k); }
    bump();
  };
  const act = (did) => {                                    // after a change: draw it, and nothing picked past the end
    if (!did) return;
    e.rev += 1;
    if (e.span) { const b = Math.min(m.n, e.span[1]), a = Math.min(e.span[0], b - 1); e.span = b - a > 1 ? [a, b] : null; }
    if (clock.t > (m.n - 1) * m.period) seek(m.n - 1);
    setNote(null);
    bump();
  };
  const paint = (hex) => act(M.paint(m, sel, ...area(), rgbOf(hex)));
  const setLight = (k, hex, a, b) => act(M.paint(m, [k], a, b, rgbOf(hex)));
  const copy = () => { const c = M.copy(m, sel, ...area()); if (c) { e.clip = c; bump(); } };
  const paste = () => {
    if (!e.clip) return;
    const did = M.paste(m, e.clip, cur, sel);
    if (did) e.span = e.clip.n > 1 ? [cur, Math.min(m.n, cur + e.clip.n)] : null;
    act(did);
  };
  const remove = () => { const [a, b] = area(); if (M.removeTime(m, a, b)) { e.span = null; seek(a); act(true); } };
  const step = (by, grow) => {
    clock.pause();
    const to = Math.max(0, Math.min(m.n - 1, cur + by));
    if (grow) {
      const [a, b] = e.span || [cur, cur + 1], fixed = a === cur && b - a > 1 ? b - 1 : a;
      e.span = [Math.min(fixed, to), Math.max(fixed, to) + 1];
      if (e.span[1] - e.span[0] < 2) e.span = null;
    } else e.span = null;
    seek(to);
    bump();
  };
  const walk = (by, add) => {                               // the next light up or down the lines
    if (!sel.length) return;
    const i = order.indexOf(by < 0 ? sel[0] : sel[sel.length - 1]) + by;
    if (i >= 0 && i < order.length) pick([order[i]], add, true);
  };
  const zoom = (by) => {
    const w = root.current.querySelector(".xl-fr-scroll").clientWidth, fit = w / m.n;
    const was = Math.max(fit, e.ppf || fit), now = by ? Math.max(fit, Math.min(24, was * by)) : fit;
    const x = cur * was - e.left, at = x >= 0 && x <= w ? x : w / 2;   // the playhead stays where it is
    e.left = Math.max(0, cur * now - at);
    e.ppf = now <= fit ? 0 : now;
    bump();
  };
  const save = async () => {
    if (busy) return false;
    setBusy(true);
    try {
      const at = M.mark(m), r = await call("lights.save_pattern", e.name, await base64Of(m.px), m.period, e.over, e.source);
      if (!r || !r.ok) { setNote({ bad: true, say: (r && r.problem) || "It could not be saved." }); return false; }
      M.saved(m, at);
      const made = !e.over;
      e.name = r.name; e.over = true;
      if (made) onNamed(e, r.name);
      setNote({ say: `Saved as “${r.name}”.` });
      return true;
    } catch (x) {
      setNote({ bad: true, say: "It could not be saved." });
      return false;
    } finally { setBusy(false); }
  };
  const savePart = async () => {
    const [a, b] = area(), size = m.li * 3;
    setBusy(true);
    try {
      const r = await call("lights.save_pattern", part.trim() || `${e.name} part`, await base64Of(m.px.slice(a * size, b * size)), m.period, false, e.source);
      setNote(r && r.ok ? { say: `Kept as “${r.name}”. It is under Patterns, for any show to play.` } : { bad: true, say: (r && r.problem) || "It could not be saved." });
      if (r && r.ok) setPart("");
    } finally { setBusy(false); }
  };
  const close = () => { clock.pause(); if (M.dirty(m)) setAsk(true); else onClose(); };
  keys.current = (ev) => {
    if (!root.current || !root.current.getClientRects().length || document.querySelector(".scrim")) return;
    const back = undoKeyOf(ev), el = ev.target, tag = el && el.tagName;
    if (back != null) { ev.preventDefault(); act(back ? M.redo(m) : M.undo(m)); return; }
    if (ev.defaultPrevented || ev.altKey || tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT" || (el && el.isContentEditable)) return;
    const k = ev.key, ctrl = ev.ctrlKey || ev.metaKey;
    const does = ctrl ? { c: copy, v: paste, a: () => pick(order, false) }[k.toLowerCase()]
      : { ArrowLeft: () => step(-1, ev.shiftKey), ArrowRight: () => step(1, ev.shiftKey), ArrowUp: () => walk(-1, ev.shiftKey), ArrowDown: () => walk(1, ev.shiftKey),
          Delete: () => paint("#000000"), " ": tag === "BUTTON" ? null : () => (clock.playing ? clock.pause() : clock.play()) }[k];
    if (!does || (ctrl && k.toLowerCase() === "c" && String(window.getSelection()))) return;
    ev.preventDefault();
    does();
  };
  useEffect(() => {
    const on = (ev) => keys.current(ev);
    document.addEventListener("keydown", on);
    return () => document.removeEventListener("keydown", on);
  }, []);

  const [a, b] = area(), isDirty = M.dirty(m), some = sel.length > 0;
  const cols = lights.map((l, k) => M.colourAt(m, cur, k));
  const tipOf = (k, c) => ({ head: names[k] || lights[k].name, lines: [lights[k].name, `x ${Math.round(lights[k].x)}, y ${Math.round(lights[k].y)}`, c ? hexOf(c) : "dark"] });
  const plays = e.over ? shows(e.name) : 0;
  return html`<div class="xl-fr" ref=${root}>
    <div class="row xl-fr-hd">
      ${e.over ? html`<span class="h2 ellip">${e.name}</span>`
        : html`<span class="h3">New pattern</span><${Field} sm width="240px" value=${e.name} title=${TIP.name} maxLength=${40} onChange=${(v) => { e.name = v; bump(); }} />`}
      <span class="small muted">${!e.over ? `Saving makes a new pattern. “${e.from}” stays as it is.`
        : plays > 1 ? `${plays} shows play this pattern. Saving changes all of them.`
          : plays ? "One show plays this pattern. Saving changes it there." : "No show plays this pattern yet."}</span>
      <span class="sp"></span>
      <${Button} size="sm" icon="undo" disabled=${!m.undo.length} title=${TIP.undo} onClick=${() => act(M.undo(m))}>Undo<//>
      <${Button} size="sm" icon="redo" disabled=${!m.redo.length} title=${TIP.redo} onClick=${() => act(M.redo(m))}>Redo<//>
      <${Button} size="sm" kind="primary" icon="save" disabled=${busy || (e.over && !isDirty)} title=${TIP.save} onClick=${save}>Save<//>
      <${Button} size="sm" icon="x" title=${TIP.close} onClick=${close}>Close<//>
    </div>
    ${note ? html`<${Note} kind=${note.bad ? "err" : "ok"}>${note.say}<//>` : null}
    <div class="xl-fr-cols">
      <${Card} title="The cabinet" cls="xl-fr-cab">
        <${CabinetDrawing} lights=${lights} cols=${cols} label="The cabinet's lights at the playhead. Press one to pick it." tipOf=${tipOf}
          picked=${e.sel} onPick=${(got, add) => pick(got, add)} />
        <audio ref=${audioRef} src=${src || undefined} preload="auto" />
      <//>
      <${Card} title="Every light over time" cls="xl-fr-time" extra=${html`<span class="row xl-inl">
          <${Button} size="sm" kind="ghost" icon="zoomout" title=${TIP.zoomOut} onClick=${() => zoom(1 / 1.7)} />
          <${Button} size="sm" kind="ghost" icon="zoomin" title=${TIP.zoomIn} onClick=${() => zoom(1.7)} />
          <${Button} size="sm" kind="ghost" title=${TIP.fit} onClick=${() => zoom(0)}>Fit<//></span>`}>
        <div class="row xl-inl xl-fr-play">
          <${Button} size="sm" kind="primary" icon=${clock.playing ? "pause" : "play"} title=${TIP.play}
            onClick=${() => (clock.playing ? clock.pause() : clock.play())}>${clock.playing ? "Pause" : "Play"}<//>
          <${Button} size="sm" kind="ghost" icon="prev" title=${TIP.prev} onClick=${() => step(-1)} />
          <${Button} size="sm" kind="ghost" icon="next" title=${TIP.next} onClick=${() => step(1)} />
          <span class="mono small">${stamp(cur * m.period)} / ${stamp(total)}</span>
          <span class="small muted">frame ${cur + 1} of ${m.n}, ${m.period} ms each</span>
          <span class="sp"></span>
          ${song ? html`<span class="small muted ellip">${song.name}</span>` : null}
        </div>
        <${Timeline} e=${e} groups=${groups} cur=${cur} t=${clock.t} peaks=${song && ((s.peaks || {})[at.slot] || {}).v} songMs=${songMs} shift=${song ? at.shift : 0}
          bump=${bump} pick=${pick} seek=${seek} />
      <//>
      <${Card} title="Picked" cls="xl-fr-do">
        <div class="xl-fr-what">
          <b>${some ? (sel.length === 1 ? names[sel[0]] : `${sel.length} lights`) : "No light"}</b>
          <span class="small muted">${e.span ? `${stamp(a * m.period)} to ${stamp(b * m.period)} (${b - a} frames)` : `the frame at ${stamp(a * m.period)}`}</span>
        </div>
        <div class="row xl-inl">
          <${Button} size="xs" title=${TIP.all} onClick=${() => pick(order, false)}>Every light<//>
          <${Button} size="xs" title=${TIP.whole} onClick=${() => { e.span = m.n > 1 ? [0, m.n] : null; bump(); }}>All the time<//>
          <${Button} size="xs" kind="ghost" disabled=${!some && !e.span} title=${TIP.none} onClick=${() => { e.span = null; pick([], false); }}>None<//>
        </div>
        ${some ? null : html`<div class="small muted">Press a light on the cabinet, or its line on the timeline. Drag over the timeline to pick lights and a stretch of time together. Shift adds more.</div>`}
        <${ColorBox} value=${e.colour} title=${TIP.colour} onChange=${(v) => { e.colour = v; bump(); }} />
        <div class="row xl-inl">
          <${Button} size="sm" kind="primary" icon="brush" disabled=${!some} title=${TIP.set} onClick=${() => paint(e.colour)}>Set color<//>
          <${Button} size="sm" disabled=${!some} title=${TIP.dark} onClick=${() => paint("#000000")}>Make dark<//>
          <${Button} size="sm" icon="copy" disabled=${!some} title=${TIP.copy} onClick=${copy}>Copy<//>
          <${Button} size="sm" disabled=${!e.clip} title=${TIP.paste} onClick=${paste}>Paste<//>
        </div>
        ${some ? html`<${Picked} e=${{ ...e, sel: new Set(sel) }} lights=${lights} names=${names} cur=${cur} setLight=${setLight} />` : null}
        <div class="xl-fr-sec h3">Time</div>
        <div class="row xl-inl">
          <${NumBox} value=${e.hold} min=${m.period} max=${600000} title=${TIP.insert} onChange=${(v) => { e.hold = v; bump(); }} /><span class="small muted">ms</span>
          <${Button} size="sm" icon="plus" disabled=${M.roomFor(m) < 1} title=${TIP.insert} onClick=${() => act(M.insertTime(m, cur, Math.max(1, Math.round(e.hold / m.period))))}>Insert time<//>
          <${Button} size="sm" icon="scissors" disabled=${b - a >= m.n} title=${TIP.remove} onClick=${remove}>Remove time<//>
        </div>
        <div class="xl-fr-sec h3">Use this part again</div>
        <div class="row xl-inl">
          <${Field} sm width="150px" value=${part} placeholder=${`${e.name} part`} title=${TIP.name} maxLength=${40} onChange=${setPart} />
          <${Button} size="sm" disabled=${busy || !e.span} title=${TIP.part} onClick=${savePart}>Save this part as a pattern<//>
        </div>
      <//>
    </div>
    ${ask ? html`<${Modal} title="Save your changes?" onClose=${() => setAsk(false)} footer=${html`
        <${Button} onClick=${() => setAsk(false)}>Keep editing<//>
        <${Button} onClick=${onClose}>Don't save<//>
        <${Button} kind="primary" disabled=${busy} onClick=${() => save().then((ok) => { setAsk(false); if (ok) onClose(); })}>Save<//>`}>
      <div>“${e.name}” has changes that are not saved yet.</div><//>` : null}
  </div>`;
}

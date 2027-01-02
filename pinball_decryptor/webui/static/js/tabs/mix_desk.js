// PAD-2780 The mix desk: parts of several sounds in a row, with others laid over them, as one sound's replacement. Python
// (webui/mix_desk.py) reads the files and makes the mix, for the player here as well; this draws the parts and changes them.
// It is open while the audio tab's "mix_desk" key (v) is set, so Python opens and closes it.

import { html, useEffect, useMemo, useRef, useState, Button, Icon, Modal, Note, Progress, Seg, Spinner, call, cx, mediaUrl, openMenu } from "../core/ui.js";
import { moved } from "../core/cutroom.js";
import { TimeBox, useKept } from "../core/kept.js";
import { loadCss } from "../core/loadcss.js";
import { layout, markStep, stretch } from "../core/mixdesk.js";
import { usePartsEdit } from "../core/partsedit.js";
import { WaveBand, soundClock, useLevels } from "../core/soundmeter.js";
import { madeLong, showTime, startAt } from "../core/songtime.js";

if (typeof document !== "undefined") loadCss("/static/css/tabs/mixdesk.css");

export const MIX_TIP = "Joins and layers several sounds into one for this slot, such as a medley with a callout over it.";
const T = {
  add: "Adds sounds to the row, after the picked one. Files can be dropped here too.",
  over: "Lays sounds over the row, from the white line on. Files can be dropped here too.",
  original: "Adds the sound this slot came with.",
  use: "Saves the mix and makes it the sound's replacement. Your own files are not changed.",
  close: "Closes this window. Your parts are kept for the next time you open it.",
  clear: "Takes all parts out. Undo brings them back.",
  undo: "Takes the last change back.",
  copy: "Puts the same part in once more, after this one.",
  out: "Takes this part out of the mix.",
  earlier: "Moves this part one place forward.",
  later: "Moves this part one place back.",
  start: "Where the part starts in its file, in minutes and seconds, such as 1:05.5.",
  length: "How much of the file to play, in minutes and seconds, such as 0:29.",
  at: "Where this sound comes in, counted from the start of the mix.",
  fadeIn: "How long the part takes to come up from silence, in seconds. 0 starts it at once.",
  fadeOut: "How long the part takes to go down to silence, in seconds. 0 ends it at once.",
  fade: "How long the two parts play together while one gives way to the other, in seconds.",
  loud: "Makes this part louder or softer than its file.",
  near: "Shows less of the mix, with more detail.",
  far: "Shows more of the mix.",
  find: "Opens a window to pick the file from where it is now.",
};
const SHORTEST = 0.05, MOST = 20, LONGEST = 3600;                // core/mix_desk.py
const FADES = [0.5, 1, 2, 4];
const ZOOMS = [1, 2, 4, 8, 16];
const JOINS = [{ value: "cut", label: "A cut" }, { value: "fade", label: "A crossfade" }];
const DUCKS = [{ value: 0, label: "Off" }, { value: 6, label: "A little" }, { value: 12, label: "A lot" }];
const within = (v, lo, hi) => Math.max(lo, Math.min(v, hi));
const decibels = (v) => `${v > 0 ? "+" : ""}${v} dB`;

// Follow the pointer from *e* until it is let go: go(dx, event) once it has moved far enough to be a drag, then
// done(let go, and not taken away).
function follow(e, go, done) {
  const el = e.currentTarget, x = e.clientX;
  let on = false;
  el.setPointerCapture(e.pointerId);
  const move = (ev) => { if (!on && Math.abs(ev.clientX - x) < 5) return; on = true; go(ev.clientX - x, ev); };
  const end = (ev) => {
    for (const [name, f] of [["pointermove", move], ["pointerup", end], ["pointercancel", end]]) el.removeEventListener(name, f);
    if (on) done(ev.type === "pointerup");
  };
  for (const [name, f] of [["pointermove", move], ["pointerup", end], ["pointercancel", end]]) el.addEventListener(name, f);
}

// what a part sounds like, as a picture: its wave at its loudness, with its fades cut out of it
function Look({ p, src, into, outOf }) {
  const data = useLevels("audio.mix_levels", src.wav, src.ver), long = p.end - p.start;
  const part = useMemo(() => (data ? stretch(data, p.start, p.end) : null), [data, p.start, p.end]);
  const a = (within(p.fade_in, 0, long) / long) * 100, b = 100 - (within(p.fade_out, 0, long) / long) * 100;
  const x = (into / long) * 100, y = 100 - (outOf / long) * 100;
  return html`${part ? html`<${WaveBand} data=${part} gain=${p.gain} />` : null}
    <svg class="mxd-slopes" viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true">
      ${a > 0 ? html`<path d=${`M0 100L${a} 0H0Z`} />` : null}${b < 100 ? html`<path d=${`M${b} 0L100 100V0Z`} />` : null}
      ${x > 0 ? html`<path d=${`M0 100Q${x * 0.35} 0 ${x} 0H0Z`} />` : null}${y < 100 ? html`<path d=${`M${y} 0Q${100 - (100 - y) * 0.35} 0 100 100V0Z`} />` : null}
    </svg>`;
}

// Both lanes on one scale of time, with a ruler. A block of the row is dragged to another place in it, one over it to
// another time; between two blocks is how they meet.
function Lanes({ v, mix, at, most, sel, pick, edit, drop, seek, zoom, setHold, rootRef, end }) {
  const [drag, setDrag] = useState(null);                // {id, dx, to}: a block of the row being moved
  const inner = useRef(null);
  const pct = (t) => (t / most) * 100;
  const secondsAt = (x) => { const r = inner.current.getBoundingClientRect(); return ((x - r.left) / Math.max(1, r.width)) * most; };
  const parts = mix.parts, seconds = (px) => (px / Math.max(1, inner.current.clientWidth)) * most;
  const edge = at.row.map((r) => r.from + r.into / 2).concat(at.rowEnd);       // two parts meet in the middle of their crossfade
  const grabRow = (i, p) => (e) => {
    if (e.button) return;
    let to = i;
    pick(p.id);
    follow(e, (dx, ev) => {
      const t = secondsAt(ev.clientX);
      to = parts.reduce((k, _p, j) => k + (j !== i && t > (edge[j] + edge[j + 1]) / 2 ? 1 : 0), 0);
      setDrag({ id: p.id, dx, to });
    }, (good) => { setDrag(null); if (good && to !== i) edit({ ...mix, parts: moved(parts, i, to) }); });
  };
  const putAt = (p, t) => edit({ ...mix, over: mix.over.map((q) => (q.id === p.id ? { ...q, at: Math.round(within(t, 0, LONGEST) * 1000) / 1000 } : q)) });
  const grabOver = (p) => (e) => {
    if (e.button) return;
    pick(p.id);
    const long = p.end - p.start;
    follow(e, (dx) => { setHold(most); putAt(p, within(p.at + seconds(dx), 0, Math.max(0, most - Math.min(long, most * 0.05)))); }, () => setHold(0));
  };
  const keyRow = (i, p) => (e) => {
    const step = { ArrowLeft: -1, ArrowRight: 1 }[e.key], to = i + (step || 0);
    if (step) {
      if (to < 0 || to >= parts.length) return;
      if (e.ctrlKey || e.metaKey) edit({ ...mix, parts: moved(parts, i, to) });
      else { pick(parts[to].id); inner.current.querySelectorAll(".mxd-row .mxd-block")[to].focus(); }
    } else if (e.key === "Delete") drop(p.id);
    else return;
    e.preventDefault();
  };
  const keyOver = (p) => (e) => {
    const step = { ArrowLeft: -1, ArrowRight: 1 }[e.key];
    if (step) putAt(p, p.at + step * (e.shiftKey ? 1 : 0.1));
    else if (e.key === "Delete") drop(p.id);
    else return;
    e.preventDefault();
  };
  const join = (i) => (e) => {
    const set = (more) => edit({ ...mix, parts: parts.map((p, j) => (j === i ? { ...p, ...more } : p)) });
    openMenu(e.currentTarget, [{ label: "A cut", checked: parts[i].join === "cut", onClick: () => set({ join: "cut" }) },
      ...FADES.map((s) => ({ label: `A crossfade, ${s} s`, checked: parts[i].join === "fade" && parts[i].fade === s,
        onClick: () => set({ join: "fade", fade: s }) }))]);
  };
  const block = (p, place, n, lane, more) => {
    const src = v.sources[p.source] || {}, held = drag && drag.id === p.id, next = lane === "row" ? at.row[n + 1] : null;
    return html`<div key=${p.id} class=${cx("mxd-block", lane === "row" ? "in-row" : "on-top", sel === p.id && "on", src.missing && "gone", held && "held")} tabindex="0" role="button"
        data-from=${place.from} data-to=${place.to} aria-pressed=${sel === p.id ? "true" : "false"}
        aria-label=${lane === "row" ? `Part ${n + 1}: ${src.name || ""}` : `Over it, at ${showTime(place.from)}: ${src.name || ""}`}
        style=${`left:${pct(place.from)}%;width:${pct(place.to - place.from)}%${held ? `;transform:translateX(${drag.dx}px)` : ""}${lane === "over" ? `;top:${place.track * 50 + 3}px` : ""}`} ...${more}>
      ${src.missing ? null : html`<${Look} p=${p} src=${src} into=${place.into || 0} outOf=${next ? next.into : 0} />`}
      <span class="mxd-name" style=${place.into ? `left:${(place.into / (place.to - place.from)) * 100}%` : ""}>${src.missing ? html`<${Icon} name="warn" />` : null}<span>${src.name || ""}</span></span>
      <span class="mxd-long mono" style=${next && next.into ? `margin-right:${(next.into / (place.to - place.from)) * 100}%` : ""}>${showTime(p.end - p.start)}</span></div>`;
  };
  const spot = drag ? parts.findIndex((p) => p.id === drag.id) : -1;
  const line = drag && drag.to !== spot ? pct(edge[drag.to > spot ? drag.to + 1 : drag.to]) : null;
  const step = markStep(most, 10 * zoom), marks = Array.from({ length: Math.floor(most / step) + 1 }, (_, k) => k * step);
  const cut = v.limit ? pct(v.limit) : 100;
  const point = (e) => {
    if (e.button || e.target.closest(".mxd-block,.mxd-join")) return;
    e.preventDefault();
    seek(secondsAt(e.clientX));
    follow(e, (_dx, ev) => seek(secondsAt(ev.clientX)), () => {});
  };
  return html`<div class="mxd-scroll" ref=${rootRef}><div class="mxd-time" ref=${inner} style=${`width:${zoom * 100}%`} onPointerDown=${point}>
    <div class="mxd-ruler" aria-hidden="true">${marks.map((t) => html`<i key=${t} style=${`left:${pct(t)}%`}><span class="mono">${step < 1 ? showTime(t).slice(0, -1) : showTime(t).slice(0, -3)}</span></i>`)}</div>
    <div class="mxd-lane mxd-row" role="group" aria-label="The row, in its order">
      ${parts.map((p, i) => block(p, at.row[i], i, "row", { onPointerDown: grabRow(i, p), onKeyDown: keyRow(i, p) }))}
      ${mix.over.map((p, i) => (p.duck ? html`<i key=${`d${p.id}`} class="mxd-duck" style=${`left:${pct(at.over[i].from)}%;width:${pct(Math.max(0, Math.min(at.rowEnd, at.over[i].to) - at.over[i].from))}%;height:${(1 - 10 ** (-p.duck / 20)) * 100}%`}></i>` : null))}
      ${parts.map((p, i) => (i && !drag ? html`<button key=${`j${p.id}`} type="button" class=${cx("mxd-join", at.row[i].into && "fade")} style=${`left:${pct(edge[i])}%`}
        aria-label=${at.row[i].into ? `Crossfade of ${at.row[i].into.toFixed(1)} seconds. Change how the two parts meet` : "Cut. Change how the two parts meet"} onClick=${join(i)}></button>` : null))}
      ${line === null ? null : html`<i class="mxd-into" style=${`left:${line}%`}></i>`}
    </div>
    <div class="mxd-lane mxd-over" role="group" aria-label="Over the row" style=${`height:${Math.max(1, at.tracks) * 50 + 4}px`}>
      ${mix.over.map((p, i) => block(p, at.over[i], i, "over", { onPointerDown: grabOver(p), onKeyDown: keyOver(p) }))}
      ${mix.over.length ? null : html`<span class="mxd-none small muted">Nothing lies over the row.</span>`}</div>
    ${v.limit && cut < 99.9 ? html`<i class="mxd-past" style=${`left:${cut}%`}></i>` : null}
    ${end && end < most * 0.999 ? html`<i class="mxd-end" style=${`left:${pct(end)}%`}></i>` : null}
    <i class="mxd-head"></i>
  </div></div>`;
}

// How long the mix is, against its slot.
function Full({ v, seconds }) {
  const { limit, stock } = v, off = seconds - stock;
  if (!seconds || !stock) return html`<span class="mono">${seconds ? showTime(seconds) : ""}</span> <span class="muted">${stock ? `The original is ${showTime(stock)} long.` : ""}</span>`;
  return html`<span class="mono">${`${showTime(seconds)} of ${showTime(stock)}`}</span>
    ${Math.abs(off) < 0.02 ? html` <b class="ok-ink">As long as the original.</b>`
      : limit && seconds > limit + 0.02 ? html` <span class="vs-warn">${`The build cuts it to ${showTime(limit)}.`}</span>`
        : html` <span class="muted">${off > 0 ? `${showTime(off)} longer than the original. The slot plays all of it.` : `${showTime(-off)} shorter than the original.`}</span>`}`;
}

// The picked part: its whole file with the stretch that is used, and everything else there is to set on it.
function PartView({ p, over, first, src, change }) {
  const box = useRef(null), total = src.seconds;
  const levels = useLevels("audio.mix_levels", src.wav, src.ver);
  const set = (q) => change({ start: q.start, end: q.end });
  const { handles, offs, band } = useKept({ box, part: p, setPart: set, total, by: 0.1, least: SHORTEST, onGrab: () => {} });
  const long = p.end - p.start, fade = (key) => (t) => change({ [key]: within(t, 0, Math.min(10, long)) });
  return html`<div class="vs-wave mxd-whole" ref=${box}>${levels ? html`<${WaveBand} data=${levels} gain=${p.gain} />` : null}${offs}${band}${handles}</div>
    <div class="row vs-line mxd-set">
      <${TimeBox} id="mxd-start" label="Starts at" title=${T.start} value=${p.start} onSet=${(t) => set(startAt(p, t, total, SHORTEST))} />
      <${TimeBox} id="mxd-length" label="Length" title=${T.length} value=${long} onSet=${(t) => set(madeLong(p, t, total, SHORTEST))} />
      <${TimeBox} id="mxd-in" label="Fade in" title=${T.fadeIn} value=${Math.min(p.fade_in, long)} onSet=${fade("fade_in")} />
      <${TimeBox} id="mxd-out" label="Fade out" title=${T.fadeOut} value=${Math.min(p.fade_out, long)} onSet=${fade("fade_out")} />
    </div>
    <div class="row vs-line mxd-set">
      <label class="lbl nw" for="mxd-gain">Loudness</label>
      <input id="mxd-gain" type="range" min="-24" max="12" step="0.5" value=${p.gain} aria-description=${T.loud} aria-valuetext=${decibels(p.gain)}
        onInput=${(e) => change({ gain: +e.target.value })} /><span class="mono mxd-db">${decibels(p.gain)}</span>
      ${over ? html`<${TimeBox} id="mxd-at" label="Comes in at" title=${T.at} value=${p.at} onSet=${(t) => change({ at: within(t, 0, LONGEST) })} />
        <span class="lbl nw">Lower the row under it</span>
        <${Seg} value=${DUCKS.some((d) => d.value === p.duck) ? p.duck : p.duck < 9 ? 6 : 12} options=${DUCKS} onChange=${(duck) => change({ duck })} />`
      : first ? null : html`<span class="lbl nw">Starts with</span><${Seg} value=${p.join} options=${JOINS} onChange=${(join) => change({ join })} />
        ${p.join === "fade" ? html`<${TimeBox} id="mxd-fade" label="For" title=${T.fade} value=${p.fade} onSet=${(t) => change({ fade: within(t, 0.1, 10) })} />` : null}`}
    </div>`;
}

export function MixDeskModal({ v }) {
  const [sel, setSel] = useState(0);
  const [err, setErr] = useState("");
  const [playing, setPlaying] = useState(false);
  const [zoom, setZoom] = useState(1);
  const [hold, setHold] = useState(0);                   // the scale while a block over the row is moved: it stays
  const audio = useRef(null), root = useRef(null), now = useRef(0), clock = useRef(null), scale = useRef(1);
  const busy = v.busy || v.saving;
  const { now: mix, cur, edit: put, flush, undo, canUndo } = usePartsEdit({ value: { parts: v.parts, over: v.over }, seq: v.seq, rpc: "audio.mix_change",
    onTake: (got) => setSel(v.pick || (got.parts[0] || got.over[0] || {}).id || 0) });
  const edit = (next) => { setErr(""); put(next); };
  const at = useMemo(() => layout(mix, v.rate), [mix, v.rate]);
  const any = mix.parts.length + mix.over.length > 0, path = any ? v.play.path : "";
  const most = scale.current = hold || Math.max(at.total, v.stock || 0) || 1;

  // ---- hearing it
  const seek = (t) => {
    now.current = within(t, 0, Math.max(0, at.total));
    const el = audio.current;
    if (el && el.readyState) el.currentTime = Math.min(now.current, Math.max(0, el.duration - 0.02));
  };
  const start = () => {
    const el = audio.current;
    if (!el) return;
    if (el.duration - now.current < 0.05) { now.current = 0; el.currentTime = 0; }
    const p = el.play();
    if (p) p.catch(() => setPlaying(false));
  };
  const toggle = () => { if (playing) { setPlaying(false); audio.current.pause(); } else { setPlaying(true); start(); } };
  // a new mix goes on from where the last one was
  const loaded = (e) => {
    clock.current = soundClock(e.currentTarget);
    if (now.current >= e.currentTarget.duration - 0.02) now.current = 0;
    e.currentTarget.currentTime = now.current;
    if (playing) start();
  };
  useEffect(() => {
    let job = 0;
    const tick = () => {
      job = requestAnimationFrame(tick);
      const el = audio.current, box = root.current;
      if (!box) return;
      if (playing && el && clock.current && !el.paused && !el.seeking) now.current = clock.current();
      const t = now.current, inner = box.firstElementChild, head = inner.querySelector(".mxd-head");
      head.style.left = `${within(t / scale.current, 0, 1) * 100}%`;
      for (const b of inner.querySelectorAll(".mxd-block")) {
        const from = +b.dataset.from, to = +b.dataset.to;
        b.style.setProperty("--at", within((t - from) / (to - from), 0, 1).toFixed(4));
      }
      if (playing && inner.clientWidth > box.clientWidth) {
        const x = head.offsetLeft - box.scrollLeft;
        if (x < 0 || x > box.clientWidth * 0.9) box.scrollLeft = head.offsetLeft - box.clientWidth * 0.1;
      }
    };
    job = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(job);
  }, [playing]);

  // ---- the picked part
  const all = [...mix.parts, ...mix.over], p = all.find((x) => x.id === sel) || all[0] || null;
  const i = p ? mix.parts.indexOf(p) : -1, src = p ? v.sources[p.source] || {} : {};
  const change = (more) => {
    const one = (x) => (x.id === p.id ? { ...x, ...more } : x);
    edit({ parts: cur.current.parts.map(one), over: cur.current.over.map(one) });
  };
  const pick = (id) => { setSel(id); };
  const drop = (id) => {
    const lane = mix.parts.some((x) => x.id === id) ? "parts" : "over", n = mix[lane].findIndex((x) => x.id === id);
    setSel((mix[lane][n + 1] || mix[lane][n - 1] || mix.parts[0] || mix.over[0] || {}).id || 0);
    edit({ ...mix, [lane]: mix[lane].filter((x) => x.id !== id) });
  };
  const copy = () => {
    const id = Math.max(...all.map((x) => x.id)) + 1;
    if (i >= 0) edit({ ...mix, parts: [...mix.parts.slice(0, i + 1), { ...p, id }, ...mix.parts.slice(i + 1)] });
    else edit({ ...mix, over: [...mix.over, { ...p, id, at: Math.min(LONGEST, p.at + p.end - p.start) }] });
    setSel(id);
  };
  const add = (lane, rpc = "audio.mix_add") => async () => { await flush(); await call(rpc, lane, i >= 0 ? p.id : 0, now.current); };
  const original = (e) => openMenu(e.currentTarget, [{ label: "In the row", onClick: add("parts", "audio.mix_original") },
    { label: "Over the row", onClick: add("over", "audio.mix_original") }]);
  const find = async () => { await flush(); await call("audio.mix_find", p.id); };
  const close = async () => { await flush(); await call("audio.mix_close"); };
  const use = async () => {
    if (audio.current) audio.current.pause();
    setPlaying(false);
    await flush();
    const got = await call("audio.mix_use");
    if (got !== true) setErr(got || "The mix could not be made.");
  };
  const near = (by) => () => {
    const box = root.current, t = now.current / most, next = ZOOMS[within(ZOOMS.indexOf(zoom) + by, 0, ZOOMS.length - 1)];
    setZoom(next);
    requestAnimationFrame(() => { box.scrollLeft = t * box.clientWidth * next - box.clientWidth / 2; });
  };
  const error = err || v.error || v.play.error;
  const plus = (lane, text, title) => html`<button type="button" class=${cx("mxd-add", lane)} data-drop="" aria-label=${text} aria-description=${title}
    disabled=${busy || mix[lane].length >= MOST} onClick=${add(lane)}>${v.busy ? html`<${Spinner} />` : html`<${Icon} name="plus" />`}<span>${text}</span>
    ${any ? null : html`<span class="small muted">You can also drop them here.</span>`}</button>`;
  return html`<${Modal} title=${`Mix desk: ${v.slot}`} icon="audio" cls="mxd-modal" xwide sticky onClose=${close}
    footer=${html`<${Button} kind="ghost" icon="undo" title=${T.undo} disabled=${busy || !canUndo} onClick=${undo}>Undo<//>
      <${Button} kind="ghost" title=${T.clear} disabled=${busy || !any} onClick=${() => edit({ parts: [], over: [] })}>Start over<//>
      <span class="grow">${v.saving ? html`<div class="row"><span class="small muted nw">Making the mix…</span><${Progress} pct=${v.pct} /></div>` : null}</span>
      <${Button} title=${T.close} onClick=${close}>${v.saving ? "Cancel" : "Close"}<//>
      <${Button} kind="primary" title=${T.use} disabled=${v.busy || !any} busy=${v.saving} onClick=${use}>Use in this slot<//>`}>
    <div class=${cx("vs-body", v.saving && "mxd-busy")}>
      ${path ? html`<audio ref=${audio} src=${mediaUrl(path)} preload="auto" onLoadedMetadata=${loaded}
        onEnded=${() => { setPlaying(false); now.current = 0; }}></audio>` : null}
      <div class=${cx("mxd-top", !any && "empty")}>
        ${any ? html`<${Lanes} v=${v} mix=${mix} at=${at} most=${most} sel=${p && p.id} pick=${pick} edit=${edit} drop=${drop} seek=${seek} zoom=${zoom}
          setHold=${setHold} rootRef=${root} end=${v.stock} />` : null}
        <div class="mxd-adds">${plus("parts", any ? "Add to the row…" : "Add sounds…", T.add)}${any ? plus("over", "Add over it…", T.over) : null}</div>
      </div>
      <div class="row vs-line">
        ${any ? html`<${Button} icon=${playing ? "stop" : "play"} disabled=${!path} onClick=${toggle}>${playing ? "Stop" : "Play"}<//>` : null}
        ${v.play.busy ? html`<${Spinner} />` : null}
        <span class="mxd-full"><${Full} v=${v} seconds=${at.total} /></span><span class="grow"></span>
        ${any ? html`<${Button} size="sm" icon="minus" label="Zoom out" title=${T.far} disabled=${zoom === ZOOMS[0]} onClick=${near(-1)} />
          <${Button} size="sm" icon="plus" label="Zoom in" title=${T.near} disabled=${zoom === ZOOMS[ZOOMS.length - 1]} onClick=${near(1)} />` : null}
        <${Button} size="sm" title=${T.original} disabled=${busy} onClick=${any ? original : add("parts", "audio.mix_original")}>Add the original<//></div>
      ${p ? html`<div class="mxd-part"><div class="row vs-line"><b class="mxd-which">${i >= 0 ? `Part ${i + 1} of ${mix.parts.length}: ${src.name || ""}` : `Over the row: ${src.name || ""}`}</b><span class="grow"></span>
          ${i >= 0 ? html`<${Button} size="sm" icon="left" label="Move earlier" title=${T.earlier} disabled=${busy || !i} onClick=${() => edit({ ...mix, parts: moved(mix.parts, i, i - 1) })} />
            <${Button} size="sm" icon="right" label="Move later" title=${T.later} disabled=${busy || i === mix.parts.length - 1} onClick=${() => edit({ ...mix, parts: moved(mix.parts, i, i + 1) })} />` : null}
          <${Button} size="sm" icon="copy" title=${T.copy} disabled=${busy || mix[i >= 0 ? "parts" : "over"].length >= MOST} onClick=${copy}>Repeat<//>
          <${Button} size="sm" icon="trash" title=${T.out} disabled=${busy} onClick=${() => drop(p.id)}>Take out<//></div>
        ${src.missing ? html`<${Note} kind="warn" action=${html`<${Button} size="sm" title=${T.find} disabled=${busy} onClick=${find}>Find it…<//>`}>${`${src.name} is not where it was, or cannot be read.`}<//>`
          : src.wav ? html`<${PartView} key=${p.id} p=${p} over=${i < 0} first=${i === 0} src=${src} change=${change} />` : null}</div>` : null}
      ${error ? html`<${Note} kind="err">${error}<//>` : null}
    </div><//>`;
}

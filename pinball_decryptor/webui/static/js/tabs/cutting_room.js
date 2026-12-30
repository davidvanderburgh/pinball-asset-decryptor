// PAD-2667 The cutting room: parts of films, clips and pictures put after each other as one slot's replacement. Python
// (webui/cutting_room.py) reads the files and makes the clip, for the preview here as well; this draws the parts and
// changes them. It is open while the video tab's "cut_room" key (v) is set, so Python opens and closes it.

import { html, useEffect, useRef, useState, Button, Check, Icon, Modal, Note, Progress, Seg, Select, Spinner, call, cx, mediaUrl, openMenu } from "../core/ui.js";
import { kOf, largest } from "../core/cropbox.js";
import { filled, lengths, moved, starts } from "../core/cutroom.js";
import { TimeBox } from "../core/kept.js";
import { showTime } from "../core/songtime.js";
import { CropBox, Cutter, lengthNote } from "./clip_cut.js";

export const ROOM_TIP = "Joins parts of films, clips and pictures into one clip for this slot, with cuts, fades and words.";
const T = {
  add: "Adds films, clips or pictures after the picked part. Files can be dropped here too.",
  use: "Makes the clip and puts it in the slot. Your own files are not changed.",
  close: "Closes this window. Your parts are kept for the next time you open it.",
  over: "Takes all parts out. Undo brings them back.",
  undo: "Takes the last change back.",
  fill: "Makes all parts longer or shorter by the same share, so that the clip is as long as the original.",
  copy: "Puts the same part in once more, after this one.",
  out: "Takes this part out of the clip.",
  earlier: "Moves this part one place forward.",
  later: "Moves this part one place back.",
  sound: "Plays the part's own sound.",
  big: "Makes the box as big as the picture allows.",
  length: "How long the picture stays, in minutes and seconds, such as 0:03.",
  fade: "How long the fade takes, in seconds.",
  find: "Opens a window to pick the file from where it is now.",
};
const SEND = 250;               // ms without a change before Python hears of it
const SHORTEST = 0.1, LONGEST = 600, MOST = 20;     // core/cutting_room.py
const FADES = [0.25, 0.5, 1, 2];
const PLACES = [{ value: "top", label: "Top" }, { value: "middle", label: "Middle" }, { value: "bottom", label: "Bottom" }];
const SIZES = [{ value: "small", label: "Small" }, { value: "medium", label: "Medium" }, { value: "large", label: "Large" }];
const VIEWS = [{ value: "all", label: "Whole clip" }, { value: "part", label: "Trim and crop" }];
const JOINS = [{ value: "cut", label: "A cut" }, { value: "fade", label: "A fade" }];
const SHAPES = [{ value: "box", label: "Crop to the slot" }, { value: "whole", label: "Whole picture" }];

// The parts, as wide as they are long. A block is dragged to another place; between two blocks is how they meet.
function Strip({ v, parts, sel, pick, open, edit, limit, head, seek }) {
  const box = useRef(null);
  const [drag, setDrag] = useState(null);                // {id, dx, to}
  const sums = lengths(parts, v.rate), at = starts(sums);
  const most = Math.max(1, sums.total, Math.round(limit * v.rate));
  const edge = at.map((a, i) => a + sums.fades[i] / 2).concat(sums.total);      // two parts meet in the middle of their fade
  const pct = (n) => (n / most) * 100;
  const end = limit ? pct(Math.round(limit * v.rate)) : 0;
  const grab = (i, id) => (e) => {
    if (e.button) return;
    const el = e.currentTarget, r = box.current.getBoundingClientRect(), x = e.clientX;
    let to = i, on = false;
    pick(id);
    el.setPointerCapture(e.pointerId);
    const go = (ev) => {
      const dx = ev.clientX - x;
      if (!on && Math.abs(dx) < 6) return;
      on = true;
      const n = ((ev.clientX - r.left) / Math.max(1, r.width)) * most;
      to = parts.reduce((k, _p, j) => k + (j !== i && n > (edge[j] + edge[j + 1]) / 2 ? 1 : 0), 0);
      setDrag({ id, dx, to });
    };
    const done = (ev) => {
      for (const [name, f] of [["pointermove", go], ["pointerup", done], ["pointercancel", done]]) el.removeEventListener(name, f);
      setDrag(null);
      if (on && ev.type === "pointerup" && to !== i) edit(moved(parts, i, to));
    };
    for (const [name, f] of [["pointermove", go], ["pointerup", done], ["pointercancel", done]]) el.addEventListener(name, f);
  };
  const key = (i, id) => (e) => {
    const step = { ArrowLeft: -1, ArrowRight: 1 }[e.key], to = i + (step || 0);
    if (step && to >= 0 && to < parts.length) {
      if (e.ctrlKey || e.metaKey) edit(moved(parts, i, to));
      else { pick(parts[to].id); box.current.querySelectorAll(".cr-block")[to].focus(); }
    } else if (e.key === "Enter") open(id);
    else if (e.key === "Delete") edit(parts.filter((p) => p.id !== id));
    else return;
    e.preventDefault();
  };
  const join = (i) => (e) => openMenu(e.currentTarget, [
    { label: "A cut", checked: parts[i].join === "cut", onClick: () => edit(parts.map((p, j) => (j === i ? { ...p, join: "cut" } : p))) },
    ...FADES.map((s) => ({ label: `A fade, ${s} s`, checked: parts[i].join === "fade" && parts[i].fade === s,
      onClick: () => edit(parts.map((p, j) => (j === i ? { ...p, join: "fade", fade: s } : p))) })),
  ]);
  const spot = drag ? parts.findIndex((p) => p.id === drag.id) : -1;
  const line = drag && drag.to !== spot ? pct(edge[drag.to > spot ? drag.to + 1 : drag.to]) : null;
  return html`<div class="cr-strip" ref=${box} role="group" aria-label="The parts of the clip, in their order"
      onPointerDown=${(e) => { if (e.target === e.currentTarget && !e.button) seek(((e.clientX - box.current.getBoundingClientRect().left) / box.current.clientWidth) * most / v.rate); }}>
    ${parts.map((p, i) => {
      const src = v.sources[p.source] || {}, pics = (v.pics[p.id] || []), held = drag && drag.id === p.id;
      return html`<div key=${p.id} class=${cx("cr-block", sel === p.id && "on", src.missing && "gone", held && "held")} tabindex="0" role="button"
          aria-pressed=${sel === p.id ? "true" : "false"} aria-label=${`Part ${i + 1}: ${src.name || ""}`}
          style=${`left:${pct(edge[i])}%;width:${pct(edge[i + 1] - edge[i])}%${held ? `;transform:translateX(${drag.dx}px)` : ""}`}
          onPointerDown=${grab(i, p.id)} onKeyDown=${key(i, p.id)} onDblClick=${() => open(p.id)}>
        <span class="cr-pics">${pics.map((u, k) => html`<i key=${k} style=${`background-image:url("${mediaUrl(u)}")`}></i>`)}</span>
        <span class="cr-name">${src.missing ? html`<${Icon} name="warn" />` : p.kind === "picture" ? html`<${Icon} name="image" />` : null}<span>${src.name || ""}</span></span>
        ${p.words.text ? html`<span class="cr-words">${p.words.text}</span>` : null}
        <span class="cr-long mono">${showTime(p.end - p.start)}</span></div>`;
    })}
    ${parts.map((p, i) => (i && !drag ? html`<button key=${`j${p.id}`} type="button" class=${cx("cr-join", sums.fades[i] && "fade")} style=${`left:${pct(edge[i])}%`}
      aria-label=${sums.fades[i] ? `Fade of ${(sums.fades[i] / v.rate).toFixed(2)} seconds. Change how the two parts meet` : "Cut. Change how the two parts meet"}
      onClick=${join(i)}></button>` : null))}
    ${end && end < 99.9 && v.fit.how !== "full" ? html`<i class="cr-past" style=${`left:${end}%`}></i>` : null}
    ${end ? html`<i class="cr-end" style=${`left:${end}%`}></i>` : null}
    ${line === null ? null : html`<i class="cr-into" style=${`left:${line}%`}></i>`}
    <i class="cr-head" ref=${head}></i>
  </div>`;
}

// How long the clip is, against its slot.
function Full({ v, seconds, limit }) {
  const off = seconds - limit;
  if (!seconds) return html`<span class="muted">${limit ? `The original is ${showTime(limit)} long.` : ""}</span>`;
  if (!limit) return html`<span>${`${showTime(seconds)} long.`}</span>`;
  if (v.fit.how === "full") {
    return html`<span class="mono">${showTime(seconds)}</span> <span class="muted">${Math.abs(off) < 0.05 ? "As long as the original."
      : off > 0 ? `${showTime(off)} longer than the original. The slot plays all of it.` : `${showTime(-off)} shorter than the original.`}</span>`;
  }
  const note = lengthNote(v.fit, seconds);
  const say = Math.abs(off) < 0.05 ? "The slot is full." : off > 0 ? `${showTime(off)} too long.` : `${showTime(-off)} left.`;
  return html`<span class="mono">${`${showTime(seconds)} of ${showTime(limit)}`}</span> <b class=${cx(Math.abs(off) < 0.05 ? "ok-ink" : off > 0 && "warn-ink")}>${say}</b>
    ${note ? html` <span class="muted">${note}</span>` : null}`;
}

// The clip as it will be, playing. *head*: the line that runs over the strip.
function Player({ v, limit, total, head, seekRef }) {
  const video = useRef(null), was = useRef(0);
  const [playing, setPlaying] = useState(false);
  const { path, busy, error } = v.play;
  const most = Math.max(total, limit) || 1;
  seekRef.current = (t) => { was.current = t; if (video.current) video.current.currentTime = Math.max(0, Math.min(t, (video.current.duration || t) - 0.02)); };
  useEffect(() => {
    let job = 0;
    const tick = () => {
      job = requestAnimationFrame(tick);
      const el = video.current;
      if (!el || !head.current) return;
      if (!el.seeking && el.readyState > 1) was.current = el.currentTime;
      head.current.style.left = `${Math.min(1, was.current / most) * 100}%`;
    };
    job = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(job);
  }, [most]);
  const toggle = () => { const el = video.current; if (!el) return; if (el.paused) { const p = el.play(); if (p) p.catch(() => {}); } else el.pause(); };
  return html`<div class="cr-play">
    <div class="cr-screen" style=${`aspect-ratio:${v.sw || 16}/${v.sh || 9};width:min(100%, calc(42vh * ${(v.sw || 16) / (v.sh || 9)}))`}>
      ${path ? html`<video ref=${video} src=${mediaUrl(path)} preload="auto" playsinline loop onClick=${toggle}
        onLoadedMetadata=${(e) => { const el = e.currentTarget; el.currentTime = Math.min(was.current, Math.max(0, el.duration - 0.05)); if (playing) { const p = el.play(); if (p) p.catch(() => {}); } }}
        onPlay=${() => setPlaying(true)} onPause=${(e) => { if (!e.currentTarget.seeking && e.currentTarget.readyState > 1) setPlaying(false); }}></video>` : null}
      ${busy ? html`<div class="cc-wait"><${Spinner} /><span>Making the preview…</span></div>` : null}
    </div>
    <${Button} icon=${playing ? "stop" : "play"} disabled=${!path} onClick=${toggle}>${playing ? "Stop" : "Play the clip"}<//>
    ${error ? html`<${Note} kind="err">${error}<//>` : null}
  </div>`;
}

// A picture, with the piece of it that is kept.
function PicturePart({ v, clip, p, change }) {
  const k = kOf(clip.w, clip.h, v.sw, v.sh), kept = useRef(null);
  if (p.box) kept.current = p.box;
  return html`<div class="cc-top">
    <div class="cc-left"><div class="cc-pic" style=${`aspect-ratio:${clip.w}/${clip.h};width:min(100%, calc(36vh * ${clip.w / clip.h}))`}>
      <img src=${mediaUrl(clip.path)} alt="" />
      ${p.box ? html`<div class="cc-clip"><${CropBox} box=${p.box} k=${k} setBox=${(box) => change({ box })} /></div>` : null}</div></div>
    <div class="cc-right">
      <${Seg} value=${p.box ? "box" : "whole"} options=${SHAPES} onChange=${(x) => change({ box: x === "whole" ? null : kept.current || largest(k) })} />
      <div class="small muted">${p.box ? "Drag the box to move it, or a corner to change its size." : "Nothing is cut off. A picture of another shape gets black bars."}</div>
      <${Button} size="sm" title=${T.big} disabled=${!p.box} onClick=${() => change({ box: largest(k) })}>Biggest box<//>
      <div class="row vs-line"><${TimeBox} id="cr-length" label="Length" title=${T.length} value=${p.end - p.start}
        onSet=${(t) => change({ start: 0, end: Math.max(SHORTEST, Math.min(LONGEST, t)) })} /></div>
    </div></div>`;
}

// The file of the picked part, to trim and crop it.
function PartView({ v, p, change, flush, plays, proxyFormat }) {
  const clip = v.clip && v.clip.pid === p.id && v.clip.source === p.source ? v.clip : null;
  const kept = useRef(null);
  if (p.box) kept.current = p.box;
  const ready = clip && !clip.busy && !clip.error;
  const out = ready && clip.film && (p.start < clip.at - 0.05 || p.end > clip.at + clip.seconds + 0.05);
  const show = async () => { await flush(); await call("video.room_part", p.id); };
  useEffect(() => { if (!clip || out) show(); }, [p.id, p.source, !clip, !!out]);
  if (clip && clip.error) return html`<${Note} kind="err">${clip.error}<//>`;
  if (!ready) return html`<div class="row vs-line"><${Spinner} /><span>Reading the file…</span></div>`;
  if (clip.picture) return html`<${PicturePart} v=${v} clip=${clip} p=${p} change=${change} />`;
  const at = clip.at, k = kOf(clip.w, clip.h, v.sw, v.sh), long = clip.film || clip.seconds;
  const part = { start: Math.max(0, p.start - at), end: Math.min(clip.seconds, p.end - at) };
  const setCut = (more) => change({
    ...(more.part ? { start: at + more.part.start, end: at + more.part.end } : {}),
    ...(more.box ? { box: more.box } : {}),
    ...("whole" in more ? { box: more.whole ? null : kept.current || largest(k) } : {}),
  });
  const onScene = async (t) => {
    const len = p.end - p.start, start = Math.max(0, Math.min(t, long - len));
    change({ start, end: start + len });
    await show();
  };
  return html`<${Cutter} key=${clip.id} clip=${clip} v=${{ sw: v.sw, sh: v.sh, stock: 0, fit: { how: "full" }, film: clip.film }}
    cut=${{ part, box: p.box || kept.current || largest(k), whole: !p.box }} setCut=${setCut} plays=${plays} proxyFormat=${proxyFormat}
    high=${27} onScene=${onScene} onProxy=${(id, fmt) => call("video.room_proxy", id, fmt)} />`;
}

// What there is to say of a part besides its picture.
function PartBar({ p, i, src, change }) {
  const words = (more) => change({ words: { ...p.words, ...more } });
  return html`<div class="cr-bar">
    ${i ? html`<div class="row vs-line"><span class="lbl">Starts with</span>
      <${Seg} value=${p.join} options=${JOINS} onChange=${(join) => change({ join })} />
      ${p.join === "fade" ? html`<${TimeBox} id="cr-fade" label="Fade" title=${T.fade} value=${p.fade}
        onSet=${(t) => change({ fade: Math.max(0.1, Math.min(5, t)) })} />` : null}</div>` : null}
    ${src.sound ? html`<${Check} checked=${p.sound} label="Sound" title=${T.sound} onChange=${(on) => change({ sound: on })} />` : null}
    <div class="row vs-line cr-text"><label class="lbl" for="cr-words">Words</label>
      <span class="field sm grow"><input id="cr-words" type="text" maxlength="80" autocomplete="off" value=${p.words.text} placeholder="Words over this part"
        onInput=${(e) => words({ text: e.target.value })} /></span>
      ${p.words.text.trim() ? html`<${Select} sm label="Where the words are" value=${p.words.place} options=${PLACES} onChange=${(place) => words({ place })} />
        <${Select} sm label="How large the words are" value=${p.words.size} options=${SIZES} onChange=${(size) => words({ size })} />
        <input type="color" class="cr-color" aria-label="Color of the words" value=${p.words.color} onInput=${(e) => words({ color: e.target.value })} />` : null}</div>
  </div>`;
}

export function CuttingRoomModal({ v, plays, proxyFormat }) {
  const [parts, setParts] = useState(v.parts);
  const [sel, setSel] = useState(0);
  const [view, setView] = useState("all");
  const [err, setErr] = useState("");
  const [back, setBack] = useState([]);                  // the parts as they were, for Undo
  const now = useRef(v.parts), sent = useRef(v.parts), timer = useRef(0), seq = useRef(v.seq);
  const head = useRef(null), seekRef = useRef(null);
  const busy = v.busy || v.saving;

  // Python hears of a change when the hand is still for a moment; one step of Undo is one of those
  const flush = async () => {
    clearTimeout(timer.current); timer.current = 0;
    if (sent.current === now.current) return;
    const was = sent.current;
    sent.current = now.current;
    setBack((all) => [...all.slice(-49), was]);
    await call("video.room_change", now.current);
  };
  const edit = (next) => {
    setErr("");
    now.current = next; setParts(next);
    clearTimeout(timer.current);
    timer.current = setTimeout(flush, SEND);
  };
  const undo = async () => {
    await flush();
    setBack((all) => {
      if (!all.length) return all;
      const to = all[all.length - 1];
      now.current = sent.current = to; setParts(to);
      call("video.room_change", to);
      return all.slice(0, -1);
    });
  };
  useEffect(() => {
    if (v.seq === seq.current) return;
    if (seq.current) { const was = sent.current; setBack((all) => [...all, was]); }
    seq.current = v.seq;
    now.current = sent.current = v.parts;
    setParts(v.parts);
    setSel(v.pick || (v.parts[0] || {}).id || 0);
  }, [v.seq]);
  useEffect(() => () => clearTimeout(timer.current), []);

  const i = Math.max(0, parts.findIndex((p) => p.id === sel)), p = parts[i] || null;
  const src = p ? v.sources[p.source] || {} : {};
  const change = (more) => edit(now.current.map((x) => (x.id === p.id ? { ...x, ...more } : x)));
  const sums = lengths(parts, v.rate), seconds = sums.total / v.rate;
  const limit = v.fit.seconds || v.stock || 0;
  const pick = (id) => {
    setSel(id);
    const n = parts.findIndex((x) => x.id === id);
    if (view === "all" && seekRef.current && n >= 0) seekRef.current((starts(sums)[n] + sums.fades[n] + 0.5) / v.rate);
  };
  const add = async () => { await flush(); await call("video.room_add", p ? p.id : 0); };
  const find = async () => { await flush(); await call("video.room_find", p.id); };
  const close = async () => { await flush(); await call("video.room_close"); };
  const use = async () => {
    await flush();
    const got = await call("video.room_use");
    if (got !== true) setErr(got || "The clip could not be made.");
  };
  const copy = () => {
    const id = Math.max(...parts.map((x) => x.id)) + 1;
    edit([...parts.slice(0, i + 1), { ...p, id, words: { ...p.words } }, ...parts.slice(i + 1)]);
    setSel(id);
  };
  const drop = () => { setSel((parts[i + 1] || parts[i - 1] || {}).id || 0); edit(parts.filter((x) => x.id !== p.id)); };
  const error = err || v.error, full = parts.length >= MOST;
  return html`<${Modal} title=${`Cutting room: ${v.slot}`} icon="film" cls="cc-modal cr-modal" xwide sticky onClose=${close}
    footer=${html`<${Button} kind="ghost" icon="undo" title=${T.undo} disabled=${busy || (!back.length && parts === sent.current)} onClick=${undo}>Undo<//>
      <${Button} kind="ghost" title=${T.over} disabled=${busy || !parts.length} onClick=${() => { edit([]); setView("all"); }}>Start over<//>
      <span class="grow">${v.saving ? html`<div class="row"><span class="small muted nw">Making the clip…</span><${Progress} pct=${v.pct} /></div>` : null}</span>
      <${Button} title=${T.close} onClick=${close}>${v.saving ? "Cancel" : "Close"}<//>
      <${Button} kind="primary" title=${T.use} disabled=${v.busy || !parts.length} busy=${v.saving} onClick=${use}>Use in this slot<//>`}>
    <div class=${cx("vs-body", v.saving && "cc-busy")}>
      <div class=${cx("cr-top", !parts.length && "empty")}>
        ${parts.length ? html`<${Strip} v=${v} parts=${parts} sel=${p && p.id} pick=${pick} open=${(id) => { setSel(id); setView("part"); }} edit=${edit} limit=${limit}
          head=${head} seek=${(t) => seekRef.current && seekRef.current(t)} />` : null}
        <button type="button" class="cr-add" data-drop="" title=${T.add} disabled=${busy || full} onClick=${add}>
          ${v.busy ? html`<${Spinner} />` : html`<${Icon} name="plus" />`}<span>${parts.length ? "Add…" : "Add films, clips or pictures…"}</span>
          ${parts.length ? null : html`<span class="small muted">You can also drop them here.</span>`}</button>
      </div>
      <div class="row vs-line cr-full"><${Full} v=${v} seconds=${seconds} limit=${limit} /><span class="grow"></span>
        ${limit && parts.length ? html`<${Button} size="sm" title=${T.fill} disabled=${busy || Math.abs(seconds - limit) < 0.05}
          onClick=${() => edit(filled(parts, limit, v.rate, (x) => (x.kind === "picture" ? LONGEST : (v.sources[x.source] || {}).seconds || x.end)))}>Match the slot's length<//>` : null}</div>
      ${p ? html`<div class="row vs-line cr-one"><${Seg} value=${view} options=${VIEWS} onChange=${setView} />
          <b class="cr-which">${`Part ${i + 1} of ${parts.length}: ${src.name || ""}`}</b><span class="grow"></span>
          <${Button} size="sm" icon="left" label="Move earlier" title=${T.earlier} disabled=${busy || !i} onClick=${() => edit(moved(parts, i, i - 1))} />
          <${Button} size="sm" icon="right" label="Move later" title=${T.later} disabled=${busy || i === parts.length - 1} onClick=${() => edit(moved(parts, i, i + 1))} />
          <${Button} size="sm" icon="copy" title=${T.copy} disabled=${busy || full} onClick=${copy}>Repeat<//>
          <${Button} size="sm" icon="trash" title=${T.out} disabled=${busy} onClick=${drop}>Take out<//></div>
        ${src.missing ? html`<${Note} kind="warn" action=${html`<${Button} size="sm" title=${T.find} disabled=${busy} onClick=${find}>Find it…<//>`}>${`${src.name} is not where it was, or cannot be read.`}<//>`
          : view === "part" ? html`<${PartView} v=${v} p=${p} change=${change} flush=${flush} plays=${plays} proxyFormat=${proxyFormat} />` : null}
        ${view === "all" ? html`<${Player} v=${v} limit=${limit} total=${seconds} head=${head} seekRef=${seekRef} />` : null}
        <${PartBar} p=${p} i=${i} src=${src} change=${change} />` : null}
      ${error ? html`<${Note} kind="err">${error}<//>` : null}
    </div><//>`;
}

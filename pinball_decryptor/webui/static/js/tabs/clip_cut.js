// PAD-2344 Use part of a clip: keep a stretch of a clip, and the piece of its picture that has the slot's shape, as one
// slot's replacement. Python (webui/clip_cut.py) reads the clip and saves the part; this draws it. It is open while the
// video tab's "clip_cut" key (v) is set, so Python opens and closes it.

import { html, useEffect, useRef, useState, Button, Modal, Note, Progress, Seg, Spinner, call, cx, mediaUrl } from "../core/ui.js";
import { kOf, largest, moved, pulled, whole as wholeIn } from "../core/cropbox.js";
import { TimeBox, useKept } from "../core/kept.js";
import { madeLong, showTime, startAt } from "../core/songtime.js";

const T = {
  start: "Where the part starts in the clip, in minutes and seconds, such as 1:05.5.",
  length: "How much of the clip to keep, in minutes and seconds, such as 0:05.",
  fit: "Makes the part as long as the clip it replaces.",
  pick: "Opens another clip in this window.",
  use: "Saves the part and makes it the slot's replacement. Your own file is not changed.",
  big: "Makes the box as big as the picture allows.",
  // PAD-2468: the same window on a whole movie, of which it shows a minute at a time
  filmStart: "Where the part starts in the movie, in minutes and seconds, such as 72:05.5. Another place in the movie can be typed here.",
  filmUse: "Makes this part the proposal for the slot and keeps it.",
  earlier: "Goes half a minute back in the movie.",
  later: "Goes half a minute on in the movie.",
};
const JUMP = 30;                // seconds of the movie that Earlier and Later go
const SHORTEST = 0.1;           // core/clip_cut.py
const CELLS = 24;               // frames in a strip, core/clip_strip.py
const PREVIEW = 340;            // the slot's picture: CSS pixels at the most, either way
const SHAPES = [{ value: "box", label: "Crop to the slot" }, { value: "whole", label: "Whole picture" }];
const CORNERS = [["nw", "Top left corner"], ["ne", "Top right corner"], ["sw", "Bottom left corner"], ["se", "Bottom right corner"]];

const hours = (t) => `${Math.floor(t / 3600)}:${String(Math.floor(t / 60) % 60).padStart(2, "0")}:${String(Math.floor(t) % 60).padStart(2, "0")}`;
const pics = (clip, w, h, more = "") => `${mediaUrl(clip.path).replace("/media?", "/clip?")}&w=${w}&h=${h}&v=${encodeURIComponent(clip.ver)}${more}`;

// The frames through the clip, and the part of it that is kept.
function Strip({ clip, part, setPart, onGrab, head }) {
  const box = useRef(null);
  const [wide, setWide] = useState(0);
  useEffect(() => {
    const el = box.current, see = () => setWide(el.clientWidth);
    const ro = new ResizeObserver(see);
    ro.observe(el); see();
    return () => ro.disconnect();
  }, []);
  const { offs, band, handles } = useKept({ box, part, setPart, total: clip.seconds, by: 0.1, least: SHORTEST, onGrab });
  const high = 64, cell = Math.max(24, Math.round((high * clip.w) / clip.h));
  const n = wide ? Math.max(1, Math.min(CELLS, Math.round(wide / cell))) : 0;
  const url = pics(clip, Math.min(512, cell * 2), high * 2, `&strip=1&d=${clip.seconds}`);
  return html`<div class="vs-wave cc-strip" ref=${box}>
    <div class="cc-cells">${Array.from({ length: n }, (_x, i) => {
      const k = Math.round(((i + 0.5) / n) * (CELLS - 1));
      return html`<i key=${i} style=${`background-image:url("${url}");background-size:${CELLS * 100}% 100%;background-position:${(k / (CELLS - 1)) * 100}% 0`}></i>`;
    })}</div>
    ${offs}<i class="cc-head" ref=${head}></i>${band}${handles}
  </div>`;
}

// The box over the picture: dragged to move it, a corner dragged to size it.
export function CropBox({ box, setBox, k }) {
  const el = useRef(null);
  const cur = useRef(box); cur.current = box;
  const drag = (corner) => (e) => {
    if (e.button) return;
    e.preventDefault(); e.stopPropagation();
    const h = e.currentTarget, r = el.current.parentElement.getBoundingClientRect(), from = cur.current, x = e.clientX, y = e.clientY;
    h.focus(); h.setPointerCapture(e.pointerId);
    const go = (ev) => {
      const dx = (ev.clientX - x) / r.width, dy = (ev.clientY - y) / r.height;
      setBox(corner ? pulled(from, corner, dx, dy, k) : moved(from, dx, dy));
    };
    const end = () => { h.removeEventListener("pointermove", go); h.removeEventListener("pointerup", end); h.removeEventListener("pointercancel", end); };
    h.addEventListener("pointermove", go); h.addEventListener("pointerup", end); h.addEventListener("pointercancel", end);
  };
  const key = (corner) => (e) => {
    const d = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] }[e.key];
    if (!d) return;
    e.preventDefault(); e.stopPropagation();
    const by = e.shiftKey ? 0.05 : 0.005;
    setBox(corner ? pulled(cur.current, corner, d[0] * by, d[1] * by, k) : moved(cur.current, d[0] * by, d[1] * by));
  };
  const [x, y, w, h] = box.map((v) => v * 100);
  return html`<div class="cc-box" ref=${el} style=${`left:${x}%;top:${y}%;width:${w}%;height:${h}%`} tabindex="0" role="group"
    aria-label="The part of the picture to keep. The arrow keys move it." onPointerDown=${drag("")} onKeyDown=${key("")}>
    ${CORNERS.map(([c, label]) => html`<i key=${c} class=${`cc-corner ${c}`} tabindex="0" role="button" aria-label=${label}
      onPointerDown=${drag(c)} onKeyDown=${key(c)}></i>`)}</div>`;
}

// what the build does with a part *kept* seconds long
export function lengthNote(fit, kept) {
  const to = fit.seconds, off = kept - to;
  if (fit.how === "full" || !to || Math.abs(off) < 0.05) return "";
  if (fit.how === "stretch") {
    return off > 0 ? `The build plays it faster so that it lasts ${showTime(to)}.` : `The build plays it slower so that it lasts ${showTime(to)}.`;
  }
  if (off > 0) return `The build cuts it to ${showTime(to)}.`;
  return fit.how === "loop" ? `The build repeats it until ${showTime(to)}.` : `The build holds its last picture until ${showTime(to)}.`;
}

// *high*: the picture's height at the most, in hundredths of the window's; the cutting room (PAD-2667) has its own
// *onScene* (another place of a film) and *onProxy* (a copy to look at). *slotView*: drawn in place of the slot's picture
// (PAD-2781, an animation in dots)
export function Cutter({ clip, v, cut, setCut, plays, proxyFormat, high = 46, onScene = (t, box, all) => call("video.draft_scene", t, box, all),
  onProxy = (id, fmt) => call("video.clipcut_proxy", id, fmt), slotView = null }) {
  const { part, box, whole } = cut;
  const video = useRef(null), canvas = useRef(null), head = useRef(null);
  const now = useRef({}); now.current = { part, box, whole, fit: v.fit };
  const [playing, setPlaying] = useState(false);
  const [failed, setFailed] = useState(false);
  const [seen, setSeen] = useState(false);              // the video has a picture to show
  const want = useRef(null), hold = useRef(0), on = useRef(false); on.current = playing;
  const direct = !failed && plays(clip.facts);
  const src = clip.proxy || (direct ? clip.path : null);
  const k = kOf(clip.w, clip.h, v.sw, v.sh);
  useEffect(() => {
    if (!src && !clip.proxy_busy && !clip.proxy_err) onProxy(clip.id, proxyFormat());
  }, [src, clip.id]);

  // one seek at a time; the last place asked for wins
  const seek = (t) => {
    const el = video.current;
    if (!el) return;
    if (el.seeking || el.readyState < 1) { want.current = t; return; }
    want.current = null;
    el.currentTime = t;
  };
  const settle = () => { if (want.current != null) seek(want.current); };
  const stop = () => { hold.current = 0; setPlaying(false); if (video.current) video.current.pause(); };
  const run = () => { const el = video.current; const p = el && el.play(); if (p) p.catch(() => {}); };
  const play = () => {
    const el = video.current, p = now.current.part;
    if (!el) return;
    hold.current = 0;
    if (el.currentTime < p.start || el.currentTime >= p.end - 0.05) el.currentTime = p.start;
    setPlaying(true); run();
  };
  const grab = () => stop();
  const setPart = (p, which) => {
    setCut({ part: p });
    seek(which === "end" ? Math.max(p.start, p.end - 0.05) : p.start);
  };

  useEffect(() => {
    let job = 0;
    const tick = () => {
      job = requestAnimationFrame(tick);
      const el = video.current, c = canvas.current, { part: p, box: b, whole: all, fit } = now.current;
      if (!el || el.readyState < 2) return;
      if (on.current) {
        const kept = p.end - p.start, to = fit.how === "full" ? 0 : fit.seconds;
        el.playbackRate = fit.how === "stretch" && to ? Math.max(0.1, Math.min(8, kept / to)) : 1;
        const end = to && fit.how !== "stretch" && kept > to ? p.start + to : p.end;
        if (hold.current) {                             // on its last picture, as the build leaves it
          if (performance.now() >= hold.current) { hold.current = 0; el.currentTime = p.start; run(); }
        } else if (!el.seeking && (el.currentTime >= end || el.ended)) {
          if (fit.how === "hold" && to > kept + 0.05) { el.pause(); hold.current = performance.now() + (to - kept) * 1000; }
          else { el.currentTime = p.start; run(); }
        }
      }
      if (head.current) head.current.style.left = `${Math.min(1, el.currentTime / clip.seconds) * 100}%`;
      if (!c) return;
      const g = c.getContext("2d"), vw = el.videoWidth, vh = el.videoHeight;
      if (!vw) return;
      if (all) {
        g.fillStyle = "#000"; g.fillRect(0, 0, c.width, c.height);
        g.drawImage(el, ...wholeIn(clip.w, clip.h, c.width, c.height));
      } else g.drawImage(el, b[0] * vw, b[1] * vh, b[2] * vw, b[3] * vh, 0, 0, c.width, c.height);
    };
    job = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(job);
  }, [clip.id]);

  const kept = part.end - part.start, fit = v.fit || {};
  const sw = v.sw || clip.w, sh = v.sh || clip.h, most = Math.round(PREVIEW * high / 46), s = Math.min(most / sw, most / sh);
  const cw = Math.round(sw * s), ch = Math.round(sh * s), dpr = window.devicePixelRatio || 1;
  const note = lengthNote(fit, kept);
  const film = v.film || 0, at = clip.at || 0;
  const scene = (t) => { stop(); onScene(t, whole ? null : box, whole); };
  const goTo = (t) => {
    if (film && (t < at || t > at + clip.seconds - Math.min(kept, v.stock || kept))) { scene(t); return; }
    stop(); setPart(startAt(part, t - at, clip.seconds, SHORTEST), "start");
  };
  return html`<div class="vs-body cc-body">
    <div class="cc-top">
      <div class="cc-left">
        <div class="cc-pic" style=${`aspect-ratio:${clip.w}/${clip.h};width:min(100%, calc(${high}vh * ${clip.w / clip.h}))`}>
          ${seen ? null : html`<img src=${pics(clip, 512, 512)} alt="" />`}
          ${src ? html`<video ref=${video} src=${mediaUrl(src)} preload="auto" playsinline
            onLoadedMetadata=${() => { if (want.current == null) want.current = part.start; settle(); }} onSeeked=${settle}
            onLoadedData=${() => setSeen(true)}
            onError=${() => { if (!clip.proxy) setFailed(true); }}></video>` : null}
          ${whole ? null : html`<div class="cc-clip"><${CropBox} box=${box} k=${k} setBox=${(b) => setCut({ box: b })} /></div>`}
          ${src || clip.proxy_err ? null : html`<div class="cc-wait"><${Spinner} /><span>Preparing a preview copy…</span></div>`}
        </div>
      </div>
      <div class="cc-right">
        ${slotView || html`<div class="cc-label">In the slot${v.sw ? html` <span class="mono muted">${`${v.sw} × ${v.sh}`}</span>` : null}</div>
        <canvas ref=${canvas} class="cc-slot" width=${Math.round(cw * dpr)} height=${Math.round(ch * dpr)} style=${`width:${cw}px;height:${ch}px`}></canvas>
        <${Button} icon=${playing ? "stop" : "play"} disabled=${!src} onClick=${() => (playing ? stop() : play())}>${playing ? "Stop" : "Play the part"}<//>`}
        <${Seg} value=${whole ? "whole" : "box"} options=${SHAPES} onChange=${(x) => setCut({ whole: x === "whole" })} />
        ${whole ? html`<div class="small muted">Nothing is cut off. A picture of another shape gets black bars.</div>` : html`<div class="small muted">Drag the box to move it, or a corner to change its size.</div>`}
        <${Button} size="sm" title=${T.big} disabled=${whole} onClick=${() => setCut({ box: largest(k) })}>Biggest box<//>
      </div>
    </div>
    <${Strip} clip=${clip} part=${part} setPart=${setPart} onGrab=${grab} head=${head} />
    <div class="row vs-line">
      ${film ? html`<${Button} size="sm" icon="left" title=${T.earlier} disabled=${at <= 0} onClick=${() => scene(at + part.start - JUMP)}>Earlier<//>` : null}
      <${TimeBox} id="cc-start" label="Starts at" title=${film ? T.filmStart : T.start} value=${at + part.start} onSet=${goTo} />
      ${film ? html`<${Button} size="sm" iconRight="right" title=${T.later} disabled=${at + clip.seconds >= film - 0.1} onClick=${() => scene(at + part.start + JUMP)}>Later<//>` : null}
      <${TimeBox} id="cc-length" label="Length" title=${T.length} value=${kept}
        onSet=${(t) => { stop(); setPart(madeLong(part, t, clip.seconds, SHORTEST), "start"); }} />
      <span class="grow"></span>
      ${v.stock ? html`<${Button} title=${T.fit} disabled=${clip.seconds <= v.stock || Math.abs(kept - v.stock) < 0.005}
        onClick=${() => { stop(); setPart(madeLong(part, v.stock, clip.seconds, SHORTEST), "start"); }}>As long as the original<//>` : null}
    </div>
    <div class="small muted">${v.stock ? html`<span>${`The original is ${showTime(v.stock)} long.`}</span> ` : null}
      ${note ? html`<span class="vs-warn">${note}</span> ` : null}
      <span>Drag the ends to change the length, ${film ? "or drag the part between them to move it along." : "or drag the part between them to move it along the clip."}</span></div>
    ${clip.proxy_err ? html`<${Note} kind="err">${clip.proxy_err}<//>` : null}
  </div>`;
}

// The slot's picture as it was when "Use in this slot" was pressed, and where: once Python has kept the clip, that flies to
// the slot's row (PAD-2727). The window is gone by then.
let kept = null;
function keepPicture(rel) {
  const from = document.querySelector(".cc-modal .cc-slot");
  kept = null;
  if (!from || !from.width || !from.height) return;
  const copy = document.createElement("canvas");
  copy.width = from.width; copy.height = from.height;
  copy.getContext("2d").drawImage(from, 0, 0);
  kept = { rel, rect: from.getBoundingClientRect(), copy };
}
export function takeKept(rel) {
  const k = kept;
  kept = null;
  return k && k.rel === rel ? k : null;
}

export function ClipCutModal({ v, plays, proxyFormat }) {
  const [cuts, setCuts] = useState({});
  const [err, setErr] = useState("");
  const clip = v.clip, busy = !!v.busy, saving = !!v.saving;
  const cut = clip ? { part: { start: clip.start, end: clip.end }, box: clip.box, whole: clip.whole, ...cuts[clip.id] } : null;
  const setCut = (more) => { setErr(""); setCuts((all) => ({ ...all, [clip.id]: { ...all[clip.id], ...more } })); };
  const close = () => call("video.clipcut_close");
  useEffect(() => { setErr(""); }, [clip && clip.id]);
  const use = async () => {
    if (!v.film) keepPicture(v.rel);
    const got = await call("video.clipcut_use", cut.part.start, cut.part.end, cut.whole ? null : cut.box);
    if (got !== true) setErr(got || "The part could not be saved.");
  };
  const error = err || v.error, film = v.film;
  return html`<${Modal} title=${film ? `Use part of the movie: ${v.slot}` : `Use part of a clip: ${v.slot}`} icon="video" cls="cc-modal" xwide sticky onClose=${close}
    footer=${html`${film ? null : html`<${Button} kind="ghost" icon="file" title=${T.pick} disabled=${busy || saving} onClick=${() => call("video.clipcut_pick")}>Choose another clip…<//>`}
      <span class="grow">${saving ? html`<div class="row"><span class="small muted nw">Saving the part…</span><${Progress} pct=${v.pct} /></div>` : null}</span>
      <${Button} onClick=${close}>Cancel<//>
      <${Button} kind="primary" title=${film ? T.filmUse : T.use} disabled=${!cut || busy} busy=${saving} onClick=${use}>${film ? "Use this part" : "Use in this slot"}<//>`}>
    <div class="row cut-song cc-name"><b>${v.name || ""}</b>${clip && !busy ? html`${film ? null : html`<span class="mono muted nw">${`${clip.w} × ${clip.h}`}</span>`}
      <span class="mono muted nw">${film ? hours(film) : showTime(clip.seconds)}</span>` : null}</div>
    ${v.note ? html`<${Note} kind="warn">${v.note}<//>` : null}
    ${busy ? html`<div class="row vs-line"><${Spinner} /><span>${film ? "Reading the movie…" : "Reading the clip…"}</span></div>`
      : clip ? html`<div class=${cx(saving && "cc-busy")}><${Cutter} key=${clip.id} clip=${clip} v=${v} cut=${cut} setCut=${setCut}
          plays=${plays} proxyFormat=${proxyFormat} /></div>` : null}
    ${error ? html`<${Note} kind="err">${error}<//>` : null}<//>`;
}

// PAD-2551 Bring a picture to life: a picture becomes a moving clip for one slot. Python (webui/still_clip.py) reads the
// picture and makes the clip; this shows the move as it will be. It is open while the video tab's "still_clip" key (v)
// is set, so Python opens and closes it.

import { html, useEffect, useRef, useState, Button, Check, Modal, Note, Progress, Seg, Spinner, call, cx, mediaUrl } from "../core/ui.js";
import { kOf, largest, whole as wholeIn } from "../core/cropbox.js";
import { showTime } from "../core/songtime.js";
import { clamp, inBox, roomFor, views, withMove } from "../core/stillmove.js";
import { CropBox } from "./clip_cut.js";

export const STILL_TIP = "Makes a moving clip from one picture: a slow zoom, a pan, or a drift with depth.";
export const STILL_AGAIN_TIP = "Opens the picture this clip was made from, to pick another move.";
const T = {
  pick: "Opens another picture in this window.",
  use: "Makes the clip and puts it in the slot. Your own picture is not changed.",
  big: "Makes the box as big as the picture allows.",
  back: "The move goes back to where it began, so the clip repeats without a jump. On by default.",
  sound: "The new clip plays the sound of the clip it replaces. On by default.",
};
const PREVIEW = 340;            // the slot's picture: CSS pixels at the most, either way
const MOVES = [["zoom_in", "Zoom in"], ["zoom_out", "Zoom out"], ["pan", "Pan"], ["depth", "Depth"], ["still", "Still"]];
const ABOUT = {
  zoom_in: "Moves slowly closer to the dot. Drag the dot to what matters.",
  zoom_out: "Starts close to the dot and moves slowly away. Drag the dot to what matters.",
  pan: "Slides over the picture.",
  depth: "The subject moves more than what is behind it, as if the picture had depth.",
  still: "The picture does not move.",
};
const WAY = { left: "Left", right: "Right", up: "Up", down: "Down", in: "Closer" };
const AMOUNT = { gentle: "Gentle", medium: "Medium", strong: "Strong", all: "All the way" };
const SHAPES = [{ value: "box", label: "Crop to the slot" }, { value: "whole", label: "Whole picture" }];
const options = (names, words) => names.map((value) => ({ value, label: words[value] }));

// The dot a zoom goes to or comes from.
function Focus({ at, setAt }) {
  const cur = useRef(at); cur.current = at;
  const down = (e) => {
    if (e.button) return;
    e.preventDefault(); e.stopPropagation();
    const h = e.currentTarget, r = h.parentElement.getBoundingClientRect();
    h.focus(); h.setPointerCapture(e.pointerId);
    const go = (ev) => setAt([(ev.clientX - r.left) / r.width, (ev.clientY - r.top) / r.height]);
    const end = () => { h.removeEventListener("pointermove", go); h.removeEventListener("pointerup", end); h.removeEventListener("pointercancel", end); };
    h.addEventListener("pointermove", go); h.addEventListener("pointerup", end); h.addEventListener("pointercancel", end);
  };
  const key = (e) => {
    const d = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] }[e.key];
    if (!d) return;
    e.preventDefault(); e.stopPropagation();
    const by = e.shiftKey ? 0.05 : 0.005;
    setAt([cur.current[0] + d[0] * by, cur.current[1] + d[1] * by]);
  };
  return html`<i class="sc-focus" style=${`left:${at[0] * 100}%;top:${at[1] * 100}%`} tabindex="0" role="button"
    aria-label="What the zoom goes to. The arrow keys move it." onPointerDown=${down} onKeyDown=${key}></i>`;
}

function usePicture(path) {
  const [got, setGot] = useState(null);
  useEffect(() => {
    let on = true;
    setGot(null);
    if (path) {
      const im = new Image();
      im.onload = () => { if (on) setGot(im); };
      im.src = mediaUrl(path);
    }
    return () => { on = false; };
  }, [path]);
  return got;
}

function Mover({ v, spec, setSpec, sound, setSound }) {
  const pic = v.pic, depth = v.depth || {}, { box, move } = spec;
  const canvas = useRef(null), seen = useRef(null);
  const flat = usePicture(pic.path), behind = usePicture(depth.pics && depth.pics[0]), subject = usePicture(depth.pics && depth.pics[1]);
  const deep = move === "depth", ready = !deep || !!(behind && subject);
  const now = useRef({}); now.current = { spec, layers: deep && ready ? [behind, subject] : flat ? [flat] : [], ready };
  const k = kOf(pic.w, pic.h, v.sw, v.sh);
  useEffect(() => { if (deep && !depth.state) call("video.still_depth"); }, [deep, depth.state]);
  useEffect(() => {
    let job = 0;
    const began = performance.now(), long = Math.max(0.1, v.seconds) * 1000;
    const tick = () => {
      job = requestAnimationFrame(tick);
      const c = canvas.current, { spec: s, layers, ready: ok } = now.current;
      if (!c || !layers.length) return;
      const g = c.getContext("2d"), t = ((performance.now() - began) % long) / long;
      const at = ok ? views(s, t) : [s.box];
      g.imageSmoothingQuality = "high";
      if (v.clear) g.clearRect(0, 0, c.width, c.height);
      else { g.fillStyle = "#000"; g.fillRect(0, 0, c.width, c.height); }
      if (s.whole) g.drawImage(layers[0], ...wholeIn(pic.w, pic.h, c.width, c.height));
      else layers.forEach((im, i) => {
        const [x, y, w, h] = at[i], iw = im.naturalWidth, ih = im.naturalHeight;
        g.drawImage(im, x * iw, y * ih, w * iw, h * ih, 0, 0, c.width, c.height);
      });
      if (seen.current) {
        const [x, y, w, h] = at[at.length - 1].map((n) => `${n * 100}%`);
        Object.assign(seen.current.style, { left: x, top: y, width: w, height: h });
      }
    };
    job = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(job);
  }, [pic.id]);

  const sw = v.sw || pic.w, sh = v.sh || pic.h, s = Math.min(PREVIEW / sw, PREVIEW / sh);
  const cw = Math.round(sw * s), ch = Math.round(sh * s), dpr = window.devicePixelRatio || 1;
  const set = (more) => setSpec({ ...spec, ...more });
  const dot = move === "zoom_in" || move === "zoom_out" || (deep && spec.way === "in");
  const ways = move === "pan" ? ["left", "right", "up", "down"] : deep ? ["in", "left", "right"] : null;
  const amounts = ["gentle", "medium", "strong"].concat(move === "pan" && (roomFor(box, spec.way) || spec.amount === "all") ? ["all"] : []);
  return html`<div class="cc-top">
    <div class="cc-left">
      <div class="cc-pic" style=${`aspect-ratio:${pic.w}/${pic.h};width:min(100%, calc(56vh * ${pic.w / pic.h}))`}>
        <img src=${mediaUrl(pic.path)} alt="" />
        ${spec.whole ? null : html`<div class="cc-clip"><${CropBox} box=${box} k=${k} setBox=${(b) => set({ box: b })} />
          ${move === "still" ? null : html`<i class="sc-seen" ref=${seen}></i>`}
          ${dot ? html`<${Focus} at=${inBox(spec.focus, box)} setAt=${(p) => set({ focus: inBox(p.map((n) => clamp(n, 0, 1)), box) })} />` : null}</div>`}
      </div>
    </div>
    <div class="cc-right">
      <div class="cc-label">In the slot${v.sw ? html` <span class="mono muted">${`${v.sw} × ${v.sh}`}</span>` : null} <span class="mono muted">· ${showTime(v.seconds)}</span></div>
      <canvas ref=${canvas} class=${cx("cc-slot", v.clear && "sc-clear")} width=${Math.round(cw * dpr)} height=${Math.round(ch * dpr)} style=${`width:${cw}px;height:${ch}px`}></canvas>
      <${Seg} value=${move} options=${MOVES.map(([value, label]) => ({ value, label }))} onChange=${(m) => setSpec(withMove(spec, m))} />
      <div class="small muted">${ABOUT[move]}</div>
      ${deep && depth.state === "ask" ? html`<div class="sc-depth"><span>${`PAD needs a one-time download of ${depth.mb} MB to find the subject. It then works on this PC.`}</span>
        <${Button} icon="download" onClick=${() => call("video.still_depth", true)}>Download<//></div>` : null}
      ${deep && depth.state === "work" ? html`<div class="sc-depth"><div class="row">${depth.busy ? html`<${Spinner} />` : null}<span>${depth.text}</span></div>
        ${depth.busy ? null : html`<${Progress} pct=${depth.pct} />`}</div>` : null}
      ${deep && depth.state === "error" ? html`<${Note} kind="err">${depth.error}<//>
        ${depth.retry ? html`<${Button} size="sm" onClick=${() => call("video.still_depth")}>Try again<//>` : null}` : null}
      ${ways ? html`<${Seg} value=${spec.way} options=${options(ways, WAY)} onChange=${(way) => set({ way })} />` : null}
      ${move === "still" ? html`<${Seg} value=${spec.whole ? "whole" : "box"} options=${SHAPES} onChange=${(x) => set({ whole: x === "whole" })} />
        ${spec.whole ? html`<div class="small muted">${v.clear ? "Nothing is cut off. A picture of another shape gets see-through bars." : "Nothing is cut off. A picture of another shape gets black bars."}</div>` : null}`
        : html`<${Seg} value=${spec.amount} options=${options(amounts, AMOUNT)} onChange=${(amount) => set({ amount })} />
          <${Check} checked=${spec.back} onChange=${(back) => set({ back })} label="There and back" title=${T.back} />`}
      ${v.has_sound ? html`<${Check} checked=${sound} onChange=${setSound} label="Keep the original's sound" title=${T.sound} />` : null}
      ${spec.whole ? null : html`<div class="small muted">Drag the box on the picture to choose what is seen, or a corner to size it.</div>
        <${Button} size="sm" title=${T.big} onClick=${() => set({ box: largest(k) })}>Biggest box<//>`}
    </div>
  </div>`;
}

export function StillClipModal({ v }) {
  const [specs, setSpecs] = useState({});
  const [sounds, setSounds] = useState({});
  const [err, setErr] = useState("");
  const pic = v.pic, busy = !!v.busy, saving = !!v.saving;
  const spec = pic ? specs[pic.id] || v.spec : null;
  const sound = pic && pic.id in sounds ? sounds[pic.id] : v.sound;
  const setSpec = (s) => { setErr(""); setSpecs((all) => ({ ...all, [pic.id]: s })); };
  const close = () => call("video.still_close");
  useEffect(() => { setErr(""); }, [pic && pic.id]);
  const use = async () => {
    const got = await call("video.still_use", spec, sound);
    if (got !== true) setErr(got || "The clip could not be made.");
  };
  const waits = spec && spec.move === "depth" && (v.depth || {}).state !== "ready";
  const error = err || v.error;
  return html`<${Modal} title=${`Bring a picture to life: ${v.slot}`} icon="image" cls="cc-modal" xwide sticky onClose=${close}
    footer=${html`<${Button} kind="ghost" icon="file" title=${T.pick} disabled=${busy || saving} onClick=${() => call("video.still_pick")}>Choose another picture…<//>
      <span class="grow">${saving ? html`<div class="row"><span class="small muted nw">Making the clip…</span><${Progress} pct=${v.pct} /></div>` : null}</span>
      <${Button} onClick=${close}>Cancel<//>
      <${Button} kind="primary" title=${T.use} disabled=${!spec || busy || waits} busy=${saving} onClick=${use}>Use in this slot<//>`}>
    <div class="row cut-song cc-name"><b>${v.name || ""}</b>${pic ? html`<span class="mono muted nw">${`${pic.w} × ${pic.h}`}</span>` : null}</div>
    ${busy ? html`<div class="row vs-line"><${Spinner} /><span>Reading the picture…</span></div>`
      : pic && spec ? html`<div class=${cx(saving && "cc-busy")}><${Mover} key=${pic.id} v=${v} spec=${spec} setSpec=${setSpec} sound=${sound}
          setSound=${(on) => setSounds((all) => ({ ...all, [pic.id]: on }))} /></div>` : null}
    ${error ? html`<${Note} kind="err">${error}<//>` : null}<//>`;
}

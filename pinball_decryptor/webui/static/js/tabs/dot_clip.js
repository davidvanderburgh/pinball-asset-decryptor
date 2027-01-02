// PAD-2781 Use a clip: a stretch of any clip as the pictures of one dot-matrix animation. Python (webui/dot_clip.py)
// makes the pictures; this sets what they are made from and plays them in dots. It is open while the images tab's
// "dot_clip" key (v) is set, so Python opens and closes it.

import { html, useEffect, useRef, useState, Button, Check, Field, Modal, Note, Seg, Spinner, call, cx } from "../core/ui.js";
import { loadCss } from "../core/loadcss.js";
import { enginePlays, proxyFormat } from "../core/playable.js";
import { showTime } from "../core/songtime.js";
import { Cutter } from "./clip_cut.js";

if (typeof document !== "undefined") { loadCss("/static/css/tabs/video.css"); loadCss("/static/css/tabs/dot_clip.css"); }

export const DOT_CLIP_TIP = "Makes this animation's pictures from a video or GIF of yours. You see the result in dots before it is used.";
const T = {
  pick: "Opens another clip in this window.",
  use: "Makes these pictures the animation's replacements. One Undo takes them all back. Your own file is not changed.",
  range: "Which pictures of the animation the clip replaces. The others stay the game's own.",
  pace: "How fast the game shows this animation. It decides how much of the clip fits. It does not change the game.",
  dither: "Mixes dots of two shades to show the shades in between. On by default. Turn it off for cartoons and lettering.",
  stretch: "Makes the darkest parts black and the brightest parts full bright. Helps with dark films.",
};
const VIEWS = [{ value: "new", label: "Your clip" }, { value: "stock", label: "The game's own" }];
const WIDE = 512;               // the display: CSS pixels at the most

// base64 to one byte a dot
export function unpack(text, dots) {
  const raw = atob(text), per = Math.ceil(dots / 2), count = Math.floor(raw.length / per);
  return Array.from({ length: count }, (_x, n) => {
    const out = new Uint8Array(dots);
    for (let i = 0; i < dots; i += 1) out[i] = (raw.charCodeAt(n * per + (i >> 1)) >> (i % 2 ? 4 : 0)) & 15;
    return out;
  });
}

// what the card does with the pictures, as [kind, sentence]
export function roomNote(made, shades) {
  const { room, count, levels, dithered, smooth } = made;
  if (!room) return ["warn", "PAD can't check the space because the card file this project came from is not there. Pictures that don't fit get fewer shades when you build."];
  const off = count - room.exact;
  if (off > 0) return ["warn", `${off} of ${count} pictures don't fit this animation's space on the card, even with few shades. They may stay the game's own. Try a calmer part of the clip, or a bigger box.`];
  if (levels < shades || smooth) return ["info", `This animation has little space on the card, so the clip is drawn in ${levels} shades. A plain or still clip keeps more of them.`];
  return ["ok", dithered ? `All ${count} pictures fit, in ${levels} shades.` : `All ${count} pictures fit, in ${levels} shades without dither.`];
}

// pictures of w x h dots, played or stepped through
function Dots({ pics, w, h, shades, pace, from, label }) {
  const canvas = useRef(null), at = useRef(0), t0 = useRef(0);
  const [on, setOn] = useState(true);
  const [step, setStep] = useState(0);
  const k = Math.max(1, Math.floor((WIDE * 2) / w)), css = Math.min(WIDE, Math.round((w * k) / 2));
  const n = pics ? pics.length : 0;
  useEffect(() => { at.current = Math.min(at.current, Math.max(0, n - 1)); t0.current = performance.now() - (at.current * 1000) / pace; }, [pics, pace, on]);
  useEffect(() => {
    const c = canvas.current;
    if (!c || !n) return undefined;
    const g = c.getContext("2d"), small = document.createElement("canvas"), mask = document.createElement("canvas");
    small.width = w; small.height = h; mask.width = mask.height = k;
    const sg = small.getContext("2d"), img = sg.createImageData(w, h), mg = mask.getContext("2d");
    mg.fillStyle = "#0b0703"; mg.fillRect(0, 0, k, k);
    mg.globalCompositeOperation = "destination-out";
    mg.beginPath(); mg.arc(k / 2, k / 2, k * 0.44, 0, 7); mg.fill();
    const holes = g.createPattern(mask, "repeat"), dark = [44, 30, 13], lit = [255, 171, 61];
    let job = 0, last = -1;
    const draw = (i) => {
      const p = pics[i];
      for (let d = 0; d < w * h; d += 1) {
        const s = p[d] / (shades - 1);
        for (let q = 0; q < 3; q += 1) img.data[d * 4 + q] = dark[q] + (lit[q] - dark[q]) * s;
        img.data[d * 4 + 3] = 255;
      }
      sg.putImageData(img, 0, 0);
      g.imageSmoothingEnabled = false;
      g.drawImage(small, 0, 0, c.width, c.height);
      if (k > 2) { g.fillStyle = holes; g.fillRect(0, 0, c.width, c.height); }
    };
    const tick = () => {
      job = requestAnimationFrame(tick);
      if (on) at.current = Math.floor(((performance.now() - t0.current) * pace) / 1000) % n;
      if (at.current !== last) { last = at.current; draw(last); setStep(last); }
    };
    tick();
    return () => cancelAnimationFrame(job);
  }, [pics, on, pace, w, h, k]);
  const to = (i) => { at.current = i; setOn(false); setStep(i); };
  return html`<div class="dc-dots">
    <canvas ref=${canvas} class="dc-canvas" width=${w * k} height=${h * k} role="img" aria-label=${label} style=${`width:${css}px;aspect-ratio:${w}/${h}`}></canvas>
    <div class="row dc-step">
      <${Button} size="sm" icon=${on ? "stop" : "play"} disabled=${!n} onClick=${() => setOn(!on)}>${on ? "Stop" : "Play"}<//>
      <input type="range" min="0" max=${Math.max(0, n - 1)} value=${step} disabled=${!n} aria-label="Picture" onInput=${(e) => to(Number(e.target.value))} />
      <span class="mono small muted nw dc-num">${n ? from + step : "–"}</span>
    </div>
  </div>`;
}

const num = (x, lo, hi) => { const v = parseFloat(x); return v >= lo && v <= hi ? v : null; };

export function DotClipModal({ v }) {
  const [cuts, setCuts] = useState({});
  const [set, setSet] = useState({ first: v.first, last: v.last, pace: v.pace, how: "keep", dither: true, stretch: false });
  const [view, setView] = useState("new");
  const [pics, setPics] = useState({});           // {n, new} and {stock}
  const [err, setErr] = useState("");
  const clip = v.clip, busy = !!v.busy, saving = !!v.saving, made = v.made, dots = v.sw * v.sh;
  const cut = clip ? { part: { start: clip.start, end: clip.end }, box: clip.box, whole: clip.whole, ...cuts[clip.id] } : null;
  const setCut = (more) => { setErr(""); setCuts((all) => ({ ...all, [clip.id]: { ...all[clip.id], ...more } })); };
  const change = (more) => { setErr(""); setSet((was) => ({ ...was, ...more })); };
  const count = set.last - set.first + 1, stock = count / set.pace;
  const opts = cut ? { start: cut.part.start, end: cut.part.end, box: cut.whole ? null : cut.box, ...set } : null;
  const asked = opts && JSON.stringify([clip.id, opts]);
  useEffect(() => {
    if (!asked || saving) return undefined;
    const job = setTimeout(() => call("images.dotclip_preview", opts), 200);
    return () => clearTimeout(job);
  }, [asked]);
  useEffect(() => {
    if (!made) return;
    call("images.dotclip_frames", made.n).then((b) => { if (b) setPics((was) => ({ ...was, n: made.n, new: unpack(b, dots) })); });
  }, [made && made.n]);
  useEffect(() => {
    if (view === "stock" && !pics.stock) call("images.dotclip_stock", 1, v.count).then((b) => b && setPics((was) => ({ ...was, stock: unpack(b, dots) })));
  }, [view]);
  const use = async () => {
    const got = await call("images.dotclip_use", opts);
    if (got !== true) setErr(got || "The pictures could not be made.");
  };
  const error = err || v.error, kept = cut ? cut.part.end - cut.part.start : 0, off = kept - stock;
  const longer = off > 0.05, shorter = off < -0.05, note = made && roomNote(made, v.shades), own = view === "stock";
  const hows = longer ? [{ value: "keep", label: "Cut off the rest" }, { value: "fit", label: "Speed it up" }]
    : [{ value: "keep", label: "Hold the last picture" }, { value: "fit", label: "Slow it down" }];
  const slotView = html`<div class="row dc-head"><span class="cc-label">On the display</span> <span class="mono muted nw">${`${v.sw} × ${v.sh}`}</span>
      <span class="grow"></span>${v.working ? html`<${Spinner} />` : null}
      <${Seg} value=${view} options=${VIEWS} onChange=${setView} /></div>
    <${Dots} pics=${own ? pics.stock : pics.new} w=${v.sw} h=${v.sh} shades=${v.shades} pace=${set.pace} from=${own || !made ? 1 : made.first}
      label=${own ? "The game's own animation in dots, playing" : "Your clip in dots, playing"} />
    <div class=${cx("dc-room", v.working && "dc-old")}>${note ? html`<div class=${cx("small", note[0] === "warn" ? "vs-warn" : "muted")}>${note[1]}</div>` : null}</div>`;
  const number = (k, label, lo, hi, title, width = 74) => html`<label class="row dc-set"><span>${label}</span>
    <${Field} sm type="number" width=${`${width}px`} min=${lo} max=${hi} step=${k === "pace" ? "any" : 1} value=${String(set[k])} title=${title}
      onChange=${(x) => { const got = num(x, lo, hi); if (got !== null) change({ [k]: k === "pace" ? got : Math.round(got) }); }} /></label>`;
  return html`<${Modal} title=${`Use a clip: ${v.name}`} icon="video" cls="cc-modal dc-modal" xwide sticky onClose=${() => call("images.dotclip_close")}
    footer=${html`<${Button} kind="ghost" icon="file" title=${T.pick} disabled=${busy || saving} onClick=${() => call("images.dotclip_pick")}>Choose another clip…<//>
      <span class="grow"></span>
      <${Button} onClick=${() => call("images.dotclip_close")}>Cancel<//>
      <${Button} kind="primary" title=${T.use} disabled=${!cut || busy} busy=${saving} onClick=${use}>Use these pictures<//>`}>
    <div class="row cut-song cc-name"><b>${v.file || ""}</b>${clip && !busy ? html`<span class="mono muted nw">${`${clip.w} × ${clip.h}`}</span>
      <span class="mono muted nw">${showTime(clip.seconds)}</span>` : null}</div>
    ${v.many ? html`<${Note} kind="info">${`These ${v.count} pictures are most likely several animations in a row. Look at “The game's own” and set the first and last picture of the one you want.`}<//>` : null}
    ${busy ? html`<div class="row vs-line"><${Spinner} /><span>Reading the clip…</span></div>`
      : clip ? html`<div class=${cx(saving && "cc-busy")}>
        <${Cutter} key=${clip.id} clip=${clip} v=${{ sw: v.sw, sh: v.sh, stock, fit: { how: "full", seconds: 0 } }} cut=${cut} setCut=${setCut}
          plays=${enginePlays} proxyFormat=${proxyFormat} high=${38} onProxy=${(id, fmt) => call("images.dotclip_proxy", id, fmt)} slotView=${slotView} />
        ${longer || shorter ? html`<div class="row vs-line dc-line">
          <span>${longer ? `The part is ${showTime(kept)} long and the animation ${showTime(stock)}:` : `The part is only ${showTime(kept)} long and the animation ${showTime(stock)}:`}</span>
          <${Seg} value=${set.how} options=${hows} onChange=${(how) => change({ how })} /></div>` : null}
        <div class="row vs-line dc-line">
          ${number("first", "First picture", 1, set.last, T.range)}
          ${number("last", "Last picture", set.first, v.count, T.range)}
          ${number("pace", "Pictures a second", 1, 60, T.pace, 84)}
          <${Check} checked=${set.dither} onChange=${(dither) => change({ dither })} label="Dither" title=${T.dither} />
          <${Check} checked=${set.stretch} onChange=${(stretch) => change({ stretch })} label="More contrast" title=${T.stretch} />
        </div>
        ${v.known ? null : html`<div class="small muted">${`PAD can't tell how fast the game shows this animation, so it starts at the speed the game uses most. Change it if the clip runs too fast or too slow on the machine.`}</div>`}
      </div>` : null}
    ${error ? html`<${Note} kind="err">${error}<//>` : null}<//>`;
}

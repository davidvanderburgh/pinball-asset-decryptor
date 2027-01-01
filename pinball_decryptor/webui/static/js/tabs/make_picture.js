// "Make a picture" (PAD-2463): describe what a slot should show, this PC
// paints a few at its size, the picked one becomes the replacement.  The rules
// live in webui/picture_maker_ui.py; this is the window.

import { html, useEffect, useRef, useState, Button, Check, Icon, Modal, Note, Spinner, tip, call, cx, thumbUrl } from "../core/ui.js";

const T = {
  go: "Paints pictures from your description. You can also press Ctrl+Enter.",
  again: "Lets the graphics card paint again. It was left out because it failed before.",
  stop: "Stops painting. The pictures that are already done stay here.",
  close: "Closes this window. The painting carries on. Its icon in the status bar shows how far it is, and opens this window again.",
  use: "Makes the picked picture this slot's replacement and saves it in your project's Made pictures folder.",
  useTranslite: "Puts the picked picture on your translite and saves it in your project's Made pictures folder.",
  useCards: "Puts the picked picture behind your cards and saves it in your project's Made pictures folder.",
  cut: "Makes the new picture see-through in the same places as the game's own. On by default.",
  cell: "Click to pick this picture. Double-click to use it right away.",
};

// One picture's place in the grid (PAD-2561).  While it is painted src is its latest step, and at the end the picture: each
// comes in over the ones before, which go once it covers them.  The page keeps none of these pictures, so the place has to stay
// the same element from the first step to the finished picture, or there would be a gap between the two.
export function Developing({ src }) {
  const [layers, setLayers] = useState([]);           // [{ src, on }], the newest last
  useEffect(() => {
    if (src) setLayers((l) => (l.some((x) => x.src === src) ? l : [...l, { src, on: false }]));
  }, [src]);
  const loaded = (x) => setLayers((l) => l.map((y) => (y.src === x.src ? { ...y, on: true } : y)));
  const covered = (x) => setLayers((l) => l.slice(Math.max(0, l.findIndex((y) => y.src === x.src))));
  return layers.map((x) => html`<img key=${x.src} src=${x.src} class=${x.on ? "on" : ""} alt="" draggable="false"
    onLoad=${() => loaded(x)} onAnimationEnd=${() => covered(x)} />`);
}

export function MakePicture({ d }) {
  const [text, setText] = useState(d.text || "");
  const [cut, setCut] = useState(true);
  const [pick, setPick] = useState(null);
  const box = useRef(null), grid = useRef(null);
  const pics = d.pics || [], work = d.state === "work", masked = d.cut && cut;
  useEffect(() => { if (box.current && !work) box.current.focus(); }, []);
  useEffect(() => {                                   // the one being painted may start below the ones in view
    const cell = work && grid.current && grid.current.children[pics.length];
    if (cell) cell.scrollIntoView({ block: "nearest" });
  }, [work, pics.length]);
  const close = () => call("images.mp_close");
  const go = () => { if (text.trim() && !work && !d.blocked) call("images.mp_start", text); };
  const use = (i) => call("images.mp_use", i, masked);
  const chosen = pick != null && pick < pics.length;
  const label = d.size ? `Download ${d.size} and make ${d.count} pictures` : pics.length ? `Make ${d.count} more` : `Make ${d.count} pictures`;
  const ratio = d.w / d.h, cols = ratio >= 2.6 ? 1 : ratio >= 0.8 ? 2 : 4;
  const foot = html`${work ? html`<${Button} kind="ghost" icon="stop" title=${T.stop} disabled=${d.stopping}
      onClick=${() => call("images.mp_cancel")}>${d.stopping ? "Stopping…" : "Stop"}<//>` : null}
    <span class="grow"></span>
    <${Button} title=${work ? T.close : undefined} onClick=${close}>Close<//>
    ${work || d.blocked ? null : html`<${Button} kind=${pics.length ? undefined : "primary"} title=${T.go} disabled=${!text.trim()} onClick=${go}>${label}<//>`}
    ${pics.length ? html`<${Button} kind="primary" title=${d.target === "translite" ? T.useTranslite : d.target ? T.useCards : T.use} disabled=${!chosen} onClick=${() => use(pick)}>Use this picture<//>` : null}`;
  const shown = (p) => (p ? thumbUrl(masked && p.cut ? p.cut : p.path, 640, 480) : "");
  const cells = [...pics, ...Array.from({ length: d.coming || 0 }, (_x, i) => (i === 0 && d.forming) || null)];
  return html`<${Modal} dock="mkpic" title="Make a picture" icon="image" wide onClose=${close} footer=${foot}>
    <div class="stack mkpic" style="gap:12px">
      <div class="row" style="gap:10px"><span class="mono ellip" ...${tip(d.name)}>${d.name}</span>
        <span class="muted small nw">${`${d.w} × ${d.h}`}</span></div>
      <textarea ref=${box} class="area" rows="3" maxlength="400" value=${text} disabled=${work || d.blocked}
        aria-label="What the picture shows" placeholder="What should it show? For example: a haunted castle on a hill at night, full moon, comic book art"
        onInput=${(e) => setText(e.target.value)}
        onKeyDown=${(e) => { if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) { e.preventDefault(); go(); } }}></textarea>
      ${d.state === "error" ? html`<${Note} kind="err">${d.error}<//>` : null}
      ${!pics.length && !work && !d.blocked ? html`<p class="mkpic-p muted">Say what is in the picture, then the style. English works best. It is good at places, creatures and characters. A short word or two in quotes often works; long texts, logos and exact shapes don't.</p>
        <p class="mkpic-p muted">${d.size ? `The first time downloads the picture maker once (${d.size}). ` : ""}This PC does the work, and nothing is uploaded. ${d.card ? "Your graphics card paints the pictures, usually in a few minutes. Close games first." : "The processor paints the pictures. That can take 10 minutes or more for each one, and needs about 6 GB of free memory."}</p>
        ${d.given_up ? null : html`<p class="mkpic-p muted small">${d.card ? "Uses Z-Image-Turbo and Qwen3 (Apache 2.0), run by stable-diffusion.cpp (MIT)." : "Uses FLUX.2 klein 4B and Qwen3 (Apache 2.0), run by stable-diffusion.cpp (MIT)."}</p>`}` : null}
      ${d.given_up && !work && !d.blocked ? html`<div class="row" style="gap:10px"><span class="small muted grow">The graphics card failed before, so the processor paints now.</span>
        <${Button} title=${T.again} onClick=${() => call("images.mp_card_again")}>Use the graphics card again<//></div>` : null}
      ${work ? html`<div class="stack" style="gap:6px"><div class=${cx("pbar", d.pct ? "live" : "busy")} role="progressbar" aria-valuemin="0" aria-valuemax="100" aria-valuenow=${d.pct}>
          <i style=${d.pct ? `width:${d.pct}%` : ""}></i></div>
        <div class="row small muted"><span>${d.stopping ? "Stopping…" : d.said}</span><span class="grow"></span><span>${d.stopping ? "" : d.left}</span></div></div>` : null}
      ${cells.length ? html`<div class="mkpic-grid" ref=${grid} role="radiogroup" aria-label="Pictures" style=${`--cols:${cols};--ar:${ratio}`}>
        ${cells.map((p, i) => html`<div key=${i} class=${cx("mkpic-cell", !p && "wait", masked && "cut", pick === i && i < pics.length && "on")}>
          ${i === pics.length && !p ? html`<${Spinner} />` : null}
          <${Developing} key=${masked ? "cut" : "whole"} src=${shown(p)} />
          ${i < pics.length ? html`<button type="button" role="radio" aria-checked=${pick === i} aria-label=${`Picture ${i + 1}`}
            ...${tip(T.cell)} onClick=${() => setPick(i)} onDblClick=${() => use(i)}></button>` : null}
          ${pick === i && i < pics.length ? html`<span class="mkpic-tick"><${Icon} name="check" /></span>` : null}</div>`)}
      </div>` : null}
      ${d.cut && !d.blocked ? html`<${Check} checked=${cut} onChange=${setCut} label="Keep the original's see-through shape" title=${T.cut} />` : null}
    </div>
  <//>`;
}

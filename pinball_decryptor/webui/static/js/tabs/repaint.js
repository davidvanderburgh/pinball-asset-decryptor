// "Repaint" (PAD-2666): say how a picture should change, this PC paints it over.  One picture gets a few versions to pick from,
// a set gets one each in the same style.  The rules live in webui/repaint_ui.py; this is the window.

import { html, useEffect, useRef, useState, Button, Icon, Modal, Note, Seg, Spinner, tip, call, cx, thumbUrl } from "../core/ui.js";
import { Developing } from "./make_picture.js";

const T = {
  go: "Repaints the picture as you described. You can also press Ctrl+Enter.",
  stop: "Stops painting. The pictures that are already done stay here.",
  close: "Closes this window. The painting carries on. Its icon in the status bar shows how far it is, and opens this window again.",
  use: "Makes the picked version this slot's replacement and saves it in your project's Made pictures folder.",
  useSet: "Makes each ticked picture its slot's replacement and saves it in your project's Made pictures folder. One Undo takes them all back.",
  cell: "Click to pick this version. Double-click to use it right away.",
  tick: "Click to use this picture or leave it out.",
  style: "Repaints the whole picture in the style you describe. Everything stays in its place.",
  thing: "Removes or swaps one thing in the picture.",
  game: "Starts from the picture the game came with.",
  mine: "Starts from the picture you picked for this slot.",
  mineSet: "Starts from your replacement where there is one, and from the game's own picture elsewhere.",
  box: "Drag to draw a box around the thing to change. Press Delete to take the box away.",
  clear: "Takes the box away. The painter then looks for the thing in the whole picture.",
};

// The picture it starts from.  With onBox a box can be drawn on it: [x, y, w, h], as shares of the picture.
function Stage({ src, box, onBox, label }) {
  const el = useRef(null), from = useRef(null);
  const at = (e) => {
    const r = el.current.getBoundingClientRect(), share = (v) => Math.min(1, Math.max(0, v));
    return [share((e.clientX - r.left) / r.width), share((e.clientY - r.top) / r.height)];
  };
  const down = (e) => {
    if (e.button !== 0) return;
    e.preventDefault();
    el.current.focus();
    el.current.setPointerCapture(e.pointerId);
    from.current = at(e);
  };
  const move = (e) => {
    if (!from.current) return;
    const [x0, y0] = from.current, [x1, y1] = at(e);
    const w = Math.abs(x1 - x0), h = Math.abs(y1 - y0);
    if (w > 0.01 && h > 0.01) onBox([Math.min(x0, x1), Math.min(y0, y1), w, h]);
  };
  const up = () => { from.current = null; };
  const pct = (v) => `${v * 100}%`;
  const draw = onBox ? { onPointerDown: down, onPointerMove: move, onPointerUp: up, onPointerCancel: up, tabIndex: 0,
    onKeyDown: (e) => { if (e.key === "Delete" || e.key === "Backspace") { e.preventDefault(); onBox(null); } }, ...tip(T.box) } : {};
  return html`<div class="rpic-first"><div ref=${el} class=${cx("mkpic-cell rpic-stage cut", onBox && "draw")} role="group" aria-label=${label} ...${draw}>
      <img class="on still" src=${src} alt="" draggable="false" />
      ${onBox && box ? html`<span class="rpic-box" style=${`left:${pct(box[0])};top:${pct(box[1])};width:${pct(box[2])};height:${pct(box[3])}`}></span>` : null}
    </div><span class="small muted">${label}</span></div>`;
}

export function Repaint({ d }) {
  const [text, setText] = useState(d.text || "");
  const [kind, setKind] = useState(d.kind || "style");
  const [source, setSource] = useState(d.source || "game");
  const [box, setBox] = useState(d.box || null);
  const [pick, setPick] = useState(null);
  const [out, setOut] = useState({});                 // a set's pictures that are left out
  const field = useRef(null), grid = useRef(null);
  const work = d.state === "work", many = !!d.many, thing = !many && kind === "thing";
  const pics = d.pics || [], set = d.set || [], starts = d.starts || [], still = work || d.blocked;
  useEffect(() => { if (field.current && !work) field.current.focus(); }, []);
  const begin = (i) => { const s = starts[i] || {}; return (source === "mine" && s.mine) || s.game || ""; };
  const ready = set.map((_s, i) => i).filter((i) => set[i].path), picks = many ? ready.filter((i) => !out[i]) : pick != null && pick < pics.length ? [pick] : [];
  const words = text.split(/\s+/).filter(Boolean).join(" ");
  const goesOn = many && ready.length > 0 && d.undone > 0 && d.went && d.went.text === words && d.went.source === source;
  const n = goesOn ? d.undone : set.length;
  const close = () => call("images.mp_close");
  const go = () => { if (words && !still) { setOut({}); call("images.rp_start", text, kind, source, thing ? box : null); } };
  const use = (which) => call("images.rp_use", which);
  const job = many ? (goesOn ? `Repaint the other ${n}` : `Repaint ${n} pictures`) : pics.length ? `Paint ${d.count} more` : `Paint ${d.count} versions`;
  const label = d.size ? `Download ${d.size} and start` : job;
  const made = many ? ready.length : pics.length;
  const ratio = many ? 1.6 : d.w / d.h;
  const first = made || work ? "" : "alone";
  const foot = html`${work ? html`<${Button} kind="ghost" icon="stop" title=${T.stop} disabled=${d.stopping}
      onClick=${() => call("images.mp_cancel")}>${d.stopping ? "Stopping…" : "Stop"}<//>` : null}
    <span class="grow"></span>
    <${Button} title=${work ? T.close : undefined} onClick=${close}>Close<//>
    ${still ? null : html`<${Button} cls="rpic-go" kind=${made ? undefined : "primary"} title=${T.go} disabled=${!words} onClick=${go}>${label}<//>`}
    ${made && !(many && work) ? html`<${Button} cls="rpic-use" kind="primary" title=${many ? T.useSet : T.use} disabled=${!picks.length}
      onClick=${() => use(picks)}>${many ? (picks.length === 1 ? "Use 1 picture" : `Use ${picks.length} pictures`) : "Use this version"}<//>` : null}`;
  const small = (p) => (p ? thumbUrl(p, 640, 480) : "");
  const cells = [...pics.map((p) => p.path), ...Array.from({ length: many ? 0 : d.coming || 0 }, (_x, i) => (i === 0 && d.forming && d.forming.path) || "")];
  const at = many && work ? set.findIndex((s) => !s.path) : -1;       // the one being painted
  useEffect(() => {
    const cell = at >= 0 && grid.current && grid.current.children[at];
    if (cell) cell.scrollIntoView({ block: "nearest" });
  }, [at]);
  const hint = thing ? "Say what to remove, or what to put in its place, and drag a box around it. Only the picture in and around the box can change. Without a box, other parts can change too."
    : "Name a style, and what is typical of it. Everything stays in its place, but small lettering can come out wrong.";
  return html`<${Modal} dock="mkpic" title="Repaint" icon="brush" wide onClose=${close} footer=${foot}>
    <div class="stack mkpic rpic" style="gap:12px">
      <div class="row" style="gap:10px"><span class="mono ellip" ...${tip(d.name)}>${d.name}</span>
        ${many ? null : html`<span class="muted small nw">${`${d.w} × ${d.h}`}</span>`}
        ${d.skipped ? html`<span class="muted small">${d.skipped === 1 ? "1 more cannot be repainted" : `${d.skipped} more cannot be repainted`}</span>` : null}</div>
      ${!many || d.both ? html`<div class="row" style="gap:10px;flex-wrap:wrap">
        ${many ? null : html`<${Seg} value=${kind} disabled=${still} onChange=${setKind}
          options=${[{ value: "style", label: "New style", title: T.style }, { value: "thing", label: "Change one thing", title: T.thing }]} />`}
        ${d.both ? html`<span class="muted small">Start from</span><${Seg} value=${source} disabled=${still} onChange=${setSource}
          options=${[{ value: "game", label: "The game's own", title: T.game }, { value: "mine", label: many ? "Your replacements" : "Your replacement", title: many ? T.mineSet : T.mine }]} />` : null}
        <span class="grow"></span>
        ${thing && box && !still ? html`<${Button} size="sm" kind="ghost" title=${T.clear} onClick=${() => setBox(null)}>Clear the box<//>` : null}</div>` : null}
      <textarea ref=${field} class="area" rows="2" maxlength="400" value=${text} disabled=${still}
        aria-label=${thing ? "What to change" : "The new style"} placeholder=${thing ? "What should change? For example: remove the logo, or replace the car with a red truck"
          : "Which style? For example: comic book, bold ink outlines, halftone dots"}
        onInput=${(e) => setText(e.target.value)}
        onKeyDown=${(e) => { if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) { e.preventDefault(); go(); } }}></textarea>
      ${d.state === "error" ? html`<${Note} kind="err">${d.error}<//>` : null}
      ${still ? null : html`<p class="mkpic-p muted">${hint}</p>`}
      ${!made && !still ? html`<p class="mkpic-p muted">${d.size ? `The first time downloads the painter once (${d.size}). ` : ""}${many
          ? "The processor paints. That can take 5 to 20 minutes for each picture, and needs about 6 GB of free memory. You can stop at any time and go on later while the app is open."
          : "The processor paints. That can take 5 to 20 minutes for each version, and needs about 6 GB of free memory."} Nothing is uploaded.</p>
        <p class="mkpic-p muted small">Uses FLUX.2 klein 4B and Qwen3 (Apache 2.0), run by stable-diffusion.cpp (MIT).</p>` : null}
      ${work ? html`<div class="stack" style="gap:6px"><div class=${cx("pbar", d.pct ? "live" : "busy")} role="progressbar" aria-valuemin="0" aria-valuemax="100" aria-valuenow=${d.pct}>
          <i style=${d.pct ? `width:${d.pct}%` : ""}></i></div>
        <div class="row small muted"><span>${d.stopping ? "Stopping…" : d.said}</span><span class="grow"></span><span>${d.stopping ? "" : d.left}</span></div></div>` : null}
      ${many ? html`<div class="mkpic-grid" ref=${grid} role="group" aria-label="Pictures" style=${`--cols:4;--ar:${ratio}`}>
          ${set.map((s, i) => html`<div key=${i} class=${cx("mkpic-cell cut fitted", s.path && !out[i] && "on", !s.path && (work || made > 0) && "todo", i === at && "now")}>
            <img class="on still" src=${small(begin(i))} loading="lazy" alt="" draggable="false" />
            <${Developing} src=${small(s.path || (i === at && d.forming ? d.forming.path : ""))} />
            ${i === at && !d.forming ? html`<${Spinner} />` : null}
            ${s.path ? html`<button type="button" role="checkbox" aria-checked=${!out[i]} aria-label=${s.name} disabled=${work}
              ...${tip(work ? s.name : { head: s.name, lines: [T.tick] })} onClick=${() => setOut({ ...out, [i]: !out[i] })}></button>` : null}
            ${s.path && !out[i] ? html`<span class="mkpic-tick"><${Icon} name="check" /></span>` : null}</div>`)}
        </div>`
      : html`<div class=${cx("rpic-row", first)} style=${`--cols:${ratio >= 2.6 ? 1 : ratio >= 0.8 ? 2 : 4};--ar:${ratio}`}>
          <${Stage} src=${thumbUrl(begin(0), 1280, 960)} box=${box} onBox=${thing && !still ? setBox : null} label="Before" />
          ${cells.map((p, i) => html`<div key=${i} class="rpic-first"><div class=${cx("mkpic-cell cut", !p && "wait", pick === i && i < pics.length && "on")}>
            ${i === pics.length && !p ? html`<${Spinner} />` : null}
            <${Developing} src=${small(p)} />
            ${i < pics.length ? html`<button type="button" class="rpic-pick" aria-pressed=${pick === i} aria-label=${`Version ${i + 1}`}
              ...${tip(T.cell)} onClick=${() => setPick(i)} onDblClick=${() => use([i])}></button>` : null}
            ${pick === i && i < pics.length ? html`<span class="mkpic-tick"><${Icon} name="check" /></span>` : null}</div>
            <span class="small muted">${`Version ${i + 1}`}</span></div>`)}
        </div>`}
    </div>
  <//>`;
}

// PAD-2462: "Cut out the subject", for the Images and the Video tab. Python (webui/cutout.py) finds the subject and saves
// the result; this shows it over what was there, and lets the user paint the edge right. It is open while the tab's
// "cutout" key (c) says so. The mask is a canvas whose see-through part is what goes; nothing else is ever painted on.
import { html, useEffect, useLayoutEffect, useRef, useState, Button, Modal, Note, Progress, Seg, Spinner, tip, call, cx, mediaUrl }
  from "../core/ui.js";
import { useWipe, WipeCover } from "../core/wipe.js";
import { still } from "../core/motion.js";
import { arrive, drawCell, onTheWay } from "./cutout_motion.js";

for (const href of ["/static/css/tabs/cutout.css"]) {
  if (typeof document !== "undefined" && !document.querySelector(`link[href="${href}"]`)) {
    const l = document.createElement("link");
    l.rel = "stylesheet";
    l.href = href;
    document.head.appendChild(l);
  }
}

export const CUTOUT_TIP = "Keeps the person or thing in the picture and makes everything around it see-through. You can fix the edge with a brush before you use it.";
export const CUTOUT_CLIP_TIP = "Keeps the person or thing in the clip and makes everything around it see-through. Shows you one frame first.";

const TITLE = "Cut out the subject";
const STEPS = 50;               // brush strokes Undo goes back
const ZOOMS = [1, 1.5, 2, 3, 4, 6, 8];
const TOOLS = [
  { value: "compare", label: "Compare", title: "Click the picture to flip between before and after, or drag the line to compare them." },
  { value: "keep", label: "Keep", title: "Paint to bring back a part that went missing." },
  { value: "remove", label: "Remove", title: "Paint to take away a part that should not be there." },
];

const loadPic = (path) => new Promise((ok, no) => { const i = new Image(); i.onload = () => ok(i); i.onerror = no; i.src = mediaUrl(path); });
const sheet = (w, h) => { const c = document.createElement("canvas"); c.width = w; c.height = h; return c; };
// a round brush, soft at its rim
const stampOf = (d) => {
  const c = sheet(Math.ceil(d) + 2, Math.ceil(d) + 2), g = c.getContext("2d"), m = c.width / 2;
  const f = g.createRadialGradient(m, m, 0, m, m, d / 2);
  f.addColorStop(0, "#fff"); f.addColorStop(0.7, "#fff"); f.addColorStop(1, "rgba(255,255,255,0)");
  g.fillStyle = f; g.fillRect(0, 0, c.width, c.height);
  return c;
};

const arrived = new Set();       // the results that have been shown arriving: each does once

// The picture over its new background, with the picture as it was wiped over it. api: what the footer and the bar call.
function Stage({ pic, tool, size, zoom, behind, api, onStrokes, onFail }) {
  const box = useRef(null), canvas = useRef(null), ring = useRef(null);
  const layer = useRef(null), shot = useRef(null), land = useRef(null);
  const wipe = useWipe("Compare the picture before and after", { flip: true, start: 0 });
  const [arriving, setArriving] = useState(() => !pic.empty && !arrived.has(pic.mask) && !still());
  const [room, setRoom] = useState(null);
  const [ready, setReady] = useState(false);
  const art = useRef({ front: null, mask: null, was: null, undo: [], redo: [], stroke: null });
  const { w, h } = pic;

  useLayoutEffect(() => {
    const el = box.current;
    const read = () => setRoom([el.clientWidth, el.clientHeight]);
    read();
    const eye = new ResizeObserver(read);
    eye.observe(el);
    return () => eye.disconnect();
  }, []);

  // draw the part x, y, dw, dh of the picture through the mask
  const draw = (x = 0, y = 0, dw = w, dh = h) => {
    const a = art.current, g = canvas.current && canvas.current.getContext("2d");
    if (!g || !a.mask) return;
    g.save();
    g.beginPath(); g.rect(x, y, dw, dh); g.clip();
    g.clearRect(x, y, dw, dh);
    g.drawImage(a.front, 0, 0);
    g.globalCompositeOperation = "destination-in";
    g.drawImage(a.mask, 0, 0);
    g.restore();
  };

  useEffect(() => {
    let gone = false;
    Promise.all([loadPic(pic.front), loadPic(pic.mask), arriving ? loadPic(pic.before) : null]).then(([front, mask, before]) => {
      if (gone) return;
      const a = art.current;
      a.front = front; a.before = before;
      a.mask = sheet(w, h); a.was = sheet(w, h);
      a.mask.getContext("2d").drawImage(mask, 0, 0);
      draw(); setReady(true);
    }).catch(() => { if (!gone) onFail(); });
    return () => { gone = true; };
  }, [pic.mask]);

  // PAD-2721: the result arrives over the picture as it was.  Any press or key, another tool or zoom ends it at once.
  useLayoutEffect(() => {
    if (!ready || !arriving) return undefined;
    arrived.add(pic.mask);
    const over = () => { art.current.before = null; setArriving(false); };
    try {
      shot.current.getContext("2d").drawImage(art.current.before, 0, 0, w, h);
      land.current = arrive({ layer: layer.current, was: shot.current, front: canvas.current, mask: art.current.mask, over });
    } catch (e) { over(); return undefined; }
    const cut = () => land.current();
    document.addEventListener("pointerdown", cut, true);
    document.addEventListener("keydown", cut, true);
    return () => {
      document.removeEventListener("pointerdown", cut, true);
      document.removeEventListener("keydown", cut, true);
      cut();
    };
  }, [ready, arriving, tool, zoom, room && room.join()]);

  const told = () => onStrokes({ undo: art.current.undo.length, redo: art.current.redo.length });
  const back = (from, to, part) => {
    const a = art.current, s = a[from].pop();
    if (!s) return;
    a.mask.getContext("2d").putImageData(s[part], s.x, s.y);
    a[to].push(s);
    draw(s.x, s.y, s.before.width, s.before.height);
    told();
  };
  api.current = {
    undo: () => back("undo", "redo", "before"),
    redo: () => back("redo", "undo", "after"),
    mask: () => (art.current.mask ? art.current.mask.toDataURL("image/png").split(",")[1] : null),
  };

  const at = (e) => {
    const r = canvas.current.getBoundingClientRect();
    return [((e.clientX - r.left) / r.width) * w, ((e.clientY - r.top) / r.height) * h];
  };
  const dab = (x0, y0, x1, y1) => {
    const a = art.current, s = a.stroke, g = a.mask.getContext("2d"), m = s.stamp.width / 2;
    const n = Math.max(1, Math.ceil(Math.hypot(x1 - x0, y1 - y0) / Math.max(1, size / 6)));
    g.globalCompositeOperation = tool === "keep" ? "source-over" : "destination-out";
    for (let i = 1; i <= n; i++) g.drawImage(s.stamp, x0 + ((x1 - x0) * i) / n - m, y0 + ((y1 - y0) * i) / n - m);
    g.globalCompositeOperation = "source-over";
    const l = Math.max(0, Math.floor(Math.min(x0, x1) - m) - 1), t = Math.max(0, Math.floor(Math.min(y0, y1) - m) - 1);
    const r = Math.min(w, Math.ceil(Math.max(x0, x1) + m) + 1), b = Math.min(h, Math.ceil(Math.max(y0, y1) + m) + 1);
    if (r <= l || b <= t) return;
    s.box = s.box ? [Math.min(s.box[0], l), Math.min(s.box[1], t), Math.max(s.box[2], r), Math.max(s.box[3], b)] : [l, t, r, b];
    draw(l, t, r - l, b - t);
  };
  const show = (e) => {
    if (!ring.current) return;
    const [x, y] = at(e);
    ring.current.style.left = `${(x / w) * 100}%`; ring.current.style.top = `${(y / h) * 100}%`;
    ring.current.style.opacity = "1";
  };
  const down = (e) => {
    const a = art.current;
    if (e.button || !a.mask || a.stroke) return;
    e.currentTarget.setPointerCapture(e.pointerId);
    const g = a.was.getContext("2d");
    g.clearRect(0, 0, w, h); g.drawImage(a.mask, 0, 0);
    const [x, y] = at(e);
    a.stroke = { stamp: stampOf(size), x, y, box: null };
    dab(x, y, x, y);
  };
  const move = (e) => {
    show(e);
    const s = art.current.stroke;
    if (!s) return;
    for (const p of (e.getCoalescedEvents && e.getCoalescedEvents().length ? e.getCoalescedEvents() : [e])) {
      const [x, y] = at(p);
      dab(s.x, s.y, x, y);
      s.x = x; s.y = y;
    }
  };
  const up = () => {
    const a = art.current, s = a.stroke;
    a.stroke = null;
    if (!s || !s.box) return;
    const [l, t, r, b] = s.box;
    a.undo.push({ x: l, y: t, before: a.was.getContext("2d").getImageData(l, t, r - l, b - t),
      after: a.mask.getContext("2d").getImageData(l, t, r - l, b - t) });
    if (a.undo.length > STEPS) a.undo.shift();
    a.redo = [];
    told();
  };

  const fit = room ? Math.min(room[0] / w, room[1] / h, 6) : 0;
  const k = fit * zoom, painting = tool !== "compare";
  // zooming keeps the middle of what is on the screen in the middle
  const mid = useRef(null);
  const keepMid = () => { const el = box.current; mid.current = [(el.scrollLeft + el.clientWidth / 2) / el.scrollWidth, (el.scrollTop + el.clientHeight / 2) / el.scrollHeight]; };
  useLayoutEffect(() => {
    const el = box.current, m = mid.current;
    if (m) { el.scrollLeft = m[0] * el.scrollWidth - el.clientWidth / 2; el.scrollTop = m[1] * el.scrollHeight - el.clientHeight / 2; }
  }, [k]);
  return html`<div class="co-stage" ref=${box} onScroll=${keepMid}>
    <div class=${cx("co-pic", k >= 3 && "big", !behind && "clear")} style=${`width:${w * k}px;height:${h * k}px;${behind ? `background:${behind};` : ""}${wipe.style};--lean:${(1 - wipe.split / 50) * 18}px`}>
      ${tool === "keep" ? html`<img class="co-ghost" src=${mediaUrl(pic.before)} alt="" />` : null}
      <canvas ref=${canvas} width=${w} height=${h}></canvas>
      ${ready && arriving ? html`<div class="co-arrive" ref=${layer}><canvas ref=${shot} width=${w} height=${h}></canvas></div>` : null}
      ${ready && !arriving && !painting ? html`<img class="wipe-before co-before" src=${mediaUrl(pic.before)} alt="" />
        <${WipeCover} wipe=${wipe} left="Before" right="After" cls=${cx("co-cover", wipe.split <= 0 && "all-after", wipe.split >= 100 && "all-before")} />` : null}
      ${painting ? html`<div class="co-brush" onPointerDown=${down} onPointerMove=${move} onPointerUp=${up} onPointerCancel=${up}
          onPointerLeave=${() => { if (ring.current) ring.current.style.opacity = "0"; }}>
        <i ref=${ring} class=${cx("co-ring", tool)} style=${`width:${size * k}px;height:${size * k}px`}></i></div>` : null}
      ${ready ? null : html`<div class="co-wait"><${Spinner} /></div>`}
    </div>
  </div>`;
}

// PAD-2721: a clip at work: up to ten of its frames, each there as soon as it is cut.  What was there when the window opened
// just stands there.
function Frame({ path, share, now, isNew, ratio }) {
  const dots = useRef(null);
  const [there, setThere] = useState(false);
  useLayoutEffect(() => { if (!there) drawCell(dots.current, share); }, [share, there]);
  return html`<div class=${cx("co-cell", now && "now")} style=${`aspect-ratio:${ratio}`}>
    <canvas ref=${dots}></canvas>
    ${path ? html`<div class=${cx("co-shot", there && "on", isNew && "new")}><img src=${mediaUrl(path)} alt="" onLoad=${() => setThere(true)} /></div>` : null}
  </div>`;
}

function FilmStrip({ strip }) {
  const { w, h, want, got, at } = strip, had = useRef(got);
  const now = got.indexOf("");
  return html`<div class="co-strip" style=${`--cw:${Math.round(Math.min(150, (150 * w) / h))}px`} aria-hidden="true">
    ${got.map((path, i) => html`<${Frame} key=${want[i]} path=${path} now=${i === now} ratio=${`${w}/${h}`}
      share=${i === now && !still() ? onTheWay(want, i, at) : 0} isNew=${!had.current[i]} />`)}
  </div>`;
}

function Editor({ c, ns, close }) {
  const { pic } = c;
  const [tool, setTool] = useState("compare");
  const [part, setPart] = useState(30);               // the brush slider, 1 to 100
  const [zoom, setZoom] = useState(1);
  const [behind, setBehind] = useState(c.clear ? "" : "black");
  const [own, setOwn] = useState("#1e6fd9");
  const [strokes, setStrokes] = useState({ undo: 0, redo: 0 });
  const [sure, setSure] = useState(false);
  const [bad, setBad] = useState(false);
  const api = useRef({});
  const saving = c.state === "save", painting = tool !== "compare";
  const size = Math.max(2, (part / 100) ** 2 * Math.max(pic.w, pic.h) * 0.5);
  const back = behind === "own" ? own : behind;
  const step = (d) => setZoom((z) => ZOOMS[Math.max(0, Math.min(ZOOMS.length - 1, ZOOMS.indexOf(z) + d))]);
  const leave = () => { if (strokes.undo && !sure && !saving) setSure(true); else close(); };
  const use = () => { const m = api.current.mask(); if (m) call(`${ns}.cutout_use`, m, back); };
  useEffect(() => {
    const onKey = (e) => {
      if (saving || e.altKey || e.target.closest("input[type=text]")) return;
      const ctrl = e.ctrlKey || e.metaKey, key = e.key.toLowerCase();
      if (ctrl && (key === "z" || key === "y")) { (key === "y" || e.shiftKey ? api.current.redo : api.current.undo)(); }
      else if (!ctrl && e.key === "[") setPart((v) => Math.max(1, v - 5));
      else if (!ctrl && e.key === "]") setPart((v) => Math.min(100, v + 5));
      else return;
      e.preventDefault(); e.stopPropagation();
    };
    document.addEventListener("keydown", onKey, true);
    return () => document.removeEventListener("keydown", onKey, true);
  }, [saving]);
  const foot = sure ? html`<span>Close without using it? Your brush strokes are lost.</span><span class="grow"></span>
      <${Button} onClick=${() => setSure(false)}>Go back<//><${Button} kind="danger" onClick=${close}>Close<//>`
    : html`<span class="small muted">The new picture goes in the project's Cut outs folder. Your own file is not changed.</span>
      <span class="grow"></span><${Button} onClick=${leave} disabled=${saving}>Cancel<//>
      <${Button} kind="primary" busy=${saving} disabled=${saving || bad} onClick=${use}
        title="Saves the cut out picture and makes it this row's replacement.">Use as replacement<//>`;
  return html`<${Modal} title=${TITLE} icon="scissors" xwide sticky cls="co-modal" onClose=${leave} footer=${foot}>
    <div class=${cx("co-edit", saving && "co-busy")}>
      <div class="row co-bar">
        <${Seg} value=${tool} options=${TOOLS} onChange=${setTool} />
        <label class=${cx("row co-size", !painting && "off")} ...${tip("How big the brush is. The [ and ] keys change it too.")}><span class="small">Brush size</span>
          <input type="range" min="1" max="100" value=${part} disabled=${!painting} aria-label="Brush size" onInput=${(e) => setPart(+e.target.value)} /></label>
        <${Button} size="sm" kind="ghost" icon="undo" title="Undo the last brush stroke (Ctrl+Z)" disabled=${!strokes.undo} onClick=${() => api.current.undo()} />
        <${Button} size="sm" kind="ghost" icon="redo" title="Redo the brush stroke (Ctrl+Y)" disabled=${!strokes.redo} onClick=${() => api.current.redo()} />
        <span class="grow"></span>
        <${Button} size="sm" kind="ghost" icon="zoomout" title="Zoom out" disabled=${zoom === ZOOMS[0]} onClick=${() => step(-1)} />
        <span class="mono small co-zoom">${zoom}×</span>
        <${Button} size="sm" kind="ghost" icon="zoomin" title="Zoom in" disabled=${zoom === ZOOMS[ZOOMS.length - 1]} onClick=${() => step(1)} />
      </div>
      ${c.error ? html`<${Note} kind="err">${c.error}<//>` : bad ? html`<${Note} kind="err">The picture could not be shown. Close this and try again.<//>`
        : pic.empty ? html`<${Note} kind="warn">No clear subject was found in this picture. Pick Keep and paint over what should stay.<//>` : null}
      <${Stage} key=${pic.mask} pic=${pic} tool=${tool} size=${size} zoom=${zoom} behind=${back} api=${api} onStrokes=${setStrokes} onFail=${() => setBad(true)} />
      <div class="row co-bar">
        <span class="small">Behind the subject</span>
        <${Seg} value=${behind} onChange=${setBehind} options=${[
          { value: "", label: "See-through", disabled: !c.clear, title: c.clear ? "The game shows whatever is behind this picture." : "This file type cannot be see-through, so the subject needs a color behind it." },
          { value: "black", label: "Black" }, { value: "white", label: "White" },
          { value: "own", label: "Color", title: "Puts a color of your own behind the subject." }]} />
        ${behind === "own" ? html`<input type="color" class="co-color" value=${own} aria-label="Color behind the subject" onInput=${(e) => setOwn(e.target.value)} />` : null}
        ${c.clear ? null : html`<span class="small muted">This file type cannot be see-through.</span>`}
      </div>
    </div>
  <//>`;
}

export function CutoutModal({ c, ns }) {
  const close = () => call(`${ns}.cutout_close`);
  const st = c.state, clip = c.kind === "clip", none = useRef({});
  if (st === "edit" || st === "save") return html`<${Editor} c=${c} ns=${ns} close=${close} />`;
  const start = () => call(`${ns}.cutout_start`);
  const stop = html`<${Button} kind="ghost" icon="stop" disabled=${c.stopping} onClick=${() => call(`${ns}.cutout_cancel`)}>${c.stopping ? "Stopping…" : "Stop"}<//>`;
  const foot = st === "ask" ? html`<span class="grow"></span><${Button} onClick=${close}>Cancel<//>
      <${Button} kind="primary" onClick=${start}>${`Download ${c.size} MB and start`}<//>`
    : st === "work" ? html`${stop}<span class="grow"></span>`
    : st === "try" ? html`<span class="grow"></span><${Button} onClick=${close}>Cancel<//>
      <${Button} kind="primary" title="Cuts every frame, then makes the new clip this row's replacement." onClick=${() => call(`${ns}.cutout_clip`)}>Cut out the whole clip<//>`
    : st === "clip" ? html`${stop}<span class="grow"></span><${Button} title="Closes this window. The clip carries on. Its icon in the status bar shows how far it is, and opens this window again." onClick=${close}>Close<//>`
    : html`<span class="grow"></span>${c.retry ? html`<${Button} onClick=${start}>Try again<//>` : null}<${Button} kind="primary" onClick=${close}>Close<//>`;
  return html`<${Modal} dock=${c.kind === "clip" ? "cutout" : null} title=${TITLE} icon="scissors" sticky xwide=${st === "try" || st === "clip"} cls="co-modal" onClose=${close} footer=${foot}>
    <div class="stack co-body">
      <div class="b ellip" ...${tip(c.name)}>${c.name}</div>
      ${st === "ask" ? html`<div>${clip ? "Finds the person or thing in the clip and makes everything around it see-through." : "Finds the person or thing in the picture and makes everything around it see-through."}</div>
        <div class="muted">${`It works on this computer and nothing is sent anywhere. The first use downloads ${c.size} MB, once. It needs about 6 GB of free memory while it works.`}</div>` : null}
      ${st === "work" || st === "clip" ? html`<${Progress} pct=${c.pct} busy=${c.busy} /><div class="small muted" role="status">${c.text}</div>` : null}
      ${st === "clip" && c.strip ? html`<${FilmStrip} strip=${c.strip} />` : null}
      ${st === "clip" ? html`<div class="muted">You can close this window. The clip becomes the replacement when it is done.</div>` : null}
      ${st === "try" ? html`<${Stage} key=${c.pic.mask} pic=${c.pic} tool="compare" size=${2} zoom=${1} behind="" api=${none} onStrokes=${() => {}} onFail=${() => {}} />
        ${c.pic.empty ? html`<${Note} kind="warn">No clear subject was found in this frame.<//>` : null}
        <div>${c.clip.minutes === 1 ? `This is one frame from the middle. The whole clip is ${c.clip.frames} frames and takes about a minute.`
          : `This is one frame from the middle. The whole clip is ${c.clip.frames} frames and takes about ${c.clip.minutes} minutes.`}</div>` : null}
      ${st === "error" ? html`<${Note} kind="err">${c.error}<//>` : null}
    </div>
  <//>`;
}

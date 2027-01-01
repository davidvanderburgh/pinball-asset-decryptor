// "Sharpen with AI" (PAD-2290): the row under a preview whose replacement is smaller than its slot. webui/sharpen_ui.py
// publishes it as the tab's `sharp` key: {rel, on, phase, pct, text, pick}, or null when there is nothing to offer, and
// while a clip is made {newest, cells, span} as well.
//
// PAD-2766: the sharper copy is shown arriving.  The Replacement pane holds the sharpened file; SharpLayer lies exactly on
// its picture with the file as picked.  A bright line wipes the picked one away from right to left (the app's wipe has
// "before" on the left), and after that the same two are compared with a line you drag.  SharpFilm is the row of a clip's
// frames that turn sharp as they are finished.
import { html, useEffect, useLayoutEffect, useRef, useState, Check, Progress, Seg, call, cx, mediaUrl, tip } from "./ui.js";
import { WipeCover, useWipe } from "./wipe.js";
import { dur, still } from "./motion.js";

const TIP = {
  clip: "Redraws this clip with sharper edges when it is made bigger. Fine detail is guessed, so check the preview.",
  picture: "Redraws this picture with sharper edges when it is made bigger. Fine detail is guessed, so check the preview.",
};
const ONLY = { clip: "Shows only the sharpened clip.", picture: "Shows only the sharpened picture." };
const BOTH = {
  clip: "Lays the clip you picked over the sharpened one. Drag the line to compare them.",
  picture: "Lays the picture you picked over the sharpened one. Drag the line to compare them.",
};
const SWEEP = 950, BACK = 520;         // ms: the line over the picture, and back to the middle
const LIMIT = 4000;                    // the longest the picked one stays up waiting for the sharpened one to be drawn
const FRAMES = 24;                     // core/clip_strip.py N

// compare: the Seg stands on Wipe
export function SharpenRow({ ns, s, word = "clip", disabled, compare = false, onCompare }) {
  const busy = s.phase === "setup" || s.phase === "work";
  return html`<div class="sharp-row">
    <${Check} checked=${!!s.on} onChange=${(v) => call(`${ns}.set_sharpen`, [s.rel], v)} label="Sharpen with AI" title=${TIP[word]}
      disabled=${disabled} />
    <span class="small muted sharp-text">${s.text}</span>
    ${busy ? html`<div class="sharp-prog"><${Progress} pct=${s.pct} /></div>` : null}
    ${s.phase === "done" ? html`<${Seg} value=${compare ? "wipe" : "sharp"} onChange=${(v) => onCompare(v === "wipe")}
      options=${[
        { value: "sharp", label: "Sharpened", title: ONLY[word] },
        { value: "wipe", label: "Wipe", title: BOTH[word] },
      ]} />` : null}
  </div>`;
}

// where the picture is drawn in *box*, in the box's own pixels; null: no picture
function placeOf(box, ratio) {
  const w = box.clientWidth, h = box.clientHeight;
  if (ratio) {
    const k = Math.min(w / ratio, h);
    return w && h ? { x: (w - k * ratio) / 2, y: (h - k) / 2, w: k * ratio, h: k } : null;
  }
  const im = box.querySelector(":scope > img");
  const r = im && im.getBoundingClientRect(), b = box.getBoundingClientRect();
  if (!r || !r.width || !b.width) return null;
  const k = box.offsetWidth / b.width;             // the page's zoom
  return { x: (r.left - b.left) * k - box.clientLeft, y: (r.top - b.top) * k - box.clientTop, w: r.width * k, h: r.height * k };
}
const same = (a, b) => a === b || !!(a && b && ["x", "y", "w", "h"].every((k) => Math.abs(a[k] - b[k]) < 0.2));

// The file as picked, over the sharpened one.  Drawn inside the pane's box.
//   children  the picked picture, filling its place      ratio   its shape, for a pane whose picture fills the box
//   ready     the sharpened one is on screen             idle    the pane shows its still: the newest frame may cover it
//   compare   the line to drag                           style   the color look, for the newest frame
// Key it by the row and the pick: another one starts afresh.
export function SharpLayer({ s, ratio = 0, ready, idle = true, compare, style, children }) {
  const ref = useRef(null);
  const done = s.phase === "done";
  const rest = compare ? 50 : 0;
  const wipe = useWipe("Compare your file as picked with the sharpened one", { start: done ? rest : 100 });
  const [stage, setStage] = useState("");          // "" | "held": waiting for the sharpened one | "sweep"
  const [at, setAt] = useState(null);
  const was = useRef({ done, compare });

  const measure = () => {
    const el = ref.current;
    if (el) { const p = placeOf(el.parentElement, ratio); setAt((v) => (same(v, p) ? v : p)); }
  };
  useLayoutEffect(measure);
  useLayoutEffect(() => {
    const box = ref.current.parentElement;
    box.addEventListener("load", measure, true);   // the pane's picture has come: its size is known now
    const ro = typeof ResizeObserver === "undefined" ? null : new ResizeObserver(measure);
    if (ro) ro.observe(box);
    return () => { box.removeEventListener("load", measure, true); if (ro) ro.disconnect(); };
  }, [ratio]);

  useLayoutEffect(() => {
    const w = was.current;
    was.current = { done, compare };
    if (!done) { if (w.done) { setStage(""); wipe.put(100); } return; }
    if (!w.done) {
      if (still() || document.hidden) wipe.put(rest);
      else { wipe.put(100); setStage("held"); }
    } else if (w.compare !== compare && !stage) {
      wipe.glideTo(rest);
    }
  }, [done, compare]);
  const sweep = () => {
    setStage("sweep");
    wipe.glideTo(0, SWEEP, { from: 100, ease: (left) => (left < 0.5 ? 2 * left * left : 1 - 2 * (1 - left) ** 2),
      then: () => { setStage(""); if (was.current.compare) wipe.glideTo(50, BACK, { from: 0 }); } });
  };
  useEffect(() => {
    if (stage !== "held") return undefined;
    // one frame on, so that the sharpened one is painted under this before the line starts
    const t = setTimeout(sweep, ready ? 60 : LIMIT);
    return () => clearTimeout(t);
  }, [stage, ready]);

  const covers = done && compare && !stage;
  const newest = !done && s.phase === "work" && idle && s.newest;
  return html`<div class=${cx("sharp-layer", covers && "drag", at && at.w < 220 && "slim")} ref=${ref} hidden=${!at}
      style=${`${at ? `left:${at.x}px;top:${at.y}px;width:${at.w}px;height:${at.h}px;` : ""}${wipe.style}`}>
    <div class="sharp-was wipe-before" style=${done && wipe.split > 0 ? undefined : "visibility:hidden"}>${children}</div>
    ${newest ? html`<img class="sharp-new" src=${mediaUrl(s.newest)} alt="The newest finished frame" style=${style} />
      <span class="wipe-tag sharp-tag">Newest frame</span>` : null}
    ${stage === "sweep" ? html`<i class="sharp-line"></i>` : null}
    ${covers ? html`<${WipeCover} wipe=${wipe} left="As picked" right="Sharpened" />` : null}
  </div>`;
}

// A clip's frames in a row under the preview, each one turning sharp when it is finished.  ver: the picked file's own
// stamp; style: the color look.
export function SharpFilm({ s, seconds = 0, style }) {
  const busy = !!(s && s.phase === "work" && s.cells);
  const [film, setFilm] = useState(null);          // what the row shows: it stays up for a moment when the clip is done
  const [open, setOpen] = useState(false);
  const [sheet, setSheet] = useState(null);        // {src, ar}: the picked clip's frames side by side
  const pick = film && film.pick;
  const ref = useRef(null);
  const last = useRef("");                         // the row that was on show, and that nothing was being made of it
  useEffect(() => {
    const here = s ? s.rel : "";
    const started = busy && last.current === here;
    last.current = busy ? "" : here;
    if (!started) return undefined;
    // the box was ticked just now: the row of frames may have opened under the window's edge
    const t = setTimeout(() => {
      if (ref.current) ref.current.scrollIntoView({ block: "nearest", behavior: still() ? "auto" : "smooth" });
    }, dur("--dur-slow") + 60);
    return () => clearTimeout(t);
  }, [busy, s && s.rel]);
  useEffect(() => {
    if (busy) { setFilm({ rel: s.rel, pick: s.pick, cells: s.cells, span: s.span || 1 }); setOpen(true); return undefined; }
    if (!film) return undefined;
    if (!s || s.rel !== film.rel || s.pick !== film.pick || s.phase !== "done" || still()) { setOpen(false); setFilm(null); return undefined; }
    if (s.cells) setFilm((f) => ({ ...f, cells: s.cells }));
    const t = [setTimeout(() => setOpen(false), SWEEP + 500), setTimeout(() => setFilm(null), SWEEP + 500 + dur("--dur-slow") + 60)];
    return () => t.forEach(clearTimeout);
  }, [busy, s && s.rel, s && s.phase, s && (s.cells || []).join("|")]);
  useEffect(() => {
    setSheet(null);
    if (!pick) return undefined;
    const k = Math.min(2, window.devicePixelRatio || 1);
    const src = mediaUrl(pick).replace("/media?", "/clip?") + `&w=${Math.round(160 * k)}&h=${Math.round(92 * k)}&strip=1&d=${seconds || 0}`;
    const im = new Image();
    im.onload = () => setSheet({ src, ar: im.naturalWidth / FRAMES / im.naturalHeight });
    im.src = src;
    return () => { im.onload = null; };
  }, [pick]);
  if (!film) return null;
  const n = film.cells.length, got = film.cells.filter(Boolean).length;
  return html`<div class=${cx("sharp-film", open && "on")} ref=${ref} role="img" aria-label=${`${got} of ${n} frames of the clip are sharpened`}>
    <div class="sharp-cells" style=${`--ar:${(sheet && sheet.ar) || 1.78};${style || ""}`}>
      ${film.cells.map((c, i) => html`<span class="sharp-cell" key=${i}>
        ${sheet ? html`<i class="sharp-old" style=${`background-image:url("${sheet.src}");background-position-x:${
          (100 * Math.round((i / Math.max(1, n - 1)) * film.span * (FRAMES - 1))) / (FRAMES - 1)}%`}></i>` : null}
        ${c ? html`<${CellPic} key=${c} path=${c} />` : null}
      </span>`)}
    </div>
  </div>`;
}

// it sweeps in once it is loaded
function CellPic({ path }) {
  const [on, setOn] = useState(false);
  return html`<img class=${cx("sharp-got", on && "on")} src=${mediaUrl(path)} alt="" onLoad=${() => setOn(true)} />${on ? html`<i class="sharp-line"></i>` : null}`;
}

// The emulator's job (webui/hd_videos_ui.py `hdv.film`): the clip being made, its sharp side growing with the work, and
// the clips done so far in a row that fills.
const SLOT = 60, ROWS = 2;             // one small picture and its gap (css .sharp-slot), and the rows of them
export function JobFilm({ film }) {
  const [pair, setPair] = useState(null);          // what is drawn: both sides of one frame, swapped together
  const row = useRef(null);
  const [room, setRoom] = useState(0);
  const { before, after, n } = film;
  useEffect(() => {
    if (!before) return undefined;
    let live = true;
    const load = (p) => new Promise((ok) => {
      if (!p) { ok(); return; }
      const im = new Image();
      im.onload = im.onerror = () => ok();
      im.src = mediaUrl(p);
    });
    Promise.all([load(before), load(after)]).then(() => { if (live) setPair({ before, after, n }); });
    return () => { live = false; };
  }, [before, after, n]);
  useLayoutEffect(() => {
    const el = row.current;
    const fit = () => setRoom(ROWS * Math.max(1, Math.floor((el.clientWidth + 4) / SLOT)));
    fit();
    if (typeof ResizeObserver === "undefined") return undefined;
    const ro = new ResizeObserver(fit);
    ro.observe(el);
    return () => ro.disconnect();
  }, []);
  // the last clip's picture stays, all sharp, until the next clip's first one is in
  const split = !pair || !pair.after ? 100 : pair.n !== n ? 0 : 100 * (1 - film.part);
  const done = film.done.slice(-room);
  return html`<div class="sharp-job">
    <div class="sharp-now" role="img" aria-label=${`${film.name}, ${Math.round(film.part * 100)} percent done`}>
      ${pair ? html`<div class="sharp-pair" key=${pair.n} style=${`--split:${split}%`}>
        ${pair.after ? html`<img src=${mediaUrl(pair.after)} alt="" />` : null}
        <img class="sharp-cut" src=${mediaUrl(pair.before)} alt="" />
        ${split > 0 && split < 100 ? html`<i class="sharp-line"></i>` : null}
      </div>` : null}
    </div>
    <div class="sharp-side">
      <span class="mono small ellip" ...${tip(film.name)}>${film.name}</span>
      <div class="sharp-slots" ref=${row} role="img" aria-label=${`${film.done.length} finished clips`}>
        ${done.map((p) => html`<span class="sharp-slot" key=${p}><${CellPic} path=${p} /></span>`)}
        ${Array.from({ length: Math.max(0, room - done.length) }, (_, i) => html`<span class="sharp-slot" key=${"e" + i}></span>`)}
      </div>
    </div>
  </div>`;
}

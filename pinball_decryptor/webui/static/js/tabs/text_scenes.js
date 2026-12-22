// The scenes ("what each scene is made of") and the scene editor (PAD-251).  A page of its
// own now, the Scenes tab (tabs/scenes.js hosts ScenesPage); it was a floating window.
// Python: webui/text_scenes.py (ns "text_scenes").

import { html, useState, useEffect, useLayoutEffect, useRef, Button, Field, Select, Seg, Table, Modal, openMenu, InfoBadge, Check,
         Icon, Progress, Spinner, tip, call, mediaUrl, thumbUrl, cx, Twist } from "../core/ui.js";
import { useNs } from "../core/store.js";
import { arrive, growFrom } from "../core/morph.js";
import { LookRow } from "../core/look.js";
import { testCol } from "../core/testtick.js";
import { UnlockBox } from "../core/unlock_box.js";
import { useWipe, useWipeOn, WipeCover, WipeSwitch } from "../core/wipe.js";

// Load its own sheet once.
const CSS_HREF = "/static/css/tabs/text_scenes.css";
if (typeof document !== "undefined" && !document.querySelector(`link[href="${CSS_HREF}"]`)) {
  const l = document.createElement("link");
  l.rel = "stylesheet";
  l.href = CSS_HREF;
  document.head.appendChild(l);
}

// Tk: Scene 220 px (stretches), then 56 / 48 / 44 / 46 px counts that do
// not stretch.  The last one is a minmax(n,n) track so the Table keeps its
// width (a plain px width on the last column is turned into "the rest").
const SCENE_COLS = [
  { key: "label", label: "Scene", width: "minmax(0,1fr)", sort: "#0",
    titleOf: (r) => r.label + "\n" + r.d + (r.state ? "\n" + STATE_TIP[r.state] : ""),
    render: (r) => html`<span class="sc-name"><span class=${"sc-dot " + (r.state || "same")}></span><span class="ellip notr">${r.label}</span></span>` },
  // Simon (2026-11-29): "the "test" and "images" columns are too wide. Reduce to min to fit the text in with minimal
  // cell padding" - each as wide as its heading (Images' sort arrow runs into the gap beside it)
  { key: "imgs", label: "Images", width: "50px", sort: "imgs", num: true },
  { key: "fonts", label: "Fonts", width: "50px", sort: "fonts", num: true },
  { key: "texts", label: "Text", width: "44px", sort: "texts", num: true },
  { key: "vids", label: "Video", width: "minmax(50px,50px)", sort: "vids", num: true },
];
let sceneWidths = null;         // dragged column widths, kept for the session
// DragonRR: a scene's colour says where its edits stand - orange: changed and not written to
// a card yet (the next Write puts them on); green: exactly what the last Write put on the card.
// A color profile on one of its pictures or lines of text is a change too (PAD-524); blue: the
// only change is the profile applied to all of them (DragonRR: every dot was orange after All images).
const STATE_TIP = {
  same: "Not changed: the scene as the game ships it, no color profile on any of its pictures or lines.",
  edited: "Changed since the last Write (its edits, or a color profile of its own on one of its pictures or lines): the next Write puts it on the card.",
  all: "Changed since the last Write only by the color profile applied to all pictures or lines (All images, All text, Apply to all; No change too), or by a font color given to all lines of text: the next Write puts it on the card.",
  written: "Written: the last Write put exactly these edits and color profiles on the card.",
};
// PAD-429 (DragonRR): the search finds the game's on-screen text, not only scene names;
// PAD-468: with nothing typed, the arrows go through every line of text of every scene
const FIND_TIP = "Finds scenes by name, font or the words they show. Enter (or the down arrow) "
  + "goes to the next line of text with these words and picks it out; Shift+Enter goes back. "
  + "With nothing typed, the arrows go through every line of text in every scene, one after "
  + "another: see each where it sits and fix its words under Selected.";
// The count columns the scene list has room for: a narrow list keeps the scene NAMES
// readable and drops the counts, least useful first (Video, Fonts, then Text and Images).
const COLS_BY_WIDTH = [[470, ["imgs", "fonts", "texts", "vids"]], [330, ["imgs", "texts"]],
  [250, ["imgs"]], [0, []]];
function sceneCols(width, s) {
  const keep = (COLS_BY_WIDTH.find(([w]) => width >= w) || [0, []])[1];
  const cols = SCENE_COLS.filter((c) => c.key === "label" || keep.includes(c.key));
  // PAD-1279: TEST puts the scene's resting frame on the test card (after the name: kept
  // however narrow the list is; a fixed track, so it may be the last one)
  if (s && s.test_on) cols.splice(1, 0, testCol({ ns: "text_scenes", tags: s.test_tags, full: s.test_full, keyOf: (r) => r.d, width: 30 }));
  // the last column is a fixed track so the Table keeps its width (see SCENE_COLS)
  return cols.map((c, i) => (i === cols.length - 1 && c.key !== "label" && !c.width.startsWith("minmax")
    ? { ...c, width: `minmax(${parseInt(c.width, 10)}px,${parseInt(c.width, 10)}px)` } : c));
}

// The dividers between the scene list, the preview and the inspector (and between the
// inspector's selection and its Layers): where the user left them, kept across sessions.
// Unset = the layout's own proportions; a double-click on a divider puts it back.
const SPLIT_KEY = "pad.scenes.split";
function loadSplit() {
  try { return JSON.parse(localStorage.getItem(SPLIT_KEY) || "{}") || {}; } catch (e) { return {}; }
}
const SPLIT_LIMITS = { left: [180, 720], right: [240, 760], top: [90, 2000] };
const clampSplit = (k, v) => Math.round(Math.max(SPLIT_LIMITS[k][0], Math.min(SPLIT_LIMITS[k][1], v)));

// One divider.  *measure(event)* turns the pointer into the size it sets (unzoomed px);
// *dir* is the sign an arrow key moves it by.
// The preview's magnifier (PAD-282): 1 = the whole screen fits the room, more = bigger, and the
// stage scrolls.  Ctrl or Shift + the wheel zooms about the pointer; the buttons about the middle.
const ZOOM_MAX = 8;
const ZOOM_STEPS = [1, 1.25, 1.5, 2, 3, 4, 6, 8];
const clampZoom = (z) => Math.max(1, Math.min(ZOOM_MAX, z));
function useStageZoom() {
  const [zoom, setZoom] = useState(1);
  const ref = useRef(null);                     // the .scenes-stage (the part that scrolls)
  const zoomRef = useRef(1);
  zoomRef.current = zoom;
  const anchor = useRef(null);                  // where the zoom holds still: {fx, fy, px, py}
  // zoom to *z*, keeping the point under (clientX, clientY) (the middle without) where it is
  const zoomTo = (z, at) => {
    const el = ref.current;
    const c = el && el.firstElementChild;
    z = clampZoom(Math.round(z * 100) / 100);
    if (!el || !c || z === zoomRef.current) return;
    const r = el.getBoundingClientRect(), cr = c.getBoundingClientRect();
    const x = at ? at[0] : r.left + r.width / 2, y = at ? at[1] : r.top + r.height / 2;
    const frac = (v, lo, len) => (len ? Math.max(0, Math.min(1, (v - lo) / len)) : 0.5);
    anchor.current = { fx: frac(x, cr.left, cr.width), fy: frac(y, cr.top, cr.height), px: x - r.left, py: y - r.top };
    setZoom(z);
  };
  const step = (dir) => {
    const z = zoomRef.current;
    zoomTo(dir > 0 ? ZOOM_STEPS.find((v) => v > z + 0.01) || ZOOM_MAX
      : [...ZOOM_STEPS].reverse().find((v) => v < z - 0.01) || 1);
  };
  useLayoutEffect(() => {
    const el = ref.current, a = anchor.current;
    anchor.current = null;
    const c = el && el.firstElementChild;
    if (!a || !c) return;
    const r = el.getBoundingClientRect(), cr = c.getBoundingClientRect();
    const k = r.width ? el.offsetWidth / r.width : 1;     // screen px -> page px (the app can be zoomed)
    el.scrollLeft += (cr.left + a.fx * cr.width - (r.left + a.px)) * k;
    el.scrollTop += (cr.top + a.fy * cr.height - (r.top + a.py)) * k;
  }, [zoom]);
  useEffect(() => {
    const el = ref.current;
    if (!el) return undefined;
    const wheel = (e) => {
      if (!e.ctrlKey && !e.shiftKey && !e.metaKey) return;
      e.preventDefault();
      // (Shift + the wheel comes in sideways on Windows)
      const d = e.deltaY || e.deltaX;
      if (d) zoomTo(zoomRef.current * Math.exp(-d * (e.deltaMode === 1 ? 0.05 : 0.0015)), [e.clientX, e.clientY]);
    };
    // the middle button drags the view about when it is zoomed
    let pan = null;
    const down = (e) => {
      if (e.button !== 1 || zoomRef.current <= 1) return;
      e.preventDefault();
      pan = { x: e.clientX, y: e.clientY, l: el.scrollLeft, t: el.scrollTop };
      el.setPointerCapture(e.pointerId);
    };
    const move = (e) => {
      if (!pan) return;
      const r = el.getBoundingClientRect(), k = r.width ? el.offsetWidth / r.width : 1;
      el.scrollLeft = pan.l - (e.clientX - pan.x) * k;
      el.scrollTop = pan.t - (e.clientY - pan.y) * k;
    };
    const up = () => { pan = null; };
    el.addEventListener("wheel", wheel, { passive: false });
    el.addEventListener("pointerdown", down);
    el.addEventListener("pointermove", move);
    el.addEventListener("pointerup", up);
    el.addEventListener("pointercancel", up);
    return () => {
      el.removeEventListener("wheel", wheel);
      el.removeEventListener("pointerdown", down);
      el.removeEventListener("pointermove", move);
      el.removeEventListener("pointerup", up);
      el.removeEventListener("pointercancel", up);
    };
  }, []);
  return { zoom, ref, zoomTo, step };
}

function ZoomControls({ z }) {
  const pct = Math.round(z.zoom * 100);
  return html`<div class="row scenes-zoom" role="group" aria-label="Zoom">
    <${Button} size="xs" kind="ghost" icon="zoomout" disabled=${z.zoom <= 1} title="Zoom out (or Ctrl + the mouse wheel)"
      onClick=${() => z.step(-1)} />
    <span class="small muted scenes-zoom-pct" title="How big the preview is drawn: 100% = the whole screen fits">${pct}%</span>
    <${Button} size="xs" kind="ghost" icon="zoomin" disabled=${z.zoom >= ZOOM_MAX} title="Zoom in (or Ctrl + the mouse wheel over the spot to look at)"
      onClick=${() => z.step(1)} />
    <${Button} size="xs" kind="ghost" icon="fit" disabled=${z.zoom <= 1} title="Back to the whole screen"
      onClick=${() => z.zoomTo(1)} />
  </div>`;
}

function Divider({ k, horizontal, measure, split, setSplit, save, dir = 1, label }) {
  const drag = useRef(false);
  const down = (e) => {
    if (e.button !== 0) return;
    e.preventDefault();
    drag.current = true;
    e.currentTarget.setPointerCapture(e.pointerId);
  };
  const move = (e) => {
    if (!drag.current) return;
    const v = measure(e);
    if (v != null) setSplit((q) => ({ ...q, [k]: clampSplit(k, v) }));
  };
  const up = () => { if (drag.current) { drag.current = false; save(); } };
  const key = (e) => {
    const step = (e.shiftKey ? 64 : 16) * dir;
    const back = horizontal ? "ArrowUp" : "ArrowLeft", fwd = horizontal ? "ArrowDown" : "ArrowRight";
    if (e.key !== back && e.key !== fwd) return;
    e.preventDefault();
    const cur = split[k] != null ? split[k] : measure(null);
    if (cur == null) return;
    setSplit((q) => ({ ...q, [k]: clampSplit(k, cur + (e.key === fwd ? step : -step)) }));
    setTimeout(save, 0);
  };
  const reset = () => { setSplit((q) => { const n = { ...q }; delete n[k]; return n; }); setTimeout(save, 0); };
  return html`<div class=${cx("sc-split", horizontal ? "h" : "v", "sc-split-" + k)} role="separator" tabIndex="0"
    aria-orientation=${horizontal ? "horizontal" : "vertical"} aria-label=${label}
    title=${label + ": drag to resize, double-click to put it back"}
    onPointerDown=${down} onPointerMove=${move} onPointerUp=${up} onPointerCancel=${up}
    onDblClick=${reset} onKeyDown=${key}><span></span></div>`;
}

// The page head's buttons (Export picture… / Export video…, Export all pictures…, Export all
// videos…, Re-read from card…): none of them is needed to keep an edit (edits are kept as they
// are made; Write puts them on the card).  PAD-365: a scene that moves exports as a video, and
// "Export all videos…" writes one MP4 per listed scene; the message beside the buttons follows
// an export along and says what it wrote.
// THE LAYERED TEST (Simon, 2026-11-22/26): "a layered test on the TEST CARD - a clip with scenes over it (e.g. Match
// clip + 0335207f MATCH/digits + 9d578751 score panel)". The shown scene (and any others over it) above one of the
// project's videos, as one video on the Test card tab's list; the machine plays the clip through its own decoder and
// the scenes are drawn over it, frame by frame (ACTION freezes, a long press goes back).
const LAYERED_TIP = { head: "Layered test", lines: [
  "Puts a video on the Test card tab's list with scenes drawn over it, as the game shows them over a clip - to check on the machine how they line up.",
  "Pick its scenes in it from the whole list (search by name, hash or words): the TEST ticks are the card's still scenes, not these. Up to 5 layered tests; Edit or remove each here.",
  "Add more scenes to draw over it (the lowest first), and pin a scene to a frame or a label of its own if it should hold there (e.g. the score panel at its Match frame).",
  "On the machine: ACTION freezes the video, a long press goes back." ] };

// Simon (2026-11-26) on the first table run: "there is no search facility, just a drop down list so it is VERY hard
// to know what you want to select. Although being able to select multiple is excellent and we don't want to lose
// that", "The video - should show the file extension too and perhaps we could have a preview thumbnail", and the
// number "is in the wrong place" (Godzilla shows Match in its video player's ScoreFrame state, not 1:1).  Then:
// "picking the scene - do what you have done for picking the video but also allow the search ... Make the UI look
// lined up properly and consistent/similar for both the two items. Add a search facility in the video part too."
const ltThumbs = {};

function SceneThumb({ d, cls = "lt-thumb" }) {
  const [p, setP] = useState(ltThumbs[d] || "");
  useEffect(() => {
    let live = true;
    if (!d) { setP(""); return undefined; }
    if (!ltThumbs[d]) call("text_scenes.layered_thumb", d).then((x) => { if (x && live) { ltThumbs[d] = x; setP(x); } });
    else setP(ltThumbs[d]);
    return () => { live = false; };
  }, [d]);
  return html`<div class=${cls}>${p ? html`<img src=${mediaUrl(p)} alt="" loading="lazy" />` : null}</div>`;
}

function mb(n) { return n >= 1048576 ? (n / 1048576).toFixed(1) + " MB" : Math.max(1, Math.round(n / 1024)) + " KB"; }

function matches(q, hay) {
  const words = q.trim().toLowerCase().split(/\s+/).filter(Boolean);
  const h = hay.toLowerCase();
  return words.every((w) => h.includes(w));
}

const SHOWN_TIP = { head: "Video shown as", lines: [
  "How the game's video player draws this video: it can show a clip full size or zoomed in (cropped), and the game picks which for each moment.",
  "Godzilla shows the Match video with the score panel on screen in its ScoreFrame state (1.06x, moved up), so the video's own 0 lines up beside the Match digit.",
  "Pick another if what you see on the machine does not line up." ] };

// Simon (2026-11-26): the overlay "too dark / saturated" on the table - "It is possible you are carrying through
// the emulation style profiling of the graphics to the actual machine": an A/B test, the same test both ways
const COLOURS_TIP = { head: "Picture colors", lines: [
  "With each file's color profile: the scenes' pictures as a Write puts them on the card, each with the color profile switched on for it.",
  "As extracted: the pictures as they came off the card, without those profiles.",
  "Make the same test both ways to see on the machine which matches the game." ] };

// ONE PICKER, the same for the scenes and the video: a search over the list, the list (drop-down) of what matches,
// what the picked one is under it, its picture on the right, and its button
function Picker({ items, value, onChange, what, preview, details, action }) {
  const [q, setQ] = useState("");
  const shown = q.trim() ? items.filter((it) => matches(q, it.label + " " + (it.sub || "") + " " + (it.words || ""))) : items;
  const keep = value && !shown.some((it) => it.value === value) ? items.filter((it) => it.value === value) : [];
  const opts = [{ value: "", label: shown.length ? "Pick a " + what + "… (" + shown.length + (q.trim() ? " match" : "") + ")" : "No " + what + " matches" },
    ...keep.concat(shown).map((it) => ({ value: it.value, label: it.label + (it.sub ? "  ·  " + it.sub : "") }))];
  return html`<div class="lt-picker">
    <div class="stack lt-pick-left">
      <${Field} sm value=${q} placeholder=${"Search " + items.length + " " + what + "s" + (what === "scene" ? ": name, hash or the words in them" : ": name")}
        onChange=${setQ} />
      <${Select} value=${value || ""} options=${opts} onChange=${onChange} />
      <div class="small muted lt-details">${details}</div>
      ${action ? html`<div class="row">${action}</div>` : null}
    </div>
    <div class="lt-preview">${preview}</div>
  </div>`;
}

function LayeredDialog({ index, onClose }) {
  const [o, setO] = useState(null);
  const [layers, setLayers] = useState([]);
  const [pick, setPick] = useState("");
  const [clip, setClip] = useState("");
  const [info, setInfo] = useState(null);
  const [player, setPlayer] = useState("");
  const [label, setLabel] = useState("");
  const [why, setWhy] = useState("");
  const [plain, setPlain] = useState(false);
  useEffect(() => { (async () => {
    const got = await call("text_scenes.layered_options", index == null ? null : index);
    if (got && got.plain) setPlain(true);
    setO(got || { why: "No answer." });
    if (got && got.start) setLayers(got.start.map((c) => ({ d: c.d, label: c.label, hash: c.hash, pin: c.pin || "" })));
    if (got && got.clip) setClip(got.clip);
    if (got && got.label) setLabel(got.label);
    if (got && got.player) setPlayer(got.player);
  })(); }, []);
  useEffect(() => { (async () => {
    setInfo(null);
    if (!clip) return;
    const got = await call("text_scenes.layered_clip", clip);
    setInfo(got || {});
    setPlayer((p) => (got && (got.states || []).some((st) => st.label === p) ? p : (got && got.state) || ""));
  })(); }, [clip]);
  const add = async () => {
    const w = await call("text_scenes.add_layered", layers.map((l) => ({ d: l.d, pin: l.pin })), clip, label, player,
      index == null ? null : index, plain);
    if (w) setWhy(w); else onClose();
  };
  const move = (i, d) => { const n = layers.slice(); const [x] = n.splice(i, 1); n.splice(i + d, 0, x); setLayers(n); };
  const ready = o && !o.why;
  const inList = new Set(layers.map((l) => l.d));
  const picked = ready && pick ? o.scenes.find((c) => c.d === pick) : null;
  const addPicked = () => { if (picked && !inList.has(picked.d)) setLayers([...layers, { d: picked.d, label: picked.label, hash: picked.hash, pin: "" }]); setPick(""); };
  const footer = html`<${Button} onClick=${onClose}>Cancel<//>
    <${Button} kind="primary" disabled=${!ready || !layers.length || !clip} onClick=${add}>${index == null ? "Add to test card" : "Save"}<//>`;
  return html`<${Modal} title=${index == null ? "New layered test" : "Edit layered test"} onClose=${onClose} wide footer=${footer}>
    ${!o ? html`<span class="small muted">Reading the project…</span>`
      : o.why ? html`<span class="small bad">${o.why}</span>` : html`<div class="stack lt-dialog">
      <span class="small muted">The video plays under the scenes, as the game shows them over a clip. The lowest scene is first; a scene pinned to a frame or label holds there, else it plays from its first frame.</span>
      <div class="k">Scenes drawn over the video</div>
      <${Picker} what="scene" value=${pick} onChange=${setPick}
        items=${o.scenes.map((c) => ({ value: c.d, label: c.label, sub: c.hash, words: c.words }))}
        details=${picked ? html`<div class="ellip" title=${picked.words || ""}>${picked.words || "No words in it"}</div>` : "Pick a scene, then add it: add as many as you like."}
        preview=${picked ? html`<${SceneThumb} d=${picked.d} cls="lt-big" />` : null}
        action=${html`<${Button} size="sm" kind="primary" disabled=${!picked || inList.has(pick)} onClick=${addPicked}>${picked && inList.has(pick) ? "Already in the test" : "Add this scene"}<//>`} />
      ${layers.length ? html`<div class="stack lt-layers">
        ${layers.map((l, i) => html`<div class="lt-row" key=${l.d + i}>
          <${SceneThumb} d=${l.d} />
          <span class="ellip" title=${l.label + " (" + l.hash + ")"}>${(i + 1) + ". " + l.label}<span class="muted small">${"  " + l.hash}</span></span>
          <${Field} sm value=${l.pin} placeholder="frame or label (optional)"
            onChange=${(v) => setLayers(layers.map((x, j) => (j === i ? { ...x, pin: v } : x)))} />
          <${Button} size="xs" disabled=${i === 0} onClick=${() => move(i, -1)} title="Lower (drawn earlier)">↑<//>
          <${Button} size="xs" disabled=${i === layers.length - 1} onClick=${() => move(i, 1)} title="Higher (drawn later)">↓<//>
          <${Button} size="xs" onClick=${() => setLayers(layers.filter((_, j) => j !== i))} title="Take it out">✕<//>
        </div>`)}
      </div>` : html`<span class="small muted">No scenes in it yet.</span>`}
      <div class="k">Video under them</div>
      <${Picker} what="video" value=${clip} onChange=${setClip}
        items=${o.clips.map((c) => ({ value: c.rel, label: c.file, sub: c.own ? "in these scenes" : "" }))}
        details=${info && info.file ? html`<div>${[info.seconds ? info.seconds.toFixed(1) + " s" : "", info.w ? info.w + "x" + info.h : "",
            info.fps ? info.fps + " fps" : "", mb(info.bytes || 0)].filter(Boolean).join(" · ")}</div>
          ${(info.states || []).length ? html`<div class="row lt-shown" ...${tip(SHOWN_TIP)}>
            <span class="small">Shown as</span>
            <${Select} sm width=${220} value=${player} options=${info.states.map((st) => ({ value: st.label, label: st.label + "  (" + st.zoom + "x)" }))} onChange=${setPlayer} />
          </div>` : html`<div>No scene of the project plays it: it is shown full size.</div>`}` : clip ? "Reading the video…" : "Pick the video the scenes are drawn over."}
        preview=${info && info.path ? html`<video src=${mediaUrl(info.path)} muted loop autoplay playsinline></video>` : null} />
      <div class="row lt-shown" ...${tip(COLOURS_TIP)}>
        <span class="small">Picture colors</span>
        <${Select} sm width=${360} value=${plain ? "plain" : "profiled"} onChange=${(v) => setPlain(v === "plain")}
          options=${[{ value: "profiled", label: "With each file's color profile (as written)" },
                     { value: "plain", label: "As extracted (no file color profiles)" }]} />
      </div>
      <div class="k">Name on the test card</div>
      <${Field} sm width="420px" value=${label} placeholder="the top scene over the video (left empty)" onChange=${setLabel} />
      ${why ? html`<span class="small bad">${why}</span>` : null}
    </div>`}
  <//>`;
}

// Simon (2026-11-26): "when we click add to test card that layered test pops into the list of tests - lets max that
// at 5 for the UI. Each one in the list has an edit button and a bin button" - under the Scenes list
function LayeredTests({ s, onOpen }) {
  const rows = s.layered || [];
  const max = s.layered_max || 5;
  return html`<div class="stack lt-tests">
    <div class="row lt-tests-head" ...${tip(LAYERED_TIP)}>
      <${Icon} name="video" />
      <span class="small grow"><b>Layered tests</b>${" (" + rows.length + " of " + max + ")"}</span>
      <${Button} size="sm" kind="primary" disabled=${rows.length >= max} onClick=${() => onOpen(null)}
        title=${rows.length >= max ? "The test card takes " + max + " layered tests: remove one first" : "A video with scenes drawn over it, for the test card"}>New…<//>
    </div>
    ${rows.map((r) => html`<div class="lt-test" key=${r.i}>
      <span class="ellip small" title=${r.label + "\n" + r.scenes.join(", ") + " over " + r.clip + (r.player ? " (" + r.player + ")" : "") + (r.mine ? "" : "\nFrom " + r.game)}>
        <b>${r.label}</b><span class="muted">${"  " + r.scenes.length + " scene" + (r.scenes.length === 1 ? "" : "s") + " over " + r.clip + (r.plain ? " · as extracted" : "")}</span></span>
      <${Button} size="xs" disabled=${!r.mine} title=${r.mine ? "Change its scenes, video or name" : "From " + r.game + ": open that project to edit it"} onClick=${() => onOpen(r.i)}>Edit<//>
      <${Button} size="xs" icon="trash" title="Take it off the test card" onClick=${() => call("text_scenes.layered_remove", r.i)} />
    </div>`)}
  </div>`;
}

export function ScenesActions() {
  const s = useNs("text_scenes");
  if (!s.alive) return null;
  const tips = s.tips || {};
  const any = !!(s.scenes || []).length;
  return html`
    ${s.rebuild_msg ? html`<span class="small muted scenes-msg-head">${s.rebuild_msg}</span>` : null}
    ${!s.rebuild_msg && s.export_msg ? html`<span class="small muted scenes-msg-head" title=${s.export_msg}>${s.export_msg}</span>` : null}
    <${Button} kind="ghost" icon=${s.can_video ? "video" : "download"} disabled=${!s.can_save && !s.exporting}
      title=${tips.save} onClick=${() => call("text_scenes.save_preview")}>${s.exporting ? "Cancel" : s.can_video ? "Export video…" : "Export picture…"}<//>
    <${Button} kind="ghost" title=${tips.save_all} disabled=${(!any && !s.bulk) || s.bulk_video}
      onClick=${() => call("text_scenes.save_all")}>${s.bulk ? "Cancel" : "Export all pictures…"}<//>
    <${Button} kind="ghost" icon="video" title=${tips.save_all_video} disabled=${(!any && !s.bulk_video) || s.bulk}
      onClick=${() => call("text_scenes.save_all_videos")}>${s.bulk_video ? "Cancel" : "Export all videos…"}<//>
    <${Button} kind="ghost" iconRight="down" disabled=${!(s.scenes || []).length}
      title="Save your scene edits to a file, to keep as a backup or send to someone, and load a file of scene edits into this project"
      onClick=${(e) => openMenu(e.currentTarget, [
        { label: "Save this scene's edits to a file…", icon: "download", disabled: !(s.tree_view || {}).edits,
          title: "The moves, resizes, tints, hidden layers and added pictures and text of this scene, in one .zip file",
          onClick: () => call("text_scenes.edits_save", "this") },
        { label: "Save every scene's edits to a file…", icon: "download", disabled: !(s.tree_view || {}).all_edits,
          title: "The edits of every scene you changed in this project, in one .zip file",
          onClick: () => call("text_scenes.edits_save", "all") },
        // PAD-369 (DragonRR): everything, to hand to someone else
        { label: "Save this scene with pictures, text and color profiles…", icon: "download", disabled: !s.tree_view,
          title: "Its edits, plus each picture in it you replaced on the Images tab (the file itself, its size tick, its color switch and color profile), the pictures you added, the color profile of each of the game's own pictures and lines in it you switched on, its words you changed on the Text tab, the whole screen overlay, and each theme's own picture (with its size tick) and color profile for the pictures in it, in one .zip file",
          onClick: () => call("text_scenes.edits_save", "this", true) },
        // PAD-387: the project's whole look, sounds, videos and modes aside
        { label: "Save every scene with pictures, text and color profiles…", icon: "download",
          title: "Your project's whole look in one .zip file: every scene's edits, every picture you replaced on the Images tab (with its size tick, color switch and color profile), the color profile of every one of the game's own pictures and lines you switched on, every Text tab edit, the whole screen overlay and your themes (each theme's own pictures, size ticks and color profiles). Sounds, videos and modes are not in it.",
          onClick: () => call("text_scenes.edits_save", "all", true) },
        { sep: true },
        { label: "Load scene edits from a file…", icon: "upload",
          title: "Put the edits in a file saved here or by someone else onto the same scenes of this card. A scene this card does not have is left out. A file saved with pictures, text and color profiles brings those too: its pictures are copied into the project's Shared pictures folder, its text goes onto the same lines on the Text tab, and nothing on this PC is deleted. Anything of yours it would change is asked about first.",
          onClick: () => call("text_scenes.edits_load") },
      ])}>Save / load edits<//>
    <${Button} kind="ghost" icon=${s.rebuilding ? "x" : "refresh"} title=${tips.rebuild}
      onClick=${() => call("text_scenes.rebuild")}>${s.rebuilding ? "Cancel" : "Re-read from card…"}<//>`;
}

// colorsOpen / openColors(mode): the Color profiles bar on the page's edge (PAD-350,
// scenes.js); while it (or the Font bar) is open the scene list steps aside unless shown
// again.  openFont(): the Font bar (PAD-452), from a line of text's Selected panel
export function ScenesPage({ colorsOpen = false, openColors, openFont } = {}) {
  const [layered, setLayered] = useState(null);   // {index: null (new) or the layered test's list index}
  const s = useNs("text_scenes");
  const [color, setColor] = useState(null);     // {text, start, stock, title}
  const [wideOwn, setWideOwn] = useState(false); // the scene editor without the scene list
  const [listWithColors, setListWithColors] = useState(false);
  const wide = colorsOpen ? !listWithColors : wideOwn;
  const setWide = (v) => (colorsOpen ? setListWithColors(!v) : setWideOwn(v));
  const [wipeOn, setWipeOn] = useWipeOn("scenes");
  // the original is drawn only while this page shows the wipe
  useEffect(() => {
    call("text_scenes.set_wipe", wipeOn);
    return () => { if (wipeOn) call("text_scenes.set_wipe", false); };
  }, [wipeOn]);
  const [playFrame, setPlayFrame] = useState(0); // the frame a playback is on
  useEffect(() => { if (!s.tree_play) setPlayFrame(0); }, [s.tree_play]);
  const [split, setSplit] = useState(loadSplit);
  // Simon (2026-11-20): "make the layers/contents an actual panel, always show at least the first TWO lines and make a
  // clear drop down graphic which the user can click to expand it" - shut, the selection above gets the room (a
  // picture's size controls were off the bottom); remembered in this browser
  const [layersOpen, setLayersOpenRaw] = useState(() => { try { return localStorage.getItem(LAYERS_OPEN_KEY) === "1"; } catch (e) { return false; } });
  const setLayersOpen = (v) => { setLayersOpenRaw(v); try { localStorage.setItem(LAYERS_OPEN_KEY, v ? "1" : "0"); } catch (e) {} };
  const zoom = useStageZoom();
  const splitRef = useRef(split);
  splitRef.current = split;
  const saveSplit = () => { try { localStorage.setItem(SPLIT_KEY, JSON.stringify(splitRef.current)); } catch (e) {} };
  const bodyRef = useRef(null);
  const inspRef = useRef(null);
  const listRef = useRef(null);
  const [listW, setListW] = useState(340);
  useEffect(() => {
    const el = listRef.current;
    if (!el || typeof ResizeObserver === "undefined") return undefined;
    const ro = new ResizeObserver(() => setListW(el.offsetWidth));
    ro.observe(el);
    return () => ro.disconnect();
  }, []);
  const topRef = useRef(null);
  // pointer -> unzoomed px against the element (the app can be zoomed: rect px / offset px)
  const scaleOf = (el, r) => (r.width ? el.offsetWidth / r.width : 1) || 1;
  const measureLeft = (e) => {
    const el = bodyRef.current;
    if (!el) return null;
    const r = el.getBoundingClientRect();
    if (!e) { const l = el.querySelector(".scenes-left"); return l ? l.offsetWidth : null; }
    return (e.clientX - r.left) * scaleOf(el, r);
  };
  const measureRight = (e) => {
    const el = bodyRef.current;
    if (!el) return null;
    const r = el.getBoundingClientRect();
    if (!e) { const i = inspRef.current; return i ? i.offsetWidth : null; }
    return (r.right - e.clientX) * scaleOf(el, r);
  };
  const measureTop = (e) => {
    const el = inspRef.current;
    if (!el) return null;
    const r = el.getBoundingClientRect();
    if (!e) return topRef.current ? topRef.current.offsetHeight : null;
    return (e.clientY - r.top) * scaleOf(el, r);
  };
  const splitProps = { split, setSplit, save: saveSplit };
  const bodyStyle = [split.left != null ? `--sc-left:${split.left}px` : "",
    split.right != null ? `--sc-right:${split.right}px` : ""].filter(Boolean).join(";");
  useEffect(() => { if (!s.alive) setColor(null); }, [s.alive]);
  useEffect(() => { if (s.edit_list && wide) setWide(false); }, [!!s.edit_list]);
  const tips = s.tips || {};
  const layout = s.layout_dialog;               // Move… / Font size…, shown in the side column
  const startColor = async (text) => {
    const c = await call("text_scenes.color_start", text);
    if (c) setColor(c);
  };
  const startLayout = (text, kind) => call("text_scenes.layout_start", text, kind);
  const itemMenu = (it, e) => {
    if (!it.id) return;
    call("text_scenes.select_item", it.id);
    let items = [];
    if (it.id.startsWith("txt::")) {
      items = [
        { label: "Text color…", onClick: () => startColor(it.text) },
        it.picked ? { label: "Back to the original color", onClick: () => call("text_scenes.reset_color", it.text) } : null,
        { sep: true },
        { label: "Move…", onClick: () => startLayout(it.text, "move") },
        { label: "Alignment", submenu: [["left", "Left"], ["center", "Center"], ["right", "Right"]].map(([n, l]) => ({
          label: l, checked: it.align === n, onClick: () => call("text_scenes.align_text", it.text, n) })) },
        { label: "Font size…", onClick: () => startLayout(it.text, "size") },
        it.has_layout ? { label: "Back to the original layout", onClick: () => call("text_scenes.reset_layout", it.text) } : null,
        { sep: true },
        { label: "Find on the Replace Text tab", onClick: () => call("text_scenes.activate", it.id) },
      ];
    } else if (it.id.startsWith("font::")) {
      const key = it.id.slice(6);
      items = [
        { label: "Blank this font in this scene", onClick: () => call("text_scenes.blank_font", key, true) },
        { label: "Blank this font everywhere it is used", onClick: () => call("text_scenes.blank_font", key, false) },
        { sep: true },
        { label: "Open in the Fonts window", onClick: () => call("text_scenes.activate", it.id) },
      ];
    } else if (it.id.startsWith("img::")) {
      items = [{ label: "Show on the Images tab", onClick: () => call("text_scenes.activate", it.id) }];
    } else if (it.id.startsWith("vid::")) {
      items = [{ label: "Show on the Video tab", onClick: () => call("text_scenes.activate", it.id) }];
    }
    openMenu({ x: e.clientX, y: e.clientY }, items);
  };
  const editor = !!(s.tree && s.tree_view);
  // PAD-2298: a mode's own screen, laid out here, is not one of the game's: nothing to compare it with
  const noWipe = s.mode_layout && s.mode_layout.scene_dir === s.sel
    ? "This screen belongs to your own mode, so there is no original to compare it with." : "";
  const wiping = wipeOn && !noWipe && !s.preparing;
  // PAD-468: the arrows stay with nothing typed (every line of text, in turn)
  const searching = !!(s.search || "").trim();
  const find = s.find && (searching || s.find.n) ? s.find : null;
  const stage = editor ? s.tree_view.stage : [1360, 768];
  // PAD-349 (DragonRR): the advanced unlock sits beside Preview colors, not in the Layers head
  const unlock = editor ? s.tree_view.color_unlock : null;
  // The page is one screen tall: the scene list, the preview (as big as the room lets it be,
  // width AND height) and the inspector side by side, each scrolling on its own.
  return html`<section class="card scenes-card">
    <div class=${cx("scenes-body", wide && "wide")} ref=${bodyRef} style=${bodyStyle}>
      ${wide ? html`<button type="button" class="sc-list-tab" onClick=${() => setWide(false)}
          aria-label="Show the scene list" ...${tip("Show the scene list")}>
        <${Icon} name="right" /><span class="sc-list-tab-txt">Scenes</span><${Icon} name="right" /></button>` : null}
      <div class="scenes-left">
        <div class="row scenes-search" onKeyDown=${(e) => {
            // PAD-429: Enter goes to the next match, Shift+Enter to the previous one
            if (e.key === "Enter" && find) { e.preventDefault(); call("text_scenes.find_step", e.shiftKey ? -1 : 1); } }}>
          <${Field} sm value=${s.search} placeholder="Search text" onChange=${(v) => call("text_scenes.set_search", v)}
            delay=${200} prefix=${html`<${Icon} name="search" />`} title=${FIND_TIP}
            suffix=${html`${find && searching ? html`<span class="small muted nw sc-find-n">${find.n ? (find.pos ? `${find.pos} of ${find.n}` : `${find.n} found`) : "none"}</span>` : null}
              ${html`<button type="button" class="field-clear" aria-label="Clear the search" disabled=${(s.search || "") === ""}
                ...${tip((s.search || "") === "" ? "Clear the search (nothing typed)" : "Clear the search")}
                onMouseDown=${(e) => e.preventDefault()} onClick=${(e) => {
                  // Simon (2026-11-29): "In the scene search add a "X" to that the user can clear the search box";
                  // emptied as if typed (the box's own value and the search together), the box keeps the cursor.
                  // Always there, greyed while nothing is typed (Simon: "there's no "X""; greyed, not hidden)
                  const i = e.currentTarget.closest(".field").querySelector("input");
                  Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value").set.call(i, "");
                  i.dispatchEvent(new Event("input", { bubbles: true }));
                  i.focus();
                }}><${Icon} name="x" /></button>`}`} />
          ${find ? html`<${Button} size="xs" kind="ghost" icon="up" label="Previous match" disabled=${!find.n}
              title=${searching ? "Previous match (Shift+Enter)"
                : `Previous line of text (Shift+Enter): every line of every scene in turn (${find.n} lines)`}
              onClick=${() => call("text_scenes.find_step", -1)} />
            <${Button} size="xs" kind="ghost" icon="down" label="Next match" disabled=${!find.n}
              title=${searching ? "Next match (Enter): the next line of text with these words, in this scene or the next one"
                : `Next line of text (Enter): every line of every scene in turn (${find.n} lines). Type words to go through only the lines with them.`}
              onClick=${() => call("text_scenes.find_step", 1)} />` : null}
          <${InfoBadge} text=${s.hint} />
          <${Button} size="sm" icon="left" cls="sc-list-hide" label="Hide the scene list"
            title="Hide the scene list: more room for the preview (the Scenes tab on the left brings it back)"
            onClick=${() => setWide(true)}>Hide<//>
        </div>
        ${(s.scenes || []).length ? null : html`<p class="small muted" style="margin:0">${s.hint}</p>`}
        ${(s.scenes || []).length ? html`<div class="row small muted sc-legend">
          <span class="sc-key" title=${STATE_TIP.same}><span class="sc-dot same"></span>not changed</span>
          <span class="sc-key" title=${STATE_TIP.edited}><span class="sc-dot edited"></span>not written yet</span>
          <span class="sc-key" title=${STATE_TIP.all}><span class="sc-dot all"></span>profile on all</span>
          <span class="sc-key" title=${STATE_TIP.written}><span class="sc-dot written"></span>written to a card</span>
        </div>` : null}
        ${s.edit_list ? html`<${EditList} list=${s.edit_list} t=${s.tree_view} />` : null}
        <div class=${cx("scenes-list-wrap", s.edit_list && "sc-off")} ref=${listRef} ...${tip(tips.list)}>
          <${Table} key=${sceneCols(listW).length} cls="scenes-list" columns=${sceneCols(listW, s)}
            rowClass=${(r) => (r.state ? "sc-" + r.state : "")} rows=${s.scenes || []} rowKey=${(r) => r.d}
            selected=${s.sel} onSelect=${(r) => call("text_scenes.select", r.d)} rowHeight=${30}
            sort=${{ key: (s.sort || {}).col, desc: (s.sort || {}).rev }}
            onSort=${(k) => call("text_scenes.sort_by", k)}
            resizable widths=${sceneWidths} onResize=${(w) => { sceneWidths = w; }} />
        </div>
        ${s.test_on && (s.scenes || []).length ? html`<${LayeredTests} s=${s} onOpen=${(i) => setLayered({ index: i })} />` : null}
        ${layered ? html`<${LayeredDialog} index=${layered.index} onClose=${() => setLayered(null)} />` : null}
      </div>
      <${Divider} k="left" measure=${measureLeft} label="Scene list width" ...${splitProps} />
      <div class="scenes-center" onPointerDown=${editor ? (e) => deselectOnBlank(s.tree_view, e) : null}>
        ${[s.card_note, editor && s.pic_note].filter(Boolean).map((t, i) => html`<div key=${"w" + i}
          class="note warn scenes-warn" role="status"><${Icon} name="warn" /><div class="body-text small">${t}</div></div>`)}
        ${editor && s.mode_layout && s.mode_layout.scene_dir === s.sel ? html`<div class="note scenes-warn scenes-modelay" role="status">
          <${Icon} name="info" /><div class="body-text small grow">Laying out <b>${s.mode_layout.mode}</b>'s ${s.mode_layout.what || "screen"}: drag the
            picture or its words, size them, and Send to back to put it under the HUD's own pictures.
            Saved into the mode as you go${s.mode_layout.under ? " (now under the HUD)" : ""}.</div>
          ${s.mode_layout.laid_out ? html`<${Button} size="xs" kind="ghost" title="Back to where the app places it by itself"
            onClick=${() => call("text_scenes.mode_layout_auto")}>Place automatically<//>` : null}
          <${Button} size="xs" onClick=${() => call("text_scenes.mode_layout_done")}>Done<//></div>` : null}
        <div class=${cx("scenes-stage", zoom.zoom > 1 && "zoomed")} ref=${zoom.ref}
          style=${`--ar:${stage[0] / stage[1]};--z:${zoom.zoom}`}>
          ${s.preparing ? html`<${Preparing} p=${s.preparing} />`
            : editor && s.tree_play ? html`<${TreePlayer} s=${s} onFrame=${setPlayFrame} />`
            : wiping && (s.frames || []).length ? html`<${WipeView} s=${s} />`
            : editor ? html`<${TreeCanvas} s=${s} />` : html`<${Preview} s=${s} tip=${tips.preview} />`}
        </div>
        <div class="scenes-stagebar">
          <${Button} size="sm" cls="sc-list-hide" icon=${wide ? "right" : "left"} label=${wide ? "Show the scene list" : "Hide the scene list"}
            title=${wide ? "Show the scene list" : "Hide the scene list: more room for the preview"}
            onClick=${() => setWide(!wide)}>${wide ? "Show list" : "Hide list"}<//>
          <${ZoomControls} z=${zoom} />
          ${s.preparing || !s.sel ? null : html`<${WipeSwitch} on=${wipeOn} onChange=${setWipeOn} why=${noWipe}
            plain=${editor ? "Edit" : "Preview"}
            plainTip=${editor ? "Shows the scene as you have it. Click a part of it to change it." : "Shows the scene as you have it."}
            wipeTip="Lays your version over the original scene. Drag the line to compare them." />`}
          ${s.preparing ? html`<span class="grow"></span>`
            : editor ? html`<${TreeActions} t=${s.tree_view} /><span class="grow"></span>
              ${s.tree_live ? html`<span class=${cx("chip sm tree-live-chip", s.tree_live.kind === "live" ? "ok" : "warn")}
                title=${s.tree_live.text}><span class="dot"></span>${s.tree_live.kind === "live" ? "Live in the emulator"
                  : s.tree_live.kind === "failed" ? "Emulator not reached" : "Restart the game to see it"}</span>` : null}
              <${InfoBadge} text=${s.caption_full || s.caption} />`
            : html`<span class="small muted ellip grow">${s.caption}</span>
              ${s.caption_full ? html`<${InfoBadge} text=${s.caption_full} />` : null}`}
          ${(s.screens || []).length ? html`<div class="scenes-ctl">
            <span class="lbl">Screen</span>
            <${Select} sm value=${s.screen} options=${s.screens} onChange=${(v) => call("text_scenes.set_screen", v)} />
            <${Button} size="xs" kind="ghost" icon="left" label="Previous screen" onClick=${() => call("text_scenes.step_screen", -1)} />
            <${Button} size="xs" kind="ghost" icon="right" label="Next screen" onClick=${() => call("text_scenes.step_screen", 1)} />
            <${InfoBadge} text=${tips.screen} />
          </div>` : null}
          ${s.animated ? html`<div class="scenes-ctl">
            <span class="lbl">Speed</span>
            <${Select} sm value=${s.fps_choice} options=${s.fps_choices || []} onChange=${(v) => call("text_scenes.set_fps", v)} />
            <${InfoBadge} text=${tips.speed} />
          </div>` : null}
          <div class="scenes-ctl">
            <span class="lbl">Behind</span>
            <${Select} sm value=${s.bg} options=${s.bgs || []} onChange=${(v) => call("text_scenes.set_bg", v)} />
            <${InfoBadge} text=${tips.behind} />
          </div>
        </div>
        <div class="scenes-lookbar">
          <${LookRow} look=${s.look} ns="text_scenes" note=${false} onOpen=${openColors} />
          ${unlock && unlock.offered ? html`<${UnlockBox} themes />` : null}
        </div>
        ${layout ? html`<${LayoutEditor} key=${layout.kind + "\u0000" + layout.text} d=${layout} />` : null}
        ${editor || s.preparing ? null : html`<div class="row scenes-bottom">
          <${ItemPicture} path=${s.thumb} />
          <span class="small muted mono scenes-detail">${s.detail}</span>
        </div>`}
      </div>
      <${Divider} k="right" measure=${measureRight} dir=${-1} label="Inspector width" ...${splitProps} />
      <div class="scenes-inspector" ref=${inspRef}>
        ${editor ? html`<div class=${cx("insp-top", !layersOpen && "insp-top-full")} ref=${topRef} data-play=${s.tree_play ? 1 : 0}
            style=${layersOpen && split.top != null ? `flex:0 0 auto;height:${split.top}px;max-height:calc(100% - 120px)` : ""}>
            <${TreeSide} t=${s.tree_view} play=${s.tree_play} playFrame=${playFrame} openFont=${openFont} from=${s.resize_from}
              find=${s.find} searching=${searching} /></div>
          ${layersOpen ? html`<${Divider} k="top" horizontal measure=${measureTop} label="Selection and Layers" ...${splitProps} />` : null}
          <${TreeTop} s=${s} onMenu=${itemMenu} open=${layersOpen} setOpen=${setLayersOpen} />`
          : s.preparing ? null : html`<${Contents} s=${s} onMenu=${itemMenu} />`}
      </div>
    </div>
  </section>
  ${color ? html`<${ColorDialog} c=${color} onClose=${() => setColor(null)} />` : null}`;
}

// The project was extracted before the scene editor: its scenes are read off the card once
// (text_scenes.py _auto_trees).  This stands where the preview goes until the editor is ready.
function Preparing({ p }) {
  const pct = p.total ? Math.round((100 * p.cur) / p.total) : 0;
  return html`<div class="scenes-preparing" role="status" aria-live="polite">
    <div class="scenes-shimmer skel-sweep"></div>
    <div class="scenes-prep-body">
      <div class="row" style="gap:10px"><${Spinner} /><span class="h2">Getting the scene editor ready</span></div>
      <p class="small muted">This project was extracted before the scene editor existed, so its scenes are being read off the card once (about ten seconds). The list on the left already works.</p>
      <div class="scenes-prep-bar"><${Progress} pct=${pct} busy=${!p.total} /></div>
      <span class="small muted">${p.total ? `Scene ${p.cur} of ${p.total}` : "Opening the card…"}</span>
    </div>
  </div>`;
}

// While a picture is being drawn: the canvas keeps its shape and says so.
function Drawing({ label }) {
  return html`<div class="scenes-drawing" role="status"><div class="scenes-shimmer skel-sweep"></div>
    <span class="row small" style="gap:8px"><${Spinner} />${label || "Drawing the scene…"}</span></div>`;
}

function Contents({ s, onMenu }) {
  const c = s.contents;
  const [open, setOpen] = useState({});
  const listRef = useRef(null);
  const stepped = useRef(null);
  const step = useStepper((id) => call("text_scenes.select_item", id), s.item);
  useEffect(() => { setOpen({}); }, [c && c.path]);
  useEffect(() => {
    // land on a focused line (Show in Scenes…)
    if (!s.item || !listRef.current) return;
    const el = listRef.current.querySelector(`[data-id="${CSS.escape(s.item)}"]`);
    // centred: the list can still shrink a little once the preview lands; an arrow's step
    // only brings the row into view
    if (el) el.scrollIntoView({ block: stepped.current === s.item ? "nearest" : "center" });
  }, [s.item, c && c.path]);
  if (!c) return html`<div class="scenes-contents"><div class="sc-head"><span class="eyebrow">Contents</span></div></div>`;
  const isOpen = (g) => open[g.key] ?? (g.open || (s.item && g.items.some((it) => it.id === s.item)));
  const onKey = (e) => {
    if (!listArrow(e)) return;
    e.preventDefault();
    const ids = c.groups.flatMap((g) => (isOpen(g) ? g.items.filter((it) => it.id).map((it) => it.id) : []));
    const at = step.from(ids);
    const next = stepRow(ids, at, e.key);
    if (next == null || next === at) return;
    // a group open only for the row in it stays open as the arrows leave it
    const g = c.groups.find((x) => open[x.key] == null && x.items.some((it) => it.id === at));
    if (g) setOpen({ ...open, [g.key]: true });
    stepped.current = next;
    step.go(next);
  };
  return html`<div class="scenes-contents" ref=${listRef} role="tree" aria-label="Contents" tabindex="0" onKeyDown=${onKey}>
    <div class="sc-head"><span class="eyebrow">Contents</span></div>
    ${c.groups.map((g) => {
      const opened = isOpen(g);
      return html`<div class="sc-group" key=${g.key}>
        <button type="button" class="sc-gh" onClick=${() => setOpen({ ...open, [g.key]: !opened })}>
          <${Twist} open=${opened} />${g.title}</button>
        ${opened ? g.items.map((it, n) => html`<div key=${it.id || g.key + n} data-id=${it.id || ""}
            class=${cx("sc-item", "ct-item", it.id && s.item === it.id && "sel", !it.id && "note")}
            onClick=${(e) => {
              if (!it.id) return;
              if (s.item !== it.id) growFrom("scenes", e.currentTarget.querySelector(".sc-pic img"), e);
              call("text_scenes.select_item", it.id);
            }}
            onDblClick=${() => it.id && call("text_scenes.activate", it.id)}
            onContextMenu=${(e) => { e.preventDefault(); onMenu(it, e); }}
            ...${tip({ head: it.text, lines: [it.info] })}>
          ${it.thumb ? html`<span class="sc-pic"><img src=${thumbUrl(it.thumb, 22, 22, it.tv)} alt="" loading="lazy" decoding="async" /></span>`
            : it.swatch ? html`<span class="swatch sc-sw" style=${`background:${it.swatch}`}></span>` : html`<span></span>`}
          <span class="sc-t ellip notr">${it.text}</span>
        </div>`) : null}
      </div>`;
    })}
  </div>`;
}

// The picture of the item picked in Contents, grown out of its row's thumbnail (core/morph.js).
function ItemPicture({ path }) {
  const ref = useRef(null);
  const src = path ? mediaUrl(path) : "";
  const [shown, setShown] = useState(src);
  useLayoutEffect(() => {
    if (src === shown) return;
    arrive("scenes", () => {
      const im = ref.current && ref.current.querySelector("img");
      return im && im.getAttribute("src") === src ? im : null;
    }, () => setShown(src));
  }, [src]);
  return html`<div class="thumb scenes-thumb" ref=${ref}>${shown ? html`<img src=${shown} alt="" />` : null}</div>`;
}

function Preview({ s, tip: help }) {
  const frames = s.frames || [];
  const [i, setI] = useState(0);
  useEffect(() => {
    setI(0);
    if (frames.length < 2) return undefined;
    const ms = Math.max(10, Math.round(1000 / Math.max(1, Number(s.fps) || 12)));
    const t = setInterval(() => setI((n) => (n + 1) % frames.length), ms);
    return () => clearInterval(t);
  }, [frames, s.fps]);
  return html`<div class="scenes-canvas" style=${`background:${s.bg_rgb || "#101014"}`} ...${tip(help)}>
    ${frames.length ? frames.map((p, n) => html`<img key=${p} src=${mediaUrl(p)} alt="" style=${n === i ? "" : "display:none"} />`)
      : s.canvas_msg === "drawing…" ? html`<${Drawing} />` : html`<span class="scenes-msg">${s.canvas_msg}</span>`}
  </div>`;
}

function ColorDialog({ c, onClose }) {
  const [v, setV] = useState(c.start || "#ffffff");
  const ok = () => { onClose(); call("text_scenes.set_color", c.text, v); };
  return html`<${Modal} title=${c.title} onClose=${onClose}
      footer=${html`<${Button} onClick=${onClose}>Cancel<//><${Button} kind="primary" onClick=${ok}>OK<//>`}>
    <div class="row" style="gap:14px">
      <input type="color" class="scenes-color" value=${v} onInput=${(e) => setV(e.target.value)} aria-label="Color" />
      <span class="mono">${v}</span>
    </div>
  <//>`;
}

// Move… / Font size… (Tk's small _LayoutDialog): the fields sit in a strip
// right under the preview while the edit is live, so the preview they drive
// is never covered.  Every change redraws the preview; Apply (or Enter)
// records it, Cancel (or Escape) puts the preview back.
function LayoutEditor({ d }) {
  const move = d.kind === "move";
  const [vals, setVals] = useState(move ? { dx: d.dx, dy: d.dy } : { size: String(d.size) });
  const [px, setPx] = useState("");
  const first = useRef(null);
  useEffect(() => {
    call("text_scenes.layout_px", vals).then((t) => setPx(t || ""));
    if (first.current) { first.current.focus(); first.current.select(); }
  }, []);
  const change = (k, v) => {
    const next = { ...vals, [k]: v };
    setVals(next);
    call("text_scenes.layout_preview", next).then((t) => { if (typeof t === "string") setPx(t); });
  };
  const apply = () => call("text_scenes.layout_done", vals);
  const cancel = () => call("text_scenes.layout_done", null);
  const onKey = (e) => {
    if (e.key === "Enter") { e.preventDefault(); apply(); }
    else if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); cancel(); }
  };
  const num = (k, label, min, max, step, n) => html`
    <label class="lbl nw" for=${"ly-" + k}>${label}</label>
    <div class="field sm scenes-ly-f"><input id=${"ly-" + k} ref=${n === 0 ? first : undefined} type="number"
      min=${min} max=${max} step=${step} value=${vals[k]} onInput=${(e) => change(k, e.target.value)} /></div>`;
  return html`<section class="scenes-edit" role="group" aria-label=${d.title} onKeyDown=${onKey}>
    <span class="scenes-edit-t ellip" title=${d.title}>${d.title}</span>
    ${move ? [num("dx", "Right (px):", -4096, 4096, 1, 0), num("dy", "Down (px):", -4096, 4096, 1, 1)]
      : [num("size", "Size (%):", 25, 400, 5, 0), html`<span class="small nw">${px}</span>`]}
    <span class="grow"></span>
    <${Button} size="sm" kind="primary" onClick=${apply}>Apply<//>
    <${Button} size="sm" onClick=${cancel}>Cancel<//>
    <span class="small muted scenes-edit-n">${move ? "Negative moves the line left / up."
      : "Every line this scene draws with the same font at this size changes with it."}</span>
  </section>`;
}


// ---------------------------------------------------------------------------------------------
// PAD-251: the scene EDITOR (webui/text_scenes_tree.py).  The scene is drawn from its tree, as
// the machine draws it; every picture and line of text on the canvas can be picked, dragged,
// resized from a corner, nudged with the arrow keys, tinted, hidden, re-layered or removed.
// ---------------------------------------------------------------------------------------------
function inPoly(pts, x, y) {
  let inside = false;
  for (let i = 0, j = pts.length - 1; i < pts.length; j = i++) {
    const [xi, yi] = pts[i], [xj, yj] = pts[j];
    if ((yi > y) !== (yj > y) && x < ((xj - xi) * (y - yi)) / (yj - yi) + xi) inside = !inside;
  }
  return inside;
}

// PAD-512 (DragonRR): a click goes through a picture where it is clear to what is drawn under
// it (a full-screen picture of the score panel on top of a mode's screen took every click
// meant for its title).  *see* is the server's grid of the picture (tree_see): one bit per
// cell, set where it shows.
const seeBits = new Map();
export function clearAt(h, see, x, y) {
  const m = h.img && see ? see[h.img] : null;
  if (!m) return false;
  const [p0, p1, , p3] = h.pts;
  const ex = p1[0] - p0[0], ey = p1[1] - p0[1], fx = p3[0] - p0[0], fy = p3[1] - p0[1];
  const det = ex * fy - fx * ey;
  if (Math.abs(det) < 1e-9) return false;
  const dx = x - p0[0], dy = y - p0[1];
  const u = (dx * fy - fx * dy) / det, v = (ex * dy - ey * dx) / det;
  const col = Math.min(m.c - 1, Math.max(0, Math.floor((u * m.w) / m.s)));
  const row = Math.min(Math.ceil(m.h / m.s) - 1, Math.max(0, Math.floor((v * m.h) / m.s)));
  let bits = seeBits.get(m.b);
  if (!bits) {
    if (seeBits.size > 400) seeBits.clear();
    bits = Uint8Array.from(atob(m.b), (ch) => ch.charCodeAt(0));
    seeBits.set(m.b, bits);
  }
  const i = row * m.c + col;
  return !((bits[i >> 3] >> (7 - (i & 7))) & 1);
}

// PAD-515 (DragonRR): what the game does to a box as it plays, which colors its outline on the
// preview: "filled" (teal) the game fills its words in (PAD-485), "painted" (violet) the game
// paints its colors (PAD-507), "" anything else.  *h* is an outline, a layer or the selection.
// An outline shows only under the mouse and on the selection, the same for every kind.
export const outlineKind = (h) => (!h ? "" : h.filled ? "filled" : h.painted || h.game_colors ? "painted" : "");

// PAD-447 (DragonRR): a click whose mouse jiggles a pixel or two picks a picture or a line of
// text without moving it.  A press moves, resizes or scales nothing until the pointer has gone
// DRAG_SLOP px on the screen from where it went down; from then on it follows the pointer from
// that spot, so what was grabbed stays under it.  *d* is the drag from the press (sx, sy: where
// it went down on the screen; x0, y0: in stage units), (sx, sy) the pointer on the screen and
// (x, y) in stage units; the same *d* back means it has not started.
export const DRAG_SLOP = 5;
export function dragTo(d, sx, sy, x, y) {
  if (!d.go && Math.hypot(sx - d.sx, sy - d.sy) < DRAG_SLOP) return d;
  if (d.mode === "move") return { ...d, go: true, dx: x - d.x0, dy: y - d.y0 };
  // a text's box: the corner picked moves as the pointer does (it was only near the pointer)
  if (d.mode === "box") return { ...d, go: true, x: d.mx + x - d.x0, y: d.my + y - d.y0 };
  return { ...d, go: true, f: Math.max(0.05, Math.hypot(x - d.cx, y - d.cy) / d.d0) };
}

// PAD-1014 (DragonRR): snapping, as drawing programs do it.  Snap to grid puts what is dragged
// on a grid of *size* glass px; Snap to other parts pulls its edges and middle onto the edges and
// middles of the other pictures and lines of text in the scene (and the screen's), when they
// come within SNAP_PX screen px, a guide line showing where.  *handle* is the point of what is
// dragged that snaps: "auto" (any of its edges or its middle; the grid takes the top-left
// corner) or one of the nine of SNAP_HANDLES.  Alt held down while dragging places it freely.
// A corner dragged to resize snaps the same way.  Kept for the next session (per viewer).
export const SNAP_PX = 8;
export const SNAP_SIZES = [2, 4, 5, 8, 10, 16, 20, 25, 32, 50, 64, 100];
export const SNAP_HANDLES = [["tl", "Top left"], ["tc", "Top middle"], ["tr", "Top right"],
  ["ml", "Middle left"], ["mc", "Middle"], ["mr", "Middle right"],
  ["bl", "Bottom left"], ["bc", "Bottom middle"], ["br", "Bottom right"]];
const SNAP_KEY = "pad.scenes.snap";
const SNAP_DEFAULT = { grid: false, size: 10, objects: false, handle: "auto" };
let snapNow = (() => {
  try { return { ...SNAP_DEFAULT, ...(JSON.parse(localStorage.getItem(SNAP_KEY) || "{}") || {}) }; }
  catch (e) { return { ...SNAP_DEFAULT }; }
})();
const snapSubs = new Set();
function setSnap(ch) {
  snapNow = { ...snapNow, ...ch };
  try { localStorage.setItem(SNAP_KEY, JSON.stringify(snapNow)); } catch (e) { /* not kept */ }
  snapSubs.forEach((f) => f(snapNow));
}
function useSnap() {
  const [v, setV] = useState(snapNow);
  useEffect(() => { snapSubs.add(setV); return () => { snapSubs.delete(setV); }; }, []);
  return v;
}
// a handle as fractions of the box across and down
const handleAt = (h) => [{ l: 0, c: 0.5, r: 1 }[h[1]], { t: 0, m: 0.5, b: 1 }[h[0]]];
// PAD-1211: a part's box on the glass as it is (props.box), else the rounded one shown
export const exactBox = (p) => (p.box ? { x: p.box[0], y: p.box[1], w: p.box[2], h: p.box[3] }
  : { x: p.x, y: p.y, w: p.w, h: p.h });
// a move kept to a thousandth of a pixel (what the edits keep)
export const r3 = (v) => Math.round(v * 1000) / 1000;
// the box round a set of outline points
export function boxOfPts(pts) {
  let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
  for (const [x, y] of pts) { x0 = Math.min(x0, x); y0 = Math.min(y0, y); x1 = Math.max(x1, x); y1 = Math.max(y1, y); }
  return { x: x0, y: y0, w: x1 - x0, h: y1 - y0 };
}
// the lines a part snaps onto, across (xs) and down (ys): the screen's edges and middle, and
// each other part's (o.others: boxes)
function snapLines(o) {
  const xs = [0, o.W / 2, o.W], ys = [0, o.H / 2, o.H];
  for (const b of o.others || []) { xs.push(b.x, b.x + b.w / 2, b.x + b.w); ys.push(b.y, b.y + b.h / 2, b.y + b.h); }
  return [xs, ys];
}
// one way (across or down): pts are where the snapping points are now -> {d, line, hit}: how
// far to move them, the guide (null: on the grid, or not snapped) and whether it snapped at all.
// The nearest line within tol wins over the grid; the grid takes pts[0].
function snapAxis(pts, lines, o) {
  let best = null;
  if (o.objects) {
    for (const p of pts) {
      for (const l of lines) {
        const d = l - p;
        if (Math.abs(d) <= o.tol && (!best || Math.abs(d) < Math.abs(best.d))) best = { d, line: l, hit: true };
      }
    }
  }
  if (best) return best;
  if (o.grid && o.size > 0) return { d: Math.round(pts[0] / o.size) * o.size - pts[0], line: null, hit: true };
  return { d: 0, line: null, hit: false };
}
const guidesOf = (sx, sy) => [...(sx.line != null ? [{ x: sx.line }] : []), ...(sy.line != null ? [{ y: sy.line }] : [])];
// a part (box *b*) moved by (dx, dy) -> the move snapped, its guides, and which ways it
// snapped ([across, down]: the drop keeps those exact, PAD-1211)
export function snapMove(b, dx, dy, o) {
  const [fx, fy] = o.handle && o.handle !== "auto" ? handleAt(o.handle).map((f) => [f]) : [[0, 0.5, 1], [0, 0.5, 1]];
  const [xs, ys] = snapLines(o);
  const sx = snapAxis(fx.map((f) => b.x + b.w * f + dx), xs, o);
  const sy = snapAxis(fy.map((f) => b.y + b.h * f + dy), ys, o);
  return { dx: dx + sx.d, dy: dy + sy.d, guides: guidesOf(sx, sy), snapped: [sx.hit, sy.hit] };
}
// a corner dragged to (x, y) -> where it snaps
export function snapPoint(x, y, o) {
  const [xs, ys] = snapLines(o);
  const sx = snapAxis([x], xs, o), sy = snapAxis([y], ys, o);
  return { x: x + sx.d, y: y + sy.d, guides: guidesOf(sx, sy), snapped: [sx.hit, sy.hit] };
}
// a picture scaled by *f* about (cx, cy) from its corner (kx, ky): the size that puts that
// corner on the nearest line (across or down, whichever is nearer), else on the grid
export function snapScale(c, k, f, o) {
  const [xs, ys] = snapLines(o);
  const tries = [];
  for (const [i, lines] of [[0, xs], [1, ys]]) {
    const span = k[i] - c[i];
    if (Math.abs(span) < 1) continue;
    const s = snapAxis([c[i] + span * f], lines, o);
    if (s.d) tries.push({ ...s, i, f: f + s.d / span });
  }
  // a part's line before the grid, then the nearer
  tries.sort((a, b) => (a.line == null) - (b.line == null) || Math.abs(a.d) - Math.abs(b.d));
  const t = tries.find((q) => q.f >= 0.05);
  if (!t) return { f, guides: [] };
  return { f: t.f, guides: t.line == null ? [] : [t.i ? { y: t.line } : { x: t.line }] };
}
// a drag (dragTo's) with the snapping *o* put on it; o null: none
export function snapDrag(d, o) {
  if (!d.go) return d;
  if (!o || (!o.grid && !o.objects)) return d.guides || d.snapped ? { ...d, guides: null, snapped: null } : d;
  if (d.mode === "move" && d.b) {
    const s = snapMove(d.b, d.dx, d.dy, o);
    return { ...d, dx: s.dx, dy: s.dy, guides: s.guides, snapped: s.snapped };
  }
  if (d.mode === "box") { const s = snapPoint(d.x, d.y, o); return { ...d, x: s.x, y: s.y, guides: s.guides, snapped: s.snapped }; }
  if (d.mode === "scale" && d.kx != null) {
    const s = snapScale([d.cx, d.cy], [d.kx, d.ky], d.f, o);
    return { ...d, f: s.f, guides: s.guides };
  }
  return d;
}

// The Snap menu under the preview
function SnapButton() {
  const sn = useSnap();
  const on = sn.grid || sn.objects;
  const hName = (SNAP_HANDLES.find(([k]) => k === sn.handle) || [0, "Auto"])[1];
  return html`<${Button} size="sm" kind="ghost" iconRight="down" cls=${cx("tree-snap", on && "on")}
    title=${{ head: on ? "Snapping is on" : "Snapping is off",
      lines: ["Snap to a grid, or to the edges and middles of the other parts, as you drag a part or a corner.",
        ["Alt", "held while dragging places it freely"]] }}
    onClick=${(e) => openMenu(e.currentTarget, [
      { label: "Snap to grid", checked: !!sn.grid, onClick: () => setSnap({ grid: !sn.grid }),
        title: "Drop what you drag on a grid (drawn on the preview while this is on): its top-left corner, or the point picked under Snap with" },
      { label: `Grid size: ${sn.size} px`, submenu: SNAP_SIZES.map((v) => ({ label: `${v} px`, checked: v === sn.size,
        onClick: () => setSnap({ size: v, grid: true }) })) },
      { sep: true },
      { label: "Snap to other parts", checked: !!sn.objects, onClick: () => setSnap({ objects: !sn.objects }),
        title: "Pull what you drag onto the edges and middles of the other pictures and lines of text, and of the screen, when it comes near; a line shows where" },
      { label: `Snap with: ${hName}`, submenu: [
        { label: "Auto (any edge or the middle)", checked: sn.handle === "auto", onClick: () => setSnap({ handle: "auto" }),
          title: "Whichever of its edges or its middle is nearest a line snaps onto it. On the grid, its top-left corner." },
        { sep: true },
        ...SNAP_HANDLES.map(([k, label]) => ({ label, checked: sn.handle === k, onClick: () => setSnap({ handle: k }),
          title: `Only its ${label.toLowerCase()} point snaps, onto any edge or middle of the others (or the grid). It shows as a dot on the selection.` }))] },
    ])}>Snap${on ? html`<span class="tree-snap-dot"></span>` : null}<//>`;
}

const LAYERS_OPEN_KEY = "pad.scenes.layers_open";
function TreeTop({ s, onMenu, open = true, setOpen }) {
  const [view, setView] = useState("layers");
  return html`<div class=${cx("scenes-top tree-panel tree-layers-panel", !open && "shut")}>
    <div class="sc-views">
    <${Button} size="xs" icon=${open ? "up" : "down"} cls="sc-views-open"
      title=${open ? "Give the room to the selection above first: the list keeps what it leaves, never less than two lines" : "Show the whole list"}
      onClick=${() => setOpen && setOpen(!open)}>${open ? "Less" : "More"}<//>
    <${Seg} value=${view} onChange=${setView} options=${[
      { value: "layers", label: html`<${Icon} name="scenes" />Layers`,
        title: "Every part of the scene, in the order it is drawn: pick, hide or edit them" },
      { value: "contents", label: html`<${Icon} name="list" />Contents`,
        title: "The pictures, fonts and text this scene uses: click one to pick it on the preview, double-click it to find it on its own tab" }]} />
    </div>
    ${view === "layers" ? html`<${TreeLayers} t=${s.tree_view} />` : html`<${Contents} s=${s} onMenu=${onMenu} />`}
  </div>`;
}

// Ctrl (Cmd on a Mac) adds a layer to the selection or takes it out; Shift selects a run of
// them in the Layers list (PAD-279).
const pickHow = (e, range) => (range && e.shiftKey ? "range" : e.ctrlKey || e.metaKey || e.shiftKey ? "add" : "");

// PAD-508 (DragonRR): Up and Down in the Layers and Contents lists pick the row above or below,
// as they do in every other list; they only scrolled the list, like the mouse wheel.  ids: the
// rows in list order; at: the row the arrows are on.  -> the row to pick, or null (not an
// arrow, nothing above the top or below the bottom).  With no row picked yet, the first.
export function stepRow(ids, at, key) {
  if ((key !== "ArrowDown" && key !== "ArrowUp") || !ids.length) return null;
  const i = at == null ? -1 : ids.indexOf(at);
  if (i < 0) return ids[0];
  const j = key === "ArrowDown" ? i + 1 : i - 1;
  return j >= 0 && j < ids.length ? ids[j] : null;
}
// One pick on its way to Python at a time: an arrow held down sends the row it has got to
// once the pick before is answered, not a redraw of the preview per key repeat.  from(ids,
// sel) is the row the arrows are on: the last one asked for until Python's selection moves.
export function useStepper(send, sel) {
  const st = useRef({ busy: false, at: null, next: null });
  useEffect(() => { if (!st.current.busy) st.current.at = null; }, [sel]);
  const go = (...args) => {
    const s = st.current;
    s.at = args[0];
    if (s.busy) { s.next = args; return; }
    s.busy = true;
    const run = (a) => Promise.resolve(send(...a)).finally(() => {
      const q = s.next;
      s.next = null;
      if (q) run(q); else s.busy = false;
    });
    run(args);
  };
  const from = (ids) => (st.current.at != null && ids.includes(st.current.at) ? st.current.at : sel);
  return { go, from };
}
// the list's own arrow keys; a modifier other than Shift, or a box being typed in, is left alone
const listArrow = (e) => (e.key === "ArrowDown" || e.key === "ArrowUp") && !e.altKey && !e.ctrlKey && !e.metaKey
  && !(e.target && e.target.closest && e.target.closest("input, textarea, select"));

// PAD-294 (DragonRR): a plain click on the empty room around the picture, or below the rows
// in Layers, drops the selection (a selected layer is drawn on top until then).  A click on
// a control, the picture itself or a scrollbar is left alone.
const BLANK_SKIP = ".tree-canvas, .sc-item, button, input, select, textarea, a, label, [role=button], [role=listbox], .field, .scenes-edit";
function deselectOnBlank(t, e) {
  if (!t || e.button !== 0 || pickHow(e, false) || (t.sel == null && !(t.sels || []).length)) return;
  const el = e.target;
  if (!el || !el.closest || el.closest(BLANK_SKIP)) return;
  const r = el.getBoundingClientRect();
  const k = (r.width ? el.offsetWidth / r.width : 1) || 1;       // the app can be zoomed
  if ((e.clientX - r.left) * k > el.clientLeft + el.clientWidth
      || (e.clientY - r.top) * k > el.clientTop + el.clientHeight) return;
  call("text_scenes.tree_select", null);
}

// PAD-293 (DragonRR): as in Photoshop or Fusion, a layer's eye is the preview only - it never
// changes the card - and Alt+click on it shows that layer alone.  Hiding a layer in the game
// is its own mark (the card at the row's end, like Fusion's Suppress): the row is struck
// through and reads "hidden in game", and its eye shuts with it (PAD-407: a hidden name still
// drawn over its replacement read as a bug); the eye can open it here again.  Every tooltip in a row
// is the page's own (tip()), never a title="": the browser's would come up late beside it.
// PAD-485: where a filled box's T goes: the game's line, else the mode's lines (in:<mode>)
const filledJump = (f) => f.line ? "prog::" + f.line : "mode::" + ((f.modes || [])[0] || "");
const eyeTip = (l, solo) => ({
  head: solo === l.id ? "Preview: shown alone" : l.view_off ? "Preview: hidden"
    : l.state_off ? "Preview: off (its part shows another look)" : l.shown ? "Preview: turned on here" : "Preview: shown",
  lines: [
    ["Click", l.view_off ? "show it here again" : l.state_off ? "turn it on here" : l.shown ? "turn it back off"
      : "hide it here, to see or reach what is under it"],
    ["Alt+click", solo === l.id ? "bring the other layers back" : "show only this layer"],
    ["H", "hide or show the selected layers"],
    ["Ctrl+Z", "take an eye click back, as any edit"],
    "The game is not changed.",
  ] });
// PAD-535 (DragonRR: "no real indication items have deleted status"): every row says whether
// it is in the game, a green tick or a red stop sign at its end; with several rows selected a
// click on one of theirs sets them all
const gameTip = (l, n) => ({
  head: l.hidden ? "Hidden in the game (deleted)" : "In the game",
  lines: l.hidden ? [
    // PAD-535: hidden by an earlier Write on the card this project was extracted from
    l.baked ? "The card this project was extracted from already has it hidden: an earlier Write hid it, so the game's own scene never draws it now. Nothing is lost: it stays in the scene, since the game's code still looks for it."
      : "Write leaves it out of the card, so the machine never draws it. Nothing is lost: it stays in the scene, since the game's code still looks for it.",
    ["Click", n > 1 ? `put the ${n} selected layers back in the game (and in the preview)` : "put it back in the game (and in the preview)"],
    l.view_off ? "Its eye is shut too; open the eye to see it here anyway." : "Its eye is open, so the preview still shows it.",
  ] : [
    l.baked ? "Put back: the card this project was extracted from had it hidden by an earlier Write, and Write shows it again whenever the game shows its group."
      : "Write puts it on the card, so the machine draws it.",
    ["Click", n > 1 ? `hide the ${n} selected layers in the game and in the preview` : "hide it in the game (Write leaves it out of the card) and in the preview"],
    ["Delete", "hide it in the game and the preview, after asking"],
    `The eye on its own hides it here only.${l.part_off ? " It shows only when the look it sits in is on." : ""}`,
  ] });
const gameMarkIds = (t, l) => {
  const sels = t.sels || [];
  return sels.includes(l.id) && sels.length > 1 ? sels : [l.id];
};
// PAD-451 (DragonRR): a line in a font whose letters carry their own colors (c.art) has a
// palette of its own: the Write gives it its own copy of the font.  What that means, and how
// to reach every line in the font at once (its pictures, on the Images tab)
const artLines = (c) => {
  if (!c.art) return [];
  const name = c.font || "its font";
  const n = (c.font_pictures || []).length;
  const pics = n > 1 ? `its ${n} pictures` : "its picture";
  return [
    c.on ? `Its letters carry their own colors (${name}): when you build, this line gets its own copy of that font with the color profile in it, so the other lines in ${name} keep their look.`
      : `Its letters carry their own colors (${name}): attached, this line gets its own copy of that font, so only this line changes.`,
    c.font_on ? `Its font's pictures have the color profile attached on the Images tab, so every line in ${name} is corrected, this one too.`
      : `To correct every line in ${name} at once${c.scenes > 1 ? ` (${c.scenes} scenes)` : ""}, attach the profile to ${pics} on the Images tab.`,
  ];
};
// PAD-312: a picture's colour switch - the individual files profile baked into it (green), its
// own colours (red), or the game's own picture, which has no switch (blue lock) until the
// advanced box beside Preview colors unlocks it (PAD-344; moved there in PAD-349)
const colorTip = (l, cs) => {
  const c = l.color || {};
  // PAD-514: a line with a color of its own (the Font bar's) is drawn in it, profile or not
  if (c.line && c.own_colour) return { head: `Its own color: ${c.own_colour}`, lines: [
    "Set in the Font bar: this line is drawn in exactly this color, in the preview and on the machine, so the color profile does not change it.",
    c.on || c.font_on ? "Its color profile switch stays as it was; it counts again once Default in the Font bar takes the line's own color off." : null,
    "Open the Font bar on this line to change it, or Default to take it off." ] };
  if (c.locked && c.line) return { head: "Color: the game's own line of text", lines: [
    "Stern made its colors for the machine's screen, so the individual files profile is not offered on it.",
    ...artLines(c),
    "Open the Text padlock (Advanced, beside Preview colors) to give it a palette too. A line you add has one already." ] };
  if (c.locked) return { head: "Color: the game's own picture", lines: [
    "Stern made it for the machine's screen, so the individual files profile is not offered on it.",
    "Replace it on the Images tab to correct a picture of your own, or open the Images padlock (Advanced, beside Preview colors)." ] };
  // PAD-471 (DragonRR: "all the palette icons are red as if no profile assigned"): a line its
  // font's pictures correct is green too, with the link; a click there says where it comes from
  if (c.line && c.font_on && !c.on) return { head: "Color profile attached through its font", lines: [
    ...artLines(c),
    layerProfile(l, cs),
    ["Click", "see where it comes from: this line cannot be left out on its own, since every line in its font shares those pictures"],
    "Open Colors with the layer selected to give it a profile of its own." ] };
  if (c.line) return { head: c.on ? "Color profile attached to this line" : "No color profile attached to this line", lines: [
    ...artLines(c),
    layerProfile(l, cs),
    ["Click", c.on ? (c.font_on ? "detach its own color profile (its font's pictures still correct it)" : "detach the color profile")
      : "attach the color profile"],
    c.on ? `Its color profile is baked into ${c.art ? "its copy of the font" : "the color it is drawn in"} when you build; the preview shows it. Open Colors with the layer selected to give it one of its own.`
      : "It goes on the card in its own colors.",
    c.stock ? "The game's own line, unlocked: corrected from its own color when you build, so never twice."
      : "Set for this line." ] };
  return { head: c.on ? "Color profile attached to this file" : "No color profile attached to this file", lines: [
    layerProfile(l, cs),
    ["Click", c.on ? "detach the color profile" : "attach the color profile"],
    c.on ? "Its color profile is baked into this picture when you build; the preview shows it. Open Colors with the layer selected to give it one of its own."
      : "It goes on the card as it is.",
    c.stock ? "The game's own picture, unlocked: corrected from its original when you build, so never twice."
      : c.own ? "Set for this picture." : c.on ? "Attached by the old Every replaced picture box, still ticked in this project." : null ] };
};
const UNLOCK_TIP = { head: "Advanced: the Images and Text padlocks", lines: [
  "Locked (closed padlock): the original extracted images and the game's own lines of text are locked (blue lock), so the individual files profile is never applied to them twice by accident. Pictures you replaced or added, and lines you added, are not locked.",
  "Unlocked (open padlock): each extracted image and line of text gets a red / green palette too, whatever is drawn in it now. A green one has the color profile attached: a picture is corrected from its original extracted copy, a line of text from its own color, when you build.",
  "The same padlocks as on the Images tab. Closing one locks them again as they were." ] };
// PAD-368: the profile a layer's picture has (null for a layer with no colour switch);
// PAD-369: a {profile} line, drawn in the one color every tooltip gives it (core/ui.js)
export const layerProfile = (l, cs) => {
  const c = l.color;
  if (!c) return null;
  // PAD-471: a line its font's pictures correct has their profile
  if (c.font_on && !c.on && !c.locked) {
    return { profile: ((cs.own_names || {}).images || {})[(c.font_pictures || [])[0]] || cs.asset_name || "Recommended" };
  }
  if (c.locked || !c.on) return { profile: "None" };
  return { profile: ((cs.own_names || {})[c.kind || "images"] || {})[c.rel] || cs.asset_name || "Recommended" };
};
// PAD-485 (DragonRR: "some kind of alert that this item in scenes is subject to being
// replaced by text"): a box the game fills in as it plays - its own words are a stand-in for a
// game-program line (GIGAN JACKPOT for the game's GIGAN JACKPOT!), or a mode's code names it
// with this screen (a battle's award box) - is marked, says so, and its T goes to that line
export const filledLines = (f) => {
  if (!f) return [];
  const who = (f.modes || []).join(", ");
  return [
    f.line ? `The game fills this box in as it plays, with its own line: ${f.line}${who ? ` (${who})` : ""}. The words here are a stand-in; the game's line is what the machine shows.`
      : who ? `The game fills this box in as it plays, during ${who}. The words here are a stand-in; the game's own line is what the machine shows.`
        // PAD-513: a box the game names (or a placeholder: XXX,XXX,XXX, 00) with no line or mode to name
        : "The game fills this box in as it plays with words of its own: a score, a count, a name or one of its lines. The words here are a stand-in.",
    "Its size, place and font set here hold for whatever the game puts in it.",
  ];
};
const filledTip = (f) => ({ head: "Filled in by the game", lines: [
  ...filledLines(f),
  f.line ? ["T", "find the game's line on the Replace Text tab"]
    : (f.modes || []).length ? ["T", "list that mode's lines on the Replace Text tab"] : null ] });
// PAD-531 (DragonRR: "multiple icons in each of the three locations and it is hard to know
// why"): a layer drawn in only some looks of a switchable part (the map's Bridge: Loop, Select,
// Destroyed) names them on its row, and the Selected panel can show that look
const lookLine = (k) => `Part of ${k.part_name}'s ${k.looks.join(" and ")} ${k.looks.length > 1 ? "looks" : "look"}. The game's code picks which look shows; its other looks sit in the same place.`;
// Simon (2026-11-20): the Selected box's look note was "FAR too long" - one short line, folded like Switchable parts
const lookShort = (k) => `Part of ${k.part_name} · ${k.looks.length} ${k.looks.length === 1 ? "look" : "looks"}`;
function LookNote({ k }) {
  if (!k) return null;
  const back = k.shown && k.pinned != null;
  return html`<details class="tree-states tree-look">
    <summary title=${`${lookLine(k)} Click to show or hide more.`}>
      <span class="small ellip grow">${lookShort(k)}</span>
    </summary>
    <div class="small muted tree-states-hint">${lookLine(k)}</div>
    ${k.shown && !back ? null : html`<div class="tree-row"><${Button} size="xs" icon=${back ? "undo" : "eye"}
      title=${back ? `Put ${k.part_name} back as it rests (Switchable parts)` : `Show ${k.part_name} at ${k.looks[0]} in the preview (Switchable parts); the card is not changed`}
      onClick=${() => call("text_scenes.tree_state", k.part, back ? "" : k.frame)}>${back ? "As it rests" : "Show this look"}<//></div>`}
  </details>`;
}
// PAD-1278 (DragonRR): an added picture animated. When it shows (all the time, between two
// frames with a fade, or as one of the game's layers does), a pulse, and pictures in turn.
// The pulse and the pictures loop as long as the picture shows, the scene resting included.
function AnimBox({ p }) {
  const a = p.anim;
  if (!a) return null;
  const fps = a.fps || 30;
  const mode = a.follow != null ? "follow" : (a.start || a.end || a.fade_in || a.fade_out) ? "frames" : "always";
  const set = (patch) => {
    const next = { ...a, ...patch };
    delete next.fps;
    delete next.images;
    call("text_scenes.tree_anim", p.id, next);
  };
  const secs = (n) => (n ? ` (${(n / fps).toFixed(n / fps < 10 ? 1 : 0)} s)` : "");
  const numIn = (label, key, title, min = 1, max = 99999) => html`<label class="tree-num" ...${tip(title)}>
    <span class="lbl">${label}</span>
    <div class="field sm"><input type="number" min=${min} max=${max} value=${a[key] ?? ""}
      onChange=${(e) => set({ [key]: e.target.value === "" ? null : e.target.value })} /></div>
  </label>`;
  const choices = [{ value: "", label: "Pick a layer of the game..." }].concat(
    (p.follow_choices || []).map((c) => ({ value: String(c.id), label: c.words ? `${c.name}: ${c.words}` : c.name })));
  const imgs = a.images || [];
  return html`<div class="tree-anim" id="ts-anim">
    <span class="eyebrow">Animation</span>
    <div class="tree-row">
      <span class="lbl">Shows</span>
      <${Select} sm value=${mode} title="When the picture is on the glass: all the time, between two frames of the scene (with a fade in and out if you like), or exactly when one of the game's own layers is, fading as it fades"
        options=${[{ value: "always", label: "All the time" }, { value: "frames", label: "Between frames" }, { value: "follow", label: "Like a layer of the game" }]}
        onChange=${(v) => set(v === "always" ? { follow: null, start: null, end: null, fade_in: null, fade_out: null }
          : v === "frames" ? { follow: null, start: a.start || 1, fade_in: a.fade_in || Math.round(fps / 2) }
          : { start: null, end: null, fade_in: null, fade_out: null, follow: (p.follow_choices || [])[0] ? p.follow_choices[0].id : null })} />
    </div>
    ${mode === "frames" ? html`<div class="tree-row tree-anim-nums">
      ${numIn("From", "start", "The frame of the scene it comes on at (the Frame box above counts them)")}
      ${numIn("To", "end", "The last frame it shows on; empty: to the end of the scene, and on while the scene rests")}
      ${numIn("Fade in", "fade_in", `Frames it takes to fade in, from nothing to full (${fps} frames = 1 second)`, 0)}
      ${numIn("Fade out", "fade_out", "Frames it takes to fade out before its last frame (needs a To frame)", 0)}
    </div>` : null}
    ${mode === "follow" ? html`<div class="tree-row">
      <${Select} sm value=${a.follow != null ? String(a.follow) : ""} options=${choices}
        title="It comes on, fades in and out and goes off exactly as this layer does as the scene plays. To put the picture in place of a line of words, pick that line here, then hide the line in the game with its red stop sign in Layers"
        onChange=${(v) => v && set({ follow: v })} />
    </div>` : null}
    <div class="tree-row">
      <${Check} checked=${a.pulse != null} label="Pulse" title="Fade down and back up, over and over, for as long as it shows (the scene resting on its last frame too)"
        onChange=${(v) => set({ pulse: v ? 0.3 : null, period: v ? (a.period || fps) : null })} />
      ${a.pulse != null ? html`
        <label class="tree-num" ...${tip("How faint it gets at the bottom of each pulse")}>
          <span class="lbl">Down to</span>
          <div class="field sm"><input type="number" min="0" max="100" value=${Math.round(a.pulse * 100)}
            onChange=${(e) => set({ pulse: Math.max(0, Math.min(100, +e.target.value || 0)) / 100 })} /></div><span class="small muted">%</span>
        </label>
        ${numIn("Every", "period", "Frames one pulse takes, down and back up", 2)}
        <span class="small muted">${secs(a.period)}</span>` : null}
    </div>
    <div class="tree-row tree-anim-pics">
      <span class="lbl" ...${tip("Pictures shown one after the other in its place, the picture itself first, looping for as long as it shows: a flip-book. Make them the same size so they line up")}>In turn</span>
      ${imgs.map((rel, i) => html`<span class="tag sm" title=${rel}>${rel.split("/").pop()}
        <${Button} size="xs" kind="ghost" icon="x" label="Take this picture out of the loop" onClick=${() => call("text_scenes.tree_anim_picture", p.id, i)} /></span>`)}
      <${Button} size="xs" icon="plus" title="Add a picture shown after this one, in turn" onClick=${() => call("text_scenes.tree_anim_picture", p.id)}>Picture...<//>
      ${imgs.length ? html`${numIn("Each", "every", "Frames each picture shows for", 1)}<span class="small muted">${secs(a.every)}</span>` : null}
    </div>
    <div class="small muted">Frames are the scene's own, ${fps} a second. Press Play to see it move.</div>
  </div>`;
}

const filledFinds = (f) => !!(f && (f.line || (f.modes || []).length));
const rowTip = (l, cs) => ({
  head: `${l.name}${l.added ? " (added)" : ""}`,
  lines: [
    l.edits || l.kind,
    ...filledLines(l.filled),
    l.painted ? "The game paints it as it plays: the colors the machine shows it in are picked in the Selected panel." : null,
    l.look ? lookShort(l.look) : null,
    l.state_off ? "Off in the preview: the part it sits in shows another of its looks. Its eye turns it on here."
      : l.part_off && !l.view_off ? "The look it sits in is off in the preview: it shows when that look is on."
      : !l.drawn && !l.view_off ? "Not on the screen at this moment." : null,
    layerProfile(l, cs),
    ["Click", "select it (shown on top while selected)"],
    ["Ctrl+click", "add it to the selection or take it out"],
    ["Shift+click", "select a run of layers"],
    ["Drag", l.added ? "draw it over or under other layers, or drop it on a group to put it in there"
      : "draw it over or under the other layers in its group"],
    ["Delete", l.added ? "delete it, after asking" : "hide it in the game and the preview, after asking"],
    ["Right-click", "hide, show alone, hide in the game, delete"],
  ].filter(Boolean) });

function eyeClick(l, e) {
  e.stopPropagation();
  if (e.altKey) call("text_scenes.tree_view_solo", l.id);
  else if (l.view_off) call("text_scenes.tree_view", l.id, true);
  else if (l.state_off || l.shown) call("text_scenes.tree_force", l.id, !l.shown);
  else call("text_scenes.tree_view", l.id, false);
}

function layerMenu(t, l, e) {
  e.preventDefault();
  const sels = t.sels || [];
  const ids = sels.includes(l.id) && sels.length > 1 ? sels : [l.id];
  const many = ids.length > 1;
  const byId = Object.fromEntries((t.layers || []).map((x) => [x.id, x]));
  const allOff = ids.every((id) => (byId[id] || {}).view_off);
  const allGone = ids.every((id) => (byId[id] || {}).hidden);
  const what = many ? `the ${ids.length} selected layers` : "it";
  openMenu({ x: e.clientX, y: e.clientY }, [
    { label: allOff ? "Show in the preview" : "Hide in the preview", icon: allOff ? "eye" : "eye-off", kbd: "H",
      title: `${allOff ? "Show" : "Hide"} ${what} here only; the game is not changed`,
      onClick: () => call("text_scenes.tree_view_many", ids, allOff) },
    many ? null : { label: t.solo === l.id ? "Show every layer again" : "Show only this layer", icon: "eye", kbd: "Alt+click eye",
      title: "The preview shows this layer alone, and back again",
      onClick: () => call("text_scenes.tree_view_solo", l.id) },
    { sep: true },
    { label: allGone ? "Put back in the game" : "Hide in the game", icon: "sd",
      title: allGone ? `Write puts ${what} on the card again` : `Write leaves ${what} out of the card, and the preview hides ${many ? "them" : "it"} too`,
      onClick: () => call("text_scenes.tree_visible_many", ids, allGone) },
    { sep: true },
    { label: "Delete…", icon: "trash", kbd: "Delete",
      title: `Asks first. A layer you added is taken out; the game's own is hidden in the game and the preview`,
      onClick: () => call("text_scenes.tree_delete", ids) },
  ].filter(Boolean));
}

// PAD-391 (DragonRR): a row dragged up or down the list is drawn over or under the others
// there; dropped on the middle of a group's row it goes into that group.  Only a layer the
// user added can change group: the game finds its own by the group they sit in, so those
// show a red mark and the drop says why.  Near the list's top or bottom edge it scrolls.
const DROP_EDGE = 36;
function dropWhere(l, e) {
  const r = e.currentTarget.getBoundingClientRect();
  const f = (e.clientY - r.top) / (r.height || 1);
  if (l.group) return f < 0.35 ? "before" : "into";
  return f < 0.5 ? "before" : "after";
}
function useDragScroll(listRef) {
  const at = useRef(null);
  const raf = useRef(0);
  const step = () => {
    const el = listRef.current;
    const p = at.current;
    if (el && p) {
      const r = el.getBoundingClientRect();
      if (p.x >= r.left && p.x <= r.right) {
        const up = r.top + DROP_EDGE - p.y;
        const down = p.y - (r.bottom - DROP_EDGE);
        if (up > 0 && p.y > r.top - 60) el.scrollTop -= Math.min(24, 2 + up / 3);
        else if (down > 0 && p.y < r.bottom + 60) el.scrollTop += Math.min(24, 2 + down / 3);
      }
    }
    raf.current = requestAnimationFrame(step);
  };
  const onOver = (e) => { at.current = { x: e.clientX, y: e.clientY }; };
  const start = () => {
    document.addEventListener("dragover", onOver);
    cancelAnimationFrame(raf.current);
    raf.current = requestAnimationFrame(step);
  };
  const stop = () => {
    document.removeEventListener("dragover", onOver);
    cancelAnimationFrame(raf.current);
    at.current = null;
  };
  useEffect(() => stop, []);
  return { start, stop };
}

function TreeLayers({ t }) {
  const cs = useNs("color");
  const listRef = useRef(null);
  const sels = t.sels || [];
  const [drag, setDrag] = useState(null);           // the row being dragged
  const [over, setOver] = useState(null);           // { id, where, ok } of the drop
  const scroll = useDragScroll(listRef);
  const endDrag = () => { scroll.stop(); setDrag(null); setOver(null); };
  const dropOk = (l, where) => drag.added || (where === "into" ? l.id : l.parent) === drag.parent;
  const onRowOver = (l, e) => {
    if (!drag || drag.id === l.id) { if (over) setOver(null); return; }
    e.preventDefault();
    const where = dropWhere(l, e);
    const ok = dropOk(l, where);
    e.dataTransfer.dropEffect = "move";
    if (!over || over.id !== l.id || over.where !== where || over.ok !== ok) setOver({ id: l.id, where, ok });
  };
  const onRowDrop = (l, e) => {
    e.preventDefault();
    const d = drag;
    const where = dropWhere(l, e);
    endDrag();
    if (d && d.id !== l.id) call("text_scenes.tree_drop", d.id, l.id, where);
  };
  useEffect(() => {
    if (t.sel == null || !listRef.current) return;
    const el = listRef.current.querySelector(`[data-node="${t.sel}"]`);
    if (el) el.scrollIntoView({ block: "nearest" });
  }, [t.sel]);
  // PAD-508: Up / Down pick the layer above or below; Shift+Up / Down take in a run of them,
  // as Shift-click does
  const step = useStepper((id, how) => call("text_scenes.tree_select", id, how), t.sel);
  const onKey = (e) => {
    if (!listArrow(e)) return;
    e.preventDefault();
    const ids = (t.layers || []).map((l) => l.id);
    const at = step.from(ids);
    const next = stepRow(ids, at, e.key);
    if (next != null && next !== at) step.go(next, e.shiftKey && at != null ? "range" : "");
  };
  // H hides or shows the selected layers in the preview, wherever the focus is on the tab
  const tRef = useRef(t);
  tRef.current = t;
  useEffect(() => {
    const onKey = (e) => {
      // PAD-391: Delete too (asks first); the preview handles its own when it has the focus
      const del = e.key === "Delete";
      if ((e.key.toLowerCase() !== "h" && !del) || e.ctrlKey || e.metaKey || e.altKey || e.repeat
          || e.defaultPrevented) return;
      const el = e.target;
      if (el && (el.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(el.tagName))) return;
      const cur = tRef.current;
      const ids = (cur.sels || []).length ? cur.sels : cur.sel != null ? [cur.sel] : [];
      if (!ids.length || !listRef.current || !listRef.current.getClientRects().length
          || document.querySelector(".scrim")) return;
      e.preventDefault();
      if (del) { call("text_scenes.tree_delete", ids); return; }
      const off = ids.every((id) => ((cur.layers || []).find((x) => x.id === id) || {}).view_off);
      call("text_scenes.tree_view_many", ids, off);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);
  return html`<div class="scenes-contents tree-layers" ref=${listRef} role="tree" aria-label="Layers"
      tabindex="0" onKeyDown=${onKey} onPointerDown=${(e) => deselectOnBlank(t, e)}>
    <div class="sc-head"><span class="eyebrow">Layers — last drawn on top</span>
      ${t.solo != null ? html`<button type="button" class="ly-solo small"
        ...${tip({ head: "One layer is shown alone", lines: [["Click", "bring the other layers back"], ["Alt+click", "its eye does the same"]] })}
        onClick=${() => call("text_scenes.tree_view_solo", t.solo)}>Showing one layer · show all</button>` : null}</div>
    ${(t.layers || []).map((l) => html`<div key=${l.id} data-node=${l.id}
        class=${cx("sc-item", "ly-item", (t.sel === l.id || sels.includes(l.id)) && "sel", !l.drawn && !l.state_off && "ly-off", l.hidden && "not-in-game",
          drag && drag.id === l.id && "ly-dragging", over && over.id === l.id && `ly-drop-${over.where}`, over && over.id === l.id && !over.ok && "ly-drop-no")}
        style=${`padding-left:${10 + l.depth * 14}px`} ...${tip(rowTip(l, cs))}
        draggable="true"
        onDragStart=${(e) => { e.dataTransfer.effectAllowed = "move"; e.dataTransfer.setData("text/plain", l.name); setDrag(l); scroll.start(); }}
        onDragEnd=${endDrag}
        onDragOver=${(e) => onRowOver(l, e)}
        onDrop=${(e) => onRowDrop(l, e)}
        onMouseDown=${(e) => { if (e.shiftKey) { e.preventDefault(); listRef.current.focus({ preventScroll: true }); } }}
        onContextMenu=${(e) => layerMenu(t, l, e)}
        onClick=${(e) => call("text_scenes.tree_select", l.id, pickHow(e, true))}>
      <button type="button" class=${cx("ly-eye", (l.view_off || l.state_off) && "shut", t.solo === l.id && "solo")}
        aria-label="Shown in the preview" ...${tip(eyeTip(l, t.solo))} onClick=${(e) => eyeClick(l, e)}>
        <${Icon} name=${l.view_off || l.state_off ? "eye-off" : "eye"} /></button>
      <span class="sc-t ellip">${l.filled ? html`<span class="ly-filled" aria-label="Filled in by the game" ...${tip(filledTip(l.filled))}><${Icon} name="gear" /></span>`
        : l.painted ? html`<span class="ly-filled ly-painted" aria-label="Painted by the game" ...${tip(GAME_COLORS_TIP)}><${Icon} name="brush" /></span>` : null}${l.name}${l.added ? " (added)" : ""}</span>
      <span class=${cx("sc-i small ellip", l.hidden ? "in-game" : "muted")}>${l.edits || (l.filled ? "game fills it" : l.painted ? "game paints it" : l.look ? l.look.short : l.kind)}</span>
      ${l.color ? html`<button type="button" class=${cx("ly-color", l.color.locked ? "locked" : l.color.on || l.color.font_on ? "on" : "off", l.color.font_on && "via-font")}
        aria-label=${l.color.line ? "Color profile on this line" : "Color profile on this picture"} aria-pressed=${l.color.on || l.color.font_on ? "true" : "false"} ...${tip(colorTip(l, cs))}
        onClick=${(e) => { e.stopPropagation(); if (!l.color.locked) call("text_scenes.tree_color", l.id, !l.color.on, true); }}>
        <${Icon} name=${l.color.locked ? "lock" : "palette"} />${l.color.font_on ? html`<${Icon} name="link" cls="ly-share" />` : null}</button>` : html`<span></span>`}
      ${(l.pics || []).length ? html`<button type="button" class="ly-img"
        aria-label="Show on the Images tab" ...${tip(l.pics.length === 1 ? "Show this picture on the Images tab"
          : `Show one of the ${l.pics.length} pictures it draws on the Images tab`)}
        onClick=${(e) => { e.stopPropagation(); showPics(l.pics, e); }}><${Icon} name="image" /></button>`
        : filledFinds(l.filled) ? html`<button type="button" class="ly-img ly-txt"
        aria-label="Find the game's line on the Replace Text tab" ...${tip(l.filled.line ? `Find the game's line, ${l.filled.line}, on the Replace Text tab`
          : `List the lines of ${(l.filled.modes || []).join(", ")} on the Replace Text tab`)}
        onClick=${(e) => { e.stopPropagation(); call("text_scenes.activate", filledJump(l.filled)); }}><${Icon} name="text" /></button>`
        : l.text ? html`<button type="button" class="ly-img ly-txt"
        aria-label="Find on the Replace Text tab" ...${tip("Find these words on the Replace Text tab")}
        onClick=${(e) => { e.stopPropagation(); call("text_scenes.activate", "str::" + l.text); }}><${Icon} name="text" /></button>`
        : html`<span></span>`}
      <button type="button" class=${cx("ly-ingame", l.hidden ? "gone" : "in")} aria-label=${l.hidden ? "Hidden in the game" : "In the game"}
        aria-pressed=${l.hidden ? "true" : "false"} ...${tip(gameTip(l, gameMarkIds(t, l).length))}
        onClick=${(e) => { e.stopPropagation(); call("text_scenes.tree_game_mark", gameMarkIds(t, l), l.hidden); }}>
        <${Icon} name=${l.hidden ? "ban" : "check"} /></button>
    </div>`)}
  </div>`;
}

// PAD-287: a layer's button to its picture on the Images tab; a group that draws several
// lists them to pick from.
const MAX_PICS = 25;
function showPics(pics, e) {
  if (pics.length === 1) { call("text_scenes.activate", "img::" + pics[0]); return; }
  const items = pics.slice(0, MAX_PICS).map((rel) => ({
    label: rel.split("/").pop(), onClick: () => call("text_scenes.activate", "img::" + rel) }));
  if (pics.length > MAX_PICS) {
    items.push({ sep: true }, { label: `${pics.length - MAX_PICS} more: see Contents`, disabled: true, onClick: () => {} });
  }
  openMenu({ x: e.clientX, y: e.clientY }, items);
}

// A set of pictures, handed over only once the browser has every one of them: the canvas
// swaps to a redraw when it is ready, so an edit never flashes an empty frame.
function useLoaded(srcs, key) {
  const [got, setGot] = useState(null);
  const want = (srcs || []).join("|");
  useEffect(() => {
    if (!want) { setGot(null); return undefined; }
    let dead = false;
    let left = srcs.length;
    const done = () => { if (!dead && --left === 0) setGot({ srcs, key }); };
    srcs.forEach((p) => {
      const im = new Image();
      im.onload = done;
      im.onerror = done;
      im.src = mediaUrl(p);
    });
    return () => { dead = true; };
  }, [want]);
  return got;
}

// A drag or a nudge as SVG (stage units) and CSS (a picture as big as the canvas) transforms.
// Lists are newest first: a transform list applies its LAST entry first.
function svgTf(ops) {
  return ops.map((o) => (o.m === "move" ? `translate(${o.dx} ${o.dy})`
    : `translate(${o.cx} ${o.cy}) scale(${o.f}) translate(${-o.cx} ${-o.cy})`)).join(" ");
}
function cssTf(ops, W, H) {
  const px = (x) => (100 * x) / W + "%", py = (y) => (100 * y) / H + "%";
  return ops.map((o) => (o.m === "move" ? `translate(${px(o.dx)}, ${py(o.dy)})`
    : `translate(${px(o.cx)}, ${py(o.cy)}) scale(${o.f}) translate(${px(-o.cx)}, ${py(-o.cy)})`)).join(" ");
}

// The scene's animation playing (tree_play): its frames drawn on the server one after another
// and played here at the scene's own rate, looping; a frame not drawn yet holds the last one.
// Each frame is loaded the moment it is drawn and painted on a canvas only once it has loaded:
// swapping an <img>'s src at 30 fps showed the old picture while the new one loaded, so a
// slower machine saw about one frame in five (PAD-261, DragonRR: "plays 22 of the 120").
// The first loop waits until enough frames are ready that, at the speed they are being drawn,
// the rest are done before it gets to them (a fifth of the scene at least), and waits again the
// same way if it ever catches up: run frame by frame as they came, it froze every few frames
// wherever drawing was slower than the scene (PAD-361, a scene of over 100 pictures).
const PLAY_AHEAD = 0.2;
function TreePlayer({ s, onFrame }) {
  const play = s.tree_play;
  const t = s.tree_view;
  const W = t.stage[0], H = t.stage[1];
  const [f, setF] = useState(0);
  const [shown, setShown] = useState(false);
  const [filling, setFilling] = useState(true);    // holding until frames are ready ahead
  const cvRef = useRef(null);
  const origRef = useRef(null);                      // PAD-2298: the unedited scene's frames, for the wipe
  const wipe = useWipe("Compare the original scene with yours");
  const orig = play.orig || null;
  const imgs = useRef(new Map());                    // frame file -> its Image, loading
  const playRef = useRef(play);
  playRef.current = play;
  useEffect(() => {
    for (const src of [...(play.srcs || []), ...((orig && orig.srcs) || [])]) {
      if (src && !imgs.current.has(src)) {
        const im = new Image();
        im.src = mediaUrl(src);
        imgs.current.set(src, im);
      }
    }
  }, [play.srcs, orig && orig.srcs]);
  useEffect(() => {
    let i = 0;
    let fill = true;                                // start (and after a stall) on a full buffer
    const t0 = performance.now();
    const fps = play.fps || 30;
    const ms = Math.max(15, Math.round(1000 / fps));
    const readyIn = (p, k) => {                     // frame k drawn and loaded (or failed)
      const want = (p.map || [])[k];
      if (want == null) return false;
      const src = (p.srcs || [])[want] || "";
      const im = src ? imgs.current.get(src) : null;
      return !src || !!(im && im.complete && im.naturalWidth > 0);
    };
    const ready = (p, k) => readyIn(p, k) && (!p.orig || readyIn(p.orig, k));
    const paint = (p, k) => {                       // frame k on the canvas, and the original's on its own
      paintOn(cvRef.current, p, k);
      if (p.orig) paintOn(origRef.current, p.orig, k);
    };
    const paintOn = (cv, p, k) => {
      const src = (p.srcs || [])[p.map[k]] || "";
      const im = src ? imgs.current.get(src) : null;
      if (im && cv) {                               // (a frame that failed to draw: skipped)
        if (cv.width !== im.naturalWidth || cv.height !== im.naturalHeight) {
          cv.width = im.naturalWidth;
          cv.height = im.naturalHeight;
        }
        cv.getContext("2d").drawImage(im, 0, 0);
        cv.setAttribute("data-src", src);
        setShown(true);
      }
    };
    let still = false;                              // the opening frame shown while waiting
    const timer = setInterval(() => {
      const p = playRef.current;
      if ((p.map || [])[i] == null && p.done) i = 0; // (a play cut short loops what it has)
      if (fill) {
        if (!still && i === 0 && ready(p, 0)) {
          still = true;
          paint(p, 0);
        }
        const ahead = Math.min(Math.max(1, Math.ceil(p.frames * PLAY_AHEAD)), p.frames - i);
        let k = 0;
        while (k < ahead && ready(p, i + k)) k++;
        if (k < ahead && !(p.done && k > 0 && (p.map || [])[i + k] == null)) return;
        if (!p.done) {                              // and the drawing will stay ahead
          const drawn = (p.map || []).length;
          const rate = drawn / Math.max(0.001, (performance.now() - t0) / 1000);
          if ((p.frames - drawn) / rate > (drawn - i) / fps) return;
        }
        fill = false;
        setFilling(false);
      }
      if (!ready(p, i)) {                           // caught up with the drawing: refill
        fill = true;
        setFilling(true);
        return;
      }
      paint(p, i);
      setF(i);
      onFrame(i + 1);
      i = (i + 1) % p.frames;
    }, ms);
    return () => clearInterval(timer);
  }, [play.run, play.fps, play.frames]);
  return html`<div class="scenes-canvas tree-canvas" style=${`background:${s.bg_rgb || "#101014"};aspect-ratio:${W} / ${H};${wipe.style}`}>
    <canvas class="tree-frame" ref=${cvRef} style=${shown ? "" : "visibility:hidden"}></canvas>
    ${orig ? html`<canvas class="tree-frame wipe-before sc-before" ref=${origRef}
      style=${`background:${s.bg_rgb || "#101014"};${shown ? "" : "visibility:hidden"}`}></canvas>` : null}
    ${orig && shown ? html`<${WipeCover} wipe=${wipe} cls="sc-cover" right="Yours" />` : null}
    ${shown ? null : html`<${Drawing} label="Drawing the frames…" />`}
    <div class="tree-playing small">${filling && !play.done
      ? `Getting frames ready… ${(play.map || []).length} of ${play.frames}`
      : `Frame ${f + 1} of ${play.frames}`}</div>
  </div>`;
}

// Ctrl+Z / Ctrl+Y / Ctrl+Shift+Z anywhere on the page, not only with the preview focused
// (PAD-283: after a click on Draw 1:1 or any side-panel button the preview has no focus).
// A text box keeps its own undo; a dialog or another tab is left alone.
function useUndoKeys(box, flush) {
  const flushRef = useRef(flush);
  flushRef.current = flush;
  useEffect(() => {
    const onKey = (e) => {
      if (!(e.ctrlKey || e.metaKey) || e.altKey) return;
      const k = e.key.toLowerCase();
      const redo = k === "y" || (k === "z" && e.shiftKey);
      if (k !== "z" && !redo) return;
      const el = e.target;
      if (el && (el.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(el.tagName))) return;
      if (!box.current || !box.current.getClientRects().length || document.querySelector(".scrim")) return;
      e.preventDefault();
      if (flushRef.current) flushRef.current();
      call(redo ? "text_scenes.tree_redo" : "text_scenes.tree_undo");
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);
}

// PAD-2298: the scene as the project has it with the unedited one over it, cut off at a line the
// user drags.  To look at only: no picking or moving here, so a drag is always the line's.
function WipeView({ s }) {
  const box = useRef(null);
  const wipe = useWipe("Compare the original scene with yours");
  useUndoKeys(box);
  const t = s.tree_view;
  const frames = s.frames || [], orig = s.orig_frames || [];
  const both = orig.length > 0 && orig.length === frames.length;
  const got = useLoaded(both ? [...frames, ...orig] : null, s.sel);      // swapped in together
  const srcs = got && got.key === s.sel ? got.srcs : null;
  const n = srcs ? srcs.length / 2 : 0;
  const [i, setI] = useState(0);
  useEffect(() => {
    setI(0);
    if (n < 2) return undefined;
    const ms = Math.max(10, Math.round(1000 / Math.max(1, Number(s.fps) || 12)));
    const timer = setInterval(() => setI((k) => (k + 1) % n), ms);
    return () => clearInterval(timer);
  }, [srcs, n, s.fps]);
  const bg = `background:${s.bg_rgb || "#101014"}`;
  const ar = t && t.stage ? `;aspect-ratio:${t.stage[0]} / ${t.stage[1]}` : "";
  return html`<div class="scenes-canvas tree-canvas" ref=${box} style=${`${bg}${ar};${wipe.style}`}>
    ${srcs ? srcs.map((p, k) => html`<img key=${p} src=${mediaUrl(p)} alt="" draggable="false" class=${k >= n ? "wipe-before sc-before" : ""}
        style=${`${k >= n ? bg : ""}${k % n === i ? "" : ";display:none"}`} />`)
      : html`<img src=${mediaUrl(frames[0])} alt="" draggable="false" /><${Drawing} label="Drawing the original…" />`}
    ${srcs ? html`<${WipeCover} wipe=${wipe} cls="sc-cover" right="Yours" />` : null}
  </div>`;
}

function TreeCanvas({ s }) {
  const t = s.tree_view;
  const W = t.stage[0], H = t.stage[1];
  // the scene's picture, and the selection's layers (what is under it, it, what is over it),
  // which let a drag move the selection's own pixels before the scene is drawn again
  const full = useLoaded((s.frames || []).slice(0, 1), s.tree_img_rev || 0);
  const L = s.tree_layers;
  const lay = useLoaded(L ? [L.under, L.sel, L.over] : [], L ? `${L.node}:${s.tree_img_rev || 0}` : null);
  const shownRev = full ? full.key : -1;
  const box = useRef(null);
  const [drag, setDrag] = useState(null);
  // edits made on the canvas whose redraw has not come back yet: {id, ops: [{m, ..., want}]},
  // newest first.  *want* is the edit count that draws it (null: a nudge not sent yet).
  const [pend, setPend] = useState(null);
  const pendRef = useRef(null);
  pendRef.current = pend;
  const wantRef = useRef(0);
  const nudgeT = useRef(null);
  const [hover, setHover] = useState(null);
  // a text's box resized on the canvas, shown until the redraw that has it comes back
  const [boxPend, setBoxPend] = useState(null);
  const sn = useSnap();
  const p = t.props;
  // the selection (PAD-279: several at once): what a drag, the arrow keys and Delete act on.
  // *key* names it for the edits shown by hand and the layers the server draws for it.
  const sels = p ? ((t.sels || []).length ? t.sels : [p.id]) : [];
  const multi = sels.length > 1;
  const keyOf = (ids) => ids.join(",");
  const moveCall = (ids, dx, dy) => (ids.length > 1 ? call("text_scenes.tree_move_many", ids, dx, dy)
    : call("text_scenes.tree_move", ids[0], dx, dy));
  useEffect(() => { setPend(null); setDrag(null); setBoxPend(null); }, [t.card]);
  useEffect(() => { setBoxPend((b) => (b && b.rev !== (t.rev || 0) ? null : b)); }, [t.rev]);
  // a redraw came in: the edits it draws are no longer shown by hand
  useEffect(() => {
    setPend((q) => {
      if (!q) return q;
      const ops = q.ops.filter((o) => o.want == null || o.want > shownRev);
      return ops.length ? (ops.length === q.ops.length ? q : { ...q, ops }) : null;
    });
  }, [shownRev]);
  useEffect(() => () => clearTimeout(nudgeT.current), []);

  const send = (ids, op, fn) => {
    const id = keyOf(ids);
    wantRef.current = Math.max(wantRef.current, t.rev || 0) + 1;
    const w = wantRef.current;
    setPend((q) => ({ id, ids, ops: [{ ...op, want: w }, ...(q && q.id === id ? q.ops : [])] }));
    const drop = () => setPend((q) => {
      if (!q) return q;
      const ops = q.ops.filter((o) => o.want !== w);
      return ops.length ? { ...q, ops } : null;
    });
    Promise.resolve(fn()).then((ok) => { if (ok === false) drop(); }, drop);
  };
  const flushNudge = () => {
    clearTimeout(nudgeT.current);
    const q = pendRef.current;
    const head = q && q.ops[0];
    if (!head || head.want != null) return;
    wantRef.current = Math.max(wantRef.current, t.rev || 0) + 1;
    const w = wantRef.current;
    const id = q.id, ids = q.ids, dx = head.dx, dy = head.dy;
    setPend((r) => (r && r.id === id && r.ops[0] && r.ops[0].want == null
      ? { ...r, ops: [{ ...r.ops[0], want: w }, ...r.ops.slice(1)] } : r));
    const drop = () => setPend((r) => {
      if (!r) return r;
      const ops = r.ops.filter((o) => o.want !== w);
      return ops.length ? { ...r, ops } : null;
    });
    moveCall(ids, dx, dy).then((ok) => { if (ok === false) drop(); }, drop);
  };
  // arrow keys: shown at once, sent as one move when the keys rest
  const nudge = (ids, dx, dy) => {
    const id = keyOf(ids);
    if (pendRef.current && pendRef.current.id !== id) flushNudge();
    setPend((q) => {
      const ops = q && q.id === id ? q.ops : [];
      const head = ops[0];
      if (head && head.want == null) return { id, ids, ops: [{ ...head, dx: head.dx + dx, dy: head.dy + dy }, ...ops.slice(1)] };
      return { id, ids, ops: [{ m: "move", dx, dy, want: null }, ...ops] };
    });
    clearTimeout(nudgeT.current);
    nudgeT.current = setTimeout(flushNudge, 350);
  };

  // PAD-1211: the pointer on the glass, inside the canvas's border (the picture and the
  // outlines fill the inside, not the border box)
  const toStage = (e) => {
    const el = box.current, r = el.getBoundingClientRect();
    const bx = el.clientLeft || 0, by = el.clientTop || 0;
    return [((e.clientX - r.left - bx) * W) / Math.max(1, r.width - 2 * bx),
      ((e.clientY - r.top - by) * H) / Math.max(1, r.height - 2 * by)];
  };
  const pick = (x, y) => {
    const hits = t.hits || [];
    for (let i = hits.length - 1; i >= 0; i--) {
      if (inPoly(hits[i].pts, x, y) && !clearAt(hits[i], s.tree_see, x, y)) return hits[i];
    }
    return null;
  };
  const boxOf = (d) => ({ x: Math.min(d.fx, d.x), y: Math.min(d.fy, d.y), w: Math.abs(d.x - d.fx), h: Math.abs(d.y - d.fy) });
  // a line of text's box is resized apart from its words (PAD-383); the words re-flow in it
  const boxLive = drag && drag.mode === "box" ? boxOf(drag)
    : boxPend && p && boxPend.node === p.id ? boxPend.box : null;
  // PAD-1211: the box as it is, not the rounded one the panel shows: a drag snaps by it
  const selBox = boxLive || (p && !multi && p.x != null ? exactBox(p) : null);
  const corner = (x, y) => {
    if (!selBox) return null;
    const r = box.current.getBoundingClientRect();
    const tol = (10 * W) / r.width;
    for (const [cx0, cy0] of [[selBox.x, selBox.y], [selBox.x + selBox.w, selBox.y],
      [selBox.x, selBox.y + selBox.h], [selBox.x + selBox.w, selBox.y + selBox.h]]) {
      if (Math.abs(x - cx0) < tol && Math.abs(y - cy0) < tol) return [cx0, cy0];
    }
    return null;
  };
  // PAD-1014: what a drag snaps onto: the boxes of the parts not being dragged
  const othersOf = (ids) => (t.hits || []).filter((h) => !ids.includes(h.id)).map((h) => boxOfPts(h.pts));
  const snapOf = (e, d) => {
    if (e.altKey || !d || (!sn.grid && !sn.objects)) return null;
    const r = box.current.getBoundingClientRect();
    return { ...sn, W, H, tol: (SNAP_PX * W) / (r.width || W), others: sn.objects ? d.others : null };
  };
  const down = (e) => {
    if (e.button !== 0) return;
    flushNudge();
    const [x, y] = toStage(e);
    box.current.setPointerCapture(e.pointerId);
    const at = { sx: e.clientX, sy: e.clientY, x0: x, y0: y };      // where it went down (PAD-447)
    const k = corner(x, y);
    if (k && p.kind === "Text") {
      // the corner across from the one picked stays put
      const left = Math.abs(x - selBox.x) < Math.abs(x - (selBox.x + selBox.w));
      const top = Math.abs(y - selBox.y) < Math.abs(y - (selBox.y + selBox.h));
      const fx = left ? selBox.x + selBox.w : selBox.x, fy = top ? selBox.y + selBox.h : selBox.y;
      const mx = left ? selBox.x : selBox.x + selBox.w, my = top ? selBox.y : selBox.y + selBox.h;
      setDrag({ mode: "box", node: p.id, fx, fy, mx, my, x: mx, y: my, others: othersOf([p.id]), ...at });
      return;
    }
    if (k) {
      // PAD-557: Resize from Top-left keeps the corner across from the one dragged; Middle, the middle
      const mid = s.resize_from === "middle";
      const cx0 = mid ? selBox.x + selBox.w / 2 : x < selBox.x + selBox.w / 2 ? selBox.x + selBox.w : selBox.x;
      const cy0 = mid ? selBox.y + selBox.h / 2 : y < selBox.y + selBox.h / 2 ? selBox.y + selBox.h : selBox.y;
      setDrag({ mode: "scale", id: String(p.id), node: p.id, cx: cx0, cy: cy0, d0: Math.hypot(x - cx0, y - cy0) || 1, f: 1,
        kx: k[0], ky: k[1], others: othersOf([p.id]), ...at });
      return;
    }
    const h = pick(x, y);
    const how = pickHow(e, false);
    if (!h) { if (!how) call("text_scenes.tree_select", null); setDrag(null); return; }
    if (how) { call("text_scenes.tree_select", h.id, how); setDrag(null); return; }
    // a picture already in a selection of several drags them all
    const ids = multi && sels.includes(h.id) ? sels : [h.id];
    if (!p || (ids.length === 1 && h.id !== p.id)) call("text_scenes.tree_select", h.id);
    // PAD-1014: the box that snaps: the selection's own (a text's box), else round its outlines
    const own = ids.length === 1 && p && ids[0] === p.id && selBox;
    const mine = (t.hits || []).filter((q) => ids.includes(q.id));
    const b = own ? { ...selBox } : mine.length ? boxOfPts(mine.flatMap((q) => q.pts)) : null;
    setDrag({ mode: "move", id: keyOf(ids), ids, dx: 0, dy: 0, b, others: othersOf(ids), ...at });
  };
  const move = (e) => {
    const [x, y] = toStage(e);
    if (!drag) { const h = pick(x, y); setHover(h ? h.id : null); return; }
    setDrag((q) => q && snapDrag(dragTo(q, e.clientX, e.clientY, x, y), snapOf(e, q)));
  };
  const up = () => {
    const d = drag;
    setDrag(null);
    if (!d || !d.go) return;                  // a click (PAD-447): it picked, it moves nothing
    // PAD-1211 (DragonRR: "after letting go of the mouse there always seems to be a few pixels
    // shift"): a way that snapped keeps the move exact, so the part lands on the line; one
    // dragged freely moves by whole pixels
    const sn = d.snapped || [];
    if (d.mode === "move") {
      const dx = sn[0] ? r3(d.dx) : Math.round(d.dx), dy = sn[1] ? r3(d.dy) : Math.round(d.dy);
      if (dx || dy) send(d.ids, { m: "move", dx, dy }, () => moveCall(d.ids, dx, dy));
    }
    if (d.mode === "box" && (sn[0] || sn[1] || Math.abs(d.x - d.mx) + Math.abs(d.y - d.my) >= 1)) {
      const b = boxOf(d);
      const r = { x: r3(b.x), y: r3(b.y), w: r3(b.w), h: r3(b.h) };
      setBoxPend({ node: d.node, box: r, rev: t.rev || 0 });
      Promise.resolve(call("text_scenes.tree_set_box", d.node, r.x, r.y, r.w, r.h))
        .then((ok) => { if (ok === false) setBoxPend(null); }, () => setBoxPend(null));
    }
    if (d.mode === "scale" && Math.abs(d.f - 1) > 0.01)
      send([d.node], { m: "scale", cx: d.cx, cy: d.cy, f: d.f }, () => call("text_scenes.tree_scale", d.node, d.f, null, [d.cx, d.cy]));
  };
  const key = (e) => {
    if (!p) return;
    const step = e.shiftKey ? 10 : 1;
    const moves = { ArrowLeft: [-step, 0], ArrowRight: [step, 0], ArrowUp: [0, -step], ArrowDown: [0, step] };
    if (moves[e.key]) { e.preventDefault(); nudge(sels, ...moves[e.key]); }
    else if (e.key === "Delete") {
      e.preventDefault(); flushNudge();
      call("text_scenes.tree_delete", multi ? sels : [p.id]);
    }
  };
  useUndoKeys(box, flushNudge);

  // what is moved by hand: the drag under way, then edits not yet drawn (on the picture) or
  // not yet in the outlines the page was sent (on the outline)
  const live = drag && drag.mode !== "box" ? drag.id : pend ? pend.id : null;
  const dragOp = drag && drag.mode !== "box" ? (drag.mode === "move" ? { m: "move", dx: drag.dx, dy: drag.dy }
    : { m: "scale", cx: drag.cx, cy: drag.cy, f: drag.f }) : null;
  const opsSince = (rev) => [...(dragOp ? [dragOp] : []),
    ...(pend && pend.id === live ? pend.ops.filter((o) => o.want == null || o.want > rev) : [])];
  const imgOps = opsSince(shownRev);
  const lineOps = opsSince(t.rev || 0);
  const layered = imgOps.length > 0 && lay && lay.key === `${live}:${shownRev}`;
  const loading = s.tree_loading || (!full && !s.canvas_msg);
  const busy = !loading && (s.tree_busy || !!(pend && pend.ops.some((o) => o.want == null || o.want > shownRev)));
  const hov = hover != null && !sels.includes(hover) ? (t.hits || []).filter((h) => h.id === hover) : [];
  const selPolys = boxLive ? [] : (t.hits || []).filter((h) => sels.includes(h.id));
  // PAD-515: a box the game fills in or paints is outlined in its own color, under the mouse
  // and selected (no longer always, under the selection too)
  const pk = multi ? "" : outlineKind(p);
  const poly = (h, key, cls) => html`<polygon key=${key} points=${h.pts.map((q) => q.join(",")).join(" ")}
    class=${cx(cls, outlineKind(h))} />`;
  // PAD-1014: the grid while Snap to grid is on (every few lines when they would crowd on the
  // screen), the guides of the drag's snap, and the snapping point picked on the selection
  const scr = box.current ? box.current.getBoundingClientRect().width / W || 0.5 : 0.5;
  const gridStep = sn.grid ? sn.size * Math.max(1, Math.ceil(6 / (sn.size * scr))) : 0;
  const guides = (drag && drag.guides) || [];
  const hp = (sn.grid || sn.objects) && sn.handle !== "auto" && selBox ? handleAt(sn.handle) : null;
  return html`<div class=${cx("scenes-canvas tree-canvas", loading && "loading")} ref=${box} tabIndex="0" onKeyDown=${key}
      style=${`background:${s.bg_rgb || "#101014"};aspect-ratio:${W} / ${H}`}
      onPointerDown=${down} onPointerMove=${move} onPointerUp=${up} onPointerLeave=${() => setHover(null)}>
    ${loading ? html`<${Drawing} />`
      : layered ? html`
        <img src=${mediaUrl(lay.srcs[0])} alt="" draggable="false" />
        <img src=${mediaUrl(lay.srcs[1])} alt="" draggable="false" class="tree-live" style=${`transform:${cssTf(imgOps, W, H)}`} />
        <img src=${mediaUrl(lay.srcs[2])} alt="" draggable="false" />`
      : full ? html`<img src=${mediaUrl(full.srcs[0])} alt="" draggable="false" />`
      : html`<span class="scenes-msg">${s.canvas_msg}</span>`}
    ${loading ? null : html`<svg viewBox=${`0 0 ${W} ${H}`} preserveAspectRatio="none" class="tree-svg">
      ${gridStep ? html`<defs><pattern id="tree-grid" width=${gridStep} height=${gridStep} patternUnits="userSpaceOnUse">
          <path d=${`M ${gridStep} 0 L 0 0 0 ${gridStep}`} class="tree-grid-line" /></pattern></defs>
        <rect x="0" y="0" width=${W} height=${H} fill="url(#tree-grid)" class="tree-grid" />` : null}
      ${hov.map((h, i) => poly(h, "h" + i, "tree-hover"))}
      ${guides.map((g, i) => (g.x != null
        ? html`<line key=${"g" + i} x1=${g.x} y1="0" x2=${g.x} y2=${H} class="tree-guide" />`
        : html`<line key=${"g" + i} x1="0" y1=${g.y} x2=${W} y2=${g.y} class="tree-guide" />`))}
      <g transform=${svgTf(lineOps)}>
        ${selPolys.map((h, i) => poly(h, "s" + i, "tree-sel"))}
        ${selBox ? html`<rect x=${selBox.x} y=${selBox.y} width=${selBox.w} height=${selBox.h} class=${cx("tree-box", pk)} />` : null}
        ${multi ? (t.sel_boxes || []).map(([bx, by, bw, bh], i) =>
          html`<rect key=${"b" + i} x=${bx} y=${by} width=${bw} height=${bh} class="tree-box" />`) : null}
        ${selBox ? [[selBox.x, selBox.y], [selBox.x + selBox.w, selBox.y], [selBox.x, selBox.y + selBox.h],
          [selBox.x + selBox.w, selBox.y + selBox.h]].map(([hx, hy], i) =>
          html`<rect key=${"k" + i} x=${hx - 7} y=${hy - 7} width="14" height="14" class=${cx("tree-handle", pk)} />`) : null}
        ${hp ? html`<circle cx=${selBox.x + selBox.w * hp[0]} cy=${selBox.y + selBox.h * hp[1]} r=${Math.max(3, 5 / scr)} class="tree-snap-at" />` : null}
      </g>
    </svg>`}
    ${busy ? html`<div class="tree-busy" role="status"><${Spinner} /><span>Updating</span></div>` : null}
  </div>`;
}

// PAD-507 (DragonRR: "in game the score is yellow and PRESS START is green"): Godzilla's
// score panel is painted by the game program itself (a box shows its line's scene color
// times the game's), so its colors are picked here and Write puts them in the game program
const GAME_COLORS_TIP = { head: "Painted by the game", lines: [
  "The game paints the score boxes itself as it plays: a box shows its line's color times the color the game paints, so a color set on the line alone never reaches the machine. These are the colors the machine shows.",
  "Pick one and Write makes the machine show it, in every player's box: the game program paints it, and that kind of line goes white in the scene. The preview draws the boxes the same way.",
  "A score line with the color profile switched on puts the profile on these too, unless a color is picked here." ] };
const gameColorSrc = (r) => r.picked ? "picked" : r.profiled ? "color profile" : "the game's own";

// PAD-515 (DragonRR: "it is extremely easy to forget this exists"): what the game does to the
// selected box as it plays, a bar each, like Switchable parts: always there, lit in its own
// color (as its outline on the preview) when the game does it, greyed out when it does not,
// so the panel keeps its shape from one pick to the next
const FILLS_OFF_TIP = { head: "Filled in by the game", lines: [
  "Not this one: the game does not put words of its own in it.",
  "A box the game fills in as it plays is lit here in teal, with the game's line and a button to find it on the Replace Text tab. On the preview its outline is teal." ] };
const PAINTS_OFF_TIP = { head: "Painted by the game", lines: [
  "Not this one: the game does not paint its colors as it plays, so its Tint and its color profile (or a line's own color, from the Font bar) are what the machine shows.",
  "A line the game paints (the score panel's) is lit here in violet, with the colors the machine shows it in. On the preview its outline is violet." ] };
// PAD-539: with no reading of the boxes the game program names (a project whose card was not at
// hand when the Text tab would have read it), the marks are the old word guesses: a box the game
// does write can say "Not this one".  The panel says so, and reads the card for the real ones.
const GUESS_LINES = [
  "These marks are guesses from the words in the box: this project's card has not been read for the boxes the game program names, so a box the game does write can say \"Not this one\", and words typed in it would never show.",
  ["Re-read from card", "read the game program off the card this project came from; the marks are then the game's own"] ];
const guessTip = (t) => ({ ...t, lines: [...t.lines, ...GUESS_LINES] });
function GameFills({ p, proven = true }) {
  const reading = !!useNs("text_scenes").fills_reading;
  const f = p.filled;
  const who = f ? (f.modes || []).join(", ") : "";
  const tipOf = f ? filledTip(f) : FILLS_OFF_TIP;
  return html`<div class=${cx("tree-game fills", !f && "off")}>
    <div class="tree-row tg-head">
      <span class="tg-name" ...${tip(proven ? tipOf : guessTip(tipOf))}><${Icon} name="gear" /><span class="eyebrow">Filled in by the game</span></span>
      <span class="grow"></span>
      <${Button} size="xs" kind="ghost" icon="text" disabled=${!filledFinds(f)}
        title=${!f ? "Only a box the game fills in has a line of the game's"
          : !filledFinds(f) ? "The game writes words of its own here, not one line of its text" : f.line ? "Find the game's line on the Replace Text tab" : "List that mode's lines on the Replace Text tab"}
        onClick=${() => call("text_scenes.activate", filledJump(f))}>${f && !f.line ? "Its lines" : "Its line"}<//>
    </div>
    ${/* Simon (2026-11-20): greyed, the bar alone - "remove 'not this one' when greyed" (its tooltip still says it) */""}
    ${!f ? null : html`<div class="small ellip tg-what">${f.line ? html`With <b>${f.line}</b>${who ? ` (${who})` : ""}` : who ? html`During <b>${who}</b>`
        : "With words of its own"}</div>`}
    ${f && p.try ? html`<${TryWords} id=${p.id} t=${p.try} />` : null}
    ${proven ? null : html`<div class="tree-row tg-guess">
      <span class="small warn-ink grow" ...${tip({ head: "Guessed, not read off the card", lines: GUESS_LINES })}>
        <${Icon} name="warn" /> A guess until the card is read</span>
      <${Button} size="xs" kind="ghost" icon="refresh" disabled=${reading}
        title="Read the game program off the card this project came from, for the boxes the game fills in"
        onClick=${() => call("text_scenes.read_program")}>${reading ? "Reading…" : "Re-read from card"}<//>
    </div>`}
  </div>`;
}
// PAD-1338 (DragonRR): a box the game fills holds only a stand-in ("Inactive Player"); the
// preview can draw it with words the game puts there ("PLAYER 2 - LOG IN"), to see how they sit
// in the box on the machine.  The preview only: nothing is written to the card.
const TRY_TIP = { head: "Show it with", lines: [
  "The machine never shows this box's own words: the game writes its own in as it plays. Pick one of the game's lines (or type any words) to see it here as the machine would, laid out by this box's alignment and its Shrink to fit.",
  "Only the preview changes: nothing is written to the card, and other boxes keep their own words.",
  ["Drop-down", "pick one of the game's lines; the box starts on the first when it reads like the box's own words, else on its own words"] ] };
function TryWords({ id, t }) {
  const [v, setV] = useState(t.words || "");
  useEffect(() => setV(t.words || ""), [id, t.words]);
  const go = (w) => { if ((w || "").trim() !== (t.words || "")) call("text_scenes.tree_try_words", id, (w || "").trim() || null); };
  // Simon (2026-11-20): "'its own words' is actually a drop down - make that obvious and not something that just
  // appears on a mouse over" and "Keep your method, remove the old one" - the button's list only (no browser
  // list on the box), the game's lines alone: the stand-in ("Inactive Player") is never listed; the box starts on the
  // first line when it reads like the stand-in, else on the stand-in (PAD-1494: MATCH is not MATCH AWARD;
  // text_scenes_tree._tree_tries)
  const opts = t.options || [];
  const menu = (e) => openMenu(e.currentTarget, [
    { header: opts.length ? "The game's lines" : "No line of the game's found for it" },
    ...opts.map((x) => ({ label: x, checked: x === (t.words || ""), onClick: () => { setV(x); go(x); } }))],
  { align: "right" });
  return html`<div class="tree-row tg-try" ...${tip(TRY_TIP)}>
    <span class="small lbl">Show it with</span>
    <${Field} value=${v} placeholder="any words" cls="grow" onChange=${setV} onCommit=${go} />
    <${Button} size="xs" icon="down" cls="tg-try-menu" label="Pick one of the game's lines" disabled=${!opts.length}
      title=${opts.length ? "Pick one of the game's lines to see it in the box (or type any words in the box)"
        : "No line of the game's was found for this box: type any words in the box"} onClick=${menu} />
  </div>`;
}
export function GameColors({ g }) {
  return html`<div class=${cx("tree-game paints", !g && "off")}>
    <div class="tree-row tg-head">
      <span class="tg-name" ...${tip(g ? GAME_COLORS_TIP : PAINTS_OFF_TIP)}><${Icon} name="brush" /><span class="eyebrow">Painted by the game</span></span>
    </div>
    ${!g ? null : g.roles.map((r) => html`<div key=${r.role} class="tree-row tgc-row" ...${tip({ head: r.label, lines: [
        `On the machine: ${r.hex} (${gameColorSrc(r)}). As the game ships: ${r.game}.`,
        r.mine ? "This line is drawn in it." : "Another line of the score panel is drawn in it.",
        ["Click the swatch", "pick a color"],
        r.picked ? ["Revert", "back to the game's own (or the color profile's)"] : null ] })}>
      <input type="color" class="tree-color" value=${r.hex} aria-label=${r.label}
        onChange=${(e) => call("text_scenes.tree_game_color", r.role, e.target.value)} />
      <span class=${cx("small ellip tgc-label", r.mine ? "" : "muted")}>${r.label}</span>
      <span class="small muted tgc-src">${gameColorSrc(r)}</span>
      ${r.picked ? html`<${Button} size="xs" kind="ghost" onClick=${() => call("text_scenes.tree_game_color", r.role, null)}>Revert<//>` : null}
    </div>`)}
  </div>`;
}

// PAD-468 (DragonRR): a line's words, fixed where it sits, and Previous / Next through every
// line of text of every scene (the lines the search finds, while it has words in it), so
// spelling and placement are checked here instead of in the game
const WORDS_TIP = { head: "Editable text", lines: [
  "The words this line shows. Change them and press Enter (or click away): the preview draws them at once, and Write puts them on the card.",
  "A line of the game's is the same edit as on the Text tab, which lists it too. A line you added keeps its words in this scene (Undo takes a change back).",
  "Type \\n for a line break.",
  "To step through every line of text, use the arrows by the search box (Enter / Shift+Enter in it)." ] };
// PAD-515: greyed out, not gone, on anything whose words cannot be changed here
const wordsOff = (p) => (p.words && p.words.locked ? (p.words.note || GAME_WRITES)
  : p.kind === "Text" ? "Its words cannot be changed here" : "Only a line of text has words");
// PAD-513 (DragonRR): the game writes this box itself, so words typed here would never show
const GAME_WRITES = "The game writes this line itself as it plays: change the game's own line on the Text tab";
// Simon (2026-11-20): Words "like the 'filled in by the game' box" - an EDITABLE TEXT bar: greyed with nothing else
// when the line cannot be changed here (no Previous / Next, no bytes or line count: the search box steps through
// the lines); lit, "Edit the text here" and the box full width inside the border. ("the up/down ... I can end up
// being flicked to a different scene": Previous / Next stay on the search box, Enter / Shift+Enter)
function Words({ p }) {
  const off = !p.words || !!p.words.locked;
  const w = p.words || { text: "" };
  const [draft, setDraft] = useState(w.text);
  useEffect(() => { setDraft(w.text); }, [p.id, w.text]);
  const len = [...draft].length;
  const over = w.limit != null && len > w.limit;
  const apply = (v) => { if (v !== w.text && v.trim()) call("text_scenes.tree_words", p.id, v); };
  return html`<div class=${cx("tree-game words", off && "off")}>
    <div class="tree-row tg-head">
      <span class="tg-name" ...${tip(off ? { head: "Editable text", lines: [wordsOff(p), "A line of text whose words you can change is lit here, with a box to type them in."] } : WORDS_TIP)}>
        <${Icon} name="edit" /><span class="eyebrow">Editable text</span></span>
      <span class="grow"></span>
      ${!off && w.edited ? html`<${Button} size="xs" kind="ghost" icon="undo" title=${`Back to the game's words: "${w.game}"`}
        onClick=${() => call("text_scenes.tree_words", p.id, null)}>Game's words<//>` : null}
    </div>
    ${off ? null : html`<div class="tree-row tg-what-row">
        <span class="small ellip tg-what grow">Edit the text here</span>
        ${w.limit != null ? html`<span class=${cx("small nw", over ? "err-ink" : "muted")}
          ...${tip(over ? "Too long: a line of a scene can take this many bytes at most." : "Its length in bytes, and the most a line of a scene can take.")}>
          ${len} / ${w.limit}</span>` : null}
      </div>
      <${Field} key=${p.id} sm cls="tg-words" value=${w.text} onChange=${setDraft} onCommit=${apply} bad=${over}
        title=${WORDS_TIP} />`}
  </div>`;
}

// PAD-534: how the game itself turns a layer as it draws it ("turned 48° clockwise")
function gameTurnText(g) {
  const deg = Math.abs(g.deg);
  const turn = deg < 0.5 ? "" : deg === 180 ? "turned upside down"
    : `turned ${deg}° ${g.deg > 0 ? "clockwise" : "anticlockwise"}`;
  return g.mirrored ? (turn ? `mirrored and ${turn}` : "mirrored") : turn;
}

// PAD-557 (DragonRR): what stays put when a size is set
const RESIZE_FROM = [
  { value: "corner", label: "Top-left", title: "Its top-left corner stays where it is, so X and Y keep their numbers. A corner dragged on the preview keeps the corner across from it." },
  { value: "middle", label: "Middle", title: "Its middle stays where it is: it grows or shrinks all round, so X and Y change. A corner dragged on the preview does the same." }];

// Simon (2026-11-20): "It says Draw 1:1 - makes no sense because it isn't": the picture line names the file's size
// and the size it shows, and the button says what it does - greyed out, with the reason, where it can't help
const picPct = (pic) => (pic.sx === pic.sy ? `${pic.sx}` : `${pic.sx} x ${pic.sy}`);
// Simon (2026-11-21): and what the Write puts on the card - the Images tab's Written (the most any scene shows it,
// with the layout as it is now; never more than the picture itself)
const picWritten = (pic) => (pic.written && (pic.written[0] !== pic.w || pic.written[1] !== pic.h)
  ? `; written at ${pic.written[0]} x ${pic.written[1]}` : "");
const picLine = (p) => (p.w != null && p.h != null
  ? `Picture ${p.pic.w} x ${p.pic.h} px, shown at ${Math.round(p.w)} x ${Math.round(p.h)} (${picPct(p.pic)}%)${picWritten(p.pic)}`
  : `Picture ${p.pic.w} x ${p.pic.h} px, drawn at ${picPct(p.pic)}%${picWritten(p.pic)}`);
const picMost = (pic) => (pic.most ? ` The most any scene shows it, with your layout as it is now: ${pic.most[0]} x ${pic.most[1]}${
  pic.written ? `, so the Write puts it on the card at ${pic.written[0]} x ${pic.written[1]} (never bigger than the picture itself; your own file stays full size in the project)` : ""}.` : "");
function oneToOneWhy(p, theme, stage) {
  if (!p.pic) return "Only a picture is drawn pixel for pixel";
  if (p.pic.sx === 100 && p.pic.sy === 100) return "It is already drawn pixel for pixel (100% of its file)";
  if (theme > 1) return `Showing theme ${theme}: moving and resizing change theme 1's layout, and this is theme ${theme}'s picture. Show theme 1 to draw theme 1's picture pixel for pixel.`;
  const [sw, sh] = stage || [1360, 768];
  if (p.pic.w > sw || p.pic.h > sh) return `At ${p.pic.w} x ${p.pic.h} it would be bigger than the ${sw} x ${sh} screen`;
  return "";
}
// the Selected box's kind picture (Simon, 2026-11-20); any other kind the blocks picture, its name in the tooltip
const SEL_KIND = { Bitmap: ["image", "A picture (Bitmap)"], Flipbook: ["film", "A flipbook (pictures in turn)"],
  Video: ["film", "A video"], Text: ["text", "A line of text"], Group: ["blocks", "A group of layers"] };
function TreeSide({ t, play, playFrame, openFont, find, searching, from }) {
  const p = t.props;
  const previewTheme = useNs("text_scenes").preview_theme || 1;
  const oneToOneOff = p ? oneToOneWhy(p, previewTheme, t.stage) : "";
  const [tint, setTint] = useState(p ? p.tint : "#ffffff");
  const [keepShape, setKeepShape] = useState(true);
  const isText = !!p && p.kind === "Text";
  useEffect(() => { if (p) setTint(p.tint); }, [p && p.id, p && p.tint]);
  const num = (label, value, onCommit, title, off) => html`<label class=${cx("tree-num", off && "tree-off")} ...${tip(title)}>
    <span class="lbl">${label}</span>
    <div class=${cx("field sm", off && "disabled")}><input type="number" value=${value ?? ""} disabled=${!!off} onChange=${(e) => onCommit(e.target.value)} /></div>
  </label>`;
  // Simon (2026-11-20): "Moment ... the drop down below it and the Frame lane should be in it's own panel",
  // Switchable parts on its own, and "Selected and for now, everything below it - panel on its own"
  return html`<div class="tree-side">
    <div class="tree-panel">
    <span class="eyebrow">Moment</span>
    <${Select} sm value=${t.moment} options=${t.moments} onChange=${(v) => call("text_scenes.tree_moment", v)}
      title="Which moment of the scene's timeline to show: where it rests, or one of its own labels." />
    <div class="scenes-ctl tree-frame-row">
      <span class="lbl">Frame</span>
      <div class="field sm tree-frame-n"><input type="number" min="1" max=${t.frames}
        value=${playFrame || t.frame} disabled=${!!play}
        onChange=${(e) => call("text_scenes.tree_moment", "f:" + e.target.value)} /></div>
      <span class="small muted nw">of ${t.frames}</span>
      <span class="grow"></span>
      ${t.frames > 1 ? html`<${Button} size="xs" kind=${play ? "primary" : ""} icon=${play ? "stop" : "play"}
        title=${play ? "Stop, and go back to the frame you were on" : "Play the scene's animation at its own speed (it loops)"}
        onClick=${() => call("text_scenes.tree_play", !play)}>${play ? "Stop" : "Play"}<//>` : null}
    </div>
    ${play && !play.done ? html`<span class="small muted">${(play.map || []).length ? `Drawing frame ${play.map.length} of ${play.frames}…` : "Working out the frames…"}</span>` : null}
    </div>
    ${(t.states || []).length ? html`<details class="tree-states tree-panel">
      <summary title="Parts of this scene that can look more than one way. The game's code picks which one shows; click to show or hide the list and preview each.">
        <span class="eyebrow">Switchable parts</span>
        <span class="small muted">${t.states.length} ${t.states.length === 1 ? "part" : "parts"}</span>
      </summary>
      <div class="small muted tree-states-hint">Each part below can look more than one way, and the game picks which while it runs (which monster, Locked or open). Pick one to see it here. This only changes the preview, not the card.</div>
      ${t.states.map((st, i) => html`<label key=${st.node} class="tree-state" title=${st.path}>
        <span class="small muted tree-state-n">${i + 1}.</span>
        <span class="small ellip">${st.name}</span>
        <${Select} sm value=${st.value} options=${st.options} onChange=${(v) => call("text_scenes.tree_state", st.node, v)} />
      </label>`)}
    </details>` : null}
    <div class="tree-panel">
    ${/* Simon (2026-11-20): SELECTED "the color profile style": SELECTED in a tag box, the name in a box, then "a small
      box at the end ... a bitmap graphic for bitmap (removing the text) a text graphic for text" */""}
    ${(() => {
      const many = p && (t.sels || []).length > 1;
      const name = !p ? "NONE" : many ? `${t.sels.length} selected` : p.name;
      const kind = p && !many ? p.kind : null;
      const [icon, what] = SEL_KIND[kind] || ["blocks", kind];
      return html`<div class="tree-selhead">
        <span class="tree-seltag">SELECTED</span>
        <span class=${cx("tree-selval mono", !p && "tree-selnone")} ...${tip(!p ? "Nothing selected"
          : many ? `${t.sels.length} layers selected` : `${p.name}${p.added ? " (added)" : ""}`)}>${name}</span>
        <span class=${cx("tree-selkind", !kind && "tree-selnone")} ...${tip(kind ? `${what}${p.added ? ", added" : ""}` : "")}>
          ${kind ? html`<${Icon} name=${icon} />` : null}</span>
      </div>`;
    })()}
    ${p && (t.sels || []).length > 1 ? html`<div class="tree-props">
      <div class="small"><b>${t.sels.length} selected</b></div>
      <div class="small muted">Drag any of them on the preview, or use the arrow keys, to move them together. Ctrl-click one to take it out; click one on its own to pick just that.</div>
      <div class="tree-row">
        <span class="lbl">Preview</span>
        <${Button} size="xs" title="Hide every selected layer in the preview only; the game is not changed (H)" onClick=${() => call("text_scenes.tree_view_many", t.sels, false)}>Hide<//>
        <${Button} size="xs" title="Show every selected layer in the preview again (H)" onClick=${() => call("text_scenes.tree_view_many", t.sels, true)}>Show<//>
      </div>
      <div class="tree-row">
        <span class="lbl">Game</span>
        <${Button} size="xs" title="Hide every selected layer in the game: Write leaves them out of the card, and the preview hides them too" onClick=${() => call("text_scenes.tree_visible_many", t.sels, false)}>Hide<//>
        <${Button} size="xs" title="Put every selected layer back in the game and the preview" onClick=${() => call("text_scenes.tree_visible_many", t.sels, true)}>Show<//>
      </div>
    </div>`
    : p ? html`<div class="tree-props">
      ${p.peek && p.view_off ? html`<div class="small muted">Hidden in the preview with its eye. It is shown on top while it is selected.</div>`
      : p.peek && p.view_in ? html`<div class="small muted">It sits in ${p.view_in}, hidden in the preview with its eye. It is shown on top while it is selected.</div>`
      : p.peek ? html`<div class="small muted">The game does not draw this at this moment. It is shown on top while it is selected; an edit holds wherever the game shows it.</div>` : null}
      ${p.hidden ? html`<div class="small in-game">${p.baked ? "Hidden in the game: an earlier Write hid it on the card this project was extracted from. Click its red stop sign in Layers to put it back."
        : "Hidden in the game: Write leaves it out of the card."}${p.view_off ? "" : " Its eye is open, so the preview still shows it."}</div>`
      : p.hid_in ? html`<div class="small in-game">It sits in ${p.hid_in}, hidden in the game: Write leaves it out of the card.</div>` : null}
      <${LookNote} k=${p.look} />
    </div>` : html`<div class="small muted">Click a picture or a line of text in the preview, or a row in Layers. Ctrl-click (or Shift-click) to pick several and move them together.</div>`}
    </div>
    ${/* Simon (2026-11-20): "Put filled in by game and painted by the game in their own panels rather than being
      together. Put 'words' below filled in by game" */""}
    ${p && (t.sels || []).length <= 1 ? html`<${GameFills} p=${p} proven=${t.fills_proven !== false} />
      <${Words} p=${p} find=${find} searching=${searching} />
      <${GameColors} g=${p.game_colors} />` : null}
    ${p && (t.sels || []).length <= 1 ? html`<div class="tree-panel tree-size">
      <div class=${cx("tree-pic", !p.pic && "tree-off")}>
        <span class="small muted ellip" ...${tip(p.pic ? `${picLine(p)}. The picture file's own size, then the size it shows on the screen here and how much that is of the file (the game scales it as it draws).${picMost(p.pic)} Anything but 100% is resized by the game as it draws, which can leave jagged edges: make the picture at the size it shows, replace it on the Images tab with Imported size ticked, then press Show pixel for pixel.`
          : "Only a picture has a size of its own to draw it at.")}>
          ${p.pic ? picLine(p) : "No picture of its own"}</span>
        <${Button} size="xs" kind=${p.one_to_one ? "primary" : ""} disabled=${!p.one_to_one && !!oneToOneOff}
          title=${p.one_to_one ? "On: drawn pixel for pixel. Click to put it back to the size it was before"
            : oneToOneOff || "Draw the picture pixel for pixel (100% of the file), keeping its top-left corner where it is. Click again to put it back"}
          onClick=${() => call("text_scenes.tree_one_to_one", p.id)}>Show pixel for pixel<//>
      </div>
      <${AnimBox} p=${p} />
      ${p.x != null ? null : html`<div class="small muted">Not on the glass at this moment.</div>`}
      <div class="tree-grid">
        ${num("X", p.x, (v) => call("text_scenes.tree_move", p.id, r3(Number(v) - exactBox(p).x), 0), "Left edge on the glass (px)", p.x == null)}
        ${num("Y", p.y, (v) => call("text_scenes.tree_move", p.id, 0, r3(Number(v) - exactBox(p).y)), "Top edge on the glass (px)", p.x == null)}
        ${num("W px", p.w, (v) => call("text_scenes.tree_set_pixels", p.id, v, null, keepShape), isText
          ? "The width of its box on the screen, in pixels. The words stay their size and wrap to fit inside it (the corner handles do the same)."
          : "Its width on the screen, in pixels (the screen is 1360 x 768)", p.w == null)}
        ${num("H px", p.h, (v) => call("text_scenes.tree_set_pixels", p.id, null, v, keepShape), isText
          ? "The height of its box on the screen, in pixels. The words stay their size."
          : "Its height on the screen, in pixels", p.w == null)}
        <label class=${cx("small tree-keep tree-span", (isText || p.w == null) && "tree-off")} ...${tip(isText
          ? "A line of text's box takes any width and height: its words keep their size."
          : "On: a new width or height resizes it both ways, so it keeps its shape. Off: it stretches one way only.")}>
          <input type="checkbox" checked=${keepShape && !isText} disabled=${isText || p.w == null}
            onChange=${(e) => setKeepShape(e.target.checked)} /> Keep its shape
        </label>
        <div class=${cx("tree-cell tree-span", p.x == null && "tree-off")}>
          <span class="lbl" ...${tip(isText
            ? "What stays put when Size % or a corner drag resizes it. W px / H px on a line of text keep the side its words sit on."
            : "What stays put when Size %, Width %, Height %, W px / H px or a corner drag resizes it")}>Resize from</span>
          <${Seg} value=${from || "corner"} options=${RESIZE_FROM} onChange=${(v) => call("text_scenes.tree_resize_from", v)} />
        </div>
        <div class="tree-wide">${num("Size % of original", p.scale === p.scale_y ? p.scale : "", (v) => call("text_scenes.tree_set_scale", p.id, v), isText
          ? "The size of the words (and their box with them), both ways at once; 100 = the size the game ships"
          : "Both ways at once; 100 = the original art's place and size, as the game ships it. A replacement picked with an older version of PAD is fitted into that place, so it is 100 here too; one picked now is placed full size, pixel for pixel, where the original was (the picture line above says how much of its file that is, and what the Write puts on the card).")}</div>
        ${num("Width %", p.scale, (v) => call("text_scenes.tree_set_size", p.id, v, null), "Stretch it sideways only")}
        ${num("Height %", p.scale_y, (v) => call("text_scenes.tree_set_size", p.id, null, v), "Stretch it up and down only")}
        ${num("Turn °", p.rotate, (v) => call("text_scenes.tree_set_rotation", p.id, v), "How far you have turned it from as shipped, in degrees clockwise (0 = as shipped), on top of any turn the game gives it")}
        <div class="tree-cell tree-two">
          <${Button} size="xs" title="Turn it 90° anticlockwise" onClick=${() => call("text_scenes.tree_rotate", p.id, -90)}>⟲ 90°<//>
          <${Button} size="xs" title="Turn it 90° clockwise" onClick=${() => call("text_scenes.tree_rotate", p.id, 90)}>⟳ 90°<//>
        </div>
        ${p.game_turn ? html`<div class="small muted tree-span">The game draws it ${gameTurnText(p.game_turn)}${p.pic
          ? ". The Images tab shows its picture as it is stored, not turned" : ""}. Turn ° is your own turn on top.</div>` : null}
        <label class="tree-num" ...${tip("The color it is drawn in (white = as shipped)")}>
          <span class="lbl">Tint</span>
          <input type="color" class="tree-color" value=${tint} onInput=${(e) => setTint(e.target.value)}
            onChange=${(e) => call("text_scenes.tree_tint", p.id, e.target.value, p.alpha)} aria-label="Tint" />
        </label>
        ${num("Opacity %", p.alpha, (v) => call("text_scenes.tree_tint", p.id, tint, v), "100 = as shipped")}
      </div>
      <div class="tree-btns">
        <${Button} size="xs" title=${p.hidden ? "Put it back in the game and the preview" : "Hide it in the game: Write leaves it out of the card, and the preview hides it too"}
          onClick=${() => call("text_scenes.tree_visible", p.id, p.hidden)}>${p.hidden ? "Show in game" : "Hide in game"}<//>
        <${Button} size="xs" title="Draw it above the next layer" onClick=${() => call("text_scenes.tree_order", p.id, "up")}>Forward<//>
        <${Button} size="xs" title="Draw it below the layer before it" onClick=${() => call("text_scenes.tree_order", p.id, "down")}>Back<//>
        <${Button} size="xs" title="Draw it above every other layer beside it" onClick=${() => call("text_scenes.tree_order", p.id, "front")}>To front<//>
        <${Button} size="xs" title="Draw it below every other layer beside it" onClick=${() => call("text_scenes.tree_order", p.id, "back")}>To back<//>
        <${Button} size="xs" title=${p.added ? "Take this added layer out of the scene" : "Put it back as the game shipped it"}
          onClick=${() => call("text_scenes.tree_reset", p.id)}>${p.added ? "Remove" : "As shipped"}<//>
      </div>
      <div class="small muted">Layer ${p.layer} of ${p.layers}</div>
      ${openFont ? html`<div class=${cx("tree-row", !(isText && p.font) && "tree-off")}>
        <${Button} size="xs" icon="text" disabled=${!(isText && p.font)} title=${{ head: "Font controls", lines: [
          "Opens the Font bar on the right edge: this line's font, size, italic, letter width, spacing, wrapping, where its words sit in its box, Fit box to text and its drop shadow.",
          isText && p.font ? null : isText ? "Not for this line: its font is not known." : "Only a line of text has a font."] }}
          onClick=${openFont}>Font controls<//>
        <span class="small muted ellip">${!(isText && p.font) ? (isText ? "Its font is not known" : "Only a line of text has a font")
          : p.font.style ? `${p.font.style}, ${p.font.size} px` : `${p.font.size} px`}</span>
      </div>` : null}
    </div>` : null}
    ${(t.notes || []).length ? html`<div class="small warn-ink">${t.notes.join("; ")}</div>` : null}
  </div>`;
}

// The list of edits (DragonRR, PAD-540): opened from "N edits, not written yet", it stands in
// for the scene list.  Every scene's edits, the selected scene's first: click one to go to its
// scene with what it changed selected; Reset takes that one edit back (Undo puts it back).
function EditList({ list, t }) {
  const n = list.reduce((a, g) => a + g.edits.length, 0);
  const sel = t && t.sel;
  return html`<div class="sc-edits">
    <div class="row sc-edits-hd">
      <span class="h2 grow">Edits${n ? ` (${n})` : ""}</span>
      <${Button} size="sm" icon="left" cls="sc-list-hide" title="Back to the scene list"
        onClick=${() => call("text_scenes.edit_list", false)}>Scenes<//>
    </div>
    <div class="sc-edits-body">
      ${n ? null : html`<p class="small muted sc-edits-none">No scene has an edit: every one is as the game shipped it.</p>`}
      ${list.map((g) => html`<div key=${g.card} class="sc-edits-scene">
        <div class="row sc-edits-sh" ...${tip(g.d || g.card)}>
          <span class="ellip grow">${g.label}</span>
          ${g.here ? html`<span class="small acc-ink nw">this scene</span>` : null}
          <span class="small muted nw">${g.edits.length}</span>
        </div>
        ${g.edits.map((e) => html`<div key=${e.i + ":" + e.sig} role="button" tabindex="0"
            class=${cx("sc-edit-row", g.here && sel === e.node && "on", !g.d && "gone")}
            onClick=${() => g.d && call("text_scenes.edit_list_pick", g.card, e.i)}
            onKeyDown=${(ev) => { if ((ev.key === "Enter" || ev.key === " ") && g.d) { ev.preventDefault(); call("text_scenes.edit_list_pick", g.card, e.i); } }}
            ...${tip({ head: `${e.name}: ${e.what}`, lines: g.d ? [["Click", "go to its scene with it selected"],
              ["Revert", "take this edit back (Ctrl+Z on its scene puts it back)"]] : ["Its scene is not in this project."] })}>
          <span class="small muted sc-edit-n">${e.i + 1}</span>
          <span class="sc-edit-txt"><span class="ellip sc-edit-name">${e.name}</span>
            <span class="ellip small muted sc-edit-what">${e.what}</span></span>
          <${Button} size="xs" kind="ghost" icon="undo" disabled=${!g.d}
            onClick=${(ev) => { ev.stopPropagation(); call("text_scenes.edit_list_reset", g.card, e.i, e.sig); }}>Revert<//>
        </div>`)}
      </div>`)}
    </div>
  </div>`;
}

// PAD-539 (DragonRR): a project extracted from a card a Write changed goes back to THAT card
const baseWord = (t) => t.base_note ? " " + t.base_note.lines[1] : "";

// The whole scene's actions, in the bar under the preview: add a picture or a line of text,
// undo, put the scene back as shipped; and (PAD-539) the word that "as shipped" is that card.
function TreeActions({ t }) {
  const [adding, setAdding] = useState(false);
  const [words, setWords] = useState("");
  return html`<div class="row tree-actions">
    <${Button} drop size="sm" kind="ghost" icon="plus" title="Add a picture of your own (PNG, JPG or WEBP) to this scene"
      onClick=${() => call("text_scenes.tree_add_picture")}>Picture…<//>
    <${Button} size="sm" kind="ghost" icon="plus" title="Add a line of text to this scene"
      onClick=${() => { setWords(""); setAdding(true); }}>Text…<//>
    <${SnapButton} />
    <span class="tree-actions-sep"></span>
    <${Button} size="sm" kind="ghost" icon="undo" disabled=${!t.can_undo} title="Undo the last edit in this scene, an eye click in Layers too (Ctrl+Z)"
      onClick=${() => call("text_scenes.tree_undo")}>Undo<//>
    <${Button} size="sm" kind="ghost" icon="redo" disabled=${!t.can_redo} title="Redo the edit or eye click just undone (Ctrl+Y or Ctrl+Shift+Z)"
      onClick=${() => call("text_scenes.tree_redo")}>Redo<//>
    <${Button} size="sm" kind="ghost" iconRight="down" disabled=${!t.edits && !t.all_edits && !t.view_apart && !t.theme_scenes}
      title="Put this scene (or every scene) back: as the last Write left it, or as the game shipped it"
      onClick=${(e) => openMenu(e.currentTarget, [
        { label: "Back to the last Write (this scene)", icon: "undo", disabled: t.built !== "changed",
          title: t.built === "theme" ? "A theme's own scene has no last Write to go back to."
            : t.built === "none" ? "No Write has been made from this project folder yet."
            : t.built === "same" ? "Nothing in this scene has changed since the last Write."
            : "Drop every edit made to this scene since the last Write put it on a card.",
          onClick: () => call("text_scenes.tree_revert_built") },
        { label: "Preview eyes as in the game (this scene)", icon: "eye", disabled: !t.view_apart,
          title: "Every eye back to what the game shows, as when the scene was first opened: shut on the layers hidden in the game, open on the rest. The card is not changed.",
          onClick: () => call("text_scenes.tree_view_reset") },
        { label: "As shipped (this scene)", icon: "refresh", disabled: !t.edits,
          title: "Put this scene back the way the game shipped it. Its color profiles and replaced pictures stay: Reset… in the project menu puts those back." + baseWord(t), onClick: () => call("text_scenes.tree_clear") },
        { sep: true },
        t.theme > 1 ? { label: "Same as theme 1 (every scene)…", icon: "trash", disabled: !t.theme_scenes,
          title: t.theme_scenes ? "Drops every scene this theme has of its own, so it shows theme 1's. The other themes do not change."
            : "This theme has no scenes of its own.",
          onClick: () => call("text_scenes.tree_clear_all") }
        : { label: "As shipped (every scene)…", icon: "trash", disabled: !t.all_edits,
          title: "Put every scene in this project back the way the game shipped it. Color profiles and replaced pictures stay: Reset… in the project menu puts those back." + baseWord(t),
          onClick: () => call("text_scenes.tree_clear_all") },
      ])}>Revert<//>
    ${t.built === "same" && t.edits ? html`<button type="button" class="small nw ok-ink sc-edits-open"
        onClick=${() => call("text_scenes.edit_list", true)} ...${tip({ head: STATE_TIP.written,
          lines: [["Click", "list every edit: go to one, or Revert it"]] })}><span class="sc-dot written"></span> Written to a card</button>`
      : t.edits || t.built === "changed" ? html`<button type="button" class="small nw warn-ink sc-edits-open"
          onClick=${() => call("text_scenes.edit_list", true)} ...${tip({ head: "Edits are kept as you make them; there is nothing to save. The next Write puts them on the card.",
            lines: [["Click", "list every edit: go to one, or Revert it"]] })}>
          <span class="sc-dot edited"></span> ${t.edits ? `${t.edits} edit${t.edits === 1 ? "" : "s"}` : "Back as shipped"}, not written yet</button>` : null}
    ${t.base_note ? html`<span class="small nw warn-ink sc-base-note" ...${tip({ head: t.base_note.head, lines: t.base_note.lines })}>
        <${Icon} name="info" /> ${t.base_note.chip}</span>` : null}
    ${(t.hidden_names || []).length ? html`<span class="small nw warn-ink"
        title=${`Hidden in the game, so the machine never draws it: ${t.hidden_names.join(", ")}. Click the red stop sign at the end of its row in Layers to put it back.`}>
        <${Icon} name="eye-off" /> ${t.hidden_names.length} hidden in game</span>` : null}
    ${adding ? html`<${Modal} title="Add a line of text" onClose=${() => setAdding(false)}
        footer=${html`<${Button} onClick=${() => setAdding(false)}>Cancel<//><${Button} kind="primary"
          disabled=${!words.trim()} onClick=${() => { setAdding(false); call("text_scenes.tree_add_text", words); }}>Add<//>`}>
      <p class="small muted" style="margin-top:0">Written in the font and size of the selected line (or the scene's first one), in the middle of the screen: drag it where you want it.</p>
      <${Field} value=${words} onChange=${setWords} placeholder="Words" />
    <//>` : null}
  </div>`;
}

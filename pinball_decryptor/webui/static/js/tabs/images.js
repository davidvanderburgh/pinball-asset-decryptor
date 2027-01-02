// Replace Images (the Tk tab's _build_image_tab): scan the project folder
// for image slots, filter and group them, pick / clear / keep-size a
// replacement, and compare the original with it.  Every rule lives in
// webui/tabs/images.py; this is the view.
// PAD-463 (DragonRR): the Video tab's color work on pictures.  The panes draw
// through the color profiles (Preview colors, and Original / With its color
// profile on each), Compare puts up to four pictures side by side beside the
// Colors bar, and several pictures selected are one target for the bar.

import { html, Roll, useEffect, useLayoutEffect, useMemo, useRef, useState, PageHead, Button, Field, Select, Seg,
         Check, Chip, Note, Table, useLanding, Empty, Modal, openMenu, menuOpen, Icon, Spinner, tip, call, thumbUrl, cx, Twist }
  from "../core/ui.js";
import { MarkCell, MARK_TIP, MARK_W, PickBar, markMenu, markWord, showMarks } from "../core/marks.js";
import { fonts, headWidth, rowMin, widest } from "../core/colfit.js";
import { skelRows } from "../core/skeleton.js";
import { useNs } from "../core/store.js";
import { SharpenRow, SharpLayer } from "../core/sharpen.js";
import { arrive, growFrom } from "../core/morph.js";
import { UndoButtons } from "../core/undobuttons.js";
import { LookRow } from "../core/look.js";
import { ColorBar, barOpenAtStart, rememberBarOpen } from "./color_pane.js";
import { OriginalsWindow } from "./originals.js";
import { testCol } from "../core/testtick.js";
import { SetPicker, SetStrip } from "../core/image_sets.js";
import { UnlockBox } from "../core/unlock_box.js";
import { ContentSearch } from "../core/content_search.js";
import { PixelEditor } from "./pixel_edit.js";
import { MakePicture } from "./make_picture.js";
import { Repaint } from "./repaint.js";
import { CutoutModal, CUTOUT_TIP } from "./cutout.js";
import { DotClipModal, DOT_CLIP_TIP } from "./dot_clip.js";
import { useWipe, useWipeOn, WipeCover, WipeSwitch } from "../core/wipe.js";
import { FlipbookCanvas, useFlipbook } from "../core/flipbook.js";
import { ThemeFade } from "../core/themefade.js";

export const css = true;

const GROUP = "::grp::";
const UNDO_NONE = "Nothing to undo yet. Choosing or clearing a replacement, Keep size and the color switches can all be undone.";
const PLAY_TIP = "Plays the whole animation here at the game's speed. The Replacement side uses your pictures, and the game's own where you have none.";
const NO_WIPE = "Pick a replacement for this picture to compare the two.";
const WEB_PICTURES = new Set(["png", "jpg", "jpeg", "gif", "bmp", "webp"]);

// Tk wording (gui/main_window.py _build_image_tab and the shared row helpers)
const INTRO = "Assign a replacement image to any slot — it's auto-scaled and converted to the slot's format — then build the update on the Write tab.";
const PILLOW = "Pillow not found — replacing images needs Pillow to scale + re-encode images. Install it with “Install Missing”.";
const SOURCE_TIP = "Show only images from one store: plain files on the card, scene.assets textures, radium-embedded images, or per-character font glyph slices (the Source column).";
const SHOW_TIP = "Narrow the list by what you've already done to it. Changed = the slots with a pending replacement or already changed on disk by a previous build. Unchanged = everything you haven't touched yet, so a part-finished pass is what's left in front of you instead of something to scroll past.";
const GROUP_TIP = "Group the images under the scene / animation they belong to (in play order), so a whole animation can be reviewed — or bulk-replaced via right-click — as one unit.";
const FONTS_TIP = "Preview any game font (type your own text, rendered from the real glyphs) and import a desktop font into it — letters are auto-fitted into the space each character has. Stern Spike 2.";
const MORE_TIP = "More: Export CSV, Clear replacements…, Save / load settings";
const CSAVE_TIP = "Save a copy of every picture with a color profile attached (green palette), with that profile baked in, into a folder you pick. To save others, select them, right-click and save them. The project and the card are not changed.";
const CSV_TIP = "Save every row of the list as a spreadsheet (CSV), exactly as it reads here.";
const ANIM_TIP = "Puts a folder of your own pictures into every frame of this animation, in name order (frame2 comes before frame10). Each one is fitted into its frame keeping its shape. Nothing changes until you confirm.";
const FOLDER_TIP = "Pick a folder of your own files and each one becomes the replacement for the slot with the same name — for a whole set you reworked outside the app, like every clip made black and white. The file type and capital letters don't have to match (Intro.mp4 is used for Intro.mov and converted to suit it), and subfolders are fine. Nothing changes until you confirm, and every file left out is named in the log.\n\nKeep the extract's own files where they are: files dropped into the project folder only count under the card's exact name.";
const ORIGINALS_TIP = "Find the files your replacements were made from in a folder of your own, by how they look: the names don't matter.\n\nFor picks that are copies off a card, like the ones \"Transfer Mods to New Version\" takes from an extract of a built card: those pictures were already squeezed into the card's format once by the Write that built that card. With your own files picked instead, the next Write converts from them. Nothing changes until you press Use.";
const SAME_TIP = "Compare every replacement on this tab with the game's own picture it replaces, pixel for pixel, and clear the ones that are the same picture, “Correct its colors for the machine” on or not. A file saved again (other bytes, same pixels) counts as the same. You see how many first and nothing is cleared until you say yes; your own files are untouched.";
const CLEAR_TIP = "Drop every replacement picked on this tab in one go — for starting a project over without clearing 48 rows one at a time. It only drops the picks: your own files are untouched, and a slot already built into the project folder keeps the bytes it has (use “Revert all changes…” on the Write tab for those). To clear only some, select the rows — click, then Shift-click or Ctrl-click — and right-click the selection.";
// PAD-534: the scene(s) a picture is in, and how the game turns it there
const SCENES_TIP = "Where the game draws this picture. The picture here is the file as it is stored; a scene can draw it turned or mirrored, as the Scenes tab shows.";
// Simon (2026-11-21): "Keep original size" needed a better name; "Own size is somewhat confusing. Imported size
// would be better." On: the picture keeps the size and shape it was imported at and is written for the screen
// (Written); off squeezes it into the original's pixels.
const KEEP_TIP = "Imported size. On (a new pick starts on): your picture keeps the size and shape you imported it at, is placed full size where the original was (scale and move it on the Scenes tab), and is written at the most the screen shows it (the Written column): never bigger than you imported it. Off: it is squeezed into the original's exact pixels. Needs an image build (not a direct SD write). A picture nothing in its scene draws by size is squeezed instead, and the log says so.";
// Simon (2026-11-21): the resolution columns, short names, his words in the tooltips
const RES_TIPS = {
  res: "Original: the resolution of the original asset pulled from the raw image.",
  imp: "Imported: the resolution of the graphic you chose. It stays full size in your project however big it is; only the card gets the Written size.",
  cur: "Current: the highest resolution you have set by scaling for this asset in the scenes (the biggest the game shows it, its zoom included); you may have other, lower resolutions set.",
  wri: "Written: the maximum resolution PAD will write to the card. Orange: smaller than you imported it, because the screen never shows more. Amber Current: the game shows it bigger than your picture, so it may look soft.",
  org: "Origin: Original is the official card's asset; Custom is not the official card's, but was on the card this project was extracted from.",
};
// PAD-1547: a small picture painted pixel by pixel, saved as its replacement
const PIXEL_TIP = "Paint this picture pixel by pixel and save it as its replacement. For small pictures (up to 256 × 256), such as Sonic's ring display frames.";
const MAKE_TIP = "Describe a picture in words and this PC paints four to choose from, at this slot's size. Nothing is uploaded.";
const REPAINT_TIP = "Changes the picture that is here after a few words: a new style, or one thing removed or swapped. Nothing is uploaded.";
const REP_TIP = "Click to choose a replacement for this image (double-click the row does the same), or drop an image file on the row.";
// PAD-312: the chosen-files color profile, baked into this picture as it is staged
const COLOR_TIP = "Green: a color profile is attached to this file. The Color profile tab's individual files profile is baked into it when you build. Red: no color profile is attached; it goes on the card as it is. Blue lock: the game's own picture, never touched (open the Images padlock under Advanced to give it a palette too). Click a palette to attach or detach it. Select several pictures (Shift-click or Ctrl-click) and pick a profile in the Colors bar to give it to all of them.";
// PAD-368: the profile a file has, for its tooltips (null where the Color column is not offered);
// PAD-369: a {profile} line, drawn in the one color every tooltip gives it (core/ui.js)
const profileLine = (r, cs) => (r.cl ? { profile: "None" } : r.c == null ? null
  : { profile: r.c ? ((cs.own_names || {}).images || {})[r.r] || cs.asset_name || "Recommended" : "None" });
// PAD-335: the same blue lock / red / green palette as the Video tab's Color column
const colorTip = (r, cs) => (r.cl
  ? { head: "Color: the game's own picture", lines: [
      profileLine(r, cs),
      "Stern made it for the machine's screen, so the individual files profile is not offered on it.",
      "Choose a replacement to correct a picture of your own, or open the Images padlock (Advanced)."] }
  : { head: r.c ? "Color profile attached to this file" : "No color profile attached to this file", lines: [
      profileLine(r, cs),
      ["Click", r.c ? "detach the color profile" : "attach the color profile"],
      r.c ? "Its color profile is baked into this picture when you build. Open Colors with it selected to give it one of its own."
        : "It goes on the card as it is.",
      r.cb ? "Your own picture from an earlier build: corrected from its uncorrected copy when you build."
        : r.cg ? "The game's own picture, unlocked: corrected from its original when you build."
        : r.co ? "Set for this picture." : r.c ? "Attached by the old Every replaced picture box, still ticked in this project." : null] });
// PAD-463: Compare, as on the Video tab
const COMPARE_TIP = "Show the selected pictures side by side, big, beside the Color profiles bar: up to 4 (Ctrl-click or Shift-click rows to select them). One picture shows its Original beside its Replacement.\n\nClick a picture there and the bar changes its colors, so you see a profile or a slider on it against the others as you go.";
const UNLOCK_TIP = "Advanced. Off: the original extracted images are locked (blue lock), and only the pictures you replace can have the individual files color profile baked in. On: every picture on this tab gets a palette, so a color profile can be attached to an extracted image too, whatever is drawn in it now. It is staged from its original extracted copy when you build, so building again never corrects it twice. The same box as the Scenes tab's Advanced box beside Preview colors; Video has its own. Turning it off puts the extracted images back as they were.";

const TAG_CLS = { assigned: "img-picked", changed: "img-ondisk", foreign: "img-stray", missing: "img-stray" };

// Column widths (Tk _persist_tree_columns + _autosize_tree_columns).  A
// column the user dragged keeps that width (saved by images.save_widths);
// the others fit their widest cell and heading, capped at 480 px.  Original
// Image and Replacement share what is left, as the design has it.
const AUTOSIZE_MAX = 480;
// the Tk tree's minwidths
const MIN_W = { th: 36, "#0": 160, n: 50, res: 64, imp: 64, cur: 64, wri: 64, fmt: 80, src: 70, org: 58, mark: 58, keep: 64, color: 56, rep: 110 };
const FIT_COLS = [["n", "Images"], ["res", "Original"], ["imp", "Imported"], ["cur", "Current"], ["wri", "Written"], ["fmt", "Format"], ["src", "Source"], ["org", "Origin"], ["mark", "Mark"], ["keep", "Imported size"], ["color", "Color"]];
const fit = (key, w) => Math.max(MIN_W[key] || 36, Math.min(AUTOSIZE_MAX, Math.ceil(w)));

const base = (p) => { const s = String(p || "").replace(/\\/g, "/"); return s.slice(s.lastIndexOf("/") + 1); };
const dirOf = (p) => { const s = String(p || ""); const i = s.lastIndexOf("/"); return i < 0 ? "" : s.slice(0, i + 1); };
const extOf = (p) => { const b = base(p); const i = b.lastIndexOf("."); return i < 0 ? "" : b.slice(i + 1).toLowerCase(); };

function slotAt(s, i) {
  const c = s["rows_" + (i >> 8)];
  return c ? c[i & 255] : null;
}

// A preview picture: the Tk panes' own renderer (core.image.thumbnail_png),
// asked for at the size the box has on screen.  look (PAD-463): the token of the
// colour steps it is drawn through (images.py look.keys / a Compare picture's key).
// grow: the list whose clicked thumbnail this picture grows out of (core/morph.js).
// None in the wipe: the browser flies the picture without the wipe's clip, over your version.
// what: the row it belongs to, for a pane a theme picked fades in (core/themefade.js).
// sharp: this is the pane "Sharpen with AI" works in; compare: the line to drag is on it (PAD-2766).
function Thumb({ path, ver, empty, label, cls = "", look = null, grow = "", onShape = null, player = null, side = "orig", what = "",
                 sharp = null, compare = false }) {
  const ref = useRef(null);
  const [box, setBox] = useState(null);
  const [src, setSrc] = useState("");
  const [busy, setBusy] = useState(false);
  // the picture asked for, and the one really on screen (its <img> has loaded)
  const want = path ? [path, ver, look || ""].join("|") : "";
  const [on, setOn] = useState("");
  const put = useRef({ src: "", want: "" });
  const landed = () => setOn(put.current.want);
  const swap = (r) => {
    const same = !r || r === put.current.src;         // no new <img> load will come
    put.current = { src: r, want };
    setSrc(r);
    if (same) landed();
  };
  useLayoutEffect(() => {
    const el = ref.current;
    if (!el) return;
    let t = null;
    const measure = () => {
      clearTimeout(t);
      t = setTimeout(() => {
        const w = el.clientWidth, h = el.clientHeight;
        setBox((b) => (b && Math.abs(b.w - w) < 24 && Math.abs(b.h - h) < 24 ? b : { w, h }));
      }, 120);
    };
    measure();
    if (typeof ResizeObserver === "undefined") return () => clearTimeout(t);
    const ro = new ResizeObserver(measure);
    ro.observe(el);
    return () => { clearTimeout(t); ro.disconnect(); };
  }, []);
  useEffect(() => {
    if (!path || !box || box.w < 20) { swap(""); setBusy(false); return; }
    let alive = true;
    const dpr = Math.min(2, window.devicePixelRatio || 1);
    setBusy(true);
    call("images.thumb", path, Math.round((box.w - 8) * dpr), Math.round((box.h - 8) * dpr), look || null).then((r) => {
      if (!alive) return;
      const show = () => { if (alive) { swap(r || ""); setBusy(false); } };
      if (!grow) { show(); return; }
      arrive(grow, () => {
        const im = ref.current && ref.current.querySelector("img");
        return im && im.getAttribute("src") === r ? im : null;
      }, show);
    });
    return () => { alive = false; };
  }, [path, ver, look, box && box.w, box && box.h]);
  return html`<div class=${cx("thumb img-pic", cls)} ref=${ref} aria-label=${label}>
    ${player ? html`<${FlipbookCanvas} player=${player} side=${side} label=${`${label}, playing`} />`
      : src ? html`<img src=${src} alt=${label || ""} onError=${landed}
          onLoad=${(e) => { landed(); if (onShape) onShape(e.target.naturalWidth / e.target.naturalHeight); }} />`
      : busy ? html`<${Spinner} />`
      : !path && empty ? html`<span class="img-empty small">${empty}</span>` : null}
    ${sharp && sharp.pick && path ? html`<${SharpLayer} key=${`${sharp.rel}|${sharp.pick}`} s=${sharp} compare=${compare}
      ready=${path !== sharp.pick && on === want} idle=${!player}><${Picked} path=${sharp.pick} ver=${ver} look=${look} box=${box} /><//>` : null}
    ${what ? html`<${ThemeFade} shown=${player ? `play|${want}` : on} busy=${!player && on !== want} what=${what} />` : null}
  </div>`;
}

// PAD-2766: the picture as picked, for the line over the sharpened one
function Picked({ path, ver, look, box }) {
  const [src, setSrc] = useState("");
  useEffect(() => {
    if (!box || box.w < 20) return undefined;
    let alive = true;
    const dpr = Math.min(2, window.devicePixelRatio || 1);
    call("images.thumb", path, Math.round((box.w - 8) * dpr), Math.round((box.h - 8) * dpr), look || null)
      .then((r) => { if (alive) setSrc(r || ""); });
    return () => { alive = false; };
  }, [path, ver, look, box && box.w, box && box.h]);
  return src ? html`<img src=${src} alt="As picked" />` : null;
}

// PAD-463 (DragonRR): the Video tab's Original / With its color profile switch, on each of
// the two panes: the picture as it is, or drawn through its color profile, attached or not.
// Only the pane changes (images.py set_pane_view); the palette is what attaches it.
const PROFILE_WORDS = "With its color profile";
function PaneView({ side, view, look }) {
  if (!view) return null;
  const filesOn = !!(look.on && (look.sw || {}).files);
  const plainTip = side === "orig" ? "The game's picture without its color profile."
    : "Your replacement as you made it, without its color profile.";
  const options = [
    { value: "plain", label: view.plain, title: { head: view.plain, lines: [plainTip,
      "The other Preview colors switches still apply."] } },
    { value: "profile", label: PROFILE_WORDS, disabled: !filesOn, title: { head: PROFILE_WORDS, lines: [
      { profile: view.name },
      filesOn ? (view.on ? "The picture drawn through the color profile attached to it, as the card gets it."
        : "The picture drawn through its color profile as it would be attached. It is not attached: click its palette for that.")
        : "Tick Individual files under Preview colors to see it.",
      "Only this pane changes: nothing is attached or changed."] } },
  ];
  return html`<div class="row img-view">
    <${Seg} value=${view.view} options=${options} onChange=${(v) => call("images.set_pane_view", side, v)} />
    <span class="small ellip">${!filesOn ? html`<span class="muted">Individual files is off under Preview colors.</span>`
      : html`Color profile: <span class="icm-cp">${view.name}</span>${view.on ? null
        : html`<span class="muted">, not attached</span>`}`}</span>
  </div>`;
}

// ----------------------------------------------------------------- Compare
// PAD-463 (DragonRR): the Video tab's Compare (PAD-440) for pictures: up to four side by
// side, big, beside the Color profiles bar.  Each is drawn through its own colors
// (images.py _cmp_steps), so a profile picked or a slider moved shows on the picture
// clicked, against the others, as it is made.  The picture clicked is the bar's.

// a clear mark on each picture that is the game's own, locked or not
function CmpBadge({ row, cs }) {
  if (!row) return null;
  if (row.cl) return html`<span class="icm-badge locked" ...${tip(colorTip(row, cs))}><${Icon} name="lock" />Locked</span>`;
  if (row.cg && !row.cb && row.c != null) return html`<span class="icm-badge unlocked" ...${tip(colorTip(row, cs))}><${Icon} name="unlock" />Game's own picture</span>`;
  return null;
}

// its palette under it, so a color profile is attached from here as from the list
function CmpColor({ t, row, cs }) {
  if (!row || (row.c == null && !row.cl)) return null;
  if (row.cl) return html`<div class="row icm-color">
    <span class="img-color locked" ...${tip(colorTip(row, cs))}><${Icon} name="lock" /></span>
    <span class="small ellip muted">The game's own picture, locked: open the Images padlock (Advanced) to give it a color profile.</span>
  </div>`;
  const stock = row.cg && !row.cb;
  const line = profileLine(row, cs);
  return html`<div class="row icm-color">
    <button type="button" class=${cx("img-color", row.c ? "on" : "off", row.co && !row.cg && "own")}
      aria-pressed=${row.c ? "true" : "false"} aria-label="Attach or detach this picture's color profile" ...${tip(colorTip(row, cs))}
      onClick=${(e) => { e.stopPropagation(); call("images.set_color", row.r, !row.c); }}><${Icon} name="palette" /></button>
    <span class="small ellip">${!row.c ? "No color profile attached"
      : t.side === "orig" && !stock ? "The original, as it is now."
      : html`Color profile: <span class="icm-cp">${line ? line.profile : ""}</span>`}</span>
  </div>`;
}

function CmpTile({ t, row, cs, active, onPick, canRemove }) {
  const pane = t.pane || {};
  const sides = (t.sides || []).map(([value, label]) => ({ value, label }));
  const name = base(t.rel);
  return html`<div class=${cx("icm-tile", active && "on")}>
    <div class="row icm-tilehd">
      <span class="mono small ellip icm-name" ...${tip({ head: t.rel, lines: [pane.label ? `${pane.title}: ${pane.label}` : pane.title] })}>${name}</span>
      <span class="grow"></span>
      ${sides.length > 1 ? html`<${Seg} value=${t.side} options=${sides} onChange=${(v) => call("images.compare_side", t.id, v)} />`
        : html`<span class="small muted nw">${pane.title || "Original"}</span>`}
      <${Button} size="xs" kind="ghost" icon="x" title="Take this picture out of Compare" disabled=${!canRemove}
        onClick=${() => call("images.compare_remove", t.id)} />
    </div>
    <div class="icm-screen" role="button" tabindex="0" aria-pressed=${active ? "true" : "false"}
        aria-label=${"Pick " + name + " for the Color profiles bar"}
        onClick=${onPick} onKeyDown=${(e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); onPick(); } }}
        ...${tip(active ? "The picture the Color profiles bar changes." : "Click: the Color profiles bar changes this picture's colors.")}>
      <${Thumb} cls="icm-pic" path=${pane.path} ver=${t.id} look=${t.key} empty=${pane.path ? "" : "nothing to show"} label=${name} what=${t.rel} />
      <${CmpBadge} row=${row} cs=${cs} />
    </div>
    <${CmpColor} t=${t} row=${row} cs=${cs} />
  </div>`;
}

function CompareView({ cmp, byRel, cs, look, active, setActive, onOpenColors, unlock, running }) {
  const tiles = cmp.tiles || [];
  const ref = useRef(null);
  useEffect(() => { if (ref.current) ref.current.focus({ preventScroll: true }); }, []);
  const close = () => call("images.compare_close");
  const onKey = (e) => { if (e.key === "Escape" && !menuOpen()) { e.stopPropagation(); close(); } };
  const n = tiles.length;
  return html`<div class="page fill img-page icm-page" ref=${ref} tabindex="-1" onKeyDown=${onKey}>
    <section class="card icm" aria-label="Compare pictures">
      <div class="icm-hd">
        <div class="row icm-hdrow">
          <${Icon} name="compare" cls="lg" />
          <span class="h2">Compare</span>
          <span class="grow"></span>
          <${Button} kind="ghost" icon="x" onClick=${close} title="Back to the list (Esc)">Close<//>
        </div>
        <div class="small muted">${look.offered
          ? "Click a picture: the Color profiles bar changes its colors while you see the others."
          : "Each picture as it is."}</div>
      </div>
      <div class="icm-look lookbar-row">${look.offered ? html`<${LookRow} look=${look} ns="images" onOpen=${onOpenColors} />` : null}
        ${unlock && unlock.offered ? html`<${UnlockBox} />` : null}</div>
      <div class=${cx("icm-grid", "n" + Math.min(n, 4))}>
        ${tiles.map((t) => html`<${CmpTile} key=${t.id} t=${t} row=${byRel.get(t.rel)} cs=${cs} active=${t.id === active}
          onPick=${() => setActive(t.id)} canRemove=${n > 1} />`)}
      </div>
    </section>
  </div>`;
}

function RenameModal({ spec, onClose }) {
  const [value, setValue] = useState(spec.initial || "");
  const ok = () => { call("images.rename_group", spec.key, value); onClose(); };
  const cancel = () => { call("images.rename_group", spec.key, null); onClose(); };
  // Tk _ask_text: entry.focus_set(); entry.selection_range(0, END), so
  // typing replaces the generic name instead of adding to it
  useEffect(() => {
    const el = document.getElementById("img-rename-input");
    if (el) { el.focus(); el.select(); }
  }, []);
  return html`<${Modal} title=${spec.title} icon="edit" onClose=${cancel}
      footer=${html`<${Button} onClick=${cancel}>Cancel<//><${Button} kind="primary" onClick=${ok}>OK<//>`}>
    <form class="stack" style="gap:10px" onSubmit=${(e) => { e.preventDefault(); ok(); }}>
      <label class="small" style="white-space:pre-line">${spec.prompt}</label>
      <${Field} id="img-rename-input" value=${value} onChange=${setValue} autoFocus cls="img-rename" />
    </form>
  <//>`;
}

export default function ImagesTab() {
  const s = useNs("images");
  const sets = useNs("imgsets");
  const themeNow = sets.on && sets.enabled ? (sets.current || 1) : 1;
  const shell = useNs("shell");
  // PAD-364 (DragonRR): the Color profiles bar on the right edge, as on the Scenes tab,
  // so a profile is picked from the Saved profiles list with each picture's Color switch
  // in view.  It opens on Files the first time: the profile that column attaches.
  const colorNs = useNs("color");
  // a display of shades of one color (Stern SAM's DMD) has no Colors bar
  const colorsOn = !!colorNs.has_project && !s.shades_only;
  const [colors, setColorsState] = useState(() => barOpenAtStart("images"));
  const setColors = (v) => { setColorsState(v); rememberBarOpen(v, "images"); };
  // PAD-463: a name under Preview colors opens the bar on that profile
  const openColors = async (mode) => { await call("color.set_mode", mode); setColors(true); };
  const look = s.look || {};
  const cmp = s.compare || {};
  const cmpOpen = !!cmp.open;
  const [cmpActive, setCmpActive] = useState(null);
  const view = s.view || [];
  const p = s.preview || {};
  const grouped = !!(s.cols && s.cols.n);
  const keepCol = !!(s.cols && s.cols.keep);
  const colorCol = !!(s.cols && s.cols.color);
  const running = !!(s.running || shell.running);
  const [sel, setSel] = useState(() => new Set());
  const [cur, setCur] = useState(null);
  const [rename, setRename] = useState(null);
  const [pixel, setPixel] = useState(null);
  // PAD-2298: the original over the replacement, cut at a line you drag
  const [wipeOn, setWipeOn] = useWipeOn("images");
  const wipe = useWipe("Compare the original with the replacement");
  const [sharpCmp, setSharpCmp] = useWipeOn("sharpen", true);      // PAD-2766: the picked one over the sharpened one
  const play = useFlipbook([p.rel, p.orig, p.rep, p.ver].join("|"), () => call("images.anim_play", p.rel));
  const [shapes, setShapes] = useState({});   // width / height of each: the box takes the wider one's
  const anchor = useRef(null);

  const idOf = (e) => (typeof e === "number" ? ((slotAt(s, e) || {}).r || "#" + e) : GROUP + e.g);

  // PAD-2282: a picture changed in another program shows once this window is come back to
  useEffect(() => {
    const back = () => call("images.restamp");
    window.addEventListener("focus", back);
    return () => window.removeEventListener("focus", back);
  }, []);

  // Python moves the selection (a fresh scan, a pick, a clear, a jump here)
  const focusN = s.focus && s.focus.n;
  useEffect(() => {
    if (!s.focus) return;
    setSel(new Set(s.focus.ids || []));
    setCur(s.focus.id || null);
    anchor.current = s.focus.id || null;
  }, [focusN]);

  const selectOnly = (id) => {
    setSel(new Set([id]));
    setCur(id);
    anchor.current = id;
    call("images.select", id);
  };

  const onSelect = (e, i, ev) => {
    const id = idOf(e);
    let next;
    if (ev && ev.shiftKey && anchor.current != null) {
      const a = view.findIndex((x) => idOf(x) === anchor.current);
      if (a >= 0) {
        const lo = Math.min(a, i), hi = Math.max(a, i);
        next = new Set(view.slice(lo, hi + 1).map(idOf));
      } else next = new Set([id]);
    } else if (ev && (ev.ctrlKey || ev.metaKey) && ev.type === "click") {
      next = new Set(sel);
      if (next.has(id)) next.delete(id); else next.add(id);
      anchor.current = id;
    } else {
      next = new Set([id]);
      anchor.current = id;
      if (id !== cur) growFrom("images", ev && ev.currentTarget && ev.currentTarget.querySelector(".img-mini img"), ev);
    }
    setSel(next);
    setCur(id);
    call("images.select", id);
  };

  // a picked or dropped file: it flies to its row, and the row is swept once it is set (PAD-2297)
  const landing = useLanding();
  const choose = (rel) => landing.land(rel, call("images.choose", rel));
  // PAD-838: an image file dropped on a row from the desktop is its replacement
  const onFileDrop = (e) => {
    const row = slotAt(s, e);
    if (!row) return;
    selectOnly(row.r);
    choose(row.r);
  };

  const onActivate = (e) => {
    if (typeof e === "number") {
      const row = slotAt(s, e);
      if (row) choose(row.r);
    } else call("images.toggle_group", e.g);
  };

  // The ttk Treeview's own keys in "Group by scene" (ttk::treeview::Keynav):
  // Right opens a group, Left closes an open one, and on a picture Left
  // goes to its group.  The table itself handles Up / Down / Enter.
  const onTreeKey = (ev) => {
    if (ev.key !== "ArrowRight" && ev.key !== "ArrowLeft") return;
    if (!grouped || ev.altKey || ev.ctrlKey || ev.metaKey || ev.shiftKey) return;
    if (!ev.target || !ev.target.closest || !ev.target.closest(".img-tbl .scroller")) return;
    const i = view.findIndex((x) => idOf(x) === cur);
    if (i < 0) return;
    const e = view[i];
    ev.preventDefault();
    if (typeof e !== "number") {
      if (ev.key === "ArrowLeft") { if (e.o) call("images.toggle_group", e.g, false); }
      else if (!e.o) call("images.toggle_group", e.g, true);
      return;
    }
    if (ev.key === "ArrowLeft") {
      for (let j = i - 1; j >= 0; j--) {
        if (typeof view[j] !== "number") { selectOnly(idOf(view[j])); return; }
      }
    }
  };

  // Widths: what each column's cells need (all the scan's rows, so a filter
  // does not make the columns jump), re-measured once the web fonts load.
  const [fontsReady, setFontsReady] = useState(0);
  useEffect(() => {
    let alive = true;
    if (document.fonts && document.fonts.ready) document.fonts.ready.then(() => { if (alive) setFontsReady(1); });
    return () => { alive = false; };
  }, []);
  const chunks = [];
  for (let k = 0; k < (s.nchunks || 0); k++) chunks.push(s["rows_" + k]);
  const cellFit = useMemo(() => {
    const f = fonts();
    const res = new Set(), fmt = new Set(), src = new Set(), org = new Set();
    for (const c of chunks) for (const r of c || []) {
      res.add(r.ro || r.s); res.add(r.ri || ""); res.add(r.rc || ""); res.add(r.rw || "");
      fmt.add(r.f); src.add(r.o); org.add(r.og || "");
    }
    const out = {};
    for (const [key, label] of FIT_COLS) {
      out[key] = headWidth(f.cond, label);
    }
    const resW = widest(`12.5px ${f.mono}`, res);
    for (const k of ["res", "imp", "cur", "wri"]) out[k] = Math.max(out[k], resW);
    out.org = Math.max(out.org, widest(`13.5px ${f.sans}`, org));
    out.mark = Math.max(out.mark, widest(`13.5px ${f.sans}`, new Set(["Needs work"])) + 20);
    out.fmt = Math.max(out.fmt, widest(`13.5px ${f.sans}`, fmt));
    out.src = Math.max(out.src, widest(`13.5px ${f.sans}`, src));
    out.keep = Math.max(out.keep, 22);
    out.color = Math.max(out.color, 22);
    return out;
  }, [fontsReady, ...chunks]);
  const groupCounts = grouped ? view.filter((e) => typeof e !== "number").map((e) => e.c) : [];
  const countFit = useMemo(() => (grouped ? widest(`13.5px ${fonts().sans}`, groupCounts) : 0),
    [fontsReady, grouped, groupCounts.join("|")]);
  const autoW = (key) => `${fit(key, key === "n" ? Math.max(cellFit.n, countFit) : cellFit[key])}px`;

  const runAct = async (act, id, selIds) => {
    const r = await call("images.act", act, id, selIds);
    if (act === "group_rename" && r && r.key != null) setRename(r);
    if (act === "pixel_edit" && r && r.pixel) setPixel(r.pixel);
  };

  const onContext = async (e, i, ev) => {
    const id = idOf(e);
    let selIds = [...sel];
    if (!sel.has(id) || sel.size < 2) {
      selectOnly(id);
      selIds = [id];
    }
    const at = { x: ev.clientX, y: ev.clientY };
    const items = await call("images.menu", id, selIds);
    if (!items || !items.length) return;
    // PAD-463: the pictures selected, side by side
    const pics = selIds.filter((x) => !String(x).startsWith(GROUP));
    const more = pics.length ? [{ sep: true }, { label: pics.length > 1
      ? `Compare ${Math.min(pics.length, cmp.max || 4)} pictures side by side` : "Compare side by side",
      onClick: () => openCompare(pics) }] : [];
    const markOf = (k) => {
      for (const c of chunks) for (const q of c || []) if (q.r === k) return q.mk;
      return "";
    };
    openMenu(at, items.map((it) => (it.sep ? { sep: true }
      : { label: it.label, title: it.title, guide: it.act === "choose" ? "menu-choose" : undefined, disabled: !!it.disabled, onClick: it.act ? () => runAct(it.act, id, selIds) : undefined }))
      .concat(more, pics.length ? [{ sep: true }, markMenu("images", pics, pics.map(markOf))] : []));
  };

  const thumbCol = {
    key: "th", label: "", width: "40px", cls: "img-thcell",
    render: (e) => {
      if (typeof e !== "number") {
        return html`<button type="button" class="img-chev" aria-label=${e.o ? "Collapse group" : "Expand group"}
          onClick=${(ev) => { ev.stopPropagation(); call("images.toggle_group", e.g); }}><${Twist} open=${e.o} /></button>`;
      }
      const row = slotAt(s, e);
      if (!row) return null;
      const ext = extOf(row.r);
      if (!WEB_PICTURES.has(ext) || !s.dir) return html`<span class="img-mini img-ext">${ext.toUpperCase()}</span>`;
      return html`<span class="img-mini"><img loading="lazy" decoding="async" alt="" src=${thumbUrl(s.dir + "/" + row.r, 36, 28, row.m)} /></span>`;
    },
  };
  const nameCol = {
    // Simon (2026-11-21): "In images - say a half" (the default name width; a dragged one stays)
    key: "#0", label: "Original Image", sort: "#0", width: `minmax(${MIN_W["#0"]}px,0.75fr)`,
    render: (e) => {
      if (typeof e !== "number") return html`<span class="img-grp ellip" title=${e.l}>${e.l}</span>`;
      const row = slotAt(s, e);
      if (!row) return null;
      const ttl = tip({ head: row.r, lines: [profileLine(row, colorNs)] });
      if (grouped) return html`<span class=${cx("img-name img-child", row.t === "foreign" && "img-stray")} ...${ttl}><span class="img-base">${base(row.r)}</span></span>`;
      return html`<span class=${cx("img-name", row.t === "foreign" && "img-stray")} ...${ttl}><span class="img-dir">${dirOf(row.r)}</span><span class="img-base">${base(row.r)}</span></span>`;
    },
  };
  const countCol = {
    key: "n", label: "Images", sort: "n", width: autoW("n"),
    render: (e) => (typeof e === "number" ? "" : html`<span class="muted">${e.c}</span>`),
  };
  const cell = (k, cls) => (e) => {
    if (typeof e !== "number") return "";
    const row = slotAt(s, e);
    return row ? html`<span class=${cls}>${row[k]}</span>` : "";
  };
  // Simon (2026-11-21): Original / Imported / Current / Written, and Origin
  const resCell = (k, tipKey) => (e) => {
    if (typeof e !== "number") return "";
    const row = slotAt(s, e);
    if (!row) return "";
    const v = k === "ro" ? (row.ro || row.s) : row[k];
    if (!v) return html`<span class="mono small muted">—</span>`;
    const lines = [];
    if (k === "rw" && row.rd) lines.push({ text: "Smaller than you imported it: the screen never shows more than this.", tone: "accent" });
    if (k === "rw" && row.rq) lines.push({ text: row.rqn ? "This picture can't change size: squeezed into the original's pixels." : "Imported size is off: squeezed into the original's pixels.", tone: "info" });
    if (k === "rc" && row.rs) lines.push({ text: "The game shows it bigger than your picture, so it may look soft.", tone: "warn" });
    if (row.rf && (k === "rc" || k === "rw")) lines.push({ text: "This picture is used at exactly the original's size.", tone: "info" });
    const cls = cx("mono small", k === "rw" && row.rd && "img-res-down", k === "rc" && row.rs && "img-res-soft",
      row.rf && (k === "rc" || k === "rw") && "muted");
    return html`<span class=${cls} ...${tip(lines.length ? { head: RES_TIPS[tipKey], lines } : RES_TIPS[tipKey])}>${v}</span>`;
  };
  const resCol = { key: "res", label: "Original", sort: "res", width: autoW("res"), title: RES_TIPS.res, render: resCell("ro", "res") };
  const impCol = { key: "imp", label: "Imported", sort: "imp", width: autoW("imp"), title: RES_TIPS.imp, render: resCell("ri", "imp") };
  const curCol = { key: "cur", label: "Current", sort: "cur", width: autoW("cur"), title: RES_TIPS.cur, render: resCell("rc", "cur") };
  const wriCol = { key: "wri", label: "Written", sort: "wri", width: autoW("wri"), title: RES_TIPS.wri, render: resCell("rw", "wri") };
  const markCol = showMarks(s) && {
    key: "mark", label: "Mark", sort: "mark", width: autoW("mark"), title: MARK_TIP,
    render: (e) => (typeof e !== "number" ? "" : html`<${MarkCell} mk=${(slotAt(s, e) || {}).mk} />`),
  };
  const orgCol = {
    key: "org", label: "Origin", sort: "org", width: autoW("org"), title: RES_TIPS.org,
    render: (e) => {
      if (typeof e !== "number") return "";
      const row = slotAt(s, e);
      if (!row || !row.og) return html`<span class="muted">—</span>`;
      return html`<span class=${cx(row.og === "Custom" ? "img-org-custom" : "img-dim")} ...${tip(RES_TIPS.org)}>${row.og}</span>`;
    },
  };
  const fmtCol = { key: "fmt", label: "Format", sort: "fmt", width: autoW("fmt"), render: cell("f", "img-dim") };
  const srcCol = { key: "src", label: "Source", sort: "src", width: autoW("src"), render: cell("o", "") };
  // Tk: a click on the tick flips it (and selects the row); the second click
  // of a double-click is the row's double-click, which opens the picker
  const keepColDef = {
    key: "keep", label: "Imported size", sort: "keep", width: autoW("keep"), cls: "img-keepcell", title: KEEP_TIP,
    render: (e) => {
      if (typeof e !== "number") return "";
      const row = slotAt(s, e);
      if (!row || row.k == null) return "";
      return html`<input type="checkbox" class="img-keep" checked=${!!row.k} aria-label="Imported size: keep the size and shape you imported, written for the screen"
        ...${tip(KEEP_TIP)} onClick=${(ev) => {
          ev.stopPropagation();
          if (ev.detail > 1) { ev.preventDefault(); return; }
          if (cur !== row.r) selectOnly(row.r);
          call("images.set_keep", row.r, !row.k);
        }} />`;
    },
  };
  // PAD-312: the chosen-files color profile, per picture (the same click rules)
  const colorColDef = {
    key: "color", label: "Color", sort: "color", width: autoW("color"), cls: "img-keepcell", title: COLOR_TIP,
    render: (e) => {
      if (typeof e !== "number") return "";
      const row = slotAt(s, e);
      if (!row) return "";
      // PAD-335: a blue lock on the game's own pictures, a red / green palette otherwise
      if (row.cl) return html`<span class="img-color locked" aria-label="The game's own picture: no color profile can be attached"
        ...${tip(colorTip(row, colorNs))}><${Icon} name="lock" /></span>`;
      if (row.c == null) return "";
      return html`<button type="button" class=${cx("img-color", row.c ? "on" : "off", row.co && !row.cg && "own")}
        aria-label="Correct this picture's colors for the machine" aria-pressed=${row.c ? "true" : "false"}
        ...${tip(colorTip(row, colorNs))} onClick=${(ev) => {
          ev.stopPropagation();
          if (ev.detail > 1) { ev.preventDefault(); return; }
          if (cur !== row.r) selectOnly(row.r);
          call("images.set_color", row.r, !row.c);
        }}><${Icon} name="palette" /></button>`;
    },
  };
  // One picker per click: the second click of a double-click is ignored
  // and the double-click stops here (Tk's picker was modal and took the
  // grab, so there was only ever one)
  const repCol = {
    // Simon (2026-11-21): "the size of the replacement column has taken up all the space. This needs setting to AT
    // MOST the same size as the filename column. Any remaining space should be after all of the columns at the end"
    key: "rep", label: "Replacement", sort: "rep",
    width: (s.widths || {})["#0"] > 0 ? `minmax(${MIN_W.rep}px,${Math.max(MIN_W.rep, s.widths["#0"])}px)` : `minmax(${MIN_W.rep}px,0.75fr)`,
    render: (e) => {
      if (typeof e !== "number") return "";
      const row = slotAt(s, e);
      if (!row) return "";
      // PAD-369 (DragonRR): the chosen file's name tells its color profile too
      const pl = row.p === "Choose…" ? null : profileLine(row, colorNs);
      // Simon (2026-11-19): "I didn't know what it meant and therefore it needs explaining" - what the name's colour
      // says (theme 1's list only: a theme's own picture goes into its variant scene at the Write, never the project)
      const fontLine = themeNow > 1 ? null
        : row.t === "assigned" ? { text: "Orange name = new, not yet written to the project (it goes in at the next Write)", tone: "accent" }
          : row.t === "changed" ? { text: "Blue name = already written to the project (by an earlier Write)", tone: "info" } : null;
      const repLines = [pl, fontLine].filter(Boolean);
      return html`<button type="button" class=${cx("img-rep ellip", TAG_CLS[row.t] || "muted")}
        ...${tip(row.mt ? row.mt : repLines.length ? { head: row.p, lines: repLines } : row.p === "Choose…" ? REP_TIP : row.p)}
        onDblClick=${(ev) => ev.stopPropagation()}
        onClick=${(ev) => {
          ev.stopPropagation();
          if (ev.detail > 1) return;
          selectOnly(row.r);
          choose(row.r);
        }}>${row.p}</button>`;
    },
  };
  // PAD-1279: TEST puts the picture on the test card
  const testColDef = testCol({ ns: "images", tags: s.test_tags, full: s.test_full,
    keyOf: (e) => { const row = typeof e === "number" ? slotAt(s, e) : null; return row && row.r != null ? row.r : null; } });
  // Simon (2026-11-21): "Move "Origin" to after the filename - it ties to that. Move replacement to between
  // original and imported" - the same order on Images, Video and Audio: name, Origin, the original, Replacement,
  // then what PAD does with it
  // the space left over goes after the last column (Simon, 2026-11-21)
  const fillCol = { key: "_fill", label: "", width: "minmax(0,1fr)", render: () => "" };
  const columns = [thumbCol, nameCol, orgCol, markCol, grouped && countCol, resCol, repCol, impCol, curCol, wriCol, fmtCol, srcCol, keepCol && keepColDef, colorCol && colorColDef, s.test_on && testColDef, fillCol].filter(Boolean);

  // the dragged widths (never below the Tk tree's minwidths); the filler
  // at the end takes none
  const saved = s.widths || {};
  const widths = {};
  for (const c of columns.slice(0, -1)) {
    if (c.key !== "_fill" && saved[c.key] > 0) widths[c.key] = Math.max(MIN_W[c.key] || 36, saved[c.key]);
  }
  const rowClass = (e) => {
    const id = idOf(e);
    const on = sel.has(id) && id !== cur ? "sel" : "";
    if (typeof e !== "number") return cx("img-grow", on);
    return on;
  };

  const status = s.status || "";
  const empty = s.empty;
  const tableEmpty = empty && empty.busy ? skelRows(empty.text)
    : empty ? html`<${Empty} icon="images">${empty.text}<//>`
    : html`<${Empty} icon="search">No image matches the search and filters.<//>`;

  const prevRel = p.rel;
  const sharp = s.sharp && s.sharp.rel === prevRel ? s.sharp : null;      // PAD-2290
  // PAD-463 (DragonRR): the rows by slot path, for the selected pictures' palettes and Compare
  const byRel = useMemo(() => {
    const m = new Map();
    for (const c of chunks) for (const r of c || []) m.set(r.r, r);
    return m;
  }, chunks);
  const picked = () => view.filter((e) => typeof e === "number" && sel.has(idOf(e))).map(idOf);
  // several pictures selected: the bar is on every one of them that is not locked (the one on
  // show named first), and a change gives them all the profile, attached (PAD-462's rule)
  const selOpen = cmpOpen || sel.size < 2 ? [] : picked().map((r) => byRel.get(r)).filter((r) => r && r.c != null);
  const cmpTiles = cmp.tiles || [];
  const activeTile = cmpTiles.find((t) => t.id === cmpActive) || cmpTiles[0] || null;
  let colorFile = null;
  if (cmpOpen) {
    const r = activeTile ? byRel.get(activeTile.rel) : null;
    if (r && r.c != null) {
      colorFile = { kind: "images", rel: r.r, label: !r.cg ? r.p : base(r.r), on: !!r.c,
        attach: { ns: "images" } };
    }
  } else {
    const one = prevRel && p.color ? { rel: prevRel, label: p.rep_name || base(prevRel), on: !!p.color.on }
      : selOpen[0] ? { rel: selOpen[0].r, label: !selOpen[0].cg ? selOpen[0].p : base(selOpen[0].r),
        on: !!selOpen[0].c } : null;
    if (one) {
      colorFile = { kind: "images", ...one, attach: { ns: "images" },
        more: selOpen.filter((r) => r.r !== one.rel).map((r) => r.r) };
    }
  }
  // themes (Simon: "every single image can be colour profiled", per theme): with theme 2 or up picked, the Colours bar
  // is on the theme's own key for the picture ("@<n>:<rel>", scene_variants.theme_key), so theme 1's is never touched
  // (PAD-2497: outside Stern a theme has no picture colors of its own, so the bar stays on theme 1's)
  if (colorFile && themeNow > 1 && !sets.page) {
    const key = (r) => `@${themeNow}:${r}`;
    colorFile = { ...colorFile, rel: key(colorFile.rel), label: `${colorFile.label} (theme ${themeNow})`,
      more: (colorFile.more || []).map(key) };
  }
  // the selected pictures, in list order, side by side; the Colors bar opens beside them
  async function openCompare(rels) {
    const n = await call("images.compare_open", rels);
    if (!n) return;
    setCmpActive(null);
    if (look.offered && colorsOn && !colors) setColors(true);
  }
  const compareRels = () => {
    const pics = picked();
    return pics.length ? pics : prevRel ? [prevRel] : [];
  };
  // Simon (2026-11-19): "X Assets selected" in the Colors bar - the pictures selected, and the locked ones among them
  const selRels = cmpOpen ? [] : picked();
  const selCount = cmpOpen ? null : selRels.length ? { n: selRels.length,
    locked: selRels.filter((r) => { const row = byRel.get(r); return row && row.c == null; }).length }
    : { n: prevRel ? 1 : 0, locked: prevRel && !colorFile ? 1 : 0 };
  const bar = colorsOn ? html`<${ColorBar} host="images" startMode="assets" open=${colors} setOpen=${setColors}
    file=${colorFile} picked=${selCount} />` : null;
  if (cmpOpen) {
    return html`<div class="cpd-shell"><${CompareView} cmp=${cmp} byRel=${byRel} cs=${colorNs} look=${look}
      active=${activeTile ? activeTile.id : null} setActive=${setCmpActive}
      onOpenColors=${colorsOn ? openColors : undefined} unlock=${s.color_unlock} running=${running} />${bar}</div>`;
  }
  const views = look.offered ? look.views || {} : {};
  const wiping = !!(wipeOn && prevRel && p.orig && p.rep);
  const keys = look.offered && look.on ? look.keys || {} : {};
  return html`<div class="cpd-shell"><div class="page img-page">
    <${PageHead} title="Images" sub=${INTRO}>
      ${status ? html`<${Chip} kind=${s.changed ? "acc" : ""}><${Roll}>${status.trim()}<//><//>` : null}
      ${s.csave ? html`<${Chip} kind="acc">${s.csave.text}<//>
        <${Button} kind="ghost" icon="x" onClick=${() => call("images.colour_save_cancel")}>Cancel save<//>` : null}
      ${s.same ? html`<${Chip} kind="acc">${s.same.text}<//>
        <${Button} kind="ghost" icon="x" onClick=${() => call("images.clear_same_cancel")}>Cancel<//>` : null}
      <${UndoButtons} ns="images" s=${s} disabled=${running || s.scanning} none=${UNDO_NONE} cls="img" />
      ${s.scanning
        ? html`<${Button} icon="x" onClick=${() => call("images.cancel_scan")}>Cancel scan<//>`
        : html`<${Button} icon="refresh" onClick=${() => call("images.scan")}>Scan<//>`}
      <${Button} drop icon="folder" onClick=${() => call("images.from_folder")} disabled=${running} title=${FOLDER_TIP}>Replace from folder…<//>
      <${Button} icon="search" onClick=${() => call("images.originals_open")} disabled=${running} title=${ORIGINALS_TIP}>Find originals…<//>
      <${Button} icon="compare" cls="img-cmp-open" onClick=${() => openCompare(compareRels())} disabled=${!compareRels().length}
        title=${COMPARE_TIP}>Compare<//>
      ${s.shades_only || !s.scenes ? null : html`<${Button} kind="ghost" icon="text" onClick=${() => call("images.open_fonts")} title=${FONTS_TIP}>Fonts…<//>`}
      <${Button} kind="ghost" icon="more" label="More" title=${colorCol ? MORE_TIP.replace("Export CSV, ", "Export CSV, Save pictures with their color profiles…, ") : MORE_TIP}
        onClick=${(e) => openMenu(e.currentTarget, [
          { label: "Export CSV", icon: "download", title: CSV_TIP, onClick: () => call("images.export_csv") },
          colorCol ? { label: "Save pictures with their color profiles…", icon: "download", title: CSAVE_TIP,
            onClick: () => call("images.colour_save") } : null,
          { label: "Clear replacements…", icon: "trash", title: CLEAR_TIP, disabled: !s.can_clear,
            onClick: () => call("images.clear_all") },
          { label: "Clear replacements identical to the original…", icon: "trash", title: SAME_TIP,
            disabled: !s.can_clear || !!s.same, onClick: () => call("images.clear_same") },
          { sep: true },
          { label: "Save settings to a file…", icon: "download", title: "Which file replaces which slot, and this tab's ticks and options, in one small file to keep or to send. The pictures themselves are not in it.",
            onClick: () => call("images.settings_save") },
          { label: "Load settings from a file…", icon: "upload", disabled: running,
            title: "Put the settings in a file saved here or by someone else onto the same slots of this card. A slot this card does not have is left out.",
            onClick: () => call("images.settings_load") },
        ], { align: "right" })} />
    <//>

    ${s.pil_ok === false ? html`<${Note} kind="err">${PILLOW}<//>` : null}

    <${SetStrip} />
    <section class="card img-card" onKeyDown=${onTreeKey}>
      <${PickBar} ns="images" s=${s} />
      <div class="toolbar">
        <${Field} ns="images" k="search" value=${s.search} placeholder="Search" cls="search"
          prefix=${html`<${Icon} name="search" />`} />
        <${Select} value=${s.source || "All sources"} options=${s.sources || []} width=${148}
          onChange=${(v) => call("images.set_source", v)} title=${SOURCE_TIP} />
        <span class="img-seg" ...${tip(SHOW_TIP)}>
          <${Seg} value=${s.show || "All"} options=${s.shows || []} onChange=${(v) => call("images.set_show", v)} />
        </span>
        ${s.shades_only || !s.scenes ? null : html`<${Check} checked=${!!s.grouped} onChange=${(v) => call("images.set_grouped", v)} label="Group by scene" title=${GROUP_TIP} />`}
        <${ContentSearch} ns="images" content=${s.content} />
        <${SetPicker} />
        <span class="sp"></span>
      </div>
      <${Table} cls="img-tbl" agent="images" mark=${s.undo_mark} columns=${columns} rows=${view} rowKey=${idOf} selected=${cur}
        onSelect=${onSelect} onActivate=${onActivate} onContext=${onContext} rowClass=${rowClass}
        sort=${s.sort} onSort=${(k) => call("images.sort", k)} empty=${tableEmpty} rowHeight=${36}
        resizable keepOthers widths=${widths} onResize=${(w) => call("images.save_widths", w)}
        style=${`--img-minw:${rowMin(columns, widths, { pad: 28 })}px`}
        fileDropOk=${(e) => typeof e === "number"} onFileDrop=${onFileDrop} landing=${landing} />
      <div class=${cx("ft img-prev", look.offered && "img-looks", wiping && "img-wipe")} style=${wiping ? `${wipe.style};--ar:${Math.max(shapes.orig || 0, shapes.rep || 0) || 1.78}` : undefined}>
        <div class=${cx(look.offered && "img-lk", "lookbar-row")}>${look.offered ? html`<${LookRow} look=${look} ns="images" note=${false}
          onOpen=${colorsOn ? openColors : undefined} />` : null}<${UnlockBox} themes /></div>
        <div class="row img-panehd img-oh">
          <span class="eyebrow nw">${p.hdr_main || "Original"}</span>
          ${prevRel ? html`<span class="mono small muted ellip" title=${prevRel}>— ${base(prevRel)}</span>` : null}
          <span class="grow"></span>
          ${prevRel && p.anim && p.anim.plays ? html`<${Button} size="sm" kind="ghost" icon=${play.state ? "stop" : "play"} onClick=${play.toggle}
            title=${PLAY_TIP}>${play.state === "load" ? "Loading…" : play.state ? "Stop" : "Play animation"}<//>` : null}
          ${prevRel ? html`<${WipeSwitch} on=${wipeOn} onChange=${setWipeOn} why=${p.orig && p.rep ? "" : NO_WIPE} />` : null}
        </div>
        <span class="vsep img-vsep"></span>
        <div class="row img-panehd img-rh">
          <span class="eyebrow nw">Replacement</span>
          ${p.rep_name ? html`<span class="mono small ellip img-repname" ...${tip(p.color
            ? { head: p.rep, lines: [{ profile: p.color.on ? p.color.name : "None" }] } : p.rep)}>— ${p.rep_name}</span>` : null}
          <span class="grow"></span>
          ${prevRel && p.pixel ? html`<${Button} size="sm" kind="ghost" icon="brush" onClick=${() => setPixel(prevRel)} disabled=${running}
            title=${PIXEL_TIP}>Edit pixels…<//>` : null}
          ${prevRel && p.cutout ? html`<${Button} size="sm" kind="ghost" icon="scissors" onClick=${() => call("images.cutout_open", prevRel)} disabled=${running}
            title=${CUTOUT_TIP}>Cut out…<//>` : null}
          ${prevRel && p.anim ? html`<${Button} drop size="sm" kind="ghost" icon="folder" onClick=${() => call("images.from_animation", prevRel)} disabled=${running}
            title=${ANIM_TIP}>Replace animation…<//>` : null}
          ${prevRel && p.anim && p.anim.clip ? html`<${Button} size="sm" kind="ghost" icon="video" onClick=${() => call("images.dotclip_open", prevRel)} disabled=${running}
            title=${DOT_CLIP_TIP}>Use a clip…<//>` : null}
          ${prevRel && p.make ? html`<${Button} size="sm" kind="ghost" icon="image" onClick=${() => call("images.mp_open", prevRel)}
            title=${MAKE_TIP}>Make a picture…<//>
            <${Button} size="sm" kind="ghost" icon="brush" onClick=${() => call("images.rp_open", prevRel)}
            title=${REPAINT_TIP}>Repaint…<//>` : null}
          ${prevRel ? html`<${Button} drop size="sm" guide="images-choose" onClick=${() => choose(prevRel)}>Choose…<//>` : null}
          ${prevRel && p.clearable ? html`<${Button} size="sm" kind="ghost" onClick=${() => call("images.clear_one", prevRel)}>Clear replacement<//>` : null}
        </div>
        ${p.hdr_note || p.scenes || p.anim ? html`<div class="small img-on">
          ${p.hdr_note ? html`<div class="img-shared">${p.hdr_note}</div>` : null}
          ${p.scenes ? html`<div class="muted img-scenes" ...${tip(SCENES_TIP)}>${p.scenes}</div>` : null}
          ${p.anim ? html`<div class="img-anim">${p.anim.text}</div>` : null}
          ${p.anim && p.anim.also ? html`<div>${p.anim.also}</div>` : null}
        </div>` : null}
        ${p.keep || p.color || sharp ? html`<div class="img-rk img-opts">
          ${sharp ? html`<${SharpenRow} ns="images" s=${sharp} word="picture" disabled=${running}
            compare=${sharpCmp && !wiping} onCompare=${(v) => { if (v) setWipeOn(false); setSharpCmp(v); }} />` : null}
          ${p.keep ? html`<div class="img-keeprow">
            <${Check} checked=${!!p.keep.on} onChange=${(v) => call("images.set_keep", prevRel, v)}
              label="Imported size: keep the size and shape you imported, written for the screen" title=${KEEP_TIP} />
            <span class="small muted">${p.keep.text}</span>
          </div>` : null}
          ${p.color ? html`<div class="img-keeprow img-colorrow">
            <${Check} checked=${!!p.color.on} onChange=${(v) => call("images.set_color", prevRel, v)}
              label="Correct its colors for the machine" title=${COLOR_TIP} />
            <span class="small muted">${p.color.stock ? "The game's own picture (unlocked): corrected from its original" : p.color.built ? "Your picture from an earlier build: corrected from its uncorrected copy, which goes back when this is off" : p.color.own ? "Set for this picture" : p.color.on ? "Attached by the old Every replaced picture box, still ticked in this project" : "Not attached"}${p.color.on ? ` · “${p.color.name}” is baked in when you build.` : "."}</span>
          </div>` : null}
        </div>` : null}
        <${Thumb} cls=${cx("img-op", wiping && "wipe-before")} grow=${wiping ? "" : "images"} path=${p.orig} ver=${p.ver} look=${keys.orig || null} label="Original" what=${prevRel} player=${play.player}
          onShape=${(r) => setShapes((v) => (v.orig === r ? v : { ...v, orig: r }))} />
        <${Thumb} cls="img-rp" path=${p.rep} ver=${p.ver} look=${keys.rep || null} empty=${p.empty} label="Replacement" what=${prevRel} player=${play.player} side="rep"
          sharp=${sharp} compare=${sharpCmp && !wiping}
          onShape=${(r) => setShapes((v) => (v.rep === r ? v : { ...v, rep: r }))} />
        ${wiping ? html`<${WipeCover} wipe=${wipe} cls="img-cover" />` : null}
        ${views.orig || views.rep ? html`<div class="img-ov"><${PaneView} side="orig" view=${views.orig} look=${look} /></div>
          <div class="img-rv"><${PaneView} side="rep" view=${views.rep} look=${look} /></div>` : null}
      </div>
    </section>

    ${s.note ? html`<p class="small muted img-note">${s.note}</p>` : null}
    ${pixel ? html`<${PixelEditor} rel=${pixel} onClose=${() => setPixel(null)} />` : null}
    ${s.mkpic && s.mkpic.open && !s.mkpic.target ? html`<${s.mkpic.repaint ? Repaint : MakePicture} d=${s.mkpic} />` : null}
    ${s.cutout && s.cutout.open ? html`<${CutoutModal} c=${s.cutout} ns="images" />` : null}
    ${s.dot_clip ? html`<${DotClipModal} key=${s.dot_clip.rel} v=${s.dot_clip} />` : null}
    ${rename ? html`<${RenameModal} spec=${rename} onClose=${() => setRename(null)} />` : null}
    ${s.originals && s.originals.open ? html`<${OriginalsWindow} ns="images" o=${s.originals} />` : null}
  </div>${bar}</div>`;
}

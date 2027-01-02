// Multi-boot: several game images on one SD card (Stern Spike 2) or one
// install ISO (JJP), with a boot menu the machine shows at power-up.
//
// Everything this page shows is published by the Tk tab's own panel, run
// headless (webui/multiboot_panel.py); every button calls the same panel
// method its Tk widget did.  Status: docs/plans/web_ui_tabs/multiboot.md.

import { html, Roll, useEffect, useLayoutEffect, useRef, useState, PageHead, Card, Button, Field, Select, Check, Table, Modal, Note, openMenu,
         menuOpen, InfoBadge, tip, Icon, mediaUrl, call, setField, cx } from "../core/ui.js";
import { useNs } from "../core/store.js";
import { Booting } from "../core/booting.js";
import { MenuWifi } from "../core/menu_wifi.js";
import { still } from "../core/motion.js";
import { MoveList, keyed } from "../core/movelist.js";
import { bandSig, GONE_MS, slideBands } from "../core/bandslide.js";
import * as glide from "../core/menuglide.js";

export const css = true;

const NS = "multiboot";
const hex = (colors, k, dflt = "000000") => "#" + String((colors || {})[k] || dflt).replace(/^#/, "");
const noColon = (t) => String(t || "").replace(/:\s*$/, "");
// A dialog field's id names its store key, so Enter can send what is in the
// box before it presses OK (see okOnEnter).
const FID = "mb-f-";
// The ways back to the menu from a game (PR #48 review, David: "we need to be able to choose either or and label
// them on the multiboot menu as such"): the coin door's BACK held in a game (PAD-1309, images.conf back_hold=), the
// right flipper held in attract with no game on (Simon, boot_menu=flipper; After a game = flip_guard=), either, or
// neither. The card keeps its two keys; this one choice sets both, and the menu names the ones that are on.
const WAY_BACK_OPTS = [
  { value: "back", label: "Hold the coin door BACK button during a game" },
  { value: "flipper", label: "Hold the right flipper button when no game is running" },
  { value: "both", label: "Either: the coin door BACK button or the right flipper" },
  { value: "off", label: "Neither: only by switching the machine off and on" },
];
const FLIP_GUARD_OPTS = [{ value: "20", label: "20 s" }, { value: "60", label: "60 s" }];
const wayBack = (s) => {
  const back = Number(s.back_hold) > 0, flip = (s.boot_menu || "menu") !== "menu";
  return back && flip ? "both" : back ? "back" : flip ? "flipper" : "off";
};
const setWayBack = (s, v) => {
  const back = v === "back" || v === "both", flip = v === "flipper" || v === "both";
  setField(NS, "back_hold", back ? String(Number(s.back_hold) > 0 ? Number(s.back_hold) : 3) : "0", { flush: true });
  setField(NS, "boot_menu", flip ? (s.boot_menu === "hidden" ? "hidden" : "flipper") : "menu", { flush: true });
};
// Simon (2026-11-27): "No boot menu with facility to enable/disable via service menu. Boot menu with ditto. Bootmenu -
// no service menu option (always boots to menu)". One choice sets boot_menu= (hidden or shown) and menu_rows= (the
// games' BOOT MENU / BOOT MENU TIMER rows may change it). Hidden needs the right flipper: it is the way into the menu.
const POWER_UP_OPTS = [
  { value: "hidden", label: "No boot menu: the service menu can turn it on" },
  { value: "shown", label: "Boot menu: the service menu can turn it off" },
  { value: "always", label: "Boot menu, always (the service menus cannot change it)" },
];
const powerUp = (s) => (s.boot_menu === "hidden" ? "hidden" : s.menu_rows ? "shown" : "always");
const setPowerUp = (s, v) => {
  setField(NS, "menu_rows", v !== "always", { flush: true });
  if (v === "hidden") setField(NS, "boot_menu", "hidden", { flush: true });
  else if (s.boot_menu === "hidden") setField(NS, "boot_menu", "flipper", { flush: true });
};
const fid = (k) => FID + k;

// ------------------------------------------------- Tk's _Modal, on the page
// The dialogs take the GRAB, as Tk's did: a click on the dim area around one
// does nothing, and Escape belongs to the window on top (a message box or a
// file picker over the dialog answers its own).  Core Modal calls onClose()
// with no argument for Escape and for a click on the dim area, and with the
// click for its ✕.
function grabbed(cls, fn) {
  return (e) => {
    if (e) { fn(); return; }
    const ev = typeof window !== "undefined" ? window.event : null;
    if (ev && ev.type === "mousedown") return;
    const mine = document.querySelector(".modal." + cls);
    const scrims = document.querySelectorAll(".scrim");
    if (mine && scrims.length && mine.closest(".scrim") !== scrims[scrims.length - 1]) return;
    fn();
  };
}

// Return anywhere in the dialog is OK (Tk's top.bind("<Return>", ok)), and
// Start in Build / flash card.  A text box's value is sent first and OK
// waits for it, so what was just typed is what OK keeps.  Not on a button
// (Enter presses the button itself), a list, a colour well, or while one of
// the ▾ menus is open.
function okOnEnter(ok) {
  return async (e) => {
    if (e.key !== "Enter" || e.defaultPrevented || e.isComposing || e.altKey || e.ctrlKey || e.metaKey || e.shiftKey) return;
    if (menuOpen()) return;
    const t = e.target;
    if (!t || t.tagName !== "INPUT" || /^(color|file|button|submit|reset|image)$/i.test(t.type || "")) return;
    e.preventDefault();
    if (t.id && t.id.startsWith(FID) && !/^(checkbox|radio)$/i.test(t.type || "")) {
      await setField(NS, t.id.slice(FID.length), t.value, { flush: true });
    }
    ok();
  };
}

export default function MultibootTab() {
  const s = useNs(NS);
  const w = s.w || {};
  const busy = !!s.busy;

  // Tk's <Map> / <Unmap>: the preview's sound plays only while this tab is
  // on screen (and not while the window is minimised).
  useEffect(() => {
    const say = () => call("multiboot.visible", !document.hidden);
    say();
    document.addEventListener("visibilitychange", say);
    return () => {
      document.removeEventListener("visibilitychange", say);
      call("multiboot.visible", false);
    };
  }, []);

  // the platform's own line (PAD-342: the backend says it; the two old
  // sentences stay for a server that does not)
  const sub = w.sub || (w.platform === "jjp"
    ? "Two game installs on one USB install stick, with a boot menu the machine shows on power-up."
    : "Several game images on one SD card, with a boot menu the machine shows on power-up.");

  if (s.broken) {
    return html`<div class="page mb-page">
      <${PageHead} title="Multi-boot" sub=${sub} />
      <${Note} kind="err">${s.broken}<//>
    </div>`;
  }

  return html`<div class="page mb-page">
    <${PageHead} title="Multi-boot" sub=${sub}>
      <div class="phases mb-checks" role="list" aria-label="Status">
        ${(s.checks || []).map((c) => html`<span role="listitem" tabindex="0"
          class=${cx("phase", c.state === "ok" && "done", c.state === "now" && "now", c.state === "bad" && "mb-bad")}
          ...${tip(c.detail)}>${c.label}</span>`)}
      </div>
      ${w.about ? html`<${InfoBadge} text=${w.about} />` : null}
    <//>
    ${s.alarm ? html`<div class="mb-alarm" role="alert" ...${tip(s.alarm.full)}>
      <span class="body-text">${s.alarm.head}</span></div>` : null}
    <div class="mb-cols">
      <${MenuCard} s=${s} w=${w} busy=${busy} />
      <div class="stack mb-right">
        <${ImagesCard} s=${s} w=${w} busy=${busy} />
        <${CardCard} s=${s} w=${w} busy=${busy} />
      </div>
    </div>
    ${s.dlg === "edit" && s.ed ? html`<${EditDialog} s=${s} w=${w} />` : null}
    ${s.dlg === "menu" && s.md ? html`<${MenuDialog} s=${s} w=${w} />` : null}
    ${s.dlg === "build" && s.bf ? html`<${BuildDialog} s=${s} w=${w} />` : null}
    ${s.dlg === "cardpick" && s.cp ? html`<${CardPickDialog} cp=${s.cp} />` : null}
  </div>`;
}

// ------------------------------------------------------------ boot menu
// THE PICTURE, FULL SIZE: the selector's own frame at its native size (or
// as large as the window allows), live - the flippers and Select below it
// drive the same menu - so what the machine will show can be checked at the
// size it will be shown.
function FullView({ s, w, busy, onClose }) {
  const pv = s.preview || {};
  const f = pv.frame;
  const note = f ? `The selector's own frame, ${f.w} x ${f.h}: this is what the machine shows.`
    : "This is a sketch drawn from the form. Draw it with the selector to see exactly what the machine shows.";
  const footer = html`<span class="small muted grow">${note}</span>
    ${f ? null : html`<${Button} kind="primary" disabled=${busy} onClick=${() => call("multiboot.redraw")}>Draw it with the selector<//>`}
    <${Button} onClick=${onClose}>Close<//>`;
  return html`<${Modal} title="Boot menu, full size" onClose=${onClose} xwide cls="mb-dlg mb-fullview" footer=${footer}>
    <div class="mb-fullbox"><${Screen} pv=${pv} tipText="" busy=${busy} openFull=${() => {}} full /></div>
    <div class="row mb-flips" onKeyDown=${flipKeys}>
      <${Button} size="sm" disabled=${!s.flippers} title=${w.flipper_tip} onClick=${() => call("multiboot.flip", -1)}>${w.flip_left || "◂ Left flipper"}<//>
      <${Button} size="sm" title=${w.select_tip} onClick=${() => call("multiboot.press_select")}>Select<//>
      <${Button} size="sm" disabled=${!s.flippers} title=${w.flipper_tip} onClick=${() => call("multiboot.flip", 1)}>${w.flip_right || "Right flipper ▸"}<//>
    </div>
  <//>`;
}

function MenuCard({ s, w, busy }) {
  const pv = s.preview || {};
  const [full, setFull] = useState(false);
  const groups = s.summary_groups;
  const silent = w.sound === false;
  const words = !!w.words_only;
  const footer = html`<${Button} onClick=${() => call("multiboot.menu_settings")} disabled=${busy}>Menu settings…<//>
    <span class="small muted grow mb-foot-hint">${words ? "Select plays the confirm sound. START on the machine boots the version shown."
      : silent ? "Select in the preview holds the LOADING frame, as the machine will. This menu has no sound."
      : "Select in the preview plays the confirm sound and holds the LOADING frame, as the machine will."}</span>`;
  return html`<${Card} cls="mb-menu" title="Boot menu" sub=${words ? "as it shows on the machine's dots" : "drawn by the selector itself, redrawn on every change"} footer=${footer}>
    ${words ? html`<${Dots} rows=${pv.dots} />`
      : html`<${Screen} pv=${pv} tipText=${w.preview_tip} busy=${busy} openFull=${() => setFull(true)} />`}
    ${full ? html`<${FullView} s=${s} w=${w} busy=${busy} onClose=${() => setFull(false)} />` : null}
    <div class="row wrap mb-strip">
      <div class="row mb-flips" onKeyDown=${flipKeys}>
        <${Button} size="sm" disabled=${!s.flippers} title=${w.flipper_tip} onClick=${() => call("multiboot.flip", -1)}>${w.flip_left || "◂ Left flipper"}<//>
        <${Button} size="sm" title=${w.select_tip} onClick=${() => call("multiboot.press_select")}>Select<//>
        <${Button} size="sm" disabled=${!s.flippers} title=${w.flipper_tip} onClick=${() => call("multiboot.flip", 1)}>${w.flip_right || "Right flipper ▸"}<//>
      </div>
      <span class="grow"></span>
      ${silent ? null : html`<div class="row mb-vol" ...${tip(w.volume_tip)}>
        <label class="lbl" for="mb-vol">Volume</label>
        <input type="range" id="mb-vol" min="0" max="100" step="1" value=${Math.round(Number(s.pv_gain ?? 100))}
          onInput=${(e) => setField(NS, "pv_gain", Number(e.target.value), { delay: 120 })} />
        <${Check} ns=${NS} k="pv_mute" checked=${s.pv_mute} label="Mute" />
      </div>`}
    </div>
    ${pv.video || pv.audio || pv.caption ? html`<div class="row mb-readout small">
      ${pv.video ? html`<span class="muted nw" ...${tip(w.media_tip)}>Video: ${pv.video}</span>` : null}
      ${pv.audio ? html`<span class="muted nw" ...${tip(w.media_tip)}>Audio: ${pv.audio}</span>` : null}
      ${pv.caption ? html`<span class=${cx("ellip grow", pv.error ? "err-ink" : "dim")} ...${tip(pv.caption)}>${pv.caption}</span>` : null}
    </div>` : null}
    ${groups ? html`<div class="kv mb-kv" ...${tip(s.summary)}>
      ${groups.map(([k, v]) => html`<span class="k">${k}</span><span class="dim">${v}</span>`)}
    </div>` : html`<div class="small dim" ...${tip(s.summary)}>${s.summary}</div>`}
  <//>`;
}

// The arrow keys are the flippers on the picture and on the two flipper
// buttons, and nowhere else (Tk binds <Left>/<Right> on exactly those three:
// the table walks its rows with them, a text box its characters).
const arrowFlip = (e) => {
  if (e.altKey || e.ctrlKey || e.metaKey || e.shiftKey) return;
  if (e.key === "ArrowLeft") { e.preventDefault(); call("multiboot.flip", -1); }
  else if (e.key === "ArrowRight") { e.preventDefault(); call("multiboot.flip", 1); }
};
function flipKeys(e) {
  const box = e.currentTarget;
  if (e.target === box.firstElementChild || e.target === box.lastElementChild) arrowFlip(e);
}

// The preview's right-click (David, 2026-09-23): draw it with the real
// selector now, see it full size, or save the selector's own picture.
function previewMenu(e, pv, busy, openFull) {
  e.preventDefault();
  openMenu({ x: e.clientX, y: e.clientY }, [
    { label: "Draw it with the selector now", disabled: busy, onClick: () => call("multiboot.redraw") },
    { label: "Full size…", onClick: openFull },
    { sep: true },
    { label: pv.frame ? "Save picture as…" : "Save picture as…  (the selector has not drawn it yet)",
      disabled: !pv.frame, onClick: () => call("multiboot.save_picture") },
  ]);
}

// PAD-2514: a menu of words on the machine's own 128 x 32 dots: `rows` is what the machine draws, a shade (0 to f) a dot
const DOT = 8;
function Dots({ rows }) {
  const ref = useRef(null);
  useEffect(() => {
    const cv = ref.current;
    if (!cv || !rows) return;
    const g = cv.getContext("2d");
    g.fillStyle = "#0a0603";
    g.fillRect(0, 0, cv.width, cv.height);
    rows.forEach((row, y) => {
      for (let x = 0; x < row.length; x++) {
        const v = parseInt(row[x], 16) / 15;
        g.fillStyle = v ? `rgb(${Math.round(70 + 185 * v)},${Math.round(28 + 112 * v)},${Math.round(6 + 14 * v)})` : "#1d1108";
        g.beginPath();
        g.arc((x + 0.5) * DOT, (y + 0.5) * DOT, DOT * 0.42, 0, 7);
        g.fill();
      }
    });
  }, [rows && rows.join("")]);
  return html`<div class="thumb mb-dots" tabindex="0" onKeyDown=${arrowFlip}>
    <canvas ref=${ref} width=${128 * DOT} height=${32 * DOT} role="img" aria-label="The boot menu" /></div>`;
}

function Screen({ pv, tipText, busy, openFull, full }) {
  const onKey = arrowFlip;
  const f = pv.frame;
  const ar = f ? `${f.w} / ${f.h}` : "1360 / 768";
  // While a card is read or the first frame is drawn, the machine "boots"
  // (core/booting.js); the frame that ends it comes on like a CRT.  A redraw
  // over a frame already up is every keystroke, so it just replaces it.
  const booted = useRef(false);
  const [reveal, setReveal] = useState(0);
  useEffect(() => {
    if (pv.working) booted.current = true;
    else if (booted.current && f) { booted.current = false; setReveal((n) => n + 1); }
  }, [pv.working, f && f.src]);
  // What a press needs is the picture at once (PAD-2351): the other cards' are fetched and decoded before they are asked for.
  const held = useRef(new Map());
  const near = (pv.near || []).join("|");
  useEffect(() => {
    const keep = new Map();
    for (const src of pv.near || []) {
      let im = held.current.get(src);
      if (!im) { im = new Image(); im.src = mediaUrl(src); if (im.decode) im.decode().catch(() => {}); }
      keep.set(src, im);
    }
    held.current = keep;
  }, [near]);
  const move = useGlide(pv, held);
  const black = pv.black && !move.hides(pv.black) ? pv.black : null;
  let inner;
  if (f) {
    inner = html`<div class=${cx("mb-frame", reveal && "crt-on")} key=${"crt" + reveal}>
      <img src=${mediaUrl(f.src)} alt="The boot menu, as the selector drew it" draggable="false" decoding="sync" />
      ${(pv.clips || []).map((c) => html`<img class=${cx("mb-clip", c.fill && "mb-clip-fill")} key=${c.i} alt="" draggable="false"
        src=${mediaUrl(c.src) + "&v=" + c.v}
        style=${`left:${(100 * c.x) / f.w}%;top:${(100 * c.y) / f.h}%;width:${(100 * c.w) / f.w}%;height:${(100 * c.h) / f.h}%`} />`)}
      ${pv.over ? html`<img class="mb-over" src=${mediaUrl(pv.over)} alt="" draggable="false" />` : null}
      ${move.layer}
      ${black ? html`<div class="mb-black">${black.src ? html`<img src=${mediaUrl(black.src)} alt="" decoding="sync" />` : null}</div>` : null}
    </div>`;
  } else if (pv.sketch) {
    inner = html`<${Sketch} sk=${pv.sketch} hl=${pv.hl} black=${pv.black} />`;
  } else {
    inner = html`<div class="mb-placeholder">${pv.placeholder || ""}</div>`;
  }
  const size = full && f ? `;width:min(${f.w}px, 100%);max-width:calc((100vh - 240px) * ${f.w} / ${f.h})` : "";
  return html`<div class=${"thumb mb-screen" + (full ? " mb-full" : "")} style=${`aspect-ratio:${ar}${size}`} tabindex="0" onKeyDown=${onKey}
    aria-label="Boot menu preview" onContextMenu=${(e) => previewMenu(e, pv, busy, openFull)}
    onDblClick=${full ? null : openFull} ...${full ? {} : tip(tipText)}>${inner}
    ${pv.working ? html`<${Booting} stage=${pv.working} />` : null}</div>`;
}

// THE MENU GLIDES AS THE MACHINE'S DOES (PAD-2764): the highlight slides or the row scrolls at a flipper press, and at
// START the chosen card grows into the loading screen.  The pieces are the menu program's own (pv.move, its --sheet-out),
// drawn on two canvases with the playing clips between them, over the ordinary picture of the menu; when a move ends the
// layer goes and that picture is what shows.  Without the pieces (an older menu program), or for a computer set to reduce
// motion, the picture changes in one step.
function useGlide(pv, held) {
  const box = useRef(null);
  const me = useRef({ v: null, hl: null, src: "", beat: 0, raf: 0, sheet: null, load: null, words: null, up: false });
  const [grown, setGrown] = useState(0);        // the START press whose card has grown
  const m = pv.move && pv.frame && !still() ? pv.move : null;
  const src = m ? m.src : "";
  const b = pv.black;

  // the pieces' picture, ready before a press
  useEffect(() => {
    const s = me.current;
    s.sheet = null;
    if (!src) return;
    const im = new Image();
    im.src = mediaUrl(src);
    let gone = false;
    im.decode().then(() => { if (!gone) s.sheet = im; }, () => {});
    return () => { gone = true; };
  }, [src]);
  useEffect(() => () => cancelAnimationFrame(me.current.raf), []);

  const show = (on) => {
    const s = me.current;
    s.up = on;
    if (box.current) box.current.style.visibility = on ? "visible" : "hidden";
  };
  const pick = (from) => (from === "load" ? me.current.load : me.current.sheet);
  const draw = (g, list) => {
    for (const d of list) {
      if (d.a <= 0.002 || d.w <= 0 || d.h <= 0) continue;
      g.globalAlpha = d.a;
      if (d.from === "fill") { g.fillStyle = m.ground; g.fillRect(d.x, d.y, d.w, d.h); }
      else g.drawImage(pick(d.from), d.sx, d.sy, d.sw, d.sh, d.x, d.y, d.w, d.h);
    }
    g.globalAlpha = 1;
  };
  // One picture of the menu with the highlight at pos; over is what START draws on top of it
  const paint = (pos, over) => {
    const s = me.current, el = box.current;
    if (!el || !s.sheet || !m) return;
    const [W, H] = m.menu;
    const [back, front] = el.querySelectorAll("canvas");
    for (const c of [back, front]) if (c.width !== W || c.height !== H) { c.width = W; c.height = H; }
    const g = back.getContext("2d");
    g.drawImage(s.sheet, 0, 0, W, H, 0, 0, W, H);
    // the words under the row are the new game's, off its own picture of the menu
    const now = pv.frame.hl === pv.hl ? pv.frame.src : pv.near && pv.near[pv.near_hl ? pv.near_hl.indexOf(pv.hl) : -1];
    const im = now && (held.current.get(now) || (now === pv.frame.src && el.parentNode.querySelector("img")));
    if (im && im.complete && im.naturalWidth) s.words = im;
    if (s.words) g.drawImage(s.words, 0, m.words[0], W, m.words[1] - m.words[0], 0, m.words[0], W, m.words[1] - m.words[0]);
    const f = front.getContext("2d");
    f.clearRect(0, 0, W, H);
    const { list, clips } = glide.row(m, pos);
    draw(f, over ? list.filter((d) => !d.ring) : list);
    if (over) draw(f, over);
    const at = new Map(clips.map((c) => [String(c.card), c.x]));
    for (const c of el.querySelectorAll(".mb-clip")) {
      const x = at.get(c.dataset.card);
      c.style.visibility = x === undefined ? "hidden" : "inherit";
      if (x !== undefined) c.style.left = `${(100 * (x + Number(c.dataset.x))) / W}%`;
    }
  };
  const live = useRef(null);
  live.current = { paint, show, m, pv };

  const run = (step) => {
    const s = me.current;
    cancelAnimationFrame(s.raf);
    const tick = () => { if (step(performance.now())) s.raf = requestAnimationFrame(tick); };
    tick();
  };
  const settle = () => {                        // standing still: the ordinary picture takes over once it is this game's
    const { pv: p, paint: put, show: turn } = live.current;
    if (p.black) return;
    if (p.frame && p.frame.hl === p.hl) turn(false);
    else put(me.current.v.to);
  };

  useLayoutEffect(() => {
    const s = me.current;
    const same = s.src === src;
    const was = s.hl;
    s.src = src;
    s.hl = pv.hl;
    if (!m) { cancelAnimationFrame(s.raf); s.v = null; if (s.up) show(false); return; }
    const t = performance.now();
    if (!s.v || !same || !s.sheet) { cancelAnimationFrame(s.raf); s.v = glide.rest(pv.hl); if (s.up) show(false); return; }
    if (b && !s.up && s.beat !== b.beat && (b.rolling || b.words != null)) {
      paint(glide.posAt(s.v, t));               // START: the clips play on until the card grows over them
      show(true);
    }
    if (was === pv.hl) {
      if (glide.doneAt(s.v, t) && s.up) settle();
      return;
    }
    const next = glide.press(s.v, m, pv.hl, t);
    if (!next || b) { cancelAnimationFrame(s.raf); s.v = glide.rest(pv.hl); if (s.up) settle(); return; }
    s.v = next;
    show(true);
    run((now) => {
      live.current.paint(glide.posAt(s.v, now));
      if (!glide.doneAt(s.v, now)) return true;
      s.v = glide.rest(((s.v.to % m.menu[2]) + m.menu[2]) % m.menu[2]);
      settle();
      return false;
    });
  }, [src, pv.hl, pv.frame && pv.frame.src, !!b]);

  // START.  A random card's loading picture is still being drawn at the press: the menu stays until it is there.
  const ready = !!(m && me.current.sheet && me.current.v && b);
  useEffect(() => {
    const s = me.current;
    if (!b) { s.load = null; if (s.up && s.v && glide.doneAt(s.v, performance.now())) settle(); return; }
    if (!ready || !b.src || b.words == null || s.beat === b.beat) return;
    s.beat = b.beat;
    const im = new Image();
    im.src = mediaUrl(b.src);
    let gone = false;
    im.decode().then(() => {
      if (gone || !live.current.m) return;
      s.load = im;
      const t0 = performance.now() - glide.LEAD_MS, pos = glide.posAt(s.v, t0);
      show(true);
      run((now) => {
        const t = (now - t0) / glide.GROW_MS;
        if (t >= 1) { s.v = glide.rest(b.hl); setGrown(b.beat); return false; }
        live.current.paint(pos, glide.grow(live.current.m, b.hl, b, pos, t));
        return true;
      });
    }, () => setGrown(b.beat));
    return () => { gone = true; };
  }, [b && b.beat]);
  return {
    hides: (k) => ready && grown !== k.beat && (k.rolling || (!!k.src && k.words != null)),
    layer: m ? html`<div class="mb-move" ref=${box} aria-hidden="true"><canvas />
      ${m.clips.map((c) => html`<img class=${cx("mb-clip", c.fill && "mb-clip-fill")} key=${c.i} alt="" draggable="false"
        src=${mediaUrl(c.src) + "&v=" + c.v} data-card=${c.i} data-x=${c.x}
        style=${`top:${(100 * (m.tile[2] + c.y)) / m.menu[1]}%;width:${(100 * c.w) / m.menu[0]}%;height:${(100 * c.h) / m.menu[1]}%${c.fill ? `;border-radius:${(100 * m.tile[6]) / c.w}% / ${(100 * m.tile[6]) / c.h}%` : ""}`} />`)}
      <canvas /></div>` : null,
  };
}

// The menu drawn from the form, in its own colours, until the selector has
// drawn it (the design's picture of the machine's screen).
function Sketch({ sk, hl, black }) {
  const col = (k) => hex(sk.colors, k);
  const cards = sk.cards || [];
  return html`<div class="mb-sketch" style=${`background:${col("background")}`}>
    <div class="mb-sk-head" style=${`color:${col("heading")}`}>${sk.heading || " "}</div>
    <div class="mb-sk-cards" style=${`grid-template-columns:repeat(${Math.max(1, cards.length)},minmax(0,22cqi))`}>
      ${cards.map((cd) => {
        const on = cd.i === hl;
        return html`<div class="mb-sk-card" key=${cd.i}
          style=${`background:${col(on ? "card_hl" : "card")};border-color:${col(on ? "frame_hl" : "frame")}`}>
          <span class="t" style=${`color:${col(on ? "title_hl" : "title")}`}>${cd.title}</span>
          ${cd.sub ? html`<span class="s" style=${`color:${col(on ? "subtitle_hl" : "subtitle")}`}>${cd.sub}</span>` : null}
        </div>`;
      })}
    </div>
    <div class="mb-sk-foot" style=${`color:${col("footer")}`}>
      ${sk.counter ? html`<span>${sk.counter}</span>` : null}
      <span>${sk.footer}</span>
      <span style=${`color:${col("countdown")}`}>${sk.countdown}</span>
    </div>
    <span class="mb-sk-tag">sketch · right-click to draw it with the selector</span>
    ${black ? html`<div class="mb-black"></div>` : null}
  </div>`;
}

// --------------------------------------------------------------- images
function ImagesCard({ s, w, busy }) {
  const rows = s.rows || [];
  const locked = !!s.locked;
  const addMenu = (anchor) => openMenu(anchor, (s.add_choices || []).map((ch) => ({
    label: ch.label, disabled: !ch.enabled || locked,
    onClick: () => call("multiboot.add_choice", ch.attr),
  })));
  const rowMenu = (r, e, at) => {
    const hasRow = r != null;
    openMenu(at || { x: e.clientX, y: e.clientY }, (s.list_actions || []).map((a) => a.sep ? { sep: true } : {
      label: a.label, disabled: busy || (a.row && !hasRow),
      onClick: () => call("multiboot.list_action", a.attr, hasRow ? r.i : null),
    }));
  };
  // The menu key / Shift+F10 on the focused table, or a right-click on its
  // empty space, pops the same menu over the SELECTED row (ImageTable's
  // _canvas_context).  A row's own right-click got there first.
  const tableMenu = (e) => {
    if (e.defaultPrevented) return;
    e.preventDefault();
    const r = s.sel != null ? rows[s.sel] : null;
    const el = box.current && box.current.querySelector(".tr.sel:not(.th)");
    const sc = box.current && box.current.querySelector(".scroller");
    let at = null;
    if (e.button !== 2) {
      const rc = (el || sc) ? (el || sc).getBoundingClientRect() : null;
      if (rc) at = el ? { x: rc.left + 40, y: rc.bottom } : { x: rc.left + 20, y: rc.top + 20 };
    }
    rowMenu(r || null, e, at);
  };
  const act = (e, r, kind) => { e.stopPropagation(); call("multiboot.row_action", r.i, kind); };
  const tips = w.row_actions || {};
  // A narrow card (a small window, or zoomed in) keeps every fact in fewer
  // columns: the subtitle under the title, music and confirm in one cell.
  const box = useRef(null);
  const [narrow, setNarrow] = useState(false);
  useEffect(() => {
    const el = box.current;
    if (!el || typeof ResizeObserver === "undefined") return;
    const ro = new ResizeObserver(() => setNarrow(el.clientWidth < 640));
    ro.observe(el);
    return () => ro.disconnect();
  }, []);
  const mv = { key: "mv", label: "", width: "46px", render: (r) => html`<span class="mb-mv">
        <${Button} kind="ghost" size="xs" icon="up" cls="mb-ic mb-go" disabled=${!r.up || locked} title=${tips.up} label="Move up" onClick=${(e) => act(e, r, "up")} />
        <${Button} kind="ghost" size="xs" icon="down" cls="mb-ic mb-go" disabled=${!r.down || locked} title=${tips.down} label="Move down" onClick=${(e) => act(e, r, "down")} />
      </span>` };
  // (core's Table stretches a last column given in plain px; this one stays
  // the width of its two buttons and the title takes the room)
  const acts = { key: "act", label: "", width: "minmax(46px,46px)", render: (r) => html`<span class="mb-acts">
        <${Button} kind="ghost" size="xs" icon="edit" cls="mb-ic mb-go" guide="mb-edit" title=${tips.edit} label="Edit" onClick=${(e) => act(e, r, "edit")} />
        <${Button} kind="ghost" size="xs" icon="x" cls="mb-ic mb-del" disabled=${locked} title=${tips.del} label="Remove" onClick=${(e) => act(e, r, "del")} />
      </span>` };
  const title = (r) => html`<b>${r.title}</b>${r.suffix ? html` <span class=${r.warn ? "warn-ink" : "dim"}>${r.suffix}</span>` : null}`;
  // The design's widths: the title takes what is left, the short facts keep
  // narrow fixed columns (each cell's tooltip has its whole text).
  const cols = narrow ? [
    mv,
    { key: "title", label: "Title / Subtitle", width: "minmax(0,1fr)", titleOf: (r) => r.full + (r.sub ? " · " + r.sub : ""),
      render: (r) => html`${title(r)}${r.sub ? html`<span class="dim"> · ${r.sub}</span>` : null}` },
    { key: "media", label: "Picture", width: "60px", cls: "dim", titleOf: (r) => r.media },
    { key: "music", label: "Sounds", title: "Music · Confirm sound", width: "84px", cls: "dim",
      titleOf: (r) => "Music: " + r.music + " · Confirm: " + r.sound, render: (r) => `${r.music} · ${r.sound}` },
    { key: "scores", label: "Scores", title: "Settings and high scores on the machine", width: "84px", cls: "dim", titleOf: (r) => r.scores_tip,
      render: (r) => html`<span class=${r.scores_warn ? "warn-ink" : ""}>${r.scores}${r.modes ? " ★" : ""}</span>` },
    { key: "code", label: "Code", width: "52px", cls: "mono" },
    acts,
  ] : [
    mv,
    { key: "title", label: "Title", width: "minmax(0,1fr)", titleOf: (r) => r.full, render: title },
    { key: "sub", label: "Subtitle", width: "64px", cls: "dim", titleOf: (r) => r.sub },
    { key: "media", label: "Picture", width: "60px", cls: "dim", titleOf: (r) => r.media },
    { key: "music", label: "Music", width: "48px", cls: "dim", titleOf: (r) => r.music },
    { key: "sound", label: "Confirm", width: "56px", cls: "dim", titleOf: (r) => r.sound },
    { key: "scores", label: "Scores", title: "Settings and high scores on the machine", width: "84px", cls: "dim", titleOf: (r) => r.scores_tip,
      render: (r) => html`<span class=${r.scores_warn ? "warn-ink" : ""}>${r.scores}${r.modes ? " ★" : ""}</span>` },
    { key: "code", label: "Code", width: "52px", cls: "mono" },
    acts,
  ];
  // PAD-342: a silent menu has no music or confirm sound to show, and only a
  // Spike 2 card keeps per-image scores
  const dropKeys = new Set([...(w.sound === false ? ["music", "sound"] : []),
    ...(w.words_only ? ["media"] : []), ...(w.scores_column === false ? ["scores"] : [])]);
  const shown = cols.filter((c) => !dropKeys.has(c.key));
  const n = rows.length;
  // room for every row and one more (up to eight), so a selected row is
  // never scrolled under the sticky header
  const h = 32 + 34 * Math.max(3, Math.min(n + 1, 9));
  const nouns = w.out_noun === "card" ? "card" : (w.out_noun || "card");
  const head = html`<span class="h2">Images on the ${nouns}</span>
    <span class="muted small mb-hint" ...${tip(w.list_tip)}>▲ ▼ reorder · the first is the primary the machine falls back to</span>
    <span class="sp"></span>
    <${Button} kind="primary" size="sm" iconRight="down" guide="mb-add" disabled=${locked} onClick=${(e) => addMenu(e.currentTarget)}>${w.add_text || "Add image or random…"}<//>`;
  const empty = html`<button type="button" class="mb-addrow" disabled=${locked} onClick=${(e) => addMenu(e.currentTarget)} ...${tip(w.list_tip)}>
    <${Icon} name="plus" /><span>${w.add_text || "Add image or random…"}</span></button>`;
  return html`<${Card} cls="mb-images" head=${head} bodyCls="flush mb-images-bd">
    <div ref=${box} class="mb-tablebox" onContextMenu=${tableMenu}>
    <${Table} key=${narrow ? "n" : "w"} cls="mb-table" agent="multiboot" columns=${shown} rows=${rows} rowKey=${(r) => r.i} selected=${s.sel}
      style=${`height:${h}px`} empty=${empty}
      onSelect=${(r, i, e) => (e && e.type === "keydown" ? call("multiboot.select", r.i) : call("multiboot.cell_clicked", r.i))}
      onActivate=${(r) => call("multiboot.edit", r.i)}
      onContext=${(r, i, e) => rowMenu(r, e)} />
    </div>
    <div class="mb-rowline small muted ellip" onContextMenu=${(e) => { e.preventDefault(); rowMenu(null, e); }} ...${tip(s.row_tip)}>${s.row_line}</div>
  <//>`;
}

// ----------------------------------------------------------------- card
function CardCard({ s, w, busy }) {
  const mode = s.build_mode || "build";
  const onKey = (e) => { if (e.key === "Enter" && e.target && e.target.tagName === "INPUT") call("multiboot.path_enter", e.target.value); };
  const footer = html`
    <${Button} kind=${mode === "build" ? "primary" : "danger solid"} size="big" guide="mb-build" icon=${mode === "build" ? "multiboot" : "stop"}
      disabled=${mode === "cancelling"} title=${mode === "build" ? w.build_tip : w.cancel_tip}
      onClick=${() => call("multiboot.build_flash")}>${mode === "build" ? (w.build_text || "Build / flash card…") : mode === "cancel" ? w.cancel_text : w.cancelling_text}<//>
    ${w.emulate === false ? null : html`<${Button} disabled=${busy} onClick=${() => call("multiboot.run_emulator")}>Run in emulator<//>`}
    ${w.menu_network ? html`<${MbGrow} busy=${busy} />` : null}
    ${w.extract ? html`<${Button} kind="ghost" disabled=${!s.recover_live} title=${w.recover_tip} onClick=${() => call("multiboot.recover")}>Recover images…<//>` : null}`;
  const bad = s.card_state === "bad";
  const noun = String(w.out_noun || "card");
  return html`<${Card} cls="mb-card" title=${noun.charAt(0).toUpperCase() + noun.slice(1)} footer=${footer}>
    <div class="stack mb-pathbox">
      <label class="lbl" for="mb-card">${noColon(w.out_label)}</label>
      <div class="row wrap mb-pathrow">
        <div class="grow mb-path" onKeyDown=${onKey} onFocusIn=${() => call("multiboot.path_focus")}>
          <${Field} id="mb-card" ns=${NS} k="card" value=${s.card} mono title=${w.path_tip} bad=${bad} />
        </div>
        <div class="row mb-pathbtns">
          ${w.read_card ? html`<${Button} disabled=${busy} title=${w.from_card_tip} onClick=${() => call("multiboot.from_card")}>From SD card…<//>` : null}
          <${Button} drop disabled=${busy} onClick=${() => call("multiboot.browse")}>Browse…<//>
          <${Button} kind="ghost" disabled=${busy} title=${w.new_tip} onClick=${() => call("multiboot.new_card")}>${w.new_text || "New card"}<//>
        </div>
      </div>
      <span class=${cx("small", bad ? "err-ink" : "muted")}>${s.card_detail || "Enter reads a card at that path; a new name is where the card is written."}</span>
    </div>
    ${s.fw_note && !s.alarm ? html`<div tabindex="0" ...${tip(s.fw_tip)}><${Note} kind="warn">${s.fw_note}<//></div>` : null}
    <${SizeStrip} s=${s} w=${w} />
    ${w.video_mode ? html`<${VideoModeRow} s=${s} />` : null}
    ${w.custom_modes ? html`<${CustomModesRow} s=${s} />` : null}
  <//>`;
}

// PAD-1677: a video mode the update carries (Barrels of Fun, The Big Lebowski): it plays in the game
function VideoModeRow({ s }) {
  const vm = s.video_mode || "";
  const short = vm.split(String.fromCharCode(92)).join("/").split("/").filter(Boolean).slice(-2).join("/");
  return html`<div class="row wrap mb-vmode" style="gap:8px">
    <span class="lbl nw" ...${tip({ head: "Video mode", lines: ["A video mode made in the video mode editor (Make the machine's files) plays inside the game this update carries.", "None: the game as it shipped."] })}>Video mode</span>
    <span class=${cx("small mono", !vm && "dim")}>${vm ? short : "none"}</span>
    <${Button} size="sm" icon="folder" onClick=${() => call("multiboot.video_mode_pick")}>Choose…<//>
    ${vm ? html`<${Button} size="sm" onClick=${() => setField(NS, "video_mode", "", { flush: true })}>Remove<//>` : null}
  </div>`;
}

// PAD-2156 / PAD-2155: custom modes the update carries (Barrels of Fun, The Big Lebowski): they play in the game
function CustomModesRow({ s }) {
  const cm = s.custom_modes || "";
  const short = cm.split(String.fromCharCode(92)).join("/").split("/").filter(Boolean).slice(-2).join("/");
  return html`<div class="row wrap mb-vmode" style="gap:8px">
    <span class="lbl nw" ...${tip({ head: "Custom modes", lines: ["Puts your own modes in the game this update carries. Pick the folder that Build on the Modes tab wrote.", "None: the game's own modes only."] })}>Custom modes</span>
    <span class=${cx("small mono", !cm && "dim")}>${cm ? short : "none"}</span>
    <${Button} size="sm" icon="folder" onClick=${() => call("multiboot.custom_modes_pick")}>Choose…<//>
    ${cm ? html`<${Button} size="sm" onClick=${() => setField(NS, "custom_modes", "", { flush: true })}>Remove<//>` : null}
  </div>`;
}

// The bar's bands.  The last ones stay up, dimmed, while the card is measured again, so the new ones have something to
// slide from.
function useBands(z) {
  const mem = useRef({ sig: "", list: [] });
  const [, again] = useState(0);
  const m = mem.current;
  if (z.known) {
    const next = z.bands || [], sig = bandSig(next);
    if (sig !== m.sig) { m.list = still() ? next : slideBands(m.list, next); m.sig = sig; }
  } else if (!z.measuring) { m.list = []; m.sig = ""; }
  const box = useRef(null);
  useLayoutEffect(() => {
    if (!m.list.some((b) => b.fresh)) return;
    void (box.current && box.current.offsetWidth);     // the new bands are laid out at no width first
    m.list = m.list.map((b) => (b.fresh ? { ...b, fresh: false } : b));
    again((n) => n + 1);
  }, [m.sig]);
  useEffect(() => {
    if (!m.list.some((b) => b.gone)) return undefined;
    const t = setTimeout(() => { m.list = m.list.filter((b) => !b.gone); again((n) => n + 1); }, GONE_MS);
    return () => clearTimeout(t);
  }, [m.sig]);
  return [m.list, box];
}

function SizeStrip({ s, w }) {
  const z = s.size || {};
  const again = () => call("multiboot.remeasure");
  const [bands, box] = useBands(z);
  return html`<div class="row wrap mb-size">
    <div class="row mb-size-head" onClick=${again} ...${tip(z.tip)}>
      <span class="lbl nw">${noColon(w.medium_needed)}</span>
      <b class=${cx("nw", z.over && "err-ink")}><${Roll}>${z.head}<//></b>
    </div>
    <div ref=${box} class=${cx("mb-bar", z.measuring && !z.frac && "thinking", !z.known && "old")} onClick=${again} role="img"
      aria-label=${z.known ? z.detail : "Not measured"} ...${tip(z.tip)}>
      ${bands.map((b) => html`<i key=${b.key} class=${"b-" + b.kind} style=${`width:${b.fresh ? 0 : b.pct}%`}>
        ${b.saved_pct ? html`<em style=${`width:${b.saved_pct}%`}></em>` : null}</i>`)}
      ${z.known && z.cap_pct != null ? html`<i class="b-over" style=${`left:${z.cap_pct}%`}></i>` : null}
      ${z.measuring && z.frac ? html`<i class="b-prog" style=${`width:${z.frac * 100}%`}></i>` : null}
    </div>
    ${z.detail ? html`<span class=${cx("small mb-size-detail", z.over ? "err-ink" : "dim")} ...${tip(z.why)}><${Roll}>${z.detail}<//></span>` : null}
    ${w.compact ? html`<${Check} ns=${NS} k="compact" checked=${s.compact} disabled=${s.compact_locked} label="Compact build" title=${s.compact_tip} />` : null}
  </div>`;
}

// --------------------------------------------------------- shared pieces
function SoundRow({ label, field, value, words, used, playTip, stopTip }) {
  const choose = (e) => openMenu(e.currentTarget, [
    ...(words || []).map((v) => ({ label: v, onClick: () => setField(NS, field, v, { flush: true }) })),
    ...((used || []).length ? [{ sep: true }, ...used.map((u) => ({ label: u.label, title: u.path,
      onClick: () => setField(NS, field, u.path, { flush: true }) }))] : []),
  ], { align: "right" });
  return html`<label class="k" for=${fid(field)}>${label}</label>
    <div class="row mb-sound">
      <${Field} id=${fid(field)} ns=${NS} k=${field} value=${value} cls="grow" mono
        suffix=${html`<button type="button" class="mb-drop" aria-label=${"Choose the " + noColon(label).toLowerCase()} onClick=${choose}>▾</button>`} />
      <${Button} drop onClick=${() => call("multiboot.sound_browse", field)}>Browse…<//>
      <${Button} icon="play" title=${playTip} onClick=${() => call("multiboot.play", field)}>Play<//>
      <${Button} icon="stop" title=${stopTip} onClick=${() => call("multiboot.stop_sound")}>Stop<//>
    </div>`;
}

function Box({ legend, children, cls = "" }) {
  return html`<fieldset class=${cx("mb-box", cls)}><legend>${legend}</legend>${children}</fieldset>`;
}

// ----------------------------------------------------------- Edit image…
function EditDialog({ s, w }) {
  const ed = s.ed;
  const cancel = () => call("multiboot.edit_cancel");
  const ok = () => call("multiboot.edit_ok");
  const fileKey = ed.file_kind === "video" ? "ed_video" : "ed_picture";
  const footer = html`<${Button} kind="primary" onClick=${ok}>OK<//><${Button} onClick=${cancel}>Cancel<//>`;
  return html`<${Modal} title=${ed.title} onClose=${grabbed("mb-dlg-edit", cancel)} xwide cls="mb-dlg mb-dlg-edit" footer=${footer}>
    <div class="mb-ed" onKeyDown=${okOnEnter(ok)}>
      <div class="stack mb-ed-main">
        <div class="row mb-src-row">
          <span class="small muted mb-src grow">${ed.source}</span>
          ${ed.can_replace ? html`<${Button} drop title=${ed.replace_tip} onClick=${() => call("multiboot.edit_replace")}>Replace image…<//>` : null}
        </div>
        ${ed.replaced ? html`<span class="small ok-ink">${ed.replaced}</span>` : null}
        <div class="kv mb-kv2">
          <label class="k" for=${fid("ed_title")}>Title:</label>
          <${Field} id=${fid("ed_title")} ns=${NS} k="ed_title" value=${s.ed_title} autoFocus />
          <label class="k" for=${fid("ed_sub")}>Subtitle:</label>
          <${Field} id=${fid("ed_sub")} ns=${NS} k="ed_sub" value=${s.ed_sub} />
        </div>
        ${w.words_only ? null : html`<${Box} legend="Picture">
          <div class="kv mb-kv2">
            <span class="k">Shows:</span>
            <${Select} value=${ed.kind} options=${ed.kinds} ns=${NS} k="ed_media" />
            ${ed.file_kind ? html`<label class="k" for=${fid(fileKey)}>${ed.file_label}</label>
              <div class="row">
                <${Field} id=${fid(fileKey)} ns=${NS} k=${fileKey} value=${s[fileKey]} mono cls="grow" disabled=${!ed.file_live} />
                <${Button} drop onClick=${() => call("multiboot.edit_browse", ed.file_kind)}>Browse…<//>
              </div>` : null}
          </div>
          ${ed.fill ? html`<${Check} ns=${NS} k="ed_full" checked=${s.ed_full} label=${ed.fill.label} title=${ed.fill.tip} />` : null}
          ${ed.note ? html`<span class="small muted">${ed.note}</span>` : null}
        <//>`}
        ${ed.members ? html`<${Members} m=${ed.members} />` : null}
        ${ed.group ? html`<${Box} legend="How it picks">
          <div class="stack mb-rolls">
            ${ed.rolls.map((r) => html`<label class="chk wrap-ok"><input type="radio" name="mb-roll" value=${r.value}
                checked=${s.ed_roll === r.value} onChange=${(e) => e.target.checked && setField(NS, "ed_roll", r.value, { flush: true })} />
              <span>${r.label}</span></label>`)}
            <div class="mb-indent"><${Check} ns=${NS} k="ed_roll_norepeat" checked=${s.ed_roll_norepeat} disabled=${ed.roll_locked} label=${ed.roll_repeat_label} /></div>
          </div>
          <span class="small muted">${ed.roll_note}</span>
        <//>` : null}
        ${ed.scores ? html`<${Box} legend=${ed.own_settings === false ? "High scores" : "Settings and high scores"}>
          ${ed.scores_modes ? html`<span class="small">${ed.scores_modes}</span>` : null}
          ${ed.own_settings === false ? null : html`<${Check} ns=${NS} k="ed_own_settings" checked=${s.ed_own_settings} label=${ed.settings_label} />`}
          ${ed.own_settings !== false && s.ed_own_settings && (ed.settings_with || []).length > 1 ? html`<${ShareWith} ed=${ed} k="ed_settings_with" value=${s.ed_settings_with} options=${ed.settings_with} />` : null}
          <${Check} ns=${NS} k="ed_own_scores" checked=${s.ed_own_scores} label=${ed.scores_label} />
          ${s.ed_own_scores && (ed.scores_with || []).length > 1 ? html`<${ShareWith} ed=${ed} k="ed_scores_with" value=${s.ed_scores_with} options=${ed.scores_with} />` : null}
          <span class="small muted">${ed.scores_note}</span>
          ${(ed.settings_with || []).length > 1 || (ed.scores_with || []).length > 1 ? html`<span class="small muted">${ed.share_note}</span>` : null}
        <//>` : null}
        ${w.sound === false ? null : html`<${Box} legend="Sounds">
          <div class="kv mb-kv2">
            <${SoundRow} label="Music:" field="ed_music" value=${s.ed_music} words=${ed.music_words} used=${ed.used} playTip=${w.play_tip} stopTip=${w.stop_tip} />
            <${SoundRow} label="Confirm sound:" field="ed_confirm" value=${s.ed_confirm} words=${ed.confirm_words} used=${ed.used} playTip=${w.play_tip} stopTip=${w.stop_tip} />
            <span></span><span class="small dim">${ed.confirm_note}</span>
          </div>
          <span class="small muted">${ed.sounds_note}</span>
        <//>`}
      </div>
      ${w.words_only ? null : html`<${Box} legend="Preview" cls="mb-ed-pv"><${CardPreview} card=${ed.card} /><//>`}
    </div>
  <//>`;
}

// PAD-1196: under an own-settings / own-high-scores tick, which other images
// it shares that store or table with.  The options' values are the names on
// the card; "No other image" is one of its own.
function ShareWith({ ed, k, value, options }) {
  return html`<div class="row mb-indent">
    <label class="k" style="white-space:nowrap" for=${fid(k)}>${ed.share_label}</label>
    <${Select} id=${fid(k)} value=${value} options=${options} ns=${NS} k=${k} cls="grow" />
  </div>`;
}

// PAD-239: a random card's games, changed where the card is edited.  One
// that brings its own games lists them (add, remove, reorder); one that rolls
// between images already on the card ticks them.
function Members({ m }) {
  const n = m.games.length;
  if (m.keep) {
    return html`<${Box} legend=${`Games (${n})`}>
      <div class="stack mb-members">
        ${m.choices.map((c) => html`<label class="chk wrap-ok" key=${c.path} title=${c.path}>
          <input type="checkbox" checked=${c.on} onChange=${(e) => call("multiboot.member_keep", c.path, e.target.checked)} />
          <span>${c.title} <span class="small dim mono">${c.file}</span></span></label>`)}
      </div>
      <span class="small muted">${m.note}</span>
    <//>`;
  }
  return html`<${Box} legend=${`Games (${n})`}>
    <${MoveList} as="ol" class="mb-members">
      ${keyed(m.games, (g) => g.path).map(([g, key], i) => html`<li class="row" key=${key}>
        <span class="small dim mb-member-n">${i + 1}.</span>
        <span class="grow nw mb-member" title=${g.path}>${g.title} <span class="small dim mono">${g.file}</span></span>
        <${Button} kind="ghost" size="xs" icon="up" cls="mb-ic" disabled=${i === 0} label="Move up" onClick=${() => call("multiboot.member_move", i, -1)} />
        <${Button} kind="ghost" size="xs" icon="down" cls="mb-ic" disabled=${i === n - 1} label="Move down" onClick=${() => call("multiboot.member_move", i, 1)} />
        <${Button} kind="ghost" size="xs" icon="x" cls="mb-ic mb-del" disabled=${n <= 2} label="Remove"
          title=${n <= 2 ? "A random card needs at least two games" : "Take this game off the random card"} onClick=${() => call("multiboot.member_remove", i)} />
      </li>`)}
    <//>
    <div class="row">
      <${Button} drop onClick=${() => call("multiboot.member_add")}>Add files…<//>
      <${Button} drop onClick=${() => call("multiboot.member_add_folder")}>Add folder…<//>
    </div>
    <span class="small muted">${m.note}</span>
  <//>`;
}

function CardPreview({ card }) {
  const col = (k, d) => hex(card.colors, k, d);
  return html`<div class="mb-cardpv" style=${`background:${col("background", "0b0e13")}`}>
      <div class=${cx("mb-cardpv-card", card.fill && "mb-cardpv-fill", card.fill === "whole" && "mb-cardpv-whole")} style=${`background:${col("card_hl", "263041")};border-color:${col("frame_hl", "ffc42d")}${card.fill ? `;aspect-ratio:${card.ratio}` : ""}`}>
        <div class="mb-cardpv-art" style=${card.img ? "" : `border:1px dashed ${col("label", "5d6673")}`}>
          ${card.img ? html`<img src=${mediaUrl(card.img)} alt="" />` : null}
        </div>
        <span class="t" style=${`color:${col("title_hl", "ffffff")}`}>${(card.title || "").trim() || "(no title)"}</span>
        <span class="s" style=${`color:${col("subtitle_hl", "d6dce4")}`}>${(card.sub || "").trim()}</span>
      </div>
    </div>
    <span class="small muted">${card.note}</span>`;
}

// Simon (2026-11-23/26): a TEST CARD entry on a game card - the test card screens as one of the menu's choices
// (mkmulticard --test-entry), its files the Test card tab's list
const TEST_ENTRY_TIP = { head: "TEST CARD entry", lines: [
  "Adds TEST CARD as one of the menu's choices: it opens the test card screens (pictures, videos, scenes and sounds) without a separate test card. ACTION on the test card's top screen goes back to the games.",
  "Its files are the Test card tab's list when the card is built, plus the default PAD test card. Remembered as the last choice like a game.",
  "Not with editions (No menu: boot the edition ...)." ] };
// PAD-2380: the same entry on a Spike 3 card, whose menu plays no layered tests
const TEST_ENTRY_TIP_S3 = { head: "TEST CARD entry", lines: [
  "Adds TEST CARD to the end of the menu. Picking it opens the test screens with your pictures, videos, scenes and sounds.",
  "Going back from the test screens returns to the menu.",
  "Layered tests are left out: the Spike 3 menu cannot play them.",
  "A card that boots by edition has no menu, so it cannot have this entry." ] };

// Simon (2026-11-26): the boot menu on the network with no game running, as a test card is
// (core/menu_network.py): the wired port and the Wi-Fi saved for both tabs, put on the card after it is written.
// Saved at once (not with OK): it is the same Wi-Fi the Test card tab keeps.
const MB_NET_TIP = { head: "Network while the menu shows", lines: [
  "The menu starts the machine's wired port, and joins the Wi-Fi below, while it is on the screen, so this computer can reach the machine before any game has started. It stops the moment a game is chosen: the game then sets up its own network as Stern ships it.",
  "Needs remote access on the card: give the first game remote access on the Network tab and Write it before it goes on this card.",
  "Takes effect the next time the card is built, updated or applied." ] };

function MbNetwork() {
  const [st, setSt] = useState(null);
  const load = async () => setSt(await call("testcard.menu_wifi"));
  useEffect(() => { load(); }, []);
  if (!st) return null;
  return html`<${Box} legend="Network">
    <${Check} checked=${st.multiboot} wrap title=${MB_NET_TIP}
      label="Start the network while the menu shows (the card needs remote access)"
      onChange=${async (v) => { await call("testcard.set_menu_multiboot", v); load(); }} />
    <${MenuWifi} saved=${st} address=${st.address} off=${st.multiboot ? "" : "Tick the box above first."}
      onSaved=${load} />
  <//>`;
}

// Simon (2026-11-26): "Add a Grow button to the Multi-boot tab" - the Test card tab's Grow on the machine
// (core/testcard_grow.py), which grows whichever PAD card the machine runs; the machine's address as the Network
// tab has it, read again when the pointer comes to the button
const MB_GROW_TIP = { head: "Grow the card on the machine", lines: [
  "Makes the games partition of the multi-boot card the machine is running as big as its SD card allows, over the network: nothing is written to an SD card here.",
  "The machine restarts once and enlarges it while it starts up (a few minutes). Its games, test files, remote access and settings are kept.",
  "Only a PAD multi-boot card or test card is grown; a one-game card is refused." ] };

function MbGrow({ busy }) {
  const [addr, setAddr] = useState("");
  const load = async () => { try { setAddr((await call("testcard.menu_wifi")).address || ""); } catch (e) { /* keep */ } };
  useEffect(() => { load(); }, []);
  const why = busy ? "" : addr ? "" : "Find the machine on the Network tab first";
  return html`<span onMouseEnter=${load}><${Button} disabled=${busy || !addr} title=${why || MB_GROW_TIP}
    onClick=${() => call("testcard.grow")}>Grow on the machine…<//></span>`;
}

// --------------------------------------------------------- Menu settings…
function MenuDialog({ s, w }) {
  const md = s.md;
  const cancel = () => call("multiboot.menu_cancel");
  const ok = () => call("multiboot.menu_ok");
  const footer = html`<${Button} kind="primary" onClick=${ok}>OK<//><${Button} onClick=${cancel}>Cancel<//>`;
  // Tk's three Spinboxes: 0 to the platform's volume cap, 0-600 s, and 0 to
  // the last image (they step with the arrows; a typed value is kept as typed)
  const num = { type: "number", min: 0, step: 1, width: 90 };
  return html`<${Modal} title="Menu settings" onClose=${grabbed("mb-dlg-menu", cancel)} wide cls="mb-dlg mb-dlg-menu" footer=${footer}>
    <div class="stack mb-md" onKeyDown=${okOnEnter(ok)}>
    ${w.sound === false ? null : html`<${Box} legend="Sounds">
      <div class="kv mb-kv2">
        <${SoundRow} label="Background music:" field="soundtrack" value=${s.soundtrack} words=${md.song_words} used=${md.used} playTip=${w.play_tip} stopTip=${w.stop_tip} />
        <${SoundRow} label="Move sound:" field="move" value=${s.move} words=${md.sound_words} used=${md.used} playTip=${w.play_tip} stopTip=${w.stop_tip} />
        <${SoundRow} label="Confirm sound:" field="confirm" value=${s.confirm} words=${md.sound_words} used=${md.used} playTip=${w.play_tip} stopTip=${w.stop_tip} />
        <label class="k" for=${fid("volume")}>Volume:</label>
        <div class="row"><${Field} id=${fid("volume")} ns=${NS} k="volume" value=${s.volume} ...${num} max=${w.volume_max} /><span class="small muted">0-${w.volume_max}</span></div>
      </div>
      ${w.machine_volume ? html`<${Check} ns=${NS} k="machine_vol" checked=${s.machine_vol} wrap
        label="On the machine, play at its own volume setting (recommended)" />` : null}
      <span class="small muted">${md.song_note}</span>
      <span class="small muted">${md.sounds_note}</span>
    <//>`}
    <${Box} legend="Look">
      <div class="kv mb-kv2">
        <label class="k" for=${fid("heading")}>Heading:</label>
        <${Field} id=${fid("heading")} ns=${NS} k="heading" value=${s.heading} />
        <span></span><span class="small muted">${w.words_only
          ? "Across the top of the menu. Left empty, it says PICK A GAME." : "Across the top of the menu. Leave it empty for no heading at all."}</span>
      </div>
      ${w.words_only ? null : html`
      <${Check} ns=${NS} k="same_text" checked=${s.same_text} wrap label="Same text size on every card (a long name is not shrunk on its own)" />
      <${Check} ns=${NS} k="counter" checked=${s.counter} wrap label="Count the cards under them (the “<  3 / 7  >” line; five cards or more)" />
      ${w.settings_tile ? html`<${Check} ns=${NS} k="settings_tile" checked=${s.settings_tile} wrap
        label="End the menu with a SETTINGS card (color correction and test pictures on the machine; shown for games built with a color profile)" />` : null}
      ${w.editions ? html`<${Check} ns=${NS} k="editions" checked=${s.editions} wrap
        label="No menu: boot the edition the game's EDITION setting names (every image an edition of one game, edition 1 first)"
        title=${md.editions_tip} />` : null}
      <${Check} ns=${NS} k="footer_on" checked=${s.footer_on} wrap label="Show the instructions under the cards (the line naming the buttons)" />
      <div class="kv mb-kv2">
        <label class="k" for=${fid("footer")}>Instructions:</label>
        <${Field} id=${fid("footer")} ns=${NS} k="footer" value=${s.footer} disabled=${!s.footer_on} placeholder="the menu's own words" />
        <span></span><span class="small muted">${md.footer_example}</span>
      </div>
      <div class="kv mb-kv2">
        <span class="k">Theme:</span>
        <${Select} value=${md.theme} options=${md.themes} width=${220} title=${md.about} onChange=${(v) => call("multiboot.pick_theme", v)} />
        ${md.backdrop_ok ? html`<label class="k" for=${fid("backdrop")} ...${tip(md.backdrop_tip)}>Background picture:</label>
        <div class="row mb-sound" ...${tip(md.backdrop_tip)}>
          <${Field} id=${fid("backdrop")} ns=${NS} k="backdrop" value=${s.backdrop} cls="grow" mono placeholder="no picture" />
          <${Button} drop onClick=${() => call("multiboot.backdrop_browse")}>Browse…<//>
          <${Button} disabled=${!s.backdrop} onClick=${() => setField(NS, "backdrop", "", { flush: true })}>Clear<//>
        </div>` : null}
      </div>
      <div class="mb-colors">
        ${md.colors.map((c) => html`<div class="mb-color">
          <label class=${cx("mb-swatch", !c.ok && "bad", !md.custom && "ro")} style=${`background:${c.ok ? "#" + c.hex : "var(--err)"}`}
            ...${tip(md.custom ? "Pick the " + c.label.toLowerCase() + " colour" : "")}>
            <input type="color" value=${"#" + (c.hex || "000000")} disabled=${!md.custom}
              aria-label=${c.label + " colour"}
              onInput=${(e) => call("multiboot.set_color", c.role, e.target.value)} />
          </label>
          <span class="small mb-color-lbl">${c.label}:</span>
          <${Field} id=${fid("color_" + c.role)} sm mono ns=${NS} k=${"color_" + c.role} value=${s["color_" + c.role]} width=${86} disabled=${!md.custom} bad=${!c.ok} />
        </div>`)}
      </div>
      <span class="small muted">${md.colors_note}</span>`}
    <//>
    <${Box} legend="At power-up">
      <div class="kv mb-kv2">
        <label class="k" for=${fid("timeout")}>Countdown (s):</label>
        <div class="row wrap"><${Field} id=${fid("timeout")} ns=${NS} k="timeout" value=${s.timeout} ...${num} max=${600} /><span class="small muted">0 = wait for START${md.flip_ok && s.menu_rows ? ". The games' service menus can change it to Off, 15 or 30 s (Boot Menu Timer)" : ""}</span></div>
        ${w.words_only ? null : html`<label class="k" for=${fid("countdown_word")}>Countdown says:</label>
        <div class="row wrap"><${Field} id=${fid("countdown_word")} ns=${NS} k="countdown_word" value=${s.countdown_word} width=${180} /><span class="small muted">${md.example}</span></div>`}
        <label class="k" for=${fid("default")}>Default image:</label>
        <div class="row wrap"><${Field} id=${fid("default")} ns=${NS} k="default" value=${s.default} ...${num} max=${md.default_max} />
          <span class="small muted">highlighted at power-up (the last choice wins once one was made)</span></div>
        ${md.flip_ok ? html`
        <label class="k" for=${fid("way_back")}>Back to this menu:</label>
        <div class="row wrap"><${Select} id=${fid("way_back")} value=${wayBack(s)} width=${400} options=${WAY_BACK_OPTS}
            onChange=${(v) => setWayBack(s, v)} />
          <span class="small muted">how a player leaves a game and comes back to this menu without switching the machine off. The menu lists the ways that are on along its bottom.</span></div>
        <label class="k" for=${fid("back_hold")}>Hold BACK for (s):</label>
        <div class="row wrap"><${Field} id=${fid("back_hold")} ns=${NS} k="back_hold" value=${s.back_hold} ...${num} min=${1} max=${60}
            disabled=${Number(s.back_hold) <= 0} />
          <span class="small muted">seconds the coin door BACK button must be held during a game before the machine restarts into this menu</span></div>
        <label class="k" for=${fid("flip_guard")}>Right flipper waits:</label>
        <div class="row wrap"><${Select} id=${fid("flip_guard")} ns=${NS} k="flip_guard" value=${String(s.flip_guard)} width=${120}
            disabled=${(s.boot_menu || "menu") === "menu"} options=${FLIP_GUARD_OPTS} />
          <span class="small muted">the right flipper is always held for 5 s. So it can never fire by accident during play, that hold only works once no game has been running for this long (after a game ends, a tilt, or the bonus count). This is not how long to hold it.</span></div>
        <label class="k" for=${fid("power_up")}>Boot menu:</label>
        <div class="row wrap"><${Select} id=${fid("power_up")} value=${powerUp(s)} width=${400}
            title=${(s.boot_menu || "menu") === "menu" ? "No boot menu needs the right flipper in Back to this menu: holding it on the start-up screen is the way into a hidden menu." : ""}
            options=${POWER_UP_OPTS.map((o) => (o.value === "hidden" && (s.boot_menu || "menu") === "menu"
              ? { ...o, disabled: true, label: o.label + " (needs the right flipper, above)" }
              : o))}
            onChange=${(v) => setPowerUp(s, v)} />
          <span class="small muted">${powerUp(s) === "hidden"
            ? "no menu at power-up: a short start-up screen, then the last image played (the default until one is picked); holding the right flipper on that screen opens this menu."
            : "this menu at power-up."}${powerUp(s) === "always" ? " The games' service menus cannot change it."
            : " A game written with the Service menu tab's Boot Menu and Boot Menu Timer rows ticked can change it from its service menu; the last change in any game wins, for the whole card."}</span></div>`
        : md.back_hold_ok !== false && html`
        <label class="k" for=${fid("back_hold")}>Hold BACK (s):</label>
        <div class="row wrap"><${Field} id=${fid("back_hold")} ns=${NS} k="back_hold" value=${s.back_hold} ...${num} max=${60} />
          <span class="small muted">in a game, holding the coin door's BACK (EXIT on some machines) this long restarts into this menu; 0 = off</span></div>
        ${md.menu_rows_ok ? html`
        <label class="k" for=${fid("power_up_s3")}>Boot menu:</label>
        <div class="row wrap"><${Select} id=${fid("power_up_s3")} value=${s.menu_rows ? "shown" : "always"} width=${400}
            options=${POWER_UP_OPTS.filter((o) => o.value !== "hidden")}
            onChange=${(v) => setField(NS, "menu_rows", v === "shown", { flush: true })} />
          <span class="small muted">${s.menu_rows
            ? "This menu at power-up, unless a game's operator menu turns it off or changes its countdown (its Boot Menu and Boot Menu Timer rows). Off: power-up starts the last game played. Holding SELECT on the coin door during the start-up screen still opens the menu. The last change in any game counts for the whole card."
            : "This menu at power-up. The games' service menus cannot change it."}</span></div>` : null}`}
      </div>
    <//>
    ${w.menu_network ? html`<${MbNetwork} />` : null}
    ${w.test_entry ? html`<${Box} legend="Test card">
      <${Check} ns=${NS} k="test_entry" checked=${s.test_entry} wrap
        label="Add a TEST CARD entry to the menu (the Test card tab's list, and the default PAD test card)"
        title=${w.test_clips ? TEST_ENTRY_TIP : TEST_ENTRY_TIP_S3} />
      <span class="small muted">The list is the one on the Test card tab, as it is when the card is built; it goes on the card with the games, so the card needs room for it.</span>
    <//>` : null}
    </div>
  <//>`;
}

// ------------------------------------------------------ Build / flash card
function BuildDialog({ s, w }) {
  const bf = s.bf;
  const cancel = () => call("multiboot.build_cancel");
  const canFlash = bf.can_write || bf.have_card;
  const start = () => call("multiboot.build_start");
  // Return is Start (Tk relabels the _Modal's OK), live only with a tick on
  const onEnter = okOnEnter(() => { if (bf.write || bf.flash) start(); });
  const footer = html`<${Button} kind="primary" guide="mb-start" disabled=${!(bf.write || bf.flash)} onClick=${start}>Start<//>
    <${Button} onClick=${cancel}>Cancel<//>`;
  return html`<${Modal} title="Build / flash card" onClose=${grabbed("mb-dlg-build", cancel)} cls="mb-dlg mb-dlg-build" footer=${footer}>
    <div class="stack mb-md" onKeyDown=${onEnter}>
    <${Box} legend=${"Write the " + (w.out_noun || "card")}>
      <${Check} checked=${bf.write} disabled=${!bf.can_write} wrap label=${bf.write_label}
        onChange=${(v) => call("multiboot.build_tick", "write", v)} />
      <p class="small muted mb-indent mb-p">${bf.write_detail}</p>
    <//>
    ${w.flash === false ? html`<${Box} legend=${w.flash_frame}>
      <p class="small muted mb-p wrap">${w.flash_detail}</p>
    <//>` : html`<${Box} legend=${w.flash_frame}>
      <${Check} checked=${bf.flash} disabled=${!canFlash} wrap label=${w.flash_tick}
        onChange=${(v) => call("multiboot.build_tick", "flash", v)} />
      <p class="small muted mb-indent mb-p wrap">${w.flash_detail}</p>
      ${!canFlash ? html`<p class="small muted mb-indent mb-p">There is no finished card to flash yet - build one first.</p>` : null}
    <//>`}
    </div>
  <//>`;
}

// ------------------------------------------------------ Read an SD card
function CardPickDialog({ cp }) {
  const cancel = () => call("multiboot.cardpick_cancel");
  const footer = html`<${Button} onClick=${() => call("multiboot.cardpick_refresh")}>Refresh<//>
    <${Button} kind="primary" disabled=${cp.looking || !cp.drives.length} onClick=${() => call("multiboot.cardpick_read")}>Read<//>
    <${Button} onClick=${cancel}>Cancel<//>`;
  return html`<${Modal} title="Read an SD card" onClose=${grabbed("mb-dlg-cardpick", cancel)} cls="mb-dlg mb-dlg-cardpick" footer=${footer}>
    <div class="kv mb-kv2">
      <span class="k">SD card:</span>
      ${cp.looking ? html`<span class="dim">Looking for cards…</span>`
        : cp.drives.length ? html`<${Select} value=${String(cp.picked ?? 0)}
            options=${cp.drives.map((d, i) => ({ value: String(i), label: d }))}
            onChange=${(v) => call("multiboot.cardpick_pick", Number(v))} />`
        : html`<span class="dim">No SD card found - connect the card and press Refresh</span>`}
      ${cp.why ? html`<span></span><span class="small muted">${cp.why}</span>` : null}
      <span class="k">Read:</span>
      <div class="stack">
        ${[["menu", cp.menu_text], ["whole", cp.whole_text]].filter(([, label]) => label).map(([v, label]) => html`<label class="chk wrap-ok">
          <input type="radio" name="mb-cp-mode" value=${v} checked=${cp.mode === v}
            onChange=${(e) => e.target.checked && call("multiboot.cardpick_pick", null, v)} />
          <span>${label}</span></label>`)}
      </div>
    </div>
  <//>`;
}

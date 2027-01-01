// The frame around every tab: top bar, rail, status bar, log drawer,
// the manufacturer picker, banners, toasts and the dialog host.

import { html, copyText, useEffect, useLayoutEffect, useRef, useState, Icon, Button, Chip, Check, Select, openMenu, cx, fmtClock, tip, Empty, Spinner, Progress, mediaUrl }
  from "./core/ui.js";
import { Component } from "./vendor/preact-htm.js";
import { useNs, useLog, useConnected, useEvent, state } from "./core/store.js";
import { call, onCallError } from "./core/rpc.js";
import { DialogHost, openDialog } from "./core/dialogs.js";
import { askAgent } from "./core/ask_agent.js";
import { dismissPageBoot } from "./core/pageboot.js";
import { dur, enterPage, keepLeaving, still, EASE_OUT } from "./core/motion.js";
import { applyTheme } from "./core/theme.js";
import { places, glide } from "./core/listmove.js";
import { MoveList } from "./core/movelist.js";
import { loadCss } from "./core/loadcss.js";
import { Light } from "./core/lamp.js";
import { DockBar } from "./core/dockbar.js";
import { useRailMark } from "./core/railmark.js";
import { tabLock } from "./core/locks.js";
import { ShowMe, startShowMe } from "./core/walk.js";
import { canWalk, tabFor } from "./core/walk_steps.js";
import { setLanguage } from "./core/i18n.js";
import { FindBox, useFindKey } from "./core/find.js";
import { refresh, refreshKey, useRefreshing } from "./core/refresh.js";
import { useNavHistory } from "./core/navhistory.js";
import { growPage } from "./core/morph.js";
import { TabSkeleton } from "./core/skeleton.js";
import { Spike3KeyGuide } from "./core/spike3_guide.js";
import { ButtonsNeed } from "./core/buttons_need.js";
import { CabinetArt } from "./core/press_art.js";
import { HighScores } from "./core/high_scores.js";
import { isPaged, openPlace, pageState } from "./core/subpages.js";
import { MachCloud } from "./core/machine_cloud.js";
import { DmdReveal } from "./core/dmd.js";
import { CardPicture } from "./core/cardpicture.js";
import { SendPicture } from "./core/sendpicture.js";
import { CardTip, showsTip } from "./core/cardtip.js";
import { AgentPanel, AgentBtn, agentSpace } from "./agent_panel.js";
import { AgentMotion, RailNews, useNews } from "./core/agentmark.js";
import { MachSlide, StockMachines, NetPanel, CardLine, slideWidth, VIEWS, viewIn } from "./machines_extra.js";
// The app-wide windows (Tips, Preview features, disk space, the Project
// menu's windows) register themselves on import; ShellxOverlays draws the
// progress windows the shellx service drives (docs/plans/web_ui_tabs/shellx.md).
import { ShellxOverlays } from "./shellx_dialogs.js";
import "./shellx_history.js";
import "./shellx_agent.js";     // the gear > AI agents > Connect an agent
import { CustomGames } from "./custom_games.js";
import { PowerButton, PowerLine, OwnMachines, addByName, powerMenu } from "./power.js";    // PAD-2601
import { RulesChip, rulesMenu } from "./rules.js";    // PAD-2777
import { ServiceChip, serviceMenu } from "./machine_service.js";                              // PAD-2716
import "./shellx_compare.js";   // Project > Compare projects
import "./machine_report.js";   // My machines > Plays and coins report
import "./shellx_reel.js";      // Retheme map > Share reel
import "./shellx_apron.js";     // Project > Apron cards
import "./shellx_translite.js"; // Project > Translite
// The Build / flash dialog floats over any tab (Write, and Multi-boot's
// Build / flash card...), so opening it no longer switches tabs.
import { WriteOverlays } from "./tabs/write_dialogs.js";
// The Fonts tool window floats over any tab: Text and Images (Fonts...) open it.  The
// scenes are a tab of their own (tabs/scenes.js, PAD-251).
import { FontsWindow } from "./tabs/text_fonts.js";

// ------------------------------------------------------------------ zoom
let currentZoom = 1;
// PAD-2194 (Ben): the left menu's right edge drags like the log's top edge -
// narrow it past RAIL_MIN_BELOW and it folds to its icons, wider sets its
// width.  Kept between launches; until it is dragged, a narrow window still
// folds it by itself (w-rail).
const RAIL_KEY = "pad.rail";                    // {"min": bool, "w": px}
const RAIL_W = 208, RAIL_W_MIN = 160, RAIL_W_MAX = 360, RAIL_MIN_BELOW = 120;
let railPref = (() => { try { return JSON.parse(localStorage.getItem(RAIL_KEY) || "null"); } catch (e) { return null; } })();
function setRailPref(p) {
  railPref = p;
  try { localStorage.setItem(RAIL_KEY, JSON.stringify(p)); } catch (e) { /* private mode */ }
  applyBreakpoints();
}
export function applyBreakpoints() {
  const win = window.innerWidth / currentZoom, h = window.innerHeight / currentZoom;
  const w = win - agentSpace(win);        // PAD-2632: the tabs are laid out in what the agent panel leaves
  const cl = document.documentElement.classList;
  const folds = cl.contains("w-rail") !== (railPref ? !!railPref.min : w < 1180);
  const nav = folds && zoomed ? document.querySelector("nav.rail") : null, was = nav && places(nav);
  const ms = nav && !document.hidden ? dur("--dur-slow") : 0;
  if (nav) cl.toggle("rail-moving", ms > 0);     // on before the width changes, or there is nothing to ease from
  cl.toggle("w-rail", railPref ? !!railPref.min : w < 1180);
  // PAD-2194: the width the user dragged the menu to (folded: w-rail's own)
  const rw = railPref && !railPref.min && railPref.w ? Math.max(RAIL_W_MIN, Math.min(RAIL_W_MAX, railPref.w)) : 0;
  if (rw) document.documentElement.style.setProperty("--rail-w", rw + "px");
  else document.documentElement.style.removeProperty("--rail-w");
  cl.toggle("w-stack", w < 1020);
  cl.toggle("h-short", h < 700);
  // the tab stylesheets' breakpoints (css/tabs/*.css "html.bp-N ...")
  for (const n of [640, 700, 720, 760, 860, 900, 1020, 1100, 1180, 1240, 1250, 1280, 1400, 1500]) cl.toggle("bp-" + n, w < n);
  for (const n of [700, 760, 900]) cl.toggle("bph-" + n, h < n);   // PAD-2065: 900, a laptop at 125%
  if (ms) foldRail(nav, was, ms);
}
// PAD-2471: the menu folds to its icons and back (app.css html.rail-moving). Only the fold itself eases: a drag of the
// menu's edge follows the pointer. The rows glide where a group's name gives way to a line.
let zoomed = false;              // the page has its zoom: a fold before that is the page still being laid out
let folding = 0;
function foldRail(nav, was, ms) {
  clearTimeout(folding);
  glide(was, nav, { ms, easing: EASE_OUT });
  folding = setTimeout(() => document.documentElement.classList.remove("rail-moving"), ms + 40);
}
window.addEventListener("resize", applyBreakpoints);
export function applyZoom(z) {
  const zoom = Math.max(0.6, Math.min(2, Number(z) || 1));
  currentZoom = zoom;
  document.documentElement.style.zoom = String(zoom);
  applyBreakpoints();
  zoomed = true;
}
const ZOOMS = [0.67, 0.75, 0.8, 0.9, 1, 1.1, 1.25, 1.5, 1.75, 2];
// The step asked for last: the wheel can ask again before Python's answer
// has come back into state.shell, and a step from the stale zoom would
// repeat the one just taken.
let asked = null;
export function stepZoom(dir) {
  const fresh = asked && Date.now() - asked.at < 1500;
  const cur = fresh ? asked.zoom : Number((state.shell && state.shell.zoom) || 1);
  let next = cur;
  if (dir === 0) next = 1;
  else if (dir > 0) next = ZOOMS.find((z) => z > cur + 0.001) || cur;
  else next = [...ZOOMS].reverse().find((z) => z < cur - 0.001) || cur;
  asked = { zoom: next, at: Date.now() };
  if (Math.abs(next - cur) > 0.001 || dir === 0) call("shell.zoom", next);
}
// Ctrl (or Cmd) + the mouse wheel steps the zoom like Ctrl +/- (PAD-766).
// A wheel notch is one step; a touchpad's small pinch deltas add up to one.
// A view with a zoom of its own (the Scenes picture) takes the wheel first
// and calls preventDefault, so the page stays as it is there.
let wheelSum = 0, wheelAt = 0;
export function onZoomWheel(e) {
  if (!(e.ctrlKey || e.metaKey) || e.defaultPrevented) return;
  e.preventDefault();
  const d = e.deltaMode === 1 ? e.deltaY * 33 : e.deltaMode === 2 ? e.deltaY * 100 : e.deltaY;
  if (!d) return;
  const now = Date.now();
  if (now - wheelAt > 400 || Math.sign(d) !== Math.sign(wheelSum)) wheelSum = 0;
  wheelAt = now;
  wheelSum += d;
  if (Math.abs(wheelSum) < 50) return;
  stepZoom(wheelSum < 0 ? 1 : -1);
  wheelSum = 0;
}

// ----------------------------------------------------------------- tabs
const loaded = new Map();          // ns -> component | "error"
loadCss("/static/css/tabs/shellx.css");
function TabHost({ ns }) {
  const [, force] = useState(0);
  const tabState = useNs(ns);
  const { tabs } = useNs("shell");
  useEffect(() => {
    if (!ns || loaded.has(ns)) return;
    import("./tabs/" + ns + ".js").then(async (mod) => {
      // the skeleton gives way to a styled page, never a bare one; a slow stylesheet holds it half a second at most
      if (mod.css) await Promise.race([loadCss("/static/css/tabs/" + ns + ".css"), new Promise((ok) => setTimeout(ok, 500))]);
      loaded.set(ns, mod.default);
      force((n) => n + 1);
    }).catch((err) => {
      console.error(err);
      loaded.set(ns, "error");
      force((n) => n + 1);
    });
  }, [ns]);
  // PAD-2294: a tab that is switched to, or one of its own pages (Play options, Network), fades in and rises into place.
  // A tab still loading comes in as its skeleton; the page that takes over carries on from there, never from blank.
  const ready = !!(tabState.placeholder || loaded.get(ns));
  const at = ns ? ns + "/" + (tabState.sub || "") : "";
  const was = useRef({});
  useLayoutEffect(() => {
    const old = was.current;
    const now = was.current = { ns, at, ready, anim: old.anim };
    if (!at || !old.at) return;
    const takesOver = old.ns === ns && !old.ready;
    if (takesOver ? !ready || !old.anim : at === old.at) return;
    now.anim = enterPage(document.querySelector("main.main > .page, main.main > .cpd-shell"));
    if (takesOver && now.anim) now.anim.currentTime = old.anim.currentTime;
  }, [at, ready]);
  // the starting screen's ball stays until the first tab has something to show
  useEffect(() => { if (!ns || tabState.placeholder || loaded.get(ns)) dismissPageBoot(); });
  if (!ns) return html`<div class="page"><${Empty} title="Nothing to show" icon="info">This manufacturer has no tabs.<//></div>`;
  const C = loaded.get(ns);
  if (tabState.placeholder) {
    return html`<div class="page"><${Empty} title=${"This tab is not ready"} icon="warn">${tabState.placeholder}<//></div>`;
  }
  if (!C) return html`<${TabSkeleton} key=${ns} ns=${ns} title=${((tabs || []).find((t) => t.ns === ns) || {}).label} />`;
  if (C === "error") return html`<div class="page"><${Empty} title="This tab could not load" icon="error">The details are in the session log.<//></div>`;
  return html`<${C} key=${ns} />`;
}

// ---------------------------------------------------------------- menus
// Core openMenu places a submenu at its parent row's right edge, clamped to
// innerWidth - 240, never flipped, and moves no focus into it; and it mixes
// the zoomed rects (getBoundingClientRect, innerWidth: window px) with
// unzoomed style px, so at 125 % the gear menu opens off the window (core
// requests 7, 8 and 10, docs/plans/web_ui_tabs/shellx.md).  Until core does
// it, the menus this file opens place themselves in window px and write
// style px (÷ the zoom, measured as rect width / offsetWidth), fit their
// submenus (right of the parent menu when there is room, else left of it,
// the top kept in the window) and walk like Tk's menus from the keyboard
// (Up / Down within a menu, Right / Enter into a cascade, Left back).
const zoomOf = (el, r) => (el.offsetWidth ? r.width / el.offsetWidth : 1) || 1;
function placeMenu(m, ar, align) {
  const r = m.getBoundingClientRect();
  if (!r.width) return;
  const k = zoomOf(m, r), W = window.innerWidth, H = window.innerHeight;
  let x = align === "right" ? ar.right - r.width : ar.left;
  let y = ar.bottom + 4 * k;
  x = Math.max(8, Math.min(W - r.width - 8, x));
  if (y + r.height > H - 8) y = Math.max(8, ar.top - r.height - 4 * k);
  m.style.left = (x / k) + "px";
  m.style.top = (y / k) + "px";
}
function fitSubmenu(sub, row) {
  const outer = sub.parentElement && sub.parentElement.closest(".menu");
  if (!outer) return;
  const s = sub.getBoundingClientRect(), o = outer.getBoundingClientRect();
  if (!s.width) return;
  const k = zoomOf(sub, s), W = window.innerWidth, H = window.innerHeight;
  let left = s.left;
  // level with its row (the menu's 6 px padding above the first entry)
  let top = row && outer.contains(row) ? row.getBoundingClientRect().top - 6 * k : s.top;
  if ((s.left < o.right - 1 && s.right > o.left + 1) || s.right > W - 8 || s.left < 8) {
    left = o.right + 2;
    if (left + s.width > W - 8) left = o.left - s.width - 2;
    if (left < 8) left = Math.max(8, W - 8 - s.width);
  }
  if (top + s.height > H - 8) top = Math.max(8, H - 8 - s.height);
  if (top < 8) top = 8;
  if (Math.abs(left - s.left) > 0.5) sub.style.left = (left / k) + "px";
  if (Math.abs(top - s.top) > 0.5) sub.style.top = (top / k) + "px";
}

function menuKeys(e, host) {
  const btn = e.target && e.target.closest ? e.target.closest("button.mi") : null;
  if (!btn || !host.contains(btn)) return;
  const level = btn.parentElement;
  const rows = [...level.children].filter((c) => c.matches("button.mi:not(:disabled)"));
  const i = rows.indexOf(btn);
  if (e.key === "ArrowDown" || e.key === "ArrowUp") {
    e.preventDefault();
    if (!rows.length) return;
    const n = rows.length;
    rows[(i < 0 ? 0 : i + (e.key === "ArrowDown" ? 1 : n - 1)) % n].focus();
  } else if (btn.getAttribute("aria-haspopup") && (e.key === "ArrowRight" || e.key === "Enter")) {
    // core opens the cascade (ArrowRight / the click); focus goes into it
    host._sxParent = btn;
    setTimeout(() => {
      const sub = host.querySelector(".menu .menu");
      const first = sub && sub.querySelector("button.mi:not(:disabled)");
      if (first) first.focus();
    }, 0);
  } else if (e.key === "ArrowLeft" && level.parentElement && level.parentElement.closest(".menu")) {
    e.preventDefault();
    if (host._sxParent && host.contains(host._sxParent)) host._sxParent.focus();
  }
}

export function openShellMenu(anchor, items, opts = {}) {
  const ar = anchor.getBoundingClientRect ? anchor.getBoundingClientRect()
    : { left: anchor.x, right: anchor.x, top: anchor.y, bottom: anchor.y };
  openMenu(anchor, items, opts);
  const menus = document.querySelectorAll("body > div > .menu");
  const m = menus.length ? menus[menus.length - 1] : null;
  const host = m ? m.parentElement : null;
  if (!host) return;
  host.classList.add("sx-menuhost");
  placeMenu(m, ar, opts.align || "left");
  // the cascade row a submenu belongs to: the one last pointed at or keyed
  host.addEventListener("mouseover", (e) => {
    const row = e.target && e.target.closest ? e.target.closest("button.mi[aria-haspopup]") : null;
    if (row && row.parentElement === m) host._sxParent = row;
  });
  const fit = () => host.querySelectorAll(".menu .menu").forEach((sub) => fitSubmenu(sub, host._sxParent));
  if (typeof MutationObserver !== "undefined") {
    new MutationObserver(fit).observe(host, { childList: true, subtree: true, attributes: true, attributeFilter: ["style"] });
  }
  host.addEventListener("keydown", (e) => menuKeys(e, host));
  fit();
}

// A menu level with a check column: every plain row gets the (empty) column
// too, so the labels line up as in Tk's menus.
function alignChecks(items) {
  if (!items.some((it) => it && it.checked != null)) return items;
  return items.map((it) => (it && !it.sep && !it.header && !it.submenu && it.checked == null
    ? { ...it, checked: false } : it));
}

// --------------------------------------------------------------- top bar
// The Project menu (Tk _build_project_menu): every entry is off while a run
// is in flight; Save / Save as / Properties / Change history / Relink / Export / Import need
// a project folder and a manufacturer.  "Recent projects" is a cascade of
// the last 8 ("name    (path)", one disabled "(nothing yet)" when empty).
// The gaps are no-break spaces, which HTML does not collapse.
const GAP2 = "\u00a0\u00a0", GAP4 = GAP2 + GAP2;
export function projectMenuItems(shell) {
  const running = !!shell.running;
  const recents = (shell.recent_projects || []).filter((r) => r && r.folder);
  const teamNews = (state.shellx || {}).team_news || 0;
  const proj = shell.project || {};
  const have = !!(proj.folder && shell.mfr);
  const base = (f) => (f || "").replace(/[\\/]+$/, "").split(/[\\/]/).pop() || f;
  return [
    { label: "New project…", disabled: running, onClick: () => call("ui.call_back", "on_new_project") },
    { label: "Open project…", disabled: running, onClick: () => call("ui.call_back", "on_load_project") },
    // PAD-1942: back to no project, for work that needs none (Emulate, Key Server, Visual Pinball)
    { label: "Close project", disabled: running || !proj.folder, onClick: () => call("ui.call_back", "on_close_project"),
      title: { head: "Close project", lines: [["Click", "save this project and close it. Emulate, Key Server and Visual Pinball still work; tabs that change the game stay locked until you open or make a project"]] } },
    { sep: true },
    { label: "Save project", disabled: running || !have, onClick: () => call("ui.call_back", "on_save_project") },
    { label: "Save project as…" + GAP2 + "(fork)", disabled: running || !have, onClick: () => call("ui.call_back", "on_save_project_as") },
    { sep: true },
    { label: "Recent projects", submenu: recents.length ? recents.slice(0, 8).map((r) => ({
      label: base(r.folder) + GAP4 + "(" + r.folder + ")", disabled: running,
      title: r.caption || undefined, onClick: () => call("ui.call_back", "on_open_recent_project", r.folder) }))
      : [{ label: "(nothing yet)", disabled: true }] },
    { label: "Projects…", disabled: running, onClick: () => call("ui.call_back", "on_open_project_manager") },
    { sep: true },
    { label: "Properties…", disabled: running || !have, onClick: () => call("ui.call_back", "on_project_properties") },
    { label: "Change history…", disabled: running || !have, onClick: () => call("shellx.change_history") },
    // PAD-2430: random clips, music modes, everything, each with its folder
    { label: "File locations…", disabled: running || !have, onClick: () => openDialog("project_files"),
      title: { head: "File locations", lines: ["Shows where every file you added to this project is stored: replacements, random clips, music modes and the rest."] } },
    { label: "Relink moved files…", disabled: running || !have, onClick: () => call("ui.call_back", "on_relink_project") },
    { label: "Compare projects…", disabled: running || !have, onClick: () => openDialog("project_compare"),
      title: { head: "Compare projects", lines: ["Shows how this project differs from another project of the same game.", "Comparing changes nothing. You can then bring the changes you want from the other project into this one."] } },
    { label: "Apron cards…", disabled: running || !have, onClick: () => openDialog("apron_cards"),
      title: { head: "Apron cards", lines: ["Makes the two printed cards beside the flippers: the rules on the left, the price and the scores to beat on the right.", "Saves a PDF at the real card size, with cut marks."] } },
    { label: "Translite…", disabled: running || !have, onClick: () => openDialog("translite"),
      title: { head: "Translite", lines: ["Makes the art for the backbox glass from your picture, title and logo.", "Saves a PDF at the real size of the glass, for a print shop."] } },
    // PAD-1015: every replacement file in one folder, and back onto a fresh extract
    // PAD-2073: a backup of the whole project, put back in full on a fresh extract
    { label: "Export replacements / backup modpack…", disabled: running || !have, onClick: () => openDialog("project_export_files"),
      title: { head: "Export replacements / backup modpack", lines: ["Copies this whole project into one folder: every setting, feature and mode, and every video, sound and picture of your own.", "Import puts it all back on a fresh extract of the same game."] } },
    { label: "Import replacements / backup modpack…", disabled: running || !have, onClick: () => call("shellx.import_replacements"),
      title: { head: "Import replacements / backup modpack", lines: ["Rebuilds a project from an export: pick the replacements.json in its folder.", "Every setting, feature, mode and file in it goes on this project."] } },
    // PAD-1236: several PCs on one project, each person's parts shared through one synced folder
    { label: "Team…" + (teamNews ? GAP2 + "(" + teamNews + " new)" : ""), disabled: running || !have, onClick: () => openDialog("project_team"),
      title: { head: "Team", lines: [["Click", "work on this project with other people on their own PCs: each person owns parts (videos, scenes, sounds...), shares them through one synced folder, and gets the others'"]] } },
    // PAD-576: here rather than a top-bar button, where it pulled the eye from the rest of the app
    { sep: true },
    { label: "Reset…", disabled: running || !have || shell.view !== "mfr", onClick: () => openDialog("reset"),
      title: { head: "Reset this project", lines: [["Click", "put images, videos, sounds, text, fonts, scenes, colors, modes or remote access back as extracted, or everything at once"]] } },
  ];
}
// The bar's one switcher: the manufacturer and era as its first row's cascade, then the project's own entries.
function projectMenu(anchor, shell) {
  const mfr = shell.view === "mfr" && shell.mfr;
  openShellMenu(anchor, [...(mfr ? [{ label: mfr.eras && mfr.eras.length > 1 ? "Switch manufacturer or era" : "Switch manufacturer",
    submenu: eraItems(shell) }, { sep: true }] : []), ...projectMenuItems(shell)]);
}

function eraItems(shell) {
  const mfr = shell.mfr || {};
  const items = [];
  if (mfr.eras && mfr.eras.length > 1) {
    items.push({ header: mfr.display });
    for (const e of mfr.eras) {
      items.push({ label: e.label + (e.flag ? "  " + e.flag : ""), checked: e.key === mfr.era,
        disabled: shell.running, onClick: () => call("ui.set_era", e.key) });
    }
    items.push({ sep: true });
  }
  // every manufacturer, one click away (this replaced the header's Home
  // button: the picker page is only the FIRST launch's landing page now)
  const locked = shell.running || shell.back_enabled === false;
  items.push({ header: "Manufacturer" });
  for (const m of shell.mfrs || []) {
    items.push({ label: m.display + (m.badge ? "  " + m.badge : ""), checked: m.key === mfr.key,
      disabled: locked, onClick: () => { if (m.key !== mfr.key) call("ui.pick_manufacturer", m.key); } });
  }
  items.push({ sep: true });
  items.push({ label: "My machines and manufacturers…", icon: "home", disabled: locked,
    onClick: () => call("ui.back_to_picker") });
  return items;
}

// The gear menu's prerequisite line (Tk _prereq_menu_summary): the live
// status, counted from what the probes reported.
export function prereqSummary(rows) {
  if (!rows.length) return ["Prerequisites: none for this view", false];
  const missing = rows.filter((r) => r.state === "missing").length;
  if (rows.some((r) => r.state === "checking")) return ["Prerequisites: checking…", missing > 0];
  if (missing) return ["Prerequisites: " + missing + " missing ✗", true];
  return ["Prerequisites: all " + rows.length + " ready ✓", false];
}

// The gear menu (Tk _build_settings_menu).  The shellx service publishes
// the items (shell.settings_items, Tk's cascades as `submenu`) and answers
// them (ui.settings_action); Appearance and Zoom are the page's own, where
// Tk had its theme toggle.  The prerequisites cascade's LABEL is the live
// summary, as in Tk.
// Tk labels space things out ("Manage disk space…   ⚠ 1.2 GB"); HTML would
// collapse the run to one space.
const keepGaps = (t) => String(t == null ? "" : t).replace(/ {2,}/g, (m) => "\u00a0".repeat(m.length));
export const MOD = /Mac|iPhone|iPad/.test(navigator.platform || "") ? "⌘" : "Ctrl";
// PAD-2311: the top bar's Getting started button can be hidden, here or on its page
const GS_IN_BAR = "Show Getting started in the top bar";
const gsInBar = (sx) => ((sx || {}).getting_started || {}).in_bar !== false;
export function settingsMenuItems(shell) {
  const zoom = Number(shell.zoom || 1);
  const theme = shell.theme || "dark";
  const all = shell.settings_items || [];
  const rows = shell.prereqs || [];
  const [summary, anyMissing] = prereqSummary(rows);
  let i = 0;
  const lead = [];
  while (i < all.length && all[i].dot) lead.push(all[i++]);
  if (lead.length && all[i] && all[i].sep) i++;
  const item = (it) => it.sep ? { sep: true }
    : it.header ? { header: it.header }
    : it.submenu ? { guide: it.prereq_summary ? "prereqs" : undefined, label: it.prereq_summary ? summary : it.label, icon: it.icon, disabled: !!it.disabled,
                     submenu: alignChecks(it.submenu.map(item)) }
    : ({ label: keepGaps(anyMissing && it.label_missing ? it.label_missing : it.label),
         // PAD-2229: the row a gear dot is about wears the same dot (red = the update, amber = disk space)
         mark: it.dot ? "err" : it.warn ? "warn" : undefined,
         checked: it.checked, title: it.title, icon: it.icon,
         disabled: !!(it.disabled || (it.needs_idle && shell.running) || (it.needs_prereqs && !rows.length)),
         onClick: () => call("ui.settings_action", it.id, ...(it.args || [])) });
  // PAD-844: no ✓ at this level (shellx keeps every switch in a submenu);
  // should one come back, its whole level still lines up
  return alignChecks([
    ...lead.map(item),
    ...(lead.length ? [{ sep: true }] : []),
    { label: "Appearance", icon: "palette", submenu: [
      { label: "Dark", icon: "moon", checked: theme === "dark", onClick: () => call("ui.set_theme", "dark") },
      { label: "Light", icon: "sun", checked: theme === "light", onClick: () => call("ui.set_theme", "light") },
      { label: "Match the system", icon: "contrast", checked: theme === "system", onClick: () => call("ui.set_theme", "system") },
      { sep: true },
      { label: "Always show button names in the top bar", icon: "text", checked: !!(state.shellx || {}).bar_names,
        onClick: () => call("shellx.top_bar_names", !(state.shellx || {}).bar_names) },
      { label: GS_IN_BAR, icon: "play", checked: gsInBar(state.shellx), onClick: () => call("shellx.getting_started_in_bar", !gsInBar(state.shellx)) },
      { sep: true },
      { label: "Screensaver after 10 minutes", icon: "clock", checked: (state.shellx || {}).screensaver === true,
        title: "Shows a pinball table playing itself when nobody has touched the app for 10 minutes. Any key or the mouse brings the app back. On by default.",
        onClick: () => call("shellx.screensaver", (state.shellx || {}).screensaver !== true) },
      { label: "Show the screensaver now", icon: "monitor", checked: false, onClick: () => import("./arcade/saver.js").then((m) => m.showSaver()) },
    ] },
    { label: "Language", icon: "globe", submenu: languageItems(shell) },
    { label: "Zoom (" + Math.round(zoom * 100) + "%)", icon: "search", submenu: [
      { label: "Zoom in", icon: "zoomin", kbd: MOD + " + / " + MOD + " wheel up", onClick: () => stepZoom(1) },
      { label: "Zoom out", icon: "zoomout", kbd: MOD + " − / " + MOD + " wheel down", onClick: () => stepZoom(-1) },
      { label: "Actual size", icon: "fit", kbd: MOD + " 0", onClick: () => stepZoom(0) },
    ] },
    { sep: true },
    ...all.slice(i).map(item),
    // PAD-2541: a small extra for whoever finds it, so it stays under everything else
    { sep: true },
    { label: "Play mini-game", icon: "playfield", title: "A small pinball game with a new made-up table every time. The arrow keys are the flippers.",
      onClick: () => import("./arcade/game.js").then((m) => m.openPinball()) },
  ]);
}
// PAD-458: each language by its own name, so it can be found from any of them
export function languageItems(shell) {
  return (shell.languages || [["en", "English (US)", "EN-US"]]).map(([code, name]) => (
    { label: name, checked: (shell.lang || "en") === code, onClick: () => call("ui.set_language", code) }));
}

function settingsMenu(anchor, shell) {
  openShellMenu(anchor, settingsMenuItems(shell), { align: "right" });
}

// PAD-2311: when the bar's buttons are wider than the window, it lets go of words one step at a time (shellx.css
// ".topbar[data-tight~=...]"), least needed first, so the gear is never pushed off the edge.  Getting started keeps
// its words at every step: a user told to open it has to be able to find it.
const TIGHT_STEPS = 5;
// PAD-2287: a Fold's name may be sliding out or in while this measures, so the names are left out of the sum. A name
// slides out under the pointer when the widest fits (data-room 1); one is held out when two fit (2).  A long project
// name is cut short for that, the gaps close up, then the version number goes; nothing else gives way.
// With "Always show button names" on (data-names) every name that fits stays out, in this order; the rest stay icons
// (their tooltips say the name).
const NAMES_FIRST = [".sx-mach-open", ".sx-cg-open", ".sx-don-btn", ".sx-discord-btn", ".sx-rep-btn"];
function fitTopBar(bar) {
  const gap = bar.querySelector(":scope > .grow"), names = [...bar.querySelectorAll(".sx-fold-in")];
  const spare = () => bar.clientWidth - bar.scrollWidth + (gap ? gap.offsetWidth : 0) + names.reduce((n, e) => n + e.parentElement.offsetWidth, 0);
  const always = !!bar.dataset.names, all = names.reduce((n, e) => n + e.scrollWidth, 0);
  const widest = (list) => { const w = list.map((e) => e.scrollWidth).sort((a, b) => b - a); return [w[0] || 0, (w[0] || 0) + (w[1] || 0)]; };
  let [one, two] = widest(names);
  let on = "";
  bar.dataset.tight = on;
  for (let i = 1; i <= TIGHT_STEPS && spare() < (always && i <= 3 ? all : i === 1 ? two : i <= 3 ? one : 0); i++) bar.dataset.tight = on += " " + i;
  let left = spare();
  const slide = [...names];
  for (const e of names) delete e.closest(".sx-fold").dataset.out;
  if (always) for (const sel of NAMES_FIRST) {
    const b = bar.querySelector(sel), e = b && b.querySelector(".sx-fold-in");
    if (!e || e.scrollWidth > left) continue;
    left -= e.scrollWidth;
    b.dataset.out = "1";
    slide.splice(slide.indexOf(e), 1);
  }
  [one, two] = widest(slide);
  bar.dataset.room = left >= two ? "2" : left >= one ? "1" : "";
}

// PAD-2287 (David: "it feels far too cluttered"): a top-bar button that is only its icon until it is pointed at or
// tabbed to; then its name slides out.  The tooltip says the name
// too, for a window with no room for it.  `side` "start" puts the name before the icon: the buttons right of the bar's
// gap grow to the left, so the icon stays under the pointer.  `show` holds the name out.
// `more` slides out after the name; `mark` sits on the icon's corner.
function Fold({ icon, text, label, tipText, onClick, cls = "", side = "end", show, pressed, badge, more, mark }) {
  const name = html`<span class="sx-fold-name"><span class="sx-fold-in"><span>${text}</span>${more}</span></span>`;
  return html`<button type="button" class=${cx("btn ghost sm sx-fold", side, cls, show && "show", pressed && "on")} onClick=${onClick}
    aria-pressed=${pressed == null ? undefined : pressed ? "true" : "false"} ...${tip({ head: text, lines: [tipText] })} aria-label=${label}>
    ${side === "start" ? name : null}<${Icon} name=${icon} />${mark}${side === "start" ? null : name}
    ${badge ? html`<span class="sx-cg-new">${badge}</span>` : null}</button>`;
}

// Showcase (PAD-2287): its name slides out by itself for a few seconds when a game someone sent arrives.
function ShowcaseBtn({ games }) {
  const g = games || {}, fresh = g.fresh || 0, was = useRef(0);
  const [show, setShow] = useState(false);
  useEffect(() => {
    const more = fresh > was.current;
    was.current = fresh;
    if (!more) { if (!fresh) setShow(false); return; }
    setShow(true);
    const id = setTimeout(() => setShow(false), 6000);
    return () => clearTimeout(id);
  }, [fresh]);
  return html`<${Fold} icon="shelf" text="Showcase" label="Showcase" cls="sx-cg-open" pressed=${!!g.open} show=${show || !!g.open} badge=${fresh}
    onClick=${() => call(g.open ? "shellx.games_close" : "shellx.games_open")}
    tipText="Games people made: the ones you got, yours, and the ones their creators share." />`;
}

// PAD-2229: the gear's tooltip says what each lit dot means (the dots let the pointer through to the gear, so a
// tooltip of their own never showed).  PAD-2310: each line starts with the dot itself, drawn, not named.  The menu row it is about wears the same dot.
export function gearTip(dots) {
  const lines = [];
  if (dots.update) lines.push({ dot: "err", say: "An update is ready. Pick it at the top of the menu." });
  if (dots.warn) lines.push({ dot: "warn", say: "Disk space needs a look. Pick Manage disk space in the menu." });
  return lines.length ? { head: "Settings", lines } : "Settings";
}

// A top-bar icon button with an accessible name (the label is also its
// tooltip).
function IconBtn({ icon, label, onClick, disabled, cls = "", title }) {
  return html`<button type="button" class=${cx("btn ghost sm icon", cls)} disabled=${!!disabled} onClick=${onClick}
    ...${tip(title || label)} aria-label=${label}><${Icon} name=${icon} /></button>`;
}

// PAD-2819: a window that stopped responding, loaded again (core/refresh.js)
function RefreshBtn() {
  const on = useRefreshing();
  return html`<${IconBtn} icon="refresh" label="Refresh" cls=${cx("sx-refresh", on && "on")} onClick=${refresh}
    title=${{ head: "Refresh", lines: ["Loads this window again when it stops responding. Your project and your changes stay. An open dialog closes.", [MOD + "+R", "or F5"]] }} />`;
}

// Find anything's menu actions (PAD-2546): the project menu, the gear's, and the top bar's own buttons
function findMenus(shell) {
  const sx = state.shellx || {}, working = shell.view === "mfr";
  return [
    { path: ["Project"], items: projectMenuItems(shell) },
    { path: ["Settings"], items: settingsMenuItems(shell) },
    { path: [], items: [
      { label: "My machines", onClick: () => call("shellx.machines_open") },
      { label: "Showcase", onClick: () => call("shellx.games_open") },
      { label: "Getting started", onClick: () => call("shellx.getting_started_open") },
      ...(working ? [{ label: "Tips for this tab", onClick: () => openDialog("tips") }] : []),
      { label: "Search the help", onClick: () => openDialog("tips", { find: true }) },
      ...((state.agentpanel || {}).enabled ? [{ label: "Ask your agent", onClick: () => askAgent("") }] : []),
      { label: "Refresh", onClick: refresh },
      { label: "Report a problem", onClick: () => openDialog("report") },
      { label: "Join our Discord", onClick: () => call("shellx.open_discord") },
      ...(sx.donations ? [{ label: "Donate to an animal shelter", onClick: () => openDialog("donations") }] : [])] },
  ];
}

function TopBar({ shell, onFind }) {
  const mfr = shell.mfr;
  const proj = shell.project || {};
  const eraLabel = mfr && mfr.eras && mfr.eras.length > 1 ? (mfr.eras.find((e) => e.key === mfr.era) || mfr.eras[0]).label : null;
  const upd = shell.update;
  const sx = useNs("shellx");
  const working = shell.view === "mfr";
  const gsOpen = !!(sx.getting_started && sx.getting_started.open);
  const machOpen = !!(sx.machines && sx.machines.open);
  const dots = shell.gear_dots || {};
  const connectedNow = useConnected();
  const [connected, setShown] = useState(true);
  useEffect(() => {
    if (connectedNow) { setShown(true); return; }
    const id = setTimeout(() => setShown(false), 2500);
    return () => clearTimeout(id);
  }, [connectedNow]);
  // the bar and what is in it: a translation or a longer project name changes a button, not the bar
  const bar = useRef(null);
  useLayoutEffect(() => {
    const el = bar.current;
    fitTopBar(el);
    const ro = new ResizeObserver(() => fitTopBar(el));
    for (const n of [el, ...el.children]) ro.observe(n);
    return () => ro.disconnect();
  });
  // My machines first, then one switcher for the project and the manufacturer it is for (David, PAD-2287)
  const pyChanged = shell.dev_py_changed || [];
  return html`<header class="topbar" ref=${bar} data-names=${sx.bar_names ? "1" : undefined}>
    ${(() => {
      // Simon (2026-12-13): "I struggle to 'see' the top menu ... I didn't even know My Machines existed". It is
      // the bar's first button (David, PAD-2287), in the accent, with a lit dot when a machine is on. Its name and
      // how many are on slide out like the other buttons' names, and stay out while the panel is open.
      const mm = sx.machines || {};
      const nOn = Object.values(mm.online || {}).filter((v) => v === true).length;
      return html`<span class="sx-mach-wrap"><${Fold} icon="sd" cls="sx-mach-open sx-mach-lead" text="My machines" label="My machines"
        pressed=${machOpen} show=${machOpen} badge=${mm.newer_count} tipText=${MACH.header(mm).lines[0]}
        onClick=${() => { MachHint.done(); call(machOpen ? "shellx.machines_close" : "shellx.machines_open"); }}
        mark=${nOn ? html`<span class="sx-mach-lit" aria-hidden="true"></span>` : null}
        more=${nOn ? html`<span class="sx-mach-on">${nOn} on</span>` : null} />
        ${machOpen ? null : html`<${MachHint} />`}</span>`;
    })()}
    <span class="sep sx-bar-sep" aria-hidden="true"></span>
    <button type="button" class="btn ghost sm sx-proj-btn" aria-haspopup="menu" onClick=${(e) => projectMenu(e.currentTarget, shell)}
      ...${tip({ head: proj.name || "No project", lines: [proj.caption, proj.folder, ["Click", working && mfr ? "open or manage a project, or switch manufacturer" : "open or manage a project"]].filter(Boolean) })} aria-label="Project menu">
      <span class="sx-where"><span class=${cx("ellip sx-where-proj", proj.name && "notr")}>${proj.name || "No project"}</span>
        ${mfr && working ? html`<span class="ellip sx-where-mfr notr">${mfr.display}${eraLabel ? " · " + eraLabel : ""}</span>` : null}</span>
      <span class="muted" aria-hidden="true">▾</span>
    </button>
    <span class="sep sx-bar-sep" aria-hidden="true"></span>
    <${ShowcaseBtn} games=${sx.games} />
    <span class="grow"></span>
    ${working && sx.team_news ? html`<${Chip} kind="acc" dot onClick=${() => openDialog("project_team")}
        title=${{ head: "Team", lines: [["Click", "open Project > Team: other people shared new parts of this project"]] }}>Team: ${sx.team_news} new<//>` : null}
    ${pyChanged.length ? html`<${Chip} kind="warn" dot onClick=${() => call("shell.dev_restart")}
        title=${"Python files changed since this app started:\n" + pyChanged.slice(0, 12).join("\n") + (pyChanged.length > 12 ? "\n…" : "") + "\n\nClick to restart the app with them (development checkout only)."}>Python changed · Restart<//>` : null}
    ${!connected ? html`<${Chip} kind="err" dot>Reconnecting…<//>` : null}
    ${upd && upd.available ? html`<${Chip} kind="info" dot onClick=${() => call("ui.settings_action", "install_update")}
        title=${upd.tip || "Pinball Asset Decryptor v" + upd.version + " is available — you're on v" + (shell.version || "") + "."}>${upd.label || ("v" + upd.version + " available")}<//>`
      : html`<span class="sx-ver hide-narrow tight-3 notr" ...${tip(sx.update_state === "latest" ? "You're on the latest version." : "This version")}>v${shell.version || ""}</span>`}
    <${Fold} icon="flag" side="start" cls="sx-rep-btn" text="Report a problem" label="Report a problem" onClick=${() => openDialog("report")}
        tipText="Something went wrong? Send the developer what happened, with the log and the card's details." />
    <${Fold} icon="discord" side="start" cls="sx-discord-btn" text="Discord" label="Join our Discord" onClick=${() => call("shellx.open_discord")}
        tipText="Join the PAD Discord server: ask questions, share what you made and hear about new releases." />
    ${sx.donations ? html`<${Fold} icon="paw" side="start" cls="sx-don-btn" text="Donate" label="Donate to an animal shelter" onClick=${() => openDialog("donations")} tipText=${sx.donations.tip} />` : null}
    <span class="sep sx-end-sep" aria-hidden="true"></span>
    <${AgentBtn} />
    <${IconBtn} icon="search" label="Find anything" cls="sx-find" onClick=${onFind}
      title=${{ head: "Find anything", lines: ["Finds any sound, video, picture, line of text, setting or action, and goes to it.", [MOD + "+K", "open it from any tab"]] }} />
    <${RefreshBtn} />
    ${gsInBar(sx) ? html`<button type="button" class=${cx("btn ghost sm sx-gs-open", gsOpen && "on")} aria-pressed=${gsOpen ? "true" : "false"}
        onClick=${() => call(gsOpen ? "shellx.getting_started_close" : "shellx.getting_started_open")}
        ...${tip("Short videos and steps for the common jobs: extract a card, swap a song, build and flash, multi-boot.")} aria-label="Getting started">
        <${Icon} name="play" /><span>Getting started</span></button>` : null}
    ${working ? html`<${IconBtn} icon="help" label="Tips for this tab" cls="sx-help" onClick=${() => openDialog("tips")} />` : null}
    <span class="sx-gear">
      <${IconBtn} icon="gear" label="Settings" title=${gearTip(dots)} onClick=${(e) => settingsMenu(e.currentTarget, shell)} />
      ${dots.update ? html`<span class="sx-dot upd" aria-hidden="true"></span>` : null}
      ${dots.warn ? html`<span class="sx-dot warn" aria-hidden="true"></span>` : null}
    </span>
  </header>`;
}

// Simon (2026-12-13): a one-time pointer at My machines - shown until it is opened or the X is pressed
const HINT_KEY = "pad.hint.mymachines";
function MachHint() {
  const [shown, setShown] = useState(() => { try { return !localStorage.getItem(HINT_KEY); } catch (e) { return false; } });
  useEffect(() => { MachHint._set = setShown; return () => { MachHint._set = null; }; }, []);
  if (!shown) return null;
  return html`<div class="sx-hint" role="note">
    <b>My machines</b> finds the pinball machines on your network and shows what is on their SD cards.
    <button type="button" class="sx-hint-x" aria-label="Got it" onClick=${MachHint.done}>Got it</button>
  </div>`;
}
MachHint.done = () => { try { localStorage.setItem(HINT_KEY, "1"); } catch (e) { /* private mode */ } if (MachHint._set) MachHint._set(false); };

// ------------------------------------------------------------------ rail
const GROUP_ORDER = ["Card", "Replace", "Make", "Build", "Inspect", "Play"];
function Rail({ shell }) {
  const pages = { playopts: useNs("playopts"), network: useNs("network") };     // core/subpages.js PAGED
  const tabs = (shell.tabs || []).filter((t) => t.visible);
  const groups = [];
  for (const g of GROUP_ORDER) {
    const items = tabs.filter((t) => t.group === g);
    if (items.length) groups.push([g, items]);
  }
  const nav = useRef(null), news = useNews();      // PAD-2671: what an agent changed on a tab not looked at yet
  useRailMark(nav);
  return html`<nav class="rail" aria-label="Tabs" ref=${nav}>
    ${groups.map(([g, items], gi) => html`
      <div class="eyebrow group">${g}</div>${gi > 0 ? html`<hr class="gsep" />` : null}
      ${items.map((t) => {
        // PAD-224: a tab with nothing to work on yet is greyed out but still
        // opens, under a banner that says why
        const lock = tabLock(t, shell.project_state, shell.spike3_key);
        // PAD-2273: any tab with pages of its own (core/subpages.js)
        const p = pages[t.ns] || {};
        const subs = !lock && p.subs || [];
        const onSub = subs.length && shell.tab === t.ns ? p.sub : "";
        return html`<button type="button" data-ns=${t.ns} class=${cx("item", shell.tab === t.ns && !onSub && "on", onSub && "has-child", lock && "locked", news[t.ns] && "am-lit")}
          aria-current=${shell.tab === t.ns && !onSub ? "page" : undefined}
          onClick=${() => isPaged(t.ns) && !lock ? openPlace(t.ns, "") : call("ui.select_tab", t.ns)}
          ...${tip(lock ? t.label + ": " + lock.short : news[t.ns] ? `${t.label}: ${news[t.ns].n} changed by your agent` : t.label, { open: lock ? lock.short : "" })}>
          <${Icon} name=${t.icon} /><span class="lbl">${t.label}</span>
          ${lock ? html`<span class="lk"><${Icon} name="lock" /></span>`
            : news[t.ns] ? null : t.badge != null && t.badge !== "" ? html`<span class="n">${t.badge}</span>` : null}
          <${RailNews} x=${news[t.ns]} />
        </button>
        ${/* Simon (2026-12-01): "Use the layout style you mocked up" - the tab's own pages hung under it on a guide
            line, each with a dot that says whether its option is on (Mockups/play-options-subtabs.html). A page with
            nothing to switch on has no dot.
            PAD-2272: only while the tab, or one of its pages, is open. The box stays, closed (app.css .rail-subs), so
            the list slides both ways */
          isPaged(t.ns) ? html`<div class=${cx("rail-subs", subs.length && shell.tab === t.ns && "open")}><div class="clip"><div class="rail-sub" role="group" aria-label=${t.label}>
          ${subs.map((x) => html`<button type="button" key=${x.key}
              class=${cx("item", onSub === x.key && "on")}
              aria-current=${onSub === x.key ? "page" : undefined}
              onClick=${() => openPlace(t.ns, x.key)}
              ...${tip(x.label + (pageState(x) ? ": " + pageState(x) : ""), { open: pageState(x) })}>
            <${Icon} name=${x.icon} /><span class="lbl">${x.label}</span>${x.on == null ? null : html`<span class=${cx("st", x.on && "on")}></span>`}
          </button>`)}
        </div></div></div>` : null}`;
      })}`)}
    <div class="rail-mark" aria-hidden="true"></div>
  </nav>`;
}

// PAD-2194: the menu's right edge - drag it to resize the menu or fold it to its
// icons, double-click to fold or unfold it (the log's top edge works the same)
function railFolded() { return document.documentElement.classList.contains("w-rail"); }
function railWidth() { return railPref && railPref.w ? railPref.w : RAIL_W; }
function RailSplit() {
  const toggle = () => setRailPref({ min: !railFolded(), w: railWidth() });
  const startDrag = (e) => {
    if (e.button != null && e.button !== 0) return;
    e.preventDefault();
    const x0 = e.clientX, w0 = railFolded() ? 60 : railWidth(), keep = railWidth();
    const move = (ev) => {
      const w = w0 + (ev.clientX - x0) / currentZoom;
      if (w < RAIL_MIN_BELOW) { if (!railFolded()) setRailPref({ min: true, w: keep }); return; }
      setRailPref({ min: false, w: Math.round(Math.max(RAIL_W_MIN, Math.min(RAIL_W_MAX, w))) });
    };
    const up = () => {
      window.removeEventListener("pointermove", move); window.removeEventListener("pointerup", up);
      document.documentElement.classList.remove("dragging-rail");
    };
    document.documentElement.classList.add("dragging-rail");
    window.addEventListener("pointermove", move); window.addEventListener("pointerup", up);
  };
  const onKey = (e) => {
    if (e.key === "Enter" || e.key === " ") { e.preventDefault(); toggle(); }
    else if (e.key === "ArrowLeft" || e.key === "ArrowRight") {
      e.preventDefault();
      const step = e.key === "ArrowRight" ? 24 : -24;
      if (railFolded()) { if (step > 0) setRailPref({ min: false, w: railWidth() }); return; }
      const w = railWidth() + step;
      if (w < RAIL_W_MIN) setRailPref({ min: true, w: railWidth() });
      else setRailPref({ min: false, w: Math.min(RAIL_W_MAX, w) });
    }
  };
  return html`<div class="railsplit" role="separator" aria-orientation="vertical" aria-label="Menu size" tabindex="0"
      ...${tip("Drag to make the menu wider or narrower. Drag it all the way left to show only the icons. Double-click to fold or unfold it.")}
      onPointerDown=${startDrag} onDblClick=${toggle} onKeyDown=${onKey}><span class="knob"></span></div>`;
}

// The open tab can't do anything yet (PAD-224): say why, and where to go.
// PAD-1090: a Spike 3 tab without the user's OTP key - the Extract tab's own
// walkthrough, with the same two ways in, and the key kept for every tab.
function Spike3KeyGate({ shell, lock }) {
  const busy = !!shell.spike3_key_busy;
  const [key, setKey] = useState("");
  const send = () => { if (key.trim()) { call("ui.spike3_paste_key", key.trim()); setKey(""); } };
  return html`<div class="banner warn sx-lock sx-s3key" role="group">
    <${Icon} name="lock" />
    <div class="body-text stack">
      <b>${lock.long}</b>
      <span class="small">The 256-bit key is fused into the machine's Raspberry Pi, not stored on the card, and it is the same across machines.
        If you already have it, paste it here (64 hex characters): PAD checks it against the selected card and keeps it.</span>
      <div class="row wrap">
        <div class=${cx("field mono sx-s3key-in", busy && "disabled")}>
          <input type="password" autocomplete="off" spellcheck="false" aria-label="Your Spike 3 OTP key"
            placeholder="Paste your OTP key (64 hex characters)" value=${key} disabled=${busy}
            onInput=${(e) => setKey(e.target.value)} onKeyDown=${(e) => { if (e.key === "Enter") send(); }} />
        </div>
        <${Button} size="sm" kind="primary" icon="unlock" disabled=${busy || !key.trim()} onClick=${send}>Use this key<//>
        ${busy ? html`<${Spinner} />` : null}
      </div>
      <div class="row wrap">
        <${Button} size="sm" kind="ghost" disabled=${busy} onClick=${() => call("ui.spike3_load_key")}>Or choose a key file…<//>
        <${Spike3KeyGuide} disabled=${busy} />
      </div>
      ${shell.spike3_key_status ? html`<span class="small">${shell.spike3_key_status}</span>` : null}
    </div>
  </div>`;
}

// A Spike 3 tab without the key is shown greyed and does not take clicks
// (David: "greyed out unless the user has the OTP key"); the gate above it
// is the way in.
function KeyLockedPage({ shell, children }) {
  const t = (shell.tabs || []).find((r) => r.ns === shell.tab);
  const lock = t ? tabLock(t, shell.project_state, shell.spike3_key) : null;
  if (!lock || lock.need !== "spike3key") return children;
  return html`<div class="sx-keylocked" aria-disabled="true" inert>${children}</div>`;
}

function LockBanner({ shell }) {
  const x = useNs("extract");
  const t = (shell.tabs || []).find((r) => r.ns === shell.tab);
  const lock = t ? tabLock(t, shell.project_state, shell.spike3_key) : null;
  if (!lock) return null;
  if (lock.need === "spike3key") return html`<${Spike3KeyGate} shell=${shell} lock=${lock} />`;
  const haveCard = !!(x.ssd ? x.drive : x.input);
  const pickFirst = lock.need === "extract" && !haveCard;
  // PAD-1942: a tab that only needs a project offers to make or open one
  if (lock.need === "project") return html`<div class="banner warn sx-lock" role="status">
    <${Icon} name="lock" /><div class="body-text">${lock.long}</div>
    <${Button} size="sm" kind="primary" icon="folder" onClick=${() => call("ui.call_back", "on_new_project")}>New project<//>
    <${Button} size="sm" icon="folder" onClick=${() => call("ui.call_back", "on_load_project")}>Open project<//>
  </div>`;
  return html`<div class="banner warn sx-lock" role="status">
    <${Icon} name="lock" /><div class="body-text">${lock.long}</div>
    ${pickFirst ? html`<${Button} size="sm" kind="primary" icon="sd" onClick=${() => call("ui.select_tab", "card")}>Select card<//>` : null}
    <${Button} size="sm" kind=${pickFirst ? "" : "primary"} icon="extract" onClick=${() => call("ui.select_tab", "extract")}>Go to Extract<//>
  </div>`;
}

// ------------------------------------------------------------ status bar
function Elapsed({ started }) {
  const [, tick] = useState(0);
  useEffect(() => {
    if (!started) return;
    const id = setInterval(() => tick((n) => n + 1), 1000);
    return () => clearInterval(id);
  }, [started]);
  if (!started) return null;
  return html`<span class="mono muted">${fmtClock(Date.now() / 1000 - started)}</span>`;
}

// PAD-2611: the run that failed last, for the parts that show it red: {n, at, phases, index, pct, line} (window.py
// fail_run).  Python drops it when the next run starts or something else takes the footer.
function failureOf({ footer, running, mfr }) {
  const bad = footer && footer.failed;
  return bad && !running && bad.mfr === ((mfr && mfr.key) || "") ? bad : null;
}

// one short shake, once per failure and only as it happens: not again for a tab change or a page opened later
let shaken = 0;
function shake(el, bad) {
  if (!el || bad.n === shaken || Date.now() / 1000 - bad.at > 5) return;
  shaken = bad.n;
  if (still()) return;
  // the run's error dialog comes with it and would dim the page over the shake: it fades in just after (app.css .shaking)
  const root = document.documentElement.classList;
  root.add("shaking");
  setTimeout(() => root.remove("shaking"), 1000);
  el.animate([0, -5, 5, -4, 4, -2, 0].map((x) => ({ transform: `translateX(${x}px)` })), { duration: 360, easing: "ease-in-out" });
}

// PAD-2283: a running job writes the footer many times a second, so the parts that show it ask for the shell's state
// themselves.  Handed the Shell's own object, their reads counted as the Shell's and each message redrew the whole page.
function StatusBar() {
  const shell = useNs("shell");
  const f = shell.footer || {};
  const running = shell.running;
  const bad = failureOf(shell);
  const phases = (bad || f).phases || [];
  const idx = bad ? bad.index : f.index ?? -1;
  const badChip = useRef(null);
  useLayoutEffect(() => { if (bad) shake(badChip.current, bad); }, [bad && bad.n]);
  // PAD-2301: a finished Extract (or Multi-boot card) says so in dots until someone has seen it, then the status is back
  const [mile, setMile] = useState(null);
  useEvent("milestone", (e) => setMile({ text: e.text, at: Date.now() }), []);
  useEffect(() => { if (running) setMile(null); }, [running]);
  // Tk had ONE Cancel per run: the running tab's own button.  The status bar
  // offers one only on the other tabs.
  const ownCancel = (shell.run_mode === "extract" && shell.tab === "extract")
    || (shell.run_mode === "write" && shell.tab === "write");
  // an emulator on its own tab owns the footer: its chip says its state
  const emuLive = !running && f.mode === "emulate" && idx >= 0;
  const chip = shell.cancelling ? html`<${Chip} kind="warn" dot>Canceling<//>`
    : emuLive ? html`<${Chip} kind=${idx >= phases.length - 1 ? "ok" : "acc"} dot>${idx >= phases.length - 1 ? (f.status || "Running") : "Starting"}<//>`
    : running ? html`<${Chip} kind="acc" dot>${f.run_label || (f.mode === "write" ? "Building" : f.mode === "extract" ? "Working" : "Running")}<//>`
    : f.task ? html`<${Chip} kind="acc" dot>Working<//>`
    : html`<${Chip} kind="ok" dot>Ready<//>`;
  return html`<div class="statusbar" role="status">
    ${chip}
    ${phases.length ? html`<div class="phases">${phases.map((p, i) => html`<span ref=${bad && i === idx ? badChip : null}
      class=${cx("phase", i < idx && "done", i === idx && (bad ? "bad" : "now"), idx >= phases.length && "done")}>${p}</span>`)}</div>` : null}
    ${mile && !running ? html`<${DmdReveal} key=${mile.at} text=${mile.text} cls="dmd-bar" onDone=${() => setMile(null)} />` : null}
    <span class=${cx("status", mile && !running && "under-dmd")} title=${f.status}>${f.status}</span>
    <div class="bar-end"><${DockBar} />
      ${running && !ownCancel ? html`<${Button} kind="danger" size="sm" disabled=${shell.cancelling}
        onClick=${() => call("ui.cancel")}>${shell.cancelling ? "Canceling…" : "Cancel"}<//>` : null}</div>
  </div>`;
}

// ------------------------------------------------------- progress strip
// Tk's footer: a full-width bar (determinate, or a marquee while the total
// is unknown) with the elapsed clock beside it.  Here it heads the log, so
// it stays on screen with the log hidden, and adds the percent and an
// estimate of the time left in the CURRENT step (each step runs its bar
// from 0 again), taken from that step's pace so far.
// DragonRR (2026-12-07, PLAN-progress-bar.md): a run with a progress plan (core/progress_plan.py) sends the whole run
// as the bar (it never goes back) and its step - "step N of M", the step's name and its own percent - for a line under
// the bar.  Two estimates then: this step (from the step's pace) and the whole run (from the bar's pace).
function useEta(pct, key, running) {
  const ref = useRef({ key: null, t0: 0, p0: 0, last: -1 });
  if (!running || pct == null) { ref.current = { key: null, t0: 0, p0: 0, last: -1 }; return null; }
  const r = ref.current;
  const now = Date.now() / 1000;
  if (r.key !== key || pct < r.last) { ref.current = { key, t0: now, p0: pct, last: pct }; return null; }
  r.last = pct;
  const done = pct - r.p0, spent = now - r.t0;
  if (pct >= 100 || done < 2 || spent < 4) return null;
  const left = spent * (100 - pct) / done;
  return left > 0 && left < 36000 ? left : null;
}

function useTick(running) {
  const [, tick] = useState(0);
  useEffect(() => {
    if (!running) return undefined;
    const id = setInterval(() => tick((n) => n + 1), 1000);
    return () => clearInterval(id);
  }, [running]);
}

function ProgressStrip() {
  const shell = useNs("shell");
  const f = shell.footer || {};
  const running = !!shell.running;
  useTick(running);
  const bad = failureOf(shell);                  // the bar stays where it stopped; no number when it had none
  const busy = !!f.busy && !bad;
  const planned = f.step_no != null && f.step_of != null;
  // without a plan: the old per-step bar and its estimate (each step runs its bar from 0 again)
  const stepEta = useEta(busy ? null : planned ? f.step_pct : f.pct,
    planned ? "step:" + f.step_no : (f.mode || "") + ":" + (f.index ?? -1), running);
  const runEta = useEta(busy || !planned ? null : f.pct, "run:" + (f.started || 0), running);
  // the bar's width takes tenths (it moves while a long step creeps); the number stays whole, never rounded up to 100
  const at = bad ? bad.pct : f.pct;
  const pct = at == null ? null : Math.max(0, Math.min(100, at));
  const whole = pct == null ? null : Math.floor(pct);
  return html`<div class=${cx("lprog", planned && running && "planned")}>
    <div class="lprog-row" role="progressbar" aria-valuemin="0" aria-valuemax="100"
        aria-valuenow=${busy || pct == null ? undefined : whole} aria-label="Progress">
      <div class=${cx("pbar", busy && "busy", running && !busy && "live", bad && "bad")}>
        <i style=${busy ? "" : `width:${pct || 0}%`}></i>
      </div>
      <span class=${cx("pct mono", bad && "bad")}>${busy ? (running || f.task ? "working…" : "") : pct != null && (running || bad || pct > 0) ? whole + "%" : ""}</span>
      ${planned && running && runEta != null
        ? html`<span class="eta mono" title="About this long left in the whole run, from its pace so far">ETA ${fmtClock(runEta)}</span>`
        : !planned && stepEta != null ? html`<span class="eta mono" title="About this long left in this step, from its pace so far">ETA ${fmtClock(stepEta)}</span>` : null}
      ${f.started ? html`<span class="elapsed" title="Time since this run started"><${Elapsed} started=${f.started} /> elapsed</span>` : null}
    </div>
    ${planned && running ? html`<div class="lstep">
      <span class="lstep-no mono">Step ${f.step_no} of ${f.step_of}</span>
      <span class="lstep-name">${f.step_label}</span>
      ${f.step_pct != null ? html`<span class="lstep-pct mono">${f.step_pct}%</span>` : null}
      ${stepEta != null ? html`<span class="eta mono" title="About this long left in this step, from its pace so far">step ETA ${fmtClock(stepEta)}</span>` : null}
      <span class="lstep-words" title=${f.status || undefined}>${f.status || ""}</span>
    </div>` : null}
    ${showsTip(shell) ? html`<${CardTip} state=${shell.card_tip} />` : null}
  </div>`;
}

// The border above the log: drag it to give the log more or less room,
// drag it down to the bottom to hide the log (up again to show it), or
// double-click it.  Arrow keys resize it and Enter toggles it when focused.
const LOG_MIN_H = 60, LOG_HIDE_BELOW = 44;
function logMaxH() { return Math.max(LOG_MIN_H + 40, window.innerHeight / currentZoom - 200); }
function LogSplit({ open, setOpen, height, setHeight }) {
  const toggle = () => setOpen(!open);
  const startDrag = (e) => {
    if (e.button != null && e.button !== 0) return;
    e.preventDefault();
    const y0 = e.clientY;
    const h0 = open ? height : 0;
    const keep = open && height >= 100 ? height : Math.max(height, 150);
    let hidden = !open;
    const move = (ev) => {
      const h = h0 + (y0 - ev.clientY) / currentZoom;
      if (h < LOG_HIDE_BELOW) { if (!hidden) { hidden = true; setOpen(false); } return; }
      if (hidden) { hidden = false; setOpen(true); }
      setHeight(Math.max(LOG_MIN_H, Math.min(logMaxH(), h)));
    };
    const up = () => {
      window.removeEventListener("pointermove", move); window.removeEventListener("pointerup", up);
      document.documentElement.classList.remove("dragging-log");
      if (hidden) setHeight(keep);           // showing it again brings back its size
    };
    document.documentElement.classList.add("dragging-log");
    window.addEventListener("pointermove", move); window.addEventListener("pointerup", up);
  };
  const onKey = (e) => {
    if (e.key === "Enter" || e.key === " ") { e.preventDefault(); toggle(); }
    else if (e.key === "ArrowUp" || e.key === "ArrowDown") {
      e.preventDefault();
      const step = e.key === "ArrowUp" ? 24 : -24;
      if (!open) { if (step > 0) setOpen(true); return; }
      const h = height + step;
      if (h < LOG_HIDE_BELOW) setOpen(false);
      else setHeight(Math.max(LOG_MIN_H, Math.min(logMaxH(), h)));
    }
  };
  return html`<div class="logsplit" role="separator" aria-orientation="horizontal" aria-label="Log size"
      aria-valuenow=${open ? Math.round(height) : 0} tabindex="0"
      title="Drag to give the log more or less room; drag it down to hide it. Double-click to hide or show."
      onPointerDown=${startDrag} onDblClick=${toggle} onKeyDown=${onKey}><span class="knob"></span></div>`;
}

// Under the status row: the progress strip and the log's Hide / Show.
function LogHead({ open, setOpen }) {
  const toggle = () => setOpen(!open);
  const card = (useNs("shell").footer || {}).card;
  return html`<div class=${cx("loghead", !open && "closed")}>
    <div class="logbar">
      ${card ? html`<${card.kind === "send" ? SendPicture : CardPicture} card=${card} />` : null}
      <${ProgressStrip} />
      <${Button} kind="ghost" size="sm" cls="logtoggle" onClick=${toggle}
        title=${open ? "Hide the log (the progress stays here)" : "Show the log"}>${open ? "Hide log ▾" : "Show log ▴"}<//>
    </div>
  </div>`;
}

// ---------------------------------------------------------------- log
const logLine = (l) => "[" + l.ts + "] " + l.text;
function selectionIn(el) {
  const sel = window.getSelection && window.getSelection();
  if (!sel || sel.isCollapsed || !el) return "";
  const node = sel.anchorNode;
  return node && el.contains(node) ? sel.toString() : "";
}

// The pane's rules are Tk's (main_window.py LOG_PANE_MAX_LINES / _TRIM_TO
// and the _log_follow notes): it keeps up to 4 000 lines and cuts back to
// 2 500 only when that is passed, so a trim is occasional; it follows the
// end until the USER moves the view (the wheel, a key, a drag on the
// scrollbar), and neither a new line nor a trim moves what a parked reader
// is looking at (the row at the top of the view is pinned across renders;
// the engines' own scroll anchoring is off so WebKit and Chromium agree).
const LOG_PANE_MAX = 4000, LOG_PANE_TRIM_TO = 2500, LOG_CHUNK = 200;

function openLogLink(url) { call("shellx.open_link", url); }

// A run of rows (ids in one LOG_CHUNK bucket): re-rendered only when one of
// its lines changed, so a new line costs one small diff, not 4 000.
class LogRows extends Component {
  shouldComponentUpdate(next) {
    if (this.props.mark !== next.mark) return true;
    const a = this.props.lines, b = next.lines;
    if (a.length !== b.length) return true;
    for (let i = 0; i < a.length; i++) if (a[i] !== b[i]) return true;
    return false;
  }
  render({ lines, mark }) {
    return lines.map((l) => html`<div key=${l.id} data-id=${l.id} class=${cx("line", l.level, l.history && "history", l.id === mark && "failed")}>
      <span class="t">${l.ts}</span>${l.url ? html`<a role="link" tabindex="0" title=${l.url} onClick=${() => openLogLink(l.url)}
        onKeyDown=${(e) => { if (e.key === "Enter") openLogLink(l.url); }}>${l.text}</a>` : l.text}</div>`);
  }
}

function firstAtLeast(lines, id) {
  let lo = 0, hi = lines.length;
  while (lo < hi) { const mid = (lo + hi) >> 1; if (lines[mid].id < id) lo = mid + 1; else hi = mid; }
  return lo;
}

function LogDrawer({ open, height, setHeight }) {
  const allLines = useLog();
  const sx = useNs("shellx");
  const shellNs = useNs("shell");
  // Clear (the right-click menu) empties the pane, as Tk's did; the
  // session log file keeps everything.
  const [cleared, setCleared] = useState({ at: 0, seed: false });
  const mfrKey = (shellNs.mfr && shellNs.mfr.key) || "";
  useEffect(() => { setCleared({ at: 0, seed: false }); }, [mfrKey]);
  const lines = cleared.at ? allLines.filter((l) => l.id > cleared.at) : allLines;
  const seed = !cleared.seed && sx.log_seed ? sx.log_seed : null;
  const ref = useRef(null);
  const follow = useRef(true);                   // a decision, not a position
  const anchor = useRef(null);                   // {id, off}: the parked reader's top row
  const user = useRef({ at: 0, drag: false });   // when the USER last moved the view
  const trim = useRef({ mfr: mfrKey, from: 0 });  // the first line id the pane shows
  const [showJump, setShowJump] = useState(false);
  // PAD-2611: a failed run parks the pane at the line that says why, until the user moves it or the next run starts
  const bad = failureOf(shellNs);
  const mark = bad ? bad.line : null;
  const parked = useRef({ n: 0, mine: false });

  if (trim.current.mfr !== mfrKey) trim.current = { mfr: mfrKey, from: 0 };
  let start = trim.current.from ? firstAtLeast(lines, trim.current.from) : 0;
  if (lines.length - start > LOG_PANE_MAX) {
    start = lines.length - LOG_PANE_TRIM_TO;
    trim.current.from = lines[start].id;
  }
  const shown = start > 0 ? lines.slice(start) : lines;
  const chunks = [];
  for (const l of shown) {
    const b = Math.floor(l.id / LOG_CHUNK);
    const last = chunks[chunks.length - 1];
    if (last && last.b === b) last.lines.push(l); else chunks.push({ b, lines: [l] });
  }

  const recordAnchor = () => {
    const el = ref.current;
    if (!el) return;
    const rows = el.children, top = el.scrollTop;
    let lo = 0, hi = rows.length - 1, hit = rows.length;
    while (lo <= hi) {
      const mid = (lo + hi) >> 1, r = rows[mid];
      if (r.offsetTop + r.offsetHeight > top) { hit = mid; hi = mid - 1; } else lo = mid + 1;
    }
    for (let i = hit; i < rows.length; i++) {
      const id = rows[i].getAttribute("data-id");
      if (id) { anchor.current = { id, off: rows[i].offsetTop - top }; return; }
    }
    anchor.current = null;
  };
  // after every render: follow the end, or keep the parked reader's row put
  useLayoutEffect(() => {
    const el = ref.current;
    if (!el) return;
    if (shellNs.running && parked.current.mine) {
      parked.current.mine = false;
      follow.current = true;
      setShowJump(false);
    }
    if (bad && parked.current.n !== bad.n) {
      const row = el.querySelector('[data-id="' + mark + '"]');
      if (row) {                                  // the line can come a moment after the footer's message
        parked.current = { n: bad.n, mine: true };
        follow.current = false;
        anchor.current = { id: String(mark), off: Math.max(8, (el.clientHeight - row.offsetHeight) / 2) };
      }
    }
    if (follow.current) { el.scrollTop = el.scrollHeight; return; }
    const a = anchor.current;
    const row = a && el.querySelector('[data-id="' + a.id + '"]');
    if (row) {
      const want = row.offsetTop - a.off;
      if (Math.abs(el.scrollTop - want) > 1) el.scrollTop = want;
    }
    if (parked.current.mine) setShowJump(el.scrollHeight - el.scrollTop - el.clientHeight >= 8);
  });
  // a resize (the grip, the window) keeps a following pane at the end
  useEffect(() => {
    const el = ref.current;
    if (!el || typeof ResizeObserver === "undefined") return undefined;
    const ro = new ResizeObserver(() => { if (follow.current) el.scrollTop = el.scrollHeight; });
    ro.observe(el);
    return () => ro.disconnect();
  }, [open]);
  useEffect(() => {
    const up = () => { user.current.drag = false; };
    window.addEventListener("mouseup", up);
    window.addEventListener("touchend", up);
    return () => { window.removeEventListener("mouseup", up); window.removeEventListener("touchend", up); };
  }, []);
  const touched = () => { user.current.at = performance.now(); };
  // a move UP is a decision to leave the end, before its scroll event
  // lands: a line rendered in between must not pull the view back down
  const wheel = (e) => { touched(); if (e.deltaY < 0) follow.current = false; };
  const key = (e) => {
    touched();
    if (["PageUp", "ArrowUp", "Home"].includes(e.key)) follow.current = false;
  };
  const onScroll = () => {
    const u = user.current;
    const byUser = u.drag || performance.now() - u.at <= 600;
    // parked at a failed run's line: that line stays the anchor, so it comes to the middle as the lines below it arrive
    if (byUser || !parked.current.mine) recordAnchor();
    if (!byUser) return;                                     // a trim, a line, a resize
    const el = ref.current;
    const atEnd = el.scrollHeight - el.scrollTop - el.clientHeight < 8;
    parked.current.mine = false;
    follow.current = atEnd;
    setShowJump(!atEnd);
  };
  const jump = () => {
    follow.current = true;
    parked.current.mine = false;
    const el = ref.current;
    if (el) el.scrollTop = el.scrollHeight;
    setShowJump(false);
  };
  if (!open) return null;
  // The right-click menu (Tk _log_context_menu): Copy (the selection) or
  // Copy all, Copy current session log, Save As…, the two on-disk logs,
  // Clear.
  const everything = () => [...(seed ? [...seed.lines, seed.cut] : []), ...lines.map(logLine)].join("\n");
  const menu = (e) => {
    e.preventDefault();
    const sel = selectionIn(ref.current);
    openShellMenu({ getBoundingClientRect: () => ({ left: e.clientX, right: e.clientX, top: e.clientY, bottom: e.clientY }) }, [
      { label: sel ? "Copy" : "Copy all", onClick: () => copyText(sel || everything()) },
      { label: "Copy current session log", onClick: () => copyText(lines.map(logLine).join("\n")) },
      { label: "Save As…", onClick: () => call("shellx.save_log", everything()) },
      { label: "View log history…", onClick: () => call("ui.settings_action", "log_history") },
      { label: "View this project's log…", onClick: () => call("ui.settings_action", "project_log") },
      { sep: true },
      { label: "Clear", onClick: () => {
        follow.current = true; setShowJump(false);
        setCleared({ at: allLines.length ? allLines[allLines.length - 1].id : 0, seed: true });
      } },
    ]);
  };
  return html`<div class="logdrawer" style=${`height:${Math.min(height, logMaxH())}px`}>
    <div class="lines notr" ref=${ref} tabindex="0" aria-label="Log" onScroll=${onScroll} onContextMenu=${menu}
      onWheel=${wheel} onKeyDown=${key} onTouchMove=${touched}
      onMouseDown=${() => { user.current.drag = true; touched(); }} onTouchStart=${() => { user.current.drag = true; }}>
      ${seed ? html`<div class="sx-seed">${seed.lines.map((t, i) => html`<div key=${"h" + i} class="line history">${t}</div>`)}</div>
        <div class="line sx-cut">${seed.cut}</div>` : null}
      ${chunks.map((c) => html`<${LogRows} key=${"c" + c.b} lines=${c.lines} mark=${mark != null && Math.floor(mark / LOG_CHUNK) === c.b ? mark : null} />`)}
    </div>
    ${showJump ? html`<${Button} size="sm" cls="jump" onClick=${jump}>↓ Jump to latest<//>` : null}
  </div>`;
}

// ---------------------------------------------------------- prereqs panel
// The Prerequisites strip (Tk reset_prereqs / set_prereq_result): hidden
// until a probe CONFIRMS something is missing, then every prerequisite as a
// [?] / [✓] / [✗] chip with its status, reason and fix on hover; Re-check and
// Install Missing on every desktop (a Mac installs its host tools with
// Homebrew or MacPorts, core.mac_install).
function prereqTip(r, hints) {
  if (r.state === "checking") return r.name + "\n\nChecking...\n\nWhy: " + (r.reason || "");
  const ok = r.state === "ok";
  let t = r.name + "\n\nStatus: " + (ok ? "OK" : "MISSING") + "\n" + (r.message || "") + "\n\nWhy: " + (r.reason || "");
  const hint = r.hint || (hints && hints[r.name]) || "";
  if (!ok && hint) t += "\n\nFix: " + hint;
  return t;
}
function Prereqs({ shell }) {
  const sx = useNs("shellx");
  const rows = shell.prereqs || [];
  if (!rows.some((r) => r.state === "missing")) return null;
  return html`<div class="banner warn sx-prereqs" role="alert" aria-label="Prerequisites">
    <${Icon} name="warn" />
    <b class="nw">Prerequisites</b>
    <div class="sx-prereq-chips">
      ${rows.map((r) => html`<${Chip} sm kind=${r.state === "ok" ? "ok" : r.state === "missing" ? "err" : ""} title=${prereqTip(r, sx.prereq_hints)}>
        <span class="mono">[${r.state === "ok" ? "✓" : r.state === "missing" ? "✗" : "?"}]</span> ${r.name}<//>`)}
    </div>
    ${shell.prereq_buttons !== false ? html`<${Button} size="sm" onClick=${() => call("ui.call_back", "on_recheck_prereqs")}>Re-check<//>
      <${Button} size="sm" kind="primary" onClick=${() => call("shellx.install_prereqs")}>Install Missing<//>` : null}
  </div>`;
}

function Banners({ shell }) {
  return html`${(shell.banners || []).map((b) => html`<div class=${cx("banner", b.kind || "info", "sx-banner-" + b.id)} key=${b.id} role=${b.kind === "warn" ? "alert" : "status"}>
    ${b.icon === "bolt" ? html`<span class="sx-bolt" aria-hidden="true">⚡</span>` : html`<${Icon} name=${b.kind === "warn" ? "warn" : "info"} />`}<div class="body-text">${b.text}</div>
    ${b.progress == null ? null : b.progress < 0 ? html`<${Spinner} />`
      : html`<div class="sx-banner-prog" role="progressbar" aria-valuemin="0" aria-valuemax="100" aria-valuenow=${b.progress}><${Progress} pct=${b.progress} /><span class="mono">${b.progress}%</span></div>`}
    ${(b.actions || []).map((a) => html`<${Button} size="sm" kind=${a.primary ? "primary" : ""} onClick=${() => call("ui.banner_action", b.id, a.id)}>${a.label}<//>`)}
    ${b.dismiss !== false ? html`<${Button} size="sm" kind="ghost" icon="x" title="Dismiss" onClick=${() => call("ui.banner_action", b.id, "dismiss")} />` : null}
  </div>`)}`;
}

// One message in the corner. Its own clock takes it away; the line along its bottom edge is the time it has left, and both
// stop while the pointer or the keyboard is on it.
function Toast({ t, out, onClose }) {
  const [held, setHeld] = useState(false);
  const left = useRef(t.ms || 0);
  const close = useRef(onClose);
  close.current = onClose;
  useEffect(() => {
    if (!t.ms || out || held) return undefined;
    const from = performance.now();
    const timer = setTimeout(() => close.current(), left.current);
    return () => { clearTimeout(timer); left.current = Math.max(0, left.current - (performance.now() - from)); };
  }, [held, out]);
  const icon = t.level === "error" ? "error" : t.level === "warning" ? "warn" : "info";
  return html`<div class=${cx("toast-slot", out && "out")} aria-hidden=${out ? "true" : undefined}><div class="toast-fit">
    <div class="toast" onMouseEnter=${() => setHeld(true)} onMouseLeave=${() => setHeld(false)}
      onfocusin=${() => setHeld(true)} onfocusout=${() => setHeld(false)}>
      ${icon === "error" ? html`<span class="err-ink"><${Icon} name="error" /></span>` : html`<${Icon} name=${icon} />`}
      <div class="body-text">${t.text}</div><${Button} kind="ghost" size="xs" icon="x" title="Dismiss" onClick=${onClose} />
      ${t.ms ? html`<i class=${cx("toast-time", held && "held")} style=${{ animationDuration: t.ms + "ms" }}></i>` : null}
    </div></div></div>`;
}

function Toasts({ shell }) {
  const [local, setLocal] = useState([]);      // the page's own: a call that failed
  useEffect(() => {
    onCallError((msg) => setLocal((l) => [...l.slice(-2), { id: "page" + Math.random(), text: msg, level: "error", ms: 8000 }]));
  }, []);
  const kept = useRef([]);
  const [, redraw] = useState(0);
  const ms = dur("--dur-fast");
  kept.current = keepLeaving(kept.current, [...(shell.toasts || []), ...local], ms, performance.now());
  const leaving = kept.current.filter((r) => r.out);
  useEffect(() => {
    if (!leaving.length) return undefined;
    const timer = setTimeout(() => redraw((n) => n + 1), Math.max(1, leaving[0].out + ms - performance.now()));
    return () => clearTimeout(timer);
  });
  const close = (t) => (local.some((x) => x.id === t.id) ? setLocal((l) => l.filter((x) => x.id !== t.id)) : call("ui.dismiss_toast", t.id));
  return html`<div class="toasts" aria-live="polite">
    ${kept.current.map(({ item, out }) => html`<${Toast} key=${item.id} t=${item} out=${!!out} onClose=${() => close(item)} />`)}
  </div>`;
}

// ----------------------------------------------------------- My machines
// The owner's machines on the picker's home (PAD-783; webui/shellx_machines.py):
// each one's title, edition, build, card and project, what its card is
// (stock, a PAD build's revision, modified), and "1.17 is out" with a link to
// the maker's game-code page once the daily check sees newer code.  The
// buttons go straight into the working view for that machine.  A machine's
// "card" is the file it runs: a Stern SD card image, a JJP install ISO, a
// BoF .fun update (PAD-787), or the other makers' code files and images
// (PAD-2128); r.noun names it and r.maker its maker.
const MACH = {
  intro: "Add the file each of your machines runs: its SD card image or its maker's update file. Its title, build and project show here, and PAD tells you when the maker puts out newer game code for it.",
  add: "Pick the file a machine runs: its SD card image, install ISO or update file. Stern, Jersey Jack, Barrels of Fun, Spooky, American Pinball, Dutch Pinball, Chicago Gaming, Pinball Brothers and Pedretti files all work. PAD reads which game and build it is. Nothing in the file changes.",
  watch: { head: "Check for new game code", lines: ["Off by default. Ticked, PAD reads the public game-code page of each machine's maker once a day and shows here when its game has a newer build.", "It only looks. Nothing is downloaded unless you press Get or tick Build updates overnight.", "Only the makers you have a machine of here."] },
  // PAD-2553
  overnight: { head: "Build updates overnight", lines: ["Off by default. When a machine's maker puts out newer game code, PAD downloads it at night, moves your changes onto it and builds it.", "The new build is ready here in the morning. Nothing goes to the machine until you put it there.", "Leave PAD open. It keeps the computer awake on a night it has an update to build."] },
  ready: (r) => ({ head: r.ready.words + " is built and ready", lines: ["PAD built it on " + r.ready.when + (r.ready.multi ? ", as a copy of the " + (r.shared_move ? "multi-boot" : "card") + " with your changes on it." : ", with your changes on it."), ...(r.ready.left ? [r.ready.left + (r.ready.left === 1 ? " change" : " changes") + " could not go into the new version. More, What was left out lists " + (r.ready.left === 1 ? "it." : "them.")] : []), "The machine still runs " + (r.build || "its old version") + ". Click to see the file."] }),
  useReady: (r) => ({ head: "Use this build", lines: [(r.shared_move ? "Uses the new build for this machine from now on" : "Makes the new card this machine's card") + (r.ready.multi ? " and opens it on the Multi-boot tab." : " and sets the Write tab to it."), r.shared_move ? "Nothing goes to the machine yet: you put it there the way you installed the last one." : "Nothing is sent to the machine yet: you send it from there."] }),
  newer: (r) => ({ head: r.maker + " has " + r.title + " " + r.build_next + " out", lines: ["This machine's " + r.noun + " is " + r.build + ". Click to open " + r.page_words.replace(/pages$/, "page") + ".",
    r.patches && !r.multi ? "Get " + r.build_next + " downloads it. If the machine needs an older update first, PAD gets that one and says so."
      : r.multi && r.shared_move ? "Update to " + r.build_next + " swaps the new version into this multi-boot."
      : r.transfer && r.shared_move ? "Once you have the new " + r.noun + ": Update to " + r.build_next + " moves this project's changes onto it and builds it."
      : r.transfer ? "Update to " + r.build_next + " downloads the new card image, carries this project's changes onto it and builds the update." : "Once you have the new " + r.noun + ": export this project's Mod Pack, extract the new one and import the pack into it."] }),
  // PAD-2500: a multi-boot of a maker whose new version is an install ISO or an update file
  updateMulti: (r) => ({ head: "Update to " + r.newer, lines: ["Updates this game in the multi-boot to " + r.newer + ". The other games stay as they are, and each game keeps its settings and high scores.", "A game made from a PAD project gets its changes moved onto " + r.newer + ". " + r.maker + "'s own version is swapped for the new one.", (r.can_get ? "PAD downloads the new version, or you pick one you have." : "Download the new " + r.noun + " from " + r.maker + " first, then pick it here.") + " PAD lists what it will do and asks before it starts."] }),
  update: (r) => r.shared_move && r.multi ? MACH.updateMulti(r) : r.shared_move ? { head: "Update to " + r.newer, lines: ["Moves this machine's sounds, pictures, clips, text, settings and modes onto " + r.maker + "'s " + r.newer + " and builds it. " + (r.can_get ? "PAD downloads the new " + r.noun + " from " + r.maker + ", or you pick one you have." : "Download the new " + r.noun + " from " + r.maker + " first, then pick it here."), "Before anything is built, PAD lists what does not fit the new version and asks you.", "The finished build is then set on the Write tab, ready to put on the machine."] } : ({ head: "Update to " + r.newer, lines: [r.multi ? "Updates every image of this game on the multi-boot card to " + r.maker + "'s " + r.newer + " card image, in place. The other games stay as they are. Each image keeps the changes in its PAD project, and " + r.maker + "'s own image is swapped for the new one. An image built elsewhere, that PAD has no project of, stays as it is. PAD downloads the new image from " + r.maker + ", or you pick one you have." : "Carries this machine's project onto " + r.maker + "'s " + r.newer + " card image and builds the update. PAD downloads the new image from " + r.maker + ", or you pick one you have.", "Before anything is built it says what can't be carried, and you choose.", "Then Send to machine or Build / flash SD card puts it on the machine, keeping its settings, audits and high scores."] }),
  // PAD-2443: the maker's newer build, downloaded here
  get: (t) => ({ head: "Get " + t.newer, lines: ["Downloads " + (t.title || "the game") + " " + t.newer + " from Stern to this computer. You pick the card image, or the update for a USB stick.", "Afterwards you choose what to do with it. Nothing changes on the machine until then."] }),
  check: { head: "Check now", lines: ["Reads the makers' game-code pages now, and asks each machine that is on which build it runs. Nothing is downloaded."] },
  runs: (n) => "The machine at " + n.address + " says it runs " + (n.runs || n.build) + ".",
  runsOther: (r) => ({ head: "The machine runs " + r.runs, lines: ["This row's card image is " + r.build + ", but the machine at " + r.address + " says it runs " + r.runs + ". Change card in the More menu picks the image it runs now."] }),
  netNewer: (n) => ({ head: "Stern has " + n.title + " " + n.newer + " out", lines: ["This machine runs " + n.build + ". Click to open Stern's game-code page."] }),
  getFile: (t) => ({ head: "Get " + t.newer, lines: ["Downloads " + (t.title || "the game") + " " + t.newer + " from " + t.maker + " into a folder you pick.", "Afterwards you choose what to do with it. Nothing changes on the machine until then."] }),
  getUpdate: { head: "Update to", lines: ["Carries this machine's project onto the new version and builds the update."] },
  getSend: { head: "Send to machine", lines: ["Puts the new build on the machine over your network. Its settings, audits and high scores stay.", "Changes made to its card with PAD are replaced by Stern's own files. It asks before anything is sent."] },
  getFlash: { head: "Build / flash SD card", lines: ["Opens the card writer with this image picked, to write it onto an SD card."] },
  getInstall: { head: "Make USB install stick", lines: ["Opens the stick writer with this download picked. The machine installs the new version from the stick."] },
  getUsb: { head: "Copy to USB stick", lines: ["Puts this download on a USB stick under the name the machine looks for, and shows the steps at the machine."] },
  transfer: { head: "Transfer Mods", lines: ["Opens this machine's project and the Mod Pack tab's transfer, with this project as the one whose mods move.", "Pick the new code's card image there."] },
  sharedTransfer: { head: "Transfer Mods", lines: ["Opens the Mod Pack tab with this machine's project as the one whose mods move. Pick the maker's new file there."] },
  modpack: { head: "Mod Pack", lines: ["Opens this machine's project on the Mod Pack tab: export its changes as a pack, to import into a project of newer code."] },
  noProject: (r) => "No project of this " + r.noun + " yet. Extract opens the Extract tab with it picked; the project you make from it joins this row.",
  lede: "The pinball machines you own, each by the file it runs. PAD shows the build and project of each, tells you when the maker has newer code, and updates your work onto it.",
  wayCard: "No network? Add a machine from a file.",
  wayCardText: "The SD card image or update file it runs, from any maker PAD opens. For a Stern card, Select card's Save card as image makes one.",
  netSecHead: "On your network",
  netSecText: "The quickest way to add a machine. PAD looks over your home network for pinball machines. Nothing on a machine changes.",
  padHead: "Machines PAD can work with",
  mineHead: "Your machines",
  mineText: "Each machine you added, with the card image it runs.",
  wayNetNone: "None found yet. A machine shows here once its card has remote access (set it up on the Network tab).",
  netAdd: (n) => ({ head: "Add " + (n.title || "this machine"), lines: ["Pick the card image the machine at " + n.address + " runs: My machines knows a machine by its card.", "It stays linked to " + n.address + ", so Update's Send to machine goes to it."] }),
  address: (r, on) => ({ head: on === true ? "Online" : on === false ? "Not answering" : "On your network", lines: [
    on === true ? r.name + " answers at " + r.address + " right now (remote access)." : on === false ? "Nothing answers at " + r.address + " right now: the machine is off, or on another network." : r.name + " is reached at " + r.address + " (remote access, Network tab); checking whether it is on…",
    "Update sends to this machine. The light is checked every 30 seconds while this page is open."] }),
  online: (n, on) => on === true ? n.address + " answers right now: the machine is on." : on === false ? "Nothing answers at " + n.address + " right now." : "Checking " + n.address + "…",
  // PAD-1627: Find my machines on the page, a name for a machine found, and an address nothing ever answered at
  find: { head: "Search my network", lines: ["Looks over your home network for pinball machines: the ones with remote access, which PAD can work with, and stock ones it can only name.", "It also reads your router's make and model.", "Nothing on a machine changes. Takes about half a minute."] },
  netName: (n) => ({ head: n.name ? "Named by you" : "Name this machine", lines: ["The machine says only which build it runs (" + (n.title || "unknown") + "): Stern's LE and Premium run the same one. Click to give it your own name."] }),
  says: { head: "Says where it is", lines: ["This machine tells PAD where it is each time it starts, so PAD finds it in a second whatever address your router gives it."] },
  announce: (n) => ({ head: "Find it by itself", lines: ["Your router gives the machine a new address whenever it likes, and PAD then has to look over your whole network for it.", "This has the machine say where it is each time it starts. One small file on its card is replaced; the game is not stopped and the machine is not restarted.", "Cards you build or set up from now on do this already."] }),
  unknown: "An address typed in",
  unknownText: (n) => "Typed in on the Network tab; nothing at " + n.address + " has ever let this computer in. Forget it if it is not yours.",
  header: (m) => ({ head: "My machines", lines: [(m.rows || []).length ? (m.rows.length + " machine" + (m.rows.length === 1 ? "" : "s")) + (m.newer_count ? ": newer game code is out for " + m.newer_count + "." : ".") : "The pinball machines you own: add one to see its build, hear about new code and update your work onto it."] }),
  // PAD-1588: settings and score backups by themselves
  backup: { head: "Back up settings and scores by itself", lines: ["For each machine here that this computer reaches over remote access: once a day, while it is on, PAD copies its adjustments, audits and high scores to this computer when they changed. It only reads them: the game goes on.", "Also before a Send to the machine, and before a whole card for its game is written.", "A card written whole loses them; Restore (the row's More menu) puts a kept backup back."] },
  keep: "How many backups each machine keeps; older ones are deleted.",
  why: { auto: "by itself", send: "before a Send", write: "before a card write", scores: "before a score was changed", rules: "before a change of house rules", "by hand": "by hand" },
  last: (r) => ({ head: "Settings and scores backed up " + r.backup_last, lines: [r.backups.length + " kept on this computer, the newest " + (MACH.why[r.backups[0].why] || "") + " (" + r.backups[0].files + " files).", "Restore any of them from the row's More menu."] }),
  none: { head: "No settings backup yet", lines: ["PAD takes one by itself the next time it finds the machine on your network, unless the switch under the list is off. More > Back up settings now takes one at once."] },
  // PAD-1632: the Remote panel of a row, a project picked by hand, and the page's summary line
  remote: (name, on) => ({ head: "Remote", lines: [on === true ? "See " + name + "'s screen, read its status, save its logs, back up its settings and scores or restart it, right here. No project needed." : on === false ? name + " is not answering right now: switch it on, or Find my machines if your router moved it." : "Checking whether " + name + " is on…", "It is the Network tab's remote access, pointed at this machine."] }),
  noAddress: { head: "Not linked to a machine on your network", lines: ["This row is only a card image so far. With remote access on the machine's card (Network tab), Find my machines links it, and its screen, status and logs show here."] },
  pickProject: (r) => ({ head: "Open project", lines: ["No project was made from this " + r.noun + " itself. Pick the project of this game that is this machine's; the row remembers it."] }),
  projectHow: { linked: "picked by you (More > Choose its project…)", holds: "the project folder this card image is in" },
  screenTip: "One picture of what the machine's screen shows right now. It only reads the screen: the game goes on.",
  liveTip: "The machine's screen, a few frames a second, with no sound. For setting up and troubleshooting: it takes most of the machine's Wi-Fi while it runs, so not during a game that matters. It stops when you leave this page, and by itself after 30 minutes.",
  buttonsCgcTip: "The machine's coin-door service buttons, pressed from here. They work only while the coin door is open.",
  buttonsMoreTip: "The machine's service buttons, Start and flipper buttons, pressed from here. They need Remote buttons in the install on the machine.",
  buttonsTip: "The machine's coin-door service buttons, pressed from here. They work only while the coin door is open. A card without remote buttons gets them from here.",
  logsTip: "One zip: the system and kernel logs, PAD's mode log, the connectivity logs and a report of the machine's state. It names your network and the machine's addresses; it holds no password. If a game is being played, it waits for the game to end, so the whole game is in the logs.",
  followTip: "PAD's mode log on the machine, its last lines read every two seconds until you stop.",
  backupTip: "Save the machine's adjustments, audits and high scores to a zip you choose. It only reads them: the game goes on.",
  restoreTip: "Put a settings backup back on the machine. A game being played ends: the game is held for a few seconds and starts again.",
  sum: (rows, net, online, newer) => {
    const all = rows.length + net.filter((n) => n.known !== false).length;
    const linked = rows.filter((r) => r.address).map((r) => r.address).concat(net.filter((n) => n.known !== false).map((n) => n.address));
    const on = linked.filter((a) => online[a] === true).length;
    const checked = linked.length && linked.every((a) => online[a] !== undefined);
    return all + " machine" + (all === 1 ? "" : "s") + (linked.length ? (checked ? ", " + (on === 0 ? "none" : on) + " on right now" : ", checking which are on…") : "") + (newer ? " · newer game code is out for " + newer : "") + ".";
  },
};

// PAD-1632 (David: "I should be able to see the remote access controls here easily (to see the screen, data, etc.
// like on the remote access screen) without having to make or load a project"): a machine's Remote panel, under
// its row.  It is the Network tab's own service (the `network` namespace, tabs/network.py) pointed at this
// PAD-1790: the games the machine recorded by itself, as far as this computer has collected them (network.history_*)
const MACH_HISTORY_SPANS = [
  { value: "all", label: "With the whole game history" },
  { value: "week", label: "With the last week's games" },
  { value: "day", label: "With the last day's games" },
  { value: "last", label: "With the last game only" },
  { value: "none", label: "Without the game history" },
];

// PAD-2490: the makers whose games PAD's modes write down.  Stern's own recorder also keeps coils, faults and crashes.
const MACH_TRACE_MAKERS = ["jjp", "spooky", "pb", "bof", "ap", "dp"];
// PAD-2573: the makers whose machine PAD can log in to, so Machine health opens on it (core/machine_health.py offered)
const MACH_HEALTH_MAKERS = ["stern", ...MACH_TRACE_MAKERS, "cgc"];

function MachHistory({ n, careOff, mfr }) {
  const traced = MACH_TRACE_MAKERS.includes((n.hist || {}).maker || mfr);
  useEffect(() => { call("network.history_load"); }, [n.address]);
  const h = n.hist || {};
  const rows = h.rows || [];
  const recOff = h.recording === false;
  // PAD-1792: the timeline opens over the Network tab, with this machine picked there
  const openGame = (file) => goMachine("network", n.address)
    .then(() => call(file ? "network.timeline_open_history" : "network.timeline_open_zip", ...(file ? [file] : [])));
  return html`<span class="mach-h">Game history</span>
    <div class="mach-hist">
    <span class="muted small">The machine records every game it plays, even when this app is closed. This computer
      copies the new games whenever it finds the machine on your network.</span>
    ${h.summary ? html`<span class="small">${h.summary} ${h.collected || ""}</span>` : null}
    ${rows.length ? html`<div class="care-hist"><table class="mach-hist-t">
      <thead><tr><th></th><th>Started</th><th>Length</th><th>Players</th><th>Scores</th><th></th></tr></thead>
      <tbody>${rows.map((r, i) => html`<tr key=${i} class=${r[5] ? "care-crash" : ""}>
        <td>${r[7] ? html`<${Button} size="sm" onClick=${() => openGame(r[6])}
          title=${traced ? "Shows this game as a timeline: every switch, ball and mode, on one clock."
            : "Shows this game as a timeline: every switch, coil and mode, on one clock."}>Open<//>` : null}</td>
        <td>${r[0]}</td><td>${r[1]}</td><td>${r[2]}</td><td>${r[3]}</td><td>${r[4]}</td></tr>`)}</tbody>
    </table></div>` : null}
    <div class="row wrap">
      <${Button} size="sm" icon="download" disabled=${careOff} onClick=${() => call("network.history_collect")}>Collect now<//>
      <${Button} size="sm" disabled=${!n.address} onClick=${() => call("network.history_open")}>Show the files<//>
      <${Button} size="sm" onClick=${() => openGame(null)}
        title="Shows a game from a logs zip as a timeline. The zip can come from any computer.">Open a logs zip…<//>
      <${Button} size="sm" disabled=${careOff} onClick=${() => call("network.history_recording", recOff)}
        title=${recOff ? "The machine starts recording its games again."
          : traced ? "The machine stops recording its games the next time the game starts up."
          : "The machine stops recording its games. It still keeps its crash records."}>
        ${recOff ? "Turn recording on" : "Turn recording off"}<//>
      <${Button} size="sm" disabled=${careOff} title="Deletes every recorded game, on the machine and on this computer."
        onClick=${() => call("network.history_wipe")}>Wipe…<//>
    </div>
    ${recOff ? html`<span class="small">Recording is off on this machine.</span>` : null}
    ${traced ? null : html`<${MachCloud} n=${n} careOff=${careOff} small />`}
    </div>`;
}

// machine by shellx.machines_remote: its screen (one picture or live), the service buttons, its status (read as the
// panel opens), its logs, its settings and scores, a restart.
function MachineRemote({ address, name, mfr, on, buttons }) {
  const n = useNs("network");
  const mine = n.address === address;
  const off = on !== true || !mine || !!n.running;
  const careOff = off || !!n.care_busy;
  const jjp = mfr === "jjp" || mfr === "cgc";   // no screen view or mode log
  const records = mfr === "stern" || MACH_TRACE_MAKERS.includes(mfr);
  const cgc = mfr === "cgc";
  const token = encodeURIComponent(new URLSearchParams(location.search).get("t") || "");
  const said = (text, kind) => text ? html`<span class=${cx("small", kind === "err" ? "err-ink" : kind === "ok" ? "ok-ink" : "muted")}>${text}</span>` : null;
  const status = mine ? (n.care_status || []) : [];
  const reading = mine && n.care_busy === "Reading the status";
  const live = mine && n.screen_live;
  const shot = mine && n.screen_path;
  const pressTip = mfr === "stern" ? MACH.buttonsTip : cgc ? MACH.buttonsCgcTip : MACH.buttonsMoreTip;
  const need = mine ? html`<${ButtonsNeed} n=${n} off=${off} size="sm" />` : null;
  const pressing = (buttons || []).length ? html`<div class="pa-remote">
      <${CabinetArt} key=${address} buttons=${buttons} press=${mine ? n.buttons_press : null} off=${off} busy=${n.buttons_busy}
        onPress=${(key) => call("network.press_button", key)} />
      <div class="pa-remote-side"><div class="row wrap mach-remote-btns" ...${tip(pressTip)}>
        <span class="muted small">Service buttons</span>
        ${buttons.map(([key, label]) => html`<${Button} size="sm" key=${key} disabled=${off || n.buttons_busy} onClick=${() => call("network.press_button", key)}>${label}<//>`)}
      </div>${need}</div>
    </div>` : jjp ? null : need;
  return html`<div class=${cx("mach-remote", jjp && "one")}>
    ${jjp ? null : html`<div class="mach-remote-col">
      <div class="row wrap mach-remote-bar">
        <span class="mach-h grow">Screen</span>
        <${Button} size="sm" kind=${live || shot ? "" : "primary"} disabled=${off || n.screen_busy || live} busy=${mine && n.screen_busy} done=${n.screen_kind === "ok"} title=${MACH.screenTip}
          onClick=${() => call("network.capture_screen")}>${mine && n.screen_busy ? "Capturing…" : "Capture"}<//>
        ${live ? html`<${Button} size="sm" kind="primary" icon="stop" onClick=${() => call("network.stop_live")}>Stop live view<//>`
          : html`<${Button} size="sm" icon="eye" disabled=${off || n.screen_busy} title=${MACH.liveTip} onClick=${() => call("network.start_live")}>Live view<//>`}
        ${live || (mine && n.screen_recording) ? html`<${Button} size="sm" onClick=${() => call("network.record_live", !n.screen_recording)}>${n.screen_recording ? "Stop and save recording…" : "Record"}<//>` : null}
        <${Button} size="sm" icon="save" disabled=${!(shot || live)} title="Save the picture on show as a PNG" work onClick=${() => call("network.save_screen")}>Save…<//>
      </div>
      ${live ? html`<img class="mach-screen" alt="The machine's screen, live" src=${"/screen?t=" + token + "&v=" + (n.screen_live_id || 0)} />`
        : shot ? html`<img class="mach-screen" alt="The machine's screen" src=${mediaUrl(n.screen_path) + "&v=" + (n.screen_seq || 0)} />`
        : html`<div class="mach-screen mach-screen-none"><${Icon} name="image" /><span>${on === true ? "Capture or Live view shows " + name + "'s screen here." : on === false ? name + " is not answering right now." : "Checking whether " + name + " is on…"}</span></div>`}
      ${mine ? said(n.screen_note, n.screen_kind) : null}
      ${pressing}
    </div>`}
    <div class="mach-remote-col">
      ${jjp ? pressing : null}
      <div class="row mach-remote-bar">
        <span class="mach-h grow">Status</span>
        <${Button} size="sm" icon="refresh" disabled=${careOff} busy=${reading} done=${n.care_kind === "ok"} onClick=${() => call("network.machine_status")}>${reading ? "Reading…" : "Read again"}<//>
      </div>
      ${status.length ? html`<table class="mach-status"><tbody>${status.map((r) => html`<tr key=${r[0]}><th scope="row">${r[0]}</th><td>${Array.isArray(r[1])
          ? html`<ul class="care-list">${r[1].map((t) => html`<li key=${t}>${t}</li>`)}</ul>` : r[1]}</td></tr>`)}</tbody></table>`
        : html`<span class="muted small">${reading ? "Reading " + name + "'s status…" : on === true ? "Read again shows what the machine runs, its Wi-Fi and the room on its card." : "Shown once the machine answers."}</span>`}
      <div class="mach-remote-acts">
        <span class="mach-h">Logs</span>
        <div class="row wrap">
          <${Button} size="sm" icon="download" disabled=${careOff} title=${MACH.logsTip} onClick=${() => call("network.grab_logs")}>Save the logs…<//>
          ${!records ? null : html`<${Select} sm width=${220} value=${n.hist_span || "all"} options=${MACH_HISTORY_SPANS}
            title="How much of the game history goes in the zip. The whole history can be tens of MB."
            onChange=${(v) => call("network.history_span", v)} />`}
          ${jjp ? null : html`<${Button} size="sm" icon="log" disabled=${off} title=${MACH.followTip} onClick=${() => call("network.follow_log", !n.care_following)}>${mine && n.care_following ? "Stop following" : "Follow the mode log"}<//>`}
        </div>
        ${!records || !mine ? null : html`<${MachHistory} n=${n} careOff=${careOff} mfr=${mfr} />`}
        <span class="mach-h">Settings and scores</span>
        <div class="row wrap">
          <${Button} size="sm" icon="save" disabled=${careOff} title=${MACH.backupTip} onClick=${() => call("network.backup_settings")}>Back up…<//>
          <${Button} size="sm" icon="undo" disabled=${careOff} title=${MACH.restoreTip} onClick=${() => call("network.restore_settings")}>Restore…<//>
        </div>
        ${!(n.scores_makers || []).includes(mfr) ? null : html`<span class="mach-h hs-top">High scores</span>
        <${HighScores} n=${n} mine=${mine} off=${careOff} size="sm" />`}
        ${!MACH_HEALTH_MAKERS.includes(mfr) ? null : html`<span class="mach-h">Machine health</span>
        <div class="row wrap">
          <${Button} size="sm" icon="wave" cls="mach-health-open" disabled=${!!n.running}
            title=${VIEWS.health.title}
            onClick=${() => goMachine("health", address)}>Open Machine health<//>
          ${!records ? null : html`<${Button} size="sm" cls="mach-check-open" disabled=${!!n.running}
            title="Looks over the games the machine recorded and its crashes, and says whether each fault is most likely PAD's software, the game or the machine."
            onClick=${() => goMachine("check", address)}>Check this machine<//>`}
        </div>`}
        <span class="mach-h">Restart</span>
        <div class="row wrap">
          <${Button} size="sm" disabled=${careOff} title="Restart the game on the machine. A game being played ends." onClick=${() => call("network.restart_game")}>The game<//>
          <${Button} size="sm" disabled=${careOff} title="Restart the whole machine, as switching it off and on does. It is back in about a minute." onClick=${() => call("network.restart_machine")}>The machine<//>
        </div>
      </div>
      ${mine && (n.care_following || n.care_log) ? html`<pre class="mach-log">${n.care_log || ""}</pre>` : null}
      ${mine && n.care_busy && !reading ? html`<span class="small">${n.care_busy}…</span>` : null}
      ${mine && n.care_wait ? html`<div class="row wrap"><span class="small grow">${n.care_wait}</span>
        <${Button} size="sm" title="Grab the logs now. The ball being played is left out." onClick=${() => call("network.grab_now")}>Grab now<//></div>` : null}
      ${mine && n.care_pct != null ? html`<${Progress} pct=${n.care_pct} />` : null}
      ${mine ? said(n.care_note, n.care_kind) : null}
      <div class="row mach-remote-foot">
        <span class="muted small grow">Send a card image, Wi-Fi and remote access set-up are on the Network tab.</span>
        <${Button} size="sm" kind="ghost" iconRight="right" onClick=${() => goMachine("network", address)}>Network tab<//>
      </div>
    </div>
  </div>`;
}

// PAD-1632 (David: "I want this icon to be more informative. like if it's a multi-boot show it as such, or if
// it's a single game, show its splash screen"): the row's picture - the game's loading splash, or for a multi-boot
// card its games' splashes fanned like a hand of cards with how many there are; the plain card icon when the card
// has no picture to read (another maker's file with one game on it, a card that is not there).
function MachineArt({ r }) {
  const art = (r.art || []).filter(Boolean);
  const games = r.games || [];
  if (!art.length) return html`<span class="sx-logo mach-ic" aria-hidden="true"><${Icon} name="sd" /></span>`;
  const many = games.length > 1;
  const what = many ? { head: "Multi-boot: " + games.length + " games", lines: games.map((g, i) => (i + 1) + ". " + g) }
    : { head: games[0] || r.title, lines: ["The picture this game shows while it starts."] };
  return html`<span class=${cx("mach-art", many && "multi", many && "n" + Math.min(art.length, 3))} ...${tip(what)}>
    ${art.slice(0, 3).map((src, i) => html`<img key=${i} src=${mediaUrl(src)} alt="" loading="lazy" />`)}
    ${many ? html`<span class="mach-art-n">×${games.length}</span>` : null}
  </span>`;
}

// The Details and Boot screen buttons of a row or of a machine found on the network: slide its panel out (Simon,
// 2026-12-13: "slide out panels like we do in scenes ... the boot screen replaces the details panel").  Pressed
// again, the panel slides away.
// Simon (2026-12-13): Boot screen first, and the one a click on the slide-out's handle opens
// what the slide-out shows of a maker's machine: only a Stern's card is read over the network
const viewsOf = (mfr) => [...(mfr === "stern" ? ["boot"] : []), "details", ...(MACH_HEALTH_MAKERS.includes(mfr) ? ["health"] : [])];

// A machine's page on the Network tab (page: network, health or check): its row on My machines grows into it.
function goMachine(page, address) {
  const row = address ? [...document.querySelectorAll(".mach-item")].find((el) => el.dataset.addr === address) : null;
  growPage(row, (ev, st) => ev.t === "state" && ev.ns === "shellx" && !!((st.shellx || {}).machines || {}).open
    && !!ev.patch.machines && !ev.patch.machines.open);
  return call("shellx.machines_go_" + page, address || null);
}

function RemoteButton({ address, name, on, open, view, mfr }) {
  const stern = mfr === "stern", views = viewsOf(mfr);
  const shown = (v) => open && viewIn(views, view) === v;
  const lead = on === true && !open ? "primary" : "";
  return html`${stern ? html`<${Button} size="sm" kind=${lead} icon="sd" cls=${cx("mach-boot-btn", shown("boot") && "on")}
      title=${VIEWS.boot.title}
      onClick=${() => call("shellx.machines_remote", address, !shown("boot"), "boot")}>${VIEWS.boot.label}<//>` : null}
    <${Button} size="sm" kind=${stern ? "" : lead} icon="eye" cls=${cx("mach-remote-btn", shown("details") && "on")}
    title=${MACH.remote(name, on)} onClick=${() => call("shellx.machines_remote", address, !shown("details"), "details")}>${VIEWS.details.label}<//>
    ${views.includes("health") ? html`<${Button} size="sm" icon="wave" cls=${cx("mach-health-btn", shown("health") && "on")} title=${VIEWS.health.title}
      onClick=${() => call("shellx.machines_remote", address, !shown("health"), "health")}>${VIEWS.health.label}<//>` : null}`;
}

// PAD-2443: Get 1.17 - the maker's newer build for a machine. Stern has two files (a card image, an update for a
// USB stick), so it opens a menu; the others have one, so a click gets it (PAD-2446)
function getItems(target, stock) {
  return [
    { label: "Card image, to send or write to a card…", icon: "sd", onClick: () => call("shellx.machines_get", target, "card") },
    { label: stock ? "Update for a USB stick…" : "Update for a USB stick (needs a stock card)", icon: "save", disabled: !stock,
      onClick: () => call("shellx.machines_get", target, "stick") },
  ];
}
function GetButton({ target, t, stock, busy, menu }) {
  return html`<${Button} size="sm" kind="primary" cls="mach-get" icon="download" iconRight=${menu ? "down" : null} disabled=${busy} title=${menu ? MACH.get(t) : MACH.getFile(t)}
    onClick=${(e) => menu ? openShellMenu(e.currentTarget, getItems(target, stock)) : call("shellx.machines_get", target)}>Get ${t.newer}<//>`;
}

// the download itself, and what can be done with it once it is here
const GETTING = ["look", "download", "unpack", "copy"];
function MakerGet({ g, running }) {
  return g ? html`<${GetLine} g=${g} running=${running} />` : null;
}
function GetLine({ g, running }) {
  const busy = GETTING.includes(g.step);
  // PAD-2475: a download that finishes while it is watched settles: the bar runs full and folds away, the tick draws itself.
  // What can be done with it is there at once.
  const step = useRef(g.step), came = useRef(false), bar = useRef(null);
  const [folded, setFolded] = useState(false);
  if (step.current !== g.step) {
    came.current = g.step === "done" && GETTING.includes(step.current) && dur("--dur-slow") > 0;
    step.current = g.step;
  }
  useLayoutEffect(() => {
    const el = bar.current, ms = dur("--dur-slow");
    setFolded(false);
    if (!came.current || !el) return;
    const gap = parseFloat(getComputedStyle(el.parentElement).rowGap) || 0;
    const fold = el.animate([{ height: el.offsetHeight + "px", marginBottom: 0, opacity: 1 }, { height: 0, marginBottom: -gap + "px", opacity: 0 }],
      { duration: ms, delay: 2 * ms, easing: EASE_OUT, fill: "forwards" });
    fold.onfinish = () => setFolded(true);
    return () => { fold.onfinish = null; fold.cancel(); };
  }, [g.step]);
  const head = { look: "Looking for ", download: "Downloading ", unpack: "Unpacking ", copy: "Copying to the stick: ",
    failed: "Didn't get ", stopped: "Stopped: " }[g.step];
  const can = g.can || [];
  return html`<section class=${cx("mach-row mach-getting", g.step, came.current && "came")} aria-live="polite">
    <span class="sx-logo mach-ic" aria-hidden="true">${came.current ? html`<svg class="i mach-tick" viewBox="0 0 24 24"><path pathLength="1" d="M5 12l5 5L20 7" /></svg>`
      : html`<${Icon} name=${g.step === "done" ? "check" : g.step === "failed" ? "warn" : "download"} />`}</span>
    <div class="stack grow" style="gap:4px;min-width:0">
      <b>${g.step === "done" ? g.label + (g.kind === "stick" ? " is on the USB stick" : " is downloaded") : head + g.label}</b>
      ${busy || (came.current && !folded) ? html`<div class="mach-fold" key="bar" ref=${bar}><${Progress} pct=${busy ? g.pct || 0 : 100} /></div>` : null}
      <span class=${cx("small", g.step === "failed" ? "err-ink" : "muted", g.step === "done" && g.kind !== "stick" && "mono mach-got")}>${g.words}</span>
    </div>
    <div class="row mach-acts">
      ${busy ? html`<${Button} size="sm" onClick=${() => call("shellx.machines_get_cancel")}>Cancel<//>` : null}
      ${can.includes("update") ? html`<${Button} size="sm" kind="primary" icon="star" disabled=${running} title=${MACH.getUpdate} onClick=${() => call("shellx.machines_get_update")}>Update to ${g.newer}<//>` : null}
      ${can.includes("send") ? html`<${Button} size="sm" kind=${can.includes("update") ? "" : "primary"} icon="globe" disabled=${running} title=${MACH.getSend} onClick=${() => call("shellx.machines_get_send")}>Send to machine<//>` : null}
      ${can.includes("flash") ? html`<${Button} size="sm" icon="sd" disabled=${running} title=${g.mfr === "jjp" ? MACH.getInstall : MACH.getFlash} onClick=${() => call("shellx.machines_get_flash")}>${g.flash_words}<//>` : null}
      ${can.includes("usb") ? html`<${Button} size="sm" kind=${can.includes("update") ? "" : "primary"} icon="save" disabled=${running} title=${MACH.getUsb} onClick=${() => call("shellx.machines_get_usb")}>Copy to USB stick<//>` : null}
      ${g.step === "done" ? html`<${Button} size="sm" icon="folder" onClick=${() => call("shellx.machines_get_show")}>Show file<//>` : null}
      ${!busy ? html`<${Button} size="sm" kind="ghost" icon="x" title="Put this line away" onClick=${() => call("shellx.machines_get_close")} />` : null}
    </div>
  </section>`;
}

function MachineRow({ r, on, remote, view, card, getting, power, service, rules }) {
  const stern = r.mfr === "stern";
  const updateMenu = (e) => openShellMenu(e.currentTarget, [
    { label: "Download " + r.newer + " from " + r.maker + "…", icon: "download", disabled: getting, onClick: () => call("shellx.machines_get", r.id, "card", "update") },
    { label: stern ? "Use a card image I have…" : "Use a file I have…", icon: "folder", onClick: () => call("shellx.machines_update", r.id) },
  ]);
  const proj = r.project && !r.project_missing;
  // PAD-2553: the update built overnight; once it is there, the row offers that one and not another build of it
  const ready = r.ready, newer = ready && r.newer === ready.words ? "" : r.newer;
  const open = !!r.address && remote === r.address;
  const picks = r.game_projects || [];
  const pickProject = (e) => openShellMenu(e.currentTarget, [
    ...picks.map((p) => ({ label: p.name, icon: "folder", onClick: () => call("shellx.machines_link_project", r.id, p.folder, true) })),
    { sep: true },
    { label: "Another folder…", icon: "search", onClick: () => call("shellx.machines_link_project", r.id, null, true) },
    { label: "Extract a new project", icon: "extract", disabled: r.card_missing, onClick: () => call("shellx.machines_extract", r.id) },
  ]);
  const more = (e) => openShellMenu(e.currentTarget, [
    ...(ready ? [
      ...(ready.left ? [{ label: "What was left out…", icon: "search", onClick: () => call("shellx.machines_ready_left", r.id) }] : []),
      { label: r.shared_move ? "Show the new build" : "Show the new card", icon: "folder", onClick: () => call("shellx.machines_show_ready", r.id) },
      { label: r.shared_move ? "Forget the new build" : "Forget the new card", icon: "x", onClick: () => call("shellx.machines_forget_ready", r.id) },
      { sep: true }] : []),
    { label: "Show the " + r.noun, icon: "folder", disabled: r.card_missing, onClick: () => call("shellx.machines_show_card", r.id) },
    { label: r.noun === "card image" ? "Change card…" : "Change " + r.noun + "…", icon: "sd", onClick: () => call("shellx.machines_rebind", r.id) },
    { label: "Rename…", icon: "edit", onClick: () => call("shellx.machines_rename", r.id) },
    { sep: true },
    { label: "Choose its project…", icon: "link", onClick: () => call("shellx.machines_link_project", r.id) },
    ...(r.project_how === "linked" ? [{ label: "Find its project by itself again", icon: "unlock", onClick: () => call("shellx.machines_unlink_project", r.id) }] : []),
    ...(proj ? [{ label: "Extract a new project", icon: "extract", disabled: r.card_missing, onClick: () => call("shellx.machines_extract", r.id) }] : []),
    { sep: true },
    { label: r.address ? "Remote access on the Network tab" : "Set up remote access…", icon: "globe", onClick: () => goMachine("network", r.address) },
    ...(r.address && MACH_HEALTH_MAKERS.includes(r.mfr) ? [{ label: "Machine health", icon: "wave", onClick: () => goMachine("health", r.address) }] : []),
    ...(r.address && r.announces === false ? [{ label: "Find it by itself…", icon: "globe", disabled: on !== true, onClick: () => call("shellx.machines_announce_on", r.address) }] : []),
    ...(r.report ? [{ label: "Plays and coins report", icon: "list", onClick: () => openDialog("machine_report", { id: r.id }) }] : []),
    ...serviceMenu(r.id),
    ...((r.backup_machines || []).length ? [{ sep: true },
      { label: "Back up settings now", icon: "save", onClick: () => call("shellx.machines_backup_now", r.id) },
      { label: "Restore settings from", icon: "undo", disabled: !(r.backups || []).length,
        submenu: (r.backups || []).map((b) => ({ label: b.taken + " (" + (MACH.why[b.why] || "backup") + ")" + (r.backup_machines.length > 1 ? " at " + b.address : ""),
          onClick: () => call("shellx.machines_restore", r.id, b.path) })) }] : []),
    { sep: true },
    ...powerMenu(r.id),
    ...rulesMenu(r.id, rules),
    { sep: true },
    { label: "Remove from My machines", icon: "trash", onClick: () => call("shellx.machines_remove", r.id) },
  ]);
  return html`<div class=${cx("mach-item", open && "open")} data-addr=${r.address || ""}>
  <div class="mach-row">
    <${MachineArt} r=${r} />
    <div class="stack grow" style="gap:3px;min-width:0">
      <div class="row wrap" style="gap:4px 10px;align-items:baseline">
        <span class="t">${r.name}</span>
        <span class="notr">${r.title}${r.edition ? html` <span class="muted">${r.edition}</span>` : null}</span>
        ${r.build ? html`<${Chip} kind="info" sm>${r.build}<//>` : null}
        ${(r.games || []).length > 1 ? html`<${Chip} sm kind="info" title=${{ head: "Multi-boot", lines: r.games.map((g, i) => (i + 1) + ". " + g) }}>Multi-boot · ${r.games.length} games<//>` : null}
        ${r.lineage ? html`<${Chip} sm kind=${r.lineage === "Stock" ? "" : "warn"}>${r.lineage}<//>` : null}
        <${ServiceChip} v=${service} id=${r.id} />
        <${RulesChip} id=${r.id} rules=${rules} />
        ${r.address ? html`<${Chip} sm kind=${on === true ? "ok" : ""} title=${MACH.address(r, on)}><${Light} on=${on} />${on === true ? "On · " : on === false ? "Off · " : ""}${r.address}<//>`
          : html`<span class="muted small" ...${tip(MACH.noAddress)}>not on your network yet</span>`}
        ${ready ? html`<button type="button" class="mach-newer mach-ready" onClick=${() => call("shellx.machines_show_ready", r.id)}
            ...${tip(MACH.ready(r))}><${Icon} name="check" />${ready.words} is built and ready</button>` : null}
        ${newer ? html`<button type="button" class="mach-newer" onClick=${() => call("shellx.machines_open_page", r.id)}
            ...${tip(MACH.newer({ ...r, build_next: r.newer }))}><${Icon} name="star" />${r.newer} is out<${Icon} name="external" /></button>` : null}
        ${r.runs ? html`<span class="muted small" ...${tip(MACH.runsOther(r))}>the machine runs ${r.runs}</span>` : null}
      </div>
      <div class="muted small mach-sub">
        <span class=${cx("mono", r.card_missing && "err-ink")} title=${r.card}>${r.card_missing ? r.noun.charAt(0).toUpperCase() + r.noun.slice(1) + " not found: " : ""}${r.card_name}</span>
        ${r.size ? html` · ${r.size}` : null}
        ${" · "}${proj ? html`project <b class="mach-proj" title=${r.project + (MACH.projectHow[r.project_how] ? "\n" + MACH.projectHow[r.project_how] : "")}>${r.project_name}</b>${r.more_projects.length ? " +" + r.more_projects.length + " more" : ""}`
          : r.project_missing ? html`<span class="err-ink">project folder missing: ${r.project_name}</span>` : html`<span ...${tip(picks.length ? MACH.pickProject(r) : MACH.noProject(r))}>no project yet</span>`}
        ${(r.backup_machines || []).length ? html` · ${r.backup_last ? html`<span class="mach-bk" ...${tip(MACH.last(r))}>settings backed up ${r.backup_last}</span>`
          : html`<span class="mach-bk" ...${tip(MACH.none)}>no settings backup yet</span>`}` : null}
      </div>
      <${PowerLine} v=${power} />
    </div>
    <div class="row mach-acts">
      <${PowerButton} v=${power} />
      ${r.address ? html`<${RemoteButton} address=${r.address} name=${r.name || "the machine"} on=${on} open=${open} view=${view} mfr=${r.mfr} />` : null}
      ${proj ? html`<${Button} size="sm" icon="folder" onClick=${() => call("shellx.machines_open_project", r.id)}>Open project<//>`
        : picks.length ? html`<${Button} size="sm" icon="folder" iconRight="down" title=${MACH.pickProject(r)} onClick=${pickProject}>Open project<//>`
        : html`<${Button} size="sm" icon="extract" disabled=${r.card_missing} title=${MACH.noProject(r)} onClick=${() => call("shellx.machines_extract", r.id)}>Extract<//>`}
      ${ready ? html`<${Button} size="sm" kind="primary" icon="check" title=${MACH.useReady(r)} onClick=${() => call("shellx.machines_use_ready", r.id)}>Use this build<//>` : null}
      ${newer && r.can_get && (r.update_why || !r.transfer || (r.patches && !r.multi)) ? html`<${GetButton} menu=${stern} target=${r.id} t=${r} stock=${r.lineage === "Stock" || (r.spike1 && !r.lineage)} busy=${getting} />` : null}
      ${newer && r.transfer && (!r.patches || r.multi) ? html`<${Button} size="sm" kind=${r.update_why || ready ? "" : "primary"} icon="star" iconRight=${r.can_get ? "down" : null} disabled=${r.card_missing || !!r.update_why} title=${r.update_why ? { head: "Update to " + r.newer, lines: [r.update_why] } : MACH.update(r)} onClick=${r.can_get ? updateMenu : () => call("shellx.machines_update", r.id)}>Update to ${r.newer}<//>` : null}
      <${Button} size="sm" kind=${newer && proj && !r.transfer ? "primary" : ""} icon="modpack" disabled=${!proj} title=${r.transfer ? r.shared_move ? MACH.sharedTransfer : MACH.transfer : MACH.modpack} onClick=${() => call("shellx.machines_transfer", r.id)}>${r.transfer ? "Transfer Mods" : "Mod Pack"}<//>
      <${Button} size="sm" icon="write" disabled=${!proj} onClick=${() => call("shellx.machines_write", r.id)}>Write<//>
      <${Button} size="sm" kind="ghost" icon="more" title="More" onClick=${more} />
    </div>
  </div>
  ${card ? html`<${CardLine} v=${card} />` : null}
  </div>`;
}

// PAD-1632 (David: "the 'my machines' page is more like a modal / tab so we should present it as such. instead of
// 'back to stern pinball', it's more like a close button"): My machines and Getting started are SHEETS over the
// app, opened and closed by their top-bar button. Nothing under them changes while they are up (the project stays
// open), so they close with an X and with Escape, and never say "Back to" anywhere.
function useSheetClose(close) {
  useEffect(() => {
    const onKey = (e) => {
      if (e.key !== "Escape" || e.defaultPrevented) return;
      // a dialog or a menu on top takes its own Escape first
      if (document.querySelector(".scrim, body > div > .menu")) return;
      e.preventDefault();
      close();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);
}
function SheetClose({ cls, onClick }) {
  return html`<${Button} kind="ghost" icon="x" cls=${cx("sx-sheet-x", cls)} title="Close (Esc)" label="Close" onClick=${onClick} />`;
}

// PAD-1585: My machines is a page of its own, opened from the top bar (David: "it's out of place on the
// manufacturer page"), as Getting started is.
function MyMachines({ shell }) {
  const sx = useNs("shellx");
  const m = sx.machines || { rows: [] };
  const running = shell.running;
  useEffect(() => { call("shellx.machines_refresh"); }, []);
  useSheetClose(() => call("shellx.machines_close"));
  // Simon (2026-12-13): "This screen needs to pop down like a big drop down from the "My Machines" button ... expose
  // the left hand tabs so the user has a quick way of getting out ... clicking the "My Machines" button again or
  // clicking on any blank area outside the window". It hangs under the top bar, right of the side tabs; a click on
  // a side tab opens that tab and closes it, a click beside it closes it.
  const [box, setBox] = useState({ top: 52, left: 0 });
  useEffect(() => {
    const place = () => {
      const bar = document.querySelector(".topbar"), rail = document.querySelector(".rail");
      const top = Math.round(bar ? bar.getBoundingClientRect().bottom : 52);
      const left = rail && rail.offsetParent ? Math.round(rail.getBoundingClientRect().right) : 0;
      setBox((b) => (b.top === top && b.left === left ? b : { top, left }));
    };
    place();
    window.addEventListener("resize", place);
    const id = setInterval(place, 1000);            // a banner coming or going, the side tabs narrowing
    const onRail = (e) => { if (e.target.closest && e.target.closest(".rail")) call("shellx.machines_close"); };
    document.addEventListener("click", onRail, true);
    return () => { window.removeEventListener("resize", place); clearInterval(id); document.removeEventListener("click", onRail, true); };
  }, []);
  const rows = m.rows || [];
  const net = m.network || [];
  const online = m.online || {};
  const plugs = (sx.power && sx.power.machines) || {}, due = sx.service_due || {};
  const getting = !!sx.maker_get && GETTING.includes(sx.maker_get.step);
  // PAD-2475: a row slides in when its machine was found while the page was up, not when the page loads its rows
  const loaded = useRef(false), arrive = loaded.current;
  useLayoutEffect(() => { loaded.current = !!m.loaded; });
  // Simon (2026-12-13): the machine's details and its SD card slide out on the right; the cards it has read
  const sv = sx.msurvey || {};
  const cards = sv.views || {};
  const [slideW, setSlideW] = useState(slideWidth());
  // Simon (2026-12-13): the slide-out is always there, closed to start; it shows the machine last picked, else
  // the first one that can be shown (an online one first)
  const asTarget = (address) => {
    const r = rows.find((x) => x.address && x.address === address), n = net.find((x) => x.address === address);
    return r ? { address: r.address, name: r.name || r.title || "the machine", mfr: r.mfr, views: viewsOf(r.mfr) }
      : n && n.known !== false ? { address: n.address, name: n.name || n.title || "the machine", mfr: "stern", views: viewsOf("stern") } : null;
  };
  const choices = [...rows.filter((r) => r.address).map((r) => r.address), ...net.filter((n) => n.known !== false).map((n) => n.address)]
    .filter((a, i, all) => all.indexOf(a) === i);
  const lastPick = useRef("");
  if (m.remote) lastPick.current = m.remote;
  const target = m.remote ? asTarget(m.remote) : null;
  const shownAddr = target ? target.address : choices.includes(lastPick.current) ? lastPick.current
    : choices.find((a) => online[a] === true) || choices[0] || "";
  const shown = target || (shownAddr ? asTarget(shownAddr) : null);
  const details = target ? html`<${MachineRemote} address=${target.address} name=${target.name} mfr=${target.mfr} on=${online[target.address]}
    buttons=${(m.buttons || {})[target.mfr] || []} />` : null;
  const found = net.map((n) => html`<div class=${cx("mach-item", m.remote === n.address && "open")} data-addr=${n.address} key=${n.address}><div class="mach-row mach-net">
    <span class="sx-logo mach-ic" aria-hidden="true"><${Icon} name="globe" /></span>
    <div class="stack grow" style="gap:2px;min-width:0">
      <div class="row wrap" style="gap:2px 10px;align-items:baseline">
        ${n.known === false ? html`<span class="t">${n.name || MACH.unknown}</span>`
          : html`<button type="button" class="t mach-name" ...${tip(MACH.netName(n))} onClick=${() => call("shellx.machines_name_network", n.address)}>${n.name || n.title || "A Stern machine"}<${Icon} name="edit" /></button>`}
        ${n.name && n.title ? html`<span class="notr muted">${n.title}</span>` : null}
        <${ServiceChip} v=${due["net:" + n.address]} id=${"net:" + n.address} />
        <${RulesChip} id=${"net:" + n.address} rules=${sx.rules} />
        ${n.build ? html`<span ...${tip(MACH.runs(n))}><${Chip} kind="info" sm>${n.build}<//></span>` : null}
        ${n.newer ? html`<button type="button" class="mach-newer" ...${tip(MACH.netNewer(n))} onClick=${() => call("shellx.machines_open_page", n.address)}><${Icon} name="star" />${n.newer} is out<${Icon} name="external" /></button>` : null}
      </div>
      <span class="muted small" ...${tip(MACH.online(n, online[n.address]))}><${Light} on=${online[n.address]} /><span class="mono">${n.address}</span>${online[n.address] === true ? " · online" : online[n.address] === false ? " · not answering" : ""}${n.announces === true ? html` · <span ...${tip(MACH.says)}>says where it is</span>` : ""}</span>
      <${PowerLine} v=${plugs["net:" + n.address]} />
      ${cards[n.address] ? html`<${CardLine} v=${cards[n.address]} />` : null}
      ${n.known === false ? html`<span class="muted small">${MACH.unknownText(n)}</span>` : null}
    </div>
    <${PowerButton} v=${plugs["net:" + n.address]} />
    ${n.known === false ? html`<${Button} size="sm" icon="trash" onClick=${() => call("shellx.machines_forget_network", n.address)}>Forget<//>`
      : html`<${RemoteButton} address=${n.address} name=${n.name || n.title || "the machine"} on=${online[n.address]} open=${m.remote === n.address} view=${m.remote_view} mfr="stern" />`}
    ${n.known !== false && n.announces === false && online[n.address] === true ? html`<${Button} size="sm" icon="globe" cls="sx-mach-announce" disabled=${running} title=${MACH.announce(n)} onClick=${() => call("shellx.machines_announce_on", n.address)}>Find it by itself…<//>` : null}
    ${n.newer ? html`<${GetButton} menu=${true} target=${n.address} t=${n} stock=${true} busy=${getting} />` : null}
    ${n.known === false ? null : html`<${Button} size="sm" kind="ghost" icon="more" title="More" onClick=${(e) => openShellMenu(e.currentTarget, [
      { label: "Name this machine…", icon: "edit", onClick: () => call("shellx.machines_name_network", n.address) },
      // Simon (2026-12-13): "Remove the top 'add with its card image'" - kept here, so the machine can still be
      // added linked to its address (its light, its card's details and Send to machine)
      ...(rows.some((r) => r.address === n.address) ? [] : [{ label: "Add to Your machines with its card image…", icon: "plus", disabled: running,
        onClick: () => call("shellx.machines_add_network", n.address) }]),
      { sep: true },
      { label: "Remote access on the Network tab", icon: "globe", onClick: () => goMachine("network", n.address) },
      { label: "Machine health", icon: "wave", onClick: () => goMachine("health", n.address) },
      ...serviceMenu("net:" + n.address),
      ...powerMenu("net:" + n.address),
      ...rulesMenu("net:" + n.address, sx.rules),
      { sep: true },
      { label: "Forget this machine", icon: "trash", onClick: () => call("shellx.machines_forget_network", n.address) },
    ])} />`}
  </div>
  </div>`);
  // Simon (2026-12-13): "Move all the network stuff to the top. This is the primary best method of adding a machine."
  // One search button inside the network section looks for both kinds of machine and the router.
  const busy = m.finding === true || !!(sx.netlook && sx.netlook.looking);
  const find = html`<${Button} kind="primary" cls="sx-mach-find" icon="search" disabled=${busy} busy=${busy} done=${m.find_kind === "ok"} title=${MACH.find} onClick=${() => call("shellx.machines_find")}>${busy ? "Searching…" : "Search my network"}<//>`;
  const findLine = m.finding ? html`<div class="mach-find row" style="gap:10px;align-items:center"><div class="grow"><${Progress} pct=${m.find_pct || 0} /></div><span class="muted small">${m.find_note}</span></div>`
    : m.find_note ? html`<div class=${cx("mach-find small", m.find_kind === "err" ? "err-ink" : m.find_kind === "ok" ? "ok-ink" : "muted")}>${m.find_note}</div>` : null;
  const add = html`<${Button} icon="plus" disabled=${running} title=${MACH.add} onClick=${() => call("shellx.machines_add")}>Add from a file…<//>`;
  // PAD-2443: the check for new code works for machines found on the network too, so it shows with either list
  const watch = html`<div class="row" style="gap:8px;align-items:center">
    <${Check} checked=${m.watch === true} title=${MACH.watch} label="Check for new game code once a day"
      onChange=${(v) => call("shellx.machines_set_watch", v)} />
    <${Button} size="sm" cls="mach-check" icon="search" busy=${m.checking} disabled=${m.checking} title=${MACH.check} onClick=${() => call("shellx.machines_check_now")}>Check now<//></div>`;
  // PAD-2553
  const overnight = m.overnight_offered ? html`<${Check} checked=${m.overnight === true} title=${MACH.overnight} label="Build updates overnight"
    onChange=${(v) => call("shellx.machines_set_overnight", v)} />` : null;
  const night = m.overnight_text ? html`<div class="muted small mach-night">${m.overnight_text}</div>` : null;
  const note = m.watch_text ? html`<span class="muted small grow mach-opts-note">${m.watch_text}</span>` : null;
  const at = `top:${box.top}px;left:${box.left}px`;
  return html`<div class="mach-drop-scrim" style=${at} onClick=${() => call("shellx.machines_close")} aria-hidden="true"></div>
  <div class="mach-drop" style=${at}><div class="mach-frame" role="region" aria-label="My machines">
  <div class=${cx("mach-scroll sx-mach-page", target && "md-pushed")} style=${`--md-w:${slideW}px`}>
    <div class="row" style="align-items:flex-start;gap:12px 24px">
      <div class="grow"><h1 class="h1" style="font-size:26px;margin:0">My machines</h1>
        <p class="dim" style="margin:4px 0 0">${rows.length ? MACH.sum(rows, net, online, m.newer_count) : MACH.lede}</p></div>
      <${SheetClose} cls="sx-mach-close" onClick=${() => call("shellx.machines_close")} />
    </div>
    <${MakerGet} g=${sx.maker_get} running=${running} />
    <section class="mach mach-netsec">
      <div class="mach-sec-hd">
        <span class="sx-logo mach-ic" aria-hidden="true"><${Icon} name="globe" /></span>
        <div class="grow"><h2 class="h2" style="margin:0">${MACH.netSecHead}</h2><p class="dim small" style="margin:2px 0 0">${MACH.netSecText}</p></div>
        ${find}
      </div>
      ${findLine}
      <div class="mach-sub"><div class="mach-sub-h">${MACH.padHead}</div>
        ${net.length ? html`<${MoveList} class="mach-list" arrive=${arrive}>${found}<//>`
          : html`<div class="row mach-none"><span class="muted small grow">${MACH.wayNetNone}</span>
              <${Button} size="sm" icon="globe" onClick=${() => call("shellx.machines_go_network")}>Network tab<//></div>`}</div>
      ${!rows.length && net.some((n) => n.known !== false) ? html`<div class="row wrap mach-opts">${watch}${note}</div>` : null}
      <${StockMachines} nl=${sx.netlook} />
      <${NetPanel} nl=${sx.netlook} />
    </section>
    <div class="mach-byhand">
      <span class="mach-byhand-ic" aria-hidden="true"><${Icon} name="sd" /></span>
      <div class="grow"><b>${MACH.wayCard}</b> <span class="dim small">${MACH.wayCardText}</span></div>
      <div class="mach-byhand-btns">${add}
        <${Button} icon="plus" title="Adds any machine by its name alone, to keep its service log or switch it on and off with a smart plug." onClick=${addByName}>Add by name…<//></div>
    </div>
    <${OwnMachines} power=${sx.power} due=${due} />
    ${rows.length ? html`<section class="mach">
      <div><h2 class="h2" style="margin:0">${MACH.mineHead}</h2><p class="dim small" style="margin:2px 0 0">${MACH.mineText}</p></div>
      <${MoveList} class="mach-list" arrive=${arrive}>${rows.map((r) => html`<${MachineRow} key=${r.id} r=${r} on=${online[r.address]} remote=${m.remote} view=${m.remote_view} card=${cards[r.address]} getting=${getting} power=${plugs[r.id]} rules=${sx.rules} service=${due[r.id]} />`)}<//>
      <div class="row wrap mach-opts">
        ${watch}
        ${overnight}
        <div class="row" style="gap:6px;align-items:center">
          <${Check} checked=${(m.backup || {}).auto !== false} title=${MACH.backup} label="Back up settings and scores by itself"
            onChange=${(v) => call("shellx.machines_set_backup", v, null)} />
          <${Select} sm width=${92} title=${MACH.keep} disabled=${(m.backup || {}).auto === false} value=${String((m.backup || {}).keep || 5)}
            options=${[1, 3, 5, 10, 20, 50].map((n) => ({ value: String(n), label: "keep " + n }))}
            onChange=${(v) => call("shellx.machines_set_backup", null, parseInt(v, 10))} />
        </div>
        ${note}
      </div>
      ${night}</section>` : null}
  </div>
  <${MachSlide} target=${target} shown=${shown} choices=${choices.map((a) => ({ value: a, label: (asTarget(a) || {}).name || a }))}
    view=${m.remote_view || "boot"} sv=${sv} on=${shown ? online[shown.address] : null}
    details=${details} width=${slideW} setWidth=${setSlideW} />
  </div></div>`;
}

// --------------------------------------------------------------- picker
// The manufacturer picker (gui/picker.py): a letter logo in the maker's
// colour, the name and its EXTRACT ONLY / BETA badge, the game count and
// file types, the games (an unsupported one greyed, its reason on hover) and
// the whole list on hover of the card.
function Picker({ shell }) {
  const sx = useNs("shellx");
  const cards = sx.picker && sx.picker.length ? sx.picker : (shell.mfrs || []).map((m) => ({ ...m, stats: "", letter: "", peek: "" }));
  return html`<div class="picker"><div class="inner">
    <div class="row" style="align-items:flex-end;gap:16px">
      <div class="grow"><div class="eyebrow">Pinball Asset Decryptor</div><h1 class="h1" style="font-size:28px">Choose a manufacturer</h1>
        <p class="dim" style="margin:6px 0 0">Pick the maker of the game you are working on. You can switch at any time from the project menu in the top bar.</p>
        <div class="row wrap" style="margin:12px 0 0;gap:8px 12px"><${Button} icon="play" cls="sx-gs-start" onClick=${() => call("shellx.getting_started_open")}>Getting started<//>
          <span class="dim">New here? Short videos show the common jobs.</span>
          <${Button} icon="shelf" onClick=${() => call("shellx.games_open")}>Showcase<//></div></div>
      ${shell.mfr ? html`<${Button} onClick=${() => call("ui.pick_manufacturer", shell.mfr.key)}>Back to ${shell.mfr.display}<//>` : null}
    </div>
    <div class="grid">
      ${cards.map((m) => html`<button type="button" class="mfrcard" onClick=${(e) => {
            // another maker's tabs, and on the first pick which one is open, come after the page has turned:
            // without them it is an empty page
            let tabs = !!shell.mfr && shell.mfr.key === m.key && (shell.tabs || []).length > 0, tab = !!shell.tab;
            growPage(e.currentTarget, (ev, st) => ev.t === "state" && ev.ns === "shell" && (st.shell || {}).view === "picker"
              && !!ev.patch.view && ev.patch.view !== "picker",
              (ev) => {
                if (ev.t === "state" && ev.ns === "shell") {
                  tabs = tabs || (ev.patch.tabs || []).length > 0;
                  tab = tab || !!ev.patch.tab;
                }
                return tabs && tab;
              });
            call("ui.pick_manufacturer", m.key);
          }}
          ...${tip(m.tip)} aria-label=${m.display + (m.badge ? ", " + m.badge : "")}>
        <div class="row" style="align-items:flex-start">
          ${m.letter ? html`<span class=${cx("sx-logo", m.letter.length > 2 && "long")} style=${m.color ? "background:" + m.color : ""} aria-hidden="true">${m.letter}</span>` : null}
          <div class="stack grow" style="gap:2px">
            <div class="row wrap" style="gap:4px 8px"><span class="t notr">${m.display}</span>
              ${m.badge ? html`<span class=${cx("sx-badge", m.beta ? "beta" : "")}>${m.badge}</span>` : null}</div>
            ${m.stats ? html`<div class="muted small">${m.stats}</div>` : null}
          </div>
        </div>
        <div class="games">${(m.games || []).slice(0, 14).map((g, i) => html`${i ? " · " : ""}<span class=${g.supported ? "notr" : "sx-unsup notr"} title=${g.supported ? undefined : (g.reason ? g.display + " — " + g.reason : g.display + " — not supported")}>${g.display}</span>`)}${(m.games || []).length > 14 ? html` · <span class="muted">+${m.games.length - 14} more</span>` : ""}</div>
      </button>`)}
    </div>
  </div></div>`;
}

// The Getting started page (PAD-813, webui/shellx_getting_started.py): a short
// video and a few steps for each job a new user comes for.  It takes the
// place of the picker or the tab while it is open; the top bar stays, and
// its Getting started button (when shown) closes it again.
function GettingStarted({ shell }) {
  const sx = useNs("shellx");
  const gs = sx.getting_started || { tasks: [], flow: [] };
  const tasks = gs.tasks || [];
  const [pick, setPick] = useState(() => (tasks[0] || {}).id);
  const cur = tasks.find((t) => t.id === pick) || tasks[0] || { steps: [] };
  const working = shell.view === "mfr";
  const canGo = working && !!tabFor(cur.tab, shell.tabs);
  const walk = canWalk(cur, shell);
  const vid = useRef(null);
  useEffect(() => { if (vid.current) vid.current.load(); }, [cur.id]);
  const close = () => call("shellx.getting_started_close");
  useSheetClose(close);
  return html`<div class="picker sx-sheet-wrap sx-gs"><div class="inner sx-sheet" role="region" aria-label="Getting started">
    <div class="row wrap" style="align-items:flex-end;gap:12px 24px">
      <div class="grow"><div class="eyebrow">Pinball Asset Decryptor</div><h1 class="h1" style="font-size:28px">Getting started</h1>
        <p class="dim" style="margin:6px 0 0">Pick what you want to do. Each one is a short video and a few steps.</p></div>
      <div class="sx-gs-ticks">
        <${Check} checked=${!!gs.at_launch} label="Show this when the app opens"
          onChange=${(v) => call("shellx.getting_started_at_launch", v)} />
        <${Check} checked=${gsInBar(sx)} label=${GS_IN_BAR} cls="sx-gs-inbar"
          title="On by default. With it off, open this page from the gear menu."
          onChange=${(v) => call("shellx.getting_started_in_bar", v)} />
      </div>
      <${SheetClose} cls="sx-gs-close" onClick=${close} />
    </div>
    <ol class="sx-gs-flow">${(gs.flow || []).map((f, i) => html`<li><span class="n">${i + 1}</span><b>${f.tab}</b><span class="dim">${f.what}</span></li>`)}</ol>
    <div class="sx-gs-main">
      <div class="sx-gs-video">
        ${cur.video ? html`<video ref=${vid} controls preload="metadata" playsinline aria-label=${cur.title}
            poster=${cur.poster ? mediaUrl(cur.poster) : undefined} src=${mediaUrl(cur.video)}></video>`
          : html`<div class="sx-gs-novideo"><${Icon} name="film" cls="lg" /><span>The video for this one is not in this build.</span></div>`}
      </div>
      <aside class="sx-gs-steps">
        <h2 class="h2">${cur.title}</h2>
        <ol>${(cur.steps || []).map((s, i) => html`<li><span class="n">${i + 1}</span><span>${s}</span></li>`)}</ol>
        <div class="row wrap" style="gap:8px">
          <${Button} kind="primary" icon="play" disabled=${!walk.ok} onClick=${() => startShowMe(cur)}
            title=${walk.ok ? "Lights each control in turn and waits for you to use it." : ""}>Show me<//>
          ${cur.tab ? html`<${Button} kind="ghost" onClick=${() => call("shellx.getting_started_go", cur.id)}>${canGo ? cur.go : "Choose a manufacturer"}<//>` : null}
        </div>
        ${walk.ok ? null : html`<p class="muted small" style="margin:0">${walk.why}</p>`}
      </aside>
    </div>
    <div class="sx-gs-tasks">
      ${tasks.map((t) => html`<button type="button" class=${cx("sx-gs-task", t.id === cur.id && "on")}
          aria-pressed=${t.id === cur.id ? "true" : "false"} onClick=${() => setPick(t.id)}>
        <span class="sx-gs-thumb">${t.poster ? html`<img src=${mediaUrl(t.poster)} alt="" />` : html`<${Icon} name="film" />`}</span>
        <span class="t">${t.title}</span>
      </button>`)}
    </div>
    ${gs.note ? html`<p class="muted small" style="margin:0">${gs.note}</p>` : null}
    ${(gs.problems || []).length ? html`<section class="sx-gs-probs">
      <h2 class="h2">If something goes wrong</h2>
      <dl>${gs.problems.map((p) => html`<div><dt>${p.title}</dt><dd>${p.text}</dd></div>`)}</dl>
      <p class="small" style="margin:0"><a href="#" class="sx-gs-guide" onClick=${(e) => { e.preventDefault(); call("shellx.getting_started_guide", "common_problems"); }}>More common problems and their fixes</a>
        <span class="muted"> · </span><a href="#" class="sx-gs-guide" onClick=${(e) => { e.preventDefault(); call("shellx.getting_started_guide", "getting_started"); }}>Your first mod, written out step by step</a>
        <span class="muted"> · </span><a href="#" class="sx-gs-guide" onClick=${(e) => { e.preventDefault(); call("shellx.getting_started_guide", "stern_updates"); }}>Stern updates on a card made with PAD</a></p>
    </section>` : null}
  </div></div>`;
}

// The first-launch disclaimer (gui/disclaimer.py): "I Agree" or "Quit".  It
// is a GATE, as in Tk (app.py shows it before any window exists): Shell
// draws nothing else while it is up, so no menu or window can be reached
// behind it.  Focus starts on I Agree; Enter agrees and Escape quits (Tk's
// bindings), except that Enter on a focused Quit is that button's own click.
function Disclaimer({ shell }) {
  const box = useRef(null);
  const answered = useRef(false);
  const answer = async (yes) => {
    if (answered.current) return;
    answered.current = true;
    const r = await call("shell.accept_disclaimer", !!yes);
    if (r === undefined) answered.current = false;      // the call failed: let them try again
  };
  useEffect(() => {
    const agree = box.current && box.current.querySelector(".sx-agree");
    if (agree) agree.focus();
    const onKey = (e) => {
      if (((state.modals && state.modals.open) || []).length) return;   // a question from Python is on top
      if (e.key === "Escape") { e.preventDefault(); answer(false); }
      else if (e.key === "Enter") {
        const a = document.activeElement;
        if (a && a.classList && a.classList.contains("sx-quit")) return;
        e.preventDefault();
        answer(true);
      }
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, []);
  const title = shell.disclaimer_title || "Important — Read Before Use";
  return html`<div class="scrim sx-gate"><div class="modal wide sx-disc" ref=${box} role="dialog" aria-modal="true" aria-label=${title}>
    <div class="hd"><span class="icon-w"><${Icon} name="warn" cls="lg" /></span><span class="h2">${title}</span></div>
    <div class="bd">${shell.disclaimer_header ? html`<div class="h2">${shell.disclaimer_header}</div>` : null}
      <div class="msg sx-disclaimer">${shell.disclaimer_text || "This tool changes game files and SD cards. Keep a backup of every original image and card. You use it at your own risk."}</div></div>
    <div class="ft"><${Button} cls="sx-quit" onClick=${() => answer(false)}>Quit<//><${Button} kind="primary" cls="sx-agree" onClick=${() => answer(true)}>I Agree<//></div>
  </div></div>`;
}

// ---------------------------------------------------------------- shell
export function Shell() {
  const shell = useNs("shell");
  const sx = useNs("shellx");
  const gsOpen = !!(sx.getting_started && sx.getting_started.open);
  const machOpen = !!(sx.machines && sx.machines.open);
  const cgOpen = !!(sx.games && sx.games.open);
  const [logOpen, setLogOpen] = useState(() => { try { return localStorage.getItem("pad.log.open") !== "0"; } catch (e) { return true; } });
  const [logH, setLogH] = useState(() => { try { return Number(localStorage.getItem("pad.log.h")) || 150; } catch (e) { return 150; } });
  useEffect(() => { try { localStorage.setItem("pad.log.open", logOpen ? "1" : "0"); localStorage.setItem("pad.log.h", String(Math.round(logH))); } catch (e) {} }, [logOpen, logH]);
  const [finding, setFinding] = useState(null);           // Find anything (PAD-2546): the menu actions as it opened
  const openFind = () => { const now = state.shell || {}; if (now.view && !now.disclaimer && !now.opening) setFinding(findMenus(now)); };
  useFindKey(openFind);
  useEffect(() => applyZoom(shell.zoom), [shell.zoom]);
  // Simon (2026-12-04): the mouse's back / forward buttons (and Alt+Left / Alt+Right) go through the tabs visited
  const paged = { playopts: useNs("playopts"), network: useNs("network") };
  useNavHistory(shell.tab, (paged[shell.tab] || {}).sub);
  useEffect(() => applyTheme(shell.theme), [shell.theme]);
  useEffect(() => {       // PAD-2291: a job's notice is for someone who is not looking
    const say = () => call("shellx.window_focus", document.hasFocus());
    window.addEventListener("focus", say); window.addEventListener("blur", say);
    return () => { window.removeEventListener("focus", say); window.removeEventListener("blur", say); };
  }, []);
  useEffect(() => { setLanguage(shell.lang || "en"); }, [shell.lang]);
  useEffect(() => { document.title = shell.title || "Pinball Asset Decryptor"; }, [shell.title]);
  // The starting screen (index.html's bouncing ball, PAD-1628) leaves once a
  // first screen is drawn: at once for the ones the shell draws itself, and
  // when the first tab is in for a project (TabHost; the timer is only the
  // net under it).
  const started = !!shell.disclaimer || (!!shell.view && !shell.opening);
  const ownScreen = !!shell.disclaimer || gsOpen || cgOpen || shell.view === "picker";
  useEffect(() => {
    if (!started) return undefined;
    if (ownScreen) { dismissPageBoot(); return undefined; }
    const t = setTimeout(dismissPageBoot, 2500);
    return () => clearTimeout(t);
  }, [started, ownScreen]);
  useEvent("clipboard", (e) => { if (navigator.clipboard) navigator.clipboard.writeText(e.text).catch(() => {}); }, []);
  useEvent("open_url", (e) => window.open(e.url, "_blank"), []);
  // hot reload (a development checkout only; webui/devreload.py): a saved
  // stylesheet is swapped in place, anything else reloads the page, whose
  // state all lives in Python and comes straight back
  useEvent("dev_reload", (e) => {
    if (e.kind !== "css") { location.reload(); return; }
    const stamp = "v=" + Date.now();
    for (const l of document.querySelectorAll('link[rel="stylesheet"]')) {
      const u = new URL(l.href, location.href);
      if (!u.pathname.startsWith("/static/")) continue;
      const fresh = l.cloneNode();
      fresh.href = u.pathname + "?" + stamp;
      fresh.onload = () => l.remove();
      l.after(fresh);
    }
  }, []);
  useEffect(() => {
    const onKey = (e) => {
      if (!(e.ctrlKey || e.metaKey)) return;
      if (e.key === "=" || e.key === "+") { e.preventDefault(); stepZoom(1); }
      else if (e.key === "-" || e.key === "_") { e.preventDefault(); stepZoom(-1); }
      else if (e.key === "0") { e.preventDefault(); stepZoom(0); }
    };
    window.addEventListener("keydown", onKey);
    window.addEventListener("keydown", refreshKey);
    window.addEventListener("wheel", onZoomWheel, { passive: false });
    return () => {
      window.removeEventListener("keydown", onKey);
      window.removeEventListener("keydown", refreshKey);
      window.removeEventListener("wheel", onZoomWheel);
    };
  }, []);
  // the first-launch disclaimer is a gate: nothing else until it is answered
  // (Python's own questions can still show, above it)
  if (shell.disclaimer) {
    return html`<div class="app">
      <${Disclaimer} shell=${shell} />
      <${Toasts} shell=${shell} />
      <${DialogHost} />
    </div>`;
  }
  // shell.opening: the last project is still being opened (PAD-1545)
  // (index.html's bouncing ball is still over the window: nothing to draw)
  if (!shell.view || shell.opening) return html`<div class="app"></div>`;
  return html`<div class="app">
    <${TopBar} shell=${shell} onFind=${openFind} />
    <${Banners} shell=${shell} />
    <div class="withpanel"><div class="rest">
    ${gsOpen ? html`<${GettingStarted} shell=${shell} />` : cgOpen ? html`<${CustomGames} useSheetClose=${useSheetClose} />` : shell.view === "picker" ? html`<${Picker} shell=${shell} />` : html`
      <${Prereqs} shell=${shell} />
      <div class="body">
        <${Rail} shell=${shell} />
        <${RailSplit} />
        <main class="main">
          <${LockBanner} shell=${shell} />
          <${KeyLockedPage} shell=${shell}><${TabHost} ns=${shell.tab} /><//>
          <${LogSplit} open=${logOpen} setOpen=${setLogOpen} height=${logH} setHeight=${setLogH} />
          <${StatusBar} />
          <${LogHead} open=${logOpen} setOpen=${setLogOpen} />
          <${LogDrawer} open=${logOpen} height=${logH} setHeight=${setLogH} />
        </main>
      </div>`}
    </div><${AgentPanel} onSize=${applyBreakpoints} /></div>
    <${AgentMotion} />
    ${machOpen && !gsOpen ? html`<${MyMachines} shell=${shell} />` : null}
    <${Toasts} shell=${shell} />
    <${ShellxOverlays} />
    <${WriteOverlays} />
    <${FontsWindow} />
    ${finding ? html`<${FindBox} shell=${shell} menus=${finding} onClose=${() => setFinding(null)} />` : null}
    <${ShowMe} />
    <${DialogHost} />
  </div>`;
}

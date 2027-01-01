// The app's one motion system (PAD-2294).  The timings are app.css's --dur-* and --ease-* tokens and most of the
// movement is plain CSS there; this file does what CSS can't: bring a page in when the tab changes, and let a dialog or a
// menu that has already gone fade out.
//
// The leaving part is a copy that nothing else can see.  When a dialog is closed its element is taken out of the page at
// once, as it always was, so Escape, "is a dialog open" and focus never meet a dialog on its way out.  watchLeaving() sees
// the element go and puts it back as a picture for a tenth of a second: inert, without its class names, ids and role.

export const EASE_OUT = "cubic-bezier(.2,.75,.25,1)";

// Overlays that leave with a fade.  An inline .mh-wrap is part of its page, not an overlay.
export const OVERLAYS = ".scrim, .mach-drop, .mach-drop-scrim, .mh-wrap:not(.mh-inline), .jjpm-scrim, .pf-pop, .plg-big, "
  + ".pm-loz-pop, .vme-scrim, .vms-scrim";
// Windows that float over a page and leave it usable (PAD-2471). They open and leave like a dialog, but aren't one: Escape's
// "is a dialog open" (fan.js) asks for OVERLAYS only. The tool window leaves with the layer it stands in.
export const FLOATS = ".sx-float, .x-float, .vid-qwin, .org-win, .toolwin-layer";
const LEFT = ".leaving";

// Nothing moves for a computer set to reduce motion, nor on a page a script drives (captures and tests want a settled
// page); ?motion=1 turns it back on for a script that looks at the motion itself.
export function wantsStill(nav, search) {
  const q = new URLSearchParams(search || "");
  if (q.get("motion") === "1") return false;
  return !!(nav && nav.webdriver) || q.has("settle");
}
export function still() {
  if (typeof document === "undefined") return true;
  return document.documentElement.classList.contains("still")
    || (typeof matchMedia === "function" && matchMedia("(prefers-reduced-motion: reduce)").matches);
}

// A thumbnail or a card is growing into what it opens (morph.js).  That is the whole of the motion then: the page or dialog
// it opens doesn't fade in as well, and what it closes leaves no picture.
export function morphing(doc = document) {
  const root = doc && doc.documentElement;
  return !!(root && root.classList && root.classList.contains("morphing"));
}

// A duration token in ms: "120ms" or ".12s"; 0 when nothing moves.
export function toMs(text) {
  const m = /^\s*([\d.]+)(m?s)\s*$/.exec(text || "");
  return m ? Number(m[1]) * (m[2] === "s" ? 1000 : 1) : 0;
}
export function dur(token) {
  return still() ? 0 : toMs(getComputedStyle(document.documentElement).getPropertyValue(token));
}

// ---------------------------------------------------------------- details that fold
// Opens or closes a <details> with a height move (PAD-2476).  body is the one element under its summary, and must clip.  Asked
// again half way it turns round from where it is.
const folds = new WeakMap();   // details -> its running move
export function foldTo(details, body, open) {
  const ms = body && body.animate ? dur("--dur") : 0;
  const was = folds.get(details);
  const from = was ? body.offsetHeight : open ? 0 : body && body.offsetHeight;
  if (was) { was.cancel(); folds.delete(details); }
  if (!ms) { details.open = open; return; }
  details.open = true;
  const full = body.offsetHeight;
  const move = body.animate([{ height: from + "px", opacity: full ? from / full : 0 },
    { height: (open ? full : 0) + "px", opacity: open ? 1 : 0 }], { duration: ms, easing: EASE_OUT, fill: "forwards" });
  folds.set(details, move);
  move.onfinish = () => {
    folds.delete(details);
    if (!open) details.open = false;
    move.cancel();
  };
}

// ---------------------------------------------------------------- pages
// A page that was just switched to: fades in and rises 6 px.  No transform stays behind (it would move the dialogs and
// menus the page places itself).
export function enterPage(el) {
  const ms = el && el.animate && !morphing() ? dur("--dur") : 0;
  if (!ms) return null;
  return el.animate([{ opacity: 0, transform: "translateY(6px)" }, { opacity: 1, transform: "none" }], { duration: ms, easing: EASE_OUT });
}

// ---------------------------------------------------------------- leaving
const scrolled = new WeakMap();          // overlay -> the parts of it that were scrolled, and how far

function noteScroll(e) {
  const el = e.target;
  const over = el && el.closest ? el.closest(OVERLAYS + ", " + FLOATS + ", .menu") : null;
  if (!over) return;
  if (!scrolled.has(over)) scrolled.set(over, new Map());
  scrolled.get(over).set(el, [el.scrollLeft, el.scrollTop]);
}

// Make a removed element a picture of itself: no name, id or role a lookup could find it by.
function toGhost(el) {
  const all = [el, ...el.querySelectorAll("*")];
  for (const n of all) {
    for (const c of ["scrim", "menu"]) if (n.classList.contains(c)) n.classList.replace(c, c + "-out");
    for (const a of ["id", "role", "aria-modal", "aria-live", "autofocus"]) n.removeAttribute(a);
    if (n.pause) { try { n.pause(); } catch (e) { /* nothing was playing */ } }
  }
  el.classList.add("leaving");
  el.inert = true;
  el.setAttribute("aria-hidden", "true");
}

function drop(ghost) {
  const box = ghost._ghostBox || ghost;
  box.remove();
}

// A dialog can have a way of its own to leave (core/dock.js: into its job's chip): fn(picture) moves it and returns a promise
// for the end of that, or null to let it fade as any other.
let fold = null;
export function setFold(fn) { fold = fn; }

// Show el again under parent and take it away when its animation is over.
function leave(el, parent, box) {
  const ms = dur("--dur-fast");
  if (!ms) return;
  const marks = scrolled.get(el);
  toGhost(el);
  if (box) { box.appendChild(el); el._ghostBox = box; }
  parent.appendChild(box || el);
  if (marks) marks.forEach(([x, y], n) => { n.scrollLeft = x; n.scrollTop = y; });
  const over = () => drop(el);
  const own = fold && fold(el);
  if (own) {
    own.then(over);
    setTimeout(over, dur("--dur-slow") * 4);
    return;
  }
  const runs = el.getAnimations ? el.getAnimations({ subtree: true }).map((a) => a.finished) : [];
  if (runs.length) Promise.allSettled(runs).then(over);
  setTimeout(over, runs.length ? ms * 4 : ms);         // the backstop: a hidden window may not run animations at all
}

// A copy of an open menu to fade out once the menu itself is closed: closing empties it.  null when nothing moves.
export function pictureOf(menu) {
  if (!menu || !dur("--dur-fast")) return null;
  const copy = menu.cloneNode(true);
  scrolled.set(copy, new Map([[copy, [menu.scrollLeft, menu.scrollTop]]]));
  return copy;
}

// A menu that was just closed (ui.js closeMenu), as pictureOf() kept it: it hung in its own box on the page, and leaves in one.
export function leaveMenu(menu, boxClass) {
  if (!menu || !dur("--dur-fast")) return;
  const box = document.createElement("div");
  if (boxClass) box.className = boxClass;
  leave(menu, document.body, box);
}
export function dropLeavingMenus() {
  document.querySelectorAll(".menu-out" + LEFT).forEach(drop);
}

// Preact takes a dialog's inner pieces out of it one by one before the dialog itself.  The records say what came out of
// where, so going back through them puts the dialog together again as it was on the screen.
export function refill(records, root) {
  for (const r of [...records].reverse()) {
    if (!root.contains(r.target)) continue;
    for (const n of r.addedNodes) if (n.parentNode === r.target) r.target.removeChild(n);
    const next = r.nextSibling && r.nextSibling.parentNode === r.target ? r.nextSibling : null;
    for (const n of r.removedNodes) if (!n.isConnected) r.target.insertBefore(n, next);
  }
}

const isOverlay = (n) => n.nodeType === 1 && n.matches(OVERLAYS + ", " + FLOATS) && !n.classList.contains("leaving");
const kindOf = (n) => ["scrim", "vme-scrim", "vms-scrim", "jjpm-scrim", "mh-wrap", "mach-drop-scrim", "mach-drop"]
  .find((c) => n.classList.contains(c) || n.classList.contains(c + "-out")) || n.className;

// One look at what a change of the page took out and put in.  A dialog that gives way to another keeps the backdrop
// steady: the old one goes at once and the new one's backdrop does not fade in again.
export function onChange(records, doc = document) {
  const gone = new Map(), come = [], born = new Set();
  for (const r of records) {
    for (const n of r.addedNodes) born.add(n);
    for (const n of r.removedNodes) if (isOverlay(n) && !n.isConnected && r.target.isConnected && !born.has(n)) gone.set(n, r.target);
    for (const n of r.addedNodes) if (isOverlay(n) && n.isConnected) come.push(n);
  }
  if (!gone.size && !come.length) return;
  for (const n of come) {
    if (n.matches(FLOATS)) continue;               // two windows are side by side: one never stands in for the other
    const kind = kindOf(n);
    let swap = false;
    for (const old of [...gone.keys()]) if (kindOf(old) === kind) { gone.delete(old); swap = true; }
    doc.querySelectorAll(LEFT).forEach((g) => { if (kindOf(g) === kind) { drop(g); swap = true; } });
    if (swap) n.setAttribute("data-swap", "");
    if (morphing(doc)) n.setAttribute("data-morph", "");
  }
  if (morphing(doc)) return;
  gone.forEach((parent, n) => { if (dur("--dur-fast")) { refill(records, n); leave(n, parent); } });
}

export function startMotion() {
  if (wantsStill(navigator, location.search)) document.documentElement.classList.add("still");
  document.addEventListener("scroll", noteScroll, { capture: true, passive: true });
  new MutationObserver((records) => { if (!still()) onChange(records); }).observe(document.body, { childList: true, subtree: true });
}

// ---------------------------------------------------------------- lists whose rows leave
// The rows of a list with those that just left it kept for ms more: [{ item, out }], in the order they came.  was is what
// this returned the last time.
export function keepLeaving(was, items, ms, now) {
  const live = new Map(items.map((t) => [t.id, t]));
  const rows = was.map((r) => (live.has(r.item.id) ? { item: live.get(r.item.id), out: 0 } : { item: r.item, out: r.out || now }))
    .filter((r) => !r.out || now - r.out < ms);
  const have = new Set(was.map((r) => r.item.id));
  items.forEach((t) => { if (!have.has(t.id)) rows.push({ item: t, out: 0 }); });
  return rows;
}

// Did the work behind a button succeed?  Only an answer that says so: a call that failed answers undefined, one that was
// cancelled false, null or "", and many answer {ok: false} or {error}.
export function worked(r) {
  return !!r && r.ok !== false && !r.error && !r.cancelled;
}

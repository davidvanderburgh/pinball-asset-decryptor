// PAD-2618: undo you can see.  After an Undo or a Redo, what it changed is scrolled into view and flashes once, with the
// same look on every tab (app.css, [data-undone]).
//
// A tab says what moved with a token {seq, keys}: seq goes up with every undo and redo, keys are the rows, blocks or
// controls it changed.  The page follows the token and not the click: the new state may be drawn before or after the
// click is answered.  A list that draws only the rows in view (ui.js Table) takes the token itself; everything else is
// found in the page by useUndoMark().
//
// The mark is an attribute and not a class: a redraw that sets the element's class leaves it alone.
import { useEffect, useRef } from "./ui.js";
import { still } from "./motion.js";

export const MARK_MS = 1300;     // how long the mark shows
const WAIT_MS = 2000;            // how long what changed may take to be drawn
const MOST = 60;                 // elements marked at once

const drawn = (el) => !!(el && el.getClientRects().length);

/** Goes true once for every new seq; the first one it is shown is where it starts from (a tab opened again, or one whose
 *  state comes in late, has nothing new to show). */
export function freshSeq() {
  let seen = null;
  return (token) => {
    const seq = token && token.seq;
    if (seq == null) return false;
    const fresh = seen !== null && seq !== seen;
    seen = seq;
    return fresh;
  };
}

/** Where a scroller has to go to show a row of its list, or null when the row is in view already.  *head*: the height
 *  of a heading that stays at the top. */
export function scrollFor(y, h, top, height, head = 0) {
  if (y >= top && y + h <= top + height - head) return null;
  return Math.max(0, Math.round(y - (height - head - h) / 2));
}

/** *then* once *read()* has stopped changing (a scroll has landed). Returns what calls it off. */
export function whenLanded(read, then) {
  let was = read(), same = 0, raf = 0;
  const start = performance.now();
  const look = () => {
    const now = read();
    same = now === was ? same + 1 : 0;
    was = now;
    if (same >= 4 || performance.now() - start > 1200) return then();
    raf = requestAnimationFrame(look);
  };
  raf = requestAnimationFrame(look);
  return () => cancelAnimationFrame(raf);
}

export const scrollWay = () => (still() ? "auto" : "smooth");

let stop = null;                 // calls off the mark that is showing

/** Marks what *find()* gives (an element, a list of them, or nothing yet), once it is in the page. *wait*: how long that may
 *  take. *jump()*: true to go there without a scroll. *then(els)*: once they are in view and marked. */
export function markChanged(find, { scroll = true, wait = WAIT_MS, jump = null, then = null } = {}) {
  if (stop) stop();
  let off = false, timer = 0, land = null;
  const on = new Set();
  const list = () => [].concat(find() || []).filter(drawn).slice(0, MOST);
  const mine = stop = () => {
    off = true;
    clearTimeout(timer);
    if (land) land();
    on.forEach((el) => el.removeAttribute("data-undone"));
    if (stop === mine) stop = null;
  };
  const put = (els) => els.forEach((el) => { if (!on.has(el)) { on.add(el); el.setAttribute("data-undone", ""); } });
  const show = (until) => {
    if (off) return;
    if (performance.now() >= until) return mine();
    put(list());                 // drawn again while it shows: the new element takes the mark over
    timer = setTimeout(() => show(until), 60);
  };
  const begin = performance.now();
  const look = () => {
    if (off) return;
    const els = list();
    if (!els.length) {
      if (performance.now() - begin > wait) return mine();
      timer = setTimeout(look, 40);
      return;
    }
    const first = els[0];
    const box = first.getBoundingClientRect();
    if (scroll) first.scrollIntoView({ behavior: jump && jump() ? "auto" : scrollWay(), block: box.height > innerHeight * .6 ? "nearest" : "center", inline: "nearest" });
    land = whenLanded(() => { const r = first.getBoundingClientRect(); return r.top + "," + r.left; },
      () => { land = null; show(performance.now() + MARK_MS); if (then && !off) then(list()); });
  };
  look();
  return mine;
}

/** Marks what *find(keys, token)* gives, once per undo or redo. */
export function useUndoMark(token, find) {
  const fresh = useRef(null);
  if (!fresh.current) fresh.current = freshSeq();
  const how = useRef(find);
  how.current = find;
  useEffect(() => {
    if (!fresh.current(token) || !(token.keys || []).length) return;
    markChanged(() => how.current(token.keys, token));
  }, [token && token.seq]);
}

/** Marks the boxes over a tab's list an undo ticked or unticked (keys "box:<name>"; *at*: their class without the name). A
 *  step that changed rows as well is the list's to show. */
export function useBoxMark(token, at) {
  useUndoMark(token, (keys) => (keys.every((k) => String(k).startsWith("box:"))
    ? keys.map((k) => document.querySelector(at + k.slice(4))) : null));
}

/** The elements under *root* whose attribute *name* is one of *keys*. */
export function byKeys(root, name, keys) {
  const want = new Set(keys.map(String));
  return root ? [...root.querySelectorAll(`[${name}]`)].filter((el) => want.has(el.getAttribute(name))) : [];
}

// ---------------------------------------------------------------- what an undo of a whole document changed
const same = (a, b) => a === b || JSON.stringify(a) === JSON.stringify(b);
const isObj = (x) => !!x && typeof x === "object";

// which of *b* stands for which of *a*: the longest run of equal entries kept in order, then, in the gaps between them,
// one against one
function pairUp(a, b) {
  const A = a.map((x) => JSON.stringify(x)), B = b.map((x) => JSON.stringify(x));
  const n = A.length, m = B.length;
  const L = Array.from({ length: n + 1 }, () => new Uint16Array(m + 1));
  for (let i = n - 1; i >= 0; i--) for (let j = m - 1; j >= 0; j--) L[i][j] = A[i] === B[j] ? L[i + 1][j + 1] + 1 : Math.max(L[i + 1][j], L[i][j + 1]);
  const gaps = [];
  let i = 0, j = 0, gi = 0, gj = 0;
  const shut = () => { if (i > gi || j > gj) gaps.push({ a: [gi, i], b: [gj, j] }); };
  while (i < n && j < m) {
    if (A[i] === B[j]) { shut(); i++; j++; gi = i; gj = j; }
    else if (L[i + 1][j] >= L[i][j + 1]) i++;
    else j++;
  }
  i = n; j = m; shut();
  return gaps;
}

/** The paths in *after* that differ from *before*, the smallest ones that say it: a block's own setting names the block, a
 *  block put in or moved names itself, one taken out names what stands where it was ("gone": true), or its list when that
 *  is empty.  Two plain documents; paths are lists of keys. */
export function changedPaths(before, after) {
  const out = [];
  const add = (path, gone) => out.push(gone ? Object.assign(path.slice(), { gone: true }) : path);
  const walk = (a, b, path) => {
    if (same(a, b)) return;
    if (Array.isArray(a) && Array.isArray(b)) {
      if (!b.some(isObj) && !a.some(isObj)) return add(path);
      pairUp(a, b).forEach(({ a: [a0, a1], b: [b0, b1] }) => {
        if (b1 === b0) return b.length ? add([...path, Math.min(b0, b.length - 1)], true) : add(path, true);
        for (let j = b0; j < b1; j++) {
          const i = a0 + (j - b0);
          if (a1 - a0 === b1 - b0 && isObj(a[i]) && isObj(b[j]) && a[i].kind === b[j].kind && a[i].op === b[j].op) walk(a[i], b[j], [...path, j]);
          else add([...path, j]);
        }
      });
      return;
    }
    if (isObj(a) && isObj(b) && !Array.isArray(a) && !Array.isArray(b)) {
      const keys = [...new Set([...Object.keys(b), ...Object.keys(a)])].filter((k) => !same(a[k], b[k]));
      const plain = keys.filter((k) => !(isObj(a[k]) && isObj(b[k])));
      if (plain.length && path.length) add(path);
      keys.forEach((k) => {
        if (!plain.includes(k)) walk(a[k], b[k], [...path, k]);
        else if (!path.length) add([k]);
      });
      return;
    }
    add(path);
  };
  walk(before, after, []);
  return out;
}

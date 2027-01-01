// PAD-2723: an Emulate tab's save states as a shelf: one tile for each, with the small picture of the game's screen the
// save kept (an older save has none and shows its slot's name).  Shared by the Spike 2 / Spike 3 tab (tabs/emulate.js)
// and every other maker's card (core/savestates.js).
//
// Motion: a state saved while the page is up drops onto the shelf; one that is loaded lifts off it for a moment.

import { html, cx, thumbUrl, useEffect, useLayoutEffect, useRef, useState } from "./ui.js";
import { loadCss } from "./loadcss.js";
import { lessMotion } from "./rowslide.js";

if (typeof document !== "undefined") loadCss("/static/css/tabs/stateshelf.css");

const NEW_S = 180;              // a save older than this was not made just now: another game's shelf, or a re-read list
const LIFT_MS = 700;            // stateshelf.css emu-tile-lift

// Which tiles have just been saved: `was` is the last list's {id: picture and time}, or null before the first one.
export function landed(was, rows, idOf, now) {
  if (!was) return [];
  return rows.filter((r) => was.get(idOf(r)) !== stamp(r) && now - Number(r.at || 0) < NEW_S).map(idOf);
}
export const stamp = (r) => (r.pic || "") + "|" + (r.at || "");

// Where an arrow key goes from tile i of n, in rows of `across`; -1 for a key that is not one.
export function stepTo(key, i, n, across) {
  if (!n) return -1;
  if (key === "Home") return 0;
  if (key === "End") return n - 1;
  const by = { ArrowLeft: -1, ArrowRight: 1, ArrowUp: -across, ArrowDown: across }[key];
  if (!by) return -1;
  if (i < 0) return 0;
  const to = i + by;
  return to < 0 || to >= n ? i : to;
}

// lift: {id, n}: the tile to lift, and a count that goes up at each press
export function StateShelf({ rows, idOf, selected, onSelect, showGame, empty, read, lift, label }) {
  const box = useRef(null), was = useRef(null);
  const [fresh, setFresh] = useState([]);
  const [up, setUp] = useState(null);
  // before the tile is painted: it would show in its place for a moment, then drop
  useLayoutEffect(() => {
    if (!read) return;
    const now = landed(was.current, rows, idOf, Date.now() / 1000);
    was.current = new Map(rows.map((r) => [idOf(r), stamp(r)]));
    if (now.length && !lessMotion()) setFresh(now);
  }, [rows, read]);
  useEffect(() => {
    if (!lift || !lift.n || lessMotion()) return undefined;
    setUp(lift.id);
    const t = setTimeout(() => setUp(null), LIFT_MS);
    return () => clearTimeout(t);
  }, [lift && lift.n]);
  const tile = (i) => box.current && box.current.querySelectorAll(".emu-tile")[i];
  const onKeyDown = (e) => {
    const top = tile(0) && tile(0).offsetTop;
    const across = Math.max(1, rows.filter((r, i) => tile(i) && tile(i).offsetTop === top).length);
    const to = stepTo(e.key, rows.findIndex((r) => idOf(r) === selected), rows.length, across);
    if (to < 0) return;
    e.preventDefault();
    onSelect(rows[to]);
    if (tile(to)) tile(to).scrollIntoView({ block: "nearest" });
  };
  if (!rows.length) return html`<div class="emu-shelf none">${empty}</div>`;
  return html`<div class="emu-shelf" ref=${box} role="listbox" aria-label=${label} tabindex="0" onKeyDown=${onKeyDown}>
    ${rows.map((r) => {
      const id = idOf(r), on = id === selected;
      return html`<div key=${id} role="option" aria-selected=${on ? "true" : "false"} onClick=${() => onSelect(r)}
          class=${cx("emu-tile", on && "sel", fresh.includes(id) && "land", up === id && "lift")}
          onAnimationEnd=${(e) => { if (e.animationName === "emu-tile-land") setFresh((f) => f.filter((x) => x !== id)); }}>
        <div class="scr">${r.pic
          ? html`<img src=${thumbUrl(r.pic, 160, 90)} alt="" draggable=${false} /><span class="tag mono">${r.slot}</span>`
          : html`<span class="plate mono">${r.slot}</span>`}</div>
        <div class="nm">${r.name || r.slot}</div>
        ${showGame && r.game ? html`<div class="sub">${r.game}</div>` : null}
        <div class="sub num">${r.saved} · ${r.size}</div>
      </div>`;
    })}
  </div>`;
}

// PAD-2347: the card a flash or a card save is working on, drawn beside the progress bar as a small dot-matrix display in a
// memory card.  core/card_map.py says what each of its cells holds; this only draws it, so it moves when the bytes do and
// never on its own.

import { html, useEffect, useRef, useState, cx } from "./ui.js";
import { dur, still } from "./motion.js";

export const ROWS = 12;         // 14 columns of 12: card_map.CELLS dots, in a card with an SD card's 32 x 24 mm shape
const DOT = { ".": "free", "-": "todo", w: "new", t: "had", W: "new ok", T: "had ok" };

const TITLES = {
  flash: "How much is written. Amber dots are written, blue ones were already there, and brighter ones have been checked.",
  save: "How much is saved. Amber dots are copied. The darkest ones are free space, which is not copied.",
};

// The cells the work is at now: the one being filled, or while checking the whole column the check has reached (none before
// it has checked anything: some checks can't say how far they are).
export function litCells(card) {
  if (!card || card.phase === "done") return [-1, -1];
  if (card.phase !== "check") return /[wt]/.test(card.cells) ? [card.at, card.at] : [-1, -1];
  if (!/[WT]/.test(card.cells)) return [-1, -1];
  const first = Math.floor(card.at / ROWS) * ROWS;
  return [first, first + ROWS - 1];
}

// A finished card flashes once, where someone can see it: "Write Complete" (and once the shelter window) comes up at the
// same moment, so the flash waits until no dialog is open.  A page that opens on a finished card doesn't flash.
const DIALOG_MS = 200;
export function useFinish(done) {
  const seen = useRef(false);
  const [on, setOn] = useState(false);
  useEffect(() => { if (!done) { seen.current = true; setOn(false); } }, [done]);
  useEffect(() => {
    if (!done || !seen.current) return undefined;
    const id = setInterval(() => {
      if (document.querySelector(".scrim")) return;
      clearInterval(id);
      seen.current = false;
      if (!still()) setOn(true);
    }, DIALOG_MS);
    return () => clearInterval(id);
  }, [done]);
  useEffect(() => {
    if (!on) return undefined;
    const id = setTimeout(() => setOn(false), dur("--dur-slow") * 4);
    return () => clearTimeout(id);
  }, [on]);
  return on;
}

export function CardPicture({ card }) {
  const flash = useFinish(card.phase === "done");
  const [from, to] = still() ? [-1, -1] : litCells(card);
  return html`<div class=${cx("cardpic", card.phase, flash && "flash")} title=${TITLES[card.kind] || TITLES.flash}>
    <div class="cardpic-body" aria-hidden="true">
      <div class="cardpic-dots">
        ${Array.from(card.cells, (c, i) => html`<i key=${i} class=${cx(DOT[c], i >= from && i <= to && "at")}></i>`)}
      </div>
      <span class="cardpic-pins"></span>
    </div>
  </div>`;
}

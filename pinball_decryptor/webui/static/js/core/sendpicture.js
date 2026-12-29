// PAD-2612: a Send, drawn beside the progress bar in the dots of cardpicture.js: this computer, the wire, and the front of a
// machine that fills from its feet up.  core/send_map.py says what each cell holds and how far the file on the wire is, so
// it moves when the bytes do and never on its own.

import { html, cx } from "./ui.js";
import { still } from "./motion.js";
import { useFinish } from "./cardpicture.js";

const COLS = 37, ROWS = 15, PITCH = 4;          // 3 px dots, 1 px apart
const WIRE_ROW = 8, WIRE_FROM = 10, WIRE_TO = 24;
export const STEPS = 12;                        // places the file has on the wire, first and last included

const PC = ["#########", "#.......#", "#.......#", "#.......#", "#.......#", "#########", "...###...", ".#######."];
// backbox, hinges, cabinet with its coin slots, legs
const CABINET = [
  "###########", "###########", "###########", "###########", "###########", "###########", "...#...#...",
  ".#########.", ".#########.", ".###...###.", ".#########.", ".#########.", ".##.....##.", ".#.......#.", ".#.......#."];

const dots = (rows, x, y, ch) => rows.flatMap((r, j) => Array.from(r, (c, i) => (c === ch ? [x + i, y + j] : null)).filter(Boolean));
const PC_DOTS = dots(PC, 1, 4, "#"), SCREEN = dots(PC.slice(1, 5), 1, 5, ".");
// send_map.CELLS dots, in the order they fill
export const MACHINE = dots(CABINET, 25, 0, "#").sort((a, b) => b[1] - a[1] || a[0] - b[0]);
const WIRE = Array.from({ length: (WIRE_TO - WIRE_FROM) / 2 + 1 }, (_, i) => [WIRE_FROM + i * 2, WIRE_ROW]);

const TITLES = {
  send: "How much of the send is on the machine. Amber dots were sent, blue ones were already there.",
  stopped: "The send stopped here. Amber dots were sent, blue ones were already on the machine.",
  done: "The send is complete. Amber dots were sent, blue ones were already on the machine.",
};

// The class of each dot of the machine.  A Send smaller than the machine has fewer cells than dots.
export function machineDots(card) {
  const n = card.cells.length;
  return MACHINE.map((_, i) => {
    const c = Math.floor(i * n / MACHINE.length), cell = card.cells[c];
    if (cell === "-") return "";
    return (cell === "t" ? "had" : "new") + (card.phase === "send" && c === card.at ? " at" : "");
  });
}

// The column of the file on the wire, or -1 for none.
export function tileAt(card) {
  if (card.phase === "done" || !(card.file >= 0)) return -1;
  return WIRE_FROM + Math.min(STEPS - 1, Math.floor(card.frac * (STEPS - 1)));
}

const Dot = (cls, key) => ([x, y], i) => html`<rect key=${key + i} class=${typeof cls === "string" ? cls : cls[i]}
  x=${x * PITCH + 2} y=${y * PITCH + 2} width="3" height="3" rx="1" />`;

export function SendPicture({ card }) {
  const flash = useFinish(card.phase === "done");
  const stopped = card.phase === "stopped";
  const tile = still() && !stopped ? -1 : tileAt(card);
  const file = tile < 0 ? [] : dots(["###", "###", "###"], tile, WIRE_ROW - 1, "#");
  return html`<div class=${cx("cardpic", "sendpic", card.phase, flash && "flash")} title=${TITLES[card.phase] || TITLES.send}>
    <svg width=${COLS * PITCH + 3} height=${ROWS * PITCH + 3} aria-hidden="true">
      ${PC_DOTS.map(Dot("pc", "p"))}
      ${SCREEN.map(Dot("screen", "s"))}
      ${WIRE.map(Dot(cx("wire", stopped && tile < 0 && "cut"), "w"))}
      ${MACHINE.map(Dot(machineDots(card), "m"))}
      ${file.map(Dot("tile", "t"))}
    </svg>
  </div>`;
}

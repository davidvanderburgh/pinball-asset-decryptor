// The letters of a dot-matrix display, and where and when each of their dots lights.
//
// This file imports nothing: the TV and phone pages (static/night, static/phone) are served on their own and load it too,
// through moment.js.  In the app dmd.js draws with it.

const CELL = 5, TALL = 7;                 // a letter's dots; one column between letters
const SWEEP = 550, SCATTER = 350;         // ms: left to right, and how far a dot strays from it
export const REVEAL = SWEEP + SCATTER;

// a letter's seven rows, two hex digits a row, the leftmost dot is 0x10
export const GLYPHS = {
  A: "0e11111f111111", B: "1e11111e11111e", C: "0e11101010110e", D: "1e11111111111e",
  E: "1f10101e10101f", F: "1f10101e101010", G: "0e11101711110f", H: "1111111f111111",
  I: "0e04040404040e", J: "0702020202120c", K: "11121418141211", L: "1010101010101f",
  M: "111b1515111111", N: "11191915131311", O: "0e11111111110e", P: "1e11111e101010",
  Q: "0e11111115120d", R: "1e11111e141211", S: "0f10100e01011e", T: "1f040404040404",
  U: "1111111111110e", V: "11111111110a04", W: "1111111515150a", X: "11110a040a1111",
  Y: "1111110a040404", Z: "1f01020408101f",
  0: "0e11131519110e", 1: "040c040404040e", 2: "0e11010204081f", 3: "1f02040201110e",
  4: "02060a121f0202", 5: "1f101e0101110e", 6: "0608101e11110e", 7: "1f010204080808",
  8: "0e11110e11110e", 9: "0e11110f01020c",
  " ": "00000000000000", ".": "00000000000c0c", ",": "000000000c0408", "!": "04040404040004",
  "-": "0000001f000000", ":": "000c0c000c0c00", "'": "0c040800000000", "?": "0e110102040004",
  "/": "00010204081000", "&": "0c12140815120d", "+": "0004041f040400", "#": "0a0a1f0a1f0a0a",
  "%": "18190204081303", "(": "02040808080402", ")": "08040202020408",
};
// the two rows over an accented capital, by its combining mark
const MARKS = { "\u0300": [8, 4], "\u0301": [2, 4], "\u0302": [4, 10], "\u0303": [13, 22], "\u0308": [10, 0] };
const ABOVE = 3;                          // an accent's two rows and the gap under it

function letters(text) {
  const out = [];
  for (const ch of String(text || "").toUpperCase().normalize("NFD").replace(/\u2019/g, "'")) {
    if (/\p{M}/u.test(ch) && out.length) out[out.length - 1].marks.push(ch);
    else out.push({ ch, marks: [] });
  }
  return out;
}

// what the display has no dots for; a message with any stays plain text
export function missing(text) {
  const out = new Set();
  for (const { ch, marks } of letters(text)) {
    if (!GLYPHS[ch]) out.add(ch);
    for (const m of marks) if (!MARKS[m]) out.add(ch + m);
  }
  return [...out];
}

// {cols, rows, dots: [[x, y]...]}: rows is 7, or 10 with an accent in it
export function layout(text) {
  const ls = letters(text);
  const top = ls.some((l) => l.marks.length) ? ABOVE : 0;
  const dots = [];
  const row = (bits, x0, y) => { for (let x = 0; x < CELL; x++) if (bits & (16 >> x)) dots.push([x0 + x, y]); };
  ls.forEach(({ ch, marks }, i) => {
    const x0 = i * (CELL + 1);
    const g = GLYPHS[ch] || GLYPHS["?"];
    for (let y = 0; y < TALL; y++) row(parseInt(g.substr(y * 2, 2), 16), x0, top + y);
    for (const m of marks) (MARKS[m] || []).forEach((bits, y) => row(bits, x0, y));
  });
  return { cols: Math.max(0, ls.length * (CELL + 1) - 1), rows: top + TALL, dots };
}

// when a dot lights, in ms: a sweep from the left with each dot a little off
// it, always the same way
export function litAt(x, y, cols) {
  const h = Math.sin(x * 127.1 + y * 311.7) * 43758.5453;
  return (x / Math.max(1, cols)) * SWEEP + (h - Math.floor(h)) * SCATTER;
}

// the biggest dots that let the message fit, 0 when none do
export function pitchFor(grid, width, height, pitches) {
  return pitches.find((p) => (grid.cols + 2) * p <= width && grid.rows * p <= height) || 0;
}

// PAD-2658: a mode written from a sentence puts itself together: its blocks land one at a time, in the order a person
// would snap them, and the words that led to each are lit while it lands. A click or a key shows the finished mode at once.
// Each landing is the block editor's own (core/blockmotion.js): this only says which block is next. Python ties the blocks
// to the words (plugins/mode_from_words.py, untie): steps = [{path, words: [[from, to], ...]}], in that order.

import { html, useEffect, useLayoutEffect, useMemo, useRef, useState, cx, pageZoom } from "../core/ui.js";
import { still } from "../core/motion.js";
import { lift, stopLanding } from "../core/blockmotion.js";
import { Script, useEd } from "./modes_blocks.js";

export const MOST = 18;                                              // landings, however many blocks the mode has
const FIRST = 300;                                                   // ms the empty window is seen before the first one
const PACE = [240, 420];                                             // ms from one to the next: a landing takes 240
export const paceFor = (n) => Math.max(PACE[0], Math.min(PACE[1], Math.floor(4100 / Math.max(1, n))));

// ------------------------------------------------------------------ the landings
const same = (a, b) => JSON.stringify(a.words) === JSON.stringify(b.words);
// What lands together: [{paths, words}], at most MOST. Blocks of the same words join first, and a script stays apart.
export function arrivals(steps, most = MOST) {
  const out = (steps || []).map((s) => ({ paths: [s.path], words: s.words || [] }));
  const cost = (a, b) => a.paths.length + b.paths.length + (same(a, b) ? 0 : 1e3) + (a.paths[0][1] === b.paths[0][1] ? 0 : 1e6);
  while (out.length > most) {
    let best = 0;
    for (let i = 1; i < out.length - 1; i++) if (cost(out[i], out[i + 1]) < cost(out[best], out[best + 1])) best = i;
    const [a, b] = out.splice(best, 2);
    const words = new Map([...a.words, ...b.words].map((w) => [w.join(), w]));
    out.splice(best, 0, { paths: [...a.paths, ...b.paths], words: [...words.values()].sort((x, y) => x[0] - y[0]) });
  }
  return out;
}

// The program with only the blocks at *paths* in it; an If keeps the room for its else
export function partly(program, paths) {
  const has = new Set(paths.map((p) => p.join("/")));
  const stack = (list, path) => (list || []).map((b, i) => [b, [...path, i]]).filter(([, p]) => has.has(p.join("/")))
    .map(([b, p]) => (b.op !== "if" ? b
      : { ...b, then: stack(b.then, [...p, "then"]), else: b.else ? stack(b.else, [...p, "else"]) : b.else }));
  return { ...program, scripts: (program.scripts || []).map((s, i) => [s, i]).filter(([, i]) => has.has(`scripts/${i}/hat`))
    .map(([s, i]) => ({ ...s, do: stack(s.do, ["scripts", i, "do"]) })) };
}

// ------------------------------------------------------------------ the sentence
// *text* cut wherever one of *spans* starts or ends: [{at, text}]. The places are whole letters, as Python counts them.
export function pieces(text, spans) {
  const letters = Array.from(text || "");
  const cuts = [...new Set([0, letters.length, ...(spans || []).flat()])].filter((x) => x >= 0 && x <= letters.length).sort((a, b) => a - b);
  return cuts.slice(0, -1).map((a, i) => ({ at: a, text: letters.slice(a, cuts[i + 1]).join("") }));
}
const within = (at, spans) => (spans || []).some(([a, b]) => at >= a && at < b);

// all: every span that is ever lit, so that a word fades from one to the next instead of being drawn again
export function Said({ text, all, lit, lost }) {
  const cut = useMemo(() => pieces(text, all || lost), [text, all, lost]);
  return html`<div class="nmw-said">${cut.map((p) => (within(p.at, lost) ? html`<mark key=${p.at} class="nmw-lost">${p.text}</mark>`
    : html`<span key=${p.at} data-at=${p.at} class=${cx(within(p.at, lit) && "nmw-lit")}>${p.text}</span>`))}</div>`;
}

// ------------------------------------------------------------------ the mode
const NO_FOLDS = { isOpen: () => true, set() {} };

export function Arrive({ text, built }) {
  const { program, choices, steps } = built;
  const land = useMemo(() => arrivals(steps), [steps]);
  const all = useMemo(() => land.flatMap((l) => l.words), [land]);
  const done = land.length + 1;                                      // one more than all: the last one's words had their turn
  const [n, setN] = useState(() => (still() || !land.length ? done : 0));   // how many have landed
  const box = useRef(null), root = useRef(null);
  const running = n < done;
  const prog = useMemo(() => (running ? partly(program, land.slice(0, n).flatMap((l) => l.paths)) : program), [program, land, n]);
  const ed = useEd({ prog, edit() {}, slug: "", folds: NO_FOLDS }, { mode_shows: [], show_pick: {}, ...choices });
  const scripts = prog.scripts || [];

  useEffect(() => {
    if (!running) return undefined;
    const t = setTimeout(() => {
      if (n === land.length) { setN(done); return; }
      const el = root.current, next = land[n];
      const slide = lift(el, pageZoom() || 1);
      if (!slide) { setN(done); return; }                     // motion was turned off meanwhile
      const word = next.words.length && box.current.parentElement.querySelector(`.nmw-said [data-at="${next.words[0][0]}"]`);
      const r = (word || box.current).getBoundingClientRect();
      setN(n + 1);
      const path = next.paths[0], hat = path[2] === "hat";
      slide({ land: [hat ? path.slice(0, 2) : path, hat ? "script" : ""], x: r.left + (word ? r.width / 2 : 40), y: word ? r.bottom : r.top });
    }, n ? paceFor(land.length) : FIRST);
    return () => clearTimeout(t);
  }, [n, running, land]);

  // the newest block stays in view; the landing slides the others along
  useLayoutEffect(() => {
    if (!n || !running) return;
    const path = land[n - 1].paths[land[n - 1].paths.length - 1].join("/");
    const el = root.current.querySelector(`[data-bk-path="${path}"]`), b = box.current;
    if (!el) return;
    const over = (el.getBoundingClientRect().bottom - b.getBoundingClientRect().bottom) / (pageZoom() || 1) + 14;
    if (over > 0) b.scrollTop += over;
  }, [n]);

  useEffect(() => {
    if (!running) return undefined;
    const skip = () => { stopLanding(); setN(done); };
    const key = (e) => {
      if (e.ctrlKey || e.altKey || e.metaKey || !["Escape", "Enter", " "].includes(e.key)) return;
      e.preventDefault(); e.stopImmediatePropagation();              // Escape does not close the window as well
      skip();
    };
    window.addEventListener("keydown", key, true);
    window.addEventListener("mousedown", skip, true);
    return () => { window.removeEventListener("keydown", key, true); window.removeEventListener("mousedown", skip, true); };
  }, [running, land]);
  useEffect(() => stopLanding, []);

  return html`<${Said} text=${text} all=${all} lit=${running && n ? land[n - 1].words : null} />
    <div class=${cx("nmw-arrive", running && "running")} ref=${box}>
      <div class="bk-scripts" ref=${root} inert=${true}>
        ${scripts.map((sc, si) => html`<${Script} key=${si} s=${sc} si=${si} n=${scripts.length} ed=${ed} />`)}</div>
    </div>
    <div class="small muted nmw-skip">${running ? "Click or press Esc to see the whole mode." : ""}</div>`;
}

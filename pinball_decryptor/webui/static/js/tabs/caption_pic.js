// The game's screen (1360 x 768) with a caption on it, drawn from the numbers the machine draws with (pad_mode_runtime.c
// cap_draw): Play options' Captions shows the look on it (PAD-2410), and Check the words plays a callout on it, each word
// coming up as it is said (PAD-2565).
import { html, useState, useRef, useEffect, cx } from "../core/ui.js";

// The machine's letter size is the whole height of the letters, a style sheet's the em: 44 of Arial Bold's 50.
const EM = 0.88;

// The chosen value of each part of the look: size [letters, line] in the screen's own dots, place, color, back.
function pick(looks, look, key) {
  return ((looks.find((l) => l.key === key) || { choices: [] }).choices[look[key]] || {}).data;
}

// lines: [[{ word, said, at, n }]]. A word not said yet keeps its place, so none moves as the others come.
export function CaptionPic({ looks = [], look = {}, lines, label }) {
  const [px, line] = pick(looks, look, "size") || [44, 52];
  const alpha = pick(looks, look, "back") || 0;
  const u = (n) => `calc(${n} * 100cqw / 1360)`;
  const e = px / 15;
  const ring = [-1, 0, 1].flatMap((x) => [-1, 0, 1].filter((y) => x || y).map((y) => `${u(x * e)} ${u(y * e)} 0 #000`)).join(",");
  return html`<div class="cap-look-pic" role="img" aria-label=${label}>
    ${lines && lines.length ? html`<div class=${cx("cap-look-words", pick(looks, look, "place") === "top" && "top")}
      style=${{ fontSize: u(px * EM), lineHeight: u(line), padding: `${u(10)} ${u(24)}`, background: `rgba(0,0,0,${alpha})`,
               color: `rgb(${(pick(looks, look, "color") || [255, 255, 255]).join(",")})`, textShadow: alpha ? "none" : ring }}>
      ${lines.map((l, i) => html`<div key=${i} class="cap-pic-line">${l.map((w, k) => html`<span key=${w.n}
        class=${cx("cap-pic-word", w.said && "said")} data-n=${w.n} data-at=${w.at}>${(k ? " " : "") + w.word}</span>`)}</div>`)}
    </div>` : null}
  </div>`;
}

// What shows `ms` into a callout: the page it is at, and how many words of the whole caption are up. `whole`: all of the
// page's words, the first page's from the start.
export function captionAt(pages, ms, whole) {
  let page = whole && pages && pages.length ? 0 : -1, said = 0;
  (pages || []).forEach((p, i) => { if (p.at <= ms) page = i; });
  (pages || []).forEach((p, i) => p.lines.forEach((l) => l.forEach((w) => { if (whole ? i <= page : w[1] <= ms) said += 1; })));
  return { page, said };
}

export function linesAt(pages, at) {
  if (!pages || at.page < 0) return null;
  let n = pages.slice(0, at.page).reduce((sum, p) => sum + p.lines.reduce((s, l) => s + l.length, 0), 0);
  return pages[at.page].lines.map((l) => l.map(([word, due]) => ({ word, at: due, said: n < at.said, n: n++ })));
}

// The caption of the callout `audio` plays, following the sound's own clock.
export function CaptionPlayer({ looks, look, pages, audio }) {
  const [at, setAt] = useState({ page: -1, said: 0 });
  const whole = pick(looks, look, "words") === false;   // word by word is Off: each page's words all at once
  const last = useRef(at);
  useEffect(() => {
    let frame = 0;
    const step = () => {
      const now = audio ? captionAt(pages, audio.currentTime * 1000, whole) : { page: -1, said: 0 };
      if (now.page !== last.current.page || now.said !== last.current.said) { last.current = now; setAt(now); }
      if (audio) frame = requestAnimationFrame(step);
    };
    step();
    return () => cancelAnimationFrame(frame);
  }, [pages, audio, whole]);
  return html`<${CaptionPic} looks=${looks} look=${look} lines=${audio ? linesAt(pages, at) : null}
    label="The caption on the game's screen" />`;
}

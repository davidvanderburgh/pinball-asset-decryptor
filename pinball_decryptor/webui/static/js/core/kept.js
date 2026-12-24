// The part of a sound or a clip that is kept: two handles and the band between them, over a picture of the whole of it
// (the Voice studio's take, PAD-2284; a song, PAD-2313; a clip, PAD-2344), and the box a time is typed in.

import { html, useRef, useState, cx } from "./ui.js";
import { parseTime, showTime } from "./songtime.js";

// *part*: {start, end} in seconds of *total*; *box*: the ref of the element the handles lie on; *by*: seconds an arrow key
// moves; *least*: seconds kept at the least; *onGrab(which)*: a handle was taken or moved by a key
export function useKept({ box, part, setPart, total, by, least, onGrab }) {
  const cur = useRef(part); cur.current = part;
  const move = (which, t) => {
    const p = cur.current, len = p.end - p.start;
    const to = Math.max(0, Math.min(t, total - len));
    const next = which === "band" ? { ...p, start: to, end: to + len } : which === "start" ? { ...p, start: Math.max(0, Math.min(t, p.end - least)) }
      : { ...p, end: Math.min(total, Math.max(t, p.start + least)) };
    cur.current = next;
    setPart(next, which);
  };
  const from = (which) => cur.current[which === "band" ? "start" : which];
  const drag = (which) => (e) => {
    if (e.button) return;
    e.preventDefault();
    onGrab(which);
    const h = e.currentTarget, r = box.current.getBoundingClientRect();
    const off = e.clientX - (r.left + (from(which) / total) * r.width);   // where in the handle it was taken
    h.focus();
    h.setPointerCapture(e.pointerId);
    const go = (ev) => move(which, ((ev.clientX - off - r.left) / Math.max(1, r.width)) * total);
    const end = () => { h.removeEventListener("pointermove", go); h.removeEventListener("pointerup", end); h.removeEventListener("pointercancel", end); };
    h.addEventListener("pointermove", go); h.addEventListener("pointerup", end); h.addEventListener("pointercancel", end);
  };
  const key = (which) => (e) => {
    const step = { ArrowLeft: -1, ArrowDown: -1, ArrowRight: 1, ArrowUp: 1 }[e.key];
    if (step) move(which, from(which) + step * by * (e.shiftKey ? 10 : 1));
    else if (e.key === "Home") move(which, 0);
    else if (e.key === "End") move(which, total);
    else return;
    e.preventDefault();
    onGrab(which);
  };
  const pct = (t) => `${(t / total) * 100}%`;
  const handle = (which, label) => html`<i class=${`vs-handle ${which}`} style=${`left:${pct(part[which])}`} tabindex="0" role="slider"
    aria-label=${label} aria-valuemin="0" aria-valuemax=${total.toFixed(2)} aria-valuenow=${part[which].toFixed(2)}
    onPointerDown=${drag(which)} onKeyDown=${key(which)}></i>`;
  return {
    cur,
    offs: html`<i class="vs-off" style=${`left:0;width:${pct(part.start)}`}></i>
      <i class="vs-off" style=${`left:${pct(part.end)};right:0`}></i>`,
    band: html`<i class="vs-band" style=${`left:${pct(part.start)};width:${pct(part.end - part.start)}`} tabindex="0" role="slider"
      aria-label="Kept part" aria-valuemin="0" aria-valuemax=${total.toFixed(2)} aria-valuenow=${part.start.toFixed(2)}
      onPointerDown=${drag("band")} onKeyDown=${key("band")}></i>`,
    handles: html`${handle("start", "Start of the kept part")}${handle("end", "End of the kept part")}`,
  };
}

// a time to type in; what is typed counts on Enter or on leaving the box
export function TimeBox({ id, label, value, title, onSet }) {
  const [text, setText] = useState(null);         // null: not being typed in
  const bad = text !== null && parseTime(text) === null;
  const done = () => {
    const t = text === null ? null : parseTime(text);
    if (t !== null && text !== showTime(value)) onSet(t);
    setText(null);
  };
  return html`<label class="lbl nw" for=${id}>${label}</label>
    <span class=${cx("field sm cut-time", bad && "bad")}><input id=${id} type="text" inputmode="decimal" spellcheck="false" autocomplete="off"
      aria-label=${label} aria-description=${title} aria-invalid=${bad ? "true" : undefined} value=${text === null ? showTime(value) : text}
      onInput=${(e) => setText(e.target.value)} onBlur=${done}
      onKeyDown=${(e) => { if (e.key === "Enter") { e.preventDefault(); done(); } }} /></span>`;
}

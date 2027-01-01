// PAD-2298: the before / after wipe.  Two pictures lie over each other in the same box, the
// "before" one cut off at a line the user drags.  The Color profile tab (PAD-305) had the only
// one; the Images, Video and Scenes previews use the same line, keys and look (css/app.css .wipe-*).
//
// The box that holds the two carries `style` (--split); the before layer has the class
// `wipe-before` and is clipped by it.  A tab either makes that box the slider itself (`props`,
// Color profile) or lays a WipeCover over it.

import { html, useEffect, useRef, useState, Icon, Seg, cx } from "./ui.js";
import { still } from "./motion.js";

const KEY = "pad.wipe.";
const clamp = (v) => Math.min(100, Math.max(0, v));

// which view a tab's preview was left in, kept between runs.  first: what it is before anyone picks
export function useWipeOn(tab, first = false) {
  const [on, setOn] = useState(() => { try { return (localStorage.getItem(KEY + tab) ?? (first ? "1" : "0")) === "1"; } catch (e) { return first; } });
  const set = (v) => {
    setOn(!!v);
    try { localStorage.setItem(KEY + tab, v ? "1" : "0"); } catch (e) { /* private mode */ }
  };
  return [on, set];
}

// PAD-2721: with *flip* a click on the picture glides the line to the other side, so all of "before" or all of "after"
// shows; Space and Enter do it too.  Without it a press moves the line there.  *start*: where the line stands at first.
const CLICK = 4, GLIDE = 320;            // px the pointer may stray in a click; ms
export const flipTo = (split) => (split < 50 ? 100 : 0);
export const strayed = (press, e) => Math.hypot(e.clientX - press.x, e.clientY - press.y) >= CLICK;

export function useWipe(label, { flip = false, start = 50 } = {}) {
  const ref = useRef(null), press = useRef(null), glide = useRef(null);
  const [split, setSplit] = useState(start);
  const halt = () => {
    const g = glide.current;
    glide.current = null;
    if (g) { cancelAnimationFrame(g.raf); clearTimeout(g.timer); }
  };
  useEffect(() => halt, []);
  // the line moves by itself to *to*; then(): once it is there.  ease: how much of the way is left, of the time left
  const glideTo = (to, ms = GLIDE, { from = split, ease = (left) => left ** 3, then = null } = {}) => {
    const t0 = performance.now();
    halt();
    const end = () => { halt(); setSplit(to); if (then) then(); };
    if (still()) { end(); return; }
    setSplit(from);
    const g = glide.current = { to, raf: 0, timer: 0 };
    const step = () => {
      const left = 1 - Math.min(1, (performance.now() - t0) / ms);
      setSplit(to + (from - to) * ease(left));
      g.raf = requestAnimationFrame(step);
    };
    g.raf = requestAnimationFrame(step);
    g.timer = setTimeout(end, ms);   // a hidden window gets no frames
  };
  const turn = () => glideTo(flipTo(glide.current ? glide.current.to : split));
  // a share of the box, so the page's zoom and a zoomed stage do not matter
  const drag = (e) => {
    const box = ref.current && ref.current.getBoundingClientRect();
    if (box && box.width) setSplit(clamp(((e.clientX - box.left) / box.width) * 100));
  };
  const key = (e) => {
    if (flip && (e.key === " " || e.key === "Enter") && !e.ctrlKey && !e.altKey && !e.metaKey) {
      e.preventDefault();
      e.stopPropagation();
      if (!e.repeat) turn();
      return;
    }
    const to = { ArrowLeft: (v) => v - 5, ArrowRight: (v) => v + 5, Home: () => 0, End: () => 100 }[e.key];
    if (!to || e.ctrlKey || e.altKey || e.metaKey) return;
    e.preventDefault();
    e.stopPropagation();
    halt();
    setSplit((v) => clamp(to(v)));
  };
  return {
    split, glideTo,
    put: (v) => { halt(); setSplit(v); },
    style: `--split:${split}%`,
    props: {
      ref, tabIndex: 0, role: "slider", "aria-label": label,
      "aria-valuemin": 0, "aria-valuemax": 100, "aria-valuenow": Math.round(split),
      onPointerDown: (e) => {
        if (e.button) return;
        e.currentTarget.setPointerCapture(e.pointerId);
        if (flip) press.current = { x: e.clientX, y: e.clientY };
        else drag(e);
      },
      onPointerMove: (e) => {
        if (!e.currentTarget.hasPointerCapture(e.pointerId)) return;
        if (press.current && !strayed(press.current, e)) return;    // still a click
        press.current = null;
        halt();
        drag(e);
      },
      ...(flip ? {
        onPointerUp: () => { if (press.current) turn(); press.current = null; },
        onPointerCancel: () => { press.current = null; },
      } : {}),
      onKeyDown: key,
    },
  };
}

// the line, its knob and the two names
export function WipeLine({ left = "Original", right = "Replacement" }) {
  return html`<div class="wipe-line"><span class="wipe-knob"><${Icon} name="left" /><${Icon} name="right" /></span></div>
    <span class="wipe-tag wipe-tag-l">${left}</span>
    <span class="wipe-tag wipe-tag-r">${right}</span>`;
}

// laid over the stage: takes the pointer, so nothing under it is clicked or moved
export function WipeCover({ wipe, left, right, cls = "", onDblClick }) {
  return html`<div class=${cx("wipe-cover", cls)} ...${wipe.props} onDblClick=${onDblClick}>
    <${WipeLine} left=${left} right=${right} /></div>`;
}

// the switch in a preview's heading.  `why`: the reason there is nothing to compare, or "".
export function WipeSwitch({ on, onChange, why = "", plain = "Side by side", plainTip, wipeTip }) {
  const wiping = on && !why;
  return html`<span class="wipe-switch"><${Seg} value=${wiping ? "wipe" : "plain"} onChange=${(v) => onChange(v === "wipe")}
    options=${[
      { value: "plain", label: plain, title: plainTip || "Shows the original and the replacement next to each other." },
      { value: "wipe", label: "Wipe", disabled: !!why,
        title: why || wipeTip || "Lays the replacement over the original. Drag the line to compare them." },
    ]} /></span>`;
}

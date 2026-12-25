// The marker of the left menu's open page runs from the old item to the new one (PAD-2471).
//
// At rest an item draws its own marker (.item.on) and .rail-mark is hidden.  While it runs, .rail.gliding turns the item's
// own off.  The end of the run is looked up on every frame: a tab's own pages fold out and in at the same time.

import { useLayoutEffect, useRef } from "../vendor/preact-htm.js";
import { dur, EASE_OUT } from "./motion.js";

// the bar at an item's left: on the item itself, or on the guide line for a tab's own page (app.css .rail-sub .item.on)
const BAR = { x: 0, inset: 0 }, SUB_BAR = { x: -11.5, inset: 5 };

export function between(a, b, p) {
  const out = {};
  for (const k of Object.keys(b)) out[k] = a[k] + (b[k] - a[k]) * p;
  return out;
}

// el's box in nav's own CSS px, scrolled or not, at any zoom
export function boxIn(nav, el) {
  const n = nav.getBoundingClientRect(), r = el.getBoundingClientRect();
  const z = nav.offsetWidth ? n.width / nav.offsetWidth : 1;
  const sub = el.closest(".rail-sub") && !document.documentElement.classList.contains("w-rail");
  return { left: (r.left - n.left) / z + nav.scrollLeft, top: (r.top - n.top) / z + nav.scrollTop,
    width: r.width / z, height: r.height / z, ...(sub ? SUB_BAR : BAR) };
}

export function useRailMark(ref) {
  const at = useRef({ el: null, run: null });
  useLayoutEffect(() => {
    const nav = ref.current, me = at.current;
    if (!nav) return;
    const mark = nav.querySelector(".rail-mark"), el = nav.querySelector(".item.on"), old = me.el;
    if (el === old) return;
    me.el = el;
    const from = me.run ? me.run.box : old && old.isConnected ? boxIn(nav, old) : null;
    if (me.run) me.run.stop();
    const ms = dur("--dur-slow");
    if (!from || !el || !ms || document.hidden || !from.height
      || from.top + from.height < nav.scrollTop || from.top > nav.scrollTop + nav.clientHeight) return;
    // the browser keeps the time and the easing; the animation itself shows nothing
    const anim = mark.animate([{ outlineOffset: "0px" }, { outlineOffset: "0px" }], { duration: ms, easing: EASE_OUT });
    let frame = 0;
    const run = me.run = { box: from, stop() {
      cancelAnimationFrame(frame);
      anim.cancel();
      nav.classList.remove("gliding");
      me.run = null;
    } };
    const step = () => {
      const p = anim.effect.getComputedTiming().progress;
      if (p == null || !el.isConnected) { run.stop(); return; }
      const b = run.box = between(from, boxIn(nav, el), p);
      mark.style.cssText = `transform:translate(${b.left}px,${b.top}px);width:${b.width}px;height:${b.height}px;`
        + `--bar-x:${b.x}px;--bar-inset:${b.inset}px`;
      frame = requestAnimationFrame(step);
    };
    nav.classList.add("gliding");
    step();
  });
  useLayoutEffect(() => () => { if (at.current.run) at.current.run.stop(); }, []);
}

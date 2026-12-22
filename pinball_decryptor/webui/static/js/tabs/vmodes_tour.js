// The video mode editor's first-run tour (PAD-1670). The first time anyone opens the editor it walks the places that
// matter, one at a time: a spotlight on the place and a card beside it saying what it is for. Skippable at any step
// (Skip, Esc), never shown by itself again (marked seen in the app's storage the moment it first shows, so closing the
// app mid-tour counts), and there again any time: Take the tour on the shortcuts sheet (?) or in the command
// palette (Ctrl K). A place that is off the screen (the top bar runs past a narrow window) gets the card in the
// middle instead of a spotlight on nothing.
//
// Keys: Right or Enter the next step, Left the one before, Esc skip.

import { html, useEffect, useLayoutEffect, useState, Icon, cx } from "../core/ui.js";

export const TOUR_KEY = "pad.vmode.tour_seen";

export function tourSeen() {
  try { return localStorage.getItem(TOUR_KEY) === "1"; } catch (e) { return true; }   // no storage: never nag
}

export function markTourSeen() {
  try { localStorage.setItem(TOUR_KEY, "1"); } catch (e) { /* private mode: nothing to keep it in */ }
}

// The steps: where (a selector inside the editor; "" for the middle of the screen), a heading and what to say.
export function tourSteps(starter) {
  const st = starter && starter.title;
  return [
    { at: "", head: "Your video mode, in its editor",
      say: st ? st + " is a whole game already: its phases, clips, music and sounds. Here is where everything is, in seven short steps."
        : "A short game on the machine's screen, played with the flipper buttons and Action while the ball is held. Here is where everything is, in seven short steps." },
    { at: ".vme-stage", head: "The stage",
      say: "The machine's screen, 1360 × 768, as the phase starts. Drag things to move them; the handles scale and turn them. Ctrl wheel zooms, Space drag pans." },
    { at: ".vme-dock.left .vme-dock-scroll.assets", head: "Assets: the art",
      say: st ? "Every picture this mode uses. They are placeholders made for PAD: swap them for your own first (the Video modes page lists each with a Swap), and everything that uses one uses yours."
        : "Every picture this mode uses. Drag one onto the stage to put a thing there; Bring art in on the Video modes page brings pictures, GIFs, sprite sheets and video." },
    { at: ".vme-dock.left .vme-dock-scroll:not(.assets)", head: "Layers",
      say: "Everything on the stage and the HUD (score, health, the clock), front to back. Click to pick, drag to reorder, the eye to hide." },
    { at: ".vme-dock.right", head: "The inspector",
      say: "Whatever is picked, tuned here. With nothing picked it is the phase: its game kind, its settings in plain words, how it is won and lost." },
    { at: ".vme-story-btn", head: "The storyboard",
      say: "The whole mode as a flow: the intro clip, each phase, where a win and a loss go, the clips at the end. Ctrl B opens it; the phase picker beside it puts a phase on the stage." },
    { at: ".vme-tl", head: "The timeline",
      say: "What moves and when: keyframes, spawn waves, markers and sounds over the phase's time. Drag the ruler to scrub." },
    { at: ".vme-top .btn.primary:not(.vme-story-btn)", head: "Play it",
      say: "F5 plays the phase right here with the machine's own engine: the flippers on Left and Right Shift, Action on Space. What you play is what the machine plays." },
  ];
}

const PAD = 8;

export function EditorTour({ root, starter, onClose }) {
  const steps = tourSteps(starter);
  const [i, setI] = useState(0);
  const [box, setBox] = useState(null);
  const step = steps[Math.min(i, steps.length - 1)];
  const last = i >= steps.length - 1;
  useEffect(() => { markTourSeen(); }, []);
  useLayoutEffect(() => {
    const place = () => {
      const el = step.at && root && root.querySelector(step.at);
      if (!el) { setBox(null); return; }
      const r = el.getBoundingClientRect();
      // only what is on the screen: a place cut off by the window's edge is lit as far as it shows
      const l = Math.max(0, r.left), t = Math.max(0, r.top);
      const w = Math.min(window.innerWidth, r.right) - l, h = Math.min(window.innerHeight, r.bottom) - t;
      setBox(w >= 12 && h >= 12 ? { l, t, w, h } : null);
    };
    place();
    window.addEventListener("resize", place);
    const soon = setTimeout(place, 200);               // a page still rising into place has landed by then (PAD-2294)
    const t = setInterval(place, 400);                  // docks resize, folds and the timeline move under it
    return () => { window.removeEventListener("resize", place); clearInterval(t); clearTimeout(soon); };
  }, [i, root]);
  useEffect(() => {
    const kd = (ev) => {
      if (ev.key === "Escape") { ev.preventDefault(); ev.stopPropagation(); onClose(); }
      else if (ev.key === "ArrowRight" || ev.key === "Enter") { ev.preventDefault(); ev.stopPropagation(); if (last) onClose(); else setI((n) => n + 1); }
      else if (ev.key === "ArrowLeft") { ev.preventDefault(); ev.stopPropagation(); setI((n) => Math.max(0, n - 1)); }
    };
    window.addEventListener("keydown", kd, true);
    return () => window.removeEventListener("keydown", kd, true);
  }, [last, onClose]);
  // the card: beside the place where there is room (right, left, below, above), else in the middle
  const W = 340, H = 190, vw = window.innerWidth, vh = window.innerHeight;
  let pos;
  if (!box) pos = { left: (vw - W) / 2, top: (vh - H) / 2 };
  else if (box.l + box.w + PAD + 16 + W < vw) pos = { left: box.l + box.w + PAD + 16, top: Math.min(Math.max(12, box.t), vh - H - 12) };
  else if (box.l - PAD - 16 - W > 0) pos = { left: box.l - PAD - 16 - W, top: Math.min(Math.max(12, box.t), vh - H - 12) };
  else if (box.t + box.h + PAD + 16 + H < vh) pos = { left: Math.min(Math.max(12, box.l), vw - W - 12), top: box.t + box.h + PAD + 16 };
  else if (box.t - PAD - 16 - H > 0) pos = { left: Math.min(Math.max(12, box.l), vw - W - 12), top: box.t - PAD - 16 - H };
  else pos = { left: (vw - W) / 2, top: (vh - H) / 2 };
  return html`<div class="vmt-tour" role="dialog" aria-modal="true" aria-label="The editor's tour">
    ${box ? html`<div class="vmt-spot" style=${{ left: box.l - PAD + "px", top: box.t - PAD + "px", width: box.w + 2 * PAD + "px", height: box.h + 2 * PAD + "px" }}></div>`
      : html`<div class="vmt-dim"></div>`}
    <div class="vmt-card" style=${{ left: pos.left + "px", top: pos.top + "px", width: W + "px" }}>
      <div class="vmt-head"><span class="vmt-ic"><${Icon} name=${i === 0 ? "star" : "info"} /></span><b>${step.head}</b>
        <span class="sp"></span><span class="mono small muted">${i + 1} / ${steps.length}</span></div>
      <div class="vmt-say">${step.say}</div>
      <div class="vmt-dots">${steps.map((_, n) => html`<span key=${n} class=${cx("vmt-dot", n === i && "on", n < i && "done")}></span>`)}</div>
      <div class="vmt-foot">
        ${last ? null : html`<button type="button" class="btn ghost sm" onClick=${onClose}>Skip the tour</button>`}
        <span class="sp"></span>
        ${i > 0 ? html`<button type="button" class="btn sm" onClick=${() => setI(i - 1)}>Back</button>` : null}
        ${last ? html`<button type="button" class="btn primary sm" onClick=${onClose} autofocus>Done</button>`
          : html`<button type="button" class="btn primary sm" onClick=${() => setI(i + 1)} autofocus>Next</button>`}
      </div>
    </div>
  </div>`;
}

// The video mode editor's first-run tour (PAD-1670). The first time anyone opens the editor it walks the places that
// matter, one at a time: a spotlight on the place and a card beside it saying what it is for. Skippable at any step
// (Skip, Esc), never shown by itself again (marked seen in the app's storage the moment it first shows, so closing the
// app mid-tour counts), and there again any time: Take the tour on the shortcuts sheet (?) or in the command
// palette (Ctrl K). A place that is off the screen (the top bar runs past a narrow window) gets the card in the
// middle instead of a spotlight on nothing.
//
// core/walk.js draws it (PAD-2606). Keys: Right or Enter the next step, Left the one before, Esc skip.

import { html, useEffect } from "../core/ui.js";
import { Walk } from "../core/walk.js";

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

export function EditorTour({ root, starter, onClose }) {
  useEffect(() => { markTourSeen(); }, []);
  return html`<${Walk} root=${root} steps=${tourSteps(starter)} label="The editor's tour" onClose=${onClose} />`;
}

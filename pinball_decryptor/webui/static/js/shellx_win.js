// The app-wide windows' own Escape rule, shared by shellx_dialogs.js and shellx_history.js.

import { useState } from "./core/ui.js";

// Escape closes only the window on TOP, as in Tk, where each window had its
// own Escape binding and a message box was its window's child.  Core Modal
// calls onClose() with no argument for Escape (and for a click on its own
// scrim, which only the top one can get) and with the click for its ✕, and
// every open Modal hears the key (core request 9).  useWin gives a window a
// class to find it by and an onClose that ignores an Escape meant for a
// window above it: a nested window, a message box, a file picker.
let winSeq = 0;
export function isTop(uid) {
  const mine = document.querySelector("." + uid);
  const scrims = document.querySelectorAll(".scrim");
  return !mine || !scrims.length || mine.closest(".scrim") === scrims[scrims.length - 1];
}
export function useWin(close) {
  const [uid] = useState(() => "sxw" + (++winSeq));
  const onClose = (e) => { if (!e && !isTop(uid)) return; close(); };
  return [uid, onClose];
}

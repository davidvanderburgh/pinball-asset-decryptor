// PAD-2403: a tick box keeps the tick a click gave it until its handler has read it.
//
// A click ticks the box, then bubbles, and only then do "input" and "change" fire. When something around the box
// redraws on that same click (a stack of blocks picks itself), the redraw comes in between: it puts the box back to
// the state the page still holds, and the handler reads the old value, so the click does nothing. Here the click's
// own answer is noted as it happens and put back just before the handlers run.
let ticked = null;                                                    // {box, on}: the box last clicked

const isTick = (el) => !!el && el.tagName === "INPUT" && (el.type === "checkbox" || el.type === "radio");

export function startTicks(win = window) {
  win.addEventListener("click", (e) => { ticked = isTick(e.target) ? { box: e.target, on: e.target.checked } : null; }, true);
  for (const name of ["input", "change"]) {
    win.addEventListener(name, (e) => {
      if (!ticked || ticked.box !== e.target) return;
      if (e.target.checked !== ticked.on) e.target.checked = ticked.on;
      if (name === "change") ticked = null;
    }, true);
  }
}

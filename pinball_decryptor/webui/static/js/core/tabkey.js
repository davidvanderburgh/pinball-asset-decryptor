// The Tab key inside a text box (PAD-2221): the mode notes and the code editor. Tab puts in `unit` at the cursor, or
// moves every selected line in by one; Shift+Tab moves the lines out by one. Each is one step of the box's own undo.
// Esc and then Tab leaves the box, so the keyboard is never stuck in it.
const leaving = new WeakSet();

function put(el, from, to, words) {
  if (el.value.slice(from, to) === words) return;
  el.focus();
  el.setSelectionRange(from, to);
  // execCommand keeps the box's undo and sends the input event; setRangeText is for a browser without it
  if (typeof document !== "undefined" && document.execCommand
    && (words ? document.execCommand("insertText", false, words) : document.execCommand("delete"))) return;
  el.setRangeText(words, from, to, "end");
  el.dispatchEvent(new Event("input", { bubbles: true }));
}

// true when the key was Tab and has been dealt with
export function tabKey(e, unit = "\t") {
  const el = e.currentTarget;
  if (e.key === "Escape") { leaving.add(el); return false; }
  if (e.key === "Shift") return false;                        // Esc, then Shift+Tab, goes back
  const leave = leaving.delete(el);
  if (e.key !== "Tab" || e.ctrlKey || e.altKey || e.metaKey || leave) return false;
  e.preventDefault();
  const [a, b, v] = [el.selectionStart, el.selectionEnd, el.value];
  if (!e.shiftKey && !v.slice(a, b).includes("\n")) { put(el, a, b, unit); return true; }
  const from = a ? v.lastIndexOf("\n", a - 1) + 1 : 0;
  const last = b > a && v[b - 1] === "\n" ? b - 1 : b;        // a selection ending at a line's start leaves that line
  const nl = v.indexOf("\n", last);
  const to = nl < 0 ? v.length : nl;
  const old = v.slice(from, to).split("\n");
  const now = old.map((l) => (e.shiftKey ? l.replace(/^(\t| {1,4})/, "") : l ? unit + l : l));
  put(el, from, to, now.join("\n"));
  const first = now[0].length - old[0].length;
  const all = now.join("\n").length - (to - from);
  const start = Math.max(from, a + first);
  el.setSelectionRange(a === b ? start : a === from ? from : start, a === b ? start : Math.max(start, b + all));
  return true;
}

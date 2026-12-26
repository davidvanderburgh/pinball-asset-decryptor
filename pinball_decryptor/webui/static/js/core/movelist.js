// A plain list whose rows glide when they change places, and fade in when they are new (PAD-2471, listmove.js).
//
//   <${MoveList} as="ul" class="lg-list">${rows.map((r) => html`<li key=${r.id}>…</li>`)}<//>
//
// With arrive, a new row slides in as something just found (PAD-2475), and so do the rows of a list that wasn't on the page a
// moment ago.  Pass it only when the page was already showing what it knew: rows that load with the page were not found.
//
// Every row needs a key of its own that goes with it when it moves: a key with the row's number in it makes a new row.
// Not for the virtual Table (rowslide.js), nor for a list that is dragged into order (reorder.js).

import { html, useLayoutEffect, useRef } from "../vendor/preact-htm.js";
import { places, glide } from "./listmove.js";
import { dur, EASE_OUT } from "./motion.js";

const keysOf = (rows, into = []) => {
  for (const r of Array.isArray(rows) ? rows : [rows]) {
    if (Array.isArray(r)) keysOf(r, into);
    else if (r && typeof r === "object") into.push(String(r.key));
  }
  return into;
};

export function MoveList({ as = "div", arrive = false, children, ...rest }) {
  const ref = useRef(null), had = useRef(null), was = useRef(null);
  const keys = keysOf(children).join("\n");
  // the page still shows the old rows while the new ones are being worked out; most redraws change no row's place
  if (ref.current && had.current !== keys && !was.current) was.current = places(ref.current);
  useLayoutEffect(() => {
    const from = was.current || (arrive && had.current === null ? new Map() : null);
    had.current = keys;
    was.current = null;
    if (from && ref.current) glide(from, ref.current, { ms: dur("--dur-slow"), easing: EASE_OUT, arrive });
  }, [keys]);
  return html`<${as} ref=${ref} ...${rest}>${children}<//>`;
}

// [row, key] for rows that have no id and may be in the list twice: the key is the row's name and which one of that name it is.
export function keyed(rows, name) {
  const seen = new Map();
  return rows.map((r) => {
    const n = name(r), nth = seen.get(n) || 0;
    seen.set(n, nth + 1);
    return [r, n + "\t" + nth];
  });
}

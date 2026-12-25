// The practice menu as a player walks it (PAD-2372): core/practice_layout.py's Menu, for the Start menu tab's preview.
// items: [{kind, label, parent}], parent the index of the folder it is in, -1 none. at: {open, sel}.
export const START = { open: -1, sel: 0 };

const page = (items, open) => items.map((_, n) => n).filter((n) => items[n].parent === open);
const here = (items, at) => (at.sel ? items[page(items, at.open)[at.sel - 1]] : null);

// where it is, if the menu still has that place (it was edited while the preview was open)
export function keep(items, at) {
  if (at.open >= 0 && (!items[at.open] || items[at.open].kind !== "folder")) return START;
  return at.sel <= page(items, at.open).length ? at : { open: at.open, sel: 0 };
}

export const lines = (items, at, normal, back) => [at.open < 0 ? normal : back,
  ...page(items, at.open).map((n) => items[n].label + (items[n].kind === "folder" ? " >" : ""))];

export const heading = (items, at, title) => (at.open < 0 ? title : items[at.open].label);

export function move(items, at, step) {
  const all = page(items, at.open).length + 1;
  return { open: at.open, sel: (at.sel + step + all) % all };
}

// both flippers: into a folder, or back out of one
export function both(items, at) {
  const it = here(items, at);
  if (it && it.kind === "folder") return { open: items.indexOf(it), sel: 1 };
  if (at.open < 0) return at;
  const up = items[at.open].parent;
  return { open: up, sel: page(items, up).indexOf(at.open) + 1 };
}

// what Start plays there: an item, or null for a normal game
export function pick(items, at) {
  const it = here(items, at);
  return it && it.kind !== "folder" ? it : null;
}

// Sorting a small list by its column titles (PAD-1004, shared by PAD-2269). Only the view sorts: the list itself keeps
// its own order.

// by: {key, desc} or null (the list's own order); descFirst: the column starts most first.
export function nextSort(by, key, descFirst = false) {
  if (!by || by.key !== key) return { key, desc: descFirst };
  return by.desc === descFirst ? { key, desc: !descFirst } : null;
}

export function compareCells(x, y, desc) {
  const ex = x === "" || x == null, ey = y === "" || y == null;
  if (ex || ey) return ex === ey ? 0 : ex ? 1 : -1;            // empties last, either way round
  const d = typeof x === "number" && typeof y === "number" ? x - y
    : String(x).localeCompare(String(y), undefined, { numeric: true, sensitivity: "base" });
  return desc ? -d : d;
}

// The indexes of rows, in the order to draw them. No val: as they are.
export function sortedOrder(rows, val, desc) {
  const order = rows.map((_, i) => i);
  return val ? order.sort((a, b) => compareCells(val(rows[a]), val(rows[b]), desc) || a - b) : order;
}

// A sorted list that is typed into must not jump about under the cursor. The order drawn for the names `was`, carried
// over to the names `now`: an edit moves nothing, a row added goes last, a row taken out leaves the others where they
// are. null: some other change, sort again.
export function keepOrder(order, was, now) {
  const n = was.length;
  if (now.length === n) return order;
  if (now.length === n + 1 && was.every((x, i) => x === now[i])) return [...order, n];
  if (now.length === n - 1) {
    let r = now.findIndex((x, i) => x !== was[i]);
    if (r < 0) r = n - 1;
    if (now.slice(r).every((x, i) => x === was[r + 1 + i])) return order.filter((i) => i !== r).map((i) => (i > r ? i - 1 : i));
  }
  return null;
}

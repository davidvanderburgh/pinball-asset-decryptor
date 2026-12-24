// PAD-2263: the order the person's modes are listed in: Name A to Z (how a list starts), Name Z to A, or My order,
// which dragging a mode, Alt+Up / Alt+Down or Move up / Move down makes. Shared by the Stern list (modes.js) and the
// other makers' (modes_jjp.js). webui/modes_order.py keeps the choice per list; the modes themselves are not touched.

import { html, Button, call, openMenu } from "../core/ui.js";
import { useNs } from "../core/store.js";
import { arrange } from "./modes_groups.js";   // PAD-2264

// numbers count as numbers: drop_2 comes before drop_10
const byName = (a, b) => String(a.name).localeCompare(String(b.name), undefined, { numeric: true, sensitivity: "base" });

export const projectScope = (project) => (project ? "project:" + project.replace(/\\/g, "/").replace(/\/+$/, "").toLowerCase() : "");

export function sortModes(rows, idOf, kept) {
  const az = [...rows].sort(byName);
  const { sort = "name", order = [] } = kept || {};
  if (sort === "name_desc") return az.reverse();
  if (sort !== "mine") return az;
  // a mode made since goes at the end
  const at = new Map(order.map((id, i) => [id, i]));
  const place = (r) => (at.has(idOf(r)) ? at.get(idOf(r)) : order.length);
  return az.sort((a, b) => place(a) - place(b));
}

// groups: the list's folders (PAD-2264). A mode is moved among the modes it sits with: its folder's, or those in none.
export function useModeOrder(scope, given, idOf, selId, groups) {
  const kept = (useNs("modes").list_orders || {})[scope] || {};
  const sort = kept.sort || "name";
  const rows = sortModes(given, idOf, kept);
  const ids = rows.map(idOf);
  const { folders, loose } = arrange(rows, groups, idOf);
  const lists = [...folders.map((f) => f.rows), loose].map((l) => l.map(idOf));
  const peersOf = (id) => lists.find((l) => l.includes(id)) || [];
  const save = (how, order) => call("modes.order_set", scope, how, order);
  const put = (id, by, after) => {
    const place = (l) => { const o = l.filter((x) => x !== id); o.splice(o.indexOf(by) + (after ? 1 : 0), 0, id); return o; };
    const peers = peersOf(by);
    if (place(peers).join("\n") !== peers.join("\n")) return save("mine", place(ids));
    return true;
  };
  const peers = peersOf(selId), at = peers.indexOf(selId);
  const canMove = (d) => at >= 0 && at + d >= 0 && at + d < peers.length;
  const move = (d) => { if (canMove(d)) put(selId, peers[at + d], d > 0); };
  // Dropped in another folder it goes in that folder (modes_groups.js). It takes an exact place there only in My order, so
  // filing a mode away never ends a sort by name.
  const zoneOf = (id) => { const f = folders.find((x) => x.rows.some((r) => idOf(r) === id)); return f ? f.name : ""; };
  const drop = {
    canDrag: () => folders.length > 0 || ids.length > 1,
    how: (id, zone) => (sort === "mine" || zoneOf(id) === zone ? "place" : "into"),
    onDrop: async (id, to, file) => {
      const got = await Promise.all([zoneOf(id) !== to.zone ? file(id, to.zone) : true, to.by !== null ? put(id, to.by, to.after) : true]);
      return got.every((g) => g !== false && !(g && g.ok === false));
    },
  };
  const menu = (e) => openMenu(e.currentTarget, [
    { label: "Name A to Z", checked: sort === "name", onClick: () => save("name", kept.order || []) },
    { label: "Name Z to A", checked: sort === "name_desc", onClick: () => save("name_desc", kept.order || []) },
    { label: "My order", checked: sort === "mine", title: "Your own order. Drag a mode in the list to move it.",
      onClick: () => save("mine", (kept.order || []).length ? kept.order : ids) },
    { sep: true },
    { label: "Move up", icon: "up", disabled: !canMove(-1), onClick: () => move(-1),
      title: "Moves the open mode up one place and switches the list to My order." },
    { label: "Move down", icon: "down", disabled: !canMove(1), onClick: () => move(1),
      title: "Moves the open mode down one place and switches the list to My order." },
  ]);
  const button = html`<${Button} kind="ghost" size="sm" icon="sort" cls="mode-sort-btn" disabled=${!scope || given.length < 2} onClick=${menu}
    label="Sort the modes" title="Sorts your modes by name, or in your own order. You can also drag a mode to move it. This only changes the list, not the game." />`;
  return { rows, move, drop, button };
}

// PAD-2263: the order the person's modes are listed in: Name A to Z (how a list starts), Name Z to A, or My order,
// which dragging a mode, Alt+Up / Alt+Down or Move up / Move down makes. Shared by the Stern list (modes.js) and the
// other makers' (modes_jjp.js). webui/modes_order.py keeps the choice per list; the modes themselves are not touched.

import { html, useState, Button, cx, call, openMenu } from "../core/ui.js";
import { useNs } from "../core/store.js";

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

export function useModeOrder(scope, given, idOf, selId) {
  const kept = (useNs("modes").list_orders || {})[scope] || {};
  const sort = kept.sort || "name";
  const rows = sortModes(given, idOf, kept);
  const ids = rows.map(idOf);
  const [drag, setDrag] = useState(null);           // the id being dragged
  const [over, setOver] = useState(null);           // {id, after}: where it would land
  const save = (how, order) => call("modes.order_set", scope, how, order);
  const put = (order) => { if (order.join("\n") !== ids.join("\n")) save("mine", order); };
  const at = ids.indexOf(selId);
  const canMove = (d) => at >= 0 && at + d >= 0 && at + d < ids.length;
  const move = (d) => {
    if (!canMove(d)) return;
    const order = [...ids];
    [order[at], order[at + d]] = [order[at + d], order[at]];
    put(order);
  };
  const end = () => { setDrag(null); setOver(null); };
  const dragProps = (id) => ({
    draggable: ids.length > 1 ? "true" : undefined,
    onDragStart: (e) => { e.dataTransfer.effectAllowed = "move"; e.dataTransfer.setData("text/x-pad-mode", id); setDrag(id); },
    onDragOver: (e) => {
      if (drag == null) return;
      e.preventDefault();
      e.dataTransfer.dropEffect = "move";
      const r = e.currentTarget.getBoundingClientRect();
      const after = e.clientY > r.top + r.height / 2;
      if (!over || over.id !== id || over.after !== after) setOver({ id, after });
    },
    onDrop: (e) => {
      if (drag == null) return;
      e.preventDefault();
      if (over && over.id !== drag) {
        const order = ids.filter((x) => x !== drag);
        order.splice(order.indexOf(over.id) + (over.after ? 1 : 0), 0, drag);
        put(order);
      }
      end();
    },
    onDragEnd: end,
  });
  const dragCls = (id) => cx(drag === id && "mode-dragging",
    over && over.id === id && drag !== id && (over.after ? "mode-drop-after" : "mode-drop-before"));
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
  return { rows, move, dragProps, dragCls, button };
}

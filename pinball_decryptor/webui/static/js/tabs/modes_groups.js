// PAD-2264: folders in the Modes list, for a project with many modes. One module for every maker: the Stern Modes tab
// and the JJP-style makers' Modes tab draw their own rows, and take the folders' headings, menus, drag and dialog from
// here. A folder only sorts the list (core/mode_groups.py): the modes keep their order on the card, so nothing here
// may reorder or rename a mode. Dragging a mode, in a folder or out of one, is core/reorder.js (PAD-2352).
import { html, useEffect, useRef, useState, Button, Check, Field, Icon, Modal, Note, cx, Twist, openMenu, tip } from "../core/ui.js";
import { useReorder } from "../core/reorder.js";
import { EnterKey } from "./modes_new.js";

const CSS = "/static/css/tabs/modes_groups.css";
if (typeof document !== "undefined" && !document.querySelector(`link[href="${CSS}"]`)) {
  const l = document.createElement("link");
  l.rel = "stylesheet";
  l.href = CSS;
  document.head.appendChild(l);
}

const NEW_TIP = "Groups modes under a folder in this list. The order they go on the card does not change.";

// The list as drawn: each folder with its modes, then the modes in no folder, all in the order the rows came in.
export function arrange(rows, groups, keyOf) {
  const at = new Map();
  const folders = (groups || []).map((g) => {
    const f = { name: g.name, rows: [] };
    (g.modes || []).forEach((m) => { if (!at.has(m)) at.set(m, f); });
    return f;
  });
  const loose = [];
  (rows || []).forEach((r) => { const f = at.get(keyOf(r)); (f ? f.rows : loose).push(r); });
  return { folders, loose };
}

const foldKey = (place) => "pad.modes.folders." + (place || "");
const same = (a, b) => a.toLowerCase() === b.toLowerCase();
function readFolds(place) {
  try { const v = JSON.parse(localStorage.getItem(foldKey(place)) || "[]"); return Array.isArray(v) ? v.map(String) : []; }
  catch (e) { return []; }
}

// place: whose list this is (a project or a game), for the folds kept in this browser; rows: the person's modes;
// keyOf(row): the name core/mode_groups.py knows it by; open: the open mode's key; act(op, args) -> {ok, error}
// drop: where a dragged mode may land and what that saves (modes_order.js); box: the ref of the element around the list
export function useFolders({ place, groups, rows, keyOf, open, act, drop, box }) {
  const [folds, setFolds] = useState(() => readFolds(place));
  const [dialog, setDialog] = useState(null);       // {old, name, modes}
  const { folders, loose } = arrange(rows, groups, keyOf);
  const inOf = (key) => folders.find((f) => f.rows.some((r) => keyOf(r) === key));
  const isFolded = (name) => folds.some((n) => same(n, name));
  const keep = (next) => {
    setFolds(next);
    try { localStorage.setItem(foldKey(place), JSON.stringify(next)); } catch (e) { /* private window */ }
  };
  const fold = (name, closed) => keep([...folds.filter((n) => !same(n, name)), ...(closed ? [name] : [])]);
  useEffect(() => { setFolds(readFolds(place)); }, [place]);
  // another mode was opened, and it sits in a folded folder: show it. The one open already may be folded away.
  const was = useRef({ place, open });
  useEffect(() => {
    const before = was.current;
    was.current = { place, open };
    if (!open || !before.open || before.place !== place || before.open === open) return;
    const f = inOf(open);
    if (f && isFolded(f.name)) fold(f.name, false);
  }, [open, place]);

  const move = (key, to) => act("move", { modes: [key], to });
  const make = (key) => setDialog({ old: "", name: "", modes: key ? [key] : [] });
  const edit = (f) => setDialog({ old: f.name, name: f.name, modes: f.rows.map(keyOf) });
  const save = async (name, modes) => {
    const old = dialog.old;
    const res = await act("set", { old, name, modes });
    if (!res || !res.ok) return (res && res.error) || "The folder was not saved.";
    if (old && isFolded(old)) keep([...folds.filter((n) => !same(n, old)), name.trim()]);
    if (!old && isFolded(name.trim())) fold(name.trim(), false);     // a folder of that name was folded once
    setDialog(null);
    return "";
  };
  const point = (e) => { e.preventDefault(); return { x: e.clientX, y: e.clientY }; };
  const folderMenu = (anchor, f) => openMenu(anchor, [
    { label: "Edit folder…", icon: "edit", onClick: () => edit(f), title: "Changes its name and which modes are in it." },
    { label: "Remove folder", icon: "trash", onClick: () => act("remove", { name: f.name }), title: "Takes the folder away and keeps its modes." },
  ]);
  const rowMenu = (e, key) => {
    const mine = inOf(key);
    openMenu(point(e), [
      folders.length ? { header: "Move to folder" } : null,
      ...folders.map((f) => ({ label: f.name, raw: true, icon: f === mine ? "check" : "folder", disabled: f === mine, onClick: () => move(key, f.name) })),
      { label: "New folder…", icon: "plus", onClick: () => make(key) },
      mine ? { sep: true } : null,
      mine ? { label: "Take out of its folder", icon: "x", onClick: () => move(key, "") } : null,
    ]);
  };
  const ro = useReorder({
    box,
    order: [...folders.flatMap((f) => ["f:" + f.name, ...(isFolded(f.name) ? [] : f.rows.map(keyOf))]), "loose", ...loose.map(keyOf)],
    canDrag: drop.canDrag,
    how: drop.how,
    onDrop: (key, to) => drop.onDrop(key, to, move),
  });
  const { drag, over } = ro;                        // the mode being dragged; the other folder it would go in, "" is none
  // what a mode's row takes: its right-click menu and the drag
  const rowProps = (key) => ({ onContextMenu: (e) => rowMenu(e, key), ...ro.row(key) });

  const head = (f) => {
    const closed = isFolded(f.name), n = f.rows.length;
    const holds = closed && f.rows.some((r) => keyOf(r) === open);
    return html`<div class=${cx("mg-head", holds && "holds")} role="presentation" ...${ro.part("f:" + f.name)} onContextMenu=${(e) => folderMenu(point(e), f)}>
      <button type="button" class="mg-fold" aria-expanded=${!closed} onClick=${() => fold(f.name, !closed)}
        ...${tip(closed ? "Shows this folder's modes." : "Folds this folder's modes away.")}>
        <${Twist} open=${!closed} /><${Icon} name="folder" /><span class="mg-name ellip notr">${f.name}</span><span class="mg-n">${n}</span></button>
      <${Button} kind="ghost" size="xs" icon="more" cls="mg-more" label="Folder menu" title="Edit or remove this folder." onClick=${(e) => folderMenu(e.currentTarget, f)} />
    </div>`;
  };
  // the person's part of the list; draw(row) draws one mode
  const list = (draw) => (!folders.length ? loose.map(draw) : html`
    ${folders.map((f) => html`<div class=${cx("mg-group", over === f.name && "over")} role="group" aria-label=${f.name} key=${"f:" + f.name} ...${ro.zone(f.name)}>
      ${head(f)}
      ${isFolded(f.name) ? null : html`<div class="mg-in">${f.rows.length ? f.rows.map(draw)
        : html`<div class="small muted mg-empty" ...${ro.part("e:" + f.name)}>No modes in it yet. Drag one here.</div>`}</div>`}
    </div>`)}
    <div class=${cx("mg-loose", over === "" && "over")} role="presentation" key="loose" ...${ro.zone("")}>
      ${loose.map(draw)}
      ${drag && inOf(drag) ? html`<div class="small muted mg-out" ...${ro.part("out")}>Drop here to take it out of its folder</div>` : null}
    </div>`);
  return {
    list, rowProps, make,
    boxProps: ro.list,               // for the element around the list
    // the rows on show, in the order they are drawn, for the arrow keys
    shown: [...folders.flatMap((f) => (isFolded(f.name) ? [] : f.rows)), ...loose],
    dialog: dialog ? html`<${FolderDialog} key=${dialog.old || "new"} start=${dialog} rows=${rows} keyOf=${keyOf} inOf=${inOf}
      save=${save} onClose=${() => setDialog(null)} />` : null,
  };
}

export function NewFolderButton({ onClick, disabled }) {
  return html`<${Button} size="sm" icon="folder" cls="mg-new" label="New folder" disabled=${disabled} title=${{ head: "New folder", lines: [NEW_TIP] }} onClick=${onClick} />`;
}

function FolderDialog({ start, rows, keyOf, inOf, save, onClose }) {
  const [name, setName] = useState(start.name);
  const [picked, setPicked] = useState(start.modes);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const go = async () => {
    if (busy) return;
    setBusy(true);
    const e = await save(name, picked);
    if (e) { setError(e); setBusy(false); }
  };
  const flip = (k, on) => setPicked((p) => (on ? [...p.filter((x) => x !== k), k] : p.filter((x) => x !== k)));
  return html`<${Modal} title=${start.old ? "Edit folder" : "New folder"} icon="folder" cls="mg-dialog" onClose=${onClose}
    footer=${html`<span class="sp"></span><${Button} onClick=${onClose}>Cancel<//>
      <${Button} kind="primary" busy=${busy} onClick=${go}>${start.old ? "Save folder" : "Make folder"}<//>`}>
    <${EnterKey} onEnter=${go} />
    <div class="stack">
      <label class="lbl" for="mg-name">Folder name</label>
      <${Field} id="mg-name" value=${name} maxLength=${40} autoFocus selectAll bad=${!!error} onChange=${(v) => { setName(v); setError(""); }} />
      ${error ? html`<${Note} kind="err">${error}<//>` : null}
      <div class="lbl">Modes in this folder</div>
      <div class="mg-picks">
        ${rows.map((r) => {
          const k = keyOf(r), f = inOf(k);
          return html`<${Check} key=${k} cls="mg-pick" checked=${picked.includes(k)} onChange=${(on) => flip(k, on)}
            label=${html`<span class="notr">${r.name}</span>${f && f.name !== start.old ? html`<span class="muted small mg-where">in <span class="notr">${f.name}</span></span>` : null}`} />`;
        })}
        ${!rows.length ? html`<div class="small muted">No modes yet.</div>` : null}
      </div>
      <div class="small muted">Folders only sort this list. The order the modes go on the card does not change.</div>
    </div>
  <//>`;
}

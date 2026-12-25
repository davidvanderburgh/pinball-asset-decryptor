// The video mode editor's finish pass (PAD-1671): the right-click menus, the History panel (every step and the
// versions kept, with the way back) and files dropped from the desktop. Held to the plan's design language
// (docs/plans/video_mode_maker.md, section 6): the app's own menu (ui.js openMenu), tokens only, one sentence and
// one button in every empty place.

import { html, useEffect, useRef, useState, Button, Icon, tip, call, cx, openMenu } from "../core/ui.js";
import { MoveList } from "../core/movelist.js";

// ---- right-click menus -----------------------------------------------------------------------------------------
// Each builder returns openMenu's items: the same commands the palette and the keys run, for what was clicked.
const sep = { sep: true };

// the picked things (on the stage or in Layers)
export function thingItems(ed) {
  const n = ed.sel.length, pls = ed.places(), one = n === 1 ? pls[ed.sel[0]] : null;
  const anyLocked = ed.sel.some((i) => pls[i] && pls[i].locked), anyHidden = ed.sel.some((i) => pls[i] && pls[i].hidden);
  const grouped = ed.sel.some((i) => ed.groupOf(i).length > 1);
  return [
    { header: one ? one.thing : n + " things" },
    { label: "Cut", icon: "copy", kbd: "Ctrl X", onClick: () => { ed.copy(); ed.remove(); } },
    { label: "Copy", icon: "copy", kbd: "Ctrl C", onClick: () => ed.copy() },
    { label: "Duplicate", icon: "plus", kbd: "Ctrl D", onClick: () => ed.duplicate() },
    { label: "Remove", icon: "trash", kbd: "Delete", onClick: () => ed.remove() },
    sep,
    { label: "Arrange", icon: "list", submenu: [
      { label: "Bring to front", kbd: "Ctrl Shift ]", onClick: () => ed.arrange("front") },
      { label: "Bring forward", kbd: "Ctrl ]", onClick: () => ed.arrange("forward") },
      { label: "Send backward", kbd: "Ctrl [", onClick: () => ed.arrange("backward") },
      { label: "Send to back", kbd: "Ctrl Shift [", onClick: () => ed.arrange("back") }] },
    { label: "Align", icon: "grip", disabled: n < 1, submenu: [
      ...[["left", "Left"], ["centre", "Centers"], ["right", "Right"], ["top", "Top"], ["middle", "Middles"], ["bottom", "Bottom"]]
        .map(([k, l]) => ({ label: l, onClick: () => ed.align(k) })),
      sep,
      { label: "Distribute across", disabled: n < 3, onClick: () => ed.align("dist_x") },
      { label: "Distribute down", disabled: n < 3, onClick: () => ed.align("dist_y") }] },
    { label: "Group", kbd: "Ctrl G", disabled: n < 2, onClick: () => ed.group() },
    { label: "Ungroup", kbd: "Ctrl Shift G", disabled: !grouped, onClick: () => ed.ungroup() },
    sep,
    { label: anyLocked ? "Unlock" : "Lock", icon: anyLocked ? "unlock" : "lock", title: "A locked thing cannot be dragged on the stage", onClick: () => ed.toggle("locked") },
    { label: anyHidden ? "Show" : "Hide", icon: anyHidden ? "eye" : "eye-off", title: "A hidden thing is not drawn in the editor; the game still has it", onClick: () => ed.toggle("hidden") },
    sep,
    { label: "Add a keyframe here", icon: "clock", kbd: "K", title: "At the playhead, for the picked things", onClick: () => ed.tlc.addKeys() },
  ];
}

// the empty stage: what can be put there, and what the stage shows
export function stageItems(ed, ctx, x, y) {
  const things = (ed.doc.things || []).slice(0, 40);
  return [
    { label: "Paste here", icon: "copy", kbd: "Ctrl V", disabled: !ed.canPaste(), onClick: () => ed.paste(false, x, y) },
    things.length ? { label: "Add here", icon: "plus", submenu: things.map((t) => ({ label: t.id, onClick: () => ed.add("thing", t.id, x, y) })) }
      : { label: "Bring art in…", icon: "plus", onClick: () => call("vmodes.pick") },
    { label: "Select everything", kbd: "Ctrl A", disabled: !ed.places().length, onClick: () => ed.setSel(ed.places().map((_, i) => i)) },
    sep,
    { label: "Show", icon: "eye", submenu: ctx.viewItems() },
    { label: "Zoom to fit", icon: "fit", kbd: "Ctrl 0", onClick: () => ed.fit() },
    { label: "Zoom to 100%", kbd: "Ctrl 1", onClick: () => ed.zoomTo(1) },
    sep,
    { label: "Add a phase…", icon: "blocks", kbd: "Ctrl P", onClick: () => ctx.picker() },
    { label: "Play this phase", icon: "play", kbd: "F5", disabled: !ed.packOk, onClick: () => ctx.play() },
    { label: "Every command…", icon: "search", kbd: "Ctrl K", onClick: () => ctx.palette() },
  ];
}

// a tile in Assets: a kind of thing, or a picture not yet a thing
export function assetItems(ed, kind, id) {
  const pls = ed.places(), mine = pls.map((p, i) => (p.thing === id ? i : -1)).filter((i) => i >= 0);
  const thing = kind === "thing" ? (ed.doc.things || []).find((t) => t.id === id) : null;
  const pic = kind === "picture" ? id : thing && thing.picture;
  return [
    { header: id },
    { label: "Put one on the stage", icon: "plus", kbd: "Enter", onClick: () => ed.add(kind, id) },
    kind === "thing" ? { label: mine.length ? "Select the " + mine.length + " on the stage" : "None on this phase's stage", disabled: !mine.length, onClick: () => ed.setSel(mine) } : null,
    sep,
    pic ? { label: "Swap its art…", icon: "image", title: "Pick another picture file: everything that uses this one follows", onClick: () => call("vmodes.pick", pic) } : null,
    { label: "Bring more art in…", icon: "upload", onClick: () => call("vmodes.pick") },
  ];
}

// a HUD part (in Layers or on the stage)
export function hudItems(ed, i) {
  const h = (ed.doc.hud || [])[i];
  if (!h) return [];
  const phid = ed.phase().id, all = !h.phases || !h.phases.length, here = all || h.phases.includes(phid);
  return [
    { header: "HUD · " + h.id },
    { label: here ? "Hide in this phase" : "Show in this phase", icon: here ? "eye-off" : "eye",
      title: "A HUD part shows in every phase until it is given a list of them",
      onClick: () => {
        const ids = ed.doc.phases.map((p) => p.id);
        const next = (all ? ids : h.phases).filter((p) => p !== phid).concat(here ? [] : [phid]);
        ed.setHudPart(here ? "Hide " + h.id + " in this phase" : "Show " + h.id + " in this phase",
          { phases: next.length === ids.length ? undefined : next }, i);
      } },
    { label: "Look and feel", icon: "palette", onClick: () => ed.showStyle() },
    sep,
    { label: "Remove", icon: "trash", kbd: "Delete", onClick: () => { ed.setHud(i); ed.removeHud(); } },
  ];
}

// open items at the pointer (or under an element, for the Menu key)
export function menuAt(e, items) {
  e.preventDefault(); e.stopPropagation();
  const list = (items || []).filter(Boolean);
  if (!list.length) return;
  const at = e.clientX || e.clientY ? { x: e.clientX, y: e.clientY - 4 }
    : (() => { const r = e.currentTarget.getBoundingClientRect(); return { x: r.left + 12, y: r.top + r.height / 2 }; })();
  openMenu(at, list);
}

// ---- files from the desktop ---------------------------------------------------------------------------------------
export const hasFiles = (e) => !!e.dataTransfer && [...(e.dataTransfer.types || [])].includes("Files");

// What a drop did, in one line for the status chip and its tip.
export function dropWords(r) {
  const parts = [];
  if (r.added && r.added.length) parts.push(r.added.length === 1 ? r.added[0] : r.added.length + " pictures");
  if (r.sounds && r.sounds.length) parts.push(r.sounds.length === 1 ? "the sound " + r.sounds[0] : r.sounds.length + " sounds");
  return parts.length ? "Brought in " + parts.join(" and ") : "";
}

// ---- the History panel ---------------------------------------------------------------------------------------------
function when(t) {
  if (!t) return "";
  const d = new Date(t * 1000), now = new Date(), s = (now - d) / 1000;
  const hm = d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
  if (s < 60) return "just now";
  if (s < 3600) return Math.round(s / 60) + " min ago";
  if (d.toDateString() === now.toDateString()) return "today " + hm;
  return d.toLocaleDateString([], { day: "numeric", month: "short" }) + " " + hm;
}

const SHOWN = 200;      // steps listed at first; "Older changes" brings the rest

export function HistoryPanel({ ed, onClose }) {
  const [h, setH] = useState(null);
  const [name, setName] = useState("");
  const [busy, setBusy] = useState("");
  const [msg, setMsg] = useState(null);                  // {kind, text}
  const [all, setAll] = useState(false);
  const [renaming, setRenaming] = useState(null);         // {id, name}
  const box = useRef(null);
  const load = () => call("vmodes.edit_history").then((r) => setH(r || { ok: false, steps: [], versions: [], pos: 0 })).catch(() => setH({ ok: false, steps: [], versions: [], pos: 0 }));
  useEffect(() => { ed.queue.then(load); }, [ed.hist && ed.hist.steps, ed.hist && ed.hist.pos]);
  useEffect(() => { if (box.current) box.current.focus(); }, []);
  const run = async (what, fn) => {
    setBusy(what); setMsg(null);
    try {
      const r = await fn();
      if (r && r.ok === false) setMsg({ kind: "err", text: ((r.problems || [])[0]) || "That did not work." });
      else if (r && r.notes && r.notes.length && what === "restore") setMsg({ kind: "warn", text: r.notes[0] });
      if (r && r.versions) setH((v) => Object.assign({}, v, { versions: r.versions }));
      return r;
    } finally { setBusy(""); }
  };
  const keep = () => run("keep", async () => {
    await ed.queue;
    const r = await call("vmodes.edit_version_keep", name.trim());
    if (r && r.ok) { setName(""); setMsg({ kind: "ok", text: "Kept. Go back to it from here whenever you like." }); }
    return r;
  });
  const steps = (h && h.steps) || [], pos = h ? h.pos : 0, versions = (h && h.versions) || [];
  const shown = all ? steps : steps.slice(-SHOWN);
  const first = h && steps.length && steps[0].n === 1;       // the listing reaches back to the first step
  return html`<div class="vmh" ref=${box} role="dialog" aria-label="History" tabindex="-1"
      onKeyDown=${(e) => { if (e.key === "Escape" && !renaming) { e.preventDefault(); e.stopPropagation(); onClose(); } }}>
    <div class="vmh-h"><${Icon} name="clock" /><b>History</b><span class="sp"></span>
      <${Button} kind="ghost" size="sm" icon="x" label="Close" title="Close (Escape)" onClick=${onClose} /></div>
    <div class="vmh-b">
      <div class="vme-lab"><span>Versions</span></div>
      <form class="vmh-keep" onSubmit=${(e) => { e.preventDefault(); if (!busy) keep(); }}>
        <div class="field sm"><input class="vmh-name" value=${name} maxlength="60" placeholder="Name this version (or leave it blank)"
          onInput=${(e) => setName(e.target.value)} ...${tip({ head: "A name for this version", lines: ["Something to know it by later: Before the new boss", "Left blank, it is known by the time it was kept"] })} /></div>
        <${Button} size="sm" kind="primary" type="submit" busy=${busy === "keep"} disabled=${!!busy}
          title=${{ head: "Keep this version", lines: ["A whole copy of the mode as it is now, to go back to", "Kept until you remove it"] }}>Keep<//>
      </form>
      ${msg ? html`<div class=${cx("vmh-msg", msg.kind)} role="status">${msg.text}</div>` : null}
      ${!h ? html`<div class="vmh-rows vmh-wait"><span class="spin"></span></div>`
        : versions.length ? html`<${MoveList} class="vmh-rows">${versions.map((v) => html`<div class=${cx("vmh-ver", v.same && "on")} key=${v.id}>
            ${renaming && renaming.id === v.id
              ? html`<div class="field sm grow"><input value=${renaming.name} maxlength="60" autofocus
                  onInput=${(e) => setRenaming({ id: v.id, name: e.target.value })}
                  onBlur=${() => { const nm = renaming.name.trim(); setRenaming(null); if (nm !== v.name) run("rename", () => call("vmodes.edit_version_rename", v.id, nm)); }}
                  onKeyDown=${(e) => { if (e.key === "Enter") e.target.blur(); else if (e.key === "Escape") { e.stopPropagation(); setRenaming(null); } }} /></div>`
              : html`<div class="vmh-vt"><span class="nm">${v.name || (v.auto ? "When you sat down" : "Kept")}</span>
                  <span class="dim mono">${when(v.t)} · ${v.phases} ${v.phases === 1 ? "phase" : "phases"} · ${v.things} placed</span></div>`}
            ${v.same ? html`<span class="chip sm">now</span>`
              : html`<${Button} size="sm" disabled=${!!busy} busy=${busy === "restore" + v.id}
                  title=${{ head: "Go back to this version", lines: ["The whole mode as it was then", "It is one more step: Ctrl Z undoes going back"] }}
                  onClick=${() => run("restore", () => ed.restore(v.id))}>Go back<//>`}
            <button type="button" class="vme-ic" onClick=${() => setRenaming({ id: v.id, name: v.name })} ...${tip(v.auto ? "Name it: a named version is kept until you remove it" : "Rename")}><${Icon} name="edit" /></button>
            <button type="button" class="vme-ic" disabled=${!!busy} onClick=${() => run("remove", () => call("vmodes.edit_version_remove", v.id))} ...${tip("Remove this version. The mode itself is not touched")}><${Icon} name="trash" /></button>
          </div>`)}<//>`
        : html`<div class="vme-empty-s">No versions yet. Keep one before a big change, and it is one click to come back.</div>`}
      <div class="vme-lab"><span>Every change</span><span class="vme-shared">${h ? (h.total || steps.length) + (h.total === 1 ? " step" : " steps") : ""}</span></div>
      ${!h ? null : !steps.length ? html`<div class="vme-empty-s">No changes yet. Every change you make is a step here, kept even after the app is closed.</div>`
        : html`<div class="vmh-rows steps" role="listbox" aria-label="Every change, newest first">
          ${shown.slice().reverse().map((s) => html`<button type="button" key=${s.n} role="option" aria-selected=${s.n === pos}
              class=${cx("vmh-step", s.n === pos && "on", s.n > pos && "ahead")} disabled=${!!busy}
              onClick=${() => { if (s.n !== pos) run("goto", () => ed.goto(s.n)); }}
              ...${tip(s.n === pos ? "The mode is here" : s.n > pos ? "Undone: click to redo up to here" : "Click to go back to just after this change")}>
            <span class="dot"></span><span class="nm">${s.label}</span><span class="dim mono">${when(s.t)}</span></button>`)}
          ${!all && steps.length > SHOWN ? html`<button type="button" class="vmh-step more" onClick=${() => setAll(true)}>Older changes (${steps.length - SHOWN} more)</button>` : null}
          ${first && (all || steps.length <= SHOWN) ? html`<button type="button" role="option" aria-selected=${pos === 0} class=${cx("vmh-step", pos === 0 && "on")} disabled=${!!busy}
              onClick=${() => { if (pos !== 0) run("goto", () => ed.goto(0)); }} ...${tip("Before the first change in this history")}>
            <span class="dot"></span><span class="nm">Where this history begins</span></button>` : null}
        </div>`}
    </div>
  </div>`;
}

// The Start menu tab's two welcome tips. Simon (2026-12-23: "pop a box up which says: New to PAD? This is the Start Menu
// layout tool ... Maybe have a fancy arrow curving out of the box towards the example button?"; "When the user goes to
// the bottom: This is the Preview of your layout"; "Please use this kind of style of talking"; "Add a check box for each
// to never show this again but add the facility to turn it back on somewhere"). They lie over the page, held to the map
// and the preview; the tick at the top of the tab brings them back (attractmenu.set_tip).
import { html, useState, useEffect, useRef, Button, Check, call, cx, pageZoom } from "../core/ui.js";

const seen = new Set();                                   // "<project>|<tip>" shown since the page opened
let closeNow = null;
export const closeTips = () => closeNow && closeNow();
let asked = false;                                        // called back with the switch: shown on a layout of the owner's too
export const tipsAgain = () => { asked = true; seen.clear(); };

const GAP = 6;
// where things are inside the layer *host*
const within = (host, sel) => {
  const e = host.querySelector(sel);
  if (!e) return null;
  const z = pageZoom(), h = host.getBoundingClientRect(), r = e.getBoundingClientRect();
  return { l: (r.left - h.left) / z, t: (r.top - h.top) / z, r: (r.right - h.left) / z, b: (r.bottom - h.top) / z };
};

// the box's place and the arrow from it: [x, y] start, two bends, the end
const PLACES = {
  map(host, boxH) {
    const hd = within(host, ".pm-board > .hd"), to = within(host, ".pm-example-btn");
    if (!hd || !to) return null;
    const x = (to.l + to.r) / 2, room = x - hd.l - 110, w = Math.min(600, Math.max(320, room));
    const l = Math.max(hd.l + 14, x - 90 - w), t = to.b + 44, end = [x, to.b + GAP];
    const from = l + w < x - 30 ? [l + w, t + 70] : [Math.min(l + w - 40, x), t];
    return { l, t, w, path: [from, [x + 6, from[1] + 6], [x + 2, end[1] + 46], end] };
  },
  preview(host, boxH) {
    const s = within(host, ".pm-screen"), to = within(host, ".pm-movebtn");
    if (!s || !to) return null;
    const w = Math.min(600, s.r - s.l - 150), l = s.l + (s.r - s.l - w) / 2 - 30, t = s.t + 16;
    const y = (to.t + to.b) / 2, from = [l + w, t + Math.min(boxH * 0.55, 220)], out = Math.max(from[0], to.r) + 95;
    return { l, t, w, path: [from, [out, from[1]], [out, y], [to.r + GAP, y]] };
  },
};

function Tip({ place, title, onClose, onNever, action, children }) {
  const layer = useRef(null), box = useRef(null);
  const [at, setAt] = useState(null);
  const [never, setNever] = useState(false);
  useEffect(() => {
    const host = layer.current && layer.current.parentElement;
    if (!host) return undefined;
    const measure = () => { const p = PLACES[place](host, box.current ? box.current.offsetHeight : 300);
      setAt((was) => JSON.stringify(was) === JSON.stringify(p) ? was : p); };
    measure();
    const watch = new ResizeObserver(measure);
    watch.observe(host);
    if (box.current) watch.observe(box.current);
    return () => watch.disconnect();
  }, [place]);
  const done = () => { if (never) onNever(); onClose(); };
  const p = at && at.path;
  return html`<div ref=${layer} class=${cx("smt-layer", "smt-" + place)}>
    ${p ? html`<svg class="smt-arrow" aria-hidden="true"><defs><marker id=${"smt-head-" + place} viewBox="0 0 12 12" refX="9" refY="6" markerWidth="5" markerHeight="5" orient="auto">
        <path d="M1 1 L10 6 L1 11" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round" /></marker></defs>
      <path d=${`M${p[0].join(" ")} C${p[1].join(" ")} ${p[2].join(" ")} ${p[3].join(" ")}`} pathLength="1" marker-end=${`url(#smt-head-${place})`} /></svg>` : null}
    <div ref=${box} class="smt-box" role="dialog" aria-label=${title} style=${at ? { left: at.l + "px", top: at.t + "px", width: at.w + "px" } : { visibility: "hidden", width: "560px" }}
        onKeyDown=${(e) => { if (e.key === "Escape") { e.stopPropagation(); done(); } }}>
      <h3>${title}</h3>
      ${children}
      <div class="smt-foot"><${Check} checked=${never} label="Never show this again" onChange=${setNever}
          title="Bring it back with Show the welcome tips, at the top of this tab." />
        <span class="sp"></span>
        ${action ? html`<${Button} onClick=${() => { done(); action.run(); }} title=${action.title}>${action.label}<//>` : null}
        <${Button} kind="primary" onClick=${done}>Got it<//></div>
    </div>
  </div>`;
}

export function StartMenuTips({ project, tips, own, onExample }) {
  const [open, setOpen] = useState({ map: false, preview: false });
  const mark = useRef(null);
  const show = (k, on) => setOpen((o) => ({ ...o, [k]: on }));
  useEffect(() => { closeNow = () => setOpen({ map: false, preview: false }); return () => { closeNow = null; }; }, []);
  // the map's opens with the tab on a card with no layout of its own yet, with the page moved to it; the preview's as the
  // preview comes into view
  useEffect(() => {
    const host = mark.current && mark.current.parentElement;
    if (!host || !tips) return undefined;
    const watch = [];
    if (!tips.map) show("map", false);
    else if ((!own || asked) && !seen.has(project + "|map")) {
      seen.add(project + "|map"); show("map", true);
      const b = host.querySelector(".pm-board");
      if (b) b.scrollIntoView({ behavior: "smooth", block: "start" });
    }
    const screen = host.querySelector(".pm-screen"), key = project + "|preview";
    if (!tips.preview) show("preview", false);
    else if (screen && !seen.has(key)) {
      const io = new IntersectionObserver((hits) => {
        if (document.querySelector(".pm-demo") || !hits.some((h) => h.isIntersecting)) return;
        seen.add(key); io.disconnect(); show("preview", true);
      }, { threshold: 0.6 });
      io.observe(screen); watch.push(io);
    }
    return () => watch.forEach((io) => io.disconnect());
  }, [project, tips && tips.map, tips && tips.preview]);
  return html`<span ref=${mark} hidden></span>
    ${open.map ? html`<${Tip} place="map" title="New to PAD?" onClose=${() => show("map", false)} onNever=${() => call("attractmenu.set_tip", "map", false)}
        action=${{ label: "Show me the example", title: "Puts the example layout on the map. Undo brings yours back.", run: onExample }}>
      <p>This is the Start Menu layout tool. ${own ? "Right now the map shows the layout you have made for this card." : "Right now the map shows the actual start menu your card uses."} All the other settings you can add are on the right, under Not used.</p>
      <p>Want an idea of the scope here? Click <b>Example layout</b> and have a look around. Not for you? <b>Undo</b> puts your own menu straight back.</p>
      <ul>
        <li>Most text is editable. Just click a name and type.</li>
        <li>Change the order by dragging folders and settings/game modes up and down.</li>
        <li>A setting/game mode can go almost anywhere you like, in a folder or straight on the start menu.</li>
        <li>See a dimmed box? It isn't switched on yet, so it stays off the card. If it has an orange icon, click that to go to its setting.</li>
      </ul>
      <p>At the bottom you will see a preview of how it will all look on the machine.</p>
    <//>` : null}
    ${open.preview ? html`<${Tip} place="preview" title="This is your preview" onClose=${() => show("preview", false)} onNever=${() => call("attractmenu.set_tip", "preview", false)}>
      <p>This is how your layout will look on the machine.</p>
      <ul>
        <li>You can edit text here or in the layout. It's the same text, so change it wherever suits you.</li>
        <li>Try it out! The buttons under the picture work like the ones on the machine: flippers, Action and Start.</li>
        <li>You can't change the menu order here. Do that on the map above.</li>
        <li>You can move things to wherever you want them on the machine's screen. Click <b>Enable moveable assets</b> first, then drag them.</li>
      </ul>
    <//>` : null}`;
}

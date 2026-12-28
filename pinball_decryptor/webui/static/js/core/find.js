// Find anything (PAD-2546): Ctrl+K, or the magnifier in the top bar, opens one box over any tab. Typing lists the sounds,
// videos, pictures, lines of text, settings, tabs and menu actions that match; Enter goes there.
// The project's files and text are searched in Python (webui/finder.py). Tabs, menu actions and the settings whose names are
// written in the page are matched here, in English and in the language on screen. Both are drawn together, when the answer
// is in, so the list does not jump. `fold`, `rankOf` and the order of a group are the twins of webui/find_index.py's.
import { html, useEffect, useLayoutEffect, useMemo, useRef, useState, Button, Icon, Spinner, cx, menuOpen } from "./ui.js";
import { useNs, state } from "./store.js";
import { call } from "./rpc.js";
import { t } from "./i18n.js";
import { goTo } from "./goto.js";
import { openPlace } from "./subpages.js";
import { placesNow } from "./find_places.js";
import { askAgent, useAgentAsk } from "./ask_agent.js";
import { openDialog } from "./dialogs.js";

const PER_KIND = 8;
// kind: [its heading, its icon]; the order kinds go in when none matches better
const KINDS = {
  tab: ["Go to", "external"], setting: ["Settings", "gear"], action: ["Actions", "play"], audio: ["Sounds", "audio"],
  video: ["Videos", "video"], image: ["Images", "images"], text: ["Text", "text"],
  help: ["Help", "help"],
};
const ORDER = Object.keys(KINDS);

// ------------------------------------------------------------ matching
export const fold = (s) => String(s || "").normalize("NFKD").replace(/[\u0300-\u036f]/g, "").toLowerCase();
const wordsOf = (q) => fold(q).split(/\s+/).filter(Boolean);
/** 0 the name starts with what was typed, 1 each word starts a word of the name, 2 all are in the name, 3 the rest. */
export function rankOf(label, words) {
  const head = fold(label);
  if (head.startsWith(words.join(" "))) return 0;
  const starts = " " + head.replace(/[^\p{L}\p{N}]+/gu, " ");
  if (words.every((w) => starts.includes(" " + w))) return 1;
  return words.every((w) => head.includes(w)) ? 2 : 3;
}

/** *label* with the letters that matched marked. */
export function Marked({ label, words }) {
  const text = String(label || "");
  let flat = ""; const from = [];
  [...text].reduce((at, ch) => { for (const c of fold(ch)) { flat += c; from.push([at, at + ch.length]); } return at + ch.length; }, 0);
  const on = new Array(text.length).fill(false);
  for (const w of words) {
    for (let i = flat.indexOf(w); i >= 0; i = flat.indexOf(w, i + w.length)) {
      on.fill(true, from[i][0], from[i + w.length - 1][1]);
    }
  }
  const out = [];
  for (let i = 0; i < text.length;) {
    let j = i; while (j < text.length && on[j] === on[i]) j++;
    out.push(on[i] ? html`<mark>${text.slice(i, j)}</mark>` : text.slice(i, j));
    i = j;
  }
  return out;
}

// ------------------------------------------------------------ what the page knows
const plain = (s) => String(s || "").replace(/[\u00a0\s]+/g, " ").trim();
/** Menu rows as actions, a row's menus in front of it ("Settings › Appearance"). */
function actionsOf(items, path) {
  const out = [];
  for (const it of items || []) {
    if (it.sep || it.header || !it.label) continue;
    const label = plain(it.label);
    if (it.submenu) { if (label !== "Recent projects" || it.submenu[0].onClick) out.push(...actionsOf(it.submenu, [...path, label])); }
    else if (it.onClick) out.push({ kind: "action", key: [...path, label].join("/"), label, path, disabled: !!it.disabled, run: it.onClick });
  }
  return out;
}

const SEL = { svcmenu: (k) => ".sm-key-" + k, titleopts: (k) => ".goto-opt-" + k, pagemenu: (k) => ".goto-row-" + k };

function pageItems(shell, rows, menus) {
  const working = shell.view === "mfr", tabs = working ? (shell.tabs || []).filter((x) => x.visible) : [];
  const items = [
    ...tabs.map((x) => ({ kind: "tab", key: x.ns, label: x.label, tab: x.ns, path: [], run: () => openPlace(x.ns, "") })),
    ...(working ? placesNow(tabs, state) : []).map((p) => ({ kind: "setting", key: p.tab + "/" + p.sel + (p.sub || ""), label: p.label,
      tab: p.tab, path: [], more: p.words, run: () => goTo(p) })),
    ...(working ? rows : []).map((r) => ({ kind: "setting", key: r.tab + "/" + r.key, label: r.label, tab: r.tab, path: [],
      more: r.more, run: () => goTo({ tab: r.tab, sel: SEL[r.tab](r.key) }) })),
    ...menus.flatMap((m) => actionsOf(m.items, m.path)),
  ];
  const name = Object.fromEntries(tabs.map((x) => [x.ns, x.label]));
  for (const it of items) {
    if (it.kind === "setting") it.path = [name[it.tab] || ""];
    it.shown = t(it.label);
    it.beside = it.path.map((p) => t(p)).join(" › ");
    it.hay = fold([it.label, it.shown, it.beside, it.path.join(" "), it.more].join("\n"));
    it.hay += "\n" + it.hay.replace(/colo(?=r)/g, "colou");        // the British spelling finds it too
  }
  return items;
}

/** The groups to draw: the page's own matches with Python's *found*, the kind with the best match first. */
function grouped(items, found, words, tabName) {
  const by = {};
  const put = (kind, hits, total) => {
    const g = by[kind] || (by[kind] = { kind, hits: [], total: 0 });
    g.hits.push(...hits); g.total += total;
  };
  const here = items.filter((it) => words.every((w) => it.hay.includes(w)));
  for (const it of here) put(it.kind, [it], 1);
  for (const g of found) put(g.kind, g.hits.map((h) => ({ ...h, own: true, shown: h.label, beside: h.kind === "setting" ? tabName(h.tab) : h.detail })), g.total);
  const out = Object.values(by);
  for (const g of out) {
    for (const h of g.hits) h.rank = Math.min(rankOf(h.shown, words), h.own ? 9 : rankOf(h.label, words));
    g.hits.sort((a, b) => a.rank - b.rank || a.shown.length - b.shown.length || (a.shown < b.shown ? -1 : a.shown > b.shown ? 1 : 0));
    g.hits = g.hits.slice(0, PER_KIND);
  }
  return out.sort((a, b) => a.hits[0].rank - b.hits[0].rank || ORDER.indexOf(a.kind) - ORDER.indexOf(b.kind));
}

/** PAD-2632: the parts of the help that answer *q*, in the order the search gave them; always the last group. */
const helpGroup = (rows, q, words = wordsOf(q).filter((w) => w.length > 2)) => ({ kind: "help", total: rows.length, hits: rows.map((r) => ({ kind: "help", key: r.key, tab: r.tab,
  words, label: r.title, shown: r.title, beside: r.place, run: () => openDialog("tips", { hit: r, find: q }) })) });

// ------------------------------------------------------------ the box
const idOf = (h) => h.kind + "\n" + (h.tab || "") + "\n" + h.key;

export function FindBox({ shell, menus, onClose }) {
  const s = useNs("find"), canAsk = useAgentAsk();
  const [q, setQ] = useState("");
  const [rows, setRows] = useState(null);                  // the settings Python lists; null until the box is ready
  const [ans, setAns] = useState({ q: "", groups: [] });
  const [sel, setSel] = useState("");
  const input = useRef(null), list = useRef(null), asked = useRef(0), enter = useRef(false), back = useRef(document.activeElement);
  const working = shell.view === "mfr";
  const items = useMemo(() => pageItems(shell, rows || [], menus), [rows, shell.tabs, shell.view, shell.lang, s.built]);

  useEffect(() => {
    let on = true;
    (working ? call("find.open") : Promise.resolve([])).then((r) => on && setRows(Array.isArray(r) ? r : []));
    return () => { on = false; };
  }, []);
  useLayoutEffect(() => {
    input.current.focus();
    return () => { asked.current++; const el = back.current; if (el && el.isConnected && el.focus) el.focus({ preventScroll: true }); };
  }, []);

  const go = async (h) => {
    if (!h || h.disabled) return;
    back.current = null;                                   // the place gone to takes the keyboard, not the old one
    onClose();
    if (!h.own) {
      if (working && h.kind !== "action" && h.kind !== "help") await call("find.leave");
      h.run();
    } else if (await call("find.go", h.kind, h.key)) window.dispatchEvent(new Event("pad-reveal"));
  };

  // ask again for what was typed, once the box is ready, and as each part of the project comes in
  useEffect(() => {
    const words = wordsOf(q), mine = ++asked.current;
    if (!words.length) { enter.current = false; setAns({ q, groups: [] }); return; }
    if (rows === null) return;
    const helped = q.trim().length > 2 ? call("shellx.help_search", q, 5) : null;      // it goes last, so it may come later
    (working ? call("find.search", q) : Promise.resolve([])).then((found) => {
      if (mine !== asked.current) return;                  // a newer question is out
      const groups = grouped(items, found || [], words, (ns) => t(((shell.tabs || []).find((x) => x.ns === ns) || {}).label || ""));
      setAns({ q, groups, words, more: !!helped });
      const hit = enter.current && first(groups);          // nothing yet: Enter waits for the rest of the project
      if (hit) { enter.current = false; go(hit); return; }
      if (helped) helped.then((tips) => {
        if (mine !== asked.current) return;
        const all = tips && tips.length ? [...groups, helpGroup(tips, q)] : groups;
        setAns({ q, groups: all, words });
        const h = enter.current && !(state.find || {}).building && first(all);
        if (h) { enter.current = false; go(h); }
      });
    });
  }, [q, rows, items, s.built]);

  const flat = ans.groups.flatMap((g) => g.hits);
  const first = (groups) => groups.flatMap((g) => g.hits).find((h) => !h.disabled);
  const cur = flat.find((h) => idOf(h) === sel) || first(ans.groups) || flat[0];
  useLayoutEffect(() => {
    const el = list.current && list.current.querySelector(".find-row.on");
    if (!el) return;
    if (cur === flat[0]) list.current.scrollTop = 0;       // with its heading
    else el.scrollIntoView({ block: "nearest" });
  }, [cur && idOf(cur), ans]);

  const onKey = (e) => {
    if (e.isComposing) return;
    const step = { ArrowDown: 1, ArrowUp: -1, PageDown: 8, PageUp: -8 }[e.key];
    if (e.key === "Escape" || ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k")) onClose();
    else if (e.key === "Tab") { /* the box has one place to type: Tab stays in it */ }
    else if (step && flat.length) {
      const i = flat.indexOf(cur), n = flat.length;
      const to = Math.abs(step) === 1 ? (i + step + n) % n : Math.max(0, Math.min(n - 1, i + step));
      setSel(idOf(flat[to]));
    } else if (e.key === "Enter") {
      if (ans.q === q && rows !== null && cur) go(cur); else enter.current = true;
    } else return;
    e.preventDefault(); e.stopPropagation();
  };

  const asking = q.trim() && ans.q !== q;
  return html`<div class="scrim find-scrim" onMouseDown=${(e) => { if (e.target === e.currentTarget) onClose(); }}>
    <div class="modal find" role="dialog" aria-modal="true" aria-label="Find anything" onKeyDown=${onKey}>
      <div class="find-top"><${Icon} name="search" cls="lg" />
        <input ref=${input} class="find-in" type="text" value=${q} spellcheck=${false} autocomplete="off" maxlength="200"
          placeholder="Find a sound, video, picture, line of text, setting, action or help" aria-label="Find anything" role="combobox"
          aria-expanded=${flat.length ? "true" : "false"} aria-controls="find-list" aria-activedescendant=${cur ? "find-" + flat.indexOf(cur) : undefined}
          onInput=${(e) => { enter.current = false; setSel(""); setQ(e.target.value); }} />
        ${s.building ? html`<span class="find-reading" role="status"><${Spinner} /><span>Still reading the project…</span></span>` : null}
        <kbd class="kbd notr">Esc</kbd></div>
      ${ans.groups.length ? html`<div id="find-list" class="find-list" role="listbox" aria-label="Matches" ref=${list}>
        ${ans.groups.map((g) => html`<div key=${g.kind} role="group" class="find-group">
          <div class="find-kind eyebrow"><span>${KINDS[g.kind][0]}</span>${g.total > g.hits.length
            ? html`<span class="find-of notr">${g.hits.length} / ${g.total.toLocaleString()}</span>` : null}</div>
          ${g.hits.map((h) => html`<div key=${idOf(h)} id=${"find-" + flat.indexOf(h)} role="option" data-kind=${h.kind} data-key=${h.key}
            class=${cx("find-row", h === cur && "on", h.disabled && "off")} aria-selected=${h === cur ? "true" : "false"} aria-disabled=${h.disabled ? "true" : undefined}
            onMouseMove=${(e) => (e.movementX || e.movementY) && h !== cur && setSel(idOf(h))} onMouseDown=${(e) => e.preventDefault()} onClick=${() => go(h)}>
            <${Icon} name=${KINDS[g.kind][1]} />
            <span class="find-name notr"><${Marked} label=${h.shown} words=${h.words || ans.words} /></span>
            <span class="find-more notr"><${Marked} label=${h.beside} words=${h.words || ans.words} /></span>
          </div>`)}</div>`)}
      </div>` : q.trim() && !asking && !ans.more ? html`<div class="find-none">${s.building ? "Nothing found yet." : "Nothing matches that."}
        ${canAsk && !s.building ? html`<${Button} size="sm" icon="robot" onClick=${() => { back.current = null; onClose(); askAgent(q.trim()); }}>Ask your agent<//>` : null}</div>` : null}
    </div>
  </div>`;
}

/** Ctrl+K (Cmd+K on a Mac) anywhere: opens the box. A window that is up keeps its keys, and so does the video mode editor. */
export function useFindKey(open) {
  useEffect(() => {
    const onKey = (e) => {
      if (!(e.ctrlKey || e.metaKey) || e.altKey || e.shiftKey || e.key.toLowerCase() !== "k") return;
      if (document.querySelector(".vme")) return;          // its own list of tools
      e.preventDefault();                                  // else a browser takes it for its address bar
      if (!document.querySelector(".scrim") && !menuOpen()) open();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);
}

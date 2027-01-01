// Practice menu map (Simon, 2026-12-13): "leverage the service menu work we did where we have the flow chart and all of
// it's functionality and instead of the service menu screen a mockup of the game screen - note that we would need to
// cater for different machines with this - spike 2". Simon (2026-12-17: "create this lot from scratch and replace the
// Stern system"): the WHOLE start menu of plugins/stern/practice_menu.py drawn as a map hanging from one Start menu box -
// folders, entries (the game's own STANDARD, COMPETITION and challenges, co-op and team games, practice, entries not set
// up yet) and the two folders PAD fills (Flipper Techniques' lengths and the game's modes) - edited by dragging,
// renaming and adding, with Undo / Redo; below it the start menu as the machine shows it, stepped with
// the flipper, Action and Start buttons as the runtime steps it (pad_mode_runtime.c challenge_frame_edge). The screen's
// words come from the server (practice_menu.screen): PAD's picture of a Spike 2 start menu until PAD reads a machine's.
// Simon (2026-12-13): the menu's style - Step through (one entry at a time on the game's own screen) or List (an open
// folder drawn as a scrolling list with a BACK row; both flipper buttons held 1 second go back a level) - and the List's
// settings; Start always starts a game ("Start always starts a normal game").
import { html, useState, useEffect, useRef, Button, Card, Icon, Seg, Modal, call, cx } from "../core/ui.js";
import { PAGE_COLOURS, FolderIcon, MapName, jumpTo, nameWidth, useFit } from "./svcmenu.js";
import { goTo } from "../core/goto.js";
import { changedPaths, markChanged } from "../core/undomark.js";
import { StartMenuTips, closeTips } from "./startmenu_tips.js";
import { useStill, STILL_WORDS } from "../core/playline.js";

// Simon (2026-12-17: "add a small shortcut to each layout item applicable to get to the service menu tab and flash the
// border on the item"): the service menu setting an operator switches a box with - [key, its name] - and the button
// Simon (2026-12-18: "no reason why they shouldn't have the same shortcuts as their parent"; "What if more stuff is
// added later?"): which rows those are comes from the server (menu_settings.START_MENU, screen "svc_rows" by tag), so a
// new row needs no change here. A folder links to every row its contents do, a box PAD fills to its folder's.
const PRACTICE_KINDS = { hold: 1, flipper: 1, modes: 1, mode: 1, time: 1 };
function tagsOf(n, m, depth = 0) {
  if (!n) return [];
  if (n === "root") return ["menu"];
  if (PRACTICE_KINDS[n.kind]) return ["practice"];
  if (n.kind === "timed") return ["timed"];              // PAD-2778: TIMED GAME
  if (n.kind === "coop") {
    const g = String(n.game || "");
    return [g === "own" ? "standard" : g === "comp" ? "competition" : g.startsWith("chal") ? "challenge" : "coop"];
  }
  if (depth > 8) return [];
  return [...new Set(kidsOf(n, m).flatMap((k) => tagsOf(k, m, depth + 1)))];
}
const linksOf = (n, m) => {
  const rows = ((m && m.screen) || {}).svc_rows || {}, seen = {}, out = [];
  for (const t of tagsOf(n, m)) for (const [k, name] of rows[t] || []) if (!seen[k]) { seen[k] = 1; out.push([k, name]); }
  return out;
};
// Simon (2026-12-19: "With unused items in the dock make it so that if they are clicked it will shortcut to the place
// that makes them work"): a Not used item's click shows the service menu settings that switch it on, as its SvcLink
// - co-op's games to the Co-op & Teams page while co-op is off, Flipper Techniques to its page, else the service menu
// settings that change it
const placeOf = (n, m) => {
  const scr = (m && m.screen) || {}, tags = tagsOf(n, m);
  const has = (k) => (function walk(x, d) { return x && (x.kind === k || (d < 8 && (x.items || []).some((y) => walk(y, d + 1)))); })(n, 0);
  if (tags.includes("coop") && !scr.coop_on) return { go: { tab: "playopts", sub: "coop", sel: ".goto-coop-play", ms: 3000 }, words: "Co-op & Teams in Play options (co-op is off)" };
  if (needsIn(n, m) === "battle") return { go: { tab: "playopts", sub: "battle", sel: ".goto-battle", ms: 3000 }, words: "Split Flipper Battle in Play options (it is off)" };
  if (needsIn(n, m) === "tourney" || isTourney(n, scr)) return { go: { tab: "playopts", sub: "battle", sel: ".goto-battle-tourney", ms: 3000 }, words: "the tournament, in Play options > Split Flipper Battle" };
  if (has("timed") && !scr.timed_on) return { go: { tab: "playopts", sub: "", sel: ".goto-timed_game", ms: 3000 }, words: "Timed game in Play options (it is off)" };
  if (has("flipper") || (has("time") && !m.flipper)) return { go: { tab: "playopts", sub: "flipper", sel: ".goto-flipper", ms: 3000 }, words: "Flipper Techniques in Play options" };
  if (scr.topper_game && n.game === scr.topper_game) return { go: { tab: "defaults", sel: ".dflt-card-topper", ms: 3000 }, words: "the topper, on the Defaults tab" };
  const links = tags.every((t) => ["standard", "competition", "challenge"].includes(t)) ? [] : linksOf(n, m);   // the game's own: always on
  return links.length ? { go: { tab: "svcmenu", sel: links.map((l) => ".sm-key-" + l[0]).join(", "), ms: 5000 },
    words: links.map((l) => l[1]).join(", ") + " on the Service menu tab" } : null;
};
const showPlace = (n, m) => { const p = placeOf(n, m); if (p) goTo(p.go); };
const placeTip = (n, m) => { const p = placeOf(n, m); return p ? `\nClick to go to what switches it on: ${p.words}.` : ""; };
function SvcLink({ links }) {
  if (!links || !links.length) return null;
  const names = links.map((l) => l[1]);
  return html`<button type="button" class="mm-goto" title=${`Service menu settings that change this:\n${names.join("\n")}\nClick to show them on the Service menu tab.`}
    onClick=${(e) => { e.stopPropagation(); goTo({ tab: "svcmenu", sel: links.map((l) => ".sm-key-" + l[0]).join(", "), ms: 5000 }); }}
    onMouseDown=${(e) => e.stopPropagation()}><${Icon} name="external" /></button>`;
}

// Simon (2026-12-20: "no folder is "special" ... Any "final outcome" must be movable to just about any location"): the
// game's modes and Flipper Techniques' lengths are entries of their own (kind "mode" / "time"), placed anywhere; no
// folder is filled by PAD any more (practice_menu.expand turns an old layout's into ordinary folders)
const FILLED = {};
const OPENS = { folder: true };   // Action opens these
const KIND_TIP = {
  folder: "A folder. Action opens it on the machine.",
  hold: "An entry. Pick what it plays on its box. Until then, Start on it begins a normal game.",
  mode: "One of the game's own modes. Start on it plays a practice game of it. Put it in any folder, rename it, or give it a timer.",
  time: "A Flipper Techniques length. Start on it plays flipper practice for that long. Put it in any folder and rename it.",
  coop: "An entry that plays a game. Start on it plays the game and style picked on its box.",
  timed: "A timed game. Start on it plays a game where every player gets the same minutes. Put it in any folder and rename it.",
  // Simon (2026-12-18: "make sure that any future play types that would need a start menu item - get one")
  pmode: "One of your modes from the Modes tab. Start on it plays that mode. Click its name to rename it on the start menu.",
};

const nameOf = (t, max) => String(t || "").replace(/[/|]/g, " ").split(/\s+/).filter(Boolean).join(" ").toUpperCase().slice(0, max);
const copy = (t) => JSON.parse(JSON.stringify(t || []));
// the path (numbers: a place in the top list, then in each folder's items) of the box a changedPaths() path is in
export function nodePath(tree, path) {
  const out = [];
  let list = tree;
  for (let i = 0; i < path.length && list && list[path[i]]; i += 2) {
    out.push(path[i]);
    if (path[i + 1] !== "items") break;
    list = list[path[i]].items;
  }
  return out;
}

// the entries PAD puts in a filled folder (what the machine lists in it)
// Simon (2026-12-14): each with the owner's name for it (a game mode's) and its help line, kept on the folder by the
// entry's own name (practice_menu.clean)
const kidsMade = new WeakMap();
function filledKids(node, m) {
  if (!FILLED[node.kind]) return null;
  const was = kidsMade.get(node);
  if (was && was.modes === m.modes && was.minutes === m.minutes && was.flipper === m.flipper) return was.kids;
  const kids = madeKids(node, m);
  kidsMade.set(node, { modes: m.modes, minutes: m.minutes, flipper: m.flipper, kids });
  return kids;
}
// Simon (2026-12-14: "the user yes needs to be able to edit these timers"): a length as the machine names it
const minutesWords = (n) => `${n} MINUTE${n === 1 ? "" : "S"}`;
function madeKids(node, m) {
  const dress = (orig, kind) => ({ name: (node.names || {})[orig] || orig, orig, kind, help: (node.helps || {})[orig] || "", of: node,
    phrases: (node.entry_phrases || {})[orig] || [], phrase_secs: (node.entry_phrase_secs || {})[orig] || [],
    times: kind === "mode" ? ((node.times || {})[orig] || []) : [] });
  const off = new Set(node.off || []);                 // Simon (2026-12-14): the ones moved to Not used are off the card
  const ft = (node.times || []).length ? node.times.map(minutesWords) : (m.minutes || []);   // the owner's lengths, else PAD's
  if (node.kind === "flipper") return m.flipper ? ft.filter((n) => !off.has(n)).map((n) => dress(n, "time")) : [];
  if (node.kind === "modes") return (m.modes || []).filter((n) => !off.has(n)).map((n) => dress(n, "mode"));
  return null;
}
// a box's name line as the machine cycles it: [words, seconds] each (null: its name alone, held still)
function cycleOf(x) {
  if (!x || !(x.phrases || []).length) return null;
  return [x.name, ...x.phrases].map((p, j) => [p, (x.phrase_secs || [])[j] || 2]);
}
// Simon (2026-12-18: "make sure we have unity"): every box on the map and in Not used has the icon the machine's List
// gives its row (pad_mode_runtime.c flist_show): a folder, an entry that plays, an entry not set up yet (a ring), BACK
function boxIcon(n) {
  if (OPENS[n.kind]) return html`<${FolderIcon} />`;
  if (n.kind === "back") return html`<${Icon} name="undo" />`;
  if (n.kind === "hold" && !(n.times || []).length) return html`<svg class="i" viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="6" /></svg>`;
  return html`<${Icon} name="play" />`;
}

// the machine lists only what has something to start or show in it
// Simon (2026-12-22: "we must be consistent with behaviour"): what a box needs that is not switched on ("" when it has
// it all) - it may stand on the map ready, but the card leaves it out until then, as on the Service menu tab
const NEEDS = {
  practice: "Practice Mode is off (Service menu tab)",
  flipper: "Flipper Techniques is off (Play options > Flipper Techniques)",
  coop: "Co-op is off (Play options > Co-op & Teams)",
  timed: "Timed game is off (Play options)",
  battle: "Split Flipper Battle is off (Play options > Split Flipper Battle)",
  tourney: "The Split Flipper Battle has no tournament (Play options > Split Flipper Battle)",
};
// Simon (2026-12-22): the Split Flipper Battle's own boxes among the challenges - the battle, and its tournament
const isBattle = (n, scr) => n.kind === "pmode" && !!(scr && scr.battle) && (n.orig || n.name) === scr.battle.name;
const isTourney = (n, scr) => n.kind === "pmode" && !!(scr && scr.battle) && (n.orig || n.name) === scr.battle.tourney;
// Simon (2026-12-23: "have a dock that is made of sub panels with the settings grouped inside them. A setting dragged back
// to anywhere on the dock automatically chooses the correct sub panel"): [key, title, the folder its title makes on the
// map], and the one a box belongs in
const DOCKS = [["own", "The game's own"], ["coop", "Co-op play", "CO-OP PLAY"], ["teams", "Team play", "TEAM PLAY"],
  ["battle", "Split Flipper", "SPLIT FLIPPER"], ["time", "Flipper Techniques", "FLIPPER TECHNIQUES"], ["mode", "Game modes", "GAME MODES"],
  ["pmode", "Your modes", "YOUR MODES"], ["timed", "Timed game"], ["hold", "Your entries"], ["folder", "Your folders"]];
const dockOf = (n, scr) => {
  if (n.kind === "coop") { const g = String(n.game || "coop"); return g === "coop" || g === "standard" ? "coop" : g === "own" || g === "comp" || g.startsWith("chal") ? "own" : "teams"; }
  if (n.kind === "pmode") return isBattle(n, scr) || isTourney(n, scr) ? "battle" : "pmode";
  return DOCKS.some(([k]) => k === n.kind) ? n.kind : "hold";
};
// "All settings even when off must be available": in Not used every entry stands on its own, none inside a folder; a folder
// of the owner's stays, empty (practice_menu._loose)
const loose = (list) => list.flatMap((n) => (n.kind !== "folder" ? [n]
  : [...((n.phrases || []).length || n.help || n.words || n.alt || !DOCKS.some((d) => d[2] === n.name) || n.name === "YOUR MODES" ? [{ ...n, items: [] }] : []),
    ...loose(n.items || [])]));
// what an entry plays, to tell a second one of the same from the only one
const playsKey = (n) => [n.kind, n.orig || "", n.game || "", n.coop_style || "", n.minutes || ""].join("|");
// the game a box plays, as + Entry's drop-down names it
const playsWord = (n, scr) => ((((scr && scr.coop_games) || []).find(([k]) => k === (n.game || "coop")) || [])[1] || "").replace(/ \(.*\)$/, "");
const boxTip = (n, scr) => (isTourney(n, scr) ? "The Split Flipper Battle's tournament. Start on it plays the tournament."
  : isBattle(n, scr) ? "The Split Flipper Battle. Start on it plays the battle." : n.kind === "coop" && playsWord(n, scr) ? `Start on it plays: ${playsWord(n, scr)}.` : KIND_TIP[n.kind]);
function needsOf(node, m) {
  const scr = m.screen || {};
  if (node.len || node.of) return "";                   // a length of a timed entry: its entry's
  if (node.kind === "time") return !m.flipper ? "flipper" : m.practice ? "" : "practice";
  if (node.kind === "mode" || node.kind === "hold") return m.practice ? "" : "practice";
  if (node.kind === "timed") return scr.timed_on ? "" : "timed";
  if (node.kind === "coop") return scr.coop_on || GAME_OWN(node.game || "coop") ? "" : "coop";
  if (isBattle(node, scr) || isTourney(node, scr)) return !scr.battle.on ? "battle" : isTourney(node, scr) && !scr.battle.tournament ? "tourney" : "";
  return "";
}
function needsIn(node, m) {                             // a folder's: what all it holds waits for
  if (!(node.items || []).length) return needsOf(node, m);
  for (const n of node.items) { const w = needsIn(n, m); if (w) return w; }
  return "";
}
const notOnTip = (node, m) => { const w = needsIn(node, m); return w ? `${NEEDS[w]}, so the card leaves it out. It is ready here for when you switch it on.` : ""; };
function listed(node, m) {
  if (["hold", "coop", "pmode", "mode", "time", "timed"].includes(node.kind)) return !needsOf(node, m);
  const kids = filledKids(node, m);
  if (kids) return kids.length > 0;
  return (node.items || []).some((n) => listed(n, m));
}
// Simon (2026-12-24: "the rule is the user can build everything it just won't work in game if it isn't enabled"): the
// preview steps through all of the map, what is switched off too (it says so); only an empty folder has nothing to show
const previewed = (n) => (!n.kind ? true : n.kind === "folder" ? (n.items || []).some(previewed) : true);
// an entry with several lengths opens, on the machine, as a folder of them (pad_mode_runtime.c tim_lengths)
// Simon (2026-12-20: "we must always have the option to add a timer if possible"): every entry that plays something
const TIMED = { hold: true, mode: true, coop: true, pmode: true };
const timedFolder = (n) => !!n && TIMED[n.kind] && (n.times || []).length > 1;
const opensAt = (n) => !!n && (OPENS[n.kind] || timedFolder(n));
function kidsOf(node, m) {
  if (timedFolder(node)) return node.times.map((t) => ({ name: minutesWords(t), kind: "time", len: true }));
  const k = filledKids(node, m);
  return k || (node.items || []);
}

function find(tree, target, parent = null) {
  for (let i = 0; i < tree.length; i++) {
    if (tree[i] === target) return { list: tree, i, parent };
    if (tree[i].items) { const f = find(tree[i].items, target, tree[i]); if (f) return f; }
  }
  return null;
}
const within = (node, target) => node === target || (node.items || []).some((n) => within(n, target));
function atPath(tree, path) {
  let list = tree, node = null;
  for (const i of path) { node = list[i]; if (!node) return null; list = node.items || []; }
  return node;
}
function pathOf(tree, target, base = []) {
  for (let i = 0; i < tree.length; i++) {
    if (tree[i] === target) return [...base, i];
    if (tree[i].items) { const p = pathOf(tree[i].items, target, [...base, i]); if (p) return p; }
  }
  return null;
}
const fullName = (tree, path) => path.map((_, j) => atPath(tree, path.slice(0, j + 1)).name).join("/");

// ------------------------------------------------------------------ the start menu as the machine shows it
// nav: { folders: [the open folders, outermost first], i: the picked row }. Simon (2026-12-14): every level goes round
// at either end, holding both flipper buttons goes back a level (at the top: the start menu closes), Step through with
// BACK and the List also end every level with BACK
// the words the preview sends PAD to draw the game's own screen with (start_screen.py), and the edit in place
// Simon (2026-12-14): "The preview doesn't really look like it does on the table" and "We can't edit names etc.. like we
// can in the service menu" - the screen is the game's own start menu drawn by PAD (its fonts, its city behind, the
// countdown in its corners), and the entry's name and help line are changed by clicking them on it
const PLAY_SECONDS = 2;                                // PAD-2350: Play's seconds between two presses
function useShot(words) {
  const [url, setUrl] = useState(null);
  const key = JSON.stringify(words);
  const [drawn, setDrawn] = useState("");              // the words the picture shows
  useEffect(() => {
    let live = true;
    call("attractmenu.screen_picture", words).then((u) => { if (live && u !== undefined) { setUrl(u || null); setDrawn(key); } }, () => {});
    return () => { live = false; };
  }, [key]);
  return [url, drawn === key];
}

function EditBox({ text, max, rows = 1, onSave, onClose, cls }) {
  const [v, setV] = useState(text || "");
  const dropped = useRef(false);        // Escape: taking the box away blurs it, which would keep what was typed
  const done = () => { if (dropped.current) return; onClose(); if ((v || "") !== (text || "")) onSave(v); };
  const props = {
    class: cx("sm-input pm-edit-in", cls), value: v, maxLength: max, rows,
    ref: (el) => { if (el && !el.dataset.f) { el.dataset.f = "1"; setTimeout(() => { el.focus(); el.select(); }, 0); } },
    onInput: (e) => setV(e.target.value), onBlur: done,
    onKeyDown: (e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); e.target.blur(); } if (e.key === "Escape") { dropped.current = true; onClose(); } e.stopPropagation(); },
    onClick: (e) => e.stopPropagation(),
  };
  return html`<span class="pm-edit-wrap">${rows > 1 ? html`<textarea ...${props}></textarea>` : html`<input type="text" ...${props} />`}
    <span class="sm-count">${(v || "").length}/${max}</span></span>`;
}

// Simon (2026-12-24: "the user selects coop and presses start. The game should just start with the DEFAULT which has been
// set in the service menu"): what an entry plays, as a folder's `start` names it (practice_menu.play_key) ...
const versionOf = (n) => (!n.coop_style || n.coop_style === "ask" ? "default" : n.coop_style);   // (practice_menu.style_of)
const playKey = (n) => ((n.times || []).length ? "" : n.kind === "coop" ? `coop:${n.game || "coop"}:${versionOf(n)}`
  : n.kind === "timed" ? "timed:game" : n.kind === "time" ? `time:${n.minutes || 0}` : n.kind === "mode" || n.kind === "pmode" ? `${n.kind}:${n.orig || n.name}` : "");
// ... every entry inside folder f, its folders' entries too ...
const leavesOf = (f) => (f.items || []).flatMap((n) => (n.kind === "folder" ? leavesOf(n) : [n]));
// ... the entry Start plays on the closed folder f, null a normal game (pad_mode_runtime.c frame_folder_plays) ...
const defaultOf = (f, m) => {
  const all = leavesOf(f), first = all[0];
  if (!first || first.kind !== "coop") return null;
  const same = all.filter((n) => n.kind === "coop" && (n.game || "coop") === (first.game || "coop"));
  const want = GAME_OWN(first.game || "coop") ? "normal" : (m.screen || {}).default_version || "normal";
  const fits = (n) => versionOf(n) === "default" || versionOf(n) === want;
  return same.find((n) => fits(n) && !(n.times || []).length) || same.find(fits) || first;
};
const folderPlays = (f, m) => (f.start === "normal" ? null
  : (f.start && leavesOf(f).find((n) => playKey(n) === f.start)) || defaultOf(f, m));
// ... and its only entry when that is a co-op or team game: nothing to open (frame_folder_lone)
const loneOf = (f, m) => {
  const all = f && f.kind === "folder" ? leavesOf(f) : [];
  return all.length === 1 && all[0].kind === "coop" && !(all[0].times || []).length ? all[0] : null;
};

function StartScreen({ m, tree: ownTree, nav: ownNav, setNav, onShow, edits }) {
  const scr = m.screen || {};
  // Simon (2026-12-23: "remove what's there for a few seconds to show the user what the setting does then switch back"):
  // a line of the user help text shown on a screen made for it (demoOf); nothing on it can be clicked
  const [demo, setDemo] = useState(null);              // { k, when, n }
  const [cameBy, setCameBy] = useState(false);         // a Show me button was used: the way back to it
  const wrap = useRef(null);
  useEffect(() => {
    showOnPreview = (k, when) => {
      closeTips();                                      // (a welcome tip would lie over it)
      setDemo({ k, when, n: Date.now() });
      setCameBy(true);
      if (wrap.current) wrap.current.scrollIntoView({ behavior: "smooth", block: "center" });
    };
    return () => { showOnPreview = null; };
  }, []);
  const made = demo ? demoOf(demo.k, ownTree, m) : null;
  const tree = made ? made.tree : ownTree, nav = made ? made.nav : ownNav;
  const opts = made ? { ...(m.options || {}), top_style: made.style, remind: true } : m.options || { style: "step" };
  // Simon (2026-12-17: "create this lot from scratch and replace the Stern system"): PAD draws the whole start menu -
  // its top level is a level like any folder (its own style, else the menu's), and BACK there closes the menu
  const [said, setSaid] = useState("");
  const [editing, setEditing] = useState(null);      // "name" | "help"
  const backRow = { name: scr.back || "BACK", kind: "back" };
  // Simon (2026-12-14): a folder's own style, else the menu's (pad_mode_runtime.c fstyle_here)
  const styleAt = (folders) => (folders.length ? folders[folders.length - 1].style : opts.top_style) || opts.style;
  const levelOf = (folders) => {
    const kids = folders.length
      ? kidsOf(folders[folders.length - 1], m).filter(previewed)
      : made ? tree : tree.filter(previewed);
    return styleAt(folders) !== "step" ? [...kids, backRow] : kids;   // Step through with BACK and the List: BACK last
  };
  const inList = styleAt(nav.folders) === "list";
  const list = levelOf(nav.folders);
  const i = Math.min(nav.i, Math.max(0, list.length - 1));
  const cur = list[i];
  const folder = nav.folders.length ? nav.folders[nav.folders.length - 1] : null;
  const curKey = `${nav.folders.map((f) => f.name).join("/")}|${i}|${cur ? cur.kind + ":" + cur.name : ""}`;   // the step, by name
  useEffect(() => { setEditing(null); }, [curKey]);
  const up = () => {                                    // one level up, the folder just left picked
    const outer = nav.folders.slice(0, -1);
    return setNav({ folders: outer, i: Math.max(0, levelOf(outer).indexOf(nav.folders[nav.folders.length - 1])) });
  };
  const back = () => {                                  // BACK: up a level; at the top, the start menu closes
    if (nav.folders.length) return up();
    setSaid("The start menu closes and the game goes back to attract.");
    return null;
  };
  const step = (d) => {                                 // every level goes round
    setSaid("");
    setPick(null);
    if (!list.length) return null;
    return setNav({ folders: nav.folders, i: (i + d + list.length) % list.length });
  };
  const lone = cur ? loneOf(cur, m) : null;
  const opens = !!cur && opensAt(cur) && !lone;
  // Simon (2026-12-24): the entry Action chose in this folder, back on the start menu; moving on forgets it
  const [pick, setPick] = useState(null);              // { f, n }
  const picked = !made && pick && cur && opens && !nav.folders.length && pick.f === cur.name ? pick.n : null;
  const picks = opts.action !== "start";               // Action chooses; only Start starts a game
  const plays = !cur ? null : picked || lone || (opens ? (cur.kind === "folder" ? folderPlays(cur, m) : null) : cur);
  // Simon (2026-12-24, with Nathan Hestley): Action on an entry inside a folder chooses it, and Start begins it
  // (modeselect.cfg action_entry pick), unless the Buttons box has it start the game as Start does
  const actEntry = !!cur && !opens && cur.kind !== "back" && cur.kind !== "hold";
  const actPlays = actEntry && (!picks || nav.folders.length > 0);
  const action = () => {
    setSaid("");
    if (cur && cur.kind === "back") return back();
    if (opens) {
      const to = [...nav.folders, cur];
      const at = picked ? levelOf(to).findIndex((n) => n === picked || (n.kind === "folder" && leavesOf(n).includes(picked))) : 0;
      setPick(null);
      setNav({ folders: to, i: Math.max(0, at) });
    } else if (actPlays && picks) {
      const f = nav.folders[0];
      setNav({ folders: [], i: Math.max(0, levelOf([]).indexOf(f)) });
      setPick({ f: f.name, n: lone || cur });
    } else if (actPlays) start();
    return null;
  };
  const bothHeld = () => { setSaid(""); back(); };
  const start = () => {
    if (!cur) return;
    const p = plays || cur;
    const byRow = !picked && opens && !cur.start && p.kind === "coop" && !GAME_OWN(p.game || "coop");
    setSaid(p.kind === "time" ? `Starts flipper practice for ${p.name.toLowerCase()}.`
      : p.kind === "mode" ? `Starts a practice game of ${p.name}.`
      : p.kind === "pmode" ? `Starts ${p.name}.`
      : p.kind === "timed" ? "Starts a timed game: every player gets the same minutes."
      : p.kind === "coop" ? `Starts ${((scr.coop_games || []).find(([k]) => k === p.game) || [0, "a co-op game"])[1]}${
        p.game === "comp" ? "" : versionOf(p) !== "default" ? `, ${versionOf(p)}` : ", the default version"}.${
        byRow ? " The version follows Default Style in the service menu." : ""}`
      : "Starts a normal game. Start always starts a game.");
  };
  // PAD-2350: Play works the right flipper by itself, the countdown running as on the machine (a press starts it over)
  const calm = useStill();
  const [playing, setPlaying] = useState(false);
  const [beat, setBeat] = useState(0);                 // the presses so far
  const [gone, setGone] = useState(0);                 // seconds since the last press
  const press = useRef(null);
  press.current = () => step(1);
  const full = Number(m.countdown) || 10;
  useEffect(() => {
    setGone(0);
    if (!playing) return undefined;
    let k = 0;
    const t = setInterval(() => {
      if (document.hidden) { setPlaying(false); return; }
      k += 1;
      if (k < PLAY_SECONDS) { setGone(k); return; }
      press.current();
      setBeat((b) => b + 1);
    }, 1000);
    return () => clearInterval(t);
  }, [playing, beat]);
  const stops = (e) => { if (playing && !(e.target.closest && e.target.closest(".pm-play"))) setPlaying(false); };
  useEffect(() => { if (!made && onShow && !playing && cur && cur.kind !== "back") onShow(cur, folder); }, [curKey, playing]);
  const key = (e) => {
    if (made) return;
    if (e.target.closest && e.target.closest("input, textarea")) return;
    const k = { ArrowLeft: () => step(-1), ArrowRight: () => step(1), ArrowUp: action, Enter: start, ArrowDown: bothHeld }[e.key];
    if (k) { e.preventDefault(); k(); }
  };
  // Simon (2026-12-14: "this is all editable in the service menu preview"): every line of the screen. The game's own
  // lines are the Text tab's rows (attractmenu.set_game_text); PAD's words are the menu's options (`words`)
  const GAME_HINT = "USE FLIPPERS TO CHANGE / START TO SELECT";
  const canName = edits && edits.canName(cur), canHelp = edits && edits.canHelp(cur);
  const lim = m.limits || {};
  const gt = (line) => (m.game_text || {})[line];
  const said_ = (line) => (gt(line) ? gt(line).now : line);
  const hints = scr.hints || {};
  const title = said_(scr.title || "");
  const room = scr.hint_room || 42;
  // Simon (2026-12-17: one rule): a menu PAD draws whole - the large line is the item's name, the small line its help
  // (cut at a whole word, as the runtime's hint line - pad_mode_runtime.c frame_small_line)
  const top = !cur ? "" : cur.kind === "back" ? scr.back || "BACK" : cur.name;
  const second = "";                                  // (2026-12-18: help is the name line's turns now)
  const hintKind = !cur ? "" : opens ? "open" : cur.kind === "hold" && !(cur.times || []).length ? "hold" : cur.kind === "back" ? "back" : "game";
  // Simon (2026-12-15): the open folder's own helper text, else its parents', else the menu's (wordAt)
  const wf = nav.folders.filter((f) => f && OPENS[f.kind]);
  const wordHere = (k) => wordAt(k, wf, m);
  const playOwn = hintKind === "game" && wordHere("hint_play")[1] !== "game";
  const chooses = hintKind === "game" && picks && nav.folders.length > 0 && !playOwn;
  const hint = !cur ? "" : picked ? wordHere("hint_picked")[0] || "START TO PLAY / ACTION TO CHANGE"
    : chooses ? "USE FLIPPERS TO CHANGE / ACTION TO SELECT" : hintKind === "game" ? (playOwn ? wordHere("hint_play")[0] : said_(GAME_HINT))
    : wordHere("hint_" + hintKind)[0] || hints[hintKind] || "";
  // Simon (2026-12-15: "The preview window will also need to reflect the cycling"; "The gap of "nothing" between
  // phrases ... say 0.5 secs. The only timer we need is one for each phrase"): the name line shows the name and each
  // phrase for its own time, blank for the gap between, from the name each time the step changes (pad_mode_runtime.c
  // phrase_now)
  // Simon (2026-12-18): on a Step screen the name stays still; its help is a smaller line of its own (helpLine)
  const phr = [];
  const secs = phr.map((_p, k) => ((cur && cur.phrase_secs) || [])[k] || scr.swap_default || 2);
  const gapMs = scr.phrase_gap_ms || 500;
  const [pi, setPi] = useState(0);                     // even = phrase pi/2 on, odd = the gap after it
  useEffect(() => {
    setPi(0);
    if (phr.length < 2) return undefined;
    let k = 0, t;
    const next = () => { t = setTimeout(() => { k += 1; setPi(k); next(); }, k % 2 ? gapMs : secs[(k / 2) % phr.length] * 1000); };
    next();
    return () => clearTimeout(t);
  }, [curKey, phr.join("|"), secs.join(","), gapMs]);
  const count = String(playing ? Math.max(0, full - gone) : full);
  const cycled = phr.length > 1 ? (pi % 2 ? " " : phr[(pi / 2) % phr.length]) : null;
  const topShown = cycled !== null ? cycled : top;
  // Simon (2026-12-18: "We should see the sub menu appear below the main folder"): inside a folder the large line keeps
  // the open folder's name and the item steps on the small line under it (pad_mode_runtime.c frame_open_word)
  const openF = nav.folders.length ? nav.folders[nav.folders.length - 1] : null;
  const inside = !!openF && !inList;
  const bigLine = inside ? openF.name : topShown;
  // Simon (2026-12-18: "What I should see is that with it's first option below it"): a folder shows its first option
  // under its name (pad_mode_runtime.c frame_first_in)
  const firstOf = (f) => { const k = kidsOf(f, m).filter(previewed); return k.length ? k[0].name : ""; };
  // Simon (2026-12-23): a folder with its text swapping - closed, this line takes turns with PRESS ACTION; open, the
  // button hint takes turns with how to go back (pad_mode_runtime.c falt_open_now, frame_remind_now)
  const swaps = (f) => !!f && f.kind === "folder" && !!f.alt && styleAt([f]) !== "list" && opts.remind !== false;
  const altSmall = !inList && opens && !picked && swaps(cur) ? wordHere("alt_open")[0] || "PRESS ACTION" : "";
  // Simon (2026-12-24: "being able to choose"): how to go back shows only in a folder with SWAP TEXT on
  const altHint = inside && swaps(openF) ? GO_BACK_WORDS[opts.hold || "both"] || "" : "";
  const [turnNow, setTurn] = useState(false);
  const turn = made ? true : turnNow;
  useEffect(() => {
    setTurn(false);
    if (!altSmall && !altHint) return undefined;
    const t = setInterval(() => setTurn((v) => !v), 3000);
    return () => clearInterval(t);
  }, [curKey, altSmall, altHint]);
  const ownSmall = inside ? topShown : opens || lone ? (plays ? plays.name : firstOf(cur)) : second;
  const smallLine = turn && altSmall ? altSmall : ownSmall;
  const hintShown = turn && altHint ? altHint : hint;
  // Simon (2026-12-18: "we should not show the sub folders help text until we are within that folder. Outside it should
  // show the parent folders help text"): a folder not yet opened shows the open folder's help (pad_mode_runtime.c
  // frame_open_help); an entry, or a folder at the top, its own
  const helpOf = !cur || inList || cur.kind === "back" ? null : opens && inside ? openF : cur;
  const helpLine = helpOf ? (helpOf.phrases || []).join("\n") : "";
  const [moving, setMoving] = useState(false);          // Simon (2026-12-18): the preview's lines moved by dragging
  const [moveRev, setMoveRev] = useState(0);             // (the picture drawn again after a move)
  const [grid, setGrid] = useState(true);                // Simon (2026-12-19): Grid and Align switched on the move button
  const [align, setAlign] = useState(true);
  const mv = useMoveParts(() => setMoveRev((r) => r + 1));
  useEffect(() => { if (calm || demo || moving) setPlaying(false); }, [calm, demo, moving]);
  useEffect(() => { if (moving) mv.load(); }, [moving]);   // (read again when the lines are about to be moved)
  const lopt = m.options || {};                          // Simon (2026-12-19): the List's look - as dark behind,
  const scrCols = (m.screen || {}).colors || {};
  const vars0 = Object.keys(scrCols).map((k) => `--c-${k}:${scrCols[k]}`).join(";");
  const barW = 1360 * ((m.screen || {}).width || 75) / 100 - 120 * (((m.screen || {}).text || 100) / 100);   // as flist_w - 120 t
  const barAt = ((lopt.pos || {}).bar) || [0, 0];
  const trackPct = lopt.track == null ? 100 : lopt.track;   // (2026-12-19: the bar's background, how solid)
  const mvBoxes = moveBoxes(mv.parts, { inList, helpOn: !!helpLine, width: scr.width || 75, barOn: lopt.holdbar !== false && (lopt.bar_menu !== false || lopt.bar_attract !== false), barW });
  const dimPct = lopt.dim == null ? 60 : lopt.dim, seePct = lopt.see == null ? 100 : lopt.see;   // as solid, a timer
  const [shot, shotReady] = useShot(inList ? { dim: true, dim_pct: dimPct, count, title, rev: moveRev } : { entry: bigLine, sub: smallLine, hint: hintShown, count, title, help: helpLine, rev: moveRev });
  useEffect(() => {                                     // the other phrases' pictures made ahead, so the swap is quick
    if (phr.length < 2 || inList) return;
    for (const p of phr) call("attractmenu.screen_picture", inside ? { entry: bigLine, sub: p, hint, count, title }
      : { entry: p, sub: second, hint, count, title }).then(() => {}, () => {});
  }, [phr.join("|"), second, hint, count, title, inList, inside, bigLine]);
  useEffect(() => {                                     // PAD-2350: the next second's picture made ahead while it plays
    if (!playing) return;
    const c = String(Math.max(0, full - gone - 1));
    call("attractmenu.screen_picture", inList ? { dim: true, dim_pct: dimPct, count: c, title, rev: moveRev }
      : { entry: bigLine, sub: smallLine, hint: hintShown, count: c, title, help: helpLine, rev: moveRev }).then(() => {}, () => {});
  }, [playing, curKey, gone]);
  useEffect(() => {                                     // the owner's own screen again, a few seconds after the picture is up
    if (!demo) return undefined;
    const t = setTimeout(() => setDemo(null), shotReady ? DEMO_MS : DEMO_WAIT_MS);
    return () => clearTimeout(t);
  }, [demo, shotReady]);
  const wordMost = Object.fromEntries((scr.word_list || []).map(([k, _w, n]) => [k, n]));
  const setWord = (k, v) => edits.setOpts({ words: { ...(edits.optsNow().words || {}), [k]: v } });
  const setGame = (line, v) => call("attractmenu.set_game_text", line, v);
  const gameZone = (line, shown) => (gt(line)
    ? { text: shown, max: gt(line).most, save: (v) => setGame(line, v),
        tip: "The game's own words. A change here shows everywhere the game uses them, and on the Text tab." }
    : { locked: "PAD can't find these words in this project's text." });
  const wordZone = (k, shown, what) => ({ text: shown, max: wordMost[k] || 40, save: (v) => setWord(k, v),
    tip: `${what}. Leave it empty for PAD's own words.` });
  // a hint line: the open folder's own words (its sub-folders take them too), at the top the menu's
  const fHere = wf.length ? wf[wf.length - 1] : null;
  const folderZone = (k, shown, what) => ({ text: wordHere(k)[1] === "game" ? "" : shown, max: wordMost[k] || 42,
    save: (v) => edits.words(fHere, k, v),
    tip: `${what}${fHere ? ", in this folder and the folders inside it" : ""}. Leave it empty to use ${fHere ? "the words of the folder it is in" : "PAD's own words"}.` });
  const nameZone = () => (canName ? { text: cur.name, max: cur.kind === "mode" || cur.kind === "time" || cur.kind === "pmode" ? 39 : lim.name || 32, save: (v) => edits.rename(cur, folder, v), tip: "Its name." }
    : { locked: cur && cur.kind === "time" ? "PAD names the practice lengths itself." : "" });
  const zones = !shot || inList ? [] : [
    { id: "title", part: "Title", top: 17, h: 13, ...gameZone(scr.title || "", title) },
    ...(inside ? [
      { id: "big", part: "Name line", top: 36, h: 13, locked: "The open folder's name. Rename it on its box." },
      { id: "sub", part: "Line under the name", top: 49.5, h: 11.5, ...(!cur ? {} : cur.kind === "back" ? wordZone("back", top, "The BACK step's name") : nameZone()) },
    ] : [
      { id: "big", part: "Name line", top: 36, h: 13, ...(!cur ? {} : cur.kind === "back" ? wordZone("back", top, "The BACK step's name") : nameZone()) },
      { id: "sub", part: "Line under the name", top: 49.5, h: 11.5, locked: "" },
    ]),
    { id: "hint", part: "Button hint", top: 65, h: 13, ...(!cur ? {} : hintKind === "game" && !playOwn ? gameZone(GAME_HINT, hint)
      : folderZone(hintKind === "game" ? "hint_play" : "hint_" + hintKind, hint, hintKind === "game" ? "The hint on an entry that plays"
        : hintKind === "open" ? "The hint on a folder" : hintKind === "hold" ? "The hint on an entry not set up yet" : "The hint on the BACK step")) },
    { id: "cl", part: "Countdown, left", top: 78, h: 9, left: 2, w: 12, locked: "The game counts this down. Set its length in the Timing box on this tab." },
    { id: "cr", part: "Countdown, right", top: 78, h: 9, left: 86, w: 12, locked: "The game counts this down. Set its length in the Timing box on this tab." },
    { id: "prices", part: "Prices", top: 89, h: 11, left: 2, w: 40, locked: "The game's prices, from the machine's own settings." },
    { id: "credits", part: "Credits", top: 89, h: 11, left: 58, w: 40, locked: "The game's credits, from the machine's own settings." },
  ];
  const [zoneEdit, setZoneEdit] = useState(null);
  useEffect(() => { setZoneEdit(null); }, [curKey, inList]);
  // Simon (2026-12-19): a line moved on the preview takes its click box with it - each box drawn where that line now is
  // (start_screen.parts: the line's place with its move), a little bigger than the words; PAD's guess when unread
  const zoneAt = (z) => {
    const b = mvBoxes.find((x) => x.name === z.part);
    if (!b) return { top: z.top + "%", height: z.h + "%", left: (z.left != null ? z.left : 6) + "%", width: (z.w != null ? z.w : 88) + "%" };
    const x0 = b.rect[0] + b.off[0] - 14, x1 = b.rect[2] + b.off[0] + 14, y0 = b.rect[1] + b.off[1] - 6, y1 = b.rect[3] + b.off[1] + 6;
    const L = Math.max(0, x0), T = Math.max(0, y0);
    return { left: (100 * L / STAGE_W) + "%", top: (100 * T / STAGE_H) + "%",
      width: (100 * (Math.min(STAGE_W, x1) - L) / STAGE_W) + "%", height: (100 * (Math.min(STAGE_H, y1) - T) / STAGE_H) + "%" };
  };
  const zoneEls = zones.filter((z) => z.text !== undefined || z.locked !== undefined).map((z) => {
    const style = zoneAt(z);
    if (z.locked !== undefined) return html`<div key=${z.id} class="pm-zone sm-locked" style=${style} title=${z.locked || ""}></div>`;
    if (zoneEdit === z.id) return html`<div key=${z.id} class="pm-zone pm-zone-on" style=${style}>
      <${EditBox} text=${z.text} max=${z.max} onClose=${() => setZoneEdit(null)} onSave=${z.save} /></div>`;
    return html`<div key=${z.id} class="pm-zone sm-editable" style=${style} title=${`${z.tip}\nClick to change it (up to ${z.max} characters).`}
      onClick=${() => setZoneEdit(z.id)}><span class="sm-pencil">✎</span></div>`;
  });
  const nameEdit = () => html`<${EditBox} text=${cur.name} max=${cur.kind === "mode" || cur.kind === "time" || cur.kind === "pmode" ? 39 : lim.name || 32}
    onClose=${() => setEditing(null)} onSave=${(v) => edits.rename(cur, folder, v)} />`;
  const tipName = canName ? "Click to rename it" : cur && cur.kind === "time" ? "PAD names the practice lengths itself" : "";
  const lineEls = (x) => ((x && x.phrases) || []).map((p, k) => html`<span key=${k} class="pm-l-line">${p}</span>`);
  // the List as runtime draws it (pad_mode_runtime.c flist_show), over the game's dimmed screen
  let listView = null;
  if (inList) {
    const rows = Math.min(list.length, scr.rows || 10);
    let first = i - Math.floor(rows / 2);
    if (first > list.length - rows) first = list.length - rows;
    if (first < 0) first = 0;
    const heads = nav.folders.map((f) => f.name);   // (at the top: START MENU)
    const help = scr.help || {};
    const kindOf = (n) => (n.kind === "back" ? "back" : opensAt(n) ? "folder" : n.kind === "hold" && !(n.times || []).length ? "hold" : "entry");
    // the help line the machine shows: Action chooses an entry inside a folder, and a folder it chose for says so
    const helpWord = picked ? "hint_picked" : "help_" + kindOf(cur), helpSaid = wordHere(helpWord);
    const helpNow = picked ? helpSaid[0] || "START TO PLAY / ACTION TO CHANGE"
      : helpSaid[1] === "pad" && kindOf(cur) === "entry" && picks && nav.folders.length ? help.choose : helpSaid[0] || "";
    const entries = list.length - 1;
    // Simon (2026-12-18: "Leave the place holder in place in the preview for the back button since it appears there in
    // game anyway"): the box is there for the whole list, BACK's row too, so the panel keeps its height
    // (the machine draws the box on every list too, empty where a row has none)
    const scrolls = list.length > rows;
    const icon = (kd) => (kd === "folder" ? html`<${Icon} name="folder" />` : kd === "entry" ? html`<${Icon} name="play" />`
      : kd === "back" ? html`<${Icon} name="undo" />` : html`<span class="pm-l-ring"></span>`);
    const countOf = (n) => (opensAt(n) ? kidsOf(n, m).filter(previewed).length : 0);
    const cols = scr.colors || {};
    const vars = Object.keys(cols).map((k) => `--c-${k}:${cols[k]}`).join(";");
    const lp = ((m.options || {}).pos || {}).list || [0, 0];   // (Simon, 2026-12-18: where the owner moved the panel)
    listView = html`<div class=${cx("pm-list", shot && "pm-list-real")} style=${`${vars};--dim:${dimPct / 100}`}><div class="pm-panel" style=${`width:${scr.width || 75}cqw;--t:${(scr.text || 100) / 100};--see:${seePct}%;transform:translate(${lp[0] * 100 / 1360}cqw,${lp[1] * 56.25 / 768}cqw)`}>
      <div class="pm-l-head"><span class="pm-l-path" title="The open folders. The first screen reads START MENU.">${heads.length ? heads.join(" / ") : "START MENU"}</span>
        ${/* Simon (2026-12-18: "a help border to the right of the title and fit the text in there"): the open folder's
           help lines, drawn even when empty for now */""}
        <span class="pm-l-fhelp" title="The open folder's help lines. Change them with the folder's Help text on the map.">${
          lineEls(nav.folders.length ? nav.folders[nav.folders.length - 1] : null)}</span>
        <span class="pm-l-count">${i < entries ? `${i + 1} OF ${entries}` : ""}</span>
        ${lopt.timer === false ? null : html`<span class="pm-l-timer" title="The start menu's countdown. Switch it off in List look.">${count}</span>`}</div>
      <div class="pm-l-arrow">${scrolls && first > 0 ? html`<${Icon} name="up" />` : null}</div>
      <div class="pm-l-body">
        <div class="pm-l-rows">${list.slice(first, first + rows).map((n, k) => {
          const kd = kindOf(n);
          const c = kd === "folder" ? countOf(n) : 0;
          const on = first + k === i;
          return html`<div key=${k} class=${cx("pm-l-row", "pm-l-" + kd, on && "on")}
              onClick=${() => { setSaid(""); setNav({ folders: nav.folders, i: first + k }); }}>
            <span class="pm-l-ic">${icon(kd)}</span>
            ${on && n.kind === "back" ? (editing === "name" ? html`<${EditBox} text=${n.name} max=${wordMost.back || 16}
                onClose=${() => setEditing(null)} onSave=${(v) => setWord("back", v)} />`
              : html`<span class="pm-l-name sm-editable" title="The name of the row that goes back. Click to change it."
                  onClick=${(e) => { e.stopPropagation(); setEditing("name"); }}>${n.name}<span class="sm-pencil">✎</span></span>`)
            : on && editing === "name" ? nameEdit()
              : html`<span class=${cx("pm-l-name", on && canName && "sm-editable")} title=${on ? tipName : ""}
                  onClick=${(e) => { if (on && canName) { e.stopPropagation(); setEditing("name"); } }}>${n.name}${on && canName ? html`<span class="sm-pencil">✎</span>` : null}</span>`}
            ${c ? html`<span class="pm-l-n">${c}</span>` : null}</div>`;
        })}</div>
        ${scrolls ? html`<div class="pm-l-bar"><div style=${`height:${(100 * rows) / list.length}%;margin-top:${(100 * first) / list.length}%`}></div></div>` : null}
      </div>
      <div class="pm-l-arrow">${scrolls && first + rows < list.length ? html`<${Icon} name="down" />` : null}</div>
      ${/* Simon (2026-12-18): the picked row's help lines, one under the other (change them with its Help text box) */""}
      <div class="pm-l-text" title="The picked row's help lines. Change them with the row's Help text on the map.">${
        lineEls(cur)}</div>
      ${zoneEdit === "lhelp" ? html`<div class="pm-l-help">${html`<${EditBox} text=${helpNow} max=${wordMost[helpWord] || 60}
          onClose=${() => setZoneEdit(null)} onSave=${(v) => edits.words(fHere, helpWord, v)} />`}</div>`
        : html`<div key=${"lh" + (demo ? demo.n : "")} class=${cx("pm-l-help sm-editable", demo && shotReady && "goto-flash pm-demo-line")} title=${`The help for this kind of row${fHere ? ", in this folder and the folders inside it" : ""}. Click to change it. Leave it empty to use ${fHere ? "the words of the folder it is in" : "PAD's own words"}.`}
            onClick=${() => setZoneEdit("lhelp")}>${helpNow}<span class="sm-pencil">✎</span></div>`}
      ${lopt.holdbar === false || lopt.bar_menu === false ? null : html`<div class="pm-l-holdbar" style=${`--track:${trackPct}%`} title="The bar that fills while the player holds to go back (shown part filled here). It goes full in its gone back color once it has gone back. Switch it off in Buttons."><i></i></div>`}
    </div></div>`;
  }
  const demoAt = demo && !inList && shotReady ? zoneAt(demo.k === "alt_open" ? { part: "Line under the name", top: 49.5, h: 11.5 } : { part: "Button hint", top: 65, h: 13 }) : null;
  return html`<div class=${cx("pm-screen-wrap", demo && "pm-demo")} ref=${wrap}
      onPointerDownCapture=${stops} onKeyDownCapture=${stops}>
    <div class=${cx("pm-screen", shot && "pm-real")} tabindex="0" onKeyDown=${key} title="Click here to use the keyboard. Left and Right: the flipper buttons. Up: Action. Enter: Start. Down: hold the flippers.">
      ${shot ? html`<img class="pm-s-shot" src=${shot} alt="" draggable=${false} />` : null}
      ${demoAt ? html`<div key=${"demo" + demo.n} class="pm-zone goto-flash pm-demo-line" style=${demoAt}></div>` : null}
      ${demo ? null : moving ? html`<${MoveLayer} mv=${mv} boxes=${mvBoxes} grid=${grid} align=${align} />` : zoneEls}
      <div class="pm-s-title">${shot ? "" : scr.title}</div>
      ${shot || inList ? html`<div class="pm-s-group"></div>` : editing === "name" ? html`<div class="pm-s-group pm-s-editing">${nameEdit()}</div>`
        : html`<div class=${cx("pm-s-group", canName && "sm-editable")} title=${tipName}
            onClick=${() => { if (canName && !inside) setEditing("name"); }}>${bigLine}${canName && !inside ? html`<span class="sm-pencil">✎</span>` : null}</div>`}
      <div class="pm-s-entry">${shot || inList ? "" : smallLine}</div>
      <div class="pm-s-help">${shot || inList ? "" : helpLine.split("\n").join("  |  ")}</div>
      ${/* Simon (2026-12-19: "make it visible and moveable in the preview window"): the hold's bar, part filled */""}
      ${inList || lopt.holdbar === false || lopt.bar_menu === false ? null : html`<div class="pm-s-holdbar" style=${`${vars0};--track:${trackPct}%;left:${(680 + barAt[0] - barW / 2) * 100 / 1360}%;top:${(516 + barAt[1]) * 100 / 768}%;width:${barW * 100 / 1360}%`}
        title="The bar that fills while the player holds to go back (shown part filled here). It goes full in its gone back color once it has gone back. Move it with ENABLE MOVEABLE ASSETS."><i></i></div>`}
      <div class="pm-s-hint">${inList || shot ? "" : hintShown}</div>
      ${listView}
    </div>
    <div class="pm-pad">
      <${Button} size="sm" cls="pm-padbtn" icon="left" onClick=${() => step(-1)} title=${inList ? "Left flipper: the row above." : "Left flipper: the one before."}>Left flipper<//>
      <${Button} size="sm" cls="pm-padbtn" onClick=${action} disabled=${!opens && !actPlays && !(cur && cur.kind === "back")}
        title=${cur && cur.kind === "back" ? "Action: goes back a level." : opens ? "Action: opens it."
          : actPlays ? (picks ? "Action: chooses it. Start then starts it." : "Action: plays it, as Start does.") : cur && cur.kind === "hold" ? "This entry is not set up yet."
          : "Only Start starts a game. Change it with Action button, in the Buttons box."}>Action<//>
      ${opts.hold !== "none" ? html`<${Button} size="sm" cls="pm-padbtn" onClick=${bothHeld} disabled=${!cur}
      title=${nav.folders.length ? `Held for ${(opts.hold_ms || 1000) / 1000} s: back up a level.`
        : `Held for ${(opts.hold_ms || 1000) / 1000} s: the start menu closes.`}>${
        { both: "Hold both flippers", left: "Hold left flipper", right: "Hold right flipper", action: "Hold Action" }[opts.hold || "both"]}<//>` : null}
      <${Button} size="sm" cls="pm-padbtn" onClick=${start} title="Start: plays what is shown. On a folder, a back row or an entry not set up yet, it starts a normal game.">Start<//>
      <${Button} size="sm" cls="pm-padbtn" iconRight="right" onClick=${() => step(1)} title=${inList ? "Right flipper: the row below." : "Right flipper: the next one."}>Right flipper<//>
    </div>
    <div class="pm-pad pm-pad-mid">
      <${Button} size="sm" cls="pm-padbtn pm-play" icon=${playing ? "stop" : "play"} disabled=${calm || !!demo || moving || list.length < 2}
        onClick=${() => { setSaid(""); setPlaying(!playing); }}
        title=${calm ? STILL_WORDS : "Presses the right flipper every 2 seconds, with the countdown running, until you stop it."}>${playing ? "Stop" : "Play"}<//>
      <div class=${cx("pm-movebtn", moving && "on")} role="button" tabindex="0"
        title=${moving ? "Stops moving the lines. They stay where you put them." : "Drag the lines on the screen above to move them. The machine shows them where you put them."}
        onClick=${() => setMoving((v) => !v)} onKeyDown=${(e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); setMoving((v) => !v); } }}>
        <span class="pm-movebtn-word">${moving ? "DISABLE MOVEABLE ASSETS" : "ENABLE MOVEABLE ASSETS"}</span>
        <span class="pm-movebtn-sw">
          <button type="button" class=${cx("pm-mini", grid && "on")} disabled=${!moving}
            title=${moving ? "Lines jump to a grid while you drag them." : "Enable moveable assets first."}
            onClick=${(e) => { e.stopPropagation(); setGrid(!grid); }}>GRID ${grid ? "ON" : "OFF"}</button>
          <button type="button" class=${cx("pm-mini", align && "on")} disabled=${!moving}
            title=${moving ? "Lines line up with the other lines' edges and middles, and the screen's middle, while you drag them." : "Enable moveable assets first."}
            onClick=${(e) => { e.stopPropagation(); setAlign(!align); }}>ALIGN ${align ? "ON" : "OFF"}</button>
        </span>
      </div>
    </div>
    <div class="pm-movebar-row"><${MoveBar} mv=${mv} on=${moving} boxes=${mvBoxes} /><div class="pm-said" title=${said || undefined}>${demo ? "This is an example. Your own screen comes back in a moment." : said || (cur ? notOnTip(cur, m) : "") || " "}</div>
      ${cameBy ? html`<${Button} size="sm" cls="sm-jump-btn" onClick=${() => { setCameBy(false); setDemo(null); jumpToHints(); }}
        title="Back up to the user help text.">↑ Back to the help text<//>` : null}</div>
    <p class="hint">${shot ? "The game's own start menu, drawn by PAD from this project. Click any line to change it. A change to the game's own words shows on the Text tab too."
      : "PAD's drawing of a Spike 2 start menu. The machine shows its own background behind these words."}</p>
  </div>`;
}

const jumpToHints = () => { const e = document.querySelector(".pm-hints"); if (e) e.scrollIntoView({ behavior: "smooth", block: "center" }); };

// PR #101 review: the map's undo step, so a setting changed in the boxes over it is a step of its own (else undoing an
// earlier move took the setting back too). The same setting again within a second (a slider's drag) is one step
let mapRemember = null;
const lastSet = { k: "", at: 0 };
function rememberSetting(k) {
  const now = Date.now();
  if (mapRemember && !(lastSet.k === k && now - lastSet.at < 1000)) mapRemember();
  lastSet.k = k;
  lastSet.at = now;
}

// the menu's style, the List's setting, and (Simon, 2026-12-14) the controls and the List's colours
export function StyleBar({ m }) {
  const opts = m.options || { style: "step", hold: "both", hold_ms: 1000, action: "play", colors: {} };
  const set = (k, v) => { rememberSetting(k); return call("attractmenu.set_practice_options", { [k]: v }); };
  // the List's settings matter once any box on the map is a List
  const anyList = opts.top_style === "list" || (function has(list) { return (list || []).some((n) => n.style === "list" || has(n.items)); })(m.tree);
  const off = !anyList;
  const why = "Only for a folder shown as a List. Pick List on a folder's box on the map first.";
  const holdWords = { both: "Both flippers", left: "Left flipper", right: "Right flipper", action: "Action", none: "No hold" };
  const holdTips = {
    both: "Hold both flipper buttons to go back a level.",
    left: "Hold the left flipper button to go back a level. Its first step is undone.",
    right: "Hold the right flipper button to go back a level. Its first step is undone.",
    action: "Hold the Action button to go back a level. A quick press still opens a folder or takes BACK. Only Start plays an entry.",
    none: m.hold_none_why || "No hold: only the BACK step or row goes back.",
  };
  const cols = opts.colors || {};
  const setColour = (k, v) => set("colors", { ...cols, [k]: v });
  const defs = Object.fromEntries((m.colors || []).map(([k, d]) => [k, d]));
  const ownOf = (all) => Object.fromEntries(Object.entries(all).filter(([k, v]) => v !== defs[k]));   // as options keep them
  const same = (a, b) => Object.keys(defs).every((k) => (a[k] || defs[k]) === (b[k] || defs[k]));
  // the scheme last picked or kept while its colors still match, else the first that matches (one of the user's own
  // can have the same colors as one of PAD's: picking it keeps it picked, so it can be removed)
  const [pickedScheme, setPickedScheme] = useState("");
  const pickedOk = (m.schemes || []).find((x) => x[0] === pickedScheme && same(cols, x[2]));
  const schemeNow = pickedOk ? pickedScheme : ((m.schemes || []).find((x) => same(cols, x[2])) || [""])[0];
  const offTip = (t) => (off ? why : t);
  const rowsRange = m.rows_range || [3, 11];
  // Simon (2026-12-18: "tidy up the way this area looks - similar grid format to scenes and other areas"): three
  // panels side by side, as the Scenes side panel's (tree-panel), each with equal-width labelled boxes
  return html`<div class="pm-style pm-grid3">
    ${/* Simon (2026-12-17: "Menu style is close to meaningless so remove those options"): each folder's style, and the
       start menu's own, is picked on its box on the map */""}
    <div class="tree-panel pm-gp">
      <p class="eyebrow">Buttons</p>
      <div class="pm-gbox pm-gbox-off" title="The game always uses the Start button, so it can't be changed.">
        <span class="pm-gk">Start button</span>
        <span class="small">Starts the game shown. On a folder, it starts what you pick in the folder's <b>Start</b> list.</span></div>
      <div class="pm-gbox"><span class="pm-gk">Action button</span>
        <${Seg} value=${opts.action} onChange=${(v) => set("action", v)} options=${[
          { value: "pick", label: "Only chooses", title: "Action opens folders and chooses the entry shown.\nStart then starts the game." },
          { value: "start", label: "Also starts games", disabled: opts.hold === "action",
            title: opts.hold === "action" ? "Action is held to go back, so only Start can start a game." : "Action opens folders.\nOn a game, it starts the game, as Start does." },
        ]} /></div>
      <div class="pm-gbox"><span class="pm-gk">Go back by holding</span>
        <${Seg} value=${opts.hold} onChange=${(v) => set("hold", v)}
          options=${(m.holds || ["both", "left", "right", "action", "none"]).map((h) => ({ value: h, label: holdWords[h],
            disabled: h === "none" && !!m.hold_none_why, title: holdTips[h] }))} /></div>
      <div class="pm-gbox"><span class="pm-gk">Hold for</span>
        <select class="pm-sel" value=${String(opts.hold_ms)} disabled=${opts.hold === "none"}
          title="How long the flipper button or buttons are held to go back."
          onChange=${(e) => set("hold_ms", Number(e.currentTarget.value))}>
          ${(m.hold_ms || [500, 1000, 1500, 2000, 2500, 3000]).map((ms) => html`<option value=${String(ms)}>${ms / 1000} s</option>`)}
        </select>${m.attract_hold && m.attract_hold.game ? html`<span class="pm-partly"
          title="On this game, this hold time works inside the start menu but not in attract.">⚠ Partly</span>` : ""}</div>
      <${HoldNotMapped} ah=${m.attract_hold} ms=${opts.hold_ms} />
      ${/* Simon (2026-12-19: "We don't tell people in the mid sized text that they can back out with both flippers") */""}
      <label class="pm-gbox pm-gtick" title=${"Lets folders swap their text, 3 seconds each.\nOnly folders with ⇄ SWAP TEXT switched on use it.\nOff: no folder swaps its text."}>
        <input type="checkbox" checked=${opts.remind !== false}
          onChange=${(e) => set("remind", e.currentTarget.checked)} />
        <span>Swap text in folders</span></label>
      ${/* Simon (2026-12-19: "Make the progress bar work by default but allow user to turn it off") */""}
      <label class="pm-gbox pm-gtick" title=${opts.hold === "none" ? "There is no hold to go back."
          : "A bar fills while the player holds to go back, then flashes green for a quarter of a second once it has gone back. Its colors are in List colors."}>
        <input type="checkbox" checked=${opts.holdbar !== false} disabled=${opts.hold === "none"}
          onChange=${(e) => set("holdbar", e.currentTarget.checked)} />
        <span>Show a bar while holding</span></label>
      ${/* Simon (2026-12-19: "disable the progress bar only in attract mode, only in start menu") */""}
      <div class="pm-gbox pm-gsub">
        <label class="pm-gtick" title=${opts.holdbar === false ? "The bar is switched off." : "The bar fills while both flippers are held in attract to open the start menu."}>
          <input type="checkbox" checked=${opts.bar_attract !== false} disabled=${opts.holdbar === false}
            onChange=${(e) => set("bar_attract", e.currentTarget.checked)} /><span>In attract</span></label>
        <label class="pm-gtick" title=${opts.holdbar === false || opts.hold === "none" ? "The bar is switched off." : "The bar fills while the player holds to go back in the start menu."}>
          <input type="checkbox" checked=${opts.bar_menu !== false} disabled=${opts.holdbar === false || opts.hold === "none"}
            onChange=${(e) => set("bar_menu", e.currentTarget.checked)} /><span>In the start menu</span></label>
      </div>
    </div>
    <div class=${cx("tree-panel pm-gp", off && "pm-gp-off")} title=${off ? why : ""}>
      <p class="eyebrow">List size</p>
      <div class="pm-gtrio">
        <div class="pm-gbox"><span class="pm-gk">Width</span>
          <select class="pm-sel" value=${String(opts.width || 75)} disabled=${off} title=${offTip("How wide the list is, in percent of the screen's width.")}
            onChange=${(e) => set("width", Number(e.currentTarget.value))}>
            ${(m.widths || [75]).map((w) => html`<option value=${String(w)}>${w}%</option>`)}
          </select></div>
        <div class="pm-gbox"><span class="pm-gk">Rows</span>
          <select class="pm-sel" value=${String(opts.rows || 10)} disabled=${off}
            title=${offTip(`How many rows show at once. A longer list scrolls. ${rowsRange[1]} rows fill the screen's height.`)}
            onChange=${(e) => set("rows", Number(e.currentTarget.value))}>
            ${Array.from({ length: (rowsRange[1] - rowsRange[0]) + 1 }, (_, k) => rowsRange[0] + k)
              .map((r) => html`<option value=${String(r)}>${r}</option>`)}
          </select></div>
        <div class="pm-gbox"><span class="pm-gk">Text</span>
          <select class="pm-sel" value=${String(opts.text || 100)} disabled=${off}
            title=${offTip("How large the list's text is. Its rows grow with it, so a larger size fits fewer rows.")}
            onChange=${(e) => set("text", Number(e.currentTarget.value))}>
            ${(m.texts || [100]).map((t) => html`<option value=${String(t)}>${t}%</option>`)}
          </select></div>
      </div>
    </div>
    ${/* Simon (2026-12-19: "it dims the background too much so we can't see the timers anymore ... Potentially we could
       allow all three with a check box and sliders"): how dark behind the List, how solid its panel, its countdown */""}
    <div class=${cx("tree-panel pm-gp", off && "pm-gp-off")} title=${off ? why : ""}>
      <p class="eyebrow">List look</p>
      <${LookSlider} label="Darken behind" value=${opts.dim == null ? 60 : opts.dim} min=${0} max=${100} off=${off}
        tip=${offTip("How dark the start menu goes behind the list. 0% leaves it as it is.")} onSet=${(v) => set("dim", v)} />
      <${LookSlider} label="Panel solid" value=${opts.see == null ? 100 : opts.see} min=${30} max=${100} off=${off}
        tip=${offTip("How solid the list's panel is. Lower lets the start menu show through it.")} onSet=${(v) => set("see", v)} />
      <label class="pm-gbox pm-gtick" title=${offTip("Shows the start menu's seconds left at the top right of the list.")}>
        <input type="checkbox" checked=${opts.timer !== false} disabled=${off} onChange=${(e) => set("timer", e.currentTarget.checked)} />
        <span>Countdown on the list</span></label>
    </div>
    ${/* Simon (2026-12-18: "we do need some method in the general UI to change the flipper text"): the button hint
       lines, here as well as on the preview; empty = PAD's own (or, on an entry, the game's) */""}
    <${HintWords} m=${m} words=${opts.words || {}} onSave=${(k, v) => set("words", { ...(opts.words || {}), [k]: v })} />
    ${/* Simon (2026-12-18: "a pallete of colours for the whole menu"): a scheme sets every colour below */""}
    <div class=${cx("tree-panel pm-gp", off && "pm-gp-off")} title=${off ? why : ""}>
      <p class="eyebrow">List colors</p>
      <div class="pm-gbox"><span class="pm-gk">Color scheme</span>
        <select class="pm-sel" disabled=${off} value=${schemeNow}
          title=${offTip("Sets all the list's colors at once. You can still change any of them below.")}
          onChange=${(e) => { const sc = (m.schemes || []).find((x) => x[0] === e.currentTarget.value); if (sc) { setPickedScheme(sc[0]); set("colors", ownOf(sc[2])); } }}>
          ${(m.schemes || []).map(([k, label]) => html`<option value=${k}>${label}</option>`)}
          ${schemeNow === "" ? html`<option value="">Colors not kept yet</option>` : null}
        </select>
        <${SchemeTools} off=${off} now=${(m.schemes || []).find((x) => x[0] === schemeNow)} onKept=${setPickedScheme} /></div>
      <div class="pm-gcols">${(m.colors || []).map(([k, d, words]) => {
        // Simon (2026-12-19: "BOTh need to be adjustable"): the hold bar shows on Step screens too, so its two colors
        // are never grayed for want of a List - only when the bar is switched off
        const isBar = k === "bar" || k === "bardone" || k === "bartrack";
        const dis = isBar ? opts.holdbar === false || opts.hold === "none" : off;
        const tip = isBar ? (dis ? "The hold bar is switched off in Buttons." : `${words}. Used on step screens and lists.`) : words;
        return html`<label key=${k} class=${cx("pm-gcol", isBar && "pm-gcol-on")} title=${tip}>
        <input type="color" disabled=${dis} value=${cols[k] || d} onChange=${(e) => setColour(k, e.currentTarget.value)} />
        <span class="small">${words}</span></label>`;
      })}
        <${Button} size="sm" disabled=${off || !Object.keys(cols).length} onClick=${() => set("colors", {})}
          title="Use PAD's own colors again.">Reset colors<//></div>
      ${/* Simon (2026-12-19: "change the hold bar progress back from nothing to any colour and transparency level") */""}
      <${LookSlider} label="Hold bar background" value=${opts.track == null ? 100 : opts.track} min=${0} max=${100}
        off=${opts.holdbar === false || opts.hold === "none"}
        tip=${opts.holdbar === false ? "The hold bar is switched off in Buttons." : "How solid the hold bar's background is. 0% shows none."}
        onSet=${(v) => set("track", v)} />
    </div>
  </div>`;
}

// a percent slider in 10s: the number beside it follows while dragging, saved when let go
// Simon (2026-12-20: "For modders using different games warn them clearly that they will be to request on Discord that
// this feature is enabled for the game. Give as much info as possible with a link"): a hold under 1 s opens the menu
// from attract only where PAD knows the game's start menu signal (practice_menu.attract_hold)
async function copyText(text) {
  try { await navigator.clipboard.writeText(text); return true; } catch (e) { /* fall through */ }
  const ta = document.createElement("textarea");
  ta.value = text; ta.style.position = "fixed"; ta.style.opacity = "0";
  document.body.appendChild(ta); ta.select();
  let ok = false;
  try { ok = document.execCommand("copy"); } catch (e) { ok = false; }
  ta.remove();
  return ok;
}

function HoldNotMapped({ ah, ms }) {
  const [copied, setCopied] = useState(false);
  if (!ah || !ah.game) return null;
  const secs = `${(ms || 500) / 1000} s`;
  const copy = async () => { if (await copyText(ah.request)) { setCopied(true); setTimeout(() => setCopied(false), 2500); } };
  return html`<div class="pm-hold-warn">
    <div class="pm-hw-t"><span class="pm-hw-ico">!</span>On ${ah.game}, ${secs} works only inside the start menu</div>
    <p>PAD does not know where this game keeps its signal that opens the start menu yet. Until it does:</p>
    <ul>
      <li><b>Inside the start menu:</b> holding to go back takes ${secs}, as you set.</li>
      <li><b>In attract:</b> the start menu opens after the game's own hold of about 1.2 seconds, not after ${secs}.</li>
    </ul>
    <p>To get it added for this game, ask on the PAD Discord. Press Copy request and paste it into your message. It
      names everything needed to find the signal in this game.</p>
    <div class="pm-hw-facts">${`Game:        ${ah.game}
Game folder: ${ah.game_dir}
Version:     ${ah.version || "unknown"}
Port file:   ${ah.port || "none"}
PAD:         v${ah.pad}`}</div>
    <div class="pm-hw-btns">
      <button type="button" class="btn sm pm-hw-copy" onClick=${copy}
        title="Puts a message on the clipboard with this game's details, ready to paste on Discord.">${copied ? "Copied" : "Copy request"}</button>
      <button type="button" class="btn sm pm-hw-discord" onClick=${() => call("shellx.open_discord")}
        title="Opens the PAD Discord server in your browser.">
        <${Icon} name="discord" /> Open the PAD Discord</button>
    </div>
    <div class="pm-hw-link">${ah.discord}</div>
  </div>`;
}

function LookSlider({ label, value, min, max, off, tip, onSet }) {
  const [v, setV] = useState(value);
  useEffect(() => { setV(value); }, [value]);
  return html`<label class="pm-gbox pm-look" title=${tip}><span class="pm-gk">${label}</span>
    <input type="range" min=${min} max=${max} step="10" value=${v} disabled=${off}
      onInput=${(e) => setV(Number(e.currentTarget.value))} onChange=${(e) => onSet(Number(e.currentTarget.value))} />
    <span class="pm-look-n">${v}%</span></label>`;
}

// ------------------------------------------------------------------ the map
// Simon (2026-12-14): "we MUST be as consistent as possible across as many areas as possible" - the map is the Service
// menu tab's (svcmenu.js MenuMap): one "Arrange the menu" card with the same tools, the start menu on the left, its
// folders in columns each wired to its parent in the folder's colour, the entries on the right, and the Folders and
// Entries panels beside it; the machine screen below. The order down the map is the order on the machine.
const MAP = { rootW: 190, sW: 210, tW: 240, tileH: 30, row: 38, groupGap: 30, pageH: 36 };
const COL_GAP = 75;
const ROOT_COLOUR = "var(--map-root, #f0f0f0)";   // (dark on the light theme: app.css)
const LOZ_H = 22;                                     // a help / alternative text lozenge under a map box
// Simon (2026-12-18: "the help text is slightly inside the lozenge"): a folder's box is drawn 40 px tall (svcmenu.css
// .mm-node), more than the map's row for it, so its help box goes under its real bottom, clear of the picked outline
const NODE_H = 40, LOZ_GAP = 4;
const OFF_COLOUR = "#7a7f88";
const FOLDER_CHROME = 386, TILE_CHROME = 170;     // a folder box: icon, count, ×, its Swap button, Start list and style chip
const HOVER_IN_MS = 350, HOVER_OUT_MS = 250;
let hoverTimer = null;
const PAD_FOLDERS = [];   // (2026-12-20: no folders PAD fills - every mode and length is an entry on the map)

// Simon (2026-12-14: "Every folder must be individually settable to have a list or a step system ... sometimes it is
// just better if you only have a couple of options to be able to navigate without going to a list"): a folder's own
// style, picked on its box; the Start menu box's chip is the top level's style
// Simon (2026-12-14): an entry's lengths - a clock chip on its box; click to type them, minutes with commas between
// Simon (2026-12-15: "expose "coop play" fully for editing"): a co-op entry's game and style, picked on its box
// Simon (2026-12-16: "Should this again be just a series of settings to add and then organise in a folder"): one kind
// of entry; what it plays is picked on its box - nothing yet, a co-op or team game, the game's own Standard or one of
// its challenges - and the style shows once it plays a game
// the game's own games (Standard, Competition, its challenges): an entry plays them with or without co-op on the card
const GAME_OWN = (k) => k === "own" || k === "comp" || /^chal\d+$/.test(k);
// Simon (2026-12-18: "Let the player add their own colour schemes with save and load options"): the colors as they are
// kept under a name of the user's (every project offers it), the user's own scheme removed, saved to a file to share,
// or loaded from one
// Simon (2026-12-23: "I'm not sure whether this panel ... really explains to the user what each item does"): each line of
// the start menu that tells the player what to press - [key, what it does (his words), where it shows (the tooltip)]
// (a blank entry's own line is left out - Simon, 2026-12-23: "I don't think we need this?" - and keeps PAD's words)
const HINT_ROWS = {
  step: [
    ["hint_open", "Tells the player how to open a menu item", "Shows on the bottom line."],
    ["hint_play", "Tells the player how to start a game mode/setting", "Shows on the bottom line."],
    ["hint_picked", "Tells the player what to do once Action has chosen an entry", "Shows on the bottom line, on the folder the entry is in."],
    ["hint_back", "Tells the player how to use the BACK step", "Shows on the bottom line, on the BACK step."],
    ["alt_open", "Provides the player with help by swapping text (only for step items!)", "Shows under the name of a folder with SWAP TEXT on. Takes turns with the first item in the folder, 3 seconds each."],
  ],
  list: [
    ["help_folder", "Tells the player how to open a folder/menu item", "Shows at the bottom of the list."],
    ["help_entry", "Tells the player how to start a game mode/setting", "Shows at the bottom of the list."],
    ["help_back", "Tells the player how to select back (alternate method)", "Shows at the bottom of the list, on the BACK row."],
  ],
};
const GO_BACK_WORDS = { both: "HOLD BOTH FLIPPERS TO GO BACK", left: "HOLD LEFT FLIPPER TO GO BACK",
  right: "HOLD RIGHT FLIPPER TO GO BACK", action: "HOLD ACTION TO GO BACK" };
// "Add shortcuts to each one and when clicked do the red flashing thing on the preview window": the preview (StartScreen)
// takes the line's key here, shows a screen that has it, then puts the owner's own screen back
let showOnPreview = null;
const DEMO_MS = 5000, DEMO_WAIT_MS = 10000;
// which of the lines this menu shows somewhere now
function hintsInUse(m) {
  const o = m.options || {}, seen = new Set();
  (function level(list, style) {
    const isList = style === "list", kids = (list || []).filter((n) => listed(n, m));
    if (kids.length && style !== "step") seen.add(isList ? "help_back" : "hint_back");
    for (const n of kids) {
      if (opensAt(n)) seen.add(isList ? "help_folder" : "hint_open");
      else if (n.kind !== "hold" || (n.times || []).length) seen.add(isList ? "help_entry" : "hint_play");
      if (n.kind !== "folder") continue;
      const own = n.style || o.style || "step";
      if (n.alt && own !== "list" && o.remind !== false) { if (!isList) seen.add("alt_open"); if (o.hold !== "none") seen.add("goback"); }
      level(n.items, own);
    }
  })(m.tree, o.top_style || o.style || "step");
  if (o.action !== "start" && (seen.has("hint_open") || seen.has("help_folder"))) seen.add("hint_picked");
  return seen;
}
// a made-up level that shows line k: the owner's own folder and entry where the menu has them
function demoOf(k, tree, m) {
  const all = [];
  (function walk(list) { for (const n of list || []) { all.push(n); walk(n.items); } })(tree);
  const f = all.find((n) => n.kind === "folder" && listed(n, m)) || { name: "A FOLDER", kind: "folder", items: [{ name: "A GAME", kind: "hold", items: [] }] };
  const folder = { ...f, style: "step", alt: k === "alt_open" || k === "goback" };
  const entry = all.find((n) => n.kind !== "folder" && n.kind !== "hold" && !opensAt(n) && listed(n, m)) || { name: "A GAME", kind: "mode", items: [] };
  const isList = k.startsWith("help_");
  return { tree: [folder, entry], style: isList ? "list" : k === "hint_back" ? "back" : "step",
    nav: { folders: k === "goback" ? [folder] : [], i: { hint_play: 1, help_entry: 1, hint_back: 2, help_back: 2 }[k] || 0 } };
}
function HintWords({ m, words, onSave }) {
  const list = ((m.screen || {}).word_list || []);
  const pad = Object.fromEntries(list.map(([k, w]) => [k, w]));
  const most = Object.fromEntries(list.map(([k, _w, n]) => [k, n]));
  const used = hintsInUse(m), hold = (m.options || {}).hold || "both";
  const gameHint = (m.game_text || {})["USE FLIPPERS TO CHANGE / START TO SELECT"];
  const row = (k, when, note, input) => html`<div key=${k + "|" + (words[k] || "")} class="pm-gbox pm-hint-row">
    <div class="pm-hint-hd"><b>${when}</b>
      ${used.has(k) ? null : html`<span class="pm-hint-off" title="Nothing on your start menu shows this line now. Its words are kept for when something does.">Not in your menu yet</span>`}
      <${Button} size="sm" cls="pm-hint-show" onClick=${() => showOnPreview && showOnPreview(k, when)}
        title="Shows this line on the preview below, flashing red. Your own screen comes back after a few seconds.">Show me<//></div>
    ${note ? html`<span class="small muted">${note}</span>` : null}
    ${input}</div>`;
  const box = ([k, when, what]) => row(k, when, null, html`<input type="text" class="sm-input" maxLength=${most[k] || 60} defaultValue=${words[k] || ""}
      aria-label=${when} placeholder=${(k.startsWith("help_") && !words[k] && ((m.screen || {}).help || {})[k.slice(5)]) || pad[k] || (gameHint ? gameHint.now : "USE FLIPPERS TO CHANGE / START TO SELECT")}
      title=${`${what} Type your own words, up to ${most[k] || 60} characters. Leave it empty to use the words shown in gray.`}
      onBlur=${(e) => { const v = e.currentTarget.value.toUpperCase().trim(); if (v !== (words[k] || "")) onSave(k, v); }}
      onKeyDown=${(e) => { if (e.key === "Enter") e.currentTarget.blur(); e.stopPropagation(); }} />`);
  return html`<div class="tree-panel pm-gp pm-hints">
    <p class="eyebrow">Start menu user help text</p>
    <div class="pm-hint-intro">
      <p>You have two choices. The traditional menu system method we call <b>STEP</b>. The other choice you have is to use a <b>LIST</b>.
        You can change a step to a list on a <b>FOLDER</b>.</p>
      <p>A folder is a menu item that opens to show more items. Game modes and settings go inside folders. The main start menu is a folder too.</p>
      <p class="muted">Type your own words below, or leave a box empty to use the words in gray.</p>
    </div>
    <div class="pm-hint-cols">
      <div class="pm-hint-col"><h3 class="pm-hint-sort">STEP</h3>
        ${HINT_ROWS.step.map(box)}
        ${hold === "none" ? null : row("goback", "Tells the player how to go back from a folder with SWAP TEXT on", "Takes turns with the button help, 3 seconds each. NOT CURRENTLY EDITABLE",
          html`<input type="text" class="sm-input pm-hint-fixed" readOnly tabIndex="-1" placeholder=${GO_BACK_WORDS[hold]}
            aria-label=${GO_BACK_WORDS[hold]} title="These words follow Go back by holding, in the Buttons box." />`)}</div>
      <div class="pm-hint-col"><h3 class="pm-hint-sort">LIST</h3>
        ${HINT_ROWS.list.map(box)}</div>
    </div>
  </div>`;
}

// Simon (2026-12-18: "allow the user to move and reposition all items on the preview screen and have that reflected in
// the actual game"; "Snap to grid control, Align to object control"): every line of the start menu, dragged on the
// preview. The game's own lines are parts of its scene (start_screen.move_part, written by the Write as the Scenes tab's
// moves are); PAD's own - the help line and a List's panel - keep their offsets in the menu's options (card helppos /
// listpos). On the 1360 x 768 screen; snapped to a grid and to the other lines' edges and middles while dragging
const STAGE_W = 1360, STAGE_H = 768, ALIGN_PX = 8;
// Simon (2026-12-19: "keep that area with grid info always visible just greyed out when the button is off"): the lines,
// the grid's size and the Undo list kept by the preview itself, so the tools under the move button show while it is off
function useMoveParts(onMoved) {
  const [parts, setParts] = useState(null);
  const [gridPx, setGridPx] = useState(10);
  const [undo, setUndo] = useState([]);
  const load = () => call("attractmenu.screen_parts").then((p) => setParts(p || null), () => setParts(null));
  useEffect(() => { load(); }, []);
  const save = (b, dx, dy, push = true) => {
    if (push) setUndo((u) => [...u.slice(-49), { node: b.node, off: b.off }]);
    return call("attractmenu.move_part", b.node, dx, dy).then(() => { load(); onMoved(); });
  };
  const back = () => { const u = undo[undo.length - 1]; if (!u) return; setUndo(undo.slice(0, -1)); call("attractmenu.move_part", u.node, u.off[0], u.off[1]).then(() => { load(); onMoved(); }); };
  const allBack = (boxes) => { const moved = boxes.filter((b) => b.off[0] || b.off[1]); setUndo((u) => [...u, ...moved.map((b) => ({ node: b.node, off: b.off }))]);
    Promise.all(moved.map((b) => call("attractmenu.move_part", b.node, 0, 0))).then(() => { load(); onMoved(); }); };
  return { parts, load, gridPx, setGridPx, undo, save, back, allBack };
}

function moveBoxes(parts, { inList, helpOn, width, barOn, barW }) {
  if (!parts) return [];
  const pad = parts.pad || {};
  const boxes = [];
  for (const p of parts.parts || []) {
    const [x0, y0, x1, y1] = p.rect;
    boxes.push({ key: String(p.node), node: p.node, name: p.name, rect: [x0 - p.dx, y0 - p.dy, x1 - p.dx, y1 - p.dy], off: [p.dx, p.dy] });
  }
  if (helpOn && !inList) {
    const o = pad.help || [0, 0];
    boxes.push({ key: "help", node: "help", name: "Help line (drawn by PAD)", rect: [380, 474, 980, 508], off: o, pad: true });
  }
  if (barOn && !inList) {                                // Simon (2026-12-19): the hold's bar (pad_mode_runtime.c fbar_dx)
    const o = pad.bar || [0, 0];
    boxes.push({ key: "bar", node: "bar", name: "Hold bar (drawn by PAD)", rect: [680 - barW / 2, 510, 680 + barW / 2, 528], off: o, pad: true });
  }
  if (inList) {
    const o = pad.list || [0, 0], w = STAGE_W * width / 100;
    boxes.push({ key: "list", node: "list", name: "List panel (drawn by PAD)", rect: [(STAGE_W - w) / 2, 110, (STAGE_W + w) / 2, 658], off: o, pad: true });
  }
  return boxes;
}

function MoveBar({ mv, on, boxes }) {
  const off = !on;
  return html`<div class=${cx("pm-move-bar", off && "off")} title=${off ? "Enable moveable assets to use these." : undefined}>
    <span>Grid</span>
    <select class="pm-sel" value=${String(mv.gridPx)} disabled=${off} title="The grid's size on the machine's screen."
      onChange=${(e) => mv.setGridPx(Number(e.currentTarget.value))}>${[5, 10, 20, 40].map((g) => html`<option value=${String(g)}>${g} px</option>`)}</select>
    <${Button} size="sm" disabled=${off || !mv.undo.length} onClick=${mv.back} title="Takes back the last move.">Undo<//>
    <${Button} size="sm" disabled=${off || !boxes.some((b) => b.off[0] || b.off[1])} onClick=${() => mv.allBack(boxes)} title="Puts every line back where the game has it.">Put all back<//>
  </div>`;
}

function MoveLayer({ mv, boxes, grid, align }) {
  const [drag, setDrag] = useState(null);                 // {key, base: [x0,y0,x1,y1], off0: [dx,dy], dx, dy, guides}
  const layer = useRef(null);
  const { gridPx, save } = mv;
  if (!mv.parts) return html`<div class="pm-move-layer"><div class="pm-move-none small">Reading the screen's lines…</div></div>`;
  const at = (b, dx, dy) => [b.rect[0] + dx, b.rect[1] + dy, b.rect[2] + dx, b.rect[3] + dy];
  // the drag's offset snapped: to the other lines' edges and middles first, else to the grid
  const snap = (b, dx, dy) => {
    let [x0, y0, x1, y1] = at(b, dx, dy);
    const guides = [];
    let sx = null, sy = null;
    if (align) {
      const mine = { x: [x0, (x0 + x1) / 2, x1], y: [y0, (y0 + y1) / 2, y1] };
      let bx = ALIGN_PX + 1, by = ALIGN_PX + 1;
      for (const o of boxes) {
        if (o.key === b.key) continue;
        const r = at(o, o.off[0], o.off[1]);
        const theirs = { x: [r[0], (r[0] + r[2]) / 2, r[2]], y: [r[1], (r[1] + r[3]) / 2, r[3]] };
        for (const a of mine.x) for (const t of theirs.x) if (Math.abs(a - t) < bx) { bx = Math.abs(a - t); sx = { d: t - a, at: t }; }
        for (const a of mine.y) for (const t of theirs.y) if (Math.abs(a - t) < by) { by = Math.abs(a - t); sy = { d: t - a, at: t }; }
      }
      if (Math.abs((x0 + x1) / 2 - STAGE_W / 2) < bx) sx = { d: STAGE_W / 2 - (x0 + x1) / 2, at: STAGE_W / 2 };   // the screen's middle
      if (sx) { dx += sx.d; guides.push({ v: true, at: sx.at }); }
      if (sy) { dy += sy.d; guides.push({ v: false, at: sy.at }); }
    }
    if (grid && !sx) dx = Math.round((b.rect[0] + dx) / gridPx) * gridPx - b.rect[0];
    if (grid && !sy) dy = Math.round((b.rect[1] + dy) / gridPx) * gridPx - b.rect[1];
    return { dx: Math.round(dx), dy: Math.round(dy), guides };
  };
  const down = (e, b) => {
    if (e.button !== 0 || e.target.closest("button")) return;
    e.preventDefault(); e.stopPropagation();
    const el = layer.current;
    const k = STAGE_W / el.getBoundingClientRect().width;
    const sx0 = e.clientX, sy0 = e.clientY;
    let last = { dx: b.off[0], dy: b.off[1], guides: [] };
    const mv = (ev) => {
      last = snap(b, b.off[0] + (ev.clientX - sx0) * k, b.off[1] + (ev.clientY - sy0) * k);
      setDrag({ key: b.key, ...last });
    };
    const up = () => {
      window.removeEventListener("pointermove", mv); window.removeEventListener("pointerup", up);
      setDrag(null);
      if (last.dx !== b.off[0] || last.dy !== b.off[1]) save(b, last.dx, last.dy);
    };
    window.addEventListener("pointermove", mv); window.addEventListener("pointerup", up);
  };
  const pct = (v, of) => (100 * v / of) + "%";
  return html`<div class="pm-move-layer" ref=${layer}>
    ${grid ? html`<div class="pm-move-grid" style=${{ backgroundSize: `${pct(gridPx, STAGE_W)} ${pct(gridPx, STAGE_H)}` }}></div>` : null}
    ${boxes.map((b) => {
      const d = drag && drag.key === b.key ? drag : null;
      const r = at(b, d ? d.dx : b.off[0], d ? d.dy : b.off[1]);
      const moved = b.off[0] || b.off[1];
      return html`<div key=${b.key} class=${cx("pm-move-box", b.pad && "pm-move-pad", d && "on", moved && "moved")}
          style=${{ left: pct(r[0], STAGE_W), top: pct(r[1], STAGE_H), width: pct(r[2] - r[0], STAGE_W), height: pct(r[3] - r[1], STAGE_H) }}
          title=${`${b.name}. Drag it to move it.${moved ? ` Moved ${b.off[0]}, ${b.off[1]}.` : ""}`}
          onPointerDown=${(e) => down(e, b)}>
        ${moved ? html`<button type="button" class="pm-move-back" title=${`Put ${b.name} back where the game has it.`}
          onClick=${(e) => { e.stopPropagation(); save(b, 0, 0); }}>↺</button>` : null}
      </div>`;
    })}
    ${(drag ? drag.guides : []).map((g, k) => html`<div key=${"g" + k} class=${cx("pm-move-guide", g.v ? "v" : "h")}
      style=${g.v ? { left: pct(g.at, STAGE_W) } : { top: pct(g.at, STAGE_H) }}></div>`)}
  </div>`;
}

function SchemeTools({ off, now, onKept }) {
  const [name, setName] = useState("");
  const own = now && now[3];
  const keep = () => { if (name.trim()) call("attractmenu.keep_scheme", name.trim()).then((key) => { if (key) { setName(""); onKept(key); } }); };
  return html`<span class="pm-scheme-tools">
    <input class="pm-scheme-name" type="text" maxLength="30" disabled=${off} value=${name} placeholder="Name"
      title="A name for these colors. Keep adds them to the list, for every project."
      onInput=${(e) => setName(e.currentTarget.value)} onKeyDown=${(e) => { if (e.key === "Enter") keep(); }} />
    <${Button} size="sm" disabled=${off || !name.trim()} onClick=${keep} title="Adds these colors to the list under the name.">Keep<//>
    <${Button} size="sm" disabled=${off || !own} onClick=${() => call("attractmenu.remove_scheme", now[0])}
      title=${own ? `Takes ${now[1]} off the list.` : "Only your own schemes can be removed."}>Remove<//>
    <${Button} size="sm" disabled=${off} onClick=${() => call("attractmenu.save_scheme_file", own ? now[1] : name.trim())}
      title="Saves these colors to a file you can share.">Save…<//>
    <${Button} size="sm" disabled=${off} onClick=${() => call("attractmenu.load_scheme_file")}
      title="Uses colors saved in a file, and adds them to the list.">Load…<//>
  </span>`;
}

const FTQ_MINUTES = [1, 2, 3, 5, 10, 15, 20, 30, 45, 60, 90, 120];
// Simon (2026-12-23: "Why do we have this drop down?"): what an entry plays is picked on a blank one (+ Entry) only; one
// that plays something is swapped for another from Not used, and keeps its style or its minutes here
function PlaysPick({ n, scr, coopOn, flipperOn, onPlays, onStyle }) {
  const stop = (e) => e.stopPropagation();
  const games = scr.coop_games || [];
  const ftq = n.kind === "time";
  const tip = coopOn ? "What Start plays on this entry.\nNothing yet: a normal game."
    : "What Start plays on this entry. Co-op and team games need co-op on this card. Switch it on in Play options > Co-op & Teams.";
  return html`<span class="pm-coop-pick" onClick=${stop} onMouseDown=${stop}>
    ${n.kind === "hold" ? html`<select class="mm-val" value="" title=${tip}
      onChange=${(e) => onPlays(e.currentTarget.value === "ftq" ? "ftq:10" : e.currentTarget.value)}>
      <option value="">Nothing yet</option>
      <option value="ftq" disabled=${!flipperOn}
        title=${flipperOn ? "Flipper practice for the minutes picked beside it." : "Switch Flipper Techniques on in Play options first."}>Flipper Techniques</option>
      ${games.map(([k, label]) => html`<option key=${k} value=${k} disabled=${!coopOn && !GAME_OWN(k)}>${label}</option>`)}
    </select>` : null}
    ${ftq ? html`<select class="mm-val" value=${String(n.minutes || 10)} title="How long the flipper practice lasts."
      onChange=${(e) => onPlays("ftq:" + e.currentTarget.value)}>
      ${[...new Set([...FTQ_MINUTES, n.minutes || 10])].sort((a, b) => a - b).map((v) => html`<option key=${v} value=${String(v)}>${minutesWords(v).toLowerCase()}</option>`)}
    </select>` : null}
    ${n.kind === "coop" && n.game !== "comp" ? html`<select class="mm-val" value=${versionOf(n)}
      title=${"The version it plays.\nDefault version: the one set as Default Style in the service menu.\nIf the operator has switched that version off, the game uses one that is allowed."}
      onChange=${(e) => onStyle(e.currentTarget.value)}>
      ${(scr.coop_styles || []).map(([k, label]) => html`<option key=${k} value=${k}>${label}</option>`)}
    </select>` : null}</span>`;
}

// Simon (2026-12-15: "on the right dock a timer setting and allow that to be dragged onto a valid item as a choice and
// then let the user edit it"): a chip shows only on what has a timer; a Timer dropped from the dock opens it to edit
function TimeChip({ times, onSave, tip, open, onOpened, canClear, dragOff }) {
  const [on, setOn] = useState(!!open);
  useEffect(() => { if (open) { setOn(true); if (onOpened) onOpened(); } }, [open]);
  const shown = (times || []).join(", ");
  if (on) {
    return html`<span class="pm-time-edit" onClick=${(e) => e.stopPropagation()} onMouseDown=${(e) => e.stopPropagation()}>
      ⏱ <input type="text" class="pm-time-in" defaultValue=${shown} placeholder="10, 5, 1"
        ref=${(el) => { if (el && !el.dataset.f) { el.dataset.f = "1"; setTimeout(() => { el.focus(); el.select(); }, 0); } }}
        onKeyDown=${(e) => { if (e.key === "Enter") e.currentTarget.blur(); if (e.key === "Escape") { e.currentTarget.value = shown; e.currentTarget.blur(); } }}
        onBlur=${(e) => {
          setOn(false);
          const list = [...new Set(String(e.currentTarget.value).split(/[^0-9]+/).filter(Boolean).map(Number).filter((n) => n >= 1 && n <= 120))].slice(0, 12);
          if (list.join(",") !== (times || []).join(",")) onSave(list);
        }} /> min</span>`;
  }
  // Simon (2026-12-15: "We can't drag timers OFF a folder"): the chip itself is dragged off its box to take the timer off
  return html`<button type="button" class=${cx("pm-time-chip", shown && "on")} draggable=${!!dragOff}
      onDragStart=${(e) => { if (!dragOff) return; e.stopPropagation(); e.dataTransfer.setData("text/plain", "x"); dragOff.start(); }}
      onDragEnd=${(e) => { if (dragOff) { e.stopPropagation(); dragOff.end(); } }}
      title=${(tip || "") + (shown ? `\nLengths: ${shown} minutes. Click to change them. Drag it off the box to take the timer off.`
        : "\nNo timer. Click to give it lengths in minutes, for example 10, 5, 1.")}
      onClick=${(e) => { e.stopPropagation(); setOn(true); }} onMouseDown=${(e) => e.stopPropagation()}>⏱${shown ? " " + shown : ""}${canClear && shown
        ? html`<span class="pm-time-x" role="button" title="Take the timer off" onClick=${(e) => { e.stopPropagation(); onSave([]); }}>×</span>` : null}</button>`;
}

// a Step box that ends with a BACK step (the dock's BACK item put it there): its tag, × takes the BACK step off
function BackTag({ on, onOff }) {
  if (!on) return null;
  return html`<span class="pm-chip pm-chip-back" title="This level ends with a BACK step: Action on it goes back a level.">↩ BACK<button
    type="button" class="mm-x" title="Take the BACK step off" onClick=${(e) => { e.stopPropagation(); onOff(); }}>×</button></span>`;
}
// Simon (2026-12-23: "Add a button on any folder (that can have the step function) to take the global switch for alt
// text ... by default step folders do NOT accept the alt text"): node.alt (card line `falt <path>`)
function SwapChip({ n, m, onPick }) {
  const list = (n.style || (m.options || {}).style) === "list", all = (m.options || {}).remind !== false;
  return html`<button type="button" class=${cx("pm-swap", n.alt && !list && "on", n.alt && !list && !all && "held")} disabled=${list}
    title=${list ? "Swapping text works in Step folders only."
      : !n.alt ? "Swapping text is off for this folder.\nClick to switch it on."
      : `Swapping text is on for this folder.\nBefore it opens, its text swaps with PRESS ACTION.\nInside it, the button hint swaps with how to go back.${
        all ? "" : "\nIt won't show: Swap text in folders is off in the Buttons box."}`}
    onMouseDown=${(e) => e.stopPropagation()} onClick=${(e) => { e.stopPropagation(); onPick(!n.alt); }}>⇄ SWAP TEXT</button>`;
}
// Simon (2026-12-24): what Start plays on the folder while it is closed (node.start, card line `fstart <path>|<entry>`)
function StartsChip({ n, m, onPick }) {
  const seen = new Set();
  const all = leavesOf(n).filter((x) => { const k = playKey(x); return k && !seen.has(k) && seen.add(k); });
  const d = defaultOf(n, m), byRow = d && !GAME_OWN(d.game || "coop");
  const value = n.start === "normal" || all.some((x) => playKey(x) === n.start) ? n.start : "";
  return html`<select class="mm-val pm-style-chip pm-starts" value=${value} onClick=${(e) => e.stopPropagation()} onMouseDown=${(e) => e.stopPropagation()}
      title=${"Start plays: what the Start button starts on this folder, without opening it.\nAction opens the folder.\n" + (byRow
        ? "Default version: the one set as Default Style in the service menu." : d ? `Default: ${d.name}.` : "Default: a normal game.")}
      onChange=${(e) => onPick(e.currentTarget.value)}>
    <option value="">${byRow ? "Start: default version" : d ? "Start: " + d.name : "Start: normal game"}</option>
    ${d ? html`<option value="normal">Start: normal game</option>` : null}
    ${all.map((x) => html`<option key=${playKey(x)} value=${playKey(x)}>${"Start: " + x.name}</option>`)}
  </select>`;
}
function StyleChip({ value, top, m, onPick }) {
  const noStep = (m.options || {}).hold === "none";     // no hold and no BACK step: no way back
  // Simon (2026-12-17: "we don't need a step plus back because the user can just drag back on as an option"): Step or
  // List here; a BACK step is the dock's BACK item, shown as its own tag (BackTag)
  return html`<select class="mm-val pm-style-chip" value=${value === "back" ? "step" : value} onClick=${(e) => e.stopPropagation()} onMouseDown=${(e) => e.stopPropagation()}
      title=${top ? "How the first screen of the start menu shows its entries.\nStep: one at a time on the game's own screen.\nList: a list over the start menu, ending with a BACK row.\nDrag the BACK item onto it to end Step with a BACK step."
        : "How this folder opens on the machine.\nStep: one entry at a time on the game's own screen.\nList: a list over the start menu, ending with a BACK row.\nDrag the BACK item onto it to end Step with a BACK step."}
      onChange=${(e) => onPick(e.currentTarget.value)}>
    ${/* Simon (2026-12-17: "remove "menu" as a choice full stop"): each box has its own style */""}
    <option value="step" disabled=${noStep} title=${noStep ? "Step through needs a flipper hold to go back, and the hold is off." : ""}>Step</option>
    <option value="list">List</option>
  </select>`;
}

// the picked box's help line under the screen (the machine shows it under the List's rows; in the other styles it is
// kept for when the List is chosen), changed in place as on the Service menu tab's screen
// a help line as a Step screen's hint line shows it: cut at the last whole word that fits (pad_mode_runtime.c)
const hintCut = (t, room) => {
  if (t.length <= room || t[room] === " ") return t.slice(0, room).trimEnd();
  const c = t.slice(0, room), e = c.lastIndexOf(" ");
  return (e > 0 ? c.slice(0, e) : c).trimEnd();
};
// Simon (2026-12-15: "it is important that we can add helper text to any of the different styles we have where there
// currently is none"): Step screens show it too, on the hint line (pad_mode_runtime.c frame_help_now)
function HelpLine({ sel, max, room = 42, onSave, startOpen }) {
  const [on, setOn] = useState(!!startOpen);
  useEffect(() => setOn(!!startOpen), [sel]);
  return html`<div class="pm-helpline">
    <span class="small muted">Help line for <b>${sel.name}</b>. A List shows it in the box under the rows. A Step screen
      shows its first ${room} characters on the hint line, in place of the hint.</span>
    ${on ? html`<${EditBox} text=${sel.help || ""} max=${max} rows=${2} onClose=${() => setOn(false)} onSave=${onSave} />`
      : html`<div class="pm-helpline-text sm-editable" title="Click to change it" onClick=${() => setOn(true)}>
          ${sel.help || html`<span class="muted">No help line yet. Click to add one.</span>`}<span class="sm-pencil">✎</span></div>`}
    ${sel.help && sel.help.length > room ? html`<span class="small muted">On a Step screen: "${hintCut(sel.help, room)}"</span>` : null}
  </div>`;
}

// Simon (2026-12-15: "how would we implement a cycle on any menu - max three phrases"): the picked entry's or folder's
// name line and the phrases it swaps with on the machine (Step styles; a List row shows the name only)
// Simon (2026-12-15: "The only timer we need is one for each phrase which tells it how long to display for"): each
// phrase's own time, with - / +; the line goes blank for half a second between phrases
// Simon (2026-12-18: "the first option IS the actual name of the item ... The remaining items ARE help text"): the name
// and up to two help lines (each LINE_MAX, the machine's 39)
const LINE_MAX = 39;
function PhraseBox({ sel, max, most, swaps, gap, onRename, onSave }) {
  const list = [sel.name, ...(sel.phrases || [])];
  const [vals, setVals] = useState(list);
  useEffect(() => setVals([sel.name, ...(sel.phrases || [])]), [sel, (sel.phrases || []).join("|")]);
  const lo = swaps[0], hi = swaps[swaps.length - 1];
  // (its own count of the seconds, so quick presses add up before the saved ones come back - review 2026-12-15)
  const secsSaved = [0, 1, 2].map((k) => (sel.phrase_secs || [])[k] || 2);
  const [secs, setSecsNow] = useState(secsSaved);
  const pending = useRef(null);                        // { want, at }: the count sent, not back yet
  useEffect(() => {
    const p = pending.current;
    if (p && p.want !== secsSaved.join(",") && Date.now() - p.at < 3000) return;   // an older save's reply
    pending.current = null;
    setSecsNow(secsSaved);
  }, [sel, secsSaved.join(",")]);
  const kept = () => [1, 2].slice(0, most).map((j) => nameOf(vals[j], LINE_MAX));
  const save = (k, v) => {
    const t = nameOf(v, k ? LINE_MAX : max);
    if (k === 0) { if (t && t !== sel.name) onRename(t); return; }
    const all = kept(); all[k - 1] = t;
    const next = all.filter(Boolean);
    const nextSecs = [secs[0], ...all.map((p, j) => (p ? secs[j + 1] : null)).filter((x) => x != null)];
    if (next.join("|") !== (sel.phrases || []).join("|")) onSave(next, nextSecs);
  };
  const setSecs = (k, n) => {
    const now = [secs[0], ...(sel.phrases || []).map((_p, j) => secs[j + 1])];
    now[k] = Math.max(lo, Math.min(hi, n));
    const all = [...secs]; all[k] = now[k];
    setSecsNow(all);
    pending.current = { want: [0, 1, 2].map((j) => (j < now.length ? now[j] : 2)).join(","), at: Date.now() };
    onSave(sel.phrases || [], now);
  };
  const swapping = (sel.phrases || []).length > 0;
  return html`<div class="pm-phrases">
    <div class="small muted"><b>${sel.name}</b> and its help. On a Step screen the name takes turns with its help lines,
      each for the time beside it, with ${gap / 1000} s of nothing between. In a List the help lines fill the help box.</div>
    ${[0, 1, 2].slice(0, most + 1).map((k) => html`<label key=${k} class="pm-phrase-row">
      <span class="small">${k ? `Help line ${k}` : "Name"}</span>
      ${/* Simon (2026-12-18: "we do not need that top box - the name is the setting/folder name"): the name is shown,
         not typed here (rename it on its box); only how long it stays on a Step screen is set here */""}
      ${k ? html`<input type="text" class="sm-input" value=${vals[k] || ""} maxLength=${LINE_MAX} placeholder="Optional"
        title="A help line. Leave it empty to not use it."
        onInput=${(e) => { const v = [...vals]; v[k] = e.currentTarget.value; setVals(v); }}
        onBlur=${(e) => save(k, e.currentTarget.value)}
        onKeyDown=${(e) => { if (e.key === "Enter") e.currentTarget.blur(); e.stopPropagation(); }} />
      <span class="sm-count">${(vals[k] || "").length}/${LINE_MAX}</span>`
        : html`<span class="pm-phrase-name" title="Its name. Rename it on its box.">${sel.name}</span><span></span>`}
      ${(() => {
        const on = swapping && (k === 0 || (sel.phrases || [])[k - 1]);
        const v = secs[k];
        return html`<span class="am-step" title=${on ? `How long this stays on a Step screen. ${lo} to ${hi} seconds.`
            : k === 0 ? "Add a help line first. A name on its own stays on screen." : "Type this line first."}>
          <button type="button" disabled=${!on || v <= lo} onClick=${(e) => { e.preventDefault(); setSecs(k, v - 1); }} aria-label="Shorter">−</button>
          <span class="am-step-v">${on ? v + " s" : "–"}</span>
          <button type="button" disabled=${!on || v >= hi} onClick=${(e) => { e.preventDefault(); setSecs(k, v + 1); }} aria-label="Longer">+</button></span>`;
      })()}</label>`)}
  </div>`;
}

// Simon (2026-12-15: "We also need the helper text ... This also needs to be editable and per folder"): the open
// folder's hint lines (Step styles) or its List's bottom line, each its own or its parent's (the top: the menu's)
const WORD_ROWS = {
  step: [["hint_open", "A folder"], ["hint_play", "An entry that plays"], ["hint_back", "The BACK step"], ["alt_open", "A folder's swapping text"]],
  list: [["help_folder", "A folder"], ["help_entry", "An entry that plays"], ["help_back", "The BACK row"]],
};
// the words key k has in the open folders (outermost first): [text, where from] - the innermost folder with its own,
// else the menu's own, else PAD's (none: the game's own line)
export function wordAt(k, folders, m) {
  for (let j = folders.length - 1; j >= 0; j--) {
    const f = folders[j];
    if (f && (f.words || {})[k]) return [f.words[k], j === folders.length - 1 ? "own" : f.name];
  }
  const own = ((m.options || {}).words || {})[k];
  if (own) return [own, "menu"];
  const scr = m.screen || {};
  if (k.startsWith("help_")) return [(scr.help || {})[k.slice(5)] || "", "pad"];
  const pad = (scr.pad_words || {})[k] || "";
  return [pad, pad ? "pad" : "game"];
}
function FolderWords({ m, folders, style, group, onSave }) {
  const [ed, setEd] = useState(null);
  const real = folders.filter((f) => f && OPENS[f.kind]);
  const here = real.length ? real[real.length - 1] : null;
  useEffect(() => setEd(null), [here]);
  const most = Object.fromEntries(((m.screen || {}).word_list || []).map(([k, _w, n]) => [k, n]));
  const gameHint = (m.game_text || {})["USE FLIPPERS TO CHANGE / START TO SELECT"];
  // at the top: every line (each folder takes them unless it has its own), else the lines of the folder's own style
  const rows = here ? WORD_ROWS[style === "list" ? "list" : "step"].filter(([k]) => k !== "hint_back" || style === "back")
    : [...WORD_ROWS.step.map(([k, w]) => [k, "Step: " + w[0].toLowerCase() + w.slice(1)]), ...WORD_ROWS.list.map(([k, w]) => [k, "List: " + w[0].toLowerCase() + w.slice(1)])];
  const fromWords = (from) => ({ own: here ? "This folder" : group, menu: group, pad: "PAD's own", game: "The game's own line" }[from] || from);
  return html`<div class="pm-fwords">
    <div class="pm-fwords-hd"><b>User help text ${here ? html`for <span class="pm-fw-name">${here.name}</span>` : html`for ${group}`}</b>
      <span class="small muted">${here ? `Its sub-folders use these too, unless they have their own. Open another folder on the screen to set its own.`
        : `Every folder uses these unless it has its own. Open a folder on the screen to set its own.`}
        ${!here ? "" : style === "list" ? " In a List these are the bottom line." : " These are the bottom line of the start menu."}</span></div>
    <table class="pm-fw-table"><thead><tr><th>When the picked item is</th><th>Text the player sees</th><th>Comes from</th><th></th></tr></thead>
    <tbody>${rows.map(([k, what]) => {
      const [text, from] = wordAt(k, real, m);
      const shown = from === "game" ? (gameHint ? gameHint.now : "USE FLIPPERS TO CHANGE / START TO SELECT") : text;
      const mine = from === "own" || (!here && from === "menu");
      return html`<tr key=${k} class=${mine ? "own" : ""}>
        <td>${what}</td>
        <td class="pm-fw-text">${ed === k ? html`<${EditBox} text=${from === "game" ? "" : text} max=${most[k] || 60}
            onClose=${() => setEd(null)} onSave=${(v) => onSave(here, k, v)} />`
          : html`<span class=${from === "game" ? "muted" : ""}>${shown}</span>`}</td>
        <td><span class=${cx("pm-fw-from", mine && "own")}>${fromWords(from)}</span></td>
        <td class="pm-fw-btns"><${Button} size="sm" onClick=${() => setEd(k)}
            title=${from === "game" ? "Write your own words for this line. Leave it empty to use the game's own again." : "Change it. Leave it empty to use the words of the folder it is in."}>Edit<//>
          ${mine ? html`<${Button} size="sm" kind="ghost" onClick=${() => onSave(here, k, "")}
            title=${here ? "Use the words of the folder it is in again" : "Use PAD's own words again"}>Reset<//>` : null}</td></tr>`;
    })}</tbody></table>
  </div>`;
}

export function PracticeMap({ m }) {
  const lim = m.limits || { name: 32, path: 63, entries: 96 };
  const [tree, setTree] = useState(() => copy(m.tree));
  const [hist, setHist] = useState({ undo: [], redo: [] });
  const [sel, setSelNow] = useState(null);            // a node of tree, an entry PAD fills a folder with, or "root"
  const selKey = useRef("");                          // its place by name, kept for the next layout
  const showClosed = useRef(false);                   // the next change shows its folder closed (⇄ SWAP TEXT switched on)
  const mapPick = useRef(0);                          // when the map last moved the screen (see onShow)
  const [edit, setEdit] = useState(null);             // a node being renamed
  const [drag, setDrag] = useState(null);             // { kind: "node", node } | { kind: "new", what: "folder" | "hold" } | { kind: "pad", what } | { kind: "timer" }
  const [timerOpen, setTimerOpen] = useState(null);   // the key of the box a Timer was just dropped on (its chip opens)
  const [loz, setLoz] = useState(null);               // { key, what: "help" | "alt" } - the lozenge being edited
  const [over, setOver] = useState(null);             // { to, how, bad }
  const [hot, setHot] = useState(null);
  const [flash, setFlash] = useState(null);
  const [warning, setWarning] = useState(null);
  const [nav, setNav] = useState({ folders: [], i: 0 });
  // Simon (2026-12-14: "removing to make it dormant - invisible to the user. As with the service menu"): the Not used
  // list - folders and entries kept off the card, to put back
  const [unused, setUnused] = useState(() => copy(m.unused || []));
  const sent = useRef(null);
  const both = JSON.stringify([m.tree || [], m.unused || []]);
  useEffect(() => {                                   // the server's layout, unless it is the one just sent
    if (both !== sent.current) { setTree(copy(m.tree)); setUnused(copy(m.unused || [])); setSel(null); setNav({ folders: [], i: 0 }); }
    sent.current = null;
  }, [both]);

  // Simon (2026-12-15, review): Undo / Redo take back every change the map makes - the layout, and the words, help and
  // styles it sets in the options - and the page keeps its own latest copy of the options, so two quick changes never
  // overwrite each other
  const optsLive = useRef(null), optsSeen = useRef(null);
  if (optsSeen.current !== m.options) { optsSeen.current = m.options; optsLive.current = m.options || {}; }
  const optsNow = () => optsLive.current || m.options || {};
  const OPT_KEYS = ["style", "top_style", "hold", "hold_ms", "action", "colors", "width", "rows", "text", "words",
    "pos", "dim", "see", "timer", "remind", "holdbar", "track", "bar_attract", "bar_menu", "coop_names", "coop_hints", "step_text",
    "style_order", "shape_order"];   // every one of practice_menu.OPTION_KEYS: Automatic layout and Load layout set them all
  const clone = (v) => (v === undefined ? undefined : JSON.parse(JSON.stringify(v)));
  const optsSnap = () => Object.fromEntries(OPT_KEYS.filter((k) => optsNow()[k] !== undefined).map((k) => [k, clone(optsNow()[k])]));
  const snap = () => ({ t: copy(tree), u: copy(unused), o: optsSnap() });
  const keep = (was) => setHist((h) => ({ undo: [...h.undo, was].slice(-50), redo: [] }));
  const remember = () => keep(snap());
  const mine = useRef(null);            // the map of another project is a new one: its hook is not this one's to clear
  mapRemember = mine.current = remember;
  useEffect(() => () => { if (mapRemember === mine.current) mapRemember = null; }, []);
  const setOpts = (changes) => { remember(); optsLive.current = { ...optsNow(), ...changes }; return call("attractmenu.set_practice_options", changes); };
  // Simon (2026-12-17: "I tried to drag the COOP tree to the Start menu and the whole tree vanished"): it had gone to
  // the end of the top folder, drawn far down the map - so the map now scrolls to whatever was just moved or added
  const showMoved = () => setTimeout(() => {
    const el = document.querySelector(".pm-board .mm-node.flash, .pm-board .mm-tile.flash");
    if (el) el.scrollIntoView({ behavior: "smooth", block: "center", inline: "nearest" });
  }, 80);
  const commit = (next, moved, nu) => {
    const u = nu || unused;
    remember();
    setTree(next);
    setUnused(u);
    sent.current = JSON.stringify([next, u]);
    call("attractmenu.set_practice_tree", next, u);
    if (moved) { setFlash(moved); setTimeout(() => setFlash(null), 2500); showMoved(); }
  };
  const back = (from, to) => {
    if (!hist[from].length) return;
    const was = hist[from][hist[from].length - 1];
    // PAD-2618: what it changed, in view and marked: boxes on the map, entries put in Not used, or the Start menu's own box
    const paths = changedPaths(tree, was.t), had = new Set(unused.map((u) => JSON.stringify(u)));
    const off = was.u.filter((u) => !had.has(JSON.stringify(u)));
    markChanged(() => {
      const all = (sel) => [...document.querySelectorAll(".pm-board " + sel)];
      const at = paths.filter((p) => !(p.gone && off.length)).map((p) => JSON.stringify(nodePath(was.t, p)));
      const got = all("[data-pm]").filter((el) => at.includes(el.dataset.pm)).concat(all("[data-pm-off]").filter((el) => off.some((u) => JSON.stringify(u) === el.dataset.pmOff)));
      return got.length ? got : all(".pm-tk-root");
    });
    setHist({ [from]: hist[from].slice(0, -1), [to]: [...hist[to], snap()] });
    setTree(was.t); setUnused(was.u); setSel(null); setNav({ folders: [], i: 0 });
    sent.current = JSON.stringify([was.t, was.u]);
    call("attractmenu.set_practice_tree", was.t, was.u);
    if (was.o) { optsLive.current = { ...optsNow(), ...was.o }; call("attractmenu.set_practice_options", was.o); }
  };
  useEffect(() => {
    const k = (e) => {
      if (!(e.ctrlKey || e.metaKey) || (e.target.closest && e.target.closest("input, textarea, select"))) return;
      const key = e.key.toLowerCase();
      if (key === "z" && !e.shiftKey) { e.preventDefault(); back("undo", "redo"); }
      else if (key === "y" || (key === "z" && e.shiftKey)) { e.preventDefault(); back("redo", "undo"); }
    };
    document.addEventListener("keydown", k);
    return () => document.removeEventListener("keydown", k);
  });
  // Simon (2026-12-15: "have the window scroll (if possible) as dragged item gets near the top of bottom of the window"):
  // while anything is dragged, the page scrolls when the pointer is near the top or bottom of its scrolling area -
  // faster the closer it is
  useEffect(() => {
    if (!drag) return undefined;
    const board = document.querySelector(".pm-board");
    let scroller = document.scrollingElement;
    for (let el = board && board.parentElement; el; el = el.parentElement) {
      const oy = getComputedStyle(el).overflowY;
      if ((oy === "auto" || oy === "scroll") && el.scrollHeight > el.clientHeight) { scroller = el; break; }
    }
    // Simon (2026-12-23: "when a user drags a folder to the top or bottom of the layout panel we need the area to scroll
    // at a medium pace"): the map is a scrolling box of its own (playopts.css .mm-scroll), so beside it that box
    // scrolls first, then the page until the box's edge is in view. Pixels a second, so every screen scrolls at the same pace
    const map = board && board.querySelector(".mm-scroll");
    const EDGE = 70, SLOW = 220, FAST = 700;
    let dir = 0, speed = 0, onMap = false, raf = 0, last = 0;
    const pageBox = () => (scroller === document.scrollingElement ? { top: 0, bottom: window.innerHeight } : scroller.getBoundingClientRect());
    const onOver = (e) => {
      const page = pageBox();
      const box = map && map.getBoundingClientRect();
      onMap = !!box && e.clientX >= box.left && e.clientX <= box.right;
      const top = onMap ? Math.max(page.top, box.top) : page.top, bottom = onMap ? Math.min(page.bottom, box.bottom) : page.bottom;
      const up = top + EDGE - e.clientY, down = e.clientY - (bottom - EDGE);
      dir = up > 0 && up >= down ? -1 : down > 0 ? 1 : 0;
      speed = SLOW + (FAST - SLOW) * Math.min(1, Math.max(up, down, 0) / EDGE);
    };
    const canGo = (el) => (dir < 0 ? el.scrollTop > 0 : el.scrollTop + el.clientHeight < el.scrollHeight - 1);
    const tick = (now) => {
      const px = last ? speed * Math.min(50, now - last) / 1000 : 0;
      last = now;
      if (dir) {
        const box = onMap && map.getBoundingClientRect(), page = pageBox();
        const el = !onMap ? scroller : canGo(map) ? map : (dir < 0 ? box.top < page.top : box.bottom > page.bottom) ? scroller : null;
        if (el) el.scrollTop += dir * Math.max(1, Math.round(px));
      }
      raf = requestAnimationFrame(tick);
    };
    document.addEventListener("dragover", onOver, true);   // capture: the boxes keep their own dragover to themselves
    raf = requestAnimationFrame(tick);
    return () => { document.removeEventListener("dragover", onOver, true); cancelAnimationFrame(raf); };
  }, [drag]);
  // a click away from a lozenge's editor closes it
  useEffect(() => {
    const away = (e) => { if (!(e.target.closest && e.target.closest(".pm-loz-pop, .pm-loz"))) setLoz(null); };
    document.addEventListener("mousedown", away);
    return () => document.removeEventListener("mousedown", away);
  }, []);
  // a click away from a name box lets go of it (as on the Service menu tab)
  useEffect(() => {
    const away = (e) => { if (!(e.target.closest && e.target.closest("input, select, .sm-name"))) setEdit(null); };
    document.addEventListener("mousedown", away);
    return () => document.removeEventListener("mousedown", away);
  }, []);
  const warn = (at, text) => {
    setWarning({ text, at, n: Date.now() });
    setTimeout(() => setWarning((w) => (w && w.at === at && w.text === text ? null : w)), 5000);
  };

  // ---- what is where
  const scr = m.screen || {};
  const folders = [];                                  // every folder node, in the menu's order (for the colours)
  (function walk(list) { for (const n of list) if (OPENS[n.kind]) { folders.push(n); if (n.kind === "folder") walk(n.items || []); } })(tree);
  const colourOf = (n) => PAGE_COLOURS[Math.max(0, folders.indexOf(n)) % PAGE_COLOURS.length];
  const entries = (function count(list) { return list.reduce((a, n) => a + (n.kind === "hold" || n.kind === "coop" || n.kind === "pmode" || n.kind === "mode" ? Math.max(1, (n.times || []).length) : n.kind === "timed" ? 1 : n.kind === "time" ? (m.flipper ? 1 : 0) : count(n.items || [])), 0); })(tree);
  const depthOf = (n) => { const p = pathOf(tree, n); return p ? p.length : 1; };
  const problems = m.problems || {};
  const fullOf = (n) => fullName(tree, pathOf(tree, n) || []);
  // a box's key: the Start menu box, a node of the tree, or one of the entries PAD fills a folder with ({orig, of: its folder})
  const keyOf = (x) => (!x ? "" : x === "root" ? "root" : x.of ? fullOf(x.of) + "#" + x.orig : fullOf(x));
  // what a folder holds that a Timer can go on; "root" is the start menu's top level (Simon, 2026-12-18: the top level
  // is a level like any other)
  const holdsOf = (f) => (f === "root" ? tree : f.items || []);

  // ---- why a drop is refused ("" when it may go); to: "root" | "unused" | node, how: "inside" | "before" | "after"
  const whyNot = (to, how) => {
    if (!drag) return "";
    if (drag.kind === "timeroff") return "";
    if (DOCK(drag.kind)) return dragWhy(to);
    if (to === "unused") return drag.kind === "new" || drag.kind === "pad" ? "Only what is on the map can go to Not used." : "";
    if (to === "root") return "";
    const src = drag.kind === "node" || drag.kind === "unused" ? drag.node : null;
    if (src && drag.kind === "node" && (src === to || within(src, to))) return "A folder can't go inside itself.";
    if (how === "inside") {
      if (!OPENS[to.kind]) return "An entry can't hold anything. Drop it on a folder.";
    }
    return "";
  };
  // Simon (2026-12-15): the dock's Timer goes on an entry not set up yet or one of the game's modes
  const TIMER_START = [10, 5, 1];
  const timerWhy = (to) => {
    if (to === "unused") return "A timer goes on an entry on the map.";
    if (to === "root") return timedKids("root").length ? "" : "Nothing on the start menu's first screen can take a timer. Its entries have one already, or it holds only folders.";
    if (to.of) {
      if (to.kind !== "mode") return "Its folder sets these lengths. Click the ⏱ on the folder.";
      return (to.times || []).length ? `${to.name} already has a timer. Click its ⏱ to change it.` : "";
    }
    if (to.kind === "flipper") return "This folder has its lengths already. Click its ⏱ to change them.";
    if (OPENS[to.kind]) return timedKids(to).length ? "" : `Nothing in ${to.name} can take a timer. Its entries have one already, or it holds only folders.`;
    if (to.kind === "time") return "A Flipper Techniques length is a time already. Pick its minutes on its box.";
    if (!TIMED[to.kind]) return "A timer goes on an entry or a game mode.";
    return (to.times || []).length ? `${to.name} already has a timer. Click its ⏱ to change it.` : "";
  };
  // Simon (2026-12-15: "We should perhaps ask questions if the user wants to auto change a state"): a timer let go on a
  // folder (or on the Start menu box) asks whether every entry in it that has none should get one (a folder itself
  // has no timer)
  const timedKids = (f) => (f !== "root" && f.kind === "modes" ? (filledKids(f, m) || []).filter((g) => !(g.times || []).length)
    : holdsOf(f).filter((n) => TIMED[n.kind] && !(n.times || []).length));
  const [ask, setAsk] = useState(null);             // { kind: "timer" | "offflip", node }
  // a timer dragged off its box: taken off (Flipper Techniques' lengths are its entries - asked first)
  const offTimer = (who) => ({ start: () => setDrag({ kind: "timeroff", ...who }), end: () => { setDrag(null); setOver(null); } });
  const takeTimerOff = (d) => {
    if (d.gen) return edit2(d.gen.of, (_t, x) => { x.times = { ...(x.times || {}) }; delete x.times[d.gen.orig]; if (!Object.keys(x.times).length) delete x.times; return null; });
    if (d.node.kind === "flipper") return setAsk({ kind: "offflip", node: d.node });
    return edit2(d.node, (_t, x) => { delete x.times; return x; });
  };
  const putTimer = (to) => {
    const why = timerWhy(to);
    if (why) { warn(typeof to === "string" ? to : keyOf(to), why); return; }
    if (to === "root" || (OPENS[to.kind] && !to.of)) { setAsk({ kind: "timer", node: to }); return; }
    if (to.of) edit2(to.of, (_t, x) => { x.times = { ...(x.times || {}), [to.orig]: TIMER_START }; return null; });
    else edit2(to, (_t, x) => { x.times = TIMER_START; return x; });
    setTimerOpen(keyOf(to));
  };
  const timeThemAll = (f) => {                       // the question's yes: every entry in f without a timer gets one
    if (f === "root") {
      const next = copy(tree);
      for (const n of next) if (TIMED[n.kind] && !(n.times || []).length) n.times = TIMER_START;
      return commit(next, null);
    }
    if (f.kind === "modes") return edit2(f, (_t, x) => { x.times = { ...(x.times || {}) }; for (const g of timedKids(f)) x.times[g.orig] = TIMER_START; return x; });
    return edit2(f, (_t, x) => { for (const n of x.items || []) if (TIMED[n.kind] && !(n.times || []).length) n.times = TIMER_START; return x; });
  };
  // Simon (2026-12-15: "a draggable "Add Help Text" docked item, when dragged to a folder it becomes a small attached
  // lozenge below the folder which can be clicked in and the text edited ... a similar look and feel with alternate text
  // (but differentiate somehow because both might exist)"): the dock's two text items, dropped on a box
  const LOZ = { addalt: "alt" };   // Simon (2026-12-18): one help text, the two lines (the old help line folded in)
  const hasLoz = (x, what) => (what === "help" ? !!x.help : (x.phrases || []).length > 0);
  const lozWhy = (to, what) => {
    const word = "help text";
    if (typeof to === "string") return `Drop it on a folder or an entry to give it ${word}.`;
    if (!(what === "help" ? edits.canHelp(to) : edits.canPhrase(to))) return `${to.name} can't have ${word}.`;
    return "";                                       // one it has already: its editor opens (putLoz)
  };
  const putLoz = (to, what) => {
    const why = lozWhy(to, what);
    if (why) { warn(typeof to === "string" ? to : keyOf(to), why); return; }
    setLoz({ key: keyOf(to), what });                 // an empty lozenge, open to type in (left empty, it goes)
  };
  // Simon (2026-12-15: "add the BACK button as a dock item"): dropped on a folder (or on the Start menu box) that level
  // ends with a BACK step - the folder's style Step through with BACK (pad_mode_runtime.c frame_backs)
  const backWhy = (to) => {
    const menu = (m.options || {}).style || "step";
    const has = (st, name) => (st === "list" ? `${name} is a List, which always ends with a BACK row.` : `${name} already ends with a BACK step.`);
    if (to === "root") {
      const st = (m.options || {}).top_style || menu;
      return st === "step" ? "" : has(st, "The start menu");
    }
    if (!to || typeof to === "string" || !OPENS[to.kind] || to.of) return "A back step goes on a folder. Drop it on a folder.";
    const st = to.style || menu;
    return st === "step" ? "" : has(st, to.name);
  };
  const putBack = (to) => {
    const why = backWhy(to);
    if (why) { warn(typeof to === "string" ? to : keyOf(to), why); return; }
    if (to === "root") setOpts({ top_style: "back" });
    else edit2(to, (_t, x) => { x.style = "back"; return x; });
  };
  const DOCK = (k) => k === "timer" || k === "addback" || !!LOZ[k];   // the dock's items dropped on a box
  const dragWhy = (to) => (drag.kind === "timer" ? timerWhy(to) : drag.kind === "addback" ? backWhy(to) : LOZ[drag.kind] ? lozWhy(to, LOZ[drag.kind]) : "");
  const dragPut = (to) => (drag.kind === "timer" ? putTimer(to) : drag.kind === "addback" ? putBack(to) : putLoz(to, LOZ[drag.kind]));
  // a change made on a copy of the tree: fn(copy, node-in-copy) -> the node to flash
  const edit2 = (node, fn) => { const next = copy(tree); const n = node ? atPath(next, pathOf(tree, node)) : null; const out = fn(next, n); commit(next, out); return out; };
  const fresh = (word, list) => { const names = new Set(list.map((n) => n.name)); for (let k = 1; ; k++) { const n = k === 1 ? word : `${word} ${k}`; if (!names.has(n)) return n; } };
  const drop = (to, how) => {
    if (drag.kind === "timeroff") { if (to !== drag.node) takeTimerOff(drag); return; }
    if (DOCK(drag.kind)) { dragPut(to); return; }
    const why = whyNot(to, how);
    if (why) { warn(typeof to === "string" ? to : fullOf(to), why); return; }
    if (to === "unused") return toUnused();
    const next = copy(tree);
    let moved, nu;
    if (drag.kind === "unused") {
      nu = unused.filter((x) => !(drag.members || [drag.node]).includes(x));   // (a sub panel's title: all it holds)
      moved = copy(drag.node);
      (moved.items || []).forEach((x) => delete x.auto);
      delete moved.auto;                               // Simon (2026-12-22): PAD's docked GAME MODES is the owner's now
    } else if (drag.kind === "node") {
      moved = atPath(next, pathOf(tree, drag.node));
      const f = find(next, moved); f.list.splice(f.i, 1);
    } else moved = null;
    const target = to === "root" ? null : atPath(next, pathOf(tree, to));
    const listOf = target ? (how === "inside" ? target.items : find(next, target).list) : next;
    if (!moved) moved = { name: fresh(drag.what === "folder" ? "NEW FOLDER" : "NEW ENTRY", listOf), kind: drag.what, items: [] };
    // Simon (2026-12-17): no "Menu" style - a new folder starts as the folder it goes in (the top: the start menu's)
    if (OPENS[moved.kind] && !moved.style) {
      const inner = how === "inside" && target ? target : target ? find(next, target).parent : null;
      moved.style = (inner && inner.style) || (m.options || {}).top_style || (m.options || {}).style || "step";
    }
    if (!target) next.push(moved);
    else if (how === "inside") target.items.push(moved);
    else { const g = find(next, target); g.list.splice(how === "before" ? g.i : g.i + 1, 0, moved); }
    commit(next, moved, nu);
    pickIn(next, moved);
    if (drag.kind === "new") setEdit(moved);
  };
  // onto Not used: a box off the map, with all it holds
  const [docked, setDocked] = useState([]);
  const dockedTimer = useRef(0);
  const toUnused = (d = drag) => { if (d.kind === "node") remove(d.node); };
  const forget = (x) => commit(copy(tree), null, unused.filter((u) => u !== x));    // gone for good
  // Simon (2026-12-14): × takes a box off the map into Not used (dormant, to put back), as the Service menu map does
  const remove = (node) => {
    const next = copy(tree);
    const n = atPath(next, pathOf(tree, node));
    const f = find(next, n); f.list.splice(f.i, 1);
    const off = loose([n]);
    commit(next, null, [...unused.filter((u) => !u.auto), ...off, ...unused.filter((u) => u.auto)]);
    const keys = [...new Set(off.map((x) => dockOf(x, scr)))];   // the sub panels it went to, shown for a moment
    setDocked(keys);
    clearTimeout(dockedTimer.current);
    dockedTimer.current = setTimeout(() => setDocked([]), 2500);
    if (keys.length) setTimeout(() => { const e = document.querySelector(".pm-dock .pm-sub-" + keys[0]); if (e) e.scrollIntoView({ block: "nearest", behavior: "smooth" }); }, 60);
  };
  const rename = (node, text) => {
    const name = nameOf(text, node.kind === "mode" || node.kind === "time" || node.kind === "pmode" ? 39 : lim.name);
    if (!name || name === node.name) return;
    edit2(node, (t, n) => { n.name = name; pickIn(t, n); return null; });
  };
  const setHelp = (node, text) => {
    const help = String(text || "").replace(/\|/g, " ").replace(/\s+/g, " ").trim().slice(0, lim.help || 90);
    if (help === (node.help || "")) return;
    edit2(node, (t, n) => { if (help) n.help = help; else delete n.help; pickIn(t, n); return null; });
  };

  // ---- where everything sits: the Start menu box on the left, each folder centred on what it holds; a column for each
  // level of folders (a folder at depth d sits in column d + 1), the entries on the right
  const widest = (xs, min, chrome) => Math.max(min, ...xs.map((x) => nameWidth(x) + chrome));
  const deepest = Math.max(1, ...folders.map(depthOf));
  const colW = [0, MAP.rootW + 110], colX = [0, 0];
  for (let d = 1; d <= deepest; d++) {
    // (Flipper Techniques' box also holds its timer chip)
    colW[d + 1] = Math.max(widest(folders.filter((f) => depthOf(f) === d).map((f) => f.name), MAP.sW, FOLDER_CHROME),
      widest(folders.filter((f) => depthOf(f) === d && f.kind === "flipper").map((f) => f.name), MAP.sW, FOLDER_CHROME + 90));
    colX[d + 1] = colX[d] + colW[d] + COL_GAP;
  }
  const colOf = (n) => depthOf(n) + 1;
  const tileX = colX[deepest + 1] + colW[deepest + 1] + COL_GAP;
  const tiles = [], nodes = [], lines = [];
  let y = 0;
  // the lozenges under a box (its alternative text, then its help text), each LOZ_H tall
  const lozOf = (x) => ["alt", "help"].filter((w) => hasLoz(x, w) || (loz && loz.what === w && loz.key === keyOf(x)));
  const putList = (list, parent, colour) => {
    for (const n of list) {
      if (OPENS[n.kind]) {
        const top = y, c = colourOf(n);
        const kids = filledKids(n, m);
        if (kids) {
          kids.forEach((g, k) => { tiles.push({ id: fullOf(n) + "#" + k, gen: g, y, parent: n, c }); y += MAP.row + lozOf(g).length * LOZ_H; });
        } else putList(n.items || [], n, c);
        if (y === top) y += MAP.row;
        const at = top + (y - top - (MAP.row - MAP.tileH)) / 2 - MAP.pageH / 2;
        const under = lozOf(n).length * LOZ_H;           // room for the folder's own lozenges before the next box
        if (under && y < at + NODE_H + LOZ_GAP + under + 6) y = at + NODE_H + LOZ_GAP + under + 6;
        nodes.push({ node: n, y: at, parent, c, top, bottom: y });
        if (!parent) y += MAP.groupGap / 2;
      } else { tiles.push({ id: fullOf(n), node: n, y, parent, c: colour }); y += MAP.row + lozOf(n).length * LOZ_H; }
    }
  };
  putList(tree, null, null);
  if (y === 0) y += MAP.row;
  // near the top of the map (as Machine Settings on the Service menu map), whatever its folders hold
  const rootY = Math.max(0, Math.min((y - (MAP.row - MAP.tileH)) / 2 - MAP.pageH / 2, 140));
  const H = Math.max(y, 90);
  // each entry's box as wide as the longest name in the column needs (as on the Service menu map)
  // Simon (2026-12-22): room for the name beside its drop-downs (92 px each, playopts.css .pm-coop-pick) - STANDARD and
  // CHALLENGE were squeezed out of boxes no wider than a plain entry's
  const picksOf = (n) => (n.kind === "coop" ? (n.game === "comp" ? 1 : 2) : n.kind === "time" ? 2 : n.kind === "hold" ? 1 : 0);
  const tW = tiles.reduce((w, t) => { const n = t.gen || t.node; return Math.max(w, widest([n.name], 0, TILE_CHROME + 97 * picksOf(n))); }, MAP.tW);
  const W = tileX + tW + 4;
  const [fitRef, fit] = useFit(W);
  const nodeAt = new Map(nodes.map((q) => [q.node, q]));
  const outOf = (parent) => (parent ? [colX[colOf(parent)] + colW[colOf(parent)], nodeAt.get(parent).y + MAP.pageH / 2]
    : [colX[1] + colW[1], rootY + MAP.pageH / 2]);                    // the top level hangs from the Start menu box
  for (const q of nodes) lines.push({ key: "w" + fullOf(q.node), from: outOf(q.parent), x: colX[colOf(q.node)], y: q.y + MAP.pageH / 2, c: q.c, node: q.node, parent: q.parent });
  for (const t of tiles) lines.push({ key: "t" + t.id, from: outOf(t.parent), x: tileX, y: t.y + MAP.tileH / 2, c: t.parent ? t.c : ROOT_COLOUR, node: t.node, parent: t.parent });
  // Simon (2026-12-18: "the whole tree is highlighted.. it shouldn't be"): the hovered box's own line and the lines up
  // to the start menu, and for a folder the lines to all it holds (the Start menu box holds everything)
  const hotLines = new Set();
  if (hot && !drag) {
    const up = (n) => { for (let p = n; p; p = (find(tree, p) || {}).parent) hotLines.add("w" + fullOf(p)); };
    if (hot === "root") lines.forEach((l) => hotLines.add(l.key));
    else if (hot.gen) {                                  // a box PAD fills: its own line and up, as an entry's
      hotLines.add("t" + hot.gen.id);
      up(hot.gen.parent);
    } else {
      const h = hot.node;
      const line = lines.find((l) => l.node === h);
      if (line) hotLines.add(line.key);
      up((find(tree, h) || {}).parent);
      if (OPENS[h.kind]) lines.forEach((l) => { if (l.parent && (l.parent === h || within(h, l.parent))) hotLines.add(l.key); });
    }
  }
  const hoverOn = (what) => ({
    onMouseEnter: () => { clearTimeout(hoverTimer); hoverTimer = setTimeout(() => setHot(what), HOVER_IN_MS); },
    onMouseLeave: () => { clearTimeout(hoverTimer); hoverTimer = setTimeout(() => setHot(null), HOVER_OUT_MS); },
  });
  const wire = (l, more) => {
    const [x1, y1] = l.from; const mx = (x1 + l.x) / 2;
    return html`<path key=${(more ? "h" : "") + l.key} class=${cx("mm-wire", flash && l.node === flash && "lit", more)} stroke=${l.c} style=${{ color: l.c }}
      d=${`M${x1},${y1} C${mx},${y1} ${mx},${l.y} ${l.x},${l.y}`} />`;
  };

  // ---- the machine screen follows the picked box
  // a picked box: the Start menu box ("root"), a node of the tree, or one of the entries PAD fills a folder with
  function setSel(x) { selKey.current = x ? keyOf(x) : ""; setSelNow(x); }
  function pickIn(t, n) { selKey.current = fullName(t, pathOf(t, n) || []); setSelNow(n); }   // a box of a new layout
  const isSel = (x) => !!selKey.current && selKey.current === keyOf(x);
  // a step made on the screen picks what it shows; a box clicked on the map stays picked while the screen opens it
  // (a folder clicked shows its first entry on the screen, the folder keeps the outline)
  const onShow = (cur) => {
    if (Date.now() - mapPick.current < 400) return;
    if (cur.of ? find(tree, cur.of) : find(tree, cur)) setSel(cur);
  };
  useEffect(() => {                                   // after a change: the same box in the new layout
    const was = selKey.current;
    if (!was || was === "root") {
      // Simon (2026-12-18: "I changed the team play to list but ... the preview ... was unaffected"): with nothing
      // picked, the open folders are found again by name in the new layout, so a change to them (a folder's style)
      // shows at once
      setNav((nv) => {
        let list = tree;
        const folders = [];
        for (const f of nv.folders) {
          const again = (list || []).find((x) => x.name === f.name && x.kind === f.kind);
          if (!again) return { folders: [], i: 0 };
          folders.push(again);
          list = again.items || [];
        }
        return folders.every((f, k) => f === nv.folders[k]) ? nv : { ...nv, folders };
      });
      return;
    }
    let again = null;
    (function walk(list) { for (const n of list) { if (fullOf(n) === was) again = n; const k = filledKids(n, m); if (k) for (const g of k) if (keyOf(g) === was) again = g; walk(n.items || []); } })(tree);
    // (a picked folder that was open on the screen stays open, in its new style)
    // Simon (2026-12-23: "Doesn't seem to work here"): ⇄ SWAP TEXT switched on shows the folder closed, where PRESS ACTION is
    const closed = showClosed.current;
    showClosed.current = false;
    const wasOpen = !closed && again && OPENS[again.kind] && nav.folders.length && nav.folders[nav.folders.length - 1].name === again.name;
    if (again) show(again, true, !wasOpen); else { setSel(null); setNav({ folders: [], i: 0 }); }
  }, [tree]);
  // Simon (2026-12-14: "I don't see the lists in the preview?"): a folder clicked on the map opens on the screen, so its
  // list (or its first step) shows; an entry shows picked in its folder
  const show = (x, quiet, keep) => {
    mapPick.current = Date.now();
    setSel(x);
    if (x === "root") { setNav({ folders: [], i: 0 }); if (!quiet) jumpTo(".pm-hero"); return; }
    const node = x.of || x;
    const p = pathOf(tree, node);
    if (!p) return;
    const fs = p.slice(0, -1).map((_, j) => atPath(tree, p.slice(0, j + 1)));
    if (x.of) setNav({ folders: [...fs, x.of], i: Math.max(0, kidsOf(x.of, m).indexOf(x)) });
    else if (OPENS[x.kind] && !keep) setNav({ folders: [...fs, x], i: 0 });
    else {
      const parentList = (fs.length ? kidsOf(fs[fs.length - 1], m) : tree).filter(previewed);
      const i = parentList.indexOf(node);
      if (i >= 0) setNav({ folders: fs, i });
    }
    if (!quiet) jumpTo(".pm-hero");
  };
  // Simon (2026-12-14): "We can't edit names etc.. like we can in the service menu" - a name or help line changed on the
  // map or on the screen; a game mode's name and an entry's help kept on its folder by the entry's own name
  const renameGen = (g, text) => {
    const name = String(text || "").replace(/[/|]/g, " ").split(/\s+/).filter(Boolean).join(" ").toUpperCase().slice(0, 39);
    edit2(g.of, (_t, n) => { n.names = { ...(n.names || {}) }; if (!name || name === g.orig) delete n.names[g.orig]; else n.names[g.orig] = name; return null; });
  };
  const helpGen = (g, text) => {
    const help = String(text || "").replace(/\|/g, " ").replace(/\s+/g, " ").trim().slice(0, lim.help || 90);
    edit2(g.of, (_t, n) => { n.helps = { ...(n.helps || {}) }; if (help) n.helps[g.orig] = help; else delete n.helps[g.orig]; return null; });
  };
  const BOX_KINDS = ["folder", "hold", "coop", "pmode", "mode", "time", "timed"];
  const edits = {
    setOpts, optsNow,
    canName: (c) => !!c && !c.len && (c.kind === "mode" || (!c.of && BOX_KINDS.includes(c.kind))),
    canHelp: (c) => !!c && !c.len && (c.of ? true : BOX_KINDS.includes(c.kind)),
    rename: (c, _f, v) => (c.of ? renameGen(c, v) : rename(c, v)),
    help: (c, _f, v) => (c.of ? helpGen(c, v) : setHelp(c, v)),
    // Simon (2026-12-15): the phrases a name line swaps with, and a folder's own helper text
    canPhrase: (c) => !!c && !c.len && (c.of ? true : BOX_KINDS.includes(c.kind)),
    phrases: (c, list, secs) => (c.of
      ? edit2(c.of, (_t, n) => {
        n.entry_phrases = { ...(n.entry_phrases || {}) }; n.entry_phrase_secs = { ...(n.entry_phrase_secs || {}) };
        if (list.length) { n.entry_phrases[c.orig] = list; n.entry_phrase_secs[c.orig] = secs; }
        else { delete n.entry_phrases[c.orig]; delete n.entry_phrase_secs[c.orig]; }
        if (!Object.keys(n.entry_phrases).length) { delete n.entry_phrases; delete n.entry_phrase_secs; }
        return null;
      })
      : edit2(c, (t, n) => { if (list.length) { n.phrases = list; n.phrase_secs = secs; } else { delete n.phrases; delete n.phrase_secs; } pickIn(t, n); return null; })),
    words: (folder, k, v) => {
      const most = Object.fromEntries(((m.screen || {}).word_list || []).map(([kk, _w, n]) => [kk, n]));
      const t = String(v || "").replace(/\|/g, " ").toUpperCase().trim().slice(0, most[k] || 60);
      if (!folder || !find(tree, folder)) return setOpts({ words: { ...(optsNow().words || {}), [k]: t } });
      return edit2(folder, (_t, n) => { n.words = { ...(n.words || {}) }; if (t) n.words[k] = t; else delete n.words[k]; if (!Object.keys(n.words).length) delete n.words; return null; });
    },
  };

  // ---- drag and drop
  const howAt = (e, node) => {
    const r = e.currentTarget.getBoundingClientRect();
    const at = (e.clientY - r.top) / r.height;
    if (OPENS[node.kind] && at >= 0.3 && at <= 0.7) return "inside";
    return at < 0.5 ? "before" : "after";
  };
  const target = (to) => ({
    onDragOver: (e) => {
      if (!drag) return;
      e.preventDefault(); e.stopPropagation();
      const how = typeof to === "string" ? "inside" : howAt(e, to);
      const bad = !!whyNot(to, how);
      if (!over || over.to !== to || over.how !== how || over.bad !== bad) setOver({ to, how, bad });
    },
    // Simon (2026-12-14: "there is a small amount of flicker"): crossing the box's own name or icon is no leaving
    // the map itself clears it when the pointer leaves the map (between two boxes the map sets the next one at once)
    onDragLeave: (e) => { if (!e.relatedTarget || !(e.relatedTarget.closest && e.relatedTarget.closest(".pm-board .mm"))) setOver(null); },
    onDrop: (e) => { e.preventDefault(); e.stopPropagation(); if (drag) drop(to, typeof to === "string" ? "inside" : howAt(e, to)); setDrag(null); setOver(null); },
  });
  const ring = (to) => {
    const at = typeof to === "string" ? to : fullOf(to);
    if (warning && warning.at === at && Date.now() - warning.n < 1400) return "deny";
    if (!drag) return "";
    if (drag.kind === "timeroff") return "";
    if (DOCK(drag.kind) && over && over.to === to) return over.bad ? "deny-over" : "over";
    if (LOZ[drag.kind] || drag.kind === "addback") return dragWhy(to) ? "full" : "can";
    if (over && over.to === to) return over.bad ? "deny-over" : over.how === "before" ? "over-before" : over.how === "after" ? "over-after" : "over";
    return !whyNot(to, "inside") || (typeof to !== "string" && !whyNot(to, "before")) ? "can" : "full";
  };
  // Simon (2026-12-14: "if I drag "add a folder" to a folder in the tree it places it as a root folder"): let go on the
  // map's empty space, it goes into the branch under the pointer - the deepest folder to the left of the pointer whose
  // part of the map (it and all it holds) the pointer is beside - else at the end of the start menu
  // ... and a box's top and bottom zones reach NEAR px past its border, so the gap between two boxes is one box's or
  // the other's, never a dead strip where the target jumps away and back
  const NEAR = 10;
  const nearBox = (x, yy) => {
    let best = null;
    const look = (node, bx, by, bw, bh) => {
      if (x < bx || x > bx + bw || yy < by - NEAR || yy > by + bh + NEAR) return;
      const d = yy < by ? by - yy : yy > by + bh ? yy - by - bh : 0;
      if (!best || d < best.d) best = { to: node, how: yy < by + bh / 2 ? "before" : "after", d, inBox: d === 0 };
    };
    for (const q of nodes) look(q.node, colX[colOf(q.node)], q.y, colW[colOf(q.node)], MAP.pageH);
    for (const t of tiles) if (t.node) look(t.node, tileX, t.y, tW, MAP.tileH);
    return best && !best.inBox ? best : null;
  };
  const spaceAt = (x, yy) => {
    const mine = drag && drag.kind === "node" ? drag.node : null;
    let best = null;
    for (const q of nodes) {
      const d = depthOf(q.node);
      if (x < colX[d + 1] || yy < q.top - MAP.row / 2 || yy >= q.bottom + MAP.row / 2) continue;
      if (FILLED[q.node.kind] || (mine && (mine === q.node || within(mine, q.node)))) continue;
      if (!best || d > depthOf(best)) best = q.node;
    }
    return best || "root";
  };
  // Simon (2026-12-14: "Can we "enhance" the effect a little so it is a little more obvious to the user?"): while
  // something is dragged, a label beside the box it would land by says where it goes - inside it, above it or below
  // it, or at the end of the start menu - or, in red, why it can't go there
  const dropTag = () => {
    if (!drag || !over) return null;
    const to = over.to;
    let x, ty, name;
    if (to === "root") { x = 0; ty = rootY - 30; name = "the start menu"; }
    else {
      const q = nodeAt.get(to);
      const t = q ? null : tiles.find((tt) => tt.node === to || tt.gen === to);
      if (!q && !t) return null;
      x = q ? colX[colOf(to)] : tileX;
      ty = (q ? q.y : t.y) + (over.how === "after" && !DOCK(drag.kind) ? (q ? MAP.pageH : MAP.tileH) + 8 : -30);
      name = to.name;
    }
    const at = { left: Math.max(0, x) + "px", top: Math.max(0, ty) + "px" };
    const atEnd = { left: Math.max(0, x + tW) + "px", top: Math.max(0, ty) + "px" };
    const why = over.bad ? whyNot(to, over.how) : "";
    if (drag.kind === "timeroff") return html`<div class="pm-drop-tag inside" style=${at}>⏱ Let go to take the timer off</div>`;
    if (drag.kind === "addback" && !why) return html`<div class="pm-drop-tag inside" style=${at}>↩ ${to === "root" ? "The start menu" : name} ends with a BACK step</div>`;
    if (LOZ[drag.kind] && !why) {
      const had = to && typeof to === "object" && hasLoz(to, LOZ[drag.kind]);
      return html`<div class="pm-drop-tag inside end" style=${atEnd}>${drag.kind === "addhelp"
        ? (had ? "Change " + name + "'s help text" : "Give " + name + " help text")
        : (had ? "Change " + name + "'s alternative text" : "Give " + name + " alternative text")}</div>`;
    }
    if (drag.kind === "timer" && !why && (to === "root" || OPENS[to.kind])) {
      return html`<div class="pm-drop-tag inside" style=${at}>⏱ Give the entries in ${name} a timer…</div>`;
    }
    if (drag.kind === "timer" && !why) return html`<div class="pm-drop-tag inside end" style=${atEnd}>⏱ Give ${name} a timer</div>`;
    const text = why || (to === "root" ? "At the end of the start menu"
      : over.how === "inside" ? `Inside ${name}`
      : `${over.how === "before" ? "Above" : "Below"} ${name}${depthOf(to) === 1 ? ", on the start menu itself" : ""}`);
    const end = to !== "root" && !nodeAt.get(to);         // an entry's label ends at the box's right edge
    return html`<div class=${cx("pm-drop-tag", why && "bad", over.how, end && "end")} style=${end ? atEnd : at}>
      ${why ? "✕ " : over.how === "inside" ? "↳ " : over.how === "before" ? "↑ " : over.how === "after" ? "↓ " : "→ "}${text}</div>`;
  };
  const grab = (what) => ({
    onDragStart: (e) => { e.dataTransfer.setData("text/plain", "x"); setDrag(what); },
    onDragEnd: () => { setDrag(null); setOver(null); },
  });
  const nameEl = (n, pre) => html`<${MapName} tip="Click to rename it." value=${n.name} placeholder=${n.name} max=${n.kind === "mode" || n.kind === "time" || n.kind === "pmode" ? 39 : lim.name} editing=${edit === n}
    onEdit=${(on) => setEdit(on ? n : null)} onSave=${(v) => rename(n, v)} />${pre}`;

  // one entry in Not used
  const onMap = [];
  (function walk(list) { for (const n of list) { onMap.push(n); walk(n.items || []); } })(tree);
  const dockTile = (u, key) => {
    const twice = [...unused, ...onMap].filter((x) => playsKey(x) === playsKey(u)).length > 1;
    return html`<div key=${key} data-pm-off=${JSON.stringify(u)} class=${cx("mm-tile in-off", placeOf(u, m) && "pm-off-link")} draggable=${true} style=${{ "--pc": OFF_COLOUR }}
        title=${(u.kind === "coop" && scr.topper_game && u.game === scr.topper_game ? "The game lists this challenge only with a topper fitted. Drag it onto the map to list it on this card."
          : needsIn(u, m) ? `${NEEDS[needsIn(u, m)]}. You can still drag it onto the map to have it ready.`
          : u.kind === "folder" ? "Your folder, with its own text. Drag it onto the map to use it again."
          : isTourney(u, scr) ? "The Split Flipper Battle's tournament, left off the start menu. Drag it onto the map to use it."
          : u.kind === "timed" ? "A timed game, left off the start menu. Drag it onto the map to use it."
          : u.kind === "mode" ? "One of the game's own modes, left off the card. Drag it onto the map to use it again."
          : "An entry. Drag it onto the map to use it again.") + placeTip(u, m)}
        onClick=${() => showPlace(u, m)}
        ...${grab({ kind: "unused", node: u })}>
      ${boxIcon(u)}
      <span class="mm-name">${u.name}</span>
      ${u.kind === "folder" || u.kind === "hold" || (twice && !u.auto) ? html`<button type="button" class="mm-x" onClick=${(e) => { e.stopPropagation(); forget(u); }}
        title="Delete it. Undo puts it back.">×</button>` : null}
    </div>`;
  };
  const coopOn = !!scr.coop_on;
  // Simon (2026-12-16): what an entry plays, picked on its box (an entry that plays a game has no timer)
  const setPlays = (n, v) => edit2(n, (_t, x) => {
    const wasDefault = x.kind === "time" && x.name === minutesWords(x.minutes);
    // Simon (2026-12-20): an entry may play Flipper Techniques for a length too (kind "time", its minutes)
    if (String(v).startsWith("ftq:")) {
      const mins = Number(String(v).slice(4)) || 10;
      if (x.kind !== "time" || wasDefault) x.name = minutesWords(mins);
      x.kind = "time"; x.minutes = mins; delete x.game; delete x.coop_style; delete x.times;
    } else if (v) { x.kind = "coop"; x.game = v; x.coop_style = v === "comp" ? "normal" : x.coop_style || (GAME_OWN(v) ? "normal" : "ask"); delete x.minutes; }
    else { x.kind = "hold"; delete x.game; delete x.coop_style; delete x.minutes; }
    // a new entry not named yet takes the game's name
    if (x.kind === "coop" && /^NEW ENTRY( \d+)?$/.test(x.name)) x.name = nameOf(playsWord(x, scr), lim.name) || x.name;
    if (wasDefault && x.kind !== "time") x.name = "NEW ENTRY";
    return null;
  });
  // the lozenges under a box: alternative text (orange ⟳, each phrase with its seconds) and help text (blue ?);
  // click one to edit it, × takes it off
  const lozEls = (x, left, top, w) => lozOf(x).map((what, k) => {
    const key = keyOf(x), open = loz && loz.key === key && loz.what === what;
    // Simon (2026-12-18): the help text's lines, in the help look (its old "alternative text" orange is gone)
    const text = what === "alt" ? (x.phrases || []).join("  ·  ") : x.help || "";
    return html`<div key=${"z" + what + key} class=${cx("pm-loz", "pm-loz-help", open && "on")}
        style=${{ left: left + "px", top: top + k * LOZ_H + "px", width: w + "px" }}
        title=${(what === "alt" ? "Help text. On a Step screen the name takes turns with these lines, each for its own time. In a List they fill the help box.\n"
          : "Help text, in small letters on the machine.\n") + text + "\nClick to change it."}
        onClick=${(e) => { e.stopPropagation(); setLoz(open ? null : { key, what }); }}>
      <span class="pm-loz-i">?</span>
      <span class="pm-loz-t">${text || "No help text yet"}</span>
      <button type="button" class="mm-x" title="Take the help text off"
        onClick=${(e) => { e.stopPropagation(); setLoz(null); if (what === "alt") edits.phrases(x, [], []); else edits.help(x, null, ""); }}>×</button>
    </div>`;
  });
  // the open lozenge's editor, under it on the map
  const lozPop = () => {
    if (!loz) return null;
    let x = null, left = 0, top = 0;
    for (const q of nodes) if (keyOf(q.node) === loz.key) { x = q.node; left = colX[colOf(q.node)] + 14; top = q.y + NODE_H + LOZ_GAP; }
    for (const t of tiles) if (keyOf(t.gen || t.node) === loz.key) { x = t.gen || t.node; left = tileX + 14; top = t.y + MAP.tileH + LOZ_GAP; }
    if (!x) return null;
    top += (lozOf(x).indexOf(loz.what) + 1) * LOZ_H + 2;
    return html`<div class="pm-loz-pop" style=${{ left: Math.max(0, Math.min(left * fit, W * fit - 460)) + "px", top: top * fit + "px" }}
        onClick=${(e) => e.stopPropagation()} onMouseDown=${(e) => e.stopPropagation()}>
      ${loz.what === "alt"
        ? html`<${PhraseBox} sel=${x} max=${x.kind === "mode" || x.kind === "time" || x.kind === "pmode" ? 39 : lim.name || 32} most=${scr.phrases_max || 2}
            swaps=${scr.swaps || [2, 3, 4, 5, 6, 7, 8, 9, 10]} gap=${scr.phrase_gap_ms || 500}
            onRename=${(v) => edits.rename(x, null, v)} onSave=${(list, secs) => edits.phrases(x, list, secs)} />`
        : html`<${HelpLine} sel=${x} max=${lim.help || 90} room=${scr.hint_room || 42}
            startOpen=${!x.help} onSave=${(v) => edits.help(x, null, v)} />`}
      <div class="row"><${Button} size="sm" onClick=${() => setLoz(null)}>Done<//></div>
    </div>`;
  };
  const askName = ask && ask.node === "root" ? "the start menu" : ask && ask.node.name;
  const askEl = !ask ? null : ask.kind === "timer" ? html`<${Modal} title=${`Give the entries in ${askName} a timer?`} onClose=${() => setAsk(null)}
      footer=${html`<${Button} kind="ghost" onClick=${() => setAsk(null)}>Cancel<//>
        <${Button} kind="primary" onClick=${() => { const f = ask.node; setAsk(null); timeThemAll(f); }}>Give them a timer<//>`}>
      <p>${ask.node === "root" ? "The start menu has no timer of its own." : "A folder has no timer of its own."} The timer goes on what it plays.</p>
      <p>These entries in <b>${askName}</b> get one, starting at 10, 5 and 1 minutes:</p>
      <ul class="mm-hit">${timedKids(ask.node).map((n) => html`<li key=${n.orig || n.name}><b>${n.name}</b></li>`)}</ul>
      <p class="small muted">Change each one's lengths on its ⏱ afterwards.</p>
    <//>` : html`<${Modal} title=${`Take these lengths off?`} onClose=${() => setAsk(null)}
      footer=${html`<${Button} kind="ghost" onClick=${() => setAsk(null)}>Cancel<//>
        <${Button} kind="primary" onClick=${() => { const n = ask.node; setAsk(null); remove(n); }}>Move it to Not used<//>`}>
      <p>This folder's lengths are what the player picks. Without them it has nothing to play.</p>
      <p>Move the whole folder to Not used instead? It is left off the card until you put it back.</p>
    <//>`;
  const topStyle = (m.options || {}).top_style || (m.options || {}).style || "step";
  const countOf = (n) => kidsOf(n, m).filter((x) => !x.kind || listed(x, m)).length;
  const showExample = () => { remember(); call("attractmenu.set_practice_layout", true); };
  return html`<div class="smt-host">
    <${StartMenuTips} project=${m.project} tips=${m.tips} own=${!!m.kept} onExample=${showExample} />
    ${askEl}
    <${Card} cls="sm-board-card pm-board" title="Arrange the menu" sub="Build the start menu your players will see."
      extra=${html`<div class="row sm-jump">
        <${Button} size="sm" onClick=${() => back("undo", "redo")} disabled=${!hist.undo.length}
          title=${hist.undo.length ? "Undo the last change (Ctrl+Z)" : "Nothing to undo yet"}>↶ Undo<//>
        <${Button} size="sm" onClick=${() => back("redo", "undo")} disabled=${!hist.redo.length}
          title=${hist.redo.length ? "Redo the change you undid (Ctrl+Y)" : "Nothing to redo"}>↷ Redo<//>
        <${Button} size="sm" work onClick=${() => call("attractmenu.save_layout")}
          title="Save this menu to a file, to use again or on another project.">Save layout…<//>
        <${Button} size="sm" onClick=${() => { const was = snap(); call("attractmenu.load_layout").then((ok) => ok && keep(was)); }}
          title="Load a menu saved before.">Load layout…<//>
        <${Button} cls="sm-jump-btn" onClick=${() => jumpTo(".pm-hero")}
          title="Show the menu as the player will see it.">See it on the machine ↓<//>
        <${Button} size="sm" kind="ghost" icon="refresh" onClick=${() => { remember(); call("attractmenu.set_practice_layout", false); }}
          title="The start menu as the game lists it, with what is switched on: Practice Mode's GAME MODES folder, Flipper Techniques and co-op. Everything else is in Not used.">Automatic layout<//>
        <${Button} size="sm" kind="ghost" icon="list" cls=${cx("pm-example-btn", m.example && "sm-example-on")}
          onClick=${showExample}
          title=${(m.example ? "The menu is laid out as the example now. It is only an example: arrange it for your own card before a Write.\n\n" : "")
            + "Puts an example menu on the map, with everything this game can have. It switches nothing on. Undo brings your own back."}>Example layout<//>
        <${Button} size="sm" kind="ghost" icon="x" onClick=${() => { remember(); call("attractmenu.clear_layout"); }}
          title=${"Take every folder and entry off the map. Undo puts them back."}>Clear<//>
      </div>`}>
      ${""/* Simon (2026-12-23: "condense the space used here and make the whole lot a bit clearer - there is just no call to
           action"): what to do, in four steps. A warning covers them for a moment, so it needs no room of its own */}
      <div class="pm-how">
        <ol class="pm-how-steps">
          <li><b>Add</b><span>Drag a folder or an entry from the panel on the right. Pick the game on a new entry's box.</span></li>
          <li><b>Move</b><span>Drag any box. Drop it on the edge of a box to go above or below it. Drop it on the middle of a folder to go inside.</span></li>
          <li><b>Change</b><span>Click a name to rename it. Click ⇄ SWAP TEXT on a folder to show the player extra help. It is off by default.${
            (m.options || {}).remind === false ? " Turn on Swap text in folders, in the Buttons box, first." : ""}</span></li>
          <li><b>Check</b><span>Click a box, then See it on the machine ↓.</span></li>
        </ol>
        <div class="pm-how-warn" aria-live="polite">${warning ? html`<div key=${warning.n} class="mm-warn" role="alert">⚠ ${warning.text}</div>` : null}</div>
      </div>
      <div class="mm-wrap">
        <div class="mm-scroll" ref=${fitRef}><div class="mm-fit" style=${{ width: W * fit + "px", height: H * fit + "px", position: "relative" }}><div class="mm" style=${{ width: W + "px", height: H + "px", transform: fit < 1 ? `scale(${fit})` : "", transformOrigin: "0 0" }}
            onDragLeave=${(e) => { if (!e.relatedTarget || !e.currentTarget.contains(e.relatedTarget)) setOver(null); }}
            onDragOver=${(e) => {
              if (!drag) return;
              e.preventDefault();
              const r = e.currentTarget.getBoundingClientRect();
              const near = nearBox((e.clientX - r.left) / fit, (e.clientY - r.top) / fit);
              const to = near ? near.to : spaceAt((e.clientX - r.left) / fit, (e.clientY - r.top) / fit);
              const how = near ? near.how : "inside";
              const bad = !!whyNot(to, how);
              if (!over || over.to !== to || over.how !== how || over.bad !== bad) setOver({ to, how, bad });
            }}
            onDrop=${(e) => {
              e.preventDefault();
              if (drag) {
                const r = e.currentTarget.getBoundingClientRect();
                const near = nearBox((e.clientX - r.left) / fit, (e.clientY - r.top) / fit);
                if (near) drop(near.to, near.how); else drop(spaceAt((e.clientX - r.left) / fit, (e.clientY - r.top) / fit), "inside");
              }
              setDrag(null); setOver(null);
            }}>
          <svg class="mm-wires" width=${W} height=${H} aria-hidden="true">
            ${lines.map((l) => wire(l, hotLines.size && !hotLines.has(l.key) ? "dim" : ""))}
          </svg>
          <svg class="mm-wires mm-hot" width=${W} height=${H} aria-hidden="true">
            ${lines.filter((l) => hotLines.has(l.key)).map((l) => wire(l, "hot"))}
          </svg>
          ${dropTag()}
          <div class=${cx("mm-node mm-root mm-r-machine pm-tk-root", ring("root"), isSel("root") && "pm-picked")} style=${{ left: "0px", top: rootY + "px", width: colW[1] + "px" }}
              title=${"The start menu. Players open it by holding both flipper buttons in attract. The boxes hanging from it are what the player steps through, top to bottom. Anything dropped here goes at the end."}
              onClick=${() => show("root")} ...${target("root")} ...${hoverOn("root")}>
            ${/* Simon (2026-12-17: "Put the burger icon on it, make the border bolder and lets line things up properly") */""}
            ${/* Simon (2026-12-17: "make it the same vertical height as the other please"): one line, as a folder's box */""}
            <span class="pm-tk-head"><${Icon} name="list" /><b>Start menu</b>
              <${BackTag} on=${topStyle === "back"} onOff=${() => setOpts({ top_style: "step" })} />
              <${StyleChip} value=${topStyle} top=${true} m=${m} onPick=${(v) => setOpts({ top_style: v })} />
              <span class="small mm-count" title="What it holds">${tree.filter((n) => listed(n, m)).length}</span>
              <${SvcLink} links=${linksOf("root", m)} /></span>
          </div>
          ${nodes.map((q) => {
            const n = q.node, d = depthOf(n), col = colOf(n), bad = problems[fullOf(n)];
            return html`<div key=${"p" + fullOf(n)} data-pm=${JSON.stringify(pathOf(tree, n))} draggable=${edit !== n}
                class=${cx("mm-node mm-page", d > 1 && "mm-sub", ring(n), flash === n && "flash", drag && drag.node === n && "dragging", isSel(n) && "pm-picked", bad && "pm-bad", !listed(n, m) && "pm-unlisted")}
                style=${{ left: colX[col] + "px", top: q.y + "px", width: colW[col] + "px", "--pc": q.c }}
                title=${bad || (!listed(n, m) ? notOnTip(n, m) || "It is empty, so the machine does not show it." : KIND_TIP[n.kind])}
                onClick=${() => show(n)} ...${grab({ kind: "node", node: n })} ...${target(n)} ...${hoverOn({ node: n })}>
              ${boxIcon(n)}
              ${nameEl(n)}
              ${n.kind === "flipper" ? html`<${TimeChip} times=${n.times && n.times.length ? n.times : [10, 5, 1]} dragOff=${offTimer({ node: n })}
                tip="The practice lengths in minutes. The player picks one on the machine."
                onSave=${(list) => edit2(n, (_t, x) => { if (list.length) x.times = list; else delete x.times; return null; })} />` : null}
              ${Object.keys(n.words || {}).length ? html`<span class="pm-chip pm-chip-help" title=${"This folder has its own button help. The folders inside it use it too, unless they have their own. Open the folder on the machine screen to change it."}>own help</span>` : null}
              <${BackTag} on=${n.style === "back"} onOff=${() => edit2(n, (_t, x) => { x.style = "step"; return null; })} />
              <${SvcLink} links=${linksOf(n, m)} />
              <${SwapChip} n=${n} m=${m} onPick=${(v) => (v ? (setSel(n), showClosed.current = true) : 0, edit2(n, (_t, x) => { if (v) x.alt = true; else delete x.alt; return null; }))} />
              ${n.kind === "folder" ? html`<${StartsChip} n=${n} m=${m} onPick=${(v) => edit2(n, (_t, x) => { if (v) x.start = v; else delete x.start; return null; })} />` : null}
              <${StyleChip} value=${n.style || (m.options || {}).style || "step"} m=${m}
                onPick=${(v) => edit2(n, (_t, x) => { if (v) x.style = v; else delete x.style; return null; })} />
              <span class="small mm-count" title="What it holds">${countOf(n)}</span>
              <button type="button" class="mm-x" onClick=${(e) => { e.stopPropagation(); remove(n); }}
                title="Move it, and all it holds, to Not used. It stays off the card until you put it back.">×</button>
            </div>`;
          })}
          ${tiles.map((t) => {
            const style = { left: tileX + "px", top: t.y + "px", width: tW + "px", "--pc": t.parent ? t.c : ROOT_COLOUR };
            const n = t.node, bad = problems[fullOf(n)];
            return html`<div key=${t.id} data-pm=${JSON.stringify(pathOf(tree, n))} draggable=${edit !== n}
                class=${cx("mm-tile", flash === n && "flash", drag && drag.node === n && "dragging", ring(n), isSel(n) && "pm-picked", bad && "pm-bad", needsOf(n, m) && "pm-unlisted")}
                style=${style} title=${bad || (needsOf(n, m) ? notOnTip(n, m) : n.kind !== "hold" ? boxTip(n, scr) : (n.times || []).length ? "A timed practice. The player picks a length and gets a ball save for it." : KIND_TIP.hold)}
                onClick=${() => show(n)} ...${grab({ kind: "node", node: n })} ...${target(n)} ...${hoverOn({ node: n })}>
              ${boxIcon(n)}
              ${nameEl(n)}
              ${n.kind === "coop" || n.kind === "hold" || n.kind === "time" ? html`<${PlaysPick} n=${n} scr=${scr} coopOn=${coopOn} flipperOn=${!!m.flipper} onPlays=${(v) => setPlays(n, v)}
                onStyle=${(v) => edit2(n, (_t, x) => { x.coop_style = v; return null; })} />` : null}
              ${(n.times || []).length ? html`<${TimeChip} times=${n.times} canClear dragOff=${offTimer({ node: n })} open=${timerOpen === keyOf(n)} onOpened=${() => setTimerOpen(null)}
                tip="A timed practice. The player picks a length and gets a ball save for it."
                onSave=${(list) => edit2(n, (_t, x) => { if (list.length) x.times = list; else delete x.times; return null; })} />` : null}
              <${SvcLink} links=${linksOf(n, m)} />
              <button type="button" class="mm-x" onClick=${(e) => { e.stopPropagation(); remove(n); }} title="Move it to Not used. It stays off the card until you put it back.">×</button>
            </div>`;
          })}
          ${nodes.map((q) => lozEls(q.node, colX[colOf(q.node)] + 14, q.y + NODE_H + LOZ_GAP, colW[colOf(q.node)] - 14))}
          ${tiles.map((t) => lozEls(t.gen || t.node, tileX + 14, t.y + MAP.tileH + LOZ_GAP, tW - 14))}
        </div>${lozPop()}</div></div>
        <div class="mm-side pm-dock" ...${target("unused")}>
          ${/* Simon (2026-12-15: "Lets reduce the panels (within reason) remove any text that can be"): one Add box, each
             item a small chip in two columns, what it does in its tooltip; Not used below it, the dock kept in view */""}
          <div class="mm-pool pm-add">
            <div class="mm-pool-hd"><b>Add</b> <span class="small muted" title=${`Entries used, of the most the machine can show.`}>${entries}/${lim.entries}</span></div>
            <div class="pm-add-grid">
              <div class=${cx("mm-node mm-new pm-new-folder pm-chipnew", drag && drag.kind === "new" && drag.what === "folder" && "dragging")} draggable=${true}
                  title="A new folder. Drop it on the middle of a folder to put it inside. Drop it on the top or bottom edge of a box to put it above or below."
                  ...${grab({ kind: "new", what: "folder" })}><${FolderIcon} /> Folder</div>
              <div class=${cx("mm-node mm-new pm-new-entry pm-chipnew", drag && drag.kind === "new" && drag.what === "hold" && "dragging")} draggable=${true}
                  title="A new entry. Drop it anywhere on the map. Then pick what it plays on its box: Standard, Competition, a challenge, or a co-op or team game."
                  ...${grab({ kind: "new", what: "hold" })}>+ Entry</div>
              <div class=${cx("mm-node mm-new pm-new-timer pm-chipnew", drag && drag.kind === "timer" && "dragging")} draggable=${true}
                  title="A timer. Drop it on an entry or a game mode. The player picks a length and gets a ball save for it. On a folder or the Start menu box, it asks to time the entries in it."
                  ...${grab({ kind: "timer" })}>⏱ Timer</div>
              <div class=${cx("mm-node mm-new pm-new-back pm-chipnew", drag && drag.kind === "addback" && "dragging")} draggable=${true}
                  title="A BACK step. Drop it on a folder shown as Step, or on the Start menu box. That level then ends with a step that goes back. The × on its BACK tag takes it off again."
                  ...${grab({ kind: "addback" })}>↩ BACK</div>
              <div class=${cx("mm-node mm-new pm-new-alt pm-chipnew", drag && drag.kind === "addalt" && "dragging")} draggable=${true}
                  title="Help text: up to 2 lines. Drop it on a box. On a Step screen its name takes turns with them. In a List they fill the help box. A folder's show at the top of its list."
                  ...${grab({ kind: "addalt" })}>? Help text</div>
            </div>
          </div>
          <div class=${cx("mm-pool mm-off", ring("unused"))}
              title="Everything else this start menu can have. Drag it onto the map to use it. Drop a box anywhere here to leave it off the card. It goes in its own panel.">
            <div class="mm-pool-hd"><b>Not used</b> <span class="small muted">${unused.length}</span></div>
            ${DOCKS.map(([key, title, word]) => {
              const here = unused.filter((u) => dockOf(u, scr) === key);
              if (key === "mode") here.sort((a, b) => a.name.localeCompare(b.name));
              if (key === "time") here.sort((a, b) => b.minutes - a.minutes);
              // (a panel with nothing left in it stays while the map has its entries, so it is seen where they go back)
              if (!here.length && (key === "hold" || key === "folder" || !onMap.some((n) => n.kind !== "folder" && dockOf(n, scr) === key))) return null;
              const all = word && here.length > 1 ? { kind: "unused", node: { name: word, kind: "folder", items: here }, members: here } : null;
              const goes = drag && drag.kind === "node" && loose([drag.node]).some((x) => dockOf(x, scr) === key);
              return html`<div key=${key} class=${cx("pm-sub pm-sub-" + key, goes && "goes", docked.includes(key) && "hit")}>
                <div class=${cx("pm-sub-hd", all && "grab")} draggable=${!!all} ...${all ? grab(all) : {}}
                    title=${all ? "Drag this title onto the map to add everything in this panel, in a folder." : ""}>
                  <span>${title}</span><span class="muted">${here.length}</span></div>
                ${here.length ? here.map((u, k) => dockTile(u, key + k)) : html`<div class="small muted pm-sub-none">All on the map</div>`}
              </div>`;
            })}
          </div>
        </div>
      </div>
    <//>
    <${Card} cls="sm-hero pm-hero" title="On the machine"
        extra=${html`<${Button} cls="sm-jump-btn" onClick=${() => jumpTo(".pm-board")} title="Back up to the map.">↑ Back to the map<//>`}>
      <div class="pm-hero-row">
        <${StartScreen} m=${m} tree=${tree} nav=${nav} setNav=${setNav} onShow=${onShow} edits=${edits} />
        ${sel && edits.canPhrase(sel) ? html`<${PhraseBox} sel=${sel} max=${sel.kind === "mode" || sel.kind === "time" || sel.kind === "pmode" ? 39 : lim.name || 32} most=${scr.phrases_max || 2}
          swaps=${scr.swaps || [2, 3, 4, 5, 6, 7, 8, 9, 10]} gap=${scr.phrase_gap_ms || 500}
          onRename=${(v) => edits.rename(sel, null, v)} onSave=${(list, secs) => edits.phrases(sel, list, secs)} />` : null}
        <${FolderWords} m=${m} folders=${nav.folders} group="the start menu"
          style=${(nav.folders.length && nav.folders[nav.folders.length - 1].style) || (m.options || {}).style || "step"}
          onSave=${(f, k, v) => edits.words(f, k, v)} />
      </div>
    <//>
  </div>`;
}

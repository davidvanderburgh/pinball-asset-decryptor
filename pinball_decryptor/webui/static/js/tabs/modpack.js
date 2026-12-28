// Mod Pack tab: export / import a mod pack zip and (Stern Spike 2:
// capabilities.mod_transfer) "Move Your Mods to Another Card" - the one-click
// port and the step-by-step transfer form.  The "Optional: Apply Delta on
// Top" box is the Write tab's, as in Tk.
// Python half: webui/tabs/modpack.py.  Every question, picker and
// confirmation comes from the run logic (app.py) through the dialog host.

import { html, PageHead, Card, Button, Field, Check, Chip, Note, Icon, Empty, Progress, mediaUrl, tip, call, cx, Twist,
  useState, useRef, useLayoutEffect } from "../core/ui.js";
import { useNs } from "../core/store.js";
import { MoveList } from "../core/movelist.js";
import { EASE_OUT, OVERLAYS, dur, foldTo } from "../core/motion.js";

export const css = true;

// Word for word from the Tk tab (gui/main_window.py _build_modpack_tab).
const T = {
  intro: "Share your changes as a zip, or apply someone else's.",
  project: "Shared by every tab — it is set on the Extract tab. Click to open it.",
  noProject: "No project folder yet — set it on the Extract tab.",
  exportTip: "Create a zip of your changes to share. Tick what goes in.",
  importTip: "Apply a mod pack zip from another user onto this project's extracted assets.",
  // PAD-1408: what Export puts in the pack
  filesTip: "The files you replaced, your settings, high scores, music modes, random clips and attract items.",
  titleModesTip: "Your modes for this game, with their sounds, clips, pictures and light shows. Whoever imports the pack gets them on their Modes tab.",
  modesTip: "Your modes with their sounds, clips and pictures, their saved progress and the compiled code you played, so another owner's card runs exactly your game. The card's own files never go in: the owner's card supplies them.",
  // PAD-2080
  ownMediaTip: "Leaves out the videos, sounds and pictures you cut from a movie, show or album, so the pack holds none of them. When you export, PAD asks for the folder with those films and songs. Whoever imports the pack picks their own copies, and PAD cuts the same clips from them. Your own artwork and sounds stay in the pack. Off by default.",
  // PAD-2287
  libTitle: "Mod library",
  libSub: "Packs other owners made. Each one is checked before it is listed.",
  libInstall: "Downloads the pack and adds it to the open project. You see what it changes before anything is written.",
  libNoProject: "Open or extract a project first. The pack is installed into it.",
  libRefresh: "Reads the list again.",
  libShare: "Opens the page that says what can be shared and where to send your pack.",
  moveTitle: "Move Your Mods to Another Card",
  routeA: "New game version, or the other model (Pro ↔ Premium): pick the new card image and build",
  routeAsub: "No extracting by hand: each card is extracted for you (once, and reused), checked for what it adds, and built with your mods.",
  routeB: "Advanced — do each step myself (also the route for cards modded outside this app)",
  newsTip: "Extracts each new card (once: Port + build reuses that extract) and lists the videos, sounds, pictures and on-screen text it ADDS, changes and drops compared with this project's version, so you know what may need a replacement of your own. Also says whether this project's modes can run on the new game program. Nothing is transferred or built.",
  imgsTip: "The stock card image(s) straight from the manufacturer (.raw): no need to extract them first. Pick several (say the Pro and the LE) to build them all in one go.",
  outTip: "Where the finished card(s) are built. Each card's extract and its What's new list land here too, and are reused the next time.",
  portTip: "Pick one or more stock card images (the new version, the other model, or both) and everything else is automatic: each card is extracted, this project's mods are transferred onto it, and its modded card is built — unattended, one after another.\n\nEach card's extract lands beside the builds and is reused next time, so re-shipping after a change is fast. Audio slots whose index now holds a different sound are skipped (the safe default); everything skipped is named in the log.",
  transferTip: "The same move as the one-click port, with you driving each stage: pick the two extract folders above, run the transfer, then build the card on the Write tab (the output-name preview on the left shows what it will build).\n\nThis is also the route for a card that was modded OUTSIDE this app: extract the modded card as field 1 and fill field 3 with a stock extract of that same version, so your mods can be told apart from the factory's own changes.",
  busyTip: "Working: the bar above the log moves and its line names the step. The log has the detail.",
  verTip: "The build this item really is, read from the card's own update index (it survives renamed files). A ~ marks a filename guess — an older extract, or a card whose index can't be read. Fields 2 and 4 should show the same new version. A card modded outside this app often reports no version at all, which is normal.",
};

// PAD-2364: the same move on the makers whose new version is an install ISO, an update file or a code file
const SHARED = {
  moveTitle: "Move Your Mods to a New Version",
  routeA: "New game version: pick the maker's new file and build",
  routeAsub: "The new version is extracted for you, once. PAD moves your sounds, pictures, clips, text, settings and modes onto it and builds it. What does not fit is listed in the log.",
  routeB: "Advanced: do each step yourself, or move mods made outside this app",
  newsTip: "Extracts the new version and lists the sounds, pictures, clips and text it adds, changes and drops. Also says whether PAD knows the new version for your modes. Your project does not change and nothing is built.",
  imgsTip: "The file you downloaded from the maker, as it came. You do not need to extract it first.",
  outTip: "Where the finished build goes. The new version's extract goes here too and is used again next time.",
  portTip: "Moves this project's changes onto the new version and builds it. The new version is extracted into its own project, so this one stays as it is.\n\nA sound or picture the new version no longer has is skipped and named in the log.",
  transferTip: "Copies your changes from field 1 into the project in field 2. Then build it on the Write tab.\n\nFor mods made outside this app, extract the modded file for field 1 and a stock copy of the same version for field 3.",
  verTip: "The game version this file or folder holds. Fields 2 and 4 should show the same new version.",
  imgsLabel: "New version's file:",
  imgsHold: "the maker's new file, as you downloaded it",
  outHold: "defaults to the new file's folder",
  flow: ["1  Old extract (your mods)", "2  New stock extract", "Write tab", "Modded build"],
};
const STERN = {
  imgsLabel: "New card image(s) (.raw):",
  imgsHold: "the new stock card image, straight from the manufacturer",
  outHold: "defaults to the new card's folder",
  flow: ["1  Old extract (your mods)", "2  New stock extract", "Write tab", "Modded card"],
};
const move = (s) => s.shared_move ? { ...T, ...SHARED } : { ...T, ...STERN };

const ROWS = [
  { k: "src", ver: "src_ver", n: "1", label: "Old extract (has your mods):" },
  { k: "dst", ver: "dst_ver", n: "2", label: "New extract (stock, new version):",
    tip: "A fresh, unmodified extract of the code your mods are moving ONTO. It can be the other model of the same title as well as a newer version — a Pro extract's mods transfer onto the Premium/LE code, and the reverse." },
  { k: "oldstock", ver: "oldstock_ver", n: "3", label: "Stock extract to compare against (optional):",
    tip: "Makes the transfer move only what you changed. Your old extract is compared against this clean, unmodified one, and whatever differs is taken as your mod.",
    browseTip: "Pick a clean, unmodified extract. A stock copy of the same version as your old extract is best. A stock copy of the new version works too: sounds are then lined up by the game's own sound requests, which Stern extracts record.\n\nLeave it empty to compare your old extract straight against the new one. That carries pictures, video and Stern sounds, but not text." },
  { k: "newimg", ver: "img_ver", n: "4", label: "New version card image (.raw) to build onto:",
    tip: "The stock image the new extract came from — the base the build patches your transferred mods onto. Auto-filled from field 2's extract; it is needed as well as field 2, not instead of it.",
    browseTip: "Auto-filled from field 2 (the new extract records the image it came from). Both fields are required: the folder is where your mods land, this image is what the build patches them onto." },
];

const SHARED_ROWS = [
  { k: "src", ver: "src_ver", n: "1", label: "Old extract (has your mods):" },
  { k: "dst", ver: "dst_ver", n: "2", label: "New extract (stock, new version):",
    tip: "A fresh extract of the new version, with no changes in it. Your mods are copied into this folder." },
  { k: "oldstock", ver: "oldstock_ver", n: "3", label: "Stock extract to compare against (optional):",
    tip: "Only needed for mods made outside this app. Your old extract is compared with this one, and what differs is moved.",
    browseTip: "Pick a clean extract of the same version as your old one. Leave it empty when you made your mods in PAD." },
  { k: "newimg", ver: "img_ver", n: "4", label: "New version's file to build onto:",
    tip: "The maker's file that field 2 was extracted from. The build starts from it.",
    browseTip: "Filled in from field 2, which records the file it came from." },
];

// The little what-goes-in / what-comes-out diagrams (Tk _draw_flow): plain
// boxes, the final box picked out by an accent outline, verbs on the arrows.
function Flow({ boxes, arrows, busy }) {
  const parts = [];
  boxes.forEach((b, i) => {
    if (i) {
      const verb = arrows[i - 1] || "";
      parts.push(html`<span class=${cx("mp-arrow", busy && i === 1 && "busy")} aria-hidden="true"><span class="ln"></span><span class="al">${verb}</span></span>`);
    }
    const m = /^(\d+)\s+(.*)$/.exec(b);
    parts.push(html`<span class=${cx("mp-box", i === boxes.length - 1 && "last")}>
      ${m ? html`<b class="mp-num">${m[1]}</b><span>${m[2]}</span>` : b}</span>`);
  });
  const said = boxes.map((b, i) => (i && arrows[i - 1] ? arrows[i - 1] + " → " : i ? "→ " : "") + b).join(" ");
  return html`<div class="mp-flow" role="img" aria-label=${said}>${parts}</div>`;
}

function ProjectLink({ folder }) {
  if (!folder) return html`<span class="muted small">${T.noProject}</span>`;
  return html`<button type="button" class="mp-link mono small" onClick=${() => call("modpack.open_project")}
    ...${tip(T.project)}>${folder}</button>`;
}

function PackCard({ s }) {
  return html`<${Card} cls="mp-pack" head=${html`<span class="k lbl">Project Folder</span><${ProjectLink} folder=${s.project} />`}>
    <div class="mp-actions">
      <div class="mp-action">
        <span class="ic"><${Icon} name="upload" /></span>
        <div class="stack grow" style="gap:2px">
          <span class="t">Export</span>
          <span class="small muted">${T.exportTip}</span>
          <div class="row wrap mp-include">
            <${Check} ns="modpack" k="pack_files" checked=${s.pack_files} title=${T.filesTip} label="Changed files and settings" />
            ${s.modes_cap ? html`<${Check} ns="modpack" k="pack_modes" checked=${s.pack_modes} title=${s.title_modes ? T.titleModesTip : T.modesTip} label=${s.title_modes ? "Modes" : "Modes (with their compiled code)"} />` : null}
            <${Check} ns="modpack" k="pack_own_media" checked=${s.pack_own_media} title=${T.ownMediaTip} label="Leave out clips from movies and music" />
          </div>
        </div>
        <${Button} kind="primary" icon="upload" guide="mp-export" title=${T.exportTip} onClick=${() => call("modpack.export_pack")}>Export Mod Pack…<//>
      </div>
      <div class="mp-action">
        <span class="ic"><${Icon} name="download" /></span>
        <div class="stack grow" style="gap:2px">
          <span class="t">Import</span>
          <span class="small muted">${T.importTip}</span>
        </div>
        <${Button} kind="primary" icon="download" guide="mp-import" title=${T.importTip} onClick=${() => call("modpack.import_pack")}>Import Mod Pack…<//>
      </div>
    </div>
  <//>`;
}

// PAD-2287: the shared packs for the open maker (webui/tabs/modpack_library.py)
function LibraryPack({ p, job, s }) {
  const mine = job && job.id === p.id;
  return html`<li class=${cx("mp-lib", p.why && "other")}>
    <div class="mp-lpic">${p.preview ? html`<img src=${mediaUrl(p.preview)} alt="" draggable="false" />`
      : html`<${Icon} name="modpack" cls="xl" />`}</div>
    <div class="mp-ltext">
      <div class="mp-lname"><b>${p.name}</b><span class="small muted">by ${p.author}</span></div>
      <div class="small">${p.about}</div>
      ${p.note ? html`<div class="small muted">${p.note}</div>` : null}
      <div class="mp-lfoot">
        <span class="small muted">${(p.why || p.games).replace(/\.$/, "")} · ${p.size}</span>
        ${p.why ? null : mine ? html`<div class="mp-ljob">
            <${Progress} pct=${job.pct} busy=${job.checking} />
            <${Button} size="sm" onClick=${() => call("modpack.library_cancel")}>Cancel<//>
          </div>`
        : html`<${Button} kind="primary" size="sm" icon="download" disabled=${!s.project || !!job || !!s.running}
            title=${s.project ? T.libInstall : T.libNoProject} label=${"Install " + p.name}
            onClick=${() => call("modpack.library_install", p.id)}>Install<//>`}
      </div>
    </div>
  </li>`;
}

function LibraryCard({ s }) {
  const lib = s.library || {}, packs = lib.packs || [];
  if (!lib.on) return null;
  const extra = html`<div class="row" style="gap:8px">
    <${Button} size="sm" icon="refresh" title=${T.libRefresh} busy=${!!lib.loading} disabled=${!!lib.loading}
      onClick=${() => call("modpack.library_refresh")}>Refresh<//>
    <${Button} size="sm" icon="upload" title=${T.libShare} onClick=${() => call("modpack.library_rules")}>Share yours<//>
  </div>`;
  return html`<${Card} cls="mp-library" title=${T.libTitle} sub=${T.libSub} extra=${extra}>
    ${lib.error ? html`<${Note} kind="warn">${lib.error}${lib.read ? " This is the list from " + lib.read + "." : ""}<//>` : null}
    ${packs.length ? html`<${MoveList} as="ul" class="mp-libs">${packs.map((p) => html`<${LibraryPack} key=${p.id} p=${p} job=${s.library_job} s=${s} />`)}<//>
        ${s.project ? null : html`<div class="small muted">${T.libNoProject}</div>`}`
    : lib.loading || lib.error ? null
    : html`<${Empty} icon="modpack" title="No packs for this maker yet">Share yours and it can be the first.<//>`}
    <div class="row wrap small muted" style="gap:8px"><span>Looking for whole games people made?</span>
      <${Button} size="sm" kind="ghost" icon="shelf" onClick=${() => call("shellx.games_open")}>Showcase<//></div>
  <//>`;
}

function TransferRow({ s, row }) {
  const ver = s[row.ver] || "";
  return html`<div class="mp-frow">
    <label class=${cx("mp-flabel", row.tip && "tipped")} for=${"mp-" + row.k} ...${tip(row.tip)}>
      <b class="mp-num">${row.n}</b><span class="tx">${row.label}</span>
    </label>
    <div class="mp-fctl">
      <${Field} ns="modpack" k=${row.k} value=${s[row.k]} mono id=${"mp-" + row.k} cls="grow" title=${s[row.k] || ""} />
      <${Button} drop title=${row.browseTip} onClick=${() => call("modpack.browse", row.k)}>Browse…<//>
      <span class="mp-ver">${ver ? html`<${Chip} kind="info" sm title=${ver + "\n\n" + move(s).verTip}>${ver}<//>` : null}</span>
    </div>
  </div>`;
}

// Something that folds: a <details> whose arrow turns and whose body opens and closes with a height move.
function Fold({ cls, start, head, children }) {
  const [first] = useState(!!start);
  const [open, setOpen] = useState(first);
  const box = useRef(null), body = useRef(null);
  const turn = (e) => { e.preventDefault(); setOpen(!open); foldTo(box.current, body.current, !open); };
  return html`<details class=${cls} open=${first} ref=${box}>
    <summary onClick=${turn} aria-expanded=${open ? "true" : "false"}><${Twist} open=${open} />${head}</summary>
    <div class="mp-fold" ref=${body}>${children}</div>
  </details>`;
}

// ---------------------------------------------------------------- PAD-2476: a transfer, drawn
// Old version on the left, new one on the right, a lane per kind of change.  Until it is written every group waits on the
// old side; then what carried crosses to the new one and what couldn't stays where it was, marked.
const played = new Set();   // trips that have crossed: they don't do it again when the page is drawn again
const GAP_MS = 70;          // each lane sets off this much after the one above

const stays = (n) => (n === 1 ? "1 stays behind" : n + " stay behind");

function tripWords(t) {
  const { carried, left } = t, all = carried + left;
  if (t.stage !== "done") return all === 1 ? "1 change ready to move" : all + " changes ready to move";
  if (!all) return "Moved to the new version";
  if (!left) return carried === 1 ? "Your change moved to the new version" : "All " + carried + " changes moved to the new version";
  if (!carried) return left === 1 ? "Your change has no place in the new version" : "None of your " + left + " changes have a place in the new version";
  return (carried === 1 ? "1 change moved to the new version, " : carried + " changes moved to the new version, ") + stays(left);
}

function TripLane({ g, done }) {
  const row = html`<span class="mp-tk">${g.label}</span>
    <span class="mp-from">${!done ? html`<span class="mp-load">${g.carried + g.left}</span>`
      : g.left ? html`<span class="chip warn mp-stay"><${Icon} name="warn" />${stays(g.left)}</span>` : null}</span>
    <span class="mp-track" aria-hidden="true">${done && g.carried ? html`<i class="mp-trail"></i>` : null}</span>
    <span class="mp-to">${done && g.carried ? html`<span class="mp-load ok"><${Icon} name="check" />${g.carried}</span>` : null}
      ${done && g.kept ? html`<span class="small muted">${g.kept} already set there</span>` : null}</span>`;
  if (!done || !g.names.length) return html`<div class="mp-lane"><span class="mp-tw"></span>${row}</div>`;
  return html`<${Fold} cls="mp-lanes" head=${row}>
    <ul class="mp-why">
      ${g.names.map((n) => html`<li><span class="mono">${n.name}</span><span class="muted">${n.why}</span></li>`)}
      ${g.more ? html`<li class="muted">and ${g.more} more</li>` : null}
    </ul>
  <//>`;
}

function cross(box) {
  const ms = dur("--dur-slow") * 2.6;
  if (!ms || !box.animate) return [];
  const moves = [];
  const add = (el, frames, delay, duration) => {
    if (!el) return;
    const a = el.animate(frames, { duration, delay, easing: EASE_OUT, fill: "backwards" });
    a.pause();
    moves.push(a);
  };
  box.querySelectorAll(".mp-lane, .mp-lanes > summary").forEach((lane, i) => {
    const load = lane.querySelector(".mp-load.ok"), from = lane.querySelector(".mp-from");
    const wait = i * GAP_MS;
    if (load) {
      add(load, [{ transform: `translateX(${from.offsetLeft - load.offsetLeft}px)` }, { transform: "none" }], wait, ms);
      add(lane.querySelector(".mp-trail"), [{ transform: "scaleX(0)" }, { transform: "none" }], wait, ms);
    }
    add(lane.querySelector(".mp-stay"), [{ opacity: load ? 0 : 1 }, { opacity: 1 }], wait + ms / 4, ms / 3);
  });
  return moves;
}

function TripEnd({ side, end, same }) {
  return html`<span class=${cx("mp-end", side)}><b>${side === "new" ? "New version" : "Your project"}</b>
    <span class="small muted notr">${same ? end.name : end.ver}</span></span>`;
}

function Trip({ t }) {
  const done = t.stage === "done";
  const box = useRef(null);
  const same = !t.old.ver || !t.new.ver || t.old.ver === t.new.ver;   // two versions tell the ends apart, else two names
  useLayoutEffect(() => {
    // nothing to see in a closed section: leave it to be played when the page is next drawn
    if (!done || played.has(t.id) || !box.current || !box.current.offsetWidth) return undefined;
    const moves = cross(box.current);
    if (!moves.length) { played.add(t.id); return undefined; }
    // the groups set off once no dialog covers the page: a transfer ends by saying what to do next in one
    let timer = 0;
    const go = () => {
      if (document.querySelector(OVERLAYS)) { timer = setTimeout(go, 150); return; }
      played.add(t.id);
      if (box.current) box.current.scrollIntoView({ block: "nearest", behavior: "smooth" });
      moves.forEach((m) => m.play());
    };
    timer = setTimeout(go, 200);
    return () => { clearTimeout(timer); moves.forEach((m) => m.cancel()); };
  }, [t.id, done]);
  return html`<div class=${cx("mp-trip", done && "done", t.left && "short")} ref=${box}>
    <div class="mp-nhead"><${Icon} name=${!done ? "modpack" : t.left ? "warn" : "check"} /><b role="status">${tripWords(t)}</b></div>
    <div class="mp-ends"><span class="mp-tw"></span><span class="mp-tk"></span><${TripEnd} side="old" end=${t.old} same=${same} />
      <span class="mp-track" aria-hidden="true"></span><${TripEnd} side="new" end=${t.new} same=${same} /></div>
    ${t.groups.map((g) => html`<${TripLane} key=${g.kind + (done && g.names.length ? "+" : "")} g=${g} done=${done} />`)}
    ${done ? t.also.map((a) => html`<div class="small muted">${a}</div>`) : null}
  </div>`;
}

const tripsOf = (s, route) => (s.trips || []).filter((t) => t.route === route);
const Trips = ({ s, route }) => tripsOf(s, route).map((t) => html`<${Trip} key=${t.id} t=${t} />`);

const NEWS_LISTS = [["added", "new"], ["changed", "changed"], ["removed", "gone"]];

function NewsKind({ k }) {
  const any = k.n_added || k.n_changed || k.n_removed;
  const chips = html`<span class="mp-nk">${k.noun}</span>
    <${Chip} kind=${k.n_added ? "warn" : ""} sm>${k.n_added} new<//>
    <${Chip} sm>${k.n_changed} changed<//>
    <${Chip} sm>${k.n_removed} gone<//>
    <span class="muted small">${k.same} the same</span>`;
  if (!any) return html`<div class="mp-nrow">${chips}</div>`;
  return html`<${Fold} cls="mp-nrow" start=${k.n_added && k.n_added <= 40} head=${chips}>
    <div class="mp-nlists">
      ${NEWS_LISTS.filter(([key]) => k["n_" + key]).map(([key, word]) => html`<div class="mp-nlist">
        <div class="small muted">${k["n_" + key]} ${word}${k["n_" + key] > k[key].length ? " (first " + k[key].length + " listed; the full list has all)" : ""}</div>
        <div class="mono small mp-names">${k[key].join("\n")}</div>
      </div>`)}
    </div>
  <//>`;
}

const shown = new WeakSet();   // What's new cards that have come in: a page drawn again doesn't bring them in again

function NewsCard({ n }) {
  const [fresh] = useState(() => !shown.has(n));
  shown.add(n);
  const yours = (n.yours_changed || []).length, gone = (n.yours_removed || []).length;
  return html`<div class=${cx("mp-news", fresh && "in")}>
    <div class="mp-nhead"><${Icon} name="info" /><b>${n.headline}</b>
      <span class="muted small">${n.card}${n.old_version ? " — compared with your project's " + n.old_version : ""}</span></div>
    ${(n.kinds || []).map((k) => html`<${NewsKind} key=${k.kind} k=${k} />`)}
    ${yours ? html`<${Note} kind="warn">${yours} slot(s) you replaced were changed in this version; your replacement still goes on: ${n.yours_changed.slice(0, 12).join(", ")}<//>` : null}
    ${gone ? html`<${Note} kind="warn">${gone} slot(s) you replaced are gone in this version, so those replacements have nowhere to go: ${n.yours_removed.slice(0, 12).join(", ")}<//>` : null}
    ${n.modes ? html`<div class="mp-nmodes"><span class="mp-nk">Modes</span><span class="small">${n.modes}</span></div>` : null}
    ${n.report ? html`<div><button type="button" class="mp-link small" onClick=${() => call("modpack.open_report", n.report)}>Open the full list</button>
      <span class="muted small mono"> ${n.report}</span></div>` : null}
  </div>`;
}

function PortRow({ n, label, tipText, children, ver }) {
  return html`<div class="mp-frow">
    <label class="mp-flabel tipped" ...${tip(tipText)}><b class="mp-num">${n}</b><span class="tx">${label}</span></label>
    <div class="mp-fctl">${children}
      <span class="mp-ver">${ver ? html`<${Chip} kind="info" sm title=${ver}>${ver}<//>` : null}</span>
    </div>
  </div>`;
}

function PortRoute({ s }) {
  const W = move(s);
  const busy = !!s.running;
  return html`<section class="mp-route">
    <div class="mp-rhd">${W.routeA}</div>
    <div class="small muted">${W.routeAsub}</div>
    <div class="mp-form">
      <${PortRow} n="1" label="Your project (has your mods):" tipText=${T.project}
        ver=${s.proj_ver ? "version " + s.proj_ver : ""}>
        <span class="mp-proj"><${ProjectLink} folder=${s.project} /></span>
      <//>
      <${PortRow} n="2" label=${W.imgsLabel} tipText=${W.imgsTip}
        ver=${s.imgs_ver ? "version " + s.imgs_ver : ""}>
        <${Field} ns="modpack" k="port_imgs" value=${s.port_imgs} mono id="mp-port_imgs" cls="grow"
          placeholder=${W.imgsHold} title=${s.port_imgs || ""} />
        <${Button} drop guide="mp-imgs" title=${W.imgsTip} onClick=${() => call("modpack.browse", "port_imgs")}>Browse…<//>
      <//>
      <${PortRow} n="3" label="Build into folder:" tipText=${W.outTip}>
        <${Field} ns="modpack" k="port_out" value=${s.port_out} mono id="mp-port_out" cls="grow"
          placeholder=${W.outHold} title=${s.port_out || ""} />
        <${Button} drop title=${W.outTip} onClick=${() => call("modpack.browse", "port_out")}>Browse…<//>
      <//>
    </div>
    <div class="mp-arow">
      <${Button} icon="search" guide="mp-news" title=${W.newsTip} disabled=${busy} onClick=${() => call("modpack.whats_new")}>What's new in this version?<//>
      <${Button} kind="primary" icon="modpack" guide="mp-port" title=${W.portTip} disabled=${busy} onClick=${() => call("modpack.port")}>Port + build<//>
    </div>
    <${Trips} s=${s} route="port" />
    ${(s.news || []).map((n) => html`<${NewsCard} key=${n.card} n=${n} />`)}
  </section>`;
}

function TransferCard({ s }) {
  const next = (s.next || "").replace(/^✓\s*/, "");
  const W = move(s);
  const [advOpen] = useState(() => tripsOf(s, "transfer").length > 0);   // back on the page: the picture is still there
  return html`<${Card} title=${W.moveTitle}>
    <${PortRoute} s=${s} />
    <details class="mp-route mp-adv" open=${advOpen}>
      <summary class="mp-rhd">${W.routeB}</summary>
      <${Flow} boxes=${W.flow}
        arrows=${["transfer", "", "build"]} busy=${!!s.transfer_busy} />
      <div class="mp-form">
        ${(s.shared_move ? SHARED_ROWS : ROWS).map((row) => html`<${TransferRow} key=${row.k} s=${s} row=${row} />`)}
      </div>
      <div class="mp-arow">
        <span class="mp-out">${s.output || ""}</span>
        <${Button} kind="primary" title=${s.transfer_busy ? T.busyTip : W.transferTip} disabled=${!!s.transfer_busy}
          onClick=${() => call("modpack.transfer")}>${s.transfer_busy ? "Transferring…" : "Transfer mods → new version…"}<//>
      </div>
      <${Trips} s=${s} route="transfer" />
      ${next ? html`<${Note} kind="ok">${next}<//>` : null}
    </details>
  <//>`;
}

export default function ModPackTab() {
  const s = useNs("modpack");
  return html`<div class="page mp-page">
    <${PageHead} title="Mod Pack" sub=${T.intro} />
    <${PackCard} s=${s} />
    <${LibraryCard} s=${s} />
    ${s.transfer_cap ? html`<${TransferCard} s=${s} />` : null}
  </div>`;
}

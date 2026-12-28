// Show me (PAD-2606): the steps of each guided walk, as plain data and checks over the app's state. Nothing here
// touches the page, so node can run it (tests/test_pad2606_show_me.py). core/walk.js draws them.
//
// A step:
//   id     its name; the walk keeps its place by it
//   tab    the tab it is on (the walk opens it)
//   at     what to light, most specific first: the first one on the screen wins, so an open menu's own row beats
//          the button that opened it
//   head, say   the card's words
//   skip   true = nothing to do here, go on without showing it
//   count  whether it is one still to come, where `skip` can't say yet
//   done   true = the user did it, go on by itself. `base` is what `mark` said when the step began
//   mark   what to remember as the step begins
//   hold   true = still being listed: `mark` is taken again, so what the tab picks by itself is not the user's click
//   next   the card has a Next (true, or the button's words)
//   wait   the app is working: the card spins
//   back   a step to return to, with why, when the ground under this one went away ({id, note})
//   end    the last card: the walk is over
//
// `S` is the page's state (store.js) with two more: S.picked, how many of each the user picked since the walk began
// (shellx.show_me_changed), and S.has(selector), whether something is on the screen.

import { tabLock } from "./locks.js";

const ns = (S, k) => S[k] || {};
const railOf = (S) => (ns(S, "shell").tabs || []).filter((t) => t.visible);
const picked = (S, k) => (S.picked || {})[k] || 0;
const lastRun = (S) => ns(S, "shell").last_run || { n: 0 };
const running = (S, mode) => !!ns(S, "shell").running && (!mode || ns(S, "shell").run_mode === mode);
// "Spooky Pinball"; "Stern Pinball SAM" where a maker's eras differ in what they have
const makerOf = (shell) => {
  const m = shell.mfr || {}, eras = m.eras || [], era = eras.length > 1 && eras.find((e) => e.key === m.era);
  return (m.display || "") + (era ? " " + era.label : "");
};

// The rail tab a task's tab is for the open maker, "" when it has none. Every maker's Emulate tab has its own name.
export function tabFor(tab, tabs) {
  const rail = (tabs || []).filter((t) => t.visible).map((t) => t.ns);
  if (tab === "emulate") return rail.find((n) => n === tab || n.startsWith("emulate_")) || "";
  return rail.includes(tab) ? tab : "";
}

// Whether a task can be walked now; `why` when not. With no maker open the walk begins by choosing one.
export function canWalk(task, shell) {
  if (!task) return { ok: false, why: "" };
  if (task.id === "install" || shell.view !== "mfr") return { ok: true, why: "" };
  if (tabFor(task.tab, shell.tabs)) return { ok: true, why: "" };
  return { ok: false, why: noTab(shell) };
}
const noTab = (shell) => `${makerOf(shell)} has no tab for this job.`;

const lockOf = (S, tab) => {
  const t = railOf(S).find((x) => x.ns === tab);
  return t ? tabLock(t, ns(S, "shell").project_state, ns(S, "shell").spike3_key) : null;
};
const isExtracted = (S) => { const p = ns(S, "shell").project_state; return !!(p && p.extracted && !p.incomplete); };

// ------------------------------------------------------------- choosing the maker
function chooseMaker(tab) {
  return [
    { id: "maker", at: [".picker .grid"], head: "Choose your manufacturer", say: "Click the maker of your game.",
      skip: (S) => ns(S, "shell").view === "mfr", done: (S) => ns(S, "shell").view === "mfr" && railOf(S).length > 0 },
    { id: "notab", at: [], head: "Not on this one", say: (S) => noTab(ns(S, "shell")), end: true,
      skip: (S) => ns(S, "shell").view !== "mfr" || !!tabFor(tab, ns(S, "shell").tabs) },
  ];
}

// ------------------------------------------------------------- card, project, Extract
// `need`: null for the Extract task itself, which shows every step. Else the steps are only for a tab that is locked
// until a card is extracted.
function extracting(need) {
  const met = (S) => !!need && !lockOf(S, need(S));
  const card = (S) => { const x = ns(S, "extract"); return (x.ssd ? x.drive || x.drive_display : x.input) || ""; };
  return [
    { id: "key", tab: need || (() => "card"), at: [".sx-lock", ".sx-key"], head: "This one needs your key first",
      say: (S) => (keyLock(S, need) || {}).long || "", skip: (S) => !keyLock(S, need), done: (S) => !keyLock(S, need) },
    { id: "card", tab: "card", mark: card, head: "Pick the card or update file",
      at: (S) => (ns(S, "extract").ssd ? ["#x-drive"] : ['[data-guide="extract-input"]', "#x-input"]),
      say: (S) => (card(S) ? "You have picked one already. Press Next to use it, or pick another."
        : ns(S, "extract").ssd ? "Choose your SD card in the list."
          : ns(S, "extract").direct ? "Press Browse… and pick your card image. To read the card in a reader, switch to From SD card."
            : "Press Browse… and pick your game's file."),
      skip: (S) => met(S) || (!!need && !!card(S)), done: (S, base) => !!card(S) && card(S) !== base, next: (S) => !!card(S) },
    { id: "project", tab: "extract", mark: (S) => ns(S, "extract").output || "", head: "Pick a project folder",
      at: ['[data-guide="extract-output"]', "#x-proj"],
      say: (S) => (ns(S, "extract").output ? "You have a project folder already. Press Next to use it, or Browse… for another."
        : "Press Browse… and pick an empty folder. The game's files and your changes are kept there."),
      skip: (S) => met(S) || (!!need && !!ns(S, "extract").output),
      done: (S, base) => !!ns(S, "extract").output && ns(S, "extract").output !== base, next: (S) => !!ns(S, "extract").output },
    { id: "run", tab: "extract", at: ['[data-guide="extract-start"]'], head: "Press Extract",
      say: (S) => ns(S, "extract").block_reason || (isExtracted(S)
        ? "This project is extracted already. Press Next, or Extract to do it again."
        : "It copies the game's sounds, videos and pictures into your project folder."),
      mark: (S) => lastRun(S).n, skip: met,
      done: (S, base) => running(S, "extract") || lastRun(S).n !== base, next: (S) => isExtracted(S) && !need },
    { id: "extracting", tab: "extract", at: [".statusbar"], head: "Extracting", wait: true,
      say: "This takes a few minutes. The bar shows how far it is.",
      mark: (S) => lastRun(S).n,
      skip: (S) => (need ? met(S) : isExtracted(S) && !running(S)),
      // the Replace tabs open as soon as their files are listed, before the Extract is over (PAD-2280)
      done: (S) => (need ? met(S) : !running(S) && isExtracted(S)),
      back: (S) => (!running(S) && !(need ? met(S) : isExtracted(S))
        ? { id: "run", note: "The Extract did not finish. The log says why. Press Extract to try again." } : null) },
  ];
}
function keyLock(S, need) {
  const tab = need ? need(S) : "card";
  const lock = lockOf(S, tab);
  return lock && lock.need === "spike3key" ? lock : null;
}

// ------------------------------------------------------------- swap a clip, a picture, a song
const KIND = {
  video: { row: "Click the clip you want to replace", rowSay: "It plays in the Original pane.",
    choose: "Press Choose… and pick your clip. Any size works: it is converted when you build.",
    look: "Your clip is in", lookSay: "Play both panes to compare. Nothing is on a card yet: Write puts it there.",
    tbl: ".vid-tbl", pane: [".vid-panes", ".vid-panehead"],
    cur: (S) => (ns(S, "video").preview || {}).rel || "", has: (S) => !!(ns(S, "video").preview || {}).rel,
    set: (S) => !!(ns(S, "video").preview || {}).has_pick },
  images: { row: "Click the picture you want to replace", rowSay: "It shows in the Original pane.",
    choose: "Press Choose… and pick your png or jpg.",
    look: "Your picture is in", lookSay: "Compare it with the original. Nothing is on a card yet: Write puts it there.",
    tbl: ".img-tbl", pane: [".img-rh"],
    cur: (S) => (ns(S, "images").preview || {}).rel || "", has: (S) => !!(ns(S, "images").preview || {}).rel,
    set: (S) => !!(ns(S, "images").preview || {}).has_pick },
  audio: { row: "Click the sound you want to replace", rowSay: "For a song, set Type to Music and sort by Length: songs are the long ones.",
    choose: "Press Choose… and pick your mp3, wav or flac.",
    look: "Your sound is in", lookSay: "Play Original and Replacement to compare. Nothing is on a card yet: Write puts it there.",
    tbl: ".aud-tbl", pane: [".aud-panes"],
    cur: (S) => (ns(S, "audio").cur || {}).rel || "", has: (S) => !!(ns(S, "audio").cur || {}).rel,
    set: (S) => !!(ns(S, "audio").cur || {}).assigned },
};

// A tab picks its first row by itself just after it opens: that is not the user's click.
const settling = (S, kind) => !!ns(S, kind).scanning || ns(S, "shell").tab !== kind;

function swap(kind) {
  const k = KIND[kind];
  return [
    { id: "row", tab: kind, at: [k.tbl], head: k.row, mark: k.cur,
      say: (S) => (ns(S, kind).scanning ? "PAD is still listing them. Wait a moment, then pick one."
        : k.has(S) ? "One is picked already. Click another, or press Next." : k.rowSay),
      hold: (S) => settling(S, kind), done: (S, base) => k.has(S) && k.cur(S) !== base, next: k.has },
    { id: "choose", tab: kind, at: ['.menu [data-guide="menu-choose"]', `[data-guide="${kind}-choose"]`],
      head: "Choose your file", next: k.set,
      say: (S) => (k.set(S) ? "This one has a file already. Press Choose… for another, or Next to keep it." : k.choose), mark: (S) => picked(S, kind), done: (S, base) => picked(S, kind) > base,
      back: (S) => (k.has(S) ? null : { id: "row", note: "" }) },
    { id: "look", tab: kind, at: k.pane, head: k.look, say: k.lookSay, end: true, then: ["build"] },
  ];
}

const changeText = [
  { id: "line", tab: "text", at: [".text-table"], head: "Click the line you want to change", mark: (S) => String(ns(S, "text").sel ?? ""),
    say: (S) => (ns(S, "text").scanning ? "PAD is still listing them. Wait a moment, then pick one." : "Search for the words to find it."),
    hold: (S) => settling(S, "text"), done: (S, base) => !!ns(S, "text").can_edit && String(ns(S, "text").sel ?? "") !== base, next: (S) => !!ns(S, "text").can_edit },
  { id: "words", tab: "text", at: ["#text-new"], head: "Type the new words", mark: (S) => ns(S, "text").new || "",
    say: (S) => (ns(S, "text").locked ? "The game writes this line itself, so it cannot be changed. Click another line."
      : "Max is how long the line can be. Press Next when it reads right."),
    next: (S) => !ns(S, "text").locked && (ns(S, "text").new || "") !== (ns(S, "text").orig || "") },
  { id: "apply", tab: "text", at: ['[data-guide="text-apply"]'], head: "Press Apply", say: "That keeps the change in your project.",
    mark: (S) => picked(S, "text"), done: (S, base) => picked(S, "text") > base },
  { id: "applied", tab: "text", at: [".text-table"], head: "Your words are in", say: "Nothing is on a card yet: Write puts them there.",
    end: true, then: ["build"] },
];

// ------------------------------------------------------------- build and flash
const dlg = (S) => ns(S, "write").flash_dlg || null;
const hasDlg = (S) => !!ns(S, "write").flash;        // its steps count before the window is open
const busyWrite = (S) => running(S, "write");
const ERASES = "Flashing erases the whole SD card.";

const notDone = (S) => (!busyWrite(S) && !(lastRun(S).ok) ? { id: "press", note: "That did not finish. The log says why." } : null);
const gone = (S) => (!dlg(S) && !busyWrite(S) ? { id: "press", note: "" } : null);
const startStep = (say) => ({ id: "start", tab: "write", at: ['[data-guide="flash-start"]'], head: "Start it", say, mark: (S) => lastRun(S).n,
  skip: (S) => !dlg(S), count: hasDlg, done: (S, base) => busyWrite(S) || lastRun(S).n !== base,
  next: "Not now", nextEnds: true, back: gone });
const building = { id: "building", tab: "write", at: [".statusbar"], head: "Working on it", wait: true,
  say: "The bar shows how far it is. You can keep using the app.",
  skip: (S) => !busyWrite(S) && !!lastRun(S).ok, done: (S) => !busyWrite(S) && !!lastRun(S).ok, back: notDone };

const build = [
  { id: "press", tab: "write", at: ['[data-guide="write-primary"]'], head: "Press the build button",
    say: (S) => (ns(S, "write").primary_disabled ? "It is off for now. The note beside it says what is missing."
      : ns(S, "write").direct_mode ? "It writes your changes straight onto the card in the reader."
        : ns(S, "write").flash ? "It opens a window that asks what to do. Nothing starts yet."
          : "It builds an update file with your changes in it."),
    mark: (S) => lastRun(S).n, done: (S, base) => !!dlg(S) || busyWrite(S) || lastRun(S).n !== base,
    next: "Not now", nextEnds: true },
  { id: "what", tab: "write", at: ['[data-guide="flash-build"]'], head: "Build an image",
    say: "Keep this ticked. Build to is where the new image is saved.", skip: (S) => !dlg(S), count: hasDlg, next: true, back: gone },
  { id: "sdcard", tab: "write", at: ['[data-guide="flash-write"]'], head: "Write it to an SD card too?",
    say: "With this ticked, it flashes the card in one go. Pick the card here. " + ERASES + " Take the tick off to only make the image.",
    skip: (S) => !dlg(S), count: hasDlg, next: true, back: gone },
  startStep((S) => (dlg(S) && dlg(S).write ? ERASES + " Check that the right card is picked."
    : "It makes the image. No card is touched.")),
  building,
  { id: "built", tab: "write", at: ['[data-guide="write-primary"]'], head: "Your build is ready", end: true,
    say: (S) => (ns(S, "write").flash ? "Put the SD card in the machine and power it on. If you only made the image, flash it with the same button."
      : "Install it on the machine the way you install the maker's own updates.") },
];

const flash = [
  { id: "noflash", tab: "write", at: ['[data-guide="write-primary"]'], head: "Not on this one", end: true,
    say: (S) => `There is no card image to flash for ${makerOf(ns(S, "shell"))} games. Build and flash your card shows how to put your changes on the machine.`,
    skip: (S) => !!ns(S, "write").flash },
  { ...build[0], say: "It opens a window that asks what to do. Nothing starts yet." },
  { id: "write", tab: "write", at: ['[data-guide="flash-write"]'], head: "Tick writing a card", skip: (S) => !dlg(S), count: hasDlg, back: gone,
    say: (S) => (dlg(S) && dlg(S).build ? "Tick this one, and take the tick off building a fresh image." : "Tick this one."),
    done: (S) => !!dlg(S) && !!dlg(S).write && !dlg(S).build },
  { id: "image", tab: "write", at: ['[data-guide="flash-image"]'], head: "Pick the image", skip: (S) => !dlg(S), count: hasDlg, back: gone,
    say: (S) => (dlg(S) && dlg(S).image_path ? "One is picked already. Press Next to use it, or Browse… for another." : "Press Browse… and pick the card image."),
    mark: (S) => (dlg(S) || {}).image_path || "", next: (S) => !!(dlg(S) && dlg(S).image_path),
    done: (S, base) => !!(dlg(S) && dlg(S).image_path) && dlg(S).image_path !== base },
  { id: "drive", tab: "write", at: ['[data-guide="flash-drive"]'], head: "Pick the SD card", skip: (S) => !dlg(S), count: hasDlg, back: gone,
    say: "Put the card in the reader and pick it here. Refresh looks again. " + ERASES, next: true },
  startStep(ERASES + " Check that the right card is picked."),
  building,
  { id: "built", tab: "write", at: ['[data-guide="write-primary"]'], head: "Your card is ready", end: true,
    say: "Put the SD card in the machine and power it on." },
];

// ------------------------------------------------------------- several games, emulate, move mods, install
const mb = (S) => ns(S, "multiboot");
const games = (S) => (mb(S).rows || []).length;
const multiboot = [
  { id: "add", tab: "multiboot", at: [".menu", '[data-guide="mb-add"]'], head: "Add your first game", mark: games,
    say: (S) => (games(S) ? "There are games in the list already. Add another, or press Next." : "Press this and pick a card image. The first one is the one the card boots from."),
    done: (S, base) => games(S) > base, next: (S) => games(S) > 0 },
  { id: "more", tab: "multiboot", at: [".menu", '[data-guide="mb-add"]'], head: "Add the next one", say: "Add as many as fit your card.",
    skip: (S) => games(S) > 1, mark: games, done: (S, base) => games(S) > base, next: true },
  { id: "dress", tab: "multiboot", at: ['[data-guide="mb-edit"]', ".mb-table"], head: "Dress up the menu", next: true,
    say: "Press ✎ to give a game a title, a picture or music. You can leave it as it is." },
  { id: "press", tab: "multiboot", at: ['[data-guide="mb-build"]'], head: "Build the card", mark: (S) => lastRun(S).n,
    say: "It opens a window that asks what to do. Nothing starts yet.", next: "Not now", nextEnds: true,
    done: (S, base) => mb(S).dlg === "build" || running(S) || lastRun(S).n !== base },
  { id: "start", tab: "multiboot", at: ['[data-guide="mb-start"]'], head: "Start it", skip: (S) => mb(S).dlg !== "build", count: () => true,
    say: "Tick what to do, then press Start. " + ERASES, next: "Not now", nextEnds: true, mark: (S) => mb(S).build_mode,
    done: (S) => mb(S).dlg !== "build" && (mb(S).build_mode || "build") !== "build",
    back: (S) => (mb(S).dlg !== "build" && (mb(S).build_mode || "build") === "build" ? { id: "press", note: "" } : null) },
  { id: "end", tab: "multiboot", at: ['[data-guide="mb-build"]'], head: "That is all of it", end: true,
    say: "At power-up, pick a game with the flippers." },
];

const EMU_CARD = ["card", "pkg", "fun", "file", "img", "iso"];
const emuNs = (S) => tabFor("emulate", ns(S, "shell").tabs);
const emu = (S) => ns(S, emuNs(S));
const emuCard = (S) => { const s = emu(S), k = EMU_CARD.find((n) => typeof s[n] === "string"); return k ? s[k] : ""; };
const emuUp = (S) => !!emu(S).up || !!emu(S).starting || ["stop", "cancel", "busy"].includes((emu(S).run_btn || {}).mode);
const emulate = [
  { id: "setup", tab: emuNs, at: ['[data-guide="emu-setup"]'], head: "Set up the emulator", say: "Press this once. It installs what the emulator needs.",
    skip: (S) => !emu(S).setup_btn, done: (S) => !emu(S).setup_btn, next: true },
  { id: "game", tab: emuNs, at: ['[data-guide="emu-card"]'], head: "Pick the game's file", mark: emuCard,
    say: (S) => (emuCard(S) ? "One is picked already. Press Next to use it, or Browse… for another." : "Pick a stock card or update file, or one you built."),
    done: (S, base) => !!emuCard(S) && emuCard(S) !== base, next: (S) => !!emuCard(S) },
  { id: "play", tab: emuNs, at: ['[data-guide="emu-start"]'], head: "Start the game",
    say: "The game runs in its own window, with sound. Your file is never written to.", done: emuUp, next: "Not now", nextEnds: true },
  { id: "end", tab: emuNs, at: ['[data-guide="emu-start"]'], head: "It is starting", say: "The first start of a game takes longer. The same button stops it.", end: true },
];

const mp = (S) => ns(S, "modpack");
const transfer = [
  { id: "imgs", tab: "modpack", at: ['[data-guide="mp-imgs"]', "#mp-port_imgs"], head: "Pick the new card image", mark: (S) => mp(S).port_imgs || "",
    say: (S) => (mp(S).port_imgs ? "One is picked already. Press Next to use it, or Browse… for another."
      : "Press Browse… and pick the new stock card image. There is no need to extract it first."),
    skip: (S) => !mp(S).transfer_cap, done: (S, base) => !!mp(S).port_imgs && mp(S).port_imgs !== base, next: (S) => !!mp(S).port_imgs },
  { id: "news", tab: "modpack", at: ['[data-guide="mp-news"]'], head: "See what is new", say: "This lists what the new version adds. You can skip it.",
    skip: (S) => !mp(S).transfer_cap, next: true },
  { id: "port", tab: "modpack", at: ['[data-guide="mp-port"]'], head: "Port and build", mark: (S) => lastRun(S).n,
    say: "It extracts the new card, moves your mods onto it and builds it.", skip: (S) => !mp(S).transfer_cap,
    done: (S, base) => running(S) || lastRun(S).n !== base, next: "Not now", nextEnds: true },
  { id: "porting", tab: "modpack", at: [".statusbar"], head: "Working on it", wait: true, say: "The bar shows how far it is. You can keep using the app.",
    skip: (S) => !mp(S).transfer_cap || (!running(S) && !!lastRun(S).ok), done: (S) => !running(S) && !!lastRun(S).ok,
    back: (S) => (!running(S) && !lastRun(S).ok ? { id: "port", note: "That did not finish. The log says why." } : null) },
  { id: "export", tab: "modpack", at: ['[data-guide="mp-export"]'], head: "Save your mods", next: true, skip: (S) => !!mp(S).transfer_cap,
    say: "Export Mod Pack… puts all your changes in one zip. Then extract the new version into a project of its own." },
  { id: "import", tab: "modpack", at: ['[data-guide="mp-import"]'], head: "Bring them in", end: true, skip: (S) => !!mp(S).transfer_cap,
    say: "With the new version's project open, Import Mod Pack… puts your changes on it." },
  { id: "end", tab: "modpack", at: ['[data-guide="mp-port"]'], head: "Your mods have moved", end: true, say: "The log names anything it skipped." },
];

const install = [
  { id: "gear", at: ['.menu [data-guide="prereqs"]', ".sx-gear button"], head: "Open the settings", say: "Press the gear.",
    done: (S) => S.has('.menu [data-guide="prereqs"]') },
  { id: "prereqs", at: ['.menu [data-guide="prereqs"]', ".sx-gear button"], head: "Prerequisites", end: true,
    say: "This line says whether everything the app needs is in. Point at it to check again or to install what is missing." },
];

// ------------------------------------------------------------- the walks
const same = (kind) => () => kind;
const WALKS = {
  install: () => install,
  extract: () => [...chooseMaker("card"), ...extracting(null),
    { id: "extracted", tab: "extract", head: "Extracted", say: "Your project is ready. It opens by itself next time.", end: true,
      at: ['.rail [data-ns="video"]', '.rail [data-ns="images"]', '.rail [data-ns="audio"]', ".statusbar"], then: ["video", "images", "song"] }],
  song: () => [...chooseMaker("audio"), ...extracting(same("audio")), ...swap("audio")],
  video: () => [...chooseMaker("video"), ...extracting(same("video")), ...swap("video")],
  images: () => [...chooseMaker("images"), ...extracting(same("images")), ...swap("images")],
  text: () => [...chooseMaker("text"), ...extracting(same("text")), ...changeText],
  build: () => [...chooseMaker("write"), ...extracting(same("write")), ...build],
  flash: () => [...chooseMaker("write"), ...flash],
  multiboot: () => [...chooseMaker("multiboot"), ...multiboot],
  emulate: () => [...chooseMaker("emulate"), ...emulate],
  transfer: () => [...chooseMaker("modpack"), ...extracting(same("modpack")), ...transfer],
};

export function stepsFor(taskId) { return (WALKS[taskId] || (() => []))(); }

const val = (v, S) => (typeof v === "function" ? v(S) : v);

// The step as the card shows it.
export function viewOf(step, S) {
  return { id: step.id, tab: val(step.tab, S) || "", at: val(step.at, S) || [], head: val(step.head, S), say: val(step.say, S) || "",
    next: val(step.next, S) || false, nextEnds: !!step.nextEnds, wait: !!step.wait, end: !!step.end };
}

export const markOf = (step, S) => (step.mark ? step.mark(S) : undefined);
export const isDone = (step, S, base) => !step.end && !!(step.done && step.done(S, base));
export const backOf = (step, S) => (step.back ? step.back(S) : null);

// The step after `id` ("" for the first): the next one that has something to do.
export function stepAfter(steps, id, S) {
  for (let i = id ? steps.findIndex((s) => s.id === id) + 1 : 0; i < steps.length; i++)
    if (!(steps[i].skip && steps[i].skip(S))) return steps[i];
  return null;
}

// How many there are still to come after this one, for the card's count.
export function stepsLeft(steps, id, S) {
  const at = steps.findIndex((s) => s.id === id);
  let n = 0;
  for (const s of steps.slice(at + 1)) {
    if (s.count ? !s.count(S) : s.skip && s.skip(S)) continue;
    n += 1;
    if (s.end) break;
  }
  return n;
}

// What to offer when a walk is over: the first task of the step's `then` that this maker has.
export function nextTask(step, S, tasks) {
  for (const id of step.then || []) {
    const t = (tasks || []).find((x) => x.id === id);
    if (t && tabFor(t.tab, ns(S, "shell").tabs)) return t;
  }
  return null;
}

// ------------------------------------------------------------- keeping the place in a walk
const OK_MS = 550;       // how long the tick shows before the light moves on
const HOLD_MS = 700;     // what a tab picks by itself right after its list is in
const BACK_MS = 1500;    // a question or a run on its way in is not the ground going away

export class Runner {
  constructor(steps, S, now) {
    this.steps = steps;
    this.seen = [];
    this.step = null;
    this.over = false;
    this.enter(stepAfter(steps, "", S), S, now);
  }
  enter(step, S, now, note = "") {
    if (!step) { this.over = true; return; }
    const at = this.seen.indexOf(step.id);
    this.seen = at < 0 ? [...this.seen, step.id] : this.seen.slice(0, at + 1);
    this.step = step;
    this.note = note;
    this.ok = false;
    this.at = now;
    this.base = markOf(step, S);
    this.holdTill = step.hold && step.hold(S) ? now + HOLD_MS : 0;
    this.lostAt = 0;
  }
  // Looks at the app again. `asking`: a question is on the screen, so nothing is lost yet.
  tick(S, now, asking = false) {
    if (this.over) return;
    if (this.ok) {
      if (now >= this.okTill) this.go(S, now);
      return;
    }
    const st = this.step;
    if (st.hold && st.hold(S)) this.holdTill = now + HOLD_MS;
    if (now < this.holdTill) { this.base = markOf(st, S); return; }
    if (isDone(st, S, this.base)) { this.ok = true; this.okTill = now + OK_MS; return; }
    const back = asking ? null : backOf(st, S);
    if (!back) { this.lostAt = 0; return; }
    if (!this.lostAt) { this.lostAt = now; return; }
    if (now - this.lostAt >= BACK_MS) this.enter(this.steps.find((s) => s.id === back.id), S, now, back.note);
  }
  go(S, now) {
    if (this.step.end) { this.over = true; return; }
    this.enter(stepAfter(this.steps, this.step.id, S), S, now);
  }
  count(S) { return { i: this.seen.length, n: this.seen.length + (this.step.end ? 0 : stepsLeft(this.steps, this.step.id, S)) }; }
}

// ------------------------------------------------------------- a window on top of the page
// What it is, from the app's own open message (none for a window the page draws itself) and whether it shows progress:
// a file window (the step's own words fit it), a message to close, a box that only shows how far it is, or a question.
const ASKS = ["details", "conflicts", "pick", "prompt"];
export function topKind(m, busy) {
  if (m) return m.kind === "file" ? "file" : !ASKS.includes(m.kind) && (m.buttons || []).length < 2 ? "message" : "question";
  return busy ? "busy" : "question";
}
export const TOP_SAYS = {
  file: {},
  message: { say: "Read the message on the screen, then press OK." },
  busy: { head: "Working on it", say: "This takes a moment. Then the walk goes on." },
  question: { head: "One question first", say: "Answer the question on the screen, then the walk goes on." },
};

// ------------------------------------------------------------- where the card goes
// Beside the place where there is room (right, left, below, above), else the corner that covers least of it. No place
// to light: the middle, or with `aside` the bottom right corner, out of the way of what is being done.
export function placeCard(box, w, h, vw, vh, { pad = 8, gap = 16, edge = 12, aside = false } = {}) {
  const inX = (x) => Math.max(edge, Math.min(x, vw - w - edge)), inY = (y) => Math.max(edge, Math.min(y, vh - h - edge));
  if (!box) return aside ? { left: inX(vw), top: inY(vh - 40) } : { left: inX((vw - w) / 2), top: inY((vh - h) / 2) };
  const off = pad + gap;
  if (box.l + box.w + off + w < vw) return { left: box.l + box.w + off, top: inY(box.t) };
  if (box.l - off - w > 0) return { left: box.l - off - w, top: inY(box.t) };
  if (box.t + box.h + off + h < vh) return { left: inX(box.l), top: box.t + box.h + off };
  if (box.t - off - h > 0) return { left: inX(box.l), top: box.t - off - h };
  if (!aside) return { left: inX((vw - w) / 2), top: inY((vh - h) / 2) };
  if (box.w > vw * 0.6 && box.h > vh * 0.6) return { left: inX(vw), top: inY(vh - 40) };      // most of the window: no corner is clear of it
  let best = null;
  for (const left of [inX(vw), inX(0)]) for (const top of [inY(vh - 40), inY(0)]) {
    const over = Math.max(0, Math.min(left + w, box.l + box.w) - Math.max(left, box.l))
      * Math.max(0, Math.min(top + h, box.t + box.h) - Math.max(top, box.t));
    if (!best || over < best.over) best = { left, top, over };
  }
  return { left: best.left, top: best.top };
}

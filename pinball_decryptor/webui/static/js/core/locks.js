// Which tabs work on a project's extracted files, and why one can't be used
// yet (PAD-224).  The rail greys such a tab out, its page opens under a
// banner saying why, and the Select card tab lists every tab with what it
// can do before and after an extract.  ``project_state`` is the shell's
// (webui/extract_helpers.extract_state): undefined = not known yet (nothing
// is greyed), null = no project folder.

// "extract" = reads the files an extract pulls off the card; "project" =
// only saves its changes into a project folder.  PAD-1942: every tab that
// keeps its work in a project is here, so with no project open it greys out;
// the rest (Select card, Extract, Partitions, Compare, Emulate, Key Server,
// Visual Pinball, Network, Multi-boot, Test card) work without one.
export const NEEDS = {
  audio: "extract", video: "extract", images: "extract", text: "extract", scenes: "extract", themes: "extract",
  retheme: "extract",
  write: "extract", modpack: "extract",
  modes: "project", defaults: "project",
  vmodes: "project", playopts: "project", svcmenu: "project", attract: "project", lights: "project",
};

// What rail entry *t* needs: its tab's own answer for this manufacturer
// (webui/tabs/base.py rail_needs) over the table above; undefined = nothing.
export function needOf(t) {
  const need = t && t.needs != null ? t.needs : NEEDS[t && t.ns];
  return need === "none" ? undefined : need;
}

// what each Replace tab lists, in the words of its "Still extracting" banner
const SOON = { audio: "sounds", video: "videos", images: "pictures", text: "texts" };

// one line per tab for the Select card tab's list
export const WHAT = {
  partitions: "Browse the card's partitions and copy files off it.",
  compare: "Compare it with another card and see what changed.",
  emulate: "Run the game on this computer.",
  emulate_jjp: "Run the game on this computer.",
  key_server: "Keep the security keys in this PC and lend them over the network.",
  emulate_ap: "Run the game on this computer.",
  emulate_bof: "Run the game on this computer.",
  emulate_dp: "Run the game on this computer.",
  emulate_spooky: "Run the game on this computer from its update file.",
  emulate_pb: "Run the game on this computer from its update file (Predator so far).",
  emulate_cgc: "Run the game on this computer from its installer or card image.",
  emulate_sam: "Run the game on this computer from its code file or ROM zip.",
  emulate_pedretti: "Run Tales of the Arabian Nights on this computer from its update.",
  emulate_pinball2000: "Run the game on this computer from its chips.",
  emulate_spike1: "Run the game on this computer.",
  vpx: "Play a Visual Pinball table with this game behind it.",
  multiboot: "Put it on one card with other games behind a boot menu.",
  defaults: "Change the game's factory settings.",
  modes: "Make your own modes.",
  playstats: "See which shots you make and miss, and how scores change, for each player.",
  jjpmenu: "Add your own rows to the game's settings menu.",
  titlemenu: "Put the practice menu's lines in order and in folders.",
  pagemenu: "Pick the rows on the machine's settings page.",
  titleopts: "Handicaps, co-op, practice and more ways to play.",
  audio: "Replace sounds, music and call-outs.",
  video: "Replace videos.",
  images: "Replace pictures.",
  text: "Replace on-screen text.",
  color: "Correct your pictures' and videos' colors for the machine's screen.",
  scenes: "See each scene as the machine draws it; move, resize, recolour or add to it.",
  retheme: "See how much of the game you have replaced and what is left.",
  write: "Build a new card with your changes.",
  write_flash: "Flash a card image onto an SD card, or build one with your changes.",
  modpack: "Share your changes as a zip, or apply someone else's.",
};

// null when rail entry *t* can be used, else {short, long, need}.  *key*:
// shell.spike3_key - whether the user's Spike 3 OTP key is on file (PAD-1090)
export function tabLock(t, ps, key) {
  const need = needOf(t);
  const label = t.label;
  const tab = "The " + label + " tab";
  if (need === "spike3key") {
    if (key !== false) return null;
    return { need, short: "Needs your Spike 3 OTP key.",
      long: tab + " needs your Spike 3 machine's OTP key: the card is encrypted with it, and PAD never ships it. "
        + "Give it to PAD once, below, and every Spike 3 tab can use it." };
  }
  if (!need || ps === undefined) return null;
  if (need === "project") {
    if (ps) return null;
    return { need, short: "Needs a project: none is open.",
      long: tab + " keeps its changes in a project, and none is open. "
        + "Make a new project or open one you have." };
  }
  if (!ps) {
    return { need, short: "Needs an extract: there is no project folder yet.",
      long: tab + " works on the files an extract pulls off the card, and there is no project folder yet. "
        + "Select the card, then extract it into a project folder on the Extract tab." };
  }
  if (ps.archived) {
    return { need, short: "Needs an extract: this project is archived.",
      long: ps.name + " is archived, so its extracted files are not on disk and " + tab.charAt(0).toLowerCase() + tab.slice(1)
        + " has nothing to work on. Extract into it again to bring them back: your edits are set aside and restored automatically." };
  }
  if (ps.extracting) {
    // PAD-2280: a Replace tab opens as soon as the running Extract has listed its files
    if ((ps.open || []).includes(t.ns)) return null;
    const what = SOON[t.ns];
    return { need, short: what ? "Still extracting: the " + what + " are not listed yet." : "Still extracting: opens when it has finished.",
      long: what ? "Still extracting. The " + what + " open as soon as they are ready."
        : "Still extracting. " + tab + " opens when the Extract has finished." };
  }
  if (!ps.extracted && ps.incomplete) {
    return { need, short: "Needs an extract: the last one did not finish.",
      long: "The last Extract into " + ps.name + " was stopped before the end, so some files are missing. "
        + "Extract the card again to use " + tab.charAt(0).toLowerCase() + tab.slice(1) + ". Replacements you chose are kept." };
  }
  if (!ps.extracted) {
    return { need, short: "Needs an extract: nothing is extracted into this project yet.",
      long: "Nothing has been extracted into " + ps.name + " yet, so " + tab.charAt(0).toLowerCase() + tab.slice(1)
        + " has nothing to work on. Extract the card into this project folder first." };
  }
  return null;
}

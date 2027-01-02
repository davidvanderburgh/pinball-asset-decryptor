"""Keep the docs' "what each machine can do" in step with the app (PAD-2121).

The README's "Supported machines" table and the **Games:** / **Tabs:** /
**Inside the tabs:** lines of docs/guide/manufacturers.md are made here from
what the app itself shows: each platform's Capabilities run through the web
UI's own tab rules (WebWindow._gate), and its game list. Nothing in them is
typed by hand except the short notes in PLATFORMS below.

    python scripts/support_docs.py            # list what is out of date
    python scripts/support_docs.py --write    # rewrite those parts in place

tests/test_pad2121_support_docs.py fails while the docs are out of date, and
also when a plugin gains a Capabilities flag or the app gains a tab that this
file does not place yet (add it to TAB_LABELS / FEATURES / DETAIL_FLAGS).
"""
import dataclasses
import os
import re
import sys
import types

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

README = os.path.join(ROOT, "README.md")
GUIDE = os.path.join(ROOT, "docs", "guide", "manufacturers.md")

#: (manufacturer key, era, README name, guide heading, README note).  The note
#: is the one hand-written part: what the tab names alone don't say.
PLATFORMS = [
    ("ap", "", "American Pinball", "American Pinball", ""),
    ("bof", "", "Barrels of Fun", "Barrels of Fun",
     "Multi-boot is for Labyrinth. Bon Jovi can be extracted and emulated, but not written."),
    ("capcom", "", "Capcom", "Capcom",
     "Extract saves every sound as a WAV, and Write puts new ones on the sound chips to burn. "
     "PinMAME capture records the DMD animations with sound."),
    ("cgc", "", "Chicago Gaming Company", "Chicago Gaming Company",
     "Multi-boot is for all the remakes except Pulp Fiction."),
    ("data_east", "", "Data East (classic DMD)", "Data East (classic DMD)",
     "Sounds and songs can be replaced: Write makes new sound chips to burn. Checkpoint, Teenage "
     "Mutant Ninja Turtles and The Simpsons have an older sound board, so those are capture only."),
    ("dp", "", "Dutch Pinball", "Dutch Pinball", "Multi-boot is for The Big Lebowski."),
    ("jjp", "", "Jersey Jack Pinball", "Jersey Jack Pinball",
     "Emulate needs the game's own purple USB key."),
    ("pedretti", "", "Pedretti Gaming", "Pedretti Gaming",
     "Funhouse 2.0 kit: swap its voices, sounds, music, clips and "
     "pictures. "
     "Tales of the Arabian Nights Remake: swap its sounds and display "
     "pictures, and edit its text."),
    ("pb", "", "Pinball Brothers", "Pinball Brothers", "Multi-boot is for Alien, ABBA and Queen."),
    ("sega", "", "Sega (Whitestar DMD)", "Sega (Whitestar DMD)",
     "Sounds and songs can be replaced: Write makes new sound chips to burn."),
    ("spooky", "", "Spooky Pinball", "Spooky Pinball", ""),
    ("stern", "spike3", "Stern Spike 3", "Stern Pinball (Spike 3)",
     "Needs your own OTP key, pasted or as a keyfile. "
     "Write puts your edits back through the card's own encryption."),
    ("stern", "spike2", "Stern Spike 2", "Stern Pinball (Spike 2)",
     "Extract also reads Stern's own `.spk.zip` download."),
    ("stern", "spike1", "Stern Spike 1", "Stern Pinball (Spike 1)", ""),
    ("stern", "sam", "Stern SAM", "Stern Pinball (SAM)",
     "Replace Images covers stills, fonts and DMD animation frames."),
    ("stern", "whitestar", "Stern Whitestar", "Stern Pinball (Whitestar)",
     "Sounds and songs can be replaced: Write makes new sound chips to burn."),
    ("pinball2000", "", "Williams Pinball 2000", "Williams Pinball 2000",
     "Sounds only: reads the sound board's chip dumps and writes new ones to burn. "
     "Emulate plays the game from all the machine's chips."),
    ("williams", "", "Williams (WPC)", "Williams (WPC-era)",
     "Extract decodes DMD scenes, animations, fonts and sound from the ROM. "
     "Games with the DCS sound board (1993 to 1998) can have their sounds "
     "replaced: Write makes new sound chips to burn. Changed pictures and words go in a new game ROM."),
]

#: every tab the app's rail can show -> (name in the guide's Tabs line, group
#: in the README).  None leaves it out: Select Card is every platform's first
#: step, and the README keeps to the main features.
TAB_LABELS = {
    "Select Card": (None, None),
    "Extract": ("Extract", "Extract"),
    "Replace Audio": ("Replace Audio", "Replace Audio"),
    "Replace Video": ("Replace Video", "Replace Video"),
    "Replace Images": ("Replace Images", "Replace Images"),
    "Replace Text": ("Replace Text", "Replace Text"),
    "Scenes": ("Scenes", "Scenes"),
    "Color Profile": ("Color Profile", None),
    "Themes": ("Themes", None),                 # Simon (2026-12-16): the Themes tab
    "Retheme Map": ("Retheme Map", None),       # PAD-2288
    "Play Statistics": ("Play Statistics", None),  # PAD-2341
    "Write": ("Write", "Write"),
    "Mod Pack": ("Mod Pack", "Mod Pack"),
    "Partition Explorer": ("Partition Explorer", "Partition Explorer"),
    "Default Settings": ("Default Settings", "Default Settings"),
    "Compare": ("Compare", None),
    "Emulate": ("Emulate", "Emulate"),
    "Emulate JJP": ("Emulate", "Emulate"),
    "Key Server": ("Key Server", None),
    "Emulate Spike1": ("Emulate", "Emulate"),
    "Emulate AP": ("Emulate", "Emulate"),
    "Emulate BoF": ("Emulate", "Emulate"),
    "Emulate DP": ("Emulate", "Emulate"),
    "Emulate Spooky": ("Emulate", "Emulate"),
    "Emulate PB": ("Emulate", "Emulate"),
    "Emulate CGC": ("Emulate", "Emulate"),
    "Emulate SAM": ("Emulate", "Emulate"),
    "Emulate Pedretti": ("Emulate", "Emulate"),
    "Emulate Pinball 2000": ("Emulate", "Emulate"),
    "Multi-boot": ("Multi-boot", "Multi-boot"),
    "Test Card": ("Test Card", None),
    "Modes": ("Modes", "Modes"),
    "Attract": ("Attract", "Modes"),
    "Video Modes": ("Video Modes", "Modes"),
    "Play Options": ("Play Options", "Modes"),
    "Start Menu": ("Start Menu", "Modes"),     # Simon (2026-12-16): the start menu PAD draws
    "Network": ("Network", "Network"),
    "Plugins": ("Plugins", "Plugins"),
    "Service Menu": ("Service Menu", "Modes"),
    "Service Menu JJP": ("Service Menu", "Modes"),
    "Service Menu Page": ("Service Menu", "Modes"),
    "Start Menu Title": ("Start Menu", "Modes"),
    "Play Options Title": ("Play Options", "Modes"),
    "Expression Lights": ("Expression Lights", "Modes"),
    "Visual Pinball": ("Visual Pinball", "Visual Pinball"),
}

#: Capabilities flags that are a feature inside a tab rather than a tab of
#: their own: named on the guide's "Inside the tabs" line and in the README.
FEATURES = [
    ("capture", "PinMAME capture"),
    ("apply_delta", "Apply Delta"),
    ("direct_ssd", None),          # "Direct SD" / "Direct SSD", see feature_names
    ("flash_image", "Flash"),
    ("read_card_image", "Save card as image"),
    ("card_logs", "Save machine logs"),
    ("transcribe", "Auto-transcribe"),
    ("music_id", "Music ID"),
]

#: Capabilities flags the docs do not list by name: each shows a tab (named
#: through TAB_LABELS), or is an option or a detail inside one.
DETAIL_FLAGS = {
    # tabs, through the rail's own rules
    "extract", "write", "modpack", "emulate", "emulate_jjp", "emulate_spike1",
    "emulate_ap", "emulate_bof", "emulate_dp", "emulate_spooky", "emulate_pb", "emulate_cgc", "emulate_pedretti", "emulate_pinball2000", "emulate_sam",
    "multiboot", "modes", "jjp_modes", "spooky_modes", "pb_modes", "bof_modes", "ap_modes", "dp_modes", "spike1_modes", "cgc_modes", "pedretti_modes", "video_modes",
    "sam_feed", "whitestar_feed", "ped_feed",
    "replace_audio", "replace_video", "replace_image", "scenes", "replace_text", "translate",
    "partition_explorer", "settings_editor", "compare", "dmd_shades",
    "godot_scenes", "ap_screens",
    # options and details inside a tab
    "iso", "audio_duration_names", "dongle_extract", "asset_filters",
    "write_version_date", "audio_loop_inject", "audio_keep_length_override",
    "audio_level_offset", "audio_level_at_staging", "decode_dmd",
    "chain_deltas", "identify_card", "extract_categories_extra",
    "mod_transfer", "video_quality_report", "video_source_search", "animated_pictures",
}

#: README groups, in the order a row lists them
README_ORDER = ["Extract", "PinMAME capture", "Write", "Apply Delta", "Mod Pack",
                "Replace", "Scenes", "Default Settings", "Partition Explorer",
                "Direct SD", "Direct SD (read only)", "Direct SSD", "Flash",
                "Auto-transcribe", "Emulate", "Multi-boot", "Modes", "Network",
                "Plugins", "Visual Pinball"]
_REPLACE = ("Replace Audio", "Replace Video", "Replace Images", "Replace Text")


def _manufacturers():
    from pinball_decryptor.core import registry
    registry.load_plugins()
    return {m.key: m for m in registry.all_manufacturers()}


def _gates(mfr):
    """The rail's tabs for *mfr* as the app decides them, with the released
    previews on and Visual Pinball counted (it is a Windows tab, and the docs
    describe it whatever the OS this runs on)."""
    from pinball_decryptor.webui.window import WebWindow
    caps = mfr.capabilities
    stub = types.SimpleNamespace(
        modes_preview_on=lambda m=None: any(getattr(caps, f, False) for f in (
            "modes", "jjp_modes", "spooky_modes", "pb_modes", "bof_modes", "ap_modes", "dp_modes", "spike1_modes", "cgc_modes", "pedretti_modes")),
        video_modes_on=lambda m=None: any(getattr(caps, f, False)
                                          for f in WebWindow.VIDEO_MODE_FLAGS),
        vpx_preview_on=lambda: True)
    return WebWindow._gate(stub, mfr)


def feature_names(mfr):
    caps = mfr.capabilities
    out = []
    for flag, label in FEATURES:
        if not getattr(caps, flag, False):
            continue
        if flag == "direct_ssd":
            noun = "SD" if getattr(mfr, "direct_medium_noun", "SSD").startswith("SD card") else "SSD"
            label = "Direct " + noun
            if getattr(mfr, "direct_ssd_write", True) is False:
                label += " (read only)"
        out.append(label)
    return out


def platform_facts():
    """[{name, heading, note, games, tabs, features, readme}] in PLATFORMS order."""
    mfrs = _manufacturers()
    out = []
    for key, era, name, heading, note in PLATFORMS:
        mfr = mfrs[key]
        if hasattr(mfr, "set_era"):
            mfr.set_era(era)
        try:
            gates = _gates(mfr)
            tabs, groups = [], []
            for tab, shown in gates.items():
                if not shown:
                    continue
                guide_name, group = TAB_LABELS[tab]
                if guide_name and guide_name not in tabs:
                    tabs.append(guide_name)
                if group and group not in groups:
                    groups.append(group)
            if not mfr.capabilities.extract:
                # the Extract tab of a capture-only era only records under PinMAME
                groups = [g for g in groups if g != "Extract"]
            feats = feature_names(mfr)
            games = [g for g in mfr.games if (g.era or "") == era]
        finally:
            if hasattr(mfr, "set_era"):
                mfr.set_era("")
        out.append({"name": name, "heading": heading, "note": note,
                    "games": len(games), "tabs": tabs, "features": feats,
                    "readme": _readme_items(groups + feats)})
    return out


#: features the guide names but the README's short table leaves out
README_SKIP = {"Save card as image", "Save machine logs", "Music ID"}


def _readme_items(items):
    replace = [i.split(" ", 1)[1] for i in _REPLACE if i in items]
    items = [i for i in items if i not in _REPLACE and i not in README_SKIP]
    if replace:
        items.append("Replace")
    ordered = sorted(items, key=README_ORDER.index)
    if replace:
        ordered[ordered.index("Replace")] = "Replace " + "/".join(replace)
    return ordered


# ---------------------------------------------------------------- README

_TABLE_HEAD = "| Manufacturer | Games | What you can do |\n|---|---|---|\n"


def readme_table(facts):
    rows = []
    for f in facts:
        cell = ", ".join(f["readme"])
        if f["note"]:
            cell += ". " + f["note"]
        rows.append("| %s | %d | %s |" % (f["name"], f["games"], cell))
    return _TABLE_HEAD + "\n".join(rows) + "\n"


def fix_readme(text, facts):
    start = text.index(_TABLE_HEAD)
    end = text.index("\n\n", start) + 1
    return text[:start] + readme_table(facts) + text[end:]


# ---------------------------------------------------------------- guide

def _wrap_item(label, words, width=76):
    """A bullet "- **label** a, b, c" wrapped to *width*, continued with two spaces."""
    lines, cur = [], "- **%s**" % label
    parts = words.split(" ")
    for w in parts:
        if len(cur) + 1 + len(w) > width:
            lines.append(cur)
            cur = "  " + w
        else:
            cur += " " + w
    lines.append(cur)
    return "\n".join(lines) + "\n"


def _section_bounds(text, heading):
    m = re.search(r"^## %s\s*$" % re.escape(heading), text, re.M)
    if not m:
        raise KeyError("manufacturers.md has no '## %s' section" % heading)
    nxt = re.search(r"^## ", text[m.end():], re.M)
    return m.end(), (m.end() + nxt.start()) if nxt else len(text)


_ITEM = r"^- \*\*%s\*\*.*\n(?:  \S.*\n)*"


def own_name(platform, tab):
    """The tab's name on *platform*'s games: the maker's own words for its lights (PAD-2639)."""
    from pinball_decryptor.plugins import maker_lights
    key = next(p[0] for p in PLATFORMS if p[2] == platform)
    return maker_lights.PAGE_NAMES.get(key, tab) if tab == "Expression Lights" else tab


def fix_guide(text, facts):
    for f in facts:
        a, b = _section_bounds(text, f["heading"])
        sec = text[a:b]
        tabs = _wrap_item("Tabs:", ", ".join(own_name(f["name"], t) for t in f["tabs"]))
        inside = _wrap_item("Inside the tabs:", ", ".join(f["features"])) if f["features"] else ""
        if not re.search(_ITEM % r"Tabs:", sec, re.M):
            raise KeyError("'## %s' has no **Tabs:** line" % f["heading"])
        sec = re.sub(_ITEM % r"Inside the tabs:", "", sec, flags=re.M)
        sec = re.sub(_ITEM % r"Tabs:", lambda _m: tabs + inside, sec, count=1, flags=re.M)
        sec, n = re.subn(r"^(- \*\*Games:\*\* )\d+", lambda m: m.group(1) + str(f["games"]),
                         sec, count=1, flags=re.M)
        if not n:
            raise KeyError("'## %s' has no **Games:** line" % f["heading"])
        text = text[:a] + sec + text[b:]
    return text


# ---------------------------------------------------------------- checks

def unplaced():
    """Capabilities flags and rail tabs this file does not place yet."""
    from pinball_decryptor.core.registry import Capabilities
    flags = {fl.name for fl in dataclasses.fields(Capabilities)
             if isinstance(fl.default, bool)}
    placed = DETAIL_FLAGS | {f for f, _ in FEATURES}
    probs = ["Capabilities.%s: add it to FEATURES or DETAIL_FLAGS in scripts/support_docs.py" % f
             for f in sorted(flags - placed)]
    mfrs = _manufacturers()
    tabs = set(_gates(next(iter(mfrs.values()))))
    probs += ["tab %r: add it to TAB_LABELS in scripts/support_docs.py" % t
              for t in sorted(tabs - set(TAB_LABELS))]
    return probs


def drift():
    """(path, fixed text) for each page that is out of date."""
    facts = platform_facts()
    out = []
    for path, fix in ((README, fix_readme), (GUIDE, fix_guide)):
        with open(path, encoding="utf-8") as fh:
            text = fh.read()
        new = fix(text, facts)
        if new != text:
            out.append((path, new))
    return out


def main(argv):
    probs = unplaced()
    for p in probs:
        print(p)
    if probs:
        return 1
    stale = drift()
    for path, new in stale:
        rel = os.path.relpath(path, ROOT)
        if "--write" in argv:
            with open(path, "w", encoding="utf-8", newline="") as fh:
                fh.write(new)
            print("rewrote", rel)
        else:
            print("out of date:", rel)
    return 1 if stale and "--write" not in argv else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

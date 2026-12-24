"""Parity: what each platform can do, and every place the code keeps a
feature to some platforms only (PAD-2165).

New features land on Stern Spike 2 first, and "Spike 2 first" had quietly
become "Spike 2 only". Two things here keep that in view:

1. The parity matrix. Every feature (a tab of the app, a Capabilities
   feature, or a core feature with its own ``offered()`` check) against
   every platform, read from the code the app itself runs: the tab rules
   (WebWindow._gate, through scripts/support_docs.py) and each feature's
   check. It is written into docs/guide/parity.md; the README's table is
   PAD-2121's, from the same source.

       python scripts/parity.py            # list what is out of date
       python scripts/parity.py --write    # rewrite docs/guide/parity.md
       python scripts/parity.py --json     # the matrix and its gaps, for pad-triage's review
       python scripts/parity.py --gates    # every platform gate and its marker

2. Gate markers. Every place the code keeps a feature to one maker, era or
   CPU (``key == "stern"``, ``_era == "spike2"``, ``arch == "a64"``,
   ``is_spike3(prof)``, ``if spike3:``, a ``LEFT_OUT`` list...) carries a marker saying why, on its own line or in
   a comment within the three lines above it:

       if getattr(mfr, "key", "") != "stern":   # parity: PAD-2157
       # parity: Spike 3 cards are encrypted; this reads Spike 2's plain ext4
       if era == "spike2":

   A marker names the ticket that ports the feature (``PAD-n``), or gives
   the technical reason it stays where it is (a few words at least). An
   ``if`` that only picks each platform's own code for the same feature is
   a reason too ("each era reads its own format").

tests/test_pad2165_parity.py fails while the page is out of date, while a
gate has no marker, and while a feature is in neither ROWS nor the skip
lists here.
"""
import importlib
import importlib.util
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import support_docs  # noqa: E402

PAGE = os.path.join(ROOT, "docs", "guide", "parity.md")
PACKAGE = os.path.join(ROOT, "pinball_decryptor")

# ---------------------------------------------------------------- platforms

#: short column names, in support_docs.PLATFORMS order
SHORT = {
    "American Pinball": "AP", "Barrels of Fun": "BoF", "Capcom": "Capcom",
    "Chicago Gaming Company": "CGC", "Data East (classic DMD)": "DE",
    "Dutch Pinball": "DP", "Jersey Jack Pinball": "JJP", "Pedretti Gaming": "Pedretti",
    "Pinball Brothers": "PB", "Sega (Whitestar DMD)": "Sega", "Spooky Pinball": "Spooky",
    "Stern Spike 3": "Spike 3", "Stern Spike 2": "Spike 2", "Stern Spike 1": "Spike 1",
    "Stern SAM": "SAM", "Stern Whitestar": "Whitestar", "Williams (WPC)": "WPC",
}

#: ROM machines: the game is a CPU's ROM image with no operating system or
#: files of its own, so nothing can be installed onto it or run beside it.
ROM = {"Capcom", "DE", "Sega", "SAM", "Whitestar", "WPC"}

ROM_WHY = "a ROM machine"

#: features a ROM machine can still have: they work on its ROM images here
ROM_ROWS = {"Extract", "Replace Audio", "Replace Images", "Replace Text", "Write", "Copy update to USB stick",
            "Mod Pack", "Compare", "Emulate", "Visual Pinball",
            "PinMAME capture", "Auto-transcribe", "Music ID", "Default Settings"}

# ---------------------------------------------------------------- rows

#: core features with their own per-platform check (beyond the tab rules)
def _core(mod, fn="offered"):
    def probe(mfr):
        m = importlib.import_module("pinball_decryptor.core." + mod)
        return bool(getattr(m, fn)(mfr))
    return probe


def _score_feed(mfr):
    """A machine's scores sent to the app's Network tab: a score_feed module
    in its plugin (Stern's goes through the mode runtime)."""
    if mfr.key == "stern":
        return bool(mfr.capabilities.modes)
    from pinball_decryptor.plugins import proc_modes
    if mfr.key in proc_modes.MAKERS:            # American Pinball and Dutch Pinball share one
        return True
    try:
        return importlib.util.find_spec("pinball_decryptor.plugins.%s.score_feed" % mfr.key) is not None
    except ModuleNotFoundError:                 # a maker inside another plugin (capcom)
        return False


def _mode_boards(mfr):
    """Boards for shared custom modes (PAD-2293): every maker whose runtime plays modes and has the score feed."""
    if mfr.key == "stern":
        return bool(mfr.capabilities.modes)
    if not _score_feed(mfr):
        return False
    from pinball_decryptor.plugins import proc_modes
    m = (proc_modes.score_feed(mfr.key) if mfr.key in proc_modes.MAKERS
         else importlib.import_module("pinball_decryptor.plugins.%s.score_feed" % mfr.key))
    return hasattr(getattr(m, "_F", None), "boards_load")


def _music_modes(mfr):
    """Music modes and the other Audio-tab sound options (PAD-494, PAD-2134): a maker whose plugin
    offers them (Stern's run on Spike 2's sound banks only)."""
    from pinball_decryptor.core.registry import Manufacturer
    if mfr.key == "stern":                      # parity: Stern's music modes ride Spike 2's sound banks and records
        return mfr.current_era == "spike2"
    return type(mfr).sound_modes_offer is not Manufacturer.sound_modes_offer


def _see_in_game(mfr):
    """See it in the game (PAD-2289): a sound, clip or picture row whose right-click menu plays it in the
    running game. It runs in the Emulate tab, so the web app has the check."""
    from pinball_decryptor.webui import see_in_game
    return see_in_game.offered(mfr)


def _split_battle(mfr):
    """Split Flipper Battle (PAD-2078, PAD-2251): two players share one game, one on each flipper. It runs in
    Stern's mode runtime, on every title with a preset (split_battle.offered)."""
    if mfr.key != "stern":                      # parity: the battle is a mode of Stern's mode runtime
        return False
    return mfr.current_era in ("spike2", "spike3")  # parity: the mode runtime runs on Spike 2 and Spike 3 only


def _while_extracting(mfr):
    """Replace tabs that open while an Extract is still running (PAD-2280, core/extract_feed.py): every
    maker's pipeline takes the feed, so it is there wherever there is a Replace tab."""
    c = mfr.capabilities
    return bool(c.extract and (c.replace_audio or c.replace_video or c.replace_image or c.replace_text))


def _warm_start(mfr):
    from pinball_decryptor.plugins.stern import warm_start
    return warm_start.offered(mfr)


def _boot_steps(mfr):
    from pinball_decryptor.core import boot_steps
    return boot_steps.offered(mfr)


CORE_ROWS = [
    ("Remote access", _core("ssh_card")),
    ("Bluetooth", _core("bluetooth_card")),
    ("Wi-Fi options", _core("wifi_card")),
    ("Remote buttons", _core("remote_buttons")),
    ("Score feed", _score_feed),
    ("Mode boards", _mode_boards),
    ("Phone page", _core("phone_page")),
    ("League night", _core("phone_page")),        # PAD-2340 every maker with Score feed
    ("Music modes", _music_modes),
    ("Practice mode", _core("practice")),       # PAD-2004 Stern, PAD-2132 JJP, Spooky, PB
    ("Inactivity pauses timers", _core("idle_pause")),   # PAD-1022 Stern Spike 2, PAD-2164 JJP, Spooky, PB
    ("Accessibility", _core("accessibility")),  # PAD-1589 Stern, PAD-1607 Spike 3, PAD-2138 JJP, Spooky, PB
    ("Sharpen with AI", _core("sharpen")),      # PAD-2290 every maker with Replace Video or Images
    ("Pick while extracting", _while_extracting),
    ("Emulator starts without a boot after an edit", _warm_start),   # PAD-2281 Stern Spike 2
    ("Emulator boot shown as steps", _boot_steps),       # PAD-2348 Stern Spike 2 first
    ("Search by content", _core("picture_search")),      # PAD-2285, every maker with pictures or clips to replace
    ("Callouts by voice", _core("voice_groups")),        # PAD-2335 every maker with Auto-transcribe
    ("Translate", _core("translate")),                   # PAD-2336 Stern Spike 2
    ("See it in the game", _see_in_game),       # PAD-2289 every maker with an Emulate tab and a mode runtime
    ("Play statistics", _core("play_stats")),   # PAD-2341 the shots, game lengths and scores of recorded games
    ("Watch a Blocks mode run", _core("block_watch")),   # PAD-2338 Stern Spike 2 first
    ("Split Flipper Battle", _split_battle),    # PAD-2078 Godzilla, PAD-2251 every Spike 2 and Spike 3 title
    ("Insider Connected notice", _core("ic_notice")),   # PAD-2389 Stern Spike 2 and Spike 3
    ("Quiet hours", _core("quiet_hours")),       # PAD-2339 Stern Spike 2 first
    ("Copy update to USB stick", _core("usb_update")),   # PAD-2365 every maker whose games update from a stick
    ("Share reel", _core("share_reel")),         # PAD-2342 every maker with Replace Video
]

#: rows that belong to one platform by nature: (row, platforms it is for, why)
NATIVE = [
    ("Key Server", {"JJP"}, "only JJP games have a USB key for it to share"),
    ("Apply Delta", {"DP", "PB"}, "only Dutch Pinball and Pinball Brothers ship update deltas"),
    ("PinMAME capture", ROM, "only ROM machines run under PinMAME"),
    ("Test Card", {"Spike 2", "Spike 3"}, "only Stern Spike 2 and Spike 3 have a factory test card"),
    ("Insider Connected notice", {"Spike 2", "Spike 3"},
     "only Stern Spike 2 and Spike 3 games have Insider Connected"),
]

#: open tickets that port a feature to more platforms: row -> [(ticket, [platforms])].
#: The matrix shows the ticket in the cells it covers. When the ticket ships,
#: its cells turn into "on" by themselves and the entry here can go.
PORTS = {
    "Replace Text": [("PAD-2159", ["SAM", "JJP", "Spooky", "BoF", "DP"])],
}


#: rows a few platforms can't take, for a reason found when the feature was ported:
#: (row, platforms, why). Shown as · with the reason under the table.
CANT = [
    ("Pick while extracting", {"Capcom", "DE", "Sega", "Whitestar", "WPC"},
     "these have no Replace tabs to open while an Extract runs"),
    ("Scenes", {"JJP", "PB", "Pedretti", "DP"},
     "Jersey Jack, Pinball Brothers and Pedretti draw their screens in compiled code, "
     "and Dutch Pinball's screens are Python code and encoded clips, so there is no "
     "layout file to edit (PAD-2160)"),
    ("Copy update to USB stick", {"Capcom", "DE", "Sega", "Whitestar", "WPC"},
     "these take new code as ROM chips, not from a USB stick"),
    ("Copy update to USB stick", {"Spike 1", "Spike 2", "Spike 3", "CGC", "JJP"},
     "Write makes a whole card or drive for a Stern Spike or Chicago Gaming machine, not an update file, "
     "and Jersey Jack's Write already makes the install stick itself"),
    ("See it in the game", {"Spike 1"},
     "a Spike 1 game's modes can't play a file of your own, and its emulator runs the card as it "
     "is, without the project's edits"),
]


def _native(row):
    for name, plats, why in NATIVE:
        if name == row:
            return plats, why
    return None, None


# ---------------------------------------------------------------- the matrix

def matrix():
    """{"platforms": [short], "rows": [{"row", "cells": {short: "on"|"PAD-n"|"n/a"|""}}],
    "reasons": {(row, short): why}} in a json-friendly shape."""
    facts = support_docs.platform_facts()
    mfrs = support_docs._manufacturers()
    plats = [SHORT[f["name"]] for f in facts]
    have = {}                                   # short -> set of row names it has
    for (key, era, name, _h, _n), f in zip(support_docs.PLATFORMS, facts):
        rows = set(f["tabs"]) | {_feature_row(x) for x in f["features"]}
        mfr = mfrs[key]
        if hasattr(mfr, "set_era"):
            mfr.set_era(era)
        try:
            rows |= {r for r, probe in CORE_ROWS if probe(mfr)}
        finally:
            if hasattr(mfr, "set_era"):
                mfr.set_era("")
        have[SHORT[name]] = rows
    order = []
    for guide_name, _group in support_docs.TAB_LABELS.values():
        if guide_name and guide_name not in order:
            order.append(guide_name)
    for _flag, label in support_docs.FEATURES:
        r = _feature_row(label or "Direct SD")
        if r not in order:
            order.append(r)
    order += [r for r, _ in CORE_ROWS]
    out, reasons = [], {}
    for row in order:
        if not any(row in have[p] for p in plats):
            continue                            # a tab no platform shows today
        native, why = _native(row)
        cells = {}
        for p in plats:
            if row in have[p]:
                cells[p] = "on"
                continue
            port = next((t for t, ps in PORTS.get(row, []) if p in ps), "")
            cant = next((w for r, ps, w in CANT if r == row and p in ps), "")
            if port:
                cells[p] = port
            elif cant:
                cells[p] = "n/a"
                reasons[(row, p)] = cant
            elif native is not None and p not in native:
                cells[p] = "n/a"
                reasons[(row, p)] = why
            elif p in ROM and row not in ROM_ROWS:
                cells[p] = "n/a"
                reasons[(row, p)] = ROM_WHY
            else:
                cells[p] = ""
        out.append({"row": row, "cells": cells})
    return {"platforms": plats, "rows": out, "reasons": reasons}


def _feature_row(label):
    """One row for Direct SD / Direct SSD / read only: the same feature."""
    return "Direct card access" if label.startswith("Direct S") else label


def gaps(m=None):
    """[(row, platform, ticket)] for every cell that could be on and is not.
    ticket is the PAD-n porting it, or ""."""
    m = m or matrix()
    out = []
    for r in m["rows"]:
        for p in m["platforms"]:
            c = r["cells"][p]
            if c == "" or c.startswith("PAD-"):
                out.append((r["row"], p, c))
    return out


# ---------------------------------------------------------------- the page

_BEGIN = "<!-- parity matrix: made by scripts/parity.py, do not edit by hand -->\n"
_END = "<!-- end of parity matrix -->\n"
_MARK = {"on": "✓", "n/a": "·", "": ""}


def page_table(m):
    plats = m["platforms"]
    lines = ["| Feature | " + " | ".join(plats) + " |",
             "|---|" + "|".join([":-:"] * len(plats)) + "|"]
    for r in m["rows"]:
        cells = [_MARK.get(r["cells"][p], r["cells"][p]) for p in plats]
        lines.append("| %s | %s |" % (r["row"], " | ".join(cells)))
    g = gaps(m)
    counts = []
    for p in plats:
        on = sum(1 for r in m["rows"] if r["cells"][p] == "on")
        could = on + sum(1 for row, q, _t in g if q == p)
        counts.append("%d%%" % round(100 * on / could) if could else "-")
    lines.append("| **Share of what applies** | " + " | ".join(counts) + " |")
    rom = sorted({r for (r, p), why in m["reasons"].items() if p in ROM and why == ROM_WHY})
    notes = ["", "Why a cell is · (can't apply there):", "",
             "- **ROM machines** (%s) run a game from a CPU's ROM with no operating system "
             "or files, so these can't go on them: %s." % (", ".join(p for p in m["platforms"] if p in ROM),
                                                           ", ".join(rom))]
    for row, _plats, why in NATIVE + CANT:
        if any(r == row for r, _p in m["reasons"]):
            notes.append("- **%s**: %s." % (row, why))
    return _BEGIN + "\n".join(lines + notes) + "\n" + _END


def fix_page(text, m):
    a = text.index(_BEGIN)
    b = text.index(_END) + len(_END)
    return text[:a] + page_table(m) + text[b:]


def drift():
    """The page's fixed text, or None when it is up to date."""
    with open(PAGE, encoding="utf-8") as fh:
        text = fh.read()
    new = fix_page(text, matrix())
    return None if new == text else new


# ---------------------------------------------------------------- gate markers

#: what a platform gate looks like: a maker, era or CPU compared or listed
GATE = re.compile(
    r"""[!=]=\s*['"](stern|spike[123]|sam|whitestar|a64|armv7)['"]"""
    r"""|['"](stern|spike[123]|a64)['"]\s*[!=]="""
    r"""|\bin\s*[(\[{][^)\]}]*['"](stern|spike[123]|a64)['"]"""
    r"""|\b[A-Z_]*LEFT_OUT\s*="""
    # a helper that asks the era (is_spike3(prof), project_is_spike3(p)) ...
    r"""|(?<!def )\b\w*is_spike[123]\w*\("""
    # ... or a flag holding the answer, tested in a condition (if spike3:, and not a64)
    r"""|\b(if|elif|and|or|not)\s+(not\s+)?(spike[123]|s3|is_s3|a64|is_s2)\b(?!\s*[=(\[.])""")
MARKER = re.compile(r"#\s*parity:\s*(.*)$")
TICKET = re.compile(r"\bPAD-\d+\b")
ABOVE = 3


def marker_ok(text):
    """A marker names a ticket or says why in three words or more."""
    text = text.strip()
    return bool(TICKET.search(text)) or len(re.findall(r"[A-Za-z0-9']+", text)) >= 3


def _code_part(line):
    """The line without a trailing comment or a string's contents, roughly:
    enough that a gate in a comment or a docstring is not counted."""
    s = line.lstrip()
    if s.startswith("#"):
        return ""
    return line.split("  #", 1)[0]


def gates(root=PACKAGE):
    """[(relpath, lineno, line, marker or None)] for every gate in the package."""
    out = []
    for d, _dirs, files in os.walk(root):
        if "__pycache__" in d:
            continue
        for fn in sorted(files):
            if not fn.endswith(".py"):
                continue
            path = os.path.join(d, fn)
            with open(path, encoding="utf-8") as fh:
                lines = fh.read().split("\n")
            in_doc = False
            for i, line in enumerate(lines):
                # skip docstrings: a triple quote toggles them (good enough here)
                if line.count('"""') % 2 == 1:
                    in_doc = not in_doc
                    continue
                if in_doc:
                    continue
                if not GATE.search(_code_part(line)):
                    continue
                mark = None
                for j in range(i, max(-1, i - ABOVE - 1), -1):
                    m = MARKER.search(lines[j])
                    if m and (j == i or lines[j].lstrip().startswith("#")):
                        mark = m.group(1).strip()
                        break
                out.append((os.path.relpath(path, ROOT).replace(os.sep, "/"), i + 1,
                            line.strip(), mark))
    return out


def unmarked(found=None):
    return [g for g in (found if found is not None else gates())
            if g[3] is None or not marker_ok(g[3])]


# ---------------------------------------------------------------- main

def as_json():
    m = matrix()
    found = gates()
    tickets = {}
    for _f, _n, _l, mark in found:
        for t in TICKET.findall(mark or ""):
            tickets[t] = tickets.get(t, 0) + 1
    return {
        "platforms": m["platforms"],
        "rows": m["rows"],
        "gaps": [{"row": r, "platform": p, "ticket": t} for r, p, t in gaps(m)],
        "gates": len(found),
        "gate_tickets": tickets,
        "unmarked": ["%s:%d" % (f, n) for f, n, _l, _m in unmarked(found)],
    }


def main(argv):
    if "--json" in argv:
        print(json.dumps(as_json(), indent=1))
        return 0
    if "--gates" in argv:
        for f, n, line, mark in gates():
            print("%s:%d  %s  [%s]" % (f, n, line[:70], mark or "NO MARKER"))
        return 0
    bad = unmarked()
    for f, n, line, _m in bad:
        print("no parity marker: %s:%d  %s" % (f, n, line[:80]))
    new = drift()
    if new is not None:
        if "--write" in argv:
            with open(PAGE, "w", encoding="utf-8", newline="") as fh:
                fh.write(new)
            print("rewrote", os.path.relpath(PAGE, ROOT))
        else:
            print("out of date:", os.path.relpath(PAGE, ROOT))
            return 1
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

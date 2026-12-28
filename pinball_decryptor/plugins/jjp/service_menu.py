"""The JJP game's CUSTOM CODE page as the machine will show it, and its rows edited (PAD-2019).

David: "Should we have a visual editor for the settings menu as a tab in JJP games like we do for spike2 games?"
On Spike 2 the app's rows take over spare rows of the game's own (plugins/stern/service_menu.py, PAD-1382), so that
tab mostly says WHERE each one lands. On a JJP game every row of ours sits on one page of its own, CUSTOM CODE, the
last entry of SETTINGS (tools/jjp_emu/jjpmodes.c cc_thread), so this tab is about WHAT is on it:

  * the stock rows the runtime adds for the game itself (mkjjpmodes.STOCK_SETTINGS, "Pause Timers in Shooter
    Lane"): on the card or not, and their default - title.cfg ``stock_setting = <key> | <default>`` or
    ``<key> | off the card``; no line is the row on the card with its own default;
  * each mode's rows - its ``setting = key | Label | values | default | help`` lines - edited as fields and checked
    as the runtime reads them (mkjjpmodes.parse_setting); rows a mode's C++ declares (``.settings``) are shown too,
    read from its .cpp, but edited there.

The page is drawn the way the runtime builds it, checked against the emulator (Godfather 02.03,
artifacts/PAD-2019/after_custom_code.png): STOCK GAME's rows first, then each mode's under its name in capitals, in
the runtime's load order (file name); a mode's .mode rows before its code's; a key repeated in one mode: the later
line wins, in the earlier one's place.
"""
from __future__ import annotations

import os
import re

from . import custom_modes as CM

PAGE_TITLE = "CUSTOM CODE"
STOCK_HEADING = "STOCK GAME"
#: the per-player handicap and difficulty rows (title.cfg handicap / difficulty, PAD-2130)
LEVEL_HEADING = "HANDICAP"
#: PAD-2137: the Co-op Play row's heading (jjpmodes.c cc_thread)
COOP_HEADING = "CO-OP PLAY"
#: PAD-2132: the practice rows' heading (jjpmodes.c cc_thread)
PRACTICE_HEADING = "PRACTICE"
#: PAD-2138: the Color Blind and Spoken Scores rows' heading (jjpmodes.c cc_thread)
ACCESS_HEADING = "ACCESSIBILITY"
#: PAD-2134: the Music Mode and loudness rows' heading (jjpmodes.c cc_thread)
MUSIC_HEADING = "MUSIC MODES"
#: PAD-2497: the Theme row's heading (jjpmodes.c cc_thread), and TH_HELP, TH_NAMES and TH_NAME - 1
THEME_HEADING = "THEMES"
THEME_HELP = "Picks the game's look. Pictures change at the next power up."
THEMES_MAX = 8
_THEME_NAME_MAX = 23
#: jjpmodes.c PS_MODE_HELP and PS_LOUD_HELP, word for word (the machine adds " X by default.")
MUSIC_HELP = "Picks the game's sound set."
LOUD_HELP = "Turns music mode %d's sounds up or down, in dB."
#: padsounds.h PS_MODES and PS_NAME - 1
MUSIC_MODES_MAX = 8
_MUSIC_NAME_MAX = 23
#: PAD-2133: the Saved Progress row's heading (jjpmodes.c cc_thread)
SAVED_HEADING = "SAVED PROGRESS"
COMP_HEADING = "COMPETITION"                     # PAD-2131: the Prolonged Competition row
QUIET_HEADING = "QUIET HOURS"                    # PAD-2488: the Quiet Hours row
#: PAD-2489: the captions' rows, title.cfg captions
CAPTION_HEADING = "CAPTIONS"
INITIALS_HEADING = "SCORE FEED"                    # PAD-2645: the Score Feed Initials row
IDLE_HEADING = "TIMERS"                          # PAD-2164: the Inactivity Pauses Timers row
#: the game's menu: where the page is
WHERE = "SETTINGS, CUSTOM CODE (the last entry)"
#: a code row: one string literal of the .cpp that reads as a setting line
_LITERAL = re.compile(r'"((?:[^"\\]|\\.)*)"')


def mk():
    return CM.mk()


def _lines(v):
    return [x.strip() for x in (v or "").splitlines() if x.strip()]


# ---------------------------------------------------------------- stock rows
def stock_choices(title_cfg):
    """{key: default or None (off the card)} from title.cfg's stock_setting lines (the last line of a key wins)."""
    out = {}
    for line in _lines(title_cfg.get("stock_setting")):
        problem, got = mk().parse_stock_setting(line)
        if not problem:
            out[got[0]] = got[1]
    return out


def stock_rows(title_cfg):
    """[{key, label, values, default, shipped, on, help}] of the stock rows, as this card has them."""
    picked = stock_choices(title_cfg)
    rows = []
    for key, label, vals, shipped, help_ in mk().STOCK_SETTINGS:
        on = not (key in picked and picked[key] is None)
        default = picked.get(key) or shipped
        rows.append({"key": key, "label": label, "values": [v.strip() for v in vals.split(",")],
                     "default": default, "shipped": shipped, "on": on,
                     "help": mk().stock_help(help_, default), "source": "stock"})
    return rows


def set_stock(title_cfg, key, on=True, default=None):
    """title.cfg's values with stock row *key* on/off the card and its *default*: a line only where the card
    differs from the row as the runtime ships it."""
    row = next((r for r in mk().STOCK_SETTINGS if r[0] == key), None)
    if row is None:
        raise ValueError("%s is not a stock row" % key)
    names = [v.strip() for v in row[2].split(",")]
    if default is not None:
        hit = [n for n in names if n.lower() == str(default).strip().lower()]
        if not hit:
            raise ValueError("%s is not one of %s" % (default, row[2]))
        default = hit[0]
    picked = stock_choices(title_cfg)
    old = picked.get(key, row[3])
    if not on:
        picked[key] = None
    else:
        picked[key] = default or (old if old is not None else row[3])
    lines = []
    for k, _l, _v, shipped, _h in mk().STOCK_SETTINGS:
        if k not in picked:
            continue
        if picked[k] is None:
            lines.append("%s | %s" % (k, mk().STOCK_OFF))
        elif picked[k] != shipped:
            lines.append("%s | %s" % (k, picked[k]))
    out = dict(title_cfg)
    out["stock_setting"] = "\n".join(lines)
    return out


# ---------------------------------------------------------------- mode rows
def row_line(row):
    """A row dict (key, label, values text, default, help) -> its ``setting`` line."""
    parts = [str(row.get(k) or "").replace("|", "/").replace("\n", " ").strip()
             for k in ("key", "label", "values", "default", "help")]
    while len(parts) > 3 and not parts[-1]:
        parts.pop()
    return " | ".join(parts)


def _field_row(line, source):
    """One setting line -> the tab's row: its fields as typed, and what the runtime would make of it."""
    f = [x.strip() for x in line.split("|", 4)] + [""] * 5
    problem, got = mk().parse_setting(line)
    row = {"key": f[0], "label": f[1], "values_text": f[2], "default_text": f[3], "help": f[4],
           "line": line, "source": source, "problem": problem or "", "warn": ""}
    if got:
        row["values"] = got["values"]
        row["default"] = got["values"][got["default"]]
        if got["help"] and "by default" not in got["help"].lower():
            row["warn"] = "Say the default in the help line (\"%s by default.\")." % row["default"]
    else:
        row["values"], row["default"] = [], ""
    return row


def code_lines(label, mode_values):
    """The setting lines a mode's C++ declares (its .settings list), read from <code>.cpp: every string literal
    that reads as a setting line (the runtime takes them at load, after the .mode file's)."""
    code = (mode_values.get("code") or "").strip()
    if not code:
        return []
    path = os.path.join(CM.title_dir(label), code + ".cpp")
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            text = f.read()
    except OSError:
        return []
    i = text.find(".settings")
    if i < 0:
        return []
    out = []
    for lit in _LITERAL.findall(text):
        lit = lit.replace('\\"', '"').replace("\\\\", "\\")
        if lit.count("|") >= 2 and mk().parse_setting(lit)[1] is not None:
            out.append(lit)
    return out


def mode_heading(fn, values):
    """The runtime's heading for a mode: its name (else the file's stem) in capitals."""
    name = (values.get("name") or "").strip() or fn[:-5]
    return name.upper()


def mode_rows(label, fn, values=None):
    """[row] of one mode: its .mode lines (editable), then its code's (read only); a key repeated: the later
    line wins, in the earlier one's place (jjpmodes.c cc_declare)."""
    values = CM.read_mode(label, fn) if values is None else values
    rows = []
    for idx, line in enumerate(_lines(values.get("setting"))):
        r = _field_row(line, "mode")
        r["index"] = idx
        rows.append(r)
    for line in code_lines(label, values):
        rows.append(_field_row(line, "code"))
    shown, at = [], {}
    for r in rows:
        if r["problem"]:
            continue
        if r["key"] in at:                     # the later line wins, in the earlier one's place
            earlier = shown[at[r["key"]]]
            earlier["warn"] = "The key %s is used again below; that row wins." % r["key"]
            shown[at[r["key"]]] = r
        else:
            at[r["key"]] = len(shown)
            shown.append(r)
    return rows, shown


def set_mode_rows(label, fn, lines):
    """Write mode *fn*'s setting lines (the rest of the file as it was)."""
    vals = CM.read_mode(label, fn)
    vals["setting"] = "\n".join(l for l in (x.strip() for x in lines) if l)
    CM.write_mode(label, fn, vals)


def new_key(existing):
    n = 1
    while "row%d" % n in existing:
        n += 1
    return "row%d" % n


def uses_saved(label):
    """PAD-2133: whether a blocks mode of *label* keeps a variable over games (its code then saves progress)."""
    from . import block_modes as BM
    import json
    d = CM.title_dir(label)
    try:
        names = [n for n in os.listdir(d) if n.endswith(".blocks.json")]
    except OSError:
        return False
    for n in names:
        try:
            with open(os.path.join(d, n), encoding="utf-8") as fh:
                if BM.uses_saved(json.load(fh)):
                    return True
        except (OSError, ValueError):
            continue
    return False


# ---------------------------------------------------------------- the page
def music_names(text):
    """sounds.cfg text -> the MUSIC MODE row's values as the machine spells them (padsounds.h ps_load and
    jjpmodes.c ps_rows); [] when the cfg has no music modes."""
    for line in str(text or "").splitlines():
        f = line.rstrip("\r\n").split("\t")
        if f[0] != "modes" or len(f) < 3:
            continue
        try:
            n = min(int(f[1]), MUSIC_MODES_MAX)
        except ValueError:
            continue
        given = f[2].split("|")
        names = []
        for k in range(max(n, 1)):
            v = given[k][:_MUSIC_NAME_MAX] if k < len(given) else ""
            v = v.replace(",", " ").strip()
            names.append(v or ("Mode %d" % (k + 1) if k else "Original"))
        return names if len(names) >= 2 else []
    return []


def theme_rows(label):
    """PAD-2497: [the THEME row] when the title's themes.cfg (the Themes tab) has two or more themes, else []."""
    from .. import mode_themes as MT
    try:
        with open(MT.cfg_path(CM.title_dir(label, seed=False)), encoding="utf-8") as f:
            given = next((ln.rstrip("\r\n").split("\t")[2].split("|") for ln in f if ln.startswith("names\t")), [])
    except (OSError, IndexError):
        return []
    names = [n[:_THEME_NAME_MAX].replace(",", " ").strip() or "Theme %d" % (i + 1)
             for i, n in enumerate(given[:THEMES_MAX])]
    if len(names) < 2:
        return []
    return [{"key": "theme", "label": "Theme", "values": names, "default": names[0],
             "help": mk().stock_help(THEME_HELP, names[0])}]


def music_rows(label):
    """[{key, label, values, default, help}]: the MUSIC MODE row and each mode's loudness, when the title's
    sounds.cfg (the Audio tab's music modes) has two or more modes."""
    from .. import mode_sounds as MS
    try:
        with open(MS.cfg_path(CM.title_dir(label, seed=False)), encoding="utf-8") as f:
            names = music_names(f.read())
    except OSError:
        return []
    if not names:
        return []
    rows = [{"key": "musicmode", "label": "Music Mode", "values": names, "default": names[0],
             "help": mk().stock_help(MUSIC_HELP, names[0])}]
    for m in range(1, len(names) + 1):
        rows.append({"key": "mloud%d" % m, "label": "Mode %d Loudness" % m,
                     "values": [str(v) for v in range(-12, 13)], "default": "0",
                     "help": mk().stock_help(LOUD_HELP % m, "0")})
    return rows


def initials_rows(label):
    """PAD-2645: [the Score Feed Initials row] when the title's score feed asks the players for their initials."""
    from . import score_feed as JF
    try:
        with open(JF.cfg_path(label), encoding="utf-8") as f:
            return mk().initials_rows(f.read())
    except OSError:
        return []


def page(label):
    """The CUSTOM CODE page and the editing state of every row: {title, where, sections, modes, max_rows}.
    Each section is {heading, file, rows} (the page's rows, as the machine draws them); *modes* is every mode with
    all its rows for the editor, problems included."""
    title_cfg = CM.read_title(label)
    sections, modes, total = [], [], 0
    stock = stock_rows(title_cfg)
    on = [r for r in stock if r["on"]]
    if on:
        sections.append({"heading": STOCK_HEADING, "file": "", "rows": on})
        total += len(on)
    levels = [dict(r, source="level") for r in mk().level_rows(title_cfg)]   # PAD-2130: title.cfg asks for them
    if levels:
        sections.append({"heading": LEVEL_HEADING, "file": "", "rows": levels})
        total += len(levels)
    coop = [dict(r, source="level") for r in mk().coop_rows(title_cfg)]      # PAD-2137: title.cfg coop
    if coop:
        sections.append({"heading": COOP_HEADING, "file": "", "rows": coop})
        total += len(coop)
    comp = [dict(r, source="level") for r in mk().comp_rows(title_cfg)]      # PAD-2131: title.cfg competition
    if comp:
        sections.append({"heading": COMP_HEADING, "file": "", "rows": comp})
        total += len(comp)
    idle = [dict(r, source="level") for r in mk().idle_rows(title_cfg)]      # PAD-2164: title.cfg idle_pause
    if idle:
        sections.append({"heading": IDLE_HEADING, "file": "", "rows": idle})
        total += len(idle)
    quiet = [dict(r, source="level") for r in mk().quiet_rows(title_cfg)]    # PAD-2488: title.cfg quiet_hours
    if quiet:
        sections.append({"heading": QUIET_HEADING, "file": "", "rows": quiet})
        total += len(quiet)
    practice = [dict(r, source="level") for r in mk().practice_rows(title_cfg)]  # PAD-2132: title.cfg practice
    if practice:
        sections.append({"heading": PRACTICE_HEADING, "file": "", "rows": practice})
        total += len(practice)
    access = [dict(r, source="level") for r in mk().access_rows(title_cfg)]  # PAD-2138: title.cfg accessibility
    if access:
        sections.append({"heading": ACCESS_HEADING, "file": "", "rows": access})
        total += len(access)
    said = [dict(r, source="level") for r in mk().caption_rows(title_cfg)]   # PAD-2489: title.cfg captions
    if said:
        sections.append({"heading": CAPTION_HEADING, "file": "", "rows": said})
        total += len(said)
    themes = [dict(r, source="level") for r in theme_rows(label)]             # PAD-2497: the Themes tab's themes
    if themes:
        sections.append({"heading": THEME_HEADING, "file": "", "rows": themes})
        total += len(themes)
    music = [dict(r, source="level") for r in music_rows(label)]             # PAD-2134: the Audio tab's music modes
    if music:
        sections.append({"heading": MUSIC_HEADING, "file": "", "rows": music})
        total += len(music)
    saved = [dict(r, source="level") for r in mk().saved_rows(title_cfg, uses_saved(label))]   # PAD-2133
    if saved:
        sections.append({"heading": SAVED_HEADING, "file": "", "rows": saved})
        total += len(saved)
    asks = [dict(r, source="level") for r in initials_rows(label)]           # PAD-2645: the Network tab's Score feed
    if asks:
        sections.append({"heading": INITIALS_HEADING, "file": "", "rows": asks})
        total += len(asks)
    for fn in CM.mode_files(label):
        vals = CM.read_mode(label, fn)
        rows, shown = mode_rows(label, fn, vals)
        heading = mode_heading(fn, vals)
        modes.append({"file": fn, "heading": heading, "rows": rows})
        if shown:
            sections.append({"heading": heading, "file": fn, "rows": shown})
            total += len(shown)
    return {"title": PAGE_TITLE, "where": WHERE, "stock": stock, "sections": sections, "modes": modes,
            "rows": total, "max_rows": CC_MAX, "help_max": mk().SETTING_HELP_MAX,
            "label_max": mk().SETTING_LABEL_MAX}


#: jjpmodes.c CC_MAX: the rows the page takes, stock and modes together
CC_MAX = 48

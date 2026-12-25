"""The Replace Text tab's rules, free of any UI.

Moved here unchanged from the Tk window's Replace Text helpers
(``gui/main_window.py``: ``_text_scene_label`` .. ``_text_row_matches``,
``_text_program_note``, ``_text_too_long_message``,
``_pending_text_status``), because the Tk window goes away at the cut-over
and the web tab, its tests and the Write tab's pending list all need the
same verdicts: what a row's Max is, whether it grows, what a filter shows,
what Replace everywhere would do.

Rows are the manifest's dicts (``core.text_manifest.load``):
``{"path", "original", "replacement", ["budget"], ["grow"], ["fixed"],
["unused"]}``.
"""

import re

#: The longest a scene line may be typed: the same one-line cap as the game
#: program's (progtext.MAX_EDIT_LEN).  A scene string has no slot limit of its
#: own (Write re-serialises the scene at the new length) but its box on
#: screen is a fixed template, so a Max the user can see beats an open one.
TEXT_SCENE_MAX = 96

#: The two fixed entries in the Scene dropdown.  SCENE_PROGRAM doubles as the
#: "not a scene file" selector inside the row filter.
SCENE_ALL = "All scenes"
SCENE_PROGRAM = "Game program"

#: Show: All / Changed / Unchanged (the Replace tabs' shared values).
CHANGE_FILTER_VALUES = ("All", "Changed", "Unchanged")


def scene_label(path):
    """A compact, distinguishing label for a scene path.  Spike 2 scenes are
    all named ``scene.radium`` under an opaque hash dir, so show
    ``hash…/scene.radium``; the game program reads "game program"."""
    parts = [p for p in (path or "").replace("\\", "/").split("/") if p]
    if not parts:
        return path or ""
    name = parts[-1].split("#", 1)[0]      # PAD-470: a mode's own text
    if name in ("game", "game_real"):
        return "game program"
    parent = parts[-2] if len(parts) >= 2 else ""
    if len(parent) > 14:
        parent = parent[:5] + "…" + parent[-4:]
    return parent + "/" + name if parent else name


def byte_len(s):
    """Byte length of *s* as the engine measures it for the size budget."""
    return len(s.encode("latin1", "replace"))


def row_len(r, s):
    """Byte length of *s* for row *r*'s budget check.  Game-program rows (the
    ones carrying an explicit budget) write ``\\n`` as ONE byte."""
    if r.get("budget"):
        s = s.replace("\\n", "\n")
    return byte_len(s)


def row_is_scene(r):
    """True for a scene (.radium) row, False for a game-program row."""
    return (r.get("path") or "").lower().endswith(".radium")


_STAND_IN_END = re.compile(r"[!.?]+$")


def stand_in_words(s, loose=False):
    """A line's words for finding the scene text a game-program line is drawn into
    (PAD-485): ``\\n`` escapes, line breaks and runs of spaces read as one space, the ends
    trimmed, case kept.  *loose* also drops a closing ``!``, ``.`` or ``?``: Godzilla's
    Megalon and Gigan jackpot award screen holds "GIGAN JACKPOT" where the game puts
    "GIGAN JACKPOT!"."""
    s = " ".join((s or "").replace("\\n", "\n").split())
    return _STAND_IN_END.sub("", s).rstrip() if loose else s


#: a printf fill-in of a game line: a plural choice (``%P1//S/%``), a number or a name
#: (``%d``, ``%,02llu``, ``%s``) or a literal ``%%``
_FILL_IN = re.compile(r"%P\d+(?:/[^/%]*)*/%|%[-+ #0,']*\d*(?:\.\d+)?(?:hh|h|ll|l|z|j|t)?"
                      r"[diouxXeEfgGcsp]|%%")


def format_words(s):
    """The stand-in words (loose) of game line *s* with its printf fill-ins taken out, the
    words a screen's own text holds in their place (PAD-1256: Godzilla's imposter battle
    title box holds "IMPOSTER BATTLE" where the game puts ``IMPOSTER BATTLE %d/%d``), or ""
    when *s* has no fill-in or fewer than two words are left: one word ("SECOND" of
    ``%d SECOND%P1//S/%``) stands for too many boxes."""
    s = (s or "").replace("\\n", "\n")
    if not _FILL_IN.search(s):
        return ""
    words = [w for w in _FILL_IN.sub(" ", s).split() if re.search(r"\w", w)]
    out = stand_in_words(" ".join(words), True).rstrip(":;,-").rstrip()
    return out if len(out.split()) >= 2 else ""


def format_index(rows):
    """:func:`filled_index` by :func:`format_words`: ``{WORDS (upper case): [(original,
    [mode label])]}`` over the game-program lines with fill-ins, for a box the game program names
    whose own words match no line outright (PAD-1256)."""
    out = {}
    for r in rows:
        if row_is_scene(r) or row_part(r) or r.get("unused"):
            continue
        words = format_words(r.get("original"))
        if words:
            labels = [mode_label(m) for m in r.get("modes") or ()]
            out.setdefault(words.upper(), []).append((r["original"], labels))
    return out


def stand_in_rows(rows, r):
    """The scene rows of *rows* that hold game-program row *r*'s words: the game fills
    the line into that text box while it runs, so the scene's own words are a stand-in
    (PAD-485).  The rows reading the same come first, then the ones that differ only by
    a closing ``!``, ``.`` or ``?``, then (only when neither found one) the ones holding
    its words with its printf fill-ins taken out (:func:`format_words`, PAD-1256), each in
    list order.  Empty for a scene row and for a line no scene holds."""
    if row_is_scene(r):
        return []
    want = stand_in_words(r.get("original"))
    if not want:
        return []
    near_want = stand_in_words(want, True)
    fill_want = format_words(r.get("original"))
    same, near, fill = [], [], []
    for s in rows:
        if not row_is_scene(s):
            continue
        words = stand_in_words(s.get("original"))
        if words == want:
            same.append(s)
        elif near_want and stand_in_words(words, True) == near_want:
            near.append(s)
        elif fill_want and stand_in_words(words, True).upper() == fill_want.upper():
            fill.append(s)
    return same + near or fill


#: words that only hold a place for the game's own (PAD-513): a score or a count
#: (XXX,XXX,XXX, 00, AWARDS +XX FLIPS) or a line of instructions (LINE 1 INSTRUCTIONS, LINE3)
_PLACEHOLDER = re.compile(r"^(?:0[0,.:]*|LINE ?\d+(?: INSTRUCTIONS?)?|INSTRUCTIONS?)$"
                          r"|(?<![A-Z])X{2,}(?![A-Z])")


def is_placeholder(s):
    """True when a text box's words *s* are a placeholder the game writes over as it plays
    (DragonRR, PAD-513: "have you checked elsewhere?" - Godzilla has 124 of them: scores,
    counters and instructions)."""
    s = stand_in_words(s).upper()
    return bool(s) and _PLACEHOLDER.search(s) is not None


#: words a game-program line and a text box are not matched on (PAD-485)
_BOX_STOP = frozenset(("VS", "THE", "AN", "OF", "AND", "TO", "FOR", "IS", "AT", "IN",
                       "ON", "INSTANCE", "TEXT", "TEXTBOX"))


def _box_words(s):
    s = re.sub(r"([a-z])([A-Z])", r"\1 \2", s or "").replace("_", " ").upper()
    return {w for w in re.findall(r"[A-Z][A-Z']+", s) if w not in _BOX_STOP}


def box_score(line, text, name="", group=""):
    """How many of game-program *line*'s words a text box on one of its mode's screens
    shares: the box's own words, its name and its group's (PAD-485: the Heisei card's
    KAIJU AWARD and the battle vs Gigan's award screen, ``Award_Textbox.Title_Instance``,
    share AWARD)."""
    return len(_box_words(stand_in_words(line))
               & (_box_words(text) | _box_words(name) | _box_words(group)))


def filled_index(rows):
    """The game-program lines a scene's text box can be a stand-in for (PAD-485, DragonRR:
    "some kind of alert that this item in scenes is subject to being replaced by text"):
    ``{stand-in words (loose): [(original, [mode label])]}`` over the game-program rows of
    *rows* (a mode's own rows left out: the main row names every mode).  A box whose own
    words, a closing ! . ? aside, are in it is filled by the game with that line.  A line
    the game never reads (``unused``) fills nothing, and one of a single letter is no line:
    Godzilla's TANK ATTACK is spelled a letter to a box, and its T boxes read as filled with
    a stray " T!" of the program's (DragonRR, PAD-513)."""
    out = {}
    for r in rows:
        if row_is_scene(r) or row_part(r) or r.get("unused"):
            continue
        words = stand_in_words(r.get("original"), True)
        if len(re.sub(r"\W", "", words)) < 2:
            continue
        labels = [mode_label(m) for m in r.get("modes") or ()]
        out.setdefault(words, []).append((r["original"], labels))
    return out


def scene_dir_index(dirs):
    """``{scene key: scene dir}`` for the scene directories *dirs*: a game program names a
    scene by the last one or two folders of its card path (PAD-485)."""
    out = {}
    for d in dirs:
        parts = [p for p in (d or "").replace("\\", "/").split("/") if p]
        for n in (2, 1):
            if len(parts) >= n:
                out.setdefault("/".join(parts[-n:]), d)
    return out


def row_grows(r):
    """True when a replacement longer than the original's slot is still
    accepted: every scene row, a game-program row flagged ``grows``, and a
    game-program row with NO flag at all (nobody has looked yet; Write decides
    from the card).  A row a card scan found immovable carries ``fixed``."""
    if row_is_scene(r):
        return True
    if r.get("fixed"):
        return False
    return True


def row_budget(r):
    """The row's replacement byte budget: on a row that grows, its own budget
    or :data:`TEXT_SCENE_MAX`, whichever is longer; on a fixed program row,
    the explicit budget from the scan, else the original's own length."""
    own = len(r["original"].encode("latin1", "replace"))
    if row_grows(r):
        return max(r.get("budget") or own, TEXT_SCENE_MAX)
    return r.get("budget") or own


def row_max_label(r):
    """The Max column's cell: the budget, marked ``(grows)`` on a row whose
    longer text Write places in a new area / rewrites the scene for."""
    budget = row_budget(r)
    return "%d (grows)" % budget if row_grows(r) else "%d" % budget


def row_outgrows(r, s):
    """True when *s* is longer than row *r*'s ORIGINAL slot."""
    return row_len(r, s) > row_len(r, r["original"])


def is_edited(r):
    return bool(r.get("replacement")) and r["replacement"] != r["original"]


#: PAD-1731: a line the user emptied.  A blank replacement in the manifest
#: means "unchanged", so an emptied New text box is stored as one space: the
#: game draws nothing for it, and every writer (in place, grown, padded scene
#: text) already handles a one-space edit.
BLANK = " "
BLANK_LABEL = "(blank)"


def blank_or(new, original):
    """The replacement to store for New text *new*: an emptied box (nothing
    but spaces) on a line that has words blanks the line (:data:`BLANK`)."""
    if not (new or "").strip() and (original or "").strip():
        return BLANK
    return new


def shown_replacement(s):
    """*s* as the list and the log show it: a blanked line reads ``(blank)``."""
    return BLANK_LABEL if s and not s.strip() else (s or "")


def row_part(r):
    """The mode class of a row that is one mode's own text for a line several
    of the game's modes show (PAD-470: its path ends ``#<mode class>``), else
    ``""``."""
    from ..core.text_manifest import split_part
    return "" if row_is_scene(r) else split_part(r.get("path"))[1]


def mode_label(cls):
    """``cmode_battle_vs_gigan`` -> ``Battle vs Gigan``, as the Modes and
    Video tabs name the game's own modes."""
    try:
        from ..plugins.stern.clip_modes import mode_label as _ml
        return _ml(cls)
    except Exception:                                   # noqa: BLE001
        return cls[6:].replace("_", " ").title() if cls.startswith("cmode_") \
            else cls


def shown_in(r):
    """The Shown in cell: the game's own modes that show the row's line, in
    words (PAD-470); ``""`` when none is known."""
    part = row_part(r)
    if part:
        return mode_label(part)
    return ", ".join(mode_label(m) for m in r.get("modes") or ())


def replace_plan(rows, find, repl, match_case=True):
    """The Replace-everywhere plan: for every row whose ORIGINAL contains
    *find*, ``{"index", "row", "new", "fits"}``.  An empty *find* plans
    nothing."""
    out = []
    if not find:
        return out
    if match_case:
        def _hit(s):
            return find in s

        def _sub(s):
            return s.replace(find, repl)
    else:
        rx = re.compile(re.escape(find), re.IGNORECASE)

        def _hit(s):
            return rx.search(s) is not None

        def _sub(s):
            return rx.sub(lambda _m: repl, s)
    for i, r in enumerate(rows):
        orig = r["original"]
        if not _hit(orig):
            continue
        if row_part(r) and not is_edited(r):
            continue        # a mode's row left blank already follows its line's
        new = _sub(orig)
        out.append({"index": i, "row": r, "new": new,
                    "fits": row_len(r, new) <= row_budget(r)})
    return out


def split_edit(original, new):
    """``(find, repl)`` when *new* differs from *original* by exactly one
    contiguous run, else None (a pure insertion is not a search)."""
    if not original or not new or original == new:
        return None
    p = 0
    lim = min(len(original), len(new))
    while p < lim and original[p] == new[p]:
        p += 1
    s = 0
    while (s < lim - p and original[len(original) - 1 - s]
           == new[len(new) - 1 - s]):
        s += 1
    find = original[p:len(original) - s]
    repl = new[p:len(new) - s]
    if not find:
        return None
    return find, repl


def scene_key(path):
    """The shared container key for a scene path: the SAME key the Replace
    Images tab tags its radium groups under."""
    return "rad::" + (path or "")


#: a search that names a mode instead of words (PAD-485): ``in:gigan`` lists the lines
#: whose Shown in names Battle vs Gigan
SEARCH_IN = "in:"


def row_matches(r, query, want_changed, scene):
    """True when row *r* survives the three filters: *query* (lower-cased,
    "" = off) against the original or the new text, or, as ``in:<words>``,
    against the modes that show the line (:func:`shown_in`); *want_changed*
    True/False/None; *scene* a card path, :data:`SCENE_PROGRAM` or None."""
    if query.startswith(SEARCH_IN):
        want = query[len(SEARCH_IN):].strip()
        if want and want not in shown_in(r).lower():
            return False
    elif query:
        if (query not in r["original"].lower()
                and query not in (r["replacement"] or "").lower()):
            return False
    if want_changed is not None:
        edited = bool(r["replacement"]) and r["replacement"] != r["original"]
        if edited != want_changed:
            return False
    if scene is not None:
        is_scene_file = (r["path"] or "").lower().endswith(".radium")
        if scene == SCENE_PROGRAM:
            return not is_scene_file
        return r["path"] == scene
    return True


def scene_menu(rows, names):
    """``([display…], {display: path})`` for the Scene dropdown: named scenes
    first, then the rest by their hash label, each with its string count."""
    counts, labels = {}, {}
    program = 0
    for r in rows:
        path = r["path"] or ""
        if not path.lower().endswith(".radium"):
            program += 1
            continue
        counts[path] = counts.get(path, 0) + 1
        if path not in labels:
            name = names.get(scene_key(path), "")
            labels[path] = (name, scene_label(path))
    order = sorted(counts,
                   key=lambda p: (not labels[p][0], labels[p][0].lower(),
                                  labels[p][1].lower()))
    values = [SCENE_ALL]
    by_display = {}
    if program:
        values.append(SCENE_PROGRAM)
    for path in order:
        name, label = labels[path]
        display = "%s — %s (%d)" % (name, label, counts[path]) if name \
            else "%s (%d)" % (label, counts[path])
        values.append(display)
        by_display[display] = path
    return values, by_display


def scene_note(r, name=""):
    """The note under the editor for a scene row."""
    return (("Scene “%s”: " % name if name else "Scene: ") + r["path"]
            + " — text that still fits is patched in place; a longer "
            "line has the scene rewritten at the new length on Write "
            "(image build, not a Direct-SD write; not yet booted on a "
            "machine). Its box is the scene's fixed template: check a "
            "longer line in the Scenes tab.")


def row_in_stern_program(r):
    """True for a line of a Stern game program (a path with no file
    extension from the card's root, such as ``/godzilla_le/game``); False for a line in another
    maker's named file (a Unity ``.dll``, a ``.py``, a ``.tbl``...)."""
    # parity: Stern's game program is one file with no extension and its own
    # relocation (image build); other makers' Writes rewrite a named file
    base = (r.get("path") or "").split("#", 1)[0].rsplit("/", 1)[-1]
    return (r.get("path") or "").startswith("/") and "." not in base and base not in ("vidprog", "pinprog")      # Pinball Brothers' two programs


def file_note(r):
    """The note under the editor for a line in another maker's game file."""
    note = ("Text from the game file %s. \\n in a string is a real line "
            "break." % (r.get("path") or "the game file"))
    if r.get("unused"):
        note += " The game never shows this line, so changing it does nothing."
    if row_grows(r):
        note += (" This line can be longer than the original, up to %d "
                 "characters: Write makes room for it in the game file. "
                 "Check it in the game, as a long line may wrap."
                 % row_budget(r))
    else:
        note += " The new text has to fit in the old one's space."
    if fill_in_codes(r.get("original")):
        note += " " + FILL_IN_NOTE
    return note


#: before the note of a program row whose word is also the name of a text box
BOX_NAME_NOTE = ("Careful: this word is also the name of a text box. The game may look the box up by it, and can "
                 "crash if the word is changed.")


def program_note(r):
    """The note under the editor for a game-program row."""
    part = row_part(r)
    if part:
        # PAD-470: one mode's own text for a line several modes show
        label = mode_label(part)
        return ("%s's own text for this line of the game program. Left "
                "blank, %s shows the same text as the line's main row; "
                "given its own, %s alone shows it and every other mode "
                "keeps the main row's. Unless %s is the only mode that "
                "shows this string, its own text is a copy placed in a new "
                "area of the game program, so it needs an image build (not "
                "a Direct-SD write)." % (label, label, label, label))
    if not row_in_stern_program(r):
        return file_note(r)
    note = ("Game program: %s — drawn by game code (mode titles, battle "
            "names). \\n in a string is a real line break." % r["path"])
    if r.get("modes"):
        note += " Shown in: %s." % shown_in(r)
    if r.get("unused"):
        note += (" (not used by the game) — no reference to this line "
                 "was found in the game program, so changing it changes "
                 "nothing on screen.")
    if r.get("grow") or not r.get("fixed"):
        note += (" This row can grow: longer text is placed in a new "
                 "area of the game program and every reference is "
                 "pointed at it; that needs an image build (not a "
                 "Direct-SD write), and no machine has booted such a "
                 "build yet — text that still fits is patched in place "
                 "as before.")
        if not r.get("grow"):
            note += (" This project was extracted before the tool "
                     "measured which strings can move, so the exact "
                     "limit is checked against the card when you build "
                     "— a string the game reads in a way the tool "
                     "can't follow is left alone and the build says so. "
                     "Scan re-reads the limits when the card image is "
                     "still where it was.")
    else:
        note += (" Names shown on their own may be the END of a longer "
                 "line; edit both rows so the line ends with the new "
                 "name.")
    if fill_in_codes(r.get("original")):
        note += " " + FILL_IN_NOTE
    return note


#: the note for a game-program line with printf fill-ins (PAD-1256)
FILL_IN_NOTE = ("The game fills in each %-code as it plays (%d a number, %s a name, %P a "
                "plural): keep every one, in the same order.")


def fill_in_codes(s):
    """The '%'-codes of game line *s* the game fills in, as the Write checks them
    (:func:`.progtext._fmt_tokens`: the character after each '%')."""
    from ..core.text_manifest import fill_in_codes as codes
    return codes((s or "").replace("\\n", "\n"))


#: what C# and Python lines are filled in at: ``{0}``, ``{}``, ``{name:02d}``
_SLOT_RE = re.compile(r"\{\w*(?:[:!][^{}]*)?\}")


def fill_in_message(r, new):
    """Why new words *new* for game-program row *r* are refused, or None: they must keep
    the line's %-codes, in order, or the Write skips them (PAD-1256: IMPOSTER BATTLE %d/%d
    typed as RIVAL BATTLE)."""
    orig = r.get("original") or ""
    codes = fill_in_codes(orig)
    if row_is_scene(r) or not new:
        return None
    slots = _SLOT_RE.findall(orig)
    if slots and _SLOT_RE.findall(new) != slots:        # C# and Python fill these in: one lost stops the game there
        return ("“%s” has to keep %s of “%s”, in the same order. The game puts a number or a name there."
                % (new, " ".join(slots), orig))
    if fill_in_codes(new) == codes:
        return None
    if not codes:
        return ("“%s” has a %% sign the game would read as a fill-in, and “%s” has none: "
                "leave the %% out." % (new, orig))
    return ("“%s” has to keep the %%-codes of “%s”: %s. %s"
            % (new, orig, " ".join("%" + c for c in codes), FILL_IN_NOTE))


def budget_readout(r, new):
    """``(text, over)`` for the 'N / M bytes' readout under the editor."""
    limit = row_budget(r)
    new_len = row_len(r, new)
    over = new_len > limit
    if over:
        tail = "  — too long"
    elif row_grows(r) and row_outgrows(r, new):
        tail = ("  — the scene is rewritten at the new length"
                if row_is_scene(r)
                else "  — placed in a new area of the game program"
                if row_in_stern_program(r)
                else "  — Write makes room for it")
    else:
        tail = ""
    if r.get("unused"):
        tail += "  (not used by the game)"
    return "%d / %d bytes%s" % (new_len, limit, tail), over


def too_long_message(r, new):
    """Why an edit is refused: a row that grows is capped only by the line
    limit; a program row the tool can't move must fit its slot."""
    new_len = row_len(r, new)
    budget = row_budget(r)
    if row_grows(r):
        return ("“%s” is %d bytes; the longest a line can be is %d "
                "bytes." % (new, new_len, budget))
    return ("“%s” is %d bytes but only %d fit. This line is used in "
            "a way the tool can't move, so it is patched in place "
            "and has to fit the available length — use a shorter "
            "string." % (new, new_len, budget))


PENDING_TEXT = "Pending (Replace Text)"
PENDING_TEXT_GROWS = "Pending (text, game program grows)"
PENDING_TEXT_GROWS_SCENE = "Pending (text, scene grows)"
PENDING_TEXT_GROW_OFF = "Pending (Replace Text — too long, grow is off)"


def pending_text_status(row, grow_on=True):
    """The Write tab's pending-list status for one text edit (the Tk
    ``MainWindow._pending_text_status``), shared so both tabs agree.  A
    longer edit on a row that grows names its path; with the Advanced grow
    option off the row says the build skips it."""
    rep = row.get("replacement") or ""
    if row_grows(row) and rep and row_outgrows(row, rep):
        if not grow_on:
            return PENDING_TEXT_GROW_OFF
        return (PENDING_TEXT_GROWS_SCENE if row_is_scene(row)
                else PENDING_TEXT_GROWS)
    return PENDING_TEXT


def ellipsize(s, n=40):
    """Trim a string for a one-line log message."""
    return s if len(s) <= n else s[:n - 1] + "…"

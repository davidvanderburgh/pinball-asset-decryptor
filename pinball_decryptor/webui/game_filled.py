"""The lines of text the game writes itself as it plays, so new words for them in a scene would
never show (DragonRR, PAD-513: "Where it would be pointless to change the text in the scene ...
please don't allow the user to edit the text in the scene in those instances").

Only the PROVEN rule locks a line: the game finds a box by its path from the screen's root to
write in it, so a box whose path the game program points at is written by the game
(``engine.program_node_paths``, emulator-proven on stock Godzilla LE 1.16).  A project whose card
has not been read for those paths locks nothing: the older word-matching marks are guesses, and
a guess must not stop an edit that would show.
"""

import json
import os
import re

LOCKED_NOTE = ("The game writes this line itself as it plays (in the player's language), so "
               "words typed here would never show on the machine.")

# PAD-1261 (DragonRR): the note used to say "Change the game's own line instead: it is a game
# program row on the Text tab" for every locked line, but a shared screen's words are often only
# the designer's stand-in (Godzilla's award screen 293641e4 holds "IMPOSTER BATTLE" in a title
# box the game fills with whichever award was won), and the game has no line reading like it.
_GAME_ROW_NOTE = " To change it, change the game's own line: the game program row “{}” on the Text tab."
_STAND_IN_NOTE = (" “{}” is only a stand-in: the game puts its own words here, which change with "
                  "play, and no line of the game program reads like it, so there is no single line "
                  "to change. To change words the machine shows here, search the Text tab for them.")

_memo = {}


def _stamp(path):
    # size too: two quick rewrites can share a timestamp tick, and a
    # stale lock (or none) would then outlive the new reading
    try:
        st = os.stat(path)
        return (st.st_mtime_ns, st.st_size)
    except OSError:
        return None


def known_paths(assets_dir):
    """The node paths the game program points at (``engine.program_node_paths``), or None."""
    if not assets_dir:
        return None
    try:
        from ..plugins.stern import engine
        return engine.program_node_paths(assets_dir)
    except Exception:                                   # noqa: BLE001
        return None


def locked_lines(assets_dir):
    """``{scene card path: frozenset of manifest originals}``: a scene's lines of text every box
    of which the game writes (a line some box keeps as its own words is not locked: new words
    show there).  Empty without the program's node paths.  Cached until the reading or the
    scene trees change."""
    if not assets_dir:
        return {}
    from ..core import text_manifest
    tree_file = os.path.join(assets_dir, "images", "scene_textures", "scene_tree.json")
    modes_file = os.path.join(assets_dir, text_manifest.RELDIR, "program_modes.json")
    key = (os.path.normcase(os.path.abspath(assets_dir)), _stamp(tree_file), _stamp(modes_file))
    got = _memo.get(key[0])
    if got and got[0] == key:
        return got[1]
    out = {}
    known = known_paths(assets_dir)
    if known:
        from .text_scenes_tree import _kind_of, _text_of, _walk_man
        try:
            with open(tree_file, encoding="utf-8") as f:
                trees = json.load(f)
        except (OSError, ValueError):
            trees = {}
        for card, man in trees.items():
            parent, names, lines = {}, {}, {}
            for n, p, _depth in _walk_man(man):
                parent[n["id"]] = p["id"] if p else None
                names[n["id"]] = n.get("name") or ""
                if _kind_of(man, n) != "Text":
                    continue
                words = _text_of(man, n, "Text")
                if not (words or "").strip():
                    continue
                parts, cur = [], n["id"]
                while cur is not None:
                    parts.append(names[cur])
                    cur = parent.get(cur)
                orig = text_manifest.escape_cell(words)
                lines.setdefault(orig, []).append(".".join(reversed(parts)) in known)
            done = frozenset(o for o, filled in lines.items() if all(filled))
            if done:
                out[card] = done
    _memo[key[0]] = (key, out)
    return out


def clip_names(assets_dir):
    """The names of the clips the project's video players play (every Video object's ``clips``
    in scene_tree.json), as written.  The game program holds each as a string it hands its
    player, so a clip name reads like a line of the game's but is never shown: Godzilla's
    ``match`` clip read as the line of the Match screen's MATCH title, and the Scenes preview
    drew "match" there (Simon, 2026-11-21: "It is different, even the case is different.
    Why?").  Cached until scene_tree.json changes."""
    if not assets_dir:
        return frozenset()
    tree_file = os.path.join(assets_dir, "images", "scene_textures", "scene_tree.json")
    key = ("clips", os.path.normcase(os.path.abspath(assets_dir)))
    stamp = _stamp(tree_file)
    got = _memo.get(key)
    if got and got[0] == stamp:
        return got[1]
    names = set()
    try:
        with open(tree_file, encoding="utf-8") as f:
            trees = json.load(f)
    except (OSError, ValueError):
        trees = {}
    for man in (trees.values() if isinstance(trees, dict) else ()):
        objects = (man or {}).get("objects") if isinstance(man, dict) else None
        for o in (objects.values() if isinstance(objects, dict) else ()):
            if isinstance(o, dict) and o.get("kind") == "Video":
                names.update(c for c in (o.get("clips") or ()) if isinstance(c, str) and c)
    out = frozenset(names)
    _memo[key] = (stamp, out)
    return out


def _is_clip(r, clips):
    return bool(clips) and (r.get("original") or "") in clips


def is_locked(assets_dir, row):
    """Is manifest *row* a scene line the game writes in every box (see :func:`locked_lines`)?"""
    path = row.get("path") or ""
    if not path.lower().endswith(".radium"):
        return False
    return row.get("original") in locked_lines(assets_dir).get(path, ())


def game_row_for(rows, words, clips=()):
    """The game-program row of manifest *rows* that reads like scene line *words* (spacing,
    case and a closing ``!``/``.``/``?`` aside, else with the row's printf fill-ins taken
    out: :func:`.text_rules.format_words`), the one the game puts on screen in its place,
    or None.  One mode's own text, a line the game never reads and a clip's name (*clips*,
    :func:`clip_names`) are not offered."""
    from . import text_rules as R
    want = R.stand_in_words(words, True).upper()
    if len(re.sub(r"\W", "", want)) < 2:          # a letter is no line (PAD-513's T boxes)
        return None
    near = fill = None
    for r in rows or ():
        if R.row_is_scene(r) or R.row_part(r) or r.get("unused") or _is_clip(r, clips):
            continue
        got = R.stand_in_words(r.get("original"))
        if got.upper() == R.stand_in_words(words).upper():
            return r
        if near is None and R.stand_in_words(got, True).upper() == want:
            near = r
        # PAD-1256: the line with its printf fill-ins out (IMPOSTER BATTLE %d/%d)
        if fill is None and R.format_words(r.get("original")).upper() == want:
            fill = r
    return near or fill


# the Scenes Words box has room for a line or two (its tip had the same words before)
_SHORT_GAME_ROW = "The game writes this line itself as it plays: change the game program row “{}” on the Text tab"
_SHORT_STAND_IN = ("The game writes this line itself as it plays: “{}” is only a stand-in, with no "
                   "single game line to change")
SHORT_NOTE = "The game writes this line itself as it plays: change the game's own line on the Text tab"


def locked_note(words, rows=None, assets_dir=None, short=False):
    """The note for a locked scene line reading *words* (PAD-1261): it names the game's own
    line to change when the game program has one reading like it, and otherwise says the
    words are a stand-in with no single line behind them; *short* for the Scenes Words box.  *rows* is the project's manifest
    (read from *assets_dir* when not given)."""
    from . import text_rules as R
    if rows is None:
        try:
            from ..core import text_manifest
            rows = text_manifest.load(assets_dir) if assets_dir else []
        except (OSError, ValueError):
            rows = []
    r = game_row_for(rows, words, clip_names(assets_dir))
    if r is not None:
        game = R.stand_in_words(r["original"])
        return _SHORT_GAME_ROW.format(game) if short else LOCKED_NOTE + _GAME_ROW_NOTE.format(game)
    shown = R.stand_in_words(words)
    if not shown:
        return SHORT_NOTE if short else LOCKED_NOTE
    return _SHORT_STAND_IN.format(shown) if short else LOCKED_NOTE + _STAND_IN_NOTE.format(shown)


# ---------------------------------------------------------------------------------------------
# PAD-1338 (DragonRR): "Is there a way to show what the machine might show in this location - it
# just shows 'Inactive Player' but the machine CAN display PLAYER 2 - LOG IN".  A box the game
# fills holds only a stand-in; the Scenes preview can draw it with words the game puts there
# instead (the preview only: nothing is written to the card), offered from the game program.
# ---------------------------------------------------------------------------------------------
_WORD = re.compile(r"[A-Za-z]{3,}")
_PLAYER_NO = re.compile(r"(?:^|[._])P(\d)_")
TRY_MAX = 40            # suggestions offered for one box
TRY_LONGEST = 60        # a longer line is help text, not a box's words
_NUMBER_FILL = re.compile(r"%%|%[-+ #0,']*\d*(?:hh|h|ll|l|z|j|t)?[du]|%P\d+(?:/[^/%]*)*/%")  # a count or %%
_PLAYER_FILL = re.compile(r"\bplayer\s+%[-+ #0,']*\d*(?:hh|h|ll|l|z|j|t)?[du]", re.I)


def sample_line(line, number="1"):
    """Game-program *line* as the machine might show it: its printf fill-ins filled with a
    sample (*number* for a number, the plural form for ``%P``, ``NAME`` for a name)."""
    from . import text_rules as R

    def fill(m):
        s = m.group(0)
        if s == "%%":
            return "%"
        if s.startswith("%P"):
            forms = s[2:-2].split("/")[1:]         # %P1//S/% -> ["", "S"]
            return (forms[-1] if number != "1" else forms[0]) if forms else ""
        if s[-1] in "sp":
            return "NAME"
        if s[-1] == "c":
            return "A"
        return number
    return " ".join(R._FILL_IN.sub(fill, (line or "").replace("\n", " ")).split())


# a number in a stand-in: 0, 85, 1,000,000, X, XX (PAD-1494: a count's %d is not any word - ADVANCE TRAIN LIT
# is not %d TRAIN%P1//S/%, nor CITY COMBO X/X %d COMBO%P1//S/%)
_STAND_IN_NUMBER = r"[-+]?[\dX][\dX,.]*"


def _fill_rx(tok):
    """What printf fill-in *tok* of a game line stands for in a stand-in's words."""
    if tok == "%%":
        return "%"
    if tok.startswith("%P"):
        return r"\S*"                       # a plural's ending (FLIP%P1//S/%: FLIPS)
    if tok[-1] in "duifx":
        return _STAND_IN_NUMBER
    return r"\S+"                           # a name


def try_lines(rows, words, path="", clips=()):
    """:func:`ranked_lines` without the sure flags: the Scenes "Show it with" list."""
    return [shown for shown, _sure, _new in ranked_lines(rows, words, path, clips)]


def sure_line(rows, words, path="", clips=()):
    """The line of :func:`try_lines` the Scenes preview draws in a box the game fills before one
    is picked, or None to draw its own stand-in *words*: the first, only when it reads as the
    stand-in (the game's own line, the line with its fill-ins any word - BALL 0 for ``BALL %d`` -
    or a player's line in a player's box).  A line that only shares a word with it is a guess
    and draws nothing on its own (PAD-1494: on Godzilla Pro 1.16 the Match screen's MATCH drew
    the service menu's MATCH AWARD, every LINE n stand-in drew ``Line1``, X,XXX,XXX drew
    SPI-XXX-000000); it is still offered in the list."""
    got = ranked_lines(rows, words, path, clips)
    return got[0][0] if got and got[0][1] else None


def ranked_lines(rows, words, path="", clips=()):
    """``[(line, sure, new)]``: what the game might write into a box whose own words are the stand-in *words*, for
    the Scenes "Show it with" list: the game-program lines of manifest *rows* sharing a word
    with the stand-in, most words shared first (lines with fill-ins, then the shorter, ahead),
    each filled with a sample (:func:`sample_line`; a player's number from a ``P<n>_`` part of
    the box's dotted *path*).  The game line reading like the stand-in itself leads.  A clip's
    name (*clips*, :func:`clip_names`) is the player's, never a line on screen.  *sure*: the
    line reads as the stand-in (see :func:`sure_line`).  *new*: the line with its Text tab
    replacement, filled with the same sample, which is what the next build shows there (PAD-2317);
    the line itself when it has none."""
    from . import text_rules as R
    want = {w.upper() for w in _WORD.findall(R.stand_in_words(words))}
    got = _PLAYER_NO.search(path or "")
    number = got.group(1) if got else "1"
    own = game_row_for(rows, words, clips)
    plain = " ".join((words or "").upper().split())
    ranked = []
    for i, r in enumerate(rows or ()):
        if R.row_is_scene(r) or R.row_part(r) or r.get("unused") or _is_clip(r, clips):
            continue
        orig = r.get("original") or ""
        if "&" in orig or "\n" in orig:
            continue                        # markup: not a box's words
        if orig.rstrip().endswith("\\n"):
            continue                        # a log or console line, not a box's
        if r is not own and any(not _NUMBER_FILL.fullmatch(m.group(0)) for m in R._FILL_IN.finditer(orig)):
            continue                        # Simon (2026-11-20): "note the error!" - a %s / %x line is a message
        if r is not own and got and not _PLAYER_FILL.search(orig):
            continue                        # a player's box: the lines naming the player ("PLAYER %d - LOG IN")
        # a line the game breaks (\n, kept as written: the box draws it on several lines - Simon, 2026-11-20, the
        # power-up box's "GODZILLA\nPOWERUP\nLEVEL %d", which the stand-in GODZILLA POWERUP LEVEL 3 stands for)
        flat = orig.replace("\\n", " ")
        shared = len(want & {w.upper() for w in _WORD.findall(R._FILL_IN.sub(" ", flat))})
        if r is not own and not shared:
            continue
        shown = _sampled(orig, number)
        if not shown or len(shown) > TRY_LONGEST:
            continue
        # the line reading as the stand-in does, its fill-ins any word and its breaks spaces, leads (GODZILLA
        # POWERUP LEVEL 3 is GODZILLA\nPOWERUP\nLEVEL %d, not GODZILLA POWERUP - LEVEL %d)
        alike = bool(plain and re.fullmatch(
            r"\s*".join(_fill_rx(t) if R._FILL_IN.fullmatch(t) else re.escape(t.upper())
                        for t in R._FILL_IN.sub(lambda m: " " + m.group(0) + " ", flat).split()),
            plain))
        # a player's box offers only the lines naming the player (above): each is the player's line
        sure = r is own or alike or bool(got)
        ranked.append(((r is not own, not alike, -shared, not R._FILL_IN.search(orig), len(shown), i),
                       shown, sure, (_sampled(r["replacement"], number) or R.BLANK) if R.is_edited(r) else shown))
    # Simon (2026-11-20): "the ACTUAL lines that can be shown" - one of each, in capitals where the game has it so
    # (PLAYER 4 and Player 4 are one choice), in the order ranked
    order, best, sure, news = [], {}, {}, {}
    for _k, shown, ok, new in sorted(ranked):
        key = shown.upper()
        if key not in best:
            order.append(key)
            best[key], sure[key], news[key] = shown, ok, new
        elif shown == key and best[key] != key:
            best[key], news[key] = shown, new
    return [(best[k], sure[k], news[k]) for k in order][:TRY_MAX]


def _sampled(line, number):
    """:func:`sample_line` for each of the lines *line* breaks into, its ``\\n`` kept."""
    return "\\n".join(sample_line(part, number) for part in line.split("\\n"))


def try_lines_for(assets_dir, words, path="", sure=False):
    """:func:`try_lines` over the project's manifest in *assets_dir* (read once until it
    changes); with *sure*, :func:`sure_line` instead."""
    ranked = ranked_lines_for(assets_dir, words, path)
    if sure:
        return ranked[0][0] if ranked and ranked[0][1] else None
    return [line for line, _ok, _new in ranked]


def ranked_lines_for(assets_dir, words, path=""):
    """:func:`ranked_lines` over the project's manifest in *assets_dir* (read once until it
    changes)."""
    if not assets_dir:
        return []
    from ..core import text_manifest
    mpath = text_manifest.manifest_path(assets_dir)
    stamp = _stamp(mpath)
    got = _memo.get(("try", assets_dir))
    if got is None or got[0] != stamp:
        try:
            rows = text_manifest.load(assets_dir)
        except (OSError, ValueError):
            rows = []
        got = _memo[("try", assets_dir)] = (stamp, rows, {})
    clips = clip_names(assets_dir)
    key = (words, path, clips)
    if key not in got[2]:
        got[2][key] = ranked_lines(got[1], words, path, clips)
    return got[2][key]

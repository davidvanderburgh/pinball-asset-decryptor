"""Mode boards (PAD-2293): one score board per shared custom mode, for machines whose owners invited each other.
docs/plans/mode_boards.md has the design; :mod:`..mode_board_server` is the server one of them runs.

Nothing here belongs to one maker. A maker hands in its modes as :func:`mode` rows; this module makes

* the RULES FINGERPRINT (:func:`fingerprint`): the first 16 hex digits of a SHA-256 over everything that decides how a
  mode is played and paid. Two copies of a shared mode have the same one with no id stamped on them; a copy whose
  shots, clock or points were changed has another. Its name, pictures, sounds, clips, colours and lights do not count
  (:data:`FORM_LOOKS`, :data:`KEY_LOOKS`, :data:`BLOCK_LOOKS`, :data:`OP_LOOKS`): anything NOT on those lists does,
  so a new setting counts until somebody decides otherwise.
* the board file (the server's, with every machine's key) and the invite file (one machine's);
* the joined boards of a project or a title (:func:`normal`: ``{"boards": [...]}``) and the lines they add to the
  machine's ``scorefeed.cfg`` (:func:`cfg_lines`)::

      board <http address>|<board id>|<this machine's key>|<rules>|<this machine's name>|<mode>

A CHALLENGE OF THE WEEK (PAD-2604) is a board for a set of modes that take turns, a week each
(:func:`new_weekly_board`; the ``weekly`` part of the board and its invites). Its ``board`` line is followed by::

      weekly <board id>|<the week it began, core/weekly.py's number>|<how many modes take turns>
      weekmode <board id>|<which turn, from 0>|<rules>|<mode>

with no ``weekmode`` line for a mode this machine does not have: that week has no challenge here.

A key is a secret: :func:`public` is what may be shown, and :data:`SECRET` names the field to drop everywhere else."""
import datetime
import hashlib
import json
import os
import re
import secrets

from ..core import my_blocks as MY
from ..core import weekly as W
from ..mode_board_server import (BoardError, NAME_MAX, SOURCE, WEEK_MODES_MAX, WEEK_MODES_MIN, _HEX16,  # noqa: F401
                                 _HEX64, check_weekly, clear_machine, load_board, save_board, week_mode)

STAGED_KEY = "mode_boards"                  # Stern's project sidecar
FILE_NAME = "modeboards.json"               # the other makers': in the title's mode folder
INVITE_SOURCE = "PAD mode board invite"
BOARDS_MAX = 4                              # a machine's; the runtimes' BOARDS_MAX
MODE_MAX = 63
SECRET = "key"
PORT = 8091
#: said on a game that cannot have one
WEEKLY_WHY = "This game cannot have a challenge of the week."

# ---- the fingerprint --------------------------------------------------------------------------------------------------
#: Stern's form modes (mode_project.ModeSpec): the fields that only change how a mode looks, sounds or is kept
FORM_LOOKS = frozenset("""
    name title screen screen_title screen_art panel_color title_color screen_layout clip clip_title clip_file
    clip_seconds clip_when countdown end_sound lights light_color light_on_raw light_off_raw sound_start sound_shot
    sound_shot_every music sound_modes clip_source clip_from clip_length sound_source sound_from sound_length
    art_source art_from clip_crop art_crop clip_both callout_at restore_after priority light_shots
    light_shots_pattern select_title shakes online show_start show_end show_hit models ported extra
    """.split())
#: ... and those that are its rules. A test fails while a field is on neither list, so nobody adds one unsorted.
FORM_RULES = frozenset("""
    start_shot start_count start_or seconds scoring_shots award stack game_modes layer layer_priority layer_pause
    layer_shots inside block_modes keep_rules award_ladder shot_award end_shot starts_on ends_on starts cooldown
    multiball balls ball_save add_ball_shot add_ball_max start_ball_save multiball_on_shot start_also after after_when
    start_sequence sequence_reset_any magnet_ms scoop_hold_ms coil_holds shield building_floor building_shot
    roster_slot roster_more challenge challenge_launch place_mode done_count done_modes with_mode toy_moves
    game_wizard wizard_how
    """.split())
#: the other makers' ``.mode`` files: the keys that only change how a mode looks or sounds. ``code`` and
#: ``video_mode`` are file names (what is in the files counts instead).
KEY_LOOKS = frozenset("""
    name title sound_start sound_shot sound_end sound_complete sound_channel sound_like music_like music picture
    picture_at video video_at video_loop video_end video_end_at sound_by_mode light_shots select_title lamps lamp_color lamp_blink font_title font_value font_timer title_color
    value_color timer_color panel_color panel panel_at title_at value_at timer_at game_sounds music_duck hud sound_at
    sound_files music_files sound_shot_every lamp_pattern progress progress_picture progress_at progress_seconds
    score_table score_table_title score_table_picture score_table_picture_at score_table_at score_table_panel_color
    score_table_title_color score_table_line_color score_table_font_title score_table_font_line score_table_every
    score_table_seconds online code video_mode
    """.split())
#: a blocks mode's document: the parts that are its looks
BLOCK_LOOKS = frozenset("""
    format name priority screen screen_style hud bar info meters shows clips sounds music beds
    """.split())
#: the blocks that only show, play or light something (every maker's; online_add counts for a campaign, not here)
OP_LOOKS = frozenset("""
    callout words light_shot lights_off log clip sound show hud_text hud_counter hud_gauge hud_award hud_progress
    roster_progress game_show shake shake_game music fade gi online_add
    jjp_sound jjp_lamp jjp_lamp_off jjp_lamp_fade jjp_title light_show light_show_off panel game_sounds music_duck
    """.split())


def _tidy(v):
    """*v* with its words' spaces evened out and whole floats as ints, so a copy saved by another app version or
    through a shared file reads alike."""
    if isinstance(v, str):
        return " ".join(v.split())
    if isinstance(v, float) and v == int(v):
        return int(v)
    if isinstance(v, dict):
        return {str(k): _tidy(x) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [_tidy(x) for x in v]
    return v


def form_rules(values, defaults):
    """The rules of a Stern form mode: *values* and *defaults* are its fields by name. A field at its default is left
    out, so a setting a later app version adds changes no mode that does not use it."""
    out = {k: _tidy(v) for k, v in values.items()
           if k not in FORM_LOOKS and _tidy(v) != _tidy(defaults.get(k))}
    extra = values.get("extra")
    for k, v in (extra.items() if isinstance(extra, dict) else ()):     # a newer editor's: unknown, so it counts
        if v not in (None, "", 0, -1, False, [], {}):
            out["extra " + str(k)] = _tidy(v)
    return out


def key_rules(values):
    """The rules of a ``.mode`` file: *values* its keys (a repeated key a list, or its lines)."""
    out = {}
    for k, v in values.items():
        if k in KEY_LOOKS or v in (None, "", [], ()):
            continue
        lines = [str(x) for x in v] if isinstance(v, (list, tuple)) else str(v).splitlines()
        out[k] = [re.sub(r"\s*([,;=])\s*", r"\1", " ".join(x.split())) for x in lines if x.strip()]
    return out


def _ops(blocks):
    """A row of blocks without the ones that only show or play something."""
    out = []
    for b in blocks:
        if isinstance(b, dict) and "op" in b:
            if b["op"] in OP_LOOKS:
                continue
            b = {k: _ops(v) if isinstance(v, list) else v for k, v in b.items()}
            if b["op"] == "if" and not any(b.get(k) for k in ("then", "else", "do")):
                continue
        out.append(b)
    return out


def block_rules(program):
    """The rules of a blocks mode."""
    program = MY.inlined(program)                       # PAD-2711: what its own blocks do, not what they are called
    out = {k: v for k, v in program.items() if k not in BLOCK_LOOKS and k != "scripts" and v not in (None, "", [], {})}
    scripts = []
    for s in program.get("scripts") or ():
        do = _ops(s.get("do") or []) if isinstance(s, dict) else []
        if do:
            scripts.append({"hat": s.get("hat"), "do": do})
    out["scripts"] = scripts
    return _tidy(out)


def source_rules(text):
    """The rules of a mode written in C or C++: all of its source but its name, whatever its line endings."""
    text = re.sub(r'(#define[ \t]+MODE_NAME[ \t]+)"[^"\n]*"', r'\1""', text.replace("\r\n", "\n").replace("\r", "\n"))
    return "\n".join(ln.rstrip() for ln in text.strip().split("\n"))


def video_rules(doc):
    """A video mode's: its whole document but its name."""
    return _tidy({k: v for k, v in doc.items() if k not in ("name", "title", "id", "slug")})


def fingerprint(game, **parts):
    """16 hex digits for a mode of *game* (the title without its model or version) made of *parts*."""
    doc = {"game": " ".join(str(game).lower().split()), "v": 1}
    doc.update((k, v) for k, v in parts.items() if v)
    return hashlib.sha256(json.dumps(doc, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
                          .encode("ascii")).hexdigest()[:16]


# ---- a maker's modes --------------------------------------------------------------------------------------------------
def mode(ident, name, rules, why="", week_why=""):
    """One of a maker's modes, for the functions below: *rules* its fingerprint, *why* it cannot have a board,
    *week_why* it cannot take turns in a challenge of the week."""
    name = " ".join(str(name).split())
    if not why and ("|" in name or not name):
        why = "Give it a name without the | sign first."
    if not why and len(name.encode("utf-8")) > MODE_MAX:
        why = "Its name is too long for a board."
    return {"id": ident, "name": name, "rules": "" if why else rules, "why": why, "week_why": why or week_why}


def one_name_each(modes):
    """*modes* with the ones that share a name refused: the machine tells its modes apart by name."""
    names = [m["name"].lower() for m in modes]
    two = "Two modes have this name. Rename one first."
    return [dict(m, rules="", why=two, week_why=two)
            if names.count(m["name"].lower()) > 1 and not m["why"] else m for m in modes]


def folder_modes(cm, label):
    """*label*'s modes of a maker that keeps them as ``.mode`` files (*cm* its ``custom_modes`` module)."""
    out = []
    try:
        port = cm.load_port(label) or {}
        rows = cm.list_modes(label)
        folder = os.path.join(cm.modes_root(), label)
    except Exception:                                   # noqa: BLE001 - no folder yet: none
        return []
    game = "%s %s" % (getattr(cm, "MAKER", "") or cm.__name__.rsplit(".", 2)[-2], port.get("game") or label)
    for row in rows:
        name = row.get("name") or row["file"]
        try:
            values = dict(cm.read_mode(label, row["file"]))
            parts = {"keys": key_rules(values)}
            stem = row["file"][:-5] if row["file"].endswith(".mode") else row["file"]
            code = values.get("code") or ""
            for base in dict.fromkeys(b for b in (code, stem) if b):
                path = os.path.join(folder, base + ".blocks.json")
                if os.path.isfile(path):
                    parts["blocks"] = block_rules(_json(path))
                    parts["videos"] = _videos(folder, _videos_of(parts["blocks"]))
                    break
            if code and "blocks" not in parts:
                src = next((p for p in (os.path.join(folder, code + e) for e in (".py", ".gd", ".cs", ".c"))
                            if os.path.isfile(p)), os.path.join(folder, code + ".cpp"))
                with open(src, encoding="utf-8", errors="replace") as f:
                    parts["source"] = source_rules(f.read())
            if values.get("video_mode"):
                parts["video"] = _videos(folder, [values["video_mode"]])
            out.append(mode(row["file"], name, fingerprint(game, **parts)))
        except (OSError, ValueError, KeyError, AttributeError) as e:
            out.append(mode(row["file"], name, "", "Its files could not be read (%s)." % (
                getattr(e, "strerror", None) or e)))
    return one_name_each(out)


def _json(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def _videos_of(tree):
    """The video modes a blocks mode plays or reads, in document order (Stern's block_modes.uses_videos reads its
    documents the same way)."""
    out = []

    def walk(x):
        if isinstance(x, dict):
            if x.get("op") == "video_play" or x.get("kind") == "video_done" or x.get("k") == "video_result":
                v = str(x.get("video") or "").strip()
                if v and v not in out:
                    out.append(v)
            for v in x.values():
                walk(v)
        elif isinstance(x, list):
            for v in x:
                walk(v)
    walk(tree)
    return out


def _videos(folder, slugs):
    """What the video modes *slugs* in *folder* are: each document's rules, in order."""
    return [video_rules(_json(os.path.join(folder, s, "video_mode.json"))) for s in slugs]


# ---- the board and invite files ---------------------------------------------------------------------------------------
def name_problem(what, s):
    """Why *s* cannot be the *what* on a board, or ``""``."""
    from .stern.online_coop import word_problem
    w = word_problem(what, s, NAME_MAX, False)
    return w or ("The %s cannot have a | in it." % what if "|" in str(s) else "")


def address_problem(url):
    """Why a machine could not post to *url*, or ``""``."""
    from .stern.score_feed import url_problem
    why = url_problem(url)
    if why:
        return why.replace("your server", "the board's server")
    return "The address cannot have a | in it." if "|" in url else ""


def new_board(m, url):
    """A board for the mode *m* (a :func:`mode` row), kept at *url*, with no machine on it yet."""
    if m.get("why") or not m.get("rules"):
        raise BoardError(m.get("why") or "This mode cannot have a board.")
    why = address_problem((url or "").strip())
    if why:
        raise BoardError(why)
    return {"source": SOURCE, "id": secrets.token_hex(8), "title": m["name"], "mode": m["name"], "rules": [m["rules"]],
            "url": url.strip(), "max_points": None, "machines": [], "cleared": {}}


def new_weekly_board(title, rows, url, today=None):
    """A board for the modes *rows* (:func:`mode` rows) taking turns, a week each, the first of them this week."""
    title = " ".join(str(title or "").split())
    why = name_problem("board's name", title)
    if why:
        raise BoardError(why)
    if not WEEK_MODES_MIN <= len(rows) <= WEEK_MODES_MAX:
        raise BoardError("Pick %d to %d modes to take turns." % (WEEK_MODES_MIN, WEEK_MODES_MAX))
    for m in rows:
        if m.get("week_why"):
            raise BoardError("%s: %s" % (m["name"], m["week_why"]))
    b = new_board(rows[0], url)
    b["title"] = title
    b["weekly"] = check_weekly({"from": W.week_of(today or datetime.date.today()),
                                "modes": [{"mode": m["name"], "rules": [m["rules"]]} for m in rows]}, "This board")
    return b


def invite(board, name):
    """Put the machine *name* on *board* (changed in place) with a key of its own: its invite file's content."""
    name = " ".join(str(name or "").split())
    why = name_problem("machine's name", name)
    if why:
        raise BoardError(why)
    if any(m["name"].lower() == name.lower() for m in board["machines"]):
        raise BoardError("%s is already on this board. Remove it first to invite it again." % name)
    key = secrets.token_hex(32)
    board["machines"].append({"name": name, SECRET: key})
    more = {"weekly": json.loads(json.dumps(board["weekly"]))} if board.get("weekly") else {}
    return {"source": INVITE_SOURCE, "v": 1, "id": board["id"], "title": board["title"], "mode": board["mode"],
            "rules": list(board["rules"]), "url": board["url"], "machine": name, SECRET: key,
            **more}


def uninvite(board, name):
    """Take *name* off *board* (changed in place): its key stops working and its score goes."""
    left = [m for m in board["machines"] if m["name"] != name]
    if len(left) == len(board["machines"]):
        raise BoardError("%s is not on this board." % name)
    board["machines"] = left
    board.get("cleared", {}).pop(name, None)


def add_rules(board, m):
    """Let the copy *m* post to *board* as well (the same mode on the title's other model)."""
    if m.get("why") or not m.get("rules"):
        raise BoardError(m.get("why") or "This mode cannot have a board.")
    at = board
    if board.get("weekly"):
        at = next((x for x in board["weekly"]["modes"] if x["mode"].lower() == m["name"].lower()), None)
        if at is None:
            raise BoardError("%s is not one of this board's modes." % m["name"])
    if m["rules"] not in at["rules"]:
        at["rules"].append(m["rules"])


def other_copies(board, modes):
    """The names of *modes* whose rules *board* does not take (:func:`add_rules` lets them in)."""
    if board.get("weekly"):
        sets = {x["mode"].lower(): x["rules"] for x in board["weekly"]["modes"]}
        return [m["name"] for m in modes if m["rules"] and not m["why"] and m["rules"] not in sets.get(m["name"].lower(), [m["rules"]])]
    return [m["name"] for m in modes if m["rules"] and not m["why"] and m["rules"] not in board["rules"]]


def check_invite(raw, where="That file"):
    """*raw* as a joined board's settings, or :class:`BoardError`."""
    if isinstance(raw, dict) and raw.get("source") == SOURCE:
        raise BoardError("%s is the board's own file, for its server. Ask the board's owner for an invite." % where)
    if not isinstance(raw, dict) or raw.get("source") != INVITE_SOURCE:
        raise BoardError("%s is not an invite to a mode board." % where)
    e = entry(raw)
    if e is None:
        raise BoardError("%s is damaged. Ask the board's owner for a new invite." % where)
    why = address_problem(e["url"])
    if why:
        raise BoardError(why)
    return e


def read_invite(path):
    try:
        if os.path.getsize(path) > 65536:
            raise ValueError
        raw = _json(path)
    except OSError as e:
        raise BoardError("The invite could not be read: %s" % (e.strerror or e))
    except ValueError:
        raise BoardError("%s is not an invite to a mode board." % os.path.basename(path))
    return check_invite(raw, os.path.basename(path))


def write_invite(path, content):
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        json.dump(content, f, indent=2)
        f.write("\n")


# ---- the joined boards ------------------------------------------------------------------------------------------------
def entry(raw):
    """One joined board as it is kept, or None when it is not whole."""
    if not isinstance(raw, dict):
        return None
    out = {k: raw.get(k) if isinstance(raw.get(k), str) else "" for k in
           ("id", "title", "mode", "url", "machine", SECRET, "file")}
    rules = raw.get("rules")
    out["rules"] = [r for r in rules if isinstance(r, str) and _HEX16.match(r)] if isinstance(rules, list) else []
    if (not _HEX16.match(out["id"]) or not _HEX64.match(out[SECRET]) or not out["rules"] or not out["mode"]
            or name_problem("machine's name", out["machine"])):
        return None
    out["title"] = out["title"] or out["mode"]
    if raw.get("weekly") is not None:
        try:
            out["weekly"] = check_weekly(raw["weekly"])
        except BoardError:
            return None
    return out


def normal(raw):
    """Kept settings as ``{"boards": [...]}``; a board that is not whole is left out."""
    rows = raw.get("boards") if isinstance(raw, dict) else None
    out, seen = [], set()
    for r in rows if isinstance(rows, list) else ():
        e = entry(r)
        if e and e["id"] not in seen:
            seen.add(e["id"])
            out.append(e)
    return {"boards": out[:BOARDS_MAX]}


def join(settings, e):
    """*settings* with the board *e* joined; a new invite to a board already joined takes the old one's place."""
    rows = list(normal(settings)["boards"])
    at = next((i for i, b in enumerate(rows) if b["id"] == e["id"]), None)
    if at is None and len(rows) >= BOARDS_MAX:
        raise BoardError("A machine can be on up to %d boards. Leave one first." % BOARDS_MAX)
    if at is None:
        rows.append(e)
    else:
        rows[at] = dict(e, file=e.get("file") or rows[at].get("file") or "")
    return {"boards": rows}


def leave(settings, board_id):
    return {"boards": [b for b in normal(settings)["boards"] if b["id"] != board_id]}


def _own(want, modes):
    """``(row, why not)``: the one of *modes* that is *want* (``{"mode", "rules"}``), or None and the reason."""
    m = next((m for m in modes if m["rules"] and m["rules"] in want["rules"]), None)
    if m:
        return m, ""
    same = next((m for m in modes if m["name"].lower() == want["mode"].lower()), None)
    if same is None:
        return None, "%s is not among your modes. Import the copy that was shared with the board." % want["mode"]
    return None, same["why"] or (
        "Your copy of %s has different rules from the board's. Import the shared copy again." % want["mode"])


def week_rows(board, modes):
    """``[(mode's name on the board, own row or None, why not)]``: a weekly board's modes in turn, as this machine has
    them. A mode that is no challenge of its own here cannot be offered in its week, so it does not count either."""
    out = []
    for want in board["weekly"]["modes"]:
        m, why = _own(want, modes)
        if m and m.get("week_why"):
            m, why = None, "%s: %s" % (m["name"], m["week_why"])
        out.append((want["mode"], m, why))
    return out


def matched(settings, modes, weekly=False):
    """``[(board, mode name, why not)]``: which of *modes* each joined board counts. The name is ``""`` with a reason
    when none does. *weekly*: this game can have a challenge of the week."""
    out = []
    for b in normal(settings)["boards"]:
        if b.get("weekly") and not weekly:              # parity: a game with no network or start menu for it says so
            out.append((b, "", WEEKLY_WHY))
            continue
        if b.get("weekly"):
            rows = week_rows(b, modes)
            m = next((m for _name, m, _why in rows if m), None)
            why = rows[0][2]
        else:
            m, why = _own(b, modes)
        out.append((b, m["name"], address_problem(b["url"])) if m else (b, "", why))
    return out


def cfg_lines(settings, modes, weekly=False):
    """The lines of the machine's ``scorefeed.cfg`` for each joined board one of *modes* counts on."""
    out = []
    for b, name, why in matched(settings, modes, weekly):
        if why:
            continue
        rules = next(m["rules"] for m in modes if m["name"] == name and m["rules"])
        out.append("board " + "|".join((b["url"].strip(), b["id"], b[SECRET], rules, b["machine"], name)))
        if b.get("weekly"):
            rows = week_rows(b, modes)
            out.append("weekly %s|%d|%d" % (b["id"], b["weekly"]["from"], len(rows)))
            out += ["weekmode %s|%d|%s|%s" % (b["id"], i, m["rules"], m["name"])
                    for i, (_name, m, _why) in enumerate(rows) if m]
    return out


def turns(weekly_part, today=None, n=4):
    """``[{"from", "mode"}]``: the next *n* weeks of a weekly board, this one first."""
    week = W.week_of(today or datetime.date.today())
    return [{"from": W.monday(w).isoformat(), "mode": week_mode({"weekly": weekly_part}, w)["mode"]}
            for w in range(week, week + n)]


def public(settings, modes, weekly=False, today=None):
    """The joined boards as the app shows them, with no key."""
    out = []
    for b, _name, why in matched(settings, modes, weekly):
        row = {"id": b["id"], "title": b["title"], "mode": b["mode"], "url": b["url"], "machine": b["machine"],
               "file": b["file"], "ok": not why, "why": why}
        if b.get("weekly"):
            row["weeks"] = turns(b["weekly"], today, 2)
            row["missing"] = [] if why else [w for _n, m, w in week_rows(b, modes) if not m]
        out.append(row)
    return out


def server_command(path, port=PORT):
    """What its owner types to run the board in *path*."""
    return 'python -m pinball_decryptor.mode_board_server --board "%s" --port %d' % (path, port)


def said(e):
    """An error as a sentence for the page."""
    if isinstance(e, OSError):
        return "The file could not be written: %s." % (e.strerror or e)
    s = str(e)
    return s[:1].upper() + s[1:] + ("" if s.endswith(".") else ".")


def default_file_name(what, name):
    """A file name for a board or an invite, from the mode's and the machine's names."""
    stem = re.sub(r"[^A-Za-z0-9]+", "-", name).strip("-").lower() or "mode"
    return "%s-%s.json" % (stem, what)


"""PAD-2140: Jersey Jack default settings and high-score names.

A JJP game is encrypted, and its factory settings are compiled into it, so
nothing in the install ISO can be read or patched.  What the game does on a
boot is plain, though (Godfather 02.03 on the rig, 2026-12-16):

* every setting is a file ``<JJPEDIR>/<GAMENAME>/vf/adj/<filename>`` holding
  one 8-byte little-endian number.  A first boot writes each missing one with
  the compiled default, and a factory reset rewrites them all;
* every boot writes ``vf/info/adj_info.json``: each setting's menu name,
  file name, menu page (``subhead``), value type, default, minimum, maximum
  and help line, by section (``system``, ``pricing``, ``game`` ...);
* the high scores are ``vf/misc/high_scores<n>`` (288-byte records: the name
  NUL-padded in the first 128 bytes, the score as an int64 at 128; record 0
  is the Grand Champion) and one such record per mode champion
  (``vf/misc/<mode>champ<n>``).

So the tab reads a boot's ``adj_info.json`` plus the score files the game
wrote on a fresh start (the runtime keeps those, see :data:`FACTORY_DIR`), and
the bake is ``pad_defaults.seed``: the PAD runtime (``jjpmodes.c``,
``seed_defaults``) writes each listed file at load, before the game reads
``vf``, when the machine has none yet.  A fresh machine starts from them; a
machine with its own saved settings keeps them.  Proven on the rig: Free
Play off, 5 balls, PAD as Grand Champion and DVB at the top of the table.
"""
import json
import os
import re
import struct

from ...core import default_settings as DS
from . import custom_modes as CM

#: what PAD's runtime reads from the modes folder
SEED_NAME = "pad_defaults.seed"
#: where the runtime keeps a fresh boot's own files (under the game's folder)
FACTORY_DIR = "pad_factory"

#: adj_info.json sections the operator menu shows, in menu order, with the
#: tab's group name.  "hidden" (credits, counters), "coil" (pulse times) and
#: "network_advanced" are not settings worth a default.
SECTIONS = (("pricing", "Pricing"), ("system", "Standard"), ("game", "Game"),
            ("high_score", "High scores"), ("audio", "Audio"),
            ("redemption", "Redemption"))
TOGGLES = ("YesNo", "YesNoConfirmYes", "OnOff")
INT64_MAX = 2 ** 63 - 1

RECORD = 288            # one high-score record
NAME_LEN = 128          # the name field at its start
NAME_MAX = 12           # longest name the tab takes (the stock ones are 11)
NAME_RE = re.compile(r"^[A-Z0-9 .'&!?-]*$")
HS_TABLE = re.compile(r"^high_scores\d*$")
CHAMP = re.compile(r"^([a-z0-9]+?champ)[a-z]*\d*$")

WHERE = ("A fresh machine starts with these settings and high scores. A "
         "machine that has saved its own settings keeps them until they "
         "are reset to factory defaults. They go to the machine with PAD's "
         "modes, so build the install ISO on the Modes tab.")
NOT_BOOTED = ("PAD reads a Jersey Jack game's settings from the game itself. "
              "Boot it once on the Emulate tab, then open this tab again.")
#: the tab hands this module the install ISO, not the project folder
READS_ISO = True
#: where the emulator keeps a title's files, in the app's Linux
JAIL_GAMES = "/var/tmp/jjp_run/jjpe/gen1"
DISTROS = ("PAD-Runtime", "Ubuntu")
NAME_TIP = ("The name shown for this score on a fresh machine (%s in the "
            "stock game). Up to %d letters.")


class JjpSettingsError(ValueError):
    pass


# ------------------------------------------------------------------ settings
def _int(v, fallback=0):
    try:
        return int(str(v).strip())
    except (TypeError, ValueError):
        return fallback


def _help(e):
    vt = e.get("valtype")
    text = (e.get("description") or "").strip()
    if text and text[-1] not in ".!?)":
        text += "."
    extra = {"Currency": "In cents: 100 is $1.00.",
             "OffInt64": "0 is Off."}.get(vt, "")
    return " ".join(t for t in (text, extra) if t)


def rows_from(adj_info):
    """The tab's rows from a parsed ``adj_info.json``.  Row names are the
    setting's file name, which is also what the bake writes."""
    rows, seen = [], set()
    for sec, title in SECTIONS:
        for e in adj_info.get(sec) or ():
            if not isinstance(e, dict):
                continue
            fn = str(e.get("filename") or "")
            if not re.match(r"^[A-Za-z0-9_]+$", fn) or fn in seen:
                continue
            seen.add(fn)
            lo, hi = _int(e.get("min")), _int(e.get("max"), INT64_MAX)
            dflt = _int(e.get("default"), lo)
            sub = str(e.get("subhead") or "").strip().title()
            row = {"name": fn, "label": str(e.get("name") or fn).strip() or fn,
                   "group": "%s: %s" % (title, sub) if sub else title,
                   "help": _help(e), "status": None,
                   "default": dflt, "min": lo, "max": hi, "step": 1,
                   "labels": None}
            if e.get("valtype") in TOGGLES and (lo, hi) == (0, 1):
                row["kind"] = "toggle"
            else:
                row["kind"] = "number"
            rows.append(row)
    return rows


# ------------------------------------------------------------------ scores
def records(data):
    """``[(name, score)]`` of a high-score file's records."""
    out = []
    for i in range(0, len(data) - RECORD + 1, RECORD):
        r = data[i:i + RECORD]
        name = r[:NAME_LEN].split(b"\0", 1)[0].decode("latin-1", "replace")
        out.append((name, struct.unpack_from("<q", r, NAME_LEN)[0]))
    return out


def _champ_names(adj_info):
    """``{'deliverychamp': 'Delivery Champ'}`` from the champion credit rows
    of ``adj_info.json`` (``deliverychampcredit2`` / "Delivery Champ
    Credits"), which name each champion the way the menu does."""
    out = {}
    for e in adj_info.get("high_score") or ():
        if not isinstance(e, dict):
            continue
        fn, nm = str(e.get("filename") or ""), str(e.get("name") or "")
        m = re.match(r"^([a-z0-9]+?champ)credit\d*$", fn)
        if m and nm.endswith(" Credits"):
            out[m.group(1)] = nm[:-len(" Credits")].strip()
    return out


def score_files(misc):
    """The high-score files among ``{file name: bytes}`` (a boot's
    ``vf/misc``), in the order the tab lists them: the table first, then
    the champions."""
    table = sorted(n for n, b in misc.items()
                   if HS_TABLE.match(n) and b and len(b) % RECORD == 0)
    champs = sorted(n for n, b in misc.items()
                    if CHAMP.match(n) and len(b) == RECORD)
    return table[-1:] + champs


def _display(fn, idx, champs):
    if HS_TABLE.match(fn):
        return "Grand Champion" if idx == 0 else "High Score %d" % idx
    m = CHAMP.match(fn)
    base = m.group(1) if m else fn
    return champs.get(base) or base.replace("champ", " champ").title()


def slots_from(misc, adj_info=None):
    champs = _champ_names(adj_info or {})
    out = []
    for fn in score_files(misc):
        for i, (name, score) in enumerate(records(misc[fn])):
            shown = name.strip()
            out.append({"label": "%s/%d" % (fn, i),
                        "display": _display(fn, i, champs),
                        "initials": shown, "initials_max": NAME_MAX,
                        "name": "", "name_max": 0, "adjustment": None,
                        "score_text": "{:,}".format(score),
                        "initials_tip": NAME_TIP % (shown or "blank",
                                                    NAME_MAX)})
    return out


# ------------------------------------------------------------------ a boot's files
class Boot(object):
    """What one boot of a title left: ``game`` (GAMENAME), ``version``,
    ``adj_info`` (parsed) and ``misc`` (``{score file: bytes}`` from a fresh
    start)."""

    def __init__(self, game, version, adj_info, misc):
        self.game, self.version = game, version
        self.adj_info, self.misc = adj_info, dict(misc)

    def defaults(self, title=""):
        return DS.Defaults(rows_from(self.adj_info),
                           slots_from(self.misc, self.adj_info),
                           where=WHERE, title=title or self.game)


def load_boot(folder):
    """A :class:`Boot` from a folder laid out like the runtime's
    :data:`FACTORY_DIR` record: ``info.json`` (``game``, ``version``),
    ``adj_info.json`` and ``misc/<score files>``.  None when it isn't one."""
    try:
        with open(os.path.join(folder, "info.json")) as f:
            info = json.load(f)
        with open(os.path.join(folder, "adj_info.json"), "rb") as f:
            adj = json.loads(f.read().decode("utf-8", "replace"))
    except (OSError, ValueError):
        return None
    misc = {}
    mdir = os.path.join(folder, "misc")
    if os.path.isdir(mdir):
        for n in os.listdir(mdir):
            p = os.path.join(mdir, n)
            if os.path.isfile(p) and os.path.getsize(p) < 1 << 20:
                with open(p, "rb") as f:
                    misc[n] = f.read()
    return Boot(str(info.get("game") or ""), str(info.get("version") or ""),
                adj, misc)


# ------------------------------------------------------------------ baking
def seed_text(boot, values, names, log=None):
    """``(n, text)``: the ``pad_defaults.seed`` that carries *values*
    (``{file name: int}``) and *names* (``{"<file>/<record>": {"initials"}}``)
    for *boot*'s title, or ``(0, "")`` when nothing differs from the stock
    game."""
    def _log(msg, level="info"):
        if log:
            log(msg, level)
    rows = {r["name"]: r for r in rows_from(boot.adj_info)}
    lines, n = [], 0
    for key in sorted(values or {}):
        r = rows.get(key)
        if r is None:
            continue
        v = DS.clamp(r, values[key])
        if v == r["default"]:
            continue
        lines.append("vf/adj/%s %s" % (key, struct.pack("<q", v).hex()))
        n += 1
        _log("  %s: %s" % (r["label"], ("On" if v else "Off")
                           if r["kind"] == "toggle" else v))
    files = score_files(boot.misc)
    for fn in files:
        data = bytearray(boot.misc[fn])
        hit = False
        for i, (old, _score) in enumerate(records(data)):
            slot = (names or {}).get("%s/%d" % (fn, i))
            if not slot:
                continue
            new = str(slot.get("initials") or "").upper().strip()[:NAME_MAX]
            if not new or new == old.strip() or not NAME_RE.match(new):
                continue
            at = i * RECORD
            data[at:at + NAME_LEN] = new.encode("ascii").ljust(NAME_LEN, b"\0")
            hit, n = True, n + 1
            _log("  %s: %s" % (_display(fn, i, _champ_names(boot.adj_info)),
                               new))
        if hit:
            lines.append("vf/misc/%s %s" % (fn, bytes(data).hex()))
    if not lines:
        return 0, ""
    head = ["# PAD default settings: each file is written on the machine "
            "only when it has none yet", "game %s" % boot.game]
    return n, "\n".join(head + lines) + "\n"


def parse_seed(text):
    """``(game, {path: bytes})`` of a seed file (for tests and the log)."""
    game, files = "", {}
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("game "):
            game = line[5:]
            continue
        path, _, hx = line.partition(" ")
        files[path] = bytes.fromhex(hx)
    return game, files


def boot_text(boot):
    """The files of *boot* as :func:`load_boot` reads them."""
    return {"info.json": json.dumps({"game": boot.game,
                                     "version": boot.version}).encode(),
            "adj_info.json": json.dumps(boot.adj_info).encode()}


# ------------------------------------------------------------------ finding a boot
def cache_root():
    """The app's copy of each title's boot record (PAD_JJP_FACTORY_DIR moves
    it - the tests)."""
    env = os.environ.get("PAD_JJP_FACTORY_DIR")
    if env:
        return env
    return os.path.join(os.path.dirname(CM.modes_root()), "jjp_factory")


def game_dirs(game):
    """Where a boot of *game* on the emulator left its files: the jail in
    the app's Linux, seen from Windows (PAD_JJP_GAME_ROOTS, a list of
    folders holding ``<game>``, replaces them - the tests)."""
    env = os.environ.get("PAD_JJP_GAME_ROOTS")
    if env is not None:
        roots = [r for r in env.split(os.pathsep) if r]
    elif os.name == "nt":
        roots = [r"\\wsl.localhost\%s%s" % (d, JAIL_GAMES.replace("/", "\\"))
                 for d in DISTROS]
    else:
        roots = [JAIL_GAMES]
    return [os.path.join(r, game) for r in roots]


def _score_misc(folder):
    out = {}
    if os.path.isdir(folder):
        for n in sorted(os.listdir(folder)):
            p = os.path.join(folder, n)
            if ((HS_TABLE.match(n) or CHAMP.match(n)) and os.path.isfile(p)
                    and os.path.getsize(p) < 1 << 20):
                with open(p, "rb") as f:
                    out[n] = f.read()
    return out


def _live_boot(gdir, game):
    """A :class:`Boot` from a title's live ``vf`` (a boot without PAD's
    runtime): its scores may have been played, so the cache only takes them
    the first time."""
    try:
        with open(os.path.join(gdir, "vf", "info", "adj_info.json"),
                  "rb") as f:
            adj = json.loads(f.read().decode("utf-8", "replace"))
    except (OSError, ValueError):
        return None
    version = ""
    try:                    # only the version: the file also names the key
        with open(os.path.join(gdir, "vf", "info", "game_info.json"),
                  "rb") as f:
            version = str(json.loads(f.read().decode("utf-8", "replace"))
                          .get("software_version") or "")
    except (OSError, ValueError, AttributeError):
        pass
    return Boot(game, version, adj, _score_misc(os.path.join(gdir, "vf",
                                                             "misc")))


def _save(boot, folder, scores):
    os.makedirs(os.path.join(folder, "misc"), exist_ok=True)
    for n, data in boot_text(boot).items():
        with open(os.path.join(folder, n), "wb") as f:
            f.write(data)
    if scores:
        mdir = os.path.join(folder, "misc")
        for n in os.listdir(mdir):
            os.remove(os.path.join(mdir, n))
        for n, data in boot.misc.items():
            with open(os.path.join(mdir, n), "wb") as f:
                f.write(data)


def find_boot(game):
    """The newest boot record of *game* (GAMENAME), kept in the app's cache:
    the runtime's ``pad_factory`` record first (its score files are the
    stock ones), else the live ``vf`` of a boot without the runtime.  None
    when the game was never booted here."""
    if not re.match(r"^[A-Za-z0-9_.-]+$", game or ""):
        return None
    cache = os.path.join(cache_root(), game)
    for gdir in game_dirs(game):
        try:
            fresh = load_boot(os.path.join(gdir, FACTORY_DIR))
            live = None if fresh else _live_boot(gdir, game)
        except OSError:
            continue
        got = fresh or live
        if got is None:
            continue
        if fresh:
            fresh.game = game
        kept = load_boot(cache)
        old = dict(kept.misc) if kept else {}
        if fresh:
            # stock scores from the runtime win, file by file: a boot that
            # was seeded leaves its seeded files out of the record
            old.update(fresh.misc)
            got.misc, scores = old, True
        elif old:
            # a live vf's scores may have been played: keep the first seen
            got.misc, scores = old, False
        else:
            scores = True
        try:
            _save(got, cache, scores)
        except OSError:
            pass
        return got
    return load_boot(cache)


def game_of(path):
    """``(label, GAMENAME)`` of an install ISO (or a folder named after the
    title), ("", "") when PAD doesn't know it."""
    label = ""
    if path and os.path.isfile(path):
        label = CM.label_for_card(path)
    elif path and os.path.isdir(path):
        stem = CM._squash(os.path.basename(os.path.normpath(path)))
        for t in CM.titles():
            if CM._squash(t["label"]) == stem:
                label = t["label"]
    if not label:
        return "", ""
    game = (CM.load_port(label) or {}).get("game") or ""
    return label, game


# ------------------------------------------------------------------ the provider
def read(path):
    """:class:`~core.default_settings.Defaults` of the JJP title whose
    install ISO is *path*, from a boot of it on the emulator."""
    label, game = game_of(path)
    if not game:
        raise JjpSettingsError("PAD doesn't know which Jersey Jack game this "
                               "is.")
    boot = find_boot(game)
    if boot is None:
        raise JjpSettingsError(NOT_BOOTED)
    d = boot.defaults(CM.display_name(label))
    if not d.rows:
        raise JjpSettingsError(NOT_BOOTED)
    return d


def bake(source, values, names, log=None):
    """``(n, {SEED_NAME: bytes})`` for the title of *source* (its install
    ISO): the seed file PAD's runtime writes on a fresh machine."""
    _label, game = game_of(source)
    boot = find_boot(game) if game else None
    if boot is None:
        raise JjpSettingsError(NOT_BOOTED)
    n, text = seed_text(boot, values, names, log)
    return n, ({SEED_NAME: text.encode("ascii")} if n else {})


def write_seed(label, want, log=None):
    """Write the title's ``pad_defaults.seed`` for *want* (``{"settings",
    "high_scores"}``, :func:`core.default_settings.for_run`) into its mode
    folder, or remove it when nothing differs from the stock game.  The
    number of settings and names it carries."""
    game = (CM.load_port(label) or {}).get("game") or ""
    folder = CM.title_dir(label, seed=False)
    path = os.path.join(folder, SEED_NAME)
    want = want or DS.EMPTY
    n, text = 0, ""
    if game and not DS.is_empty(want):
        boot = find_boot(game)
        if boot is None:
            if log:
                log("Default settings: " + NOT_BOOTED, "warning")
        else:
            n, text = seed_text(boot, want.get("settings"),
                                want.get("high_scores"), log)
    if not n:
        if os.path.isfile(path):
            os.remove(path)
        return 0
    if not os.path.isdir(folder):
        os.makedirs(folder, exist_ok=True)
    if not os.path.isfile(os.path.join(folder, "title.cfg")):
        CM.write_cfg(os.path.join(folder, "title.cfg"), {"game": game},
                     "%s - title-wide defaults for every mode in this folder"
                     % label)
    with open(path, "w", newline="\n") as f:
        f.write(text)
    return n

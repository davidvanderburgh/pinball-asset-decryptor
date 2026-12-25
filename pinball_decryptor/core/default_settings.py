"""PAD-2140: factory default settings for the makers beyond Stern.

Stern's Default Settings tab patches compiled defaults in the game program
(``plugins/stern/adjustments.py``).  Every other maker keeps its defaults
somewhere of its own - a YAML template in the package (American Pinball), a
table in the game program (Pinball Brothers), a SQLite file (Dutch
Pinball), dict literals in the compiled GDScript inside the game's PCK
(Barrels of Fun), tables in the WPC ROM or the game program (Chicago Gaming,
Pedretti) - so each one has a small *settings module* with two functions:

``read(path) -> Defaults``
    What the game file at *path* (the Extract tab's input) ships as its
    factory defaults.  Read-only and quick: the tab calls it on every visit.

``bake(source, values, names, log) -> (n, files)``
    The bytes that carry *values* (``{row name: int}``) and *names*
    (``{slot label: {"initials", "name"}}``) into a build.  *source* is
    whatever that maker's Write pipeline builds from (its project folder, its
    unpacked program); ``files`` maps each changed file to its new bytes and
    the Write ships them in place of the project's own.  ``n`` counts the
    settings and names written.

The Write pipelines take what to bake as ``pipeline.default_settings``
(:func:`for_run`), which the app sets from the active preset and the
project's staged changes before the run starts, so a setting rides inside the
build like any other changed file.

Jersey Jack is the exception: its game is encrypted and its Write doesn't
carry PAD's runtime, so ``plugins.jjp.settings`` reads a boot of the game on
the emulator and writes ``pad_defaults.seed`` into the title's mode folder,
which the Modes tab's build, try and stick carry to the machine.

Rows have the shape the tab's form uses for Stern (``name``, ``label``,
``group``, ``help``, ``default``, ``min``, ``max``, ``step``, ``kind`` =
``toggle`` / ``enum`` / ``number``, ``labels`` = one caption per value for an
enum).  Every value is a whole number: a row whose game value is text (an
``'On'`` / ``'Off'`` choice) is an enum, and its number is the index of the
choice.  High-score slots have the shape of
``plugins.stern.high_scores.HighScoreDefaults.rows``: ``label`` (the stable
key), ``display``, ``initials``, ``initials_max``, ``name``, ``name_max``,
``adjustment`` (None here).
"""

import importlib

# manufacturer key -> its settings module (relative to this package's parent)
MODULES = {
    "ap": "..plugins.ap.settings",
    "dp": "..plugins.dp.settings",
    "spooky": "..plugins.spooky.settings",
    "pb": "..plugins.pb.settings",
    "bof": "..plugins.bof.settings",
    "jjp": "..plugins.jjp.settings",
    "cgc": "..plugins.cgc.settings",
    "pedretti": "..plugins.pedretti.settings",
}

# What the Write passes on as "nothing to bake".
EMPTY = {"settings": {}, "high_scores": {}}


class Defaults:
    """One game file's factory defaults: the settings *rows*, the high-score
    *slots*, and a plain sentence on where they live (*where*, shown under
    the tab's heading)."""

    def __init__(self, rows, slots=(), where="", title=""):
        self.rows = list(rows)
        self.slots = list(slots)
        self.where = where
        self.title = title


def module_for(mfr_key):
    """The settings module of *mfr_key*, or None when that maker has none."""
    name = MODULES.get(mfr_key or "")
    if not name:
        return None
    return importlib.import_module(name, __package__)


def supported(mfr_key):
    return mfr_key in MODULES


def read(mfr_key, path):
    """:class:`Defaults` of the game file at *path*.  Raises when the file is
    not one this maker's module can read."""
    mod = module_for(mfr_key)
    if mod is None:
        raise ValueError("No default settings for this maker.")
    out = mod.read(path)
    # captions by position, always a list: the tab shows them on their own
    # (Stern's dicts are numbered as its own menu does)
    out.rows = [dict(r, labels=[r["labels"][i] for i in range(len(r["labels"]))])
                if isinstance(r.get("labels"), dict) else r for r in out.rows]
    return out


def for_run(preset_values=None, staged_values=None, staged_names=None):
    """What a Write bakes: the active preset's values, then the project's
    staged ones over them (an explicit staging wins, as on Stern), and the
    staged high-score names.  Keys a game does not have are skipped by its
    module, so a preset saved on another title is harmless."""
    vals = {}
    for src in (preset_values, staged_values):
        for k, v in (src or {}).items():
            try:
                vals[str(k)] = int(v)
            except (TypeError, ValueError):
                continue
    names = {}
    for label, fields in (staged_names or {}).items():
        if isinstance(fields, dict):
            clean = {k: str(v) for k, v in fields.items()
                     if k in ("initials", "name")}
            if clean:
                names[str(label)] = clean
    return {"settings": vals, "high_scores": names}


def is_empty(wanted):
    return not wanted or (not wanted.get("settings")
                          and not wanted.get("high_scores"))


def clamp(row, value):
    """*value* pulled into *row*'s range (a stored default outside it, as
    some games ship, stays allowed)."""
    lo = min(row["min"], row["default"])
    hi = max(row["max"], row["default"])
    return max(lo, min(hi, int(value)))

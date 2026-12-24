"""PAD-2424: the factory settings of Pedretti's two kits.

* Tales of the Arabian Nights Remake: tables in ``update/pp``
  (:mod:`pinball_decryptor.core.adj_records`);
* Funhouse 2.0: the setup routine in ``update/pinball/pinterface``
  (:mod:`.fh2_settings`).

The tab reads the update file itself, or a project folder extracted from one.
Write bakes into the program it is about to put in the update.
"""
from __future__ import annotations

import os
import tarfile
import zipfile

from ...core import adj_records as AR
from ...core import default_settings as DS
from . import fh2_settings
from .formats import (GAME_DISPLAY, TOTAN_DISPLAY, is_code_update,
                      totan_root)

TOTAN_PROGRAM = "update/pp"
FH2_PROGRAM = "update/pinball/pinterface"
TOTAN_TABLES = [("adj_table_ap", "Standard"), ("adj_table_an", "Game"),
                ("adj_z5_table", "Remake")]
# game_adj_pre_nvram_callback() makes this row's default, lowest and highest
# all 0 at every start, before the saved settings are read
TOTAN_LOCKED = {"ALLOW CHASE BALL"}
WHERE = ("These are the defaults in the game program. A fresh machine, or one "
         "after a factory reset, starts with them. A machine that has saved "
         "its own settings keeps them until then.")

_cache = {}


class PedrettiSettingsError(AR.AdjError):
    """No readable settings; the message is for the log and the tab."""


def _program(path):
    """``(rel, bytes)`` of the game program in an update or a project."""
    if os.path.isdir(path):
        for rel in (TOTAN_PROGRAM, FH2_PROGRAM):
            p = os.path.join(path, *rel.split("/"))
            if os.path.isfile(p):
                with open(p, "rb") as f:
                    return rel, f.read()
    elif is_code_update(path):
        with tarfile.open(path, "r|gz") as tar:
            for m in tar:
                if m.isfile() and m.name.lstrip("./") == FH2_PROGRAM:
                    return FH2_PROGRAM, tar.extractfile(m).read()
    else:
        root = totan_root(path)
        if root is not None:
            with zipfile.ZipFile(path) as z:
                return TOTAN_PROGRAM, z.read(root + TOTAN_PROGRAM)
    raise PedrettiSettingsError("There is no game program with settings in "
                                "here.")


def read(path):
    """:class:`~core.default_settings.Defaults` of an update file, or of the
    project folder extracted from one."""
    key = None
    if not os.path.isdir(path):
        st = os.stat(path)
        key = (os.path.abspath(path), st.st_size, st.st_mtime_ns)
    if key is None or key not in _cache:
        try:
            rel, data = _program(path)
        except (tarfile.TarError, zipfile.BadZipFile, EOFError, KeyError) as e:
            raise PedrettiSettingsError("The update couldn't be read (%s)."
                                        % e)
        if rel == FH2_PROGRAM:
            rows, slots = fh2_settings.read(data)
            title = GAME_DISPLAY
        else:
            rows, slots = AR.rows(AR.Program(data), TOTAN_TABLES,
                                  TOTAN_LOCKED), []
            title = TOTAN_DISPLAY
        if not rows:
            raise PedrettiSettingsError("This game's settings couldn't be "
                                        "read.")
        got = DS.Defaults([{k: v for k, v in r.items()
                            if not k.startswith("_")} for r in rows],
                          slots, where=WHERE, title=title)
        if key is None:
            return got
        _cache.clear()
        _cache[key] = got
    d = _cache[key]
    return DS.Defaults([dict(r) for r in d.rows], [dict(s) for s in d.slots],
                       d.where, d.title)


def bake_program(rel, data, wanted, log=None):
    """``(n, bytes)``: the program *data* with the Default Settings tab's
    *wanted* as its factory defaults."""
    values = (wanted or {}).get("settings") or {}
    names = (wanted or {}).get("high_scores") or {}
    if rel == FH2_PROGRAM:
        return fh2_settings.bake(data, values, names, log)
    return AR.bake(data, TOTAN_TABLES, values, log, locked=TOTAN_LOCKED)


def bake(source, values, names, log=None):
    """``(n, {rel: bytes})`` for the update or project folder *source*."""
    rel, data = _program(source)
    n, new = bake_program(rel, data, {"settings": values,
                                      "high_scores": names}, log)
    return n, {rel: new} if n and new != data else {}


def put(rel, data, pipeline):
    """``(n, bytes)`` for a Write *pipeline*: its ``default_settings`` baked
    into the program *data*.  When that can't be done the log says so and the
    program stays as it was, so the rest of the build still goes ahead."""
    wanted = pipeline.default_settings
    if DS.is_empty(wanted):
        return 0, data
    pipeline._log("Writing the default settings...", "info")
    try:
        return bake_program(rel, data, wanted, pipeline._log)
    except AR.AdjError as e:
        pipeline._log("  ! Couldn't write the default settings (%s); the "
                      "build keeps the game's own." % e, "error")
        return 0, data

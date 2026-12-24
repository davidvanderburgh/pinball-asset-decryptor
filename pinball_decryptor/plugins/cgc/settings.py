"""PAD-2424: the factory settings of Chicago Gaming's remakes.

Each remake keeps its operator settings as tables in the program that runs
the rules, and a machine with no saved settings (new, or after a factory
reset) copies the defaults out of them:

* Monster Bash, Attack from Mars, Medieval Madness: the WPC ROM the remake's
  emulator runs, ``<data>/rom/<file>`` (:mod:`.wpc_adjustments`);
* Cactus Canyon: the game program ``pin``
  (:mod:`pinball_decryptor.core.adj_records`);
* Pulp Fiction: its own ``pin`` (:mod:`.pulp_adjustments`).

What the tab reads is the card image itself: the program is a few megabytes
at a known path, read in place through the partitions (an installer card's
``emmc.img`` included), so nothing is unpacked.  A project folder reads too,
and Write bakes from that one, with the project's own edits in it.
"""
from __future__ import annotations

import os

from ...core import adj_records as AR
from ...core import default_settings as DS

WHERE = ("These are the defaults in the game program. A fresh machine, or one "
         "after a factory reset, starts with them. A machine that has saved "
         "its own settings keeps them until then.")

CC_TABLES = [("adj_table_ap", "Standard"), ("adj_table_cc", "Game"),
             ("adj_cgc_table", "Remake")]

_cache = {}


class CgcSettingsError(AR.AdjError):
    """No readable settings; the message is for the log and the tab."""


def _kind(rel, data):
    """The module that reads the program *data*, or None."""
    from . import pulp_adjustments, wpc_adjustments, wpc_text
    if rel.rsplit("/", 1)[-1] != "pin":
        return wpc_adjustments if wpc_text.is_wpc_rom(data) else None
    if b"adj_cgc_table\0" in data:
        return _Cactus
    return pulp_adjustments


class _Cactus:
    @staticmethod
    def read(data):
        return AR.rows(AR.Program(data), CC_TABLES)

    @staticmethod
    def bake(data, values, log=None):
        return AR.bake(data, CC_TABLES, values, log)


# ---------------------------------------------------------------------------
# where the programs are
# ---------------------------------------------------------------------------
def _from_project(folder):
    """``{rel: bytes}`` of the programs with settings in a project folder."""
    from . import wpc_text
    # Cactus Canyon's card holds the old WPC ROM too, but its pin runs the rules
    rels = (["pin"] if os.path.isfile(os.path.join(folder, "pin"))
            else wpc_text.find_roms(folder))
    out = {}
    for rel in rels:
        with open(os.path.join(folder, *rel.split("/")), "rb") as f:
            out[rel] = f.read()
    return out


def _from_card(path):
    """``(title, {rel: bytes})`` of a card image, read in place."""
    from ..stern.ext4 import Ext4Reader
    from . import formats as F
    from . import mapped_edit as ME
    from .games import GAME_DB, asset_subtrees
    key = F.detect_game(path)
    layout = F.find_card_layout(path, key)
    if layout["kind"] == "unknown":
        raise CgcSettingsError("The partitions of this card image couldn't "
                               "be read.")
    with open(path, "rb") as f:
        part = layout["part"]
        r = Ext4Reader(f, part["start_bytes"], part["size_bytes"])
        if layout["kind"] == "installer":
            node = r.read_inode(F._ext4_lookup(r, layout["emmc_path"]))
            emmc = ME.MappedFile(f, r.mapped_ranges(node), node["size"])
            game = F.game_partition_of(emmc.read_at(0, 512))
            r = Ext4Reader(emmc, game["start_bytes"], game["size_bytes"])
        for info in ([GAME_DB[key]] if key in GAME_DB else GAME_DB.values()):
            for sub in asset_subtrees(info):
                got = _programs(r, sub, info.get("data_dir") or "")
                if got:
                    return info["display"], got
    raise CgcSettingsError("No game program with settings was found on this "
                           "card.")


def _programs(r, sub, data_dir):
    from . import formats as F
    from . import wpc_text

    def get(rel):
        ino = F._ext4_lookup(r, "%s/%s" % (sub, rel))
        return None if ino is None else r.read_file_bytes(r.read_inode(ino))

    raw = get("pin")
    if raw:
        return {"pin": raw}
    out = {}
    rom_dir = F._ext4_lookup(r, "%s/%s/rom" % (sub, data_dir))
    if rom_dir is None:
        return out
    host = get("emumm")
    names = wpc_text.program_names(host) if host else None
    for name, ino, _t in sorted(r._iter_dir(r.read_inode(rom_dir))):
        if name in (".", "..") or names is not None and name not in names:
            continue
        node = r.read_inode(ino)
        if not 0x20000 <= node["size"] <= 0x100000:
            continue
        raw = r.read_file_bytes(node)
        if wpc_text.is_wpc_rom(raw):
            out["%s/rom/%s" % (data_dir, name)] = raw
    return out


# ---------------------------------------------------------------------------
# read and bake
# ---------------------------------------------------------------------------
def read(path):
    """:class:`~core.default_settings.Defaults` of a card image, or of the
    project folder extracted from one."""
    if os.path.isdir(path):
        return _defaults("", _from_project(path))
    st = os.stat(path)
    key = (os.path.abspath(path), st.st_size, st.st_mtime_ns)
    if key not in _cache:
        got = _defaults(*_from_card(path))
        _cache.clear()
        _cache[key] = got
    d = _cache[key]
    return DS.Defaults([dict(r) for r in d.rows], d.slots, d.where, d.title)


def _defaults(title, programs):
    for rel, data in programs.items():
        mod = _kind(rel, data)
        rows = mod.read(data) if mod else []
        if rows:
            return DS.Defaults(
                [{k: v for k, v in r.items() if not k.startswith("_")}
                 for r in rows], [], where=WHERE, title=title)
    raise CgcSettingsError("This game's settings couldn't be read.")


def bake(source, values, names, log=None):
    """``(n, {rel: bytes})``: the programs of the project folder *source* with
    *values* as their factory defaults.  The remakes have no editable
    high-score names, so *names* is not used."""
    n, files = 0, {}
    for rel, data in _from_project(source).items():
        mod = _kind(rel, data)
        if mod is None:
            continue
        got, new = mod.bake(data, values, log)
        if got and new != data:
            files[rel] = new
        n = max(n, got)
    return n, files

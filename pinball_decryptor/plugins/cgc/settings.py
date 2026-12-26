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
from ...core.rawdevice import is_device_path

WHERE = ("These are the defaults in the game program. A fresh machine, or one "
         "after a factory reset, starts with them. A machine that has saved "
         "its own settings keeps them until then.")

CC_TABLES = [("adj_table_ap", "Standard"), ("adj_table_cc", "Game"),
             ("adj_cgc_table", "Remake")]

# Cactus Canyon 1.1.7 (Lyman Sheats' version) is the same program built without
# names, so the ones the tables need are listed here for that build:
# (file size, {table: (address, length)}, {function: name}).
CC117 = (2619216, {
    "adj_table_ap": (0x255D20, 90 * 552),
    "adj_table_cc": (0x274758, 89 * 552),
    "adj_cgc_table": (0x111910, 54 * 552),
    AR.OVERRIDES: (0x28DED8, 96),
    AR.WORDS: (0x285F00, 16),
    AR.COMMON: (0x265344, 16),
    AR.COMMON2: (0x265334, 16),
    "items_2021_rules": (0x180798, 26 * 116),
    "items_2024_update_hstd": (0x179AE8, 20 * 116),
    "items_2024_update_rules": (0x17D228, 17 * 116),
    "items_adj_a1": (0x1DBC70, 30 * 116),
    "items_adj_a2": (0x1D868C, 18 * 116),
    "items_adj_a3": (0x1D4B38, 30 * 116),
    "items_adj_a4": (0x1D1724, 14 * 116),
    "items_adj_audio": (0x16B058, 5 * 116),
    "items_coils": (0x18411C, 9 * 116),
    "items_development_menu": (0x1AE608, 22 * 116),
    "items_display_color": (0x18A0A8, 5 * 116),
    "items_lighting_le": (0x164AE8, 16 * 116),
}, {
    0x12160: "adj_colorize", 0x12164: "adj_int", 0x131A4: "adj_mindefmax",
    0x132D4: "adj_offdefmax", 0x13510: "adj_dotcolor", 0x1396C: "adj_gicolor",
    0x144FC: "adj_ccc_bart_bros_eb", 0x169AC: "adj_ccc_1st_beer_mug_eb",
    0x169F4: "adj_ccc_2nd_beer_mug_eb",
    0x16A3C: "adj_ccc_beer_mug_champion",
    0x220E8: "adj_ccc_high_noon_fastest_time_champion",
    0x3B14C: "adj_ccc_bad_guy_champion",
    0x43888: "adj_ccc_tumbleweed_champion",
    0x44894: "adj_ccc_topper_r_fastest_time_champion",
    0x4D640: "adj_ccc_topper_game_sz_fastest_time_champion",
    0x6A9A0: "item_volume", 0x7DF7C: "adj_decimal", 0x8E5EC: "item_adj",
    0x8E68C: "item_adj_lighting", 0xBB9D4: "adj_extra_ball_counter",
    0xBBA1C: "adj_balls", 0xBD6B0: "adj_null_rts",
    0xBD6B8: "adj_minutes_or_off", 0xBD754: "adj_name_it",
    0xBD7D8: "adj_replay_percent", 0xBD890: "adj_replay_levels",
    0xBD938: "adj_replay_award", 0xBDEA8: "adj_replay_start",
    0xBE008: "adj_replay_level", 0xBE15C: "adj_replay_auto_or_off",
    0xBE308: "adj_decimal_or_off", 0xBE370: "adj_off_or_percent",
    0xBE3F8: "adj_date_mode", 0xBE490: "adj_score", 0xBE6F0: "adj_pricing",
    0xBE720: "adj_prot_price_units", 0xBE728: "adj_door_specifier",
    0xBE7AC: "adj_prot_printf", 0xBE8B4: "adj_prot_door_specifier",
    0xBE968: "adj_prot_door_copy_value", 0xBE96C: "adj_knocker_meter",
    0xBEB48: "adj_prot_door_name_it", 0xBEBCC: "adj_prot_pricing_fraction",
    0xBEC34: "adj_prot_pricing_editor", 0xBECA8: "adj_lines_or_off",
    0xBED14: "adj_printer_type", 0xBED98: "adj_nsm_stub_name_it",
    0xBFBF0: "adj_decimal_or_off_quickdraw_eb",
    0xE4908: "adj_timed_plunger_or_off", 0xE4950: "adj_ball_saves_or_off",
})
CC117_MARK = (0x255D20 + 552 + 28, "BALLS PER GAME")

_cache = {}


class CgcSettingsError(AR.AdjError):
    """No readable settings; the message is for the log and the tab."""


def _kind(rel, data):
    """The module that reads the program *data*, or None."""
    from . import pulp_adjustments, wpc_adjustments, wpc_text
    if rel.rsplit("/", 1)[-1] != "pin":
        return wpc_adjustments if wpc_text.is_wpc_rom(data) else None
    if b"adj_cgc_table\0" in data or _is_cc117(data):
        return _Cactus
    return pulp_adjustments


def _is_cc117(data):
    if len(data) != CC117[0]:
        return False
    try:
        return AR.Program(data).text(CC117_MARK[0]) == CC117_MARK[1]
    except AR.AdjError:
        return False


class _Cactus:
    @staticmethod
    def _names(data):
        return CC117[1:] if _is_cc117(data) else None

    @classmethod
    def read(cls, data):
        return AR.rows(AR.Program(data, cls._names(data)), CC_TABLES)

    @classmethod
    def bake(cls, data, values, log=None):
        return AR.bake(data, CC_TABLES, values, log, cls._names(data))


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


class _Inner:
    """The image inside an installer card, as a file.  Cactus Canyon 1.1.7's
    has holes where it is empty; those read as zeros."""

    def __init__(self, reader, inode):
        self.reader, self.inode, self.at = reader, inode, 0

    def seek(self, off):
        self.at = off

    def read(self, n):
        from .diagnose import _read_span
        out = _read_span(self.reader, self.inode, self.at, n)
        self.at += len(out)
        return out


def _from_card(path):
    """``(title, {rel: bytes})`` of a card image, read in place."""
    from ..stern.ext4 import Ext4Reader
    from . import formats as F
    from .games import GAME_DB, asset_subtrees
    key = F.detect_game(path)
    layout = F.find_card_layout(path, key)
    if layout["kind"] == "unknown":
        raise CgcSettingsError("The partitions of this card image couldn't "
                               "be read.")
    with F.open_card(path) as f:
        part = layout["part"]
        r = Ext4Reader(f, part["start_bytes"], part["size_bytes"])
        if layout["kind"] == "installer":
            node = r.read_inode(F._ext4_lookup(r, layout["emmc_path"]))
            emmc = _Inner(r, node)
            game = F.game_partition_of(emmc.read(512))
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


def bake(source, values, names, log=None, card=None):
    """``(n, {rel: bytes})``: the programs of the project folder *source* with
    *values* as their factory defaults.  The remakes have no editable
    high-score names, so *names* is not used.  A project with no game program
    in it (Monster Bash ones extracted before PAD-2424) takes the one on the
    original *card*."""
    n, files = 0, {}
    programs = _from_project(source)
    if not programs and card and (os.path.isfile(card) or is_device_path(card)):
        programs = _from_card(card)[1]
    for rel, data in programs.items():
        mod = _kind(rel, data)
        if mod is None:
            continue
        got, new = mod.bake(data, values, log)
        if got and new != data:
            files[rel] = new
        n = max(n, got)
    return n, files

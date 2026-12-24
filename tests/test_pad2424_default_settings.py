"""PAD-2424: Default Settings on Chicago Gaming's remakes, Stern SAM and
Pedretti's two kits.  Every program here is made up: the same tables as the
games', none of their bytes."""
import os
import struct
import types
import zipfile

import pytest

from pinball_decryptor.core import adj_records as AR
from pinball_decryptor.core import default_settings as DS
from pinball_decryptor.plugins.cgc import (pulp_adjustments, wpc_adjustments,
                                           wpc_text)
from pinball_decryptor.plugins.cgc import settings as cgc_settings
from pinball_decryptor.plugins.pedretti import fh2_settings
from pinball_decryptor.plugins.pedretti import settings as ped_settings
from pinball_decryptor.plugins.stern import sam_adjustments
from tests import synthetic
from tests._runner import run_pipeline_sync

NOP = dict(log_cb=lambda *a, **k: None, phase_cb=lambda *a, **k: None,
           progress_cb=lambda *a, **k: None, done_cb=lambda *a, **k: None)


def by_name(rows):
    return {r["name"]: r for r in rows}


class Elf:
    """A one-segment little-endian program, addresses = file offsets."""

    def __init__(self, wide=False):
        self.wide, self.word = wide, 8 if wide else 4
        self.b = bytearray(0x80)
        self.syms, self.relocs = [], []

    def add(self, data, align=8):
        self.b += bytes(-len(self.b) % align)
        at = len(self.b)
        self.b += data
        return at

    def text(self, s):
        return self.add(s.encode() + b"\0", 1)

    def pointers(self, targets, align=8):
        at = self.add(bytes(self.word * len(targets)), align)
        for i, t in enumerate(targets):
            self.point(at + i * self.word, t)
        return at

    def point(self, at, target):
        self.relocs.append((at, target))
        if not self.wide:
            struct.pack_into("<I", self.b, at, target)

    def symbol(self, name, at, size=0, function=False):
        self.syms.append((name, at, size, 2 if function else 1))

    def build(self, table=2):
        size = len(self.b)
        out = bytearray(self.b)
        out += bytes(-len(out) % 0x1000)
        names, recs = b"\0", b""
        for name, at, n, typ in self.syms:
            recs += struct.pack("<IBBHQQ", len(names), typ, 0, 1, at, n) \
                if self.wide else struct.pack("<IIIBBH", len(names), at, n,
                                              typ, 0, 1)
            names += name.encode() + b"\0"
        rel = b"".join(struct.pack("<QQq", a, AR.RELATIVE, t) if self.wide
                       else struct.pack("<2I", a, 23)
                       for a, t in self.relocs)
        secs = [(0, 0, 0, 0)]
        for typ, blob, link in ((table, recs, 2), (3, names, 0),
                                (4 if self.wide else 9, rel, 1)):
            secs.append((typ, len(out), len(blob), link))
            out += blob
        shoff = len(out)
        for typ, off, n, link in secs:
            out += struct.pack("<2I4Q2I2Q", 0, typ, 0, 0, off, n, link, 0, 1,
                               0) if self.wide else struct.pack(
                "<10I", 0, typ, 0, 0, off, n, link, 0, 1, 0)
        out[:16] = b"\x7fELF" + bytes([2 if self.wide else 1, 1, 1]) + bytes(9)
        if self.wide:
            struct.pack_into("<2Q", out, 0x20, 0x40, shoff)
            struct.pack_into("<4H", out, 0x36, 56, 1, 64, len(secs))
            struct.pack_into("<2I4Q", out, 0x40, 1, 5, 0, 0, 0, size)
        else:
            struct.pack_into("<2I", out, 0x1C, 0x40, shoff)
            struct.pack_into("<4H", out, 0x2A, 32, 1, 40, len(secs))
            struct.pack_into("<7I", out, 0x40, 1, 0, 0, 0, size, size, 5)
        return bytes(out)


# ---------------------------------------------------------------------------
# Cactus Canyon / Tales of the Arabian Nights records
# ---------------------------------------------------------------------------
TABLES = [("adj_std", "Standard"), ("adj_game", "Game")]


def records_program(wide):
    e = Elf(wide)
    e.add(b"\0" * 16)
    words = [e.text(s) for s in ("NULL", "OFF", "ON", "EASY", "HARD",
                                 "HARDEST")]
    head = e.add(struct.pack("<H", len(words)) + bytes(6 + e.word))
    e.point(head + 8, e.pointers(words))
    e.symbol(AR.COMMON, e.pointers([head]), e.word)
    fns = {}
    for fn in ("adj_number", "adj_score", "adj_words", "adj_level_or_off",
               "adj_prot_printf"):
        fns[fn] = e.add(bytes(8))
        e.symbol(fn, fns[fn], 8, function=True)

    def caps(*ids):
        return e.add(struct.pack("<%dH" % len(ids), *ids))

    on_off, level = caps(0x8001, 0x8002), caps(0x8003, 0x8004, 0x8005)

    def table(symbol, recs):
        size, c, f, n = (568, 24, 32, 40) if wide else (552, 20, 24, 28)
        at = e.add(bytes(size * len(recs)))
        for i, (rid, vals, cap, fn, name) in enumerate(recs):
            r = at + i * size
            struct.pack_into("<5i", e.b, r, rid, *vals)
            if cap:
                e.point(r + c, cap)
            e.point(r + f, fns[fn])
            e.b[r + n:r + n + len(name)] = name.encode()
        e.symbol(symbol, at, size * len(recs))
        return at

    table("adj_std", [
        (0, (3, 1, 10, 1), 0, "adj_number", "BALLS PER GAME"),
        (1, (0, 0, 1, 1), on_off, "adj_words", "FREE PLAY"),
        (2, (0x5, 0x1, 0x50, 1), 0, "adj_score", "REPLAY START"),
        (3, (5, 0, 9, 1), 0, "adj_prot_printf", "HIDDEN ROW")])
    table("adj_game", [
        (0x80, (1, 0, 2, 1), level, "adj_words", "MINE DIFFICULTY"),
        (0x81, (4, 0, 9, 1), 0, "adj_level_or_off", "LAMP TIMER")])
    instead = table("their_records", [
        (2, (0x15, 0x5, 0x95, 5), 0, "adj_score", "REPLAY START")])
    pairs = e.add(bytes(4 * e.word))
    struct.pack_into("<H", e.b, pairs, 2)
    e.point(pairs + e.word, instead)
    struct.pack_into("<H", e.b, pairs + 2 * e.word, 0xFFFF)
    e.symbol(AR.OVERRIDES, pairs, 4 * e.word)
    return e.build()


@pytest.mark.parametrize("wide", [False, True])
def test_records_read_and_bake(wide):
    data = records_program(wide)
    rows = by_name(AR.rows(AR.Program(data), TABLES))
    assert set(rows) == {"balls_per_game", "free_play",
                         "replay_start_millions", "mine_difficulty",
                         "lamp_timer"}
    assert rows["free_play"]["kind"] == "toggle"
    assert rows["mine_difficulty"]["labels"] == ["Easy", "Hard", "Hardest"] \
        or rows["mine_difficulty"]["labels"] == ["EASY", "HARD", "HARDEST"]
    # the replacing record counts, and its digits are read as a number
    score = rows["replay_start_millions"]
    assert (score["default"], score["min"], score["max"]) == (15, 5, 95)
    assert "0 turns it off" in rows["lamp_timer"]["help"]

    want = {"balls_per_game": 99, "free_play": 1, "mine_difficulty": 2,
            "replay_start_millions": 40, "not_in_this_game": 1}
    said = []
    n, new = AR.bake(data, TABLES, want, lambda t, *_a: said.append(t))
    assert n == 4 and len(new) == len(data)
    now = by_name(AR.rows(AR.Program(new), TABLES))
    assert now["balls_per_game"]["default"] == 10       # pulled into range
    assert now["replay_start_millions"]["default"] == 40
    assert now["mine_difficulty"]["default"] == 2
    assert now["lamp_timer"]["default"] == 4
    assert any("no such setting" in t for t in said)


def test_totan_leaves_out_the_row_the_game_locks(monkeypatch):
    """The running game holds ALLOW CHASE BALL at 0 whatever its record says
    (0.992, booted with blank memory), so the tab doesn't offer it."""
    assert "ALLOW CHASE BALL" in ped_settings.TOTAN_LOCKED
    data = records_program(True)
    monkeypatch.setattr(ped_settings, "TOTAN_TABLES", TABLES)
    monkeypatch.setattr(ped_settings, "TOTAN_LOCKED", {"LAMP TIMER"})
    assert "lamp_timer" not in by_name(AR.rows(
        AR.Program(data), TABLES, ped_settings.TOTAN_LOCKED))
    n, new = ped_settings.bake_program(
        ped_settings.TOTAN_PROGRAM, data,
        {"settings": {"lamp_timer": 2, "free_play": 1}})
    assert n == 1
    now = by_name(AR.rows(AR.Program(new), TABLES))
    assert now["lamp_timer"]["default"] == 4 and now["free_play"]["default"]


def test_records_refuse_a_program_without_the_tables():
    with pytest.raises(AR.AdjError):
        AR.rows(AR.Program(Elf().build()), TABLES)
    with pytest.raises(AR.AdjError):
        AR.Program(b"not a program")


# ---------------------------------------------------------------------------
# a WPC ROM
# ---------------------------------------------------------------------------
def wpc_rom():
    rom = bytearray(0x20000)

    def u16s(*v):
        return struct.pack(">%dH" % len(v), *v)

    def texts(at, words):
        """A count, a 2, the pointers and the texts, at file offset *at*."""
        first = at + 3
        out, where = b"", first + 2 * len(words)
        ptrs = []
        for w in words:
            ptrs.append(0x4000 + (where + len(out)) % 0x4000)
            out += w.encode() + b"\0"
        blob = u16s(len(words)) + b"\x02" + u16s(*ptrs) + out
        rom[at:at + len(blob)] = blob

    def table(at, recs):
        blob = bytes([len(recs) + 1, 12]) + bytes(7) + b"\x01\0\x90\0\xff"
        blob += b"".join(recs)
        rom[at:at + len(blob)] = blob

    def rec(d, lo, hi, step=1, page=0, fn=0x9000):
        return struct.pack(">4HBHB", d, lo, hi, step, page, fn, 0xFF)

    std = ["BALLS PER GAME", "FREE PLAY", "REPLAY START", "BACKUP CHAMPION",
           "MATCH FEATURE", "LEFT UNITS"] + ["ROW %d" % i for i in range(7, 13)]
    game = ["TROLLS", "CASTLE MODE", "BASE TIMER", "UNUSED"]
    texts(0x100, ["NULL"] + std)
    texts(0x800, ["NULL"] + game)
    texts(0x1000, ["", "1 CREDIT", "1/2 CRED.", "CRED./COIN"])
    texts(0x10001, ["NULL", "NO", "YES", "EASY", "HARD", "WILD"])
    rom[0x1200:0x1204] = u16s(0x8001, 0x8002)
    rom[0x1210:0x1216] = u16s(0x8003, 0x8004, 0x8005)
    yes_no = rec(0, 0, 1, 0x5200, 0x38)
    table(0x2000, [rec(3, 1, 5), yes_no, rec(1, 1, 2, fn=0x9100),
                   rec(1, 1, 2, fn=0x9100), rec(7, 0, 10), rec(1, 0, 9)]
          + [rec(1, 0, 9)] * 6)
    table(0x2400, [rec(8, 0, 32), rec(1, 0, 2, 0x5210, 0x38), rec(20, 5, 60, 5),
                   rec(0, 0, 0)])
    at, swaps = 0x3000, list(range(2, 13))
    recs = at + 3 * len(swaps)
    for i, k in enumerate(swaps):
        rom[at + 3 * i:at + 3 * i + 3] = struct.pack(
            ">BH", 0x80 + k, 0x4000 + recs + 12 * i)
        r = yes_no if k == 2 else rec(0x10, 0x5, 0x90, 5, fn=0x9100) \
            if k == 3 else rec(0x25, 0x1, 0x95, 1, fn=0x9100) if k == 4 \
            else rec(7, 0, 10)
        rom[recs + 12 * i:recs + 12 * i + 12] = r
    assert wpc_text.balance(rom)
    return bytes(rom)


def test_wpc_rom_read_and_bake():
    rom = wpc_rom()
    rows = by_name(wpc_adjustments.read(rom))
    assert "left_units" not in rows and "unused" not in rows
    assert rows["free_play"]["kind"] == "toggle"
    assert rows["castle_mode"]["labels"] == ["EASY", "HARD", "WILD"]
    replay = next(r for n, r in rows.items() if n.startswith("replay_start"))
    assert (replay["default"], replay["min"], replay["max"]) == (10, 5, 90)

    n, new = wpc_adjustments.bake(rom, {"balls_per_game": 5, "castle_mode": 2,
                                        replay["name"]: 35, "base_timer": 60})
    assert n == 4 and len(new) == len(rom)
    assert wpc_text.is_wpc_rom(new), "the checksum must hold or it won't boot"
    now = by_name(wpc_adjustments.read(new))
    assert now["balls_per_game"]["default"] == 5
    assert now[replay["name"]]["default"] == 35
    assert now["castle_mode"]["default"] == 2
    assert now["trolls"]["default"] == 8


# ---------------------------------------------------------------------------
# Pulp Fiction
# ---------------------------------------------------------------------------
def pulp_program():
    e = Elf()
    e.add(bytes(64))
    cells = ["       ", "WELCOME", "BALLS", "PER GAM", "SAVER", "TIME", "OFF",
             "ON", "MUSIC", "UNITS 1", "ROW"]
    e.add(b"".join(c.encode().ljust(8, b"\0") for c in cells))
    caps = e.add(struct.pack("<2I", 6, 7))
    recs = [(3, 1, 5, 1, 0, 2, 3, 0), (10, 0, 30, 1, 2, 4, 5, 0),
            (1, 0, 1, 1, 1, 8, 0, caps), (1, 0, 9, 1, 0, 9, 0, 0)]
    recs += [(1, 0, 9, 1, 0, 10, 0, 0)] * 20
    e.add(b"".join(struct.pack("<10H2I", d, i, lo, hi, step, 1, kind, 0, w1,
                               w2, cap, 0)
                   for i, (d, lo, hi, step, kind, w1, w2, cap)
                   in enumerate(recs)))
    return e.build()


def test_pulp_fiction_read_and_bake():
    data = pulp_program()
    rows = by_name(pulp_adjustments.read(data))
    assert rows["balls_per_gam"]["default"] == 3
    assert rows["saver_time_seconds"]["max"] == 30
    assert rows["music"]["kind"] == "toggle"
    assert not any(n.startswith("units") for n in rows)
    n, new = pulp_adjustments.bake(data, {"saver_time_seconds": 25,
                                          "music": 0})
    now = by_name(pulp_adjustments.read(new))
    assert n == 2 and now["saver_time_seconds"]["default"] == 25
    assert now["music"]["default"] == 0
    assert now["balls_per_gam"]["default"] == 3


def test_cgc_project_folder(tmp_path, monkeypatch):
    rom = wpc_rom()
    monkeypatch.setattr(cgc_settings, "_from_project",
                        lambda path: {"mm/rom/a.rom": rom})
    d = cgc_settings.read(str(tmp_path))
    assert len(d.rows) > 5 and not any(k.startswith("_") for r in d.rows
                                       for k in r)
    n, files = cgc_settings.bake(str(tmp_path), {"balls_per_game": 4}, {})
    assert n == 1 and list(files) == ["mm/rom/a.rom"]
    n, files = cgc_settings.bake(str(tmp_path), {"balls_per_game": 3}, {})
    assert not files        # the game's own value changes nothing


def test_cgc_project_without_its_rom_uses_the_cards(tmp_path, monkeypatch):
    """Monster Bash projects extracted on Windows had an empty rom folder."""
    card = tmp_path / "card.img"
    card.write_bytes(b"x")
    project = tmp_path / "project"
    (project / "mbdata" / "rom").mkdir(parents=True)
    monkeypatch.setattr(cgc_settings, "_from_card", lambda path: (
        "Monster Bash Remake", {"mbdata/rom/mb_106b.bin": wpc_rom()}))
    want = {"balls_per_game": 4}
    assert cgc_settings.bake(str(project), want, {}) == (0, {})
    n, files = cgc_settings.bake(str(project), want, {}, card=str(card))
    assert n == 1 and list(files) == ["mbdata/rom/mb_106b.bin"]

    from pinball_decryptor.plugins.cgc.pipeline import WritePipeline
    logs = []
    w = WritePipeline(str(card), str(project), str(tmp_path / "out.img"),
                      lambda t, level="info": logs.append(t),
                      lambda *a: None, lambda *a: None, lambda *a: None)
    w.default_settings = {"settings": want, "high_scores": {}}
    out = w._bake_defaults()
    with open(out["mbdata/rom/mb_106b.bin"], "rb") as f:
        assert f.read() == files["mbdata/rom/mb_106b.bin"]
    assert any("1 put into the game program" in t for t in logs)


def test_cgc_extract_reads_folders_only_their_owner_may():
    """rdump keeps the card's 0700 on Monster Bash's rom folder; the stage is
    opened up before Windows copies it out."""
    import inspect
    from pinball_decryptor.plugins.cgc import pipeline
    src = inspect.getsource(pipeline.ExtractPipeline)
    assert src.index("'rdump {game_root}") < src.index(
        "chmod -R u+rwX,a+rX {rdump_stage_exec}") < src.index(
        "_copy_tree_into(")


def test_cgc_copy_out_stops_at_a_folder_it_cannot_read(tmp_path, monkeypatch):
    from pinball_decryptor.plugins.cgc import pipeline
    src = tmp_path / "stage"
    (src / "rom").mkdir(parents=True)
    (src / "a.txt").write_text("a")
    real = os.scandir

    def scandir(path="."):
        if os.path.basename(str(path)) == "rom":
            raise PermissionError(13, "Permission denied", str(path))
        return real(path)

    monkeypatch.setattr(os, "scandir", scandir)
    with pytest.raises(PermissionError):
        pipeline._copy_tree_into(str(src), str(tmp_path / "out"))


# ---------------------------------------------------------------------------
# Stern SAM
# ---------------------------------------------------------------------------
def sam_image(more=(), own=None):
    from pinball_decryptor.plugins.pinmame_classic import sam_sound
    b = bytearray(0x4000)
    at = [0x100]

    def put(blob):
        at[0] += -at[0] % 4
        here = at[0]
        b[here:here + len(blob)] = blob
        at[0] += len(blob)
        return here

    base = sam_adjustments.BASE
    rows = [("INVALID", 0, 0, 0, 0), ("BALLS PER GAME", 3, 2, 5, 0),
            ("FREE PLAY", 0, 0, 1, 9)]
    rows += [("ROW %d" % i, i, 0, 50, 0) for i in range(20)]
    rows += [(n, 100, 0, 1000, 0) for n in more]
    lists = [put(struct.pack("<I", put(n.encode() + b"\0") + base))
             for n, *_v in rows]
    put(b"".join(struct.pack("<IiiiiiII", 0x02100000 + 4 * i, d, lo, hi, 1, 1,
                             lists[i] + base, typ)
                 for i, (_n, d, lo, hi, typ) in enumerate(rows)))
    if own:
        ids = [n for n, *_v in rows]
        put(b"".join(struct.pack("<Ii", ids.index(n), v)
                     for n, v in own) + bytes(8))
    assert at[0] < 0x2000
    table, end = 0x2000, 0x3FFB
    struct.pack_into("<6I", b, table, 0, table - 1, 0, table + 0x100, end, 0)
    for k, (s, e) in enumerate(((0, table - 1), (table + 0x100, end))):
        assert sam_sound.section_table(bytes(b))[k][1:3] == (s, e)
        struct.pack_into("<I", b, table + 12 * k + 8,
                         -sum(b[s:e + 1]) & 0xFFFFFFFF)
    struct.pack_into("<I", b, len(b) - 4, ~sum(b[:-4]) & 0xFFFFFFFF)
    return bytes(b)


def test_sam_read_and_bake_keeps_the_checksums():
    pytest.importorskip("numpy")
    from pinball_decryptor.plugins.pinmame_classic import sam_sound
    data = sam_image()
    assert sam_sound.has_trailer(data)
    rows = by_name(sam_adjustments.SamAdjustments(data).rows())
    assert "SAM_INVALID" not in rows and len(rows) == 22
    assert rows["SAM_FREE_PLAY"]["labels"] == ["No", "Yes"]
    n, new = sam_adjustments.SamAdjustments(data).patched(
        {"SAM_BALLS_PER_GAME": 5, "SAM_ROW_7": 999, "ADJ_OTHER_ERA": 1})
    assert n == 2 and sam_sound.has_trailer(new)
    _at, s, e, c = sam_sound.section_table(new)[0]
    assert (sum(new[s:e + 1]) + c) & 0xFFFFFFFF == 0
    now = by_name(sam_adjustments.SamAdjustments(new).rows())
    assert now["SAM_BALLS_PER_GAME"]["default"] == 5
    assert now["SAM_ROW_7"]["default"] == 50            # pulled into range
    assert now["SAM_FREE_PLAY"]["default"] == 0


def test_sam_scores_come_from_the_games_own_list():
    """Four titles put their own scores over the table's on a blank memory."""
    pytest.importorskip("numpy")
    from pinball_decryptor.plugins.pinmame_classic import sam_sound
    names = sam_adjustments._SCORES
    data = sam_image(names, [(n, 200 + i) for i, n in enumerate(names)])
    rows = by_name(sam_adjustments.SamAdjustments(data).rows())
    assert rows["SAM_AUTO_REPLAY_START"]["default"] == 200
    assert rows["SAM_HIGH_SCORE_4"]["default"] == 210
    _n, new = sam_adjustments.SamAdjustments(data).patched(
        {"SAM_HIGH_SCORE_4": 777})
    assert sam_sound.has_trailer(new)
    a = sam_adjustments.SamAdjustments(new)
    assert by_name(a.rows())["SAM_HIGH_SCORE_4"]["default"] == 777
    # written in the list, not in the table the game writes over
    rec = next(r for r in a.records if r["label"] == "HIGH SCORE #4")
    assert struct.unpack_from("<i", new, rec["offset"] + 4)[0] == 100
    # a game with no list of its own keeps the table's
    rows = by_name(sam_adjustments.SamAdjustments(sam_image(names)).rows())
    assert rows["SAM_HIGH_SCORE_4"]["default"] == 100


def test_sam_leaves_out_rows_the_machine_sets_itself():
    def names(*more):
        a = sam_adjustments.SamAdjustments(sam_image(more))
        return {r["label"].upper() for r in a.rows()} & {
            m.upper() for m in more}
    assert not names("PLAYER LANGUAGE SELECT", "GAME PRICING")
    assert names("FLIPPER BALL LAUNCH") == {"FLIPPER BALL LAUNCH"}
    assert "FLIPPER BALL LAUNCH" not in names(
        "FLIPPER BALL LAUNCH", "PUNCH IT BUTTON BALL LAUNCH")


# ---------------------------------------------------------------------------
# Funhouse 2.0
# ---------------------------------------------------------------------------
FH2 = [(0, "ANDREA", "HIGH SCORE NAME"), (1, "30000000", "HIGH SCORE 1"),
       (33, "3", "BALL PER PLAY"), (35, "0", "SPECIAL AWARD"),
       (37, "1", ""), (42, "1", "ENABLE EXTRA BALL")]
FH2_RANGES = [(3, 5, 1, 33, 0), (0, 3, 1, 35, 6), (0, 4, 1, 37, 0),
              (0, 1, 1, 42, 2)]


def fh2_program(member, spare=True):
    """``eeprom_init()`` registering :data:`FH2`; *member*: connect is a class
    member (1.0) with its name in the program, else nameless (1.0.10)."""
    e = Elf()
    folder = e.text("/tmp/pinsound/eeprom/")

    def string(text):
        at = e.add(bytes(24), 4)
        e.point(at, at + 8)
        struct.pack_into("<I", e.b, at + 4, len(text))
        e.b[at + 8:at + 8 + len(text)] = text.encode()
        return at

    strings = [(string(v), string(n)) for _i, v, n in FH2]
    shift = 1 if member else 0

    def load(reg, target, here, pool):
        """ldr reg, [pc, #pool] / add reg, pc, reg"""
        return struct.pack("<2I", 0xE59F0000 | reg << 12 | pool - here - 8,
                           0xE08F0000 | reg << 12 | reg), \
            target - (here + 12) & 0xFFFFFFFF

    def bl(here, to):
        return struct.pack("<I", 0xEB000000 | (to - here - 8 >> 2) & 0xFFFFFF)

    # connect: keeps r4 and the link register, names the folder, returns
    c = e.add(bytes(20), 4)
    code, word = load(3, folder, c + 4, c + 16)
    e.b[c:c + 20] = struct.pack("<I", 0xE92D4010) + code + struct.pack(
        "<2I", 0xE8BD8010, word)
    if member:
        e.symbol("_ZN6eeprom7connectEi", c, 20, function=True)
    ranges = e.add(struct.pack("<I", 0xE12FFF1E), 4)
    e.symbol(fh2_settings.RANGES, ranges, 4, function=True)

    size = 4 + 24 * len(FH2) + 4
    start = e.add(bytes(size + 8 * len(FH2)), 4)
    code, pool = struct.pack("<I", 0xE92D4010), b""
    for (i, _v, _n), (value, name) in zip(FH2, strings):
        code += struct.pack("<I", 0xE3A00000 | shift << 12 | i)
        for reg, target in ((1 + shift, value), (2 + shift, name)):
            ins, word = load(reg, target, start + len(code),
                             start + size + len(pool))
            code += ins
            pool += struct.pack("<I", word)
        code += bl(start + len(code), c)
    code += struct.pack("<I", 0xE8BD8010) + pool
    e.b[start:start + len(code)] = code
    e.symbol(fh2_settings.INIT, start, size, function=True)

    for lo, hi, step, index, kind in FH2_RANGES:
        here = e.add(struct.pack("<6I", 0xE3A0C000 | kind, 0xE58DC000,
                                 0xE3A00000 | lo, 0xE3A01000 | hi,
                                 0xE3A02000 | step, 0xE3A03000 | index), 4)
        e.add(bl(here + 24, ranges), 4)
    if not spare:
        e.add(bytes(-len(e.b) % 0x1000 - 8), 1)
    return e.build(table=11)


@pytest.mark.parametrize("member", [True, False])
def test_funhouse_read_and_bake(member):
    pytest.importorskip("unicorn")
    data = fh2_program(member)
    rows, slots = fh2_settings.read(data)
    rows = by_name(rows)
    assert set(rows) == {"ball_per_play", "special_award",
                         "enable_extra_ball", "high_score_1"}
    assert rows["special_award"]["labels"][2] == "Extra ball"
    assert rows["enable_extra_ball"]["kind"] == "toggle"
    assert rows["high_score_1"]["default"] == 30000000
    assert [s["initials"] for s in slots] == ["ANDREA"]

    n, new = fh2_settings.bake(
        data, {"ball_per_play": 5, "high_score_1": 1234560},
        {"high_score_1": {"initials": "ada"}})
    assert n == 3 and len(new) == len(data)
    # read again through the hook: what the running game is handed
    s = fh2_settings.Fh2Settings(new)
    assert {i: v for i, (v, _n) in s.settings.items()} == {
        0: "ADA", 1: "1234560", 33: "5", 35: "0", 37: "1", 42: "1"}
    # a program changed once can be changed again, and put back
    n, again = fh2_settings.bake(new, {"ball_per_play": 3, "special_award": 1})
    s = fh2_settings.Fh2Settings(again)
    assert n == 2 and s.settings[33][0] == "3" and s.settings[35][0] == "1"
    assert s.settings[0][0] == "ADA"
    # nothing asked for, nothing touched
    assert fh2_settings.bake(data, {"ball_per_play": 3}) == (0, data)


def test_funhouse_without_room_is_left_alone():
    pytest.importorskip("unicorn")
    with pytest.raises(AR.AdjError, match="no room"):
        fh2_settings.bake(fh2_program(False, spare=False),
                          {"ball_per_play": 5})


def test_funhouse_other_programs_are_refused():
    with pytest.raises(AR.AdjError):
        fh2_settings.read(Elf().build(table=11))


# ---------------------------------------------------------------------------
# the Pedretti builds
# ---------------------------------------------------------------------------
def _project(ped, src, out):
    out.mkdir()
    r = run_pipeline_sync(ped.make_extract_pipeline(str(src), str(out),
                                                    **NOP))
    assert r.success, r.log_text()
    return out


def _build(ped, src, assets, dest, wanted):
    pipe = ped.make_write_pipeline(str(src), str(assets), str(dest), **NOP)
    assert pipe.default_settings is None
    pipe.default_settings = wanted
    return run_pipeline_sync(pipe)


def test_funhouse_settings_only_build(manufacturers_by_key, tmp_path):
    pytest.importorskip("unicorn")
    ped = manufacturers_by_key["pedretti"]
    src = synthetic.make_fh2_code(tmp_path / "pinball-fh2-10.code",
                                  program=fh2_program(True))
    d = ped_settings.read(str(src))
    assert by_name(d.rows)["ball_per_play"]["default"] == 3
    out = _project(ped, src, tmp_path / "x")
    dest = tmp_path / "b" / "pinball-fh2-10.code"
    r = _build(ped, src, out, dest, {"settings": {"ball_per_play": 4},
                                     "high_scores": {}})
    assert r.success, r.log_text()
    now = ped_settings.read(str(dest))
    assert by_name(now.rows)["ball_per_play"]["default"] == 4
    # the project's own copy stays the game's
    assert by_name(ped_settings.read(str(out)).rows)[
        "ball_per_play"]["default"] == 3

    r = _build(ped, src, out, tmp_path / "c.code",
               {"settings": {"ball_per_play": 3}, "high_scores": {}})
    assert not r.success and not (tmp_path / "c.code").exists()


def test_funhouse_settings_go_in_the_newest_program(manufacturers_by_key,
                                                    tmp_path):
    """A settings-only build takes the newer patch beside the original, so
    the kit isn't sent back to an older game."""
    pytest.importorskip("unicorn")
    ped = manufacturers_by_key["pedretti"]
    src = synthetic.make_fh2_code(tmp_path / "pinball-fh2-10.code",
                                  program=fh2_program(True), mtime=100)
    synthetic.make_fh2_code(tmp_path / "pinball-fh2-11.code",
                            program=fh2_program(False), with_packs=False,
                            mtime=200)
    out = _project(ped, src, tmp_path / "x")
    dest = tmp_path / "b" / "pinball-fh2-10.code"
    r = _build(ped, src, out, dest, {"settings": {"ball_per_play": 5},
                                     "high_scores": {}})
    assert r.success, r.log_text()
    _rel, prog = ped_settings._program(str(dest))
    s = fh2_settings.Fh2Settings(prog)
    assert s.first == 0 and s.settings[33][0] == "5"


def test_totan_settings_only_build(manufacturers_by_key, tmp_path,
                                   monkeypatch):
    ped = manufacturers_by_key["pedretti"]
    src = synthetic.make_totan_zip(tmp_path / "totan.zip")
    out = _project(ped, src, tmp_path / "x")
    dest = tmp_path / "out.zip"
    wanted = {"settings": {"balls_per_game": 5}, "high_scores": {}}
    # a made-up picture program has no settings: said, and nothing is built
    r = _build(ped, src, out, dest, wanted)
    assert not r.success and not dest.exists()

    monkeypatch.setattr(ped_settings, "bake_program",
                        lambda rel, data, w, log=None: (1, data + b"!"))
    r = _build(ped, src, out, dest, wanted)
    assert r.success, r.log_text()
    stock = (out / "update" / "pp").read_bytes()
    with zipfile.ZipFile(dest) as z:
        assert z.read("update/pp") == stock + b"!"


# ---------------------------------------------------------------------------
# which makers have the tab
# ---------------------------------------------------------------------------
def test_the_tab_is_on_every_maker_that_can_write(manufacturers_by_key):
    for key in ("cgc", "pedretti", "ap", "bof", "dp", "jjp", "pb", "spooky"):
        assert manufacturers_by_key[key].capabilities.settings_editor, key
        assert key in DS.MODULES
    for mfr in manufacturers_by_key.values():
        caps = mfr.capabilities
        if not caps.write:
            assert not caps.settings_editor, mfr.key


def test_sam_file_is_baked_by_the_app(tmp_path, monkeypatch):
    pytest.importorskip("numpy")
    from pinball_decryptor import app
    out = tmp_path / "trn_174h.bin"
    out.write_bytes(sam_image())
    monkeypatch.setattr(sam_adjustments, "is_sam_file", lambda p: True)
    said = []
    fake = types.SimpleNamespace(window=types.SimpleNamespace(
        append_log=lambda t, *_a: said.append(t)))
    cls = next(c for c in vars(app).values() if isinstance(c, type)
               and hasattr(c, "_apply_sam_default_settings"))
    assert cls._apply_sam_default_settings(
        fake, str(out), {"SAM_BALLS_PER_GAME": 4}, "Default settings")
    now = by_name(sam_adjustments.SamAdjustments(out.read_bytes()).rows())
    assert now["SAM_BALLS_PER_GAME"]["default"] == 4
    assert any("Applied" in t for t in said)


@pytest.mark.parametrize("script", ["build_linux.sh", "build_macos.sh"])
def test_every_makers_reader_is_in_the_mac_and_linux_builds(script):
    """core/default_settings.py loads them by name, which PyInstaller cannot
    follow."""
    path = os.path.join(os.path.dirname(__file__), "..", "installer", script)
    with open(path, encoding="utf-8") as f:
        text = f.read()
    for name in DS.MODULES.values():
        full = "pinball_decryptor." + name.lstrip(".")
        assert '--hidden-import "%s"' % full in text, full

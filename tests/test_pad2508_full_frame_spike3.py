"""PAD-2508: the Full frame list in a Spike 3 (64-bit) game program: Fallout has the clip player twice, and both
play a ticked clip without its crop (stern/clip_full_frame.py, spike3_write.py)."""
import struct
from types import SimpleNamespace

import pytest

from pinball_decryptor.plugins.stern import clip_full_frame as CFF
from pinball_decryptor.plugins.stern import menu_settings as MS
from pinball_decryptor.plugins.stern import spike3_write as SW

BASE, NORMAL, SIZE = 0x400000, 0x403000, 0x4000
PLAYERS = (0x401000, 0x401400)
NAMES = ("abc", "fight_loop2")
NOP, RET = 0xd503201f, 0xd65f03c0


def program(players=PLAYERS, spare=2):
    """A small 64-bit program with the shape of the game's clip player, once at each of *players*."""
    body = bytearray(SIZE)

    def put(va, words):
        for i, w in enumerate(words):
            struct.pack_into("<I", body, va - BASE + 4 * i, w)
    for va in players:
        put(va, [NOP] * 0x40)
        put(va, CFF._KEEP64)
        hook, skip, test, path = va + 0x24, va + 0x40, va + 0x60, va + 0x100
        put(hook - 4, [CFF._SET_PLAYER64, CFF._cbz64(21, hook, skip)])
        put(test, [CFF._cbz64(20, test, path), *CFF._LABEL64, RET])
        put(path, CFF._adrp_add(2, path, NORMAL) + list(CFF._PATH64) + [RET])
    body[NORMAL - BASE:NORMAL - BASE + 7] = b"Normal\0"
    ph = [(1, 5, 0, BASE, SIZE)] + [(0x6474e551, 6, 0, 0, 0), (4, 4, 0x200, BASE + 0x200, 0x20)][:spare]
    body[:64] = struct.pack("<16sHHIQQQIHHHHHH", b"\x7fELF\x02\x01\x01".ljust(16, b"\0"), 2, 183, 1, BASE, 64, 0, 0,
                            64, 56, len(ph), 64, 0, 0)
    for i, (t, fl, off, va, size) in enumerate(ph):
        struct.pack_into("<IIQQQQQQ", body, 64 + 56 * i, t, fl, off, va, va, size, size, 0x1000)
    return bytes(body)


def with_list(raw, names):
    job = CFF.Job(list(names), lambda *a, **k: None)
    return SW._program_lists(raw, None, job)


def play(raw, player, name, label=True):
    """Run the start of *player*: ``(where it went on, the label it plays)``."""
    uc = pytest.importorskip("unicorn")
    from unicorn import arm64_const as R
    prog = CFF._Prog64(raw)
    mu = uc.Uc(uc.UC_ARCH_ARM64, uc.UC_MODE_ARM)
    mu.mem_map(BASE, 0x1000000)
    for i in range(struct.unpack_from("<H", raw, 56)[0]):
        t, _f, off, va, _p, fs, _m = struct.unpack_from("<IIQQQQQ", raw, 64 + 56 * i)
        if t == 1:
            mu.mem_write(va, raw[off:off + fs])
    mu.mem_map(0x10000000, 0x2000)
    if name is not None:
        mu.mem_write(0x10000000, name + b"\0")
    mu.mem_write(0x10001000, b"NoBorderCentered\0")
    mu.reg_write(R.UC_ARM64_REG_X0, 0x77)
    mu.reg_write(R.UC_ARM64_REG_X21, 0x10000000 if name is not None else 0)
    mu.reg_write(R.UC_ARM64_REG_X20, 0x10001000 if label else 0)
    hook, skip, hit = player + 0x24, player + 0x40, []

    def at(m, a, _size, _user):
        if a in (hook + 4, skip):
            hit.append(a)
            m.emu_stop()
    mu.hook_add(uc.UC_HOOK_CODE, at)
    mu.emu_start(hook, 0, count=20000)
    assert mu.reg_read(R.UC_ARM64_REG_X0) == 0x77, "the player was lost"
    assert prog.cstr(NORMAL) == "Normal"
    return ("name" if hit[0] == hook + 4 else "no name",
            {NORMAL: "Normal", 0x10001000: "crop", 0: None}[mu.reg_read(R.UC_ARM64_REG_X20)])


def test_both_players_are_found():
    site = CFF.find(program())
    assert site.wide and not site.patched and [site.va, site.others[0].va] == list(PLAYERS)
    assert CFF.find(program(PLAYERS[:1])).others == []


@pytest.mark.parametrize("player", PLAYERS)
def test_only_the_ticked_clips_lose_their_crop(player):
    raw = with_list(program(), NAMES)
    for name in NAMES:
        assert play(raw, player, name.encode()) == ("name", "Normal")
    for name in (b"fight_loop", b"fight_loop22", b"ab", b"abcd", b"zz", b"", b"abc\xff"):
        assert play(raw, player, name) == ("name", "crop"), name
    assert play(raw, player, b"zz", label=False) == ("name", "Normal")      # as the stock no-label path plays it
    assert play(raw, player, None)[0] == "no name"


def test_the_list_changes_and_comes_off():
    stock = program()
    raw = with_list(stock, NAMES)
    site = CFF.find(raw)
    assert site.patched and tuple(site.names) == NAMES == tuple(site.others[0].names)
    again = with_list(raw, ["zz"])
    assert play(again, PLAYERS[1], b"zz") == ("name", "Normal") and play(again, PLAYERS[0], b"abc")[1] == "crop"
    off = with_list(raw, [])
    assert not CFF.find(off).patched
    assert off[BASE + 0x1000 - BASE:SIZE] == stock[0x1000:SIZE]


def test_a_program_that_differs_is_left_alone():
    raw = bytearray(program())
    at = PLAYERS[0] - BASE + 0x80
    struct.pack_into("<I", raw, at, CFF._jump64(PLAYERS[0] + 0x80, PLAYERS[0] + 0x110))    # something else jumps in
    assert CFF.find(bytes(raw)).va == PLAYERS[1]
    only = bytearray(program(PLAYERS[:1]))
    only[at:at + 4] = raw[at:at + 4]
    with pytest.raises(CFF.FullFrameError):
        CFF.find(bytes(only))


def test_own_clip_names_and_the_list_share_a_segment():
    """A program has two spare headers and the menu rows may have one: the two lists take one between them."""
    raw, seen = program(spare=1), {}

    def plan(r, base):
        seen["base"] = base
        return SimpleNamespace(writes=[(0x800, struct.pack("<Q", base))], blob=b"my_own_clip\0")
    job = SimpleNamespace(plan_program=plan, fail=lambda why: pytest.fail(why))
    out = SW._program_lists(raw, job, CFF.Job(list(NAMES), lambda *a, **k: None))
    prog = CFF._Prog64(out)
    assert prog.cstr(struct.unpack_from("<Q", out, 0x800)[0]) == "my_own_clip"
    assert play(out, PLAYERS[0], b"abc") == ("name", "Normal")
    assert play(out, PLAYERS[1], b"my_own_clip") == ("name", "crop")
    with pytest.raises(Exception):
        MS._wide_append_segment(bytearray(out), b"x")           # that was the only room


def test_no_room_says_why_and_changes_nothing():
    said = []
    job = CFF.Job(list(NAMES), lambda text, level="info": said.append((level, text)))
    assert SW._program_lists(program(spare=0), None, job) is None
    assert said and said[0][0] == "warning" and not job.ok


def test_the_music_modes_program_gets_the_list_too(tmp_path):
    path = tmp_path / "game"
    path.write_bytes(program())
    job = CFF.Job(list(NAMES), lambda *a, **k: None)
    SW._full_frame_music(SimpleNamespace(program=str(path)), job)
    assert path.read_bytes() == program()                       # the stock program couldn't take it: neither does this
    job.done(True)
    SW._full_frame_music(SimpleNamespace(program=str(path)), job)
    assert play(path.read_bytes(), PLAYERS[0], b"abc") == ("name", "Normal")
    SW._full_frame_music(SimpleNamespace(program=""), job)       # no music modes: nothing to do

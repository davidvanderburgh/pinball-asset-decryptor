"""PAD-2134: music modes and sounds on the pinHeck games (Jetsons, Domino's, Rob Zombie).

The sound board plays a sound by its name on the card (SFX/_F<f>/<f><c0><c1>.wav), which the game sends it in a
link packet.  A sounds build points every call of the game's link_send at the runtime's pad_link_send
(padsounds.c), which puts the person's file's name in the packet first; the Write adds those files to the card
under names no game sound has.  The music mode is baked in (title.cfg's musicmode), as the loudness is (in the
files).  Here: the packing, the build's patch, and the shipped runtime on Unicorn (the stand-in game of
test_spooky_modes_pinheck); the real game is proven in the emulator (tools/spooky_emu/modes/pinheck/prove.py).
"""
import os
import struct
import zipfile

import pytest

import importlib.util

_spec = importlib.util.spec_from_file_location(
    "t_pad2134_pinheck_base", os.path.join(os.path.dirname(os.path.abspath(__file__)), "test_spooky_modes_pinheck.py"))
B = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(B)
Game, JR_RA, NOP, RUSH, STOP, _fake_stock, _mips = B.Game, B.JR_RA, B.NOP, B.RUSH, B.STOP, B._fake_stock, B._mips


@pytest.fixture(scope="module")
def ph():
    return B._load("t_pad2134_pinheck", os.path.join(B.PH_DIR, "pinheck.py"))


@pytest.fixture(scope="module")
def mk():
    return B._load("t_pad2134_mkspkmodes", os.path.join(B.MODES, "mkspkmodes.py"))


@pytest.fixture(scope="module")
def port(mk):
    return mk.load_port("jetsons-V004")


CFG = "\n".join([
    "modes\t2\tGame|Mine",
    "turn\tSFX/_FC/C01.wav\tsounds/s001.wav\tsounds/s002.wav",
    "set\t2\tSFX/_FE/EB0.wav\tsounds/s003.wav",
    "mturn\t2\tSFX/_FE/EB0.wav\tsounds/s004.wav",
    "set\t2\tSFX/_FG/G00.wav\tsounds/s005.wav",
    "shot\tswitch_20\tsounds/s006.wav",
    "shot\tswitch_21\tsounds/s007.wav\tmultiball",
    "jpool\tsongs\tSFX/_FJ/J00.wav",
] + ["jsong\tsongs\t%d\tsounds/s1%02d.wav" % (1 + k % 3, k) for k in range(7)]) + "\n"


def test_free_names_leave_the_games_own_alone(ph, port):
    files = ph.sound_files_of(ph.parse_sounds(CFG))
    names = ph.free_names(files, port)
    taken = {n.upper() for n in port["sounds"]}
    assert len(set(names.values())) == len(files) == 14
    assert all(n.decode() not in taken and n.decode()[0] == sorted(taken)[0][0] for n in names.values())
    assert names == ph.free_names(files, port)                      # the PRG's table and the card agree


def test_music_mode_is_baked_from_title_cfg(ph):
    cfg = ph.parse_sounds(CFG)
    assert ph.music_mode(cfg, {}) == 2                              # the person's own when they made one
    assert ph.music_mode(cfg, {"musicmode": "1"}) == 1              # the game's own
    assert ph.music_mode(cfg, {"musicmode": "7"}) == 2              # no more modes than they made
    assert ph.music_mode(ph.parse_sounds("turn\tSFX/_FC/C01.wav\tsounds/s001.wav\n"), {}) == 1


def test_what_plays_follows_the_turn_rules(ph, port):
    cfg = ph.parse_sounds(CFG)
    names = ph.free_names(ph.sound_files_of(cfg), port)
    n = {f[7:11]: v for f, v in names.items()}
    p1 = {own: (kind, [x[0] for x in files]) for own, kind, files in ph.sound_plays(cfg, 1, names)}
    p2 = {own: (kind, [x[0] for x in files]) for own, kind, files in ph.sound_plays(cfg, 2, names)}
    assert p1[b"C01"] == (ph.SND_TURN, [b"C01", n["s001"], n["s002"]])     # its own, then each in turn
    assert b"EB0" not in p1 and b"G00" not in p1                            # mode 1 is the game's own
    assert p2[b"EB0"] == (ph.SND_TURN, [n["s003"], n["s004"]])              # the set file, then its mturn
    assert p2[b"G00"] == (ph.SND_TURN, [n["s005"]])
    assert p2[b"C01"] == p1[b"C01"]                                         # no set in mode 2: as mode 1
    assert p1[b"J00"][0] == ph.SND_JUKEBOX and len(p1[b"J00"][1]) == 7
    assert ph.sound_shots(cfg, port, names) == [(int(port["switch_ids"]["switch_20"]), n["s006"])]


SITES = [(0x9D001000, 3), (0x9D001100, 2), (0x9D002004, 3)]     # jal link_send, j link_send (a tail call)


def _stock(ph, monkeypatch):
    """The stand-in Jetsons PRG with calls of its link_send in it."""
    import hashlib
    stock = bytearray(_fake_stock(ph, monkeypatch))
    t = ph.H.HOOKS["JET_V004"]
    for a, op in SITES:
        struct.pack_into("<I", stock, a - ph.H.FLASH, ph._jump(op, t["link_send"]))
    stock = bytes(stock)
    monkeypatch.setitem(ph.H.HOOKS, "JET_V004", dict(t, sha1=hashlib.sha1(stock).hexdigest()))
    return stock


def test_build_points_every_link_send_call_at_the_runtime(ph, port, monkeypatch):
    stock = _stock(ph, monkeypatch)
    t, sites = ph.H.HOOKS["JET_V004"], SITES
    rt, head = ph.runtime("JET_V004")
    assert head["version"] == 3 and head["link_send"] > t["free_flash"] and head["gate"] > t["free_flash"]      # PAD-2487
    plain = ph.build_prg(stock, [RUSH], port)
    assert all(ph.H.word(plain, a) == ph._jump(op, t["link_send"]) for a, op in sites)   # no sounds: as it was
    out = ph.build_prg(stock, [], port, title={}, sounds=CFG)
    assert [ph.H.word(out, a) for a, _ in sites] == [ph._jump(op, head["link_send"]) for _, op in sites]
    assert ph.stock_of(out) == stock                                        # a rebuild starts from stock again
    assert struct.pack("<I", ph.SND_MAGIC) in out[head["data"] - ph.H.FLASH:]


def test_the_update_zip_carries_the_files_beside_the_prg(mk, port, monkeypatch, tmp_path):
    ph = mk.ph()
    stock = _stock(ph, monkeypatch)
    z = tmp_path / "stock.zip"
    with zipfile.ZipFile(z, "w") as f:
        f.writestr("Jetsons/JET_V004.PRG", stock)
        f.writestr("Jetsons/SFX/_FC/C01.wav", b"RIFF")
    d = tmp_path / "modes"
    (d / "sounds").mkdir(parents=True)
    (d / "sounds.cfg").write_text("turn\tSFX/_FC/C01.wav\tsounds/s001.wav\n", encoding="utf-8")
    (d / "sounds" / "s001.wav").write_bytes(b"RIFFmine")
    out = tmp_path / "out.zip"
    mk.build_prg_zip(str(z), str(d), str(out), port, log=lambda *a: None)
    name = ph.free_names(["sounds/s001.wav"], port)["sounds/s001.wav"].decode()
    with zipfile.ZipFile(out) as f:
        assert f.read("Jetsons/SFX/_F%s/%s.wav" % (name[0], name)) == b"RIFFmine"
        assert f.read("Jetsons/SFX/_FC/C01.wav") == b"RIFF"
    (d / "sounds" / "s001.ogg").write_bytes(b"OggS")
    (d / "sounds.cfg").write_text("turn\tSFX/_FC/C01.wav\tsounds/s001.ogg\n", encoding="utf-8")
    with pytest.raises(mk.Refused, match="only .wav"):
        mk.pinheck_card_files(str(d), port)


def test_musicmode_is_a_pinheck_title_key(mk, port, tmp_path):
    (tmp_path / "title.cfg").write_text("musicmode = 9\n", encoding="utf-8")
    (tmp_path / "sounds.cfg").write_text("modes\t2\tGame|Mine\n", encoding="utf-8")
    _m, problems = mk.check_modes(str(tmp_path), port)
    assert any("musicmode" in p and "1 to 8" in p for p in problems)
    (tmp_path / "title.cfg").write_text("musicmode = 2\n", encoding="utf-8")
    assert mk.check_modes(str(tmp_path), port)[1] == []


# ============================================================================ the runtime on Unicorn
def _sounds_game(ph, port, text, title=None):
    from unicorn import UC_HOOK_MEM_WRITE
    rt, head = ph.runtime("JET_V004")
    data = ph.pack_data([], port) + ph.pack_sounds(text, port, title or {})
    t = ph.H.HOOKS["JET_V004"]
    g = Game(ph, rt + b"\xFF" * (head["data"] - t["free_flash"] - len(rt)) + data)
    # link_send(this, cmd): LOG[0x40] = data_out[0..3], LOG[12]++
    do = t["data_out"]
    g.mu.mem_write(t["link_send"] & 0x1FFFFFFF, _mips(
        0x3C090000 | (do >> 16), 0x8D280000 | (do & 0xFFFF), 0x3C09A001, 0xAD281040,
        0x8D28100C, 0x25080001, 0xAD28100C, JR_RA, NOP))
    g._uart = bytearray()

    def uart(uc, access, addr, size, value, ud):
        if addr & 0xFFF == 0x020:
            g._uart.append(value & 0xFF)
    g.mu.hook_add(UC_HOOK_MEM_WRITE, uart, begin=0xBF806000, end=0xBF806FFF)
    g.mu.hook_add(UC_HOOK_MEM_WRITE, uart, begin=0x1F806000, end=0x1F806FFF)
    g.head, g.names = head, ph.free_names(ph.sound_files_of(ph.parse_sounds(text)), port)
    g.tick(3)
    return g


def _send(g, cmd, packet):
    """The game sends *packet* with *cmd* through its (re-pointed) link_send -> the 4 bytes the board gets."""
    from unicorn.mips_const import UC_MIPS_REG_A0, UC_MIPS_REG_A1, UC_MIPS_REG_RA, UC_MIPS_REG_SP
    g.mu.mem_write(g.t["data_out"] & 0x1FFFFFFF, bytes(packet).ljust(16, b"\0"))
    g.mu.reg_write(UC_MIPS_REG_SP, 0xA001F000)
    g.mu.reg_write(UC_MIPS_REG_A0, g.t["this"])
    g.mu.reg_write(UC_MIPS_REG_A1, cmd)
    g.mu.reg_write(UC_MIPS_REG_RA, STOP)
    g.mu.emu_start(g.head["link_send"], STOP, count=200_000)
    return bytes(g.mu.mem_read(0x11040, 4))


def test_runtime_plays_the_persons_sound_in_turn(ph, port):
    g = _sounds_game(ph, port, CFG, {"musicmode": "1"})
    n = {f[7:11]: v for f, v in g.names.items()}
    got = [_send(g, 1, b"\x01C01\x80")[1:] for _ in range(4)]
    assert got == [b"C01", n["s001"], n["s002"], b"C01"]
    assert _send(g, 1, b"\x01X99\x80")[1:] == b"X99"                         # a sound with none: as it is
    assert _send(g, 6, b"\x01C01\x80")[1:] == b"C01"                         # not a sound packet
    assert g.calls(3) == 6 and "[pad] sounds: C01 plays %s" % n["s001"].decode() in g.log
    assert "[pad] sounds: music mode 1" in g.log


def test_runtime_keeps_the_games_flags_and_plays_music_by_name(ph, port):
    text = "modes\t2\tGame|Mine\nset\t2\tSFX/_FZ/ZM0.wav\tsounds/s001.wav\nset\t2\tSFX/_FC/C02.wav\tsounds/s002.wav\n"
    g = _sounds_game(ph, port, text)                                        # musicmode: the person's (2)
    a, b = g.names["sounds/s001.wav"], g.names["sounds/s002.wav"]
    assert _send(g, 9, b"Z\xcd0")[:3] == bytes([a[0], a[1] | 0x80, a[2]])   # bit 7 stays the game's
    assert _send(g, 1, b"\x02C\xb02\x40")[1:] == bytes([b[0], b[1] | 0x80, b[2]])   # play once on music


def test_jukebox_never_plays_one_of_the_last_five_again(ph, port):
    g = _sounds_game(ph, port, CFG)
    songs = [_send(g, 1, b"\x01J00")[1:] for _ in range(40)]
    assert len(set(songs)) >= 6 and b"J00" not in songs
    assert all(songs[i] not in songs[max(0, i - 5):i] for i in range(len(songs)))


def test_runtime_plays_a_shots_sound_in_play_only(ph, port):
    g = _sounds_game(ph, port, CFG)
    sw = int(port["switch_ids"]["switch_20"])
    g.switch(sw)
    assert g.calls(1) == 0                                                  # no ball in play
    g.new_ball()
    g.switch(sw)
    assert g.calls(1) == 1 and "[pad] sounds: a shot plays %s" % g.names["sounds/s006.wav"].decode() in g.log
    g.switch(int(port["switch_ids"]["switch_21"]))
    assert g.calls(1) == 1                                                  # one for a game mode: left out
    g.set8(g.t["tilt"], 1)
    g.switch(sw)
    assert g.calls(1) == 1                                                  # tilted

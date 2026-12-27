"""PAD-2516: Transformers The Pin, Stern's first Spike 1 game: its sounds and custom modes, on a card with no image.bin."""

import io
import json
import os
import struct
import wave

import pytest

from pinball_decryptor.plugins import padrules_modes as RM
from pinball_decryptor.plugins.stern import formats as F
from pinball_decryptor.plugins.stern import spike1 as S
from pinball_decryptor.plugins.stern import spike1_early as E
from pinball_decryptor.plugins.stern import spike1_room as R
from pinball_decryptor.plugins.stern import spike1_video_modes as V

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
S1 = os.path.join(ROOT, "tools", "padvm", "s1")
LABEL = "transformers_pin-1_0_18"
M = RM.maker("s1m")


def _card(path, places=((0x01, 63), (0xDA, 48195), (0x83, 80325))):
    img = bytearray(512 * 80400)
    for k, (kind, lba) in enumerate(places):
        img[446 + 16 * k:462 + 16 * k] = bytes([0, 0, 0, 0, kind, 0, 0, 0]) + struct.pack("<II", lba, 64)
    img[510:512] = b"\x55\xaa"
    path.write_bytes(bytes(img))
    return str(path)


def _wav(frames, rate=24000, ch=1, value=1000):
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(ch)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(struct.pack("<h", value) * frames * ch)
    return buf.getvalue()


class _Elf:
    """A program: words and strings by address."""

    def __init__(self, syms, words=(), blobs=()):
        self.syms, self.words, self.blobs = syms, dict(words), dict(blobs)

    def read_u32(self, a):
        return self.words.get(a, 0)

    def read_cstr(self, a, maxn=48):
        return self.blobs[a].decode()[:maxn] if a in self.blobs else None

    def read_vaddr(self, a, n):
        base = next(b for b in self.blobs if b <= a < b + len(self.blobs[b]))
        return self.blobs[base][a - base:a - base + n].ljust(n, b"\0")


class _Card:
    """An open card with two sounds."""

    def __init__(self, *_a):
        self.folder, self.reader = "tf-elg", self
        self.files = {"one.wav": _wav(1000), "two.wav": _wav(500, ch=2)}
        self.waves = {n: ("usr/" + n, n) for n in self.files}

    def sounds(self):
        return {1: "one.wav", 7: "two.wav"}

    def read_file_bytes(self, node):
        return self.files[node]


# ------------------------------------------------------------------ the card
def test_the_card_is_told_by_where_its_partitions_are(tmp_path):
    card = _card(tmp_path / "anything.iso")
    assert E.is_early(card) and F.detect_spike1_game(card) == E.KEY
    assert not E.is_early(_card(tmp_path / "b.iso", ((0x01, 35), (0xDA, 7000), (0x83, 14000))))


def test_the_name_with_dots_finds_the_port(tmp_path):
    assert M.label_for_name("transformers_pin-1.0.18.iso") == LABEL
    assert M.label_for_name("transformers_pin-1.0.17.iso") == ""
    assert M.label_for_name("GOT_LE-1_37.iso") == "GOT_LE-1_37"


def test_reading_it_as_a_later_card_says_what_it_is():
    with pytest.raises(S.Spike1Error, match="first Spike 1 game"):
        S.locate_assets(None, [(E.ROOT_LBA * 512, 1 << 20)])


# ------------------------------------------------------------------ the program's tables
def test_the_sounds_are_read_from_the_start_up_routine(monkeypatch):
    at, load = 0x8000, 0x9000

    def bl(pc):
        return 0xEB000000 | ((load - pc - 8) >> 2) & 0xFFFFFF
    words = {at: 0xE59F0100, at + 4: 0xE3A01005, at + 8: bl(at + 8),                   # ldr r0; mov r1, #5
             at + 12: 0xE51F0004, at + 16: 0xE3A01F41, at + 20: bl(at + 20),           # ldr r0, [pc, #-4]; mov r1, #260
             at + 0x108: 0xA000}
    words[at + 12 + 8 - 4] = 0xE3A01F41                # the backwards load reads this very word
    elf = _Elf({"_Z8APP_Initj": at, "_Z13WAVE_LoadFilePKcj": load, "_Z4nextv": at + 24}, words,
               {0xA000: b"sounds/A.wav", 0xE3A01F41: b"sounds/B.wav"})
    monkeypatch.setattr(E, "_elf", lambda raw: elf)
    assert E.wave_table(b"") == {5: "A.wav", 260: "B.wav"}


def test_the_switches_are_numbered_by_byte_and_bit(monkeypatch):
    def rec(byte, mask, name):
        return (struct.pack("<IBB", byte, mask, 0) + name).ljust(0x38, b"\0")
    table = (rec(0, 1, b"SWITCH_START") + rec(3, 4, b"SWITCH_LEFT RAMP") + rec(1, 3, b"SWITCH_TWO_BITS")
             + rec(2, 1, b"SPARE")).ljust(0x38 * 64, b"\0")
    monkeypatch.setattr(E, "_elf", lambda raw: _Elf({"g_smap3": 0x100}, (), {0x100: table}))
    assert E.switch_table(b"") == [(0, "START"), (26, "LEFT RAMP")]


# ------------------------------------------------------------------ the sounds
@pytest.mark.parametrize("own,frames", ((False, 1000), (True, 2000)))
def test_a_new_sound_keeps_the_cards_rate_and_its_own_length_when_asked(tmp_path, own, frames):
    new = tmp_path / "new.wav"
    new.write_bytes(_wav(4000, rate=48000, ch=2, value=2000))
    raw = _wav(1000)
    got = E._new_wave(raw, str(new), 0.0, own, S._level_how(lambda *a, **k: None))
    with wave.open(io.BytesIO(got)) as w:
        assert (w.getframerate(), w.getnchannels(), w.getnframes()) == (24000, 1, frames)
    assert own or len(got) == len(raw)


def test_the_room_check_counts_what_each_sound_adds(tmp_path, monkeypatch):
    card = _card(tmp_path / "transformers_pin-1.0.18.iso")
    monkeypatch.setattr(E, "Card", _Card)
    free = [10_000]
    monkeypatch.setattr(R, "free_bytes", lambda reader: free[0])
    old = [0]
    monkeypatch.setattr(R, "_size_on_card", lambda reader, name: old[0])
    short, long_ = R.Sound(1, 0, "short.wav", 900, 24000), R.Sound(7, 0, "long.wav", 50_500, 24000)
    assert E.growth(_Card(), [short, long_, R.Sound(9, 0, "none.wav", 9999, 24000)]) == [(200_000, "long.wav")]
    assert R.check(card, "", [short]) == ""
    why = R.check(card, "", [short, long_])
    assert R.too_big(why) and "long.wav" in why and "short.wav" not in why
    old[0] = 290_000                                    # an earlier project for PAD comes off first (PAD-2533)
    assert R.check(card, "", [short, long_]) == ""
    old[0] = 0
    free[0] = 300_000
    assert R.check(card, "", [short, long_]) == ""


def test_another_games_project_is_refused(tmp_path, monkeypatch):
    card = _card(tmp_path / "transformers_pin-1.0.18.iso")
    monkeypatch.setattr(E, "Card", _Card)
    for mine, other in (("GOT_LE", True), ("transformers_pin", False), ("", False)):
        monkeypatch.setattr(R, "_project_game", lambda d, mine=mine: mine)
        assert R.is_other_game(card, str(tmp_path)) is other, mine


# ------------------------------------------------------------------ the modes
def test_every_port_knows_the_cards_program_and_the_emulators():
    """The emulator patches its copy of the program: with only that one's fingerprint a Write refuses the real card."""
    for t in M.titles():
        p = M.load_port(t["label"])
        assert len(p["card_sha256"]) == len(p["program_sha256"]) == 64, t["label"]
        assert p["card_sha256"] != p["program_sha256"], t["label"]


def test_the_port_offers_what_this_game_can_do():
    p = M.load_port(LABEL)
    assert (len(p["switches"]), len(p["lamps"]), len(p["sounds"]), p["coils"]) == (46, 64, 283, [])
    assert {"panel", "coil_shot", "lamp_color"} <= set(p["keys_not_here"])
    rules = M.mk().rules_h(os.path.join(S1, "examples", LABEL), p)
    assert "SHOT RUSH" in rules or "Rush" in rules


def test_another_program_is_refused():
    with pytest.raises(M.mk().Refused, match="not Transformers The Pin 1.0.18's stock one"):
        M.mk()._same_program(b"\x7fELF other", M.load_port(LABEL))


def test_a_video_mode_is_refused_in_plain_words(tmp_path, monkeypatch):
    card = _card(tmp_path / "transformers_pin-1.0.18.iso")
    monkeypatch.setattr(V, "project_mode", lambda d: ("ramp", {}))
    monkeypatch.setattr(V, "_card_game", lambda c: (b"", "tf-elg"))
    monkeypatch.setattr(RM, "project_modes", lambda *a: None)
    with pytest.raises(V.Spike1VideoModeError, match="no dot display"):
        V.plan(card, str(tmp_path))


def test_the_rig_knows_the_games_other_program_name():
    """This card's program is called gamer, not game: the emulator's stop, status, ball and switch helpers look for it."""
    rig = os.path.join(ROOT, "tools", "spike1_emu")
    for name in ("s1own.sh", "s1swmap.py", "s1ball.py"):
        with open(os.path.join(rig, name), encoding="utf-8") as f:
            assert "gamer" in f.read(), name
    with open(os.path.join(rig, "start.sh"), encoding="utf-8") as f:
        assert "S1_EXE" in f.read()


def test_the_port_file_holds_no_card_data():
    with open(os.path.join(S1, "ports", LABEL + ".json"), encoding="utf-8") as f:
        assert json.load(f)["maker"] == "s1m"

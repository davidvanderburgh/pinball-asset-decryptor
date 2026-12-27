"""PAD-2533: a Spike 1 card carries the project for PAD, and a card PAD wrote modes on can be written again."""
import hashlib
import json
import os
import struct
import types

import pytest

from pinball_decryptor.core import ext4_grow, project_bundle as PB, project_carrier as PC, staged_changes
from pinball_decryptor.core.checksums import generate_checksums
from pinball_decryptor.plugins.stern import spike1_carry as CARRY, spike1_undo as UNDO, spike1_video_modes as S1V
from tests import synthetic

FS_AT = (16384 + 8) * 512                               # synthetic's first logical partition
SPIKE1 = types.SimpleNamespace(key="stern", current_era="spike1")
SPIKE2 = types.SimpleNamespace(key="stern", current_era="spike2")
SETTING = {"score_colors": {"1": "#ff0000"}}


class Card:
    """A small Spike 1 card. debugfs can't open its little filesystem, so "putting a file on" makes it again."""

    def __init__(self, path, game=b"\x7fELF" + bytes(60), blocks=1200):
        self.path, self.blocks, self.puts = str(path), blocks, []
        _p, _e, image = synthetic.make_spike1_card(self.path, game_elf=game, fs_blocks=blocks)
        self.files = {"GAME_LE/image.bin": image, "GAME_LE/game": game,
                      "spk/index/GAME_LE-0_1.sidx": synthetic.make_spike1_sidx("GAME_LE", image, {"GAME_LE/game": game})}

    def put(self, card, off, jobs, remove=()):
        assert (card, off) == (self.path, FS_AT)
        for rel in remove:
            self.files.pop(rel)
        for rel, src in jobs:
            with open(src, "rb") as f:
                self.files[rel] = f.read()
        self.puts.append(([r for r, _s in jobs], list(remove)))
        self.write()

    def write(self):
        with open(self.path, "r+b") as f:
            f.seek(FS_AT)
            f.write(synthetic.make_ext2_fs(self.files, fs_blocks=self.blocks))


@pytest.fixture
def card(tmp_path, monkeypatch):
    c = Card(tmp_path / "GAME_LE-0_1.iso")
    monkeypatch.setattr(CARRY, "_put", c.put)
    monkeypatch.setattr(CARRY, "HEADROOM", 0)
    return c


@pytest.fixture
def project(tmp_path):
    d = tmp_path / "project"
    (d / "audio").mkdir(parents=True)
    (d / "audio" / "idx0000.wav").write_bytes(b"stock sound")
    (d / "audio" / "idx0001.wav").write_bytes(b"another one")
    generate_checksums(str(d))
    staged_changes.save(str(d), dict(SETTING))
    (d / "audio" / "idx0000.wav").write_bytes(b"my own sound")
    return d


def carrier(project, card, logs, level="standard"):
    PC.set_wanted(str(project), True)
    PC.set_level(str(project), level)
    return PC.Carrier(str(project), SPIKE1, source=card.path, log=lambda t, *a: logs.append(t))


def put(project, card, logs, level="standard"):
    c = carrier(project, card, logs, level)
    try:
        return CARRY.put(card.path, c, lambda t, *a: logs.append(t))
    finally:
        c.close()


# ---- the project on the card ---------------------------------------------------------------
def test_the_card_carries_the_project_and_gives_it_back(card, project, tmp_path):
    logs = []
    assert PC.peek(SPIKE1, card.path) is None
    assert put(project, card, logs), logs
    man = PC.peek(SPIKE1, card.path)
    assert man["kind"] == "settings" and man["era"] == "spike1"
    fresh = tmp_path / "fresh"
    fresh.mkdir()
    PC.bring_back(SPIKE1, card.path, str(fresh))
    assert staged_changes.load(str(fresh))["score_colors"] == SETTING["score_colors"]


@pytest.mark.parametrize("mfr", [SPIKE1, types.SimpleNamespace(key="cgc")], ids=["spike1", "cgc"])
def test_the_projects_video_modes_travel_with_the_settings(project, tmp_path, mfr):
    mode = project / "modes" / "night"
    mode.mkdir(parents=True)
    (mode / "video_mode.json").write_text('{"name": "Night Harbour"}')
    PC.set_level(str(project), "standard")
    c = PC.Carrier(str(project), mfr)
    try:
        with open(c.packed(), "rb") as f:
            PC.unpack(f, str(tmp_path / "bundle"))
    finally:
        c.close()
    fresh = tmp_path / "fresh"
    fresh.mkdir()
    PC.restore(str(tmp_path / "bundle"), str(fresh), mfr)
    assert json.loads((fresh / "modes" / "night" / "video_mode.json").read_text()) == {"name": "Night Harbour"}
    assert bool(staged_changes.load(str(fresh)).get(PC.CAME_WITH_MODES)) is (mfr is SPIKE1)


def test_full_brings_the_changed_files_back(card, project, tmp_path):
    logs = []
    assert put(project, card, logs, "full"), logs
    fresh = tmp_path / "fresh"
    (fresh / "audio").mkdir(parents=True)
    (fresh / "audio" / "idx0000.wav").write_bytes(b"stock sound")
    PC.bring_back(SPIKE1, card.path, str(fresh))
    assert (fresh / "audio" / "idx0000.wav").read_bytes() == b"my own sound"


def test_a_second_write_replaces_the_first_ones(card, project):
    logs = []
    assert put(project, card, logs)
    staged_changes.save(str(project), {"score_colors": {"1": "#00ff00"}})
    assert put(project, card, logs), logs
    assert card.puts[1:] == [([], [PC.NAME]), ([PC.NAME], [])]


def test_minimum_takes_an_earlier_one_off(card, project):
    logs = []
    assert put(project, card, logs)
    CARRY.clear(card.path, lambda t, *a: logs.append(t))
    assert PC.peek(SPIKE1, card.path) is None and PC.NAME not in card.files


def test_no_room_leaves_the_card_without_it(card, project, monkeypatch):
    logs = []
    monkeypatch.setattr(CARRY, "HEADROOM", 1 << 40)
    before = open(card.path, "rb").read()
    assert not put(project, card, logs)
    assert logs and open(card.path, "rb").read() == before


def test_a_write_that_fails_is_said_and_leaves_no_half(card, project, monkeypatch):
    logs = []

    def half(c, off, jobs, remove=()):
        card.put(c, off, jobs, remove)
        if jobs:
            raise ext4_grow.Ext4GrowError("the disk went away")
    monkeypatch.setattr(CARRY, "_put", half)
    assert not put(project, card, logs)
    assert any("the disk went away" in t for t in logs)
    assert PC.NAME not in card.files


def test_one_that_did_not_land_whole_comes_off(card, project, monkeypatch):
    logs = []

    def bent(c, off, jobs, remove=()):
        card.put(c, off, jobs, remove)
        if jobs:
            card.files[PC.NAME] = b"PK" + bytes(len(card.files[PC.NAME]) - 2)
            card.write()
    monkeypatch.setattr(CARRY, "_put", bent)
    assert not put(project, card, logs)
    assert any("did not land whole" in t for t in logs) and PC.NAME not in card.files


def test_another_spikes_project_is_not_offered(card, project):
    assert put(project, card, [])
    assert PC.peek(SPIKE2, card.path) in (None, PC.UNKNOWN)
    with open(card.path, "rb") as f:                    # nor taken when handed over by itself
        assert PC._in_disk(f)
    bundle = project.parent / "bundle"
    PC.read(SPIKE1, card.path, str(bundle))
    with pytest.raises(PB.BundleError, match="another pinball system"):
        PC.restore(str(bundle), str(project), SPIKE2)


def test_no_project_no_write(card):
    assert CARRY.put(card.path, None, print) is False and not card.puts


# ---- the shared writer on a card without extents -------------------------------------------
@pytest.mark.parametrize("incompat, native", [(0x02, False), (0x06, False), (0x42, True), (0x2c2, True)])
def test_only_ext4_takes_the_quick_way(tmp_path, incompat, native):
    img = tmp_path / "part.img"
    img.write_bytes(bytes(512 + 1024 + 0x60) + struct.pack("<I", incompat) + bytes(1024))
    assert ext4_grow._has_extents(str(img), 512) is native


def test_the_fake_card_has_no_extents(card):
    assert not ext4_grow._has_extents(card.path, FS_AT)


# ---- the game program before its modes -----------------------------------------------------
#: as much of an ARM program as PAD asks for before it takes it for the game
STOCK = b"\x7fELF\x01\x01\x01" + bytes(11) + struct.pack("<H", 40) + bytes(range(256)) * 260 + b"tail"
SHA = hashlib.sha256(STOCK).hexdigest()


def grown(tmp_path, before=STOCK, stock=""):
    raw = bytearray(before)
    raw[0x40:0x48] = b"\xde\xad\xbe\xef\x01\x02\x03\x04"
    raw[0x1000:0x1004] = b"HOOK"
    p = tmp_path / "grown"
    p.write_bytes(bytes(raw) + b"\0" * 100 + b"the modes" * 50)
    UNDO.attach(str(p), before, stock)
    return p.read_bytes()


def test_the_modes_come_out_again(tmp_path):
    assert UNDO.undone(grown(tmp_path)) == (STOCK, SHA)


def test_text_changed_before_and_after_the_modes_stays(tmp_path):
    before = STOCK[:0x800] + b"WINTER" + STOCK[0x806:]
    raw = bytearray(grown(tmp_path, before, SHA))
    raw[0x900:0x906] = b"SUMMER"
    out, stock = UNDO.undone(bytes(raw))
    assert stock == SHA
    assert out == before[:0x900] + b"SUMMER" + before[0x906:]


def test_a_program_that_is_not_what_pad_left_is_left_alone(tmp_path):
    raw = bytearray(grown(tmp_path))
    raw[0x1000:0x1004] = b"ELSE"
    assert UNDO.undone(bytes(raw)) == (bytes(raw), "")
    for bad in (STOCK, b"", UNDO.MAGIC, bytes(50) + UNDO.MAGIC, grown(tmp_path)[:-1]):
        assert UNDO.undone(bad) == (bad, "")


def test_a_damaged_record_is_not_used(tmp_path):
    raw = bytearray(grown(tmp_path))
    raw[-30] ^= 0xFF
    assert UNDO.record(bytes(raw)) is None


# ---- the modes on a card that is written again ---------------------------------------------
@pytest.fixture
def moded(tmp_path, monkeypatch):
    c = Card(tmp_path / "GAME_LE-0_1.iso", game=grown(tmp_path))
    c.wrote = []

    def write_card(path, game, log=None):
        assert path == c.path
        with open(game, "rb") as f:
            c.wrote.append(f.read())
    monkeypatch.setattr(S1V, "write_card", write_card)
    return c


def test_a_card_with_modes_is_read_as_the_makers(moded):
    game, folder, stock, had = S1V.card_program(moded.path)
    assert (game, stock, had) == (STOCK, SHA, True) and folder.strip("/") == "GAME_LE"


def test_modes_come_off_only_for_the_project_that_had_them(moded, project):
    logs = []
    assert S1V.take_modes_off(moded.path, str(project), log=lambda t, *a: logs.append(t)) is False
    assert not moded.wrote and any("stay on it" in t for t in logs)
    staged_changes.save(str(project), {PC.CAME_WITH_MODES: True})
    assert S1V.take_modes_off(moded.path, str(project)) is True
    assert moded.wrote == [STOCK]


@pytest.mark.parametrize("game", [STOCK, b"\x7fELF" + bytes(60)], ids=["no modes", "no program PAD knows"])
def test_a_card_without_modes_is_not_touched(tmp_path, project, game):
    c = Card(tmp_path / "GAME_LE-0_1.iso", game=game)
    staged_changes.save(str(project), {PC.CAME_WITH_MODES: True})
    assert S1V.take_modes_off(c.path, str(project)) is False


def test_a_card_an_older_pad_put_modes_on_is_refused_plainly(moded, tmp_path, monkeypatch):
    monkeypatch.setattr(S1V, "_is_grown", lambda game: True)
    monkeypatch.setattr(S1V, "project_mode", lambda assets: ("night", {}))
    with pytest.raises(S1V.Spike1VideoModeError, match="Pick the original card"):
        S1V.plan(moded.path, str(tmp_path))


def test_a_card_with_only_changed_text_names_its_program(tmp_path, monkeypatch):
    text = STOCK[:0x800] + b"WINTER" + STOCK[0x806:]
    c = Card(tmp_path / "GAME_LE-0_1.iso", game=text)
    now = hashlib.sha256(text).hexdigest()
    assert S1V.card_program(c.path)[2] == now
    said = {"program": {"stock": SHA, "now": now}}
    monkeypatch.setattr(PC, "peek", lambda mfr, path: said)
    assert S1V.card_program(c.path)[2] == SHA
    said["program"]["now"] = "0" * 64                   # the program was changed since: not taken on trust
    assert S1V.card_program(c.path)[2] == now


def test_the_marker_does_not_travel_in_the_project(project):
    assert json.dumps(PB.SETTINGS_LEFT).count(PC.CAME_WITH_MODES) == 1


# ---- a card with modes gets the captions too (PAD-2489), and stays one that can be written again ------------
@pytest.fixture
def captioned(moded, tmp_path, monkeypatch):
    """The card with modes, and a build that only notes what it was given; the captions are looked up on ``cards``."""
    from pinball_decryptor.plugins.stern import spike1_captions as SC
    seen = types.SimpleNamespace(cards=[], builds=[])

    def table_c(folder, card, log=None):
        seen.cards.append(str(card))
        return "CAPTIONS"

    def build(md, doc, out, slug, title, game_elf=None, log=None, chain=None, rules=None, feed=None):
        with open(game_elf, "rb") as f:
            raw = f.read()
        seen.builds.append((raw, rules))
        os.makedirs(out, exist_ok=True)
        with open(os.path.join(out, "game"), "wb") as f:
            f.write(b"\x7fELF" + b"new" + raw[7:] + b"modes and words")
    monkeypatch.setattr(SC, "table_c", table_c)
    monkeypatch.setattr(S1V, "build", build)
    return seen


def test_a_write_puts_captions_and_the_undo_record_on_a_card_with_modes(moded, captioned, project, monkeypatch):
    cm = {"label": "x", "folder": str(project), "port": {}, "rules": "RULES ", "title": "game"}
    monkeypatch.setattr(S1V, "_custom_modes", lambda *a: dict(cm))
    monkeypatch.setattr(S1V, "project_mode", lambda d: None)
    assert S1V.write_project_mode(moded.path, str(project), title="game") == "modes"
    assert captioned.builds == [(STOCK, "RULES CAPTIONS")] and captioned.cards == [moded.path]
    assert UNDO.undone(moded.wrote[0]) == (STOCK, SHA)


def test_a_test_card_gets_captions_and_the_undo_record_too(moded, captioned, project, tmp_path, monkeypatch):
    from pinball_decryptor.plugins import title_store as TS
    mk = TS.store("s1m").mk()
    monkeypatch.setattr(mk, "rules_h", lambda d, port: "RULES ")
    monkeypatch.setattr(mk, "_s1v", lambda: S1V)
    out = str(tmp_path / "out.iso")
    monkeypatch.setattr(S1V, "write_card", lambda path, game, log=None: moded.wrote.append(open(game, "rb").read()))
    mk.build(moded.path, str(project), out, {"game": "game", "title": "Game", "version": "1", "card_sha256": SHA})
    assert captioned.builds == [(STOCK, "RULES CAPTIONS")] and captioned.cards == [moded.path]
    assert UNDO.undone(moded.wrote[0]) == (STOCK, SHA)

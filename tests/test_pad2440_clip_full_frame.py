"""PAD-2440 (DoomWalrus666: Full frame "video by video"): the ticked clips play without the game's zoom
(stern/clip_full_frame.py, in the game program; webui/video_full_frame.py, the Video tab's tick and zoom list)."""
import csv
import json
import os
import struct

import pytest

from pinball_decryptor.plugins.stern import clip_full_frame as CFF
from pinball_decryptor.plugins.stern import clip_modes, full_frame, scene_edit
from pinball_decryptor.plugins.stern.video_sizes import player_zooms
from pinball_decryptor.webui import write_scan
from tests.test_pad2440_best_size import project  # noqa: F401 - the fixture
from tests.test_webui_video import _row, _scan, _wait
from tests.webui_harness import web_app

BASE, PLAYER, NULL_PATH, NORMAL, LIST = 0x10000, 0x11000, 0x11100, 0x12000, 0x13000
NAMES = ("fight_loop2", "abc")


def _program():
    """A small ARM program with the shape of the game's clip player."""
    body = bytearray(0x4000)

    def put(va, words):
        for i, w in enumerate(words):
            struct.pack_into("<I", body, va - BASE + 4 * i, w)
    put(PLAYER, CFF._HEAD + (CFF._KEEP_LABEL, 0xe3560000))
    put(PLAYER + 0x40, CFF._LABEL_PATH)
    lo, hi = CFF._movwt(1, NORMAL)
    path = [0xe1a00000 if w is None else w for w in CFF._NULL_PATH]
    path[0], path[2] = lo, hi
    put(NULL_PATH, path)
    body[NORMAL - BASE:NORMAL - BASE + 7] = b"Normal\0"
    head = struct.pack("<16sHHIIIIIHHHHHH", b"\x7fELF\x01\x01\x01".ljust(16, b"\0"), 2, 40, 1, BASE, 52, 0, 0,
                       52, 32, 1, 0, 0, 0)
    body[:52] = head
    body[52:84] = struct.pack("<8I", 1, 0, BASE, BASE, len(body), len(body), 7, 0x1000)
    return bytes(body)


def _with(raw, names):
    writes, blob = CFF.plan(raw, names, LIST)
    out = bytearray(raw)
    out[LIST - BASE:LIST - BASE + len(blob)] = blob
    for o, b in writes:
        out[o:o + len(b)] = b
    return bytes(out)


def _label_kept(raw, name, label=0x12345):
    """What the player keeps as the crop for a play of *name* with *label* (0: none, so Normal)."""
    from unicorn import UC_ARCH_ARM, UC_MODE_ARM, Uc
    from unicorn.arm_const import (UC_ARM_REG_R0, UC_ARM_REG_R2, UC_ARM_REG_R4, UC_ARM_REG_R6, UC_ARM_REG_SP)
    mu = Uc(UC_ARCH_ARM, UC_MODE_ARM)
    mu.mem_map(BASE, 0x4000)
    mu.mem_write(BASE, raw)
    mu.mem_map(0x80000, 0x2000)
    if name is not None:
        mu.mem_write(0x80000, name + b"\0")
    mu.reg_write(UC_ARM_REG_R0, 0 if name is None else 0x80000)
    mu.reg_write(UC_ARM_REG_R2, label)
    mu.reg_write(UC_ARM_REG_SP, 0x81800)
    mu.emu_start(PLAYER, PLAYER + 0x14, count=5000)
    assert mu.reg_read(UC_ARM_REG_R4) == (0 if name is None else 0x80000)
    return mu.reg_read(UC_ARM_REG_R6)


def test_only_the_ticked_clips_lose_their_crop():
    raw = _program()
    site = CFF.find(raw)
    assert (site.va, site.path_va, site.normal_va, site.patched) == (PLAYER, NULL_PATH, NORMAL, False)
    done = _with(raw, NAMES)
    for name in (b"fight_loop2", b"abc"):
        assert _label_kept(raw, name) == 0x12345 and _label_kept(done, name) == 0
    for name in (b"fight_loop", b"fight_loop22", b"ab", b"abcd", b"", None):
        assert _label_kept(done, name) == 0x12345, name


def test_a_patched_program_can_change_its_list_and_go_back():
    raw = _program()
    done = _with(raw, NAMES)
    assert CFF.find(done).names == sorted(NAMES) and CFF.find(done).patched
    assert CFF.plan(done, NAMES, 0) == ([], b"")                    # the same list: nothing to write
    other = _with(done, ["zed"])
    assert CFF.find(other).names == ["zed"] and _label_kept(other, b"abc") == 0x12345
    back = bytearray(other)
    for o, b in CFF.plan(other, [], 0)[0]:
        back[o:o + len(b)] = b
    assert back[:LIST - BASE] == raw[:LIST - BASE]
    assert CFF.plan(raw, [], 0) == ([], b"")


def test_a_program_without_the_player():
    assert not CFF.offered(b"") and not CFF.offered(b"\x7fELF" + b"\0" * 200)
    raw = _program().replace(b"Normal\0", b"Narmol\0")
    assert not CFF.offered(raw)
    assert clip_modes._full_frame(raw) is None and clip_modes._full_frame(_program()) == []
    assert clip_modes._full_frame(_with(_program(), NAMES)) == sorted(NAMES)


def test_the_card_s_list_survives_the_cached_reading():
    for v in (None, [], ["abc"]):
        got = clip_modes.CardClips.from_json(json.loads(json.dumps(clip_modes.CardClips(full_frame=v).to_json())))
        assert got.full_frame == v


def test_a_job_only_when_the_project_says(tmp_path):
    p = str(tmp_path)

    def side(v):
        (tmp_path / ".staged_changes.json").write_text(json.dumps(v), encoding="utf-8")
    log = []
    assert CFF.job(p, lambda *a: log.append(a)) is None
    side({CFF.KEY: {"video/a.mp4": "a", "video/b.mp4": 3}})
    assert CFF.job(p, lambda *a: log.append(a)).names == ["a"]
    side({CFF.KEY: {}})
    assert CFF.job(p, lambda *a: log.append(a)).names == []         # take the card's list off


# ---- the Video tab -------------------------------------------------------------------------------------
INTRO, LOOP, CORNER = "video/battle_intro.mp4", "video/battle_loop.mp4", "video/tv_in_the_corner.mp4"


@pytest.fixture
def tab(tmp_path, project, monkeypatch):  # noqa: F811
    """The tab on a project whose card's program can show one clip whole; yields ``(harness, set the card's list)``."""
    rels = sorted("video/" + f for f in os.listdir(os.path.join(project, "video")) if f.endswith(".mp4"))
    name_of = {r: os.path.basename(r)[:-4] for r in rels}
    on = []
    monkeypatch.setattr(clip_modes, "read_card", lambda card, rows, cancel=None: clip_modes.CardClips(
        card=card, game="godzilla_le", version="1.17.0", name_of=dict(name_of), full_frame=list(on)))
    with web_app(tmp_path, mfr="stern") as w:
        yield w, on, project


def _ready(w, folder):
    _scan(w, folder)
    _wait(w, lambda st: _row(st, INTRO).get("ff") is not None and _row(st, INTRO)["rw"])


def _side(project):  # noqa: F811
    with open(os.path.join(project, ".staged_changes.json"), encoding="utf-8") as f:
        return json.load(f).get(CFF.KEY)


def test_the_tick_undo_and_reopen(tab):
    w, _on, folder = tab
    _ready(w, folder)

    def ff(rel):
        return _row(w.state("video"), rel).get("ff")
    assert ff(INTRO) is False and ff(CORNER) is None                # its own player: nothing to tick
    assert w.call("video.set_full_clips", [CORNER], True) is False
    assert w.call("video.set_full_clips", [INTRO], True) is True
    assert ff(INTRO) is True and _side(folder) == {INTRO: "battle_intro"}
    assert _row(w.state("video"), INTRO)["rw"] == "1360×768"        # shown 1:1 now, so it goes on at that
    assert round(player_zooms(folder)["battle_intro"][2], 2) == 1.0
    assert w.call("video.undo") is True
    assert ff(INTRO) is False and _side(folder) is None
    assert w.call("video.undo", True) is True
    assert ff(INTRO) is True and _side(folder) == {INTRO: "battle_intro"}
    info = w.call("video.row_menu", [INTRO])
    assert info["ff"] == {"on": False, "label": "Use the game's zoom"}
    assert w.call("video.row_menu", [CORNER])["ff"] is None
    # every clip at once: the one tick stays, greyed under it
    assert w.call("video.set_full_frame", True) is True
    assert _row(w.state("video"), INTRO)["ff_all"] is True
    assert w.call("video.set_full_clips", [INTRO], False) is False
    assert w.call("video.set_full_frame", False) is True
    assert w.call("video.set_full_clips", [INTRO], False) is True
    assert _side(folder) == {}                                      # an earlier Write's list comes off


def test_a_card_with_a_list_starts_ticked(tab):
    w, on, folder = tab
    on.append("battle_intro")
    _ready(w, folder)
    assert _row(w.state("video"), INTRO)["ff"] is True and _side(folder) is None
    assert w.call("video.set_full_clips", [INTRO], False) is True
    assert _side(folder) == {}
    assert w.call("video.undo") is True
    assert _side(folder) is None and _row(w.state("video"), INTRO)["ff"] is True


def test_the_zoom_list(tab, tmp_path, monkeypatch):
    from pinball_decryptor.plugins.stern import clip_zoom_list as ZL
    w, _on, folder = tab
    data = str(tmp_path / "z.xz")
    ZL.save({"godzilla_le 1.17.0": {"battle_intro": [["Battles", "LetterboxCrop", 0], ["Main play", None, 1]]}}, data)
    monkeypatch.setattr(ZL, "DATA_PATH", data)
    _ready(w, folder)
    assert w.call("video.set_full_clips", [INTRO], True) is True
    out = str(tmp_path / "out.csv")
    w.answers.append(out)
    assert w.call("video.export_zooms") is True
    with open(out, newline="", encoding="utf-8-sig") as f:
        rows = list(csv.DictReader(f))
    mine = [r for r in rows if r["Clip"] == "battle_intro"]
    assert [(r["Part of the game"], r["View"], r["Zoom"], r["Zoom with your settings"], r["Full frame"])
            for r in mine] == [("Battles", "LetterboxCrop", "1.32", "1.00", "Yes"),
                               ("Main play", "", "Not known", "1.00", "Yes")]
    assert {r["Clip"] for r in rows} == {os.path.basename(f)[:-4] for f in os.listdir(os.path.join(folder, "video"))
                                         if f.endswith(".mp4")}


def test_what_the_write_page_says(tmp_path, project, manufacturers_by_key):  # noqa: F811
    stern = manufacturers_by_key["stern"]
    assert write_scan.full_frame_rows(stern, project) == []
    path = os.path.join(project, ".staged_changes.json")
    for v, words in (({INTRO: "battle_intro"}, "1 shown at full frame"), ({}, "all with the game's own zoom")):
        with open(path, "w", encoding="utf-8") as f:
            json.dump({CFF.KEY: v}, f)
        (row,) = write_scan.full_frame_rows(stern, project)
        assert row[0].endswith(words) and row[2] == write_scan.PENDING_FULL_FRAME
    assert scene_edit.load(project) == {} and full_frame.state(project)["on"] is False

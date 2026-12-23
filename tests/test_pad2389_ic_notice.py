"""PAD-2389: the machine says at power-up that Insider Connected is off, and why."""
import ctypes
import os
import re
import shutil
import subprocess
import sys

import pytest

from pinball_decryptor.core import ic_notice as N
from pinball_decryptor.plugins.stern import gfx_set, ic_notice as ICN
from pinball_decryptor.plugins.stern import mode_write as MW

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RT = os.path.join(ROOT, "tools", "spike2_emu", "modes", "sdk", "pad_mode_runtime.c")


def _rt():
    with open(RT, encoding="utf-8") as f:
        return f.read()


def _plan(**kw):
    return MW.ModePlan(project="", profile=None, port="", build=None, **kw)


def _cfg(result):
    with open(result.icnotice_file, encoding="utf-8") as f:
        return f.read().splitlines()


def test_each_notice_says_what_is_off_and_why():
    all_of = N.notices([N.MODES, N.RECORDS], coop=True)
    assert set(all_of) == {N.EVERY, N.OFFLINE}
    assert all_of[N.EVERY][-1][1] == "Why: added game modes, custom high scores, co-op play."
    coop = N.notices([], coop=True)
    assert set(coop) == {N.ROW, N.GAME, N.OFFLINE}
    assert "set CO-OP PLAY to Off" in coop[N.ROW][-1][1]
    assert "Standard games still count" in coop[N.GAME][2][1]
    for rows in list(all_of.values()) + list(coop.values()):
        assert (rows[0][0], rows[-1][0]) == (N.TITLE, N.WHY) and {k for k, _w in rows[1:-1]} == {N.TEXT}
        assert rows[-1][1].startswith("Why: ")


def test_wrap_keeps_every_word_and_the_width():
    words = "This game's software was modified. You can still log in"
    lines = N.wrap(words, 20, len)
    assert " ".join(lines) == words and max(map(len, lines)) <= 20
    assert N.wrap("", 20, len) == []


def test_nothing_to_say_writes_nothing(tmp_path):
    r = ICN.into(_plan(wifiqr_file="wifiqr.cfg"), str(tmp_path))
    assert r.icnotice_file == "" and not os.listdir(tmp_path)


def test_a_flipper_codes_set_alone_is_no_reason(tmp_path):
    a = tmp_path / "attract.cfg"
    a.write_text("code L R L\nonly\n")
    assert ICN.reasons(_plan(attract_file=str(a))) == []
    a.write_text("item 3 clip\n")
    assert ICN.reasons(_plan(attract_file=str(a))) == [N.ATTRACT]


def test_the_file_fits_the_runtime(tmp_path):
    r = ICN.into(_plan(mode_names=["X"], records_file="r", coop_file="c"), str(tmp_path), dex=True)
    lines = _cfg(r)
    assert "only" not in lines and "gfx icnotice.padgfx" in lines
    body = [ln for ln in lines if ln.split(" ")[0] in ("every", "row", "game", "offline")]
    assert len(body) <= int(re.search(r"#define ICN_LINES\s+(\d+)", _rt()).group(1))
    assert len("\n".join(lines)) < 8191
    font = gfx_set.read(open(r.icnotice_gfx, "rb").read())["fonts"][0]
    for ln in body:
        _when, kind, words = ln.split(" ", 2)
        k = ICN.SIZES[kind] / font["size"]
        assert all(ord(c) in font["glyphs"] for c in words)
        assert sum(font["glyphs"][ord(c)][6] for c in words) * k <= ICN.WIDTH + 1, words


def test_offline_alone_is_an_only_card(tmp_path):
    r = ICN.into(_plan(), str(tmp_path), offline=True, only=True)
    lines = _cfg(r)
    assert "only" in lines and any(ln == "offline title " + N.TITLE_OFFLINE for ln in lines)
    assert not any(ln.startswith(("every ", "row ", "game ")) for ln in lines)


def test_the_payload_and_the_installer_take_both_files(tmp_path):
    sys.path.insert(0, os.path.join(ROOT, "tools", "spike2_emu"))
    import mode_install as MI
    r = ICN.into(_plan(), str(tmp_path / "s"), offline=True, only=True)
    port = tmp_path / "game.port"
    port.write_text("x")
    r.port = str(port)
    p = MW.p2_payload(r, str(tmp_path / "out"))
    names = {os.path.basename(x) for x in p["extras"]}
    assert {ICN.CFG_NAME, ICN.GFX_NAME} <= names <= {n for n, _m in MI.EXTRA_FILES}
    assert ICN.CFG_NAME in MI.STANDALONE_FILES and ICN.GFX_NAME not in MI.STANDALONE_FILES


def test_the_words_of_the_file_are_the_runtimes():
    rt = _rt()
    assert '"/usr/local/padmode/%s"' % ICN.CFG_NAME in rt
    for when in (N.EVERY, N.ROW, N.GAME, N.OFFLINE):
        assert '"%s "' % when in rt
    from pinball_decryptor.core import offline_insider
    assert '#define ICN_AGENT  "%s"' % (
        offline_insider.BIN if offline_insider.BIN.startswith("/") else "/" + offline_insider.BIN) in rt


@pytest.mark.skipif(not shutil.which("gcc"), reason="needs gcc")
def test_which_notice_the_runtime_picks(tmp_path):
    src = re.search(r"static int icn_pick\(.*?\n}\n", _rt(), re.S).group(0)
    c = tmp_path / "p.c"
    c.write_text("enum { ICN_NONE, ICN_EVERY, ICN_ROW, ICN_GAME, ICN_OFFLINE };\n"
                 + src.replace("static int", "int", 1))
    so = tmp_path / ("p.dll" if os.name == "nt" else "p.so")
    if subprocess.run(["gcc", "-shared", "-fPIC", "-o", str(so), str(c)]).returncode:
        pytest.skip("gcc cannot build here")
    try:
        pick = ctypes.CDLL(str(so)).icn_pick
    except OSError:
        pytest.skip("a gcc for another machine")
    # offline, gated, practice, row, row_holds, per_game
    assert pick(0, 1, 0, 0, 0, 0) == 1           # modes
    assert pick(0, 1, 0, 1, 1, 0) == 2           # co-op play with its row on
    assert pick(0, 1, 0, 1, 0, 0) == 0           # ... and Off: scores are sent
    assert pick(0, 1, 0, 0, 0, 1) == 3           # co-op play with no row
    assert pick(0, 0, 0, 0, 0, 0) == 0           # the gate never went in
    assert pick(0, -1, 0, 0, 0, 1) == 0          # a flipper code's set alone
    assert pick(0, 1, 1, 0, 0, 0) == 0           # PRACTICE MODE alone
    assert pick(1, 1, 0, 0, 0, 0) == 4           # Offline Insider says it for both


@pytest.mark.skipif(not shutil.which("gcc"), reason="needs gcc")
def test_only_time_on_the_glass_counts(tmp_path):
    """A card that loads for 15 s without showing a frame must not use the notice up (the built cards on the rig did)."""
    rt = _rt()
    c = tmp_path / "s.c"
    c.write_text("static struct { unsigned drawn; unsigned long last, seen; } icn;\n"
                 + re.search(r"#define ICN_FRAME_MS \d+ul", rt).group(0) + "\n"
                 + re.search(r"static void icn_seen\(.*?\n}\n", rt, re.S).group(0)
                 + "unsigned long tick(unsigned d, unsigned long t) { icn_seen(d, t); return icn.seen; }\n")
    so = tmp_path / ("s.dll" if os.name == "nt" else "s.so")
    if subprocess.run(["gcc", "-shared", "-fPIC", "-o", str(so), str(c)]).returncode:
        pytest.skip("gcc cannot build here")
    try:
        tick = ctypes.CDLL(str(so)).tick
    except OSError:
        pytest.skip("a gcc for another machine")
    tick.argtypes, tick.restype = [ctypes.c_uint, ctypes.c_ulong], ctypes.c_ulong
    for t in range(0, 15000, 5):
        assert tick(0, t) == 0                   # the game ticks, no frame yet
    assert tick(1, 15000) == 250                 # the first frame after a stall
    for t in range(15005, 25001, 5):             # 10 s at 25 frames a second, 8 ticks to a frame
        seen = tick(1 + (t - 15000) // 40, t)
    assert seen == 250 + 10000
    assert "icn.seen >= ICN_MS" in _rt()

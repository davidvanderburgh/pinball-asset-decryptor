"""PAD-2133: saved progress on the Spooky runtimes.

A blocks variable whose reset is "saved" (each player's) or "saved_all" (everyone's) is kept over games and power
cycles in pad_saved.progress beside pad_settings.cfg (tools/jjp_emu/padsaved.h's format), on P-ROC
(padblocks_proc.py / padmodes_proc.py), Unity (PadBlocks.cs / PadModes.cs, in prebuilt/<title>/PadModes.dll) and
Godot (pad_blocks.gd / pad_modes.gd).  A Saved Progress row (Keep / Clear, Clear by default) wipes it.  pinHeck's
board has no file system: there a saved variable is kept until power-off, and the build says so.
JJP and Pinball Brothers are pinned by tests/test_pad2133_saved_progress.py.
"""
import importlib.util
import os
import re

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MODES = os.path.join(ROOT, "tools", "spooky_emu", "modes")
PROC = os.path.join(MODES, "proc", "padmodes_proc.py")
PBK_PY = os.path.join(MODES, "proc", "padblocks_proc.py")
UNITY = os.path.join(MODES, "unity")
GODOT = os.path.join(MODES, "godot")
TITLES = ("scooby_doo", "beetlejuice", "halloween_78", "ultraman", "texas_chainsaw", "evil_dead")

LIFETIME = {"format": 1,
            "vars": [{"name": "drains", "reset": "saved"}, {"name": "total", "reset": "saved_all"},
                     {"name": "this run", "reset": "mode"}],
            "scripts": [{"hat": {"kind": "ball_end"}, "do": [
                {"op": "change", "var": "total", "by": {"k": "num", "v": 1}}]}]}
BLK = "bvars 2 3 0\nbsave 0 1_life:drains\nbsave 1 1_life:total\n"


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _src(*p):
    with open(os.path.join(*p), encoding="utf-8") as f:
        return f.read().replace("\r\n", "\n")


@pytest.fixture(scope="module")
def mk():
    return _load("pad_mkspkmodes_t2133", os.path.join(MODES, "mkspkmodes.py"))


@pytest.fixture(scope="module")
def pbk():
    return _load("pad_padblocks_proc_t2133", PBK_PY)


@pytest.fixture
def rename(monkeypatch):
    """The runtime renames over the old file (Linux); Windows' os.rename will not, so os.replace here."""
    monkeypatch.setattr(os, "rename", os.replace)


# ============================================================================ the compiler
@pytest.mark.parametrize("label", ["rick_and_morty-2022.09.02", "scooby_doo-2025.12.01.09",
                                   "legends_of_tera-2025.10.08"])
def test_saved_engines_get_resets_and_keys(mk, label):
    port = mk.load_port(label)
    lines = mk.spk().blk_lines(LIFETIME, port, "1_life")
    assert "bvars 2 3 0" in lines
    assert "bsave 0 1_life:drains" in lines and "bsave 1 1_life:total" in lines
    assert mk.spk().notes(LIFETIME, port) == []
    assert mk.saved_lines([{"_blocks": LIFETIME}], port) == ["saved = 1"]
    assert mk.saved_lines([{"_blocks": {"vars": [{"name": "a", "reset": "kept"}]}}], port) == []


@pytest.mark.parametrize("label", ["jetsons-V004", "dominos-V006", "rob_zombie-V026"])
def test_pinheck_keeps_them_as_kept_and_says_so(mk, label):
    port = mk.load_port(label)
    lines = mk.spk().blk_lines(LIFETIME, port, "1_life")
    assert "bvars 1 1 0" in lines and not [x for x in lines if x.startswith("bsave")]
    note = mk.spk().notes(LIFETIME, port)
    assert len(note) == 1 and "only until the machine is switched off" in note[0]
    assert mk.saved_lines([{"_blocks": LIFETIME}], port) == []


def test_mode_slug_and_title_cfg(mk, tmp_path):
    assert mk.spk().mode_slug("modes/1_spin.mode") == "1_spin"
    port = mk.load_port("scooby_doo-2025.12.01.09")
    (tmp_path / "title.cfg").write_text("saved = 1\nhandicap = on\n")
    text = mk.title_cfg_text(str(tmp_path), port, [{"_blocks": LIFETIME}])
    assert text.count("saved = 1") == 1 and "handicap = on" in text
    assert "saved = 1" not in mk.title_cfg_text(str(tmp_path), port, [])


# ============================================================================ P-ROC: the store
def test_store_round_trip_and_log_lines(pbk, tmp_path, rename):
    logs = []
    p = str(tmp_path / "pad_saved.progress")
    st = pbk.SavedStore(logs.append)
    assert st.load(p) == -1 and logs[-1] == "saved progress: nothing saved yet (%s)" % p
    st.put("1_life:total", 0, 7, now=100.0)
    st.put("1_life:drains", 2, -3, now=100.5)
    st.tick(now=101.0)
    assert not os.path.exists(p)                         # 2 s after the first change
    st.tick(now=102.0)
    assert logs[-1] == "saved progress: written (2 values, changed)"
    with open(p, "rb") as f:
        assert f.read() == b"m 1_life:total 7\np2 1_life:drains -3\n"
    st.put("1_life:total", 0, 8, now=103.0)              # a changed line moves to the end
    assert st.lines == ["p2 1_life:drains -3", "m 1_life:total 8"]
    st2 = pbk.SavedStore(logs.append)
    assert st2.load(p) == 2 and logs[-1] == "saved progress: 2 values read from %s" % p
    assert st2.get("1_life:drains", 2) == -3 and st2.get("1_life:drains", 1, 5) == 5
    assert st2.get("1_life:total", 0) == 7
    assert not pbk.SavedStore.key_ok("x" * 48) and pbk.SavedStore.key_ok("x" * 47)
    assert not pbk.SavedStore.key_ok("a b") and not pbk.SavedStore.key_ok("")
    g = st2.stamp()
    st2.clear("SAVED PROGRESS read Clear")
    assert st2.stamp() == g + 1 and logs[-1] == "saved progress: written (0 values, SAVED PROGRESS read Clear)"
    with open(p, "rb") as f:
        assert f.read() == b""


def test_store_evicts_the_oldest_at_16k(pbk, tmp_path, rename):
    st = pbk.SavedStore()
    st.load(str(tmp_path / "pad_saved.progress"))
    for i in range(2000):
        st.put("k:%04d" % i, 1, i, now=0.0)
    assert st.size() <= pbk.SavedStore.MAX
    assert st.get("k:1999", 1) == 1999 and st.get("k:0000", 1, -1) == -1
    first = st.lines[0]
    st.flush("changed")
    assert os.path.getsize(st.path) == st.size() <= 16384
    st.put(first.split()[1], 1, 99999, now=0.0)          # the oldest, changed: now the newest
    assert st.lines[-1] == "%s %s 99999" % tuple(first.split()[:2])


# ============================================================================ P-ROC: the blocks keep them
class _Host(object):
    def __init__(self):
        self.logs = []

    def log(self, msg):
        self.logs.append(msg)


def _player(pbk, st):
    prog = pbk.Program(BLK, "Life")
    assert prog.reset == [2, 3, 0] and prog.kept == [True, True, False]
    assert prog.skey == {0: "1_life:drains", 1: "1_life:total"}
    pl = pbk.Player(_Host(), [{"name": "Life", "blocks": prog}])
    pl.store = st
    return pl, prog


def test_bsave_wants_a_key(pbk):
    with pytest.raises(pbk.BadProgram):
        pbk.Program("bvars 2\nbsave 0\n")
    with pytest.raises(pbk.BadProgram):
        pbk.Program("bvars 2\nbsave 0 a b c\n")


def test_each_players_and_everyones(pbk, tmp_path, rename):
    st = pbk.SavedStore()
    st.load(str(tmp_path / "pad_saved.progress"))
    pl, b = _player(pbk, st)
    pl.saved(1)                                          # player 1 up
    assert pl.host.logs == ["modes: Life: saved progress of player 1 read"]
    b.var = [3, 10, 4]
    pl.saved(2)                                          # player 2 up: player 1's put, player 2's read
    assert st.get("1_life:drains", 1) == 3 and st.get("1_life:total", 0) == 10
    assert b.var == [0, 10, 4]
    b.var = [5, 11, 4]
    pl.saved(1)
    assert b.var == [3, 11, 4] and st.get("1_life:drains", 2) == 5
    b.clear_game()                                       # a new game: read again
    pl.saved(1)
    assert b.var == [3, 11, 0]
    pl.saved(0)                                          # no one up: everyone's only
    assert b.var == [0, 11, 0]
    st.clear("SAVED PROGRESS read Clear")                # a Clear: read again, all gone
    pl.saved(0)
    assert b.var == [0, 0, 0]


# ============================================================================ P-ROC: the row
@pytest.fixture
def pm(tmp_path, monkeypatch, rename):
    monkeypatch.setenv("PAD_MODES_LOG", str(tmp_path / "padmodes.log"))
    mod = _load("pad_proc_t2133", PROC)
    cfg = tmp_path / "config"
    cfg.mkdir()
    mod.LEVELS["path"] = str(cfg / mod.SETTINGS_FILE)
    return mod


def _log(tmp_path):
    return (tmp_path / "padmodes.log").read_text()


def test_the_row_reads_clear_then_keep(pm, pbk, tmp_path):
    assert len(pm.SV_HELP) <= 63 and pm.SV_HELP == "Clear wipes saved mode progress. Clear by default."
    prog = pm.PBK.Program(BLK, "Life")
    pm.load_saved({}, [{"name": "Life", "blocks": prog}])
    assert pm.SAVED["on"]
    path = str(tmp_path / "config" / pm.SV_FILE)
    log = _log(tmp_path)
    assert "saved progress: nothing saved yet (%s)" % path in log
    assert "saved progress: cleared (SAVED PROGRESS read Clear, boot); the row is Keep again" in log
    assert pm.SAVED["row"] == 0
    with open(pm.LEVELS["path"]) as f:
        assert "saved_progress = keep\n" in f.read()
    assert [r for r in pm.page_rows() if r[0] == "Saved Progress"][0][1:3] == (["Keep", "Clear"], 0)
    st = pm.SAVED["store"]
    st.put("1_life:total", 0, 4)
    st.flush("changed")
    pm.saved_check("a game start")                       # Keep: nothing happens
    assert st.get("1_life:total", 0) == 4
    pm.load_saved({}, [{"name": "Life", "blocks": prog}])   # a boot on Keep reads the store
    assert pm.SAVED["row"] == 0 and pm.SAVED["store"].get("1_life:total", 0) == 4
    assert "saved progress: 1 values read from %s" % path in _log(tmp_path)
    [r for r in pm.page_rows() if r[0] == "Saved Progress"][0][3](1)
    pm.saved_check("a game start")
    assert pm.SAVED["row"] == 0 and pm.SAVED["store"].get("1_life:total", 0, -1) == -1
    assert "saved progress: cleared (SAVED PROGRESS read Clear, a game start); the row is Keep again" in _log(tmp_path)


def test_no_saved_variable_no_row(pm):
    pm.load_saved({}, [{"name": "A", "blocks": pm.PBK.Program("bvars 1 0\n", "A")}])
    assert not pm.SAVED["on"] and not [r for r in pm.page_rows() if r[0] == "Saved Progress"]
    pm.load_saved({"saved": "1"}, [])
    assert pm.SAVED["on"]


# ============================================================================ Unity and Godot: the source
def test_unity_and_godot_sources():
    cs = _src(UNITY, "PadModes.cs")
    bcs = _src(UNITY, "PadBlocks.cs")
    gd = _src(GODOT, "pad_modes.gd")
    bgd = _src(GODOT, "pad_blocks.gd")
    help_ = "Clear wipes saved mode progress. Clear by default."
    for s in (cs, gd):
        assert help_ in s and '"Saved Progress"' in s and "saved_progress" in s and "pad_saved.progress" in s
    for s in (bcs, bgd):
        assert "bsave" in s and "MAX" in s.upper() and "16384" in s
        assert "saved progress: nothing saved yet (" in s and " values read from " in s
        assert "saved progress: written (" in s
        assert "saved progress of player " in s
    for s in (cs, gd):
        assert "saved progress: cleared (SAVED PROGRESS read Clear, " in s and "); the row is Keep again" in s
    assert 'SavedCheck("a game start")' in cs and 'sv_check("a game start")' in gd
    assert re.search(r'SavedCheck\("boot"\)', cs) and 'sv_check("boot")' in gd


@pytest.mark.parametrize("title", TITLES)
def test_every_dll_carries_saved_progress(title):
    with open(os.path.join(UNITY, "prebuilt", title, "PadModes.dll"), "rb") as f:
        dll = f.read()
    assert dll[:2] == b"MZ"
    for s in ("pad_saved.progress", "Saved Progress", "Clear wipes saved mode progress. Clear by default.",
              "saved_progress", "bsave"):
        assert s.encode("utf-16-le") in dll, (title, s)


def test_unity_loads_without_a_levels_row():
    # no levels row = no save path; Mono's GetDirectoryName("") throws, which stopped the runtime loading (rig, H78)
    cs = _src(UNITY, "PadModes.cs")
    assert 'Path.GetDirectoryName(PadLevels.SavePath ?? "")' not in cs
    assert 'string.IsNullOrEmpty(sp) ? "."' in cs

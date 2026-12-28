"""PAD-2591: the makers whose game is a PC program start from their saved boot
after an edit (core/box_warm.py, tools/xbox_emu/boxwarm.py).

The rules and the scripts' own halves run here; no game is started.
"""
import importlib.util
import os
import re
import struct
import sys
from types import SimpleNamespace

import pytest

from pinball_decryptor.core import boot_steps, box_warm, warm_start

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MAKERS = ("ap", "bof", "dp", "pb", "pedretti", "spooky")
linux = pytest.mark.skipif(not sys.platform.startswith("linux"), reason="the rig's scripts run on Linux")


def _text(*parts):
    with open(os.path.join(REPO, *parts), encoding="utf-8") as f:
        return f.read()


def _script(monkeypatch, *parts):
    path = os.path.join(REPO, *parts)
    monkeypatch.syspath_prepend(os.path.dirname(path))
    spec = importlib.util.spec_from_file_location("pad2591_" + os.path.basename(path)[:-3], path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


# -- who it is for ----------------------------------------------------------
def test_offered_for_the_six_makers_and_not_jjp():
    assert sorted(box_warm.RIGS) == sorted(MAKERS)
    assert all(box_warm.offered(SimpleNamespace(key=k)) for k in MAKERS)
    assert not box_warm.offered(SimpleNamespace(key="jjp"))


def test_the_matrix_ticks_them_and_says_why_jjp_cannot(monkeypatch):
    monkeypatch.syspath_prepend(os.path.join(REPO, "scripts"))
    import parity
    row = "Emulator starts without a boot after an edit"
    why = [c[2] for c in parity.CANT if c[0] == row and "JJP" in c[1]]
    assert len(why) == 1 and "debugger" in why[0]
    assert all(parity._warm_start(SimpleNamespace(key=k)) for k in MAKERS)


# -- files ------------------------------------------------------------------
def _files(read=(), **new):
    names = {"game.x86_64": "a", "art/late.png": "b", "art/early.png": "c", "snd/a.ogg": "d", "clip.webm": "e"}
    names.update({k.replace("__", "/").replace("_dot_", "."): v for k, v in new.items()})
    return {n: warm_start.File(box_warm.kind(n, n in read), 4, d, box_warm.what(n), d) for n, d in names.items()}


FACTS, SETTINGS = {"tools": ["1", "the emulator itself changed"]}, {"adjustments": "x"}


def _decide(new, facts=FACTS, settings=SETTINGS):
    read = ("game.x86_64", "art/early.png")
    record = warm_start.make_record(FACTS, _files(read), SETTINGS)
    return warm_start.decide(record, facts, _files(read, **new), settings)


@pytest.mark.parametrize("new, load, words", [
    ({}, True, "nothing changed"),
    ({"art__late_dot_png": "B"}, True, "only pictures changed"),
    ({"snd__a_dot_ogg": "D"}, True, "only sounds changed"),
    ({"clip_dot_webm": "E"}, True, "only videos changed"),
    ({"art__early_dot_png": "C"}, False, "a picture changed"),
    ({"game_dot_x86_64": "A"}, False, "a game file changed"),
])
def test_only_media_the_boot_never_opened_may_change(new, load, words):
    got = _decide(new)
    assert got.load is load and words in got.reason


def test_settings_and_scripts_boot():
    assert "setting" in _decide({}, settings={"adjustments": "y"}).reason
    assert _decide({}, facts={"tools": ["2", "the emulator itself changed"]}).reason == "the emulator itself changed"


def test_a_picture_the_rig_cannot_replace_is_frozen():
    assert box_warm.kind("a.png", False, replaceable=False) == warm_start.FROZEN
    assert box_warm.kind("no_ending", False) == warm_start.FROZEN


@pytest.mark.parametrize("path, skipped", [
    ("data/audits.json", True), ("Audit_log.dat", True), ("logs/today.txt", True), ("run.log.3", True),
    ("adjustments.json", False), ("highscores.dat", False), ("dialog.cfg", False), ("catalogue.json", False),
])
def test_only_counters_and_logs_are_no_setting(path, skipped):
    assert box_warm.noise(path) is skipped


def test_another_game_is_not_this_one():
    assert box_warm.same_game(["a", "b", "c"], ["a", "b", "d"])
    assert not box_warm.same_game(["a", "b", "c"], ["x", "y", "c"])
    assert not box_warm.same_game([], [])


# -- Pinball Brothers' one settings file --------------------------------------
def _elf(symbols):
    names, table = b"\0", b"\0" * 24
    for n, at in symbols.items():
        table += struct.pack("<IBBHQQ", len(names), 1, 0, 1, at, 8)
        names += n + b"\0"
    sec = struct.Struct("<IIQQQQIIQQ")
    body = 64
    heads = body + len(table) + len(names)
    head = bytearray(64)
    head[:5] = b"\x7fELF\2"
    struct.pack_into("<Q", head, 0x28, heads)
    struct.pack_into("<HH", head, 0x3a, 64, 3)
    return (bytes(head) + table + names + bytes(64)
            + sec.pack(0, 2, 0, 0, body, len(table), 2, 0, 8, 24)
            + sec.pack(0, 3, 0, 0, body + len(table), len(names), 0, 0, 1, 0))


def _nvr(audits=b"\1" * 8, scores=b"\2" * 8, written=1):
    line = struct.Struct("<IIQQQ")
    top = line.pack(1, 8, 0x1000, 8, written) + line.pack(2, 8, 0x2000, 8, 5)
    return top.ljust(0x1000, b"\0") + audits.ljust(0x1000, b"\0") + scores.ljust(0x1000, b"\0")


def test_an_nvr_differs_by_its_settings_not_by_its_counters():
    found = box_warm.symbols(_elf({b"feature_audit_memory": 0x1000, b"high_scores": 0x2000}), box_warm.NVR_COUNTERS)
    assert found == {0x1000: b"feature_audit_memory"}
    plain = box_warm.nvr_settings(_nvr(), found)
    assert plain == box_warm.nvr_settings(_nvr(audits=b"\7" * 8, written=99), found)
    assert plain != box_warm.nvr_settings(_nvr(scores=b"\7" * 8), found)
    # a program whose names are gone: everything counts
    assert box_warm.symbols(b"not a program", box_warm.NVR_COUNTERS) == {}
    assert box_warm.nvr_settings(_nvr(), {}) == _nvr()


# -- options and presses ------------------------------------------------------
def test_the_apps_own_start_is_an_ordinary_one():
    facts, special = box_warm.options({"PAD_SAVES": "1", "PAD_WARM": "1", "PAD_SLOT": "2", "PAD_AUDIO": "1",
                                       "PAD_HIDDEN": "1", "PAD_LABEL": "x", "HOME": "/root"})
    assert (facts, special) == ({}, "")


@pytest.mark.parametrize("name, value", [
    ("PADMODES_DIR", "/var/tmp/m"), ("AP_OVERLAY", "/var/tmp/o"), ("SPK_ANYTHING", "/mnt/c/x")])
def test_a_run_made_of_more_than_the_build_boots(name, value):
    assert box_warm.options({name: value})[1] == name


def test_an_option_of_the_game_is_a_fact():
    assert box_warm.options({"DP_PLAYERS": "2"}) == ({"DP_PLAYERS": "2"}, "")


@pytest.mark.parametrize("rig, line, press", [
    ("ap", "12.1 sw: start", True), ("ap", "12.1 sw: drain", False),
    ("spooky", "switch 14 (Start) on", True), ("spooky", "switch 14 (Start) off", False),
    ("bof", "SW 14 -> active (ctl)", True), ("dp", "switch 14 (Start) on", False)])
def test_a_press_is_seen_in_the_rigs_log(rig, line, press):
    assert bool(box_warm.presses(rig, "first\n" + line + "\n")) is press


@pytest.mark.parametrize("script", [("dp_emu", "dpctl.py"), ("cgc_emu", "cgcboard.py"),
                                    ("spooky_emu", "proc", "sppctl.py")])
def test_the_other_rigs_mark_a_press(script):
    src = _text("tools", *script)
    body = src[src.index("def note_press"):].split("\n\n\n")[0]
    assert '"pressed"' in body and "PAD_BOX_BOOT" in body
    assert src.count("note_press()") >= 2            # its definition, and a call


# -- the steps ----------------------------------------------------------------
def test_the_steps_show_the_saved_boot_and_go_back_when_it_fails():
    b = boot_steps.LineBoot()
    b.line("Starting from the saved boot: only pictures changed.")
    assert b.kind == boot_steps.FROM_SAVED
    b.line("Booting: the saved boot would not load.")
    assert b.kind != boot_steps.FROM_SAVED


# -- the scripts ---------------------------------------------------------------
def test_predator_always_boots():
    box = _text("tools", "xbox_emu", "box.sh")
    off = box.index('[ "$R_RIG" != pb ] || PAD_WARM=0')
    assert off < box.index("warm open")


def test_what_a_godot_game_loads_in_its_box_is_the_boxs_own_copy():
    """LD_PRELOAD splits at spaces: the app's own folder may have some, the box never does."""
    lib = _text("tools", "xbox_emu", "boxlib.sh")
    assert "PACK_PRE=$PAD_BOX/pad/tools/xbox_emu/boxgodot.so:" in lib


def test_the_scripts_have_linux_line_ends():
    for name in ("box.sh", "boxload.sh", "boxsave.sh", "boxinit.sh", "boxlib.sh", "boxwarm.py"):
        with open(os.path.join(REPO, "tools", "xbox_emu", name), "rb") as f:
            assert b"\r\n" not in f.read(), name


def test_an_edited_update_of_the_same_version_replaces_the_build(monkeypatch, tmp_path):
    prepare = _script(monkeypatch, "tools", "spooky_emu", "proc", "prepare.py")
    new, out = tmp_path / "new", tmp_path / "out"
    for d in (new, out):
        (d / "a").mkdir(parents=True)
        (d / "a" / "pic.png").write_bytes(b"one")
    for n in ("src", "src_key", "title", "used"):
        (out / n).write_text("mine")
    assert prepare.same_tree(str(new), str(out))
    (new / "a" / "pic.png").write_bytes(b"two")     # the same size
    assert not prepare.same_tree(str(new), str(out))
    (new / "a" / "pic.png").write_bytes(b"one")
    (new / "more.png").write_bytes(b"x")
    assert not prepare.same_tree(str(new), str(out))


@linux
def test_a_build_leaves_out_what_prepare_keeps_there(monkeypatch, tmp_path):
    boxwarm = _script(monkeypatch, "tools", "xbox_emu", "boxwarm.py")
    (tmp_path / "art").mkdir()
    (tmp_path / "art" / "a.png").write_bytes(b"x")
    (tmp_path / "src_key").write_text("k")
    b = boxwarm.Build(str(tmp_path))
    assert set(b.at) == {"art/a.png"} and set(b.own) == {"src_key"}


@linux
def test_the_table_of_a_godot_game_is_found_in_its_memory(monkeypatch, tmp_path):
    pytest.importorskip("numpy")
    boxwarm = _script(monkeypatch, "tools", "xbox_emu", "boxwarm.py")
    want = {"a": (0x5000, 10, b"A" * 16), "b": (0x6000, 11, b"B" * 16), "twice": (0x7000, 12, b"C" * 16)}
    page = bytearray(8192)
    for at, n in ((64, "a"), (4096, "b"), (256, "twice"), (512, "twice")):
        page[at:at + 32] = boxwarm.ENTRY.pack(*want[n])
    (tmp_path / "pages-1.img").write_bytes(page)
    got = boxwarm.find_entries(str(tmp_path), want)
    assert {n: list(v) for n, v in got.items()} == {"a": ["pages-1.img", 64], "b": ["pages-1.img", 4096]}


def test_the_help_and_the_tooltip_say_it():
    from pinball_decryptor.webui import help_content
    from pinball_decryptor.webui.box_saves import SAVES_TIP
    assert "next start skips the boot" in SAVES_TIP
    for tab in ("AP", "BoF", "DP", "PB", "Pedretti", "Spooky"):
        heads = [s[0] for s in help_content.HELP_CONTENT["Emulate " + tab]]
        assert heads[heads.index("Save states") + 1] == "Faster starts after an edit"
    pb = dict((h, b) for h, b, *_ in help_content.HELP_CONTENT["Emulate PB"])["Faster starts after an edit"]
    assert "Predator always boots" in " ".join(pb)
    assert not re.search(r"\bcriu\b|PAD_WARM", SAVES_TIP + help_content._BOX_WARM)

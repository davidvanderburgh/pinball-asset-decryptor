"""PAD-1677: video modes on the makers with no mode runtime of their own (docs/plans/video_mode_other_makers.md).

The runtime itself (tools/padvm/padvm_fast.so) is proved in the emulator (scripts/proof_pad1677_rig.py); here: what the
app writes for it, its budgets against the plan, and the checked-in object against its sources.
"""
import hashlib
import os
import re
import sys

import pytest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO, "scripts"))

from pinball_decryptor.core.video_mode import budgets as B  # noqa: E402
from pinball_decryptor.plugins.bof import video_modes as BV  # noqa: E402

PLAN = os.path.join(REPO, "docs", "plans", "video_mode_other_makers.md")


def _table():
    text = open(PLAN, encoding="utf-8").read()
    sec = text[text.index("## Budgets"):]
    return [[c.strip() for c in ln.strip().strip("|").split("|")] for ln in sec.splitlines() if ln.startswith("|")]


def test_budgets_match_the_plan():
    rows = _table()
    head = rows[0]

    def row(start):
        return next(r for r in rows if r[0].startswith(start))

    def mb(cell):
        return int(re.match(r"(\d+) MB", cell).group(1)) * B.MB

    assert B.OTHER_PLAN_COLUMN
    for key, col in B.OTHER_PLAN_COLUMN.items():
        i = head.index(col)
        m = B.machine(key)
        assert mb(row("Pictures in memory")[i]) == m["memory"], key
        assert row("Largest atlas")[i] == "%d x %d" % (m["atlas"], m["atlas"]), key
        assert mb(row("Card space")[i]) == m["card"], key
        assert row("Texel format")[i] == "RGBA8, %d bytes" % m["texel_bytes"], key
        assert int(row("Things alive at once")[i]) == m["things"], key
        assert int(row("Quads drawn a frame")[i]) == m["quads"], key
        calls = row("Draw calls a frame")[i]
        assert (0 if calls == "n/a" else int(calls)) == m["draw_calls"], key
        assert row("Atlases on the card")[i].split()[0] == {"raw": "raw", "zlib": "compressed"}[m["card_atlas"]], key


def test_every_machine_is_offered_in_the_editor():
    """The editor's machine list is budgets.ORDER: every machine with budgets, in the plan's or this ticket's table."""
    assert set(B.ORDER) == set(B.MACHINES)
    assert set(B.PLAN_COLUMN) | set(B.OTHER_PLAN_COLUMN) == set(B.MACHINES)
    assert B.MACHINES["bof"]["label"] == "Barrels of Fun"


def test_verdict_table_names_all_five_makers():
    text = open(PLAN, encoding="utf-8").read()
    sec = text[text.index("## Verdicts"):text.index("## Barrels of Fun")]
    for maker in ("Barrels of Fun", "Pinball Brothers", "Dutch Pinball", "American Pinball", "Spike 1"):
        assert maker in sec, maker


@pytest.mark.parametrize("title,want", [
    ("labyrinth", {"hide": "23", "hold": "39", "ends": "13 5", "block": "16", "screen": "0 0 1280 720 1280 1110"}),
    ("dune", {"hide": "9 20", "hold": "79", "ends": "13 5", "block": "38", "screen": "0 0 1280 720 1280 1110"}),
    ("winchester", {"hide": "9 22 20", "hold": "63", "ends": "13 5", "block": "8", "screen": "0 0 1366 768 3286 768"}),
])
def test_bof_title_lines(title, want):
    lines = dict(ln.split(" ", 1) for ln in BV.cfg_lines(title))
    for k, v in want.items():
        assert lines[k] == v, (title, k)
    assert lines["start"] == str(BV.START_MS)


def test_bof_buttons_are_each_titles_own():
    assert BV.buttons("labyrinth") == (15, 22, 20, "LAUNCH")      # no ACTION button: the launch button is Action
    assert BV.buttons("dune") == (8, 22, 10, "ACTION")
    assert BV.buttons("winchester") == (8, 21, 10, "ACTION")
    assert set(BV.titles()) >= {"labyrinth", "dune", "winchester"}


def test_machine_files_are_the_players_compile(tmp_path):
    """The pack is the one the app's player compiles (same fonts, seed 1), the sheets premultiplied at their size."""
    import vm_demo_art
    from PIL import Image
    from pinball_decryptor.core.video_mode import document as D
    from pinball_decryptor.core.video_mode import host_files as H
    from pinball_decryptor.plugins.stern import video_mode_build as VMB
    md = tmp_path / "night_harbour"
    md.mkdir()
    vm_demo_art.make_mode(str(md))
    doc = D.load(str(md / "video_mode.json"))
    out = tmp_path / "vm"
    r = BV.build(str(md), doc, str(out), "night_harbour", "labyrinth")
    comp, _ = VMB.compile_for_machine(str(md), doc)
    assert (out / "night_harbour.vmpack").read_bytes() == comp.pack
    cfg = (out / "night_harbour.vmcfg").read_text(encoding="utf-8").splitlines()
    assert "buttons 15 22 20" in cfg and "format 1" in cfg and "seed 1" in cfg
    pics = [ln.split() for ln in cfg if ln.startswith("pic ")]
    assert pics and len(pics) == r["pictures"]
    for _, n, fn, w, h, *rest in pics:
        assert (out / fn).stat().st_size == int(w) * int(h) * 4, fn
    # premultiplied: no colour above its alpha
    _, n, fn, w, h, *rest = pics[0]
    px = Image.frombytes("RGBA", (int(w), int(h)), (out / fn).read_bytes())
    assert all(max(p[:3]) <= p[3] for p in list(px.getdata())[::97])
    # a second build replaces the files, it never leaves stale ones
    (out / "night_harbour.a99.rgba").write_bytes(b"x")
    BV.build(str(md), doc, str(out), "night_harbour", "labyrinth")
    assert not (out / "night_harbour.a99.rgba").exists()
    assert H.names("night_harbour", str(out)) == sorted(r["files"])


def test_premultiply_maths():
    from PIL import Image
    from pinball_decryptor.core.video_mode import host_files as H
    im = Image.new("RGBA", (2, 1))
    im.putdata([(255, 128, 0, 128), (10, 20, 30, 255)])
    assert H.premultiplied(im) == bytes([128, 64, 0, 128, 10, 20, 30, 255])


@pytest.mark.parametrize("name,hooks", [
    ("fast", (b"glXSwapBuffers", b"eglSwapBuffers", b"dlsym", b"__read_chk", b"openat")),
    ("pbio", (b"SDL_RenderPresent", b"read", b"write", b"open64")),
    ("py", (b"select", b"PyRun_SimpleString", b"PyGILState_Ensure")),
])
def test_checked_in_runtime_is_built_from_its_sources(name, hooks):
    """tools/padvm/build.py stamps the sources' hash beside each object: a source changed without a rebuild fails."""
    import importlib.util
    d = os.path.join(REPO, "tools", "padvm")
    spec = importlib.util.spec_from_file_location("padvm_build", os.path.join(d, "build.py"))
    bld = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(bld)
    with open(os.path.join(d, "padvm_%s.so.sha" % name), encoding="utf-8") as f:
        assert f.read().strip() == bld.source_hash(name), "rebuild: python tools/padvm/build.py %s" % name
    so = open(os.path.join(d, "padvm_%s.so" % name), "rb").read()
    assert so[:4] == b"\x7fELF"
    for h in hooks:
        assert h in so, h
    # never a glibc newer than the machine's (2.33 Barrels of Fun, 2.30 Pinball Brothers)
    # (the versions it needs, from .gnu.version_r: a version named in a string, as dlvsym's, is not one)
    elffile = pytest.importorskip("elftools.elf.elffile")
    with open(os.path.join(d, "padvm_%s.so" % name), "rb") as f:
        vr = elffile.ELFFile(f).get_section_by_name(".gnu.version_r")
        needs = [a.name for _v, auxs in vr.iter_versions() for a in auxs]
    newest = max(int(v.split(".")[1]) for v in needs if v.startswith("GLIBC_2."))
    assert newest <= int(bld.RUNTIMES[name][1].split(".")[1]), needs


@pytest.mark.parametrize("title,want", [
    ("alien", {"buttons": (77, 78, 76, "LAUNCH"), "hide": "79 80", "hold": "36", "ends": "88 73", "start": "1000"}),
    ("abba", {"buttons": (16, 18, 3, "LAUNCH"), "hide": "17", "hold": "37", "ends": "15 10", "start": "1000"}),
    ("queen", {"buttons": (77, 78, 75, "START"), "hide": "79 80", "hold": "59", "ends": "88 73", "start": "0"}),
])
def test_pb_title_lines(title, want):
    from pinball_decryptor.plugins.pb import video_modes as PV
    assert PV.buttons(title) == want.pop("buttons")
    lines = dict(ln.split(" ", 1) for ln in PV.cfg_lines(title))
    for k, v in want.items():
        assert lines[k] == v, (title, k)


def test_pb_rig_preloads_both_programs():
    sh = open(os.path.join(REPO, "tools", "pbio_emu", "run_game.sh"), encoding="utf-8").read()
    assert "${VM_PIN}exec ./pinprog" in sh
    assert "LD_PRELOAD=${VM_VID}/usr/lib/pbioshim.so" in sh


def test_rig_preloads_the_runtime_in_front():
    """run_game.sh puts the runtime first (it wraps dlsym, so it must see the game's GL lookups first)."""
    sh = open(os.path.join(REPO, "tools", "bof_emu", "run_game.sh"), encoding="utf-8").read()
    assert 'LD_PRELOAD="$VM_PRE$MENU_PRE$BOF_RIG/bofhwshim.so"' in sh
    assert "PADVM_DIR=$BOF_RIG/vm" in sh


def test_dp_lines_are_the_games_own_names():
    from pinball_decryptor.plugins.dp import video_modes as DV
    assert DV.buttons() == ("flipperLwL", "flipperLwR", "launchButton", "LAUNCH")
    lines = dict(ln.split(" ", 1) for ln in DV.cfg_lines())
    assert lines == {"hide": "flipperUpR", "hold": "shooterLane", "ends": "tilt slamTilt", "block": "autoFire",
                     "start": "1000"}


def test_dp_folder_carries_the_runtime_and_the_engine(tmp_path):
    import vm_demo_art
    from pinball_decryptor.core.video_mode import document as D
    from pinball_decryptor.plugins.dp import video_modes as DV
    md = tmp_path / "night_harbour"
    md.mkdir()
    vm_demo_art.make_mode(str(md))
    out = tmp_path / "vm"
    r = DV.build(str(md), D.load(str(md / "video_mode.json")), str(out), "night_harbour")
    assert {"padvm_proc.py", "libpadvm.so", "night_harbour.vmpack", "night_harbour.vmcfg"} <= set(r["files"])
    cfg = (out / "night_harbour.vmcfg").read_text(encoding="utf-8").splitlines()
    assert "buttons flipperLwL flipperLwR launchButton" in cfg
    assert (out / "libpadvm.so").read_bytes()[:4] == b"\x7fELF"


def test_python_runtime_compiles():
    """padvm_proc.py runs in the game's own Python 2.7 (and must stay plain enough for 3 as well)."""
    src = open(os.path.join(REPO, "tools", "padvm", "padvm_proc.py"), encoding="utf-8").read()
    compile(src, "padvm_proc.py", "exec")
    assert not re.search(r"(?<![\w])[fF][\"']", src) and "nonlocal" not in src      # no f-strings: Python 2.7


def test_dp_rig_runs_the_door_in_front():
    sh = open(os.path.join(REPO, "tools", "dp_emu", "run_game.sh"), encoding="utf-8").read()
    assert 'LD_PRELOAD="$VM_PRE$DP_SHIM"' in sh and "PADVM_DIR=$DP_RIG/vm" in sh


def test_ap_lines_resolve_in_the_game():
    """One AP folder fits every title: each field names the games' alternatives, the runtime picks the one it has."""
    from pinball_decryptor.plugins.ap import video_modes as AV
    left, right, action, _ = AV.buttons()
    assert left.split("|")[0] == "flipperLwL" and right.split("|")[0] == "flipperLwR"
    assert action.split("|")[-1] == "startButton"                  # Houdini: a manual plunger, no Action button
    lines = dict(ln.split(" ", 1) for ln in AV.cfg_lines())
    assert lines["hold"].startswith("shooter|") and lines["block"].startswith("autoFire|")
    assert lines["ends"].split()[0] == "tilt" and lines["start"] == "1000"


def test_python_runtime_speaks_both_frameworks():
    src = open(os.path.join(REPO, "tools", "padvm", "padvm_proc.py"), encoding="utf-8").read()
    assert "def _install_procgame" in src and "sdl2_DisplayManager" in src     # American Pinball
    assert "dp.main" in src and "pygame.display.flip" in src                  # Dutch Pinball

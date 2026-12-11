"""PAD-2037: video modes on Pinball Brothers games, started by a custom mode (plugins/pb/video_modes.py, the PB
checker, padmodes.cfg's ``vmode`` line, tools/padvm/pbmodes.h).

Tk-free: the title's video modes, what Check builds and what the update carries. The runtime itself is proven on the
emulator (tools/pb_modes/proof_pb_video_modes.sh).
"""
import os

import pytest

from pinball_decryptor.plugins.pb import custom_modes as PM
from pinball_decryptor.plugins.pb import video_modes as PV

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LABEL = "queen-2.1G"


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("PAD_PB_MODES_DIR", str(tmp_path / "home"))
    return tmp_path / "home"


def test_a_video_mode_started_by_a_mode_has_no_flipper_start():
    own = PV.cfg_lines("queen")
    by = PV.cfg_lines("queen", by_mode=True)
    assert "by mode" in by and "by mode" not in own
    assert not any(ln.startswith("hold ") for ln in by)
    assert "start 0" in by


def test_every_pb_title_can_take_video_modes():
    for label in PM.labels():
        ok, why = PV.can_play(label)
        assert ok, (label, why)
        pl = PV.place(label)
        assert pl["kind"] == "pb" and pl["maker"] == "Pinball Brothers" and pl["holders"], label


def test_queen_says_start_the_others_launch():
    assert PV.place(LABEL)["button"] == "START"
    assert PV.place("abba-1.45")["button"] == "LAUNCH"


def test_a_new_video_mode_comes_with_the_mode_that_plays_it(home):
    slug, fn = PV.new_video_mode(LABEL, "Bohemian Run")
    assert os.path.isfile(PV.doc_path(LABEL, slug))
    m = PM.read_mode(LABEL, fn)
    assert m["video_mode"] == slug and m["start"] == PV.holder_switches(LABEL)[0]
    rows = {r["file"]: r for r in PM.list_modes(LABEL)}
    assert rows[fn]["kind"] == "video"
    assert PV.video_slugs(LABEL) == [slug]


def test_check_builds_it_and_the_update_carries_it(home, tmp_path):
    from pinball_decryptor.core.video_mode import starters as ST
    key = ST.catalog()[0]["id"]
    slug, _fn = PV.new_video_mode(LABEL, "Run", starter=key)
    _modes, problems = PM.check(LABEL)
    assert problems == []
    root = PM.title_dir(LABEL)
    cfg = open(os.path.join(root, slug + ".vmcfg"), encoding="utf-8").read()
    assert "by mode" in cfg and os.path.isfile(os.path.join(root, slug + ".vmpack"))
    out = tmp_path / "out"
    out.mkdir()
    p, modes = PM.mk().build_cfg(root, PM.load_port(LABEL), str(out))
    text = open(p, encoding="utf-8").read()
    assert ("vmode %s" % slug) in text.splitlines()
    for f in PV.machine_files(LABEL, slug):
        assert os.path.isfile(out / f), f


def test_delete_takes_the_built_files_too(home):
    from pinball_decryptor.core.video_mode import starters as ST
    slug, fn = PV.new_video_mode(LABEL, "Gone", starter=ST.catalog()[0]["id"])
    assert PM.check(LABEL)[1] == []
    PM.delete_mode(LABEL, fn)
    PV.delete(LABEL, slug)
    left = os.listdir(PM.title_dir(LABEL))
    assert not [n for n in left if n.startswith(slug)]


def test_the_runtime_reads_the_vmode_line():
    src = open(os.path.join(ROOT, "tools", "padvm", "pbmodes.h"), encoding="utf-8").read()
    assert '"vmode"' in src and "rules_begin_as" in src


def test_the_mode_knows_which_coil_kicks_the_ball_back_out():
    mk = PM.mk()
    q = PM.load_port(LABEL)
    assert mk._kicks("left_vuk", q) == [(27, 19)] and mk._kicks("right_vuk", q) == [(10, 10)]
    assert mk._kicks("", q) == [] and mk._kicks("not_a_switch", q) == []
    pred = [lb for lb in PM.labels() if lb.startswith("predator")]
    if pred:
        p = PM.load_port(pred[0])
        assert mk._kicks("scoop", p) == [(42, 22)]
    for label in PM.labels():
        port = PM.load_port(label)
        for h in PV.place(label)["holders"]:
            for sw, coil in mk._kicks(h, port):
                assert coil in port["coil_ids"].values(), (label, h)
                assert "DIVERT" not in [n for n, i in port["coil_ids"].items() if i == coil][0].upper()


def test_the_runtime_kicks_the_ball_out_after_a_play():
    src = open(os.path.join(ROOT, "tools", "padvm", "pbmodes.h"), encoding="utf-8").read()
    assert '"vkick"' in src and "pm_vkick" in src and "play_kick" in src
    fast = open(os.path.join(ROOT, "tools", "padvm", "pbio_fast.h"), encoding="utf-8").read()
    assert "play_kick" in fast


def test_the_emulators_kick_the_held_ball_out():
    import sys
    sys.path.insert(0, os.path.join(ROOT, "tools", "pbio_emu"))
    sys.path.insert(0, os.path.join(ROOT, "tools", "pb_emu"))
    import pbiotitles, pbtitles
    q = [t for k, t in pbiotitles.TITLES.items() if k.startswith("queen")][0]
    assert q["kickouts"][19] == [27] and q["kickouts"][10] == [10]
    p = [t for k, t in pbtitles.TITLES.items() if k.startswith("pred")][0]
    assert p["kickouts"]["22"] == [42]


def test_the_video_modes_tab_needs_no_project_on_a_games_mode_folder():
    from types import SimpleNamespace
    from pinball_decryptor.webui.tabs import vmodes as VT
    cls = VT.VideoModesTab
    assert cls.rail_needs(SimpleNamespace(_place={"kind": "pb", "label": LABEL})) == "none"
    assert cls.rail_needs(SimpleNamespace(_place=None)) is None

"""PAD-2770: Start on the Emulate tab plays the open project: the kept unpacked game with the project's changes laid
over it, and no Write.  The games here are made up; the real ones were played on the emulators."""

import importlib.util
import json
import os
import shutil
import subprocess
import sys

import pytest

from pinball_decryptor.core import box_warm, lay_over, registry, space_keeper, wsl_disk
from pinball_decryptor.core.lay_over import LayOver, LayOverError
from tests import synthetic
from tests._runner import run_pipeline_sync
from tests.test_pad2384_totan_modes import _add_modes, port, project as totan_project  # noqa: F401 (fixtures)
from tests.webui_harness import web_app

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
XBOX = os.path.join(ROOT, "tools", "xbox_emu")
_spec = importlib.util.spec_from_file_location("pad2770_rig_lay_over", os.path.join(XBOX, "lay_over.py"))
RIG = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(RIG)

MAKERS = ["ap", "bof", "dp", "jjp", "pb", "pedretti", "spooky"]
RECORDS = (".checksums.md5", ".hashcache.json", ".spooky_meta", ".zipcrc.json")


def _none(*_a, **_k):
    pass


def _extract(mfr, src, out):
    out.mkdir()
    r = run_pipeline_sync(mfr.make_extract_pipeline(str(src), str(out), _none, _none, _none, _none))
    assert r.success, r.summary


def _write(mfr, src, assets, out, lay=None):
    p = mfr.make_write_pipeline(str(src), str(assets), str(out), _none, _none, _none, _none)
    assert p.lay_over is None
    p.lay_over = lay
    r = run_pipeline_sync(p)
    assert r.success, r.summary + r.log_text()


def _tree(top):
    """{name: bytes} of a game's folder, without the app's and the rig's own notes."""
    out = {}
    for d, _dirs, files in os.walk(top):
        for n in files:
            p = os.path.join(d, n)
            rel = os.path.relpath(p, top).replace("\\", "/")
            if rel not in RECORDS and not rel.startswith("text/"):
                with open(p, "rb") as f:
                    out[rel] = f.read()
    return out


# -- which makers ------------------------------------------------------------
def test_the_makers_that_play_the_project():
    registry.load_plugins()
    has = [m.key for m in registry.all_manufacturers() if lay_over.offered(m)]
    assert sorted(has) == MAKERS


def test_funhouse_says_why_it_cannot(tmp_path):
    zip_ = tmp_path / "fh2.zip"
    zip_.write_bytes(b"PK")
    registry.load_plugins()
    assert registry.get_manufacturer("pedretti").plays_project(str(zip_))


# -- the set -----------------------------------------------------------------
@pytest.mark.parametrize("bad", ["../x", "/etc/passwd", "a/../../b", "C:/x", ""])
def test_a_path_that_leaves_the_game_is_refused(tmp_path, bad):
    with pytest.raises(LayOverError):
        LayOver(str(tmp_path / "lay")).put(bad, b"x")


def test_a_rig_that_cannot_see_the_project_gets_every_file(tmp_path):
    edit = tmp_path / "edit.wav"
    edit.write_bytes(b"new")
    lay = LayOver(str(tmp_path / "lay"))
    lay.put("snd/a.wav", str(edit))
    lay.put("cfg", b"made")
    folder = lay.write(lambda p: pytest.fail("the Mac's container can't read %s" % p), carry=True)
    with open(os.path.join(folder, lay_over.MANIFEST), encoding="utf-8") as f:
        rows = {r[0]: r[1] for r in json.load(f)["put"]}
    assert (tmp_path / "lay" / rows["snd/a.wav"]).read_bytes() == b"new"
    assert (tmp_path / "lay" / rows["cfg"]).read_bytes() == b"made"


# -- laid over, in the rig ---------------------------------------------------
@pytest.fixture
def stock(tmp_path):
    d = tmp_path / "game_1.0"
    (d / "snd").mkdir(parents=True)
    (d / "snd" / "a.wav").write_bytes(b"old")
    (d / "snd" / "b.wav").write_bytes(b"same")
    (d / "gone").write_bytes(b"x")
    (d / "used").write_bytes(b"")
    return d


def test_the_stock_game_is_never_touched(tmp_path, stock):
    before = _tree(stock)
    lay = LayOver(str(tmp_path / "lay"))
    lay.put("snd/a.wav", b"new")
    lay.put("new/deep/c.wav", b"added")
    lay.remove("gone")
    lay.key = "k1"
    build = RIG.lay_over(str(stock), lay.write(str), "3", _none)
    assert build == os.path.realpath(stock) + "~project3"
    assert _tree(stock) == before
    got = _tree(build)
    assert got["snd/a.wav"] == b"new" and got["new/deep/c.wav"] == b"added" and "gone" not in got
    assert got[".pad_project"] == b"k1"
    assert os.path.samefile(os.path.join(build, "snd", "b.wav"), stock / "snd" / "b.wav")
    # the rig stamps its own notes in the folder it plays: they must not be the stock game's
    assert not os.path.samefile(os.path.join(build, "used"), stock / "used")
    # again, over the last one
    lay = LayOver(str(tmp_path / "lay2"))
    lay.put("snd/b.wav", b"second")
    got = _tree(RIG.lay_over(str(stock), lay.write(str), "3", _none))
    assert got["snd/a.wav"] == b"old" and got["snd/b.wav"] == b"second" and "gone" in got
    assert _tree(stock) == before


def test_a_failed_one_leaves_nothing_behind(tmp_path, stock):
    (tmp_path / "lay").mkdir()
    (tmp_path / "lay" / "manifest.json").write_text(json.dumps(
        {"version": 1, "put": [["../out", "x", None]], "remove": [], "tree": "", "key": ""}))
    with pytest.raises(RIG.Refused):
        RIG.lay_over(str(stock), str(tmp_path / "lay"), "1", _none)
    assert sorted(os.listdir(tmp_path)) == ["game_1.0", "lay"]


def test_a_laid_over_game_is_never_the_stock(tmp_path, stock):
    lay = LayOver(str(tmp_path / "lay"))
    lay.put("snd/a.wav", b"new")
    build = RIG.lay_over(str(stock), lay.write(str), "1", _none)
    with pytest.raises(RIG.Refused):
        RIG.lay_over(build, lay.folder, "1", _none)


def test_a_rig_that_unpacks_part_of_the_update_gets_that_part():
    man = {"put": [["game/a", "x", None], ["scripts/b", "y", None]], "remove": ["game/c", "scripts/d"]}
    assert RIG.beneath(man, "game") == ([["a", "x", None]], ["c"])


# -- the same game as a Write ------------------------------------------------
GAMES = [
    ("ap", "houdini-gamecode.pkg", synthetic.make_ap_aes_pkg, {}),
    ("pb", "abba.upd", synthetic.make_pb_upd, {"game_key": "abba"}),
    ("pb", "predator.upd", synthetic.make_pb_upd, {"game_key": "predator"}),
    ("spooky", "in.ed", synthetic.make_spooky_targz, {}),
    ("spooky", "rm-gamecode.pkg", synthetic.make_spooky_aes_pkg, {"key_name": "rm_pkg"}),
]


@pytest.mark.parametrize("key, name, make, kw", GAMES, ids=[g[1] for g in GAMES])
def test_the_laid_over_game_is_the_one_a_write_makes(manufacturers_by_key, tmp_path, key, name, make, kw):
    mfr = manufacturers_by_key[key]
    src = make(tmp_path / name, **kw)
    _extract(mfr, src, tmp_path / "proj")
    shutil.copytree(tmp_path / "proj", tmp_path / "stock")
    for r in RECORDS:
        if (tmp_path / "stock" / r).exists():
            (tmp_path / "stock" / r).unlink()
    rel = sorted(_tree(tmp_path / "proj"))[0]
    (tmp_path / "proj" / rel).write_bytes(b"CHANGED IN THE PROJECT")
    before = _tree(tmp_path / "stock")

    lay = LayOver(str(tmp_path / "lay"))
    _write(mfr, src, tmp_path / "proj", tmp_path / "never", lay)
    assert lay.changed == 1 and not (tmp_path / "never").exists()
    laid = _tree(RIG.lay_over(str(tmp_path / "stock"), lay.write(str), "", _none))

    built = tmp_path / ("out_" + name)
    _write(mfr, src, tmp_path / "proj", built)
    _extract(mfr, built, tmp_path / "again")
    assert laid == _tree(tmp_path / "again")
    assert laid[rel] == b"CHANGED IN THE PROJECT"
    assert _tree(tmp_path / "stock") == before
    for end in lay.at_end:
        end()


def test_arabian_nights_with_modes_is_the_one_a_write_makes(port, totan_project, tmp_path):  # noqa: F811
    import zipfile
    registry.load_plugins()
    mfr = registry.get_manufacturer("pedretti")
    _add_modes()
    lay = LayOver(str(tmp_path / "lay"))
    _write(mfr, tmp_path / "u.zip", totan_project, tmp_path / "never.zip", lay)
    assert not (tmp_path / "never.zip").exists() and "update/pp" in lay.puts
    with zipfile.ZipFile(tmp_path / "u.zip") as f:
        got = {n: f.read(n) for n in f.namelist()}
    for rel, (path, _mode) in lay.puts.items():
        with open(path, "rb") as f:
            got[rel] = f.read()
    for end in lay.at_end:
        end()
    _write(mfr, tmp_path / "u.zip", totan_project, tmp_path / "built.zip")
    with zipfile.ZipFile(tmp_path / "built.zip") as f:
        assert got == {n: f.read(n) for n in f.namelist()}


def test_a_big_lebowski_edit_goes_under_the_games_own_version(manufacturers_by_key, tmp_path):
    dp = manufacturers_by_key["dp"]
    src = synthetic.make_tbl_zip(tmp_path / "TBL-v1.00.zip", version="1.00")
    _extract(dp, src, tmp_path / "proj")
    wav = next(p for p in (tmp_path / "proj").rglob("*.wav"))
    wav.write_bytes(b"CHANGED")
    lay = LayOver(str(tmp_path / "lay"))
    _write(dp, src, tmp_path / "proj", tmp_path / "never.zip", lay)
    assert [r for r in lay.puts if r.endswith(".wav")] == [wav.relative_to(tmp_path / "proj").as_posix()]
    for end in lay.at_end:
        end()


def test_nothing_changed_lays_nothing(manufacturers_by_key, tmp_path):
    """Pedretti's Write refuses that; a start plays the original."""
    ap = manufacturers_by_key["ap"]
    src = synthetic.make_ap_aes_pkg(tmp_path / "houdini-gamecode.pkg")
    _extract(ap, src, tmp_path / "proj")
    lay = LayOver(str(tmp_path / "lay"))
    _write(ap, src, tmp_path / "proj", tmp_path / "never", lay)
    assert not lay


def test_arabian_nights_with_nothing_changed_lays_nothing(totan_project, tmp_path):  # noqa: F811
    registry.load_plugins()
    lay = LayOver(str(tmp_path / "lay"))
    _write(registry.get_manufacturer("pedretti"), tmp_path / "u.zip", totan_project, tmp_path / "never.zip", lay)
    assert not lay


# -- is it the same project as last time? ------------------------------------
def test_the_key_changes_with_an_edit_and_a_setting(tmp_path):
    (tmp_path / "proj").mkdir()
    wav, org = tmp_path / "proj" / "a.wav", tmp_path / "game.fun"
    wav.write_bytes(b"1")
    org.write_bytes(b"g")
    k = lay_over.key_of(str(org), str(tmp_path / "proj"), {"x": 1})
    (tmp_path / "proj" / ".hashcache.json").write_text("{}")        # the app's own record
    assert lay_over.key_of(str(org), str(tmp_path / "proj"), {"x": 1}) == k
    assert lay_over.key_of(str(org), str(tmp_path / "proj"), {"x": 2}) != k
    wav.write_bytes(b"22")
    assert lay_over.key_of(str(org), str(tmp_path / "proj"), {"x": 1}) != k


# -- the tab -----------------------------------------------------------------
@pytest.fixture(autouse=True)
def _no_theme_probe(monkeypatch):
    from pinball_decryptor.webui import theme
    monkeypatch.setattr(theme, "detect_system_theme", lambda: "light")


@pytest.mark.parametrize("key", MAKERS)
def test_the_tab_says_what_start_plays(tmp_path, key):
    proj, org, other = tmp_path / "proj", tmp_path / "original.bin", tmp_path / "other.bin"
    proj.mkdir()
    org.write_bytes(b"1")
    other.write_bytes(b"2")
    with web_app(tmp_path, mfr=key) as w:
        svc = w.window.service("emulate_" + key)
        svc.mfr.plays_project = lambda _p: None             # a made-up file is none of its games
        field = svc._project_field
        assert w.state("emulate_" + key)["project"] is True
        svc.on_show()
        assert "No project is open" in w.state("emulate_" + key)["project_note"]
        w.window.write_assets_var.set(str(proj))
        w.window.write_upd_var.set(str(org))
        assert "no record" in w.state("emulate_" + key)["project_note"]
        (proj / ".checksums.md5").write_text("x")
        svc._project_show()
        s = w.state("emulate_" + key)
        assert s["project_note"] == "Start plays original.bin with your project's changes. Nothing is written."
        if key != "dp":                                     # it has a field for each of its two kinds of file
            field.set(str(other))
            s = w.state("emulate_" + key)
            assert s["project_use"] and "plays as it is" in s["project_note"]
            svc.project_use()
            assert field.get() == str(org) and w.state("emulate_" + key)["project_on"]
        svc.project_var.set(False)
        s = w.state("emulate_" + key)
        assert not s["project_note"] and not s["project_on"]


def test_chicago_gaming_gets_no_tick_box(tmp_path):
    with web_app(tmp_path, mfr="cgc") as w:
        assert "project_label" not in w.state("emulate_cgc")


@pytest.mark.parametrize("key", MAKERS)
def test_a_failed_lay_over_is_said_plainly(key):
    core = importlib.import_module("pinball_decryptor.webui.emulate_%s_core" % key)
    assert "could not be laid over" in core.EXIT_TEXT[16] if hasattr(core, "EXIT_TEXT") else core.exit_text(16)


# -- a saved boot ------------------------------------------------------------
def test_the_run_id_does_not_rule_a_saved_boot_out():
    """PAD-2646 gives every start one, so Arabian Nights never used its saved boot again."""
    assert box_warm.options({"PAD_RUN_ID": "abc", "PAD_SLOT": "2"}) == ({}, "")


# -- its room on the disk ----------------------------------------------------
def test_the_copies_go_with_their_game():
    game = "/var/tmp/pad_ap/cache/houdini_21"
    copy = game + "~project1"
    assert wsl_disk._is_rig_path(copy)
    got = space_keeper.parse_scan("C\tpad_ap\t5000\t100\t%s\nB\t%s\t%s\n" % (game, copy, game))
    plan = space_keeper.plan_wsl(got, now=10 ** 10)
    assert [(p["path"], p["extra"]) for p in plan] == [(game, [copy])]


needs_bash = pytest.mark.skipif(shutil.which("bash") is None, reason="needs bash")


@needs_bash
@pytest.mark.skipif(sys.platform == "darwin", reason="the rigs' script uses GNU rm and stat (WSL/Linux, the Mac's container)")
def test_the_cache_window_counts_a_file_once_and_drops_the_copies():
    with open(os.path.join(XBOX, "project_cache.sh"), "rb") as f:
        body = f.read().decode().replace("\r\n", "\n")
    out = subprocess.run(["bash", "-s"], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=60, input=(body + r"""
d=$(mktemp -d); cd "$d"; mkdir game other
head -c 3000000 /dev/zero > game/big; cp -al game "game~project1" 2>/dev/null || cp -a game "game~project1"
project_copy "$d/game~project1/" && echo copy
project_copy "$d/game/" || echo stock
project_copy "$d/gone~project1" || echo orphan
[ "$(stat -c %h game/big)" = 1 ] || [ "$(project_kb "$d/game/")" -lt 4500 ] && echo once
project_names "game~project1" | paste -sd, -
project_names ""
project_drop "$d/game"; ls | paste -sd, -
cd /; rm -rf "$d"
""").encode())
    assert out.stdout.decode().split() == ["copy", "stock", "orphan", "once", "game~project1,game", "game,other"]


@needs_bash
@pytest.mark.parametrize("script", ["xbox_emu/project.sh", "xbox_emu/project_kept.sh", "ap_emu/cache.sh", "pb_emu/cache.sh",
                                    "pbio_emu/cache.sh", "pedretti_emu/cache.sh", "spooky_emu/cache.sh"])
def test_the_scripts_parse(script):
    with open(os.path.join(ROOT, "tools", *script.split("/")), "rb") as f:
        r = subprocess.run(["bash", "-n"], input=f.read().replace(b"\r\n", b"\n"), stderr=subprocess.PIPE, timeout=60)
    assert r.returncode == 0, r.stderr

"""PAD-2698: the games of a Jersey Jack multi-boot ISO come back out as install ISOs, and Extract says it reads one."""
import io
import os
import sys
from types import SimpleNamespace as NS

import pytest

from pinball_decryptor.core import iso9660
from pinball_decryptor.plugins.jjp import multiiso
from pinball_decryptor.webui import multiboot_core as mt
from pinball_decryptor.webui.multiboot_backend import JJP, STERN
from pinball_decryptor.webui.multiboot_core import ImageRow, MultibootForm

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools", "jjp_emu"))
import mkjjpmulti  # noqa: E402

ISO = r"C:\x\Sonic.multi.iso"
CONF = ("# menu\ndefault=0\nimage=/dev/sda3|Sonic 0.926|Stock|art0.png\n"
        "image=/dev/sda5|COOL Sonic|Custom|art1.png\ntimeout=20\n")


# --- the command ------------------------------------------------------------

def test_the_command_names_the_iso_the_folder_and_a_linux_side_scratch(monkeypatch):
    args = mt.extract_args(ISO, r"D:\rec", r"D:\rec\m", [1], platform="jjp")
    assert args[:2] == [JJP.tool, "extract"] and "--card" not in args
    for flag, value in (("--iso", mt.wsl(ISO)), ("--out-dir", mt.wsl(r"D:\rec")), ("--image", "1"),
                        ("--media-out", mt.wsl(r"D:\rec\m")), ("--workdir", mt.JJP_WORKDIR + "_extract")):
        assert args[args.index(flag) + 1] == value
    # the first game's root is mounted to take the menu out, so the run is root's
    # (a step resolved later on Windows and Linux, a plain command on a Mac)
    monkeypatch.setattr(mt, "root_command", lambda args, cwd=None: ("root", args[1], cwd))
    assert mt.extract_commands(ISO, r"D:\rec", platform="jjp", cwd="/repo") == [("extract", ("root", "extract", "/repo"))]


def test_the_tool_takes_every_flag_the_app_passes(monkeypatch, tmp_path):
    """The parser itself, up to the ISO it can't open."""
    monkeypatch.setattr(mt, "host_disk_args", lambda: ["--host-disk", "9:9:WSL:drive C:"])
    argv = mt.extract_args("/nowhere/x.iso", str(tmp_path), str(tmp_path / "m"), [0, 1], platform="jjp")[1:]
    argv[argv.index("--out-dir") + 1] = str(tmp_path)
    assert mkjjpmulti.main(argv) == 2
    assert os.listdir(str(tmp_path)) == []


# --- which rows it can act on -------------------------------------------------

def test_a_game_with_its_pieces_on_the_iso_is_recoverable_until_its_own_iso_is_here(tmp_path):
    info = {"images": [{"index": 0, "pieces": 4}, {"index": 1, "pieces": 3}]}
    rows = [ImageRow(path="/home/them/a.iso"), ImageRow(path="/home/them/b.iso")]
    assert mt.recoverable_indexes(rows, info) == [0, 1]
    here = tmp_path / "a.iso"
    here.write_bytes(b"x")
    rows[0].path = str(here)
    assert mt.recoverable_indexes(rows, info) == [1]
    info["images"][1]["pieces"] = 0
    assert mt.recoverable_indexes(rows, info) == []


# --- the run on the tab -------------------------------------------------------

def _tab(tmp_path, backend=JJP):
    said = NS(ok=[], error=[], log=[], cmds=None)
    form = MultibootForm(images=[ImageRow(path="/t/a.iso"), ImageRow(path="/t/b.iso")], platform="jjp")
    t = NS(_backend=backend, _loaded_card=ISO, _busy=False, _loaded_info={"images": [{"pieces": 4}, {"pieces": 3}]},
           _rows=[ImageRow(path="/t/a.iso"), ImageRow(path="/t/b.iso")], _loaded_form=form, _kept_menu={},
           _backdrop_var=NS(get=lambda: ""), _soundtrack_var=NS(get=lambda: "none"),
           _move_var=NS(get=lambda: "", set=lambda v: None), _confirm_var=NS(get=lambda: "", set=lambda v: None),
           _pv_cache={}, _pv_totals={}, _pv_shown=None, _loading=False, _ok=said.ok.append, _error=said.error.append,
           _write=said.log.append, form=lambda: form, _pk=lambda: {"platform": "jjp"}, _selected=lambda: 0,
           _refresh_tree=lambda **k: None, _update_edit_status=lambda: None, _schedule_probe=lambda **k: None,
           run_cancelled=lambda: False)
    t._recover_noun = lambda: mt.MultibootPanel._recover_noun(t)
    t.recoverable = lambda: mt.recoverable_indexes(t._rows, t._loaded_info)

    def run(cmds, on_done):
        said.cmds, said.done = cmds, on_done
        return True
    t._run_commands = run
    return t, said


def test_the_rows_point_at_the_install_isos_it_wrote(tmp_path):
    t, said = _tab(tmp_path)
    assert mt.MultibootPanel.recover_images(t, str(tmp_path))
    out = [str(tmp_path / n) for n in ("Sonic-v00.926.iso", "Sonic-COOL.iso")]
    said.done(0, None, {"extract": "[extract] image 0: %s\n[extract] image 1: %s\n[extract] done: 2 image(s)\n"
                        % tuple(mt.wsl(p) for p in out)})
    assert [os.path.normcase(r.path) for r in t._rows] == [os.path.normcase(p) for p in out]
    assert [r.path for r in t._loaded_form.images] == [r.path for r in t._rows]     # not a change to the ISO
    assert "install ISO" in said.ok[-1] and "Extract tab" in said.ok[-1] and "card" not in said.ok[-1]
    assert not said.error


def test_a_canceled_run_says_which_files_are_unfinished(tmp_path):
    t, said = _tab(tmp_path)
    mt.MultibootPanel.recover_images(t, str(tmp_path))
    t.run_cancelled = lambda: True
    said.done(1, "extract", {})
    assert ".part" in said.ok[-1] and t._rows[0].path == "/t/a.iso"


def test_nothing_to_recover_is_said_in_the_isos_words(tmp_path):
    t, said = _tab(tmp_path)
    t.recoverable = lambda: []
    assert mt.MultibootPanel._recover_clicked(t) is False
    assert "ISO" in said.error[-1] and "card" not in said.error[-1]
    t._backend = STERN
    assert mt.MultibootPanel._recover_clicked(t) is False
    assert "loaded card" in said.error[-1]


def test_the_button_shows_on_a_jersey_jack_tab_with_words_of_its_own():
    assert JJP.extract and "install ISO" in JJP.recover_tip and "card" not in JJP.recover_tip
    assert STERN.extract and STERN.recover_tip == ""


# --- the notice before Extract and Build --------------------------------------

@pytest.fixture
def iso_with(monkeypatch, tmp_path):
    def make(files):
        path = tmp_path / "x.iso"
        path.write_bytes(b"x")
        monkeypatch.setattr(iso9660, "list_files", lambda f: [NS(path="/" + n, segments=n) for n in files])
        monkeypatch.setattr(iso9660, "SegmentReader", lambda f, n: io.BytesIO(files[n].encode("utf-8")))
        return str(path)
    return make


def test_a_multi_boot_iso_names_its_games_and_the_way_to_the_other_one(iso_with):
    from pinball_decryptor.plugins.jjp.manufacturer import JJPManufacturer
    path = iso_with({"jjp/padselect/images.conf": CONF, "version": "x"})
    assert multiiso.titles(path) == ["Sonic 0.926", "COOL Sonic"]
    note = JJPManufacturer.source_note(NS(), path)
    assert "only work on the first one, Sonic 0.926" in note and "2. COOL Sonic" in note
    assert "Multi-boot tab" in note and "Recover images" in note
    assert JJPManufacturer.source_note_title == "Multi-boot ISO"


def test_an_ordinary_iso_a_folder_and_a_broken_file_say_nothing(iso_with, tmp_path):
    assert multiiso.note_for_path(iso_with({"version": "x"})) == ""
    assert multiiso.note_for_path(iso_with({multiiso.CONF: "image=/dev/sda3|Sonic|\n"})) == ""
    assert multiiso.note_for_path(str(tmp_path)) == "" == multiiso.note_for_path(None)


def test_a_file_that_is_no_iso_says_nothing(tmp_path):
    junk = tmp_path / "junk.iso"
    junk.write_bytes(b"\0" * 70000)
    assert multiiso.note_for_path(str(junk)) == ""

"""PAD-2699: the games of every maker's multi-boot come back out as files of their own (Recover images…)."""
import os
import re
import struct
import subprocess
import sys
from types import SimpleNamespace as NS

import pytest

from pinball_decryptor.plugins.stern import sidx, sidx_append
from pinball_decryptor.webui import multiboot_core as mt, multiboot_docker
from pinball_decryptor.webui.multiboot_backend import BACKENDS, S3, STERN
from pinball_decryptor.webui.multiboot_core import ImageRow, MultibootForm

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for _d in ("spike2_emu", "spike1_emu", "cgc_emu"):
    sys.path.insert(0, os.path.join(ROOT, "tools", _d))
import mkcgcmulti  # noqa: E402
import mks1multi  # noqa: E402
import recover  # noqa: E402

NEW = {"bof": ".fun", "dp": ".zip", "spooky": ".looney", "ap": ".pkg", "pb": ".upd", "s1": ".img", "cgc": ".img"}


# ---- the tab ---------------------------------------------------------------

def test_every_maker_with_a_multi_boot_offers_it_in_words_of_its_own():
    assert set(NEW) | {"stern", "s3", "jjp"} == set(BACKENDS)
    for key, be in BACKENDS.items():
        assert be.extract, key
        if be not in (STERN, S3):
            assert be.recover_tip and ".raw" not in be.recover_tip, key
    assert "Dutch Pinball" in BACKENDS["dp"].recover_tip
    for key in ("bof", "pb", "s1", "cgc"):      # what is outside an added game is the first game's
        assert "copy of the first game's" in BACKENDS[key].recover_tip


@pytest.mark.parametrize("key", sorted(NEW))
def test_the_tool_takes_the_command_the_tab_sends(key, tmp_path):
    be, multi = BACKENDS[key], tmp_path / ("multi" + NEW[key])
    args = mt.extract_args(str(multi), str(tmp_path / "out"), str(tmp_path / "m"), [0, 1], platform=key)
    assert args[:4] == [be.tool, "extract", be.card_flag, mt.wsl(str(multi))]
    tool = os.path.join(ROOT, *be.tool.split("/"))
    local = [str(multi) if a == args[3] else a for a in args[1:]]
    local[local.index("--out-dir") + 1] = str(tmp_path / "out")
    local[local.index("--media-out") + 1] = str(tmp_path / "m")
    r = subprocess.run([sys.executable, tool] + local, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    text = r.stdout.decode("utf-8", "replace")
    assert r.returncode == 2 and "usage:" not in text and "Traceback" not in text, text     # the file isn't there
    assert not list(tmp_path.glob("out/*"))


def test_a_card_is_opened_as_root_and_an_update_is_not(monkeypatch):
    monkeypatch.setattr(mt, "root_command", lambda args, cwd=None: "root")
    monkeypatch.setattr(mt, "wsl_command", lambda args, cwd=None: "user")
    as_root = {k for k in NEW if mt.extract_commands("/c/m", "/o", platform=k) == [("extract", "root")]}
    assert as_root == {"s1", "cgc"}


@pytest.mark.parametrize("ext", sorted(set(NEW.values())) + [".scooby", ".beetlejuice", ".ed"])
def test_the_menus_pictures_go_in_a_folder_named_for_the_file(ext):
    assert mt.recovered_media_dirname("/x/Mine" + ext) == "Mine.menu-media"


def test_a_game_the_tool_can_write_out_is_offered_until_its_own_file_is_here(tmp_path):
    info = {"images": [{"recoverable": False}, {"recoverable": True}, {"recoverable": True}]}
    rows = [ImageRow(path="/t/%s.zip" % n) for n in "abc"]
    assert mt.recoverable_indexes(rows, info) == [1, 2]
    (tmp_path / "b.zip").write_bytes(b"x")
    rows[1].path = str(tmp_path / "b.zip")
    assert mt.recoverable_indexes(rows, info) == [2]


@pytest.mark.parametrize("key", sorted(NEW))
def test_the_tab_speaks_of_an_update_or_a_card(key, tmp_path):
    said = NS(ok=[], error=[])
    multi = "/t/multi" + NEW[key]
    form = MultibootForm(images=[ImageRow(path="/t/a"), ImageRow(path="/t/b")], platform=key)
    t = NS(_backend=BACKENDS[key], _loaded_card=multi, _busy=False,
           _loaded_info={"images": [{"recoverable": True}] * 2}, _rows=[ImageRow(path="/t/a"), ImageRow(path="/t/b")],
           _loaded_form=form, _kept_menu={}, _move_var=NS(get=str), _backdrop_var=NS(get=str), _soundtrack_var=NS(get=str),
           _confirm_var=NS(get=str), _pv_cache={},
           _pv_totals={}, _ok=said.ok.append, _error=said.error.append, _write=lambda s: None, form=lambda: form,
           _pk=lambda: {"platform": key}, _selected=lambda: 0, _refresh_tree=lambda **k: None,
           _update_edit_status=lambda: None, _schedule_probe=lambda **k: None, run_cancelled=lambda: False)
    t._recover_noun = lambda: mt.MultibootPanel._recover_noun(t)
    t.recoverable = lambda: mt.recoverable_indexes(t._rows, t._loaded_info)
    t._run_commands = lambda cmds, on_done: setattr(said, "done", on_done) or True
    noun = BACKENDS[key].out_noun
    assert mt.MultibootPanel.recover_images(t, str(tmp_path))
    out = [str(tmp_path / n) for n in ("one", "two")]
    said.done(0, None, {"extract": "".join("[extract] image %d: %s\n" % (i, mt.wsl(p)) for i, p in enumerate(out))})
    assert [os.path.normcase(r.path) for r in t._rows] == [os.path.normcase(p) for p in out]
    assert "a normal %s" % noun in said.ok[-1] and "Extract tab" in said.ok[-1]
    t.recoverable = list
    assert mt.MultibootPanel._recover_clicked(t) is False
    assert re.search(r"this %s\b" % noun, said.error[-1])


def test_a_mac_gets_every_file_the_tools_import():
    listed = set(multiboot_docker._package_modules(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
    assert "pinball_decryptor/plugins/stern/sidx_append.py" in listed


# ---- a game's own name -----------------------------------------------------

def test_a_file_keeps_its_name_whichever_of_the_makers_endings_it_had():
    exts = mks1multi.S1Multi.exts
    assert recover.name_from(r"C:\them\My GOT.img", exts, "GOT-1.37") == "My GOT.img"
    assert recover.name_from("/x/GOT_LE-1_37.iso", exts, "GOT-1.37") == "GOT_LE-1_37.iso"
    assert recover.name_from("/x/notes.txt", exts, "GOT LE-1.37") == "GOT-LE-1.37.iso"
    assert recover.name_from("/x/.img", exts, "g") == "g.iso"


# ---- Spike 1: the card's own index follows the game ------------------------

def _index(title, files):
    """A made-up FINF .sidx: {name: size}"""
    names = b"".join(("%s/%s" % (title, n)).encode() + b"\0" for n in files)
    recs = b"".join(b"FINF" + struct.pack("<I", 60) + sidx_append.build_record(60, size, b"h" * 20, b"m" * 16, "FINF")
                    for size in files.values())
    body = b"STRS" + struct.pack("<I", len(names)) + names + recs + sidx_append.FEND
    head = b"SIDX" + struct.pack("<I", 0x38 + len(body) - 8) + title.encode().ljust(32, b"\0") + b"\x01\x25\x00\x02" \
        + bytes(4) + struct.pack("<II", len(files), sum(files.values()))
    return head + body


def test_the_index_says_what_the_recovered_game_holds(tmp_path):
    was = _index("GOT_LE", {"game": 5, "image.bin": 100, "gone.hex": 7})
    assert sidx_append.verify(was) == []
    (tmp_path / "assets").mkdir()
    for name, data in (("game", b"other"), ("image.bin", b"longer" * 40), ("assets/new.bin", b"new")):
        (tmp_path / name).write_bytes(data)
    now = mks1multi.index_for(was, "GOT_LE", "1.36", str(tmp_path))
    assert sidx_append.verify(now) == []
    got = sidx.manifest_files(now)
    assert {n: s for n, (s, _m) in got.items()} == {"GOT_LE/game": 5, "GOT_LE/image.bin": 240, "GOT_LE/assets/new.bin": 3}
    assert got["GOT_LE/game"][1] == sidx.digests_file(str(tmp_path / "game"))[1].hex()
    assert now[0x28:0x2a] == b"\x01\x24" and now[8:0x28] == was[8:0x28]


# ---- Chicago Gaming: the first game's start script goes back -----------------

@pytest.mark.parametrize("line", ["%s\n", "\t%s\n", "    %s\n", "%s\r\n", "%s"])
def test_the_start_script_the_menu_was_put_in_comes_back(line):
    text = "#!/bin/sh\ncd /home/debian\n" + line % mkcgcmulti.service("emumm")
    assert text in mkcgcmulti.unhooked(mkcgcmulti.hooked(text, "emumm"), "emumm")


def test_a_script_without_the_menu_is_not_changed():
    assert mkcgcmulti.unhooked("#!/bin/sh\n%s\n" % mkcgcmulti.service("pin"), "pin") == []

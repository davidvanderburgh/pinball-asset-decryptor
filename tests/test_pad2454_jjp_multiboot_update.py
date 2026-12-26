"""PAD-2454: one game of a Jersey Jack multi-boot install ISO is changed inside the finished ISO."""
import io
import os
import sys
from types import SimpleNamespace as NS

import pytest

from pinball_decryptor.plugins.jjp import usbstick
from pinball_decryptor.webui import multiboot_core as mt
from pinball_decryptor.webui.multiboot_backend import JJP
from pinball_decryptor.webui.multiboot_core import ImageRow, MultibootForm

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools", "jjp_emu"))
import mkjjpmulti  # noqa: E402

A, B, OUT = r"C:\x\GunsNRoses-v03.03.iso", r"C:\x\Retheme.iso", r"C:\x\GunsNRoses.multi.iso"


def form(**kw):
    return MultibootForm(images=[ImageRow(path=A, title="One"), ImageRow(path=B, title="Two")],
                         out=OUT, platform="jjp", **kw)


def test_the_update_names_the_iso_both_games_and_the_bytes_the_dialog_showed():
    args = mt.update_args(form(allow_version_mismatch=True), OUT, expect_bytes=7)
    assert args[:2] == [JJP.tool, "update"] and "--card" not in args
    for flag, value in (("--iso", mt.wsl(OUT)), ("--primary", mt.wsl(A)), ("--extra", mt.wsl(B)),
                        ("--titles", "One;Two"), ("--expect-bytes", "7")):
        assert args[args.index(flag) + 1] == value
    assert mt.VERSION_OVERRIDE in args and "--dry-run" not in args
    assert "--dry-run" in mt.update_args(form(), OUT, dry_run=True)
    assert "--primary" not in mt.inject_args(form(), OUT)


def test_the_tool_takes_every_flag_the_app_passes():
    """The parser itself, up to the ISO it can't open."""
    argv = mt.update_args(form(), "/nowhere/x.iso", dry_run=True, expect_bytes=7)[1:]
    assert mkjjpmulti.main(argv) == 2


def test_the_finished_iso_is_read_back_with_the_jersey_jack_tool():
    cmds = mt.update_commands(form(), OUT)
    names = [c[0] for c in cmds]
    assert names[-3:] == ["update", "inspect", mt.INSPECT_JSON]
    assert all("mkjjpmulti.py" in repr(c) for _n, c in cmds[-2:])
    assert "update" in JJP.root_steps


def _plan(**kw):
    t = NS(_loaded_card=OUT, _loaded_trees={"free": 1}, _backend=JJP, _busy=False, _updated_card=lambda f: OUT,
           _update_label=lambda: "Update this ISO")
    t.__dict__.update(kw.pop("tab", {}))
    a = dict(menu=[], rebuild=["an image was replaced"], stale=[1],
             upd={"bytes": 6500000000, "files": {}}, refused=None, have_card=True, field=OUT)
    a.update(kw)
    return mt.MultibootPanel._file_update_plan(t, form(), **a)


def test_the_dialog_offers_the_update_and_says_what_stays():
    p = _plan()
    assert (p["action"], p["can_write"], p["write_label"]) == ("update", True, "Update this ISO")
    assert "game 2" in p["write_detail"] and "The other game stays as it is." in p["write_detail"]
    assert "Working out" in _plan(upd=None, stale=[])["write_detail"]
    assert "both games" in _plan(stale=[0, 1])["write_detail"]
    assert _plan(rebuild=[], stale=[]) is None                  # the menu alone: the other branch


def test_a_refusal_and_an_iso_with_no_record_ask_for_a_new_iso():
    for p in (_plan(refused="no room."), _plan(tab={"_loaded_trees": None})):
        assert (p["action"], p["can_write"]) == ("build", False)
        assert "new path at 'Multi-boot install ISO'" in p["write_detail"]


@pytest.mark.parametrize("state, cut", [('{"updating": [1]}', True), ('{"images": []}', False), ("not json", False)])
def test_the_stick_maker_knows_an_iso_an_update_left_unfinished(monkeypatch, tmp_path, state, cut):
    from pinball_decryptor.core import iso9660
    iso = tmp_path / "x.iso"
    iso.write_bytes(b"")
    monkeypatch.setattr(iso9660, "list_files", lambda f: [NS(path="/jjp/padselect/build.json", segments=[])])
    monkeypatch.setattr(iso9660, "SegmentReader", lambda f, s: io.BytesIO(state.encode()))
    assert usbstick.iso_update_cut_short(str(iso)) is cut


@pytest.mark.skipif(sys.platform != "linux", reason="block devices")
def test_another_loop_disk_with_a_longer_number_is_not_a_partition_of_this_one(monkeypatch):
    import stat
    real_open = open
    monkeypatch.setattr(mkjjpmulti.os.path, "realpath", lambda p, **k: p)
    monkeypatch.setattr(mkjjpmulti.os, "stat", lambda p, **k: NS(st_mode=stat.S_IFBLK))
    monkeypatch.setattr(mkjjpmulti, "_run", lambda cmd, **k: "0" if "--getro" in cmd else "1000")
    import builtins
    mounts = "/dev/loop14 /a ext4 rw 0 0\n/dev/loop1p3 /b ext4 rw 0 0\n"
    monkeypatch.setattr(builtins, "open", lambda p, *a, **k: io.StringIO(mounts if p == "/proc/mounts" else "")
                        if str(p).startswith("/proc/") else real_open(p, *a, **k))
    said = repr(mkjjpmulti.disk_facts("/dev/loop1"))
    assert "loop1p3" in said and "loop14" not in said

"""PAD-2524: the Multi-boot tab's quick update for the makers whose own tool builds the file or card."""
import importlib
import os
import sys
from types import SimpleNamespace as NS

import pytest

from pinball_decryptor.webui import multiboot_core as mt
from pinball_decryptor.webui.multiboot_backend import BACKENDS
from pinball_decryptor.webui.multiboot_core import ImageRow, MultibootForm

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EXT = {"bof": "lab.fun", "dp": "TBL-v9.0853.zip", "spooky": "2026.09.15.11.beetlejuice", "ap": "GOT_LE.iso",
       "pb": "queen.upd", "s1": "x.img", "cgc": "x.img"}
KEYS = sorted(EXT)


def form(key, card="C:/m/multi", **kw):
    ext = os.path.splitext(EXT[key])[1]
    return MultibootForm(images=[ImageRow(path="C:/a/%s" % EXT[key], title="One"),
                                 ImageRow(path="C:/b/two%s" % ext, title="Two")],
                         out="%s/%s" % (card, EXT[key]), platform=key, **kw)


@pytest.mark.parametrize("key", KEYS)
def test_the_update_is_builds_command_line_on_the_loaded_file(key):
    f, be = form(key), BACKENDS[key]
    assert be.update
    args = mt.update_args(f, f.out, expect_bytes=7)
    assert args[:4] == [be.tool, "update", be.card_flag, mt.wsl(f.out)]
    assert "--out" not in args and "--force" not in args and "--dry-run" not in args
    for flag, value in (("--titles", "One;Two"), ("--expect-bytes", "7")):
        assert args[args.index(flag) + 1] == value
    assert "--dry-run" in mt.update_args(f, f.out, dry_run=True)
    moved = mt.update_args(f, f.out, out="C:/m/multi/new.x")
    assert moved[moved.index("--out") + 1] == mt.wsl("C:/m/multi/new.x")


@pytest.mark.parametrize("key", KEYS)
def test_the_tool_takes_every_flag_the_app_passes(key, monkeypatch, capsys):
    """The parser itself, up to a file that isn't there: argparse would exit 2 with a usage line."""
    tool = os.path.join(ROOT, *BACKENDS[key].tool.split("/"))
    monkeypatch.syspath_prepend(os.path.dirname(tool))
    mod = importlib.import_module(os.path.splitext(os.path.basename(tool))[0])
    argv = [str(a) for a in mt.update_args(form(key), "/nowhere/" + EXT[key], dry_run=True, expect_bytes=7)[1:]]
    try:
        main = mod.main if hasattr(mod, "main") else {"s1": "S1Multi", "cgc": "CgcMulti"}[key]
        rc = (main if callable(main) else getattr(mod, main)().main)(argv)
    except SystemExit as exc:
        rc = exc.code
    assert rc not in (0, None)
    said = capsys.readouterr()
    assert "usage:" not in said.err and "unrecognized" not in said.err


@pytest.mark.parametrize("key", KEYS)
def test_only_a_cards_update_runs_as_root(key):
    assert ("update" in BACKENDS[key].root_steps) == (key in ("s1", "cgc"))
    names = [c[0] for c in mt.update_commands(form(key), form(key).out)]
    assert names[-3:] == ["update", "inspect", mt.INSPECT_JSON]


def test_a_new_name_is_read_back_under_that_name(tmp_path):
    f = form("dp")
    cmds = mt.update_commands(f, f.out, out="C:/m/multi/TBL-v9.0900.zip")
    assert all("TBL-v9.0900.zip" in repr(c) and "0853" not in repr(c) for _n, c in cmds[-2:])


def test_a_big_lebowski_file_gets_a_number_not_there_yet_and_a_spooky_one_follows_its_first_game(tmp_path):
    card = tmp_path / "TBL-v9.0853.zip"
    card.write_bytes(b"")
    new = BACKENDS["dp"].updated_name(str(card), "TBL-v1.10.zip", "TBL-v1.15.zip")
    assert new != card.name and new.startswith("TBL-v9.") and len(new) == len(card.name)
    (tmp_path / new).write_bytes(b"")
    assert BACKENDS["dp"].updated_name(str(card), "", "") not in (new, card.name)
    sp = BACKENDS["spooky"].updated_name
    assert sp("/m/a-1.pkg", "/g/a-1.pkg", "/g/a-2.pkg") == "a-2.pkg"
    assert sp("/m/mine.pkg", "/g/a-1.pkg", "/g/a-2.pkg") == "mine.pkg"      # a name of the user's own
    assert BACKENDS["bof"].updated_name("/m/lab.fun", "/a/lab.fun", "/b/other.fun") == "lab.fun"


def _plan(key, new="", **kw):
    f = form(key)
    t = NS(_loaded_card=f.out, _loaded_trees={"free": 1}, _backend=BACKENDS[key], _busy=False,
           _updated_card=lambda _f: new or f.out)
    t._update_label = lambda: mt.MultibootPanel._update_label(t)
    a = dict(menu=[], rebuild=["an image was replaced"], stale=[1], upd={"bytes": 650000000, "files": {}},
             refused=None, have_card=True, field=f.out)
    a.update(kw)
    return mt.MultibootPanel._file_update_plan(t, f, **a)


def test_the_dialog_offers_the_update_and_says_what_stays():
    p = _plan("pb")
    assert (p["action"], p["can_write"], p["write_label"]) == ("update", True, "Update this file")
    assert "game 2" in p["write_detail"] and "The other game stays as it is." in p["write_detail"]
    assert _plan("pb", rebuild=[], stale=[], menu=["the title"]) is None        # the menu alone: the other branch
    p = _plan("dp", rebuild=[], stale=[], menu=["the title"])                   # which here needs a new name too
    assert p["action"] == "update" and "a new name with a new version number" in p["write_detail"]
    assert "called a-2.pkg" in _plan("spooky", new="C:/m/a-2.pkg")["write_detail"]
    p = _plan("ap", refused="the first game's own file is not on this computer.")
    assert (p["action"], p["can_write"]) == ("build", False) and "can't be updated: the first" in p["write_detail"]


def test_a_file_made_before_the_record_is_offered_the_update_too(monkeypatch):
    monkeypatch.syspath_prepend(os.path.join(ROOT, "tools", "spike2_emu"))
    pu = sys.modules.get("packupdate") or importlib.import_module("packupdate")
    old = {"images": [{"source": "/a"}, {"source": "/b"}]}
    assert pu.trees(old)["recorded"] and not pu.trees({})["recorded"]
    assert "every game is written again" in pu.no_record(old["images"])[0]


@pytest.mark.parametrize("key, moves", [("dp", True), ("pb", False)])
def test_the_tab_follows_a_file_that_got_a_new_name(key, moves, monkeypatch):
    f, said, box, after = form(key), [], [], []
    monkeypatch.setattr(mt, "media_specs_changed", lambda a, b: False)
    monkeypatch.setattr(mt, "validate_form", lambda form, sources=True: [] if not sources else ["a source is gone"])
    t = NS(_backend=BACKENDS[key], _loaded_card=f.out, _loaded_form=f, _rows=[], _kept_menu=None, _busy=False,
           _update_info={"bytes": 5}, form=lambda: form(key), _loaded_diff=lambda _f: ([], ["x"]), media_dir=lambda: "",
           _on_loaded_path=lambda: True, _apply_blockers=lambda *a: [], run_cancelled=lambda: False, _ok=said.append,
           _error=said.append, _write=said.append, _update_edit_status=lambda: None, _out_var=NS(set=box.append))
    t._updated_card = lambda _f: mt.MultibootPanel._updated_card(t, _f)

    def run(cmds, on_step=None, on_done=None, **_k):
        t.cmds = cmds
        on_done(0, None, {})
        return True
    t._run_commands = run
    assert mt.MultibootPanel.update_card(t, after=lambda: after.append(t._loaded_card)), said
    assert (t._loaded_card != f.out) == moves and after == [t._loaded_card] and t._loaded_form.out == t._loaded_card
    assert box == ([t._loaded_card] if moves else []) and said[-1].startswith("Update file updated: ")
    update = [c for n, c in t.cmds if n == "update"][0]
    assert ("--out" in repr(update)) == moves

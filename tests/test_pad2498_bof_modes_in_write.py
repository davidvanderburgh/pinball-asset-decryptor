"""PAD-2498: a Dune or Winchester Write carries the custom modes inside the update's one game program."""
import hashlib
import os
from types import SimpleNamespace

import pytest

from pinball_decryptor.core import staged_modes
from pinball_decryptor.plugins.bof import custom_modes as CM
from pinball_decryptor.plugins.bof import may_packer, pck_directory as pd
from pinball_decryptor.plugins.bof import pipeline as bp
from pinball_decryptor.plugins.bof import score_feed as BF
from pinball_decryptor.plugins.bof.executor import CommandError
from tests.test_bof_pck_directory import _build_encrypted_pck, _build_plaintext_pck

WIN = "winchester-2026.04.29"
MK = CM.mk()
FILES = [(b".godot/exported/aaa.scn", b"RSRC" + b"\x01" * 500),
         (b".godot/imported/snd.wav-abc.sample", b"RSRC" + b"\x02" * 1200),
         (b"project.binary", b"ECFG" + b"\x03" * 800)]


def _program(kind, files=FILES):
    if kind == "plain":
        return _build_plaintext_pck(b"\xCC" * 256, files)
    return _build_encrypted_pck(files, bytes(range(7, 39)), bytes(range(100, 132)))


def _read(path):
    """{path in the pack: bytes}, every entry's md5 checked."""
    d = pd.read(str(path))
    data = open(path, "rb").read()
    out = {}
    for e in d.entries:
        at = d.pck_off + d.base + e["ofs"]
        body = data[at:at + e["size"]]
        assert hashlib.md5(body).digest() == e["md5"], e["praw"]
        name = e["praw"].rstrip(b"\x00").decode()
        assert name not in out, "%s is in the pack twice" % name
        out[name[6:] if name.startswith("res://") else name] = body
    assert d.file_count == len(out)
    return out


def _pack(tmp_path, src, modes, name="out.x86_64"):
    out = tmp_path / name
    may_packer.pack_pck(str(src), str(tmp_path / "pck"), str(out), changed_pck=[], modes=modes)
    return out


def _pad(tmp_path, *modes):
    d = tmp_path / "staged"
    (d / "modes").mkdir(parents=True, exist_ok=True)
    (d / "pad_modes.gd").write_bytes(b"extends Node\n")
    for n in os.listdir(d / "modes"):
        os.remove(d / "modes" / n)
    for m in modes:
        (d / "modes" / m).write_bytes(b"name = " + m.encode())
    return MK.pack_adds(str(d))


# ---------------------------------------------------------------------------- what goes in
def test_the_files_their_list_and_their_stamp(tmp_path):
    adds = _pad(tmp_path, "a.mode")
    assert set(adds) == {"pad/pad_modes.gd", "pad/modes/a.mode", "pad/files.txt", "pad/stamp.txt", "pad/pad_boot.gd"}
    assert adds["pad/files.txt"] == b"13 modes/a.mode\n13 pad_modes.gd\n"
    assert b"\r" not in adds["pad/pad_boot.gd"] and b"PADBOOT: no custom modes" in adds["pad/pad_boot.gd"]
    again = _pad(tmp_path, "b.mode")
    assert again["pad/stamp.txt"] != adds["pad/stamp.txt"]


def test_our_line_joins_and_leaves_the_games_own_settings():
    line = 'PadModes="*res://pad/pad_boot.gd"'
    alone = MK.merge_override("")
    assert alone == "[autoload]\n\n%s\n" % line and MK.merge_override(alone) == alone
    assert MK.merge_override(alone, False) == ""
    own = '[autoload]\n\nMine="*res://mine.gd"\n\n[display]\n\nwindow/size=5\n'
    both = MK.merge_override(own)
    assert both.count("PadModes") == 1 and "Mine=" in both and "window/size=5" in both
    assert MK.merge_override(both, False) == own
    other = MK.merge_override("[display]\n\nwindow/size=5\n")
    assert other.startswith("[display]") and line in other
    assert MK.merge_override(other, False) == "[display]\n\nwindow/size=5\n"


@pytest.mark.parametrize("kind", ["plain", "encrypted"])
def test_the_program_takes_them_and_a_second_write_replaces_and_removes(tmp_path, kind):
    src = tmp_path / "game.x86_64"
    src.write_bytes(_program(kind))
    stock = _read(src)
    adds = _pad(tmp_path, "a.mode", "b.mode")
    one = _pack(tmp_path, src, adds, "one")
    got = _read(one)
    assert {k: got[k] for k in stock} == stock
    assert {k: got[k] for k in adds} == adds
    assert b"PadModes" in got["override.cfg"]

    fewer = _pad(tmp_path, "b.mode")
    two = _read(_pack(tmp_path, one, fewer, "two"))
    assert "pad/modes/a.mode" not in two and {k: two[k] for k in fewer} == fewer
    assert _read(_pack(tmp_path, tmp_path / "two", None, "kept")) == two

    assert _read(_pack(tmp_path, tmp_path / "two", {}, "none")) == stock


def test_the_games_own_settings_file_is_kept(tmp_path):
    src = tmp_path / "game.x86_64"
    own = b"[display]\n\nwindow/size=5\n"
    src.write_bytes(_program("plain", FILES + [(b"override.cfg", own)]))
    got = _read(_pack(tmp_path, src, _pad(tmp_path, "a.mode"), "one"))
    assert b"window/size=5" in got["override.cfg"] and b"PadModes" in got["override.cfg"]
    assert _read(_pack(tmp_path, tmp_path / "one", {}, "none"))["override.cfg"] == own


def test_a_folder_named_pad_that_is_not_ours_stays(tmp_path):
    src = tmp_path / "game.x86_64"
    src.write_bytes(_program("plain", FILES + [(b"pad/theirs.txt", b"hello")]))
    assert _read(_pack(tmp_path, src, _pad(tmp_path, "a.mode")))["pad/theirs.txt"] == b"hello"


def test_a_program_without_a_file_list_is_refused(tmp_path):
    src = tmp_path / "game.x86_64"
    src.write_bytes(b"\x7fELF" + b"\x00" * 4096)
    with pytest.raises(may_packer.PackerError):
        _pack(tmp_path, src, _pad(tmp_path, "a.mode"))


# ---------------------------------------------------------------------------- the Write step
def _pipe(tmp_path, monkeypatch, label=WIN, had=False, listed=True):
    monkeypatch.setenv("PAD_BOF_MODES_DIR", str(tmp_path / "home"))
    monkeypatch.setattr(staged_modes, "label_for", lambda *_a: label)
    p = bp.ModifyPipeline.__new__(bp.ModifyPipeline)
    p.original_fun, p.assets_dir, p.said = "w.fun", str(tmp_path), []
    p._log = lambda m, *a: p.said.append(m)
    p._detect_pck_directory = lambda _b: listed

    def run(cmd, timeout=0):
        assert "PADBOOT: no custom modes" in cmd
        if not had:
            raise CommandError(cmd, 1, "")
    p.executor = SimpleNamespace(run=run)
    return p


def _mode(text=None):
    d = CM.title_dir(WIN)
    src = next(n for n in sorted(os.listdir(d)) if n.endswith(".mode"))
    body = open(os.path.join(d, src), encoding="utf-8").read()
    with open(os.path.join(d, "90_mine.mode"), "w", encoding="utf-8") as f:
        f.write(body if text is None else text)


def test_write_takes_the_staged_modes(tmp_path, monkeypatch):
    p = _pipe(tmp_path, monkeypatch)
    _mode()
    adds = p._modes_for_pack("game.x86_64")
    assert "pad/modes/90_mine.mode" in adds and "pad/pad_modes.gd" in adds
    assert "The update carries" in p._modes_folder() and "custom mode" in p._modes_folder()


@pytest.mark.parametrize("had, want", [(False, None), (True, {})])
def test_with_none_staged_an_old_builds_modes_come_out(tmp_path, monkeypatch, had, want):
    p = _pipe(tmp_path, monkeypatch, had=had)
    assert p._modes_for_pack("game.x86_64") == want
    assert p._modes_folder() == ""


def test_a_bad_mode_is_left_out_loudly(tmp_path, monkeypatch):
    p = _pipe(tmp_path, monkeypatch)
    _mode("nonsense = 1\n")
    assert p._modes_for_pack("game.x86_64") is None
    assert any(m.startswith("Your custom modes were left out") for m in p.said)
    assert "left out" in p._modes_folder()


def test_a_game_program_without_a_file_list_says_so(tmp_path, monkeypatch):
    p = _pipe(tmp_path, monkeypatch, listed=False)
    _mode()
    assert p._modes_for_pack("game.x86_64") is None
    assert "no file list" in p._modes_folder()


def test_labyrinth_keeps_its_folder(tmp_path, monkeypatch):
    p = _pipe(tmp_path, monkeypatch)
    monkeypatch.setattr(CM, "route", lambda _l: "folder")
    assert p._modes_for_pack("game.x86_64") is None


# ---------------------------------------------------------------------------- the tabs
@pytest.mark.parametrize("game", ["dune", "winchester"])
def test_every_build_goes_in_the_update(game):
    labels = [t["label"] for t in CM.titles() if t["label"].startswith(game)]
    assert labels
    for label in labels:
        assert CM.route(label) == "update" and CM.build_why(label) == "" and BF.title_refusal(label) == ""
        assert "Write" in BF.note(label)
        with pytest.raises(ValueError):
            CM.build(label, "x")


def test_the_button_checks_the_modes_and_opens_write(tmp_path, monkeypatch):
    from tests.test_pad2156_bof_modes import _tab
    monkeypatch.setenv("PAD_BOF_MODES_DIR", str(tmp_path / "home"))
    fun = tmp_path / "winchester.fun"
    fun.write_bytes(b"x")
    t = _tab(str(fun))
    went = []
    t.window.select_tab = went.append
    t.log = lambda *_a: None
    t.bof_refresh()
    t.bof_build()
    assert went == ["write"] and t.state["bof"]["build"]["ok"]
    with open(os.path.join(CM.title_dir(WIN), "90_bad.mode"), "w", encoding="utf-8") as f:
        f.write("nonsense = 1\n")
    with pytest.raises(ValueError):
        t.bof_build()
    assert went == ["write"]

"""PAD-2204: the Spike 3 clip proof (tools/spike3_emu/proofs/clipproof.sh + clipproof.py) - the magenta measure and
its PASS / FAIL, the store-card reader the stage step reads a card store's files with, the switch names it hands
play.sh, and s3proof.sh's FILES= (a staged Try it folder, games.patch/ too). No rig: clipproof.sh runs it."""
import importlib.util
import os
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
PROOFS = ROOT / "tools" / "spike3_emu" / "proofs"


@pytest.fixture(scope="module")
def C():
    spec = importlib.util.spec_from_file_location("clipproof", PROOFS / "clipproof.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _frame(path, share):
    from PIL import Image
    img = Image.new("RGB", (1920, 1080), (12, 12, 12))
    if share:
        img.paste((255, 0, 255), (0, 0, int(1920 * share), 1080))
    img.save(path)
    return str(path)


def test_magenta_share(C, tmp_path):
    assert C.magenta(_frame(tmp_path / "a.png", 0)) == 0.0
    assert C.magenta(_frame(tmp_path / "b.png", 0.5)) == pytest.approx(50.0, abs=0.5)
    assert C.magenta(_frame(tmp_path / "c.png", 1)) == 100.0


@pytest.mark.parametrize("before,after,ok,word", [
    (0.0, [0.0, 38.5, 40.0], True, "PASS"),
    (0.0, [0.0, 9.9], False, "reached"),
    (0.0, [], False, "reached"),
    (12.0, [40.0], False, "before the start"),
])
def test_verdict_lines(C, before, after, ok, word):
    got, line = C.verdict(before, after)
    assert got is ok and line.startswith("PASS" if ok else "FAIL") and word in line


def test_measure_exit(C, tmp_path, capsys):
    b, a, n = _frame(tmp_path / "before.png", 0), _frame(tmp_path / "after_1s.png", 0.4), _frame(tmp_path / "x.png", 0)
    assert C.main(["measure", b, n, a]) == 0
    assert "PASS" in capsys.readouterr().out
    assert C.main(["measure", b, n]) == 1


def test_usage(C):
    assert C.main([]) == 2 and C.main(["stage", "only-one"]) == 2 and C.main(["what", "a", "b"]) == 2


def test_tree_reader(C, tmp_path):
    g = tmp_path / "games" / "game_x" / "assets"
    g.mkdir(parents=True)
    (g / "scene.radium").write_bytes(b"0123456789" * 1000)
    if hasattr(os, "symlink"):
        try:
            os.symlink("game_x", tmp_path / "games" / "link")
        except OSError:
            pass
    r = C.TreeReader(tmp_path / "games")
    root = r.read_inode(2)
    kids = {n: (ino, t) for n, ino, t in r._iter_dir(root)}
    assert kids["game_x"][1] == 2
    if "link" in kids:
        assert kids["link"][1] == 7 and r.read_symlink(r.read_inode(kids["link"][0])) == "game_x"
    node = r.read_inode(dict((n, i) for n, i, _t in r._iter_dir(r.read_inode(kids["game_x"][0])))["assets"])
    f = r.read_inode(next(i for n, i, _t in r._iter_dir(node) if n == "scene.radium"))
    assert f["size"] == 10000 and r.read_range(f, 5, 3) == b"567"
    assert b"".join(b for _o, b in r.read_file_chunks(f, chunk=4096)) == r.read_file_bytes(f)
    import hashlib
    assert C._file_md5(r, "game_x/assets/scene.radium") == hashlib.md5(b"0123456789" * 1000).hexdigest()
    assert C._file_md5(r, "game_x/nope") == ""


def test_open_card_store(C, tmp_path):
    (tmp_path / "games").mkdir()
    (tmp_path / "manifest.json").write_text('{"image": "/x/walking_dead_remastered_le-0_95_0_spike3.raw"}')
    r, image, close = C.open_card(str(tmp_path))
    assert isinstance(r, C.TreeReader) and image.endswith("0_95_0_spike3.raw")
    close()


def test_stage_refuses_unnamed_card(C, tmp_path, monkeypatch, capsys):
    from pinball_decryptor.core import preview
    monkeypatch.setattr(preview, "enabled", preview.enabled)      # stage switches the mode maker on: put it back
    card = tmp_path / "card"
    (card / "games").mkdir(parents=True)
    (card / "manifest.json").write_text('{"image": "/x/holiday_photos.raw"}')
    assert C.main(["stage", str(card), str(tmp_path / "out")]) == 2
    assert capsys.readouterr().out.startswith("REFUSED:")


class _Prof:
    shots = [("Tower target", 1), ("Left loop", 2), ("Captive ball", 4), ("Right ramp enter", 8), ("Right spinner", 16)]


def test_shots_and_switch_names(C):
    assert C.switch_name("Tower target") == "TOWER TARGET"
    assert C.pick_shots(_Prof, "Tower target") == ["Left loop", "Right ramp enter"]
    assert C.pick_shots(_Prof, "Tower target", "Captive ball|Left loop|Right spinner") == ["Captive ball", "Left loop"]

    class Plain:
        shots = [("A", 1), ("B", 2), ("C", 4)]
    assert C.pick_shots(Plain, "A") == ["B", "C"]


def test_scripts():
    sh = (PROOFS / "clipproof.sh").read_bytes()
    assert b"\r" not in sh and b"PAD_HIDDEN" not in sh            # s3proof.sh runs it hidden and muted
    for want in (b"clipproof.py\" stage", b"FILES=$FILES", b"PROOF=mode", b"CLIP TEST START (", b"measure"):
        assert want in sh
    s3 = (PROOFS / "s3proof.sh").read_text(encoding="utf-8")
    assert 'rm -rf "$W"/files/*' in s3 and "PAD_HIDDEN=1" in s3
    assert s3.index('cp -r "$FILES"/. "$W/files/"') > s3.index('"$W/files/mode.cfg"')   # over the defaults

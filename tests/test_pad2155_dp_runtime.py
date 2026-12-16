"""PAD-2155: custom modes on Dutch Pinball (The Big Lebowski): the dp half of the modes runtime and the Multi-boot
update's pad/vm/modes folder. Stand-ins only; the rig proof is in the ticket."""
import importlib.util
import os
import re
import sys
import types
import zipfile

import pytest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DP_EMU = os.path.join(REPO, "tools", "dp_emu")
RUNTIME = os.path.join(REPO, "tools", "proc_modes", "padmodes_dp.py")
if DP_EMU not in sys.path:
    sys.path.insert(0, DP_EMU)
import mkdpmulti  # noqa: E402


@pytest.mark.parametrize("rel", ["tools/proc_modes/padmodes_dp.py", "tools/padvm/padvm_proc.py"])
def test_runtime_stays_python2_plain(rel):
    """Both run inside the game's own Python 2.7: no f-strings, no keyword-only syntax, no nonlocal."""
    src = open(os.path.join(REPO, rel), encoding="utf-8").read()
    compile(src, rel, "exec")
    assert not re.search(r"""(?<![\w])f["']""", src)
    assert "nonlocal " not in src
    assert not re.search(r"def \w+\([^)]*\*,", src)


def _selector(tmp_path):
    sd = tmp_path / "sel"
    sd.mkdir()
    for n in ("dpselect", "dpprocsw", "padselect.sh", "font.ttf", "padvm_py.so"):
        (sd / n).write_bytes(b"x")
    return str(sd)


def _menu(tmp_path, **kw):
    a = types.SimpleNamespace(selector_dir=_selector(tmp_path), video_mode=None, modes=None)
    for k, v in kw.items():
        setattr(a, k, v)
    out = tmp_path / "u.zip"
    with zipfile.ZipFile(str(out), "w") as z:
        mkdpmulti._write_menu(z, "V", a, "conf", "builds", {}, None, None)
    with zipfile.ZipFile(str(out)) as z:
        return set(z.namelist())


def test_modes_folder_and_runtime_in_pad_vm(tmp_path):
    md = tmp_path / "modes"
    md.mkdir()
    (md / "dudetest.mode").write_text("name = Dude Test\nstart = leftJet\n")
    (md / "title.cfg").write_text("title = The Big Lebowski\n")
    (md / "padmodes.log").write_text("old run")
    names = _menu(tmp_path, modes=str(md))
    assert "V/pad/padvm_py.so" in names
    for n, _src in mkdpmulti.MODES_RUNTIME:
        assert "V/pad/vm/" + n in names
    assert {"V/pad/vm/modes/dudetest.mode", "V/pad/vm/modes/title.cfg"} <= names
    assert "V/pad/vm/modes/padmodes.log" not in names
    # a menu rewrite keeps pad/vm/ (and so pad/vm/modes/) from the old update
    assert re.match(r"^%s(b\d+|vm)/" % re.escape("V/pad/"), "V/pad/vm/modes/dudetest.mode")


def test_no_modes_no_vm(tmp_path):
    names = _menu(tmp_path)
    assert not any(n.startswith("V/pad/vm/") for n in names)


def test_modes_folder_without_a_mode_refused(tmp_path):
    md = tmp_path / "empty"
    md.mkdir()
    with pytest.raises(mkdpmulti.Refused):
        _menu(tmp_path, modes=str(md))


def test_score_goes_through_the_games_score_call(monkeypatch, tmp_path):
    """DpGame.score builds a game.scoring.ScoringEntry and calls the game's own score(); the display size is
    dp.Display.instance.size."""
    dp = types.ModuleType("dp")
    dp.Display = types.SimpleNamespace(instance=types.SimpleNamespace(size=(1366, 512)))
    gs = types.ModuleType("game.scoring")

    class ScoringEntry(object):
        def __init__(self, name, score, category=None, type=None):
            self.name, self.score, self.category, self.type = name, score, category, type

    class Scoring(object):
        SPINNER = ScoringEntry("spinner", 10, "cat", "typ")
    gs.ScoringEntry, gs.Scoring = ScoringEntry, Scoring
    game = types.ModuleType("game")
    game.scoring = gs
    for k, v in (("dp", dp), ("game", game), ("game.scoring", gs)):
        monkeypatch.setitem(sys.modules, k, v)
    spec = importlib.util.spec_from_file_location("padmodes_dp_t2155", RUNTIME)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)

    got = []

    class Main(object):
        def score(self, entry):
            got.append(entry)
    g = m.DpGame(Main())
    g.score(25000)
    assert len(got) == 1 and isinstance(got[0], ScoringEntry)
    assert (got[0].score, got[0].category, got[0].type) == (25000, "cat", "typ")
    assert m._display_size(Main()) == (1366, 512)

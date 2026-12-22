"""PAD-2259: the Modes tab was dead in every Mac and Linux app, which keep the package's code inside the program with no .py file
of it on disk. The build's own check of the app it made (webui/bundle_check.py) has to see such a gap."""
import importlib
import sys
import types
import zipfile

import pytest

from pinball_decryptor.core.module_copy import copy_of
from pinball_decryptor.webui import bundle_check as BC


def test_a_module_with_no_file_on_disk_is_copied(tmp_path, monkeypatch):
    archive = tmp_path / "app.zip"
    with zipfile.ZipFile(archive, "w") as z:
        z.writestr("pad2259pkg/__init__.py", "")
        z.writestr("pad2259pkg/beside.py", "WORD = 'beside'")
        z.writestr("pad2259pkg/mod.py", "from .beside import WORD\nSEEN = []\ndef see(x):\n    SEEN.append(x)\n    return SEEN\n")
    monkeypatch.syspath_prepend(str(archive))
    mod = importlib.import_module("pad2259pkg.mod")
    try:
        one, two = copy_of(mod, "pad2259_one"), copy_of(mod, "pad2259_two")
        assert one.WORD == "beside" and one.__name__ == "pad2259_one"
        one.see(1)
        assert (one.SEEN, two.SEEN, mod.SEEN) == ([1], [], [])
    finally:
        for name in [n for n in sys.modules if n.startswith("pad2259pkg")]:
            del sys.modules[name]


def _maker(tmp_path, titles, source="import json\n"):
    script = tmp_path / "mk2259.py"
    script.write_text(source, encoding="utf-8")
    return types.SimpleNamespace(mk=lambda: types.SimpleNamespace(__file__=str(script)), titles=lambda: titles)


def test_a_tab_that_did_not_load_is_named():
    good = types.SimpleNamespace(label="Audio", ns="audio", placeholder="")
    dead = types.SimpleNamespace(label="Modes", ns="modes", placeholder="This tab failed to load: no such file")
    assert BC.tab_problems([good, dead]) == ["Modes: This tab failed to load: no such file"]


def test_a_maker_without_its_builder_or_any_game_is_named(tmp_path):
    def gone():
        raise FileNotFoundError("no mkmodes.py")
    dead = types.SimpleNamespace(mk=gone, titles=lambda: [])
    assert "no mkmodes.py" in BC.maker_problems("Spooky", dead)[0]
    assert BC.maker_problems("Spooky", _maker(tmp_path, [])) == ["Spooky modes: no game it can make modes for"]


def test_a_game_pad_does_not_support_yet_is_no_fault_of_the_app(tmp_path):
    good = {"name": "A", "can_run": True, "why": ""}
    unsupported = {"name": "B", "can_run": False, "why": "its game does not export the engine"}
    no_file = {"name": "C", "can_run": False, "why": "No such file or directory: b.so"}
    assert BC.maker_problems("JJP", _maker(tmp_path, [good, unsupported])) == []
    assert BC.maker_problems("JJP", _maker(tmp_path, [good, no_file])) == ["JJP modes, C: No such file or directory: b.so"]


def test_a_python_module_the_app_left_out_is_named(tmp_path, monkeypatch):
    (tmp_path / "helper2259.py").write_text("import wave\n", encoding="utf-8")
    mod = _maker(tmp_path, [{"name": "A", "can_run": True}], "import json\nimport helper2259\n")
    assert BC.maker_problems("AP", mod) == []
    real = BC._have
    monkeypatch.setattr(BC, "_have", lambda name: name != "wave" and real(name))
    assert BC.maker_problems("AP", mod) == ["AP modes: helper2259.py needs Python's wave"]


def test_this_checkout_passes(capsys):
    assert BC.main() == 0, capsys.readouterr().out


@pytest.mark.parametrize("key", ["ap", "dp", "pb", "spooky"])
def test_a_rig_folder_alone_does_not_light_start(monkeypatch, key):
    """The rigs' folders are in the Mac and Linux apps now, for the Modes tab; the rigs still run on Windows only."""
    core = importlib.import_module("pinball_decryptor.webui.emulate_%s_core" % key)
    monkeypatch.setattr(core, "rig_available", lambda *a, **k: True)
    monkeypatch.setattr(core, "platform_ok", lambda *a, **k: False)
    assert not core.can_run()
    monkeypatch.setattr(core, "platform_ok", lambda *a, **k: True)
    assert core.can_run()

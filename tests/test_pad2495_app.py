"""PAD-2495: the Modes page's half of a mode's own code on Spooky, Barrels of Fun, Pinball Brothers, American Pinball and
Dutch Pinball: made, edited, checked, duplicated, deleted, saved to a file and copied to another game."""
import os

import pytest

from pinball_decryptor.core import mode_files as MF
from pinball_decryptor.core import staged_modes
from pinball_decryptor.plugins import mode_code
from tests.test_pad2485_mode_tools import _empty, _folders, _home  # noqa: F401  (autouse: folders of the test's own)
from tests.webui_harness import web_app

CODED = ("spooky_modes", "pb_modes", "bof_modes", "ap_modes", "dp_modes")
#: a title per language, and what its file ends in
PAGES = [("ap", "apm", "ap_modes", "houdini"), ("dp", "dpm", "dp_modes", "big_lebowski"),
         ("spooky", "spk", "spooky_modes", "rick_and_morty"),
         ("spooky", "spk", "spooky_modes", "legends_of_tera"), ("spooky", "spk", "spooky_modes", "scooby_doo"),
         ("spooky", "spk", "spooky_modes", "jetsons"), ("bof", "bof", "bof_modes", "dune"),
         ("pb", "pb", "pb_modes", "queen")]


def _coded(cap):
    mod = staged_modes.module(cap)
    return [t["label"] for t in mod.titles() if t["can_run"] and mode_code.lang(mod, t["label"])]


@pytest.mark.parametrize("cap", CODED)
def test_a_code_mode_is_made_copied_and_deleted_with_its_code(cap):
    labels = _coded(cap)
    if not labels:
        pytest.skip("no code on %s yet" % cap)
    seen = set()
    for label in labels:
        mod = staged_modes.module(cap)
        ext = mode_code.lang(mod, label).ext
        if ext in seen:
            continue
        seen.add(ext)
        h = _home(cap, label)
        fn = mod.new_mode(label, "Night Rush", "code")
        assert mod.mode_kind(label, fn) == "code"
        assert os.path.isfile(os.path.join(h.folder, "night_rush" + ext))
        two = mod.duplicate_mode(label, fn)
        assert mod.read_mode(label, two)["code"] == "night_rush_2"
        port = mod.load_port(label)
        probs = [p for p in MF._check(mod, h.folder, port) if "is not built yet" not in p and "no start rule" not in p]
        assert probs == [], probs
        mod.delete_mode(label, fn)
        assert not os.path.exists(os.path.join(h.folder, "night_rush" + ext))
        assert os.path.isfile(os.path.join(h.folder, "night_rush_2" + ext))
        assert mode_code.brief(mod, label, two, "This Game").count("\n") >= 5
        _empty(h)


def test_a_mode_file_carries_the_code(tmp_path):
    h = _home("ap_modes", "houdini")
    fn = h.mod.new_mode(h.label, "Night Rush", "code")
    path = os.path.join(h.folder, "night_rush.py")
    text = open(path, encoding="utf-8").read() + "\n# mine\n"
    mode_code.write(path, text)
    out = str(tmp_path / "modes.zip")
    MF.save_file(h, [fn], out)
    _empty(h)
    assert not os.path.exists(path)
    opened = MF.open_file(out)
    try:
        assert opened.has_code and [b.kind for b in opened.bundles] == ["code"]
        MF.load(h, opened)
        assert open(path, encoding="utf-8").read() == text
        # the same mode again is one that is here already; another one of its name can take its place
        assert MF.clashes(h, opened) == [] or MF.signature(opened.bundles[0]) == MF.signature(
            MF.read_bundle(h.mod, h.folder, h.mod.mode_files(h.label)[0]))
    finally:
        opened.close()


def test_code_goes_to_a_game_of_its_language_and_no_other(tmp_path):
    src, same, other = _home("ap_modes", "houdini"), _home("dp_modes"), _home("jjp_modes")
    fn = src.mod.new_mode(src.label, "Night Rush", "code")
    MF.copy_to(src, same, fn)
    got = same.mod.mode_files(same.label)
    assert [same.mod.mode_kind(same.label, f) for f in got] == ["code"]
    assert os.path.isfile(os.path.join(same.folder, "night_rush.py"))
    res = MF.copy_to(src, other, fn)
    said = str(vars(res))
    assert "Its own Python code" in said and "written in C++" in said
    assert not [n for n in os.listdir(other.folder) if n.endswith(".py")]


@pytest.mark.parametrize("mfr,ns,cap,part", PAGES)
def test_the_page_edits_a_modes_code(tmp_path, monkeypatch, mfr, ns, cap, part):
    from pinball_decryptor.core import preview
    from pinball_decryptor.webui import theme
    monkeypatch.setattr(preview, "enabled", lambda feature: feature == "modes")
    monkeypatch.setattr(theme, "detect_system_theme", lambda: "light")
    label = _home(cap, part).label
    monkeypatch.setattr(staged_modes.module(cap), "label_for_card", lambda *a, **k: label)
    with web_app(tmp_path, mfr=mfr) as w:
        svc = w.window.service("modes")
        w.call("ui.select_tab", "modes")
        stock = tmp_path / "stock.pkg"
        stock.write_bytes(b"x")
        w.run(lambda: w.window.extract_input_var.set(str(stock)))
        w.drain()
        w.run(getattr(svc, ns + "_refresh"))
        st = lambda: w.state("modes")[ns]                   # noqa: E731
        lang = st()["code_lang"]
        assert lang["name"] and lang["api"]
        w.call("modes.%s_new" % ns, "Night Rush", "code")
        w.drain()
        assert st()["kind"] == "code"
        with pytest.raises(Exception):                      # the code page sets it, never the form
            w.call("modes.%s_set" % ns, "code", "another")
        got = w.call("modes.%s_code_text" % ns)
        assert "start(" in got["text"] and not got["error"]
        assert w.call("modes.%s_code_save" % ns, got["text"] + "\n(((\n") == {"ok": True}
        w.drain()
        f = "night_rush" + lang["ext"]
        assert f in " ".join(st()["check"]["problems"])
        assert w.call("modes.%s_code_save" % ns, got["text"]) == {"ok": True}
        w.drain()
        left = [x for x in st()["check"]["problems"] if f in x]
        assert all(lang["builds"] and "is not built yet" in x for x in left), left       # C: built in the app's Linux
        assert "Its code is" in w.call("modes.%s_code_brief" % ns)

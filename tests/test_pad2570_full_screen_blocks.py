"""PAD-2570: a blocks mode over the whole window, and saved as a plain text file.

The save runs in-process against the web app's own calls; the full screen hook runs in Node with its UI imports
stubbed. The page itself is driven by scripts/drive_pad2570.py.
"""
import json
import os
import re
import shutil
import subprocess

import pytest

from tests.test_pad2195_palette_tips import _TABS, _src, _stub_imports
from tests.test_webui_modes import _project, preview_on  # noqa: F401 - a fixture
from tests.webui_harness import web_app

PROG = {"name": "RUSH", "seconds": 30, "scripts": [
    {"hat": {"kind": "mode_start"}, "do": [{"op": "score", "points": {"k": "num", "v": 1234567},
                                            "comment": "pays for getting here"}]}]}


@pytest.fixture
def page(tmp_path, preview_on):  # noqa: F811
    with web_app(tmp_path, mfr="stern") as w:
        _project(w, tmp_path / "proj")
        yield w


def test_a_mode_is_saved_as_the_script_tabs_text(page, tmp_path):
    asked = {}

    def ask(key, title, **k):
        asked.update(k)
        return str(tmp_path / "review")                     # typed with no ending
    page.window.ask_save = ask
    text = page.call("modes.blocks_script", PROG)["text"]
    got = page.call("modes.blocks_save_text", text, 'Rush: "2"')
    assert asked["initialfile"] == "Rush 2.txt" or re.fullmatch(r"Rush[ ]+2\.txt", asked["initialfile"])
    assert got == str(tmp_path / "review.txt")
    raw = open(got, "rb").read()
    assert raw.count(b"\n") == raw.count(os.linesep.encode()) and b"\r\r" not in raw
    said = open(got, encoding="utf-8").read()
    assert said.strip() == text.strip()
    assert "1234567" in said.replace(",", "").replace("_", "") and "pays for getting here" in said


def test_cancel_writes_nothing_and_a_refused_file_is_said(page, tmp_path, monkeypatch):
    from pinball_decryptor.webui import compat
    said = []
    monkeypatch.setattr(compat.messagebox, "showinfo", lambda *a, **k: said.append(a), raising=False)
    page.window.ask_save = lambda *a, **k: ""
    assert page.call("modes.blocks_save_text", "x", "Rush") is None and not said
    page.window.ask_save = lambda *a, **k: str(tmp_path / "no such folder" / "a.txt")
    assert page.call("modes.blocks_save_text", "x", "Rush") is None
    assert said and "could not be saved" in said[0][1]
    assert not (tmp_path / "no such folder").exists()


_RUN = r"""
let state = "m1", listener = null, overlay = null;
globalThis.document = { querySelector: () => overlay };
globalThis.window = { addEventListener: (t, f, cap) => { if (t === "keydown" && cap === true) listener = f; }, removeEventListener: () => {} };
const { useFull } = await import("./tabs/modes_blocks.js");
const { hooks } = await import("./core/ui.js");
const out = {};
const press = (o = {}) => { let took = false; listener({ key: "Escape", target: { tagName: "DIV" }, preventDefault: () => { took = true; }, stopImmediatePropagation: () => {}, ...o }); return took; };
const draw = (slug) => { hooks.i = 0; return useFull(slug); };
out.start = draw("m1")[0];
draw("m1")[1](); out.on = draw("m1")[0];
overlay = {}; out.menu = [press(), draw("m1")[0]]; overlay = null;
out.typing = [press({ target: { tagName: "TEXTAREA" } }), draw("m1")[0]];
out.other = [press({ key: "a" }), draw("m1")[0]];
out.esc = [press(), draw("m1")[0]];
draw("m1")[1](); out.next = draw("m2")[0]; out.none = draw("")[0];
console.log(JSON.stringify(out));
"""


def test_escape_leaves_full_screen_only_when_nothing_else_wants_it(tmp_path):
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not here")
    (tmp_path / "tabs").mkdir()
    (tmp_path / "package.json").write_text('{"type": "module"}', encoding="utf-8")
    src = _src("modes_blocks.js")
    _stub_imports(src, tmp_path)
    ui = tmp_path / "core" / "ui.js"
    ui.write_text(re.sub(r"export const (useState|useEffect) = .*\n", "", ui.read_text(encoding="utf-8")) + """
export const hooks = { i: 0, v: [] };
export const useState = (a) => { const k = hooks.i++; if (!(k in hooks.v)) hooks.v[k] = a; return [hooks.v[k], (x) => { hooks.v[k] = x; }]; };
export const useEffect = (f) => { f(); };
""", encoding="utf-8")
    (tmp_path / "tabs" / "modes_blocks.js").write_text(src, encoding="utf-8")
    shutil.copy(os.path.join(_TABS, "modes_palette_help.js"), str(tmp_path / "tabs" / "modes_palette_help.js"))
    (tmp_path / "run.js").write_text(_RUN, encoding="utf-8")
    r = subprocess.run([node, "run.js"], cwd=str(tmp_path), capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert r.returncode == 0, r.stderr[-2000:]
    assert json.loads(r.stdout) == {"start": False, "on": True, "menu": [False, True], "typing": [False, True],
                                    "other": [False, True], "esc": [True, False], "next": False, "none": False}


@pytest.mark.parametrize("name", ["modes.js", "modes_jjp.js"])
def test_both_editors_have_both_buttons(name):
    src = _src(name)
    assert 'full && "bk-full"' in src and "onFull=${onFull}" in src
    bar = re.search(r"<\$\{ProgramBar\}[^\n]*", src).group(0)
    assert "c=${c}" in bar and "name=${" in bar

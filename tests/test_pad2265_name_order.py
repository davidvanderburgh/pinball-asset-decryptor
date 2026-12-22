"""PAD-2265: the Modes list and the Blocks editor's dropdowns go by the name shown (A to Z, numbers as numbers), not by
the folder a mode was first saved in; what a person makes inside a mode keeps the order they made it in."""
import json
import os
import re
import shutil
import subprocess

import pytest

from pinball_decryptor.core import name_order as NO
from pinball_decryptor.plugins.stern import block_modes as BM
from tests.test_webui_modes import _project, _svc, preview_on  # noqa: F401 - a fixture
from tests.webui_harness import web_app

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
JS = os.path.join(ROOT, "pinball_decryptor", "webui", "static", "js", "tabs", "modes_blocks.js")
NAMES = ["drop_targets_2", "drop_targets_10", "drop_targets_1", "UserMode1", "Bonus round"]
WANT = ["Bonus round", "drop_targets_1", "drop_targets_2", "drop_targets_10", "UserMode1"]


def _js():
    with open(JS, encoding="utf-8") as f:
        return f.read()


def test_names_sort_as_a_person_reads_them():
    assert NO.by_name(NAMES) == WANT
    assert NO.by_name(["10", "b", "", None, "2", "x\u00b2", "A"]) == ["", None, "2", "10", "A", "b", "x\u00b2"]
    assert NO.by_name([("b", 1), ("B", 2), ("a", 3)], lambda x: x[0]) == [("a", 3), ("b", 1), ("B", 2)]


def test_the_list_and_the_start_block_show_renamed_modes_by_name(tmp_path, preview_on):  # noqa: F811
    with web_app(tmp_path, mfr="stern") as w:
        _project(w, tmp_path / "proj")
        svc = _svc(w)
        for i, name in enumerate(NAMES):
            slug = w.call("modes.new_blocks_mode", "aaa%d" % i)
            w.call("modes.blocks_save", slug, dict(w.state("modes")["code"]["blocks"]["program"], name=name))
        w.call("modes.new_blocks_mode", "MAIN")
        svc._refresh_all()
        rows = [r["name"] for r in w.state("modes")["rows"] if r["kind"] == "code"]
        assert rows == NO.by_name(WANT + ["MAIN"])
        assert [m["name"] for m in svc._blocks_choices()["modes"]] == WANT


@pytest.mark.parametrize("maker", ["jjp", "spooky", "pb", "bof"])
def test_every_makers_list_and_start_block_go_by_name(maker):
    with open(os.path.join(ROOT, "pinball_decryptor", "webui", "modes_%s.py" % maker), encoding="utf-8") as f:
        src = f.read()
    assert len(re.findall(r"NO\.by_name\(\w+\.list_modes\(", src)) == 2


@pytest.mark.skipif(not shutil.which("node"), reason="node runs the page's own sort")
def test_the_pages_sort_agrees_and_leaves_the_games_list_alone():
    src = _js()
    a = src.index("const AZ = new Intl.Collator")
    code = src[a:src.index("const byLabel")].replace("export function", "function")
    code += ("const l = %s; const o = az(l); console.log(JSON.stringify([o, l, az(l) === o, az(undefined),"
             " azThen(['b', 'new', 'a'], 'new')]));" % json.dumps(NAMES))
    out = json.loads(subprocess.run(["node", "-e", code], capture_output=True, check=True, timeout=60).stdout)
    assert out == [WANT, NAMES, True, [], ["a", "b", "new"]]


def test_the_new_challenge_entry_is_the_one_kept_last():
    assert 'azThen(ed.ch.challenges, "%s")' % BM.CHALLENGE_NEW in _js()


def test_what_the_person_made_keeps_its_order_and_the_games_lists_are_sorted():
    src = _js()
    assert not re.search(r"\baz\((ed\.vars|ed\.timers|ed\.prog)", src)
    assert src.count("options=${ed.vars.map(") == 4
    for name in ("shots", "lamps", "played", "sounds", "coils", "own_sounds"):
        assert not re.search(r"options=\$\{(ed\.)?ch\.%s \|\| \[\]\}" % name, src), name

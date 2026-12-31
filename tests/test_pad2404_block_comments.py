"""PAD-2404: a comment on a block or a script: kept with it, written as # lines in the script view, never in the build.

The page itself (the pen, its box, the hover) is driven by scripts/shot_pad2404.py.
"""
import copy
import importlib.util
import json
import os
import shutil
import subprocess
import sys

import pytest

from pinball_decryptor.plugins.jjp import block_modes as JB
from pinball_decryptor.plugins.pb import custom_modes as PM
from pinball_decryptor.plugins.stern import block_modes as BM
from pinball_decryptor.plugins.stern import mode_script as MS
from tests.test_pad1384_jjp_code_modes import FULL, _names
from tests.test_pad2306_duplicate_block import _RUN as _DUP_RUN
from tests.test_pad611_mode_script import every_program
from tests.test_pad612_mode_views import _UI, _stage

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WORDS = ("One line", "Two lines\nof it", "  indented\n\n# a hash, \"quotes\" */ and \\ \n", "\ttab", "Grüße 日本 \u2028 \x85 x",
         "\nstarts blank", "if x:")


def commented(program, words=WORDS):
    """(a copy with a comment on every script and block, how many)."""
    prog, n = copy.deepcopy(program), 0

    def put(d):
        nonlocal n
        d["comment"] = words[n % len(words)]
        n += 1

    def stack(do):
        for b in do or []:
            put(b)
            stack(b.get("then"))
            stack(b.get("else"))
    for s in prog["scripts"]:
        put(s["hat"])
        stack(s["do"])
    return prog, n


NESTED = {"name": "N", "scripts": [{"hat": {"kind": "mode_start"}, "do": [
    {"op": "if", "cond": {"k": "cmp", "op": "=", "a": {"k": "num", "v": 1}, "b": {"k": "num", "v": 1}},
     "then": [{"op": "log", "text": "a"}],
     "else": [{"op": "if", "cond": {"k": "cmp", "op": "<", "a": {"k": "num", "v": 1}, "b": {"k": "num", "v": 2}},
               "then": [{"op": "log", "text": "b"}, {"op": "end_mode"}], "else": None}]}]}]}


# ============================================================================ the script view
@pytest.mark.parametrize("make,kit", [(every_program, None), (lambda: BM.normalize(NESTED), None),
                                      (lambda: JB.normalize(FULL), JB)])
def test_script_round_trip_keeps_every_comment(make, kit):
    prog, n = commented(make())
    assert n > 4
    text = MS.to_script(prog, kit=kit)
    assert MS.from_script(text, kit=kit) == prog
    assert MS.from_script(text.replace("\n", "\r\n"), kit=kit) == prog
    assert '"comment"' not in text and "comment=" not in text


@pytest.mark.parametrize("odd", ["bell \x07", "form\x0cfeed", "cr\rhere", "  ", "", 7, None, ["x"]])
def test_a_comment_hash_lines_cannot_carry_still_round_trips(odd):
    prog, _n = commented(BM.normalize(NESTED), (odd,))
    assert MS.from_script(MS.to_script(prog)) == prog


def test_typed_comments_become_the_blocks_own():
    do = MS.from_script('name = "N"\n\n# the script\nwith on.mode_start():  # its end\n'
                        '    # over\n    #tight\n    score(points=5)  # after\n    log(text="# not one")\n'
                        '    if 1 == 1:  # why\n        end_mode()\n    else:\n        # inner\n        end_mode()\n')
    s = do["scripts"][0]
    assert s["hat"]["comment"] == "the script\nits end"
    assert s["do"][0]["comment"] == "over\ntight\nafter"
    assert "comment" not in s["do"][1] and s["do"][1]["text"] == "# not one"
    assert s["do"][2]["comment"] == "why"
    assert "comment" not in s["do"][2]["then"][0] and s["do"][2]["else"][0]["comment"] == "inner"


# ============================================================================ the build
def test_spike2_builds_the_same_with_comments():
    prog = every_program()
    noted, _n = commented(prog)
    assert BM.normalize(noted) == noted                                   # they are kept when the mode is saved
    assert BM.to_c(noted, "every") == BM.to_c(prog, "every")
    assert BM.problems(noted) == BM.problems(prog)


def test_jersey_jack_builds_the_same_with_comments():
    noted, _n = commented(FULL)
    assert commented(JB.normalize(FULL))[0] == JB.normalize(noted)
    assert JB.to_cpp(noted, "B", "b") == JB.to_cpp(FULL, "B", "b")
    assert JB.problems(noted, _names()) == JB.problems(FULL, _names())


def _tool(name, *path):
    p = os.path.join(ROOT, "tools", *path)
    sys.path.insert(0, os.path.dirname(p))
    spec = importlib.util.spec_from_file_location(name, p)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_pinball_brothers_builds_the_same_with_comments():
    B = _tool("pbblocks_t2404", "pb_modes", "pbblocks.py")
    port = PM.load_port("queen-2.1G")
    noted, _n = commented(NESTED)
    assert B.cfg_lines(noted, port, []) == B.cfg_lines(NESTED, port, [])


@pytest.mark.parametrize("label", ["rick_and_morty-2022.09.02", "scooby_doo-2025.12.01.09",
                                   "legends_of_tera-2025.10.08", "jetsons-V004"])
def test_spooky_builds_the_same_with_comments(label):
    S = _tool("mkspkmodes_t2404", "spooky_emu", "modes", "mkspkmodes.py")
    port, noted = S.load_port(label), commented(NESTED)[0]
    norm = S.spk().jb().normalize
    assert S.spk().blk_text(norm(noted), port) == S.spk().blk_text(norm(NESTED), port)


# ============================================================================ the editor
_RUN = _DUP_RUN[:_DUP_RUN.index("ed.duplicate(")] + r"""
const p = ["scripts", 0, "do", 0];
ed.setComment(p, "Why\nit is here");
ed.setComment([...p, "then", 0], "inner");
ed.setComment(["scripts", 0, "hat"], "the script");
out.set = await now();
ed.duplicate(["scripts", 0, "do"], 0);
ed.setComment(["scripts", 0, "do", 1], "the copy's own");
out.copied = await now();
ed.setComment(p, " \n ");
out.blank = await now();
pg.undo();
out.undone = await now();
ed.setComment(["scripts", 9, "hat"], "nothing there");
console.log(JSON.stringify(out));
"""


def test_the_editor_sets_clears_copies_and_undoes_a_comment(tmp_path):
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not here")
    stubs = _stage(tmp_path, ("modes_blocks.js", "modes_myblocks.js", "modes_shownum.js", "modes_palette_help.js", "modes_views.js"))
    names = set().union(*stubs.values()) - {"useState", "useRef", "useEffect", "call", "html"}
    (tmp_path / "core" / "ui.js").write_text(
        _UI + "".join("export const %s = () => null;\n" % n for n in sorted(names)), encoding="utf-8")
    js = os.path.join(ROOT, "pinball_decryptor", "webui", "static", "js")
    for name in ("colsort.js", "blockmotion.js", "motion.js", "undomark.js", "lightfx.js"):
        shutil.copy(os.path.join(js, "core", name), str(tmp_path / "core" / name))
    (tmp_path / "tabs" / "modes_dialogs.js").write_text("export const PlayButton = () => null;\n", encoding="utf-8")
    (tmp_path / "package.json").write_text('{"type": "module"}', encoding="utf-8")
    (tmp_path / "run.js").write_text(_RUN, encoding="utf-8")
    r = subprocess.run([node, "run.js"], cwd=str(tmp_path), capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert r.returncode == 0, r.stderr[-2000:]
    got = json.loads(r.stdout)
    s = got["set"][0]
    assert s["hat"]["comment"] == "the script"
    assert s["do"][0]["comment"] == "Why\nit is here" and s["do"][0]["then"][0]["comment"] == "inner"
    first, second = got["copied"][0]["do"][:2]
    assert first["comment"] == "Why\nit is here" and second["comment"] == "the copy's own"
    assert second["then"][0]["comment"] == "inner"
    assert "comment" not in got["blank"][0]["do"][0]
    assert got["undone"] == got["copied"]

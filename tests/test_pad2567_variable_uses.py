"""PAD-2567: the variables' table says how many times each variable is used, in this mode and in the ones sharing it."""
import glob
import json
import os
import pathlib
import shutil
import subprocess

import pytest

from pinball_decryptor.plugins.stern import block_modes as BM

ROOT = pathlib.Path(__file__).resolve().parent.parent
VIEWS = ROOT / "pinball_decryptor" / "webui" / "static" / "js" / "tabs" / "modes_views.js"


def var(name):
    return {"k": "var", "name": name}


PROGRAM = {
    "vars": [{"name": "Level", "shared": True}, {"name": "spare"}],
    "scripts": [
        {"hat": {"kind": "var_changed", "var": "Level", "test": "any"}, "do": [
            {"op": "change", "var": "level", "by": {"k": "op", "op": "add", "a": var("Level"), "b": var("Level")}},
            {"op": "if", "cond": {"k": "cmp", "op": ">=", "a": var("Level"), "b": {"k": "num", "v": 3}},
             "then": [{"op": "set", "var": "Level", "value": {"k": "num", "v": 0}}], "else": []}]}],
    "hud": {"on": True, "counters": [{"value": var("Level")}]},
    "info": {"on": True, "value": var("Level")},
    "bar": {"on": True, "fill": "value", "value": var("Level")},
    "meters": [{"value": var("Level")}],
}


def _refs(tmp_path, asked):
    node = shutil.which("node")
    if not node:
        pytest.skip("needs node")
    (tmp_path / "views.mjs").write_bytes(VIEWS.read_bytes())
    (tmp_path / "asked.json").write_text(json.dumps(asked), encoding="utf-8")
    (tmp_path / "run.mjs").write_text("""
import { readFileSync } from "node:fs";
import { varRefs } from "./views.mjs";
const asked = JSON.parse(readFileSync(new URL("./asked.json", import.meta.url), "utf-8"));
console.log(JSON.stringify(asked.map(([p, n]) => varRefs(p, n))));
""", encoding="utf-8")
    out = subprocess.run([node, str(tmp_path / "run.mjs")], capture_output=True, text=True, encoding="utf-8")
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


def test_every_place_counts_and_an_unused_one_is_none(tmp_path):
    assert BM.var_counts(PROGRAM) == {"level": 10}
    level, spare = _refs(tmp_path, [[PROGRAM, "Level"], [PROGRAM, "spare"]])
    assert spare == [] and len(level) == 10
    paths = ["/".join(map(str, r["path"])) for r in level]
    assert paths == ["scripts/0/hat"] + ["scripts/0/do/0"] * 3 + ["scripts/0/do/1", "scripts/0/do/1/then/0",
                                                                 "hud", "info", "bar", "meters"]
    assert [r["how"] for r in level[:2]] == ["starts", "sets"]


def test_the_page_and_the_project_count_the_examples_the_same(tmp_path):
    asked, want = [], []
    for path in sorted(glob.glob(str(ROOT / "tests" / "mode_examples" / "blocks" / "*.json"))):
        with open(path, encoding="utf-8") as f:
            found = json.load(f)
        prog = found.get("program", found)
        counts = BM.var_counts(prog)
        for v in prog.get("vars") or []:
            asked.append([prog, v["name"]])
            want.append(counts.get(v["name"].lower(), 0))
    assert sum(want) > 50
    assert [len(r) for r in _refs(tmp_path, asked)] == want


def test_other_modes_say_how_often_they_use_it(tmp_path):
    path = pathlib.Path(BM.blocks_path(str(tmp_path), "a"))
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps(dict(PROGRAM, name="A")), encoding="utf-8")
    c = tmp_path / "own.c"
    c.write_text("""/* pad_shared_level in a comment */
__attribute__((weak, visibility("hidden"))) long long pad_shared_level[5];   // pad_shared_level
void f(int p) { pad_shared_level[p] = pad_shared_level[p] + 1; }
""", encoding="utf-8")
    got = BM.var_uses(str(tmp_path), [("a", "a")], c_modes=[("own", "Own", str(c)), ("gone", "Gone", str(tmp_path / "no.c"))])
    assert [(u["slug"], u["name"], u["shared"], u["uses"]) for u in got] == [
        ("a", "Level", True, 10), ("a", "spare", False, 0), ("own", "level", True, 2)]


def test_a_renamed_variable_is_followed_by_the_meters_too():
    js = (VIEWS.parent / "modes_blocks.js").read_text(encoding="utf-8")
    rename = js[js.index("renameVar: (i, name)"):js.index("renameTimer: (i, name)")]
    assert "walk(d.meters)" in rename

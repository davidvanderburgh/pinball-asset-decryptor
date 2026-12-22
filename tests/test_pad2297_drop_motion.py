"""PAD-2297: a dropped file flies to its row and the row is swept once its replacement is set."""

import json
import os
import re
import shutil
import subprocess

import pytest

_STATIC = os.path.join(os.path.dirname(os.path.abspath(__file__)), os.pardir, "pinball_decryptor", "webui", "static")


def _read(*parts):
    with open(os.path.join(_STATIC, *parts), encoding="utf-8") as f:
        return f.read()


@pytest.mark.parametrize("tab", ["audio", "video", "images"])
def test_every_pick_on_the_tab_lands_on_its_row(tab):
    src = _read("js", "tabs", tab + ".js")
    assert re.search(r"<\$\{Table\}(?:(?!/>\s*\n).)*landing=\$\{landing\}", src, re.S), "the list has no landing"
    picks = re.findall(r'call\("%s\.choose(?:_selected)?"' % tab, src)
    landed = re.findall(r'landing\.land\(\w+, call\("%s\.choose(?:_selected)?"' % tab, src)
    assert picks and len(picks) == len(landed), "a replacement is picked without its row being swept"


def test_reduced_motion_stands_still():
    css = _read("css", "app.css")
    at = css.index(".tbl .tr.row-set::after { animation: none")
    block = css[css.rindex("@media", 0, at):at]
    assert "prefers-reduced-motion: reduce" in block
    assert "takes-file" in block


@pytest.mark.skipif(not shutil.which("node"), reason="needs Node to run the page's code")
def test_flight_and_lift(tmp_path):
    """The pure path, and the lift going up, moving to a dialog and coming down by itself."""
    src = _read("js", "core", "dropmotion.js")
    line = 'import { useRef, useState } from "../vendor/preact-htm.js";'
    assert line in src
    (tmp_path / "m.mjs").write_text(src.replace(line, "const useRef = null, useState = null;"), encoding="utf-8")
    (tmp_path / "t.mjs").write_text("""
const root = { dataset: {}, style: {} };
let scrim = null;
globalThis.document = { documentElement: root, querySelector: () => scrim };
const m = await import("./m.mjs");
const out = { near: m.flightPath(0, 0, 10, 0), far: m.flightPath(0, 0, 3000, 0) };
m.filesOver(true, 40); out.page = root.dataset.files;
scrim = {}; m.filesOver(true, 40); out.dialog = root.dataset.files;
await new Promise((r) => setTimeout(r, 200)); out.later = root.dataset.files || "";
m.filesOver(true); m.filesOver(false); out.down = root.dataset.files || "";
console.log(JSON.stringify(out));
""", encoding="utf-8")
    run = subprocess.run(["node", "t.mjs"], cwd=str(tmp_path), capture_output=True, text=True, timeout=60)
    assert run.returncode == 0, run.stderr
    got = json.loads(run.stdout)
    assert 280 <= got["near"]["ms"] < got["far"]["ms"] == 520
    assert got["near"]["mid"][1] < 0 and got["far"]["mid"] == [1500, -36]
    assert (got["page"], got["dialog"], got["later"], got["down"]) == ("page", "dialog", "", "")

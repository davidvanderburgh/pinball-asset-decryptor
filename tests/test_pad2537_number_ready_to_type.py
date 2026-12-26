"""PAD-2537: a number put in a block's slot can be typed over at once, and highlighted text can be seen."""
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

STATIC = Path(__file__).resolve().parents[1] / "pinball_decryptor" / "webui" / "static"
BLOCKS = (STATIC / "js" / "tabs" / "modes_blocks.js").read_text(encoding="utf-8")


def _run(tpl):
    """What typeOver does to the slot's box for a value of this kind, in order."""
    fn = re.search(r"^function typeOver\(.*?^}", BLOCKS, re.S | re.M).group(0)
    js = fn + """
const did = [], frames = [];
globalThis.requestAnimationFrame = (f) => frames.push(f);
const root = { querySelector: (q) => { did.push(q); return { focus: () => did.push("focus"), select: () => did.push("select") }; } };
typeOver(root, ["scripts", 0, "do", 1, "points"], %s);
while (frames.length) { did.push("frame"); frames.shift()(); }
console.log(JSON.stringify(did));
""" % json.dumps(tpl)
    out = subprocess.run([shutil.which("node"), "-e", js], capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


@pytest.mark.skipif(not shutil.which("node"), reason="node is not here")
def test_a_number_takes_the_keys_with_all_of_it_highlighted():
    assert _run({"k": "num", "v": 1000}) == [
        "frame", "frame", '[data-bk-slot="scripts/0/do/1/points"] input', "focus", "select"]


@pytest.mark.skipif(not shutil.which("node"), reason="node is not here")
def test_other_values_leave_the_keys_alone():
    assert _run({"k": "var", "name": "hits"}) == []


def test_both_ways_of_putting_a_number_in_do_it():
    assert "ed.set(path, t); typeOver(root, path, t);" in BLOCKS              # picked from the slot's menu
    assert "popSlot(zone, to.slot); typeOver(zone, to.slot, tpl);" in BLOCKS  # dropped from the palette


def _rgb(value):
    if value.startswith("#"):
        return [int(value[i:i + 2], 16) for i in (1, 3, 5)], 1.0
    *rgb, a = [float(x) for x in re.findall(r"[\d.]+", value)]
    return rgb, a


def _contrast(a, b):
    def lum(c):
        c = [x / 255 for x in c]
        c = [x / 12.92 if x <= .04045 else ((x + .055) / 1.055) ** 2.4 for x in c]
        return .2126 * c[0] + .7152 * c[1] + .0722 * c[2]
    hi, lo = sorted((lum(a), lum(b)), reverse=True)
    return (hi + .05) / (lo + .05)


@pytest.mark.parametrize("theme", [":root {", ":root.light {"])
def test_highlighted_text_stands_out_and_reads(theme):
    css = (STATIC / "css" / "app.css").read_text(encoding="utf-8")
    block = css[css.index(theme):]
    block = block[:block.index("\n}")]
    colour = lambda name: _rgb(re.search(r"--%s: ([^;]+);" % name, block).group(1).strip())  # noqa: E731
    mark, ink = re.search(r"^::selection \{ background: var\(--([\w-]+)\); color: var\(--([\w-]+)\);", css, re.M).groups()
    panel = colour("panel")[0]
    rgb, a = colour(mark)
    shown = [a * x + (1 - a) * y for x, y in zip(rgb, panel)]
    assert _contrast(shown, panel) > 1.9, "the highlight cannot be seen on a box"
    assert _contrast(shown, colour(ink)[0]) > 4.5, "highlighted text cannot be read"

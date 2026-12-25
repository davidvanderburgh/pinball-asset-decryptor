"""PAD-2471: bars, floating windows, the left menu, light / dark and plain lists move by the one motion system."""
import json
import re
import shutil
import subprocess

import pytest

from tests.test_pad2294_motion import ROOT, STATIC, read

node = pytest.mark.skipif(not shutil.which("node"), reason="needs node")
JS, APP = STATIC / "js", read(STATIC / "css" / "app.css")


def run(names, script):
    src = "".join("import * as %s from %s;\n" % (n, json.dumps((JS / "core" / f).as_uri())) for n, f in names.items())
    r = subprocess.run(["node", "--input-type=module"], input=src + script, capture_output=True, text=True,
                       encoding="utf-8", timeout=60)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


def test_every_bar_eases():
    rule = re.search(r"([^{}]*)\{ transition: width var\(--dur-slow\) var\(--ease-out\); \}", APP)[1]
    for bar in (".prog i", ".sx-bar i", ".md-ishare i", ".md-minibar i", ".mb-bar .b-prog"):
        assert bar in rule, bar
    assert ".ps-bar" not in rule                 # rows that change places: core/chartmotion.js useBars (PAD-2472)


def test_every_floating_window_opens_and_closes():
    floats = re.search(r'export const FLOATS = "([^"]+)"', read(JS / "core" / "motion.js"))[1].split(", ")
    opens = " ".join(re.findall(r"([^{}]*)\{ animation: pop-in var\(--dur-slow\)", APP))
    leaves = re.search(r"\.leaving:is\(([^{}]*)\{ animation: pop-out", APP)[1]
    for frame in floats:
        name = ".toolwin" if frame == ".toolwin-layer" else frame          # the layer holds the window that pops
        assert name in opens and name in leaves, frame


def test_a_dragged_window_leaves_its_transform_to_the_pop():
    for name in ("video.js", "originals.js"):
        assert not re.search(r"transform:\s*translate\(calc\(-50%", read(JS / "tabs" / name)), name


def test_the_fold_is_ready_to_ease_before_the_width_changes():
    """Reading the time settles the page's style: with the new width in it there is nothing left to ease from."""
    body = read(JS / "shell.js").split("export function applyBreakpoints()")[1].split("\n}")[0]
    assert body.index('dur("--dur-slow")') < body.index('cl.toggle("rail-moving"') < body.index('cl.toggle("w-rail"')


def test_one_place_puts_the_theme_on_the_page():
    owners = [p.name for p in JS.rglob("*.js") if "vendor" not in p.parts
              and re.search(r'classList\.toggle\("light"', read(p))]
    assert owners == ["theme.js"]


def test_lists_import_what_they_use():
    used = [p for p in JS.rglob("*.js") if "<${MoveList}" in read(p) and p.name != "movelist.js"]
    assert len(used) >= 10
    for p in used:
        assert re.search(r"import \{[^}]*\bMoveList\b[^}]*\} from \"[./a-z]*movelist\.js\"", read(p)), p.name


def test_the_tv_page_gets_the_apps_row_mover():
    from pinball_decryptor.core import phone_page as PP
    from tests.test_pad2292_phone_page import LOCAL
    from tests.test_pad2340_league import LeagueHub, _get
    assert 'from "./listmove.js"' in read(STATIC / "night" / "night.js")
    assert re.search(r'<script[^>]*type="module"[^>]*night\.js|<script[^>]*night\.js[^>]*type="module"', read(STATIC / "night" / "night.html"))
    server = PP.PhoneServer(LeagueHub(None), port=0, bind="127.0.0.1", home=PP._Home(read=lambda: dict(LOCAL))).start()
    try:
        code, body, head = _get(server, "/night/listmove.js")
    finally:
        server.close()
    assert code == 200 and "javascript" in head["Content-Type"]        # a browser refuses a module of another type
    assert body.replace(b"\r\n", b"\n") == (JS / "core" / "listmove.js").read_bytes().replace(b"\r\n", b"\n")
    assert b"import " not in body.split(b"export")[0]                  # the TV has none of the app's other files


ROWS = """
const row = (name, top, o = {}) => ({ name, offsetLeft: 0, offsetTop: top, offsetWidth: 90, offsetHeight: 20, offsetParent: {},
  moves: [], getAnimations: () => [], getClientRects: () => [1],
  animate(f, t) { this.moves.push([f, t]); return { finished: Promise.resolve(), cancel() {}, effect: {} }; }, ...o });
const box = (rows) => ({ children: rows, offsetTop: 0, offsetLeft: 0 });
"""


@node
def test_rows_glide_from_where_they_were_and_the_rest_stay():
    got = run({"L": "listmove.js"}, ROWS + """
const a = row("a", 0), b = row("b", 20), c = row("c", 40), all = box([a, b, c]);
const was = L.places(all);
a.offsetTop = 20; b.offsetTop = 0;
const n = L.glide(was, all, { ms: 240, easing: "linear" });
console.log(JSON.stringify([n, a.moves, b.moves, c.moves]));""")
    n, a, b, c = got
    assert n == 2 and c == []
    assert "-20px" in json.dumps(a[0][0][0]) and "20px" in json.dumps(b[0][0][0])
    assert a[0][1]["duration"] == 240


@node
def test_the_marker_runs_between_two_boxes():
    assert run({"R": "railmark.js"}, """
const a = { top: 0, x: 0 }, b = { top: 100, x: -10 };
console.log(JSON.stringify([R.between(a, b, 0), R.between(a, b, .5), R.between(a, b, 1)]));""") == [
        {"top": 0, "x": 0}, {"top": 50, "x": -5}, {"top": 100, "x": -10}]


@node
def test_match_the_system_follows_the_system():
    assert run({"T": "theme.js"}, """console.log(JSON.stringify([["dark", true], ["light", false], ["system", true],
  ["system", false], [undefined, true]].map(([t, l]) => T.lookOf(t, l))));""") == ["dark", "light", "light", "dark", "dark"]


@node
def test_two_rows_of_one_name_keep_their_own_keys():
    keys = run({"M": "movelist.js"}, """console.log(JSON.stringify(M.keyed(["x", "y", "x"], (r) => r).map(([r, k]) => k)));""")
    assert len(set(keys)) == 3 and keys == run({"M": "movelist.js"}, """
console.log(JSON.stringify(M.keyed(["x", "y", "x"], (r) => r).map(([r, k]) => k)));""")

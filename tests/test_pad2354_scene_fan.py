"""PAD-2354: Fan out on the Scenes tab - a scene's layers spread apart in depth, a click on one picks it.

Python hands the page every layer by itself: stacked up again they are the picture the page
showed, and their ids are the ones the page's list has.  An edit folds the fan, and a drawing
that comes back late is dropped.  The page's own maths (which layer is under the pointer, how a
drag slides onto a line) are pure functions, run here under Node.
"""

import json
import os
import re
import shutil
import subprocess
import threading
import time

import pytest
from PIL import Image

from pinball_decryptor.core import scene_layers
from tests.test_gui_scene_editor import _wait
from tests.test_pad2298_wipe import GD_PROJECT, GD_SCENE, _hit, _st, _Tab, stern  # noqa: F401

pytest.importorskip("numpy")
pytest.importorskip("PIL")

_CORE = os.path.join(os.path.dirname(__file__), os.pardir, "pinball_decryptor", "webui", "static", "js", "core")

_RUN = r"""
const { fanDepths, fanProject, fanUnproject, fanFit, fanPick } = await import("./fan.js");
const S = await import("./snap.js");
const out = {};
const size = [1360, 768];
// 20 layers of all sizes and places, as a scene has them, over a background
const layers = [{ id: null, box: [0, 0, 1360, 768] }];
for (let i = 0; i < 20; i++) layers.push({ id: i ? i : 0, box: [(i * 211) % 1000, (i * 97) % 600, 40 + (i * 53) % 320, 20 + (i * 31) % 150] });
const zs = fanDepths(layers.length, size[0]);
const view = { x: -100, y: -40, w: 1560, h: 848 };
const fit = fanFit(layers, size, view);
const seen = (l, i, fx, fy) => {
  const [u, v] = fanProject(l.box[0] + l.box[2] * fx - 680, l.box[1] + l.box[3] * fy - 384, zs[i], size[0]);
  return [680 + fit.x + u * fit.k, 384 + fit.y + v * fit.k];
};
let back = 0, inside = true;
out.missed = [];
layers.forEach((l, i) => {
  for (const [fx, fy] of [[0, 0], [1, 0], [0, 1], [1, 1], [0.5, 0.5], [0.13, 0.8]]) {
    const [x, y] = seen(l, i, fx, fy);
    if (x < view.x || y < view.y || x > view.x + view.w || y > view.y + view.h) inside = false;
    const q = fanUnproject((x - 680 - fit.x) / fit.k, (y - 384 - fit.y) / fit.k, zs[i], size[0]);
    back = Math.max(back, Math.abs(q[0] + 680 - l.box[0] - l.box[2] * fx), Math.abs(q[1] + 384 - l.box[1] - l.box[3] * fy));
  }
  // the middle of a layer picks that layer when what is in front of it is see-through there
  const [x, y] = seen(l, i, 0.5, 0.5);
  if (l.id != null && fanPick(layers, size, fit, x, y, (j) => j > i) !== i) out.missed.push(i);
});
out.back = back;
out.inside = inside;
out.grows = zs.every((z, i) => !i || z > zs[i - 1]);
const solid = () => false;
const stack = [{ id: null, box: [0, 0, 1360, 768] }, { id: "a", box: [200, 200, 900, 400] }, { id: "b", box: [200, 200, 900, 400] }];
const f2 = fanFit(stack, size, view), z2 = fanDepths(3, size[0]);
const [bu, bv] = fanProject(650 - 680, 400 - 384, z2[2], size[0]);
const at = [680 + f2.x + bu * f2.k, 384 + f2.y + bv * f2.k];
out.front = fanPick(stack, size, f2, ...at, solid);
out.through = fanPick(stack, size, f2, ...at, (i) => i === 2);
out.background = fanPick(stack, size, f2, ...at, () => true);
out.thin = fanPick(stack, size, f2, ...at, (i, x, y, near) => i !== 2 || !near);     // only just missed
out.nowhere = fanPick(stack, size, f2, -5000, 0, solid);

// the slide: it starts where the part was, never passes the line, ends exactly on it
const q = { pull: 0, hit: false, jump: null, from: 0, t0: null };
S.slidePull(q, 0, false, 0, null);
const run = [0, 20, 40, 60, 80, 100, 119, 120, 200].map((t) => S.slidePull(q, 5, true, 1000 + t, 400));
out.slide = run;
out.ends = [S.easeOnto(3, 1 / 3, 1), S.easeOnto(3, 1 / 3, 0), S.easeOut(0), S.easeOut(1)];
out.same = S.slidePull(q, 4, true, 1300, 400);        // still on that line: no new slide
const off = S.slidePull(q, 0, false, 1400, null);     // let go of it: it runs back from there
out.letGo = [off, S.slidePull(q, 0, false, 1530, null)];

// a box on a stage (Godot, American Pinball)
const o = { W: 1920, H: 1080, tol: 8, others: [{ x: 400.4, y: 100, w: 50, h: 50 }], objects: true, grid: false, size: 10, handle: "tl" };
const d = { mode: "move", sx: 10, sy: 10, box: [300, 300, 80, 40] };
const m = { ...d, ...S.stageDrag(d, 107, 27, o) };
out.move = [m.at, m.guides, S.stageDrop(m)];
const free = { ...d, ...S.stageDrag(d, 107, 27, null) };
out.free = [free.at, S.stageDrop(free)];
const r = { ...d, mode: "br", ...S.stageDrag({ ...d, mode: "br" }, 76, 13, { ...o, handle: "auto" }) };
out.right = [r.at, S.stageDrop(r)];
const c = { ...d, mode: "tl", ...S.stageDrag({ ...d, mode: "tl" }, 5000, 5000, o) };
out.crossed = S.stageDrop(c);
out.still = S.stageDrop({ ...d, mode: "br", at: [380, 340], snapped: [false, false] });
// a Spike 2 drag as the slide takes it
const drag = { go: true, mode: "move", dx: 300, dy: 4, snapped: [true, false], raw: { dx: 303, dy: 4 } };
out.vals = S.dragVals(drag);
out.none = [S.dragVals(null), S.dragVals({ mode: "move" })];
console.log(JSON.stringify(out));
"""


@pytest.fixture(scope="module")
def js(tmp_path_factory):
    if shutil.which("node") is None:
        pytest.skip("needs Node.js")
    tmp = tmp_path_factory.mktemp("fan")
    stubs = {}
    for name in ("fan.js", "snap.js"):
        with open(os.path.join(_CORE, name), encoding="utf-8") as f:
            src = f.read()
        (tmp / name).write_text(src, encoding="utf-8")
        for names, mod in re.findall(r"import \{([^}]*)\} from \"\./(\w+)\.js\"", src):
            stubs.setdefault(mod, set()).update(n.strip() for n in names.split(",") if n.strip())
    for mod, names in stubs.items():
        (tmp / (mod + ".js")).write_text("".join("export const %s = () => null;\n" % n for n in sorted(names)), encoding="utf-8")
    (tmp / "package.json").write_text('{"type": "module"}', encoding="utf-8")
    (tmp / "run.js").write_text(_RUN, encoding="utf-8")
    run = subprocess.run([shutil.which("node"), str(tmp / "run.js")], capture_output=True, text=True, timeout=60, cwd=str(tmp))
    assert run.returncode == 0, run.stderr
    return json.loads(run.stdout)


def test_the_pointer_finds_every_layer(js):
    assert js["missed"] == [] and js["back"] < 1e-6
    assert js["inside"] and js["grows"]


def test_what_is_in_front_is_picked_and_clear_parts_let_through(js):
    assert (js["front"], js["through"]) == (2, 1)
    assert js["background"] == -1 and js["nowhere"] == -1     # the background is no layer to pick
    assert js["thin"] == 2


def test_the_slide_ends_exactly_on_the_line(js):
    s = js["slide"]
    assert s[0] == 0 and s[-1] == 5 and s[-2] == 5
    assert s == sorted(s) and 0 < s[1] < 5 and s[6] < 5
    assert js["ends"] == [1 / 3, 3, 0, 1]
    assert js["same"] == 4
    assert js["letGo"] == [4, 0]


def test_a_box_on_a_stage_snaps_exactly_and_drops_as_before_when_free(js):
    assert js["move"][0] == [400.4, 317] and js["move"][1] == [{"x": 400.4}]
    assert js["move"][2] == {"dx": 100.4, "dy": 17}
    assert js["free"] == [[397, 317], {"dx": 97, "dy": 17}]
    assert js["right"][0] == [450.4, 343]
    assert js["right"][1] == {"box": [300, 300, 150.4, 43]}
    assert js["crossed"] == {"box": [379, 339, 1, 1]}
    assert js["still"] == {"box": None}


def test_only_what_is_shown_slides(js):
    assert js["vals"] == {"dx": {"at": 300, "pull": -3, "hit": True, "line": 300},
                          "dy": {"at": 4, "pull": 0, "hit": False, "line": 4}}
    assert js["none"] == [None, None]


# ---- the layers Python hands over -------------------------------------------------------------
def _stacked(fan):
    """The layers laid over one another again, as the page shows them folded."""
    out = None
    for l in fan["layers"]:
        with Image.open(l["src"]) as im:
            im = im.convert("RGBA")
            x, y, w, h = l["box"]
            assert im.size == (w, h)
            if out is None:
                assert l["id"] is None and im.size == tuple(fan["size"])
                out = im
            else:
                full = Image.new("RGBA", out.size, (0, 0, 0, 0))
                full.paste(im, (x, y))
                out = Image.alpha_composite(out, full)
    return out.convert("RGB")


def _close(a, path, tol=2):
    import numpy as np
    with Image.open(path) as im:
        b = np.asarray(im.convert("RGB"), dtype=int)
    a = np.asarray(a, dtype=int)
    assert a.shape == b.shape
    assert abs(a - b).max() <= tol


# This scene's parts add light over what is under them.  A picture of its own can't hold that
# exactly, so stacked up they are a shade off; the page shows the real picture once folded.
GLOW = 20


def _fanned(w):
    assert _wait(w, lambda: _st(w).get("tree_fan")), "no layers came"
    assert not _st(w)["tree_fan_busy"]
    return _st(w)["tree_fan"]


def test_spike2_layers_stack_up_to_the_picture_and_match_the_list(stern):  # noqa: F811
    w, _folder = stern
    assert w.call("text_scenes.tree_fan", True)
    fan = _fanned(w)
    _close(_stacked(fan), _st(w)["frames"][0], GLOW)
    ids = [l["id"] for l in fan["layers"][1:]]
    rows = {r["id"] for r in _st(w)["tree_view"]["layers"]}
    assert len(ids) > 1 and set(ids) <= rows
    w.call("text_scenes.tree_select", ids[0])                # what a click on a layer does
    assert _st(w)["tree_view"]["sel"] == ids[0]
    assert _st(w)["tree_fan"]                                # picking alone keeps the pictures
    w.call("text_scenes.tree_fan", True)                    # the preview lifts what is picked; the fan doesn't
    assert _wait(w, lambda: (_st(w).get("tree_fan") or fan)["rev"] != fan["rev"])
    assert [l["id"] for l in _st(w)["tree_fan"]["layers"][1:]] == ids
    w.call("text_scenes.tree_fan", False)
    assert _st(w)["tree_fan"] is None


def test_spike2_an_edit_folds_the_fan(stern):  # noqa: F811
    w, _folder = stern
    w.call("text_scenes.tree_fan", True)
    old = _fanned(w)
    w.call("text_scenes.tree_move", _hit(w, "Art"), 40, 0)
    assert _st(w)["tree_fan"] is None
    assert _wait(w, lambda: not _st(w).get("tree_busy"))
    w.call("text_scenes.tree_fan", True)
    new = _fanned(w)
    assert new["rev"] > old["rev"]
    _close(_stacked(new), _st(w)["frames"][0], GLOW)


@pytest.fixture
def godot(tmp_path):
    from pinball_decryptor.webui.godot_scenes import GodotScenes
    a = tmp_path / "assets"
    p = a / "godot_project"
    (p / "art").mkdir(parents=True)
    (p / "project.godot").write_text(GD_PROJECT, encoding="utf-8")
    (p / "main.tscn").write_text(GD_SCENE, encoding="utf-8", newline="")
    Image.new("RGB", (40, 30), (0, 200, 0)).save(str(p / "art" / "logo.png"))
    svc = GodotScenes(_LoopTab())
    svc.assets, svc.projects, svc.project = str(a), [str(p)], str(p)
    svc._refresh_list()
    svc.pick_scene("main.tscn")
    return svc


class _LoopTab(_Tab):
    """The tab with a UI loop: what a worker posts waits until ``turn()``."""
    def __init__(self):
        super().__init__()
        self.window = self.ctx = self.loop = self
        self.said, self.queue = [], []

    def post(self, fn, *args):
        self.queue.append((fn, args))

    def toast(self, text, *a, **k):
        self.said.append(text)

    def turn(self, n=1, timeout=20):
        end = time.time() + timeout
        while len(self.queue) < n and time.time() < end:
            time.sleep(0.01)
        assert len(self.queue) >= n, "the layers never came"
        q, self.queue = self.queue, []
        for fn, args in q:
            fn(*args)


def test_godot_layers_stack_up_to_the_picture_and_match_the_list(godot):
    tab = godot.tab
    assert godot.fan_out(True) and tab.state["godot"]["fan_busy"]
    tab.turn()
    st = tab.state["godot"]
    assert not st["fan_busy"]
    _close(_stacked(st["fan"]), st["img"])
    assert [(l["id"], l["name"]) for l in st["fan"]["layers"][1:]] == [("Logo", "Logo"), ("Box", "Box")]
    assert {l["id"] for l in st["fan"]["layers"][1:]} <= {n["path"] for n in st["nodes"]}
    godot.select("Logo")
    assert tab.state["godot"]["sel"] == "Logo" and tab.state["godot"]["fan"]
    godot.move("Box", 10, 0)
    assert tab.state["godot"]["fan"] is None
    godot.fan_out(True)
    tab.turn()
    st = tab.state["godot"]
    _close(_stacked(st["fan"]), st["img"])                   # the edit is in it
    godot.fan_out(False)
    assert tab.state["godot"]["fan"] is None


def test_layers_that_come_late_are_dropped(godot):
    tab = godot.tab
    godot.fan_out(True)
    end = time.time() + 20
    while not tab.queue and time.time() < end:
        time.sleep(0.01)
    godot.move("Box", 10, 0)                                 # edited before they were shown
    tab.turn()
    assert tab.state["godot"]["fan"] is None and not tab.state["godot"]["fan_busy"]


def test_a_scene_with_one_layer_says_so(godot):
    godot.set_visible("Box", False)
    godot.fan_out(True)
    godot.tab.turn()
    assert godot.tab.state["godot"]["fan"] is None
    assert godot.tab.said == ["This scene has only one layer."]


def test_ap_layers_stack_up_to_the_picture_and_match_the_list(tmp_path, monkeypatch):
    monkeypatch.setattr(scene_layers, "LONGEST", 10000)      # pixel for pixel
    from tests.test_pad2160_ap_defs import _project
    from pinball_decryptor.webui.ap_screens import ApScreens
    a = tmp_path / "card"
    a.mkdir()
    _project(a)
    (a / "tank" / "config").mkdir()
    (a / "tank" / "config" / "asset_list.yaml").write_text("UserInterface:\n    single_line: True\n")
    svc = ApScreens(_LoopTab())
    assert svc.open(str(a))
    st = svc.tab.state["ap"]
    page = next(p["id"] for p in st["pages"] if _items(svc, p["id"]) > 1)
    svc.pick_page(page)
    assert svc.fan_out(True)
    svc.tab.turn()
    st = svc.tab.state["ap"]
    _close(_stacked(st["fan"]), st["img"])
    names = {n["path"]: n["name"] for n in st["nodes"]}
    assert all(names[l["id"]] == l["name"] for l in st["fan"]["layers"][1:])
    top = st["fan"]["layers"][-1]["id"]
    svc.select(top)
    assert svc.tab.state["ap"]["sel"] == top and svc.tab.state["ap"]["fan"]
    svc.fan_out(False)
    assert svc.tab.state["ap"]["fan"] is None


def _items(svc, page):
    svc.pick_page(page)
    return len(svc.items)


def test_a_failed_drawing_lets_the_button_go():
    from pinball_decryptor.webui.scene_fan import FAILED, SceneFan
    got, said, posted = [], [], threading.Event()

    def post(fn, *a):
        fn(*a)
        posted.set()
    f = SceneFan(post, lambda fan, busy: got.append((fan, busy)), said.append, "fan")
    f.start("", lambda: 1 / 0)
    assert posted.wait(10)
    assert got == [(None, True), (None, False)] and said == [FAILED]
    assert f.clear() is False


def test_a_big_scene_is_saved_smaller_with_its_boxes_unchanged(tmp_path):
    size = (scene_layers.LONGEST * 2, 1000)
    layers = [("a", Image.new("RGBA", (600, 400), (255, 0, 0, 255)), (100, 50, 600, 400)),
              ("dot", Image.new("RGBA", (1, 1), (0, 255, 0, 255)), (5, 5, 1, 1))]
    rows = scene_layers.save(layers, Image.new("RGB", size), size, str(tmp_path), "s")
    assert [r["box"] for r in rows] == [[0, 0, *size], [100, 50, 600, 400], [5, 5, 1, 1]]
    assert [Image.open(r["src"]).size for r in rows] == [(scene_layers.LONGEST, 500), (300, 200), (1, 1)]

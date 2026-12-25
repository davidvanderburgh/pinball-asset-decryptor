"""PAD-2478: Compare projects wipes Project A over Project B, and a merged row flies into Project A (Undo brings it back)."""
import json
import os
import re
import shutil
import subprocess
import wave

import numpy as np
import pytest

from pinball_decryptor.core import project_compare as PC
from pinball_decryptor.webui import shellx_compare as SC
from tests.test_compare_projects import _pic, make  # noqa: F401
from tests.test_merge_projects import GREY, RED, _ids
from tests.test_pad2299_row_slide import bare, browser, files  # noqa: F401

STATIC = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "pinball_decryptor", "webui", "static")


def _read(*rel):
    with open(os.path.join(STATIC, *rel), encoding="utf-8") as f:
        return f.read()


class Win(SC.CompareMixin):
    ctx = app = None

    def __init__(self, a, b):
        self._cmp = PC.Comparison(a, b)
        self.st = {"compare": {"here": a, "there": b, "undo": "", "result": self._cmp_result(self._cmp)}, "job": None}
        self.puts = []

    def get(self, k):
        return self.st[k]

    def set(self, **kw):
        self.st.update(kw)
        self.puts.append(dict(self.st["compare"]))

    def _settings(self):
        return {}

    _running = _flush_tabs = lambda self: None
    _active_folder = lambda self: self.st["compare"]["here"]
    _cmp_reload = lambda self, folder, lines: None
    _tm_keep = lambda self, folder: True

    def _start_job(self, _title, _line, work, done):
        done(work(lambda *a: None, lambda: False), None)

    def pictures(self):
        return {r["name"]: r for r in self.st["compare"]["result"]["parts"]["pictures"]["rows"]}


@pytest.fixture
def win(make, monkeypatch):  # noqa: F811
    monkeypatch.setattr(SC, "off_loop", lambda _ctx, f: f())
    for box in ("askyesno", "showinfo", "showwarning"):
        monkeypatch.setattr(SC.compat.messagebox, box, lambda *a, **k: True)
    return Win(make("a", one=_pic(GREY), two=_pic(GREY), three=_pic(GREY)), make("b", one=_pic(RED), two=_pic(RED), three=_pic(RED)))


def test_a_merge_of_some_names_the_rows_that_went_and_undo_brings_them_back(win, monkeypatch):
    before = win.pictures()
    assert len(before) == 3 and len({r["k"] for r in before.values()}) == 3
    first = min(before.values(), key=lambda r: r["id"])
    during = []
    monkeypatch.setattr(SC.compat.messagebox, "showinfo", lambda *a, **k: during.append(dict(win.st["compare"])))
    assert win.compare_merge([first["id"]])
    st, after = win.st["compare"], win.pictures()
    assert first["name"] not in after and len(after) == 2
    assert all(after[n]["k"] == before[n]["k"] for n in after)
    assert st["moved"] == {"seq": 1, "way": "in", "keys": [first["k"]]}
    # while the message covers the lists the page is told to wait
    assert during[0]["telling"] is True and st["telling"] is False
    assert win.compare_undo_merge()
    st = win.st["compare"]
    assert st["moved"] == {"seq": 2, "way": "back", "keys": [first["k"]]}
    assert {n: r["k"] for n, r in win.pictures().items()} == {n: r["k"] for n, r in before.items()}


def test_the_page_stops_waiting_when_the_message_fails(win, monkeypatch):
    def broken(*a, **k):
        raise RuntimeError("window gone")
    monkeypatch.setattr(SC.compat.messagebox, "showinfo", broken)
    with pytest.raises(RuntimeError):
        win.compare_merge(_ids(win._cmp))
    assert win.st["compare"]["telling"] is False


def _tone(path, secs):
    t = np.arange(int(8000 * secs)) / 8000
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1), w.setsampwidth(2), w.setframerate(8000)
        w.writeframes((np.sin(t * 2000) * 9000).astype("<i2").tobytes())
    return str(path)


def test_the_waveforms_of_a_sound_row(tmp_path):
    files = [_tone(tmp_path / "a.wav", 1.0), _tone(tmp_path / "b.wav", 0.5)]

    class Cmp:
        rows = {"a0": {"files": files}, "a1": {"files": [files[0], ""]}, "v0": {"files": files}}
        row = lambda self, rid: self.rows.get(rid)
    svc = SC.CompareMixin.__new__(SC.CompareMixin)
    svc._cmp = Cmp()
    assert [round(d["seconds"], 1) for d in svc.compare_levels("a0")] == [1.0, 0.5]
    got = svc.compare_levels("a1")
    assert got[0] and got[1] is None
    assert svc.compare_levels("v0") is None and svc.compare_levels("a9") is None


def _node(code):
    node = shutil.which("node")
    if not node:
        pytest.skip("needs node")
    out = subprocess.run([node, "--input-type=module", "-e", code], capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert out.returncode == 0, out.stderr[-1500:]
    return json.loads(out.stdout)


def _module(*rel):
    """A page module's text, without its imports: what is run here is pure."""
    return re.sub(r"^import .*$", "", _read("js", *rel), flags=re.M)


def test_two_clips_keep_the_same_moment():
    got = _node(_module("core", "follow.js") + """
      console.log(JSON.stringify([followStep(1, 5, 1.01, false), followStep(1, 5, 1.1, false), followStep(1, 5, 3, false),
        followStep(1, 5, 2, true), followStep(4, 4, 6, false), followStep(1, 5, 2, false, 2)]));""")
    near, drift, far, paused, over, rate = got
    assert near == {"hold": False, "jump": None, "speed": 1}
    assert drift["jump"] is None and drift["speed"] == pytest.approx(1.2)
    assert far["jump"] == 3
    assert paused == {"hold": True, "jump": 2, "speed": 1}
    assert over == {"hold": True, "jump": None, "speed": 1}          # the shorter one stays on its last frame
    assert rate["jump"] is None and rate["speed"] == 1


def test_a_row_flies_from_its_place_and_back():
    there, back = _node(_module("core", "rowflight.js") + """
      const s = rowPath({ x: 10, y: 400 }, { x: 200, y: 40 }); console.log(JSON.stringify([s, backwards(s)]));""")
    assert there[0]["transform"] == "translate(10px,400px) scale(1)" and there[0]["opacity"] == 1
    assert there[-1]["transform"].startswith("translate(200px,40px)") and there[-1]["opacity"] == 0
    assert [s["transform"] for s in back] == [s["transform"] for s in there][::-1]
    assert [s["offset"] for s in back] == sorted(s["offset"] for s in back) and back[0]["offset"] == 0


def test_rows_brought_back_land_on_their_own_places(bare):  # noqa: F811
    """Measured while the list was still sliding them in, all of them landed on the first row."""
    got = bare().evaluate("""async () => {
      const { pickUp } = await import("/static/js/core/rowflight.js");
      landing = { list: { current: null }, row: null };
      touch(); show(all.filter((r) => !["r1", "r2", "r4"].includes(r.k))); await wait(600);
      touch(); show([...all]);
      const picked = pickUp(document.getElementById("app"), ["r1", "r2", "r4"]).map((r) => [r.el.dataset.rk, Math.round(r.y)]);
      const sliding = moving() > 0;
      await wait(600);
      return [sliding, picked, ["r1", "r2", "r4"].map((k) => [k, Math.round(document.querySelector(`[data-rk=${k}]`).getBoundingClientRect().top)])];
    }""")
    assert got[0] and got[1] == got[2]


def test_a_scene_is_shown_as_pictures():
    """A scene's row says which sides have it, as a video's does, but has no file to play."""
    line = re.search(r"const kindOf = .*?;\n", _read("js", "shellx_compare.js").replace("\r\n", "\n"), re.S).group(0)
    assert _node(line + """console.log(JSON.stringify([kindOf("scenes", { sides: [true, true] }), kindOf("pictures", {}),
        kindOf("video", { sides: [true, true], kind: "video" }), kindOf("audio", { sides: [true, false], kind: "sound" }),
        kindOf("themes", { say: ["a", "b"], sides: [] }), kindOf("themes", { sides: [] })]));""") == [
        "picture", "picture", "video", "sound", "", "picture"]


def test_the_line_can_be_dragged_over_the_whole_frame():
    m = re.search(r"^\.sxc-one > \.wipe-cover\s*\{([^}]*)\}", _read("css", "tabs", "shellx.css"), re.M)
    assert m and "position: absolute" in m.group(1) and "inset: 0" in m.group(1)

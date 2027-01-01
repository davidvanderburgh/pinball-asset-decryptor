"""PAD-2724: the share reel comes together on a strip of film.

The core hands out what the reel shows while it chooses, and draws it without the clips taken off; the window's service
keeps the choice between its two jobs; the strip itself (ReelStrip of js/shellx_reel.js) runs in a real browser.
"""

import functools
import json
import os
import re
import shutil
import subprocess
import threading

import numpy as np
import pytest

from pinball_decryptor.core import share_reel as S, staged_changes
from pinball_decryptor.core.audio import find_ffmpeg
from tests.test_origin_columns import _set_project, _wait
from tests.test_pad2299_row_slide import INIT, _Files, _Server, browser  # noqa: F401 - browser is a fixture
from tests.test_pad2342_share_reel import _plan, _sound, clips, project  # noqa: F401 - clips, project: fixtures
from tests.webui_harness import web_app

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WEBUI = os.path.join(ROOT, "pinball_decryptor", "webui")
FILMCUT = os.path.join(WEBUI, "static", "js", "core", "filmcut.js")
needs_ffmpeg = pytest.mark.skipif(not find_ffmpeg(), reason="needs ffmpeg")


# --------------------------------------------------------------------------------------------------------- the core
def _song(tmp_path, name, freq):
    p = tmp_path / name
    _sound(p, 6, freq)
    return S.Song(name, str(p), 0.0, 6.0)


def _reel(n=3, **kw):
    made = [S.Clip("video/c%d.mp4" % i, "C %d" % i, "new%d" % i, 0.0, 5.0 - i, None, old="old" if i else "") for i in range(n)]
    return S.Reel("T", made, kw.get("callouts", []), kw.get("songs", []), ["3 clips"], 1, kw.get("scratch", ""))


def test_a_clip_left_out_makes_the_video_shorter_and_leaves_the_choice_alone(tmp_path):
    folder = tmp_path / "scratch"
    folder.mkdir()
    reel = _reel(scratch=str(folder), callouts=[S.Callout("audio/a.wav", "a.wav", "Hello", 2.0)])
    less = S.without(reel, ["video/c0.mp4"], "Mine")
    assert [c.rel for c in less.clips] == ["video/c1.mp4", "video/c2.mp4"] and less.title == "Mine"
    assert less.no_original == 0 and reel.no_original == 1 and len(reel.clips) == 3 and reel.title == "T"
    assert reel.seconds - less.seconds == pytest.approx(5.0)
    less.close()
    assert folder.is_dir()                              # the choice's own
    with pytest.raises(S.ReelError):
        S.without(reel, [c.rel for c in reel.clips])
    got = S.parts(reel)
    assert [p["kind"] for p in got] == ["title", "clip", "clip", "clip", "callout", "end"]
    assert sum(p["seconds"] for p in got) == pytest.approx(reel.seconds) and len({p["key"] for p in got}) == len(got)
    reel.close()
    assert not folder.exists()


def test_filling_the_time_does_not_change_the_clips_it_picks_from():
    all_ = _reel().clips
    got = S._fill(all_, 7.0)
    assert [c.seconds for c in got] == [5.0, 2.0] and [c.seconds for c in all_] == [5.0, 4.0, 3.0]


@needs_ffmpeg
def test_a_reel_drawn_again_after_a_cancel_sounds_the_same(tmp_path):
    reel = _reel(songs=[_song(tmp_path, "a.wav", 300), _song(tmp_path, "b.wav", 500)])
    first = S._mix(reel, lambda: None)
    n = []

    def stop():
        n.append(1)
        if len(n) == 2:
            raise S.Cancelled()
    with pytest.raises(S.Cancelled):
        S._mix(reel, stop)
    assert np.array_equal(first, S._mix(reel, lambda: None))


@needs_ffmpeg
def test_the_strip_hears_of_the_clips_while_they_are_chosen(project, clips):  # noqa: F811
    other = project.parent / "other.mp4"
    subprocess.run([find_ffmpeg(), "-y", "-v", "error", "-i", str(clips["blue"]), "-vf", "hue=h=20", str(other)], check=True)
    staged_changes.save(str(project), {"video": {"video/Intro.mp4": str(clips["blue"]), "video/Outro.mp4": str(other)}})
    heard = []
    reel = _plan(project, chosen=lambda r: heard.append([(p["key"], p["seconds"]) for p in S.parts(r)]))
    assert [k for k, _s in heard[0]] == ["title", "end"]
    assert [len(h) - 2 for h in heard] == [0, 1, 2]     # one at a time, not all at the end
    assert heard[-1] == [(p["key"], p["seconds"]) for p in S.parts(reel)]
    out = os.path.join(reel.scratch, "x.jpg")
    assert S.still(reel.clips[0], out)
    from PIL import Image
    r, _g, b = Image.open(out).convert("RGB").resize((1, 1)).getpixel((0, 0))
    assert b > 150 > r                                  # the new side
    reel.close()


# ------------------------------------------------------------------------------------------------------- the window
class _Window:
    def __init__(self, w):
        self.w = w

    @property
    def st(self):
        return self.w.state("shellx")["reel"]

    def until(self, step, timeout=60):
        assert _wait(self.w, lambda: self.st and self.st["step"] == step, timeout), self.st
        return self.st

    def idle(self):
        assert _wait(self.w, lambda: not self.w.state("shellx")["job"], 60)


@pytest.fixture
def window(project, clips, tmp_path, monkeypatch):  # noqa: F811
    from pinball_decryptor.webui import compat
    monkeypatch.setattr(S, "CARD", 0.5)
    said = []
    monkeypatch.setattr(compat.messagebox, "askyesno", lambda t, m, **k: said.append(m) or False)
    monkeypatch.setattr(compat.messagebox, "showerror", lambda t, m, **k: said.append(m))
    out = tmp_path / "out.mp4"
    monkeypatch.setattr(compat.filedialog, "asksaveasfilename", lambda **k: str(out))
    folders = []
    make = S.pad_temp.mkdtemp

    def mkdtemp(prefix):
        folders.append(make(prefix=prefix))
        return folders[-1]
    monkeypatch.setattr(S.pad_temp, "mkdtemp", mkdtemp)
    shutil.copy(project / "video" / "Intro.mp4", project / "video" / "Second.mp4")
    with web_app(tmp_path / "app", mfr="stern", era="spike2") as w:
        _set_project(w, project)
        staged_changes.save(str(project), {"video": {"video/Intro.mp4": str(clips["blue"]), "video/Second.mp4": str(clips["green"])}})
        assert w.call("shellx.reel_open") is True
        win = _Window(w)
        assert _wait(w, lambda: not win.st["finding"])
        win.said, win.out, win.folders = said, out, folders
        yield win
        w.call("shellx.reel_close")
        win.idle()


def _colours(path):
    """The mean colour of the right half of a frame every quarter second."""
    raw = subprocess.run([find_ffmpeg(), "-v", "error", "-i", str(path), "-vf", "fps=4,crop=iw/2:ih/2:iw/2:ih/4,scale=1:1",
                          "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], capture_output=True, check=True).stdout
    return np.frombuffer(raw, np.uint8).reshape(-1, 3).astype(int)


@needs_ffmpeg
def test_a_clip_taken_off_the_strip_is_not_in_the_video(window):
    w, call = window.w, window.w.call
    assert call("shellx.reel_make", "T") is False       # nothing chosen yet
    assert call("shellx.reel_choose", "T") is True
    st = window.until("ready")
    keys = [p["key"] for p in st["strip"] if p["kind"] == "clip"]
    assert sorted(keys) == ["video/Intro.mp4", "video/Second.mp4"]
    assert all(os.path.isfile(p["pic"]) for p in st["strip"] if p["kind"] == "clip")

    def green():
        assert call("shellx.reel_make", "T") is True
        assert window.st["step"] == "draw"
        assert call("shellx.reel_leave_out", keys[0]) is False      # not under the pen
        window.until("ready")
        window.idle()
        c = _colours(window.out)
        return int(((c[:, 1] - c[:, 0] > 40) & (c[:, 1] - c[:, 2] > 40)).sum()), len(c)

    seen, full = green()
    assert seen > 2
    assert call("shellx.reel_leave_out", "title") is False
    assert call("shellx.reel_leave_out", "video/Second.mp4") is True
    assert call("shellx.reel_leave_out", "video/Intro.mp4") is False    # the last one stays
    none, short = green()
    assert none == 0 and short < full
    assert call("shellx.reel_put_back") is True and window.st["out"] == []
    assert green() == (seen, full)
    assert len([m for m in window.said if "is saved" in m]) == 3
    assert call("shellx.reel_card", "") is True and window.st["step"] == "ready"      # the same card: the choice stays
    assert call("shellx.reel_card", __file__) is True and window.st["step"] == "" and not window.st["strip"]
    w.drain()
    assert not [f for f in window.folders if os.path.exists(f)]


@needs_ffmpeg
def test_closing_while_the_clips_are_chosen_stops_it_and_leaves_nothing(window, monkeypatch):
    go, there = threading.Event(), threading.Event()
    real = S._choose_callouts

    def slow(pro):
        there.set()
        go.wait(30)
        return real(pro)
    monkeypatch.setattr(S, "_choose_callouts", slow)
    assert window.w.call("shellx.reel_choose", "T") is True
    assert there.wait(30)
    window.w.call("shellx.reel_close")
    assert not window.st
    assert window.w.call("shellx.reel_open") is True    # and opened again before it noticed
    go.set()
    window.idle()
    window.w.drain()
    assert window.st["step"] == "" and window.st["strip"] == [] and window.said == []
    assert not [f for f in window.folders if os.path.exists(f)]


@needs_ffmpeg
def test_closing_while_it_draws_still_makes_the_video(window):
    call = window.w.call
    call("shellx.reel_choose", "T")
    window.until("ready")
    assert call("shellx.reel_make", "T") is True
    call("shellx.reel_close")
    assert window.w.state("shellx")["job"]["reel"] == "draw"
    window.idle()
    assert _wait(window.w, lambda: window.said)
    assert window.out.stat().st_size > 5000 and "is saved" in window.said[0]
    assert not [f for f in window.folders if os.path.exists(f)]


@needs_ffmpeg
def test_a_cancelled_drawing_keeps_the_strip(window, monkeypatch):
    call = window.w.call
    call("shellx.reel_choose", "T")
    window.until("ready")
    real, go = S.frames, threading.Event()

    def slow(reel):
        for frame in real(reel):
            go.wait(30)
            yield frame
    monkeypatch.setattr(S, "frames", slow)
    assert call("shellx.reel_make", "T") is True
    call("shellx.job_cancel", window.w.state("shellx")["job"]["id"])
    go.set()
    st = window.until("ready")
    assert len([p for p in st["strip"] if p["kind"] == "clip"]) == 2 and not window.out.exists() and window.said == []


# --------------------------------------------------------------------------------------------------------- the page
def _node(code):
    node = shutil.which("node")
    if not node:
        pytest.skip("needs node")
    with open(FILMCUT, encoding="utf-8") as f:
        text = re.sub(r"^export ", "", f.read(), flags=re.M)
    out = subprocess.run([node, "--input-type=module", "-e", text + "\nconsole.log(JSON.stringify(%s));" % code],
                         capture_output=True, text=True, encoding="utf-8")
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


def test_the_playhead_goes_from_end_to_end_at_the_pace_of_each_piece():
    parts = "[{seconds:4},{seconds:5},{seconds:0.1},{seconds:4}]"
    got = _node("(() => { const p = %s, s = spans(p, 10); return { s, at: [0, 2, 4, 6.5, 9, 9.05, 13.1, 99].map((t) => headAt(p, s, t)) }; })()" % parts)
    assert [(g["x"], g["w"]) for g in got["s"]] == [(0, 40), (40, 50), (90, 14), (104, 40)]
    assert got["at"] == pytest.approx([0, 20, 40, 65, 90, 97, 144, 144])
    assert _node("[isOut(30, 60), isOut(-50, 60), isOut(50, 60)]") == [False, True, True]


PAGE = """<!doctype html><link rel="stylesheet" href="/static/css/app.css"><link rel="stylesheet" href="/static/css/tabs/shellx.css">
<link rel="stylesheet" href="/static/css/tabs/filmstrip.css"><body><div style="height:200px"></div><div id="app" style="width:900px"></div>
<script type="module">
import { html, render } from "/static/js/core/ui.js";
import { ReelStrip } from "/static/js/shellx_reel.js";
const root = document.getElementById("app");
window.parts = [{ kind: "title", key: "title", name: "T", seconds: 4 }, ...["a", "b", "c"].map((k) => ({ kind: "clip", key: k, name: "Clip " + k, seconds: 5 })),
  { kind: "end", key: "end", name: "T", seconds: 4 }];
window.taken = [];
window.show = (head) => { window.head = head; render(html`<${ReelStrip} parts=${parts} full=${60} head=${head ?? null}
  take=${head == null ? async (k) => { taken.push(k); window.parts = parts.filter((p) => p.key !== k); show(); return true; } : null} />`, root); };
window.keys = () => [...document.querySelectorAll(".sxr-tile")].map((e) => e.dataset.key);
window.box = (s) => { const r = document.querySelector(s).getBoundingClientRect(); return { x: r.x, y: r.y, w: r.width, h: r.height }; };
show();
window.ready_ = true;
</script>"""


class _Page(_Files):
    def do_GET(self):
        if self.path.split("?")[0] != "/":
            return super().do_GET()
        body = PAGE.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


@pytest.fixture(scope="module")
def files():
    srv = _Server(("127.0.0.1", 0), functools.partial(_Page, directory=WEBUI))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield "http://127.0.0.1:%d/" % srv.server_port
    srv.shutdown()
    srv.server_close()


@pytest.fixture
def page(browser, files):  # noqa: F811
    p = browser.new_page(viewport={"width": 1000, "height": 700})
    p.add_init_script(INIT)
    p.goto(files)
    p.wait_for_function("window.ready_ === true")
    p.wait_for_timeout(900)
    yield p
    p.close()


def _drag(page, key, dx, dy):
    b = page.evaluate("box('[data-key=\"%s\"]')" % key)
    x, y = b["x"] + b["w"] / 2, b["y"] + b["h"] / 2
    page.mouse.move(x, y)
    page.mouse.down()
    page.mouse.move(x + dx, y + dy, steps=6)


def test_a_clip_dragged_off_is_left_out_and_the_strip_closes_up(page):
    before = page.evaluate("[box('[data-key=\"b\"]'), box('[data-key=\"c\"]')]")
    _drag(page, "b", 10, 90)
    assert page.locator(".sxr-lift.out").count() == 1 and "leave it out" in page.locator(".sxr-lift").inner_text()
    lift = page.evaluate("box('.sxr-lift')")
    assert lift["x"] - before[0]["x"] == pytest.approx(10, abs=1) and lift["y"] - before[0]["y"] == pytest.approx(90, abs=1)
    page.mouse.up()
    page.wait_for_timeout(900)
    assert page.evaluate("taken") == ["b"] and page.evaluate("keys()") == ["title", "a", "c", "end"]
    assert page.evaluate("box('[data-key=\"c\"]').x") == pytest.approx(before[0]["x"], abs=1)
    assert page.locator(".sxr-lift").count() == 0 and page.evaluate("String(getSelection())") == ""


def test_a_clip_let_go_on_the_strip_or_held_through_escape_goes_back(page):
    _drag(page, "b", 60, 12)
    assert page.locator(".sxr-lift").count() == 1 and page.locator(".sxr-lift.out").count() == 0
    page.mouse.up()
    page.wait_for_timeout(500)
    _drag(page, "b", 0, 90)
    page.keyboard.press("Escape")
    page.wait_for_timeout(500)
    page.mouse.up()
    assert page.evaluate("taken") == [] and page.locator(".sxr-lift, .sxr-tile.lifted").count() == 0
    _drag(page, "title", 0, 90)                         # the title is not a clip
    assert page.locator(".sxr-lift").count() == 0
    page.mouse.up()


def test_delete_leaves_out_the_selected_clip_and_the_last_one_stays(page):
    page.locator('[data-key="b"]').click()
    page.keyboard.press("Delete")
    page.wait_for_timeout(100)
    assert page.evaluate("document.activeElement.dataset.key") == "c"
    page.keyboard.press("Backspace")
    page.wait_for_timeout(100)
    page.locator('[data-key="a"]').click()
    page.keyboard.press("Delete")
    page.wait_for_timeout(100)
    assert page.evaluate("taken") == ["b", "c"] and page.evaluate("keys()") == ["title", "a", "end"]


def test_the_playhead_runs_along_the_strip_and_nothing_can_be_dragged_then(page):
    page.evaluate("show(9)")
    page.wait_for_timeout(500)
    b = page.evaluate("[box('.sxr-head'), box('[data-key=\"b\"]')]")
    assert b[0]["x"] + 1 == pytest.approx(b[1]["x"], abs=1.5)
    _drag(page, "b", 0, 90)
    assert page.locator(".sxr-lift").count() == 0 and page.locator(".sxr-tile.take").count() == 0
    page.mouse.up()
    page.evaluate("document.documentElement.classList.add('still'); show(10)")
    assert page.locator(".sxr-head").count() == 0

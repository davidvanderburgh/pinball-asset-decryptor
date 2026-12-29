"""PAD-2285: "Search by content" on the Images and Video tabs.

The model itself (213 MB) is never downloaded here: a stand-in tells red,
green and blue apart, and runs behind the real helper process.
"""

import json
import os
import shutil
import subprocess
import sys
import time

import numpy as np
import pytest
from PIL import Image

from pinball_decryptor.core import checksums, payloads
from pinball_decryptor.core import picture_search as ps
from tests.webui_harness import web_app

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

HELPER = """
import sys, time
sys.path.insert(0, %r)
import numpy as np
from pinball_decryptor.core import picture_search as p, stem_split as s
how = sys.argv[1]
COLOURS = ["red", "green", "blue"]
class Ort:
    def __init__(self, *a):
        if how == "refuse":
            raise RuntimeError("no such model")
    def infer(self, name, x, out, shape):
        if how == "die":
            sys.stderr.write("killed by the test\\n"); sys.stderr.flush()
            s.os._exit(9)
        if how == "slow":
            time.sleep(0.4)
        v = np.random.default_rng(int(abs(x).sum()) %% 1000).normal(0, .05, shape)
        if name == b"pixel_values":
            assert x.shape == (1, 3, 224, 224) and x.dtype == np.float32
            c = x[0].mean((1, 2))
            if c.max() - c.min() > .05:
                v[0, c.argmax()] = 1
        elif x[0, 0] < 3:
            v[0, x[0, 0]] = 1
        return v.astype(np.float32)
class Words:
    def __init__(self, path):
        pass
    def row(self, text):
        w = text.split()[-1]
        n = COLOURS.index(w) if w in COLOURS else 3 + sum(map(ord, text))
        return [n] + [1] * 63
s._Ort, p.Tokenizer = Ort, Words
print("a library chatting on stdout", flush=True)
p.worker_main(sys.argv[1:])
""" % ROOT


@pytest.fixture
def model(tmp_path, monkeypatch):
    """The stand-in model, "downloaded"; the returned list picks how it
    behaves."""
    script = tmp_path / "helper.py"
    script.write_text(HELPER, encoding="utf-8")
    how = ["good"]
    monkeypatch.setenv("PAD_PAYLOAD_DIR", str(tmp_path / "payloads"))
    monkeypatch.setattr(ps, "_worker_command",
                        lambda: ([sys.executable, str(script)], None))
    monkeypatch.setattr(ps, "problem", lambda: "")
    monkeypatch.setattr(ps, "download_size", lambda *_a: 0)
    monkeypatch.setattr(ps, "ensure", lambda *a, **k: (how[0], "v", "w", "t"))
    real = ps.look

    def _look(path, kind):
        if kind == "video":             # a clip shows the colour it is named
            c = os.path.basename(path).split("_")[0]
            rgb = {"r": (255, 0, 0), "g": (0, 255, 0)}.get(c, (90, 90, 90))
            return [ps.prepare(Image.new("RGB", (16, 9), rgb))]
        return real(path, kind)
    monkeypatch.setattr(ps, "look", _look)
    return how


def _picture(path, colour, size=(40, 20)):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    Image.new("RGB", size, colour).save(path)


PICS = {"images/a_one.png": "red", "images/b_red.png": "blue",
        "images/c_two.png": "lime", "images/d_three.png": (250, 20, 20)}


def _files(root):
    return [(r, str(root / r), "image") for r in PICS]


@pytest.fixture
def pics(tmp_path):
    root = tmp_path / "proj"
    for rel, colour in PICS.items():
        _picture(str(root / rel), colour)
    return root


# ------------------------------------------------------------------- the words
@pytest.mark.parametrize("query, want", [
    ("explosion", True), ("king ghidorah", True), ("godzilla 2000", True),
    ("ca", False), ("  ", False), ("scene_textures", False), ("logo.png", False),
    ("video/intro", False), ("748d2b9b", False), ("278x300", False),
    ("1234", False), ("\u00e9l\u00e9phant", True)])
def test_what_reads_like_words(query, want):
    assert ps.searchable(query) is want


def test_the_tokenizer_takes_the_likeliest_pieces(tmp_path):
    vocab = [["<pad>", 0], ["</s>", 0], ["<unk>", 0], ["\u2581a", -2],
             ["\u2581red", -4], ["\u2581", -3], ["r", -5], ["e", -5],
             ["d", -5], ["\u2581re", -9], ["\u2581car", -4]]
    path = tmp_path / "t.json"
    path.write_text(json.dumps({"model": {"vocab": vocab}}), encoding="utf-8")
    t = ps.Tokenizer(str(path))
    assert t.ids("A  Red, car!") == [3, 4, 10, 1]
    assert t.ids("zz red") == [5, 2, 4, 1]     # unknown letters are one piece
    assert t.ids("?!") == [1]
    row = t.row("red " * 200)
    assert len(row) == ps.TOKENS and row[-1] == 1
    assert ps.phrase("  Red   CAR ") == "a picture of red car"


# ---------------------------------------------------------------- the pictures
def test_a_picture_keeps_its_shape_on_grey():
    got = ps.prepare(Image.new("RGBA", (100, 50), (255, 0, 0, 255)))
    assert got.shape == (224, 224, 3) and got.dtype == np.uint8
    assert tuple(got[112, 112]) == (255, 0, 0)
    assert tuple(got[5, 112]) == tuple(got[220, 112]) == (ps.GREY,) * 3
    clear = ps.prepare(Image.new("RGBA", (9, 9), (255, 0, 0, 0)))
    assert (clear == ps.GREY).all()


def test_where_a_clip_is_looked_at():
    assert ps.frame_times(None) == ps.frame_times(0) == [0.0]
    assert ps.frame_times(10) == [2, 5, 8]
    assert len(ps.frame_times(60)) == 6 and len(ps.frame_times(9999)) == 12
    assert all(0 < t < 60 for t in ps.frame_times(60))


def test_a_damaged_file_shows_nothing(tmp_path):
    bad = tmp_path / "bad.png"
    bad.write_bytes(b"not a picture")
    assert ps.look(str(bad), "image") == []
    assert ps.look(str(bad), "video") == []


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="needs ffmpeg")
def test_a_real_clip_is_looked_at_in_three_places(tmp_path):
    clip = str(tmp_path / "c.mp4")
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i",
                    "color=red:s=64x36:d=2:r=10", "-f", "lavfi", "-i",
                    "color=blue:s=64x36:d=2:r=10", "-filter_complex",
                    "concat=n=2", "-pix_fmt", "yuv420p", clip], check=True)
    got = ps.look(clip, "video")
    assert len(got) == 3
    assert got[0][112, 112].argmax() == 0 and got[2][112, 112].argmax() == 2


# ------------------------------------------------------------------- the index
def test_the_index_is_kept_and_only_new_pictures_are_looked_at(model, pics):
    asked = []
    h = ps.Helper(ps.ensure())

    def embed(p):
        asked.append(len(p))
        return h.pictures(p)
    try:
        ix = ps.Index(str(pics)).load()
        assert ps.update(ix, _files(pics), embed) == 4
        assert sum(asked) == 4 and os.path.isfile(ix.path)

        asked.clear()
        ix = ps.Index(str(pics)).load()
        assert ps.update(ix, _files(pics), embed) == 0      # kept between runs
        os.utime(pics / "images/a_one.png", (1, 1))         # touched
        shutil.copy(pics / "images/a_one.png", pics / "images/e_copy.png")
        more = _files(pics) + [("images/e_copy.png",
                                str(pics / "images/e_copy.png"), "image")]
        assert ps.update(ix, more, embed) == 0 and asked == []
        _picture(str(pics / "images/c_two.png"), "red", (30, 30))   # changed
        assert ps.update(ix, more, embed) == 1 and asked == [1]
        os.remove(pics / "images/e_copy.png")
        ps.update(ix, _files(pics), embed)
        assert set(ps.Index(str(pics)).load().files) == set(PICS)

        everyday = ps.everyday_vectors(h)
        assert everyday.shape == (len(ps.EVERYDAY), ps.DIM)
        red = h.words([ps.phrase("red")])[0]
        assert set(ix.search(red, everyday)) == {
            "images/a_one.png", "images/c_two.png", "images/d_three.png"}
        assert ps.Index(str(pics)).search(red, everyday) == {}
    finally:
        h.close()


def test_a_damaged_or_foreign_index_starts_again(model, pics, monkeypatch):
    h = ps.Helper(ps.ensure())
    try:
        ix = ps.Index(str(pics))
        ps.update(ix, _files(pics), h.pictures)
    finally:
        h.close()
    good = open(ix.path, "rb").read()
    assert len(ps.Index(str(pics)).load().files) == 4
    for bad in (b"", good[:len(good) // 2], b"PK\x03\x04 nonsense"):
        with open(ix.path, "wb") as f:
            f.write(bad)
        assert ps.Index(str(pics)).load().files == {}
    with open(ix.path, "wb") as f:
        f.write(good)
    with monkeypatch.context() as m:
        m.setattr(ps.Index, "_model", staticmethod(lambda: "another model"))
        assert ps.Index(str(pics)).load().files == {}
    assert len(ps.Index(str(pics)).load().files) == 4


def test_a_stopped_look_keeps_what_it_has(model, pics):
    ix = ps.Index(str(pics))
    seen = []

    def embed(p):
        seen.append(len(p))
        return np.eye(len(p), ps.DIM, dtype=np.float32)
    with pytest.raises(ps.Cancelled):
        ps.update(ix, _files(pics), embed, cancel=lambda: True)
    assert ps.update(ps.Index(str(pics)).load(), _files(pics), embed) == 4


@pytest.mark.parametrize("how, said", [
    ("refuse", "no such model"), ("die", "killed by the test")])
def test_the_helper_says_what_went_wrong(model, how, said):
    h = ps.Helper((how, "v", "w", "t"))
    try:
        with pytest.raises(ps.SearchError, match=said):
            h.pictures(np.zeros((1, 224, 224, 3), np.uint8))
    finally:
        h.close()


def test_the_index_is_not_one_of_the_games_files():
    assert ps.INDEX_NAME in checksums.TRACKING_SIDECARS


def test_the_model_is_pinned():
    for key in ps.MODELS:
        p = payloads.HOST_PAYLOADS[key]
        assert len(p.sha256) == 64 and p.size > 0
        assert "/resolve/" in p.url and "/resolve/main/" not in p.url


def test_the_app_can_start_as_the_helper():
    with open(os.path.join(ROOT, "installer", "pyinstaller_entry.py"),
              encoding="utf-8") as f:
        assert "--picture-worker" in f.read()


# -------------------------------------------------------------------- the tabs
def _wait(w, ns, cond, timeout=90.0):
    end = time.time() + timeout
    while time.time() < end:
        w.drain()
        st = w.state(ns)
        if cond(st):
            return st
        time.sleep(0.05)
    raise AssertionError("timed out: %r" % {
        k: st.get(k) for k in ("status", "content", "search", "sort")})


def _set(w, var, value):
    w.run(getattr(w.window, var).set, value)


def _shown(st):
    rows = [r for k in range(st.get("nchunks") or 0)
            for r in st.get("rows_%d" % k) or []]
    return [os.path.basename(rows[e]["r"]) for e in st["view"]
            if isinstance(e, int)]


def _open(w, pics):
    _set(w, "write_assets_var", str(pics))
    w.call("images.scan")
    _wait(w, "images", lambda s: len(_shown(s)) == 4 and not s.get("scanning")
          and "still" not in s["status"])


def _done(s):
    return s["content"]["on"] and not s["content"]["busy"]


@pytest.fixture
def scanned(tmp_path, pics, model):
    checksums.generate_checksums(str(pics))
    with web_app(tmp_path, mfr="jjp") as w:
        _open(w, pics)
        yield w


def test_the_filter_finds_pictures_by_what_they_show(scanned, pics):
    w = scanned
    c = w.state("images")["content"]
    assert c["offered"] and not c["on"] and not c["busy"]
    _set(w, "image_search_var", "red")
    st = _wait(w, "images", lambda s: "shown" in s["status"])
    assert _shown(st) == ["b_red.png"]                  # off: names only
    assert not (pics / ps.INDEX_NAME).exists()

    w.call("images.set_content", True)
    st = _wait(w, "images", lambda s: _done(s) and "by content" in s["status"])
    assert (pics / ps.INDEX_NAME).exists()
    assert "3 shown: 1 by name, 2 by content" in st["status"]
    assert _shown(st)[0] == "b_red.png"                 # names first
    assert set(_shown(st)[1:]) == {"a_one.png", "d_three.png"}
    assert st["sort"]["key"] == ""                      # best first, no column

    w.call("images.sort", "#0")                         # a click takes over
    st = _wait(w, "images", lambda s: s["sort"]["key"] == "#0")
    assert _shown(st) == ["a_one.png", "b_red.png", "d_three.png"]
    assert not st["sort"]["desc"]

    _set(w, "image_search_var", "green")
    st = _wait(w, "images", lambda s: "by content" in s["status"]
               and _shown(s) == ["c_two.png"])
    _set(w, "image_search_var", "")
    st = _wait(w, "images", lambda s: len(_shown(s)) == 4)
    assert "shown" not in st["status"]

    w.call("images.set_content", False)
    _set(w, "image_search_var", "green")
    _wait(w, "images", lambda s: _shown(s) == [])


def test_the_tick_is_kept_and_is_one_for_both_tabs(tmp_path, pics, model):
    checksums.generate_checksums(str(pics))
    with web_app(tmp_path, mfr="jjp") as w:
        w.call("video.set_content", True)
        w.drain()
        assert w.state("images")["content"]["on"]
        with open(tmp_path / "cfg" / "settings.json", encoding="utf-8") as f:
            kept = json.load(f)
        assert "search_by_content" in json.dumps(kept)
    with web_app(tmp_path / "again", mfr="jjp", settings=kept) as w:
        assert w.state("video")["content"]["on"]
        _open(w, pics)                                  # looks on its own
        _wait(w, "images", lambda s: (pics / ps.INDEX_NAME).exists()
              and _done(s))


def test_stop_and_continue(scanned, model):
    w = scanned
    model[0] = "slow"
    w.call("images.set_content", True)
    _wait(w, "images", lambda s: s["content"]["busy"]
          and "Looking at" in s["content"]["text"])
    w.call("images.content_stop")
    st = _wait(w, "images", lambda s: not s["content"]["busy"])
    assert st["content"]["stopped"] and st["content"]["on"]
    model[0] = "good"
    _set(w, "image_search_var", "blue")
    w.call("images.content_go")
    st = _wait(w, "images", lambda s: _done(s) and "by content" in s["status"])
    assert _shown(st) == ["b_red.png"] and not st["content"]["stopped"]


def test_a_build_or_extract_has_the_files_to_itself(scanned, model, pics):
    w = scanned
    model[0] = "slow"
    w.call("images.set_content", True)
    _wait(w, "images", lambda s: s["content"]["busy"])
    index = w.window._picture_index
    w.run(index.set_running, True)
    _wait(w, "images", lambda s: not s["content"]["busy"])
    w.run(index.kick)
    assert index.job is None
    model[0] = "good"
    w.run(index.set_running, False)
    _wait(w, "images", lambda s: _done(s) and len(index.index.files) == 4)


def test_what_went_wrong_is_shown(scanned, model):
    w = scanned
    model[0] = "refuse"
    w.call("images.set_content", True)
    st = _wait(w, "images", lambda s: s["content"]["error"])
    assert "no such model" in st["content"]["error"] and not st["content"]["busy"]
    model[0] = "good"
    w.call("images.set_content", False)
    assert w.state("images")["content"]["error"] == ""
    w.call("images.set_content", True)                  # ticked again: retried
    st = _wait(w, "images", _done)
    assert st["content"]["error"] == ""


def test_a_pc_that_cannot_says_why(tmp_path, monkeypatch):
    monkeypatch.setattr(ps, "problem", lambda: "Not on this one.")
    with web_app(tmp_path, mfr="jjp",
                 settings={"search_by_content": True}) as w:
        w.call("images.set_content", True)
        c = w.state("images")["content"]
        assert c["why"] == "Not on this one." and not c["on"] and not c["busy"]


def test_groups_with_the_best_match_come_first(scanned):
    w = scanned
    w.call("images.set_grouped", True)
    w.call("images.set_content", True)
    _set(w, "image_search_var", "green")
    st = _wait(w, "images", lambda s: _done(s) and "by content" in s["status"])
    assert any(not isinstance(e, int) for e in st["view"])      # the group


def test_the_video_filter_does_the_same(tmp_path, model):
    from tests.test_webui_video import _project, _rels, _scan
    root = _project(tmp_path, ("video/g_one.mp4", "video/r_two.mp4",
                               "video/x_green.mp4"))
    # the same bytes would be one clip to the index
    for i, p in enumerate(sorted((root / "video").iterdir())):
        p.write_bytes(bytes([i]) * 64)
    with web_app(tmp_path, mfr="jjp") as w:
        _scan(w, root)
        w.call("video.set_content", True)
        _set(w, "video_search_var", "green")
        st = _wait(w, "video", lambda s: _done(s)
                   and "by content" in s["status"])
        assert [r.split("/")[-1] for r in _rels(st)] == [
            "x_green.mp4", "g_one.mp4"]
        assert "2 shown: 1 by name, 1 by content" in st["status"]
        index = w.window._picture_index
        w.run(w.window._picture_index.close)
        assert index.job is None or not index.job["thread"].is_alive()
        assert index._reader is None


def test_every_maker_with_pictures_or_clips_is_offered_it():
    from pinball_decryptor.core.registry import all_manufacturers, load_plugins
    load_plugins()
    for m in all_manufacturers():
        c = m.capabilities
        assert ps.offered(m) == bool(getattr(c, "replace_image", False)
                                     or getattr(c, "replace_video", False))


def test_a_search_during_an_extract_starts_when_it_is_done(tmp_path, pics,
                                                           model):
    """PAD-2280 opens the tabs while the card is still being read."""
    import shutil
    from tests.test_pad2280_live_tabs import Run
    names = sorted(os.path.relpath(p, pics).replace(os.sep, "/")
                   for p in pics.rglob("*.png"))
    with web_app(tmp_path, mfr="stern", era="spike2") as w:
        run = Run(w, str(tmp_path / "live"))
        w.run(lambda: w.window.service("images").on_running(True, "extract"))
        w.call("ui.select_tab", "images")
        run.feed.expect("images", [(n, 0, 0) for n in names])
        for n in names:
            to = os.path.join(run.folder, *n.split("/"))
            os.makedirs(os.path.dirname(to), exist_ok=True)
            shutil.copy(pics / n, to)
            run.feed.landed(n, final=True)
        run.feed.settle()
        run.feed.kind_done("images")
        run.feed.settle()
        _wait(w, "images", lambda s: len(_shown(s)) == len(names))
        w.call("images.set_content", True)
        w.drain()
        c = w.state("images")["content"]
        assert c["waits"] and not c["busy"] and not c["error"]
        assert not os.path.exists(os.path.join(run.folder, ps.INDEX_NAME))
        run.end()
        w.run(lambda: w.window.service("images").on_running(False, "extract"))
        _set(w, "image_search_var", "green")
        st = _wait(w, "images", lambda s: _done(s)
                   and _shown(s) == ["c_two.png"])
        assert not st["content"]["waits"]
        assert ps.INDEX_NAME not in checksums.read_baseline_any(run.folder)


def test_a_search_in_a_retheme_map_list_stays_in_it(tmp_path, pics, model):
    """PAD-2288 opens the tabs on a fixed list of files: words, and what the
    pictures show, only look inside it, and closing it gives the rest back."""
    from tests.test_webui_video import _project, _rels, _scan
    rels = [os.path.relpath(p, pics).replace(os.sep, "/")
            for p in pics.rglob("*.png")]
    pick = [r for r in rels if r.endswith(("a_one.png", "c_two.png"))]
    assert len(pick) == 2 < len(rels)
    with web_app(tmp_path, mfr="jjp") as w:
        _open(w, pics)
        w.call("images.set_content", True)
        w.run(lambda: w.window.service("images").show_pick(
            "Left", pick, str(pics)))
        _set(w, "image_search_var", "red")
        st = _wait(w, "images", lambda s: _done(s)
                   and "by content" in s["status"])
        assert _shown(st) == ["a_one.png"]
        w.call("images.clear_pick")
        _set(w, "image_search_var", "red")
        _wait(w, "images", lambda s: set(_shown(s)) == {
            "a_one.png", "b_red.png", "d_three.png"})

        root = _project(tmp_path, ("video/g_one.mp4", "video/r_two.mp4",
                                   "video/x_green.mp4"))
        for i, p in enumerate(sorted((root / "video").iterdir())):
            p.write_bytes(bytes([i]) * 64)
        _scan(w, root)
        w.run(lambda: w.window.service("video").show_pick(
            "Left", ["video/g_one.mp4", "video/r_two.mp4"], str(root)))
        _set(w, "video_search_var", "green")
        st = _wait(w, "video", lambda s: _done(s)
                   and "by content" in s["status"])
        assert [r.split("/")[-1] for r in _rels(st)] == ["g_one.mp4"]

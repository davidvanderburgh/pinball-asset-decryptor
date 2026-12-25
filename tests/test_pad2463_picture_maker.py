"""PAD-2463: "Make a picture" paints a described picture for an Images slot,
on this PC.  The model is swapped for a tiny stand-in; nothing is downloaded."""

import dataclasses
import hashlib
import io
import json
import os
import sys
import time
import urllib.error

import pytest
from PIL import Image

from pinball_decryptor.core import (checksums, payloads, picture_maker as maker,
                                    stem_split)
from tests.test_webui_images import _set_folder, _settled, _wait
from tests.webui_harness import web_app

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

#: The helper with its models swapped.  The "library" says how it behaves.
HELPER = """
import json, os, sys, time
sys.path.insert(0, %r)
import numpy as np
from pinball_decryptor.core import picture_maker as m
how = json.load(open(sys.argv[1], encoding="utf-8"))["files"][0]
class Model:
    def __init__(self, library, model, roomy):
        if how == "refuse":
            raise RuntimeError("no such model")
        if how == "memory":
            raise RuntimeError("bad allocation")
    def close(self):
        pass
    def infer(self, name, x, out, shape):
        if out == b"sample":            # red on the left, blue on the right
            im = np.full(shape, -1, np.float32)
            half = shape[3] // 2
            im[:, 0, :, :half] = 1
            im[:, 2, :, half:] = 1
            return im
        assert x.shape == (1, 77) and x.dtype == np.int32
        return np.zeros(shape, np.float32)
    def run(self, feeds, wanted):
        if how == "slow":
            time.sleep(60)
        if how == "die":
            os._exit(9)
        return [np.zeros(wanted[0][1], np.float32)]
m._Model = Model
print("a library chatting on stdout", flush=True)
m.worker_main(sys.argv[1:])
""" % ROOT

MERGES = "#version\na b\nab c</w>\n"


@pytest.fixture
def files(tmp_path, monkeypatch):
    """``f(how)`` gives the files of a helper that behaves like that."""
    script = tmp_path / "helper.py"
    script.write_text(HELPER, encoding="utf-8")
    monkeypatch.setattr(maker, "_worker_command",
                        lambda: ([sys.executable, str(script)], None))
    (tmp_path / "merges.txt").write_text(MERGES, encoding="utf-8")
    (tmp_path / "vocab.json").write_text('{"abc</w>": 5}', encoding="utf-8")
    return lambda how="ok": maker.Files(
        how, "w", "p", "d", str(tmp_path / "merges.txt"),
        str(tmp_path / "vocab.json"))


# ------------------------------------------------------------------ the words
def test_the_word_cutter(tmp_path):
    cut = maker.Tokenizer.cut
    assert cut("It's  a CAT,\n12 bats!!") == [
        "it", "'s", "a", "cat", ",", "1", "2", "bats", "!!"]
    assert cut("L\u00f6we \u2013 \u65e5\u672c") == ["l\u00f6we", "\u2013", "\u65e5\u672c"]
    (tmp_path / "m").write_text(MERGES, encoding="utf-8")
    (tmp_path / "v").write_text('{"abc</w>": 5, "ab": 6, "a</w>": 7}',
                                encoding="utf-8")
    t = maker.Tokenizer(str(tmp_path / "m"), str(tmp_path / "v"))
    assert t.ids("abc a") == [5, 7]
    row = t.row("abc " * 200)
    assert len(row) == 77 and row[0] == maker.START and row[-1] == maker.END
    assert t.row("") == [maker.START] + [maker.END] * 76


@pytest.mark.parametrize("text", [
    "a naked woman", "NUDE", "eine nackte Frau", "sexy nurse", "p\u00f3rno",
    "una mujer desnuda"])
def test_sexual_descriptions_are_refused(text, tmp_path):
    assert maker.refusal(text)
    with pytest.raises(maker.MakeError, match="Sexual"):
        maker.make(text, (64, 64), str(tmp_path), None, 1)


@pytest.mark.parametrize("text", [
    "Moby Dick, the white whale", "a bottomless pit", "Essex castle", "peacock",
    "a knight in a breastplate", "a haunted castle, blood on the walls"])
def test_other_descriptions_are_not(text):
    assert maker.refusal(text) == ""


# ------------------------------------------------------------------- the size
@pytest.mark.parametrize("w,h", [
    (800, 450), (400, 400), (320, 96), (96, 320), (1360, 768), (128, 32),
    (1920, 100), (1, 1), (37, 901)])
def test_what_is_painted_suits_the_slot(w, h):
    pw, ph = maker.plan_size(w, h)
    assert pw % 64 == ph % 64 == 0
    assert 256 <= min(pw, ph) and max(pw, ph) <= 1024
    assert pw * ph <= 1.35 * maker.AREA
    if 0.3 < w / h < 3:
        assert 0.9 < (pw / ph) / (w / h) < 1.1
    im = maker.fit(Image.new("RGB", (pw, ph), "red"), w, h)
    assert im.size == (w, h) and im.mode == "RGB"


def test_the_outline_goes_on_the_picture():
    shape = Image.new("RGBA", (40, 20), (0, 0, 0, 0))
    shape.paste((9, 9, 9, 255), (10, 0, 30, 20))
    im = maker.fit(Image.new("RGB", (512, 512), "red"), 40, 20, shape)
    assert im.getpixel((0, 0))[3] == 0 and im.getpixel((20, 10)) == (255, 0, 0, 255)


def test_the_sampler():
    """The published numbers of the schedule, and that a model which knows
    the answer gets it back."""
    import numpy as np
    left, times = maker.schedule()
    assert times == [999, 759, 519, 279]
    assert left[0] == pytest.approx(0.99915) and left[999] == pytest.approx(0.00466, abs=1e-5)
    assert maker.guidance_row().shape == (1, 256)
    want = np.linspace(-1, 1, 4 * 32 * 48).reshape(1, 4, 32, 48)
    seen = []

    def guess(x, t):
        seen.append(t)
        return (x - np.sqrt(left[t]) * want) / np.sqrt(1 - left[t])
    got = maker.paint(guess, 384, 256, 3)
    assert seen == times and np.abs(got - want).max() < 1e-2


# ------------------------------------------------------------------- the making
def _make(files, out, **kw):
    out.mkdir()
    got, shares = [], []
    maker.make("abc", (80, 40), str(out), files, 5,
               on_picture=lambda *a: got.append(a),
               progress=lambda s, left: shares.append((s, left)), **kw)
    return got, shares


def test_four_pictures_one_by_one(tmp_path, files):
    orig = tmp_path / "orig.png"
    Image.new("RGBA", (80, 40), (1, 2, 3, 0)).save(orig)
    got, shares = _make(files(), tmp_path / "out", outline=str(orig))
    assert [g[0] for g in got] == [0, 1, 2, 3]
    for _n, plain, cut in got:
        with Image.open(plain) as im:
            assert im.size == (80, 40) and im.mode == "RGB"
            assert im.getpixel((5, 5)) == (255, 0, 0)
            assert im.getpixel((75, 5)) == (0, 0, 255)
        with Image.open(cut) as im:
            assert im.size == (80, 40) and im.getpixel((5, 5))[3] == 0
    assert shares[0] == (0, None) and shares[-1][0] == 1
    assert [s for s, _l in shares] == sorted(s for s, _l in shares)


@pytest.mark.parametrize("how,says", [
    ("refuse", "no such model"), ("memory", "short of memory"),
    ("die", "short of memory")])
def test_a_failure_is_said(tmp_path, files, how, says):
    with pytest.raises(maker.MakeError, match=says):
        _make(files(how), tmp_path / "out")


def test_stop_ends_the_helper_at_once(tmp_path, files):
    t = time.monotonic()
    began = []

    def progress(_s, _l):
        began.append(time.monotonic())
    (tmp_path / "out").mkdir()
    with pytest.raises(maker.Cancelled):
        maker.make("abc", (80, 40), str(tmp_path / "out"), files("slow"), 1,
                   progress=progress, cancel=lambda: bool(began))
    assert time.monotonic() - t < 45 and time.monotonic() - began[0] < 5


def test_a_picked_picture_is_kept_by_its_words(tmp_path):
    src = tmp_path / "x.png"
    src.write_bytes(b"x")
    name = lambda s: os.path.basename(maker.keep(str(src), str(tmp_path), s))  # noqa: E731
    assert name('a "cat"/dog: *') == "a catdog.png"
    assert name('a "cat"/dog: *') == "a catdog 2.png"
    assert name("???") == "picture.png" and name("con") == "con picture.png"
    assert name("../../up") == "up.png"
    assert name("a haunted castle on a cliff at night, full moon, bats") == (
        "a haunted castle on a cliff at night full moon.png")
    assert name("x" * 90) == "x" * 48 + ".png"
    assert os.listdir(tmp_path / checksums.MADE_PICTURES_DIR)


def test_the_folder_is_never_game_files():
    from pinball_decryptor.core import original_match, staged_changes
    assert checksums.MADE_PICTURES_DIR in checksums.NON_ASSET_DIRS
    assert checksums.MADE_PICTURES_DIR in staged_changes.OWN_DIRS
    assert checksums.MADE_PICTURES_DIR in original_match._EXTRACT_SKIP


# ---------------------------------------------------------------- the download
BODY = bytes(range(256)) * 40


@pytest.fixture
def big(tmp_path, monkeypatch):
    monkeypatch.setenv("PAD_PAYLOAD_DIR", str(tmp_path / "cache"))
    monkeypatch.setattr(payloads, "_RESUME_WAIT", 0)
    monkeypatch.setattr(payloads, "_CHUNK", 1000)
    return dataclasses.replace(
        payloads.HOST_PAYLOADS[maker.MODELS[2]], filename="big.bin",
        size=len(BODY), sha256=hashlib.sha256(BODY).hexdigest())


class _Reply(io.BytesIO):
    def __init__(self, body, status, headers):
        super().__init__(body)
        self.status, self.headers = status, headers


def _server(asked, ranges=True, cut=None, body=BODY):
    """Serves *body*, *cut* bytes at a time when that is given."""
    def opener(req, **_k):
        want = req.get_header("Range")
        asked.append(want)
        at = int(want[6:-1]) if want and ranges else 0
        if at >= len(body):
            raise urllib.error.HTTPError(req.full_url, 416, "no", {}, None)
        part = body[at:at + cut] if cut else body[at:]
        return _Reply(part, 206 if want and ranges else 200,
                      {"Content-Range": "bytes %d-%d/%d" % (at, len(body) - 1, len(body))}
                      if want and ranges else {})
    return opener


def test_a_cut_connection_is_picked_up(big):
    asked = []
    path = payloads.download(big, opener=_server(asked, cut=3000))
    assert open(path, "rb").read() == BODY and not os.path.exists(path + ".part")
    assert asked == [None, "bytes=3000-", "bytes=6000-", "bytes=9000-"]


@pytest.mark.parametrize("ranges", [True, False])
def test_a_stopped_download_carries_on(big, ranges):
    seen, asked = [], []
    with pytest.raises(payloads.DownloadCancelled):
        payloads.download(big, opener=_server(asked), cancel=lambda: len(seen) > 2,
                          progress=lambda d, _t: seen.append(d))
    assert payloads.part_size(big) == 3000
    seen = []
    path = payloads.download(big, opener=_server(asked, ranges),
                             progress=lambda d, _t: seen.append(d))
    assert open(path, "rb").read() == BODY and asked == [None, "bytes=3000-"]
    assert seen[0] == (4000 if ranges else 1000)


def test_a_wrong_file_is_not_kept(big):
    with pytest.raises(RuntimeError, match="checksum"):
        payloads.download(big, opener=_server([], body=BODY[::-1]))
    assert os.listdir(payloads.cache_root()) == []
    with pytest.raises(RuntimeError, match="wrong size"):
        payloads.download(big, opener=_server([], body=BODY + b"more"))
    assert os.listdir(payloads.cache_root()) == []


def test_no_connection_is_said_and_the_part_stays(big):
    def down(*_a, **_k):
        raise OSError("no route")
    with open(payloads.cache_path(big) + ".part", "wb") if os.makedirs(
            payloads.cache_root()) is None else None as f:
        f.write(BODY[:500])
    with pytest.raises(RuntimeError, match="huggingface.co"):
        payloads.download(big, opener=down)
    assert payloads.part_size(big) == 500


@pytest.fixture
def pinned(tmp_path, monkeypatch):
    """Tiny stand-ins for every file, served from memory."""
    monkeypatch.setenv("PAD_PAYLOAD_DIR", str(tmp_path / "cache"))
    monkeypatch.delenv("PAD_NO_TOOL_DOWNLOAD", raising=False)
    monkeypatch.setattr(payloads, "_RESUME_WAIT", 0)
    monkeypatch.setattr(stem_split, "platform_key", lambda: "win-x64")
    lib = tmp_path / "ort.dll"
    lib.write_bytes(b"lib")
    monkeypatch.setattr(stem_split, "library_path", lambda _k: str(lib))
    monkeypatch.setattr(stem_split, "LIBRARIES", {
        "win-x64": ("", 3, hashlib.sha256(b"lib").hexdigest())})
    bodies = {}
    for i, k in enumerate(maker.MODELS):
        body = bytes([65 + i]) * (1000 + i)
        p = dataclasses.replace(payloads.HOST_PAYLOADS[k], size=len(body),
                                sha256=hashlib.sha256(body).hexdigest())
        monkeypatch.setitem(payloads.HOST_PAYLOADS, k, p)
        bodies[p.url] = body
    asked = []

    def opener(req, **_k):
        asked.append(req.full_url)
        return _Reply(bodies[req.full_url], 200, {})
    monkeypatch.setattr(payloads.net, "urlopen", opener)
    return asked


def test_the_first_use_downloads_once(pinned, monkeypatch):
    total = sum(1000 + i for i in range(6))
    assert maker.download_size() == total
    seen = []
    files = maker.ensure(lambda d, t: seen.append((d, t)))
    assert seen[-1] == (total, total) and len(pinned) == 6
    assert maker.download_size() == 0
    # the painter finds its weights under the name it asks for
    beside = os.path.join(os.path.dirname(files.painter), "model.onnx_data")
    assert os.path.basename(files.painter) == "model.onnx"
    assert open(beside, "rb").read() == b"C" * 1002
    # the second time nothing is read or fetched again
    monkeypatch.setattr(payloads, "verify", None)
    assert maker.ensure() == files and len(pinned) == 6
    assert os.path.exists(files.words)


def test_a_changed_file_is_noticed(pinned):
    files = maker.ensure()
    with open(files.words, "wb") as f:
        f.write(b"z" * 1000)
    os.utime(files.words, (1, 1))
    maker.ensure()
    assert open(files.words, "rb").read() == b"A" * 1000 and len(pinned) == 7


def test_a_full_drive_is_said_first(pinned, monkeypatch):
    import collections
    Usage = collections.namedtuple("Usage", "total used free")
    monkeypatch.setattr(maker.shutil, "disk_usage", lambda _p: Usage(9, 9, 1000))
    with pytest.raises(maker.MakeError, match="free space"):
        maker.ensure()
    assert pinned == []


def test_a_small_computer_is_told(monkeypatch):
    monkeypatch.setattr(maker, "_memory", lambda: (4 * 1024 ** 3, None))
    monkeypatch.setattr(stem_split, "platform_key", lambda: "win-x64")
    assert "8 GB" in maker.problem()
    monkeypatch.setattr(maker, "_memory", lambda: (8 * 1024 ** 3, None))
    assert maker.problem() == ""


def test_the_pins_are_whole():
    for k in maker.MODELS:
        p = payloads.HOST_PAYLOADS[k]
        assert p.resume and len(p.sha256) == 64 and "/resolve/a85df6a8" in p.url
    assert len({payloads.HOST_PAYLOADS[k].filename for k in maker.MODELS}) == 6


# ------------------------------------------------------------------ the window
WIDE, SEAL = "pics/wide.png", "pics/seal.png"


def _open(tmp_path):
    proj = tmp_path / "proj"
    (proj / "pics").mkdir(parents=True)
    Image.new("RGB", (80, 40), "green").save(proj / WIDE)
    im = Image.new("RGBA", (60, 60), (0, 0, 0, 0))
    im.paste((9, 9, 9, 255), (15, 15, 45, 45))
    im.save(proj / SEAL)
    checksums.generate_checksums(str(proj))
    return proj


@pytest.fixture
def ready(files, monkeypatch):
    how = {"how": "ok"}
    monkeypatch.setattr(maker, "problem", lambda: "")
    monkeypatch.setattr(maker, "download_size", lambda: 0)
    monkeypatch.setattr(maker, "ensure", lambda *_a: files(how["how"]))
    return how


def _tab(w, proj):
    svc = w.window.service("images")
    _set_folder(w, proj)
    w.call("images.scan")
    _wait(w, _settled)
    assert WIDE in svc._by_rel
    return svc


def _until(w, svc, cond, timeout=15):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        w.drain()
        if cond(_mk(svc)):
            return True
        time.sleep(0.05)
    raise AssertionError("still %r" % _mk(svc))


def _mk(svc):
    return svc.get("mkpic") or {}


def test_offered_with_every_maker_that_replaces_pictures():
    from pinball_decryptor.core.registry import all_manufacturers
    got = [m.key for m in all_manufacturers() if maker.offered(m)]
    assert len(got) >= 5
    for m in all_manufacturers():
        assert maker.offered(m) == bool(m.capabilities.replace_image)


@pytest.mark.parametrize("mfr,era", [("stern", "spike2"), ("jjp", None), ("spooky", None)])
def test_describe_pick_use(tmp_path, ready, mfr, era):
    proj = _open(tmp_path)
    with web_app(tmp_path, mfr=mfr, era=era) as w:
        svc = _tab(w, proj)
        assert {"label": "Make a picture…", "act": "make"} in w.call("images.menu", SEAL, [SEAL])
        w.call("images.select", SEAL)
        assert svc.get("preview")["make"] is True
        assert w.call("images.act", "make", SEAL, [SEAL])
        d = _mk(svc)
        assert (d["open"], d["state"], d["w"], d["h"], d["cut"]) == (True, "ask", 60, 60, True)
        assert w.call("images.mp_start", "  abc \n castle ")
        assert _until(w, svc, lambda d: len(d["pics"]) == 4 and d["state"] == "ask")
        assert w.call("images.mp_use", 2, True)
        path = svc._assignments[SEAL]
        assert os.path.dirname(path) == os.path.join(str(proj), "Made pictures")
        assert os.path.basename(path) == "abc castle.png"
        with Image.open(path) as im:
            assert im.size == (60, 60)
            assert im.getpixel((0, 0))[3] == 0 and im.getpixel((20, 30)) == (255, 0, 0, 255)
        assert _mk(svc)["open"] is False
        # the kept picture is not a slot of its own
        w.call("images.scan")
        _wait(w, _settled)
        assert not [r for r in svc._by_rel if r.startswith("Made pictures")]
        # what was made is still there, and four more join it
        assert w.call("images.mp_open", SEAL) and len(_mk(svc)["pics"]) == 4
        w.call("images.mp_start", "abc")
        assert _until(w, svc, lambda d: len(d["pics"]) == 8 and d["state"] == "ask")
        # another slot starts empty, without the tick when it is solid
        folder = svc._mp_dir
        assert w.call("images.mp_open", WIDE)
        assert _mk(svc)["pics"] == [] and _mk(svc)["cut"] is False
        assert not os.path.exists(folder)


def test_stop_refuse_and_error(tmp_path, ready):
    proj = _open(tmp_path)
    with web_app(tmp_path, mfr="jjp") as w:
        svc = _tab(w, proj)
        w.call("images.mp_open", WIDE)
        assert w.call("images.mp_start", " ") is False
        assert "Describe" in _mk(svc)["error"]
        assert w.call("images.mp_start", "a nude") is False
        assert "Sexual" in _mk(svc)["error"] and svc._mp_job is None
        ready["how"] = "slow"
        assert w.call("images.mp_start", "abc")
        assert _until(w, svc, lambda d: d["said"].startswith(("Opening", "Getting", "Painting")))
        w.call("images.mp_close")
        w.call("images.mp_open", SEAL)              # the one at work comes back
        assert _mk(svc)["name"] == "wide.png" and _mk(svc)["state"] == "work"
        assert w.call("images.mp_cancel")
        assert _until(w, svc, lambda d: d["state"] == "ask")
        assert _mk(svc)["pics"] == [] and _mk(svc)["text"] == "abc"
        ready["how"] = "refuse"
        w.call("images.mp_start", "abc")
        assert _until(w, svc, lambda d: d["state"] == "error")
        assert "no such model" in _mk(svc)["error"] and not w.call("images.mp_use", 0)


def test_closing_the_app_ends_it(tmp_path, ready):
    proj = _open(tmp_path)
    ready["how"] = "slow"
    with web_app(tmp_path, mfr="jjp") as w:
        svc = _tab(w, proj)
        w.call("images.mp_open", WIDE)
        w.call("images.mp_start", "abc")
        assert _until(w, svc, lambda _d: svc._mp_dir)
        job, folder = svc._mp_job, svc._mp_dir
        w.run(svc.on_close)
        job["thread"].join(10)
        assert not job["thread"].is_alive() and not os.path.exists(folder)


def test_a_theme_takes_it_only_inside_a_scene(tmp_path, ready, monkeypatch):
    from pinball_decryptor.plugins.stern import scene_variants as SV
    from pinball_decryptor.webui import compat
    proj = _open(tmp_path)
    said, put = [], []
    monkeypatch.setattr(compat.messagebox, "showinfo", lambda *a, **_k: said.append(a[1]))
    monkeypatch.setattr(SV, "set_picture", lambda *a: put.append(a))
    with web_app(tmp_path, mfr="stern", era="spike2") as w:
        svc = _tab(w, proj)
        monkeypatch.setattr(svc, "_image_set", lambda: 2)
        monkeypatch.setattr(svc, "_set_state", lambda: (2, {}, {WIDE: ["row"]}))
        assert not w.call("images.mp_open", SEAL) and "not inside a scene" in said[0]
        w.call("images.mp_open", WIDE)
        w.call("images.mp_start", "abc")
        assert _until(w, svc, lambda d: len(d["pics"]) == 4)
        assert w.call("images.mp_use", 0, False)
        assert put[0][1:3] == (2, WIDE) and WIDE not in svc._assignments


def test_the_frozen_app_starts_the_helper():
    with open(os.path.join(ROOT, "installer", "pyinstaller_entry.py"), encoding="utf-8") as f:
        assert '"--picture-maker"' in f.read()

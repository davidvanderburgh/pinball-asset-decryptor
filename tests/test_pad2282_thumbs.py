"""PAD-2282: the picture lists' small pictures: core/thumb_cache.py, GET /thumb, the caching headers and a row's stamp."""
import http.client
import io
import os
import threading
import time
import types
from urllib.parse import quote

import pytest

pytest.importorskip("PIL")
from PIL import Image  # noqa: E402

from pinball_decryptor.core import thumb_cache  # noqa: E402
from pinball_decryptor.webui import server  # noqa: E402
from pinball_decryptor.webui.tabs.images import CHUNK, ImagesTab  # noqa: E402


@pytest.fixture(autouse=True)
def cache(tmp_path, monkeypatch):
    folder = tmp_path / "cache"
    monkeypatch.setenv("PAD_THUMB_CACHE", str(folder))
    monkeypatch.setattr(thumb_cache, "_trimmed", True)      # no background trim in here
    return folder


def picture(path, size=(400, 200), colour=(200, 10, 10), mode="RGB", **kw):
    Image.new(mode, size, colour).save(path, **kw)
    return str(path)


def opened(data):
    im = Image.open(io.BytesIO(data))
    im.load()
    return im


def entries(cache):
    return [os.path.join(d, f) for d, _s, fs in os.walk(cache) for f in fs]


# ---- the cache ---------------------------------------------------------------------------------------------------
def test_fits_the_box_and_keeps_shape_and_alpha(tmp_path):
    im = opened(thumb_cache.get(picture(tmp_path / "a.png", (400, 200), (10, 20, 30, 90), "RGBA"), 36, 28))
    assert im.size == (36, 18)
    assert im.mode == "RGBA" and im.getpixel((5, 5))[3] == 90


@pytest.mark.parametrize("mode,colour,want", [
    ("L", 128, 128), ("I;16", 32896, 128), ("P", 3, None), ("CMYK", (0, 0, 0, 0), 255), ("LA", (128, 60), 128),
    ("1", 1, 255)])
def test_every_kind_of_picture(tmp_path, mode, colour, want):
    ext = ".tif" if mode == "CMYK" else ".png"
    im = opened(thumb_cache.get(picture(tmp_path / ("a" + ext), (100, 100), colour, mode), 36, 28))
    assert im.size == (28, 28)
    if want is not None:
        assert abs(im.convert("RGB").getpixel((9, 9))[0] - want) <= 1


def test_small_moving_and_unreadable_pictures_are_shown_themselves(tmp_path, cache):
    assert thumb_cache.get(picture(tmp_path / "small.png", (36, 28)), 36, 28) is None
    frames = [Image.new("RGB", (100, 100), (c, 0, 0)) for c in (0, 120, 250)]
    frames[0].save(tmp_path / "move.gif", save_all=True, append_images=frames[1:])
    assert thumb_cache.get(str(tmp_path / "move.gif"), 36, 28) is None
    (tmp_path / "bad.png").write_bytes(b"not a picture")
    assert thumb_cache.get(str(tmp_path / "bad.png"), 36, 28) is None
    assert thumb_cache.get(str(tmp_path / "gone.png"), 36, 28) is None
    assert not entries(cache)


def test_a_turned_photo_is_upright(tmp_path):
    exif = Image.Exif()
    exif[0x0112] = 6
    p = picture(tmp_path / "a.jpg", (800, 400), exif=exif)
    assert opened(thumb_cache.get(p, 36, 28)).size == (14, 28)


def test_made_once(tmp_path, monkeypatch):
    p = picture(tmp_path / "a.png")
    first = thumb_cache.get(p, 36, 28)
    monkeypatch.setattr(thumb_cache, "_make", lambda *a: pytest.fail("made again"))
    assert thumb_cache.get(p, 36, 28) == first


def test_replaced_picture_takes_its_entry_over(tmp_path, cache):
    p = picture(tmp_path / "a.png", compress_level=0)
    st = os.stat(p)
    thumb_cache.get(p, 36, 28)
    picture(tmp_path / "a.png", colour=(10, 200, 10), compress_level=0)
    assert os.path.getsize(p) == st.st_size
    os.utime(p, ns=(st.st_atime_ns, st.st_mtime_ns + 1000))         # same size, a moment later
    assert opened(thumb_cache.get(p, 36, 28)).getpixel((3, 3)) == (10, 200, 10)
    assert len(entries(cache)) == 1


@pytest.mark.parametrize("damage", [lambda b: b[:-20], lambda b: b[:10], lambda b: b"", lambda b: b"x" * len(b)])
def test_damaged_entry_is_made_again(tmp_path, cache, damage):
    p = picture(tmp_path / "a.png")
    good = thumb_cache.get(p, 36, 28)
    entry = thumb_cache.entry_path(p, 36, 28)
    with open(entry, "rb") as f:
        raw = f.read()
    with open(entry, "wb") as f:
        f.write(damage(raw))
    assert thumb_cache.get(p, 36, 28) == good
    with open(entry, "rb") as f:
        assert f.read() == raw


def test_a_folder_that_cannot_be_written_still_shows(tmp_path, monkeypatch):
    blocked = tmp_path / "file"
    blocked.write_text("x")
    monkeypatch.setenv("PAD_THUMB_CACHE", str(blocked))
    assert thumb_cache.get(picture(tmp_path / "a.png"), 36, 28)


def test_trim(tmp_path, cache):
    now, ps = time.time(), []
    for i in range(4):
        p = picture(tmp_path / ("%d.png" % i))
        thumb_cache.get(p, 36, 28)
        ps.append(thumb_cache.entry_path(p, 36, 28))
        os.utime(ps[-1], (now - 1000 * (4 - i),) * 2)
    os.utime(ps[2], (now - 40 * 86400,) * 2)
    left = cache / "ab"
    left.mkdir(exist_ok=True)
    (left / "x.tmp").write_bytes(b"1")
    os.utime(left / "x.tmp", (now - 7200,) * 2)
    size = os.path.getsize(ps[0])
    thumb_cache.trim(max_bytes=2 * size)
    assert sorted(entries(cache)) == sorted([ps[1], ps[3]])     # 2 unused for 40 days, 0 the longest unused


# ---- the server --------------------------------------------------------------------------------------------------
@pytest.fixture
def ask():
    srv = server._Server(("127.0.0.1", 0), server._Handler)
    srv.pad = types.SimpleNamespace(token="tok")
    threading.Thread(target=srv.serve_forever, daemon=True).start()

    def go(route, path, token="tok", method="GET", extra="", **headers):
        c = http.client.HTTPConnection("127.0.0.1", srv.server_port, timeout=10)
        c.request(method, "%s?t=%s&p=%s%s" % (route, token, quote(str(path), safe=""), extra),
                  headers={k.replace("_", "-"): v for k, v in headers.items()})
        r = c.getresponse()
        body = r.read()
        assert len(r.headers.get_all("Cache-Control") or []) == 1
        c.close()
        return r, body
    yield go
    srv.shutdown()
    srv.server_close()


def test_thumb_route(ask, tmp_path):
    p = picture(tmp_path / "a 100%41 é.png")
    r, body = ask("/thumb", p, extra="&w=36&h=28")
    assert r.status == 200 and r.getheader("Content-Type") == "image/png"
    assert opened(body).size == (36, 18)
    tag = r.getheader("ETag")
    r, body = ask("/thumb", p, extra="&w=36&h=28", If_None_Match=tag)
    assert (r.status, body, r.getheader("ETag")) == (304, b"", tag)
    assert ask("/thumb", p, extra="&w=72&h=56", If_None_Match=tag)[0].status == 200
    picture(p, colour=(1, 2, 3), size=(300, 300))
    r, body = ask("/thumb", p, extra="&w=36&h=28", If_None_Match=tag)
    assert r.status == 200 and opened(body).size == (28, 28)


def test_only_an_address_with_a_version_is_kept(ask, tmp_path):
    """WebKit shows its copy for a same address without asking, more readily when the answer was no-cache."""
    p = picture(tmp_path / "a.png")
    for route in ("/thumb", "/media"):
        for extra, want in (("", "no-store"), ("&v=", "no-store"), ("&v=0", "no-store"), ("&v=1f-2", "no-cache")):
            r, _ = ask(route, p, extra=extra)
            assert r.getheader("Cache-Control") == want, (route, extra)
            r, _ = ask(route, p, extra=extra, If_None_Match=r.getheader("ETag"))
            assert (r.status, r.getheader("Cache-Control")) == (304, want)


def test_thumb_route_refuses_and_falls_back(ask, tmp_path):
    p = picture(tmp_path / "a.png")
    assert ask("/thumb", p, token="no")[0].status == 403
    assert ask("/thumb", tmp_path / "gone.png")[0].status == 404
    assert ask("/thumb", tmp_path)[0].status == 404
    assert ask("/thumb", "")[0].status == 404
    assert opened(ask("/thumb", p, extra="&w=99999&h=zz")[1]).size == (128, 64)
    small = picture(tmp_path / "b%41.png", (20, 20))
    r, body = ask("/thumb", small, extra="&w=36&h=28")
    with open(small, "rb") as f:
        assert r.status == 200 and body == f.read()
    assert ask("/thumb", small, extra="&w=36&h=28", If_None_Match=r.getheader("ETag"))[0].status == 304


def test_media_pictures_are_checked_and_sound_is_not_kept(ask, tmp_path):
    p = picture(tmp_path / "a.png")
    r, whole = ask("/media", p)
    tag = r.getheader("ETag")
    assert r.status == 200 and tag
    r, body = ask("/media", p, If_None_Match='"other", W/"x", ' + tag)
    assert r.status == 304 and body == b""
    r, body = ask("/media", p, Range="bytes=0-9", If_Range=tag)
    assert r.status == 206 and body == whole[:10]
    r, body = ask("/media", p, Range="bytes=0-9", If_Range='"old"')
    assert r.status == 200 and body == whole
    r, body = ask("/media", p, method="HEAD")
    assert r.status == 200 and body == b""
    for name in ("a.wav", "a.mp4"):
        (tmp_path / name).write_bytes(b"0123456789")
        r, body = ask("/media", tmp_path / name, If_None_Match="*", Range="bytes=2-4")
        assert (r.status, body) == (206, b"234")
        assert r.getheader("Cache-Control") == "no-store" and r.getheader("ETag") is None


# ---- a row's stamp -----------------------------------------------------------------------------------------------
class Tab:
    """The Images tab's list, without the app."""
    _stamps, _stamped = ImagesTab._stamps, ImagesTab._stamped
    _publish_chunks, restamp = ImagesTab._publish_chunks, ImagesTab.restamp

    def __init__(self, folder, rels):
        self._scan_dir, self._nchunks, self.sent = str(folder), 0, {}
        self._slots = [types.SimpleNamespace(rel_path=r) for r in rels]

    def _res_table(self):
        return {}

    def _row(self, s):
        return {"r": s.rel_path}

    def get(self, _key):
        return False

    def set(self, **kw):
        self.sent = kw


def test_rows_carry_a_stamp_that_changes_with_the_file(tmp_path):
    (tmp_path / "images" / "deep").mkdir(parents=True)
    rels = ["images/%03d.png" % i for i in range(CHUNK + 5)] + ["images/deep/x.png", "top.png", "images/gone.png"]
    for rel in rels[:-1]:
        (tmp_path / rel).write_bytes(b"1")
    tab = Tab(tmp_path, rels)
    tab._publish_chunks()
    rows = {r["r"]: r["m"] for k in (0, 1) for r in tab.sent["rows_%d" % k]}
    assert rows["images/gone.png"] == "" and all(rows[r] for r in rels[:-1])
    whole = tab._stamps(tab._slots, True)               # one reading per folder says the same as one per file
    assert all(whole.get(r, "") == m for r, m in tab._stamps(tab._slots, False).items())
    assert tab.restamp() == 0

    (tmp_path / "images/deep/x.png").write_bytes(b"22")
    tab.sent = {}
    assert tab.restamp() == 1
    assert list(tab.sent) == ["rows_1"]                 # only the rows of its block are sent
    new = {r["r"]: r["m"] for r in tab.sent["rows_1"]}
    assert new["images/deep/x.png"] != rows["images/deep/x.png"] and new["top.png"] == rows["top.png"]
    assert tab.restamp() == 0

    os.remove(tmp_path / "top.png")
    (tmp_path / "images/000.png").write_bytes(b"333")
    tab._publish_chunks({0})                            # one block: the others keep theirs
    assert tab.sent["rows_0"][0]["m"] != rows["images/000.png"]
    assert tab.restamp() == 1 and list(tab.sent) == ["rows_1"]


def test_the_lists_ask_for_small_pictures():
    js = os.path.join(server.STATIC_DIR, "js", "tabs")
    for name, call in (("images.js", 'thumbUrl(s.dir + "/" + row.r, 36, 28, row.m)'),
                       ("text_scenes.js", "thumbUrl(it.thumb, 22, 22, it.tv)"), ("originals.js", "thumbUrl(path, 52, 36)")):
        with open(os.path.join(js, name), encoding="utf-8") as f:
            assert call in f.read(), name

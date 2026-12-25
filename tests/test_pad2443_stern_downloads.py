"""PAD-2443: fetching a Stern build from Stern's own pages.

A local server stands in for Stern: two pages, a zipped card image and a
zipped ``.spk`` update, with the ranges and the SHA-1 header the real one
gives."""

import hashlib
import http.server
import io
import os
import threading
import urllib.error
import zipfile

import pytest

from pinball_decryptor.core import big_download
from pinball_decryptor.plugins.stern import machine_info
from pinball_decryptor.plugins.stern import stern_downloads as sd

CARD = "godzilla_le-1_17_0_spike2.Release.8G.sdcard.raw"
SPK = "godzilla_le-1_17_0_spike2.spk"


def _zip(files):
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_STORED) as z:
        for name, data in files:
            z.writestr(name, data)
    return out.getvalue()


class Stern:
    """The stand-in: ``files`` by path; ``cut`` drops the line after that many
    bytes, once each."""

    def __init__(self):
        self.files, self.cut, self.asked = {}, [], []
        self.sha1 = {}
        me = self

        class H(http.server.BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.0"

            def log_message(self, *a):
                pass

            def _go(self, body):
                me.asked.append((self.command, self.path,
                                 self.headers.get("Range")))
                me.agent = self.headers.get("User-Agent")
                data = me.files.get(self.path)
                if data is None:
                    self.send_error(404)
                    return
                first, last, code = 0, len(data) - 1, 200
                rng = self.headers.get("Range")
                if rng:
                    a, b = rng[len("bytes="):].split("-")
                    first, last, code = int(a), int(b or last), 206
                part = data[first:last + 1]
                self.send_response(code)
                self.send_header("Content-Length", str(len(part)))
                self.send_header("x-bz-info-large_file_sha1",
                                 me.sha1.get(self.path)
                                 or hashlib.sha1(data).hexdigest())
                self.end_headers()
                if body:
                    if me.cut and len(part) > 100000:
                        part = part[:me.cut.pop(0)]
                    try:
                        self.wfile.write(part)
                    except OSError:
                        pass

            def do_GET(self):
                self._go(True)

            def do_HEAD(self):
                self._go(False)

        self.srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.base = "http://127.0.0.1:%d" % self.srv.server_port

    def pages(self):
        self.files["/cards"] = ('<a data-url="%s/f/%s.zip">' % (
            self.base, CARD)).encode()
        self.files["/code"] = ('{"u":"%s"}' % (
            "%s/f/%s.zip" % (self.base, SPK)).replace("/", "\\/")).encode()


@pytest.fixture
def stern(monkeypatch):
    s = Stern()
    s.image = os.urandom(3000000) + bytes(4000000) + os.urandom(1000)
    s.files["/f/%s.zip" % CARD] = _zip([(CARD, s.image)])
    s.pieces = [(SPK + ".003.%03d" % i, os.urandom(200000)) for i in range(3)]
    s.files["/f/%s.zip" % SPK] = _zip(s.pieces)
    s.pages()
    monkeypatch.setenv(sd.ENV_CARDS, s.base + "/cards")
    monkeypatch.setenv(sd.ENV_CODE, s.base + "/code")
    monkeypatch.setattr(big_download, "WAITS", (0,))
    monkeypatch.setattr(big_download, "SPARE", 0)
    yield s
    s.srv.shutdown()
    s.srv.server_close()


def _read(p):
    with open(p, "rb") as f:
        return f.read()


def test_card_comes_down_and_unpacks(stern, tmp_path):
    got = sd.look("godzilla_le")
    assert got["card"]["version"] == got["spk"]["version"] == (1, 17, 0)
    steps = []
    p = sd.get_card(got["card"], str(tmp_path),
                    progress=lambda s, d, t: steps.append((s, d, t)))
    assert os.path.basename(p) == CARD
    assert _read(p) == stern.image
    assert os.listdir(tmp_path) == [CARD]            # no zip, no part left
    assert {s[0] for s in steps} == {"download", "unpack"}
    assert stern.agent.startswith("Pinball-Asset-Decryptor/")
    # the same build again costs no download
    n = len(stern.asked)
    assert sd.get_card(got["card"], str(tmp_path)) == p
    assert len(stern.asked) == n


def test_dropped_line_carries_on_where_it_stopped(stern, tmp_path):
    stern.cut = [1500000, 700000]
    p = sd.get_card(sd.look("godzilla_le")["card"], str(tmp_path))
    assert _read(p) == stern.image
    assert ("GET", "/f/%s.zip" % CARD, "bytes=1500000-") in stern.asked
    assert ("GET", "/f/%s.zip" % CARD, "bytes=2200000-") in stern.asked


def test_cancel_keeps_the_part_and_a_later_press_resumes(stern, tmp_path):
    offer = sd.look("godzilla_le")["card"]
    seen = []
    with pytest.raises(big_download.Cancelled):
        sd.get_card(offer, str(tmp_path), cancel=lambda: bool(seen),
                    progress=lambda s, d, t: seen.append(d))
    part = tmp_path / (CARD + ".zip.part")
    size = part.stat().st_size
    assert 0 < size < len(stern.files["/f/%s.zip" % CARD])
    p = sd.get_card(offer, str(tmp_path))
    assert ("GET", "/f/%s.zip" % CARD, "bytes=%d-" % size) in stern.asked
    assert _read(p) == stern.image
    assert os.listdir(tmp_path) == [CARD]


def test_cancel_while_unpacking_leaves_no_half_card(stern, tmp_path):
    offer = sd.look("godzilla_le")["card"]
    seen = []
    with pytest.raises(big_download.Cancelled):
        sd.get_card(offer, str(tmp_path), cancel=lambda: "unpack" in seen,
                    progress=lambda s, d, t: seen.append(s))
    assert not sd.file_at(offer, str(tmp_path))
    assert _read(sd.get_card(offer, str(tmp_path))) == stern.image


def test_part_of_another_file_starts_over(stern, tmp_path):
    offer = sd.look("godzilla_le")["card"]
    path = str(tmp_path / (CARD + ".zip"))
    (tmp_path / (CARD + ".zip.part")).write_bytes(b"x" * 5000)
    (tmp_path / (CARD + ".zip.part.json")).write_text(
        '{"size": 9, "sha1": "no"}')
    assert big_download.held(path, {"size": 10, "sha1": "a"}) == 0
    assert _read(sd.get_card(offer, str(tmp_path))) == stern.image


def test_damaged_download_is_thrown_away(stern, tmp_path):
    stern.sha1["/f/%s.zip" % CARD] = "0" * 40
    with pytest.raises(big_download.WrongFile):
        sd.get_card(sd.look("godzilla_le")["card"], str(tmp_path))
    assert os.listdir(tmp_path) == []


def test_a_build_stern_took_down_says_so(stern, tmp_path):
    offer = sd.look("godzilla_le")["card"]
    del stern.files["/f/%s.zip" % CARD]
    with pytest.raises(urllib.error.HTTPError) as e:
        sd.get_card(offer, str(tmp_path))
    assert e.value.code == 404


def test_full_drive_is_found_out_before_the_download(stern, tmp_path,
                                                     monkeypatch):
    offer = sd.look("godzilla_le")["card"]
    monkeypatch.setattr(big_download, "SPARE", 1 << 60)
    with pytest.raises(big_download.NoRoom):
        sd.get_card(offer, str(tmp_path))
    assert os.listdir(tmp_path) == []
    monkeypatch.setattr(big_download, "SPARE", 0)
    monkeypatch.setattr(big_download, "_filesystem", lambda f: "fat32")
    with pytest.raises(big_download.NoRoom, match="4 GB"):
        big_download.need_room(str(tmp_path), 1, 5 << 30)


def test_stick_gets_the_pieces(stern, tmp_path):
    stick, work = tmp_path / "stick", tmp_path / "work"
    stick.mkdir()
    offer = sd.look("godzilla_le")["spk"]
    assert sd.get_stick(offer, str(stick), str(work)) == [
        n for n, _d in stern.pieces]
    for name, data in stern.pieces:
        assert _read(stick / name) == data
    assert os.listdir(work) == []


@pytest.mark.parametrize("bad", ["../evil.exe", "autorun.inf",
                                 "..\\x.spk.exe"])
def test_stick_refuses_names_that_are_not_an_update(stern, tmp_path, bad):
    stern.files["/f/%s.zip" % SPK] = _zip(stern.pieces + [(bad, b"x")])
    stick = tmp_path / "stick"
    stick.mkdir()
    with pytest.raises(big_download.WrongFile):
        sd.get_stick(sd.look("godzilla_le")["spk"], str(stick),
                     str(tmp_path / "work"))
    assert os.listdir(stick) == []
    assert not (tmp_path / "evil.exe").exists()


def test_card_never_takes_the_zips_own_path(stern, tmp_path):
    stern.files["/f/%s.zip" % CARD] = _zip([("../other.raw", stern.image)])
    inner = tmp_path / "in"
    inner.mkdir()
    p = sd.get_card(sd.look("godzilla_le")["card"], str(inner))
    assert p == str(inner / CARD)
    assert os.listdir(tmp_path) == ["in"] and os.listdir(inner) == [CARD]


def test_only_sterns_addresses(monkeypatch):
    monkeypatch.delenv(sd.ENV_CARDS, raising=False)
    monkeypatch.delenv(sd.ENV_CODE, raising=False)
    ok = "https://f002.backblazeb2.com/file/gamecode/a/%s.zip" % CARD
    assert sd.allowed(ok)
    for bad in ("http://f002.backblazeb2.com/x", "https://evil.example/x",
                "https://sternpinball.com.evil.example/x",
                "https://u@sternpinball.com/x", "file:///c:/x",
                "https://sternpinball.com:8443/x", "http://127.0.0.1/x"):
        assert not sd.allowed(bad), bad
    page = '<a data-url="%s"><a data-url="%s">' % (
        ok, "https://evil.example/godzilla_le-1_99_0_spike2.Release.8G"
        ".sdcard.raw.zip")
    assert sd.offers(page, "")["godzilla_le"]["card"]["version"] == (1, 17, 0)


def test_each_board_has_its_own_build():
    b = "https://f002.backblazeb2.com/file/gamecode/x/"
    got = sd.offers("", '"%sstar_wars_elg-1_10_0_spike2.spk.zip" '
                        '"%sstar_wars_elg-1_12_0_spike3.spk.zip"' % (b, b))
    assert got["star_wars_elg"]["spk"]["version"] == (1, 10, 0)
    assert got["star_wars_elg_spike3"]["spk"]["version"] == (1, 12, 0)
    assert "card" not in got["star_wars_elg"]
    assert machine_info.parse_sidx("fallout_le-0_82_0_spike3.sidx") == (
        "fallout_le", (0, 82, 0))

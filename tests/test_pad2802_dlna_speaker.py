"""PAD-2802: dlna-speaker.c, the receiver an Android phone finds. Its source is built here with a pretend decoder in place of
FFmpeg (a count that goes up by one a frame) and driven over the network as a phone's app does."""
import array
import html
import os
import re
import shutil
import socket
import subprocess
import sys
import threading
import time

import pytest

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "pinball_decryptor", "resources", "speaker")
SOURCE = os.path.join(ROOT, "dlna-speaker.c")

FAKE = r"""
static int decode(const char *uri, double from, unsigned gen, int ahead)
{
    struct dec d = { gen, now() + 20 };
    const char *p = strstr(uri, "/count/");
    int i, n = p ? atoi(p + 7) : 0;
    if (!n) return 0;
    LOCK();
    if (P.gen == gen) { if (ahead) P.ahead_secs = n / 44100.; else P.cur.secs = n / 44100.; }
    UNLOCK();
    for (i = (int)(from * 44100); i < n; i++) {
        int16_t f[2] = { (int16_t)(i % 20000 + 1), (int16_t)(i / 20000 + 1) };
        if (!push(&d, f, 1)) break;
    }
    return 1;
}

"""


def _source():
    with open(SOURCE, encoding="utf-8") as f:
        return f.read()


def test_the_recipe_and_the_shipped_files_belong_together():
    from pinball_decryptor.core import speaker as SPK
    with open(os.path.join(ROOT, "build-binaries.sh"), "rb") as f:
        recipe = re.sub(rb"(?m)^#.*$", b"", f.read())
    assert b"dlna-speaker.c" in recipe
    assert not re.search(rb"--enable-(gpl|nonfree|version3)", recipe)               # it ships under the LGPL
    assert os.path.exists(os.path.join(ROOT, "LICENSE.ffmpeg"))
    assert sorted(SPK.HASHES) == sorted("%s/%s" % (c, n) for c in ("armv7", "aarch64", "x86_64") for n in (*SPK.RECEIVER_NAMES, SPK.BT_RECEIVER))


def _own_address():
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        try:
            s.connect(("192.0.2.1", 9))
            return s.getsockname()[0]
        except OSError:
            return ""


@pytest.fixture(scope="module")
def program(tmp_path_factory):
    if not sys.platform.startswith("linux") or not shutil.which("gcc"):
        pytest.skip("the receiver is a Linux program")
    if _own_address() in ("", "127.0.0.1"):
        pytest.skip("no network to be found on")
    text = _source()
    a, b = text.index("static int decode("), text.index("static void *decoder(")
    text = text[:a] + FAKE + text[b:]
    text = re.sub(r"^#include <(libav|libsw).*\n", "", text, flags=re.M)
    text = re.sub(r"^ *(av_log_set_level|av_max_alloc|avformat_network_init)\(.*\n", "", text, flags=re.M)
    d = tmp_path_factory.mktemp("dlna")
    (d / "r.c").write_text(text, encoding="utf-8")
    p = subprocess.run(["gcc", "-O1", "-D_GNU_SOURCE", "-w", "-o", str(d / "r"), str(d / "r.c"), "-lpthread", "-lm"],
                       capture_output=True, text=True)
    assert p.returncode == 0, p.stderr[-3000:]
    return str(d / "r")


class Box:
    """the receiver, and the game's end of the pipe"""

    def __init__(self, program, d):
        self.program, self.ip, self.d = program, _own_address(), str(d)
        self.fifo = os.path.join(self.d, "pcm")
        os.mkfifo(self.fifo)
        os.chmod(self.fifo, 0o666)
        with open(self.fifo + ".volume", "w"):
            pass
        os.chmod(self.fifo + ".volume", 0o666)
        self.r = os.open(self.fifo, os.O_RDWR | os.O_NONBLOCK)
        self.data, self.on = bytearray(), True
        self.start()
        threading.Thread(target=self.pump, daemon=True).start()

    def start(self):
        self.p = subprocess.Popen([self.program, "-a", "Jaws' <speaker>", "-v", "--", self.fifo],
                                  stderr=subprocess.PIPE, text=True)
        said = ""
        while "http port" not in said:
            said = self.p.stderr.readline()
            assert said, "it ended"
        self.port = int(re.search(r"http port (\d+)", said).group(1))
        threading.Thread(target=self.p.stderr.read, daemon=True).start()

    def stop(self):
        self.p.terminate()
        self.p.wait(5)

    def pump(self):
        while self.on:
            try:
                self.data += os.read(self.r, 65536)
            except BlockingIOError:
                time.sleep(0.005)
            except OSError:
                return

    def frames(self):
        """the count each frame heard so far carries"""
        a = array.array("h", bytes(self.data[:len(self.data) // 4 * 4]))
        return [(a[i + 1] - 1) * 20000 + a[i] - 1 for i in range(0, len(a), 2)]

    def ask(self, text):
        with socket.create_connection((self.ip, self.port), 5) as s:
            s.sendall(text.encode())
            out = b""
            while True:
                try:
                    x = s.recv(65536)
                except ConnectionResetError:
                    x = b""
                if not x:
                    return out.decode()
                out += x
                m = re.search(rb"content-length: *(\d+)", out, re.I)
                if m and b"\r\n\r\n" in out and len(out.split(b"\r\n\r\n", 1)[1]) >= int(m.group(1)):
                    return out.decode()

    def soap(self, act, args="", service="AVTransport", host="", extra="", action=True):
        body = ('<?xml version="1.0"?><s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/"><s:Body><u:%s xmlns:u="'
                'urn:schemas-upnp-org:service:%s:1"><InstanceID>0</InstanceID>%s</u:%s></s:Body></s:Envelope>'
                % (act, service, args, act))
        head = 'SOAPACTION: "urn:schemas-upnp-org:service:%s:1#%s"\r\n' % (service, act) if action else ""
        return self.ask("POST %s HTTP/1.1\r\nHost: %s:%d\r\nContent-Type: text/xml\r\n%s%sContent-Length: %d\r\n\r\n%s" % (
            self.control(service), host or self.ip, self.port, head, extra, len(body), body))

    def control(self, service):
        if not hasattr(self, "urls"):
            x = self.ask("GET /device.xml HTTP/1.1\r\nHost: %s:%d\r\n\r\n" % (self.ip, self.port))
            self.device = x
            self.urls = dict(re.findall(r"service:(\w+):1</serviceType>.*?<controlURL>([^<]+)<", x, re.S))
        return self.urls[service]

    def song(self, uri):
        return self.soap("SetAVTransportURI", "<CurrentURI>%s</CurrentURI><CurrentURIMetaData></CurrentURIMetaData>" % uri)

    def play(self):
        return self.soap("Play", "<Speed>1</Speed>")

    def until(self, what, secs=8):
        t = time.time()
        while time.time() - t < secs:
            if what():
                return
            time.sleep(0.05)
        raise AssertionError("not within %s s" % secs)


SONG = "http://192.0.2.1/count/%d"


@pytest.fixture
def box(program, tmp_path):
    b = Box(program, tmp_path)
    yield b
    b.on = False
    if b.p.poll() is None:
        b.p.kill()
    b.p.wait(5)
    time.sleep(0.02)
    os.close(b.r)


def _heard(box):
    """the song's frames without the silence around them"""
    f = box.frames()
    return f[next((i for i, x in enumerate(f) if x >= 0), len(f)):]


def test_a_phone_finds_it_and_a_router_search_does_not(box):
    def search(target):
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_IF, socket.inet_aton(box.ip))
            s.settimeout(2.5)
            s.sendto(("M-SEARCH * HTTP/1.1\r\nHOST: 239.255.255.250:1900\r\nMAN: \"ssdp:discover\"\r\nMX: 1\r\nST: %s\r\n\r\n"
                      % target).encode(), ("239.255.255.250", 1900))
            t = time.time()
            while time.time() - t < 2.5:
                try:
                    x = s.recv(4000).decode("utf-8", "replace")
                except OSError:
                    break
                if "http://%s:%d/device.xml" % (box.ip, box.port) in x:
                    return x
        return ""
    assert "MediaRenderer:1" in search("urn:schemas-upnp-org:device:MediaRenderer:1")
    assert search("urn:schemas-upnp-org:device:InternetGatewayDevice:1") == ""
    box.control("AVTransport")
    assert html.unescape(re.search("<friendlyName>([^<]*)<", box.device).group(1)) == "Jaws' <speaker>"
    assert sorted(box.urls) == ["AVTransport", "ConnectionManager", "RenderingControl"]


def test_a_song_arrives_whole_and_the_next_one_right_behind_it(box):
    assert " 200 " in box.song(SONG % 60000)
    assert " 200 " in box.soap("SetNextAVTransportURI", "<NextURI>%s</NextURI><NextURIMetaData></NextURIMetaData>" % (SONG % 50000))
    assert " 200 " in box.play()
    box.until(lambda: "STOPPED" in box.soap("GetTransportInfo"), 12)
    time.sleep(0.3)
    heard = _heard(box)
    assert heard[:110000] == list(range(60000)) + list(range(50000))


def test_pause_keeps_its_place_and_seek_moves_it(box):
    box.song(SONG % 900000)
    box.play()
    box.until(lambda: len(_heard(box)) > 20000)
    assert " 200 " in box.soap("Pause")
    time.sleep(0.5)
    n = len(box.data)
    time.sleep(0.5)
    assert len(box.data) == n                                           # not a byte while it waits
    assert " 200 " in box.soap("Seek", "<Unit>REL_TIME</Unit><Target>0:00:10</Target>")
    del box.data[:]
    box.play()
    box.until(lambda: len(_heard(box)) > 3000)
    assert 441000 in box.frames()[:20000]


def test_one_phone_at_a_time(box):
    """AirPlay's receiver holds the pipe while it plays: this one says so to its phone, and writes nothing."""
    import fcntl
    other = os.open(box.fifo, os.O_RDWR | os.O_NONBLOCK)
    try:
        fcntl.flock(other, fcntl.LOCK_EX | fcntl.LOCK_NB)
        box.song(SONG % 400000)
        assert "<errorCode>705</errorCode>" in box.play()
        time.sleep(0.5)
        assert not box.data
        fcntl.flock(other, fcntl.LOCK_UN)
        assert " 200 " in box.play()
        box.until(lambda: len(_heard(box)) > 3000)
        with pytest.raises(BlockingIOError):
            fcntl.flock(other, fcntl.LOCK_EX | fcntl.LOCK_NB)           # and it holds the pipe in its turn
        box.soap("Pause")

        def free():
            try:
                fcntl.flock(other, fcntl.LOCK_EX | fcntl.LOCK_NB)
                return True
            except BlockingIOError:
                return False
        box.until(free, 3)
    finally:
        os.close(other)


def test_a_web_page_cannot_drive_it(box):
    box.song(SONG % 400000)
    assert " 403 " in box.soap("Play", "<Speed>1</Speed>", host="evil.example")
    assert " 403 " in box.soap("Play", "<Speed>1</Speed>", extra="Origin: http://evil.example\r\n")
    assert " 403 " in box.soap("Play", "<Speed>1</Speed>", action=False)
    for uri in ("file:///etc/passwd", "concat:/etc/passwd", "https://192.0.2.1/count/5", "http://192.0.2.1/a b"):
        assert " 500 " in box.song(uri), uri
    assert "STOPPED" in box.soap("GetTransportInfo") and not box.data


def test_the_volume_is_kept_while_a_game_is_on(box):
    def volume():
        return re.search(r"<CurrentVolume>(\d+)<", box.soap("GetVolume", "<Channel>Master</Channel>", "RenderingControl")).group(1)
    assert " 200 " in box.soap("SetVolume", "<Channel>Master</Channel><DesiredVolume>37</DesiredVolume>", "RenderingControl")
    assert volume() == "37"
    t = time.time()
    box.stop()
    assert time.time() - t < 1 and box.p.returncode == 0                # a game started: it goes at once
    box.start()
    assert volume() == "37"


def test_a_song_that_cannot_be_played_says_so(box):
    box.song("http://192.0.2.1/nothing")
    box.play()
    box.until(lambda: "ERROR_OCCURRED" in box.soap("GetTransportInfo"))

"""PAD-2463: "Make a picture" paints a described picture for an Images slot,
on this PC.  The program is swapped for a tiny stand-in; nothing is downloaded."""

import dataclasses
import hashlib
import io
import os
import sys
import time
import urllib.error
import zipfile

import pytest
from PIL import Image

from pinball_decryptor.core import (checksums, payloads, picture_maker as maker)
from tests.test_webui_images import _set_folder, _settled, _wait
from tests.webui_harness import web_app

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

#: A stand-in for the painting program.  The words file says how it behaves.
PROGRAM = """
import os, sys, time
from PIL import Image
a = dict(zip(sys.argv[1::2], sys.argv[2::2]))
how = a["--llm"]
print("[V] loading | 4/8 - 9it/s", end="\\r")
print("[I] sampling started: method=euler, steps=8", flush=True)
if how == "slow":
    time.sleep(60)
if how == "lost":
    print("[E] vk::Queue::submit: ErrorDeviceLost --- vulkan.cpp:12")
    sys.exit(1)
if how == "refuse":
    print("[E] no such model --- main.cpp:3")
    sys.exit(1)
if how == "memory":
    print("[E] failed to allocate buffer --- alloc.cpp:3")
    sys.exit(1)
if how == "die":
    os._exit(9)
n = int(a["--steps"])
for i in range(n):
    print("  |==> | %d/%d - 1.0s/it" % (i + 1, n), end="\\r", flush=True)
print("\\n[I] sample completed in 1 s", flush=True)
w, h = int(a["-W"]), int(a["-H"])
im = Image.new("RGB", (w, h), "red")        # red on the left, blue on the right
if how != "blank":
    im.paste((0, 0, 255), (w // 2, 0, w, h))
im.save(a["-o"])
"""


@pytest.fixture(autouse=True)
def own_cache(tmp_path, monkeypatch):
    monkeypatch.setenv("PAD_PAYLOAD_DIR", str(tmp_path / "cache"))
    monkeypatch.setattr(maker, "_guess", lambda: False)


@pytest.fixture
def files(tmp_path, monkeypatch):
    """``f(how, card)`` gives the files of a program that behaves like that."""
    script = tmp_path / "program.py"
    script.write_text(PROGRAM, encoding="utf-8")
    real = maker._command

    def command(files, *a):
        cmd = real(files, *a)
        # pairs only, for the stand-in to read
        return [sys.executable, str(script)] + [c for c in cmd[1:]
                                               if c not in ("-v", "--preview-noisy")]
    monkeypatch.setattr(maker, "_command", command)
    return lambda how="ok", card=None: maker.Files("p", how, "m", "d", card)


CARD = ("Vulkan0", "A card")


# ------------------------------------------------------------------ the words
def test_what_the_program_is_told(monkeypatch):
    monkeypatch.setattr(maker.stem_split, "_threads", lambda: 6)
    f = maker.Files("sd", "w", "p", "d", None)
    cmd = maker._command(f, "--steps <lora:x:1> été", (512, 256), 7, "o.png")
    assert cmd[cmd.index("-p") + 1] == "steps  lora:x:1  été"
    assert cmd[cmd.index("--steps") + 1] == "4"
    assert cmd[-4:] == ["--backend", "cpu", "-t", "6"]
    f = f._replace(card=("Vulkan1", "B"))
    cmd = maker._command(f, "x", (512, 256), 7, "o.png")
    assert cmd[cmd.index("--steps") + 1] == "8"
    # the one card is all the program sees, so there it is the first
    assert cmd[cmd.index("--backend") + 1] == "Vulkan0"
    assert maker._env(f.card)["GGML_VK_VISIBLE_DEVICES"] == "1"
    assert maker._command(f, "<>", (1, 1), 7, "o")[cmd.index("-p") + 1] == "picture"


def test_the_step_counter():
    s = maker._share(b"  |==> | 8/8 - 45it/s", 8, 0)
    assert s == 0                                   # still opening the files
    s = maker._share(b"[I] sampling started: steps=8", 8, s)
    assert s == maker.READ
    assert maker._share(b"|=> | 38/45 - 1it/s", 8, s) == s
    assert maker._share(b"|=> | 4/8 -   1.07s/it - ETA", 8, s) == pytest.approx(.5)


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
@pytest.mark.parametrize("how", [maker.CARD, maker.PROCESSOR])
def test_what_is_painted_suits_the_slot(w, h, how):
    pw, ph = maker.plan_size(w, h, how)
    assert pw % 16 == ph % 16 == 0
    assert 256 <= min(pw, ph) and max(pw, ph) <= how.side
    assert 0.7 * how.least <= pw * ph <= 1.1 * how.most
    if 0.3 < w / h < 3:
        assert 0.9 < (pw / ph) / (w / h) < 1.1
    im = maker.fit(Image.new("RGB", (pw, ph), "red"), w, h)
    assert im.size == (w, h) and im.mode == "RGB"


def test_the_outline_goes_on_the_picture():
    shape = Image.new("RGBA", (40, 20), (0, 0, 0, 0))
    shape.paste((9, 9, 9, 255), (10, 0, 30, 20))
    im = maker.fit(Image.new("RGB", (512, 512), "red"), 40, 20, shape)
    assert im.getpixel((0, 0))[3] == 0 and im.getpixel((20, 10)) == (255, 0, 0, 255)


def test_a_screen_is_painted_at_its_own_size():
    assert maker.plan_size(1360, 768, maker.CARD) == (1360, 768)


# ------------------------------------------------------------------- the making
def _make(files, out, **kw):
    out.mkdir()
    got, shares = [], []
    maker.make("abc", (80, 40), str(out), files, 5,
               on_picture=lambda *a: got.append(a),
               progress=lambda s, left: shares.append((s, left)), **kw)
    return got, shares


@pytest.mark.parametrize("card,count", [(CARD, 4), (None, 2)])
def test_pictures_one_by_one(tmp_path, files, card, count):
    orig = tmp_path / "orig.png"
    Image.new("RGBA", (80, 40), (1, 2, 3, 0)).save(orig)
    got, shares = _make(files(card=card), tmp_path / "out", outline=str(orig))
    assert [g[0] for g in got] == list(range(count))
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
    ("die", "code 9|short of memory")])
def test_a_failure_is_said(tmp_path, files, how, says):
    with pytest.raises(maker.MakeError, match=says):
        _make(files(how), tmp_path / "out")


@pytest.mark.parametrize("how,tries", [("lost", 1), ("blank", 2), ("die", 2)])
def test_a_card_that_fails_is_left_alone(tmp_path, files, monkeypatch, how, tries):
    monkeypatch.setattr(maker, "_guess", lambda: True)
    for n in range(tries):
        assert maker.engine() is maker.CARD
        with pytest.raises(maker.MakeError, match="graphics card") as e:
            _make(files(how, CARD), tmp_path / ("out%d" % n))
        assert ("the processor does it" in str(e.value)) == (n == tries - 1)
    assert maker.card_given_up() and maker.engine() is maker.PROCESSOR
    maker.try_card_again()
    assert maker.engine() is maker.CARD
    _make(files("ok", CARD), tmp_path / "good")
    assert maker.engine() is maker.CARD


def test_a_card_that_took_the_pc_down_is_left_alone(monkeypatch):
    monkeypatch.setattr(maker, "_guess", lambda: True)
    maker._set_note(trying=True)
    assert maker.engine() is maker.CARD         # another window at work
    boot = time.time() - time.monotonic()
    os.utime(maker._note_path(), (boot - 60, boot - 60))
    assert maker.engine() is maker.PROCESSOR
    maker.try_card_again()
    assert maker.engine() is maker.CARD


def test_a_card_that_hangs_is_ended(tmp_path, files, monkeypatch):
    monkeypatch.setattr(maker, "PATIENCE", 3)
    with pytest.raises(maker.MakeError, match="stopped answering"):
        _make(files("slow", CARD), tmp_path / "out")


@pytest.mark.parametrize("system,big,said,want", [
    ("win-x64", ["Big", "Small"], "a", ("Vulkan1", "Big")),
    ("win-x64", ["Other"], "a", None),
    ("linux-x64", [], "a", ("Vulkan1", "Big")),
    ("linux-x64", [], "none", None),
    ("mac-arm64", [], "mac", ("MTL0", "Apple M4"))])
def test_which_card_paints(monkeypatch, system, big, said, want):
    out = {"a": "ggml_vulkan: 0 = Chip (X) | uma: 1 | fp16: 1\n"
                "ggml_vulkan: 1 = Big (X) | uma: 0 | fp16: 1\n"
                "Vulkan0\tChip\nVulkan1\tBig\nCPU\tA processor\n",
           "none": "CPU\tA processor\n",
           "mac": "MTL0\tApple M4\nCPU\tApple M4\n"}[said]
    monkeypatch.setattr(maker, "_system", lambda: system)
    monkeypatch.setattr(maker, "_big_cards", lambda: big)

    class Done:
        stdout = out.encode()
    monkeypatch.setattr(maker.subprocess, "run", lambda *_a, **_k: Done)
    assert maker._find_card("sd") == want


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
        payloads.HOST_PAYLOADS["picture-maker-painter"], filename="big.bin",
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
    monkeypatch.delenv("PAD_NO_TOOL_DOWNLOAD", raising=False)
    monkeypatch.setattr(payloads, "_RESUME_WAIT", 0)
    monkeypatch.setattr(maker, "_system", lambda: "win-x64")
    z = io.BytesIO()
    with zipfile.ZipFile(z, "w") as f:
        f.writestr("build/" + os.path.basename(maker._program()), b"program")
        f.writestr("build/ggml.dll", b"library")
        f.writestr("build/sd-server.exe", b"server")
    bodies = {}
    for i, k in enumerate(["program-win-x64", "words", "painter", "decoder",
                           "small-painter", "small-decoder"]):
        body = z.getvalue() if not i else bytes([65 + i]) * (1000 + i)
        k = "picture-maker-" + k
        p = dataclasses.replace(payloads.HOST_PAYLOADS[k], size=len(body),
                                sha256=hashlib.sha256(body).hexdigest())
        monkeypatch.setitem(payloads.HOST_PAYLOADS, k, p)
        bodies[p.url] = body
    asked = []

    def opener(req, **_k):
        asked.append(req.full_url)
        return _Reply(bodies[req.full_url], 200, {})
    monkeypatch.setattr(payloads.net, "urlopen", opener)
    return asked, len(z.getvalue())


@pytest.mark.parametrize("card,models", [(CARD, 1001 + 1002 + 1003),
                                         (None, 1001 + 1004 + 1005)])
def test_the_first_use_downloads_once(pinned, monkeypatch, card, models):
    asked, program = pinned
    monkeypatch.setattr(maker, "_guess", lambda: bool(card))
    monkeypatch.setattr(maker, "_find_card", lambda _p: card)
    total = program + models
    assert maker.download_size() == total
    seen = []
    files = maker.ensure(lambda d, t: seen.append((d, t)))
    assert seen[-1] == (total, total) and len(asked) == 4
    assert files.card == card and maker.download_size() == 0
    assert sorted(os.listdir(os.path.dirname(files.program))) \
        == sorted(["ggml.dll", os.path.basename(files.program)])
    # the second time nothing is read or fetched again
    monkeypatch.setattr(payloads, "verify", None)
    assert maker.ensure() == files and len(asked) == 4


def test_a_card_the_program_cannot_use(pinned, monkeypatch):
    """The system says there is one, its driver says no: the processor's
    files are what comes."""
    monkeypatch.setattr(maker, "_guess", lambda: True)
    monkeypatch.setattr(maker, "_find_card", lambda _p: None)
    seen = []
    files = maker.ensure(lambda d, t: seen.append((d, t)))
    assert files.card is None and "small-painter" in files.painter
    assert seen[-1] == (pinned[1] + 3010,) * 2
    assert maker.engine() is maker.PROCESSOR and maker.download_size() == 0


def test_a_changed_file_is_noticed(pinned):
    files = maker.ensure()
    with open(files.words, "wb") as f:
        f.write(b"z" * 1001)
    os.utime(files.words, (1, 1))
    maker.ensure()
    assert open(files.words, "rb").read() == b"B" * 1001 and len(pinned[0]) == 5


def test_a_full_drive_is_said_first(pinned, monkeypatch):
    import collections
    Usage = collections.namedtuple("Usage", "total used free")
    monkeypatch.setattr(maker.shutil, "disk_usage", lambda _p: Usage(9, 9, 1000))
    with pytest.raises(maker.MakeError, match="free space"):
        maker.ensure()
    assert pinned[0] == []


def test_a_computer_that_cannot_is_told(monkeypatch):
    have = {"gb": 8, "libc": ("glibc", "2.39"), "mac": "26.1", "dir": "x"}
    monkeypatch.setattr(maker, "_memory", lambda: (have["gb"] * 1024 ** 3, None))
    monkeypatch.setattr(maker, "_runtime_dir", lambda: have["dir"])
    monkeypatch.setattr(maker.platform, "libc_ver", lambda: have["libc"])
    monkeypatch.setattr(maker.platform, "mac_ver", lambda: (have["mac"],))
    for system, key, bad, says in (
            ("win-x64", "gb", 4, "8 GB"), ("win-x64", "dir", None, "Visual C"),
            ("linux-x64", "libc", ("glibc", "2.35"), "newer Linux"),
            ("linux-x64", "libc", ("", ""), "newer Linux"),
            ("mac-arm64", "mac", "15.6", "macOS 26")):
        monkeypatch.setattr(maker, "_system", lambda s=system: s)
        assert maker.problem() == ""
        good, have[key] = have[key], bad
        assert says in maker.problem()
        have[key] = good
    monkeypatch.setattr(maker, "_system", lambda: None)
    assert maker.problem()


def test_the_pins_are_whole():
    rows = [p for k, p in payloads.HOST_PAYLOADS.items()
            if k.startswith("picture-maker-")]
    assert len(rows) == 8 == len({p.filename for p in rows})
    for p in rows:
        assert p.resume and len(p.sha256) == 64 and p.size > 1e7
        assert "/resolve/main" not in p.url and "/latest" not in p.url


def test_the_installer_ships_the_runtime_the_program_needs():
    with open(os.path.join(ROOT, "installer", "build.ps1"), encoding="utf-8") as f:
        text = f.read()
    assert all('"%s"' % n in text for n in maker.RUNTIME)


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


def _until(w, svc, cond, timeout=60):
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
        assert _until(w, svc, lambda d: len(d["pics"]) == 2 and d["state"] == "ask")
        assert w.chips() == {"mkpic": "done"}
        assert w.call("images.mp_use", 1, True)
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
        # what was made is still there, and two more join it
        assert w.call("images.mp_open", SEAL) and len(_mk(svc)["pics"]) == 2
        w.call("images.mp_start", "abc")
        assert _until(w, svc, lambda d: len(d["pics"]) == 4 and d["state"] == "ask")
        # another slot starts empty, without the tick when it is solid
        folder = svc._mp_dir
        assert w.call("images.mp_open", WIDE)
        assert _mk(svc)["pics"] == [] and _mk(svc)["cut"] is False
        assert w.chips() == {}                      # the pictures its chip led to are gone
        assert not os.path.exists(folder)


def test_the_window_says_what_paints(tmp_path, ready, monkeypatch):
    monkeypatch.setattr(maker, "_guess", lambda: True)
    maker._set_note(failed="x")
    with web_app(tmp_path, mfr="jjp") as w:
        svc = _tab(w, _open(tmp_path))
        w.call("images.mp_open", WIDE)
        d = _mk(svc)
        assert (d["card"], d["given_up"], d["count"]) == (False, True, 2)
        assert w.call("images.mp_card_again")
        d = _mk(svc)
        assert (d["card"], d["given_up"], d["count"]) == (True, False, 4)
        # the card turns out not to work: the processor makes its own number
        assert w.call("images.mp_start", "abc")
        assert _until(w, svc, lambda d: d["state"] == "ask" and len(d["pics"]) == 2)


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
        assert w.chips() == {"mkpic": "work"}
        assert w.call("dock.open", "mkpic") and _mk(svc)["open"]
        w.call("images.mp_close")
        w.call("images.mp_open", SEAL)              # the one at work comes back
        assert _mk(svc)["name"] == "wide.png" and _mk(svc)["state"] == "work"
        assert w.call("images.mp_cancel")
        assert _until(w, svc, lambda d: d["state"] == "ask")
        assert _mk(svc)["pics"] == [] and _mk(svc)["text"] == "abc"
        assert w.chips() == {}
        ready["how"] = "refuse"
        w.call("images.mp_start", "abc")
        assert _until(w, svc, lambda d: d["state"] == "error")
        assert "no such model" in _mk(svc)["error"] and not w.call("images.mp_use", 0)
        assert w.chips() == {"mkpic": "failed"}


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
        assert _until(w, svc, lambda d: len(d["pics"]) == 2)
        assert w.call("images.mp_use", 0, False)
        assert put[0][1:3] == (2, WIDE) and WIDE not in svc._assignments


def test_closing_the_app_ends_make_a_picture_and_cut_out(monkeypatch):
    """Both windows clean up in ImagesTab.on_close (PAD-2462 and PAD-2463)."""
    from pinball_decryptor.webui.tabs.images import ImagesTab
    ended = []
    monkeypatch.setattr(ImagesTab, "_cut_quit", lambda self: ended.append("cut"))
    monkeypatch.setattr(ImagesTab, "_mp_quit", lambda self: ended.append("make"))
    ImagesTab.on_close(ImagesTab.__new__(ImagesTab))
    assert sorted(ended) == ["cut", "make"]

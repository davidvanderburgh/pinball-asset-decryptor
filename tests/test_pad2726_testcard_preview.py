"""PAD-2726: the Test card tab's live preview of the card's menu."""
import importlib.util
import io
import os
import shutil
import subprocess
import sys
import time
from types import SimpleNamespace

import pytest
from PIL import Image

from pinball_decryptor.webui import multiboot_docker as mac
from pinball_decryptor.webui import testcard_core as tc
from pinball_decryptor.webui import testcard_preview as tcp

HERE = os.path.dirname(os.path.abspath(__file__))
EMU = os.path.join(os.path.dirname(HERE), "tools", "spike2_emu")

#: stands in for the menu program: a black screen, then a red corner for every Start press; B makes it stop
FAKE = r"""
import sys
out, w, h = sys.stdout.buffer, int(sys.argv[1]), int(sys.argv[2])
def rect(x, y, w, h, px):
    out.write(b"F %d %d %d %d\n" % (x, y, w, h) + px * (w * h)); out.flush()
sys.stderr.write("[tcpreview] step Converting 1 item\n[tcpreview] left out Bad one: no picture\n"); sys.stderr.flush()
rect(0, 0, w, h, bytes((0, 0, 0, 255)))
for line in sys.stdin:
    _sw, key, down = line.split()
    if key == "S" and down == "1":
        rect(2, 3, 4, 5, bytes((255, 0, 0, 255)))
        out.write(b"P test0.wav\n"); out.flush()
    if key == "B":
        sys.stderr.write("[tcpreview] error: it broke\n"); sys.exit(1)
"""


def wait(until, secs=15):
    end = time.monotonic() + secs
    while time.monotonic() < end:
        if until():
            return True
        time.sleep(0.01)
    return False


class Player:
    def __init__(self):
        self.did = []

    def set_volume(self, v):
        self.did.append(("volume", v))

    def play(self, p):
        self.did.append(("play", os.path.basename(p)))

    def stop(self):
        self.did.append(("stop",))


@pytest.fixture
def pv(tmp_path):
    fake = tmp_path / "fake.py"
    fake.write_text(FAKE)
    player, asked, made = Player(), [], []

    def home():
        d = tmp_path / ("home%d" % len(made))
        d.mkdir()
        made.append(d)
        return str(d)

    def argv(look, sounds, specs):
        asked.append((look, list(specs)))
        with open(os.path.join(sounds, "test0.wav"), "wb") as f:
            f.write(b"RIFF")
        w, h = tcp.SIZES[look]
        return [sys.executable, str(fake), str(w), str(h)], 0
    p = tcp.Preview(lambda: None, home, argv, audio=lambda: player)
    p.player, p.asked, p.made = player, asked, made
    yield p
    p.close()


def shown(pv, last=0):
    """The picture the screen comes to rest on."""
    end = time.monotonic() + 15
    while time.monotonic() < end:
        number, data = pv.frame(last, 1)
        if data is None:
            continue
        last = number
        if data[:4] == b"\x89PNG":
            return number, Image.open(io.BytesIO(data)).convert("RGB")
    raise AssertionError("no picture")


@pytest.mark.parametrize("look,size", [("s2", (1360, 768)), ("s3", (1920, 1080))])
def test_the_screen_is_the_machines_size_and_a_button_changes_it(pv, look, size):
    pv.start([], look)
    assert wait(lambda: pv.state["ready"]), pv.state
    last, img = shown(pv)
    assert img.size == size and img.getpixel((3, 4)) == (0, 0, 0)
    assert pv.asked[0][0] == look
    assert pv.key("start", True) and pv.key("start", False)
    assert wait(lambda: pv.frame(last, 0)[1] is not None)
    _n, img = shown(pv, last)
    # only the part that was sent changes, and its colours are exact
    assert img.getpixel((2, 3)) == img.getpixel((5, 7)) == (255, 0, 0)
    assert img.getpixel((6, 7)) == img.getpixel((2, 8)) == (0, 0, 0)


def test_nothing_new_sends_nothing(pv):
    pv.start([], "s2")
    last, _img = shown(pv)
    assert pv.frame(last, 0.05) == (last, None)


def test_a_name_that_is_no_button_is_refused(pv):
    assert not pv.key("start", True)            # nothing runs yet
    pv.start([], "s2")
    assert wait(lambda: pv.state["ready"])
    assert not pv.key("nonsense", True)


def test_sounds_play_and_mute_reaches_the_player(pv):
    pv.volume(40, False)
    pv.start([], "s2")
    assert wait(lambda: pv.state["ready"])
    pv.key("start", True)
    assert wait(lambda: ("play", "test0.wav") in pv.player.did)
    assert ("volume", 40) in pv.player.did
    pv.volume(40, True)
    assert wait(lambda: pv.player.did[-1] == ("volume", 0))
    pv.stop()
    assert wait(lambda: pv.player.did[-1] == ("stop",))


def test_what_was_left_out_and_why_it_stopped_are_told(pv):
    pv.start([], "s2")
    assert wait(lambda: pv.state["ready"])
    assert wait(lambda: pv.state["notes"] == ["Bad one: no picture (left out)"]), pv.state
    pv.key("back", True)
    assert wait(lambda: pv.state["error"] == "it broke"), pv.state
    assert not pv.state["ready"]


def test_a_failed_start_says_why(tmp_path):
    def argv(*_a):
        raise RuntimeError("Docker is not running.")
    p = tcp.Preview(lambda: None, lambda: str(tmp_path), argv)
    p.start([], "s2")
    assert wait(lambda: p.state["error"] == "Docker is not running.")
    p.stop()


def test_stop_ends_the_program_and_close_removes_the_files(pv):
    pv.start([], "s2")
    assert wait(lambda: pv.state["ready"])
    proc = pv._proc
    pv.stop()
    assert wait(lambda: proc.poll() is not None)
    assert pv.frame(0, 1) is None and not pv.state["on"]
    pv.close()
    assert not pv.made[0].exists()


def test_starting_again_keeps_one_program_and_the_screen(pv):
    pv.start([], "s2")
    assert wait(lambda: pv.state["ready"])
    first, ident = pv._proc, pv.state["id"]
    pv.start([], "s2")
    assert pv.frame(0, 1) is not None
    assert wait(lambda: pv.state["ready"] and pv._proc not in (None, first))
    assert wait(lambda: first.poll() is not None)
    assert pv.state["id"] == ident


def test_an_item_is_made_once_and_its_name_is_the_lists(pv, tmp_path, monkeypatch):
    pic = tmp_path / "a.png"
    Image.new("RGB", (64, 36), (9, 8, 7)).save(pic)
    calls, real = [], tc.stage
    monkeypatch.setattr(tc, "stage", lambda *a, **k: calls.append(1) or real(*a, **k))
    it = tc.Item(kind="image", label="One", path=str(pic))
    pv.start([it], "s2")
    assert wait(lambda: pv.state["ready"]), pv.state
    it.label = "Two"
    pv.start([it], "s2")
    assert wait(lambda: len(pv.asked) == 2)
    assert len(calls) == 1
    assert any("One" in s for s in pv.asked[0][1]) and any("Two" in s for s in pv.asked[1][1])


def test_a_screen_at_rest_goes_to_the_page_twice():
    """A browser shows a picture only once the next one starts to arrive: sent once, the page stayed one step behind."""
    from pinball_decryptor.webui import server
    handler = next(v for v in vars(server).values() if isinstance(v, type) and hasattr(v, "_moving"))
    h = handler.__new__(handler)
    h.server = SimpleNamespace(pad=SimpleNamespace(bus=SimpleNamespace(closed=False)))
    h.wfile = io.BytesIO()
    h.send_response = h.send_header = lambda *_a: None
    h.end_headers = lambda: None
    got = iter([(1, b"\xff\xd8jpeg"), (2, b"\x89PNGpng"), None])
    h._moving(lambda _last, _timeout: next(got))
    jpeg = b"--padframe\r\nContent-Type: image/jpeg\r\nContent-Length: 6\r\n\r\n\xff\xd8jpeg\r\n"
    png = b"--padframe\r\nContent-Type: image/png\r\nContent-Length: 7\r\n\r\n\x89PNGpng\r\n"
    assert h.wfile.getvalue() == jpeg + png + png


def test_the_mac_line_takes_the_buttons():
    assert "-i" not in mac.exec_argv("x")
    line = mac.exec_argv("x", stdin=True)
    assert line.index("-i") < line.index(mac.CONTAINER)


# ---- the files it is run over (tools/spike2_emu/testcard_preview.py) --------------------------------------
@pytest.fixture(scope="module")
def maker():
    spec = importlib.util.spec_from_file_location("tcpreview_maker", os.path.join(EMU, "testcard_preview.py"))
    mod = importlib.util.module_from_spec(spec)
    before = list(sys.path)
    try:
        spec.loader.exec_module(mod)
        yield mod
    finally:
        sys.path[:] = before


@pytest.mark.parametrize("look", ["s2", "s3"])
def test_the_conf_is_the_cards_and_names_every_item(maker, look):
    text = maker.conf_text(look, [("test0.png", "A picture", "image", None), ("test1.wav", "A chime", "sound", None)])
    assert "A picture" in text and "A chime" in text and "test1.wav" in text


def test_an_item_is_known_by_what_is_in_it(maker, tmp_path):
    a, b = tmp_path / "a.png", tmp_path / "b.png"
    a.write_bytes(b"same")
    b.write_bytes(b"same")
    assert maker.item_key(str(a), "image", "s2") == maker.item_key(str(b), "image", "s2")
    assert maker.item_key(str(a), "image", "s2") != maker.item_key(str(a), "image", "s3")
    b.write_bytes(b"other")
    assert maker.item_key(str(a), "image", "s2") != maker.item_key(str(b), "image", "s2")


def test_old_items_go_and_used_ones_stay(maker, tmp_path):
    for n in ("used", "old", "new"):
        (tmp_path / n).mkdir()
    long_ago = time.time() - 3 * 86400
    for n in ("used", "old"):
        os.utime(tmp_path / n, (long_ago, long_ago))
    maker.prune(str(tmp_path), {"used"})
    assert sorted(os.listdir(tmp_path)) == ["new", "used"]


FONT = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"


@pytest.mark.skipif(not sys.platform.startswith("linux") or not os.path.exists(FONT),
                    reason="runs the preview's script under a Linux bash, with the menu's font")
def test_an_update_older_than_the_built_menu_still_replaces_it(tmp_path):
    """The menu program is known by what its sources say, never by file times (PAD-2793)."""
    here = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools", "spike2_emu")
    rig, bins, runs = tmp_path / "spike2_emu", tmp_path / "bin", tmp_path / "runs"
    (rig / "codeselect").mkdir(parents=True)
    bins.mkdir()
    for n in ("testcard_preview.sh", "codeselect/selstamp.sh"):
        shutil.copy(os.path.join(here, n), str(rig / n))
    (rig / "testcard_preview.py").write_text("")
    fakes = {"gcc": "#!/bin/sh\n",
             "make": '#!/bin/bash\necho run >> "%s"\n[ -z "$FAKE_FAIL" ] || exit 2\n'
                     'cp "%s/codeselect/codeselect.c" "${@: -1}"\n' % (runs, rig)}
    for n, text in fakes.items():
        (bins / n).write_text(text)
        (bins / n).chmod(0o755)

    def run(word, mtime, fail=""):
        src = rig / "codeselect" / "codeselect.c"
        src.write_text("#!/bin/sh\necho %s\n" % word)
        os.utime(str(src), (mtime, mtime))
        env = dict(os.environ, PATH="%s:%s" % (bins, os.environ["PATH"]), FAKE_FAIL=fail,
                   PAD_TCPREVIEW_DIR=str(tmp_path / "home"))
        p = subprocess.run(["bash", str(rig / "testcard_preview.sh"), "s2", str(tmp_path)], env=env,
                           stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                           universal_newlines=True)
        return p.returncode, p.stdout.strip(), runs.read_text().count("run")

    assert run("old", 1_700_000_000) == (0, "old", 1)
    assert run("old", 1_700_000_000) == (0, "old", 1)           # nothing to do twice
    rc, out, made = run("new", 1_700_003_600, fail="1")         # never the old menu in its place
    assert rc == 1 and out == "" and made == 2
    assert run("new", 1_700_003_600) == (0, "new", 3)           # years older than the menu just built
    assert not [n for n in os.listdir(str(tmp_path / "home" / "s2")) if n.startswith("menu.") and n != "menu.stamp"]

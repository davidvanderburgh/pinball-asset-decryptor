"""PAD-2136: the operator's own pictures, clips and text cards in attract on the Spooky runtimes (Godot
pad_modes.gd, P-ROC padmodes_proc.py, Unity PadModes.cs and its prebuilt DLLs): title.cfg attract_item lines,
a round every attract_every seconds while the game is in attract, taken down by a flipper button or the game
leaving attract, and the items' files staged into the update beside the modes."""
import importlib.util
import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
MODES = os.path.join(ROOT, "tools", "spooky_emu", "modes")
GD = os.path.join(MODES, "godot", "pad_modes.gd")
PROC = os.path.join(MODES, "proc", "padmodes_proc.py")
CS = os.path.join(MODES, "unity", "PadModes.cs")
PREBUILT = os.path.join(MODES, "unity", "prebuilt")

from pinball_decryptor.plugins.spooky import custom_modes as CM       # noqa: E402


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _src(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


# ---- the three runtimes say the same thing --------------------------------------------------------------------
@pytest.mark.parametrize("path, repeat", [(GD, '"attract_item": 16'), (PROC, '"attract_item": 16'),
                                          (CS, '{ "attract_item", 16 }')])
def test_attract_item_is_repeatable_up_to_16(path, repeat):
    assert repeat in _src(path)


@pytest.mark.parametrize("path", [GD, PROC, CS])
def test_each_runtime_logs_items_up_and_down_and_the_reasons(path):
    s = _src(path)
    assert "attract item %d up: " in s or "attract item \" + " in s or 'attract item " +' in s
    for why in ("its time", "the clip ended", "a flipper button", "the game left attract",
                "the settings page opened"):
        assert why in s, (path, why)
    assert "600" in s and "3600" in s and "16" in s     # the caps: clip seconds, the gap, the items


def test_godot_hooks_the_items_in():
    s = _src(GD)
    assert "at_setup(title)" in s and "func at_tick()" in s and "func at_join()" in s
    assert "AT_MAX" in s and "AT_LINES" in s and "AT_LINE_CHARS" in s
    assert ".ogv" in s and "VideoStreamPlayer" in s


def test_unity_hooks_the_items_in():
    s = _src(CS)
    assert "PadAttract.Ready(Title, Dir)" in s and "PadAttract.Tick()" in s
    assert "public static class PadAttract" in s and "sortingOrder = 29998" in s
    assert "a coin-door button" in s and "DoorWait = 300f" in s


@pytest.mark.parametrize("title", ["scooby_doo", "beetlejuice", "halloween_78", "ultraman", "texas_chainsaw",
                                   "evil_dead"])
def test_the_prebuilt_dlls_carry_the_attract_class(title):
    with open(os.path.join(PREBUILT, title, "PadModes.dll"), "rb") as f:
        data = f.read()
    assert b"PadAttract" in data and b"attract items: " in data.replace(b"\x00", b"")


# ---- P-ROC: the parse, by running it ----------------------------------------------------------------------------
@pytest.fixture
def proc(tmp_path, monkeypatch):
    monkeypatch.setenv("PAD_MODES_LOG", str(tmp_path / "padmodes.log"))
    pm = _load("pad_padmodes_proc_t2136", PROC)
    pm.log_file = tmp_path / "padmodes.log"
    return pm


def test_proc_reads_the_items_in_order(proc, tmp_path):
    (tmp_path / "us.png").write_bytes(b"png")
    (tmp_path / "intro.mp4").write_bytes(b"mp4")
    title = {"attract_item": "us.png\nintro.mp4 12\ntext 8 WELCOME TO|THE ARCADE\nus.png 3\ntext HI\n"
                             "gone.png", "attract_every": "10", "font_title": "Bold", "title_color": "#ff0000"}
    at = proc.load_attract(title, str(tmp_path))
    got = [(i["kind"], i["file"], i["secs"], i["lines"], i.get("bad", False)) for i in at["items"]]
    assert got == [(0, "us.png", 6.0, [], False), (1, "intro.mp4", 12.0, [], False),
                   (2, "", 8.0, ["WELCOME TO", "THE ARCADE"], False), (0, "us.png", 3.0, [], False),
                   (2, "", 6.0, ["HI"], False), (0, "gone.png", 6.0, [], True)]
    assert at["every"] == 10 and at["font"] == "Bold" and at["color"] == "#ff0000"


def test_proc_clamps_the_gap_and_caps_items_and_lines(proc, tmp_path):
    assert proc.load_attract({"attract_every": "1"}, str(tmp_path))["every"] == 5
    assert proc.load_attract({"attract_every": "99999"}, str(tmp_path))["every"] == 3600
    assert proc.load_attract({}, str(tmp_path))["every"] == 60
    many = "\n".join("text %d A" % (i + 1) for i in range(20))
    assert len(proc.load_attract({"attract_item": many}, str(tmp_path))["items"]) == 16
    long = "text " + "|".join(["x" * 80] * 9)
    it = proc.load_attract({"attract_item": long}, str(tmp_path))["items"][0]
    assert len(it["lines"]) == 6 and all(len(x) == 63 for x in it["lines"])


def test_proc_clip_with_no_seconds_plays_to_its_end(proc, tmp_path):
    (tmp_path / "c.mp4").write_bytes(b"mp4")
    it = proc.load_attract({"attract_item": "c.mp4"}, str(tmp_path))["items"][0]
    assert it["kind"] == 1 and it["secs"] == 0.0


# ---- the update carries the items' files -------------------------------------------------------------------------
@pytest.fixture
def root(tmp_path, monkeypatch):
    monkeypatch.setenv("PAD_SPOOKY_MODES_DIR", str(tmp_path))
    return tmp_path


@pytest.mark.parametrize("label, pic, clip, runtime", [
    ("legends_of_tera-2025.10.08", "us.png", "intro.ogv", "pad_modes.gd"),
    ("rick_and_morty-2022.09.02", "us.png", "intro.mp4", "padmodes_proc.py"),
    ("scooby_doo-2025.12.01.09", "us.png", "intro.webm", "PadModes.dll")])
def test_the_update_carries_the_attract_files(root, label, pic, clip, runtime):
    mk = CM.mk()
    port = CM.load_port(label)
    d = CM.title_dir(label)
    with open(os.path.join(d, pic), "wb") as f:
        f.write(b"\x89PNG\r\n\x1a\n")
    with open(os.path.join(d, clip), "wb") as f:
        f.write(b"clip")
    cfg = os.path.join(d, "title.cfg")
    old = open(cfg, encoding="utf-8").read() if os.path.isfile(cfg) else ""
    with open(cfg, "w", encoding="utf-8", newline="\n") as f:
        f.write(old + "\nattract_item = %s\nattract_item = %s 9\nattract_item = text HELLO|THERE\n"
                      "attract_every = 10\n" % (pic, clip))
    files = {p: src for p, src, _m in mk.pad_files(d, port)}
    assert runtime in files
    assert files["modes/" + pic] == os.path.join(d, pic) and files["modes/" + clip] == os.path.join(d, clip)
    text = files["modes/title.cfg"].decode("utf-8")
    assert "attract_item = %s\n" % pic in text and "attract_item = %s 9\n" % clip in text
    assert "attract_item = text HELLO|THERE\n" in text and "attract_every = 10\n" in text


class _FakeDmd:
    class Layer:
        def __init__(self, opaque=False):
            self.opaque = opaque


class _Surf:
    def __init__(self, size):
        self.size = size


class _Frame:
    def __init__(self, w, h, surf):
        self.width, self.height, self.pySurface, self.scaled = w, h, _Surf(surf), None

    def copy(self):
        f = _Frame(self.width, self.height, self.pySurface.size)
        return f

    def scale(self, k, new_w, new_h):
        self.scaled = (new_w, new_h)
        self.width, self.height = new_w, new_h


class _Inner:
    def __init__(self, frame):
        self.frame = frame

    def next_frame(self):
        return self.frame


@pytest.mark.parametrize("stated,surf,target,scaled", [
    ((640, 360), (1280, 720), (1280, 720), None),            # SDL2 build: the frame already drawn full size
    ((640, 360), (640, 360), (1280, 720), (1280, 720)),      # a true small frame is scaled up whole
    ((1280, 720), (1280, 720), (1280, 720), None),           # right size: left alone
    ((640, 360), (1280, 720), (640, 360), (640, 360)),       # a smaller box: scaled down from its real size
])
def test_proc_fit_layer_uses_the_frames_real_size(stated, surf, target, scaled, monkeypatch):
    pm = _load("pad_padmodes_proc_t2136_fit", PROC)
    monkeypatch.setattr(pm, "log", lambda *a: None)     # no padmodes.log beside the module
    f = _Frame(stated[0], stated[1], surf)
    out = pm._fit_layer(_FakeDmd, _Inner(f), target[0], target[1]).next_frame()
    assert (out.width, out.height) == target
    assert out.scaled == scaled


def test_proc_fit_layer_passes_no_frame_on():
    pm = _load("pad_padmodes_proc_t2136_fit", PROC)
    assert pm._fit_layer(_FakeDmd, _Inner(None), 1280, 720).next_frame() is None


def test_proc_mode_videos_go_through_fit_layer():
    """PAD-1420 mode videos: a clip smaller than the screen must fill it, not show its top-left zoomed."""
    src = open(PROC, encoding="utf-8").read()
    body = src[src.index("def _pad_place("):]
    body = body[:body.index("return layer")]
    assert "_fit_layer(dmd, layer, nw, nh)" in body
    assert "ScaledLayer" not in body

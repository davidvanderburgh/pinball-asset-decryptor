"""PAD-1669: the match check - the app's player and the machine draw the same frame for the same buttons.

The compare and the two reference renderers (core/video_mode/match.py) are tested anywhere. The desk check
(plugins/stern/video_mode_match.py) builds a video mode as Write and Try it build it, compiles Spike 2's runtime
against the SDK's desk harness, replays a recording with holds and compares the runtime's own drawing calls, frame for
frame, with the engine's list: the worked example (a win and a loss), the starter mode of every game kind, and
runtimes broken on purpose, each of which the check must catch. It needs a Linux C compiler (WSL or CI's Linux)."""
import os
import shutil
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

from pinball_decryptor.core.video_mode import match as M  # noqa: E402

np = pytest.importorskip("numpy")
from PIL import Image  # noqa: E402

pytestmark = pytest.mark.xdist_group("video_mode_engine")
FX = 65536
SDK = ROOT / "tools" / "spike2_emu" / "modes" / "sdk"


# ---- the compare ------------------------------------------------------------------------------------------------
def _frame(box=None, colour=(240, 80, 40)):
    im = Image.new("RGB", M.STAGE, (5, 8, 15))
    if box:
        from PIL import ImageDraw
        ImageDraw.Draw(im).rectangle(box, fill=colour)
    return im


def test_the_same_frame_passes_and_a_moved_thing_is_marked_where_it_is(tmp_path):
    a = _frame((400, 300, 520, 380))
    assert M.compare(a, a) == {"mean": 0.0, "differing": 0, "areas": [], "ok": True}
    b = _frame((460, 300, 580, 380))                 # the same thing 60 stage px to the right
    r = M.compare(a, b)
    assert not r["ok"] and r["areas"]
    # the box left 400..460 and reached 520..580 (between, it is the same colour): both marked, in stage px
    assert min(a_[0] for a_ in r["areas"]) <= 400 and min(a_[1] for a_ in r["areas"]) <= 300
    x, y = r["areas"][0][:2]
    assert min(a_[0] for a_ in r["areas"]) <= 400 and max(a_[0] + a_[2] for a_ in r["areas"]) >= 580
    assert y <= 300 and max(a_[1] + a_[3] for a_ in r["areas"]) >= 380
    out = M.side_by_side(a, b, r, str(tmp_path / "pair.png"), step=300)
    im = Image.open(out)
    assert im.size == (M.SHOW_SIZE[0] * 3 + 20, M.SHOW_SIZE[1] + 30)
    px = im.getpixel((M.SHOW_SIZE[0] + 10 + x // 2, 30 + y // 2 + 4))     # the red mark on the machine's frame
    assert px[0] > 200 and px[1] < 100


def test_a_machine_screen_of_another_size_and_its_scaling_still_pass():
    a = _frame((400, 300, 520, 380))
    b = a.resize((1920, 1080), Image.BILINEAR)       # a screen bigger than the stage, softened by scaling
    assert M.compare(a, b)["ok"]


def test_a_one_pixel_line_half_a_pixel_apart_is_not_a_difference():
    from PIL import ImageDraw
    a, b = _frame(), _frame()
    ImageDraw.Draw(a).line([(100, 40), (700, 40)], fill=(240, 240, 240), width=2)       # a progress bar's edge
    ImageDraw.Draw(b).line([(100, 41), (701, 41)], fill=(240, 240, 240), width=2)
    ImageDraw.Draw(a).ellipse([900, 300, 980, 380], outline=(120, 180, 240), width=2)  # a sight's ring
    ImageDraw.Draw(b).ellipse([901, 300, 981, 380], outline=(120, 180, 240), width=2)
    assert M.compare(a, b)["ok"]
    c = _frame()                                       # the same bar 4 px down is a difference
    ImageDraw.Draw(c).line([(100, 44), (700, 44)], fill=(240, 240, 240), width=2)
    assert not M.compare(a, c)["ok"]


def test_a_recolour_is_caught_even_where_nothing_moved():
    r = M.compare(_frame((400, 300, 520, 380)), _frame((400, 300, 520, 380), (40, 80, 240)))
    assert not r["ok"] and r["areas"]


def test_steps_are_spread_over_the_play():
    s = M.choose_steps(3000, 8)
    assert len(s) == 8 and s[0] == 60 and s[-1] <= 2970 and s == sorted(s)


# ---- the two renderers agree on the backend contract -------------------------------------------------------
def _pics():
    a = np.zeros((64, 128, 4), dtype=np.float32)      # two 64x64 frames: a red square and a soft green disc
    a[8:56, 8:56] = (1, 0.2, 0.1, 1)
    yy, xx = np.mgrid[0:64, 0:64]
    d = np.clip(1 - np.hypot(xx - 32, yy - 32) / 30, 0, 1)
    a[:, 64:, 1] = 1
    a[:, 64:, 3] = d
    return {0: a}


def _quad_words(atlas, sx, sw, x, y, ax, ay, k, turn, alpha, tint, blend=0):
    return [1 | blend << 8 | alpha << 16, atlas, sx | 0 << 16, sw | 64 << 16, int(x * FX), int(y * FX),
            int(ax * FX), int(ay * FX), int(k * FX), int(k * FX), int(turn * FX), tint]


def _machine_quad(sx, sw, x, y, ax, ay, k, turn, alpha, tint, blend, depth):
    """What vm_runtime.h hands pm_gfx_quad for that entry (vmr_draw)."""
    a = alpha / 255 * (tint & 255) / 255
    rgb = tint >> 8
    return {"pic": 1, "sx": sx, "sy": 0, "sw": sw, "sh": 64, "x": x, "y": y, "ax": ax, "ay": ay, "kx": k, "ky": k,
            "turn": turn, "alpha": a, "tint": 0 if (tint | 0xFF) == 0xFFFFFFFF else (rgb or 1), "depth": depth,
            "add": blend == 1}


ENTRIES = [  # sx, sw, x, y, ax, ay, k, turn, alpha, tint, blend
    (0, 64, 200, 200, 0.5, 0.5, 2.0, 0, 255, 0xFFFFFFFF, 0),
    (64, 64, 260, 220, 0.5, 0.5, 3.0, 0, 200, 0xFFFFFFFF, 1),
    (0, 64, 700, 400, 0.0, 1.0, 1.5, 30, 255, 0x40C0FFFF, 0),
    (64, 64, 1000, 300, 0.25, 0.75, 4.0, -70, 160, 0xFFFFFF80, 0),
]


def test_the_app_and_machine_rules_draw_the_contract_the_same():
    clear = 0x05080FFF
    words = [0x314C4456, 1, len(ENTRIES) + 1, 0, 0, 0, clear, 1]
    quads = [{"pic": 0, "sx": 0, "sy": 0, "sw": 1360, "sh": 768, "x": 0, "y": 0, "ax": 0, "ay": 0, "kx": 0, "ky": 0,
              "turn": 0, "alpha": 1.0, "tint": 0x05080F, "depth": -1, "add": False}]
    for i, e in enumerate(ENTRIES):
        words += _quad_words(0, *e)
        quads.append(_machine_quad(*e, depth=i))
    words += [2, int(40 * FX), int(600 * FX), int(300 * FX), int(40 * FX), 0x000000C0]       # a black box
    quads.append({"pic": 0, "sx": 0, "sy": 0, "sw": 300, "sh": 40, "x": 40, "y": 600, "ax": 0, "ay": 0, "kx": 0,
                  "ky": 0, "turn": 0, "alpha": 0xC0 / 255, "tint": 1, "depth": len(ENTRIES), "add": False})
    pics = _pics()
    a = M.render_engine(words, pics)
    b = M.render_machine({"cover": (1, 0x05080F), "quads": quads}, pics, premultiplied=True)
    r = M.compare(a, b)
    assert r["ok"], r
    # a set stored straight is multiplied after filtering on the machine: the scaled sprites' edges are darker there
    fringe = M.compare(a, M.render_machine({"cover": (1, 0x05080F), "quads": quads}, pics, premultiplied=False))
    assert not fringe["ok"] and fringe["areas"]
    assert np.asarray(a).std() > 10                  # it drew something
    # a machine backend that turned the other way is caught
    bad = [dict(q, turn=-q["turn"]) for q in quads]
    assert not M.compare(a, M.render_machine({"cover": (1, 0x05080F), "quads": bad}, pics, premultiplied=True))["ok"]


# ---- the desk: Spike 2's runtime compiled here, its drawing compared frame for frame -----------------------------
def _desk_ok():
    # ELF's __start_pm_modes / __stop_pm_modes: neither Windows nor macOS (build_desk refuses both)
    if not sys.platform.startswith("linux") or not any(shutil.which(c) for c in ("gcc", "cc", "clang")):
        pytest.skip("the desk harness builds with a Linux C compiler")
    from pinball_decryptor.core.video_mode import harness as Hs
    if not Hs.native_runner():
        pytest.skip("no native engine build here")


def _night_harbour(tmp):
    import vm_demo_art
    md = tmp / "src" / "night_harbour"
    md.mkdir(parents=True)
    vm_demo_art.make_mode(str(md))
    return md


def _check(md, work, bot=True, sdk=str(SDK), out=None):
    from pinball_decryptor.plugins.stern import video_mode_match as V
    work.mkdir(parents=True, exist_ok=True)
    desk = V.build_desk(str(md), str(work), sdk=sdk)
    rec = str(work / "run.inputs")
    end, ev = V.record(desk["pack"], rec, bot=bot)
    steps = V.chosen_steps(ev, total=int(end["steps"]))
    return V.desk_check(desk, rec, steps, out), end


@pytest.fixture(scope="module")
def nh(tmp_path_factory):
    _desk_ok()
    return _night_harbour(tmp_path_factory.mktemp("pad1669nh"))


@pytest.mark.parametrize("bot", [True, False], ids=["win", "loss"])
def test_the_worked_example_matches_frame_for_frame(nh, tmp_path, bot):
    res, end = _check(nh, tmp_path / "w", bot=bot, out=str(tmp_path / "pairs"))
    assert end["outcome"] == ("1" if bot else "0")
    assert res["same_end"], (res["end"], res["native_end"])
    assert len(res["steps"]) >= 4
    for s, r in res["steps"].items():
        assert r["ok"], (s, r)
        assert r["mean"] < 1.0, (s, r)
    assert len(list((tmp_path / "pairs").glob("pair_*.png"))) == len(res["steps"])


def _kinds():
    from pinball_decryptor.core.video_mode import kinds as K
    return list(K.KINDS)


@pytest.mark.parametrize("kind", _kinds())
def test_a_mode_of_every_game_kind_matches(tmp_path, kind):
    _desk_ok()
    from pinball_decryptor.core.video_mode import document as D
    from pinball_decryptor.core.video_mode import kinds as K
    md = tmp_path / "src" / ("vm_" + kind)            # a code mode's folder: [a-z0-9_]; the document's id has dashes
    md.mkdir(parents=True)
    doc, art = K.new_doc(kind, "vm-" + kind, K.KINDS[kind]["label"])
    K.write_files(str(md), doc, art)
    D.save(str(md / "video_mode.json"), doc)
    res, _end = _check(md, tmp_path / "w")
    assert res["same_end"], (kind, res["end"], res["native_end"])
    assert res["steps"], kind
    bad = {s: r for s, r in res["steps"].items() if not r["ok"]}
    assert not bad, (kind, bad)


#: runtimes broken on purpose: (what, the line in vm_runtime.h, what it becomes)
BREAKS = {
    "black_drawn_white": ("return v ? v : PM_RGB(0, 0, 1); }", "return v; }"),
    "tint_ignored": ("d.tint = (q->tint | 0xffu) == 0xffffffffu ? 0 : vmr_colour(q->tint);", "d.tint = 0;"),
    "box_blend_lost": ("d.blend = b->blend == PM_BLEND_ADD ? PM_GFX_ADD : PM_GFX_NORMAL;", "d.blend = PM_GFX_NORMAL;"),
    "order_reversed": ("d.depth = (float)i;           /* the list is already in draw order */",
                       "d.depth = -(float)i;"),
    "anchor_lost": ("d.ax = vmr_fx(q->ax); d.ay = vmr_fx(q->ay);", "d.ax = 0; d.ay = 0;"),
}


@pytest.mark.parametrize("what", sorted(BREAKS))
def test_a_broken_backend_is_caught(nh, tmp_path, what):
    old, new = BREAKS[what]
    sdk = tmp_path / "sdk"
    shutil.copytree(SDK, sdk, ignore=shutil.ignore_patterns("prebuilt", "ports", "cstarts"))
    rt = sdk / "vm_runtime.h"
    txt = rt.read_text(encoding="utf-8")
    assert old in txt, "the runtime changed: update this test's break for %s" % what
    rt.write_text(txt.replace(old, new), encoding="utf-8")
    # the loss: it plays every phase to the boss, whose weak points glow (added boxes)
    res, _end = _check(nh, tmp_path / "w", bot=False, sdk=str(sdk), out=str(tmp_path / "pairs"))
    assert res["same_end"]                         # the engine is right: only the drawing is wrong
    bad = [s for s, r in res["steps"].items() if not r["ok"]]
    assert bad, (what, res["steps"])
    assert any(res["steps"][s]["areas"] for s in bad)


# ---- Try it's rig script: a recording, its holds and the machine's screen -----------------------------------------
def _bash():
    return os.name != "nt" and shutil.which("bash")


@pytest.mark.skipif(not _bash(), reason="the rig script runs under Linux bash")
def test_tryit_sh_puts_a_recording_and_its_holds_for_the_next_start(tmp_path):
    sys.path.insert(0, str(ROOT / "tests"))
    from test_stern_mode_tryit import _tryit_rig
    root, run = _tryit_rig(tmp_path)
    rec = tmp_path / "play.inputs"
    rec.write_bytes(bytes([0, 1, 4, 8]) * 25)
    r = run("replay", "night-harbour", str(rec), "7", "2", "35", "60", "90")
    assert r.returncode == 0, r.stderr
    d = root / "dump"
    assert (d / "night-harbour.inputs").read_bytes() == rec.read_bytes()
    assert (d / "night-harbour.replay").read_text() == "seed 7 level 2 offset 35\n"
    assert (d / "night-harbour.holds").read_text().split() == ["60", "90"]
    assert run("go", "night-harbour").returncode == 0 and (d / "night-harbour.go").exists()
    r = run("replay", "night-harbour", str(rec), "1", "0", "0")     # no holds: none left from before
    assert r.returncode == 0 and not (d / "night-harbour.holds").exists() and not (d / "night-harbour.go").exists()
    assert run("noreplay", "night-harbour").returncode == 0
    assert sorted(os.listdir(d)) == []
    for bad in (("replay", "../x", str(rec), "1", "0", "0"), ("replay", "nh", str(rec), "1", "0", "0", "6O"),
                ("replay", "nh", str(tmp_path / "none"), "1", "0", "0"), ("replay", "nh", str(rec), "1", "0", "x"), ("go", "a b"), ("noreplay", "-r")):
        assert run(*bad).returncode != 0, bad
        assert os.listdir(d) == [], bad
    (d / "mode.log").write_text("one\ntwo\n")
    assert run("modelog").stdout == "@@modelog 8\none\ntwo\n" and run("modelog", "4").stdout == "@@modelog 8\ntwo\n"
    assert run("modelog", "8").stdout == "@@modelog 8\n"
    from pinball_decryptor.webui.vmodes_machine import log_since
    noisy = "your 131072x1 screen size is bogus. expect trouble\n" + run("modelog", "4").stdout   # WSL's own words
    assert log_since(noisy, 4) == (["two"], 8) and log_since("nothing", 4) == ([], 4)


@pytest.mark.parametrize("err", ["machine", "other"])
def test_a_failed_machine_job_ends_the_match_check(err):
    """A card build that failed (C: full, 2026-11-29) left the check "On the machine" for ever: the handler posted a
    lambda naming the exception, which Python had unbound by the time the UI loop ran it."""
    from pinball_decryptor.webui import vmodes_machine as VM
    posted = []

    class Loop:
        def post(self, fn):
            posted.append(fn)                                # run later, after the handler is done, as the app's loop

    class Ctx:
        loop = Loop()

    class Tab(VM.VmMachineMixin):
        ctx = Ctx()

        def __init__(self):
            self.state = {"vm_match": {"state": "machine", "text": "On the machine: Try it: building"}}
            self._mjob, self._mbusy, self._mkind = 1, True, "match"

        def get(self, k):
            return self.state.get(k)

        def set(self, **kw):
            self.state.update(kw)

        def _machine_run(self, *a):
            raise VM.MachineError("Try it did not start: [Errno 28] No space left on device") if err == "machine" \
                else OSError(28, "No space left on device")

    t = Tab()
    t._machine_job(1, None, "match", None, [100])
    for fn in posted:
        fn()
    mt = t.state["vm_match"]
    assert mt["state"] == "failed" and "No space left on device" in mt["text"]
    assert t.state["vm_machine"]["state"] == "failed" and not t._mbusy

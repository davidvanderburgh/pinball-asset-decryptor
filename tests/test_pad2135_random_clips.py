"""PAD-2135: Stern's random clips on Jersey Jack, Spooky and Pinball Brothers.

The Video tab's offer per maker, the Write's copy into the title's mode folder (plugins/mode_clips.py), each modes
build carrying clips.cfg and clips/ (mkjjpmodes, mkspkmodes, mkpbmodes and the PB update), the shared C picker
(tools/jjp_emu/padclips.h) and the P-ROC hook (padmodes_proc.py)."""
import importlib.util
import os
import random
import shutil
import subprocess
import sys
import tarfile
import types

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from pinball_decryptor.plugins import mode_clips as MC                 # noqa: E402
from pinball_decryptor.plugins.stern import clip_variants as CV        # noqa: E402

HARNESS = os.path.join(ROOT, "tests", "pad2135_clips_harness.c")
needs_gcc = pytest.mark.skipif(not sys.platform.startswith("linux") or not shutil.which("gcc"),
                               reason="the harness builds with gcc on Linux")
REL = "graphics/Attract Mode/Drip_quick.webm"


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture
def staged(tmp_path, monkeypatch):
    """CV.load / CV.stage stood in: the project's picks, each 'converted' to a file of its own."""
    picks = {}
    conv = tmp_path / "conv"
    conv.mkdir()

    def stage(project, rel, files, log=None, cancel=None, kept=None):
        out = []
        for i, f in enumerate(files):
            if f == "bad":
                raise CV.VariantError("%s: could not be made" % f)
            p = conv / ("%d_%s" % (i, os.path.basename(f)))
            p.write_bytes(b"clip " + f.encode())
            out.append(str(p))
        return out
    monkeypatch.setattr(CV, "load", lambda project: dict(picks))
    monkeypatch.setattr(CV, "stage", stage)
    return picks


# ---- the app side ------------------------------------------------------------------------------------------------
def test_offer_lists_video_slots_and_refusals():
    o = MC.offer([REL, "sounds/a.ogg", "b/c.mp4"], slot_why=lambda r: "no" if r == "b/c.mp4" else "")
    assert o["why"] == "" and o["max"] == CV.MAX_EXTRA
    assert o["slots"] == {REL: "", "b/c.mp4": "no"}
    o = MC.offer([REL], "this game can't")
    assert o["why"] == "this game can't" and o["slots"] == {}


def test_sync_writes_cfg_and_clips_and_clears(staged, tmp_path):
    mode = tmp_path / "mode"
    mode.mkdir()
    staged[REL] = ["x1.webm", "x2.webm"]
    staged["system/sys.webm"] = ["y.webm"]
    staged["c/d.mp4"] = ["bad"]
    logs = []
    n = MC.sync(str(tmp_path), str(mode), log=lambda m, lv="info": logs.append((m, lv)),
                can=lambda r: "machine's own" if r.startswith("system/") else "")
    assert n == 1 and MC.wanted(str(mode))
    lines = [ln for ln in (mode / "clips.cfg").read_text().splitlines() if not ln.startswith("#")]
    assert lines == ["%s\tclip002_01.webm\tclip002_02.webm" % REL]
    assert sorted(os.listdir(mode / "clips")) == ["clip002_01.webm", "clip002_02.webm"]
    assert [p for p, _ in MC.files(str(mode))] == ["clips.cfg", "clips/clip002_01.webm", "clips/clip002_02.webm"]
    assert any("system/sys.webm stays one clip - machine's own" in m for m, _ in logs)
    assert any("c/d.mp4 stays one clip" in m for m, _ in logs)
    staged.clear()
    staged[REL] = ["x1.webm"]                                   # one fewer: the stale file goes
    MC.sync(str(tmp_path), str(mode))
    assert os.listdir(mode / "clips") == ["clip001_01.webm"]
    staged.clear()                                              # none: all taken out
    assert MC.sync(str(tmp_path), str(mode)) == 0
    assert not MC.wanted(str(mode)) and not (mode / "clips").exists()


def test_spooky_refusals_by_engine():
    from pinball_decryptor.plugins.spooky import custom_modes as SM
    for label in ("halloween_78-1.18.1", "scooby_doo-2025.12.01.09", "legends_of_tera-2025.10.08",
                  "rick_and_morty-2022.09.02"):
        assert SM.clips_refusal(label) == "", label
    assert SM.clips_refusal("") == SM.CLIPS_NO_TITLE
    assert SM.clips_refusal("jetsons-V004").startswith(SM.CLIPS_PINHECK.split("%")[0])
    assert SM.clips_refusal("alice_cooper-1.1.0.5").startswith(SM.CLIPS_COOPER.split("%")[0])
    assert SM.clips_refusal("nosuch-1.0")


def test_jjp_offer_refuses_system_clips():
    from pinball_decryptor.plugins.jjp import manufacturer as JM
    cls = next(c for c in vars(JM).values() if isinstance(c, type) and c.__module__ == JM.__name__
               and "video_variants_offer" in vars(c))
    o = cls.video_variants_offer(object.__new__(cls), "", [REL, "system/boot.webm"])
    assert o["slots"][REL] == "" and o["slots"]["system/boot.webm"] == JM.MC_SYSTEM


# ---- the builds carry them ---------------------------------------------------------------------------------------
def _clips_folder(d):
    os.makedirs(os.path.join(d, "clips"), exist_ok=True)
    with open(os.path.join(d, "clips.cfg"), "w") as f:
        f.write("# x\n%s\tclip001_01.webm\n" % REL)
    with open(os.path.join(d, "clips", "clip001_01.webm"), "wb") as f:
        f.write(b"webm")


def test_jjp_folder_files_carry_clips(tmp_path):
    mk = _load("pad2135_mkjjp", os.path.join(ROOT, "tools", "jjp_emu", "mkjjpmodes.py"))
    _clips_folder(str(tmp_path))
    names = [n if isinstance(n, str) else n[0] for n in mk.folder_files(str(tmp_path))]
    assert "clips.cfg" in names and "clips/clip001_01.webm" in names
    open(os.path.join(str(tmp_path), mk.SEED_FILE), "w").write("x\n")      # PAD-2140's default settings beside them
    names = [n if isinstance(n, str) else n[0] for n in mk.folder_files(str(tmp_path))]
    assert mk.SEED_FILE in names and "clips.cfg" in names and "clips/clip001_01.webm" in names
    src = open(os.path.join(ROOT, "tools", "jjp_emu", "mkjjpmodes.py"), encoding="utf-8").read()
    gate = src[src.index("if not modes and not os.path.isfile(os.path.join(a.modes, FEED_CFG))"):src.index('raise Refused("no .mode files')]
    assert "CLIPS_CFG" in gate and "SEED_FILE" in gate                    # either alone builds


def test_spooky_clip_files_and_pinheck_left_out(tmp_path):
    mk = _load("pad2135_mkspk", os.path.join(ROOT, "tools", "spooky_emu", "modes", "mkspkmodes.py"))
    assert mk.clip_files(str(tmp_path)) == []
    _clips_folder(str(tmp_path))
    assert [n for n, _ in mk.clip_files(str(tmp_path))] == ["clips.cfg", "clips/clip001_01.webm"]
    src = open(os.path.join(ROOT, "tools", "spooky_emu", "modes", "mkspkmodes.py"), encoding="utf-8").read()
    assert 'if engine(port) != "pinheck":' in src and '"modes/" + n, f, 0o644) for n, f in clip_files' in src


def test_pb_stage_and_update_carry_clips(tmp_path, monkeypatch):
    monkeypatch.setenv("PAD_PB_MODES_DIR", str(tmp_path / "pbmodes"))
    from pinball_decryptor.plugins.pb import custom_modes as CM
    from pinball_decryptor.plugins.pb import video_modes as VM
    label = "queen-2.1G"
    d = CM.title_dir(label)
    for fn in os.listdir(d):
        if fn.endswith(".mode"):
            os.remove(os.path.join(d, fn))
    _clips_folder(d)
    out = str(tmp_path / "vm")
    CM.stage(label, out)                                        # random clips alone build
    assert open(os.path.join(out, "clips", "clip001_01.webm"), "rb").read() == b"webm"
    assert VM._vm_names(out)[:0] == [] and "clips/" in VM._vm_names(out)
    assert "clips/clip001_01.webm" in VM._vm_names(out) and "clips.cfg" in VM._vm_names(out)
    rt = tmp_path / "rt.so"
    rt.write_bytes(b"so")
    upd = str(tmp_path / "pbtest.upd")
    VM.write_update(out, "queen", b"pinprog", upd, runtime=str(rt))
    with tarfile.open(upd) as tf:
        names = tf.getnames()
    assert any(n.endswith("pad/vm/clips") for n in names)
    assert any(n.endswith("pad/vm/clips/clip001_01.webm") for n in names)
    assert any(n.endswith("pad/vm/clips.cfg") for n in names)


# ---- the runtimes ------------------------------------------------------------------------------------------------
@needs_gcc
def test_padclips_bag_suffix_and_sticky(tmp_path):
    exe = str(tmp_path / "h")
    subprocess.run(["gcc", "-O1", "-Wall", "-o", exe, HARNESS, "-lpthread"], check=True)
    _clips_folder(str(tmp_path))
    with open(tmp_path / "clips" / "clip001_02.webm", "wb") as f:
        f.write(b"2")
    with open(tmp_path / "clips.cfg", "w") as f:
        f.write("%s\tclip001_01.webm\tclip001_02.webm\tgone.webm\n" % REL)
    game = "/jjpe/gen1/Godfather/edata/" + REL
    r = subprocess.run([exe, str(tmp_path)] + [game] * 9 + ["/other/Drip_quick.webm"], capture_output=True,
                       text=True, check=True)
    lines = r.stdout.splitlines()
    assert lines[0] == "slots 1 on 1"
    picks = lines[1:10]
    for i in range(0, 9, 3):                                    # every bag of three plays each once
        assert sorted(picks[i:i + 3]) == ["-", "clip001_01.webm", "clip001_02.webm"]
    assert lines[10] == "-"                                     # another file of that name is not the slot
    assert "gone.webm is missing" in r.stderr


def test_proc_bag_and_hook(tmp_path, monkeypatch):
    P = _load("pad2135_proc", os.path.join(ROOT, "tools", "spooky_emu", "modes", "proc", "padmodes_proc.py"))
    monkeypatch.setattr(P, "log", lambda *a: None, raising=False)
    t = [0.0]
    bag = P.ClipBag("x", 3, rand=random.Random(1), clock=lambda: t[0])
    seen = []
    for _ in range(6):
        seen.append(bag.pick())
        assert bag.pick() == seen[-1]                           # the same play: the same layer
        t[0] += 10
    assert sorted(seen[:3]) == [0, 1, 2] and sorted(seen[3:]) == [0, 1, 2]

    class Anims(dict):
        pass

    class AssetManager(object):
        def __init__(self):
            self.dmd_path = str(tmp_path) + "/assets/dmd/"
            self.animations = Anims()

        def loadIntoCache(self, key, frametime=1, file=None):
            self.animations[key] = file

    pg = types.ModuleType("procgame")
    pg.assetmanager = types.SimpleNamespace(AssetManager=AssetManager)
    monkeypatch.setitem(sys.modules, "procgame", pg)
    mode = tmp_path / "modes"
    (mode / "clips").mkdir(parents=True)
    (mode / "clips" / "c1.mp4").write_bytes(b"1")
    (mode / "clips.cfg").write_text("assets/dmd/intro.mp4\tc1.mp4\n")
    monkeypatch.setattr(P, "CLIPS", {"slots": [], "keys": {}, "paths": {}, "hooked": False})
    P.hook_clips(str(mode))
    am = AssetManager()
    am.loadIntoCache("intro", 1, "intro.mp4")
    am.loadIntoCache("other", 1, "other.mp4")
    assert "intro\0pad2135_1" in am.animations
    got = set()
    for _ in range(4):
        got.add(am.animations["intro"])
        P.CLIPS["keys"]["intro"][1].last_t = -1e9
    assert got == {"intro.mp4", os.path.relpath(str(mode / "clips" / "c1.mp4"), am.dmd_path)}
    assert am.animations["other"] == "other.mp4"


def test_jjp_swap_clears_custom_io_and_godot_picks_per_showing():
    """JJP: a game that marks its own reader as custom I/O would leave the extra open at every close (one file per
    play, proven in Wonka's FFmpeg 4.4), so the swap clears AVFMT_FLAG_CUSTOM_IO.  Godot: the attract player joins
    once per boot, so the pick is made again each time it is hidden."""
    src = open(os.path.join(ROOT, "tools", "jjp_emu", "jjpmodes.c"), encoding="utf-8").read()
    hook = src[src.index("int avformat_open_input("):src.index("void *al_load_bitmap_flags_f(")]
    assert '"fflags"' in hook and "~(int64_t)0x80" in hook
    assert hook.index('"fflags", ff &') < hook.index("int rc = r(ps, alt, fmt, opts);")
    gd = open(os.path.join(ROOT, "tools", "spooky_emu", "modes", "godot", "pad_modes.gd"), encoding="utf-8").read()
    assert "n.visibility_changed.connect(_clip_again.bind(n))" in gd
    assert 'n.has_meta("pad_clip_src")' in gd
